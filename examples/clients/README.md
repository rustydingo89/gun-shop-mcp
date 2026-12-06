# Copy-paste MCP client configs

| File | Client | Data |
| --- | --- | --- |
| [claude-desktop.demo.json](claude-desktop.demo.json) | Claude Desktop | demo (fake data, no credentials) |
| [cursor.demo.json](cursor.demo.json) | Cursor | demo |
| [vscode.demo.json](vscode.demo.json) | VS Code (`.vscode/mcp.json`) | demo |
| [claude-desktop.json](claude-desktop.json) | Claude Desktop | your real accounts (fill in the `<...>` values) |
| [cursor.json](cursor.json) | Cursor | your real accounts |

Any other client that launches stdio servers from an `mcpServers` block (Grok Bot included)
takes the same entries.

Before you paste:

1. Replace `/ABSOLUTE/PATH/TO/gun-shop-mcp` with the folder you cloned into.
2. GUI apps often start with a short `PATH`. If the client says it cannot find `uv`, put the
   full path instead (`which uv` prints it, usually `~/.local/bin/uv` or
   `/opt/homebrew/bin/uv`).
3. Keep only the servers you want.

Easier: let the repo write the config for you, with absolute paths already filled in:

```bash
uv run gun-shop-mcp config --demo                   # Claude Desktop / Cursor, demo mode
uv run gun-shop-mcp config --client vscode --demo   # VS Code
uv run gun-shop-mcp config fastbound                # one server, real credentials to fill in
```

Where each client keeps its config:

- **Claude Desktop:** Settings > Developer > Edit Config (`claude_desktop_config.json`).
  Restart Claude Desktop after saving.
- **Cursor:** `~/.cursor/mcp.json` for every project, or `.cursor/mcp.json` in one project.
- **VS Code:** `.vscode/mcp.json` in your workspace.

Keep real keys out of shared or committed files. If your client has a secret store, use it.
