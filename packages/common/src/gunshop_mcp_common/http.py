"""A small JSON API client shared by the servers that talk to a web API.

* HTTPS only, no redirects, and secrets redacted from every error.
* Connect and read timeouts, so a hung API cannot hang the assistant.
* An optional client-side rate limit (FastBound allows 60 requests a minute).
* HTTP 429 and 502/503/504 are retried a little, honoring ``Retry-After``. Only safe
  (GET) requests are ever retried, so a write is never sent twice.
* Errors read like instructions: what went wrong and what to check.

Tests pass an ``httpx.MockTransport`` so nothing ever leaves the machine.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

import httpx

from ._version import __version__
from .safety import redact

DEFAULT_TIMEOUT = 30.0
CONNECT_TIMEOUT = 10.0
MAX_RETRIES = 2
MAX_RETRY_WAIT = 10.0
RETRY_STATUSES = {502, 503, 504}


class ApiError(RuntimeError):
    """An API call failed. The message is safe to show: secrets are redacted."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class RateLimiter:
    """At most ``per_minute`` calls in any rolling 60 seconds; extra calls wait their turn."""

    def __init__(
        self,
        per_minute: int,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ):
        self.per_minute = per_minute
        self._clock = clock
        self._sleep = sleep
        self._calls: deque = deque()
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            while True:
                now = self._clock()
                while self._calls and now - self._calls[0] >= 60:
                    self._calls.popleft()
                if len(self._calls) < self.per_minute:
                    self._calls.append(now)
                    return
                await self._sleep(60 - (now - self._calls[0]) + 0.01)


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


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
        user_agent: str = f"gun-shop-mcp/{__version__}",
        service: str = "The API",
        credentials_hint: str = "the credentials in your MCP client config",
        rate_limit_per_minute: int | None = None,
        max_retries: int = MAX_RETRIES,
        sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ):
        if not base_url.startswith("https://") and transport is None:
            raise ValueError("API base URLs must use https://")
        self._secrets = [s for s in secrets if s]
        self.service = service
        self.credentials_hint = credentials_hint
        self.timeout = timeout
        self.max_retries = max_retries
        self._sleep = sleep
        self._limiter = (
            RateLimiter(rate_limit_per_minute, sleep=sleep) if rate_limit_per_minute else None
        )
        self._client = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers={"User-Agent": user_agent, "Accept": "application/json", **(headers or {})},
            auth=auth,
            transport=transport,
            timeout=httpx.Timeout(timeout, connect=min(CONNECT_TIMEOUT, timeout)),
            follow_redirects=False,
        )

    def add_secret(self, value: str) -> None:
        if value:
            self._secrets.append(value)

    async def aclose(self) -> None:
        await self._client.aclose()

    def _safe(self, text: str) -> str:
        return redact(text, self._secrets)

    def _status_error(self, resp: httpx.Response, method: str, path: str) -> ApiError:
        code = resp.status_code
        where = f"{method} /{path}"
        detail = self._safe(resp.text[:300].strip())
        if code == 401:
            msg = (
                f"{self.service} rejected the credentials (HTTP 401 on {where}). "
                f"Check {self.credentials_hint}."
            )
        elif code == 403:
            msg = (
                f"{self.service} refused access (HTTP 403 on {where}). The account may not have "
                f"permission for this, or {self.credentials_hint} may be for another account."
            )
        elif code == 404:
            msg = f"Not found (HTTP 404 on {where}). Check the id or number and try again."
        elif code == 429:
            wait = _retry_after(resp)
            when = f"in about {int(wait) + 1} seconds" if wait is not None else "in a minute"
            msg = f"{self.service} is rate-limiting requests (HTTP 429). Try again {when}."
        elif 300 <= code < 400:
            msg = (
                f"{self.service} answered {where} with a redirect (HTTP {code}). Redirects are "
                "not followed, so check the base URL setting."
            )
        elif code >= 500:
            msg = f"{self.service} had a server error (HTTP {code} on {where}). Try again later."
        else:
            msg = f"HTTP {code} from {where}."
        if detail and code not in (401, 403):
            msg += f" Response: {detail}"
        return ApiError(self._safe(msg), code)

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
        path = path.lstrip("/")
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        safe_method = method.upper() in ("GET", "HEAD")
        attempt = 0
        while True:
            if self._limiter:
                await self._limiter.acquire()
            try:
                resp = await self._client.request(
                    method,
                    path,
                    params=clean,
                    json=json,
                    headers=headers,
                    data=data,
                    files=files,
                )
            except httpx.TimeoutException:
                if safe_method and attempt < self.max_retries:
                    attempt += 1
                    continue
                raise ApiError(
                    f"{self.service} did not answer within {self.timeout:g} seconds "
                    f"({method} /{path}). Try again in a moment."
                ) from None
            except httpx.HTTPError as exc:
                if safe_method and attempt < self.max_retries:
                    attempt += 1
                    await self._sleep(1.0)
                    continue
                raise ApiError(
                    self._safe(
                        f"Could not reach {self.service} ({type(exc).__name__}: {exc}). "
                        "Check the network connection and try again."
                    )
                ) from None
            retryable = safe_method and (
                resp.status_code == 429 or resp.status_code in RETRY_STATUSES
            )
            if retryable and attempt < self.max_retries:
                wait = _retry_after(resp)
                wait = 2.0**attempt if wait is None else wait
                if wait <= MAX_RETRY_WAIT:
                    attempt += 1
                    await self._sleep(wait)
                    continue
            break
        if resp.status_code >= 300:
            raise self._status_error(resp, method, path)
        if resp.status_code == 204 or not resp.content:
            return {"status": resp.status_code}
        try:
            return resp.json()
        except ValueError:
            return {"status": resp.status_code, "text": self._safe(resp.text[:2000])}

    async def get(self, path: str, **kw) -> Any:
        return await self.request("GET", path, **kw)


# httpx logs every request URL at INFO, query string included. Search terms can be customer
# names or serial numbers, so keep them out of MCP client log files.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)
