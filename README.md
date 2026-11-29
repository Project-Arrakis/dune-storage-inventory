# dune-storage-inventory

Turns the Player Portal storage feed of a **Dune: Awakening** account into an inventory:
per item, the total quantity, stacks, volume and which containers hold it.

## What it does

`build_inventory.py` reads two inputs and writes two outputs:

| | |
|---|---|
| In | the portal feed (`/api/v1/servers/<server-id>/player-portal`, saved while signed in) |
| In | the game item catalog (`items.json`: id, name, group, volume, maxStack, sold) |
| Out | `storage_holdings.json` — items, containers, per-base rollup, warnings |
| Out | `storage_inventory.csv` — one row per item, ready to import into a sheet |

Stacks are calculated as `ceil(quantity / maxStack)` for each container and grade, using the
catalog and not the portal, so oversized stacks are counted as proper ones. An item missing from
the catalog has no stack count or volume and is left out of those totals. Items in a container the
feed does not list are still counted, and reported in a warning.

## Usage

```sh
python3 build_inventory.py data/feed.json data/items.json
```

All JSON files live in `data/`, and outputs go there unless `--out` says otherwise. Copy
`data/container_bases.example.json` to `data/container_bases.json` and edit it. Nothing is
hard-coded to a base, map or container type, so a new base or map needs no code change.

The mapping file `data/container_bases.json` is loaded when it exists under the folder you run
from; `--bases FILE` reads another file instead. The `mapping:` line in the output names the file
used. In the mapping, `containers` maps a container id to a base, and `names` maps a container
name (left) to a base (right).

The per-base table lists every base holding containers, plus owned bases that hold none. To narrow
it, set `focusBases` in the mapping file to a list of base names. The table then shows only those
and `unassigned`, so its quantities can add up to less than the total. Item totals and the
container list always cover everything.

## Getting the feed

`tools/fetch_feed.py` fetches your own feed with a browser profile you sign in to once. It sends
the same single request the portal page makes and is meant to run at most once a day.

```sh
pip install -r requirements.txt && python -m playwright install chromium
python3 tools/fetch_feed.py --server-id <uuid> --login          # once, sign in when the window opens
python3 tools/fetch_feed.py --server-id <uuid> --build data/items.json
```

Exit code 2 means the session expired; run `--login` again. On Windows, schedule the second command
with Task Scheduler. The profile folder holds session cookies: keep it out of git and cloud sync.

## Known limits of the feed

- Containers carry only an id, a name and a map. There is no container-to-base link, so
  bases come from `data/container_bases.json` (by container id or name) or from a base field if
  the portal ever adds one. Unmapped containers are reported as `unassigned`.
- The feed sets `truncated: true`; the script warns, because the inventory may be incomplete.
  Container totals can agree with their rows even when whole containers are missing.
- Two bases can share a name, so a name alone is not used when it is ambiguous.

## Data stays out of git

Everything in `data/` except the example mapping is git-ignored, as are saved feeds, mappings and
generated inventories elsewhere in the repo: they hold a player's holdings and container ids. CI
runs `tools/check-public-safe.sh` to catch identifiers, private addresses and email addresses in
tracked files.

## Tests

```sh
python3 -I -m unittest discover -s tests
```

Security policy: see the org-wide [SECURITY.md](https://github.com/Project-Arrakis/.github/blob/main/SECURITY.md).
