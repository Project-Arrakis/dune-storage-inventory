"""The look reader (tools/look_reader.py): the one allow-listed read of hood, Eyes of Ibad, armor variant and swatch from the game database, the
files the operator applies (deploy/look-db/), the way portal_player and the Appearance answer use it, and the collector's start-up check.
Most tests use a stand-in for the child process. One test (RoleOnPostgres) runs the operator's SQL file against a real, throw-away PostgreSQL on a
Unix socket when this machine has one it may start; it is skipped, never failed, when it has not."""
import glob, json, os, re, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import appearance, build_hosted, console_api, hosted_collector, look_reader  # noqa: E402
from test_hosted_appearance import put_inventory  # noqa: E402
from test_hosted_collector import Rig, SID_A  # noqa: E402
from test_hosted_pilot import Browser, Env, STEAM_A, STEAM_B  # noqa: E402
import test_appearance as ta  # noqa: E402  (its dates only)

NOW = 1_800_000_000.0
ANSWER = {"helmetShown": False, "eyesOfIbad": True, "items": [
    {"item": "Light_Helmet", "kind": "worn", "slot": 0, "variant": "B1C3_Helmet_Sabotage", "swatch": "StillSCharDyepackWydras"},
    {"item": "Light_Top", "kind": "worn", "slot": 1, "variant": "MTX_Atre_Top", "swatch": "Sardaukar Global"},
    {"item": "PortableLight", "kind": "worn", "slot": 6, "variant": None, "swatch": None},
    {"item": "Sword_A", "kind": "hotbar", "slot": 0, "variant": "SardaukarCaptain_Sword", "swatch": "Sardaukar Global"},
]}
PLATFORM_ID = "7656119" + "0000000411"  # the shape of a 17-digit platform id, built so that no such number is written out here
USED_COLUMNS = {"actors": {"id", "owner_account_id", "class", "properties"}, "inventories": {"id", "actor_id", "inventory_type"},
                "items": {"inventory_id", "template_id", "position_index", "stats"}}


def sql(name):
    with open(os.path.join(ROOT, "deploy", "look-db", name), encoding="utf-8") as f:
        return f.read()


def squash(text):
    return re.sub(r"\s+", " ", text).strip()


def query_body(role):
    """The query inside the function of look-role.sql: the text between `else (` and its closing `)`, white space made single."""
    return squash(role[role.index("else (") + len("else ("):role.index("  ) end")])


class Done:
    def __init__(self, out, code=0):
        self.stdout, self.returncode = out if isinstance(out, bytes) else json.dumps(out).encode(), code


class Files(unittest.TestCase):
    def test_the_reader_runs_one_function_call_and_nothing_else(self):
        self.assertEqual(look_reader.QUERY, "select portal_look.look_of(:acct, :actor)::text;\n")

    def test_the_function_the_operator_applies_holds_the_tested_query_word_for_word(self):
        plain = re.sub(r"^--.*\n", "", sql("look_of.sql"), flags=re.M).strip().rstrip(";").replace("::text", "")
        plain = plain.replace(":acct", "look_of.acct").replace(":actor", "look_of.actor")
        self.assertEqual(squash(plain), query_body(sql("look-role.sql")))

    def test_the_file_is_marked_not_applied_and_sets_no_password(self):
        role = sql("look-role.sql")
        self.assertIn("NOT APPLIED ANYWHERE", role.splitlines()[0])
        self.assertNotIn("CHANGE_ME", role)
        self.assertNotRegex(role, r"(?i)password\s+'")  # a literal password would reach the server log under log_statement
        self.assertIn("\\password portal_look_reader", role)

    def test_the_function_is_a_definer_owned_by_a_role_of_its_own_with_a_pinned_search_path(self):
        role = sql("look-role.sql")
        for needle in ("language sql stable security definer", "set search_path = pg_catalog, pg_temp", "owner to portal_look_owner",
                       "create role portal_look_owner nologin", "revoke all on function portal_look.look_of(bigint, bigint) from public",
                       "revoke create on schema portal_look from portal_look_owner"):
            self.assertIn(needle, role)
        self.assertNotIn("grant create on schema portal_look to portal_look_reader", role)

    def test_a_privileged_caller_gets_nothing(self):
        role = sql("look-role.sql")
        self.assertIn("session_user", role)
        for attribute in ("rolsuper", "rolcreaterole", "rolcreatedb", "rolreplication", "rolbypassrls"):
            self.assertIn(attribute, role)
        self.assertTrue(query_body(role).startswith("select jsonb_build_object("))

    def test_the_reader_login_is_narrow_and_its_settings_are_pinned(self):
        role = sql("look-role.sql")
        for needle in ("login nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls connection limit 2",
                       "set default_transaction_read_only = on", "set statement_timeout = '5s'", "set idle_in_transaction_session_timeout = '5s'",
                       "set search_path = pg_catalog", "set temp_file_limit = '16MB'", "grant usage on schema portal_look to portal_look_reader",
                       "grant execute on function portal_look.look_of(bigint, bigint) to portal_look_reader"):
            self.assertIn(needle, role)

    def test_every_grant_is_listed_here_and_the_owner_reads_only_the_columns_the_query_uses(self):
        role = sql("look-role.sql")
        columns, others = {}, set()
        for grant in (squash(g) for g in re.findall(r"(?im)^grant [^;]*;", role)):
            m = re.fullmatch(r"grant select \(([a-z_, ]+)\) on dune\.([a-z_]+) to portal_look_owner;", grant)
            if m:
                columns[m.group(2)] = {c.strip() for c in m.group(1).split(",")}
            else:
                others.add(grant)
        self.assertEqual(columns, USED_COLUMNS)
        self.assertEqual(others, {"grant usage on schema dune to portal_look_owner;", "grant create on schema portal_look to portal_look_owner;",
                                  "grant usage on schema portal_look to portal_look_reader;",
                                  "grant execute on function portal_look.look_of(bigint, bigint) to portal_look_reader;"})
        body = query_body(role)
        alias = {"a": "actors", "i": "inventories", "t": "items"}
        used = {}
        for a, column in re.findall(r"\b([ait])\.([a-z_]+)\b", body):
            used.setdefault(alias[a], set()).add(column)
        self.assertEqual(used, USED_COLUMNS)  # the grants are exactly the columns the query uses: not one more
        self.assertNotRegex(body, r"\.\*|select\s+\*")

    def test_the_query_takes_the_actor_and_the_account_so_a_second_pawn_never_adds_to_it(self):
        self.assertEqual(sql("look_of.sql").count("a.id = :actor and a.owner_account_id = :acct"), 3)  # the two flags and the items
        self.assertEqual(query_body(sql("look-role.sql")).count("a.id = look_of.actor and a.owner_account_id = look_of.acct"), 3)  # named through the function

    def test_the_file_refuses_to_finish_on_a_role_that_holds_more_and_tells_the_operator_what_to_do_first(self):
        role = sql("look-role.sql")
        for needle in ("holds a table-level privilege on", "can create temporary tables", "can use the game schema", "can create objects in schema",
                       "holds a privilege on sequence", "holds a column-level privilege on", "is a member of a role, or has a member that is not a superuser",
                       "can run SECURITY DEFINER function(s)", "not exactly the reader", "maintain", "a default privilege would give", "SKIP THE FIFTH", "revoke temporary on database dune from public"):
            self.assertIn(needle, role)

    def test_the_connection_lines_for_the_role_refuse_a_connection_without_tls_and_come_first(self):
        role = sql("look-role.sql")
        self.assertIn("exactly these five lines in this order", role)
        lines = ["local      all     portal_look_reader                              reject",
                 "hostnossl  all     portal_look_reader  all                      reject",
                 "hostssl    dune    portal_look_reader  <collector address>/32   scram-sha-256",
                 "host       all     portal_look_reader  all                      reject",
                 "host       all     all                 <collector address>/32   reject"]
        places = [role.index("--   " + line) for line in lines]
        self.assertEqual(places, sorted(places))  # in this order
        self.assertIn("pg_hba_file_rules where error is not null", role)
        self.assertIn("ABOVE any broader line", role)
        for advice in ("ADD the collector's address (/32) to what the database port already allows, and remove nothing", "Then reload, never restart",
                       "Run this file again after every game update", "create the two roles first", "treat it as a secret"):
            self.assertIn(advice, role)

    def test_the_query_names_no_name_id_position_or_backpack(self):
        text = sql("look_of.sql").lower()
        for banned in ("character_name", "player_state", "transform", "owner_account_id,", "stack_size", "inventory_type in (0", "encrypted"):
            self.assertNotIn(banned, text)
        self.assertIn("inventory_type in (1, 15)", text)


