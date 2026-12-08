"""The look reader (tools/look_reader.py): the one allow-listed read of hood, Eyes of Ibad, armor variant and swatch from the game database, the
files the operator applies (deploy/look-db/), the way portal_player and the Appearance answer use it, and the collector's start-up check.
No database is used: the child process is a stand-in that returns what the real query returns."""
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import appearance, build_hosted, console_api, hosted_collector, look_reader  # noqa: E402

NOW = 1_800_000_000.0
ANSWER = {"helmetShown": False, "eyesOfIbad": True, "items": [
    {"item": "Light_Helmet", "kind": "worn", "slot": 0, "variant": "B1C3_Helmet_Sabotage", "swatch": "StillSCharDyepackWydras"},
    {"item": "Light_Top", "kind": "worn", "slot": 1, "variant": "MTX_Atre_Top", "swatch": "Sardaukar Global"},
    {"item": "PortableLight", "kind": "worn", "slot": 6, "variant": None, "swatch": None},
    {"item": "Sword_A", "kind": "hotbar", "slot": 0, "variant": "SardaukarCaptain_Sword", "swatch": "Sardaukar Global"},
]}


def sql(name):
    with open(os.path.join(ROOT, "deploy", "look-db", name), encoding="utf-8") as f:
        return f.read()


class Done:
    def __init__(self, out, code=0):
        self.stdout, self.returncode = out if isinstance(out, bytes) else json.dumps(out).encode(), code


class Files(unittest.TestCase):
    def test_the_reader_runs_one_function_call_and_nothing_else(self):
        self.assertEqual(look_reader.QUERY, "select portal_look.look_of(:acct)::text;\n")

    def test_the_function_the_operator_applies_holds_the_tested_query_word_for_word(self):
        body = re.sub(r"^--.*\n", "", sql("look_of.sql"), flags=re.M).strip().rstrip(";").replace(":acct", "acct")
        role = sql("look-role.sql")
        self.assertIn(body.replace("::text", ""), role.replace("::text", ""))

    def test_the_role_may_only_call_the_function(self):
        role = sql("look-role.sql")
        for needle in ("security definer", "revoke all on function portal_look.look_of(bigint) from public",
                       "revoke all on schema dune from portal_look_reader", "grant execute on function portal_look.look_of(bigint) to portal_look_reader",
                       "default_transaction_read_only = on", "nosuperuser"):
            self.assertIn(needle, role)
        self.assertNotRegex(role, r"(?i)grant\s+(select|insert|update|delete|all)\b")
        self.assertIn("NOT APPLIED ANYWHERE", role.splitlines()[0])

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


