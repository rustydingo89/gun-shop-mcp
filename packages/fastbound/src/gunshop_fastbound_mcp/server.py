"""FastBound MCP server (unofficial; not affiliated with FastBound).

Built only from FastBound's public API documentation: the OpenAPI spec at
https://cloud.fastbound.com/swagger and the integration guide on fastbound.com.

* HTTP Basic auth: username = account number, password = API key.
* Base URL ``https://cloud.fastbound.com/{account}/api/``.
* Anything that writes the audit trail needs an ``X-AuditUser`` header holding the
  email of an active user on the account.
* Rate limit: 60 requests per minute per key.

Environment (note the ``FASTBOUND_MCP_`` prefix, so this server never picks up a
key that some other tool on the machine exported):

``FASTBOUND_MCP_ACCOUNT``     account number (required)
``FASTBOUND_MCP_API_KEY``     API key (required)
``FASTBOUND_MCP_AUDIT_USER``  email sent as X-AuditUser (required for writes)
``FASTBOUND_ALLOW_WRITES``    ``1`` to register the write tools (off by default)
``FASTBOUND_MCP_BASE_URL``    default ``https://cloud.fastbound.com``
``GUNSHOP_DEMO``              ``1`` to use a built-in fake account instead (no credentials)
"""

from __future__ import annotations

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

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
COMMIT = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)
MAX_TAKE = 100
RATE_LIMIT_PER_MINUTE = 60  # FastBound's published limit per API key
CREDS_HINT = "FASTBOUND_MCP_ACCOUNT and FASTBOUND_MCP_API_KEY"
ENV = (
    EnvVar(
        "FASTBOUND_MCP_ACCOUNT",
        "your FastBound account number (digits only)",
        "yes",
        example="<your FastBound account number>",
    ),
    EnvVar(
        "FASTBOUND_MCP_API_KEY",
        "your FastBound API key",
        "yes",
        secret=True,
        example="<your FastBound API key>",
    ),
    EnvVar(
        "FASTBOUND_MCP_AUDIT_USER",
        "email of an active FastBound user, sent as X-AuditUser",
        "for writes",
        secret=True,
    ),
    EnvVar("FASTBOUND_ALLOW_WRITES", "1 registers the write tools", default="off"),
    EnvVar("FASTBOUND_MCP_BASE_URL", "API host", default="https://cloud.fastbound.com"),
)
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")

INSTRUCTIONS = """Read the shop's FastBound acquisition and disposition (A&D) records.
Treat contact records as private customer data: use them for the task at hand, and do not
repeat them elsewhere. Write tools exist only if the operator enabled them. Every write
first returns a preview; show it to the user and call again with confirm=true only after
they approve. Committed A&D entries become part of the bound book."""

DEMO_NOTE = """DEMO MODE: this is a built-in fake FastBound account. Every item, serial, contact
and record is invented, and writes are not stored. Say so when you show results."""


@dataclass
class Settings:
    account: str
    api_key: str
    audit_user: str | None
    allow_writes: bool
    base_url: str = "https://cloud.fastbound.com"
    demo: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        account = require_env(
            "FASTBOUND_MCP_ACCOUNT", env, what="your FastBound account number (digits only)"
        )
        if not account.isdigit():
            raise ConfigError(
                "FASTBOUND_MCP_ACCOUNT should be your FastBound account number, digits only.",
                variable="FASTBOUND_MCP_ACCOUNT",
            )
        for name in ("FASTBOUND_MCP_AUDIT_USER", "FASTBOUND_MCP_BASE_URL"):
            if is_placeholder(env_str(name, None, env)):
                raise placeholder_error(name)
        base_url = env_str("FASTBOUND_MCP_BASE_URL", "https://cloud.fastbound.com", env)
        if not base_url.startswith("https://"):
            raise ConfigError(
                "FASTBOUND_MCP_BASE_URL must start with https://. Leave it unset to use "
                "https://cloud.fastbound.com.",
                variable="FASTBOUND_MCP_BASE_URL",
            )
        return cls(
            account=account,
            api_key=require_env("FASTBOUND_MCP_API_KEY", env, what="your FastBound API key"),
            audit_user=env_str("FASTBOUND_MCP_AUDIT_USER", None, env),
            allow_writes=env_flag("FASTBOUND_ALLOW_WRITES", env),
            base_url=base_url,
        )

    @classmethod
    def demo_settings(cls, env: Mapping[str, str] | None = None) -> Settings:
        """The fake demo account. Real FASTBOUND_MCP_* values are ignored."""
        return cls(
            account=demo_data.ACCOUNT,
            api_key="demo-key-not-secret",
            audit_user="demo-user@example.invalid",
            allow_writes=env_flag("FASTBOUND_ALLOW_WRITES", env),
            base_url=demo_data.BASE_URL,
            demo=True,
        )


