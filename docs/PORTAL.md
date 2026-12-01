# The Player Portal (private, on this computer)

A read-only view of your own Dune: Awakening data, drawn in the look of the Tau Awakening apps. It is the display layer of this tool: it shows what `fetch_servers.py` has saved, for every character you have on every server.

It is for one person (phase 1). It is served on this computer only, has no sign-in, and has nothing that changes a game or a character. Players linking their own Steam id on a hosted site would be a separate project (see "Later").

```sh
python3 tools/fetch_servers.py     # fetch every server, build the Ledger and the portal data
python3 tools/serve_page.py        # Ledger at http://localhost:8080/ , portal at http://localhost:8080/portal/
```

`http://localhost:8080/portal/#sample` shows invented data that ships with the page.

## Where each section comes from

A server folder keeps `feed.json` (its storage source, as before). An `api` server can also get a second feed, `portal-feed.json`, by adding a `portal` block to its `server.json`:

```json
{"source": "api", "url": "https://console.example.com", "character": "Your Character",
 "portal": {"serverId": "your-portal-server-id"}, "person": "Alt One"}
```

| Section | Console key and portal session | Console key only | Portal session only |
|---|---|---|---|
| Summary, Skills, Specializations, Landsraad, Vehicles, Guild, Server, Activity, Market, Live Map | portal feed | needs a portal feed for this server | portal feed |
| Bases (water, power, generators) | portal feed | names, Sietches and boxes only | portal feed |
| Level, XP, Health, Hydration, Spice addiction, Intel, Solaris in wallet and backpack, House credit | console (needs `players:read`) | console (needs `players:read`) | not in the portal feed |
| Storage under each base | console (complete) | console (complete) | portal feed, flagged when the portal cut it at 750 rows |

Slices 1 and 2 exist so far (the Player Summary, the tab row, and the All characters tabs Currency and Guilds); the character tabs fill in over the slices below.

## Your character's numbers from the console

For an `api` server, `fetch_servers.py` also asks the console for your own character's numbers: level and XP, skill points earned, intel and its maximum, health, hydration, spice addiction, Solaris in the wallet and in the backpack, and House credit. It finds your character with `/api/players/search` by exact name (two players with the same name read nothing, and the fetch says so), reads five routes for that one character, and saves only those numbers as `console-player.json` in the server folder (git-ignored). The key needs `players:read`; without it those tiles are left out and the fetch prints one line saying so. Maximum health is estimated by the console from your Vitality, so the page shows it as "max N or more", as Tau does.

## Characters and servers

One server folder is one character on one server; a second character on the same server is a second folder. `tools/build_portal.py` writes one dataset file for each, `data/portal/d1.json`, `d2.json`, ..., and `data/portal/profile.json`, which is only the list of those files. A dataset never holds another character's data, and the page never reads across datasets except to add up what the profile lists. The same character on several servers is recognised by an optional `person` key in `server.json` (any short text), else by the character name ignoring case.

## What is kept private

- The portal is served only to this computer. It ignores `--allow-network`: with that switch the Ledger is open to your network, the portal still is not. There is no save or export control, and nothing is uploaded.
- A field reaches a dataset only if `ALLOW` in `tools/build_portal.py` names it. No id (player, account, base, vehicle, container), no permission list and no other player's data is copied, and a new field in a feed never gets in by itself. Each slice adds the fields its tab shows.
- `--hide-names` changes the Ledger only; the portal data is built unchanged (a Hide names switch for the portal comes in slice 7).
- The Ledger never receives any of it; `tests/test_build_portal.py` builds both from one feed full of marker values and fails if a marker reaches the Ledger.
- The page runs under a strict policy (`script-src 'self'`, `style-src 'self'`, no inline script or style) and builds its elements from text only, never from HTML strings. `portal/tests/hygiene.test.mjs` checks that.
- `data/` is git-ignored. Tracked files hold only invented sample data (`portal/sample/`), and `tools/check-public-safe.sh` runs in CI.

## Slices

1. Foundation (done): look, character switch, Player Summary, tab row, data writer, serving.
2. Currency and Guilds (this one, in the All characters view). Currency: Solaris and Intel per character, per server, per person and in all; the two are never added together, items are not valued (no market prices are used), and a missing wallet is shown as not reported, never as 0. The same character on several servers is the `person` key, else the same name. Guilds: one card per guild and server, with your role, your characters in it, the member count, a role breakdown and who was online at the snapshot. Other players' names, roles, levels and status sit in a folded list, closed by default; nothing else about them (ids, last seen, positions) is read from the feed. The character switch now shows even with one character, so All characters can always be reached.
3. Bases and Vehicles.
4. Skills and Specializations.
5. Landsraad.
6. Market.
7. Server, Activity, Live Map, and a Hide names switch for screenshots.
8. Hardening: accessibility pass, forced colours, performance.

## Later (not planned in detail, nothing built)

Letting other players link their Steam id and see only their own data needs a hosted service with Steam sign-in, a server-side key (the console key can read every player's bases), and a threat model and security review before any build. The one-character-per-dataset rule above is there so that step does not need a rewrite.

## Tests

```sh
python3 -I -m unittest discover -s tests          # includes build_portal, serving and the leak test
node --test portal/tests/*.test.mjs                # the page's own code; needs Node 20 or later, no packages
```
