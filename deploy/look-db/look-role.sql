-- NOT APPLIED ANYWHERE. For the operator, reviewed first, run once as the database owner on the game database.
-- Creates one function that returns a character's look settings and a login role that may call it and do nothing else.
-- The function is the allow-list: whatever it does not select cannot reach the collector. See tools/look_reader.py and docs/HOSTED-PORTAL-DEPLOYMENT.md (8.11).
-- Replace CHANGE_ME with a long random password before running; keep it only in the collector's password file (mode 0600).
begin;
create schema if not exists portal_look;

create or replace function portal_look.look_of(acct bigint) returns jsonb
language sql stable security definer
set search_path = pg_catalog, pg_temp
as $fn$
select jsonb_build_object(
  'helmetShown', (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bShowHelmet')::boolean
                  from dune.actors a where a.owner_account_id = acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
  'eyesOfIbad',  (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bEyesOfIbadVisible')::boolean
                  from dune.actors a where a.owner_account_id = acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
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
      where a.owner_account_id = acct and a.class like '%.BP_DunePlayerCharacter_C' and i.inventory_type in (1, 15)), '[]'::jsonb)
)
$fn$;

revoke all on function portal_look.look_of(bigint) from public;

do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'portal_look_reader') then
    create role portal_look_reader login password 'CHANGE_ME' nosuperuser nocreatedb nocreaterole noinherit connection limit 2;
  end if;
end $$;
alter role portal_look_reader set default_transaction_read_only = on;
alter role portal_look_reader set statement_timeout = '5s';
revoke all on schema public from portal_look_reader;
revoke all on schema dune from portal_look_reader;
grant usage on schema portal_look to portal_look_reader;
grant execute on function portal_look.look_of(bigint) to portal_look_reader;
commit;

-- The server must also accept the collector's host for this role only, over TLS: in pg_hba.conf one line such as
--   hostssl dune portal_look_reader <collector address>/32 scram-sha-256
-- and nothing else for that role. Not part of this file: the operator decides.
-- To remove it all: drop function portal_look.look_of(bigint); drop schema portal_look; drop role portal_look_reader;
