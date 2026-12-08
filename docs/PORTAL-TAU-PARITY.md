# Portal and Tau: Landsraad, Skills and Specializations

The portal's Landsraad, Skills and Specializations tabs follow the same pages in Tau (the editor), as far as read-only hosted data allows.
This page is the element matrix and the gap list for issue 63 (parity pass 2). The portal stays read-only and shows the signed-in player only: nothing here writes to the game, Tau's write controls are left out, and nothing here names another player.

**Which page.** The hosted server has two pages for the same data. The matrices for Landsraad, Skills, Specializations and Storage below are about the **classic** page (`portal/js`, kept at `/classic/` on the hosted server). The **new** page (`/new/`) runs Tau's own page code over an adapter, so it has these elements by construction where the data allows; where a row's status differs there, the row says so ("New page:"). Rows that were Gaps because the data lacked a field say what is true now. [`PORTAL-TAU-GAPS.md`](PORTAL-TAU-GAPS.md) has the page-by-page view of all of Tau.

Status words: **Done** (same element, same wording), **Adapted** (same job, different form because the data or the read-only rule differs), **Gap** (Tau shows it, the hosted data cannot; the supplier is named), **Omitted** (a write control, or another player's data, left out on purpose).

## Read-only and player only

- No write control and no write route on these tabs. `portal/tests/hygiene.test.mjs` reads the three views' source and fails on a write word (set, fill, grant, restore, reset, max, pay) used as a control label or a `fetch` with a method, and `tests/test_portal_page.py` drives the tabs and fails on any request that is not a GET of the page's own files and pictures.
- Nothing about other players: the Landsraad "top contributors" lists are other players, so they are left out (the banner says so). Other characters of the signed-in player are shown (the character switch). Server-wide Landsraad state (the 25 houses, who took them, the decree, the term) stays.
- A figure the data does not carry says "Not reported", never 0.
- Vehicle names are the game's, never a blueprint key: `BP_ContainerVehicle` shows as "Carrier Ornithopter Cargo Container" (the game's item table, via `vehicleKind` and `vehicleLabel` in `portal/js/rules.js`; fix in PR 105). The new page (`/new/`) holds the adapter to the same rule: `portal/shell/adapter.js` carries a copy of that table and those two functions, and `portal/tests/adapter-names.test.mjs` fails if the copy drifts (issue 191). There, no row of any list is named by a raw id: a row the data does not name is shown by the words of its id ("Recipe_FoundationBasic" is "Foundation Basic"), or "Name not reported", and the line above the tab says how many; the real names come with the catalogue (issue 165).

## Landsraad

