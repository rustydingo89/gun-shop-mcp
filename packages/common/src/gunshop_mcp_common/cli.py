"""``gun-shop-mcp``: one command for the whole toolbox.

gun-shop-mcp list                      which servers are installed
gun-shop-mcp doctor [--demo] [--live]  check every installed server
gun-shop-mcp config [--demo] [--client claude|cursor|vscode] [SERVER ...]
                                       print a ready-to-paste MCP client config
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import shutil
import sys
from pathlib import Path

from ._version import __version__
from .config import DEMO_ENV
from .doctor import ServerSpec, failed, render, run_checks

SERVERS = {
    "atf-ffl": "gunshop_atf_ffl_mcp.server",
    "distributor-feed": "gunshop_distributor_feed_mcp.server",
    "fastbound": "gunshop_fastbound_mcp.server",
    "gunbroker": "gunshop_gunbroker_mcp.server",
}


def installed() -> dict:
    """``{name: ServerSpec}`` for every server package that imports cleanly."""
    out = {}
    for name, module in SERVERS.items():
        try:
            out[name] = importlib.import_module(module).SPEC
        except ImportError:
            continue
    return out


def script_path(script: str) -> str:
    """Absolute path to a console script, so GUI clients with a short PATH can launch it."""
    found = shutil.which(script)
    if found:
        return str(Path(found).resolve())
    here = Path(sys.executable).parent
    for candidate in (here / script, here / f"{script}.exe"):
        if candidate.exists():
            return str(candidate)
    return script


def server_entry(spec: ServerSpec, *, demo: bool, client: str) -> dict:
    entry: dict = {}
    if client == "vscode":
        entry["type"] = "stdio"
    entry["command"] = script_path(spec.script)
    env: dict = {}
    if demo:
        env[DEMO_ENV] = "1"
    else:
        for var in spec.env:
            if var.required == "yes":
                env[var.name] = var.example or f"<{var.description}>"
    if env:
        entry["env"] = env
    return entry


def build_config(specs: dict, *, demo: bool, client: str) -> dict:
    servers = {n: server_entry(s, demo=demo, client=client) for n, s in specs.items()}
    return {"servers": servers} if client == "vscode" else {"mcpServers": servers}


CLIENT_FILES = {
    "claude": "Claude Desktop: Settings > Developer > Edit Config (claude_desktop_config.json)",
    "cursor": "Cursor: ~/.cursor/mcp.json (all projects) or .cursor/mcp.json (one project)",
    "vscode": "VS Code: .vscode/mcp.json in your workspace",
}


def main(argv: list | None = None) -> int:
    p = argparse.ArgumentParser(prog="gun-shop-mcp", description=__doc__.split("\n\n")[0])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list installed servers")
    d = sub.add_parser("doctor", help="check every installed server")
    d.add_argument("--demo", action="store_true", help="check demo mode (no credentials)")
    d.add_argument("--live", action="store_true", help="one read-only call to real services")
    d.add_argument("servers", nargs="*", help="only these servers")
    c = sub.add_parser("config", help="print an MCP client config")
    c.add_argument("--demo", action="store_true", help=f"set {DEMO_ENV}=1 for every server")
    c.add_argument("--client", choices=sorted(CLIENT_FILES), default="claude")
    c.add_argument("servers", nargs="*", help="only these servers")
    args = p.parse_args(argv)

    specs = installed()
    if not specs:
        print("No gun-shop-mcp servers are installed. Run: uv sync --all-packages", file=sys.stderr)
        return 1
    chosen = getattr(args, "servers", None) or sorted(specs)
    unknown = [s for s in chosen if s not in specs]
    if unknown:
        print(
            f"Unknown or not installed: {', '.join(unknown)}. "
            f"Installed: {', '.join(sorted(specs))}",
            file=sys.stderr,
        )
        return 2
    specs = {n: specs[n] for n in chosen}

    if args.cmd == "list":
        for name, spec in specs.items():
            print(f"{name:<18} {spec.script:<22} {spec.summary}")
        return 0
    if args.cmd == "config":
        print(json.dumps(build_config(specs, demo=args.demo, client=args.client), indent=2))
        print(
            f"\nPaste into {CLIENT_FILES[args.client]}, then restart the client.", file=sys.stderr
        )
        return 0
    env = dict(os.environ)
    if args.demo:
        env[DEMO_ENV] = "1"
    bad = False
    for spec in specs.values():
        checks = asyncio.run(run_checks(spec, env, live=args.live))
        print(render(spec, checks))
        print()
        bad = bad or failed(checks)
    if bad:
        print("Fix the FAIL lines above, or try everything with: gun-shop-mcp doctor --demo")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
