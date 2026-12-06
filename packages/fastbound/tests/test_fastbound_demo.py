"""Demo mode, input validation and setup checks. Fake data only; nothing leaves the machine."""

import httpx
import pytest

from gunshop_fastbound_mcp import demo
from gunshop_fastbound_mcp.server import SPEC, Settings, build_server, check, create
from gunshop_mcp_common import ConfigError
from gunshop_mcp_common.doctor import failed
from gunshop_mcp_common.testing import call, error_text, payload, tool_names

DEMO = {"GUNSHOP_DEMO": "1"}


async def test_demo_works_with_no_credentials():
    server = create(DEMO)
    acct = payload(await call(server, "get_account"))
    assert acct["demo_data"] is True and "FAKE" in acct["licenseName"]
    items = payload(await call(server, "search_items", {"serial": "FAKE0001"}))
    assert items["records"] == 1 and items["items"][0]["model"] == "Demo 1"
    by_ext = payload(await call(server, "get_item", {"external_id": "POS-1003"}))
    assert by_ext["serial"] == "FAKE0003"
    disposed = payload(await call(server, "search_items", {"disposed_on_or_after": "2026-11-01"}))
    assert {i["serial"] for i in disposed["items"]} == {"FAKE0002", "FAKE0006"}
    contacts = payload(await call(server, "search_contacts", {"last_name": "example"}))
    assert contacts["records"] == 1
    lines = payload(
        await call(server, "list_disposition_items", {"disposition_id": demo.DISPOSITIONS[0]["id"]})
    )
    assert [i["serial"] for i in lines["items"]] == ["FAKE0002"]


async def test_demo_ignores_real_looking_credentials():
    env = {**DEMO, "FASTBOUND_MCP_ACCOUNT": "12345", "FASTBOUND_MCP_API_KEY": "not-used-0000"}
    out = payload(await call(create(env), "get_account"))
    assert out["demo_data"] is True


async def test_demo_writes_preview_and_are_not_stored():
    server = create({**DEMO, "FASTBOUND_ALLOW_WRITES": "1"})
    args = {"item_id": demo.ITEMS[0]["id"], "external_id": "POS-9999"}
    assert payload(await call(server, "set_item_external_id", args))["dry_run"] is True
    out = payload(await call(server, "set_item_external_id", {**args, "confirm": True}))
    assert out["sent"] is True and out["result"]["stored"] is False
    again = payload(await call(server, "get_item", {"item_id": demo.ITEMS[0]["id"]}))
    assert again["externalId"] == "POS-1001"


async def test_demo_not_found_is_clear():
    r = await call(create(DEMO), "get_item", {"item_id": "no-such-item"})
    assert "Not found (HTTP 404" in error_text(r)


def recorder():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"items": [], "records": 0})

    return seen, httpx.MockTransport(handler)


FAKE = {"FASTBOUND_MCP_ACCOUNT": "00000", "FASTBOUND_MCP_API_KEY": "fake-key-0000"}


@pytest.mark.parametrize(
    "args,msg",
    [
        ({"acquired_on_or_after": "10/01/2026"}, "YYYY-MM-DD"),
        ({"take": "many"}, "take"),
        ({"serial": "x" * 65}, "too long"),
        ({"search": "bad\x00text"}, "control characters"),
    ],
)
async def test_search_input_is_checked_before_any_request(args, msg):
    seen, transport = recorder()
    server = build_server(Settings.from_env(FAKE), transport=transport)
    assert msg in error_text(await call(server, "search_items", args))
    assert seen == []


async def test_contact_id_filters_are_validated():
    seen, transport = recorder()
    server = build_server(Settings.from_env(FAKE), transport=transport)
    r = await call(server, "search_acquisitions", {"acquired_from_contact_id": "../../x"})
    assert r.is_error and seen == []


async def test_pending_acquisition_needs_a_real_date():
    seen, transport = recorder()
    env = {**FAKE, "FASTBOUND_ALLOW_WRITES": "1", "FASTBOUND_MCP_AUDIT_USER": "a@example.invalid"}
    server = build_server(Settings.from_env(env), transport=transport)
    r = await call(
        server,
        "create_pending_acquisition",
        {"type": "Purchase", "date": "Jan 2", "items": [{"serial": "X"}], "contact_id": "c-1"},
    )
    assert "YYYY-MM-DD" in error_text(r) and seen == []


def test_base_url_must_be_https():
    with pytest.raises(ConfigError, match="https://"):
        Settings.from_env({**FAKE, "FASTBOUND_MCP_BASE_URL": "http://cloud.fastbound.com"})


def test_rate_limit_is_fastbounds_published_60_per_minute():
    from gunshop_fastbound_mcp import server as srv

    assert srv.RATE_LIMIT_PER_MINUTE == 60


def test_check_flags_writes_without_audit_user_and_stray_key():
    checks = check({**FAKE, "FASTBOUND_ALLOW_WRITES": "1"})
    text = "\n".join(c.message for c in checks)
    assert failed(checks) and "FASTBOUND_MCP_AUDIT_USER" in text and "fake-key-0000" not in text
    stray = check({"FASTBOUND_MCP_ACCOUNT": "00000", "FASTBOUND_API_KEY": "other-tool-key"})
    text = "\n".join(c.message for c in stray)
    assert failed(stray) and "FASTBOUND_API_KEY is set but ignored" in text
    assert "other-tool-key" not in text


async def test_spec_and_demo_tools():
    assert SPEC.script == "fastbound-mcp" and SPEC.smoke_tool == "get_account"
    names = await tool_names(create(DEMO))
    assert "get_account" in names and "create_contact" not in names
