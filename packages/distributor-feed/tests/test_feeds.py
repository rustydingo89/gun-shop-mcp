"""Feeds tests: the fake sample feeds, a mock HTTPS transport and a fake FTP class."""

import json
import shutil
from pathlib import Path

import httpx
import pytest

from gunshop_distributor_feed_mcp import feeds as F
from gunshop_distributor_feed_mcp.server import Settings, build_server
from gunshop_mcp_common import ConfigError
from gunshop_mcp_common.testing import call, error_text, payload, tool_names

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def work(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path / "ex")
    return tmp_path


def make(work, show_cost=False, **kw):
    s = Settings(work / "ex" / "feeds.json", work / "state", show_cost)
    return build_server(s, **kw)


def test_parse_mapping_and_numbers():
    cfg = F.load_config(EXAMPLES / "feeds.json")
    ew = F.parse(cfg["example-wholesale"], F.fetch_bytes(cfg["example-wholesale"]))
    assert ew["EW-1001"].quantity == 12 and ew["EW-1001"].cost == 100.0
    assert ew["EW-1002"].map is None
    assert ew["EW-1004"].quantity == 250  # "250+"
    ss = F.parse(cfg["sample-supply"], F.fetch_bytes(cfg["sample-supply"]))
    assert ss["SS-77"].cost == 104.5 and ss["SS-77"].upc == "000000000017"


def test_config_errors(tmp_path):
    bad = tmp_path / "c.json"
    for content, msg in [
        ("{}", "no feeds"),
        ('{"feeds": {"Bad Name": {"source": "x", "columns": {"sku": "a"}}}}', "lowercase"),
        ('{"feeds": {"a": {"source": "x", "columns": {"qty": "a"}}}}', "unknown columns"),
        ('{"feeds": {"a": {"source": "x", "columns": {"quantity": "a"}}}}', "sku column"),
        ("not json", "Cannot read"),
    ]:
        bad.write_text(content)
        with pytest.raises(F.FeedError, match=msg):
            F.load_config(bad)


def test_missing_columns_named(tmp_path):
    f = tmp_path / "f.csv"
    f.write_text("A,B\n1,2\n")
    cfg = F.FeedConfig("x", str(f), {"sku": "SKU"})
    with pytest.raises(F.FeedError, match="SKU"):
        F.parse(cfg, f.read_bytes())


def test_https_with_env_credentials():
    seen = {}

    def handler(request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=b"SKU,QTY\nA-1,3\n")

    cfg = F.FeedConfig(
        "web",
        "https://feeds.example.invalid/inv.csv",
        {"sku": "SKU", "quantity": "QTY"},
        username_env="U",
        password_env="P",
    )
    data = F.fetch_bytes(
        cfg, env={"U": "demo", "P": "fake-pass"}, http_transport=httpx.MockTransport(handler)
    )
    assert F.parse(cfg, data)["A-1"].quantity == 3
    assert seen["auth"].startswith("Basic ")
    cfg401 = F.FeedConfig("web", "https://x.invalid/a.csv", {"sku": "SKU"})
    with pytest.raises(F.FeedError, match="HTTP 401"):
        F.fetch_bytes(
            cfg401, env={}, http_transport=httpx.MockTransport(lambda r: httpx.Response(401))
        )


def test_plain_http_refused():
    with pytest.raises(F.FeedError, match="https"):
        F.fetch_bytes(F.FeedConfig("x", "http://x.invalid/a.csv", {"sku": "a"}), env={})


class FakeFTP:
    calls = []

    def connect(self, host, port, timeout):
        self.calls.append(("connect", host, port))

    def login(self, user, pw):
        self.calls.append(("login", user, pw))
        if pw == "wrong":
            import ftplib

            raise ftplib.error_perm("530 Login incorrect for wrong")

    def prot_p(self):
        self.calls.append(("prot_p",))

    def retrbinary(self, cmd, cb):
        self.calls.append(("retr", cmd))
        cb(b"SKU,QTY,COST\nR-1,7,5.00\n")

    def quit(self):
        pass


def test_ftps(tmp_path):
    cfg = F.load_config(EXAMPLES / "feeds.json")["remote-example"]
    env = {"REMOTE_EXAMPLE_FEED_USER": "demo", "REMOTE_EXAMPLE_FEED_PASS": "fake-pass"}
    FakeFTP.calls = []
    data = F.fetch_bytes(cfg, env=env, ftp_factory=FakeFTP)
    assert F.parse(cfg, data)["R-1"].quantity == 7
    assert ("prot_p",) in FakeFTP.calls and ("retr", "RETR /export/inventory.csv") in FakeFTP.calls
    with pytest.raises(F.FeedError) as exc:
        F.fetch_bytes(cfg, env={**env, "REMOTE_EXAMPLE_FEED_PASS": "wrong"}, ftp_factory=FakeFTP)
    assert "wrong" not in str(exc.value)


