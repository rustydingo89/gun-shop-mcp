"""All FastBound traffic here goes to an httpx.MockTransport. Every id, name and number is
invented. Settings are built from explicit dicts, never from the real environment."""

import base64
import json

import httpx
import pytest

from gunshop_fastbound_mcp.server import Settings, build_server, check_contact
from gunshop_mcp_common import ConfigError
from gunshop_mcp_common.testing import call, error_text, payload, tool_names

FAKE_ENV = {
    "FASTBOUND_MCP_ACCOUNT": "00000",
    "FASTBOUND_MCP_API_KEY": "fake-key-for-tests",
    "FASTBOUND_MCP_AUDIT_USER": "audit@example.invalid",
}
ITEMS = {
    "items": [
        {
            "id": "11111111-0000-0000-0000-000000000001",
            "manufacturer": "Example Arms",
            "model": "Demo 1",
            "serial": "FAKE0001",
            "type": "Pistol",
            "caliber": "9mm",
        },
    ],
    "records": 1,
}
READ_TOOLS = {
    "get_account",
    "search_items",
    "get_item",
    "search_acquisitions",
    "get_acquisition",
    "search_dispositions",
    "get_disposition",
    "list_disposition_items",
    "search_contacts",
    "get_contact",
}
WRITE_TOOLS = {
    "create_contact",
    "create_pending_acquisition",
    "commit_acquisition",
    "create_pending_disposition",
    "commit_disposition",
    "set_item_external_id",
}


class Recorder:
    def __init__(self):
        self.requests = []

    def __call__(self, request: httpx.Request):
        self.requests.append(request)
        path = request.url.path
        if path.endswith("/api/Items") and request.method == "GET":
            return httpx.Response(200, json=ITEMS)
        if path.endswith("/api/Account"):
            return httpx.Response(200, json={"accountNumber": 0, "licenseName": "DEMO SHOP"})
        if "Commit" in path:
            return httpx.Response(204)
        if request.method in ("POST", "PUT"):
            return httpx.Response(200, json={"id": "22222222-0000-0000-0000-000000000002"})
        if path.endswith("/Items/missing"):
            return httpx.Response(404, json={"message": "not found fake-key-for-tests"})
        return httpx.Response(200, json={"ok": True, "path": path})


def make(env=None, writes=False):
    env = dict(FAKE_ENV, **(env or {}))
    if writes:
        env["FASTBOUND_ALLOW_WRITES"] = "1"
    rec = Recorder()
    return build_server(Settings.from_env(env), transport=httpx.MockTransport(rec)), rec


def test_settings_need_explicit_prefixed_vars():
    with pytest.raises(ConfigError, match="FASTBOUND_MCP_ACCOUNT"):
        Settings.from_env({})
    # A generic FASTBOUND_API_KEY is deliberately ignored.
    with pytest.raises(ConfigError, match="FASTBOUND_MCP_API_KEY"):
        Settings.from_env({"FASTBOUND_MCP_ACCOUNT": "00000", "FASTBOUND_API_KEY": "x"})
    with pytest.raises(ConfigError, match="digits only"):
        Settings.from_env({**FAKE_ENV, "FASTBOUND_MCP_ACCOUNT": "abc"})
    assert Settings.from_env(FAKE_ENV).allow_writes is False


async def test_read_only_by_default():
    server, _ = make()
    names = await tool_names(server)
    assert set(names) == READ_TOOLS
    assert all(t.annotations.read_only_hint for t in names.values())


async def test_write_tools_only_with_flag():
    server, _ = make(writes=True)
    assert set(await tool_names(server)) == READ_TOOLS | WRITE_TOOLS


async def test_search_items_sends_auth_and_filters():
    server, rec = make()
    r = await call(server, "search_items", {"manufacturer": "Example Arms", "take": 500})
    assert payload(r)["records"] == 1
    req = rec.requests[0]
    assert req.url.path == "/00000/api/Items"
    assert req.url.params["manufacturer"] == "Example Arms"
    assert req.url.params["take"] == "100"  # capped
    assert "serial" not in req.url.params  # empty filters are not sent
    expected = base64.b64encode(b"00000:fake-key-for-tests").decode()
    assert req.headers["authorization"] == f"Basic {expected}"
    assert "x-audituser" not in req.headers  # reads do not need it


