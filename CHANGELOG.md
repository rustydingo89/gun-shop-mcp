# Changelog

## Unreleased

**Packaging (ready for PyPI, not published)**
- All five packages now carry full PyPI metadata: README as the long description, SPDX
  `MIT` license with the license file included, author, keywords, classifiers and project
  URLs. Links in the package READMEs are absolute so they work on PyPI.
- Servers pin `gunshop-mcp-common>=0.2,<0.3`; the unneeded `allow-direct-references`
  setting is gone (the ffl-lookup git source stays a dev-only uv source).
- New `release.yml`: PyPI trusted publishing, manual-only and switched off until the
  maintainer enables it. See [docs/releasing.md](docs/releasing.md).
- CI builds every package, runs `twine check --strict`, and installs the servers from the
  built wheels in a clean venv (like a PyPI user would) before running `doctor --demo`.
- A `gun-shop-mcp` bundle package (`packages/bundle`) installs all four servers plus
  common in one step. The (still disabled) release workflow uploads the five server and
  common packages first, then the bundle. CI now installs that bundle from the built wheels.

## 0.2.0 - 2026-12-06

A usability and robustness release, from walking the README as a new user on a clean clone.

### Added

- **Demo mode for every server** (`GUNSHOP_DEMO=1` or `--demo`): built-in fake data, no
  credentials, nothing sent anywhere. atf-ffl gets 30 fake licensees in fake ZIPs, fastbound
  a fake A&D book, gunbroker fake listings and a fake seller, distributor-feed two fake feeds
  with a "yesterday" load so `diff_since_last` has something to show. Results carry
  `"demo_data": true`.
- **Checks:** `<server> --check` (add `--live` for one read-only call to the real service)
  and `gun-shop-mcp doctor` for every server at once. Secret values are never printed.
- **`gun-shop-mcp config`** prints a ready-to-paste client config with absolute paths, for
  Claude Desktop, Cursor (`mcpServers`) or VS Code (`servers`).
- **Setup mode:** a server missing a required setting starts with one `setup_help` tool that
  names the variable, instead of exiting. `--strict` keeps the old exit-with-status-2.
- `--help` lists every environment variable a server reads; `--version`.
- Copy-paste client configs in `examples/clients/`, a 5-minute quickstart
  (`docs/quickstart.md`) and dealer prompts per server (`docs/sample-prompts.md`).
- `scripts/stdio_smoke.py` launches each server over real stdio (or from a client config
  file) and calls its read tools. CI runs it, and the doctor, on every push.
- atf-ffl: `ATF_FFL_ZCTA_FILE`, or a Gazetteer file in the import folder, so `refresh_list`
  can run without downloading the Census file. The import folder is created at startup.
- distributor-feed: local file feeds load automatically on first use.
- gunbroker: an expired access token triggers one fresh login and a retry.

### Changed

- API errors now say what to do: a 401 names the variables to check, a 429 says when to
  retry, a timeout says so. Secrets stay redacted.
- API calls have a 10-second connect timeout and a 30-second read timeout. Reads retry
  HTTP 429/502/503/504 briefly, honoring `Retry-After` up to 10 seconds; writes are never
  retried. FastBound calls are paced under its published 60 requests per minute.
- Inputs are validated before any request: `YYYY-MM-DD` dates, bounded page sizes, text
  length limits, non-negative prices, ids in every filter.
- Missing-setting messages name the variable, say where to set it, and point at demo mode.
- Placeholder values copied from the example configs (`<your API key>`,
  `/ABSOLUTE/PATH/TO/...`) are refused as unset, so they are never sent to a real API.
- distributor-feed HTTPS downloads follow at most three redirects, refuse `http://`
  redirects, and drop the login when a redirect leaves the original host. Config mistakes
  (bad `skip_rows`, multi-character `delimiter`, unknown `encoding`, non-object entries) are
  clear errors. An unreadable saved snapshot is reloaded instead of crashing. A missing config
  file or unwritable state folder names the setting to fix.
- HTTP request logging (which included query strings) is off, so search terms stay out of
  client logs.
- The client config examples launch servers with `uv --directory ... run --all-packages`
  (or absolute paths), because the bare script names in 0.1.0 were not on a GUI client's
  `PATH` after `uv sync`.
- **ffl-lookup is pinned to tag `v0.2.0`** (`ffl-lookup>=0.2,<0.3`) instead of following
  its `main` branch, so releases are reproducible.
- atf-ffl: a cache written by ffl-lookup 0.1 now gets its own error, naming
  `ffl-lookup reindex`, and `refresh_list` with no file reindexes it from the saved list.
  `list_status` and `--check` report it too.

**Upgrading from 0.1.0:** ffl-lookup 0.2 changed its cache format, so a cache built by
0.1 reports "not ready" until it is rebuilt. Run `ffl-lookup reindex` with the same data
folder, ask the assistant to run `refresh_list` with no file (it reindexes from the saved
list), or import the list file again. The tools' error message says the same.
- `uv.lock` is committed and CI installs with `--locked`. CI runs on `ubuntu-24.04`.

## 0.1.0 - 2026-12-06

First release: shared `gunshop-mcp-common` package plus the atf-ffl, fastbound, gunbroker and
distributor-feed servers. All are read-only by default, every write is preview-first, and
private data stays off by default.
