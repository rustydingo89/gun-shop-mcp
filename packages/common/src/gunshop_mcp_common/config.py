"""Environment-variable configuration. Values are read only when a server is built."""

from __future__ import annotations

import os
from collections.abc import Mapping

TRUE = {"1", "true", "yes", "on"}


class ConfigError(RuntimeError):
    """A required setting is missing. The message names the variable, never its value."""


def env_str(name: str, default: str | None = None, env: Mapping[str, str] | None = None):
    value = (env if env is not None else os.environ).get(name)
    return value.strip() if value and value.strip() else default


def env_flag(name: str, env: Mapping[str, str] | None = None) -> bool:
    return (env_str(name, "", env) or "").lower() in TRUE


def require_env(name: str, env: Mapping[str, str] | None = None) -> str:
    value = env_str(name, None, env)
    if not value:
        raise ConfigError(f"Set the {name} environment variable.")
    return value
