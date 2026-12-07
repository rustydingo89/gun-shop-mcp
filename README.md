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

## Try it in 5 minutes, no accounts needed

Every server has a **demo mode** with built-in fake data: fake licensees in fake ZIP codes, a
fake A&D book, fake GunBroker listings and fake distributor feeds. Nothing is sent anywhere.

```bash
git clone https://github.com/rustydingo89/gun-shop-mcp && cd gun-shop-mcp
uv sync --all-packages                 # needs uv: https://docs.astral.sh/uv/
uv run gun-shop-mcp doctor --demo      # all four servers: "ready", plus one real tool call each
uv run gun-shop-mcp config --demo      # prints a ready-to-paste MCP client config
```

Paste the printed config into Claude Desktop, Cursor, Grok Bot or any MCP client, restart it,
and ask "Which FFLs within 15 miles of ZIP 00101 can take a transfer?"

- Step by step, including VS Code and switching to real data: [docs/quickstart.md](docs/quickstart.md)
- Things to ask: [docs/sample-prompts.md](docs/sample-prompts.md)
- Copy-paste client configs: [examples/clients](examples/clients)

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

The repo is a [uv](https://docs.astral.sh/uv/) workspace. uv installs a matching Python if
you do not have one.

```bash
git clone https://github.com/rustydingo89/gun-shop-mcp && cd gun-shop-mcp
uv sync --all-packages
uv run gun-shop-mcp list
```

Or with pip, all four servers plus the shared helpers in one step (Python 3.10+):

```bash
pip install ./packages/bundle
gun-shop-mcp list
```

Or one server at a time: `pip install ./packages/common ./packages/distributor-feed`.

atf-ffl also needs its library, pinned to the release these servers are tested with:
`pip install "git+https://github.com/rustydingo89/ffl-lookup@v0.2.0"`. With `uv pip`, add
`--no-sources` so it does not apply the workspace's own source settings.

Not on PyPI yet. When it is, `pip install gun-shop-mcp` will do the same as installing the
bundle above. The packages are ready (see [docs/releasing.md](docs/releasing.md)); publishing
is the maintainer's call. The plan is in [ROADMAP.md](ROADMAP.md).

## Run and check

```bash
uv run atf-ffl-mcp                    # stdio (what most clients launch)
uv run atf-ffl-mcp --demo             # built-in fake data, no settings needed
uv run atf-ffl-mcp --check            # check the settings and make one local test call
uv run fastbound-mcp --check --live   # also make one read-only call to the real service
uv run atf-ffl-mcp --transport streamable-http --port 8001   # http://127.0.0.1:8001/mcp
uv run gun-shop-mcp doctor            # check every server at once
```

`<server> --help` lists every environment variable that server reads.

HTTP mode binds to `127.0.0.1` and has no auth of its own. If you bind elsewhere, put it
behind a proxy that authenticates callers.

## Connect an MCP client

The easy way: `uv run gun-shop-mcp config` prints an `mcpServers` block with absolute paths
for your machine (`--demo` for demo mode, `--client vscode` for VS Code, or name the servers
you want). By hand, each entry looks like this:

```json
{
  "mcpServers": {
    "fastbound": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/gun-shop-mcp", "run", "--all-packages", "fastbound-mcp"],
      "env": { "FASTBOUND_MCP_ACCOUNT": "<account number>", "FASTBOUND_MCP_API_KEY": "<api key>" }
    }
  }
}
```

Full copy-paste files for Claude Desktop, Cursor and VS Code are in
[examples/clients](examples/clients). Each server's README lists its variables.

For a client that connects over HTTP, run the server with `--transport streamable-http` and give
the client the URL (`http://127.0.0.1:<port>/mcp`).

Keep the FastBound server, and any server with an opt-in turned on, away from customer-facing
assistants.

## When something is wrong

- **A missing setting never crashes the server.** It prints one line naming the variable and
  how to set it, then starts with a single `setup_help` tool, so your client shows the fix
  instead of "server disconnected". Use `--strict` to exit with status 2 instead.
- **Errors say what to do.** A rejected key names the variable to check; a rate limit says
  when to retry; a timeout says so. Secret values are never shown.
- **Calls are bounded.** API calls time out (10 s to connect, 30 s to answer), HTTP 429 and
  503 are retried briefly with `Retry-After`, and FastBound calls stay under its published 60
  per minute. Writes are never retried, so nothing is sent twice.
- **Inputs are checked before anything is sent:** dates must be `YYYY-MM-DD`, page sizes are
  bounded, text has a length limit, and ids are validated before they go into a URL.
- **Request URLs stay out of logs.** Search terms can be names or serials, so HTTP request
  logging is off.

## Development

```bash
uv sync --all-packages --locked
uv run ruff check . && uv run ruff format --check .
uv run pytest
uv run python scripts/stdio_smoke.py   # launch each server over real stdio and call its tools
```

The tests never touch a live service. FastBound and GunBroker calls go to `httpx.MockTransport`
with invented records. FTP is a fake class, and every feed, list and record is synthetic. The
end-to-end tests launch the installed console scripts over real stdio and streamable HTTP in
demo mode, and load the shipped client configs. The GitHub Actions workflow is at
[`.github/workflows/ci.yml`](.github/workflows/ci.yml).

`atf-ffl` depends on [ffl-lookup](https://github.com/rustydingo89/ffl-lookup) pinned to tag
`v0.2.0` (in `packages/atf-ffl/pyproject.toml` and `uv.lock`), so changes on ffl-lookup's main
branch cannot break these servers until the pin is moved on purpose.

**Upgrading from 0.1.0:** ffl-lookup 0.2 changed its cache format, so a cache built by
0.1 reports "not ready" until it is rebuilt. Run `ffl-lookup reindex` with the same data
folder, ask the assistant to run `refresh_list` with no file (it reindexes from the saved
list), or import the list file again. The tools' error message says the same.

## Roadmap

What's next, and what shipped each week: [ROADMAP.md](ROADMAP.md). Fixes and features land weekly with tests.

## Not legal advice

These tools help you look things up and keep records. They do not decide whether a transfer is
lawful. You and your compliance process do.

## Credits and license

Built with Grok: see [BUILT-WITH-GROK.md](BUILT-WITH-GROK.md). MIT licensed: see [LICENSE](LICENSE).
FastBound and GunBroker are trademarks of their owners. These servers are unofficial and
unaffiliated.
