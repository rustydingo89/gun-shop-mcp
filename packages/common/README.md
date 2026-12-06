# gunshop-mcp-common

Shared helpers for the gun-shop-mcp servers. You do not run this package on its own.

- `env_str`, `env_flag`, `require_env`: configuration comes from environment variables only.
  A missing variable is a `ConfigError` naming the variable, never its value.
- `WritePreview` and `preview_or_send`: the confirm-or-preview rule. A write tool returns a
  preview of the exact request unless `confirm` is literally `true`.
- `ApiClient`: an `httpx` JSON client that refuses non-HTTPS base URLs, does not follow
  redirects, and redacts secrets from every error message.
- `serve`: the shared runner (`--transport stdio|streamable-http`, `--host`, `--port`, `--path`).
- `testing`: in-process MCP client helpers for the test suites.
