"""Demo mode: a fake FastBound account served by an in-memory ``httpx.MockTransport``.

Every id, serial, name and address here is invented. Nothing leaves the machine. Writes
(when ``FASTBOUND_ALLOW_WRITES=1``) are accepted and answered with fake ids, but nothing is
stored, so the demo book never changes.
"""

from __future__ import annotations

import json
from urllib.parse import unquote

import httpx

BASE_URL = "https://demo.fastbound.invalid"
ACCOUNT = "00000"


def _id(n: int, kind: str) -> str:
    return f"{kind}0000000-0000-4000-8000-{n:012d}"


ITEMS = [
    {
        "manufacturer": "Example Arms",
        "model": "Demo 1",
        "serial": "FAKE0001",
        "type": "Pistol",
        "caliber": "9mm",
        "location": "Case A",
        "sku": "EW-1001",
        "upc": "000000000017",
        "acquireDate": "2026-10-01",
        "disposeDate": None,
    },
    {
        "manufacturer": "Example Arms",
        "model": "Demo 1",
        "serial": "FAKE0002",
        "type": "Pistol",
        "caliber": "9mm",
        "location": "Case A",
        "sku": "EW-1001",
        "upc": "000000000017",
        "acquireDate": "2026-10-01",
        "disposeDate": "2026-11-14",
    },
    {
        "manufacturer": "Example Arms",
        "model": "Demo 2",
        "serial": "FAKE0003",
        "type": "Rifle",
        "caliber": ".22 LR",
        "location": "Rack 2",
        "sku": "EW-1002",
        "upc": "000000000024",
        "acquireDate": "2026-10-20",
        "disposeDate": None,
    },
    {
        "manufacturer": "Placeholder Firearms",
        "model": "Sample 12",
        "serial": "FAKE0004",
        "type": "Shotgun",
        "caliber": "12 GA",
        "location": "Rack 1",
        "sku": "",
        "upc": "",
        "acquireDate": "2026-11-02",
        "disposeDate": None,
    },
    {
        "manufacturer": "Mock Precision",
        "model": "Test Can 30",
        "serial": "FAKE0005",
        "type": "Silencer",
        "caliber": "30 cal",
        "location": "Safe",
        "sku": "",
        "upc": "",
        "acquireDate": "2026-11-05",
        "disposeDate": None,
    },
    {
        "manufacturer": "Example Arms",
        "model": "Demo 3",
        "serial": "FAKE0006",
        "type": "Revolver",
        "caliber": ".38 SPL",
        "location": "Case B",
        "sku": "",
        "upc": "",
        "acquireDate": "2026-09-12",
        "disposeDate": "2026-12-01",
    },
]
for i, item in enumerate(ITEMS, 1):
    item["id"] = _id(i, "1")
    item["externalId"] = f"POS-{1000 + i}"

CONTACTS = [
    {
        "id": _id(1, "c"),
        "externalId": "VEND-1",
        "fflNumber": "9-99-999-01-9Z-00001",
        "licenseName": "EXAMPLE WHOLESALE LLC",
        "tradeName": "Example Wholesale (FAKE)",
        "premiseCity": "Demoville",
        "premiseState": "ZZ",
        "premiseZipCode": "00101",
    },
    {
        "id": _id(2, "c"),
        "externalId": "VEND-2",
        "fflNumber": "9-99-999-07-9Z-00002",
        "licenseName": "MOCK PRECISION INC",
        "tradeName": "Mock Precision (FAKE)",
        "premiseCity": "Sampletown",
        "premiseState": "ZZ",
        "premiseZipCode": "00105",
    },
    {
        "id": _id(3, "c"),
        "externalId": "CUST-1",
        "firstName": "Pat",
        "lastName": "Example",
        "premiseCity": "Demoville",
        "premiseState": "ZZ",
        "premiseZipCode": "00101",
    },
    {
        "id": _id(4, "c"),
        "externalId": "CUST-2",
        "organizationName": "Demo County Sheriff (FAKE)",
        "premiseCity": "Demoville",
        "premiseState": "ZZ",
        "premiseZipCode": "00102",
    },
]

ACQUISITIONS = [
    {
        "id": _id(1, "a"),
        "type": "Purchase",
        "date": "2026-10-01",
        "contactId": _id(1, "c"),
        "purchaseOrderNumber": "PO-0001",
        "invoiceNumber": "INV-FAKE-01",
        "itemIds": [_id(1, "1"), _id(2, "1")],
    },
    {
        "id": _id(2, "a"),
        "type": "Purchase",
        "date": "2026-10-20",
        "contactId": _id(1, "c"),
        "purchaseOrderNumber": "PO-0002",
        "invoiceNumber": "INV-FAKE-02",
        "itemIds": [_id(3, "1")],
    },
    {
        "id": _id(3, "a"),
        "type": "Purchase",
        "date": "2026-11-05",
        "contactId": _id(2, "c"),
        "purchaseOrderNumber": "PO-0003",
        "invoiceNumber": "INV-FAKE-03",
        "itemIds": [_id(5, "1")],
    },
]

