# gun-shop-mcp

One install for all four open-source [MCP](https://modelcontextprotocol.io) servers a small
gun shop can run with an AI assistant, plus the shared helpers.

```bash
pip install gun-shop-mcp
```

That installs:

| Package | Command |
| --- | --- |
| `gunshop-mcp-common` | `gun-shop-mcp` (list, doctor, config) |
| `gunshop-atf-ffl-mcp` | `atf-ffl-mcp` — public ATF FFL list |
| `gunshop-fastbound-mcp` | `fastbound-mcp` — FastBound A&D book (unofficial) |
| `gunshop-gunbroker-mcp` | `gunbroker-mcp` — GunBroker.com (unofficial) |
| `gunshop-distributor-feed-mcp` | `distributor-feed-mcp` — distributor inventory feeds |

```bash
gun-shop-mcp doctor --demo    # built-in fake data, no accounts, nothing sent anywhere
gun-shop-mcp config --demo    # ready-to-paste client config
```

This package has no code of its own beyond a version string. Each server is still its own
package, so you can also install only the ones you need.

**Not on PyPI yet.** Until it is, install from a clone: `pip install ./packages/bundle`,
or use the [uv workspace](https://github.com/rustydingo89/gun-shop-mcp#install). Full
docs, safety rules and a 5-minute quickstart:
[github.com/rustydingo89/gun-shop-mcp](https://github.com/rustydingo89/gun-shop-mcp).

atf-ffl needs [`ffl-lookup`](https://github.com/rustydingo89/ffl-lookup) (`>=0.2,<0.3`),
which is also packaged and ready but not published yet.
