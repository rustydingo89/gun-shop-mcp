# Releasing to PyPI

**Status: not published.** The packages build and pass `twine check --strict`, CI installs
the `gun-shop-mcp` bundle from the built wheels on every push, and
[`release.yml`](../.github/workflows/release.yml) is ready but switched off. Nothing is
uploaded until the maintainer does the one-time setup below and turns it on. Do not set
`PYPI_PUBLISH_ENABLED` until that is approved. Tag `v0.2.1` only at publish time, not
before.

## What gets published

Six PyPI projects, all from this repo, released together with the same version. The five
server and common packages are uploaded first; the `gun-shop-mcp` bundle is uploaded after
them, because it depends on them.

| PyPI name | Folder | Command it installs |
| --- | --- | --- |
| `gunshop-mcp-common` | `packages/common` | `gun-shop-mcp` (list, doctor, config) |
| `gunshop-atf-ffl-mcp` | `packages/atf-ffl` | `atf-ffl-mcp` |
| `gunshop-fastbound-mcp` | `packages/fastbound` | `fastbound-mcp` |
| `gunshop-gunbroker-mcp` | `packages/gunbroker` | `gunbroker-mcp` |
| `gunshop-distributor-feed-mcp` | `packages/distributor-feed` | `distributor-feed-mcp` |
| `gun-shop-mcp` | `packages/bundle` | the four servers plus common, in one install |

`gunshop-atf-ffl-mcp` depends on [`ffl-lookup`](https://github.com/rustydingo89/ffl-lookup)
`>=0.2,<0.3`, so **ffl-lookup has to be on PyPI first** (it has its own `release.yml`). The
workspace keeps a git source for ffl-lookup for local development; `[tool.uv.sources]` is not
part of the published metadata.

The repo root is a uv workspace named `gun-shop-mcp-workspace`. It is not a published
package.

## One-time setup (maintainer only)

Nothing below uploads a package. Steps 3 and 4 are on the GitHub side of this repo; they
can be done before the PyPI account exists. Do not do step 5 until publishing is approved.

### 1. Accounts

A PyPI account with 2FA, and one on test.pypi.org. Whose email to use is the maintainer's
call.

### 2. Trusted publishers on PyPI

For **each** of the six names above, add a **pending trusted publisher** on PyPI
(Account → Publishing → "Add a new pending publisher"):

- Owner: `rustydingo89`
- Repository: `gun-shop-mcp`
- Workflow name: `release.yml`
- Environment name: `pypi`

Do the same on test.pypi.org with environment name `testpypi`. No API token is created or
stored anywhere. The first successful upload claims the project name.

### 3. GitHub environments (this repo, no publish)

These are the environments the workflow already refers to. Creating them does not upload
anything and does not turn the workflow on. Do this in the GitHub UI (Settings →
Environments), as the repository owner:

1. Click **New environment**. Name it exactly `pypi`.
2. Under **Required reviewers**, add at least one person who must approve every upload
   (the account that owns this repo is fine). Save the protection rules.
3. Leave **Environment secrets** empty. Trusted publishing uses GitHub's OIDC token, not a
   stored PyPI password or API token.
4. Optional but useful: under **Deployment branches and tags**, limit the environment to
   the default branch, so a workflow run from a fork or a feature branch cannot use it.
5. Repeat steps 1–4 for a second environment named exactly `testpypi`.

The environment names must match the workflow (`pypi` and `testpypi`) and the pending
publishers on PyPI / TestPyPI. A typo here is the usual reason a first publish fails.

### 4. Leave the switch off

Do **not** add or set the repository variable `PYPI_PUBLISH_ENABLED`. Until it is exactly
`true`, a manual run of "Release to PyPI" only builds, runs `twine check --strict`, and
uploads the built files as Actions artifacts. The two publish jobs are skipped.

### 5. When publishing is approved

1. Confirm steps 1–3 are done, including a pending publisher for `gun-shop-mcp` itself.
2. Settings → Secrets and variables → Actions → Variables: add `PYPI_PUBLISH_ENABLED` with
   the value `true`.
3. Follow [Each release](#each-release) below, starting with TestPyPI.

To turn publishing back off, delete the variable or change it to anything other than
`true`.

## Each release

1. Bump `version` in every `packages/*/pyproject.toml` (and `_version.py` in common, and
   `packages/bundle/src/gun_shop_mcp/__init__.py`), update `CHANGELOG.md`, tag `vX.Y.Z`.
   Do not tag until the publish is ready.
2. Actions, "Release to PyPI", Run workflow, target `testpypi`. A required reviewer must
   approve each of the two upload jobs (servers and common first, then the bundle). Check
   the project pages and try
   `uvx --from gun-shop-mcp --index https://test.pypi.org/simple/ gun-shop-mcp doctor --demo`.
3. Run it again with target `pypi`.

Until step 5 of the setup, a manual run only builds and checks.

## Check locally

```bash
uv build --all-packages -o /tmp/dist
uvx twine check --strict /tmp/dist/*
```