async def test_get_by_external_id_and_validation():
    server, rec = make()
    await call(server, "get_item", {"external_id": "POS-123"})
    assert rec.requests[-1].url.path == "/00000/api/Items/GetByExternalId/POS-123"
    r = await call(server, "get_item", {})
    assert "item_id or external_id" in error_text(r)
    r = await call(server, "get_item", {"item_id": "../Account"})
    assert r.is_error and len(rec.requests) == 1


async def test_errors_never_echo_the_key():
    server, _ = make()
    r = await call(server, "get_item", {"item_id": "missing"})
    text = error_text(r)
    assert "404" in text and "fake-key-for-tests" not in text


async def test_write_preview_sends_nothing():
    server, rec = make(writes=True)
    contact = {
        "organizationName": "Demo Sheriff Office",
        "premiseAddress1": "1 Example Rd",
        "premiseCity": "Demoville",
        "premiseState": "YY",
        "premiseZipCode": "00101",
        "premiseCountry": "US",
    }
    r = await call(server, "create_contact", {"contact": contact})
    out = payload(r)
    assert out["dry_run"] is True and out["sent"] is False
    assert out["request"] == {"method": "POST", "path": "/Contacts", "body": contact}
    assert rec.requests == []


async def test_write_with_confirm_sends_with_audit_user():
    server, rec = make(writes=True)
    r = await call(
        server,
        "commit_acquisition",
        {"acquisition_id": "33333333-0000-0000-0000-000000000003", "confirm": True},
    )
    assert payload(r)["sent"] is True
    req = rec.requests[0]
    assert req.method == "POST"
    assert req.url.path.endswith("/Acquisitions/33333333-0000-0000-0000-000000000003/Commit")
    assert req.headers["x-audituser"] == "audit@example.invalid"


async def test_pending_acquisition_body():
    server, rec = make(writes=True)
    args = {
        "type": "Purchase",
        "date": "2026-01-02",
        "contact_id": "c-1",
        "items": [
            {
                "manufacturer": "Example Arms",
                "model": "Demo 1",
                "serial": "FAKE0002",
                "type": "Pistol",
                "caliber": "9mm",
            }
        ],
        "confirm": True,
    }
    await call(server, "create_pending_acquisition", args)
    req = rec.requests[0]
    assert req.url.path.endswith("/Acquisitions/CreateAsPending")
    body = json.loads(req.content)
    assert body["contactId"] == "c-1" and body["items"][0]["serial"] == "FAKE0002"
    assert "invoiceNumber" not in body


async def test_acquisition_needs_a_contact():
    server, rec = make(writes=True)
    r = await call(
        server,
        "create_pending_acquisition",
        {"type": "Purchase", "date": "2026-01-02", "items": [{"serial": "X"}]},
    )
    assert "supplier contact" in error_text(r) and rec.requests == []


async def test_writes_refused_without_audit_user():
    env = {k: v for k, v in FAKE_ENV.items() if k != "FASTBOUND_MCP_AUDIT_USER"}
    env["FASTBOUND_ALLOW_WRITES"] = "1"
    rec = Recorder()
    server = build_server(Settings.from_env(env), transport=httpx.MockTransport(rec))
    r = await call(
        server, "set_item_external_id", {"item_id": "i-1", "external_id": "POS-9", "confirm": True}
    )
    assert "FASTBOUND_MCP_AUDIT_USER" in error_text(r) and rec.requests == []


async def test_confirm_must_be_true_not_truthy():
    server, rec = make(writes=True)
    r = await call(server, "commit_disposition", {"disposition_id": "d-1", "confirm": False})
    assert payload(r)["dry_run"] is True and rec.requests == []


@pytest.mark.parametrize(
    "contact,missing",
    [
        ({"fflNumber": "9-01-001-01-1A-00001"}, "fflExpires"),
        ({"organizationName": "Demo PD"}, "premiseCity"),
        ({"firstName": "Pat"}, "lastName"),
    ],
)
def test_contact_validation(contact, missing):
    from mcp.server.mcpserver.exceptions import ToolError

    with pytest.raises(ToolError, match=missing):
        check_contact(contact)