class Shape(unittest.TestCase):
    def test_a_good_answer_is_kept_and_a_row_with_nothing_applied_has_no_variant_key(self):
        look = look_reader.shape(json.dumps(ANSWER))
        self.assertEqual(look["helmetShown"], False)
        self.assertEqual(look["eyesOfIbad"], True)
        self.assertEqual(len(look["items"]), 4)
        self.assertEqual(look["items"][2], {"item": "PortableLight", "kind": "worn", "slot": 6})
        self.assertEqual(look["items"][1]["swatch"], "Sardaukar Global")

    def test_a_flag_that_is_not_yes_no_or_null_refuses_the_whole_answer(self):
        for bad in ("yes", 1, "true", [], {}):
            self.assertIsNone(look_reader.shape({"helmetShown": bad, "eyesOfIbad": None, "items": []}), bad)
        self.assertEqual(look_reader.shape({"helmetShown": None, "eyesOfIbad": None, "items": []}), {"helmetShown": None, "eyesOfIbad": None, "items": []})

    def test_extra_keys_wrong_shapes_and_too_many_items_are_refused(self):
        self.assertIsNone(look_reader.shape({"helmetShown": True, "eyesOfIbad": True, "items": [], "name": "Someone"}))
        self.assertIsNone(look_reader.shape({"helmetShown": True, "eyesOfIbad": True, "items": "no"}))
        self.assertIsNone(look_reader.shape({"helmetShown": True, "eyesOfIbad": True,
                                             "items": [{"item": "A", "kind": "worn", "slot": 1}] * (look_reader.MAX_ITEMS + 1)}))
        for text in ("", "not json", "[]", "null", "[" * 5000):
            self.assertIsNone(look_reader.shape(text), text[:10])

    def test_an_item_with_a_bad_key_kind_or_slot_is_dropped_and_a_bad_variant_or_swatch_is_left_out(self):
        rows = [{"item": "../x", "kind": "worn", "slot": 1}, {"item": "A", "kind": "backpack", "slot": 1}, {"item": "B", "kind": "worn", "slot": True},
                {"item": "C", "kind": "worn", "slot": 100}, {"item": "D", "kind": "worn", "slot": 2, "variant": "bad variant!", "swatch": "x" * 81},
                {"item": "E", "kind": "hotbar", "slot": 3, "variant": "OK_1", "swatch": "<script>"}]
        look = look_reader.shape({"helmetShown": None, "eyesOfIbad": None, "items": rows})
        self.assertEqual(look["items"], [{"item": "D", "kind": "worn", "slot": 2}, {"item": "E", "kind": "hotbar", "slot": 3, "variant": "OK_1"}])

    def test_a_value_shaped_like_a_platform_id_is_dropped_so_it_cannot_make_a_dataset_unbuildable(self):
        rows = [{"item": "Gear_" + PLATFORM_ID, "kind": "worn", "slot": 1},
                {"item": "Ok_Top", "kind": "worn", "slot": 2, "variant": "V_" + PLATFORM_ID, "swatch": "Dye " + PLATFORM_ID},
                {"item": "Ok_Hat", "kind": "worn", "slot": 3, "variant": "V1", "swatch": "Dye 7"}]
        look = look_reader.shape({"helmetShown": True, "eyesOfIbad": None, "items": rows})
        self.assertEqual(look["items"], [{"item": "Ok_Top", "kind": "worn", "slot": 2},
                                         {"item": "Ok_Hat", "kind": "worn", "slot": 3, "variant": "V1", "swatch": "Dye 7"}])
        feed = {"observedAt": "2026-12-08T19:00:00+00:00", "player": {"overview": {"characterName": "Tester"},
                                                                     "look": dict(look, observedAt="2026-12-08T19:00:00+00:00")}}
        self.assertEqual(build_hosted.forbidden_keys(build_hosted.hosted_dataset(feed, {}, 1, "Server 1", None)), [])


