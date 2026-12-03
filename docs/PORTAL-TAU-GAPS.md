# Every Tau page against the hosted portal

Gap matrix for issue 63, written 2026-12-03. The per-tab element matrices (Landsraad, Skills, Specializations, Storage) are in [`PORTAL-TAU-PARITY.md`](PORTAL-TAU-PARITY.md); this page covers all of Tau.

This is the whole of Tau, page by page, read from Tau's own navigation (`internal/web/static/app.js` on main, 2026-12-03): the top tabs Player, Saved map, Landsraad, Config, Database, Help, and under Player the pages Character (Overview, Inventory, Reputation, Care package), Crafting, Research, Building sets, Customizations, Skills, Specialization, Journey, Bases, Vehicles, Admin. The Player summary card sits above them all. The portal's tabs are Landsraad, Skills, Specializations, Bases, Vehicles, Storage, Live Map, Guild, Market, Server, Activity (and Currency and Guilds in the All characters view), under one Player Summary.

How to read it: **Done** is the same thing, **Adapted** the same job in a different form, **Gap** is something Tau shows that the portal does not. A write control is not a gap (the portal is read-only on purpose) and is not listed. Scope is the signed-in player: a column says where a page would expose anyone else.

**Who supplies it.** "Collector" is the hosted collector (`tools/console_api.py`, `tools/build_portal.py` ALLOW list, `tools/build_hosted.py`): it can only carry what the Dune Docker Console's API answers, and the Console answers read-only routes for most of these pages (checked in the Console source, `console/api/src/server.js`): `/api/players/<id>/` `progression`, `vitals`, `intel`, `currency`, `solaris-coin`, `factions`, `specs`, `position`, `inventory`, `crafting-recipes`, `research-items`, `building-unlocks`, `customizations`, `journey`, `vehicles`, `bases`, plus `/api/bases/...` and `/api/map/...`. "Page" is portal code only. "Not possible" means a read-only hosted copy cannot or should not carry it. Size: S is a day or less, M a few days, L a week or more, counted for the portal page plus the collector and ALLOW change. A "route exists" note is a fact from the source; "answer unchecked" means the route is there but nobody has read what it returns for this page, so the supplier's size is a guess.

### Player summary (above every page)

| Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- |
| Character, Status, Map, Faction, Level, XP, Skill points (unspent and earned), Intel, Health, Hydration | Same tiles, same figures; health says "max N or more" where the maximum is only worked out | Done | none | none |
| Currency tiles: Solari in backpack, Solari in wallet, House credit in wallet | Same three | Done | none | none |
| **Ice in backpack** (Processed Ice is an item in the backpack, not a currency; the operator's wording, matching "Solari in backpack"; field `iceBackpack`, placed right after "Solari in backpack") | Not shown | Gap | Collector: PR 108 puts `iceBackpack` under `player.console` (counted from the backpack like Solari in backpack); then page tile | S |
| **Cold** (raw number, frostbite stacks; Tau adds a stage word flagged as a guess: Cold from 33, Deep Cold from 70, Frostbite from 100) | Not shown | Gap | Collector: PR 108 puts `coldLevel`, `maxColdLevel`, `maxColdLevelEstimated`, `frostbiteStage`, `frostbiteStageName`, `frostbiteStacks`, `frostbiteThresholds` under `player.console`; then page tile copying Tau's wording; the stage word stays labelled an estimate, no maximum is invented | S |
| **Sunstroke** (heat bar out of 100 and a flag; a flag the save does not hold is not "not active") | Not shown | Gap | Collector: PR 108 puts `heatExhaustion`, `maxHeatExhaustion`, `sunstroke` under `player.console`; then page tile | S |
| Spice addiction | Shown | Done | none | none |
| Account and database ids (platform, Funcom, FLS, player, account, controller, state), hidden until Show | Never shown | Not possible by design | A hosted copy keeps no id (the build refuses keys ending in `id`) | none |
| Journey line in Character > Overview | "Journeys: N done, M left" tile | Adapted | none | none |

### Character

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Overview | Name, solari, position, journey, then Money, Quick rewards, Fill, Level reset (all writes) | The Player Summary tiles; position as coordinates | Done (reads); writes omitted | none | none |
| Inventory | What the character carries in four groups (Backpack, Character, Loadout, Unique schematics), a filter, slots used of capacity, item, stack, grade, liquid fill, durability (of max), augments; Repair, Give item, Add augments (writes) | Not shown. (Storage shows boxes in bases and vehicle holds, never what is carried.) | **Gap** | Collector (`inventory` route exists; answer unchecked: needs item, stack, grade, durability, augments per line without ids) then page. Item names need the item-name catalog (separate PR). Player only: the character's own items | M |
| Reputation | Faction reputation table (faction, value) | Faction name only | **Gap** | Collector (`factions` route exists) then page | S |
| Care package | The editor's kits (name, items, XP, skill points); New, Import, Apply (writes) | Activity tab lists a package delivered to the player: kit name, time, status | Adapted | Kits live in Tau's own settings file, not in a save or the Console: the kit list is **not possible** from the hosted data; history is already there | none |

### Progress pages

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Crafting | Known recipes: name, recipe id, category, source, known or not; a category rail with counts; filter; "N of M known"; limited-use tag | Not shown | **Gap** | Collector (`crafting-recipes` route exists; answer unchecked) then page. Names from the game's recipe tables (catalog PR) | M |
| Research | Cards per category (All, Combat, Construction, and so on, plus the game's Water Discipline tab) with purchased and missing-unlock counts, and a table: research, key, type, product group, state (Unlocked, Purchased with the unlock missing, Locked) | Not shown | **Gap** | Collector (`research-items` route exists; answer unchecked) then page: category rail, cards and table | L |
| Building sets | Every set with Learned or In inventory or Not owned, group, experimental tag, "N of M learned", new buildable pieces | Not shown | **Gap** | Collector (`building-unlocks` route exists) then page | M |
| Customizations | The cosmetics catalog (379 rows) by set with "N of M unlocked", filter all, unlocked, not owned; entitlement or DLC requirement | Not shown | **Gap** | Collector: the Console route has no owned state (only Pending and Available), so it cannot say what the player owns. Out of the build order until the operator decides on a new route in the fork; nothing is built meanwhile | M |
| Skills | School rail, points, filters, rank pips | Same, parity pass 2 (this document, Skills) | Done / Adapted | none | none |
| Specialization | Paths, levels, keystones | Same (this document, Specializations) | Done / Adapted | none | none |
| Journey | The journey browser: Story, Contract, Codex, Tutorial lists with readable names, depth, status (Complete, Revealed, Started), tags, "reward pending", filter; plus Player tags | Summary tile "N done, M left" only | **Gap** | Collector (`journey` route exists; whether it gives per-node status the way Tau's browser does is **unchecked**) then page. The node name table comes from the game's data (catalog PR) | L |

### Bases and vehicles

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Bases list | Base name, type, map, owner, coordinates, building pieces; one base opens Power (generators, fuel), Water (stored, capacity, containers), Inventory, Structure health (average, lowest, per piece), Building piece types and counts, Placeables, sand build-up, "Not part of any base"; Land Claim Editor, backups, resize (writes) | Base cards: name, type, map, generator runtime, buildings, generators, a water bar; the Storage tab for the boxes | Adapted; **Gap** on structure health, piece types, placeables, sand | Collector (`/api/bases/...` routes exist for water, containers and permissions; structure health and placeables are **unchecked**) then page | M to L |
| Vehicles list | Name, type, durability of the weakest part, fuel with its maximum and percent, location with the place name; stored vehicles in a Waiting-for-recovery card | Cards: name, type, map, condition bar, fuel bar (a percent only), x and y | Adapted; **Gap**: fuel maximum, place name, stored vehicles | Collector (`vehicles` route exists; place name is Tau's own table, page side) then page | S to M |
| Vehicle details | Components table (durability percent and absolute), cargo hold with slots and volume, bold from 80 percent and "(full)" | Cargo hold in the Storage tab with slots (and nearly full); no volume; no components | **Gap**: components, cargo volume | Collector (components: answer unchecked; volume: the hold item volumes come from the game item tables, as Tau does) then page | M |
| Create vehicle, Bring to me, Repair, Refuel | Write controls | none | Omitted (write) | none | none |

### Other tabs

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Landsraad | The board, terms, decrees, rewards | Same (parity pass 2) | Done / Adapted | none | none |
| Saved map | The save's own map (Hagga Basin, Deep Desert): character, your vehicles, your base, its containers and the game's map markers (spice, flour sand, ore, salvage, plants, enemy camps, places, trainers, hazards), over the game's map picture | Live Map: character, bases, vehicles on a plot with a table, zoom, same scale; no map picture | **Gap**: the picture, and every marker group but yours | Map pictures are parked (private companion pictures stay out of the repo); marker groups come from the Console (`/api/map/markers`, `/api/map/poi` exist) but are not about the player: they are map data, not player data, so a decision is needed first | L |
| Admin: Faction assignment, Movement, Vendor purchase limits | Current faction, a teleport, per-vendor bought counts and restock times | Faction shown on the summary | Mostly writes; vendor counts **Gap** (low value) | Collector (vendor route unchecked) | S, low priority |
| Config | The editor's settings (save path, queue, themes) | none | Not possible: it is the editor's own settings, not data about a player | none | none |
| Database | Table browser, SQL, save backups | none | Not possible: it reads the whole save (every player) and SQL writes | none | none |
| Help | The editor's help pages | The page's notes and the docs | Not applicable | none | none |

### What the portal has that Tau does not

Guild, Market, Server, Activity, Currency and Guilds in the All characters view, Hide names, Themes and the pictures: they come from the Console, not from a save, and stay.

### Build order (approved by the operator, 2026-12-03)

1. Cold, Sunstroke and Ice in backpack tiles (collector: PR 108).
2. Carried Inventory and Reputation (item-name catalog first, PR 109).
3. Crafting and Building sets, one shared list view. Customizations is out of this step (see its row).
4. Research and Journey (the Journey node names must be compared with Tau's wording before they are shown).
5. Base structure health and vehicle components, after the Console's answers are read.

Saved map picture and markers wait for a separate decision. Each step is one draft PR; the page waits for the exact field names of the collector session before it is built.

### Where to start (a suggestion, not a decision)

1. Cold, Sunstroke and Ice in backpack: three tiles, one collector change, the operator's own report. S each.
2. Inventory (carried), Reputation: the same collector change, the item-name catalog first.
3. Crafting, Building sets, Customizations: three lists with one shape (name, group, state, count), so one view fits all; M.
4. Research and Journey: the largest; both want the game's names and possibly structure the Console does not give.
5. Base structure health and vehicle components: read the Console's answer first (unchecked above).
