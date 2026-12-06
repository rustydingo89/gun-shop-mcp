"""Feed config, fetching, parsing and diffing. No MCP code here.

A config file (JSON) lists the feeds::

    {
      "feeds": {
        "example-wholesale": {
          "source": "file:///srv/feeds/example-wholesale.csv",
          "delimiter": ",",
          "columns": {"sku": "Item #", "upc": "UPC", "manufacturer": "Brand",
                      "description": "Desc", "quantity": "Qty", "cost": "Dealer",
                      "msrp": "MSRP", "map": "MAP"},
          "username_env": "EXAMPLE_FEED_USER",
          "password_env": "EXAMPLE_FEED_PASS"
        }
      }
    }

``source`` may be ``file://``, a local path (relative paths are relative to the config
file), ``https://``, ``ftp://`` or ``ftps://``.
Credentials are never in the config: it names the environment variables that hold them.
"""

from __future__ import annotations

import csv
import ftplib
import io
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

FIELDS = (
    "sku",
    "upc",
    "manufacturer",
    "model",
    "description",
    "category",
    "quantity",
    "cost",
    "msrp",
    "map",
)
NUMERIC = {"quantity", "cost", "msrp", "map"}
MAX_BYTES = 200_000_000
DOWNLOAD_TIMEOUT = 120.0  # seconds for a whole read; feeds can be large
CONNECT_TIMEOUT = 15.0
MAX_REDIRECTS = 3
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class FeedError(RuntimeError):
    """Bad config, a failed fetch or an unreadable feed. Safe to show to the user."""


@dataclass
class FeedConfig:
    name: str
    source: str
    columns: dict
    delimiter: str = ","
    encoding: str = "utf-8-sig"
    username_env: str | None = None
    password_env: str | None = None
    skip_rows: int = 0


@dataclass
class Item:
    feed: str
    sku: str
    upc: str = ""
    manufacturer: str = ""
    model: str = ""
    description: str = ""
    category: str = ""
    quantity: int | None = None
    cost: float | None = None
    msrp: float | None = None
    map: float | None = None

    def to_dict(self, show_cost: bool) -> dict:
        d = {k: getattr(self, k) for k in ("feed", *FIELDS)}
        if not show_cost:
            d.pop("cost")
        return d


@dataclass
class Snapshot:
    feed: str
    loaded_at: str
    items: dict = field(default_factory=dict)  # sku -> Item

    def to_json(self) -> str:
        return json.dumps(
            {
                "feed": self.feed,
                "loaded_at": self.loaded_at,
                "items": {k: {f: getattr(v, f) for f in FIELDS} for k, v in self.items.items()},
            }
        )

    @classmethod
    def from_json(cls, text: str) -> Snapshot:
        raw = json.loads(text)
        items = {k: Item(feed=raw["feed"], **v) for k, v in raw["items"].items()}
        return cls(raw["feed"], raw["loaded_at"], items)


def load_config(path: str | Path) -> dict:
    try:
        raw = json.loads(Path(path).read_text())
    except OSError as exc:
        raise FeedError(f"Cannot read feed config {path}: {exc.strerror or exc}") from None
    except ValueError as exc:
        raise FeedError(f"Cannot read feed config {path}: it is not valid JSON ({exc}).") from None
    if not isinstance(raw, dict):
        raise FeedError(f'Cannot read feed config {path}: expected a JSON object with "feeds".')
    feeds = {}
    for name, spec in (raw.get("feeds") or {}).items():
        if not _NAME.match(name):
            raise FeedError(f"Feed name {name!r}: use lowercase letters, digits, - and _.")
        if not isinstance(spec, dict):
            raise FeedError(f"Feed {name!r} must be an object with source and columns.")
        if not spec.get("source") or not isinstance(spec.get("columns"), dict):
            raise FeedError(f"Feed {name!r} needs a source and a columns mapping.")
        unknown = set(spec["columns"]) - set(FIELDS)
        if unknown:
            raise FeedError(f"Feed {name!r}: unknown columns {sorted(unknown)}; use {FIELDS}.")
        if "sku" not in spec["columns"]:
            raise FeedError(f"Feed {name!r}: the columns mapping needs a sku column.")
        try:
            skip_rows = int(spec.get("skip_rows", 0))
        except (TypeError, ValueError):
            raise FeedError(f"Feed {name!r}: skip_rows must be a whole number.") from None
        delimiter = spec.get("delimiter", ",")
        if not isinstance(delimiter, str) or len(delimiter) != 1:
            raise FeedError(f'Feed {name!r}: delimiter must be one character, like "," or "|".')
        source = spec["source"]
        if "://" not in source and not Path(source).is_absolute():
            source = str(Path(path).resolve().parent / source)  # relative to the config file
        feeds[name] = FeedConfig(
            name=name,
            source=source,
            columns=spec["columns"],
            delimiter=delimiter,
            encoding=spec.get("encoding", "utf-8-sig"),
            username_env=spec.get("username_env"),
            password_env=spec.get("password_env"),
            skip_rows=skip_rows,
        )
    if not feeds:
        raise FeedError("The feed config lists no feeds.")
    return feeds


