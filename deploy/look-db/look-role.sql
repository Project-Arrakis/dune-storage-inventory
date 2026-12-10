-- NOT APPLIED ANYWHERE. For the operator: read it, decide, then run it ONCE on the game database as a superuser (the game's own
-- database login; the function is handed to a role of its own below, so the superuser is not the one that reads at run time).
--
-- What it makes:
--   portal_look_owner   NOLOGIN. Owns the function. Holds column-level SELECT on exactly the columns the query reads, nothing else.
--   portal_look.look_of(acct, actor)   SECURITY DEFINER. The allow-list: it returns only the hood flag, the Eyes of Ibad flag and each
--                       worn or hotbar item's key, slot, variant and swatch, for ONE character (that actor, owned by that account).
--   portal_look_reader  The collector's login. EXECUTE on that one function. No password in this file (see step 3 below).
-- The file stops (rolls back) if any of this is not true at the end: neither role is privileged, neither holds any table privilege,
-- the reader cannot use the game schema, create anything, or make temporary tables. See docs/HOSTED-PORTAL-DEPLOYMENT.md (8.11).
--
-- Honest limits. A login role is never "function only": whatever PUBLIC holds, the reader holds too. By default that is: reading the system
-- catalogs (including the source text of every function), CONNECT to the database and TEMP, LISTEN/NOTIFY, and EXECUTE on any function
-- granted to PUBLIC. The checks below name what they refuse; step 4 is the operator's decision about PUBLIC. "Read only" is not a promise
-- of the role's settings (a role may switch its own default off): it is the absence of any table privilege that stops a write.
begin;

-- 1. The owner of the function. Not a login, not privileged. Column-level SELECT only: it cannot read a column the query does not name.
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'portal_look_owner') then
    create role portal_look_owner nologin;
  end if;
end $$;
alter role portal_look_owner nologin nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
grant usage on schema dune to portal_look_owner;
grant select (id, owner_account_id, class, properties) on dune.actors to portal_look_owner;
grant select (id, actor_id, inventory_type) on dune.inventories to portal_look_owner;
grant select (inventory_id, template_id, position_index, stats) on dune.items to portal_look_owner;

-- 2. The function. Every object is schema-qualified and the search path is pinned. For an account that is not a plain login (a superuser or
-- other privileged role reading through it) it returns null, which the reader refuses: a misconfigured collector gets nothing.
create schema if not exists portal_look;
revoke all on schema portal_look from public;
grant create on schema portal_look to portal_look_owner;  -- only to hand the function over; taken back below

create or replace function portal_look.look_of(acct bigint, actor bigint) returns jsonb
language sql stable security definer
set search_path = pg_catalog, pg_temp
as $fn$
select case
  when exists (select 1 from pg_catalog.pg_roles r where r.rolname = session_user
               and (r.rolsuper or r.rolcreaterole or r.rolcreatedb or r.rolreplication or r.rolbypassrls)) then null
  else (
select jsonb_build_object(
  'helmetShown', (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bShowHelmet')::boolean
                  from dune.actors a where a.id = look_of.actor and a.owner_account_id = look_of.acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
  'eyesOfIbad',  (select (a.properties::jsonb->'BP_DunePlayerCharacter_C'->>'m_bEyesOfIbadVisible')::boolean
                  from dune.actors a where a.id = look_of.actor and a.owner_account_id = look_of.acct and a.class like '%.BP_DunePlayerCharacter_C' limit 1),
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
      where a.id = look_of.actor and a.owner_account_id = look_of.acct and a.class like '%.BP_DunePlayerCharacter_C' and i.inventory_type in (1, 15)), '[]'::jsonb)
)
  ) end
$fn$;

alter function portal_look.look_of(bigint, bigint) owner to portal_look_owner;
revoke create on schema portal_look from portal_look_owner;
revoke all on function portal_look.look_of(bigint, bigint) from public;

