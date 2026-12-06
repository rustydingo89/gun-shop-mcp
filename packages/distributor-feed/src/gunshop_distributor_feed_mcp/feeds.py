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
    except (OSError, ValueError) as exc:
        raise FeedError(f"Cannot read feed config {path}: {exc}") from None
    feeds = {}
    for name, spec in (raw.get("feeds") or {}).items():
        if not _NAME.match(name):
            raise FeedError(f"Feed name {name!r}: use lowercase letters, digits, - and _.")
        if not spec.get("source") or not isinstance(spec.get("columns"), dict):
            raise FeedError(f"Feed {name!r} needs a source and a columns mapping.")
        unknown = set(spec["columns"]) - set(FIELDS)
        if unknown:
            raise FeedError(f"Feed {name!r}: unknown columns {sorted(unknown)}; use {FIELDS}.")
        if "sku" not in spec["columns"]:
            raise FeedError(f"Feed {name!r}: the columns mapping needs a sku column.")
        source = spec["source"]
        if "://" not in source and not Path(source).is_absolute():
            source = str(Path(path).resolve().parent / source)  # relative to the config file
        feeds[name] = FeedConfig(
            name=name,
            source=source,
            columns=spec["columns"],
            delimiter=spec.get("delimiter", ","),
            encoding=spec.get("encoding", "utf-8-sig"),
            username_env=spec.get("username_env"),
            password_env=spec.get("password_env"),
            skip_rows=int(spec.get("skip_rows", 0)),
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
        auth = (user, pw) if user and pw else None
        try:
            with httpx.Client(transport=http_transport, timeout=120, follow_redirects=True) as c:
                resp = c.get(cfg.source, auth=auth)
        except httpx.HTTPError as exc:
            raise FeedError(f"{cfg.name}: download failed ({type(exc).__name__}).") from None
        if resp.status_code != 200:
            raise FeedError(f"{cfg.name}: download returned HTTP {resp.status_code}.")
        return resp.content
    if scheme in ("ftp", "ftps"):
        factory = ftp_factory or (ftplib.FTP_TLS if scheme == "ftps" else ftplib.FTP)
        buf = io.BytesIO()
        try:
            ftp = factory()
            ftp.connect(url.hostname, url.port or 21, timeout=120)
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
    text = data.decode(cfg.encoding, errors="replace")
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