class Config(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.pw = os.path.join(self.dir.name, "pw")
        with open(self.pw, "w") as f:
            f.write("db:5432:dune:portal_look_reader:secret\n")
        os.chmod(self.pw, 0o600)
        self.psql = os.path.join(self.dir.name, "psql")
        open(self.psql, "w").close()

    def write(self, **over):
        cfg = {"host": "db.example.test", "port": 5432, "dbname": "dune", "user": "portal_look_reader", "passfile": self.pw, "psql": self.psql, **over}
        path = os.path.join(self.dir.name, "look.json")
        with open(path, "w") as f:
            json.dump(cfg, f)
        return path

    def test_a_good_config_loads_and_asks_for_tls(self):
        cfg = look_reader.load_config(self.write())
        self.assertEqual(cfg["sslmode"], "verify-full")
        self.assertEqual(cfg["user"], "portal_look_reader")

    def test_the_superuser_odd_hosts_odd_keys_and_a_missing_password_file_are_refused(self):
        for over in ({"user": "postgres"}, {"host": "-oProxyCommand=x"}, {"host": "a b"}, {"port": 0}, {"port": "5432"}, {"dbname": "d;x"},
                     {"passfile": os.path.join(self.dir.name, "nope")}, {"sslmode": "disable"}, {"sslmode": "prefer"}, {"extra": 1}, {"psql": os.path.join(self.dir.name, "none")}):
            with self.assertRaises(look_reader.LookError, msg=str(over)):
                look_reader.load_config(self.write(**over))

    @unittest.skipIf(os.name == "nt", "file modes")
    def test_a_password_file_others_can_read_is_refused(self):
        os.chmod(self.pw, 0o644)
        with self.assertRaises(look_reader.LookError):
            look_reader.load_config(self.write())

    def test_the_collector_refuses_to_start_on_a_bad_look_config(self):
        a = type("A", (), {"look_db": self.write(user="postgres")})()
        # the same check build_collector makes, without the age key it needs first
        with self.assertRaises(look_reader.LookError):
            look_reader.Reader(look_reader.load_config(a.look_db))


class Run(Config):
    def reader(self, runner):
        return look_reader.Reader(look_reader.load_config(self.write()), runner=runner)

    def test_the_child_gets_the_account_the_one_statement_a_small_environment_and_no_password_on_the_command_line(self):
        seen = {}

        def runner(cmd, **kw):
            seen.update(cmd=cmd, kw=kw)
            return Done(ANSWER)
        look = self.reader(runner)(2377)
        self.assertEqual(look["helmetShown"], False)
        cmd, kw = seen["cmd"], seen["kw"]
        self.assertIn("acct=2377", cmd)
        self.assertEqual(kw["input"], look_reader.QUERY.encode())
        self.assertNotIn("secret", " ".join(cmd))
        self.assertEqual(kw["env"]["PGPASSFILE"], self.pw)
        self.assertEqual(kw["env"]["PGSSLMODE"], "verify-full")
        self.assertIn("default_transaction_read_only=on", kw["env"]["PGOPTIONS"])
        self.assertLessEqual(kw["timeout"], 10)
        self.assertFalse(set(kw["env"]) - {"PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "LANG", "LC_ALL", "PGPASSFILE", "PGSSLMODE", "PGCONNECT_TIMEOUT", "PGOPTIONS"})

    def test_only_an_account_number_is_ever_sent(self):
        calls = []
        r = self.reader(lambda cmd, **kw: calls.append(cmd) or Done(ANSWER))
        for bad in ("1; drop table x", "-1", "01", "", "٣", 12.5, None, "9" * 19, "1 2"):
            self.assertIsNone(r(bad), repr(bad))
        self.assertEqual(calls, [])
        self.assertIsNotNone(r("2377"))

    def test_a_failed_slow_huge_or_odd_read_is_none_and_counted(self):
        for runner in (lambda c, **k: Done(b"", 2), lambda c, **k: Done(b"x" * (look_reader.MAX_ANSWER + 1)), lambda c, **k: Done(b"nonsense"),
                       lambda c, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("psql", 10)), lambda c, **k: (_ for _ in ()).throw(OSError("no psql"))):
            r = self.reader(runner)
            self.assertIsNone(r(1))
            self.assertEqual(r.failures, 1)


class Stub:
    """A console with one player and nothing else: the search row names the account."""
    def get(self, path, params=None):
        if path == "/api/players/search":
            return 200, {"rows": [{"actor_id": "501", "account_id": "2377", "character_name": "Tester"}]}
        if path == "/api/players/501":
            return 200, {"player": {"actor_id": "501", "faction_assigned": False}}
        return 404, {}


class Player(unittest.TestCase):
    def test_the_look_is_read_for_the_pinned_character_only_with_its_own_account_number(self):
        asked = []
        got = console_api.portal_player(Stub(), "Tester", actor_id="501", look=lambda account: asked.append(account) or look_reader.shape(ANSWER))
        self.assertEqual(asked, [2377])
        self.assertEqual(got["player"]["look"]["eyesOfIbad"], True)
        self.assertRegex(got["player"]["look"]["observedAt"], r"^\d{4}-\d\d-\d\dT")

    def test_a_character_found_only_by_name_or_a_failed_read_gets_no_look(self):
        asked = []
        self.assertNotIn("look", console_api.portal_player(Stub(), "Tester", look=lambda a: asked.append(a))["player"])
        self.assertEqual(asked, [])
        notes = []
        got = console_api.portal_player(Stub(), "Tester", notes.append, actor_id="501", look=lambda a: None)
        self.assertNotIn("look", got["player"])
        self.assertTrue(any("look settings" in n for n in notes))

    def test_the_hosted_allow_list_keeps_the_look_and_nothing_with_an_id_in_its_name(self):
        feed = {"observedAt": "2026-12-08T19:00:00+00:00", "player": {"overview": {"characterName": "Tester"}, "look": dict(look_reader.shape(ANSWER), observedAt="2026-12-08T19:00:00+00:00", extra="x")}}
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


if __name__ == "__main__":
    unittest.main()
