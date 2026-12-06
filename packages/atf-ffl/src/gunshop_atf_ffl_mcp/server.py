"""ATF FFL list MCP server. A thin wrapper over the ``ffl_lookup`` library.

Environment:

``ATF_FFL_DATA_DIR``        cache directory (default: ffl-lookup's default)
``ATF_FFL_IMPORT_DIR``      the only directory ``refresh_list`` may read a list from
                            (default ``<data dir>/incoming``)
``ATF_FFL_SHOW_ADDRESSES``  ``1`` to include street, ZIP, phone and mailing address in
                            results. Off by default: many licensees are home-based.
``ATF_FFL_ZCTA_FILE``       optional local Census ZCTA Gazetteer file for refresh_list
                            (otherwise a ``*_Gaz_zcta_national.*`` file in the import folder,
                            otherwise ffl-lookup downloads it once a year)
``GUNSHOP_DEMO``            ``1`` to search a built-in fake list instead (no download needed)
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ffl_lookup import FetchError, FFLLookup, LookupInputError, StoreError
from ffl_lookup.fetch import ATF_PAGE
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from gunshop_mcp_common import (
    Check,
    EnvVar,
    ServerSpec,
    __version__,
    demo_enabled,
    env_flag,
    env_str,
    is_placeholder,
    serve,
)
from gunshop_mcp_common.config import placeholder_error
from gunshop_mcp_common.doctor import env_checks

DEMO_DIR = Path(__file__).resolve().parent / "demo"
ENV = (
    EnvVar("ATF_FFL_DATA_DIR", "where the searchable cache lives", default="~/.cache/ffl-lookup"),
    EnvVar(
        "ATF_FFL_IMPORT_DIR",
        "the only folder refresh_list reads from",
        default="<data dir>/incoming",
    ),
    EnvVar("ATF_FFL_SHOW_ADDRESSES", "1 adds street, ZIP and phone to results", default="off"),
    EnvVar("ATF_FFL_ZCTA_FILE", "local Census ZCTA Gazetteer file for refresh_list"),
)
DEMO_NOTE = """DEMO MODE: this is a built-in list of 30 FAKE licensees in fake ZIP codes
00101-00112 (state ZZ). Say so when you show results. refresh_list is off in demo mode."""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
REFRESH = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True)

INSTRUCTIONS = """Search the public ATF list of Federal Firearms Licensees.
Results show business name, city, state, license type and license number. Distances are
ZIP-centroid estimates. The list does not show SOT/NFA status. Confirm a license with the
dealer before shipping. To load a new month, the operator downloads the list from atf.gov and
saves it in the import folder; then call refresh_list with its file name."""


@dataclass
class Settings:
    data_dir: Path | None
    import_dir: Path
    show_addresses: bool
    zcta_file: Path | None = None
    demo: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        for name in ("ATF_FFL_DATA_DIR", "ATF_FFL_IMPORT_DIR", "ATF_FFL_ZCTA_FILE"):
            if is_placeholder(env_str(name, None, env)):
                raise placeholder_error(name)
        data = env_str("ATF_FFL_DATA_DIR", None, env)
        lookup = FFLLookup(Path(data).expanduser() if data else None)
        imp = env_str("ATF_FFL_IMPORT_DIR", None, env)
        zcta = env_str("ATF_FFL_ZCTA_FILE", None, env)
        return cls(
            data_dir=lookup.data_dir,
            import_dir=Path(imp).expanduser() if imp else lookup.data_dir / "incoming",
            show_addresses=env_flag("ATF_FFL_SHOW_ADDRESSES", env),
            zcta_file=Path(zcta).expanduser() if zcta else None,
        )

    @classmethod
    def demo_settings(cls, env: Mapping[str, str] | None = None) -> Settings:
        """A throwaway cache built from the bundled fake list."""
        data = Path(tempfile.mkdtemp(prefix="gun-shop-mcp-demo-ffl-"))
        FFLLookup(data).update(
            ffl_file=DEMO_DIR / "demo-ffl-list.csv",
            zcta_file=DEMO_DIR / "demo-zcta.txt",
            min_rows=1,
        )
        return cls(
            data_dir=data,
            import_dir=data / "incoming",
            show_addresses=env_flag("ATF_FFL_SHOW_ADDRESSES", env),
            demo=True,
        )


def _resolve_import(settings: Settings, name: str) -> Path:
    """Only files directly inside the import folder; no paths, no traversal."""
    if not name or Path(name).name != name or name.startswith("."):
        raise ToolError("Give just the file name of a list saved in the import folder.")
    root = settings.import_dir.resolve()
    path = (root / name).resolve()
    if path.parent != root or not path.is_file():
        raise ToolError(f"No file named {name!r} in the import folder ({root}).")
    return path


OLD_CACHE = (
    "The FFL cache was built by an older ffl-lookup (0.1), and the cache format changed in "
    "ffl-lookup 0.2, so it reports not ready. Rebuild it once: run `ffl-lookup reindex` "
    "with the same data folder (ATF_FFL_DATA_DIR), or call refresh_list with no file to "
    "reindex from the saved list, or import the list file again with refresh_list."
)


def _old_cache(status) -> bool:
    """A cache file exists but was written by another ffl-lookup version."""
    return not status.ready and "different version" in (getattr(status, "message", "") or "")


def _zcta_for_refresh(settings: Settings) -> Path | None:
    """A local ZCTA Gazetteer if the operator supplied one, so refresh_list needs no download."""
    if settings.zcta_file:
        if not settings.zcta_file.is_file():
            raise ToolError(f"ATF_FFL_ZCTA_FILE points to {settings.zcta_file}, which is missing.")
        return settings.zcta_file
    if settings.import_dir.is_dir():
        found = sorted(settings.import_dir.glob("*_Gaz_zcta_national.*"))
        if found:
            return found[-1]
    return None


def build_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or Settings.from_env()
    ffl = FFLLookup(settings.data_dir)
    if not settings.demo:
        # list_status still reports where the folder should be if this fails
        with contextlib.suppress(OSError):
            settings.import_dir.mkdir(parents=True, exist_ok=True)
    instructions = DEMO_NOTE + "\n\n" + INSTRUCTIONS if settings.demo else INSTRUCTIONS
    server = MCPServer("atf-ffl", version=__version__, instructions=instructions)

    def run_search(**kw) -> dict:
        if kw.get("name") is not None and len(str(kw["name"])) > 100:
            raise ToolError("name is too long (limit 100 characters).")
        try:
            out = ffl.search(include_addresses=settings.show_addresses, **kw).to_dict()
            return {"demo_data": True, **out} if settings.demo else out
        except LookupInputError as exc:
            raise ToolError(str(exc)) from None
        except StoreError:
            if _old_cache(ffl.status()):
                raise ToolError(OLD_CACHE) from None
            raise ToolError(
                "No FFL list is loaded yet. Ask the operator to download the monthly list from "
                f"{ATF_PAGE}, save it in the import folder, then call refresh_list."
            ) from None

    @server.tool(annotations=READ)
    def search_by_zip(
        zip: str,  # noqa: A002
        transfer_capable: bool = False,
        name: str | None = None,
        limit: int = 25,
    ) -> dict:
        """Licensees in one ZIP code (5 digits), or in a 3-digit ZIP area.

        transfer_capable keeps only license types that can receive a shipped transfer.
        """
        return run_search(zip=zip, transfer_capable=transfer_capable, name=name, limit=limit)

    @server.tool(annotations=READ)
    def search_radius(
        zip: str,  # noqa: A002
        radius_miles: float = 25,
        transfer_capable: bool = True,
        name: str | None = None,
        state: str | None = None,
        limit: int = 25,
    ) -> dict:
        """Licensees within radius_miles (1-500) of a 5-digit ZIP, nearest first.

        Distances are ZIP-centroid estimates. transfer_capable defaults to true.
        """
        return run_search(
            zip=zip,
            radius=radius_miles,
            transfer_capable=transfer_capable,
            name=name,
            state=state,
            limit=limit,
        )

    @server.tool(annotations=READ)
    def lookup_license(license_number: str, contains: bool = False, limit: int = 25) -> dict:
        """Look up an FFL number: full (1-57-017-01-7M-12345), leading parts (1-57),
        X/* wildcards, a 5-digit sequence number, or with contains=true any substring."""
        return run_search(license=license_number, contains=contains, limit=limit)

    @server.tool(annotations=READ)
    def list_status() -> dict:
        """Which list is loaded, how many licensees, how old it is, and where to put a new file."""
        status = ffl.status().to_dict()
        status.pop("path", None)
        if settings.demo:
            status["demo_data"] = True
        if _old_cache(ffl.status()):
            status["message"] = OLD_CACHE
        files = []
        if settings.import_dir.is_dir():
            files = sorted(p.name for p in settings.import_dir.glob("*.csv"))
        return {
            **status,
            "addresses_shown": settings.show_addresses,
            "import_folder": str(settings.import_dir),
            "files_in_import_folder": files,
            "how_to_update": (
                f"Download the newest list from {ATF_PAGE} in a browser, save it in the import "
                "folder, then call refresh_list with its file name."
            ),
        }

    @server.tool(annotations=REFRESH)
    def refresh_list(ffl_file: str | None = None) -> dict:
        """Rebuild the cache from a list file in the import folder (the normal path).

        With no ffl_file: if the cache is from an older ffl-lookup, rebuilds it from the saved
        list (reindex); otherwise makes one plain direct-download attempt from atf.gov. ATF often
        declines those; the error then explains the manual steps. A failed refresh keeps the
        current list.
        """
        if settings.demo:
            raise ToolError(
                "Demo mode uses a fixed fake list, so refresh_list is off. Unset GUNSHOP_DEMO "
                "to load the real monthly ATF list."
            )
        path = _resolve_import(settings, ffl_file) if ffl_file else None
        zcta = _zcta_for_refresh(settings)
        if path is None and _old_cache(ffl.status()):
            try:
                report = ffl.reindex(zcta_file=zcta)
            except (FetchError, StoreError) as exc:
                raise ToolError(f"Reindex failed: {exc}") from None
            return {"updated": True, "reindexed": True, **report.to_dict()}
        try:
            report = ffl.update(ffl_file=path, zcta_file=zcta, min_rows=1000 if path else None)
        except (FetchError, StoreError) as exc:
            raise ToolError(str(exc)) from None
        return {"updated": True, **report.to_dict()}

    return server


def create(env: Mapping[str, str] | None = None) -> MCPServer:
    """Build the server from environment variables (demo mode if GUNSHOP_DEMO=1)."""
    env = os.environ if env is None else env
    if demo_enabled(env):
        return build_server(Settings.demo_settings(env))
    return build_server(Settings.from_env(env))


def check(env: Mapping[str, str]) -> list:
    demo = demo_enabled(env)
    out = env_checks(ENV, env, demo=demo)
    if demo:
        return out
    settings = Settings.from_env(env)
    status = FFLLookup(settings.data_dir).status()
    if _old_cache(status):
        out.append(Check("error", OLD_CACHE))
    elif not status.ready:
        out.append(
            Check(
                "warn",
                f"No FFL list loaded yet. Download the monthly list from "
                f"{ATF_PAGE}, save it in {settings.import_dir}, then ask the "
                "assistant to run refresh_list with its file name.",
            )
        )
    else:
        level = "warn" if status.stale else "ok"
        out.append(
            Check(
                level,
                f"List {status.source or '?'} loaded: {status.dealer_count} "
                f"licensees, {status.age_days} days old.",
            )
        )
    files = (
        sorted(p.name for p in settings.import_dir.glob("*.csv"))
        if (settings.import_dir.is_dir())
        else []
    )
    out.append(
        Check(
            "info",
            f"Import folder {settings.import_dir}: "
            f"{', '.join(files) if files else 'no .csv files yet'}.",
        )
    )
    if settings.zcta_file and not settings.zcta_file.is_file():
        out.append(Check("error", f"ATF_FFL_ZCTA_FILE: no file at {settings.zcta_file}."))
    if settings.show_addresses:
        out.append(Check("warn", "Addresses are SHOWN. Use only with a private, local assistant."))
    else:
        out.append(Check("ok", "Addresses are hidden."))
    return out


SPEC = ServerSpec(
    name="atf-ffl",
    script="atf-ffl-mcp",
    summary="Search the public ATF FFL list by ZIP, radius or license number.",
    env=ENV,
    create=create,
    check=check,
    smoke_tool="list_status",
    smoke_offline=True,
)


def main(argv: list | None = None) -> int:
    return serve("atf-ffl-mcp", create, argv, spec=SPEC)


if __name__ == "__main__":
    raise SystemExit(main())
