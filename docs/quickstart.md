# Quickstart: first tool call in 5 minutes

You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. Nothing else:
uv fetches a matching Python for you. No accounts or keys are needed for the demo.

## 1. Clone and install (about 1 minute)

```bash
git clone https://github.com/rustydingo89/gun-shop-mcp && cd gun-shop-mcp
uv sync --all-packages
```

## 2. Check that everything works (10 seconds)

```bash
uv run gun-shop-mcp doctor --demo
```

You should see `ready` for all four servers, each with a line like
`5 tools listed; list_status worked`. That line is a real MCP tool call, made in-process.

## 3. Connect your MCP client (2 minutes)

Print a config with the absolute paths for your machine already filled in:

```bash
uv run gun-shop-mcp config --demo                   # Claude Desktop or Cursor
uv run gun-shop-mcp config --client vscode --demo   # VS Code
```

Paste the output into your client's config file and restart the client:

| Client | Where the config goes |
| --- | --- |
| Claude Desktop | Settings > Developer > Edit Config (`claude_desktop_config.json`) |
| Cursor | `~/.cursor/mcp.json` (every project) or `.cursor/mcp.json` (one project) |
| VS Code | `.vscode/mcp.json` in your workspace |
| Grok Bot or another client | its `mcpServers` block; the entries are the same |

If your client already has other servers, merge the entries into its existing
`mcpServers` (or `servers`) block instead of replacing the file.

Prefer to edit by hand? Copy-paste versions are in [examples/clients](../examples/clients).

## 4. Ask something (1 minute)

Try these in your client's chat:

- "Which FFLs within 15 miles of ZIP 00101 can take a transfer?"
- "Is serial FAKE0001 still in the book?"
- "What are Example Arms Demo 1 pistols going for on GunBroker?"
- "Which distributor has UPC 000000000017 in stock, and what changed since yesterday's feed?"

Every answer in demo mode is marked `"demo_data": true` and comes from invented records:
fake licensees in fake ZIP codes 00101-00112, a fake A&D book, fake listings and fake feeds.

More prompts: [sample-prompts.md](sample-prompts.md).

## 5. Switch to your real data

Remove `GUNSHOP_DEMO` from a server's `env` block and add that server's settings. To print
a config with placeholders to fill in:

```bash
uv run gun-shop-mcp config fastbound gunbroker
```

Then check it before you restart the client:

```bash
uv run gun-shop-mcp doctor              # all servers, no network calls
uv run fastbound-mcp --check --live     # one server, plus one read-only call to the real API
```

`--check` prints every setting it sees, with secret values hidden, and says exactly what is
missing. If a server starts without a required setting, your client shows one tool,
`setup_help`, which explains what to set.

What each server needs:

| Server | Settings |
| --- | --- |
| atf-ffl | Nothing. Download the monthly list from atf.gov into the import folder, then ask the assistant to "refresh the FFL list from <file name>". See [packages/atf-ffl](../packages/atf-ffl). |
| distributor-feed | `DISTRIBUTOR_FEED_CONFIG`: a feeds JSON file. Start from [examples/feeds.json](../packages/distributor-feed/examples/feeds.json). |
| fastbound | `FASTBOUND_MCP_ACCOUNT` and `FASTBOUND_MCP_API_KEY`. |
| gunbroker | `GUNBROKER_DEV_KEY` (sandbox by default). Add `GUNBROKER_USERNAME` and `GUNBROKER_PASSWORD` for your own listings. |

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Client says it cannot find `uv` or the command | GUI apps get a short `PATH`. Use the output of `gun-shop-mcp config` (absolute paths), or put the full path to `uv` in `command`. |
| The only tool is `setup_help` | A required setting is missing. Call it, or run `<server> --check`. |
| `No FFL list is loaded yet` | Normal for atf-ffl before the first import. Follow the steps in the message. |
| Anything else | `uv run gun-shop-mcp doctor`; add `GUNSHOP_DEBUG=1` to a server's env to get a full traceback in the client's log. |