-- 3. The collector's login. No password here: a password in a file lands in the server log (log_statement) and in shell history.
-- After this file has run, set it once, interactively:  \password portal_look_reader
-- (the server's password_encryption must be scram-sha-256: check with  show password_encryption;)
do $$ begin
  if not exists (select 1 from pg_roles where rolname = 'portal_look_reader') then
    create role portal_look_reader login;
  end if;
end $$;
alter role portal_look_reader login nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls connection limit 2;
alter role portal_look_reader set default_transaction_read_only = on;
alter role portal_look_reader set statement_timeout = '5s';
alter role portal_look_reader set idle_in_transaction_session_timeout = '5s';
alter role portal_look_reader set search_path = pg_catalog;
alter role portal_look_reader set temp_file_limit = '16MB';
grant usage on schema portal_look to portal_look_reader;
grant execute on function portal_look.look_of(bigint, bigint) to portal_look_reader;

-- 4. What PUBLIC holds. These two are the operator's decision (they change the database for every login role, not only this one; the game's
-- own login is a superuser and is not affected). The checks below REFUSE to finish while the reader can still use them, so run them first
-- (uncomment, or run by hand) or accept that this file stops here:
--   revoke temporary on database dune from public;
--   revoke create on schema public from public;     -- already so on PostgreSQL 15 and later
-- RECOMMENDED as well: the large-object functions. Every login may run them and they STORE data in the database (so "read only" is not true
-- of this role until they are revoked). The game's own login is a superuser and keeps them. Check the names with \df pg_catalog.lo*, then:
--   revoke execute on function pg_catalog.lo_creat(integer), pg_catalog.lo_create(oid), pg_catalog.lo_from_bytea(oid, bytea),
--     pg_catalog.lo_put(oid, bigint, bytea), pg_catalog.lowrite(integer, bytea), pg_catalog.lo_unlink(oid) from public;
-- Advisory locks (pg_advisory_lock and the like) cannot be revoked this way without changing what other logins may do. A lock lasts until its
-- session ends, so the role's connection limit of 2 is what bounds them; a lock held by this login shows in pg_locks.
-- Anything else the checks name is the operator's to settle the same way. Before you run the file, look at what PUBLIC already holds in the game
-- database (\dp public.*, \df+ public.*, \ddp): a view readable by PUBLIC (for example pg_stat_statements), a PUBLIC-executable definer function from
-- an extension, or a default privilege (pg_default_acl, for tables or sequences, in the game schema or in all schemas) that names PUBLIC, the reader or the
-- owner make the file stop, safely, and are yours to settle. NOT checked: a default privilege for functions or types, and anything a later change
-- of PUBLIC's grants does after the file has run: that is why it is run again after every update.

-- 5. The checks. The file rolls back (nothing is kept) if any is true.
do $$
declare
  who text;
  bad text;
  privs text := 'select, insert, update, delete, truncate, references, trigger'
                || case when current_setting('server_version_num')::int >= 170000 then ', maintain' else '' end;  -- MAINTAIN exists from PostgreSQL 17
