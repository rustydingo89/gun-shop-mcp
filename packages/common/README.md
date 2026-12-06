# gunshop-mcp-common

Shared helpers for the gun-shop-mcp servers. You do not run this package on its own.

- `env_str`, `env_flag`, `require_env`: configuration comes from environment variables only.
  A missing variable is a `ConfigError` naming the variable, never its value.
- `WritePreview` and `preview_or_send`: the confirm-or-preview rule. A write tool returns a
  preview of the exact request unless `confirm` is literally `true`.
- `ApiClient`: an `httpx` JSON client that refuses non-HTTPS base URLs, does not follow
  redirects, and redacts secrets from every error message.
- `serve`: the shared runner (`--transport stdio|streamable-http`, `--host`, `--port`, `--path`,
  `--demo`, `--check`, `--live`, `--strict`, `--version`). A configuration error starts a
  stand-in server with one `setup_help` tool instead of crashing.
- `testing`: in-process MCP client helpers for the test suites.
- `validate`: input checks (`text`, `bounded_int`, `date`, `money`) that raise a `ToolError`
  a model can act on.
- `ApiClient` also has connect/read timeouts, an optional per-minute rate limit, and brief
  retries of HTTP 429/502/503/504 on reads only (honoring `Retry-After`).
- `doctor`: `ServerSpec`, `Check` and the checks behind `<server> --check`.
- `GUNSHOP_DEMO=1` (`demo_enabled`) switches every server to its built-in fake data.
- The `gun-shop-mcp` command: `list`, `doctor [--demo] [--live]` and
  `config [--demo] [--client claude|cursor|vscode] [SERVER ...]`.
