"""Demo mode: fake GunBroker listings served by an in-memory ``httpx.MockTransport``.

Every listing, seller, price and item number here is invented. Nothing leaves the machine.
In demo mode the account tools act as the fake seller ``demo-shop``; writes (when
``GUNBROKER_ALLOW_WRITES=1``) are accepted but never stored.
"""

from __future__ import annotations

import json

import httpx

BASE_URL = "https://api.sandbox.gunbroker.invalid/v1"
DEMO_USER = "demo-shop"

_ROWS = [
    # item, title, price, buy now, bids, fixed, qty, ends, seller, category, condition, upc
    (
        900000001,
        "Example Arms Demo 1 9mm pistol (FAKE)",
        189.0,
        189.0,
        0,
        True,
        3,
        "2027-01-05T18:00:00Z",
        DEMO_USER,
        "Semi Auto Pistols",
        "New",
        "000000000017",
    ),
    (
        900000002,
        "Example Arms Demo 1 9mm pistol, 2 mags (FAKE)",
        165.0,
        None,
        7,
        False,
        1,
        "2026-12-09T02:15:00Z",
        "sample-seller-1",
        "Semi Auto Pistols",
        "Used",
        "000000000017",
    ),
    (
        900000003,
        "Example Arms Demo 1 9mm pistol LNIB (FAKE)",
        175.0,
        205.0,
        2,
        False,
        1,
        "2026-12-11T20:30:00Z",
        "sample-seller-2",
        "Semi Auto Pistols",
        "Used",
        "000000000017",
    ),
    (
        900000004,
        "Example Arms Demo 2 .22 LR rifle (FAKE)",
        149.0,
        149.0,
        0,
        True,
        5,
        "2027-01-02T17:00:00Z",
        "sample-seller-3",
        "Rimfire Rifles",
        "New",
        "000000000024",
    ),
    (
        900000005,
        "Sample Optics Dot 1 red dot (FAKE)",
        79.0,
        79.0,
        0,
        True,
        12,
        "2027-01-10T16:00:00Z",
        DEMO_USER,
        "Red Dot Sights",
        "New",
        "000000000031",
    ),
    (
        900000006,
        "Placeholder Firearms Sample 12 shotgun (FAKE)",
        240.0,
        None,
        3,
        False,
        1,
        "2026-12-08T23:59:00Z",
        "sample-seller-1",
        "Pump Action Shotguns",
        "Used",
        "",
    ),
    (
        900000007,
        "Placeholder Ammo 9mm 115gr 50rd (FAKE)",
        17.5,
        17.5,
        0,
        True,
        40,
        "2027-01-20T15:00:00Z",
        "sample-seller-4",
        "Pistol Ammunition",
        "New",
        "000000000048",
    ),
]

ITEMS = [
    {
        "itemID": r[0],
        "title": r[1],
        "price": r[2],
        "buyNowPrice": r[3],
        "currentBid": r[2] if not r[5] else None,
        "bids": r[4],
        "isFixedPrice": r[5],
        "quantity": r[6],
        "endingDate": r[7],
        "seller": {"username": r[8]},
        "categoryName": r[9],
        "condition": r[10],
        "upc": r[11],
        "sku": f"DEMO-{r[0] % 1000:03d}",
        "descriptionOnly": f"{r[1]}. This is a fake demo listing; it does not exist.",
        "thumbnailURL": None,
    }
    for r in _ROWS
]
CONDITION_CODES = {1: "New", 2: "New Old Stock", 3: "Used"}


def _search(params) -> list:
    rows = ITEMS
    kw = (params.get("Keywords") or "").lower().split()
    if kw:
        rows = [r for r in rows if all(w in r["title"].lower() for w in kw)]
    if params.get("UPC"):
        rows = [r for r in rows if r["upc"] and r["upc"].lstrip("0") == params["UPC"].lstrip("0")]
    if params.get("MinPrice"):
        rows = [r for r in rows if r["price"] >= float(params["MinPrice"])]
    if params.get("MaxPrice"):
        rows = [r for r in rows if r["price"] <= float(params["MaxPrice"])]
    if params.get("BuyNowOnly") == "true":
        rows = [r for r in rows if r["buyNowPrice"]]
    if params.get("Condition"):
        want = CONDITION_CODES.get(int(params["Condition"]))
        rows = [r for r in rows if r["condition"] == want]
    return rows


def _page(rows: list, params) -> dict:
    size = int(params.get("PageSize", 25))
    index = int(params.get("PageIndex", 1))
    start = (index - 1) * size
    return {"count": len(rows), "results": rows[start : start + size]}


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path.split("/v1/", 1)[-1].strip("/")
    params = request.url.params
    if path == "Users/AccessToken" and request.method == "POST":
        return httpx.Response(200, json={"accessToken": "demo-access-token"})
    if request.method in ("POST", "PUT"):
        return httpx.Response(
            200, json={"userMessage": "Demo: accepted but not stored.", "demo": True}
        )
    if path == "Items":
        return httpx.Response(200, json=_page(_search(params), params))
    if path == "ItemsSelling":
        mine = [r for r in ITEMS if r["seller"]["username"] == DEMO_USER]
        return httpx.Response(200, json=_page(mine, params))
    if path.startswith("Items/"):
        try:
            n = int(path.split("/")[1])
        except ValueError:
            n = -1
        row = next((r for r in ITEMS if r["itemID"] == n), None)
        if row:
            return httpx.Response(200, json=row)
        return httpx.Response(404, content=json.dumps({"userMessage": "Item not found (demo)."}))
    return httpx.Response(404, json={"userMessage": "Not found (demo)."})


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(handler)
