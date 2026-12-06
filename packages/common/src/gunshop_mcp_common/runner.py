"""Command-line runner shared by every server: stdio (default) or streamable HTTP.

Extra switches every server gets:

``--demo``     built-in fake data, no credentials (same as ``GUNSHOP_DEMO=1``)
``--check``    check the configuration and make one local test call, then exit
``--live``     with ``--check``, also make one read-only call to the real service
``--strict``   exit with status 2 on a configuration error instead of starting in setup mode

A configuration error never ends in a traceback. By default the server still starts, but
with a single ``setup_help`` tool that tells the assistant (and so the user) exactly which
variable to set. That way an MCP client shows a useful message instead of "server
disconnected".
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
from collections.abc import Callable

from ._version import __version__
from .config import DEMO_ENV, DEMO_TIP, ConfigError
from .doctor import ServerSpec, failed, render, run_checks
from .safety import redact

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


def _epilog(spec: ServerSpec | None) -> str:
    if not spec or not spec.env:
        return ""
    lines = ["environment variables:"]
    for var in spec.env:
        need = "required" if var.required == "yes" else (var.required or "optional")
        lines.append(f"  {var.name:<30} {need}: {var.description}")
    lines.append("")
    lines.append(f"Try it with no credentials: {spec.script} --demo   (or {DEMO_ENV}=1)")
    lines.append(f"Check your setup:            {spec.script} --check")
    return "\n".join(lines)


def parse_args(
    prog: str, argv: list | None = None, spec: ServerSpec | None = None
) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog=prog,
        description=f"Run the {prog} MCP server." + (f" {spec.summary}" if spec else ""),
        epilog=_epilog(spec),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    p.add_argument("--host", default="127.0.0.1", help="HTTP bind address (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--path", default="/mcp", help="HTTP endpoint path (default /mcp)")
    p.add_argument("--demo", action="store_true", help="use built-in fake data; no credentials")
    p.add_argument("--check", action="store_true", help="check the setup, then exit")
    p.add_argument("--live", action="store_true", help="with --check: one real read-only call")
    p.add_argument("--strict", action="store_true", help="exit 2 on a config error")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p.parse_args(argv)


def setup_server(prog: str, problem: str):
    """A stand-in server whose only tool explains what to configure."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer(
        f"{prog} (needs setup)",
        version=__version__,
        instructions=(
            f"{prog} is not configured yet. Call setup_help and pass its instructions to the "
            "user. No other tools are available until the configuration is fixed."
        ),
    )

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def setup_help() -> dict:
        """Why this server is not ready, and exactly how to fix it."""
        return {
            "ready": False,
            "problem": problem,
            "fix": "Set the variable named above, then restart the MCP client (or the server).",
            "try_the_demo": DEMO_TIP,
            "check_command": f"{prog} --check",
        }

    return server


def _run(server, args) -> None:
    if args.transport == "stdio":
        server.run("stdio")
        return
    if args.host not in LOCAL_HOSTS:
        print(
            f"{server.name}: listening on {args.host}. This server has no auth of its own; put it "
            "behind a proxy that authenticates callers.",
            file=sys.stderr,
        )
    server.run("streamable-http", host=args.host, port=args.port, streamable_http_path=args.path)


def serve(
    prog: str,
    build: Callable[[], object],
    argv: list | None = None,
    *,
    spec: ServerSpec | None = None,
) -> int:
    """Parse the command line, build the server from the environment and run it."""
    args = parse_args(prog, argv, spec)
    if args.demo:
        os.environ[DEMO_ENV] = "1"
    if args.check:
        if spec is None:
            print(f"{prog}: --check is not available for this server.", file=sys.stderr)
            return 2
        checks = asyncio.run(run_checks(spec, os.environ, live=args.live))
        print(render(spec, checks))
        return 1 if failed(checks) else 0
    debug = os.environ.get("GUNSHOP_DEBUG") == "1"
    try:
        server = build()
    except ConfigError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        if args.strict:
            return 2
        print(f"{prog}: starting in setup mode (one tool: setup_help).", file=sys.stderr)
        server = setup_server(prog, str(exc))
    except Exception as exc:
        if debug:
            raise
        print(
            f"{prog}: could not start: {type(exc).__name__}: {redact(exc)}\n"
            f"Run `{prog} --check` for details (GUNSHOP_DEBUG=1 shows the traceback).",
            file=sys.stderr,
        )
        return 1
    with contextlib.suppress(KeyboardInterrupt):
        _run(server, args)
    return 0
