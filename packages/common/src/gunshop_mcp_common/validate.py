"""Input checks shared by the tools. Each raises ToolError with a message a model can act on."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError

MAX_TEXT = 200
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def text(value: Any, field: str, *, max_len: int = MAX_TEXT, required: bool = False) -> str | None:
    """A short free-text argument: trimmed, no control characters, at most ``max_len`` long."""
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ToolError(f"{field} is required.")
        return None
    s = str(value).strip()
    if len(s) > max_len:
        raise ToolError(f"{field} is too long ({len(s)} characters; the limit is {max_len}).")
    if _CONTROL.search(s):
        raise ToolError(f"{field} contains control characters.")
    return s


def bounded_int(value: Any, field: str, lo: int, hi: int) -> int:
    """An integer clamped into ``lo..hi``. A non-number is an error, not a silent default."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{field} must be a whole number from {lo} to {hi}.") from None
    return max(lo, min(n, hi))


def date(value: Any, field: str) -> str | None:
    """A calendar date in YYYY-MM-DD form, or None."""
    if value is None or value == "":
        return None
    s = str(value).strip()
    try:
        dt.date.fromisoformat(s)
    except ValueError:
        raise ToolError(f"{field} must be a date like 2026-12-31 (YYYY-MM-DD).") from None
    if len(s) != 10:
        raise ToolError(f"{field} must be a date like 2026-12-31 (YYYY-MM-DD).")
    return s


def money(value: Any, field: str) -> float | None:
    """A non-negative dollar amount, or None."""
    if value is None:
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ToolError(f"{field} must be a number of dollars.") from None
    if n < 0 or n != n or n == float("inf"):
        raise ToolError(f"{field} must be zero or more.")
    return round(n, 2)