| Tau element | Portal element | Status |
| --- | --- | --- |
| Houses heading and house count | Houses banner, "Houses · N houses" | Done |
| Active decree plaque (picture, name, effect) | Banner decree block; name and effect line from a closed table of the game's decree names | Done |
| Faction blocks (Atreides, Harkonnen) with seat counts | Faction blocks with seat counts | Adapted (text blocks, no crest art) |
| "Held by House X" | Same wording | Done |
| Top contributors per faction | Not shown, and the banner says why | Omitted (other players) |
| Row of 25 seats with the gold 13th seat | Same | Done |
| Verdict "Sysselraad secured / contested / undecidable" and "Atreides lead 12 to 4 · 9 houses open" | Same rule and wording; shown only when all 25 houses are readable | Done |
| "House count unavailable · board not complete" | Same, with "Board incomplete: N of 25 houses readable" | Done |
| Imperial victory analysis rail with "lines of five still possible" per faction | Rail above House intelligence, same count worked out the same way (a line that is not held, not blocked and fully readable; an empty line counts for both); with an unreadable house the count is not given | Done |
| Term and decrees: ends in, reigning faction, active decree | Tiles; one folded line with a Show button on a phone, after the board, as in Tau | Done |
| Next term's decree (elected, "still divided", "swayed") | The elected decree, or "swayed"; "Not reported" when the feed names neither. "Still divided" is not said: the feed gives no word for it | Adapted |
| Set-decree form | none | Omitted (write) |
| Decree pool | Row says "Not in this copy", although the data now carries the pool, its flags and the rotation. New page: the decree list is the server's pool, with the active and elected decree marked | Gap (classic; the data is there). Done (new page) |
| Earlier terms | Row says "Not in this copy", although the data now carries the terms (who reigned and won, decrees, houses taken). New page: counts the terms the data holds; a term is listed only with a row of yours, and the data has none | Gap (classic). Adapted (new page: what you gave in earlier terms is not in the data) |
| Board title, "Term N", counts line | Same; the counts line only when your contribution is known | Done |
| Show: All, What is left, Not started, In progress, Top tier | Same keys; all but All are disabled when the copy has no contribution figure | Done |
| Filter menu: House (All, Undecided, Pledged) | Same three, in the Filter menu | Done |
| Filter menu: Specialization (one or more lines) | Same, five lines plus All; the house-to-line table is a reference mapping and the menu says so | Done |
| Filter menu: houses checklist and search | The Find house box covers it | Adapted |
| Filter menu: Group (list only) by region or by specialization | By specialization, with a heading row "<Line> · N" per line, houses with no line last | Adapted (region is a Gap) |
| Find house | Search box | Adapted |
| "N / 25 shown", legend | Same; the Filter button shows how many filters are on | Done |
| Grid and List views | Same | Done |
| House card: number, lane mark, picture, name, pledge, five tier boxes, earned count | Same; a tier box is earned, next, not earned or not known (a ? when your figure is missing) | Done |
| List columns Square, House, Pledged to, Specialization (icon and name), Your progress, Tiers "n of 5", Next tier | Same seven columns, same words; Next tier says the threshold and how many more, or "Top tier earned" | Done |
| Sortable list headers | Same six sorts (Square, House, Pledged to, Your progress, Tiers, Next tier), button in the header, `aria-sort`, ties by name | Done |
| List columns Location and Not collected | none. New page: the place of each house's representative, joined by the house's name from a fixed table; Not collected needs the delivery record | Gap (classic; Not collected on both) |
| List columns Choose and Actions, card write buttons | none | Omitted (write) |
| Tier box states collected / waiting | Not shown | Gap |
| "Wavering" pledge | Not shown; "Undecided" instead | Gap |
| House intelligence (tiers, progress, next tier) | Same, plus a link to the line on the Specializations tab | Done |
| House location on the map, peek map | none. New page: the place as text, and the picture of Arrakeen or Harko Village in the hover peek; the Hagga Basin and Deep Desert places are text only (no position of any kind is kept) | Gap (classic). Adapted (new page) |

## Skills

| Tau element | Portal element | Status |
| --- | --- | --- |
| Skill points: earned, spent, unspent as big numbers | Same three; each says "Not reported" when the copy lacks it. Spent is the sum of the points spent per skill, and only when every skill gives its own | Done |
| Set points, pay for changes, restore starter skills, max, reset, rank pips that change rank | none | Omitted (write) |
| School rail: icon, name, "N learned", one button per school | Same; without a school in the data the rail is the skill types and the page says so | Done (Adapted until the collector sends `school`) |
| Selected school heading with icon, "Skills learned x / y" and "Points spent" | Same | Done |
| Filter row: search, All / Learned / Not learned with counts, Expand all / Collapse all, "N skills" | Same, with the same counts per mode | Done |
| Skill card: toggle heading, "N of M learned · P pts spent", progress bar | Same | Done |
| Skill row: name, type chip (Ability, Technique, Passive, Spice effect), rank pips, "r/max" | Same; chip colour from a closed table; a rank not reported says "Rank not reported" | Done |
| Skill trees inside a school, "pts to max" per tree | Not split | Gap |
| Points column, skill pictures, game skill names | Names as the console gives them (made from the skill id), school pictures but no skill pictures. New page: a skill gets its picture from the editor's vendored table where exactly one entry fits its name and type, else a plate with its initials | Gap (classic). Adapted (new page) |

## Specializations

