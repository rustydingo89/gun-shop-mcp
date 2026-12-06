"""A small JSON API client shared by the servers that talk to a web API.

Tests pass an ``httpx.MockTransport`` so nothing ever leaves the machine.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import httpx

from .safety import redact

DEFAULT_TIMEOUT = 30.0


class ApiError(RuntimeError):
    """An API call failed. The message is safe to show: secrets are redacted."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class ApiClient:
    def __init__(
        self,
        base_url: str,
        *,
        headers: dict | None = None,
        auth: httpx.Auth | tuple | None = None,
        secrets: Iterable[str] = (),
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        user_agent: str = "gun-shop-mcp/0.1",
    ):
        if not base_url.startswith("https://") and transport is None:
            raise ValueError("API base URLs must use https://")
        self._secrets = [s for s in secrets if s]
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers={"User-Agent": user_agent, "Accept": "application/json", **(headers or {})},
            auth=auth,
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any = None,
        headers: dict | None = None,
        data: Any = None,
        files: Any = None,
    ) -> Any:
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        try:
            resp = await self._client.request(
                method,
                path.lstrip("/"),
                params=clean,
                json=json,
                headers=headers,
                data=data,
                files=files,
            )
        except httpx.HTTPError as exc:
            raise ApiError(redact(f"Network error: {exc}", self._secrets)) from None
        if resp.status_code >= 400:
            detail = resp.text[:500]
            raise ApiError(
                redact(
                    f"HTTP {resp.status_code} from {method} /{path.lstrip('/')}: {detail}",
                    self._secrets,
                ),
                resp.status_code,
            )
        if resp.status_code == 204 or not resp.content:
            return {"status": resp.status_code}
        try:
            return resp.json()
        except ValueError:
            return {"status": resp.status_code, "text": redact(resp.text[:2000], self._secrets)}

    async def get(self, path: str, **kw) -> Any:
        return await self.request("GET", path, **kw)
