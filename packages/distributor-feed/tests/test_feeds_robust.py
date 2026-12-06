"""Demo mode, auto-load, redirects, bad configs and setup checks. Fake feeds only."""

import json
import os
import shutil
from pathlib import Path

import httpx
import pytest

from gunshop_distributor_feed_mcp import feeds as F
from gunshop_distributor_feed_mcp.server import SPEC, Settings, build_server, check, create
from gunshop_mcp_common import ConfigError
from gunshop_mcp_common.doctor import failed
from gunshop_mcp_common.testing import call, error_text, payload

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DEMO = {"GUNSHOP_DEMO": "1"}


async def test_demo_is_ready_with_a_diff_to_show():
    server = create(DEMO)
    feeds = payload(await call(server, "list_feeds"))
    assert feeds["demo_data"] is True and all(f["items"] > 0 for f in feeds["feeds"])
    d = payload(await call(server, "diff_since_last", {"feed": "example-wholesale"}))
    assert d["first_load"] is False
    assert d["added"] == ["EW-1004"] and d["removed"] == ["EW-0999"]
    assert d["back_in_stock"] == [{"sku": "EW-1003", "was": 0, "now": 5}]
    assert d["out_of_stock"] == [{"sku": "EW-1002", "was": 2, "now": 0}]
    assert all(p["field"] != "cost" for p in d["price_changes"])  # cost hidden by default
    price = payload(await call(server, "price_lookup", {"upc": "000000000017"}))
    assert price["cost_shown"] is False and len(price["by_feed"]) == 2


async def test_demo_cost_needs_the_opt_in_too():
    server = create({**DEMO, "DISTRIBUTOR_FEED_SHOW_COST": "1"})
    price = payload(await call(server, "price_lookup", {"sku": "EW-1001"}))
    assert price["cost_shown"] is True and price["by_feed"][0]["cost"] == 100.0


def test_missing_config_file_is_a_clear_config_error(tmp_path):
    with pytest.raises(ConfigError, match="does not exist") as exc:
        build_server(Settings(tmp_path / "nope.json", tmp_path, False))
    assert "examples/feeds.json" in str(exc.value)


@pytest.mark.parametrize(
    "content,msg",
    [
        ("[]", "JSON object"),
        ('{"feeds": {"a": "x"}}', "must be an object"),
        ('{"feeds": {"a": {"source": "x", "columns": {"sku": "s"}, "skip_rows": "two"}}}', "skip"),
        (
            '{"feeds": {"a": {"source": "x", "columns": {"sku": "s"}, "delimiter": ";;"}}}',
            "one char",
        ),
    ],
)
def test_more_config_errors(tmp_path, content, msg):
    (tmp_path / "c.json").write_text(content)
    with pytest.raises(F.FeedError, match=msg):
        F.load_config(tmp_path / "c.json")


def test_unknown_encoding_is_a_feed_error():
    cfg = F.FeedConfig("x", "x.csv", {"sku": "SKU"}, encoding="klingon")
    with pytest.raises(F.FeedError, match="encoding"):
        F.parse(cfg, b"SKU\nA\n")


@pytest.fixture
def work(tmp_path):
    shutil.copytree(EXAMPLES, tmp_path / "ex")
    return tmp_path


async def test_corrupt_snapshot_is_treated_as_not_loaded(work):
    state = work / "state"
    state.mkdir()
    (state / "example-wholesale.json").write_text("{not json")
    server = build_server(Settings(work / "ex" / "feeds.json", state, False))
    out = payload(await call(server, "check_stock", {"sku": "EW-1001"}))
    assert out["total_quantity"] == 12  # reloaded from the file instead of crashing


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
async def test_unwritable_state_dir_names_the_setting(work):
    locked = work / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        server = build_server(Settings(work / "ex" / "feeds.json", locked / "state", False))
        r = await call(server, "load_feed", {"feed": "sample-supply"})
        assert "DISTRIBUTOR_FEED_STATE_DIR" in error_text(r)
    finally:
        locked.chmod(0o700)


def _https_cfg(**kw):
    return F.FeedConfig(
        "web",
        "https://feeds.example.invalid/inv.csv",
        {"sku": "SKU"},
        username_env="U",
        password_env="P",
        **kw,
    )


def test_https_redirect_same_host_keeps_login_other_host_drops_it():
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers.get("authorization")))
        if request.url.path == "/inv.csv":
            return httpx.Response(302, headers={"Location": "https://feeds.example.invalid/v2.csv"})
        if request.url.path == "/v2.csv":
            return httpx.Response(302, headers={"Location": "https://cdn.example.invalid/f.csv"})
        return httpx.Response(200, content=b"SKU\nA-1\n")

    env = {"U": "demo", "P": "fake-pass"}
    data = F.fetch_bytes(_https_cfg(), env=env, http_transport=httpx.MockTransport(handler))
    assert data.startswith(b"SKU")
    assert seen[0][1] and seen[1][1]  # same host: login sent
    assert seen[2] == ("cdn.example.invalid", None)  # other host: login dropped


def test_https_redirect_to_http_is_refused():
    def handler(request):
        return httpx.Response(301, headers={"Location": "http://feeds.example.invalid/x.csv"})

    with pytest.raises(F.FeedError, match="non-https"):
        F.fetch_bytes(_https_cfg(), env={}, http_transport=httpx.MockTransport(handler))


def test_https_redirect_loop_stops():
    def handler(request):
        return httpx.Response(302, headers={"Location": "https://feeds.example.invalid/inv.csv"})

    with pytest.raises(F.FeedError, match="too many redirects"):
        F.fetch_bytes(_https_cfg(), env={}, http_transport=httpx.MockTransport(handler))


def test_https_auth_failure_names_the_env_vars():
    with pytest.raises(F.FeedError, match="Check U and P"):
        F.fetch_bytes(
            _https_cfg(), env={}, http_transport=httpx.MockTransport(lambda r: httpx.Response(403))
        )


def test_https_timeout_is_explained():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(F.FeedError, match="timed out"):
        F.fetch_bytes(_https_cfg(), env={}, http_transport=httpx.MockTransport(handler))


async def test_query_validation(work):
    server = build_server(Settings(work / "ex" / "feeds.json", work / "state", False))
    assert "too long" in error_text(await call(server, "search_items", {"query": "x" * 201}))
    assert "sku or a upc" in error_text(await call(server, "check_stock", {}))


def test_check(work, tmp_path):
    cfg = work / "ex" / "feeds.json"
    env = {"DISTRIBUTOR_FEED_CONFIG": str(cfg), "DISTRIBUTOR_FEED_STATE_DIR": str(tmp_path / "s")}
    checks = check(env)
    text = "\n".join(c.message for c in checks)
    assert not failed(checks)
    assert "feed example-wholesale: local file found" in text
    assert "REMOTE_EXAMPLE_FEED_USER" in text and "not contacted" not in text
    assert "Dealer cost is hidden" in text
    assert failed(check({"DISTRIBUTOR_FEED_CONFIG": str(tmp_path / "missing.json")}))
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps({"feeds": {"w": {"source": "http://x.invalid/a", "columns": {"sku": "s"}}}})
    )
    assert failed(check({"DISTRIBUTOR_FEED_CONFIG": str(bad)}))
    assert not failed(check(DEMO)) and SPEC.smoke_offline is True
