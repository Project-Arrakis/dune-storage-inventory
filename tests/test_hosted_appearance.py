"""The Appearance tab's routes on the pilot server (tools/hosted_pilot.py): ownership, the pictures, what leaves the server, and what happens when a
player deletes their data. Everything goes through the real HTTP layer on a loopback port; Steam's answer is a stub."""
import hashlib, json, os, shutil, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import appearance, hosted_pilot  # noqa: E402
import test_appearance as ta  # noqa: E402  (its helpers only)
from test_hosted_pilot import Browser, Env, STEAM_A, STEAM_B  # noqa: E402


def stem_of(env, tag):
    return appearance.stem_of(env.tokens[tag])


def put_inventory(env, tag, rows=None, gear_read=ta.T1, observed=ta.T2):
    """Give the player's dataset file a gear section (the collector's read), as the collector would have written it."""
    path = os.path.join(env.datasets, env.tokens[tag])
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["observedAt"] = observed
    data["player"]["inventory"] = ta.dataset(rows, observed, gear_read)["player"]["inventory"]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))


def put_captures(caps, stem, entries, bodies=None, **prefs):
    folder = os.path.join(caps, stem)
    os.makedirs(folder, exist_ok=True)
    for e in entries:
        with open(os.path.join(folder, "i%d.webp" % e["n"]), "wb") as f:
            f.write((bodies or {}).get(e["n"], ta.fake_webp(bytes([e["n"]]))))
    with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "images": entries, "preferences": prefs}, f)
    return folder


