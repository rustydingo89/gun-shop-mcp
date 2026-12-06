"""Helpers for the servers' test suites (in-process MCP client calls)."""

from __future__ import annotations

import json
from typing import Any

from mcp import Client


def payload(result) -> Any:
    """The JSON a tool returned (structured content if present, else the text block)."""
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def error_text(result) -> str:
    assert result.is_error, "expected the tool call to fail"
    return result.content[0].text


async def call(server, name: str, args: dict | None = None):
    async with Client(server) as client:
        return await client.call_tool(name, args or {})


async def tool_names(server) -> dict:
    async with Client(server) as client:
        return {t.name: t for t in (await client.list_tools()).tools}
