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
``GUNSHOP_DEMO``            ``1`` to use built-in fake listings instead (no credentials)
"""

from __future__ import annotations

import json
import os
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
    Check,
    ConfigError,
    EnvVar,
    ServerSpec,
    WritePreview,
    __version__,
    demo_enabled,
    env_flag,
    env_str,
    is_placeholder,
    preview_or_send,
    require_env,
    serve,
)
from gunshop_mcp_common import validate as v
from gunshop_mcp_common.config import placeholder_error
from gunshop_mcp_common.doctor import env_checks

from . import demo as demo_data

BASE_URLS = {
    "sandbox": "https://api.sandbox.gunbroker.com/v1",
    "production": "https://api.gunbroker.com/v1",
}
READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
MAX_PAGE = 100
ENV = (
    EnvVar(
        "GUNBROKER_DEV_KEY",
        "your GunBroker developer key",
        "yes",
        secret=True,
        example="<your GunBroker developer key>",
    ),
    EnvVar("GUNBROKER_ENV", "sandbox or production", default="sandbox"),
    EnvVar("GUNBROKER_USERNAME", "GunBroker username", "for your own listings", secret=True),
    EnvVar("GUNBROKER_PASSWORD", "GunBroker password", "for your own listings", secret=True),
    EnvVar("GUNBROKER_ALLOW_WRITES", "1 registers the listing-management tools", default="off"),
)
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

DEMO_NOTE = """DEMO MODE: these are built-in fake GunBroker listings. Every listing, seller and
price is invented, and writes are not stored. Say so when you show results."""


@dataclass
class Settings:
    dev_key: str
    environment: str = "sandbox"
    username: str | None = None
    password: str | None = None
    allow_writes: bool = False
    demo: bool = False

    @property
    def base_url(self) -> str:
        return demo_data.BASE_URL if self.demo else BASE_URLS[self.environment]

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        environment = (env_str("GUNBROKER_ENV", "sandbox", env) or "sandbox").lower()
        if environment not in BASE_URLS:
            raise ConfigError(
                "GUNBROKER_ENV must be sandbox or production (leave it unset for sandbox).",
                variable="GUNBROKER_ENV",
            )
        for name in ("GUNBROKER_USERNAME", "GUNBROKER_PASSWORD"):
            if is_placeholder(env_str(name, None, env)):
                raise placeholder_error(name)
        return cls(
            dev_key=require_env(
                "GUNBROKER_DEV_KEY",
                env,
                what="your GunBroker developer key (request one from GunBroker's API program)",
            ),
            environment=environment,
            username=env_str("GUNBROKER_USERNAME", None, env),
            password=env_str("GUNBROKER_PASSWORD", None, env),
            allow_writes=env_flag("GUNBROKER_ALLOW_WRITES", env),
        )

    @classmethod
    def demo_settings(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Fake listings and a fake seller login. Real GUNBROKER_* values are ignored."""
        return cls(
            dev_key="demo-devkey-not-secret",
            environment="sandbox",
            username=demo_data.DEMO_USER,
            password="demo-password-not-secret",  # noqa: S106 - fake, demo only
            allow_writes=env_flag("GUNBROKER_ALLOW_WRITES", env),
            demo=True,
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


def _mark(out: dict, data: Any) -> dict:
    if isinstance(data, dict) and data.get("demo_data"):
        return {"demo_data": True, **out}
    return out


def build_server(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> MCPServer:
    settings = settings or Settings.from_env()
    if settings.demo and transport is None:
        transport = demo_data.transport()
    secrets = [s for s in (settings.dev_key, settings.password) if s]
    api = ApiClient(
        settings.base_url,
        headers={"X-DevKey": settings.dev_key},
        secrets=secrets,
        transport=transport,
        service="GunBroker",
        credentials_hint="GUNBROKER_DEV_KEY (and GUNBROKER_ENV: sandbox keys do not work in "
        "production)",
    )
    token: dict = {}
    instructions = DEMO_NOTE + "\n\n" + INSTRUCTIONS if settings.demo else INSTRUCTIONS
    server = MCPServer("gunbroker", version=__version__, instructions=instructions)

    async def access_token() -> str:
        if token.get("value"):
            return token["value"]
        if not (settings.username and settings.password):
            raise ToolError(
                "This tool works on your own GunBroker account, so it needs GUNBROKER_USERNAME "
                'and GUNBROKER_PASSWORD. Add both to the "env" block for this server in '
                "your MCP client config, then restart the client."
            )
        try:
            got = await api.request(
                "POST",
                "Users/AccessToken",
                json={"Username": settings.username, "Password": settings.password},
            )
        except ApiError as exc:
            raise ToolError(
                f"GunBroker login failed: {exc} Check GUNBROKER_USERNAME and GUNBROKER_PASSWORD."
            ) from None
        value = got.get("accessToken") or got.get("AccessToken")
        if not value:
            raise ToolError("GunBroker login returned no access token.")
        api.add_secret(value)
        token["value"] = value
        return value

    async def get(path: str, params: dict | None = None, auth: bool = False) -> Any:
        headers = {"X-AccessToken": await access_token()} if auth else None
        try:
            data = await api.get(path, params=params, headers=headers)
        except ApiError as exc:
            if auth and exc.status == 401 and token.pop("value", None):
                # The access token expired: log in again once.
                return await get(path, params, auth)
            raise ToolError(str(exc)) from None
        if settings.demo and isinstance(data, dict):
            data = {"demo_data": True, **data}
        return data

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
        """Search live GunBroker listings. condition: new, new old stock or used.

        Example: keywords="Example Arms Demo 1", buy_now_only=true, max_price=250.
        Prices are in US dollars. page_size is 1-100; page_index starts at 1.
        """
        keywords = v.text(keywords, "keywords")
        upc = v.text(upc, "upc", max_len=20)
        min_price = v.money(min_price, "min_price")
        max_price = v.money(max_price, "max_price")
        if min_price is not None and max_price is not None and min_price > max_price:
            raise ToolError("min_price is more than max_price.")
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
                "PageSize": v.bounded_int(page_size, "page_size", 1, MAX_PAGE),
                "PageIndex": v.bounded_int(page_index, "page_index", 1, 10_000),
            },
        )
        rows = data.get("results") or data.get("Results") or []
        out = {
            "count": data.get("count", data.get("Count", len(rows))),
            "page_index": page_index,
            "results": [summarize(r) for r in rows],
        }
        return _mark(out, data)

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
        return _mark(out, data)

    @server.tool(annotations=READ)
    async def list_my_listings(page_size: int = 25, page_index: int = 1) -> dict:
        """Your own items currently for sale (needs the account login)."""
        data = await get(
            "ItemsSelling",
            {
                "PageSize": v.bounded_int(page_size, "page_size", 1, MAX_PAGE),
                "PageIndex": v.bounded_int(page_index, "page_index", 1, 10_000),
            },
            auth=True,
        )
        rows = data.get("results") or data.get("Results") or []
        out = {"count": data.get("count", len(rows)), "results": [summarize(r) for r in rows]}
        return _mark(out, data)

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


