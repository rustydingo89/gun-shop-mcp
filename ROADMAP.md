# Roadmap

A short backlog for small shops that want an AI client to read their FFL list, bound book,
listings and distributor feeds safely. Work ships weekly (by Thursday) with tests. Publishing
to PyPI and any live call to a real FastBound or GunBroker account are the maintainer's call.

## Now (next week)

- **Publish to PyPI** after ffl-lookup, once the maintainer approves (see
  [docs/releasing.md](docs/releasing.md)), as v0.2.1 (tag only then). Then add `uvx`
  install lines and a `gun-shop-mcp config --uvx` mode, so a shop can connect a client
  without cloning the repo.

## Next

- Distributor feeds: a column-mapping file for each feed, so a new CSV layout is a config
  change, not code.
- FastBound: a read-only "what changed since yesterday" summary tool for the morning check.
- A recorded demo (terminal GIF) of a client using the demo servers.

## Later

- A `--live` check run against a real FastBound sandbox account, if the maintainer gets one.
- GunBroker write tools stay preview-first; consider a daily cap on writes.

## Done this week (Dec 6–10, 2026)

- All five server and common packages ready for PyPI, not published: metadata, absolute
  README links, `uv build --all-packages` plus `twine check --strict`, a clean-venv install
  from the built wheels in CI, and a switched-off trusted-publishing workflow.
- A `gun-shop-mcp` bundle package (`packages/bundle`) so `pip install gun-shop-mcp` pulls
  in all four servers plus common. Wired into CI and into the release workflow (bundle
  uploads after the others, still off). Not published.
