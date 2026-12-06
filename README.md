# gun-shop-mcp

[![CI](https://github.com/rustydingo89/gun-shop-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/rustydingo89/gun-shop-mcp/actions/workflows/ci.yml)

Open-source [MCP](https://modelcontextprotocol.io) servers for running a small gun shop with an
AI assistant: Grok Bot or any other MCP client. Each server is its own small Python package,
built on the official MCP Python SDK. All of them work over stdio and streamable HTTP.

| Server | What it gives the assistant | Default |
| --- | --- | --- |
| [atf-ffl](packages/atf-ffl) | Search the public ATF FFL list by ZIP, radius or license number (wraps [ffl-lookup](https://github.com/rustydingo89/ffl-lookup)) | read-only, addresses hidden |
| [fastbound](packages/fastbound) | Your FastBound A&D book: items, acquisitions, dispositions, contacts (unofficial) | read-only |
| [gunbroker](packages/gunbroker) | GunBroker.com listing search and item details, plus your own listings (unofficial) | read-only, sandbox |
| [distributor-feed](packages/distributor-feed) | Your distributors' inventory and price feeds: search, stock, prices, what changed | cost hidden |

Here is what that adds up to at the counter: "Who can take a transfer within 30 miles of this
buyer?", "Is serial FAKE0001 still in the book?", "What are Demo 1 pistols going for on
GunBroker?", and "Which distributor has it in stock, and what changed since yesterday's feed?"

## Shared rules

Every server follows the same rules. They live in one shared package
([packages/common](packages/common)), so they cannot drift apart:

1. **Read-only by default.** Write tools are not registered unless the server's
   `*_ALLOW_WRITES` variable is `1`. If a tool does not exist, a model cannot call it.
2. **Preview before every write.** Each write tool takes `confirm`. Without `confirm=true` it
   returns the exact request it would send and sends nothing.
3. **Credentials only from environment variables.** They never appear in tool output and are
   redacted from errors. HTTPS only, and no redirects.
4. **Private data off by default.** Licensee street addresses and phones (atf-ffl) and dealer
   cost (distributor-feed) need an explicit opt-in.
5. **Tools take names and ids, not paths or URLs.** The operator configures sources, and the
   model only picks among them.
6. Read tools carry `readOnlyHint`, and bound-book commits carry `destructiveHint`, so clients
   can ask before running them.

## Install

The repo is a [uv](https://docs.astral.sh/uv/) workspace:

```bash
git clone https://github.com/rustydingo89/gun-shop-mcp && cd gun-shop-mcp
uv sync --all-packages
uv run atf-ffl-mcp --help
```

Or with pip, one server at a time:

```bash
pip install ./packages/common ./packages/distributor-feed
distributor-feed-mcp --help
```

(atf-ffl also needs `pip install git+https://github.com/rustydingo89/ffl-lookup`.)

## Run

```bash
atf-ffl-mcp                                     # stdio (what most clients launch)
atf-ffl-mcp --transport streamable-http --port 8001   # http://127.0.0.1:8001/mcp
```

HTTP mode binds to `127.0.0.1` and has no auth of its own. If you bind elsewhere, put it
behind a proxy that authenticates callers.

## Use it with Grok Bot

Add the servers you want to your MCP client's config. This is a generic `mcpServers` block. Each
server's README lists its variables.

```json
{
  "mcpServers": {
    "atf-ffl": {
      "command": "atf-ffl-mcp",
      "env": { "ATF_FFL_DATA_DIR": "/srv/ffl-lookup" }
    },
    "distributor-feed": {
      "command": "distributor-feed-mcp",
      "env": { "DISTRIBUTOR_FEED_CONFIG": "/srv/feeds/feeds.json" }
    },
    "gunbroker": {
      "command": "gunbroker-mcp",
      "env": { "GUNBROKER_DEV_KEY": "<dev key>", "GUNBROKER_ENV": "sandbox" }
    },
    "fastbound": {
      "command": "fastbound-mcp",
      "env": { "FASTBOUND_MCP_ACCOUNT": "<account number>", "FASTBOUND_MCP_API_KEY": "<api key>" }
    }
  }
}
```

For a client that connects over HTTP, run the server with `--transport streamable-http` and give
the client the URL (`http://127.0.0.1:<port>/mcp`).

Keep the FastBound server, and any server with an opt-in turned on, away from customer-facing
assistants.

## Development

```bash
uv sync --all-packages
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

The tests never touch a live service. FastBound and GunBroker calls go to `httpx.MockTransport`
with invented records. FTP is a fake class, and every feed, list and record is synthetic. The
GitHub Actions workflow is at [`.github/workflows/ci.yml`](.github/workflows/ci.yml).

## Not legal advice

These tools help you look things up and keep records. They do not decide whether a transfer is
lawful. You and your compliance process do.

## Credits and license

Built with Grok: see [BUILT-WITH-GROK.md](BUILT-WITH-GROK.md). MIT licensed: see [LICENSE](LICENSE).
FastBound and GunBroker are trademarks of their owners. These servers are unofficial and
unaffiliated.