class Fixture:
    """The files a good look config points at."""

    def make(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.pw = os.path.join(self.dir.name, "pw")
        with open(self.pw, "w") as f:
            f.write("db:5432:dune:portal_look_reader:secret\n")
        os.chmod(self.pw, 0o600)
        self.root = os.path.join(self.dir.name, "ca.pem")
        with open(self.root, "w") as f:
            f.write("stand-in for a CA file\n")
        self.psql = os.path.join(self.dir.name, "psql")
        open(self.psql, "w").close()
        os.chmod(self.psql, 0o755)

    def write(self, **over):
        cfg = {"host": "db.example.test", "port": 5432, "dbname": "dune", "user": "portal_look_reader", "passfile": self.pw,
               "sslrootcert": self.root, "psql": self.psql, **over}
        path = os.path.join(self.dir.name, "look.json")
        with open(path, "w") as f:
            json.dump(cfg, f)
        os.chmod(path, 0o600)
        return path


class Config(Fixture, unittest.TestCase):
    def setUp(self):
        self.make()

    def test_a_good_config_loads_verifies_the_server_and_names_its_certificate_file(self):
        cfg = look_reader.load_config(self.write())
        self.assertEqual(cfg["sslmode"], "verify-full")
        self.assertEqual(cfg["sslrootcert"], self.root)
        self.assertEqual(cfg["user"], "portal_look_reader")
        self.assertEqual(look_reader.load_config(self.write(sslmode="verify-ca"))["sslmode"], "verify-ca")

    def test_the_superuser_odd_hosts_odd_keys_and_a_missing_password_file_are_refused(self):
        for over in ({"user": "postgres"}, {"host": "-oProxyCommand=x"}, {"host": "a b"}, {"port": 0}, {"port": "5432"}, {"dbname": "d;x"},
                     {"passfile": os.path.join(self.dir.name, "nope")}, {"sslmode": "disable"}, {"sslmode": "prefer"}, {"extra": 1},
                     {"psql": os.path.join(self.dir.name, "none")}):
            with self.assertRaises(look_reader.LookError, msg=str(over)):
                look_reader.load_config(self.write(**over))

    def test_a_connection_that_verifies_nothing_is_refused_and_so_is_a_missing_certificate_file(self):
        for over in ({"sslmode": "require"}, {"sslrootcert": os.path.join(self.dir.name, "none.pem")}, {"sslrootcert": None}, {"sslrootcert": "system"},
                     {"sslrootcert": "ca.pem"}, {"psql": "psql"}):
            with self.assertRaises(look_reader.LookError, msg=str(over)):
                look_reader.load_config(self.write(**over))

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_password_file_others_can_read_is_refused(self):
        os.chmod(self.pw, 0o644)
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(self.write())

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_psql_or_a_ca_file_in_a_folder_others_can_change_or_behind_a_link_to_one_is_refused(self):
        path = self.write()
        os.chmod(self.dir.name, 0o777)
        try:
            with self.assertRaises(look_reader.LookError):
                look_reader.load_config(path)
        finally:
            os.chmod(self.dir.name, 0o700)
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        os.chmod(elsewhere, 0o777)
        real = os.path.join(elsewhere, "psql")
        shutil.copy(self.psql, real)
        os.chmod(real, 0o755)
        link = os.path.join(self.dir.name, "psql-link")
        os.symlink(real, link)  # the link is in a safe folder, what it points at is not
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(self.write(psql=link))
        self.assertEqual(look_reader.load_config(self.write())["psql"], self.psql)  # the config written afresh, as the first one was
        # the other way round: the link is in a folder others can change and points at a good program (the link could be swapped afterwards)
        open_folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, open_folder, True)
        os.chmod(open_folder, 0o777)
        swap = os.path.join(open_folder, "psql")
        os.symlink(self.psql, swap)
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(self.write(psql=swap))
        # a folder its group can change is named as such
        os.chmod(open_folder, 0o775)
        with self.assertRaises(look_reader.LookError) as why:
            look_reader.load_config(self.write(psql=swap))
        self.assertIn("group", str(why.exception))

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_config_or_a_psql_that_others_may_change_or_that_cannot_run_is_refused(self):
        path = self.write()
        os.chmod(path, 0o664)
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(path)
        os.chmod(path, 0o600)
        os.chmod(self.psql, 0o666)
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(path)
        os.chmod(self.psql, 0o644)  # readable, not runnable
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(path)
        os.chmod(self.psql, 0o755)
        os.chmod(self.root, 0o666)  # the CA file too
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(path)
        os.chmod(self.root, 0o644)
        self.assertEqual(look_reader.load_config(path)["psql"], self.psql)

    def test_the_collector_refuses_to_start_on_a_bad_look_config(self):
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(self.write(user="postgres"))


