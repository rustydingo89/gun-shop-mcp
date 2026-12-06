# distributor-feed MCP server

Load the inventory and price feeds your distributors send you (CSV or any delimited text, from
a local file, HTTPS, FTP or FTPS), map their columns once, then ask about stock and prices across
all of them.

## Tools

| Tool | What it does |
| --- | --- |
| `list_feeds` | Configured feeds and when each was last loaded. |
| `load_feed` | Fetch and parse one feed. The previous load is kept for `diff_since_last`. |
| `search_items` | Search loaded feeds by words in SKU, UPC, brand, model, description or category. Optional `in_stock_only`. |
| `check_stock` | Quantity at each distributor for one SKU or UPC. |
| `price_lookup` | MSRP and MAP at each distributor, plus dealer cost if enabled (cheapest first). |
| `diff_since_last` | New and dropped SKUs, back-in-stock and out-of-stock items, quantity and price changes since the previous load. |

## Try it and check it

```bash
uv run distributor-feed-mcp --demo     # two fake feeds, already loaded, with yesterday's load for diffs
uv run distributor-feed-mcp --check    # config file, each feed's source and login variables, state folder, cost setting
```

In an MCP client config, demo mode is `"env": {"GUNSHOP_DEMO": "1"}`. Demo results carry
`"demo_data": true`. If a required setting is missing, the server still starts, with one tool,
`setup_help`, that names the variable to set.

## Config

A JSON file maps each feed's columns to the fields `sku` (required), `upc`, `manufacturer`,
`model`, `description`, `category`, `quantity`, `cost`, `msrp` and `map`. See
[examples/feeds.json](https://github.com/rustydingo89/gun-shop-mcp/blob/main/packages/distributor-feed/examples/feeds.json), which uses the two **fake** sample feeds in
`examples/feeds/`:

```json
{
  "feeds": {
    "example-wholesale": {
      "source": "feeds/example-wholesale.csv",
      "columns": {"sku": "Item #", "upc": "UPC", "quantity": "Qty", "cost": "Dealer",
                  "msrp": "MSRP", "map": "MAP"}
    },
    "remote-example": {
      "source": "ftps://feeds.example.invalid/export/inventory.csv",
      "username_env": "REMOTE_EXAMPLE_FEED_USER",
      "password_env": "REMOTE_EXAMPLE_FEED_PASS",
      "columns": {"sku": "SKU", "quantity": "QTY", "cost": "COST"}
    }
  }
}
```

Also per feed: `delimiter` (default `,`), `encoding` (default `utf-8-sig`) and `skip_rows` for
files with a title line. Relative paths are relative to the config file. Numbers like `$1,204.50`
and `250+` are understood.

Local file feeds load automatically the first time you ask about them. Remote feeds (HTTPS,
FTP, FTPS) load when you call `load_feed`, so nothing is downloaded behind your back. HTTPS
downloads time out after 120 seconds (15 to connect), follow at most three redirects, refuse
a redirect to plain `http://`, and drop the login if a redirect leaves the original host.

## Environment

| Variable | Default | Meaning |
| --- | --- | --- |
| `DISTRIBUTOR_FEED_CONFIG` | required | Path to the feeds JSON. |
| `DISTRIBUTOR_FEED_STATE_DIR` | `~/.cache/gun-shop-mcp/distributor-feed` | Where loads are kept for diffs and restarts. |
| `DISTRIBUTOR_FEED_SHOW_COST` | off | `1` includes dealer cost in results. |
| `GUNSHOP_DEMO` | off | `1` uses two built-in fake feeds instead, with a "yesterday" load so `diff_since_last` has something to show. |
| whatever `username_env` / `password_env` name | | Feed logins. They are never in the config file. |

## Safety notes

- **Dealer cost is hidden by default**, including cost changes in `diff_since_last`. Turn on
  `DISTRIBUTOR_FEED_SHOW_COST` only for a staff-only assistant.
- Credentials come from environment variables named in the config, never from the config
  itself. FTP passwords are scrubbed from error messages.
- Plain `http://` is refused. Use HTTPS or FTPS where the distributor offers it.
- The tools take feed names only, not paths or URLs, so a model cannot point the server at
  another file or host.
- A feed that parses to zero items does not replace the last good load.
- The sample feeds are invented: fake brands, fake SKUs, fake UPCs and made-up prices. No real
  distributor's file, format, name or cost is in this repo.

## Use it with Grok Bot or any MCP client

`uv run gun-shop-mcp config distributor-feed` prints a ready entry with absolute paths for your machine.
By hand:

```json
{
  "mcpServers": {
    "distributor-feed": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/gun-shop-mcp", "run", "--all-packages", "distributor-feed-mcp"],
      "env": {
        "DISTRIBUTOR_FEED_CONFIG": "/srv/feeds/feeds.json"
      }
    }
  }
}
```

More prompts: [docs/sample-prompts.md](https://github.com/rustydingo89/gun-shop-mcp/blob/main/docs/sample-prompts.md).

