"""End to end: launch the installed console scripts the way an MCP client does.

Every server runs in demo mode (GUNSHOP_DEMO=1), so nothing touches a real service.
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from mcp import Client
from mcp.client.stdio import StdioServerParameters

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import stdio_smoke  # noqa: E402

BASE_ENV = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TMPDIR")}


async def test_every_server_over_real_stdio_in_demo_mode():
    env = {**BASE_ENV, "GUNSHOP_DEMO": "1"}
    for script, calls in stdio_smoke.CALLS.items():
        report = await stdio_smoke.drive(script, calls, env)
        assert report["ok"], report
        assert all(c["demo_data"] for c in report["calls"] if not c["error"]), report


@pytest.mark.parametrize(
    "name", ["claude-desktop.demo.json", "cursor.demo.json", "vscode.demo.json"]
)
def test_shipped_demo_client_configs_are_valid(name):
    raw = json.loads((ROOT / "examples" / "clients" / name).read_text())
    servers = raw.get("mcpServers") or raw.get("servers")
    assert set(servers) == {"atf-ffl", "distributor-feed", "fastbound", "gunbroker"}
    for entry in servers.values():
        assert entry["env"] == {"GUNSHOP_DEMO": "1"}
        assert entry["args"][-1].endswith("-mcp") and "--all-packages" in entry["args"]


def test_real_client_configs_have_placeholders_only():
    for name in ("claude-desktop.json", "cursor.json"):
        text = (ROOT / "examples" / "clients" / name).read_text()
        for entry in json.loads(text)["mcpServers"].values():
            for key, value in entry["env"].items():
                if "KEY" in key or "ACCOUNT" in key:
                    assert value.startswith("<") and value.endswith(">")


async def test_unconfigured_server_starts_in_setup_mode_over_stdio():
    params = StdioServerParameters(
        command=stdio_smoke.command("gunbroker-mcp"), args=[], env=dict(BASE_ENV)
    )
    async with Client(params, read_timeout_seconds=60) as client:
        tools = [t.name for t in (await client.list_tools()).tools]
        assert tools == ["setup_help"]
        result = await client.call_tool("setup_help", {})
    data = json.loads(result.content[0].text)
    assert "GUNBROKER_DEV_KEY" in data["problem"] and "GUNSHOP_DEMO=1" in data["try_the_demo"]


def test_check_command_exit_codes():
    exe = stdio_smoke.command("distributor-feed-mcp")
    bad = subprocess.run([exe, "--check"], env=BASE_ENV, capture_output=True, text=True, timeout=60)
    assert bad.returncode == 1 and "DISTRIBUTOR_FEED_CONFIG is not set" in bad.stdout
    good = subprocess.run(
        [exe, "--check", "--demo"], env=BASE_ENV, capture_output=True, text=True, timeout=60
    )
    assert good.returncode == 0 and "list_feeds worked" in good.stdout
    assert "Traceback" not in bad.stderr + good.stderr


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_streamable_http_transport():
    port = _free_port()
    exe = stdio_smoke.command("atf-ffl-mcp")
    proc = subprocess.Popen(
        [exe, "--demo", "--transport", "streamable-http", "--port", str(port)],
        env=BASE_ENV,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.2)
        async with Client(f"http://127.0.0.1:{port}/mcp") as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            result = await client.call_tool("search_by_zip", {"zip": "00101"})
        assert "search_radius" in tools and not result.is_error
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def test_real_example_config_starts_every_api_server_in_setup_mode():
    """Placeholder values must never be sent to a real API or used as paths."""
    cfg = stdio_smoke.from_client_config(
        ROOT / "examples" / "clients" / "claude-desktop.json", BASE_ENV
    )
    assert len(cfg) == 4
    for script, params in cfg:
        async with Client(params, read_timeout_seconds=60) as client:
            tools = [t.name for t in (await client.list_tools()).tools]
        assert tools == ["setup_help"], script
