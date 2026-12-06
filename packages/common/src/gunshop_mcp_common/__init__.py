"""Shared building blocks for the gun-shop-mcp servers.

Every server in this repo follows the same rules, and this package is where
they live so they cannot drift apart:

* Read-only by default. Write tools are not even registered unless the
  server's ``*_ALLOW_WRITES`` variable is ``1``/``true``/``yes``.
* Every write tool takes ``confirm``. Without ``confirm=true`` it returns a
  preview of exactly what it would send, and sends nothing.
* Credentials come only from environment variables, are never echoed back in
  tool output or errors, and are redacted from error text.
"""

from .config import ConfigError, env_flag, env_str, require_env
from .http import ApiClient, ApiError
from .runner import serve
from .safety import WritePreview, preview_or_send, redact

__all__ = [
    "ApiClient",
    "ApiError",
    "ConfigError",
    "WritePreview",
    "env_flag",
    "env_str",
    "preview_or_send",
    "redact",
    "require_env",
    "serve",
]

__version__ = "0.1.0"