begin
  foreach who in array array['portal_look_reader', 'portal_look_owner'] loop
    select string_agg(distinct format('%I.%I', n.nspname, c.relname), ', ') into bad
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_toast%' and n.nspname not like 'pg\_temp%'
       and c.relkind in ('r', 'v', 'm', 'p', 'f')
       and has_table_privilege(who, c.oid, privs);
    if bad is not null then
      raise exception 'role % holds a table-level privilege on: %', who, left(bad, 300);
    end if;
    select string_agg(distinct format('%I.%I', n.nspname, c.relname), ', ') into bad
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
     where n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_toast%' and n.nspname not like 'pg\_temp%'
       and case when c.relkind = 'S' then has_sequence_privilege(who, c.oid, 'usage, select, update') else false end;  -- (the planner may test in any order)
    if bad is not null then
      raise exception 'role % holds a privilege on sequence(s): %', who, left(bad, 300);
    end if;
    if has_database_privilege(who, current_database(), 'temporary') then
      raise exception 'role % can create temporary tables (PUBLIC holds TEMP): see step 4', who;
    end if;
    if has_database_privilege(who, current_database(), 'create') then
      raise exception 'role % can create schemas in this database (it holds CREATE on the database, itself or through PUBLIC): see step 4', who;
    end if;
    select string_agg(n.nspname, ', ') into bad from pg_namespace n
     where n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_toast%' and n.nspname not like 'pg\_temp%'
       and has_schema_privilege(who, n.oid, 'create');
    if bad is not null then
      raise exception 'role % can create objects in schema(s): % (step 4)', who, bad;
    end if;
  end loop;
  if has_schema_privilege('portal_look_reader', 'dune', 'usage') then
    raise exception 'portal_look_reader can use the game schema: PUBLIC holds a grant on it';
  end if;
  -- a default privilege that would hand a table or sequence made LATER (a game update) to PUBLIC, the reader or the owner: in the game schema, or for
  -- every schema (a default ACL names the role that creates the objects, so any creator counts)
  select string_agg(distinct format('%s %s in %s', d.defaclobjtype, case a.grantee when 0 then 'PUBLIC' else a.grantee::regrole::text end,
                                    case d.defaclnamespace when 0 then 'all schemas' else d.defaclnamespace::regnamespace::text end), ', ') into bad
    from pg_default_acl d, aclexplode(d.defaclacl) a
   where d.defaclobjtype in ('r', 'S')
     and (d.defaclnamespace = 0 or d.defaclnamespace = 'dune'::regnamespace)
     and a.grantee in (0, 'portal_look_reader'::regrole, 'portal_look_owner'::regrole);
  if bad is not null then
    raise exception 'a default privilege would give tables or sequences made later to PUBLIC, the reader or the owner: % (see pg_default_acl)', left(bad, 300);
  end if;
  -- the reader holds no column-level privilege either (the owner's, which the query needs, are the point of this file)
  select string_agg(distinct format('%I.%I', n.nspname, c.relname), ', ') into bad
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
   where n.nspname not in ('pg_catalog', 'information_schema') and n.nspname not like 'pg\_toast%' and n.nspname not like 'pg\_temp%'
     and case when c.relkind in ('r', 'v', 'm', 'p', 'f') then has_any_column_privilege('portal_look_reader', c.oid, 'select, insert, update, references') else false end;
  if bad is not null then
    raise exception 'portal_look_reader holds a column-level privilege on: %', left(bad, 300);
  end if;
  -- Role MEMBERSHIP is not an inherited right (both roles are NOINHERIT), so the checks above cannot see it: a member can SET ROLE to
  -- any role it belongs to (pg_read_all_data, pg_read_server_files, pg_execute_server_program ...), and whoever belongs to the owner
  -- can use its column reads. Neither role belongs to any role, and no login that is not a superuser belongs to either of them.
  if exists (select 1 from pg_auth_members m
              where m.member in ('portal_look_reader'::regrole, 'portal_look_owner'::regrole)
                 or (m.roleid in ('portal_look_reader'::regrole, 'portal_look_owner'::regrole)
                     and not exists (select 1 from pg_roles r where r.oid = m.member and r.rolsuper))) then
    raise exception 'portal_look_reader or portal_look_owner is a member of a role, or has a member that is not a superuser: see pg_auth_members';
  end if;
  if not exists (select 1 from pg_proc p where p.pronamespace = 'portal_look'::regnamespace and p.proname = 'look_of'
                    and p.prosecdef and p.proowner = 'portal_look_owner'::regrole) then
    raise exception 'portal_look.look_of is missing, not security definer, or not owned by portal_look_owner';
  end if;
  if not has_function_privilege('portal_look_reader', 'portal_look.look_of(bigint, bigint)', 'execute')
     or has_function_privilege('public', 'portal_look.look_of(bigint, bigint)', 'execute') then
    raise exception 'EXECUTE on portal_look.look_of is not exactly the reader''s';
  end if;
  -- a SECURITY DEFINER function the reader can run runs with its owner's rights (often a superuser's): never acceptable
  select string_agg(distinct format('%I.%I', n.nspname, p.proname), ', ') into bad
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
   where n.nspname not in ('pg_catalog', 'information_schema', 'portal_look') and n.nspname not like 'pg\_toast%' and p.prosecdef
     and has_schema_privilege('portal_look_reader', n.oid, 'usage') and has_function_privilege('portal_look_reader', p.oid, 'execute');
  if bad is not null then
    raise exception 'portal_look_reader can run SECURITY DEFINER function(s): % (granted to PUBLIC)', left(bad, 300);
  end if;
  select string_agg(distinct format('%I.%I', n.nspname, p.proname), ', ') into bad
    from pg_proc p join pg_namespace n on n.oid = p.pronamespace
   where n.nspname not in ('pg_catalog', 'information_schema', 'portal_look') and n.nspname not like 'pg\_toast%'
     and has_schema_privilege('portal_look_reader', n.oid, 'usage') and has_function_privilege('portal_look_reader', p.oid, 'execute');
  if bad is not null then
    raise warning 'portal_look_reader can still run these functions (granted to PUBLIC): %; settle each on purpose', left(bad, 300);
  end if;
  raise notice 'checks passed. Now set the password:  \password portal_look_reader';
