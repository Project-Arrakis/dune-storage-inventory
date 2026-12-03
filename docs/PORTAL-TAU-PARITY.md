# Portal and Tau: Landsraad, Skills and Specializations

The portal's Landsraad, Skills and Specializations tabs follow the same pages in Tau (the editor), as far as read-only hosted data allows.
This page is the element matrix and the gap list for issue 63. The portal stays read-only: nothing here writes to the game, and Tau's write controls are left out.

Status words: **Done** (same element, same wording), **Adapted** (same job, different form because the data or the read-only rule differs), **Gap** (Tau shows it, the hosted data cannot; the supplier is named), **Omitted** (a write control, left out on purpose).

## Landsraad

| Tau element | Portal element | Status |
| --- | --- | --- |
| Houses heading and house count | Houses banner, "Houses · N houses" | Done |
| Active decree plaque (picture, name, effect) | Banner decree block; the name and effect line come from a closed table of the game's decree names | Done |
| Faction blocks (Atreides, Harkonnen) with seat counts | Faction blocks with seat counts | Adapted (text blocks, no crest art) |
| "Held by House X" | Same wording | Done |
| Top contributors per faction | Not shown; the page says it is not in this data | Gap |
| Row of 25 seats with the gold 13th seat | Same, 25 seats, gold 13th | Done |
| Verdict "Sysselraad secured / contested / undecidable" and "Atreides lead 12 to 4 · 9 houses open" | Same rule (line of five on the 5x5 board, or 13 houses), same wording; shown only when all 25 houses are readable | Done |
| "House count unavailable · board not complete" | Same, with "Board incomplete: N of 25 houses readable" | Done |
| Term and decrees: ends in, reigning faction, active decree | Tiles | Done |
| Next term's decree (elected, "still divided", "swayed") | The elected decree, or "swayed" when a faction reigns with none elected; "Not reported" when the feed names neither. "Still divided" is not said: the feed gives no word for it | Adapted |
| Set-decree form | none | Omitted (write) |
| Decree pool | Row says "Not in this copy" | Gap |
| Earlier terms | Row says "Not in this copy" | Gap |
| Board title, "Term N", counts line | Same; the counts line only when your contribution is known | Done |
| Show: All, What is left, Not started, In progress, Top tier | Same keys, same meaning; all but All are disabled when the copy has no contribution figure | Done |
| Filter by specialization line | Not built (the line table is there to supply it) | Adapted, planned |
| Find house | Search box | Adapted |
| "N / 25 shown", legend | Same | Done |
| Grid and List views | Same | Done |
| House card: number, lane mark, picture, name, pledge, five tier boxes, earned count | Same; a tier box is earned, next, not earned or not known (a ? when your figure is missing) | Done |
| Tier box states collected / waiting | Not shown | Gap |
| "Wavering" pledge | Not shown; "Undecided" instead | Gap |
| Card write buttons | none | Omitted (write) |
| Imperial victory analysis rail | Merged into the banner; "lines still possible" is not built | Adapted |
| House intelligence (tiers, progress, next tier) | Same, plus a link to the line on the Specializations tab | Done |
| House location on the map, peek map | none | Gap |

## Skills

| Tau element | Portal element | Status |
| --- | --- | --- |
| Skill points: earned, unspent | Earned in total, Unspent | Done |
| Skill points: spent | "Not reported"; `spentSkillPoints` is read when present but is not in the build's allow-list either | Gap |
| Set points, pay for changes, restore, max, reset, set rank | none | Omitted (write) |
| School rail with icons | Rail with the five school icons, "<School> (N learned)" | Gap on real hosted data today: `school` is not in the build's allow-list (`tools/build_portal.py` ALLOW) and the collector does not join it, so the rail is the skill types. The sample shows the intended page |
| Selected school label and "N skills, M learned." | Same | Done |
| Table: Skill, Type, Rank pips | Skill and Rank pips with "x of y"; the Type column only inside a named school | Adapted (Type is conditional) |
| Table: Points column | Not shown | Gap |
| Skill names from the game's catalog | Names made from the skill id | Gap |

## Specializations

| Tau element | Portal element | Status |
| --- | --- | --- |
| Command header: specializations completed, keystones | Same, shown only when every line is reported | Done |
| Header emblem | none | Gap (decoration only) |
| Five lanes in order Crafting, Gathering, Exploration, Combat, Sabotage, with state words | Same order and state words | Done |
| Dossier: level, mastery text, XP, bar, "XP to cap" | Same; the 44,182 cap is a fixed reference value, Tau reads it from the server | Done |
| XP to next level | none | Gap |
| Keystone bar and names | Bar and counts, no names | Gap |
| Level scale | Same | Done |
| Associated houses · line | Buttons that open that house on the Landsraad tab | Done |
| Specialization operations (grant, set level) | none | Omitted (write) |

## Gaps and what would fill them

| Gap | What would supply it |
| --- | --- |
| Top contributors per faction | A per-player or per-guild contribution list from the console Landsraad route; not in the feed |
| Decree pool, earlier terms | The console Landsraad decree list, or the save's `landsraad_decrees` rows; the feed has the active and elected decree only |
| Collected / waiting tiers | The save's reward delivery rows |
| Wavering | Per-faction progress per house |
| House map location | A map layer for the board |
| Skill points spent | `skill_points_spent` per module from the console `/specs` call, kept by the collector and added to ALLOW as `spentSkillPoints`; the feed drops it today |
| School of a skill | `GET /api/admin/skill-modules` category, joined by module id in `tools/console_api.py portal_player`, and `school` added to ALLOW in `tools/build_portal.py`; a collector and build change, not made here. The page already uses a `school` field when the data has one, but real hosted data does not carry it yet |
| Points column, game skill names | The game's skill catalog |
| XP to next level | The game's level table |
| Keystone names | A keystone catalog; the console gives counts only |
| Crest art, header emblem | Game art, if wanted |

