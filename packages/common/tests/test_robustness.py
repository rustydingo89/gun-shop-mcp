"""Shared robustness: friendly errors, retries, rate limit, validation, runner and doctor."""

import json

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from gunshop_mcp_common import ApiClient, ApiError, ConfigError, EnvVar, RateLimiter, ServerSpec
from gunshop_mcp_common import validate as v
from gunshop_mcp_common.doctor import env_checks, failed, run_checks
from gunshop_mcp_common.runner import serve, setup_server
from gunshop_mcp_common.testing import call, payload


class Sleeps:
    def __init__(self):
        self.waits = []

    async def __call__(self, seconds):
        self.waits.append(seconds)


def client(handler, **kw):
    return ApiClient(
        "https://api.example.test",
        transport=httpx.MockTransport(handler),
        service="Example API",
        credentials_hint="EXAMPLE_KEY",
        **kw,
    )


async def test_429_is_retried_with_retry_after():
    calls, sleeps = [], Sleeps()

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, json={"ok": True})

    assert await client(handler, sleep=sleeps).get("x") == {"ok": True}
    assert sleeps.waits == [3.0] and len(calls) == 2


async def test_429_that_persists_explains_when_to_retry():
    sleeps = Sleeps()
    c = client(lambda r: httpx.Response(429, headers={"Retry-After": "2"}), sleep=sleeps)
    with pytest.raises(ApiError) as exc:
        await c.get("x")
    assert exc.value.status == 429 and "rate-limiting" in str(exc.value)
    assert "3 seconds" in str(exc.value) and len(sleeps.waits) == 2


async def test_long_retry_after_is_not_waited_out():
    sleeps = Sleeps()
    c = client(lambda r: httpx.Response(429, headers={"Retry-After": "600"}), sleep=sleeps)
    with pytest.raises(ApiError):
        await c.get("x")
    assert sleeps.waits == []  # a tool call should not hang for ten minutes


async def test_503_retried_for_get_but_never_for_writes():
    calls = []

    def handler(request):
        calls.append(request.method)
        return httpx.Response(503)

    c = client(handler, sleep=Sleeps())
    with pytest.raises(ApiError, match="server error"):
        await c.get("x")
    assert calls == ["GET", "GET", "GET"]
    calls.clear()
    with pytest.raises(ApiError):
        await c.request("POST", "x", json={})
    assert calls == ["POST"]  # a write is never sent twice


async def test_429_on_a_write_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request.method)
        return httpx.Response(429, headers={"Retry-After": "1"})

    with pytest.raises(ApiError, match="rate-limiting"):
        await client(handler, sleep=Sleeps()).request("PUT", "x", json={})
    assert calls == ["PUT"]


async def test_timeout_message():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    c = client(handler, sleep=Sleeps(), timeout=5)
    with pytest.raises(ApiError, match="did not answer within 5 seconds"):
        await c.get("x")


async def test_401_names_the_credentials_and_hides_the_body():
    c = client(lambda r: httpx.Response(401, text="key s3cr3t-value bad"), secrets=["s3cr3t-value"])
    with pytest.raises(ApiError) as exc:
        await c.get("x")
    text = str(exc.value)
    assert "rejected the credentials" in text and "EXAMPLE_KEY" in text
    assert "s3cr3t-value" not in text


async def test_redirects_are_not_followed():
    c = client(lambda r: httpx.Response(302, headers={"Location": "https://elsewhere.test/"}))
    with pytest.raises(ApiError, match="redirect"):
        await c.get("x")


async def test_network_error_is_retried_then_explained():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    sleeps = Sleeps()
    with pytest.raises(ApiError, match="Could not reach Example API"):
        await client(handler, sleep=sleeps).get("x")
    assert len(sleeps.waits) == 2


async def test_rate_limiter_waits_when_the_minute_is_full():
    now = [0.0]
    sleeps = []

    async def sleep(s):
        sleeps.append(s)
        now[0] += s

    rl = RateLimiter(2, clock=lambda: now[0], sleep=sleep)
    await rl.acquire()
    await rl.acquire()
    assert sleeps == []
    await rl.acquire()
    assert len(sleeps) == 1 and 59 < sleeps[0] <= 60.1


def test_validators():
    assert v.text("  hi ", "q") == "hi" and v.text("", "q") is None
    with pytest.raises(ToolError, match="too long"):
        v.text("x" * 201, "q")
    with pytest.raises(ToolError, match="control"):
        v.text("a\x00b", "q")
    with pytest.raises(ToolError, match="required"):
        v.text(None, "q", required=True)
    assert v.bounded_int("7", "n", 1, 5) == 5 and v.bounded_int(-3, "n", 0, 5) == 0
    with pytest.raises(ToolError, match="whole number"):
        v.bounded_int("lots", "n", 1, 5)
    assert v.date("2026-12-31", "d") == "2026-12-31" and v.date(None, "d") is None
    for bad in ["12/31/2026", "2026-13-01", "2026-1-5", "yesterday"]:
        with pytest.raises(ToolError, match="YYYY-MM-DD"):
            v.date(bad, "d")
    assert v.money("19.999", "p") == 20.0
    for bad in [-1, "abc", float("nan")]:
        with pytest.raises(ToolError):
            v.money(bad, "p")