def _creds(cfg: FeedConfig, env: Mapping[str, str]) -> tuple:
    user = env.get(cfg.username_env) if cfg.username_env else None
    pw = env.get(cfg.password_env) if cfg.password_env else None
    return user, pw


def fetch_bytes(
    cfg: FeedConfig,
    *,
    env: Mapping[str, str] | None = None,
    http_transport: httpx.BaseTransport | None = None,
    ftp_factory=None,
) -> bytes:
    """Read the raw feed. ``http_transport`` and ``ftp_factory`` exist for tests."""
    env = os.environ if env is None else env
    url = urlparse(cfg.source)
    scheme = url.scheme.lower()
    if scheme in ("", "file"):
        path = Path(unquote(url.path) if scheme == "file" else cfg.source)
        try:
            if path.stat().st_size > MAX_BYTES:
                raise FeedError(f"{cfg.name}: file is larger than {MAX_BYTES} bytes.")
            return path.read_bytes()
        except OSError as exc:
            raise FeedError(f"{cfg.name}: cannot read {path.name}: {exc.strerror}") from None
    user, pw = _creds(cfg, env)
    if scheme == "https":
        return _https_get(cfg, user, pw, http_transport)
    if scheme in ("ftp", "ftps"):
        factory = ftp_factory or (ftplib.FTP_TLS if scheme == "ftps" else ftplib.FTP)
        buf = io.BytesIO()
        try:
            ftp = factory()
            ftp.connect(url.hostname, url.port or 21, timeout=DOWNLOAD_TIMEOUT)
            ftp.login(user or "anonymous", pw or "")
            if scheme == "ftps":
                ftp.prot_p()
            ftp.retrbinary(f"RETR {unquote(url.path)}", buf.write)
            ftp.quit()
        except ftplib.all_errors as exc:
            msg = str(exc).replace(pw or "\0", "[redacted]")
            raise FeedError(f"{cfg.name}: FTP download failed: {msg}") from None
        return buf.getvalue()
    if scheme == "http":
        raise FeedError(f"{cfg.name}: plain http is not allowed; use https.")
    raise FeedError(f"{cfg.name}: unsupported source scheme {scheme!r}.")


