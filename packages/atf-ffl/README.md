# atf-ffl MCP server

Search the public ATF list of Federal Firearms Licensees from any MCP client. This is a thin
wrapper around the [ffl-lookup](https://github.com/rustydingo89/ffl-lookup) library, which it
depends on rather than copies.

## Tools

| Tool | What it does |
| --- | --- |
| `search_by_zip` | Licensees in a 5-digit ZIP, or a 3-digit ZIP area. Optional `transfer_capable`, `name`. |
| `search_radius` | Licensees within `radius_miles` (1-500) of a ZIP, nearest first. Transfer-capable types by default. |
| `lookup_license` | Full or partial FFL number: `1-57-017-01-7M-12345`, `1-57`, `X`/`*` wildcards, a 5-digit sequence number, or `contains=true`. |
| `list_status` | Which list is loaded, its age, the import folder and what is in it. |
| `refresh_list` | Rebuild the cache from a file in the import folder. With no file, one plain download attempt. |

All tools except `refresh_list` are read-only and say so in their MCP annotations.

## Loading the list

ATF publishes the complete list once a month on its
[Federal Firearms Listings](https://www.atf.gov/firearms/tools-and-services-firearms-industry/federal-firearms-listings)
page. The supported path is manual:

1. Download the newest `MMYY-ffl-list.csv` in a browser.
2. Save it in the import folder (`list_status` shows where).
3. Ask the assistant to run `refresh_list` with that file name.

`refresh_list` without a file name makes one plain direct-download attempt. ATF often declines
scripted downloads. When it does, the tool returns the manual steps and keeps the current list.

## Environment

| Variable | Default | Meaning |
| --- | --- | --- |
| `ATF_FFL_DATA_DIR` | `~/.cache/ffl-lookup` | Where the cache lives. |
| `ATF_FFL_IMPORT_DIR` | `<data dir>/incoming` | The only folder `refresh_list` reads from. |
| `ATF_FFL_SHOW_ADDRESSES` | off | `1` adds licensee name, street, ZIP, phone and mailing address to results. |

## Safety notes

- **Addresses are hidden by default.** Results carry business name, city, state, license type
  and number (plus distance). Many licensees are home-based, so a premise address is often a
  private residence. Turn on `ATF_FFL_SHOW_ADDRESSES` only for a private, local assistant.
- `refresh_list` takes a bare file name and reads only from the import folder. Paths,
  `..` and hidden files are refused.
- A failed refresh never replaces the current list. A file under 1,000 licensees is refused.
- The ATF list does not show SOT/NFA status. Distances are ZIP-centroid estimates. Confirm a
  license with the dealer before shipping.

## Use it with Grok Bot

Add the server to your MCP client's config. This generic `mcpServers` block works with Grok Bot
and other MCP clients that launch stdio servers:

```json
{
  "mcpServers": {
    "atf-ffl": {
      "command": "atf-ffl-mcp",
      "env": {
        "ATF_FFL_DATA_DIR": "/srv/ffl-lookup",
        "ATF_FFL_IMPORT_DIR": "/srv/ffl-lookup/incoming"
      }
    }
  }
}
```

Or run it over streamable HTTP and point the client at `http://127.0.0.1:8001/mcp`:

```bash
atf-ffl-mcp --transport streamable-http --port 8001
```

Then ask things like "Which dealers within 30 miles of 00144 can take a transfer?" or "Is
9-01-077-03-3J-00091 on the current list?"