DISPOSITIONS = [
    {
        "id": _id(1, "d"),
        "type": "Sale",
        "date": "2026-11-14",
        "contactId": _id(3, "c"),
        "invoiceNumber": "SALE-0001",
        "ttsn": "FAKE-TTSN-0001",
        "itemIds": [_id(2, "1")],
    },
    {
        "id": _id(2, "d"),
        "type": "Sale",
        "date": "2026-12-01",
        "contactId": _id(4, "c"),
        "invoiceNumber": "SALE-0002",
        "itemIds": [_id(6, "1")],
    },
]

ACCOUNT_INFO = {
    "accountNumber": int(ACCOUNT),
    "licenseName": "DEMO GUN SHOP LLC (FAKE)",
    "tradeName": "Demo Gun Shop",
    "fflNumber": "9-99-999-01-9Z-99999",
    "demo": True,
}

_FILTERS = {
    "serial": "serial",
    "manufacturer": "manufacturer",
    "model": "model",
    "caliber": "caliber",
    "sku": "sku",
    "upc": "upc",
    "location": "location",
}


def _page(rows: list, params, key: str) -> dict:
    take = int(params.get("take", 25))
    skip = int(params.get("skip", 0))
    return {key: rows[skip : skip + take], "records": len(rows)}


def _search_items(params) -> list:
    rows = ITEMS
    if params.get("search"):
        words = params["search"].lower().split()
        rows = [r for r in rows if all(w in json.dumps(r).lower() for w in words)]
    for param, fld in _FILTERS.items():
        if params.get(param):
            want = params[param].lower()
            rows = [r for r in rows if want in str(r.get(fld) or "").lower()]
    for param, fld, op in (
        ("acquiredOnOrAfter", "acquireDate", "ge"),
        ("acquiredOnOrBefore", "acquireDate", "le"),
        ("disposedOnOrAfter", "disposeDate", "ge"),
        ("disposedOnOrBefore", "disposeDate", "le"),
    ):
        if params.get(param):
            v = params[param]
            rows = [r for r in rows if r.get(fld) and (r[fld] >= v if op == "ge" else r[fld] <= v)]
    return rows


def _by(rows: list, key: str, value: str):
    return next((r for r in rows if r.get(key) == value), None)


def _match(rows: list, params, mapping: dict) -> list:
    for param, fld in mapping.items():
        if params.get(param):
            want = params[param].lower()
            rows = [r for r in rows if want in str(r.get(fld) or "").lower()]
    return rows


def handler(request: httpx.Request) -> httpx.Response:
    prefix = f"/{ACCOUNT}/api/"
    path = unquote(request.url.path)
    if not path.startswith(prefix):
        return httpx.Response(404, json={"message": "Not found (demo)."})
    parts = path[len(prefix) :].strip("/").split("/")
    params = request.url.params
    method = request.method

    if method != "GET":
        if parts[-1] == "Commit":
            return httpx.Response(204)
        return httpx.Response(200, json={"id": _id(999, "9"), "demo": True, "stored": False})

    tables = {
        "Items": ITEMS,
        "Acquisitions": ACQUISITIONS,
        "Dispositions": DISPOSITIONS,
        "Contacts": CONTACTS,
    }
    if parts == ["Account"]:
        return httpx.Response(200, json=ACCOUNT_INFO)
    if parts == ["Items"]:
        return httpx.Response(200, json=_page(_search_items(params), params, "items"))
    if parts == ["Acquisitions"]:
        rows = _match(
            ACQUISITIONS,
            params,
            {
                "type": "type",
                "purchaseOrderNumber": "purchaseOrderNumber",
                "invoiceNumber": "invoiceNumber",
                "acquiredFromContactId": "contactId",
            },
        )
        if params.get("itemId"):
            rows = [r for r in rows if params["itemId"] in r["itemIds"]]
        return httpx.Response(200, json=_page(rows, params, "acquisitions"))
    if parts == ["Dispositions"]:
        rows = _match(
            DISPOSITIONS,
            params,
            {
                "type": "type",
                "TTSN": "ttsn",
                "invoiceNumber": "invoiceNumber",
                "disposedToContactId": "contactId",
            },
        )
        if params.get("itemId"):
            rows = [r for r in rows if params["itemId"] in r["itemIds"]]
        return httpx.Response(200, json=_page(rows, params, "dispositions"))
    if parts == ["Contacts"]:
        rows = _match(
            CONTACTS,
            params,
            {
                "fflNumber": "fflNumber",
                "licenseName": "licenseName",
                "tradeName": "tradeName",
                "organizationName": "organizationName",
                "firstName": "firstName",
                "lastName": "lastName",
            },
        )
        return httpx.Response(200, json=_page(rows, params, "contacts"))
    if len(parts) == 3 and parts[1] == "GetByExternalId" and parts[0] in tables:
        row = _by(tables[parts[0]], "externalId", parts[2])
        return httpx.Response(200, json=row) if row else httpx.Response(404, json={})
    if len(parts) == 3 and parts[0] == "Dispositions" and parts[2] == "Items":
        d = _by(DISPOSITIONS, "id", parts[1])
        if not d:
            return httpx.Response(404, json={})
        return httpx.Response(200, json={"items": [i for i in ITEMS if i["id"] in d["itemIds"]]})
    if len(parts) == 2 and parts[0] in tables:
        row = _by(tables[parts[0]], "id", parts[1])
        return httpx.Response(200, json=row) if row else httpx.Response(404, json={})
    return httpx.Response(404, json={"message": "Not found (demo)."})


def transport() -> httpx.MockTransport:
    return httpx.MockTransport(handler)
