# gunbroker MCP server (unofficial)

Search GunBroker.com listings, read item details and, if you allow it, manage your own listings
from any MCP client. It was built only from GunBroker's public
[REST API help](https://api.gunbroker.com/User/Help) and is not affiliated with or endorsed by
GunBroker.com.

**It uses GunBroker's sandbox unless you set `GUNBROKER_ENV=production`.**

## Tools

Always available, read-only:

| Tool | Endpoint | Login needed |
| --- | --- | --- |
| `search_listings` | `GET /v1/Items` (keywords, category, price range, Buy Now only, condition, UPC, paging) | no |
| `get_item` | `GET /v1/Items/{itemID}` | no |
| `list_my_listings` | `GET /v1/ItemsSelling` | yes |

Registered **only** when `GUNBROKER_ALLOW_WRITES=1`. Each takes `confirm` and needs the login:

| Tool | Endpoint |
| --- | --- |
| `edit_listing` | `PUT /v1/Items/{itemID}`. Only price, quantity, description, SKU, UPC, part number and offer settings. |
| `relist_item` | `POST /v1/Items/{itemID}/Relist` |
| `create_listing` | `POST /v1/Items` (multipart `data` part; no pictures) |

## Try it and check it

```bash
uv run gunbroker-mcp --demo     # 7 fake listings; list_my_listings acts as the fake seller demo-shop
uv run gunbroker-mcp --check    # settings (secrets hidden), sandbox or production; --live adds one search
```

In an MCP client config, demo mode is `"env": {"GUNSHOP_DEMO": "1"}`. Demo results carry
`"demo_data": true`. If a required setting is missing, the server still starts, with one tool,
`setup_help`, that names the variable to set.

## Environment

| Variable | Required | Meaning |
| --- | --- | --- |
| `GUNBROKER_DEV_KEY` | yes | Your developer key, sent as `X-DevKey`. |
| `GUNBROKER_ENV` | no | `sandbox` (default) or `production`. |
| `GUNBROKER_USERNAME`, `GUNBROKER_PASSWORD` | for account tools | Used once per session to get an `X-AccessToken` from `POST /Users/AccessToken`. |
| `GUNBROKER_ALLOW_WRITES` | no | `1` registers the listing-management tools. |
| `GUNSHOP_DEMO` | no | `1` uses built-in fake listings and a fake seller, `demo-shop`. Real `GUNBROKER_*` values are ignored. |

## Safety notes

- Read-only unless you opt in. Writes are preview-first and send only with `confirm=true`.
- `edit_listing` accepts a fixed set of fields, so a model cannot change a listing's title,
  category or anything else you did not expect.
- Relisting and new listings can cost listing fees. The preview says so.
- The developer key, password and access token never appear in tool output, and they are
  redacted from errors. The token is kept in memory only.
- Sandbox by default, so trying it out cannot touch real listings.
- If the access token expires mid-session, the server logs in again once and retries.
- Prices must be zero or more, `min_price` cannot exceed `max_price`, and page sizes are
  bounded. Bad input is refused before anything is sent.
- No live GunBroker call was made while building this server. The tests use a mock transport
  and invented listings.

## Use it with Grok Bot or any MCP client

`uv run gun-shop-mcp config gunbroker` prints a ready entry with absolute paths for your machine.
By hand:

```json
{
  "mcpServers": {
    "gunbroker": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/gun-shop-mcp", "run", "--all-packages", "gunbroker-mcp"],
      "env": {
        "GUNBROKER_DEV_KEY": "<your developer key>",
        "GUNBROKER_ENV": "sandbox"
      }
    }
  }
}
```

Add `GUNBROKER_USERNAME` and `GUNBROKER_PASSWORD` for your own listings.