| Tau element | Portal element | Status |
| --- | --- | --- |
| Command header: specializations completed, keystones | Same, shown only when every line is reported | Done |
| Header emblem | none | Gap (decoration only) |
| Five lanes in order Crafting, Gathering, Exploration, Combat, Sabotage, with state words and lane icons | Same, lane icons at Tau's size | Done |
| Dossier: level, mastery text, XP, bar, "XP to cap" | Same; the 44,182 cap is a fixed reference value, Tau reads it from the server | Done |
| Skill points line in the hero | Not repeated here; the figures are on the Skills tab, as in Tau | Done |
| XP to next level | none | Gap |
| Keystone bar and names | Bar and counts, no names, although the data now carries each keystone's name and whether it is earned (where the console sends the list). New page: the list of names with earned marks, where the data has it | Gap (classic). Done where the data has it (new page) |
| Level scale | Same | Done |
| Associated houses · line | Buttons, in alphabetical order as Tau lists them, that open that house on the Landsraad tab | Done |
| Specialization operations (grant, set level) | none | Omitted (write) |

## Gaps and what would fill them

| Gap | Supplier |
| --- | --- |
| Faction crest pictures | A `faction` picture set; the Console's picture maps do not carry one yet. Add it to `portal/js/art.js` if the Console ships one |
| Collected / waiting tiers | The save's `landsraad_house_rewards` rows, or the Console per-player Landsraad route (fork PR 1492) |
| Wavering | Per-faction progress per house, from the same route |
| Decree pool, earlier terms (classic page) | Nothing on the data side: the collector carries the pool, the rotation and the terms (`decreePool`, `rotation`, `terms` in `ALLOW`), and the new page draws the pool. The classic page has to draw them. What you gave in an earlier term is not in the data |
| House location, group by region | A house location data source. The new page joins a place to each house from a fixed table; the classic page does not. No position is kept, so a map position per house is not coming |
| School of a skill | `GET /api/admin/skill-modules` category, joined by module id in `tools/console_api.py portal_player`, then `school` added to ALLOW. Both pages already use a `school` field when the data has one; no tool sends it yet |
| Skill trees, "pts to max", Points column | The game's skill catalog and the cost per rank. Game skill names and skill pictures: the new page takes a picture from the editor's table where one entry fits; the classic page has none |
| XP to next level | The game's level table |
| Keystone names (classic page) | Nothing on the data side: the collector carries them (`keystoneList`) and the new page draws them. The classic page has to draw them |
| Header emblem | Game art, if wanted |