## Reference tables in the portal

These are new reference constants, not fields of the feed: the XP cap (44,182) and the top level (100), and three closed tables in `portal/js/reference.js`, each labelled where it is used: the five line names in Tau's order, the line each house raises (the public community tracker's table, as Tau uses it), and the decree names and effect lines (from the game's decree table through Tau). The school icons are the console's own pictures. See `THIRD_PARTY_NOTICES.md`.

## Storage

The Storage tab follows Tau's Bases > Inventory (a base's containers and what is in them) and the cargo hold of a vehicle (Vehicles, open row). Tau has no page of its own called Storage, so the tab gathers the two. It reads `player.storage` and `player.vehicles[].cargo` (docs/PORTAL.md item 20). Read-only.

| Tau element | Portal element | Status |
| --- | --- | --- |
| Bases list: name, type, owner, map, generators, pieces, placeables, coordinates, Open | Bases (N) table: Base name, Map, Sietch, Containers, Item lines, with Open or Open below in the first cell | Adapted (type, owner, generators, pieces, placeables and coordinates belong to the Bases tab or are not in the storage data) |
| Export for console, Back up and remove, Recycle base, Move the Reserve into storage | none | Omitted (write or export) |
| Base card with Power, Water, Inventory, Land claim, Structures | The base's Inventory card, reached from this tab or from "Open storage" on a base card of the Bases tab | Adapted |
| Inventory groups Storage, Refining, Crafting, Other, each with a count | Same four, same counts, all shown even at 0 (a group chosen while empty stays chosen and says "No containers in this group."); the group comes from the container's type through a closed table (reference constants in `portal/js/storage.js`, from Tau's lists) | Done |
| A container of a type the table does not hold | Listed under Other (Tau does not list it) | Adapted |
| Containers whose type the data omits (the real data does) | Listed together, no groups, no Type column, with a line saying why | Gap (needs `type` per container, or a `group`) |
| Containers table: Container, Type, Items, Slots used, Open | Container, Type, Items (lines), Total quantity, Open | Adapted |
| Slots used ("1 of 20") | Not shown; the note says the capacity is not in this copy | Gap |
| "Only containers that belong to this base are listed." | Same | Done |
| Container card "Inventory: name": Slot, Item, Stack, Liquid | Item, Quantity, Stacks, Grade; Lowest durability and Augments when a row has them | Adapted |
| Slot number of each item | Not shown | Gap |
| Liquid fill (kind, amount, capacity, state) | Not shown | Gap |
| Item names from the game's catalog | The template id as words ("SpiceMelange" is "Spice Melange"); the id is the hover title | Gap (names) |
| "This container is empty." | Same; a container with no item list says "Not reported" | Done |
| A base with very many containers or items (Tau shows them all) | Folded under a summary line past 12 containers, search across container and item names, three sorts, 25 boxes and 50 item lines at a time with Show more | Adapted |
| Stack boxes, Delete, Add item, Clear this container | none | Omitted (write) |
| Vehicle list row: type, durability, fuel, location, stored tag (Tau's Vehicles page) | Vehicles (N) table: Vehicle, Type, Map, Cargo hold; Durability and fuel stay on the Vehicles tab, which links here | Adapted |
| Cargo hold line "N of M slots used", bold from 80 percent, "(full)" at the limit | Same, with "(nearly full)" for a reader | Done |
| Cargo hold volume ("at least N of M volume") | Not shown | Gap |
| Cargo hold card: Slot, Item, Quantity, Grade | Item, Quantity, Stacks, Grade (and durability, augments) | Adapted |
| "This vehicle has no cargo hold." | Same wording for a hold with 0 slots | Done |
| "The cargo hold is empty." | Same | Done |
| Stored vehicles and "Waiting for recovery" | Not shown | Gap |
| Add item, Delete, Clear in a hold | none | Omitted (write) |
| Hide names | Base, Sietch and container names are hidden like on every tab (a container named like its type is the type) | Done |

Storage gaps and what would fill them:

| Gap | What would supply it |
| --- | --- |
| Container capacity, "slots used" | `maxSlots` (and `usedSlots`) per container in `player.storage.bases[].containers[]`, from the save's `inventories.max_item_count` |
| Slot of each item | `slot` per item row (`items.position_index`) |
| Liquid fill | a `fill` object per item or container (kind, amount, capacity), as Tau's `fill` |
| Item names | an item catalog (template id to in-game name), for example the Console's item catalog or `art/items`' manifest names; the page would look the id up in a closed table as it does for pictures |
| Item pictures | none are shown in Tau's Storage either; `art/items` pictures could join through the same closed-table method |
| Cargo volume | `volume`, `volumeUsed` and `volumeUnknown` in `player.vehicles[].cargo` |
| Stored vehicles | a `stored` flag per vehicle (and a recovery list) |
| Container group | a `group` per container, instead of the page's own type table |

The tab says "At least N" when the list was cut. The hosted build refuses any key ending in `id`: the local build's cargo rows still use `templateId`, `qualityLevel` and `stackCount`, which the page reads too, and which have to be renamed to `item`, `quality` and `stacks` for the hosted dataset. The storage rows carry no id of any kind (the hosted rule forbids keys ending in `id`), so nothing here can join a container to a placeable or an item to a row of the save.
