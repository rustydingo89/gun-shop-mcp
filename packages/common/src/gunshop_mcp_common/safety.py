"""Write gate helpers: preview unless confirmed, and redact secrets from text."""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class WritePreview:
    """What a write tool would send. Returned instead of sending when ``confirm`` is false."""

    action: str
    method: str
    path: str
    body: Any = None
    notes: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "dry_run": True,
            "sent": False,
            "action": self.action,
            "request": {"method": self.method, "path": self.path, "body": self.body},
            "notes": self.notes,
            "next_step": "Check this with the user, then call again with confirm=true to send it.",
        }


async def preview_or_send(
    preview: WritePreview, confirm: bool, send: Callable[[], Awaitable[Any]]
) -> dict:
    """Return the preview when ``confirm`` is not exactly ``True``; otherwise send and report."""
    if confirm is not True:
        return preview.to_dict()
    result = await send()
    return {"dry_run": False, "sent": True, "action": preview.action, "result": result}


_PATTERNS = [
    re.compile(
        r"(?i)(authorization|x-devkey|x-accesstoken|api[_-]?key|password|token)"
        r"([\"']?\s*[:=]\s*[\"']?)([^\s\"',}]+)"
    ),
    re.compile(r"(?i)(basic|bearer)\s+[A-Za-z0-9+/=._-]{8,}"),
]


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove known secret values and anything that looks like a credential header."""
    out = str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[redacted]")
    out = _PATTERNS[1].sub(lambda m: f"{m.group(1)} [redacted]", out)
    out = _PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", out)
    return out