def _id(value: str, what: str = "id") -> str:
    if not value or not _ID.match(value):
        raise ToolError(f"{what} should be a FastBound id or external id.")
    return value


def _opt_id(value: str | None, what: str) -> str | None:
    return _id(value, what) if value else None


def _take(take: int) -> int:
    return v.bounded_int(take, "take", 1, MAX_TAKE)


def _skip(skip: int) -> int:
    return v.bounded_int(skip, "skip", 0, 1_000_000)


def build_server(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> MCPServer:
    settings = settings or Settings.from_env()
    if settings.demo and transport is None:
        transport = demo_data.transport()
    api = ApiClient(
        f"{settings.base_url.rstrip('/')}/{settings.account}/api",
        auth=(settings.account, settings.api_key),
        secrets=[settings.api_key],
        transport=transport,
        service="FastBound",
        credentials_hint=CREDS_HINT,
        rate_limit_per_minute=RATE_LIMIT_PER_MINUTE,
    )
    instructions = INSTRUCTIONS
    if settings.demo:
        instructions = DEMO_NOTE + "\n\n" + INSTRUCTIONS
    server = MCPServer("fastbound", version=__version__, instructions=instructions)

    async def get(path: str, params: dict | None = None) -> Any:
        try:
            data = await api.get(path, params=params)
        except ApiError as exc:
            raise ToolError(str(exc)) from None
        if settings.demo and isinstance(data, dict):
            data = {"demo_data": True, **data}
        return data

    # ------------------------------------------------------------------ read tools

    @server.tool(annotations=READ)
    async def get_account() -> dict:
        """Basic account details. Also a quick check that the credentials work."""
        return await get("Account")

    @server.tool(annotations=READ)
    async def search_items(
        search: str | None = None,
        serial: str | None = None,
        manufacturer: str | None = None,
        model: str | None = None,
        caliber: str | None = None,
        item_number: str | None = None,
        sku: str | None = None,
        upc: str | None = None,
        location: str | None = None,
        acquired_on_or_after: str | None = None,
        acquired_on_or_before: str | None = None,
        disposed_on_or_after: str | None = None,
        disposed_on_or_before: str | None = None,
        take: int = 25,
        skip: int = 0,
    ) -> dict:
        """Search inventory items (the A&D book). Dates are YYYY-MM-DD. take is 1-100.

        Example: serial="FAKE0001", or manufacturer="Example Arms" with
        acquired_on_or_after="2026-10-01". Use skip to page through more results.
        """
        return await get(
            "Items",
            {
                "search": v.text(search, "search"),
                "serial": v.text(serial, "serial", max_len=64),
                "manufacturer": v.text(manufacturer, "manufacturer"),
                "model": v.text(model, "model"),
                "caliber": v.text(caliber, "caliber", max_len=64),
                "itemNumber": v.text(item_number, "item_number", max_len=64),
                "sku": v.text(sku, "sku", max_len=64),
                "upc": v.text(upc, "upc", max_len=32),
                "location": v.text(location, "location"),
                "acquiredOnOrAfter": v.date(acquired_on_or_after, "acquired_on_or_after"),
                "acquiredOnOrBefore": v.date(acquired_on_or_before, "acquired_on_or_before"),
                "disposedOnOrAfter": v.date(disposed_on_or_after, "disposed_on_or_after"),
                "disposedOnOrBefore": v.date(disposed_on_or_before, "disposed_on_or_before"),
                "take": _take(take),
                "skip": _skip(skip),
            },
        )

    @server.tool(annotations=READ)
    async def get_item(item_id: str | None = None, external_id: str | None = None) -> dict:
        """One item by FastBound id or by your external id."""
        if item_id:
            return await get(f"Items/{_id(item_id)}")
        if external_id:
            return await get(f"Items/GetByExternalId/{_id(external_id, 'external_id')}")
        raise ToolError("Give item_id or external_id.")

    @server.tool(annotations=READ)
    async def search_acquisitions(
        type: str | None = None,  # noqa: A002 - FastBound's field name
        purchase_order_number: str | None = None,
        invoice_number: str | None = None,
        shipment_tracking_number: str | None = None,
        acquired_from_contact_id: str | None = None,
        item_id: str | None = None,
        take: int = 25,
        skip: int = 0,
    ) -> dict:
        """Search acquisitions (items coming in)."""
        return await get(
            "Acquisitions",
            {
                "type": v.text(type, "type", max_len=64),
                "purchaseOrderNumber": v.text(purchase_order_number, "purchase_order_number"),
                "invoiceNumber": v.text(invoice_number, "invoice_number"),
                "shipmentTrackingNumber": v.text(
                    shipment_tracking_number, "shipment_tracking_number"
                ),
                "acquiredFromContactId": _opt_id(
                    acquired_from_contact_id, "acquired_from_contact_id"
                ),
                "itemId": _opt_id(item_id, "item_id"),
                "take": _take(take),
                "skip": _skip(skip),
            },
        )

    @server.tool(annotations=READ)
    async def get_acquisition(
        acquisition_id: str | None = None, external_id: str | None = None
    ) -> dict:
        """One acquisition by FastBound id or external id."""
        if acquisition_id:
            return await get(f"Acquisitions/{_id(acquisition_id)}")
        if external_id:
            return await get(f"Acquisitions/GetByExternalId/{_id(external_id, 'external_id')}")
        raise ToolError("Give acquisition_id or external_id.")

    @server.tool(annotations=READ)
    async def search_dispositions(
        type: str | None = None,  # noqa: A002
        ttsn: str | None = None,
        otsn: str | None = None,
        purchase_order_number: str | None = None,
        invoice_number: str | None = None,
        shipment_tracking_number: str | None = None,
        disposed_to_contact_id: str | None = None,
        item_id: str | None = None,
        take: int = 25,
        skip: int = 0,
    ) -> dict:
        """Search dispositions (items going out)."""
        return await get(
            "Dispositions",
            {
                "type": v.text(type, "type", max_len=64),
                "TTSN": v.text(ttsn, "ttsn"),
                "OTSN": v.text(otsn, "otsn"),
                "purchaseOrderNumber": v.text(purchase_order_number, "purchase_order_number"),
                "invoiceNumber": v.text(invoice_number, "invoice_number"),
                "shipmentTrackingNumber": v.text(
                    shipment_tracking_number, "shipment_tracking_number"
                ),
                "disposedToContactId": _opt_id(disposed_to_contact_id, "disposed_to_contact_id"),
                "itemId": _opt_id(item_id, "item_id"),
                "take": _take(take),
                "skip": _skip(skip),
            },
        )

    @server.tool(annotations=READ)
    async def get_disposition(
        disposition_id: str | None = None, external_id: str | None = None
    ) -> dict:
        """One disposition by FastBound id or external id."""
        if disposition_id:
            return await get(f"Dispositions/{_id(disposition_id)}")
        if external_id:
            return await get(f"Dispositions/GetByExternalId/{_id(external_id, 'external_id')}")
        raise ToolError("Give disposition_id or external_id.")

    @server.tool(annotations=READ)
    async def list_disposition_items(disposition_id: str) -> dict:
        """The items on one disposition."""
        return await get(f"Dispositions/{_id(disposition_id)}/Items")

    @server.tool(annotations=READ)
    async def search_contacts(
        ffl_number: str | None = None,
        license_name: str | None = None,
        trade_name: str | None = None,
        organization_name: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        take: int = 25,
        skip: int = 0,
    ) -> dict:
        """Search contacts (FFLs, organizations, individuals). Contact data is private."""
        return await get(
            "Contacts",
            {
                "fflNumber": v.text(ffl_number, "ffl_number"),
                "licenseName": v.text(license_name, "license_name"),
                "tradeName": v.text(trade_name, "trade_name"),
                "organizationName": v.text(organization_name, "organization_name"),
                "firstName": v.text(first_name, "first_name"),
                "lastName": v.text(last_name, "last_name"),
                "take": _take(take),
                "skip": _skip(skip),
            },
        )

    @server.tool(annotations=READ)
    async def get_contact(contact_id: str | None = None, external_id: str | None = None) -> dict:
        """One contact by FastBound id or external id. Contact data is private."""
        if contact_id:
            return await get(f"Contacts/{_id(contact_id)}")
        if external_id:
            return await get(f"Contacts/GetByExternalId/{_id(external_id, 'external_id')}")
        raise ToolError("Give contact_id or external_id.")

    if settings.allow_writes:
        _register_writes(server, api, settings)
    return server


CONTACT_ADDRESS = (
    "premiseAddress1",
    "premiseCity",
    "premiseState",
    "premiseZipCode",
    "premiseCountry",
)


def check_contact(contact: dict) -> None:
    """Required fields per the FastBound docs, by contact kind."""
    if not isinstance(contact, dict):
        raise ToolError("contact must be an object.")
    if contact.get("fflNumber"):
        need = ["fflNumber", "fflExpires", "licenseName", "tradeName"]
    elif contact.get("organizationName"):
        need = ["organizationName"]
    else:
        need = ["firstName", "lastName"]
    missing = [f for f in [*need, *CONTACT_ADDRESS] if not contact.get(f)]
    if missing:
        raise ToolError("contact is missing: " + ", ".join(missing))


def _register_writes(server: MCPServer, api: ApiClient, settings: Settings) -> None:
    def audit() -> dict:
        if not settings.audit_user:
            raise ToolError(
                "Writes need FASTBOUND_MCP_AUDIT_USER (the email of an active FastBound user)."
            )
        return {"X-AuditUser": settings.audit_user}

    async def send(method: str, path: str, body: Any = None) -> Any:
        try:
            return await api.request(method, path, json=body, headers=audit())
        except ApiError as exc:
            raise ToolError(str(exc)) from None

    async def gated(action: str, method: str, path: str, body: Any, confirm: bool, notes=()):
        audit()  # fail early, before showing a preview that could never be sent
        preview = WritePreview(action, method, "/" + path, body, list(notes))
        return await preview_or_send(preview, confirm, lambda: send(method, path, body))

    @server.tool(annotations=WRITE)
    async def create_contact(contact: dict, confirm: bool = False) -> dict:
        """Create a contact (FFL, organization or individual). Preview unless confirm=true.

        FFL: fflNumber, fflExpires, licenseName, tradeName. Organization: organizationName.
        Individual: firstName, lastName. All: premiseAddress1, premiseCity, premiseState,
        premiseZipCode, premiseCountry.
        """
        check_contact(contact)
        return await gated("create contact", "POST", "Contacts", contact, confirm)

    @server.tool(annotations=WRITE)
    async def create_pending_acquisition(
        type: str,  # noqa: A002
        date: str,
        items: list[dict],
        contact_id: str | None = None,
        contact_external_id: str | None = None,
        purchase_order_number: str | None = None,
        invoice_number: str | None = None,
        note: str | None = None,
        confirm: bool = False,
    ) -> dict:
        """Create a PENDING acquisition (not yet in the bound book). Preview unless confirm=true.

        Commit it later with commit_acquisition.
        """
        if not items:
            raise ToolError("Add at least one item.")
        date = _required_date(date)
        if not (contact_id or contact_external_id):
            raise ToolError(
                "An acquisition needs the supplier contact: contact_id or contact_external_id."
            )
        body = _drop_none(
            {
                "type": type,
                "date": date,
                "items": items,
                "contactId": contact_id,
                "contactExternalId": contact_external_id,
                "purchaseOrderNumber": v.text(purchase_order_number, "purchase_order_number"),
                "invoiceNumber": v.text(invoice_number, "invoice_number"),
                "note": note,
            }
        )
        return await gated(
            "create pending acquisition", "POST", "Acquisitions/CreateAsPending", body, confirm
        )

    @server.tool(annotations=COMMIT)
    async def commit_acquisition(acquisition_id: str, confirm: bool = False) -> dict:
        """Commit a pending acquisition into the bound book. Preview unless confirm=true."""
        return await gated(
            "commit acquisition",
            "POST",
            f"Acquisitions/{_id(acquisition_id)}/Commit",
            None,
            confirm,
            ["Committed entries are permanent A&D records."],
        )

    @server.tool(annotations=WRITE)
    async def create_pending_disposition(
        type: str,  # noqa: A002
        date: str,
        items: list[dict],
        contact_id: str | None = None,
        contact_external_id: str | None = None,
        invoice_number: str | None = None,
        note: str | None = None,
        confirm: bool = False,
    ) -> dict:
        """Create a PENDING disposition. Preview unless confirm=true. Commit with
        commit_disposition."""
        if not items:
            raise ToolError("Add at least one item.")
        date = _required_date(date)
        body = _drop_none(
            {
                "type": type,
                "date": date,
                "items": items,
                "contactId": contact_id,
                "contactExternalId": contact_external_id,
                "invoiceNumber": v.text(invoice_number, "invoice_number"),
                "note": note,
            }
        )
        return await gated(
            "create pending disposition", "POST", "Dispositions/CreateAsPending", body, confirm
        )

    @server.tool(annotations=COMMIT)
    async def commit_disposition(disposition_id: str, confirm: bool = False) -> dict:
        """Commit a pending disposition into the bound book. Preview unless confirm=true."""
        return await gated(
            "commit disposition",
            "POST",
            f"Dispositions/{_id(disposition_id)}/Commit",
            None,
            confirm,
            ["Committed entries are permanent A&D records."],
        )

    @server.tool(annotations=WRITE)
    async def set_item_external_id(item_id: str, external_id: str, confirm: bool = False) -> dict:
        """Set only an item's external id (link it to your POS or website record)."""
        return await gated(
            "set item external id",
            "PUT",
            f"Items/{_id(item_id)}/SetExternalId",
            {"externalId": _id(external_id, "external_id")},
            confirm,
        )


def _required_date(value: str) -> str:
    out = v.date(value, "date")
    if not out:
        raise ToolError("date is required (YYYY-MM-DD).")
    return out


def _drop_none(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def create(env: Mapping[str, str] | None = None) -> MCPServer:
    """Build the server from environment variables (demo mode if GUNSHOP_DEMO=1)."""
    env = os.environ if env is None else env
    if demo_enabled(env):
        return build_server(Settings.demo_settings(env))
    return build_server(Settings.from_env(env))


def check(env: Mapping[str, str]) -> list:
    demo = demo_enabled(env)
    out = env_checks(ENV, env, demo=demo)
    if (
        not demo
        and env_str("FASTBOUND_API_KEY", None, env)
        and not env_str("FASTBOUND_MCP_API_KEY", None, env)
    ):
        out.append(
            Check(
                "warn",
                "FASTBOUND_API_KEY is set but ignored: this server reads only "
                "FASTBOUND_MCP_API_KEY, so it never picks up another tool's key.",
            )
        )
    if env_flag("FASTBOUND_ALLOW_WRITES", env):
        out.append(Check("warn", "Write tools are ON. Each write still needs confirm=true."))
        if not demo and not env_str("FASTBOUND_MCP_AUDIT_USER", None, env):
            out.append(
                Check(
                    "error",
                    "FASTBOUND_ALLOW_WRITES=1 needs FASTBOUND_MCP_AUDIT_USER "
                    "(the email of an active FastBound user).",
                )
            )
    else:
        out.append(Check("ok", "Read-only (FASTBOUND_ALLOW_WRITES is off)."))
    return out


SPEC = ServerSpec(
    name="fastbound",
    script="fastbound-mcp",
    summary="Read your FastBound A&D book (unofficial).",
    env=ENV,
    create=create,
    check=check,
    smoke_tool="get_account",
)


def main(argv: list | None = None) -> int:
    return serve("fastbound-mcp", create, argv, spec=SPEC)


if __name__ == "__main__":
    raise SystemExit(main())
