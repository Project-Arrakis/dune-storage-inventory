# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Removed

- Hosted collector and datasets: no position is kept any more. The character's coordinates, and x and y for bases and vehicles, are no longer read or stored; the collector's read list loses the console's position route (it makes one read fewer per build). Only the name of the map stays. `mapEnabled` in a dataset is always false now, because there is no map to show.

### Added

- Portal: the editor's page code and design module are vendored under `portal/vendor/` at one pinned commit, with a manifest of every file (size, SHA-256, source path), and `tools/vendor_tau.py` copies them (one command to re-pin) and checks them. The check fails when a vendored file differs from the manifest, when the pin and the manifest disagree, when a picture is not one the editor's art notice offers for hosted use, and, in pull requests, when a vendored file changed without the pin moving; it runs in CI as its own job and in the tests, and a planted one-byte edit is tested to fail. Only the pictures the notice offers are copied (of the maps, only `arrakeen.png` and `harko-village.png`; `hagga-basin.png` and `deep-desert.png` are held back), and the folder and its manifest are named in `THIRD_PARTY_NOTICES.md`. The pin is an editor commit that has the read-only mode (off unless `window.TAU_READ_ONLY === true`) and the hosted-use art notice; nothing serves these files yet (issue 130).
- Hosted collector: the cosmetics the character has unlocked or has waiting are read from the console's customizations route into the hosted dataset (rows, per-set totals, a `truncated` flag past 400 rows). Needs the fork console that reads the character's customization library (fork PR 1495): a console that cannot tell ownership leaves the section out, so a page never shows "none unlocked" for "unknown". Unlocked means unlocked in this character, not an account entitlement.
- Hosted collector: the character's journey (story, contracts, codex, tutorials) is read from the console's journey route into the hosted dataset: per group the catalog's size, how many are complete, and the nodes the character has progressed, in the console's own order and wording (the wording Tau shows, from the same journey-tags data). Capped at 2000 rows per group (the live story catalog is 1414) with a `truncated` flag; no node, parent or player id is kept.
- Hosted collector: the character's research is read from the console's research-items route into the hosted dataset: the items it has an entry for (key, name, category, group, type, state, new, unlocked), the catalog's size, how many are purchased and how many purchased items lack their unlock. Capped at 1500 rows with a `truncated` flag; no recipe or unlock id is kept.
- Hosted collector: the recipes the character has unlocked and the building sets it owns or has waiting are read from the console's crafting-recipes and building-unlocks routes into the hosted dataset. Only the character's own rows are kept, with the catalog's size (`total`) and a `truncated` flag past 1500 recipes or 600 sets; building sets are left out when the console cannot tell ownership. No recipe, item or player id is kept (the recipe key is `recipe`, the set key `item`).
- Hosted collector: what the character carries (item, name, category, stacks, quality, slot, kind, durability) and its standing with each faction (reputation, rank, rank limit) are read from the console's inventory and factions routes into the hosted dataset. Carried items are capped at 600 rows with a `truncated` flag; no item, inventory, augment, faction or player id is kept. The collector's read list gains the two routes (GET only).

### Fixed

- Portal: the tabs are built when they are opened, and the Research and Crafting rails follow Tau's category order (issue 63). On a dataset the size of the operator's (about 0.9 MB) the page is first drawn in 0.28 s instead of 0.37 s (1.96 s instead of 2.47 s with the CPU slowed six times); a link to a tab that is not built yet opens it first. The Research rail reads Water Discipline, Combat, Construction, Exploration, Vehicles, Augmentations, Uniques, Essentials; Crafting is the same without Augmentations and Uniques; a category Tau does not have follows, and rows with no category come last.
- Portal: a vehicle container no longer shows its blueprint name (`BP_ContainerVehicle`). Vehicle names and types go through one helper in `portal/js/rules.js`, which gives the game's name ("Carrier Ornithopter Cargo Container", "Carrier Ornithopter Water Container") or, for any other blueprint, its words; it is used on the Vehicles cards, the alert lines, the Live Map list, Hide names and the picture lookup, so the container pictures now show too. A test fails on any `BP_` text, title, alt or aria-label on any tab.

- Hosted portal: the sign-in and signed-in home pages follow the theme chosen in the portal (system light or dark until one is chosen) and have a Theme switch in the header, so they no longer stay on Dayside when the portal is dark. They load the portal's own theme files (six fixed files under `/assets/`, readable without a session); the pages write no colour of their own and the switch only calls `js/theme.js`. Contrast is held for every theme.
- Hosted collector: a character that was replaced keeps the player (controller) id its bases were built under, so its bases were not found under the new character id (issue 97). The collector now also counts the controller id the console itself names for the character (the `controllerId` of its specs answer, only when that answer names this very character), and a link row may carry `"player_ids": ["<digits>", ...]` (up to 3, written by the operator) for ids the console does not name. A base counts as the viewer's when its owner list names the character's id, its controller or one of these. An id is ignored when it is the character itself or a character the console lists today.
- Hosted collector: a player whose vehicle holds cargo can be built again (issue 95). The vehicle cargo added for issue 61 carries an item key (`templateId`) that the hosted rule forbids, so every hosted build or refresh of such a player stopped with an unusable-data answer. The hosted allow-list now leaves vehicle cargo out (no hosted tab shows it); the private portal still keeps it.

