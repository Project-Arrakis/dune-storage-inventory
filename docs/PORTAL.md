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
| Landsraad: the board (term, houses, reward tiers) | portal feed | console (needs read on landsraad) | portal feed |
| Landsraad: your contribution to each house | portal feed | not available | portal feed |
| Market: the exchange (listings, items, lowest price) and the buyback bot | portal feed | console (needs read on exchange) | portal feed |
| Market: your own listings and recent results | portal feed | not available | portal feed |
| Server: state, players, region, mode, maps that are up | portal feed (state, players, version) | console (`/api/server/status`, needs `server:read`) | portal feed |
| Server: message of the day, restart schedule, transfer rules | portal feed | not available | portal feed |
| Activity: online now, last seen | portal feed | console (needs `players:read`) | portal feed |
| Activity: care package history | portal feed | not available | portal feed |
| Live Map: positions of the character, bases and vehicles | portal feed | console (same reads as Bases and Vehicles) | portal feed |
| Journeys | portal feed | not read yet (see "What the console fills") | portal feed |
| Summary facts (faction, guild, online, map, position, last seen, playtime), Vehicles, Skills, Specializations, Guild | portal feed | console (needs `players:read`) | portal feed |
| Bases: buildings, generators, generator runtime | portal feed | console | portal feed |
| Bases: water | portal feed | not available | portal feed |
| Level, XP, Health, Hydration, Spice addiction, Intel, Solaris in wallet and backpack, House credit | console (needs `players:read`) | console (needs `players:read`) | not in the portal feed |
| Storage under each base | console (complete) | console (complete) | portal feed, flagged when the portal cut it at 750 rows |

Every slice below is built: the Player Summary, the tab row, the All characters tabs Currency and Guilds, and the character tabs Landsraad, Skills, Specializations, Bases, Vehicles, Live Map, Guild, Market, Server and Activity.

## Your character's numbers from the console

For an `api` server, `fetch_servers.py` also asks the console for your own character's numbers: level and XP, skill points earned, intel and its maximum, health, hydration, spice addiction, Solaris in the wallet and in the backpack, and House credit. It finds your character with `/api/players/search` by exact name (two players with the same name read nothing, and the fetch says so), reads five routes for that one character, and saves only those numbers as `console-player.json` in the server folder (git-ignored). The key needs `players:read`; without it those tiles are left out and the fetch prints one line saying so. Maximum health is estimated by the console from your Vitality, so the page shows it as "max N or more", as Tau does.

## What the console fills

A server with only a console (an `api` server without a `portal` block) is filled from the console's own routes, for your character only and with GET requests only. `fetch_servers.py` finds your character by exact name (`/api/players/search`; two players with the same name read nothing) and saves what it reads as `console-portal.json` in the server folder (git-ignored); `build_portal.py` cuts it with the same allow-list as any feed. A server that has a portal feed uses that feed and does not read these routes. A route the key may not read leaves out only its own part, and the fetch prints which. If none can be read, an older `console-portal.json` is removed, so old bases and positions are never shown as current.

