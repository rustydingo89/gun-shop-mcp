# Releasing to PyPI

**Status: not published.** The packages build and pass `twine check --strict`, CI installs
them from the built wheels on every push, and [`release.yml`](../.github/workflows/release.yml)
is ready but switched off. Nothing is uploaded until the maintainer does the one-time setup
below and turns it on.

## What gets published

Five PyPI projects, all from this repo, released together with the same version:

| PyPI name | Folder | Command it installs |
| --- | --- | --- |
| `gunshop-mcp-common` | `packages/common` | `gun-shop-mcp` (list, doctor, config) |
| `gunshop-atf-ffl-mcp` | `packages/atf-ffl` | `atf-ffl-mcp` |
| `gunshop-fastbound-mcp` | `packages/fastbound` | `fastbound-mcp` |
| `gunshop-gunbroker-mcp` | `packages/gunbroker` | `gunbroker-mcp` |
| `gunshop-distributor-feed-mcp` | `packages/distributor-feed` | `distributor-feed-mcp` |

`gunshop-atf-ffl-mcp` depends on [`ffl-lookup`](https://github.com/rustydingo89/ffl-lookup)
`>=0.2,<0.3`, so **ffl-lookup has to be on PyPI first** (it has its own `release.yml`). The
workspace keeps a git source for ffl-lookup for local development; `[tool.uv.sources]` is not
part of the published metadata.

## One-time setup (maintainer only)

1. A PyPI account with 2FA, and one on test.pypi.org.
2. For each name above, add a **pending trusted publisher** on PyPI
   (Account, Publishing, "Add a new pending publisher"):
   owner `rustydingo89`, repository `gun-shop-mcp`, workflow `release.yml`,
   environment `pypi`. Do the same on test.pypi.org with environment `testpypi`.
   No API token is created or stored anywhere.
3. In this repo's settings, create environments `pypi` and `testpypi`, each with a
   required reviewer so every upload waits for a human click.
4. Set the repository variable `PYPI_PUBLISH_ENABLED` to `true`.

## Each release

1. Bump `version` in every `packages/*/pyproject.toml` (and `_version.py` in common), update
   `CHANGELOG.md`, tag `vX.Y.Z`.
2. Actions, "Release to PyPI", Run workflow, target `testpypi`. Check the project pages and
   try `uvx --from gunshop-atf-ffl-mcp --index https://test.pypi.org/simple/ atf-ffl-mcp --demo --check`.
3. Run it again with target `pypi`.

Until step 4 of the setup, a manual run only builds and checks.

## Check locally

```bash
uv build --all-packages -o /tmp/dist
uvx twine check --strict /tmp/dist/*
```