def create(env: Mapping[str, str] | None = None) -> MCPServer:
    """Build the server from environment variables (demo mode if GUNSHOP_DEMO=1)."""
    env = os.environ if env is None else env
    if demo_enabled(env):
        return build_server(Settings.demo_settings(env))
    return build_server(Settings.from_env(env))


def check(env: Mapping[str, str]) -> list:
    demo = demo_enabled(env)
    out = env_checks(ENV, env, demo=demo)
    if demo:
        return out
    target = (env_str("GUNBROKER_ENV", "sandbox", env) or "sandbox").lower()
    if target == "production":
        out.append(Check("warn", "GUNBROKER_ENV=production: tools act on the real GunBroker.com."))
    elif target == "sandbox":
        out.append(Check("ok", "Using GunBroker's sandbox (safe to experiment)."))
    user = env_str("GUNBROKER_USERNAME", None, env)
    pw = env_str("GUNBROKER_PASSWORD", None, env)
    if bool(user) != bool(pw):
        out.append(
            Check("error", "Set both GUNBROKER_USERNAME and GUNBROKER_PASSWORD, or neither.")
        )
    if env_flag("GUNBROKER_ALLOW_WRITES", env):
        out.append(Check("warn", "Listing-management tools are ON. Each still needs confirm=true."))
        if not (user and pw):
            out.append(
                Check(
                    "error",
                    "GUNBROKER_ALLOW_WRITES=1 needs GUNBROKER_USERNAME and GUNBROKER_PASSWORD.",
                )
            )
    return out


SPEC = ServerSpec(
    name="gunbroker",
    script="gunbroker-mcp",
    summary="Search GunBroker.com listings; manage your own (unofficial).",
    env=ENV,
    create=create,
    check=check,
    smoke_tool="search_listings",
    smoke_args={"keywords": "Demo 1", "page_size": 5},
)


def main(argv: list | None = None) -> int:
    return serve("gunbroker-mcp", create, argv, spec=SPEC)


if __name__ == "__main__":
    raise SystemExit(main())
