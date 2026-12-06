"""Demo mode, local ZCTA files for refresh, and setup checks. Fake licensees only."""

import shutil
from pathlib import Path

from gunshop_atf_ffl_mcp.server import SPEC, Settings, build_server, check, create
from gunshop_mcp_common.doctor import failed
from gunshop_mcp_common.testing import call, error_text, payload

FIX = Path(__file__).parent / "fixtures"
DEMO = {"GUNSHOP_DEMO": "1"}


async def test_demo_searches_a_fake_list_with_addresses_hidden():
    server = create(DEMO)
    status = payload(await call(server, "list_status"))
    assert status["ready"] is True and status["dealer_count"] == 30 and status["demo_data"]
    near = payload(await call(server, "search_radius", {"zip": "00101", "radius_miles": 15}))
    assert near["demo_data"] is True and near["count"] > 0
    assert all("street" not in r for r in near["results"])
    assert all(r["state"] == "ZZ" for r in near["results"])
    one = payload(await call(server, "lookup_license", {"license_number": "90001"}))
    assert one["results"][0]["business_name"] == "Alpha Arms (DEMO)"


async def test_demo_refresh_is_off():
    assert "Demo mode" in error_text(await call(create(DEMO), "refresh_list", {}))


async def test_long_name_filter_is_refused():
    r = await call(create(DEMO), "search_by_zip", {"zip": "00101", "name": "x" * 101})
    assert "too long" in error_text(r)


async def test_refresh_uses_a_gazetteer_in_the_import_folder(tmp_path, monkeypatch):
    imp = tmp_path / "incoming"
    imp.mkdir()
    shutil.copy(FIX / "0000-ffl-list.csv", imp / "0000-ffl-list.csv")
    shutil.copy(FIX / "zcta.txt", imp / "2025_Gaz_zcta_national.txt")
    seen = {}

    def fake_update(self, **kw):
        seen.update(kw)
        from ffl_lookup import UpdateReport

        return UpdateReport(4, 3, 0, 0, "0000-ffl-list.csv", "2025_Gaz_zcta_national.txt")

    monkeypatch.setattr("gunshop_atf_ffl_mcp.server.FFLLookup.update", fake_update)
    settings = Settings(data_dir=tmp_path / "cache", import_dir=imp, show_addresses=False)
    out = payload(
        await call(build_server(settings), "refresh_list", {"ffl_file": "0000-ffl-list.csv"})
    )
    assert out["updated"] is True
    assert seen["zcta_file"].name == "2025_Gaz_zcta_national.txt"


async def test_missing_zcta_file_setting_is_explained(tmp_path):
    imp = tmp_path / "incoming"
    imp.mkdir()
    shutil.copy(FIX / "0000-ffl-list.csv", imp / "0000-ffl-list.csv")
    settings = Settings(
        data_dir=tmp_path / "cache",
        import_dir=imp,
        show_addresses=False,
        zcta_file=tmp_path / "missing.txt",
    )
    r = await call(build_server(settings), "refresh_list", {"ffl_file": "0000-ffl-list.csv"})
    assert "ATF_FFL_ZCTA_FILE" in error_text(r)


def test_import_folder_is_created(tmp_path):
    settings = Settings.from_env({"ATF_FFL_DATA_DIR": str(tmp_path / "d")})
    build_server(settings)
    assert (tmp_path / "d" / "incoming").is_dir()


def test_check_without_a_list(tmp_path):
    checks = check({"ATF_FFL_DATA_DIR": str(tmp_path)})
    text = "\n".join(c.message for c in checks)
    assert not failed(checks) and "No FFL list loaded yet" in text and "atf.gov" in text
    shown = check({"ATF_FFL_DATA_DIR": str(tmp_path), "ATF_FFL_SHOW_ADDRESSES": "1"})
    assert any(c.level == "warn" and "SHOWN" in c.message for c in shown)
    assert failed(check({"ATF_FFL_DATA_DIR": str(tmp_path), "ATF_FFL_ZCTA_FILE": "/nope.txt"}))
    assert SPEC.smoke_tool == "list_status"


def _old_format_cache(tmp_path):
    """A real cache from the fixture, then marked as written by an older schema."""
    import sqlite3

    from ffl_lookup import FFLLookup

    data = tmp_path / "cache"
    FFLLookup(data).update(ffl_file=FIX / "0000-ffl-list.csv", zcta_file=FIX / "zcta.txt")
    con = sqlite3.connect(data / "ffl.sqlite")
    con.execute("UPDATE meta SET value = '1' WHERE key = 'schema'")
    con.commit()
    con.close()
    return Settings(
        data_dir=data,
        import_dir=tmp_path / "incoming",
        show_addresses=False,
        zcta_file=FIX / "zcta.txt",
    )


async def test_old_cache_format_says_how_to_rebuild(tmp_path):
    settings = _old_format_cache(tmp_path)
    server = build_server(settings)
    text = error_text(await call(server, "search_by_zip", {"zip": "00101"}))
    assert "ffl-lookup reindex" in text and "cache format changed" in text
    status = payload(await call(server, "list_status"))
    assert status["ready"] is False and "ffl-lookup reindex" in status["message"]
    checks = check({"ATF_FFL_DATA_DIR": str(settings.data_dir)})
    assert failed(checks) and any("reindex" in c.message for c in checks)


async def test_refresh_without_a_file_reindexes_an_old_cache(tmp_path):
    settings = _old_format_cache(tmp_path)
    server = build_server(settings)
    out = payload(await call(server, "refresh_list", {}))
    assert out["updated"] is True and out["reindexed"] is True
    found = payload(await call(server, "search_by_zip", {"zip": "00101"}))
    assert found["count"] == 2
