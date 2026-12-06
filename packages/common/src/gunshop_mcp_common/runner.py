"""Command-line runner shared by every server: stdio (default) or streamable HTTP."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable


def parse_args(prog: str, argv: list | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog=prog, description=f"Run the {prog} MCP server.")
    p.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    p.add_argument("--host", default="127.0.0.1", help="HTTP bind address (default 127.0.0.1)")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--path", default="/mcp", help="HTTP endpoint path (default /mcp)")
    return p.parse_args(argv)


def serve(prog: str, build: Callable[[], object], argv: list | None = None) -> int:
    """Build the server from the environment and run it. Config errors exit 2 with a clear line."""
    from .config import ConfigError

    args = parse_args(prog, argv)
    try:
        server = build()
    except ConfigError as exc:
        print(f"{prog}: {exc}", file=sys.stderr)
        return 2
    if args.transport == "stdio":
        server.run("stdio")
    else:
        if args.host not in ("127.0.0.1", "localhost", "::1"):
            print(
                f"{prog}: listening on {args.host}. This server has no auth of its own; put it "
                "behind a proxy that authenticates callers.",
                file=sys.stderr,
            )
        server.run(
            "streamable-http", host=args.host, port=args.port, streamable_http_path=args.path
        )
    return 0