| Tab or tile | Console route | What is kept |
|---|---|---|
| Summary: faction, guild, online, map, last seen, playtime | player profile and `/api/players/search` | the words and numbers only |
| Summary: position | `/api/players/<id>/position` | map, x, y (never the height) |
| Vehicles | `/vehicles?access=owner` | type, name, condition (and whether the console estimated it), fuel, map; only rows the console marks Owner |
| Bases | `/bases?access=owner` | name, type, map, buildings, placeables, generators, fuel cells, generator runtime; only your Owner bases that are in a Sietch |
| Specializations | `/specs` | your five tracks (level, XP, keystones) and unspent points |
| Skills | `/specs` | one row per skill module: rank and maximum rank |
| Guild | `/api/guilds` and `/api/guilds/<id>/members` | the guild name, its member count and the member names (when exactly one guild has your guild's name) |

What the console cannot say, and the page therefore shows as not reported, never as zero or a guess:

- Skill names: the console names a skill by its id (`Skills.Ability.AssaultSeeker`), so the page shows the last part split into words and the type from the id. They can differ from the in-game name.
- Guild roles, member levels and who is online: the member list has names and a numeric role only.
- Home Sietch, and the Sietch name of each base. Water in your bases is read from `GET /api/bases/<id>/water` (stored, capacity and percent per tank type; a base with no answer, no tanks or unreadable numbers shows "not reported", never zero).
- Journeys: the console counts four lists (story, contract, codex, tutorial) differently from the portal's done and left, so the tile is not filled from it.
- Landsraad contributions: the console's Landsraad route (`/api/admin/landsraad`, GET) gives the world board (term, decree, the houses with goal and faction progress, reward tiers) but no route says what your character contributed. The tab shows the board and says so, and does not show your contribution, tiers reached or rewards waiting, because they would be guesses. - Market: the console's exchange routes (`/api/exchange/stats`, `/api/exchange/items`, `/api/exchange/market`, all GET) give the exchange as a whole: listing counts, the first 250 items with listing count, units and lowest price, and the buyback bot's settings. They list by item and party (players or the market bot), never by seller, so no route says which listings are yours. The tab shows the exchange and says so, and shows no "Your listings" rather than an empty list. No template, order, seller or exchange id is kept. - Server: the console's server status route (`/api/server/status`, GET, already read for the server's name) is cut down to what a player sees: the overall word, region, mode, players online and capacity, and each map with its status and uptime. The address, battlegroup, listeners, containers and the rest of that route are never named, so they cannot reach a file. The console has no message of the day, restart schedule or transfer rules for players, so the tab says so.
- Activity: online and last seen are in both sources. A console has no care package history for a character, so the tab says so rather than showing none.
- Live Map: bases and vehicles now carry their `x` and `y` (never height or an id) from the same console reads as the Bases and Vehicles tabs. There is no map picture in the repository, so the tab plots the known positions on a plain grid, one plot per map, with the same points in a table; it is not turned to match the in-game map. A thing without a position is counted in a note and is never put at 0, 0. Journeys are not read yet.

## Characters and servers

One server folder is one character on one server; a second character on the same server is a second folder. `tools/build_portal.py` writes one dataset file for each, `data/portal/d1.json`, `d2.json`, ..., and `data/portal/profile.json`, which is only the list of those files. A dataset never holds another character's data, and the page never reads across datasets except to add up what the profile lists. The same character on several servers is recognised by an optional `person` key in `server.json` (any short text), else by the character name ignoring case.

## What is kept private

- The portal is served only to this computer. It ignores `--allow-network`: with that switch the Ledger is open to your network, the portal still is not. There is no save or export control, and nothing is uploaded.
- A field reaches a dataset only if `ALLOW` in `tools/build_portal.py` names it. No id (player, account, base, vehicle, container), no permission list and no other player's data is copied, and a new field in a feed never gets in by itself. Each slice adds the fields its tab shows.
- A position is kept as `x` and `y` only. The height (`z`) is neither read from the console nor allowed into a dataset, because no tab shows it.
- The page makes GET requests to the portal's own address only (one `fetch` call, in `portal/js/load.js`, which `hygiene.test.mjs` checks), keeps nothing in the browser (no storage, no cookie) and loads no font, script, picture or style from anywhere else.
- Hide names (the page header) is for screenshots: it replaces the names it knows from the datasets, in text, labels, titles and plot markers, and the server's message of the day as a whole. It does not remove anything from the data files or from the page's memory (browser developer tools still show them), it does not hide coordinates, and a name it has never seen (typed by someone into the message of the day, for example) is only covered because that message is hidden whole. Check a screenshot before you share it.
- `--hide-names` changes the Ledger only; the portal data is built unchanged (the portal has its own Hide names switch, below).
- The Ledger never receives any of it; `tests/test_build_portal.py` builds both from one feed full of marker values and fails if a marker reaches the Ledger.
- The page runs under a strict policy (`script-src 'self'`, `style-src 'self'`, no inline script or style) and builds its elements from text only, never from HTML strings. `portal/tests/hygiene.test.mjs` checks that.
- `data/` is git-ignored. Tracked files hold only invented sample data (`portal/sample/`), and `tools/check-public-safe.sh` runs in CI.

## Slices

1. Foundation (done): look, character switch, Player Summary, tab row, data writer, serving.
2. Currency and Guilds (this one, in the All characters view). Currency: Solaris and Intel per character, per server, per person and in all; the two are never added together, items are not valued (no market prices are used), and a missing wallet is shown as not reported, never as 0. The same character on several servers is the `person` key, else the same name. Guilds: one card per guild and server, with your role, your characters in it, the member count, a role breakdown and who was online at the snapshot. Other players' names, roles, levels and status sit in a folded list, closed by default; nothing else about them (ids, last seen, positions) is read from the feed. The character switch now shows even with one character, so All characters can always be reached.
3. Bases and Vehicles (done, for a portal feed and for a console).
4. Skills and Specializations (done as plain tables, for both sources; the Specializations look may change when its redesign is shown).
5. Landsraad (done): term and decree, a glance (top tier, in progress, not started, houses taken, tiers reached) when the source has your contributions, and the task board with each house's goal, faction progress, status and next reward. It is a read-only board in Tau's current layout; Tau's own Landsraad redesign is separate and may replace it. The page never keeps a task id: your contribution is joined to its house when the data is built.
6. Market (done): the exchange at a glance, the buyback bot, your own listings and recent results (a portal feed only), and the items on the exchange in a closed disclosure. A console gives at most 250 items and says how many there are.
7. Server, Activity, Live Map, and a Hide names switch for screenshots (done). Hide names, in the page header, replaces character, guild, guild member, base, Sietch, vehicle, server and person names with aliases ("Character #1", "Base #2") in the text, labels and plot titles, and hides the server's message of the day as a whole (it may name anyone), for screenshots. Coordinates are not names and stay visible. Nothing is stored: a reload shows names again, and switching it off draws the page again from the datasets.
8. Hardening (done). Forced-colour (Windows high contrast) rules for the plot, buttons, tiles and panels; plot frame and grid lines now reach 3:1 and the smallest text is 12 px, with a test that holds the colour tokens to those ratios; every Live Map marker can be reached with the Tab key and says which one is selected; the phone tab row fades at the side that has more tabs; tiles in a row are one height; activity dates carry the year; a skill group longer than 12 is closed until opened. The page tests no longer fail one run in three: the local server's connection queue was too short for the thirty files the page loads at once, so a visit sometimes got a refused connection (it could blank the page for you too); it now holds 128. Hide names matched every name against every word and took many seconds on a large character; it now takes a fraction of a second. A test opens an invented character with 400 bases, 1,600 vehicles and 800 skills and holds every tab, and Hide names, to a time budget. The height was dropped from the allow-list.

9. Light theme (done, issue 63 slice 1). The page has a dark theme ("Arrakis night") and a light one ("Dayside"). It follows the system's choice; the "Light theme" button in the header switches it, and from then on the page stays where you put it until it is closed. Nothing is stored (no cookie, no storage), so a reload follows the system again. The colours live only in `css/tokens.css`: every shade the stylesheets use, washes and bar gradients included, is a token with a value in both themes, and `portal/tests/contrast.test.mjs` holds both themes to the same ratios (text 4.5:1, control edges and plot lines 3:1, focus ring 3:1). `js/theme.js` is a plain script in the head so the theme is set before the first paint. The hosted pages around the portal (`portal/hosted/imperium.css`) follow the system theme with the same colours and have no switch, because they have no script (so a theme chosen with the portal's button does not carry to those pages: nothing may be stored to carry it). In the hosted portal the header also has an "Imperium home" button (the signed-in home, where Sign out is).
10. Specializations as paths (done, issue 63 slice 2). The tab shows a summary (tracks at the top level, keystones bought, unspent skill points), one button per path with its own plain glyph, level, a level bar, XP and keystones, and a dossier for the chosen path (big level numeral, level bar with a 0 / 25 / 50 / 75 / 100 scale, XP, keystones bought with a bar). Only fields the feed already carries are used (`name`, `level`, `xp`, `keystones`, `keystoneTotal`); a total is shown only when every path reports it, and a missing number says "Not reported", never zero. The game's top level, 100, is a reference constant in the page (`TOP_LEVEL`), not a field, and the dossier says so. The feed has no XP cap and no keystone names, so there is no XP bar and no keystone list. The game's own lane pictures are not shipped (see `docs/art-notice.md`). Bars are `<progress>` elements, so `dom.js` now also allows `value` and `max` (numbers only, no style); the page security policy is unchanged. No new field, no write path, nothing is stored.
11. Bases and Vehicles as cards (done, issue 63 slice 3 of the hosted redesign, with slice order as in the issue comment). Each base is a card (name, type and map, generator runtime, buildings, generators, a water bar with the figures in words); each vehicle is a card (name, type, map, a condition bar and a fuel bar). Flag chips (Low power, Low water, Poor condition, Low fuel) use the same rules as the alert lines on the summary: the rules now live once in `rules.js` and both read them, and an empty string counts as not reported there too (it used to read as zero). Only fields the feed already carries; map coordinates, power per generator type and per-base inventory are not in the hosted allow-list and are not shown. A bar is drawn only for a figure the feed reported, and its words carry the figure for a screen reader.
12. Skills as schools (done, issue 63). The tab keeps its tiles and the table of skills for each school, and adds one card per school (skill count, rank points as a sum only when every skill in the school reports both numbers, and a bar of skills with a rank) and buttons that choose which schools' lists are shown, with a "Showing N of M skills" line. A school is the skill's type (or its specialization when it has no type); a skill with no rank is neither learned nor unlearned, as before. Only fields the feed already carries. The mock's Research, Schematics and Journeys cards are not on this tab: the feed has no research or schematic count, and journeys are on the summary.
13. Live Map tools (done, issue 63). The plot and its table are unchanged in what they show; the tab now has a map selector (one map at a time, the map you are on first), buttons that turn You, Bases and Vehicles on or off for the plot and the table (a number in the table never changes), Zoom out, Fit and Zoom in, and a "Same scale on every map" button. Zoom in centres on the marker you selected, or on the middle of the points; a marker outside the view is not drawn, is counted in a line, and stays in the table. Fit shows every point of the map (with the same scale on, it fits the widest map), and choosing another map goes back to Fit. One line under the tools says what changed, for a screen reader. Nothing is stored; a reload starts again at the first map with every kind shown. Still no map picture (the game's art is not ours to ship) and no new field: only the positions the feed already carried.

14. Guild tab (done, issue 63). Each character gets a Guild tab after the Live Map, with the same guild card as the All characters view (members, online at snapshot, your character and its role, role breakdown, the member list folded closed because it names other players), for that character's guild only; a character in no guild, or a copy with no guild data, says so. No new field. The empty states of the panels now come from one shared helper (`missing` in `views.js`). Hide names covers the tab.

Not done: map pictures, and Tau's other looks, palettes and heading font (only the light theme was asked for).

## Later (not planned in detail, nothing built)

Letting other players link their Steam id and see only their own data needs a hosted service with Steam sign-in, a server-side key (the console key can read every player's bases), and a threat model and security review before any build. The threat model and design are in [`HOSTED-PORTAL-THREAT-MODEL.md`](HOSTED-PORTAL-THREAT-MODEL.md); nothing hosted is built. Its Phase B exists as a local tool: `python tools/build_hosted.py --players FILE` writes one hosted-style dataset per player the operator names (at most 10), with a stricter allow-list (the guild is cut to its name, the member count and your own role; only bases you own; no `person` key; no other member's name, role, level or status), random file names tied to who a folder points at, a check that fails closed on a forbidden key or a Steam-id-shaped text, and a two-player leak test. Free text of your own things (base names, care package kit names) is kept as it is. Vehicles fail closed like bases: a vehicle is kept only when its own row says you own it (`ownership` Owned, `access` owner or `relationship` owner, and no owner-like field that says otherwise). A real portal feed carries no ownership field on a vehicle, so its vehicles are dropped from a hosted dataset (and the tab says nothing is reported, never none owned); the problems list says how many rows were dropped, counts only. Vehicles read from a console keep working: the console is asked for `access=owner`, and each row it marks Owner now also carries `ownership` Owned. Care packages are disabled with an empty history in the one real feed seen, so whether a care package row ever carries an owner field is still unconfirmed; a row that does is kept only when it says you own it. It starts no server and calls neither Steam nor the console. The one-character-per-dataset rule above is there so that step does not need a rewrite. The link table the pilot reads (Steam id to dataset file) can be made from the console on your own machine: `python tools/make_links.py --players FILE` reads, for each named character, the one player profile (`GET /api/players/<id>`, which carries a platform id and the platform name Steam; match confirmed by the operator on one real character) and writes `data/hosted-links.json`. It is GET only, never prints a Steam id (`--show-tail` prints the last four digits), skips a player whose platform is not Steam, and writes several folders that resolve to the same Steam id as several ordinary rows (several characters or servers of one person), and only a dataset that two different Steam ids resolve to as `disputed`, rather than merging them. The pilot serves a player's datasets as `d1`, `d2`, ... by position in the session's own list. See [`HOSTED-PORTAL-DEPLOYMENT.md`](HOSTED-PORTAL-DEPLOYMENT.md).

## Tests

```sh
python3 -I -m unittest discover -s tests          # includes build_portal, serving and the leak test
node --test portal/tests/*.test.mjs                # the page's own code; needs Node 20 or later, no packages
```
