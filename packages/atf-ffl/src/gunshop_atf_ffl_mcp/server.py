"""ATF FFL list MCP server. A thin wrapper over the ``ffl_lookup`` library.

Environment:

``ATF_FFL_DATA_DIR``        cache directory (default: ffl-lookup's default)
``ATF_FFL_IMPORT_DIR``      the only directory ``refresh_list`` may read a list from
                            (default ``<data dir>/incoming``)
``ATF_FFL_SHOW_ADDRESSES``  ``1`` to include street, ZIP, phone and mailing address in
                            results. Off by default: many licensees are home-based.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ffl_lookup import FetchError, FFLLookup, LookupInputError, StoreError
from ffl_lookup.fetch import ATF_PAGE
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from gunshop_mcp_common import env_flag, env_str, serve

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

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        data = env_str("ATF_FFL_DATA_DIR", None, env)
        lookup = FFLLookup(data)
        imp = env_str("ATF_FFL_IMPORT_DIR", None, env)
        return cls(
            data_dir=lookup.data_dir,
            import_dir=Path(imp) if imp else lookup.data_dir / "incoming",
            show_addresses=env_flag("ATF_FFL_SHOW_ADDRESSES", env),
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


def build_server(settings: Settings | None = None) -> MCPServer:
    settings = settings or Settings.from_env()
    ffl = FFLLookup(settings.data_dir)
    server = MCPServer("atf-ffl", version="0.1.0", instructions=INSTRUCTIONS)

    def run_search(**kw) -> dict:
        try:
            return ffl.search(include_addresses=settings.show_addresses, **kw).to_dict()
        except LookupInputError as exc:
            raise ToolError(str(exc)) from None
        except StoreError:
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

        With no ffl_file, makes one plain direct-download attempt from atf.gov. ATF often
        declines those; the error then explains the manual steps. A failed refresh keeps the
        current list.
        """
        path = _resolve_import(settings, ffl_file) if ffl_file else None
        try:
            report = ffl.update(ffl_file=path, min_rows=1000 if path else None)
        except (FetchError, StoreError) as exc:
            raise ToolError(str(exc)) from None
        return {"updated": True, **report.to_dict()}

    return server


def main(argv: list | None = None) -> int:
    return serve("atf-ffl-mcp", build_server, argv)


if __name__ == "__main__":
    raise SystemExit(main())
