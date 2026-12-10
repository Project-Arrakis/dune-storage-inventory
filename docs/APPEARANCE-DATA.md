# Character appearance data: where the game stores it, how to query it, and whether the Console API gives it

Found by live before/after tests on a test character (2026-12-08): one setting changed in the game at a time, then every actor, inventory and item row of that account read (SELECT only) and compared. Method at the end. Version of the Console read for the API answer: the self-hosted Console source in use on the test server (package 0.1.0 of the API folder, the inventory route family of v1.4.x).

## What is stored, and where

All of it is in the game's Postgres database, schema `dune`.

| Setting | Stored? | Table and key | Value |
|---|---|---|---|
| Hood / helmet toggle (the "Helmet" switch on the inventory screen) | **Yes** | `dune.actors.properties` of the player pawn (class ends `.BP_DunePlayerCharacter_C`), at `BP_DunePlayerCharacter_C` -> `m_bShowHelmet` | `true` (hood/helmet shown) or `false` (hidden). Changed within minutes of the toggle, no logout needed. |
| Eyes of Ibad on/off | **Yes** | same object, `m_bEyesOfIbadVisible` (`m_EyesOfIbadValue` was 1.0 and did not change) | `true` / `false`. Changed within minutes. |
| Applied armor look (transmog, the "variant") | **Yes** | `dune.items.stats` -> `FCustomizationStats` -> element `1` -> `VariantId`, on worn items (`dune.inventories.inventory_type = 1`) and hotbar items (`15`) | text key such as `MTX_Atre_CaladanTrenchcoat_Top`. Absent (`{}`) when none is applied. The item's `template_id` does not change, so the stored variant is the look, not the stats item. |
| Swatch (dye) | **Yes** | same pair, `SwatchId` | text key such as `StillSCharDyepackWydras`. Changed on every dyed piece together. |
| Which weapon is drawn | **No** | nothing | Drawing a sword changed no row (two snapshots, one taken while it was visibly drawn). `WeaponActorComponent` holds only `m_FavoriteWeaponItemDatabaseId` (empty), and `FWeaponItemStats` holds only ammo. No weapon actor exists in `dune.actors`. A viewer can only offer a choice among the hotbar weapons. |
| Face, body, skin, hair, eye colour | **Not found** | not in any actor, item or column of this database | Probably held by the game's own service or only in the client. Open question. |

Whose row: the pawn is the `dune.actors` row with `owner_account_id = <account>` whose class ends `.BP_DunePlayerCharacter_C`. The account number is `dune.player_state.account_id`; the character's name is the plain-text `dune.player_state.character_name` (the `encrypted_*` table is separate and not used by the Console).

Every player pawn has the same ten keys under `BP_DunePlayerCharacter_C` (`m_bShowHelmet`, `m_bEyesOfIbadVisible`, `m_EyesOfIbadValue`, `m_bIsDriving`, `m_bHeatstroke`, `m_CurrentVehicleId`, `m_CurrentVehicleSeatName`, `m_bSeenTreasureTutorial`, `m_bCharacterHasBeenFinalized`, `m_QuarantinedPlayerRewards`): nothing about a drawn weapon or a hood other than `m_bShowHelmet`.

## How to query them

