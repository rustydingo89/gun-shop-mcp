"""All GunBroker traffic goes to an httpx.MockTransport with invented data."""

import json

import httpx
import pytest

from gunshop_gunbroker_mcp.server import Settings, build_server
from gunshop_mcp_common import ConfigError
from gunshop_mcp_common.testing import call, error_text, payload, tool_names

ENV = {"GUNBROKER_DEV_KEY": "fake-devkey-0000"}
LOGIN = {**ENV, "GUNBROKER_USERNAME": "demo-seller", "GUNBROKER_PASSWORD": "fake-pass-0000"}
SEARCH = {
    "count": 1,
    "results": [
        {
            "itemID": 100000001,
            "title": "Example Arms Demo 1 9mm (FAKE)",
            "price": 499.0,
            "buyNowPrice": 499.0,
            "bids": 0,
            "isFixedPrice": True,
            "quantity": 2,
            "endingDate": "2027-01-01T00:00:00Z",
            "seller": {"username": "demo-seller"},
        }
    ],
}


class Recorder:
    def __init__(self):
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        p = request.url.path
        if p.endswith("/Users/AccessToken"):
            return httpx.Response(200, json={"accessToken": "fake-token-0000"})
        if p.endswith("/v1/Items") and request.method == "GET":
            return httpx.Response(200, json=SEARCH)
        if p.endswith("/Items/100000001") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    **SEARCH["results"][0],
                    "categoryName": "Pistols",
                    "descriptionOnly": "Fake demo listing.",
                },
            )
        if p.endswith("/ItemsSelling"):
            assert request.headers["x-accesstoken"] == "fake-token-0000"
            return httpx.Response(200, json=SEARCH)
        if p.endswith("/Items/999"):
            return httpx.Response(404, json={"userMessage": "Item not found"})
        return httpx.Response(200, json={"userMessage": "ok"})


def make(env=ENV, writes=False):
    env = dict(env)
    if writes:
        env["GUNBROKER_ALLOW_WRITES"] = "1"
    rec = Recorder()
    return build_server(Settings.from_env(env), transport=httpx.MockTransport(rec)), rec


def test_settings():
    with pytest.raises(ConfigError, match="GUNBROKER_DEV_KEY"):
        Settings.from_env({})
    s = Settings.from_env(ENV)
    assert s.environment == "sandbox" and "sandbox" in s.base_url
    assert Settings.from_env({**ENV, "GUNBROKER_ENV": "production"}).base_url == (
        "https://api.gunbroker.com/v1"
    )
    with pytest.raises(ConfigError):
        Settings.from_env({**ENV, "GUNBROKER_ENV": "staging"})


async def test_read_only_by_default():
    server, _ = make()
    assert set(await tool_names(server)) == {"search_listings", "get_item", "list_my_listings"}
    server, _ = make(writes=True)
    assert {"edit_listing", "relist_item", "create_listing"} <= set(await tool_names(server))


async def test_search_sends_devkey_and_params():
    server, rec = make()
    r = await call(
        server,
        "search_listings",
        {"keywords": "demo", "buy_now_only": True, "condition": "used", "page_size": 1000},
    )
    out = payload(r)
    assert out["results"][0]["item_id"] == 100000001 and out["results"][0]["seller"] == (
        "demo-seller"
    )
    req = rec.requests[0]
    assert req.url.host == "api.sandbox.gunbroker.com"
    assert req.headers["x-devkey"] == "fake-devkey-0000"
    assert req.url.params["BuyNowOnly"] == "true" and req.url.params["Condition"] == "3"
    assert req.url.params["PageSize"] == "100"
    assert "x-accesstoken" not in req.headers


async def test_search_input_errors():
    server, rec = make()
    assert "keywords" in error_text(await call(server, "search_listings", {}))
    assert "condition" in error_text(
        await call(server, "search_listings", {"keywords": "x", "condition": "mint"})
    )
    assert rec.requests == []


async def test_get_item_and_errors():
    server, _ = make()
    out = payload(
        await call(server, "get_item", {"item_id": 100000001, "include_description": True})
    )
    assert out["category"] == "Pistols" and out["description"] == "Fake demo listing."
    text = error_text(await call(server, "get_item", {"item_id": 999}))
    assert "404" in text and "fake-devkey-0000" not in text
    assert "item number" in error_text(await call(server, "get_item", {"item_id": -4}))


async def test_account_tools_need_login():
    server, rec = make()
    assert "GUNBROKER_USERNAME" in error_text(await call(server, "list_my_listings"))
    server, rec = make(LOGIN)
    out = payload(await call(server, "list_my_listings"))
    assert out["count"] == 1
    login = json.loads(rec.requests[0].content)
    assert login == {"Username": "demo-seller", "Password": "fake-pass-0000"}


async def test_edit_listing_preview_then_send():
    server, rec = make(LOGIN, writes=True)
    args = {"item_id": 100000001, "changes": {"buy_now_price": 479.0, "quantity": 1}}
    out = payload(await call(server, "edit_listing", args))
    assert out["dry_run"] and out["request"]["body"] == {"BuyNowPrice": 479.0, "Quantity": 1}
    assert rec.requests == []  # not even a login
    out = payload(await call(server, "edit_listing", {**args, "confirm": True}))
    assert out["sent"]
    put = rec.requests[-1]
    assert put.method == "PUT" and put.headers["x-accesstoken"] == "fake-token-0000"


async def test_edit_listing_refuses_unknown_fields():
    server, rec = make(LOGIN, writes=True)
    r = await call(server, "edit_listing", {"item_id": 1, "changes": {"Title": "x"}})
    assert "Allowed changes" in error_text(r)
    r = await call(server, "edit_listing", {"item_id": 1, "changes": {"can_offer": True}})
    assert "auto_accept_price" in error_text(r)


async def test_create_listing_sends_multipart_data_part():
    server, rec = make(LOGIN, writes=True)
    listing = {"Title": "Demo listing (FAKE)", "CategoryID": 3022, "FixedPrice": 10}
    out = payload(await call(server, "create_listing", {"listing": listing}))
    assert out["dry_run"] and rec.requests == []
    await call(server, "create_listing", {"listing": listing, "confirm": True})
    post = rec.requests[-1]
    assert post.method == "POST" and post.headers["content-type"].startswith("multipart/form-data")
    assert b'name="data"' in post.content and b"Demo listing (FAKE)" in post.content
    assert "CategoryID" in error_text(
        await call(server, "create_listing", {"listing": {"Title": "x"}})
    )


async def test_relist_preview():
    server, rec = make(LOGIN, writes=True)
    out = payload(await call(server, "relist_item", {"item_id": 5}))
    assert out["request"]["path"] == "/Items/5/Relist" and rec.requests == []
