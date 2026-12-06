import httpx
import pytest

from gunshop_mcp_common import (
    ApiClient,
    ApiError,
    ConfigError,
    WritePreview,
    env_flag,
    env_str,
    preview_or_send,
    redact,
    require_env,
)
from gunshop_mcp_common.runner import parse_args


def test_env_helpers():
    env = {"A": " x ", "FLAG": "Yes", "EMPTY": "  "}
    assert env_str("A", env=env) == "x"
    assert env_str("EMPTY", "d", env=env) == "d"
    assert env_flag("FLAG", env=env)
    assert not env_flag("MISSING", env=env)
    assert require_env("A", env=env) == "x"
    with pytest.raises(ConfigError, match="B is not set") as exc:
        require_env("B", env=env, what="the thing")
    msg = str(exc.value)
    assert "the thing" in msg and '"env" block' in msg and "GUNSHOP_DEMO=1" in msg
    assert exc.value.variable == "B"


def test_redact_values_and_headers():
    text = 'X-DevKey: abcd-1234 Authorization: Basic Zm9vOmJhcg== password="hunter22" sekrit99'
    out = redact(text, ["sekrit99"])
    for secret in ["abcd-1234", "Zm9vOmJhcg==", "hunter22", "sekrit99"]:
        assert secret not in out


async def test_preview_or_send():
    sent = []

    async def send():
        sent.append(1)
        return {"ok": True}

    p = WritePreview("create thing", "POST", "/things", {"a": 1})
    out = await preview_or_send(p, False, send)
    assert out["dry_run"] and not sent and out["request"]["body"] == {"a": 1}
    out = await preview_or_send(p, "true", send)  # only real True sends
    assert out["dry_run"] and not sent
    out = await preview_or_send(p, True, send)
    assert out["sent"] and sent == [1]


async def test_api_client_maps_errors_and_redacts():
    def handler(request: httpx.Request):
        if request.url.path == "/ok":
            return httpx.Response(200, json={"v": request.url.params.get("q")})
        if request.url.path == "/empty":
            return httpx.Response(204)
        return httpx.Response(401, text="bad key topsecret-key")

    c = ApiClient(
        "https://api.example.test",
        transport=httpx.MockTransport(handler),
        secrets=["topsecret-key"],
    )
    assert await c.get("/ok", params={"q": "x", "none": None}) == {"v": "x"}
    assert await c.get("empty") == {"status": 204}
    with pytest.raises(ApiError) as exc:
        await c.get("/nope")
    assert exc.value.status == 401 and "topsecret-key" not in str(exc.value)
    await c.aclose()


def test_api_client_requires_https():
    with pytest.raises(ValueError):
        ApiClient("http://api.example.test")


def test_runner_args():
    a = parse_args("x", [])
    assert a.transport == "stdio" and a.host == "127.0.0.1"
    a = parse_args("x", ["--transport", "streamable-http", "--port", "9000"])
    assert a.port == 9000
