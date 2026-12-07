"""The bundle is a meta-package: a version and a dependency list, no extra tools."""

from importlib.metadata import requires

import gun_shop_mcp


def test_version_is_set():
    assert gun_shop_mcp.__version__


def _req_name(req: str) -> str:
    for sep in (">", "<", "=", ";", "["):
        req = req.split(sep, 1)[0]
    return req.strip()


def test_depends_on_common_and_every_server():
    needed = {
        "gunshop-mcp-common",
        "gunshop-atf-ffl-mcp",
        "gunshop-fastbound-mcp",
        "gunshop-gunbroker-mcp",
        "gunshop-distributor-feed-mcp",
    }
    listed = {_req_name(req) for req in requires("gun-shop-mcp") or []}
    assert needed <= listed
