# Built with Grok

These servers were designed, written, tested and documented by a Grok Bot agent. This file says
what that means, and what was *not* done. All dates are America/Chicago.

## Who did what

| Agent | Role |
| --- | --- |
| **Anvil**, a Grok Bot agent on the owner's box | Read the public API docs, designed the shared safety rules, wrote all five packages, their tests and docs, and ran the checks. |
| **Forge**, a Grok Bot agent that built one dealer's store checkout | Did not write code here. The atf-ffl server wraps `ffl-lookup`, whose ATF list handling credits Forge's earlier work (see that repo's BUILT-WITH-GROK.md). |

## Timeline

| Date | What happened |
| --- | --- |
| 2026-12-06 | The owner asks for open-source MCP servers a small shop can use. Anvil first reshapes `ffl-lookup` into an importable library so a server can wrap it. |
| 2026-12-06 | Anvil reads FastBound's public OpenAPI spec and integration guide and GunBroker's public REST API help. Then it writes the shared package and the four servers on MCP Python SDK 2.x, each with in-process MCP client tests. |
| 2026-12-06 | The owner's review makes the atf-ffl server private by default (no addresses unless an env var opts in) and makes the manual ATF download the primary path. Anvil applies both here and in `ffl-lookup`. |
| 2026-12-06 | v0.2.0. The owner asks for every project to be walked as a user and made robust. Anvil follows the README on a clean clone, drives each server over real stdio and through client configs, fixes what it hits, and adds demo mode, checks, a config generator, a quickstart and sample prompts. |
| 2026-12-06 | Week 1 of a weekly improvement cycle ([ROADMAP.md](ROADMAP.md)). A Grok Bot executor helper preps all five packages for PyPI: metadata, absolute README links, `uv build` plus `twine check --strict`, a clean-venv install from the built wheels in CI, and a switched-off trusted-publishing workflow. Nothing was uploaded; publishing is the owner's call. |
| 2026-12-06 | Same week: a Grok Bot executor helper adds a `gun-shop-mcp` bundle package so one install pulls in all four servers plus common. The release workflow (still off) uploads the bundle after the others. Nothing was uploaded. |

## How it was built

- **From public documentation only.** The FastBound server's endpoints, auth (Basic: account
  number and API key), `X-AuditUser` rule and contact required fields come from
  `cloud.fastbound.com/swagger` and FastBound's public integration guide. The GunBroker
  server's endpoints, `X-DevKey`/`X-AccessToken` headers, sandbox host and editable fields come
  from `api.gunbroker.com/User/Help`.
- **Safety in one place.** The write gate, confirm-or-preview, redaction and HTTP client are
  in `packages/common`, and every server uses them.
- **Tests through a real MCP client.** Most tests start the server in-process with the SDK's
  `Client`, list its tools and call them, so tool schemas and annotations are tested along with
  behavior. Anvil also ran one server over real stdio and over streamable HTTP as a smoke test.
- **One bug found by its own test.** A test of a failing FTP feed made a real connection
  attempt to an unreachable `.invalid` host and hung for two minutes. It now uses a fake.

## The 0.2.0 walkthrough

What Anvil actually ran, and what it found:

- **Clean clone, README exactly.** `uv sync --all-packages` and each `--help` worked, but the
  README's client config used bare script names (`"command": "atf-ffl-mcp"`), which are not on
  a GUI client's `PATH` after `uv sync`. Without credentials, three servers exited at startup,
  which a client shows only as a dead server. atf-ffl could not be tried at all without a real
  monthly ATF list, and `refresh_list` needed a Census download even for a local file.
- **Real stdio, real clients.** Each server was launched as a subprocess over stdio with the MCP
  Python SDK client and with the MCP Inspector CLI (`@modelcontextprotocol/inspector --cli`),
  tools were listed, and every read tool was called against demo fixtures. The shipped Claude
  Desktop, Cursor and VS Code configs are launched the same way by `scripts/stdio_smoke.py`,
  in CI too. One server was also driven over streamable HTTP.
- **Found along the way:** httpx was logging full request URLs, query strings included, to
  stderr (so into client logs); a 429 on a write would have been retried; the distributor
  feed's HTTPS download followed any redirect with the login attached.
- **One mistake, now guarded against.** While testing the placeholder client config
  (`examples/clients/claude-desktop.json`), the gunbroker server sent the example text
  `<your GunBroker developer key>` as its key to GunBroker's public sandbox API, and got
  HTTP 401. No credential and no account were involved. Servers now refuse example
  placeholders (`<...>` values and `/ABSOLUTE/PATH/TO` paths) before sending anything, and a
  test launches that config to prove every server stays in setup mode.
- **Fixed** as listed in [CHANGELOG.md](CHANGELOG.md), each with tests. The suite went from
  60 to 142 tests.
- `ffl-lookup` was pinned to tag `v0.1.0` while another job changed ffl-lookup's main branch,
  then moved to tag `v0.2.0` (commit `66961ae`) once that release was out and the atf-ffl
  tests passed against it. ffl-lookup 0.2 changed its cache format, so the atf-ffl server now
  tells users with a 0.1 cache to run `ffl-lookup reindex`.

## What was not done

- **No Grok API calls were made**, and none of these servers call one. They are built *by*
  Grok, not powered by it. A 2026-12-06 check confirmed there is still no call to
  `api.x.ai` in this repo, so no live xAI test was run here.
- **No live FastBound call was made, and no FastBound account or key was used** at any point.
  Every FastBound test goes to a mock transport with invented ids, serials and contacts. The
  server reads only `FASTBOUND_MCP_*` variables, so it cannot pick up a key exported for
  another tool.
- **No live GunBroker call was made with a real key or account.** Tests use a mock transport
  with invented listings. The single placeholder request described above is the only time
  anything reached GunBroker's sandbox.
- **The `--live` checks were never run against a real service.** They exist for operators; in
  this repo they are tested only against mock transports.
- **The demo data is invented:** fake licensees in fake ZIP codes 00101-00112 (state `ZZ`), a
  fake A&D book, fake listings and sellers, fake feeds. None of it comes from a real shop,
  distributor, FastBound account or GunBroker listing.
- **No real distributor data.** The sample feeds are invented. They contain no real
  distributor's name, file layout, SKU or cost.
- **No Grok Build cloud agent was used.** Anvil wrote everything directly on the box.
- The CI workflow lives in `.github/workflows/ci.yml` and runs lint and tests on Python 3.10–3.13.

## Live test

December 6, 2026 (America/Chicago). This repo has no runtime xAI / Grok API feature, so no
live API call was made here. The servers talk to FastBound, GunBroker, a local ATF list or a
distributor feed file; they do not call `api.x.ai`.
