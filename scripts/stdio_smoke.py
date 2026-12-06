"""Launch every server over real stdio, the way an MCP client does, and call its read tools.

    uv run python scripts/stdio_smoke.py            # demo mode (fake data, no credentials)
    uv run python scripts/stdio_smoke.py --json     # machine-readable result
    uv run python scripts/stdio_smoke.py --config examples/clients/cursor.demo.json
                                                    # launch exactly what a client config says

Exits 1 if any server fails to start, lists no tools, or any call returns an error.
Nothing here touches a real service: every server runs with GUNSHOP_DEMO=1.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

from mcp import Client
from mcp.client.stdio import StdioServerParameters

DISPOSITION = "d0000000-0000-4000-8000-000000000001"
CALLS = {
    "atf-ffl-mcp": [
        ("list_status", {}),
        ("search_by_zip", {"zip": "00101"}),
        ("search_radius", {"zip": "00101", "radius_miles": 20}),
        ("lookup_license", {"license_number": "90001"}),
    ],
    "fastbound-mcp": [
        ("get_account", {}),
        ("search_items", {"manufacturer": "Example Arms"}),
        ("get_item", {"external_id": "POS-1001"}),
        ("search_acquisitions", {}),
        ("search_dispositions", {}),
        ("list_disposition_items", {"disposition_id": DISPOSITION}),
        ("search_contacts", {"last_name": "Example"}),
    ],
    "gunbroker-mcp": [
        ("search_listings", {"keywords": "Demo 1"}),
        ("get_item", {"item_id": 900000001, "include_description": True}),
        ("list_my_listings", {}),
    ],
    "distributor-feed-mcp": [
        ("list_feeds", {}),
        ("search_items", {"query": "9mm"}),
        ("check_stock", {"upc": "000000000017"}),
        ("price_lookup", {"sku": "EW-1001"}),
        ("diff_since_last", {"feed": "example-wholesale"}),
    ],
}


def command(script: str) -> str:
    here = Path(sys.executable).parent
    for c in (here / script, here / f"{script}.exe"):
        if c.exists():
            return str(c)
    found = shutil.which(script)
    if not found:
        raise SystemExit(f"{script} is not installed. Run: uv sync --all-packages")
    return found


REPO = Path(__file__).resolve().parent.parent
PLACEHOLDER = "/ABSOLUTE/PATH/TO/gun-shop-mcp"


def from_client_config(path: Path, base_env: dict) -> list:
    """(script, StdioServerParameters) for each entry of an mcpServers / servers config."""
    raw = json.loads(path.read_text())
    servers = raw.get("mcpServers") or raw.get("servers") or {}
    out = []
    for name, entry in servers.items():
        args = [a.replace(PLACEHOLDER, str(REPO)) for a in entry.get("args", [])]
        cmd = entry["command"]
        if cmd == "uv":
            cmd = shutil.which("uv") or cmd
        script = next((a for a in reversed([cmd, *args]) if a.endswith("-mcp")), name)
        script = Path(script).name
        env = {**base_env, **entry.get("env", {})}
        out.append((script, StdioServerParameters(command=cmd, args=args, env=env)))
    return out


async def drive(script: str, calls: list, env: dict, params=None) -> dict:
    params = params or StdioServerParameters(command=command(script), args=[], env=env)
    report = {"server": script, "ok": True, "tools": [], "calls": []}
    async with Client(params, read_timeout_seconds=60) as client:
        report["server_name"] = client.server_info.name if client.server_info else None
        report["tools"] = sorted(t.name for t in (await client.list_tools()).tools)
        for tool, args in calls:
            result = await client.call_tool(tool, args)
            text = result.content[0].text if result.content else ""
            entry = {"tool": tool, "args": args, "error": bool(result.is_error)}
            if result.is_error:
                entry["message"] = text
                report["ok"] = False
            else:
                data = result.structured_content
                if data is None:
                    data = json.loads(text)
                entry["demo_data"] = bool(isinstance(data, dict) and data.get("demo_data"))
                entry["keys"] = sorted(data)[:8] if isinstance(data, dict) else None
            report["calls"].append(entry)
    if not report["tools"]:
        report["ok"] = False
    return report


async def main_async(as_json: bool, config: str | None = None) -> int:
    base = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TMPDIR")}
    env = {**base, "GUNSHOP_DEMO": "1"}
    if config:
        targets = from_client_config(Path(config), base)
    else:
        targets = [(script, None) for script in CALLS]
    reports = []
    for script, params in targets:
        calls = CALLS.get(script, [])
        try:
            reports.append(await drive(script, calls, env, params))
        except Exception as exc:  # report every server, then fail
            reports.append({"server": script, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
    if as_json:
        print(json.dumps(reports, indent=2))
    else:
        for r in reports:
            status = "OK  " if r["ok"] else "FAIL"
            print(f"[{status}] {r['server']}: {len(r.get('tools', []))} tools")
            for c in r.get("calls", []):
                mark = "error: " + c["message"] if c["error"] else "ok"
                print(f"         {c['tool']}({json.dumps(c['args'])}) -> {mark}")
            if "error" in r:
                print(f"         {r['error']}")
    return 0 if all(r["ok"] for r in reports) else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--json", action="store_true")
    p.add_argument("--config", help="an mcpServers/servers JSON file to launch from")
    a = p.parse_args()
    return asyncio.run(main_async(a.json, a.config))


if __name__ == "__main__":
    raise SystemExit(main())