What this pass added to the data path: the collector reads `skill_points_spent` per module from the Console `/specs` call and sends `pointsSpent` per skill and `spentSkillPoints` in total (no key ends in `id`, so the hosted build's allow-list accepts them); both are added to ALLOW in `tools/build_portal.py`.

## Reference tables in the portal

These are reference constants, not fields of the feed: the XP cap (44,182) and the top level (100), and closed tables in `portal/js/reference.js`, each labelled where it is used: the five line names in Tau's order, the line each house raises (the public community tracker's table, as Tau uses it), and the decree names and effect lines (from the game's decree table through Tau). The school icons are the Console's own pictures. See `THIRD_PARTY_NOTICES.md`.

## Pages the new page does not have (issue 206)

The new page (`/new/`) has no Building sets, Customizations or Journey page. The operator decided on 2026-12-06 to drop all three from it (Customizations had been held until then; it is dropped, not waiting). The editor's page draws its row of Player pages from a list inside its own script, which is vendored and never edited, so the shell takes the three buttons out of the row each time the page draws it (`dropPages` in `portal/shell/source.js`), and the adapter no longer answers the routes of the three pages or writes a note for them. A view kept from before (the page puts back the page it was left on after a refresh) opens on the first page, Character. The classic page keeps its own Building sets and Journey tabs. Status: **Dropped (decided)**.

| Tau page | New page | Status |
| --- | --- | --- |
| Building sets | none | Dropped (decided, issue 206) |
| Customizations | none | Dropped (decided, issue 206) |
| Journey | none | Dropped (decided, issue 206) |

## The player's chrome on /new/

The new page (`/new/`) carries the classic page's chrome, drawn by `portal/shell/source.js` from the profile and the datasets it already reads (issue 185). Nothing here writes, nothing is stored in the browser, and no id of an account or of the game's database is shown.

| Classic page | New page | Status |
| --- | --- | --- |
| Character switch ("All characters", then one button per character and server) | One button per character, "Name · Server", in a bar under the header, only when the profile lists more than one dataset. A button is a link to this page with the position of the dataset in its address (`?c=2`); an address with no position, or one the reader does not have, shows the first character. The "All characters" view (Currency, Guilds) is not on this page | Adapted |
| Snapshot pill in the header ("Snapshot 06:32, 2 min ago", "Old snapshot" past a day) | "Synced 06:32" in the header (the title of the pill has the age), "Old 28 Nov 06:32" past a day (short, so the header stays two rows on a phone), "No snapshot time" when the dataset has none | Adapted |
| Update banner: "Updating your data. You are looking at the snapshot from ...", the late wording, "Updated. A newer snapshot of your data is ready." with "Show the new data" | The same words and the same rules (a poll of the profile every 20 s while updating, every 60 s while late, none while the page is hidden). "Show the new data" loads the page again, which reads the newer data | Done |
| Hide names | The same names and aliases ("Character #1", "Base #2", ...). The page keeps the choice in its address (`?h=1`, with the character, so a switch keeps it) and nothing else; it is not stored. Turning it off loads the page without it | Adapted |
| Sign out, Sign out everywhere, "Unlink and delete my data" (and its tick box) | One link, "Account page: sign out or delete data", to the signed-in home page ("Imperium home" on the classic page), where those controls and their confirmation are. They are POSTs with a per-session token that only that page holds; the new page sends no POST (its stand-in refuses every one) and never reads the home page, so no script on it can reach the token | Adapted (a link, by design) |

## Storage

The Storage tab follows Tau's Bases > Inventory (a base's containers and what is in them) and the cargo hold of a vehicle (Vehicles, open row). Tau has no page of its own called Storage, so the tab gathers the two. It reads `player.storage` and `player.vehicles[].cargo` (docs/PORTAL.md item 24). Read-only. The table is about the classic page's Storage tab. The new page has no such tab: a base's containers are under Bases > Inventory and a vehicle's cargo hold under Vehicles, drawn by Tau's own page from the adapter's answers; the rows say "New page:" where it differs.