class Wiring(Fixture, unittest.TestCase):
    """build_collector and build_dataset through the real collector rig: a bad look config stops the start; a good one hands the reader to every tab read."""

    def setUp(self):
        self.make()

    def test_no_look_option_means_no_reader(self):
        self.assertIsNone(Rig(self).start().look)

    def test_a_bad_look_config_stops_the_collector_before_it_reads_anything(self):
        for over in ({"user": "postgres"}, {"sslmode": "require"}, {"sslrootcert": os.path.join(self.dir.name, "none.pem")}):
            rig = Rig(self, look_db=self.write(**over))
            with self.assertRaises(hosted_collector.StartError, msg=str(over)):
                rig.start()
        rig = Rig(self, look_db=os.path.join(self.dir.name, "missing.json"))
        with self.assertRaises(hosted_collector.StartError):
            rig.start()

    def test_a_good_look_config_builds_a_reader_that_every_tab_read_of_a_pass_receives(self):
        rig = Rig(self, look_db=self.write())
        collector = rig.start()
        self.assertIsInstance(collector.look, look_reader.Reader)
        collector.look.runner = lambda cmd, **kw: Done(ANSWER)
        with mock.patch.object(console_api, "portal_player", wraps=console_api.portal_player) as spy:
            rig.ask(SID_A)
            rig.run()
        self.assertTrue(spy.called, rig.logbuf.getvalue())
        for call in spy.call_args_list:
            self.assertIs(call.kwargs["look"], collector.look)
            self.assertIsNotNone(call.kwargs["actor_id"])

    def test_the_reader_says_it_is_resting_in_the_collectors_own_log_format_with_no_host_or_path(self):
        rig = Rig(self, look_db=self.write())
        collector = rig.start()
        collector.look.runner = lambda cmd, **kw: Done(b"", 2)
        for _ in range(look_reader.BREAK_AFTER + 3):
            collector.look(2377, 501)
        lines = [line for line in rig.logbuf.getvalue().splitlines() if "look database" in line]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(hosted_collector.Log.LINE.fullmatch(lines[0]), lines[0])
        for private in ("db.example.test", self.dir.name, "portal_look_reader"):
            self.assertNotIn(private, lines[0])


class Run(Fixture, unittest.TestCase):
    def setUp(self):
        self.make()

    def reader(self, runner, **kw):
        return look_reader.Reader(look_reader.load_config(self.write()), runner=runner, **kw)

    def test_the_child_gets_the_account_the_actor_the_one_statement_a_small_environment_and_no_password_on_the_command_line(self):
        seen = {}

        def runner(cmd, **kw):
            seen.update(cmd=cmd, kw=kw)
            return Done(ANSWER)
        look = self.reader(runner)(2377, 501)
        self.assertEqual(look["helmetShown"], False)
        cmd, kw = seen["cmd"], seen["kw"]
        self.assertIn("acct=2377", cmd)
        self.assertIn("actor=501", cmd)
        self.assertIn("-w", cmd)  # never asks for a password on a terminal
        self.assertEqual(kw["input"], look_reader.QUERY.encode())
        self.assertNotIn("secret", " ".join(cmd))
        self.assertEqual(kw["env"]["PGPASSFILE"], self.pw)
        self.assertEqual(kw["env"]["PGSSLMODE"], "verify-full")
        self.assertEqual(kw["env"]["PGSSLROOTCERT"], self.root)
        self.assertIn("default_transaction_read_only=on", kw["env"]["PGOPTIONS"])
        self.assertLessEqual(kw["timeout"], 10)
        self.assertEqual(kw["limit"], look_reader.MAX_ANSWER)
        self.assertFalse(set(kw["env"]) - {"PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "LANG", "LC_ALL", "PGPASSFILE", "PGSSLMODE", "PGSSLROOTCERT",
                                           "PGCONNECT_TIMEOUT", "PGOPTIONS"})

    def test_only_an_account_and_an_actor_number_are_ever_sent(self):
        calls = []
        r = self.reader(lambda cmd, **kw: calls.append(cmd) or Done(ANSWER))
        for bad in ("1; drop table x", "-1", "01", "", "٣", 12.5, None, "9" * 19, "1 2", True):
            self.assertIsNone(r(bad, 5), repr(bad))
            self.assertIsNone(r(5, bad), repr(bad))
        self.assertEqual(calls, [])
        self.assertIsNotNone(r("2377", "501"))

    def test_a_failed_slow_huge_or_odd_read_is_none_and_counted(self):
        for runner in (lambda c, **k: Done(b"", 2), lambda c, **k: Done(b"x" * (look_reader.MAX_ANSWER + 1)), lambda c, **k: Done(b"nonsense"),
                       lambda c, **k: Done(b"\n"),  # a privileged caller: the function answers null, which prints as an empty line
                       lambda c, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("psql", 10)), lambda c, **k: (_ for _ in ()).throw(OSError("no psql"))):
            r = self.reader(runner)
            self.assertIsNone(r(1, 2))
            self.assertEqual(r.failures, 1)

    def test_after_a_few_failures_in_a_row_it_rests_says_so_once_and_asks_again_later(self):
        clock, said, calls, answer = [100.0], [], [], [Done(b"", 2)]
        r = self.reader(lambda c, **k: calls.append(1) or answer[0], log=said.append, clock=lambda: clock[0])
        for _ in range(10):
            self.assertIsNone(r(1, 2))
        self.assertEqual(len(calls), look_reader.BREAK_AFTER)  # three asked, seven not
        self.assertEqual((said, r.skipped), ([look_reader.NO_CONNECT], 10 - look_reader.BREAK_AFTER))  # psql exit 2: the connection was refused
        clock[0] += look_reader.BREAK_FOR + 1
        self.assertIsNone(r(1, 2))  # one try after the rest: it fails, and the reader rests again at once, without saying it again (issue 399)
        self.assertEqual((len(calls), said), (look_reader.BREAK_AFTER + 1, [look_reader.NO_CONNECT]))
        self.assertIsNone(r(1, 2))
        self.assertEqual(len(calls), look_reader.BREAK_AFTER + 1)
        clock[0] += look_reader.BREAK_FOR + 1
        answer[0] = Done(ANSWER)
        self.assertIsNotNone(r(1, 2))
        self.assertEqual(said[-1], look_reader.RESUMED)
        self.assertIsNotNone(r(1, 2))
        self.assertEqual(said.count(look_reader.RESUMED), 1)
        for line in (look_reader.PAUSED, look_reader.NO_PSQL, look_reader.NO_CONNECT, look_reader.DROPPED, look_reader.RESUMED):
            self.assertRegex(line, r"^[ -~]{1,200}$")

    def test_a_character_whose_own_data_is_odd_never_makes_the_reader_rest(self):
        said, calls = [], []
        odd = [Done(b"", 3), Done(b"nonsense"), Done(b"x" * (look_reader.MAX_ANSWER + 1)), Done(b"\n")]  # a bad value, junk, too much, a refused caller
        r = self.reader(lambda c, **k: calls.append(1) or odd[len(calls) % 4], log=said.append)
        for _ in range(20):
            self.assertIsNone(r(1, 2))
        self.assertEqual((len(calls), r.failures, r.skipped, said), (20, 20, 0, [look_reader.REFUSED]))  # said once, never a rest

    def test_three_refused_reads_in_a_row_are_said_once_and_a_good_read_lets_it_be_said_again(self):
        said, outcomes = [], [Done(b"", 3)] * 7 + [Done(ANSWER)] + [Done(b"", 3)] * 3
        it = iter(outcomes)
        r = self.reader(lambda c, **k: next(it), log=said.append)
        for _ in range(7):
            r(1, 2)
        self.assertEqual(said, [look_reader.REFUSED])
        self.assertIsNotNone(r(1, 2))
        for _ in range(3):
            r(1, 2)
        self.assertEqual(said, [look_reader.REFUSED, look_reader.REFUSED])
        self.assertRegex(look_reader.REFUSED, r"^[ -~]{1,200}$")
        for private in ("db.example.test", self.dir.name, "portal_look_reader"):
            self.assertNotIn(private, look_reader.REFUSED)

    def test_a_refused_read_that_took_long_counts_as_the_database_not_coping(self):
        clock, said, calls = [0.0], [], []

        def slow(cmd, **kw):  # a lock on a table: every read runs into the 5 s statement limit and fails
            calls.append(1)
            clock[0] += 5.0
            return Done(b"", 3)
        r = self.reader(slow, log=said.append, clock=lambda: clock[0])
        for _ in range(10):
            self.assertIsNone(r(1, 2))
        self.assertEqual(len(calls), look_reader.BREAK_AFTER)
        self.assertEqual(said, [look_reader.PAUSED])
        clock[0] += look_reader.BREAK_FOR + 1
        fast = r.runner = lambda cmd, **kw: Done(ANSWER)
        self.assertIsNotNone(r(1, 2))
        self.assertEqual(said[-1], look_reader.RESUMED)

    def test_a_good_read_in_between_keeps_it_asking(self):
        outcomes = iter([Done(b"", 2), Done(b"", 2), Done(ANSWER), Done(b"", 2), Done(b"", 2), Done(ANSWER)])
        said = []
        r = self.reader(lambda c, **k: next(outcomes), log=said.append)
        results = [r(1, 2) for _ in range(6)]
        self.assertEqual([x is not None for x in results], [False, False, True, False, False, True])
        self.assertEqual(said, [])


