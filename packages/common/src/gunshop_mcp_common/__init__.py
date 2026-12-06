"""Shared building blocks for the gun-shop-mcp servers.

Every server in this repo follows the same rules, and this package is where
they live so they cannot drift apart:

* Read-only by default. Write tools are not even registered unless the
  server's ``*_ALLOW_WRITES`` variable is ``1``/``true``/``yes``.
* Every write tool takes ``confirm``. Without ``confirm=true`` it returns a
  preview of exactly what it would send, and sends nothing.
* Credentials come only from environment variables, are never echoed back in
  tool output or errors, and are redacted from error text.
* A missing setting is a clear message naming the variable, never a traceback.
* ``GUNSHOP_DEMO=1`` (or ``--demo``) runs any server on built-in fake data.
"""

from ._version import __version__
from .config import (
    DEMO_ENV,
    ConfigError,
    EnvVar,
    demo_enabled,
    env_flag,
    env_str,
    is_placeholder,
    require_env,
)
from .doctor import Check, ServerSpec
from .http import ApiClient, ApiError, RateLimiter
from .runner import serve
from .safety import WritePreview, preview_or_send, redact

__all__ = [
    "DEMO_ENV",
    "ApiClient",
    "ApiError",
    "Check",
    "ConfigError",
    "EnvVar",
    "RateLimiter",
    "ServerSpec",
    "WritePreview",
    "__version__",
    "demo_enabled",
    "env_flag",
    "env_str",
    "is_placeholder",
    "preview_or_send",
    "redact",
    "require_env",
    "serve",
]
