# fastbound MCP server (unofficial)

Read your FastBound acquisition and disposition (A&D) records from any MCP client. **Read-only
by default.** It was built only from FastBound's public documentation: the
[OpenAPI spec](https://cloud.fastbound.com/swagger) and FastBound's integration guide. It is
not affiliated with or endorsed by FastBound. "FastBound" is used only to describe API
compatibility.

## Tools

Always available, all read-only:

| Tool | FastBound endpoint |
| --- | --- |
| `get_account` | `GET /{account}/api/Account` (also checks the credentials) |
| `search_items` | `GET Items` with serial, manufacturer, model, caliber, SKU, UPC, location and date filters |
| `get_item` | `GET Items/{id}` or `Items/GetByExternalId/{externalId}` |
| `search_acquisitions`, `get_acquisition` | `GET Acquisitions`, `Acquisitions/{id}` |
| `search_dispositions`, `get_disposition`, `list_disposition_items` | `GET Dispositions`, `Dispositions/{id}`, `Dispositions/{id}/Items` |
| `search_contacts`, `get_contact` | `GET Contacts`, `Contacts/{id}` |

Registered **only** when `FASTBOUND_ALLOW_WRITES=1`, and each one takes `confirm`:

| Tool | FastBound endpoint |
| --- | --- |
| `create_contact` | `POST Contacts` (required fields checked per contact kind) |
| `create_pending_acquisition` | `POST Acquisitions/CreateAsPending` (needs a supplier contact) |
| `commit_acquisition` | `POST Acquisitions/{id}/Commit` |
| `create_pending_disposition` | `POST Dispositions/CreateAsPending` |
| `commit_disposition` | `POST Dispositions/{id}/Commit` |
| `set_item_external_id` | `PUT Items/{id}/SetExternalId` |

## Try it and check it

```bash
uv run fastbound-mcp --demo     # a fake A&D book: 6 items, 3 acquisitions, 2 dispositions, 4 contacts
uv run fastbound-mcp --check    # settings (secrets hidden); add --live for one read-only call to get_account
```

In an MCP client config, demo mode is `"env": {"GUNSHOP_DEMO": "1"}`. Demo results carry
`"demo_data": true`. If a required setting is missing, the server still starts, with one tool,
`setup_help`, that names the variable to set.

## Environment

| Variable | Required | Meaning |
| --- | --- | --- |
| `FASTBOUND_MCP_ACCOUNT` | yes | Your numeric account number (Basic-auth username). |
| `FASTBOUND_MCP_API_KEY` | yes | Your API key (Basic-auth password). |
| `FASTBOUND_MCP_AUDIT_USER` | for writes | Email of an active user on the account, sent as `X-AuditUser`. |
| `FASTBOUND_ALLOW_WRITES` | no | `1` registers the write tools. Off by default. |
| `FASTBOUND_MCP_BASE_URL` | no | Default `https://cloud.fastbound.com`. Must be `https://`. |
| `GUNSHOP_DEMO` | no | `1` uses a built-in fake account instead. Real `FASTBOUND_MCP_*` values are ignored. |

The variables use a `FASTBOUND_MCP_` prefix on purpose. The server ignores a generic
`FASTBOUND_API_KEY` that some other tool on the machine may have exported, so it only uses
credentials you set for it.

## Safety notes

- **Read-only unless you opt in.** Without `FASTBOUND_ALLOW_WRITES=1` the write tools do not
  exist, so a model cannot call them.
- **Every write is preview-first.** A write returns the exact request it would send (method,
  path, body) and sends nothing until called again with `confirm=true`. The server's
  instructions tell the assistant to show that preview to a person first.
- **Commits are permanent bound-book entries.** The commit tools are marked destructive in their
  MCP annotations. Prefer the pending tools, and review the pending record in FastBound before
  you commit.
- **Writes need an audit user.** Without `FASTBOUND_MCP_AUDIT_USER` every write is refused before
  anything is sent.
- **Contacts are customer data.** Contact records hold names and addresses. Do not connect this
  server to a customer-facing assistant.
- The API key never appears in tool output, and it is redacted from error messages.
  Ids are validated before they go into a URL.
- FastBound allows 60 requests per minute per key. The server paces itself to stay under
  that, retries a 429 or 5xx on reads briefly, and never retries a write.
- Dates must be `YYYY-MM-DD` and text filters have a length limit; bad input is refused
  before anything is sent.
- No live FastBound call was made while building this server. The tests use a mock transport
  and invented records.

## Use it with Grok Bot or any MCP client

`uv run gun-shop-mcp config fastbound` prints a ready entry with absolute paths for your machine.
By hand:

```json
{
  "mcpServers": {
    "fastbound": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/gun-shop-mcp", "run", "--all-packages", "fastbound-mcp"],
      "env": {
        "FASTBOUND_MCP_ACCOUNT": "<your account number>",
        "FASTBOUND_MCP_API_KEY": "<your API key>"
      }
    }
  }
}
```

Keep the key in your client's secret store if it has one, not in a shared file. To allow
writes, add `"FASTBOUND_ALLOW_WRITES": "1"` and `"FASTBOUND_MCP_AUDIT_USER": "<email>"`.
In demo mode with writes allowed, confirmed writes are answered with fake ids and not stored.