class Bounded(unittest.TestCase):
    """run_bounded with real child processes (this Python): the answer is cut at the limit, a slow child is killed, error output is thrown away."""

    def run_py(self, code, **kw):
        return look_reader.run_bounded([sys.executable, "-I", "-c", code], **kw)

    def test_the_input_reaches_the_child_and_its_exit_status_comes_back(self):
        done = self.run_py("import sys; sys.stdout.write(sys.stdin.read().upper()); sys.stderr.write('noise'); sys.exit(3)", input=b"abc")
        self.assertEqual((done.returncode, done.stdout), (3, b"ABC"))

    def test_no_more_than_the_limit_plus_one_byte_is_ever_held_and_the_child_is_stopped(self):
        started = time.time()
        done = self.run_py("import sys\nwhile True: sys.stdout.write('x' * 65536); sys.stdout.flush()", limit=100)
        self.assertEqual(len(done.stdout), 101)
        self.assertNotEqual(done.returncode, 0)
        self.assertLess(time.time() - started, 8)

    def test_a_child_that_does_not_finish_is_killed_at_the_time_limit(self):
        started = time.time()
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_py("import time; time.sleep(60)", timeout=1)
        self.assertLess(time.time() - started, 8)

    def test_a_program_that_cannot_be_started_is_an_os_error(self):
        with self.assertRaises(OSError):
            look_reader.run_bounded([os.path.join(tempfile.gettempdir(), "no-such-program-here")])


class Stub:
    """A console with one player and nothing else: the search row names the account."""
    def get(self, path, params=None):
        if path == "/api/players/search":
            return 200, {"rows": [{"actor_id": "501", "account_id": "2377", "character_name": "Tester"}]}
        if path == "/api/players/501":
            return 200, {"player": {"actor_id": "501", "faction_assigned": False}}
        return 404, {}


class Player(unittest.TestCase):
    def test_the_look_is_read_for_the_pinned_character_only_with_its_own_account_and_actor_number(self):
        asked = []
        got = console_api.portal_player(Stub(), "Tester", actor_id="501",
                                        look=lambda account, actor: asked.append((account, actor)) or look_reader.shape(ANSWER))
        self.assertEqual(asked, [(2377, 501)])
        self.assertEqual(got["player"]["look"]["eyesOfIbad"], True)
        self.assertRegex(got["player"]["look"]["observedAt"], r"^\d{4}-\d\d-\d\dT")

    def test_a_character_found_only_by_name_or_a_failed_read_gets_no_look(self):
        asked = []
        self.assertNotIn("look", console_api.portal_player(Stub(), "Tester", look=lambda a, b: asked.append(a))["player"])
        self.assertEqual(asked, [])
        notes = []
        got = console_api.portal_player(Stub(), "Tester", notes.append, actor_id="501", look=lambda a, b: None)
        self.assertNotIn("look", got["player"])
        self.assertTrue(any("look settings" in n for n in notes))

    def test_the_hosted_allow_list_keeps_the_look_and_nothing_with_an_id_in_its_name(self):
        feed = {"observedAt": "2026-12-08T19:00:00+00:00", "player": {"overview": {"characterName": "Tester"},
                "look": dict(look_reader.shape(ANSWER), observedAt="2026-12-08T19:00:00+00:00", extra="x")}}
        data = build_hosted.hosted_dataset(feed, {}, 1, "Server 1", None)
        look = data["player"]["look"]
        self.assertEqual(set(look), {"observedAt", "helmetShown", "eyesOfIbad", "items"})
        self.assertEqual(set(look["items"][0]), {"item", "kind", "slot", "variant", "swatch"})
        self.assertEqual(build_hosted.forbidden_keys(data), [])


