# Every Tau page against the hosted portal

Gap matrix for issue 63, written 2026-12-03 and updated the same day to what is on main and live (f10f7c5). The per-tab element matrices (Landsraad, Skills, Specializations, Storage) are in [`PORTAL-TAU-PARITY.md`](PORTAL-TAU-PARITY.md); this page covers all of Tau.

This is the whole of Tau, page by page, read from Tau's own navigation (`internal/web/static/app.js` on main, 2026-12-03): the top tabs Player, Saved map, Landsraad, Config, Database, Help, and under Player the pages Character (Overview, Inventory, Reputation, Care package), Crafting, Research, Building sets, Customizations, Skills, Specialization, Journey, Bases, Vehicles, Admin. The Player summary card sits above them all. The classic portal's tabs are Landsraad, Inventory, Reputation, Crafting, Research, Building sets, Skills, Specializations, Journey, Bases, Vehicles, Storage, Live Map, Guild, Market, Server, Activity (and Currency and Guilds in the All characters view), under one Player Summary. **The new page (`/new/`) does not have Building sets, Customizations or Journey: the operator dropped those three on 2026-12-06 (issue 206), so their rows below say Dropped, not Gap, and nothing is built for them.**

How to read it: **Done** is the same thing, **Adapted** the same job in a different form, **Gap** is something Tau shows that the portal does not. A write control is not a gap (the portal is read-only on purpose) and is not listed. Scope is the signed-in player: a column says where a page would expose anyone else.

**Who supplies it.** "Collector" is the hosted collector (`tools/console_api.py`, `tools/build_portal.py` ALLOW list, `tools/build_hosted.py`): it can only carry what the Dune Docker Console's API answers, and the Console answers read-only routes for most of these pages (checked in the Console source, `console/api/src/server.js`): `/api/players/<id>/` `progression`, `vitals`, `intel`, `currency`, `solaris-coin`, `factions`, `specs`, `position`, `inventory`, `crafting-recipes`, `research-items`, `building-unlocks`, `customizations`, `journey`, `vehicles`, `bases`, plus `/api/bases/...` and `/api/map/...`. "Page" is portal code only. "Not possible" means a read-only hosted copy cannot or should not carry it. Size: S is a day or less, M a few days, L a week or more, counted for the portal page plus the collector and ALLOW change. A "route exists" note is a fact from the source; "answer unchecked" means the route is there but nobody has read what it returns for this page, so the supplier's size is a guess.

### Player summary (above every page)

| Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- |
| Character, Status, Map, Faction, Level, XP, Skill points (unspent and earned), Intel, Health, Hydration | Same tiles, same figures; health says "max N or more" where the maximum is only worked out | Done | none | none |
| Currency tiles: Solari in backpack, Solari in wallet, House credit in wallet | Same three | Done | none | none |
| **Ice in backpack** (Processed Ice is an item in the backpack, not a currency; the operator's wording, matching "Solari in backpack"; field `iceBackpack`, placed right after "Solari in backpack") | Tile right after "Solari in backpack", a whole number (Processed Ice counted from the backpack) | Done | Collector PR 108 and page PR 115, both merged | none |
| **Cold** (raw number, frostbite stacks; Tau adds a stage word flagged as a guess: Cold from 33, Deep Cold from 70, Frostbite from 100) | Tile with Tau's wording: the level out of its maximum (a maximum that is only worked out says so, in the tile and in a visible note), the frostbite stacks, and a stage word only when the console gives one | Done | Collector PR 108 and page PR 115, both merged | none |
| **Sunstroke** (heat bar out of 100 and a flag; a flag the save does not hold is not "not active") | Tile with the heat bar out of 100 and the flag; a flag the copy does not carry shows the bar alone, never "not active" | Done | Collector PR 108 and page PR 115, both merged | none |
| Spice addiction | Shown | Done | none | none |
| Account and database ids (platform, Funcom, FLS, player, account, controller, state), hidden until Show | Never shown | Not possible by design | A hosted copy keeps no id (the build refuses keys ending in `id`) | none |
| Journey line in Character > Overview | "Journeys: N done, M left" tile | Adapted | none | none |

### Character

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Overview | Name, solari, position, journey, then Money, Quick rewards, Fill, Level reset (all writes) | The Player Summary tiles; position as coordinates | Done (reads); writes omitted | none | none |
| Inventory | What the character carries in four groups (Backpack, Character, Loadout, Unique schematics), a filter, slots used of capacity, item, stack, grade, liquid fill, durability (of max), augments; Repair, Give item, Add augments (writes) | Inventory tab after Landsraad: the console's groups (Backpack, Character and loadout, Unique schematics), a filter, "N of M slots", item, quantity, grade, durability, augments, paging (page PR 116). Item names are the template id as words until the name catalog (PR 120) lands | Done | Collector PR 110 and page PR 116, both merged. Slot capacity is shown where the console gives it | none |
| Reputation | Faction reputation table (faction, value) | Reputation tab: faction, standing, rank, your faction marked, an estimated value marked as such (page PR 116) | Done | Collector PR 110 and page PR 116, both merged | none |
| Care package | The editor's kits (name, items, XP, skill points); New, Import, Apply (writes) | Activity tab lists a package delivered to the player: kit name, time, status | Adapted | Kits live in Tau's own settings file, not in a save or the Console: the kit list is **not possible** from the hosted data; history is already there | none |

### Progress pages

| Tau page | Tau shows | Portal shows | Status | Supplier | Size |
| --- | --- | --- | --- | --- | --- |
| Crafting | Known recipes: name, recipe id, category, source, known or not; a category rail with counts; filter; "N of M known"; limited-use tag | Crafting tab: recipes the character has unlocked, a category rail with counts, filter, paging, "N of M" over the whole catalog (page PR 118). Tau's own category order; Augmentations and Uniques are Research only | Done | Collector PR 111 and page PR 118, both merged | none |
| Research | Cards per category (All, Combat, Construction, and so on, plus the game's Water Discipline tab) with purchased and missing-unlock counts, and a table: research, key, type, product group, state (Unlocked, Purchased with the unlock missing, Locked) | Research tab: the entries the character has, a category rail in Tau's order (including Augmentations and Uniques), states Purchased, Locked by hand, Not purchased, counts as the console reports them (page PR 119). Tau's product-group filter is not built | Done (product-group filter is a Gap) | Collector PR 117 and page PR 119, both merged | S for the filter |
| Building sets | Every set with Learned or In inventory or Not owned, group, experimental tag, "N of M learned", new buildable pieces | Not on the new page (`/new/`): **dropped**, decided by the operator on 2026-12-06 (issue 206). The classic page keeps its Building sets tab | **Dropped (decided)** | none: nothing is built for it | none |
| Customizations | The cosmetics catalog (379 rows) by set with "N of M unlocked", filter all, unlocked, not owned; entitlement or DLC requirement | Not on the new page: **dropped**, decided by the operator on 2026-12-06 (issue 206). It was held until now; it is not coming | **Dropped (decided)** | none: the collector still reads the unlocked cosmetics into the dataset, and the page no longer asks for them | none |
| Skills | School rail, points, filters, rank pips | Same, parity pass 2 (this document, Skills) | Done / Adapted | none | none |
| Specialization | Paths, levels, keystones | Same (this document, Specializations) | Done / Adapted | none | none |
| Journey | The journey browser: Story, Contract, Codex, Tutorial lists with readable names, depth, status (Complete, Revealed, Started), tags, "reward pending", filter; plus Player tags | Not on the new page: **dropped**, decided by the operator on 2026-12-06 (issue 206). The classic page keeps its Journey tab | **Dropped (decided)** | none: nothing is built for it | none |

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

### Build order (approved by the operator, 2026-12-03) and where it stands

1. Cold, Sunstroke and Ice in backpack tiles: **done** (collector PR 108, page PR 115).
2. Carried Inventory and Reputation: **done** (collector PR 110, page PR 116). Item names from the game's own table are in draft PR 120 (the first catalog, PR 109, tripped the secret scanner and was dropped).
3. Crafting and Building sets, one shared list view: **done** (collector PR 111, page PR 118). Building sets is later dropped from the new page (issue 206).
4. Research and Journey: **done** (collector PR 117, page PR 119). Journey is later dropped from the new page (issue 206). Customizations: **dropped**, not held (decided 2026-12-06, issue 206): the collector side from PR 117 stays in the dataset, and nothing is built on the page.
5. Base structure health and vehicle components, after the Console's answers are read: **not started**.

Also on main and live: the Storage tab (bases to containers to items, and vehicle cargo holds; collector PR 100, page PR 101), the update banner when a newer snapshot is being made (issue 104, PRs 106 and 114), and vehicle containers shown by the game's own name instead of `BP_ContainerVehicle` (PR 105; the game's full names stay).

Saved map picture and markers wait for a separate decision. Each step was one draft PR.