async def test_tools_listed(work):
    names = await tool_names(make(work))
    assert {
        "load_feed",
        "search_items",
        "check_stock",
        "price_lookup",
        "diff_since_last",
        "list_feeds",
    } == set(names)


async def test_local_feeds_load_on_first_use(work):
    out = payload(await call(make(work), "search_items", {"query": "demo"}))
    assert out["total"] >= 2  # loaded without an explicit load_feed
    assert (work / "state" / "example-wholesale.json").is_file()


async def test_remote_feed_still_needs_load_feed(work):
    r = await call(make(work), "check_stock", {"sku": "R-1", "feed": "remote-example"})
    assert "load_feed" in error_text(r)


async def test_load_search_stock_price_hides_cost(work):
    server = make(work)
    out = payload(await call(server, "load_feed", {"feed": "example-wholesale"}))
    assert out["items"] == 4 and out["in_stock"] == 3
    await call(server, "load_feed", {"feed": "sample-supply"})
    hits = payload(await call(server, "search_items", {"query": "demo 9mm"}))
    assert hits["total"] == 2 and all("cost" not in r for r in hits["results"])
    stock = payload(await call(server, "check_stock", {"upc": "17"}))
    assert stock["total_quantity"] == 15 and len(stock["by_feed"]) == 2
    price = payload(await call(server, "price_lookup", {"sku": "EW-1001"}))
    assert price["cost_shown"] is False and "cost" not in price["by_feed"][0]
    assert price["by_feed"][0]["map"] == 179.0
    instock = payload(await call(server, "search_items", {"query": "rifle", "in_stock_only": True}))
    assert instock["total"] == 0


async def test_cost_with_opt_in_sorted_cheapest_first(work):
    server = make(work, show_cost=True)
    await call(server, "load_feed", {"feed": "example-wholesale"})
    await call(server, "load_feed", {"feed": "sample-supply"})
    price = payload(await call(server, "price_lookup", {"upc": "000000000017"}))
    assert [r["cost"] for r in price["by_feed"]] == [100.0, 104.5]


async def test_diff_since_last(work):
    server = make(work, show_cost=True)
    await call(server, "load_feed", {"feed": "example-wholesale"})
    first = payload(await call(server, "diff_since_last", {"feed": "example-wholesale"}))
    assert first["first_load"] is True
    f = work / "ex" / "feeds" / "example-wholesale.csv"
    text = f.read_text().replace(
        "EW-1002,000000000024,Example Arms,Demo 2,"
        "Example Arms Demo 2 .22 LR rifle (FAKE),Rifles,0,80.00",
        "EW-1002,000000000024,Example Arms,Demo 2,"
        "Example Arms Demo 2 .22 LR rifle (FAKE),Rifles,6,75.00",
    )
    text = (
        text.replace("EW-1003", "EW-1009")
        + "EW-1005,,Mock Gear,M1,Mock Gear sling (FAKE),Accessories,9,3.00,9.99,\n"
    )
    f.write_text(text)
    await call(server, "load_feed", {"feed": "example-wholesale"})
    d = payload(await call(server, "diff_since_last", {"feed": "example-wholesale"}))
    assert d["added"] == ["EW-1005", "EW-1009"] and d["removed"] == ["EW-1003"]
    assert d["back_in_stock"] == [{"sku": "EW-1002", "was": 0, "now": 6}]
    assert {"sku": "EW-1002", "field": "cost", "was": 80.0, "now": 75.0} in d["price_changes"]
    hidden = make(work, show_cost=False)
    d2 = payload(await call(hidden, "diff_since_last", {"feed": "example-wholesale"}))
    assert all(p["field"] != "cost" for p in d2["price_changes"])


async def test_snapshots_survive_restart(work):
    await call(make(work), "load_feed", {"feed": "sample-supply"})
    out = payload(await call(make(work), "check_stock", {"sku": "ss-78"}))
    assert out["total_quantity"] == 40


async def test_unknown_feed_and_bad_load(work):
    server = make(work)
    assert "Unknown feed" in error_text(await call(server, "load_feed", {"feed": "nope"}))

    class DownFTP(FakeFTP):
        def connect(self, host, port, timeout):
            raise OSError("connection refused")

    down = make(work, ftp_factory=DownFTP, env={})
    r = await call(down, "load_feed", {"feed": "remote-example"})
    assert "FTP download failed" in error_text(r)
    assert not (work / "state" / "remote-example.json").exists()


def test_settings_from_env(tmp_path):
    with pytest.raises(ConfigError, match="DISTRIBUTOR_FEED_CONFIG"):
        Settings.from_env({})
    s = Settings.from_env(
        {"DISTRIBUTOR_FEED_CONFIG": "x.json", "DISTRIBUTOR_FEED_STATE_DIR": str(tmp_path)}
    )
    assert s.show_cost is False and s.state_dir == tmp_path


def test_bad_config_is_a_config_error(tmp_path):
    (tmp_path / "c.json").write_text(json.dumps({"feeds": {}}))
    with pytest.raises(ConfigError):
        build_server(Settings(tmp_path / "c.json", tmp_path, False))