def dataset(look=None):
    player = {"inventory": {"observedAt": appearance.iso(NOW - 600), "rows": [
        {"item": "Light_Helmet", "kind": "Gear", "category": "Armor", "slot": 0}, {"item": "Light_Top", "kind": "Gear", "category": "Armor", "slot": 1},
        {"item": "Sword_A", "kind": "Loadout", "category": "Weapons", "slot": 0}]}}
    if look is not None:
        player["look"] = look
    return {"observedAt": appearance.iso(NOW - 300), "player": player}


def manifest(*entries, prefs=None):
    return appearance.validate_manifest({"schema": 1, "images": list(entries), "preferences": prefs or {}})


class Answer(unittest.TestCase):
    def good(self):
        return dict(look_reader.shape(ANSWER), observedAt=appearance.iso(NOW - 120))

    def test_without_a_look_everything_is_still_unknown(self):
        a = appearance.build(dataset(), None, NOW)
        self.assertEqual({k: v["status"] for k, v in a["applied"].items()}, {k: "unknown" for k in appearance.APPLIED})
        self.assertIsNone(a["look"])
        self.assertEqual(a["eyesOfIbad"]["source"], "preference")

    def test_a_look_makes_hood_eyes_variant_and_swatch_verified_and_names_them_per_item(self):
        a = appearance.build(dataset(self.good()), None, NOW)
        self.assertEqual(a["applied"]["helmetVisibility"], {"status": "verified", "value": "Hidden"})
        self.assertEqual(a["applied"]["eyesOfIbad"], {"status": "verified", "value": "On"})
        self.assertEqual(a["applied"]["armorVariant"]["status"], "verified")
        self.assertIn("2 of 2", a["applied"]["armorVariant"]["value"])
        self.assertEqual(a["applied"]["swatch"]["value"], "Sardaukar Global, StillSCharDyepackWydras")
        helmet = a["gear"]["equipped"][0]
        self.assertEqual((helmet["variant"], helmet["swatch"]), ("B1C3 Helmet Sabotage", "StillSCharDyepackWydras"))
        self.assertEqual(a["look"]["ageSeconds"], 120)
        self.assertEqual(a["eyesOfIbad"]["source"], "game")

    def test_a_look_item_in_another_slot_or_for_another_item_is_not_attached(self):
        look = self.good()
        look["items"] = [dict(look["items"][0], slot=3), dict(look["items"][1], item="Other_Top")]
        a = appearance.build(dataset(look), None, NOW)
        self.assertNotIn("variant", a["gear"]["equipped"][0])
        self.assertNotIn("variant", a["gear"]["equipped"][1])

    def test_a_dataset_look_that_is_not_the_allow_listed_shape_is_ignored_on_serving(self):
        for bad in ({"helmetShown": "yes", "eyesOfIbad": None, "items": []}, {"helmetShown": True, "eyesOfIbad": True, "items": "no"}, "text", []):
            a = appearance.build(dataset(bad), None, NOW)
            self.assertIsNone(a["look"])
            self.assertEqual(a["applied"]["helmetVisibility"]["status"], "unknown")

    def test_a_key_the_allow_list_does_not_name_never_reaches_the_answer(self):
        a = appearance.build(dataset({"helmetShown": True, "eyesOfIbad": None, "items": [], "name": "Someone", "account": 2377}), None, NOW)
        self.assertNotIn("Someone", json.dumps(a))
        self.assertNotIn("2377", json.dumps(a))
        self.assertEqual(a["applied"]["helmetVisibility"]["value"], "Shown")

    def test_the_saved_hood_setting_picks_the_matching_picture_until_the_player_chooses(self):
        def img(n, variant):
            return {"n": n, "view": "card", "variant": variant, "eyes": "default", "weapon": None, "capturedAt": appearance.iso(NOW - 86400), "width": 300, "height": 900,
                    "bytes": 10, "sha256": "0" * 64, "approved": True, "depicts": None, "source": "capture"}
        m = manifest(img(1, "hooded"), img(2, "unhooded"))
        self.assertEqual(appearance.build(dataset(self.good()), m, NOW)["defaults"]["variant"], "unhooded")  # the saved hood is hidden
        shown = dict(self.good(), helmetShown=True)
        self.assertEqual(appearance.build(dataset(shown), m, NOW)["defaults"]["variant"], "hooded")
        chosen = manifest(img(1, "hooded"), img(2, "unhooded"), prefs={"variant": "hooded"})
        self.assertEqual(appearance.build(dataset(self.good()), chosen, NOW)["defaults"]["variant"], "hooded")
        self.assertEqual(appearance.build(dataset(), m, NOW)["defaults"]["variant"], "hooded")  # no look: hooded stays the default

    def test_no_drawn_weapon_is_ever_claimed(self):
        a = appearance.build(dataset(self.good()), None, NOW)
        self.assertIn("does not say which one is drawn", a["weaponNote"])
        self.assertNotIn("drawn", json.dumps(a["displayWeapon"]))


class Pilot(unittest.TestCase):
    """The pilot serves a dataset that carries a look: the answer says what the game saved, for that player only."""

    def test_a_players_answer_carries_their_own_saved_look_and_no_other_player_gets_it(self):
        caps = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, caps, True)
        env = Env(self, app_kw={"captures": caps})
        for tag in ("Aaa", "Bbb"):
            put_inventory(env, tag)
        path = os.path.join(env.datasets, env.tokens["Aaa"])
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        data["player"]["look"] = dict(look_reader.shape(ANSWER), observedAt=ta.T2)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 9_000_000_000))
        a, b = Browser(env), Browser(env)
        env.sign_in(a, STEAM_A)
        env.sign_in(b, STEAM_B)
        status, _, body = a.get("/portal/data/d1/appearance.json")
        self.assertEqual(status, 200)
        mine = json.loads(body)
        self.assertEqual(mine["applied"]["helmetVisibility"], {"status": "verified", "value": "Hidden"})
        self.assertEqual(mine["applied"]["eyesOfIbad"], {"status": "verified", "value": "On"})
        self.assertEqual(mine["eyesOfIbad"]["source"], "game")
        self.assertIsNotNone(mine["look"])
        self.assertIn("Sardaukar Global", mine["applied"]["swatch"]["value"])
        status, _, body = b.get("/portal/data/d1/appearance.json")
        theirs = json.loads(body)
        self.assertIsNone(theirs["look"])
        self.assertEqual(theirs["applied"]["helmetVisibility"]["status"], "unknown")
        self.assertNotIn("Sardaukar", json.dumps(theirs))


