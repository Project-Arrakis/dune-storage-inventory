# dune-storage-inventory

Shows what you have stored in **Dune: Awakening**, across several servers, as one web page:
per item, the total, the grades you hold and where it is. Each server is read from a console API key
or from the Player Portal feed.

The same data also feeds a private **Player Portal** for all your characters, on this computer only: see [docs/PORTAL.md](docs/PORTAL.md).

A hosted version for the players of one operator's own server (sign in with Steam, see only your own character) is built as `tools/hosted_pilot.py`; for that server a separate **collector**, `tools/hosted_collector.py`, prepares each player's data after they first sign in, using the operator's console key kept age-encrypted and read-only. The hosted server has two pages: the classic page (the private portal's own page, kept at `/classic/`) and a new page at `/new/` that runs the editor's own page code, vendored under `portal/vendor/`, read-only, over the same datasets (its shell, adapter and tests are in `portal/shell/`; it is served only while an on/off switch file says on). This repository holds the code and the template files for running it (`deploy/`: service units, a port filter, log retention, a backup script and timer, alert units and a commit check); it does not install or start anything by itself. The steps are in [docs/HOSTED-PORTAL-DEPLOYMENT.md](docs/HOSTED-PORTAL-DEPLOYMENT.md) (sections 7a, 8 and 9), the design in [docs/HOSTED-PORTAL-THREAT-MODEL.md](docs/HOSTED-PORTAL-THREAT-MODEL.md) and the pages in [docs/PORTAL.md](docs/PORTAL.md) ("Hosted version").

## The Smuggler's Ledger (several servers, one page)

Make one folder per server under `data/servers/`, named after its console's hostname, each with a
`server.json` (see `data/server.example.json`):

```
data/servers/console.example.com/server.json
data/servers/console.example.com/api.key
```

For `api`, the folder name must be the host name in `url`, without `https://` or the port (for an
IPv6 address, write `-` for each `:`), so a key only goes to its own console. For a second console on
the same host, add `_` and the port from `url`, such as `console.example.com_8443`. Two hosts cannot
share one `keyEnv` variable.

| `source` | Needs | How the feed arrives |
|---|---|---|
| `api` | `url`, `character`, a key | fetched from the console (`GET` requests only) |
| `portal` | `serverId` | fetched with the signed-in browser profile (see below) |
| `file` | nothing | you save `feed.json` in the folder yourself |

Plain `http` works without a setting only for this machine (`localhost`, `127.x.x.x`, `::1`). Any
other `http` address, also on your home network or Tailscale, needs `"allowHttp": true`. The key then
travels unencrypted unless something else encrypts the path (a VPN such as Tailscale does, an
ordinary home network does not), so use `https` where you can.

Then:

```sh
python3 tools/fetch_servers.py          # fetch every server, then build data/smugglers-ledger.html
python3 tools/build_page.py             # build the page from the feeds already saved
python3 tools/serve_page.py             # show it at http://localhost:8080/ (this computer only)
```

`serve_page.py` serves that one page file at `/`, and the private Player Portal at `/portal/` (the
portal's own files and the data `build_portal.py` wrote, by an exact list of names, and only to this
computer), and nothing else. It reads the page file again on every visit, so reload after a fetch. It needs no sign-in because only this computer can reach it: it refuses other
host names, and a host that is not this computer needs `--allow-network`, which lets everyone on
your network read the page. Use `--port` for another port and `--page` for another file. Never
forward its port to the internet.

Graded items show one line with a count per grade. That includes items the game keeps as a
separate item per grade, such as Schematic Pattern.

Storage boxes are not the only thing counted: other placeables that hold items count too, and the
page calls each of them a box. With `api` they are what the console lists in a base's inventory:
storage containers, refineries, fabricators, recyclers, repair stations and the sub-fief console.
The portal feed counts every placeable you own that holds items.

A server that fails keeps its previous feed and the others carry on. The page shows when each server
was counted, and marks it "Out of date" when its last fetch failed or its count is more than 3 days
old or has no readable date. A new feed with no item rows never replaces one that has some; if the
storage really is empty, delete that server's `feed.json` and fetch again. A replaced feed is kept as
`feed.previous.json`, unless it holds the same rows as the new one or both were cut short.

