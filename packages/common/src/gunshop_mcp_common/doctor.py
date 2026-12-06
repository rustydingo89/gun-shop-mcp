"""Health checks: is a server configured, and does a first tool call work?

``<server> --check`` checks one server; ``gun-shop-mcp doctor`` checks all of them.
Checks never print a secret's value, and they make no network call unless asked to
with ``--live``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .config import DEMO_ENV, ConfigError, EnvVar, demo_enabled, env_str, is_placeholder
from .safety import redact

ICONS = {"ok": "OK  ", "info": "INFO", "warn": "WARN", "error": "FAIL"}


@dataclass
class Check:
    level: str  # ok | info | warn | error
    message: str

    def line(self) -> str:
        return f"  [{ICONS.get(self.level, self.level)}] {self.message}"


@dataclass
class ServerSpec:
    """What the shared runner, doctor and config generator need to know about a server."""

    name: str
    script: str
    summary: str
    env: tuple = ()
    create: Callable[[Mapping[str, str]], Any] | None = None
    check: Callable[[Mapping[str, str]], list] | None = None
    smoke_tool: str | None = None
    smoke_args: dict = field(default_factory=dict)
    smoke_offline: bool = False  # True when the smoke call never touches the network
    prefix: str = ""


def env_checks(variables: tuple, env: Mapping[str, str], *, demo: bool) -> list:
    """One line per variable: set or not, with the value shown only for non-secret settings."""
    out = []
    for var in variables:
        var: EnvVar
        value = env_str(var.name, None, env)
        if value is None:
            if demo:
                continue  # demo mode needs no settings
            if var.required == "yes":
                out.append(
                    Check(
                        "error",
                        f'{var.name} is not set: {var.description}. Add it to the "env" block '
                        f"for this server in your MCP client config, or set {DEMO_ENV}=1 to "
                        "try the demo.",
                    )
                )
            elif var.required and var.required != "yes":
                out.append(Check("info", f"{var.name} is not set (needed {var.required})."))
            continue
        if is_placeholder(value) and not demo:
            out.append(
                Check("error", f"{var.name} still holds the placeholder from the example config.")
            )
        elif var.secret:
            out.append(Check("ok", f"{var.name} is set (value hidden)."))
        else:
            out.append(Check("ok", f"{var.name} = {value}"))
    return out


def _summarize(data: Any) -> str:
    if isinstance(data, dict):
        for key in ("results", "items", "feeds", "by_feed"):
            if isinstance(data.get(key), list):
                return f"{len(data[key])} {key}"
        return f"{len(data)} fields"
    return type(data).__name__


async def smoke_call(server: Any, tool: str, args: dict) -> Check:
    """Call one read tool in-process through a real MCP client."""
    from mcp import Client

    async with Client(server) as client:
        tools = (await client.list_tools()).tools
        result = await client.call_tool(tool, args)
    if result.is_error:
        text = result.content[0].text if result.content else "no detail"
        return Check("error", f"{len(tools)} tools listed, but {tool} failed: {text}")
    if result.structured_content is not None:
        data = result.structured_content
    else:
        try:
            data = json.loads(result.content[0].text)
        except (ValueError, IndexError, AttributeError):
            data = None
    return Check("ok", f"{len(tools)} tools listed; {tool} worked ({_summarize(data)}).")


async def run_checks(spec: ServerSpec, env: Mapping[str, str], *, live: bool = False) -> list:
    demo = demo_enabled(env)
    checks: list = []
    if demo:
        checks.append(
            Check(
                "info",
                f"Demo mode is on ({DEMO_ENV}=1): built-in fake data, no "
                "credentials used, nothing sent anywhere.",
            )
        )
    if spec.check:
        try:
            checks.extend(spec.check(env))
        except ConfigError as exc:
            checks.append(Check("error", str(exc)))
    if any(c.level == "error" for c in checks):
        return checks
    try:
        server = spec.create(env)
    except ConfigError as exc:
        checks.append(Check("error", str(exc)))
        return checks
    except Exception as exc:  # report, never crash the doctor
        checks.append(Check("error", f"Could not start: {type(exc).__name__}: {redact(exc)}"))
        return checks
    if spec.smoke_tool and (demo or spec.smoke_offline or live):
        try:
            checks.append(await smoke_call(server, spec.smoke_tool, spec.smoke_args))
        except Exception as exc:
            checks.append(Check("error", f"Tool call failed: {type(exc).__name__}: {redact(exc)}"))
    elif spec.smoke_tool:
        checks.append(
            Check(
                "info",
                f"Server builds. Add --live to also call {spec.smoke_tool} against the real "
                "service (one read-only request).",
            )
        )
    else:
        checks.append(Check("ok", "Server builds."))
    return checks


def render(spec: ServerSpec, checks: list) -> str:
    worst = "ok"
    for c in checks:
        if c.level == "error":
            worst = "error"
        elif c.level == "warn" and worst != "error":
            worst = "warn"
    head = {"ok": "ready", "warn": "ready, with warnings", "error": "NOT READY"}[worst]
    return "\n".join([f"{spec.script}: {head}", *(c.line() for c in checks)])


def failed(checks: list) -> bool:
    return any(c.level == "error" for c in checks)