class Routes(unittest.TestCase):
    def setUp(self):
        self.caps = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.caps, True)
        self.env = Env(self, app_kw={"captures": self.caps})
        for tag in ("Aaa", "Bbb"):
            put_inventory(self.env, tag)
        self.a_entries = [ta.entry(1, "avatar", "hooded"), ta.entry(2, "card", "hooded"), ta.entry(3, "card", "unhooded", approved=False)]
        self.b_entries = [ta.entry(1, "avatar", "unhooded", seed=b"B-only")]
        put_captures(self.caps, stem_of(self.env, "Aaa"), self.a_entries)
        put_captures(self.caps, stem_of(self.env, "Bbb"), self.b_entries, {1: ta.fake_webp(b"B-only")})
        self.a, self.b = Browser(self.env), Browser(self.env)
        self.assertEqual(self.env.sign_in(self.a, STEAM_A)[0][0], 303)
        self.assertEqual(self.env.sign_in(self.b, STEAM_B)[0][0], 303)

    def test_each_player_gets_their_own_answer_and_their_own_pictures_only(self):
        status, headers, body = self.a.get("/portal/data/d1/appearance.json")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json")
        self.assertEqual(headers["cache-control"], "no-store")
        a = json.loads(body)
        self.assertEqual([i["src"] for i in a["images"]], ["appearance/i1.webp", "appearance/i2.webp"])   # the waiting picture 3 is not listed
        self.assertEqual(a["defaults"]["variant"], "hooded")
        status, headers, jpg = self.a.get("/portal/data/d1/appearance/i1.webp")
        self.assertEqual((status, headers["content-type"]), (200, "image/webp"))
        self.assertEqual(jpg, ta.fake_webp(bytes([1])))
        b = json.loads(self.b.get("/portal/data/d1/appearance.json")[2])
        self.assertEqual([i["variant"] for i in b["images"]], ["unhooded"])
        self.assertEqual(self.b.get("/portal/data/d1/appearance/i1.webp")[2], ta.fake_webp(b"B-only"))
        self.assertEqual(self.b.get("/portal/data/d1/appearance/i2.webp")[0], 404)                         # A's number 2 is not B's

    def test_a_waiting_picture_and_other_positions_and_visitors_get_nothing(self):
        for path in ("/portal/data/d1/appearance/i3.webp", "/portal/data/d2/appearance.json", "/portal/data/d2/appearance/i1.webp",
                     "/portal/data/d99/appearance.json", "/portal/data/d1/appearance/i9.webp"):
            self.assertEqual(self.a.get(path)[0], 404, path)
        visitor = Browser(self.env)
        for path in ("/portal/data/d1/appearance.json", "/portal/data/d1/appearance/i1.webp", "/classic/data/d1/appearance.json"):
            status, _, body = visitor.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"appearance/i", body)

    def test_the_path_names_a_position_and_a_number_and_nothing_else(self):
        token_b = self.env.tokens["Bbb"]
        for path in ("/portal/data/d1/appearance/../../d2.json", "/portal/data/d1/appearance/%2e%2e/i1.webp", "/portal/data/d1/appearance/i01.webp",
                     "/portal/data/d1/appearance/i1.WEBP", "/portal/data/d1/appearance/i1.webp/x", "/portal/data/d1/appearance/i100.webp",
                     "/portal/data/d0/appearance.json", "/portal/data/d1/appearance/%s" % token_b, "/portal/data/d1/appearance/%s.webp" % token_b[:-5],
                     "/portal/data/d1/appearance/manifest.json", "/portal/data/d1/appearance.json/x", "/portal/data/d1/Appearance.json"):
            status, _, body = self.a.get(path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"B-only", body)

    def test_a_query_or_header_naming_a_player_changes_nothing(self):
        status, _, body = self.a.get("/portal/data/d1/appearance.json?player=Bbb&token=%s" % self.env.tokens["Bbb"], headers={"X-Player": "Bbb"})
        self.assertEqual(status, 200)
        self.assertEqual([i["variant"] for i in json.loads(body)["images"]], ["hooded", "hooded"])

    def test_the_classic_address_is_the_same_route(self):
        self.assertEqual(self.a.get("/classic/data/d1/appearance.json")[0], 200)
        self.assertEqual(self.a.get("/classic/data/d1/appearance/i1.webp")[0], 200)

    def test_a_repeat_with_the_etag_is_a_304_and_the_picture_is_private_and_not_sniffed(self):
        status, headers, _ = self.a.get("/portal/data/d1/appearance/i1.webp")
        self.assertEqual(headers["cache-control"], "private, no-cache")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(headers["cross-origin-resource-policy"], "same-origin")
        self.assertEqual(headers["vary"], "Cookie")
        status, _, body = self.a.get("/portal/data/d1/appearance/i1.webp", headers={"If-None-Match": headers["etag"]})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(self.a.get("/portal/data/d1/appearance/i1.webp", headers={"If-None-Match": '"other"'})[0], 200)

    def test_the_answer_holds_gear_but_no_backpack_item_no_schematic_and_no_row_field(self):
        text = self.a.get("/portal/data/d1/appearance.json")[2].decode()
        a = json.loads(text)
        self.assertEqual([e["item"] for e in a["gear"]["equipped"]], ["Light_Helmet", "Light_Top", "Light_Boots", "StillsuitBody"])
        self.assertEqual([w["item"] for w in a["gear"]["weapons"]], ["Maula_Pistol", "Sword_A"])
        for needle in (ta.BACKPACK_ONLY, ta.SCHEMATIC_ONLY, "stacks", "durability", "steam", STEAM_A, STEAM_B, self.env.tokens["Aaa"], self.env.tokens["Bbb"], "CharBbb"):
            self.assertNotIn(needle, text, needle)

    def test_without_a_captures_folder_the_tab_gets_the_gear_and_no_pictures(self):
        env = Env(self)  # started without --captures
        put_inventory(env, "Aaa")
        browser = Browser(env)
        self.assertEqual(env.sign_in(browser, STEAM_A)[0][0], 303)
        a = json.loads(browser.get("/portal/data/d1/appearance.json")[2])
        self.assertEqual(a["images"], [])
        self.assertEqual(len(a["gear"]["equipped"]), 4)
        self.assertEqual(browser.get("/portal/data/d1/appearance/i1.webp")[0], 404)

    def test_a_dataset_with_no_gear_read_says_gear_is_not_reported(self):
        env = Env(self, app_kw={"captures": self.caps})
        browser = Browser(env)
        self.assertEqual(env.sign_in(browser, STEAM_A)[0][0], 303)
        a = json.loads(browser.get("/portal/data/d1/appearance.json")[2])
        self.assertIsNone(a["gear"])
        self.assertIsNone(a["displayWeapon"])

    def test_a_picture_changed_on_disk_after_approval_is_not_served(self):
        with open(os.path.join(self.caps, stem_of(self.env, "Aaa"), "i1.webp"), "wb") as f:
            f.write(ta.fake_webp(b"\x63"))   # the same size, another content
        self.assertEqual(self.a.get("/portal/data/d1/appearance/i1.webp")[0], 404)
        self.assertEqual(self.a.get("/portal/data/d1/appearance/i2.webp")[0], 200)

    def test_a_broken_manifest_shows_no_pictures_and_still_the_gear(self):
        with open(os.path.join(self.caps, stem_of(self.env, "Aaa"), "manifest.json"), "w") as f:
            f.write("{nope")
        a = json.loads(self.a.get("/portal/data/d1/appearance.json")[2])
        self.assertEqual(a["images"], [])
        self.assertEqual(len(a["gear"]["equipped"]), 4)
        self.assertEqual(self.a.get("/portal/data/d1/appearance/i1.webp")[0], 404)

    def test_the_answer_follows_the_gear_the_collector_last_wrote_and_says_when_it_was_read(self):
        put_inventory(self.env, "Aaa", [{"item": "Other_Cloak", "kind": "Gear", "slot": 0}, {"item": "Sword_A", "kind": "Loadout", "category": "Weapons", "slot": 0}],
                      gear_read=appearance.iso(self.env.clock() - 7200), observed=appearance.iso(self.env.clock() - 60))
        a = json.loads(self.a.get("/portal/data/d1/appearance.json")[2])
        self.assertEqual({i["state"] for i in a["images"]}, {"out-of-date"})
        self.assertFalse(a["gear"]["readAtLatestUpdate"])
        self.assertGreaterEqual(a["gear"]["ageSeconds"], 7200)
        self.assertEqual(a["displayWeapon"]["item"], "Sword_A")

    def test_the_log_names_no_path_no_picture_and_no_token(self):
        self.a.get("/portal/data/d1/appearance.json")
        self.a.get("/portal/data/d1/appearance/i1.webp")
        self.a.get("/portal/data/d1/appearance/i9.webp")
        log = self.env.logbuf.getvalue()
        self.assertIn("event=appearance", log)
        for needle in (".webp", "appearance/", "/portal", self.env.tokens["Aaa"], stem_of(self.env, "Aaa"), "CharAaa"):
            self.assertNotIn(needle, log, needle)

    def test_deleting_my_data_deletes_my_pictures_and_only_mine(self):
        mine, theirs = os.path.join(self.caps, stem_of(self.env, "Aaa")), os.path.join(self.caps, stem_of(self.env, "Bbb"))
        self.assertTrue(os.path.isdir(mine))
        status, _, _ = self.a.post("/unlink", {"confirm": "delete"})
        self.assertEqual(status, 303)
        self.assertFalse(os.path.exists(mine))
        self.assertTrue(os.path.isdir(theirs))
        self.assertEqual(self.b.get("/portal/data/d1/appearance/i1.webp")[0], 200)

    def test_the_sweep_removes_the_pictures_of_a_revoked_token_that_came_back(self):
        stem = stem_of(self.env, "Aaa")
        self.assertEqual(self.a.post("/unlink", {"confirm": "delete"})[0], 303)
        put_captures(self.caps, stem, self.a_entries)       # pushed back after the delete
        self.env.app.sweep()
        self.assertFalse(os.path.exists(os.path.join(self.caps, stem)))

    def test_the_captures_option_must_be_an_existing_folder(self):
        with self.assertRaises(ValueError):
            Env(self, app_kw={"captures": os.path.join(self.caps, "missing")})


if __name__ == "__main__":
    unittest.main()