def _https_get(cfg: FeedConfig, user, pw, http_transport) -> bytes:
    """GET over HTTPS. Redirects are followed only to https URLs, at most a few hops, and the
    login is dropped if a redirect leaves the original host."""
    url = cfg.source
    host = urlparse(url).hostname
    timeout = httpx.Timeout(DOWNLOAD_TIMEOUT, connect=CONNECT_TIMEOUT)
    with httpx.Client(transport=http_transport, timeout=timeout, follow_redirects=False) as c:
        for _ in range(MAX_REDIRECTS + 1):
            same_host = urlparse(url).hostname == host
            auth = (user, pw) if user and pw and same_host else None
            try:
                resp = c.get(url, auth=auth)
            except httpx.TimeoutException:
                raise FeedError(
                    f"{cfg.name}: the download timed out (no answer within "
                    f"{DOWNLOAD_TIMEOUT:g} seconds). Try load_feed again later."
                ) from None
            except httpx.HTTPError as exc:
                raise FeedError(
                    f"{cfg.name}: download failed ({type(exc).__name__}). Check the network "
                    "and the feed's source URL."
                ) from None
            if resp.is_redirect:
                nxt = str(resp.next_request.url) if resp.next_request else ""
                if not nxt.startswith("https://"):
                    raise FeedError(f"{cfg.name}: the server redirected to a non-https URL.")
                url = nxt
                continue
            break
        else:
            raise FeedError(f"{cfg.name}: too many redirects.")
    if resp.status_code in (401, 403):
        names = " and ".join(n for n in (cfg.username_env, cfg.password_env) if n)
        hint = f" Check {names}." if names else " The feed may need username_env/password_env."
        raise FeedError(f"{cfg.name}: download returned HTTP {resp.status_code}.{hint}")
    if resp.status_code != 200:
        raise FeedError(f"{cfg.name}: download returned HTTP {resp.status_code}.")
    if len(resp.content) > MAX_BYTES:
        raise FeedError(f"{cfg.name}: download is larger than {MAX_BYTES} bytes.")
    return resp.content


def is_local(cfg: FeedConfig) -> bool:
    return urlparse(cfg.source).scheme.lower() in ("", "file")


def _number(value: str, integer: bool):
    text = re.sub(r"[,$\s]", "", value or "")
    if text in ("", "-", "N/A", "n/a"):
        return None
    if text.startswith("<") or text.endswith("+"):
        text = text.strip("<+")
    try:
        return int(float(text)) if integer else round(float(text), 2)
    except ValueError:
        return None


def parse(cfg: FeedConfig, data: bytes) -> dict:
    """Parse CSV bytes into ``{sku: Item}`` using the feed's column mapping."""
    try:
        text = data.decode(cfg.encoding, errors="replace")
    except LookupError:
        raise FeedError(f"{cfg.name}: unknown encoding {cfg.encoding!r}.") from None
    lines = io.StringIO(text)
    for _ in range(cfg.skip_rows):
        lines.readline()
    reader = csv.DictReader(lines, delimiter=cfg.delimiter)
    header = {h.strip(): h for h in (reader.fieldnames or []) if h}
    missing = [src for src in cfg.columns.values() if src not in header]
    if missing:
        raise FeedError(f"{cfg.name}: columns not found in the file: {missing}")
    items = {}
    for row in reader:
        values = {f: (row.get(header[src]) or "").strip() for f, src in cfg.columns.items()}
        sku = values.get("sku")
        if not sku:
            continue
        kw = {}
        for f, v in values.items():
            kw[f] = _number(v, f == "quantity") if f in NUMERIC else v
        items[sku] = Item(feed=cfg.name, **kw)
    return items


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def diff(old: Snapshot | None, new: Snapshot, limit: int = 100) -> dict:
    if old is None:
        return {"first_load": True, "items": len(new.items)}
    added = sorted(set(new.items) - set(old.items))
    removed = sorted(set(old.items) - set(new.items))
    stock, price = [], []
    for sku in sorted(set(new.items) & set(old.items)):
        a, b = old.items[sku], new.items[sku]
        if a.quantity != b.quantity:
            stock.append({"sku": sku, "was": a.quantity, "now": b.quantity})
        for f in ("cost", "msrp", "map"):
            if getattr(a, f) != getattr(b, f):
                price.append({"sku": sku, "field": f, "was": getattr(a, f), "now": getattr(b, f)})
    back = [s for s in stock if (s["was"] or 0) == 0 and (s["now"] or 0) > 0]
    out_ = [s for s in stock if (s["was"] or 0) > 0 and (s["now"] or 0) == 0]
    return {
        "first_load": False,
        "since": old.loaded_at,
        "added": added[:limit],
        "removed": removed[:limit],
        "back_in_stock": back[:limit],
        "out_of_stock": out_[:limit],
        "quantity_changes": stock[:limit],
        "price_changes": price[:limit],
        "counts": {
            "added": len(added),
            "removed": len(removed),
            "quantity": len(stock),
            "price": len(price),
        },
    }