end $$;
commit;

-- 6. The server must accept the collector's host for this role only, and only over TLS. In pg_hba.conf, ABOVE any broader line such as
-- "host all all all scram-sha-256" (the first line that matches wins), exactly these five lines in this order:
--   local      all     portal_look_reader                              reject
--   hostnossl  all     portal_look_reader  all                      reject
--   hostssl    dune    portal_look_reader  <collector address>/32   scram-sha-256
--   host       all     portal_look_reader  all                      reject
--   host       all     all                 <collector address>/32   reject
-- (the fifth: from the collector's host nobody else may try a login, the game's superuser one included, whatever broad line comes after it.
-- SKIP THE FIFTH if anything else connects to the database from the collector's address (the Console or a game server on the same host, or behind the same
-- NAT address): their logins would be refused after the reload. Look first, as a superuser:  select distinct client_addr from pg_stat_activity;  )
-- Before you reload: select * from pg_hba_file_rules where error is not null;   must return no row (a mistake is ignored by a reload, and stops
-- the server at its next restart). Then reload, never restart.
-- The server needs a TLS certificate the collector can verify (its CA file is the collector's sslrootcert). Not part of this file: the operator decides.
-- Firewall: ADD the collector's address (/32) to what the database port already allows, and remove nothing: the game servers and the Console
-- connect to it too. The pg_hba lines above cover only this role, and the port is also the way to the game's own (superuser) login. If the server runs in a container whose network translates the client's address, the /32 never matches and
-- widening it to the container network's gateway lets every host behind it in: fix the path (publish the port on the collector's network only),
-- do not widen the line. Turning ssl on with a key file the server cannot use stops PostgreSQL at its next START: use reload, then read the log.
--
-- THE CHECKS ABOVE RUN ONCE. Run this file again after every game update or restore (it is safe to repeat): a new grant, a new function in a
-- schema the role can use, or a restored database without the two roles is only noticed that way.
-- BACKUPS: pg_dump of this database now carries objects owned by and granted to two roles that live outside the dump, and a restore that stops
-- at the first error (psql ON_ERROR_STOP, pg_restore --exit-on-error or -1) onto a fresh server fails without them. The recipe: on the new server
-- create the two roles first (create role portal_look_owner nologin; create role portal_look_reader login;), restore the dump, run this file
-- again, set the password again with \password. A pg_dumpall --globals-only copy is an alternative with caveats: it holds every role's password
-- hash, the superuser's included (keep it mode 0600 and treat it as a secret), and replaying it resets every role's password and attributes
-- and stops at CREATE ROLE postgres under ON_ERROR_STOP.
--
-- 7. After applying, as portal_look_reader each of these must be REFUSED, and only the first must work:
--   select portal_look.look_of(<account>, <actor>);        works
--   select 1 from dune.actors limit 1;                      permission denied for schema dune
--   create temp table t(x int);                             permission denied to create temporary tables
--   select 1 from public.<any table>;                       permission denied (or no such table)
--   connect to another database, and connect without TLS    refused by the server
--   show temp_file_limit;                                   16MB
-- and, as a superuser:  select * from pg_auth_members where member in ('portal_look_reader'::regrole, 'portal_look_owner'::regrole)
--                          or roleid in ('portal_look_reader'::regrole, 'portal_look_owner'::regrole);   (no row except a superuser's)
--
-- To remove it all (in this order):
--   drop function portal_look.look_of(bigint, bigint); drop schema portal_look;
--   drop owned by portal_look_reader; drop role portal_look_reader; drop owned by portal_look_owner; drop role portal_look_owner;
