# Portal and Tau: Landsraad, Skills and Specializations

The portal's Landsraad, Skills and Specializations tabs follow the same pages in Tau (the editor), as far as read-only hosted data allows.
This page is the element matrix and the gap list for issue 63 (parity pass 2). The portal stays read-only and shows the signed-in player only: nothing here writes to the game, Tau's write controls are left out, and nothing here names another player.

Status words: **Done** (same element, same wording), **Adapted** (same job, different form because the data or the read-only rule differs), **Gap** (Tau shows it, the hosted data cannot; the supplier is named), **Omitted** (a write control, or another player's data, left out on purpose).

## Read-only and player only

- No write control and no write route on these tabs. `portal/tests/hygiene.test.mjs` reads the three views' source and fails on a write word (set, fill, grant, restore, reset, max, pay) used as a control label or a `fetch` with a method, and `tests/test_portal_page.py` drives the tabs and fails on any request that is not a GET of the page's own files and pictures.
- Nothing about other players: the Landsraad "top contributors" lists are other players, so they are left out (the banner says so). Other characters of the signed-in player are shown (the character switch). Server-wide Landsraad state (the 25 houses, who took them, the decree, the term) stays.
- A figure the data does not carry says "Not reported", never 0.
- Vehicle names are the game's, never a blueprint key: `BP_ContainerVehicle` shows as "Carrier Ornithopter Cargo Container" (the game's item table, via `vehicleKind` and `vehicleLabel` in `portal/js/rules.js`; fix in PR 105).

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
| Decree pool | Row says "Not in this copy" | Gap |
| Earlier terms | Row says "Not in this copy" | Gap |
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
| List columns Location and Not collected | none | Gap |
| List columns Choose and Actions, card write buttons | none | Omitted (write) |
| Tier box states collected / waiting | Not shown | Gap |
| "Wavering" pledge | Not shown; "Undecided" instead | Gap |
| House intelligence (tiers, progress, next tier) | Same, plus a link to the line on the Specializations tab | Done |
| House location on the map, peek map | none | Gap |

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
| Points column, skill pictures, game skill names | Names made from the skill id, no pictures | Gap |

## Specializations

| Tau element | Portal element | Status |
| --- | --- | --- |
| Command header: specializations completed, keystones | Same, shown only when every line is reported | Done |
| Header emblem | none | Gap (decoration only) |
| Five lanes in order Crafting, Gathering, Exploration, Combat, Sabotage, with state words and lane icons | Same, lane icons at Tau's size | Done |
| Dossier: level, mastery text, XP, bar, "XP to cap" | Same; the 44,182 cap is a fixed reference value, Tau reads it from the server | Done |
| Skill points line in the hero | Not repeated here; the figures are on the Skills tab, as in Tau | Done |
| XP to next level | none | Gap |
| Keystone bar and names | Bar and counts, no names | Gap |
| Level scale | Same | Done |
| Associated houses · line | Buttons, in alphabetical order as Tau lists them, that open that house on the Landsraad tab | Done |
| Specialization operations (grant, set level) | none | Omitted (write) |

## Gaps and what would fill them

| Gap | Supplier |
| --- | --- |
| Faction crest pictures | A `faction` picture set; the Console's picture maps do not carry one yet. Add it to `portal/js/art.js` if the Console ships one |
| Collected / waiting tiers | The save's `landsraad_house_rewards` rows, or the Console per-player Landsraad route (fork PR 1492) |
| Wavering | Per-faction progress per house, from the same route |
| Decree pool, earlier terms | The Console Landsraad decree list, or the save's `landsraad_decrees` rows; the feed has the active and elected decree only |
| House location, group by region | A house location data source (a map position per house) |
| School of a skill | `GET /api/admin/skill-modules` category, joined by module id in `tools/console_api.py portal_player`, then `school` added to ALLOW. The page already uses a `school` field when the data has one |
| Skill trees, "pts to max", Points column, game skill names, skill pictures | The game's skill catalog and the cost per rank |
| XP to next level | The game's level table |
| Keystone names | A keystone catalog; the Console gives counts only |
| Header emblem | Game art, if wanted |

What this pass added to the data path: the collector reads `skill_points_spent` per module from the Console `/specs` call and sends `pointsSpent` per skill and `spentSkillPoints` in total (no key ends in `id`, so the hosted build's allow-list accepts them); both are added to ALLOW in `tools/build_portal.py`.

## Reference tables in the portal

These are reference constants, not fields of the feed: the XP cap (44,182) and the top level (100), and closed tables in `portal/js/reference.js`, each labelled where it is used: the five line names in Tau's order, the line each house raises (the public community tracker's table, as Tau uses it), and the decree names and effect lines (from the game's decree table through Tau). The school icons are the Console's own pictures. See `THIRD_PARTY_NOTICES.md`.