- Portal: the chosen theme (dark or light) is kept in the browser across reloads and restarts (issue 86). The page stores one word, `light` or `dark`, under one key, read and written only in `portal/js/theme.js`; nothing else is stored, no cookie is used, and nothing is sent anywhere. Until the button is pressed the page still follows the system. `hygiene.test.mjs` now allows storage in that one file for that one key, and `theme.test.mjs` checks the behaviour.

### Added
- Portal: item names are the game's own. A generated catalog (`tools/build_portal_item_names.py`, from the console's item table, in `tools/item_names.json` and `portal/js/itemnames.js`, stored as two lists read by position so no id sits beside its name, which keeps a secret scanner from reading an id such as `...key` followed by a name as a leaked key) gives the display name of an item template id; Storage rows and Landsraad rewards use it, and an id it does not hold is shown as its words, never an invented name. Blueprint keys (`BP_...`, `..._C`) find the same name. A test fails if the generated file is out of date.
- Portal: Cold, Sunstroke and Ice in backpack on the Player summary, worded as Tau words them (the operator's instruction). Cold is one decimal with the stage word in brackets and Tau's "Estimate" note, plus ", N frostbite stacks" only when N is more than 0; Sunstroke is "12.0 of 100, not active" (no flag text when the data has no flag); Ice in backpack is a whole number, right after Solaris in backpack. The notes are also printed as text under the tiles, so a phone, which has no hover, reads them. A stage-0 level shows no bracket and no note, as in Tau; when the console gives its own cold maximum and says it is not a guess, the note says the stage is the console's. Missing figures are named in the "Not reported in this copy" line, never shown as 0. The field names (`player.console`: `coldLevel`, `frostbiteStageName`, `frostbiteStacks`, `heatExhaustion`, `maxHeatExhaustion`, `sunstroke`, `iceBackpack`, from the collector's PR 108) are in one table, `portal/js/vitals.js`.
- Hosted portal: an update banner on the page (issue 104). While the profile says a newer snapshot is being made (`sync.state` is `updating`) the page says "Updating your data. You are looking at the snapshot from <time>. This takes a few minutes." and re-reads the profile every 20 seconds; late says so plainly; when a newer snapshot arrives it says Updated and offers one button to show it. Never a banner when current or when the profile says nothing; nothing stored in the browser. Tests use mock profiles for each state.

- Portal: Research and Journey tabs, like Tau's pages (issue 63): the research the character has an entry for with Tau's states, and the journey nodes they have progressed in Story, Contract, Codex and Tutorial, indented by depth with "reward pending", each with "N of M" over the catalog. Read-only; a missing count is Not reported. Needs the collector's `research` and `journey` sections (PRs 112 and 113).
- Portal: Crafting and Building sets tabs after Reputation, like Tau's progress pages (issue 63): the recipes the character has unlocked and the building sets they own or have pending, each with a group rail, filter, paging and "N of M" over the whole catalog. Read-only; a section the console could not answer says so instead of showing none. Needs the collector's `crafting` and `buildingSets` sections (PR 111).
- Portal: Inventory and Reputation tabs after the Landsraad, like Tau's Character pages (issue 63): what the character carries by the console's groups with a filter, paging, grade and durability, and the standing with each faction with the summary's faction marked and the rank labelled as an estimate. Read-only; a missing figure is never shown as 0. Needs the collector's `inventory` and `reputation` sections (PR 110).
- Portal: a Storage tab like Tau's Bases > Inventory and vehicle cargo hold (issue 63): a base's containers in Storage, Refining, Crafting and Other with what is in each, and the cargo hold of each vehicle with its room; read-only, Base and Sietch names hide with Hide names, and a missing section says Not reported. Bases and Vehicles cards link to it. Cargo rows already come through the build; the base boxes show in a dataset once the build carries `storage` (the sample does). Element matrix and gap list: `docs/PORTAL-TAU-PARITY.md`. It holds up at scale: a base with many containers opens folded under a summary line, with search over container and item names, sorting (most rows, most stored, name) and Show more paging for containers and long item lists, including vehicle cargo holds.
- Portal: the Storage tab counts rows, stacks and total quantity, and never calls a row an "item" (issue 63). A row is one item at one grade in one container and can hold many stacks, so the summary and the tiles say item rows, stacks and total quantity, and the container table says Rows, Stacks and Total quantity. Checked on the shape of a real viewer (169 containers, 981 rows, stack counts to 767,872, quantities to 3,458,829): folding, search, sorting and paging work, the tab draws in under half a second, and a phone does not scroll sideways.
- Hosted portal (issue 104, portal server side): the player's own `profile.json` now carries `sync`: `{"state": "current" | "updating" | "delayed", "snapshotAt": <time the snapshot was written>, "requestedAt": <time of the open, only when not current>}`, so the page can tell a player that their data is being synced. `updating` starts when opening the page asks the collector for a snapshot old enough to be rebuilt (5 minutes), ends when the snapshot file is newer than the ask, and becomes `delayed` after 15 minutes with no new snapshot (kept for an hour). It uses only what the portal did and the file's own time: no id, nothing of the collector, nothing of another player. The page banner is separate work.
- Hosted dataset: the viewer's storage, for the Storage tab (issue 99). `player.storage` holds the viewer's own bases (`name`, `map`, `sietch`) with their boxes and the items in them (`item`, `quality`, `quantity`, `stacks`, `lowestDurabilityPercent`, `augmentCount`), and `player.vehicles[].cargo` is back with its item rows saying `item` (the old key `templateId` is a forbidden hosted key, issue 95). A base is included only when the collector read it as the viewer's own; no base or box id and no position is kept; a section the build could not read is left out rather than shown empty.

