# Every Tau page against the hosted portal

Gap matrix for issue 63, first written 2026-12-03 and rewritten on 2026-12-07 against what is on main after PR 297. Every row below was checked against the code, not carried over from the old page: the adapter (`portal/shell/adapter.js`), the allow-lists (`tools/build_portal.py` `ALLOW`, `tools/build_hosted.py`), the collector's route list (`ROUTES` in `tools/hosted_collector.py`) and the classic page's own code (`portal/js`). The per-tab element matrices (Landsraad, Skills, Specializations, Storage, the player's chrome) are in [`PORTAL-TAU-PARITY.md`](PORTAL-TAU-PARITY.md); this page covers all of Tau.

**Two pages.** The hosted server has two pages for the same data, and every row says which one it is about.

- **Classic** is the portal's own page (`portal/js`, described in [`PORTAL.md`](PORTAL.md)). Its tabs are Landsraad, Inventory, Reputation, Crafting, Research, Building sets, Skills, Specializations, Journey, Bases, Vehicles, Storage, Live Map, Guild, Market, Server and Activity, and, in the All characters view, Currency and Guilds, under one Player Summary.
- **New** (`/new/`) is Tau's own page code, vendored and read-only, fed by the adapter. Its tabs are the ones Tau keeps in read-only mode: Player (Character with Inventory and Reputation, Crafting, Research, Skills, Specialization, Bases, Vehicles), Landsraad and Help. It has no tab of its own for Storage (a base's boxes are under Bases and a vehicle's hold under Vehicles). **It does not have Building sets, Customizations or Journey: the operator dropped those three on 2026-12-06 (issue 206), so their rows say Dropped, not Gap, and nothing is built for them.**

This is the whole of Tau, page by page, read from Tau's own navigation: the top tabs Player, Saved map, Landsraad, Config, Database, Help, and under Player the pages Character (Overview, Inventory, Reputation, Care package), Crafting, Research, Building sets, Customizations, Skills, Specialization, Journey, Bases, Vehicles, Admin. The Player summary card sits above them all.

How to read it: **Done** is the same thing, **Adapted** the same job in a different form, **Gap** is something Tau shows that the page does not, **Dropped** was decided against. A write control is not a gap (the portal is read-only on purpose) and is not listed. Scope is the signed-in player: a column says where a page would expose anyone else.

**Who supplies it.** "Collector" is the hosted collector (`tools/hosted_collector.py`, with `tools/console_api.py`, the `tools/build_portal.py` `ALLOW` list and `tools/build_hosted.py`): it can only carry what the Dune Docker Console's API answers, and its action list names the routes it may read, all GET: `/api/players/<id>/` `currency`, `progression`, `vitals`, `intel`, `solaris-coin`, `processed-ice`, `specs`, `vehicles`, `bases`, `inventory`, `factions`, `crafting-recipes`, `building-unlocks`, `research-items`, `journey` and `customizations`, plus `/api/bases/...`, `/api/vehicles/<id>/storage`, `/api/guilds`, `/api/exchange/...`, `/api/server/status` and `/api/admin/landsraad` (with its terms and decrees). It reads no position route: no position is kept. "Page" is portal code only. "Not possible" means a read-only hosted copy cannot or should not carry it. Size: S is a day or less, M a few days, L a week or more, counted for the page plus the collector and `ALLOW` change. "Answer unchecked" means the route is there but nobody has read what it returns for this page, so the size is a guess.

### Player summary (above every page)

| Tau shows | Classic | New | What is left |
| --- | --- | --- | --- |
| Character, Status, Map, Faction, Level, XP, Skill points (unspent and earned), Intel, Health, Hydration | Done: same tiles; health says "max N or more" where the maximum is only worked out | Done: the same tiles from the adapter | none |
| Currency tiles: Solari in backpack, Solari in wallet, House credit in wallet, and the other currencies the console lists | Done | Done | none |
| Ice in backpack (Processed Ice is an item in the backpack, not a currency; field `iceBackpack`) | Done: tile after "Solari in backpack" (collector PR 108, page PR 115) | Done | none |
| Cold (level out of its maximum, frostbite stacks, a stage word) | Done: Tau's wording, the maximum marked when it is only worked out | Done | none |
| Sunstroke (heat bar out of 100 and a flag) | Done: a flag the copy does not carry shows the bar alone, never "not active" | Done | none |
| Spice addiction | Done | Done | none |
| Account and database ids, hidden until Show | Not possible by design: a hosted copy keeps no id (the build refuses keys ending in `id`) | same | none |
| Journey line in Character > Overview | Adapted: a "Journeys: N done, M left" tile, filled from a portal feed only | none: Journey is dropped from the new page | none |

### Character

| Tau page | Tau shows | Classic | New | What is left |
| --- | --- | --- | --- | --- |
| Overview | Name, solari, position, journey, then Money, Quick rewards, Fill, Level reset (all writes) | The Player Summary tiles. No position: none is kept | Not a page in read-only mode; the summary above has the figures | Position: not possible by decision (no position is kept) |
| Inventory | The four groups (Backpack, Character, Loadout, Unique schematics), a filter, slots used of capacity, item, stack, grade, liquid fill, durability, augments; Repair, Give item, Add augments (writes) | Inventory tab: the console's groups, filter, "N of M slots", item, quantity, grade, durability, augments, paging; an item is named as the console names it, else by the words of its key. (The Storage tab and the Landsraad rewards use the game's own name table, PR 120) | Character > Inventory: the editor's page over the adapter. The room is the backpack's only; a row's name is the snapshot's own or the words of its id | Liquid fill, and the room of the other groups (not in the data) |
| Reputation | Faction reputation table | Reputation tab: faction, standing, rank, the summary's faction marked, an estimated value marked as such | Character > Reputation: the editor's page; a faction with no number says so | none |
| Care package | The editor's kits (name, items, XP, skill points); New, Import, Apply (writes) | Adapted: the Activity tab lists a package delivered to the player (kit name, time, status) | none: not in the page | The kit list is not possible from hosted data (kits live in Tau's own settings file) |

