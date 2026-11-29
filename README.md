# dune-storage-inventory

Shows what you have stored in **Dune: Awakening**, across several servers, as one web page:
per item, the total, the grades you hold and where it is. Each server is read from a console API key
or from the Player Portal feed.

## The Smuggler's Ledger (several servers, one page)

Make one folder per server under `data/servers/`, named after its console's hostname, each with a
`server.json` (see `data/server.example.json`):

```
data/servers/console.example.com/server.json
data/servers/console.example.com/api.key
```

| `source` | Needs | How the feed arrives |
|---|---|---|
| `api` | `url`, `character`, a key | fetched from the console (`GET` requests only) |
| `portal` | `serverId` | fetched with the signed-in browser profile (see below) |
| `file` | nothing | you save `feed.json` in the folder yourself |

Then:

```sh
python3 tools/fetch_servers.py          # fetch every server, then build data/smugglers-ledger.html
python3 tools/build_page.py             # build the page from the feeds already saved
```

Graded items show one line with a count per grade. That includes items the game keeps as a
separate item per grade, such as Schematic Pattern.

`data/items.json` is the shared item catalog. A server that fails keeps its previous feed and is
marked "Out of date" on that build. `--hide-names` leaves Sietch, base and box names out of the page.

Optional settings: `label` (the name shown on the page; never the folder name), `enabled`,
a `container_bases.json` mapping in the folder, and for `api`: `grades` (`false` skips the one
request per box that reads item grades), `sietches` (`{"1": "name"}`), `pin`, `allowHttp`, `keyEnv`.

### The API key

Create a key in the console with **Read** on **Bases** and on **Sietches**, nothing else. On Windows,
save it encrypted for your own user, then paste the key at the prompt:

```powershell
Read-Host -AsSecureString "API key" | ConvertFrom-SecureString | Set-Content data\servers\console.example.com\api.key
```

On other systems set `"keyEnv": "NAME"` and export the key in that environment variable. A plain-text
key file is refused. Only bases your character owns and that are in a Sietch are read. A console with
a self-signed certificate needs `pin` (the `sha256/...` fingerprint the console shows).

### Sharing the page

The page is one file, a snapshot, with no login. Anyone who has it sees everything in it, which says
what you own and where. Many phone file previews do not run scripts and show it empty, so phone
viewers need it served from a web address; put any such address behind a sign-in.

## One feed at a time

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

Everything in `data/` except the two example files is git-ignored, as are saved feeds, mappings,
keys, pages and generated inventories elsewhere in the repo: they hold a player's holdings. CI
runs `tools/check-public-safe.sh` to catch identifiers, private addresses and email addresses in
tracked files.

## Tests

```sh
python3 -I -m unittest discover -s tests
```

Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Security policy: see the org-wide [SECURITY.md](https://github.com/Project-Arrakis/.github/blob/main/SECURITY.md).