- Portal: the Dune Docker Console's theme manager (issue 87). A "Themes" button in the header opens a picker with the Console's 66 themes in its groups (Console palettes, Dune factions, Houses, Outfits and dyes), a swatch on each card, a filter box, a mark on the theme in use, keyboard operation, and "Follow the system"; "Arrakis night" and "Dayside" stay the default pair and what the page follows. Colours only: the theme is one `data-theme` attribute on the page, so the content security policy is unchanged (no inline style or script). `tools/build_portal_themes.py` maps each Console theme onto the portal's own colour names and writes `portal/css/themes.css`, `portal/js/themetable.js` and `docs/PORTAL-THEMES.md`; `tests/test_portal_themes.py` keeps them in step with `tools/themes.json`, and `portal/tests/contrast.test.mjs` now holds every theme to the ratios the pair had (text 4.5:1, control edges and plot lines 3:1, focus ring 3:1). Themes whose own colours could not reach those ratios were adjusted (surfaces darkened, or a colour pulled) and are listed in `docs/PORTAL-THEMES.md`; none was dropped. What the page stores is still one thing under one key, now the theme's id from the closed list instead of `light` or `dark`; "Follow the system" removes it. The credit line (RedBlink, MIT) is in the picker. The header's Light theme button is hidden while a Console theme is in use. Every theme is held to the ratios on every surface a control can have (the lift and the hover shade included), and the accent and heading colours stay two different colours.
- Portal: the Landsraad, Skills and Specializations tabs are laid out like Tau's (issue 63): the Landsraad has the Houses banner with the 25-seat track and the Sysselraad verdict, Term and decrees, and a board with Show, Find house, Grid or List and House intelligence; Specializations has the command header, five lanes, a dossier and Associated houses that open the house on the Landsraad tab; Skills has the skill point figures and a school browser (schools and Spent show on real hosted data only after a collector change and two names in the build's allow-list; until then the rail is the skill types). Read-only; where the data cannot give what Tau shows the page says so. Element matrix and gap list: `docs/PORTAL-TAU-PARITY.md`.
- Portal: parity pass 2 for the Landsraad, Skills and Specializations tabs (issue 63), read-only and for the signed-in player only. Landsraad: the Imperial victory analysis rail with the lines of five still possible, a Filter menu (House, Specialization, Group by specialization in the List), the List with Tau's seven columns and sortable headers, Term and decrees folded after the board on a phone. Skills: three big point figures, the school rail, the chosen school's heading, the filter row (search, All, Learned, Not learned, Expand all, Collapse all) and a skill card with type chips and rank pips. Specializations: lane icons at Tau's size, houses in alphabetical order, no skill points line in the hero. The collector now reads `skill_points_spent` per module from the console `/specs` call and sends `pointsSpent` per skill and `spentSkillPoints` in total; both are in the build's allow-list (no key ends in `id`). Tau's top contributors are other players and stay out. Gaps that remain are named with their supplier in `docs/PORTAL-TAU-PARITY.md`.
- Hosted collector, least-privilege key (follow-up of issue 58): the collector's console client now refuses every route outside an explicit action list (`ROUTES`: players, bases, vehicles, Sietches, server, guilds, exchange, Landsraad, GET only), so the key needs Read on those scopes and nothing else; `hosted_collector.py --check-key` asks the console, with one harmless GET per route class, which of them the key can read and prints one plain line each (no player data, no key), exit 0/1/2. A GET cannot show that a key cannot write, so that half stays a look at the console's key dialog; the deployment page (8.4a) lists the scopes, the checklist now says to use a new Read-only key.
- Portal: the Market, Server and Activity tabs use the same cards, status chips and bars as the other tabs (issue 63): listings and results are cards instead of tables, state and status words are chips (the word is always shown), players against capacity is a bar when both figures are reported. A chip is coloured only for a plainly good or bad word, never for an unknown one. No new field.
- The api source reads the cargo hold of each of your own vehicles (`GET /api/vehicles/<id>/storage`, GET only) and the wear of stored items (issue 61): a vehicle gets a `cargo` list (item, grade, quantity, stacks, lowest durability percent, augment count; the vehicle's id is only used in the request) and each storage row gets `lowestDurabilityPercent` and `augmentCount` when the console reports them. A hold or a number the console does not give is left out, never zero. The portal allow-list names the new vehicle fields; nothing else from the hold is copied.

### Changed

- Item pictures re-derived from the Console's item-art manifest (version 2, Console PR 380; issue 63): `art/items/` is rebuilt from the entries whose source is shipped, extracted or generic-fallback (2,866 pictures: 2,584, 14 and 268), each checked against the manifest's file hash and pixel hash while building. The 112 generated swatch tiles (CC BY-NC-SA 4.0) and the 43 entries without a picture are left out, and the build refuses a file that ATTRIBUTION.md lists as a swatch tile. Pictures the Console replaced because they were not the game's texture are replaced here (467 files changed, 261 added, mostly generic fallbacks). `art/items/manifest.json` records per picture the source, the game texture named, the comparison with the game's picture (identical, within 1 per channel, differs with the largest difference, or none to compare with) and the hashes; nothing more is claimed than the Console's manifest says. The portal's water container vehicle picture (`portal/img/vehicle/`) is the same updated Console picture and is now identical to the game texture.
- Hosted portal UI redesign (issue 63): the Landsraad tab is a board. A term header (with the active decree's picture and the time left), one score card per faction (houses taken by any other faction, completed with no winner named and still open are counted apart so the totals add up), and one card per house with its picture (a house with none shows its board number), state, a bar of the server's progress on open houses and "You gave N" only for a known figure above zero. Buttons filter the board (All, Where I gave, Still open), and choosing a house shows its detail: progress, your contribution, thresholds met, the next reward and every tier as met, next, not met or not known (on a phone in a dialog, with focus returned to the card). A missing figure says "Not reported", never zero. House and decree pictures come from `portal/img/house` and `portal/img/decree` under the same rules as the other pictures; `tools/portal_pictures.py` takes `--strip` (the Console keys houses as `DA_HouseAlexin`) and several `--compare` folders and records which one it used. The five specialization and 25 house pictures measured identical to the extracted textures.
- Hosted portal UI redesign (issue 63): each vehicle card shows a picture of the vehicle beside its name (ten vehicle types; any other type, or a picture that cannot be loaded, shows the first letter of the name in a box). Same rules as the Specializations pictures: a closed table in `js/art.js`, exact names, the same session gate on the hosted portal, a manifest entry per file. The manifest now also records how far each picture is from the extracted texture after scaling the texture to the same size (`maxChannelDeltaScaled`); `tools/portal_pictures.py` reads pictures by their path under the Console's images folder and names files by the letters and digits of the key.
- Hosted portal UI redesign (issue 63): the Specializations tab shows a picture of each path instead of the placeholder shapes. `portal/js/art.js` picks it from a closed table (a feed value never becomes part of a file name; a missing or failing picture shows the first letter of the name), both servers serve `img/<set>/<name>.png` as `image/png` by exact name (the hosted portal only to a signed-in session), and `portal/img/manifest.json` records each file's source, hashes and the measured comparison with the extracted game texture (none was available for these five, so none is claimed). `tools/portal_pictures.py` builds and verifies the folder.
- Hosted portal UI redesign (issue 63): the Live Map tab gets a map selector, buttons that turn You, Bases and Vehicles on or off, Zoom out, Fit and Zoom in (zoom in centres on the selected marker) and a same-scale button so maps can be compared; a marker outside the view is counted and stays in the table. Still a plain grid with no map picture, and only the positions the feed already carried.
- Item pictures on the inventory page: every item row (the item list and the box contents) shows a small picture of the item (28 px), built into the page as data (the page still loads nothing and its security policy is unchanged), with a plain square for an item that has none; the build says which items had none. The 2,605 pictures are in `art/items/` (48 px WebP, about 3 MB) with `manifest.json` giving each one's item id, source, original file and SHA-256; `tools/item_pictures.py` makes and verifies them. The Console's generated CC BY-NC-SA swatch tiles are left out.
- Hosted portal UI redesign (issue 63): the Skills tab adds one card per school (skill count, rank points when every skill reports both numbers, a bar of skills with a rank) and buttons that choose which schools' lists are shown.
- Hosted portal UI redesign (issue 63): the Bases and Vehicles tabs show one card per base and per vehicle, with water, condition and fuel bars and flag chips (Low power, Low water, Poor condition, Low fuel) that follow the same rules as the summary's alert lines; the rules are now defined once in `rules.js`, as are the names the alert lines and cards give a base or vehicle, and an empty string no longer counts as zero there.
- Hosted portal UI redesign, slice 2 (issue 63): the Specializations tab shows a summary, one button per path (own plain glyph, level, bar, XP, keystones) and a dossier for the chosen path, built only from the fields the feed already carries; a missing number says "Not reported", never zero. `dom.js` allows `value` and `max` for the bars.
- Hosted portal UI redesign, slice 1 (issue 63): a light theme ("Dayside") for the portal and for the Imperium pages, following the system, with a "Light theme" button in the portal header (nothing is stored); every colour the stylesheets use is now a token with a dark and a light value, and the contrast test checks both; the hosted portal header gets an "Imperium home" button; the wordmark's second line is 12 px; the Imperium pages use the portal's gold and spice. See `docs/PORTAL.md`.
- The inventory reads the fields a newer Player Portal sends for storage (Red-Blink's console v1.4.71): a box's `baseId` and `baseName` place it in its base (the base name stands in when the feed's base list lacks the id), `omittedItemRows` and `omittedContainers` are named in the truncated warning and kept in the result's flags, and the "bases in no Sietch" warning appears only for boxes that are not linked to a base or are linked to one. The new optional fields are type-checked. Nothing changes for a feed in the older shape. An independent review found and this fixed: the "bases in no Sietch" check now also counts boxes that only the item rows name, a base id the feed's own list lacks no longer borrows another base's id or Sietch, a box linked by name to a shared name still warns, the warning says when boxes are linked to such a base, omitted counts without the truncated flag warn, and fields the tool never reads are no longer type-checked. Not yet seen on a live server: the one checked on 2026-12-01 still sent the older shape.

- Hosted portal Phase B fails closed on vehicles: a vehicle is kept only when its own row says the viewer owns it (the real portal feed carries no ownership field on a vehicle, so its vehicles are dropped and counted in the problems list); care package rows that carry an owner field follow the same rule (still unconfirmed, the real feed has none). Console vehicle rows now carry `ownership` Owned.
- The Player Portal hardening pass (slice 8): forced-colour rules, higher contrast for the Live Map plot and 12 px smallest text, Live Map markers
  reachable with the keyboard, a fade on a phone's tab row, equal-height tiles, activity dates with the year, long skill groups closed until
  opened. The portal's local server now queues 128 connections (it refused some of the page's thirty file requests at once, which could blank
  the page and made the page tests fail about one run in three). Hide names is fast on a large character. The height (`z`) of a position is no
  longer read or kept. See `docs/PORTAL.md`.

### Fixed

- Hosted collector: a character that owns no base the console can show now gets a dataset (issue 92). Before, the build stopped with "no base listed ... is owned by player ID ...", so a player whose bases belong to another player id (the operator's bases are under an id that is not in the player list) kept the dataset made by hand and never saw fresh skills, specializations, currency or Landsraad. The dataset holds no storage and a warning says no base was found; a base is still read only when its permission list names this exact player id, and the Ledger and the `server.json` tools still refuse a character with no base.

- Hosted collector: a refresh that gives up now says why in one fixed word (`event=refresh-skipped why=NotListed|ReadsRanOut|NameMoved|TooLarge|ConsoleAnswer|Unusable`, issue 89), so a dataset that stays old can be diagnosed from the log. No data is in the line.

- Hosted collector: the player list now holds every player. The live console answers at most 50 rows per search and ignores paging (65 players, 50 seen), so the collector asks an empty query, reads the console's own total, and adds one query per letter and digit (splitting any query that fills 50 rows by one more character, bounded) until the list reaches the total. The log says `listed=N total=M` and `listing-incomplete` when it ends short.

### Added

- Hosted portal, issue 58: the collector for the operator's own server, as code, tests and docs only (nothing deployed, no call to a live console). `tools/hosted_collector.py` is a separate process with no inbound port that reads a spool of sign-in requests and builds each valid player's dataset through the existing hosted allow-list, then writes the dataset file and the link row where the pilot reads them (atomic, same strict shapes, revoked list and tombstones kept: a player who deleted their data is never rebuilt). It finds a player by GET only (the console has no route from a Steam id to a character, so it lists players and reads profiles, keeping only keyed hashes in memory), pauses between reads, backs off on 429, caps work per pass, and remembers requests it cannot satisfy. The operator's existing console key is held age-encrypted (`tools/encrypt_console_key.py` for the operator's PC), decrypted into memory at start through pipes only, never written to disk, a log or an argument; the collector refuses to start without `age`, with a loose identity, or with any method other than GET in its configuration, and says once that the key's scopes are not checked. `tools/hosted_pilot.py --spool DIR`: a signed-in player with no row appends one bounded request line (`tools/hosted_spool.py`; once per Steam id per 30 minutes) and sees "Your data is being prepared. This can take a few minutes. Check back soon."; frozen, revoked and deleted players keep the plain page. The pilot's state file is now written group-readable (mode 0640) so the collector can honour tombstones. The 10-player cap does not apply to this path (the collector's `--max-players` defaults to 500). Deployment files: `deploy/hosted-collector/` (a hardened systemd unit and an example configuration) and a numbered operator checklist, rotation and a reversal in `docs/HOSTED-PORTAL-DEPLOYMENT.md` section 8; the threat model has a new section 8a and STRIDE rows D4, T6, E4. Not verified on a real console: that the player list returns every player.
- The hosted pilot serves several datasets per Steam id (several characters or servers of one person): the page reads `d1` to `dn` by position in the session's own list, never by a name; a dataset claimed by two Steam ids and a `disputed` row stay frozen for every claimant; a dataset's number is its place in the link table (an unreadable file answers 404 and moves no other); unlink and delete removes all of a player's datasets, even past the 20 served, and revokes every token; parsed datasets are cached under a bound (entries and bytes) and an unchanged file is not read again. `tools/make_links.py` writes several folders of one Steam id as several active rows, and warns (by folder names) when two folders point at the same dataset under the same Steam id.
- `tools/hosted_pilot.py --trusted-proxy ADDRESS` (repeatable): for a TLS front on another machine. The forwarded client-address header (`--forwarded-header`) is believed only when the TCP peer is one of those single IP addresses (this computer is then no longer implicitly trusted; an IPv4-mapped IPv6 form counts as its IPv4 address); a spoofed header from any other peer is ignored. `--host` may be one specific LAN address with `--allow-network`, never a wildcard; every other guard stays (https `--public-url`, matching `Host`). Without the option nothing changes (only this computer is believed); naming proxies without `--forwarded-header` is allowed and believes nothing. The client-address header's name is given only once the operator confirms what the front passes.
- Hosted portal docs: the operator's answers to the deployment choices (2026-12-02): the plan to run the pilot on the operator's existing bot VM under its own unprivileged user and systemd unit, behind the operator's existing tunnel as a new host name (the front is on another machine, so the pilot listens on the VM's LAN address behind a trusted proxy and the VM's firewall must allow only the tunnel host), with a restricted SSH push, 14-day logs and 30-day backups, and a separate watcher for `FLAG:` lines; the accepted shared-host risk; the public address still to be named. Nothing was checked or changed on the host.
- `tools/make_links.py`: builds the hosted pilot's link table (Steam id to dataset file) from the console, read-only, on the operator's machine: one GET on the player profile per named character, only platform Steam, two folders with the same Steam id written as disputed, no Steam id ever printed or logged (`--show-tail` shows the last four digits), written only under `data/` and never over an existing table without `--replace`. Documented in `docs/HOSTED-PORTAL-DEPLOYMENT.md` and `docs/PORTAL.md`.
- Hosted portal docs: the Q1 fact is answered by a read-only test on a real console, for one character (the match was confirmed by the operator on that character): the plain GET route `/api/players/<actor id>` returns a platform id and platform name, so linking from the console is viable without a new route, and the earlier summary of the API reference was incomplete. The hosted side still never holds a players key. New tests fail if `platform_id` or `platform_name` ever reaches a dataset.
- Hosted portal Phase C as code and tests only, local only: `tools/hosted_pilot.py`, a single-operator pilot server with server-verified Steam OpenID sign-in, sessions, CSRF protection, the logging rule, strict headers, a rate limit, a hand-made link table (a dataset claimed twice or marked disputed is frozen) and unlink-and-delete. It holds no console key, makes no console call and makes no outbound request except Steam's own sign-in check. Includes a two-player isolation test through the HTTP layer and `docs/HOSTED-PORTAL-DEPLOYMENT.md` (the steps, and apart, the choices only the operator can make). Nothing is deployed.
- Hosted portal docs: the Q1 fact check from the console API reference (partly answered, unverified): the one documented route that returns platform ids is a POST that returns every player, so it is never given to a hosted site; links come from an operator-side table or a new read-only route the console would have to add.
- `docs/HOSTED-PORTAL-DECISIONS.md`: what the repository shows about the console's `account_id` and `fls_id` fields (the Q1 fact check), what it does not prove, and the one check left on a real console.
- `docs/HOSTED-PORTAL-DECISIONS.md`: the operator's decisions on all ten open questions of the hosted portal threat model (manual linking, key stays put, own servers only, guild count and own role only, operator-run host, 10 players every 30 minutes, freeze disputed links, plain notice, own positions only).
- `tools/build_hosted.py`: Phase B of the hosted portal design. Builds one hosted-style dataset per player the operator names, with a stricter allow-list (guild: name, member count and the viewer's own role only), no `person`, random file names, and a fail-closed check, plus a two-player leak test. Local only: nothing is hosted, no Steam, no console.
- `docs/HOSTED-PORTAL-THREAT-MODEL.md`: a threat model and design for a hosted, Steam-linked, multi-player Player Portal (design only, nothing built):
  actors, assets, data flow, Steam sign-in and character-linking weaknesses, key handling, authorization, STRIDE, open questions and a phase plan.

- The Player Portal's **Server**, **Activity** and **Live Map** tabs and a **Hide names** switch (slice 7). Server shows the state, players, maps that
  are up, message of the day, restart schedule and transfer rules; Activity shows online state, last seen and care packages; Live Map plots the
  known positions of the character, bases and vehicles on a plain grid (no map picture). A console gives less (no message of the day, restart
  schedule, transfer rules or care packages) and the tabs say so. Hide names swaps names for aliases for screenshots and stores nothing.
  The console's address, battlegroup, listeners and containers are never read into any file. See `docs/PORTAL.md`.
- The Player Portal's **Market** tab (slice 6): the exchange at a glance, the buyback bot's settings, and the items on the exchange with listing
  count, units and lowest price. A portal feed also gives your own listings and recent results; a console cannot say which listings are yours
  (its exchange routes list by item, not by seller), so that tab says so and shows no listings rather than an empty list. See `docs/PORTAL.md`.
- The Player Portal's **Landsraad** tab (slice 5): the term and decrees, a glance at your houses, and the task board with goal, faction
  progress, status and next reward. A portal feed gives your contribution to each house; a console gives the board only (its Landsraad
  route has nothing about you), so that tab says so and shows no contribution rather than 0. See `docs/PORTAL.md`.
- The Player Portal now fills a console-only server's character from the console (GET only, your character only, same allow-list): the
  Summary facts (faction, guild, online, map, position, last seen, playtime), and the tabs **Bases**, **Vehicles**, **Skills** and
  **Specializations**, which are drawn for portal-feed servers too. The console's guild gives a member count and names, so a guild
  without roles, levels or status shows those as "Not reported" instead of "Member" and "Offline". Water, skill names as in the game,
  journeys and Landsraad contributions are not available from the console and say so. A fetch that cannot read these parts removes the
  older copy so old data is never shown as current. See `docs/PORTAL.md`, "What the console fills".
- The Player Summary now follows Tau's layout (five columns, every tile visible) and, for an `api` server whose key may read players
  (`players:read`), shows **Level, XP, Skill points earned, Intel, Health, Hydration, Spice addiction, Solaris in wallet, Solaris in
  backpack and House credit**. `fetch_servers.py` reads them from the console for your own character only (the player list is searched by
  exact name; nothing else from it is kept), saves them as `console-player.json`, and `build_portal.py` keeps only the named numbers. A key
  without that scope, or a name two players share, leaves those tiles out with a line saying why; the fetch still succeeds.
- The Player Portal, slice 2: the All characters view gets **Currency** (Solaris and Intel per character, per server, per person and combined; the two
  currencies are never added together, and items are not valued) and **Guilds** (one card per guild, told apart by server and name, with your
  characters and roles, member count and role breakdown; other players' names stay in a closed section). `tools/build_portal.py` now also keeps
  the guild's role, member count and member list (name, role, level, status, nothing else) and `person` reaches the page.
- The Player Portal, slice 1 (see `docs/PORTAL.md`): a private, read-only page at `http://localhost:8080/portal/`, in the Tau Awakening look,
  with a character switch (all characters, or one), a Player Summary with attention alerts, and a tab row; the tabs fill in over later slices.
  `tools/build_portal.py` writes one dataset per character per server under `data/portal/` from an allow-list of fields, with no ids, and a
  profile that only lists them. `server.json` takes an optional `portal` block (a second, whole-player feed saved as `portal-feed.json`) and a
  `person` key. The portal is served to this computer only, also with `--allow-network`, under a strict page policy. A test fails if anything
  personal reaches the Ledger.
- Servers are shown under their own name: from the feed's `server.name` (the Player Portal feed has
  it), or for an `api` server from the console's server status when the key also has Read on
  Server. `label` still wins, `--hide-names` leaves the name out, and equal names get " #2".
- `tools/serve_page.py`: shows the page at `http://localhost:8080/`. It serves only that file, only
  to this computer unless `--allow-network` is given, refuses other host names and other methods
  than GET and HEAD, and sends the page's security policy as a header.
- `tools/build_page.py`: builds "The Smuggler's Ledger", one self-contained web page for all servers,
  with a rollup, a view per server, search, grades per item and 66 color themes.
- `tools/fetch_servers.py`: one folder per server in `data/servers/`, each with its own `server.json`;
  a failing server keeps its previous feed.
- Console API source (`tools/console_api.py`): reads your own bases and boxes with a read-only key,
  saved encrypted or taken from the environment.
- Optional `playerId` for a console API server: the console's own player id (not a Steam id), to
  tell apart players who share a character name. Only bases whose owner has that id are read. It
  needs no further key scope, and no player id is written to the feed, the page or the table files.
- Mapping key `baseNames`; boxes carry their base's Sietch; a warning when the feed lists owned
  bases that are in no Sietch.
- Warnings, and a note on the page, for console bases left out because they are in no Sietch; a
  warning when Sietch names do not pair up with partition numbers.
- The combined view shows when each server was last counted.
- A replaced feed is kept as `feed.previous.json` (not when it holds the same rows as the new one,
  or both were cut short); `fetch_status.json` records whether each server's last fetch worked.
- Two consoles on one host: name the second folder `host_port`.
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
- Tests that run the page's script in headless Chromium; CI requires them.
- Dependabot updates for the Python dependency.

### Changed

- `storage_holdings.json` has new keys: `flags`; `sietch` and `baseId` on containers and locations;
  `gradeLevel` on graded locations.
- `storage_inventory.csv` starts with a byte-order mark, so Excel reads it as UTF-8.
- `tools/fetch_feed.py` opens your player page (`/player.html?id=<server>`) instead of the front
  page, and may therefore make more than one request for the feed per run. Failures end with a
  one-line message: exit code 1 for missing Playwright or an unwritable file, 2 for an expired
  session (also when the portal redirects a signed-out visit), 3 for an unexpected or unusable
  answer. Another site is never asked for the feed.
- A server is also marked "Out of date" when its count is more than 3 days old or has no readable
  date, and a plain page rebuild keeps the mark after a failed fetch (except for `file` servers).
- A missing or bad item catalog stops with a plain message, in `tools/fetch_servers.py` before
  anything is fetched (not needed with `--no-build`).
- `server.json` is checked more strictly; a server with an unusable one is left off the page. It, or
  an `--only` name that matches no folder, now ends `tools/fetch_servers.py` with exit code 1. A
  folder without `server.json` stays a warning. `--only` ignores case on Windows.
- Bases with the same name stay apart on the page ("Home", "Home #2"), and `--hide-names` keeps
  "Base not known".
- A box that `container_bases.json` moves to another base takes that base's Sietch.
- A Sietch the console calls "(unset)" is shown as "Partition N".
- The character name in `server.json` is trimmed, and pins in standard base64 are accepted.
- One connection per console server is kept open and reused; the pin is checked on every new one.
- Feeds saved by hand are checked too: wrong types, negative or fractional quantities show "The last
  count could not be read."
- `.gitignore` covers keys, the built page and, in any folder, `server.json`, `fetch_status.json`,
  previous feeds, `.tmp` files and every `.html` file but the page template.
- Third-party notices carry the console's NOTICE text and say where the color values come from.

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
- A console that says it cannot read a base's inventory or the base list now fails that server,
  instead of saving fewer items as a good count.
- A new feed with no item rows no longer replaces one that has some.
- A feed with wrong types is not saved; saving retries a locked file for a few seconds and leaves no
  temporary copy of the feed behind.
- One server's error no longer stops the others, and the failure message says whether a previous
  feed was kept.
- A table file that cannot be written (open in another program) is a warning; the page is still
  built.
- An IPv6 console address without a port connects to the right host.
- The Total column stays visible with many servers.
- The warning flag under a column heading has enough contrast in every theme.

### Security

- A console API key is only used when the server's folder name matches the host in `url`, and one
  `keyEnv` variable is refused for two hosts.
- Plain `http` without `allowHttp` is accepted only for this machine; home-network and Tailscale
  addresses now need `allowHttp`.
- A server where two or more players share your character name fails until `playerId` says which one
  you are, so another player's bases are not counted as yours.
- Unnamed bases are numbered 1, 2, ... instead of carrying the console's database id.
  A mapping file that names "Unnamed base <id>" needs the new name.
- CSV cells that a spreadsheet could run as a formula start with an apostrophe.
- Console answers over 20 MB are refused, and answers nested too deeply fail only that server.
- CI pins the shared workflows to a commit and Playwright to a version.
- The public-safety check also catches console API keys, 100.64/10 and IPv6 unique-local addresses,
  `*.ts.net` names and UUIDs (Player Portal server ids).