### Progress pages

| Tau page | Tau shows | Classic | New | What is left |
| --- | --- | --- | --- | --- |
| Crafting | Known recipes: name, category, source, known or not; a category rail with counts; filter; "N of M known"; limited-use tag | Done: the recipes the character has unlocked, a category rail in Tau's order, filter, paging, "N of M" over the whole catalog | Done: the editor's page; only the recipes the character knows are listed and the note above says so | The recipes not yet learned and the limited-use tag are not in the data |
| Research | Cards per category plus the game's Water Discipline tab, purchased and missing-unlock counts, and a table with the state | Done: the entries the character has, a rail in Tau's order, type and product group as columns, states worded `Unlocked`, `Purchased, unlock missing`, else the console's word. No product-group filter | Done: the editor's page and its own state words (Unlocked, Purchased with the kind of unlock that is missing, Not purchased, Locked by the game). Its group drop-down is there | The Water Discipline tab and the entries the character has no record for are not in the data. A product-group filter on the classic page is S |
| Building sets | Every set with Learned, In inventory or Not owned, group, "N of M learned" | Done: the sets owned or pending, a rail, filter, paging | **Dropped (decided, issue 206)** | none: nothing is built for the new page |
| Customizations | The cosmetics catalog by set with "N of M unlocked" | none | **Dropped (decided, issue 206)** | none. The collector still reads the unlocked cosmetics into the dataset; no page draws them |
| Skills | School rail, points, filters, rank pips | Done / Adapted (parity pass 2, see PARITY, Skills) | Done / Adapted: the editor's page; a skill gets its picture from the vendored table where one name and type fit, else a plate with its initials | School of a skill, trees, cost of a rank: not in the data |
| Specialization | Paths, levels, keystones | Done / Adapted (see PARITY, Specializations) | Done / Adapted: the editor's page; keystone names where the data has them | none beyond PARITY |
| Journey | Story, Contract, Codex, Tutorial lists with readable names, depth, status, tags, "reward pending", filter; plus Player tags | Done: the nodes the character has progressed, with "N of M" per list (collector PR 117, page PR 119) | **Dropped (decided, issue 206)** | Tau's tags and the player tags are not in the data (classic) |

### Bases and vehicles