def test_env_checks_never_show_secret_values():
    spec_env = (
        EnvVar("DEMO_KEY", "a key", "yes", secret=True),
        EnvVar("DEMO_DIR", "a folder"),
        EnvVar("DEMO_NEEDED", "a must", "yes"),
    )
    checks = env_checks(spec_env, {"DEMO_KEY": "hunter2-secret", "DEMO_DIR": "/tmp/x"}, demo=False)
    text = "\n".join(c.message for c in checks)
    assert "hunter2-secret" not in text and "value hidden" in text and "/tmp/x" in text
    assert failed(checks) and "DEMO_NEEDED is not set" in text
    assert not failed(env_checks(spec_env, {}, demo=True))


def _spec(create, **kw):
    return ServerSpec(name="demo", script="demo-mcp", summary="A test server.", create=create, **kw)


def _tiny_server():
    s = MCPServer("demo")

    @s.tool()
    def ping() -> dict:
        return {"results": [1, 2]}

    return s


async def test_doctor_calls_the_smoke_tool():
    spec = _spec(lambda env: _tiny_server(), smoke_tool="ping", smoke_offline=True)
    checks = await run_checks(spec, {})
    assert not failed(checks) and "ping worked (2 results)" in checks[-1].message


async def test_doctor_skips_network_smoke_unless_live_or_demo():
    spec = _spec(lambda env: _tiny_server(), smoke_tool="ping")
    checks = await run_checks(spec, {})
    assert "--live" in checks[-1].message
    checks = await run_checks(spec, {"GUNSHOP_DEMO": "1"})
    assert "ping worked" in checks[-1].message


async def test_doctor_reports_build_errors_without_raising():
    def boom(env):
        raise RuntimeError("token=abc12345 exploded")

    checks = await run_checks(_spec(boom), {})
    assert failed(checks) and "abc12345" not in checks[-1].message


async def test_setup_server_explains_the_fix():
    server = setup_server("demo-mcp", "DEMO_KEY is not set.")
    out = payload(await call(server, "setup_help"))
    assert out["ready"] is False and "DEMO_KEY" in out["problem"]
    assert "GUNSHOP_DEMO=1" in out["try_the_demo"] and out["check_command"] == "demo-mcp --check"


def test_serve_strict_exits_2_on_config_error(capsys):
    def build():
        raise ConfigError("DEMO_KEY is not set.", variable="DEMO_KEY")

    assert serve("demo-mcp", build, ["--strict"]) == 2
    assert "DEMO_KEY is not set" in capsys.readouterr().err


def test_serve_unexpected_error_is_one_line_not_a_traceback(capsys, monkeypatch):
    monkeypatch.delenv("GUNSHOP_DEBUG", raising=False)

    def build():
        raise RuntimeError("password=letmein99 broke")

    assert serve("demo-mcp", build, []) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err and "letmein99" not in err and "--check" in err


def test_serve_check_exit_codes(capsys):
    good = _spec(lambda env: _tiny_server(), smoke_tool="ping", smoke_offline=True)
    assert serve("demo-mcp", lambda: None, ["--check"], spec=good) == 0
    assert "ready" in capsys.readouterr().out

    def bad_check(env):
        raise ConfigError("DEMO_KEY is not set.")

    bad = _spec(lambda env: _tiny_server(), check=bad_check)
    assert serve("demo-mcp", lambda: None, ["--check"], spec=bad) == 1
    assert "NOT READY" in capsys.readouterr().out


def test_help_lists_env_vars(capsys):
    spec = _spec(None, env=(EnvVar("DEMO_KEY", "your demo key", "yes", secret=True),))
    with pytest.raises(SystemExit):
        serve("demo-mcp", lambda: None, ["--help"], spec=spec)
    out = capsys.readouterr().out
    assert "DEMO_KEY" in out and "--demo" in out and "--check" in out


def test_cli_list_config_and_doctor(capsys):
    from gunshop_mcp_common import cli

    assert cli.main(["list"]) == 0
    assert "fastbound-mcp" in capsys.readouterr().out
    assert cli.main(["config", "--demo"]) == 0
    cfg = json.loads(capsys.readouterr().out)
    assert set(cfg["mcpServers"]) == {"atf-ffl", "distributor-feed", "fastbound", "gunbroker"}
    assert all(e["env"] == {"GUNSHOP_DEMO": "1"} for e in cfg["mcpServers"].values())
    assert all(e["command"].endswith("-mcp") for e in cfg["mcpServers"].values())
    assert cli.main(["config", "--client", "vscode", "fastbound"]) == 0
    cfg = json.loads(capsys.readouterr().out)
    entry = cfg["servers"]["fastbound"]
    assert entry["type"] == "stdio" and entry["env"]["FASTBOUND_MCP_API_KEY"].startswith("<")
    assert cli.main(["config", "nope"]) == 2
    capsys.readouterr()
    assert cli.main(["doctor", "--demo"]) == 0
    out = capsys.readouterr().out
    assert out.count(": ready") == 4 and "FAIL" not in out


def test_placeholders_from_example_configs_are_refused():
    from gunshop_mcp_common import is_placeholder, require_env

    assert is_placeholder("<your API key>") and is_placeholder("/ABSOLUTE/PATH/TO/feeds.json")
    assert not is_placeholder("abc123") and not is_placeholder(None)
    with pytest.raises(ConfigError, match="placeholder"):
        require_env("DEMO_KEY", {"DEMO_KEY": "<your demo key>"})
    checks = env_checks(
        (EnvVar("DEMO_KEY", "a key", "yes", secret=True),),
        {"DEMO_KEY": "<your demo key>"},
        demo=False,
    )
    assert failed(checks)
