# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `tools/build_page.py`: builds "The Smuggler's Ledger", one self-contained web page for all servers,
  with a rollup, a view per server, search, grades per item and 66 color themes.
- `tools/fetch_servers.py`: one folder per server in `data/servers/`, each with its own `server.json`;
  a failing server keeps its previous feed.
- Console API source (`tools/console_api.py`): reads your own bases and boxes with a read-only key,
  saved encrypted or taken from the environment.
- Mapping key `baseNames`; boxes carry their base's Sietch; a warning when the feed lists owned
  bases that are in no Sietch.
- `build_inventory.py`: builds JSON and CSV inventories from the Player Portal feed and the game
  item catalog, with stacks recalculated from the catalog's max stack.
- Container-to-base mapping (`data/container_bases.json`) so bases can be added without code changes.
- The mapping file is loaded automatically when present; `--bases FILE` reads another one, and the
  output names the file used.
- All JSON inputs and outputs live in `data/`, which is the default output folder.
- Warnings for truncated feeds and for items missing from the catalog.
- Optional `focusBases` list to limit the per-base table. Without it, a base with no containers is
  listed only if it is owned.
- `tools/fetch_feed.py`: fetches the signed-in player's own feed once per run via a persistent browser profile.
- CI: unit tests, public-safety check and its test, shared security scan and link check.

### Fixed

- Input JSON files that start with a byte-order mark now load.
- Stacks are rounded up for each container and grade instead of once from the item total.
- Items in containers the feed does not list now appear in the container and base rollups, with a
  warning.
- Items missing from the catalog have no stack count or volume, instead of counting one stack per
  unit and zero volume.

- `tools/check-public-safe.sh` matches every RFC1918 range as four-part addresses, including 10/8
  and addresses that end a sentence.
- Examples and tests use placeholder base names and container ids.
- Saved feeds and generated inventories are git-ignored in any folder.
