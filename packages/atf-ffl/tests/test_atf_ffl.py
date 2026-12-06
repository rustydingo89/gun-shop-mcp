import shutil
from pathlib import Path

import pytest
from mcp import Client

from gunshop_atf_ffl_mcp.server import Settings, build_server
from gunshop_mcp_common.testing import call, payload

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture
def settings(tmp_path):
    imp = tmp_path / "incoming"
    imp.mkdir()
    shutil.copy(FIX / "0000-ffl-list.csv", imp / "0000-ffl-list.csv")
    return Settings(data_dir=tmp_path / "cache", import_dir=imp, show_addresses=False)


async def loaded(settings):
    from ffl_lookup import FFLLookup

    FFLLookup(settings.data_dir).update(
        ffl_file=settings.import_dir / "0000-ffl-list.csv", zcta_file=FIX / "zcta.txt"
    )
    return build_server(settings)


async def test_tools_are_listed_with_read_only_hints(settings):
    async with Client(build_server(settings)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == {
        "search_by_zip",
        "search_radius",
        "lookup_license",
        "refresh_list",
        "list_status",
    }
    for name in ["search_by_zip", "search_radius", "lookup_license", "list_status"]:
        assert tools[name].annotations.read_only_hint is True


async def test_no_list_yet_explains_the_manual_path(settings):
    r = await call(build_server(settings), "search_by_zip", {"zip": "00101"})
    assert r.is_error and "atf.gov" in r.content[0].text and "refresh_list" in r.content[0].text


async def test_search_radius_hides_addresses(settings):
    server = await loaded(settings)
    r = await call(server, "search_radius", {"zip": "00101", "radius_miles": 10})
    data = payload(r)
    assert not r.is_error and data["count"] == 3
    assert data["addresses_included"] is False
    for row in data["results"]:
        assert set(row) == {
            "license",
            "license_type",
            "license_type_name",
            "business_name",
            "city",
            "state",
            "distance_mi",
        }
    assert "Test St" not in r.content[0].text and "555" not in r.content[0].text


async def test_addresses_with_explicit_opt_in(settings):
    from ffl_lookup import FFLLookup

    FFLLookup(settings.data_dir).update(
        ffl_file=settings.import_dir / "0000-ffl-list.csv", zcta_file=FIX / "zcta.txt"
    )
    settings.show_addresses = True
    r = await call(build_server(settings), "lookup_license", {"license_number": "00001"})
    row = payload(r)["results"][0]
    assert row["street"] == "1 Test St" and row["phone"] == "(555) 010-0001"


def test_opt_in_comes_from_env_only(tmp_path):
    assert Settings.from_env({"ATF_FFL_DATA_DIR": str(tmp_path)}).show_addresses is False
    s = Settings.from_env({"ATF_FFL_DATA_DIR": str(tmp_path), "ATF_FFL_SHOW_ADDRESSES": "1"})
    assert s.show_addresses is True
    assert s.import_dir == tmp_path / "incoming"


async def test_by_zip_and_license(settings):
    server = await loaded(settings)
    r = await call(server, "search_by_zip", {"zip": "00101"})
    assert payload(r)["count"] == 2
    r = await call(server, "lookup_license", {"license_number": "9-02"})
    assert payload(r)["total"] == 2
    r = await call(server, "lookup_license", {"license_number": "9-1-2"})
    assert r.is_error and "Part 2" in r.content[0].text


async def test_refresh_from_import_folder(settings, monkeypatch):
    import ffl_lookup.api as api

    # Use the synthetic centroid file instead of downloading the Census file.
    monkeypatch.setattr(api.FFLLookup, "_cached_zcta", lambda self, raw, log: FIX / "zcta.txt")
    server = build_server(settings)
    r = await call(server, "refresh_list", {"ffl_file": "0000-ffl-list.csv"})
    # The synthetic list is far below the 1000-row guard for a real monthly file.
    assert r.is_error and "minimum" in r.content[0].text
    monkeypatch.setattr(
        "gunshop_atf_ffl_mcp.server.FFLLookup.update", lambda self, **kw: _fake_report(kw)
    )
    r = await call(build_server(settings), "refresh_list", {"ffl_file": "0000-ffl-list.csv"})
    assert payload(r)["updated"] is True


def _fake_report(kw):
    from ffl_lookup import UpdateReport

    assert kw["ffl_file"].name == "0000-ffl-list.csv"
    return UpdateReport(4, 3, 0, 0, "0000-ffl-list.csv", "zcta.txt")


@pytest.mark.parametrize(
    "bad", ["../secret.csv", "/etc/passwd", "sub/x.csv", ".hidden", "nope.csv"]
)
async def test_refresh_refuses_paths_outside_the_import_folder(settings, bad):
    r = await call(build_server(settings), "refresh_list", {"ffl_file": bad})
    assert r.is_error


async def test_refresh_without_file_reports_manual_steps(settings, monkeypatch):
    from ffl_lookup import FetchError

    def refuse(*a, **k):
        raise FetchError(
            "ATF's site declined the direct download. Download the newest list in your browser ..."
        )

    monkeypatch.setattr("ffl_lookup.fetch.fetch_atf", refuse)
    r = await call(build_server(settings), "refresh_list", {})
    assert r.is_error and "in your browser" in r.content[0].text


async def test_list_status(settings):
    r = await call(build_server(settings), "list_status")
    data = payload(r)
    assert data["ready"] is False and "path" not in data
    assert data["files_in_import_folder"] == ["0000-ffl-list.csv"]
    assert "atf.gov" in data["how_to_update"] and data["addresses_shown"] is False