def find_postgres():
    """The bin folder of a PostgreSQL this user may start, or None. Never as root, never on Windows."""
    if os.name == "nt" or os.geteuid() == 0:
        return None
    for pattern in ("/usr/lib/postgresql/*/bin", "/usr/pgsql-*/bin"):
        for folder in sorted(glob.glob(pattern), reverse=True):
            if all(os.access(os.path.join(folder, n), os.X_OK) for n in ("initdb", "pg_ctl", "psql")):
                return folder
    return None


GAME_SCHEMA = """
create schema dune;
create table dune.actors(id bigint primary key, owner_account_id bigint, class text, properties json, character_name text);
create table dune.inventories(id bigint primary key, actor_id bigint, inventory_type int);
create table dune.items(id bigint primary key, inventory_id bigint, template_id text, position_index int, stats json, secret text);
insert into dune.actors values
 (500, 2377, 'x.BP_DunePlayerCharacter_C', '{"BP_DunePlayerCharacter_C":{"m_bShowHelmet":false,"m_bEyesOfIbadVisible":false}}', 'Old'),
 (501, 2377, 'x.BP_DunePlayerCharacter_C', '{"BP_DunePlayerCharacter_C":{"m_bShowHelmet":true,"m_bEyesOfIbadVisible":true}}', 'New'),
 (700, 9999, 'x.BP_DunePlayerCharacter_C', '{"BP_DunePlayerCharacter_C":{"m_bShowHelmet":false}}', 'Other');
insert into dune.inventories values (9001, 501, 1), (9002, 500, 1), (9003, 501, 0), (9004, 501, 15), (9005, 700, 1);
insert into dune.items values
 (1, 9001, 'Light_Helmet', 0, '{"FCustomizationStats":[[],{"VariantId":"V_New","SwatchId":"S_New"}]}', 'x'),
 (2, 9002, 'Old_Helmet', 0, '{"FCustomizationStats":[[],{"VariantId":"V_Old","SwatchId":"S_Old"}]}', 'x'),
 (3, 9003, 'Backpack_Thing', 0, '{"FCustomizationStats":[[],{"VariantId":"V_Bag"}]}', 'x'),
 (4, 9004, 'Sword_A', 2, '{"FCustomizationStats":[[],{"VariantId":"V_Sword","SwatchId":"S_Sword"}]}', 'x'),
 (5, 9005, 'Other_Helmet', 0, '{"FCustomizationStats":[[],{"VariantId":"V_Other"}]}', 'x');
"""


