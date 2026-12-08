-- The one query the collector's look reader may run (tools/look_reader.py). It returns a character's appearance settings as one JSON
-- value: whether the hood/helmet is shown, whether Eyes of Ibad is on, and for each WORN (inventory_type 1) and HOTBAR (15) item its
-- template key, slot, applied armor variant and swatch. Nothing else: no name, no id, no position, no backpack, no stack.
-- The account number is the only input. Run it as a plain SELECT to test it; the function below wraps the same query.
select jsonb_build_object(
  'helmetShown', (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bShowHelmet')::boolean
                  from dune.actors a where a.owner_account_id = :acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
  'eyesOfIbad',  (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bEyesOfIbadVisible')::boolean
                  from dune.actors a where a.owner_account_id = :acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
  'items', coalesce((
      select jsonb_agg(jsonb_build_object(
               'item', t.template_id,
               'kind', case i.inventory_type when 1 then 'worn' else 'hotbar' end,
               'slot', t.position_index,
               'variant', t.stats::jsonb->'FCustomizationStats'->1->>'VariantId',
               'swatch',  t.stats::jsonb->'FCustomizationStats'->1->>'SwatchId')
             order by i.inventory_type, t.position_index)
      from dune.items t
      join dune.inventories i on i.id = t.inventory_id
      join dune.actors a on a.id = i.actor_id
      where a.owner_account_id = :acct and a.class like '%.BP_DunePlayerCharacter_C' and i.inventory_type in (1, 15)), '[]'::jsonb)
)::text;
