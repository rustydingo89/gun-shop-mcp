"""GunBroker.com MCP server (unofficial; not affiliated with GunBroker.com).

Built only from GunBroker's public REST API help (https://api.gunbroker.com/User/Help):

* Every request carries ``X-DevKey``. Calls about your own account or listings also carry
  ``X-AccessToken``, which comes from ``POST /Users/AccessToken`` with a username and
  password.
* Root URL ``https://api.gunbroker.com/v1/``. GunBroker also runs a sandbox at
  ``https://api.sandbox.gunbroker.com/v1/``, and this server uses the sandbox unless told
  otherwise.

Environment:

``GUNBROKER_DEV_KEY``       developer key (required)
``GUNBROKER_ENV``           ``sandbox`` (default) or ``production``
``GUNBROKER_USERNAME``      only for tools that need your account
``GUNBROKER_PASSWORD``      only for tools that need your account
``GUNBROKER_ALLOW_WRITES``  ``1`` to register listing-management tools (off by default)
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from gunshop_mcp_common import (
    ApiClient,
    ApiError,
    ConfigError,
    WritePreview,
    env_flag,
    env_str,
    preview_or_send,
    require_env,
    serve,
)

BASE_URLS = {
    "sandbox": "https://api.sandbox.gunbroker.com/v1",
    "production": "https://api.gunbroker.com/v1",
}
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
MAX_PAGE = 100
CONDITIONS = {"new": 1, "new old stock": 2, "used": 3}
# Fields edit_listing may change. Everything else on a live listing is left alone.
EDITABLE = {
    "buy_now_price": "BuyNowPrice",
    "fixed_price": "FixedPrice",
    "quantity": "Quantity",
    "description": "Description",
    "sku": "SKU",
    "upc": "UPC",
    "mfg_part_number": "MfgPartNumber",
    "can_offer": "CanOffer",
    "auto_accept_price": "AutoAcceptPrice",
    "auto_reject_price": "AutoRejectPrice",
}

INSTRUCTIONS = """Search GunBroker.com listings and read item details. Account tools (your
own listings) need the operator's GunBroker login in the environment. Listing-management
tools exist only if the operator enabled them; each returns a preview first, and sends only
when called again with confirm=true after the user approves."""


@dataclass
class Settings:
    dev_key: str
    environment: str = "sandbox"
    username: str | None = None
    password: str | None = None
    allow_writes: bool = False

    @property
    def base_url(self) -> str:
        return BASE_URLS[self.environment]

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        environment = (env_str("GUNBROKER_ENV", "sandbox", env) or "sandbox").lower()
        if environment not in BASE_URLS:
            raise ConfigError("GUNBROKER_ENV must be sandbox or production.")
        return cls(
            dev_key=require_env("GUNBROKER_DEV_KEY", env),
            environment=environment,
            username=env_str("GUNBROKER_USERNAME", None, env),
            password=env_str("GUNBROKER_PASSWORD", None, env),
            allow_writes=env_flag("GUNBROKER_ALLOW_WRITES", env),
        )


def _item_id(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ToolError("item_id must be a GunBroker item number.") from None
    if n <= 0:
        raise ToolError("item_id must be a GunBroker item number.")
    return n


def summarize(item: dict) -> dict:
    """The fields people actually compare, from an item or a search result row."""
    seller = item.get("seller") or item.get("Seller") or {}

    def pick(*names):
        for n in names:
            for key in (n, n[0].lower() + n[1:]):
                if key in item and item[key] is not None:
                    return item[key]
        return None

    return {
        "item_id": pick("ItemID"),
        "title": pick("Title"),
        "price": pick("Price"),
        "buy_now_price": pick("BuyNowPrice"),
        "current_bid": pick("CurrentBid"),
        "bids": pick("Bids"),
        "is_fixed_price": pick("IsFixedPrice"),
        "quantity": pick("Quantity"),
        "ending_date_utc": pick("EndingDate"),
        "seller": seller.get("username") or seller.get("Username"),
        "thumbnail_url": pick("ThumbnailURL"),
    }


def build_server(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> MCPServer:
    settings = settings or Settings.from_env()
    secrets = [s for s in (settings.dev_key, settings.password) if s]
    api = ApiClient(
        settings.base_url,
        headers={"X-DevKey": settings.dev_key},
        secrets=secrets,
        transport=transport,
    )
    token: dict = {}
    server = MCPServer("gunbroker", version="0.1.0", instructions=INSTRUCTIONS)

    async def access_token() -> str:
        if token.get("value"):
            return token["value"]
        if not (settings.username and settings.password):
            raise ToolError("This tool needs GUNBROKER_USERNAME and GUNBROKER_PASSWORD.")
        try:
            got = await api.request(
                "POST",
                "Users/AccessToken",
                json={"Username": settings.username, "Password": settings.password},
            )
        except ApiError as exc:
            raise ToolError(f"GunBroker login failed: {exc}") from None
        value = got.get("accessToken") or got.get("AccessToken")
        if not value:
            raise ToolError("GunBroker login returned no access token.")
        api._secrets.append(value)
        token["value"] = value
        return value

    async def get(path: str, params: dict | None = None, auth: bool = False) -> Any:
        headers = {"X-AccessToken": await access_token()} if auth else None
        try:
            return await api.get(path, params=params, headers=headers)
        except ApiError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=READ)
    async def search_listings(
        keywords: str | None = None,
        category_id: int | None = None,
        min_price: float | None = None,
        max_price: float | None = None,
        buy_now_only: bool = False,
        condition: str | None = None,
        upc: str | None = None,
        page_size: int = 25,
        page_index: int = 1,
    ) -> dict:
        """Search live GunBroker listings. condition: new, new old stock or used."""
        if not (keywords or category_id or upc):
            raise ToolError("Give keywords, a category_id or a UPC.")
        cond = None
        if condition:
            cond = CONDITIONS.get(condition.strip().lower())
            if cond is None:
                raise ToolError("condition must be new, new old stock or used.")
        data = await get(
            "Items",
            {
                "Keywords": keywords,
                "Categories": category_id,
                "MinPrice": min_price,
                "MaxPrice": max_price,
                "BuyNowOnly": "true" if buy_now_only else None,
                "Condition": cond,
                "UPC": upc,
                "PageSize": max(1, min(int(page_size), MAX_PAGE)),
                "PageIndex": max(1, int(page_index)),
            },
        )
        rows = data.get("results") or data.get("Results") or []
        return {
            "count": data.get("count", data.get("Count", len(rows))),
            "page_index": page_index,
            "results": [summarize(r) for r in rows],
        }

    @server.tool(annotations=READ)
    async def get_item(item_id: int, include_description: bool = False) -> dict:
        """Details for one listing. include_description adds the full description text."""
        data = await get(f"Items/{_item_id(item_id)}")
        out = summarize(data)
        for src, dst in (
            ("CategoryName", "category"),
            ("Condition", "condition"),
            ("SKU", "sku"),
            ("UPC", "upc"),
            ("SerialNumber", "serial_number"),
        ):
            for key in (src, src[0].lower() + src[1:]):
                if key in data:
                    out[dst] = data[key]
        if include_description:
            out["description"] = data.get("descriptionOnly") or data.get("DescriptionOnly")
        return out

    @server.tool(annotations=READ)
    async def list_my_listings(page_size: int = 25, page_index: int = 1) -> dict:
        """Your own items currently for sale (needs the account login)."""
        data = await get(
            "ItemsSelling",
            {"PageSize": max(1, min(int(page_size), MAX_PAGE)), "PageIndex": max(1, page_index)},
            auth=True,
        )
        rows = data.get("results") or data.get("Results") or []
        return {"count": data.get("count", len(rows)), "results": [summarize(r) for r in rows]}

    if settings.allow_writes:
        _register_writes(server, api, access_token)
    return server


def _register_writes(server: MCPServer, api: ApiClient, access_token) -> None:
    async def send(method: str, path: str, **kw) -> Any:
        headers = {"X-AccessToken": await access_token()}
        try:
            return await api.request(method, path, headers=headers, **kw)
        except ApiError as exc:
            raise ToolError(str(exc)) from None

    @server.tool(annotations=WRITE)
    async def edit_listing(item_id: int, changes: dict, confirm: bool = False) -> dict:
        """Change fields on one of your live listings. Preview unless confirm=true.

        changes keys: buy_now_price, fixed_price, quantity, description, sku, upc,
        mfg_part_number, can_offer, auto_accept_price, auto_reject_price.
        """
        unknown = sorted(set(changes) - set(EDITABLE))
        if unknown or not changes:
            raise ToolError("Allowed changes: " + ", ".join(sorted(EDITABLE)))
        body = {EDITABLE[k]: v for k, v in changes.items()}
        if body.get("CanOffer") and not {"AutoAcceptPrice", "AutoRejectPrice"} <= set(body):
            raise ToolError("can_offer=true also needs auto_accept_price and auto_reject_price.")
        path = f"Items/{_item_id(item_id)}"
        preview = WritePreview("edit listing", "PUT", "/" + path, body)
        return await preview_or_send(preview, confirm, lambda: send("PUT", path, json=body))

    @server.tool(annotations=WRITE)
    async def relist_item(item_id: int, confirm: bool = False) -> dict:
        """Relist one of your ended items. Preview unless confirm=true. Listing fees may apply."""
        path = f"Items/{_item_id(item_id)}/Relist"
        preview = WritePreview(
            "relist item", "POST", "/" + path, None, ["GunBroker may charge listing fees."]
        )
        return await preview_or_send(preview, confirm, lambda: send("POST", path))

    @server.tool(annotations=WRITE)
    async def create_listing(listing: dict, confirm: bool = False) -> dict:
        """List a new item (no pictures). Preview unless confirm=true. Listing fees may apply.

        listing is the GunBroker Items POST object, e.g. Title, CategoryID, Condition,
        Description, FixedPrice or StartingBid, Quantity, ListingDuration, and the shipping
        and payment fields your account requires. Get the field list from GunBroker's API help.
        """
        if (
            not isinstance(listing, dict)
            or not listing.get("Title")
            or not listing.get("CategoryID")
        ):
            raise ToolError("listing needs at least Title and CategoryID.")
        if re.search(r"(?i)<script", json.dumps(listing)):
            raise ToolError("Listing text may not contain scripts.")
        preview = WritePreview(
            "create listing", "POST", "/Items", listing, ["GunBroker may charge listing fees."]
        )
        files = {"data": ("listing.json", json.dumps(listing), "application/json")}
        return await preview_or_send(preview, confirm, lambda: send("POST", "Items", files=files))


def main(argv: list | None = None) -> int:
    return serve("gunbroker-mcp", build_server, argv)


if __name__ == "__main__":
    raise SystemExit(main())