The query the portal uses is `deploy/look-db/look_of.sql` (parameters `:acct`, the account number, and `:actor`, the character's actor number: a row counts only when it belongs to both). Run it as a plain read-only SELECT with psql:

    psql -X -A -t -v acct=<account number> -v actor=<actor number> -f deploy/look-db/look_of.sql

It returns one JSON value: `helmetShown`, `eyesOfIbad`, and `items` (each worn and hotbar item: `item`, `kind` worn or hotbar, `slot`, `variant`, `swatch`). The same rows by hand:

    select (a.properties->'BP_DunePlayerCharacter_C'->>'m_bShowHelmet')::boolean as hood_shown,
           (a.properties->'BP_DunePlayerCharacter_C'->>'m_bEyesOfIbadVisible')::boolean as eyes_of_ibad
      from dune.actors a where a.id = <actor> and a.owner_account_id = <account> and a.class like '%.BP_DunePlayerCharacter_C';

    select i.inventory_type, t.position_index, t.template_id,
           t.stats->'FCustomizationStats'->1->>'VariantId' as variant,
           t.stats->'FCustomizationStats'->1->>'SwatchId'  as swatch
      from dune.items t join dune.inventories i on i.id = t.inventory_id join dune.actors a on a.id = i.actor_id
     where a.id = <actor> and a.owner_account_id = <account> and a.class like '%.BP_DunePlayerCharacter_C' and i.inventory_type in (1, 15)
     order by i.inventory_type, t.position_index;

`FCustomizationStats` is a two-element JSON array (`[[], {"SwatchId": ..., "VariantId": ...}]`); the values are in element 1.

## Is it in the Console API? No.

- The Console's inventory routes (`GET /api/players/{id}/inventory`) do read `items.stats` in their SQL but drop it before answering: the row builder keeps only the item's template, stack, quality, slot, container type, durability and the augment ids it extracts from the stats. `FCustomizationStats` (variant and swatch) never leaves the Console.
- No route reads the pawn's properties, so the hood and Eyes of Ibad flags are not in any answer. The API also has no field for a drawn weapon, because the game does not store one.
- So the Appearance tab cannot get these from the Console as it stands. Two ways exist: change the Console to return them (a new field on the inventory rows plus a read of the two pawn flags; the Console is the upstream Dune Docker project, so this would be a private fork change only), or read them from the database directly. **Decision (operator, 2026-12-08): the collector reads them from the database itself**, through one function and a login that can only call it. See `tools/look_reader.py`, `deploy/look-db/` and `docs/HOSTED-PORTAL-DEPLOYMENT.md` section 8.11. Until the operator applies that, the tab shows these facts as "Not reported", as before.

## Other cosmetic data in the same database (seen in real data, not live-tested)

| What | Where | Notes |
|---|---|---|
| Owned customization unlocks (owned, not applied) | `dune.actors.properties` of the pawn -> `CustomizationLibraryActorComponent` -> `m_UnlockedCustomizationSerializableList` -> `m_UnlockedCustomizationIds`, an array of `{"m_CustomizationId": "<id>"}` | Present on every pawn. This is what the Console's `customizations` route reads. |
| Vehicle paint / look | the vehicle actor's `m_CustomizationId` (text, `"None"` or an id such as a water-shippers light ornithopter or buggy-nomad look) under the vehicle class's component key in `dune.actors.properties`; `backup_vehicles.customization_id` and `recovered_vehicles.customization_id` for stored vehicles | Vehicle ownership is not `owner_account_id` (null for vehicles): it is `permission_actor` / `permission_actor_rank` rank 1. |
| Vehicle part dye | `dune.vehicle_modules.stats` -> `FCustomizationStats` -> element 1 -> `SwatchId` | `{}` when none. |
| Base and building cosmetics | every placeable actor: `m_CurrentSwatchCustomization` (text, `"None"` or a dye pack id) and `m_SandBuildUpColor` (a number, the sand build-up tint) | Ownership goes through the base and permission tables. |
| Emotes | item stats `FEmoteItemStats` (`EmoteEventTag`, `EmoteOptionalOverrideTags`); inventory types 14 and 27 are the emote and cosmetic containers the Console leaves out of its inventory route | Contents not read. |

Not found: title, emblem, banner (no column or key of those names anywhere); guild or house colors and emblem (`dune.guilds` has id, name, description, faction, creator and two edited-by columns only); face, body type, skin, hair, eye colour (no column, and no key of such a name in any actor; the pawn has exactly ten own keys and eight components). This was a search of names across every table, every non-placeable actor's JSON at any depth and every `items.stats` group; a value hidden under an unrelated name would not show up, and blob values were not read.

## What is verified and what is not

Verified live, one change at a time: hood/helmet, Eyes of Ibad, applied variant on five worn pieces, swatch on five worn pieces. Verified absent: drawn weapon. Not verified: that the face/body data exists anywhere server-side; the same results on other players (all 108 pawns on the test server have the same ten pawn keys, and the worn-item stats carry `FCustomizationStats` for 100 of 100 players with worn gear).

## Method (so it can be repeated)

Read-only SELECTs of every `dune.actors` row owned by the account, the inventories of those actors, and their items; save as JSON; change one setting in the game; read again; diff the two files path by path. Login effects (hydration, cold, Landsraad timestamps, recipe-name case) are noise and are ignored. The settings were saved to the database within a few minutes on their own. The probe scripts are private to the operator.
