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

## What was not done

- **No Grok API calls were made**, and none of these servers call one. They are built *by*
  Grok, not powered by it. A 2026-12-06 check confirmed there is still no call to
  `api.x.ai` in this repo, so no live xAI test was run here.
- **No live FastBound call was made, and no FastBound account or key was used** at any point.
  Every FastBound test goes to a mock transport with invented ids, serials and contacts. The
  server reads only `FASTBOUND_MCP_*` variables, so it cannot pick up a key exported for
  another tool.
- **No live GunBroker call was made.** Tests use a mock transport with invented listings.
- **No real distributor data.** The sample feeds are invented. They contain no real
  distributor's name, file layout, SKU or cost.
- **No Grok Build cloud agent was used.** Anvil wrote everything directly on the box.
- The CI workflow lives in `.github/workflows/ci.yml` and runs lint and tests on Python 3.10–3.13.

## Live test

December 6, 2026 (America/Chicago). This repo has no runtime xAI / Grok API feature, so no
live API call was made here. The servers talk to FastBound, GunBroker, a local ATF list or a
distributor feed file; they do not call `api.x.ai`.