| Tau element | Portal element | Status |
| --- | --- | --- |
| Bases list: name, type, owner, map, generators, pieces, placeables, coordinates, Open | Bases (N) table: Base name, Map, Sietch, Containers, Item rows, Stacks, with Open or Open below in the first cell | Adapted (type, owner, generators, pieces, placeables and coordinates belong to the Bases tab or are not in the storage data) |
| Export for console, Back up and remove, Recycle base, Move the Reserve into storage | none | Omitted (write or export) |
| Base card with Power, Water, Inventory, Land claim, Structures | The base's Inventory card, reached from this tab or from "Open storage" on a base card of the Bases tab | Adapted |
| Inventory groups Storage, Refining, Crafting, Other, each with a count | Same four, same counts, all shown even at 0 (a group chosen while empty stays chosen and says "No containers in this group."); the group comes from the container's type through a closed table (reference constants in `portal/js/storage.js`, from Tau's lists) | Done |
| A container of a type the table does not hold | Listed under Other (Tau does not list it) | Adapted |
| Containers whose type the data omits | Listed together, no groups, no Type column, with a line saying why. The collector now carries `type`, `group` and `maxSlots` where the console reports them (issue 155), so only a dataset made before that, or a console that omits them, lands here. New page: a container with no group or known type is listed under Storage and the note says so | Gap only where the data omits it |
| Containers table: Container, Type, Items, Slots used, Open | Container, Type, Rows, Stacks, Total quantity, Open. Tau's Items column counts slots, one stack each; here a row is one item at one grade and holds several stacks, so the page says Rows, Stacks and Total quantity and never calls a row an item | Adapted |
| Slots used ("1 of 20") | Not shown, even where the data has `maxSlots`; the note says the capacity is not in this copy. New page: shown as "N of M" where the data has the capacity, else the slots used alone | Gap (classic). Done (new page) |
| "Only containers that belong to this base are listed." | Same | Done |
| Container card "Inventory: name": Slot, Item, Stack, Liquid | Item, Quantity, Stacks, Grade; Lowest durability and Augments when a row has them | Adapted |
| Slot number of each item | Not shown (on both pages; the storage rows carry no slot) | Gap |
| Liquid fill (kind, amount, capacity, state) | Not shown (on both pages; not in the data) | Gap |
| Item names from the game's catalog | The game's own display name from the generated table (docs/PORTAL.md item 25); an id the table lacks is shown as words, and the id is the hover title. New page: the words of the id (the editor's catalog is not served) | Done (classic). Adapted (new page) |
| "This container is empty." | Same; a container with no item list says "Not reported" | Done |
| A base with very many containers or items (Tau shows them all) | Folded under a summary line past 12 containers, search across container and item names, three sorts, 25 boxes and 50 item rows at a time with Show more | Adapted |
| Stack boxes, Delete, Add item, Clear this container | none | Omitted (write) |
| Vehicle list row: type, durability, fuel, location, stored tag (Tau's Vehicles page) | Vehicles (N) table: Vehicle, Type, Map, Cargo hold; Durability and fuel stay on the Vehicles tab, which links here | Adapted |
| Cargo hold line "N of M slots used", bold from 80 percent, "(full)" at the limit | Same, with "(nearly full)" for a reader | Done |
| Cargo hold volume ("at least N of M volume") | Not shown, although the data carries it (`maxVolume`, `currentVolume`, `volumeComplete`). New page: shown where both numbers are present, "at least" when a sum is incomplete | Gap (classic). Done (new page) |
| Cargo hold card: Slot, Item, Quantity, Grade | Item, Quantity, Stacks, Grade (and durability, augments) | Adapted |
| "This vehicle has no cargo hold." | Same wording for a hold with 0 slots | Done |
| "The cargo hold is empty." | Same | Done |
| Stored vehicles and "Waiting for recovery" | Not shown, although the data carries the game's state and when it was stored (`lifecycle_state`, `stored_at`). New page: the backup and recovery vehicles are in the Waiting-for-recovery list | Gap (classic). Done (new page) |
| Add item, Delete, Clear in a hold | none | Omitted (write) |
| Hide names | Base, Sietch and container names are hidden like on every tab (a container named like its type is the type) | Done |

Storage gaps and what would fill them:

| Gap | What would supply it |
| --- | --- |
| Container capacity, "slots used" (classic page) | Nothing on the data side: `maxSlots` per container is in `player.storage.bases[].containers[]` where the console reports it (the collector carries it); the classic page has to read it. The new page does |
| Slot of each item | `slot` per item row (`items.position_index`); the data has none |
| Liquid fill | a `fill` object per item or container (kind, amount, capacity), as Tau's `fill`; the data has none |
| Item names (new page) | an item catalog served to the page (the editor's own catalog is part of its program, not of the files the server sends); the classic page already has the generated name table |
| Item pictures | none are shown in Tau's Storage either; `art/items` pictures could join through the same closed-table method |
| Cargo volume (classic page) | Nothing on the data side: `maxVolume`, `currentVolume` and `volumeComplete` are in `player.vehicles[].cargo`; the classic page has to read them. The new page does |
| Stored vehicles (classic page) | Nothing on the data side: `lifecycle_state` and `stored_at` are in `player.vehicles[]`; the classic page has to draw a Waiting-for-recovery list. The new page does |
| Container group | The collector carries `group` and `type` where the console reports them; a dataset made before that has neither |

The tab says "At least N" when the list was cut. The hosted build refuses any key ending in `id`: the local build's cargo rows still use `templateId`, `qualityLevel` and `stackCount`, which the classic page reads too; the hosted build renames the cargo rows' `templateId` to `item` (`rename_cargo_items`; the other cargo keys keep the console's names, which the page reads either way) and writes the storage rows with `item`, `quality` and `stacks` (`storage_view`). The storage rows carry no id of any kind (the hosted rule forbids keys ending in `id`), so nothing here can join a container to a placeable or an item to a row of the save.