@unittest.skipUnless(find_postgres(), "no PostgreSQL this user may start (it must not be root)")
class RoleOnPostgres(unittest.TestCase):
    """deploy/look-db/look-role.sql run for real on a throw-away server (a Unix socket in a temporary folder, nothing outside it), against a stand-in
    for the game's three tables: what the operator's file does, not what it says."""

    @classmethod
    def setUpClass(cls):
        cls.bin = find_postgres()
        cls.dir = tempfile.mkdtemp(prefix="lk")
        cls.addClassCleanup(shutil.rmtree, cls.dir, True)
        cls.port = str(20000 + os.getpid() % 20000)  # only names the socket file: the server listens on no address
        data = os.path.join(cls.dir, "data")
        try:
            subprocess.run([os.path.join(cls.bin, "initdb"), "-D", data, "-A", "trust", "-U", "postgres"], check=True, capture_output=True, timeout=120)
            subprocess.run([os.path.join(cls.bin, "pg_ctl"), "-D", data, "-o", "-k %s -c listen_addresses='' -c port=%s" % (cls.dir, cls.port),
                            "-l", os.path.join(cls.dir, "log"), "-w", "start"], check=True, capture_output=True, timeout=120)
        except (subprocess.SubprocessError, OSError) as e:
            raise unittest.SkipTest("could not start a throw-away PostgreSQL here: %s" % str(e)[:80])
        cls.addClassCleanup(lambda: subprocess.run([os.path.join(cls.bin, "pg_ctl"), "-D", data, "-m", "immediate", "stop"], capture_output=True, timeout=60))

    def psql(self, user, text, db="dune"):
        done = subprocess.run([os.path.join(self.bin, "psql"), "-h", self.dir, "-p", self.port, "-X", "-q", "-A", "-t", "-U", user, "-d", db],
                              input=text.encode(), capture_output=True, timeout=60)
        return done.returncode, (done.stdout + done.stderr).decode()

    def look(self, user, account, actor):
        code, out = self.psql(user, "select portal_look.look_of(%d, %d)::text;" % (account, actor))
        self.assertEqual(code, 0, out)
        return out.strip()

    def test_the_operators_file_stops_on_what_it_must_and_gives_the_reader_the_one_character_and_nothing_else(self):
        self.assertEqual(self.psql("postgres", "create database dune;", "postgres")[0], 0)
        self.assertEqual(self.psql("postgres", GAME_SCHEMA)[0], 0)
        role = sql("look-role.sql")

        # 1. PUBLIC still holds TEMP: the file stops, and rolls back everything
        self.assertIn("can create temporary tables", self.psql("postgres", role)[1])
        self.assertEqual(self.psql("postgres", "select count(*) from pg_roles where rolname like 'portal_look%';")[1].strip(), "0")

        # 2. the operator's decision (step 4), then it passes, and passes again
        self.psql("postgres", "revoke temporary on database dune from public;")
        out = self.psql("postgres", role)[1]
        self.assertIn("checks passed", out)
        self.assertNotIn("ERROR", out)
        self.assertNotIn("ERROR", self.psql("postgres", role)[1])
        self.assertEqual(self.psql("postgres", "select rolsuper, rolcanlogin, rolinherit, rolconnlimit from pg_roles where rolname = 'portal_look_reader';")[1].strip(),
                         "f|t|f|2")
        self.assertEqual(self.psql("postgres", "select rolcanlogin from pg_roles where rolname = 'portal_look_owner';")[1].strip(), "f")

        # 3. the reader gets ONE character: this actor of this account, with its own variant and swatch, no backpack, no other pawn
        mine = json.loads(self.look("portal_look_reader", 2377, 501))
        self.assertEqual(mine, {"helmetShown": True, "eyesOfIbad": True, "items": [
            {"item": "Light_Helmet", "kind": "worn", "slot": 0, "variant": "V_New", "swatch": "S_New"},
            {"item": "Sword_A", "kind": "hotbar", "slot": 2, "variant": "V_Sword", "swatch": "S_Sword"}]})
        self.assertIsNotNone(look_reader.shape(json.dumps(mine)))
        older = json.loads(self.look("portal_look_reader", 2377, 500))  # the account's older pawn: its own look, never merged into the newer one
        self.assertEqual((older["helmetShown"], [i["item"] for i in older["items"]]), (False, ["Old_Helmet"]))
        for pair in ((2377, 700), (2377, 999), (9999, 501)):  # an actor of another account, a missing actor, an actor under the wrong account
            self.assertEqual(json.loads(self.look("portal_look_reader", *pair)), {"helmetShown": None, "eyesOfIbad": None, "items": []}, pair)

        # 4. a privileged caller gets null, which the reader refuses
        self.assertEqual(self.look("postgres", 2377, 501), "")
        self.assertIsNone(look_reader.shape(self.look("postgres", 2377, 501)))

        # 5. the reader is refused everything else, also after it switches its own read-only default off
        for text in ("select 1 from dune.actors limit 1;", "select count(*) from dune.items;", "create temp table t(x int);",
                     "create table public.t(x int);", "create table portal_look.t(x int);", "update dune.items set secret = 'y';",
                     "create function public.f() returns int language sql as 'select 1';"):
            for prefix in ("", "set default_transaction_read_only = off;\n"):
                out = self.psql("portal_look_reader", prefix + text)[1]
                self.assertRegex(out, "permission denied|read-only", (prefix, text, out))
                if prefix:
                    self.assertIn("permission denied", out, (text, out))

        # 6. the owner role reads the columns the query uses and not one more
        for column, table in (("secret", "items"), ("character_name", "actors")):
            self.assertIn("permission denied", self.psql("postgres", "set role portal_look_owner;\nselect %s from dune.%s limit 1;" % (column, table))[1])
        self.assertNotIn("permission denied", self.psql("postgres", "set role portal_look_owner;\nselect id, class from dune.actors limit 1;")[1])

        # 7. a table granted to PUBLIC afterwards stops the next run; a reader that gained a privileged attribute has it taken back
        self.psql("postgres", "grant select on dune.items to public;")
        self.assertIn("holds a table-level privilege on", self.psql("postgres", role)[1])
        self.psql("postgres", "revoke select on dune.items from public;")
        self.psql("postgres", "alter role portal_look_reader createrole;")
        self.assertNotIn("ERROR", self.psql("postgres", role)[1])
        self.assertEqual(self.psql("postgres", "select rolcreaterole from pg_roles where rolname = 'portal_look_reader';")[1].strip(), "f")

        # 8. things the checks must stop on, each undone afterwards: membership (not an inherited right, so a privilege check cannot see it),
        # a superuser's definer function PUBLIC can run, and a grant on the game schema, a column, a sequence or the public schema
        self.psql("postgres", "create role somebody login;")
        for fault, message, undo in (
                ("grant pg_read_server_files to portal_look_reader;", "is a member of a role", "revoke pg_read_server_files from portal_look_reader;"),
                ("grant pg_execute_server_program to portal_look_reader;", "is a member of a role", "revoke pg_execute_server_program from portal_look_reader;"),
                ("grant portal_look_owner to somebody;", "has a member that is not a superuser", "revoke portal_look_owner from somebody;"),
                ("grant portal_look_reader to somebody;", "has a member that is not a superuser", "revoke portal_look_reader from somebody;"),
                ("create function public.escalate() returns int language sql security definer as 'select 1';", "SECURITY DEFINER", "drop function public.escalate();"),
                ("grant usage on schema dune to public;", "can use the game schema", "revoke usage on schema dune from public;"),
                ("grant create on schema public to public;", "can create objects in schema", "revoke create on schema public from public;"),
                ("grant select (secret) on dune.items to public;", "holds a column-level privilege on", "revoke select (secret) on dune.items from public;"),
                ("create sequence dune.counter; grant usage on sequence dune.counter to public;", "holds a privilege on sequence", "drop sequence dune.counter;"),
                ("alter default privileges in schema dune grant select on tables to public;", "a default privilege would give",
                 "alter default privileges in schema dune revoke select on tables from public;"),
                ("alter default privileges grant usage on sequences to portal_look_reader;", "a default privilege would give",
                 "alter default privileges revoke usage on sequences from portal_look_reader;")):
            self.assertEqual(self.psql("postgres", fault)[0], 0, fault)
            self.assertIn(message, self.psql("postgres", role)[1], fault)
            self.assertEqual(self.psql("postgres", undo)[0], 0, undo)
            self.assertNotIn("ERROR", self.psql("postgres", role)[1], fault)  # undone, it passes again
        # a function PUBLIC can run that is not a definer is a warning only
        self.psql("postgres", "create function public.harmless() returns int language sql as 'select 1';")
        out = self.psql("postgres", role)[1]
        self.assertIn("can still run these functions", out)
        self.assertNotIn("ERROR", out)
        self.psql("postgres", "drop function public.harmless();")
        # a superuser who is a member of the reader is not a fault (a superuser can become any role anyway)
        self.psql("postgres", "grant portal_look_reader to postgres;")
        self.assertNotIn("ERROR", self.psql("postgres", role)[1])
        self.psql("postgres", "revoke portal_look_reader from postgres;")
        # the reader's own limits were set by the file
        self.assertEqual(self.psql("portal_look_reader", "show temp_file_limit;")[1].strip(), "16MB")
        # not exercised here: pg_hba.conf order and TLS refusal (this server listens on no address), and a PostgreSQL before 15, where PUBLIC may
        # create in the public schema (the CREATE case above stands in for it)


if __name__ == "__main__":
    unittest.main()