Each server is shown under its own name: the one in the feed (the Player Portal feed carries it; an
`api` server gives it when the key may read the server status, see below). Without a name the page
says "Server 1", "Server 2" and so on, never the folder name. Servers with the same name get " #2",
" #3". Optional settings: `label` (the name shown on the page; it wins over the server's own name), `enabled`,
a `container_bases.json` mapping in the folder, and for `api`: `grades` (`false` skips the one
request per box that reads item grades), `sietches` (`{"1": "name"}`), `pin`, `allowHttp`, `keyEnv`,
`playerId`.

### The item catalog

The tools need `data/items.json`, the item catalog (`--items FILE` names another file for
`fetch_servers.py` and `build_page.py`). This repository does not ship it, because it is game data,
and the tools do not download it: you have to supply the file. Its form, with a made-up item:

```json
{"columns": ["id", "name", "group", "volume", "maxStack"],
 "items": [["ExampleItem", "Example item", "Resources", 0.5, 500]]}
```

`columns` must name those five; more are allowed. Each entry of `items` is a list in the order of
`columns`. `id` is the text a feed uses as `templateId`, matched without regard to case. `name` and
`group` are text or `null`; `volume` and `maxStack` are numbers of 0 or more, or `null`. A top-level
`source` is optional and is copied into `storage_holdings.json`. If the file is missing or not in
this form, the tools stop with a message; `fetch_servers.py` does so before fetching (with
`--no-build` it does not need the file).

### The API key

In the console, under **Settings**, **API Keys**, create a key with **Read** on **Bases** and on
**Sietches**, nothing else, and give it an expiry date (without one it never expires).

Optionally add Read on **Players**: with it, a base the console lists under a deleted character is
said so ("belongs to a deleted character") instead of just "no Sietch". Without it nothing changes. The tool
keeps only the id and name of such a base from that answer, nothing about the deleted characters.

Optionally add Read on **Server** so the page can show the game server's own name. The tool only
reads the server's title from that answer and saves nothing else of it. Without it, set `label` in
`server.json`.

The key can do more than this tool does with it. Read on Bases lets whoever holds it read **every
player's** bases on that server, with their owners and what is stored in them, so look after it
accordingly. To replace a key, create a new one, save it as below, then revoke the old one. If a PC,
a server folder or the key itself may be in other hands, revoke the key in the console (**disable**
only switches it off until you enable it again). Do the same with the old key when you move to a new
PC: an encrypted `api.key` cannot be read there.

On Windows, save the key encrypted for your own user, then paste it at the prompt:

```powershell
Read-Host -AsSecureString "API key" | ConvertFrom-SecureString | Set-Content data\servers\console.example.com\api.key
```

On other systems set `"keyEnv": "NAME"` and export the key in that environment variable. The variable
holds the key in plain text: if you make it permanent (a shell profile, `setx`, a scheduled task's
script), it is stored unencrypted there. A plain-text `api.key` file is refused.

A console with a self-signed certificate needs `pin` (the `sha256/...` fingerprint the console
shows).

### Whose bases are read

With `api`, only bases your character owns and that are in a Sietch are read, and the page says how
many bases in no Sietch were left out.
Water per base is read from the base's own water route (Read on Bases) for the character tabs of a console
server; a base with no answer shows "not reported".
The cargo hold of each of your own vehicles is read from `GET /api/vehicles/<id>/storage` (Read on Vehicles): one row per item
and grade with the quantity, the number of stacks, the lowest durability in percent and how many augments are applied. A box's
item rows carry the same two wear fields when the console gives them. A hold with no answer has no cargo line; an empty hold is
an empty list. A durability is a percent only when both its numbers are there (never 0% or 100% for a missing one).

The console's base list names an owner but gives no player id. If two or more players on a server
have your character name (ignoring case), that server fails, and the terminal lists each matching
player id with its bases. Add yours to `server.json` as `"playerId"` (digits, such as `12`; it is
the console's own player id, **not** a Steam id). Then only bases listed under your character name
whose owner has that id are read; other bases are neither read nor reported as left out. If the
console cannot say who owns a base, or that id owns none of them, the server fails and its previous
feed is kept. Player ids and permission lists are not written to the feed, the page or the other
files.

Limits: without `playerId`, the check looks at no more than 100 matching characters, so on a server
with more matches a namesake could be missed, and if the console cannot give the list of characters
the fetch goes on by name alone. With `playerId`, only bases the base list names for your character
are checked, so `character` still has to be right.

### Sharing the page

The page is one file, a snapshot, with no login. Anyone who has it sees everything in it, which says
what you own and where. A copy you have sent, or that someone has saved, cannot be taken back.
`--hide-names` leaves Sietch, base and box names out of the page, and a server's own name too
("Server 1", "Server 2"); items, quantities and a `label` you wrote yourself stay.

Many phone file previews do not run scripts and show the page empty, so phone viewers need it served
from a web address. `serve_page.py` gives one on this computer only; for anyone else it is not
enough. Put that address behind a sign-in: each viewer has to prove who they are, and
only the people you allow get in. A long or hard-to-guess address, an unlisted link or a request to
search engines not to list the page is not a sign-in, and anything on a public website or in a public
repository is open to everyone.

## One feed at a time

`build_inventory.py` reads two inputs and writes two outputs:

| | |
|---|---|
| In | the portal feed (`/api/v1/servers/<server-id>/player-portal`, saved while signed in) |
| In | the item catalog (`items.json`, see above) |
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

`tools/fetch_feed.py` fetches your own feed with a browser profile you sign in to once. Each run
opens your player page and then sends one request of its own for the feed. The page also makes its
own requests, which may include that same one. Run it at most once a day.

`requirements.txt` also names Pillow, which only the picture tools (`tools/portal_pictures.py`, `tools/item_pictures.py`) and their tests need; the feed fetch does not.

```sh
pip install -r requirements.txt && python -m playwright install chromium
python3 tools/fetch_feed.py --server-id <uuid> --login          # once, sign in when the window opens
python3 tools/fetch_feed.py --server-id <uuid> --build data/items.json
```

Exit code 2 means the session expired; run `--login` again. Code 3 means the answer was unexpected
or was not saved, and code 1 that Playwright is missing or the file could not be written. A saved
feed that gets replaced is kept as `feed.previous.json` (named after `--out`), unless it holds the
same rows as the new one or both were cut short, and a feed with no item rows never replaces one that
has some. On Windows, schedule the second command with Task
Scheduler. The profile folder holds session cookies: keep it out of git and cloud sync.

## Known limits of the feed

- An older portal sends containers with only an id, a name and a map, and the name is the base's
  name, not the box's. Then bases come from `data/container_bases.json` (by container id or name).
  Unmapped containers are reported as `unassigned`. A newer portal (Red-Blink's console v1.4.71 and
  later, once the host has updated) adds `baseId`, `baseName`, `ownerId`, `typeName` and the box's
  own name, and leaves out bases that are in no Sietch. The script uses `baseId` and `baseName` by
  itself, and stops warning about bases in no Sietch when every box is linked to a live base.
- The feed sets `truncated: true`; the script warns, because the inventory may be incomplete.
  A newer portal also says how many item rows and containers it left out (`omittedItemRows`,
  `omittedContainers`), and the warning repeats those counts. Container totals can agree with their
  rows even when whole containers are missing.
- Two bases can share a name, so a name alone is not used when it is ambiguous.

## Data stays out of git

Everything in `data/` except the two example files and the empty `.gitkeep` is git-ignored.
Elsewhere in the repo, git ignores these by name: `server.json`, `container_bases.json`, `*.key`,
saved feeds (`feed*.json`, `player-portal*.json`, `player_portal*.json`, `portal-feed*.json`),
`*.previous.json`, `fetch_status.json`, `storage_holdings.json`, `storage_inventory.csv`, `*.patch`,
`*.tmp`, `out/`, `__pycache__/`, `*.pyc`, `portal/node_modules/` and every `*.html` file except the
ones that are part of the code: `tools/page_template.html`, `portal/index.html`,
`portal/shell/index.html`, `portal/shell/notices.html` and the editor's pages under `portal/vendor/`.
A file you save outside `data/` under another name is not ignored.

CI runs `tools/check-public-safe.sh` on tracked files (and `tools/test-check-public-safe.sh`, which proves the check rejects each kind of private value). It looks for player handles (name and number),
Player Portal server ids (any UUID), console API keys, private IPv4 addresses (including the
100.64/10 range), IPv6 unique-local addresses, `*.ts.net` names and email addresses. It cannot
recognise everything, a character or base name for instance.

## Releases

Versions, tags and releases follow the organization's release requirement (Requirement 34): SemVer, annotated `vX.Y.Z` tags, candidates `-beta.N` and `-rc.N`, and a final that is the same commit as the last accepted `-rc.N`. The `VERSION` file holds the target version, `tools/release_check.py` checks a tag, and `.github/workflows/release.yml` publishes the release. Production runs a final tag only. See [docs/RELEASING.md](docs/RELEASING.md).

## Tests

```sh
python3 -I -m unittest discover -s tests
(cd portal && npm ci --ignore-scripts)     # once: the portal tests' one development dependency (a DOM parser), never shipped
node --test portal/tests/*.test.mjs        # the portal page's own tests; needs Node 20.19 or later
./tools/test-check-public-safe.sh          # the public-safety check's own test
```

CI runs all three, and `tools/check-public-safe.sh` itself. Without the `npm ci` step only the node
tests that need the DOM parser are skipped locally (in CI a missing install fails). The tests of the page's script need Playwright and its Chromium (see "Getting the feed" for the
install command) and are skipped without them; with the environment variable `REQUIRE_PAGE_TESTS=1`
they fail instead. The tests of the picture tools need Pillow (in `requirements.txt`) and one test of
the collector's key round trip needs the real `age` program; both are skipped without them, and with
`REQUIRE_TOOL_TESTS=1` they fail instead. CI sets both, and then runs `tools/check_test_skips.py`
over the log, which fails on any skip but the two tests that can run on another platform only. `-I`
does not see packages installed for your user only, so install into a virtual environment and run the
tests with its Python.

## Credits

dune-storage-inventory is part of [Project Arrakis](https://github.com/Project-Arrakis), created and maintained by Dark Dante ([yacketrj](https://github.com/yacketrj)) with contributions from the community. Please credit [Dark Dante (yacketrj - Project Arrakis)](https://github.com/yacketrj) as the original developer when sharing or redistributing the project, and when you use any part of its code or tooling in your own project.

## Notices and policy

Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

Security policy: see the org-wide [SECURITY.md](https://github.com/Project-Arrakis/.github/blob/main/SECURITY.md).
