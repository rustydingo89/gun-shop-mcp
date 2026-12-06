"""Environment-variable configuration. Values are read only when a server is built.

Every message here names the variable and how to set it, and never repeats its value.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

TRUE = {"1", "true", "yes", "on"}
DEMO_ENV = "GUNSHOP_DEMO"

HOW_TO_SET = (
    'Add it to the "env" block for this server in your MCP client config '
    "(or export it in the shell that starts the server)."
)
DEMO_TIP = (
    f"To try the server with fake demo data and no credentials, set {DEMO_ENV}=1 "
    "or run it with --demo."
)


class ConfigError(RuntimeError):
    """A required setting is missing or invalid. The message names the variable, never its value."""

    def __init__(self, message: str, *, variable: str | None = None):
        super().__init__(message)
        self.variable = variable


@dataclass(frozen=True)
class EnvVar:
    """One environment variable a server reads. Used for --help, --check and config examples."""

    name: str
    description: str
    required: str = ""  # "" (optional), "yes", or when, e.g. "for writes"
    secret: bool = False
    example: str = ""
    default: str = ""


PLACEHOLDER_PATH = "/ABSOLUTE/PATH/TO"


def is_placeholder(value: str | None) -> bool:
    """True for example-config filler like ``<your API key>`` or ``/ABSOLUTE/PATH/TO/...``."""
    if not value:
        return False
    v = value.strip()
    return (v.startswith("<") and v.endswith(">")) or PLACEHOLDER_PATH in v


def placeholder_error(name: str) -> ConfigError:
    return ConfigError(
        f"{name} still holds the placeholder from the example config. Replace it with your "
        f'real value in the "env" block for this server, then restart the client. {DEMO_TIP}',
        variable=name,
    )


def env_str(name: str, default: str | None = None, env: Mapping[str, str] | None = None):
    value = (env if env is not None else os.environ).get(name)
    return value.strip() if value and value.strip() else default


def env_flag(name: str, env: Mapping[str, str] | None = None) -> bool:
    return (env_str(name, "", env) or "").lower() in TRUE


def demo_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True when ``GUNSHOP_DEMO`` is on: servers then use built-in fake data and no credentials."""
    return env_flag(DEMO_ENV, env)


def require_env(
    name: str,
    env: Mapping[str, str] | None = None,
    *,
    what: str | None = None,
    demo_tip: bool = True,
) -> str:
    value = env_str(name, None, env)
    if not value:
        holds = f" It should hold {what}." if what else ""
        tip = f" {DEMO_TIP}" if demo_tip else ""
        raise ConfigError(f"{name} is not set.{holds} {HOW_TO_SET}{tip}", variable=name)
    if is_placeholder(value):
        raise placeholder_error(name)
    return value
