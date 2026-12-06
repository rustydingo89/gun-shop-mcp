"""Distributor feed MCP server.

Environment:

``DISTRIBUTOR_FEED_CONFIG``     path to the feeds JSON (required)
``DISTRIBUTOR_FEED_STATE_DIR``  where snapshots are kept for diff_since_last
                                (default ``~/.cache/gun-shop-mcp/distributor-feed``)
``DISTRIBUTOR_FEED_SHOW_COST``  ``1`` to include dealer cost in results. Off by default so
                                a customer-facing assistant never sees it.
``GUNSHOP_DEMO``                ``1`` to use two built-in fake feeds instead (no config needed)
plus whatever ``username_env`` / ``password_env`` names the config uses.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from gunshop_mcp_common import (
    Check,
    ConfigError,
    EnvVar,
    ServerSpec,
    __version__,
    demo_enabled,
    env_flag,
    env_str,
    require_env,
    serve,
)
from gunshop_mcp_common import validate as v
from gunshop_mcp_common.doctor import env_checks

from . import feeds as F

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
LOAD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
)

DEMO_DIR = Path(__file__).resolve().parent / "demo"
DEFAULT_STATE = Path.home() / ".cache" / "gun-shop-mcp" / "distributor-feed"
ENV = (
    EnvVar(
        "DISTRIBUTOR_FEED_CONFIG",
        "path to your feeds JSON file",
        "yes",
        example="/absolute/path/to/feeds.json",
    ),
    EnvVar(
        "DISTRIBUTOR_FEED_STATE_DIR",
        "where loads are kept for diffs",
        default="~/.cache/gun-shop-mcp/distributor-feed",
    ),
    EnvVar("DISTRIBUTOR_FEED_SHOW_COST", "1 includes dealer cost in results", default="off"),
)
DEMO_NOTE = """DEMO MODE: the two feeds are built-in fake samples (fake brands, SKUs, UPCs and
prices). Say so when you show results."""

INSTRUCTIONS = """Search distributor inventory and price feeds the shop subscribes to.
Local file feeds load automatically on first use; call load_feed to fetch a remote feed or to
pick up a new file, then search_items, check_stock and price_lookup. diff_since_last shows
what changed between the last two loads.
Dealer cost is shown only if the operator enabled it; never share it with customers."""


@dataclass
class Settings:
    config_path: Path
    state_dir: Path
    show_cost: bool
    demo: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        state = env_str("DISTRIBUTOR_FEED_STATE_DIR", None, env)
        config = require_env(
            "DISTRIBUTOR_FEED_CONFIG",
            env,
            what="the full path to your feeds JSON file (start from examples/feeds.json)",
        )
        return cls(
            config_path=Path(config).expanduser(),
            state_dir=Path(state).expanduser() if state else DEFAULT_STATE,
            show_cost=env_flag("DISTRIBUTOR_FEED_SHOW_COST", env),
        )

    @classmethod
    def demo_settings(cls, env: Mapping[str, str] | None = None) -> Settings:
        """The built-in fake feeds, with state in a throwaway folder."""
        return cls(
            config_path=DEMO_DIR / "feeds.json",
            state_dir=Path(tempfile.mkdtemp(prefix="gun-shop-mcp-demo-feeds-")),
            show_cost=env_flag("DISTRIBUTOR_FEED_SHOW_COST", env),
            demo=True,
        )


def build_server(
    settings: Settings | None = None,
    *,
    env: Mapping[str, str] | None = None,
    http_transport: httpx.BaseTransport | None = None,
    ftp_factory=None,
    preload: tuple = (),
) -> MCPServer:
    settings = settings or Settings.from_env()
    if not settings.config_path.is_file():
        raise ConfigError(
            f"DISTRIBUTOR_FEED_CONFIG points to {settings.config_path}, which does not exist. "
            "Copy packages/distributor-feed/examples/feeds.json, edit it for your feeds, and "
            "give its full path.",
            variable="DISTRIBUTOR_FEED_CONFIG",
        )
    try:
        configs = F.load_config(settings.config_path)
    except F.FeedError as exc:
        raise ConfigError(f"DISTRIBUTOR_FEED_CONFIG: {exc}") from None
    loaded: dict = {}
    instructions = DEMO_NOTE + "\n\n" + INSTRUCTIONS if settings.demo else INSTRUCTIONS
    server = MCPServer("distributor-feed", version=__version__, instructions=instructions)

    def snap_path(name: str) -> Path:
        return settings.state_dir / f"{name}.json"

    def read_snapshot(path: Path) -> F.Snapshot | None:
        try:
            return F.Snapshot.from_json(path.read_text())
        except (OSError, ValueError, KeyError, TypeError):
            return None  # unreadable or from an older version: treat as not loaded

    def current(name: str) -> F.Snapshot | None:
        if name in loaded:
            return loaded[name]
        p = snap_path(name)
        if p.is_file():
            snap = read_snapshot(p)
            if snap:
                loaded[name] = snap
            return snap
        return None

    def pick(feed: str | None) -> list:
        if feed:
            if feed not in configs:
                raise ToolError(f"Unknown feed {feed!r}. Feeds: {', '.join(sorted(configs))}")
            names = [feed]
        else:
            names = sorted(configs)
        problems = []
        for n in names:
            if current(n) is None and F.is_local(configs[n]):
                try:
                    do_load(n)  # local files load on first use
                except ToolError as exc:
                    problems.append(str(exc))
        snaps = [s for s in (current(n) for n in names) if s]
        if not snaps:
            detail = (" " + " ".join(problems)) if problems else ""
            raise ToolError(
                "No feed is loaded yet. Call load_feed with one of: "
                + ", ".join(sorted(names))
                + "."
                + detail
            )
        return snaps

    def mark(out: dict) -> dict:
        return {"demo_data": True, **out} if settings.demo else out

    def row(item: F.Item) -> dict:
        return item.to_dict(settings.show_cost)

    @server.tool(annotations=READ)
    def list_feeds() -> dict:
        """The configured feeds and when each was last loaded."""
        out = []
        for name in sorted(configs):
            s = current(name)
            out.append(
                {
                    "feed": name,
                    "loaded_at": s.loaded_at if s else None,
                    "items": len(s.items) if s else 0,
                }
            )
        return mark({"feeds": out, "cost_shown": settings.show_cost})

    def do_load(feed: str) -> dict:
        cfg = configs[feed]
        try:
            data = F.fetch_bytes(
                cfg,
                env=env if env is not None else os.environ,
                http_transport=http_transport,
                ftp_factory=ftp_factory,
            )
            items = F.parse(cfg, data)
        except F.FeedError as exc:
            raise ToolError(str(exc)) from None
        if not items:
            raise ToolError(f"{feed}: the file parsed to zero items; keeping the last load.")
        path = snap_path(feed)
        snap = F.Snapshot(feed, F.now_utc(), items)
        try:
            settings.state_dir.mkdir(parents=True, exist_ok=True)
            if path.is_file():
                os.replace(path, path.with_suffix(".prev.json"))
            tmp = path.with_suffix(".tmp")
            tmp.write_text(snap.to_json())
            os.replace(tmp, path)
        except OSError as exc:
            raise ToolError(
                f"Cannot save the load in {settings.state_dir} ({exc.strerror or exc}). Set "
                "DISTRIBUTOR_FEED_STATE_DIR to a folder this server can write to."
            ) from None
        loaded[feed] = snap
        in_stock = sum(1 for i in items.values() if (i.quantity or 0) > 0)
        return {
            "feed": feed,
            "items": len(items),
            "in_stock": in_stock,
            "loaded_at": snap.loaded_at,
        }

    @server.tool(annotations=LOAD)
    def load_feed(feed: str) -> dict:
        """Download and parse one feed, keep the previous load for diff_since_last."""
        if feed not in configs:
            raise ToolError(f"Unknown feed {feed!r}. Feeds: {', '.join(sorted(configs))}")
        return do_load(feed)

    @server.tool(annotations=READ)
    def search_items(
        query: str,
        feed: str | None = None,
        in_stock_only: bool = False,
        limit: int = 25,
    ) -> dict:
        """Search loaded feeds by words in SKU, UPC, manufacturer, model, description or
        category. Every word must match."""
        query = v.text(query, "query") or ""
        words = [w.lower() for w in query.split() if w.strip()]
        if not words:
            raise ToolError("Give some search words.")
        hits = []
        for snap in pick(feed):
            for item in snap.items.values():
                hay = " ".join(
                    str(getattr(item, f) or "")
                    for f in ("sku", "upc", "manufacturer", "model", "description", "category")
                ).lower()
                if all(w in hay for w in words) and (not in_stock_only or (item.quantity or 0) > 0):
                    hits.append(item)
        hits.sort(key=lambda i: (-(i.quantity or 0), i.feed, i.sku))
        limit = v.bounded_int(limit, "limit", 1, 200)
        return mark({"total": len(hits), "results": [row(i) for i in hits[:limit]]})

    def find(sku: str | None, upc: str | None, feed: str | None) -> list:
        sku = v.text(sku, "sku", max_len=64)
        upc = v.text(upc, "upc", max_len=20)
        if not (sku or upc):
            raise ToolError("Give a sku or a upc.")
        out = []
        for snap in pick(feed):
            for item in snap.items.values():
                if (sku and item.sku.lower() == sku.strip().lower()) or (
                    upc and item.upc and item.upc.lstrip("0") == upc.strip().lstrip("0")
                ):
                    out.append(item)
        return out

    @server.tool(annotations=READ)
    def check_stock(
        sku: str | None = None, upc: str | None = None, feed: str | None = None
    ) -> dict:
        """Quantity on hand at each distributor for one SKU or UPC."""
        items = find(sku, upc, feed)
        return mark(
            {
                "found": bool(items),
                "total_quantity": sum(i.quantity or 0 for i in items),
                "by_feed": [
                    {
                        "feed": i.feed,
                        "sku": i.sku,
                        "quantity": i.quantity,
                        "loaded_at": current(i.feed).loaded_at,
                    }
                    for i in items
                ],
            }
        )

    @server.tool(annotations=READ)
    def price_lookup(
        sku: str | None = None, upc: str | None = None, feed: str | None = None
    ) -> dict:
        """MSRP and MAP (and dealer cost, if enabled) at each distributor for one SKU or UPC."""
        items = find(sku, upc, feed)
        rows = []
        for i in items:
            r = {"feed": i.feed, "sku": i.sku, "msrp": i.msrp, "map": i.map, "quantity": i.quantity}
            if settings.show_cost:
                r["cost"] = i.cost
            rows.append(r)
        if settings.show_cost:
            rows.sort(key=lambda r: (r["cost"] is None, r["cost"] or 0))
        return mark({"found": bool(rows), "cost_shown": settings.show_cost, "by_feed": rows})

    @server.tool(annotations=READ)
    def diff_since_last(feed: str, limit: int = 100) -> dict:
        """What changed in one feed between its last two loads: new and dropped SKUs, stock
        changes (including back in stock), and price changes."""
        if feed not in configs:
            raise ToolError(f"Unknown feed {feed!r}.")
        new = current(feed)
        if not new:
            raise ToolError("This feed has not been loaded yet. Call load_feed.")
        prev_path = snap_path(feed).with_suffix(".prev.json")
        old = read_snapshot(prev_path) if prev_path.is_file() else None
        out = F.diff(old, new, v.bounded_int(limit, "limit", 1, 1000))
        if not settings.show_cost and "price_changes" in out:
            out["price_changes"] = [p for p in out["price_changes"] if p["field"] != "cost"]
            out["counts"]["price"] = len(out["price_changes"])
        return mark({"feed": feed, "loaded_at": new.loaded_at, **out})

    for name in preload:
        do_load(name)
    return server


def _seed_demo(server_settings: Settings) -> None:
    """Give the demo a "yesterday" load of one feed, so diff_since_last has something to show."""
    configs = F.load_config(server_settings.config_path)
    cfg = configs["example-wholesale"]
    old = F.parse(cfg, (DEMO_DIR / "history" / "example-wholesale.csv").read_bytes())
    yesterday = datetime.now(timezone.utc) - timedelta(days=1)
    snap = F.Snapshot("example-wholesale", yesterday.strftime("%Y-%m-%dT%H:%M:%SZ"), old)
    server_settings.state_dir.mkdir(parents=True, exist_ok=True)
    (server_settings.state_dir / "example-wholesale.json").write_text(snap.to_json())


def create(env: Mapping[str, str] | None = None) -> MCPServer:
    """Build the server from environment variables (demo mode if GUNSHOP_DEMO=1)."""
    env = os.environ if env is None else env
    if demo_enabled(env):
        settings = Settings.demo_settings(env)
        _seed_demo(settings)
        # Load today's files on top of yesterday's, the way a shop would each morning.
        return build_server(settings, env=env, preload=("example-wholesale", "sample-supply"))
    return build_server(Settings.from_env(env), env=env)


def check(env: Mapping[str, str]) -> list:
    demo = demo_enabled(env)
    out = env_checks(ENV, env, demo=demo)
    if demo:
        return out
    path = env_str("DISTRIBUTOR_FEED_CONFIG", None, env)
    if not path:
        return out
    p = Path(path).expanduser()
    if not p.is_file():
        out.append(
            Check(
                "error",
                f"DISTRIBUTOR_FEED_CONFIG: no file at {p}. Copy "
                "packages/distributor-feed/examples/feeds.json and edit it.",
            )
        )
        return out
    try:
        configs = F.load_config(p)
    except F.FeedError as exc:
        out.append(Check("error", str(exc)))
        return out
    for name, cfg in sorted(configs.items()):
        if F.is_local(cfg):
            src = Path(cfg.source[7:] if cfg.source.startswith("file://") else cfg.source)
            if src.is_file():
                out.append(Check("ok", f"feed {name}: local file found."))
            else:
                out.append(Check("error", f"feed {name}: no file at {src}."))
            continue
        scheme = cfg.source.split("://", 1)[0].lower()
        if scheme == "http":
            out.append(Check("error", f"feed {name}: plain http is refused; use https."))
            continue
        missing = [
            n for n in (cfg.username_env, cfg.password_env) if n and not env_str(n, None, env)
        ]
        if missing:
            out.append(
                Check(
                    "warn",
                    f"feed {name}: {', '.join(missing)} not set; the download "
                    "will try without a login.",
                )
            )
        else:
            out.append(Check("ok", f"feed {name}: {scheme} source configured (not contacted)."))
    state = Path(env_str("DISTRIBUTOR_FEED_STATE_DIR", None, env) or DEFAULT_STATE).expanduser()
    probe = state if state.exists() else state.parent
    if probe.exists() and not os.access(probe, os.W_OK):
        out.append(Check("error", f"Cannot write to {state}. Set DISTRIBUTOR_FEED_STATE_DIR."))
    if env_flag("DISTRIBUTOR_FEED_SHOW_COST", env):
        out.append(Check("warn", "Dealer cost is SHOWN. Keep this server away from customers."))
    else:
        out.append(Check("ok", "Dealer cost is hidden."))
    return out


SPEC = ServerSpec(
    name="distributor-feed",
    script="distributor-feed-mcp",
    summary="Search your distributors' inventory and price feeds.",
    env=ENV,
    create=create,
    check=check,
    smoke_tool="list_feeds",
    smoke_offline=True,
)


def main(argv: list | None = None) -> int:
    return serve("distributor-feed-mcp", create, argv, spec=SPEC)


if __name__ == "__main__":
    raise SystemExit(main())
