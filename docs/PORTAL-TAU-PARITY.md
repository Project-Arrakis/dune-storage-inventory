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
