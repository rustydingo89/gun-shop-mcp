"""Distributor feed MCP server.

Environment:

``DISTRIBUTOR_FEED_CONFIG``     path to the feeds JSON (required)
``DISTRIBUTOR_FEED_STATE_DIR``  where snapshots are kept for diff_since_last
                                (default ``~/.cache/gun-shop-mcp/distributor-feed``)
``DISTRIBUTOR_FEED_SHOW_COST``  ``1`` to include dealer cost in results. Off by default so
                                a customer-facing assistant never sees it.
plus whatever ``username_env`` / ``password_env`` names the config uses.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from gunshop_mcp_common import env_flag, env_str, require_env, serve

from . import feeds as F

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
LOAD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
)

INSTRUCTIONS = """Search distributor inventory and price feeds the shop subscribes to.
Call load_feed first (or after the distributor posts a new file), then search_items,
check_stock and price_lookup. diff_since_last shows what changed between the last two loads.
Dealer cost is shown only if the operator enabled it; never share it with customers."""


@dataclass
class Settings:
    config_path: Path
    state_dir: Path
    show_cost: bool

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        state = env_str("DISTRIBUTOR_FEED_STATE_DIR", None, env)
        return cls(
            config_path=Path(require_env("DISTRIBUTOR_FEED_CONFIG", env)),
            state_dir=Path(state)
            if state
            else Path.home() / ".cache" / "gun-shop-mcp" / "distributor-feed",
            show_cost=env_flag("DISTRIBUTOR_FEED_SHOW_COST", env),
        )


def build_server(
    settings: Settings | None = None,
    *,
    env: Mapping[str, str] | None = None,
    http_transport: httpx.BaseTransport | None = None,
    ftp_factory=None,
) -> MCPServer:
    settings = settings or Settings.from_env()
    try:
        configs = F.load_config(settings.config_path)
    except F.FeedError as exc:
        from gunshop_mcp_common import ConfigError

        raise ConfigError(str(exc)) from None
    loaded: dict = {}
    server = MCPServer("distributor-feed", version="0.1.0", instructions=INSTRUCTIONS)

    def snap_path(name: str) -> Path:
        return settings.state_dir / f"{name}.json"

    def current(name: str) -> F.Snapshot | None:
        if name in loaded:
            return loaded[name]
        p = snap_path(name)
        if p.is_file():
            loaded[name] = F.Snapshot.from_json(p.read_text())
            return loaded[name]
        return None

    def pick(feed: str | None) -> list:
        if feed:
            if feed not in configs:
                raise ToolError(f"Unknown feed {feed!r}. Feeds: {', '.join(sorted(configs))}")
            names = [feed]
        else:
            names = sorted(configs)
        snaps = [s for s in (current(n) for n in names) if s]
        if not snaps:
            raise ToolError("No feed is loaded yet. Call load_feed first.")
        return snaps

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
        return {"feeds": out, "cost_shown": settings.show_cost}

    @server.tool(annotations=LOAD)
    def load_feed(feed: str) -> dict:
        """Download and parse one feed, keep the previous load for diff_since_last."""
        if feed not in configs:
            raise ToolError(f"Unknown feed {feed!r}. Feeds: {', '.join(sorted(configs))}")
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
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        path = snap_path(feed)
        if path.is_file():
            os.replace(path, path.with_suffix(".prev.json"))
        snap = F.Snapshot(feed, F.now_utc(), items)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(snap.to_json())
        os.replace(tmp, path)
        loaded[feed] = snap
        in_stock = sum(1 for i in items.values() if (i.quantity or 0) > 0)
        return {
            "feed": feed,
            "items": len(items),
            "in_stock": in_stock,
            "loaded_at": snap.loaded_at,
        }

    @server.tool(annotations=READ)
    def search_items(
        query: str,
        feed: str | None = None,
        in_stock_only: bool = False,
        limit: int = 25,
    ) -> dict:
        """Search loaded feeds by words in SKU, UPC, manufacturer, model, description or
        category. Every word must match."""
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
        limit = max(1, min(int(limit), 200))
        return {"total": len(hits), "results": [row(i) for i in hits[:limit]]}

    def find(sku: str | None, upc: str | None, feed: str | None) -> list:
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
        return {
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
        return {"found": bool(rows), "cost_shown": settings.show_cost, "by_feed": rows}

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
        old = F.Snapshot.from_json(prev_path.read_text()) if prev_path.is_file() else None
        out = F.diff(old, new, max(1, min(int(limit), 1000)))
        if not settings.show_cost and "price_changes" in out:
            out["price_changes"] = [p for p in out["price_changes"] if p["field"] != "cost"]
            out["counts"]["price"] = len(out["price_changes"])
        return {"feed": feed, "loaded_at": new.loaded_at, **out}

    return server


def main(argv: list | None = None) -> int:
    return serve("distributor-feed-mcp", build_server, argv)


if __name__ == "__main__":
    raise SystemExit(main())