| Tau page | Tau shows | Classic | New | What is left |
| --- | --- | --- | --- | --- |
| Bases list | Base name, type, map, owner, coordinates, building pieces; one base opens Power (generators, fuel), Water, Inventory, Structure health, Building piece types and counts, Placeables, sand build-up, "Not part of any base"; Land Claim Editor, backups, resize (writes) | Adapted: cards with name, type, map and region, generator runtime, buildings, generators, a water bar; the Storage tab for the boxes | Adapted: the editor's list (name, type, owner, map, region, generators, pieces, placeables) and its Power, Water and Inventory sub-tabs. Power is the totals the data has (generators, fuel cells held, the most they can hold, days left), not the table by kind; Water is one row of sums | **Gap on both**: structure health, piece types, placeable detail, sand build-up. Collector (answer unchecked) then page. M to L |
| Vehicles list | Name, type, durability of the weakest part, fuel with its maximum and percent, location, stored vehicles in a Waiting-for-recovery card | Adapted: cards with name, type, map and region, a condition bar, a fuel bar (a percent only). **Gap**: fuel maximum, stored vehicles | Done where the data has it: fuel held and tank size, the region name, and the backup and recovery vehicles in the Waiting-for-recovery list with their time | Location is a name (the collector's region, the Deep Desert is only "Deep Desert"), not Tau's place table. Stored vehicles on the classic page: S |
| Vehicle details | Components table, cargo hold with slots and volume, bold from 80 percent and "(full)" | The cargo hold is in the Storage tab with slots (and nearly full). **Gap**: components, cargo volume | Done: the parts (condition, most, percent) and the hold with slots, and with volume where both numbers are present ("at least" when a sum is incomplete) | Components and volume on the classic page: S to M, page only (the data carries both) |
| Create vehicle, Bring to me, Repair, Refuel | Write controls | none | none | Omitted (write) |

### Other tabs

| Tau page | Tau shows | Classic | New | What is left |
| --- | --- | --- | --- | --- |
| Landsraad | The board, terms, decrees, rewards | Done / Adapted (parity pass 2) | Done / Adapted: the editor's board over the adapter, with the place of each house joined from a fixed table | Collected and waiting tiers, per-faction progress, the rows of earlier terms: see PARITY |
| Saved map | The save's own map: character, vehicles, base, its containers and the game's markers over the game's map picture | Live Map tab; with no position kept it says "This copy has no positions for this character." | none: not in the page | **Dropped by decision**: no position is kept (CHANGELOG, 2026-12-06), so there is nothing to plot. The marker groups are map data, not player data, and are not planned |
| Admin: Faction assignment, Movement, Vendor purchase limits | Current faction, a teleport, per-vendor bought counts and restock times | The faction is on the summary | The faction is on the summary | Mostly writes. Vendor counts are a Gap (low value; collector route unchecked; S) |
| Config | The editor's settings | none | none | Not possible: the editor's own settings, not data about a player |
| Database | Table browser, SQL, save backups | none | none | Not possible: it reads the whole save (every player) and SQL writes |
| Help | The editor's help pages | The page's notes and the docs | One Help page about the portal itself (the editor's own pages describe its write features) | Not applicable |

### What the portal has that Tau does not

On the classic page: Guild, Market, Server, Activity, Currency and Guilds in the All characters view, and the Console's themes. They come from the console, not from a save, and stay. On both: Hide names, a snapshot time, the update banner, and the pictures. On the new page: a Notices page (the hosted-use art notice and the data-use lines).

### Build order (approved by the operator, 2026-12-03) and where it stands

1. Cold, Sunstroke and Ice in backpack tiles: **done** (collector PR 108, page PR 115).
2. Carried Inventory and Reputation: **done** (collector PR 110, page PR 116). Item names from the game's own table: **done** (PR 120; the first catalog, PR 109, tripped the secret scanner and was dropped).
3. Crafting and Building sets, one shared list view: **done** (collector PR 111, page PR 118). Building sets is later dropped from the new page (issue 206).
4. Research and Journey: **done** (collector PR 117, page PR 119). Journey is later dropped from the new page (issue 206). Customizations: **dropped**, not held (decided 2026-12-06, issue 206): the collector reads the cosmetics into the dataset, and nothing draws them.
5. Vehicle components: **done** in the collector (the parts of a vehicle) and on the new page; the classic page does not draw them. Base structure health: **not started**, after the Console's answer is read.

Also on main: the Storage tab (bases to containers to items, and vehicle cargo holds; collector PR 100, page PR 101), the update banner when a newer snapshot is being made (issue 104, PRs 106 and 114), vehicle containers shown by the game's own name instead of `BP_ContainerVehicle` (PR 105), and the new page with its adapter (issues 130 to 262; see `PORTAL.md`, "Hosted version"). Each step was one pull request.
