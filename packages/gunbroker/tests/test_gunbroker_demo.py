"""Demo mode, validation, token refresh and setup checks. Fake data only."""

import httpx
import pytest

from gunshop_gunbroker_mcp.server import SPEC, Settings, build_server, check, create
from gunshop_mcp_common.doctor import failed
from gunshop_mcp_common.testing import call, error_text, payload

DEMO = {"GUNSHOP_DEMO": "1"}


async def test_demo_search_item_and_my_listings():
    server = create(DEMO)
    found = payload(await call(server, "search_listings", {"keywords": "demo 1"}))
    assert found["demo_data"] is True and found["count"] == 3
    cheap = payload(await call(server, "search_listings", {"keywords": "demo 1", "max_price": 170}))
    assert [r["item_id"] for r in cheap["results"]] == [900000002]
    used = payload(await call(server, "search_listings", {"upc": "17", "condition": "used"}))
    assert used["count"] == 2
    item = payload(
        await call(server, "get_item", {"item_id": 900000001, "include_description": True})
    )
    assert "fake demo listing" in item["description"] and item["condition"] == "New"
    mine = payload(await call(server, "list_my_listings"))
    assert mine["count"] == 2 and {r["seller"] for r in mine["results"]} == {"demo-shop"}


async def test_demo_missing_item():
    r = await call(create(DEMO), "get_item", {"item_id": 123})
    assert "Not found (HTTP 404" in error_text(r)


@pytest.mark.parametrize(
    "args,msg",
    [
        ({"keywords": "x", "min_price": 300, "max_price": 100}, "min_price is more"),
        ({"keywords": "x", "min_price": -5}, "zero or more"),
        ({"keywords": "x" * 300}, "too long"),
        ({"keywords": "x", "page_size": "big"}, "page_size"),
    ],
)
async def test_search_validation(args, msg):
    assert msg in error_text(await call(create(DEMO), "search_listings", args))


async def test_expired_token_logs_in_again_once():
    logins = []

    def handler(request):
        p = request.url.path
        if p.endswith("/Users/AccessToken"):
            logins.append(1)
            return httpx.Response(200, json={"accessToken": f"tok-{len(logins)}"})
        if p.endswith("/ItemsSelling"):
            if request.headers["x-accesstoken"] == "tok-1":
                return httpx.Response(401, json={"userMessage": "expired"})
            return httpx.Response(200, json={"count": 0, "results": []})
        return httpx.Response(404)

    env = {"GUNBROKER_DEV_KEY": "k-0000", "GUNBROKER_USERNAME": "u", "GUNBROKER_PASSWORD": "p-0000"}
    server = build_server(Settings.from_env(env), transport=httpx.MockTransport(handler))
    assert payload(await call(server, "list_my_listings"))["count"] == 0
    assert len(logins) == 2


async def test_bad_dev_key_message_names_the_variable():
    server = build_server(
        Settings.from_env({"GUNBROKER_DEV_KEY": "wrong-key-0000"}),
        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="wrong-key-0000")),
    )
    text = error_text(await call(server, "search_listings", {"keywords": "x"}))
    assert "GUNBROKER_DEV_KEY" in text and "wrong-key-0000" not in text


def test_check():
    assert any("sandbox" in c.message for c in check({"GUNBROKER_DEV_KEY": "k"}))
    prod = check({"GUNBROKER_DEV_KEY": "k", "GUNBROKER_ENV": "production"})
    assert any(c.level == "warn" and "real GunBroker" in c.message for c in prod)
    half = check({"GUNBROKER_DEV_KEY": "k", "GUNBROKER_USERNAME": "u"})
    assert failed(half)
    writes = check({"GUNBROKER_DEV_KEY": "k", "GUNBROKER_ALLOW_WRITES": "1"})
    assert failed(writes)
    assert failed(check({}))
    assert not failed(check(DEMO))
    assert SPEC.smoke_tool == "search_listings"


def test_example_placeholder_key_is_never_sent():
    from gunshop_mcp_common import ConfigError

    with pytest.raises(ConfigError, match="placeholder"):
        Settings.from_env({"GUNBROKER_DEV_KEY": "<your GunBroker developer key>"})
    assert failed(check({"GUNBROKER_DEV_KEY": "<your GunBroker developer key>"}))
