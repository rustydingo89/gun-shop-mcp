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
"""

from __future__ import annotations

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

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True)
COMMIT = ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=True)
MAX_TAKE = 100
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")

INSTRUCTIONS = """Read the shop's FastBound acquisition and disposition (A&D) records.
Treat contact records as private customer data: use them for the task at hand, and do not
repeat them elsewhere. Write tools exist only if the operator enabled them. Every write
first returns a preview; show it to the user and call again with confirm=true only after
they approve. Committed A&D entries become part of the bound book."""


@dataclass
class Settings:
    account: str
    api_key: str
    audit_user: str | None
    allow_writes: bool
    base_url: str = "https://cloud.fastbound.com"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        account = require_env("FASTBOUND_MCP_ACCOUNT", env)
        if not account.isdigit():
            raise ConfigError("FASTBOUND_MCP_ACCOUNT should be the numeric account number.")
        return cls(
            account=account,
            api_key=require_env("FASTBOUND_MCP_API_KEY", env),
            audit_user=env_str("FASTBOUND_MCP_AUDIT_USER", None, env),
            allow_writes=env_flag("FASTBOUND_ALLOW_WRITES", env),
            base_url=env_str("FASTBOUND_MCP_BASE_URL", "https://cloud.fastbound.com", env),
        )


def _id(value: str, what: str = "id") -> str:
    if not value or not _ID.match(value):
        raise ToolError(f"{what} should be a FastBound id or external id.")
    return value


def _take(take: int) -> int:
    return max(1, min(int(take), MAX_TAKE))


def build_server(
    settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None
) -> MCPServer:
    settings = settings or Settings.from_env()
    api = ApiClient(
        f"{settings.base_url.rstrip('/')}/{settings.account}/api",
        auth=(settings.account, settings.api_key),
        secrets=[settings.api_key],
        transport=transport,
    )
    server = MCPServer("fastbound", version="0.1.0", instructions=INSTRUCTIONS)

    async def get(path: str, params: dict | None = None) -> Any:
        try:
            return await api.get(path, params=params)
        except ApiError as exc:
            raise ToolError(str(exc)) from None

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
        """Search inventory items (the A&D book). Dates are YYYY-MM-DD. take is 1-100."""
        return await get(
            "Items",
            {
                "search": search,
                "serial": serial,
                "manufacturer": manufacturer,
                "model": model,
                "caliber": caliber,
                "itemNumber": item_number,
                "sku": sku,
                "upc": upc,
                "location": location,
                "acquiredOnOrAfter": acquired_on_or_after,
                "acquiredOnOrBefore": acquired_on_or_before,
                "disposedOnOrAfter": disposed_on_or_after,
                "disposedOnOrBefore": disposed_on_or_before,
                "take": _take(take),
                "skip": max(0, int(skip)),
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
                "type": type,
                "purchaseOrderNumber": purchase_order_number,
                "invoiceNumber": invoice_number,
                "shipmentTrackingNumber": shipment_tracking_number,
                "acquiredFromContactId": acquired_from_contact_id,
                "itemId": item_id,
                "take": _take(take),
                "skip": max(0, int(skip)),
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
                "type": type,
                "TTSN": ttsn,
                "OTSN": otsn,
                "purchaseOrderNumber": purchase_order_number,
                "invoiceNumber": invoice_number,
                "shipmentTrackingNumber": shipment_tracking_number,
                "disposedToContactId": disposed_to_contact_id,
                "itemId": item_id,
                "take": _take(take),
                "skip": max(0, int(skip)),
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
                "fflNumber": ffl_number,
                "licenseName": license_name,
                "tradeName": trade_name,
                "organizationName": organization_name,
                "firstName": first_name,
                "lastName": last_name,
                "take": _take(take),
                "skip": max(0, int(skip)),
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
                "purchaseOrderNumber": purchase_order_number,
                "invoiceNumber": invoice_number,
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
        body = _drop_none(
            {
                "type": type,
                "date": date,
                "items": items,
                "contactId": contact_id,
                "contactExternalId": contact_external_id,
                "invoiceNumber": invoice_number,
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


def _drop_none(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def main(argv: list | None = None) -> int:
    return serve("fastbound-mcp", build_server, argv)


if __name__ == "__main__":
    raise SystemExit(main())
