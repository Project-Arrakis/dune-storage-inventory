"""The portal's theme table (issue 87): tools/build_portal_themes.py maps the Dune Docker Console themes in tools/themes.json onto the
portal's colour names. These keep the generated files in step with their source, so a theme added or changed in tools/themes.json cannot
reach the page without the table, the stylesheet, the list of ids and the contrast test all seeing it. (The contrast itself, for every
theme, is portal/tests/contrast.test.mjs.)
"""
import json, os, re, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(ROOT, "tools"), ROOT]

import build_portal_themes as gen  # noqa: E402
import hosted_pilot  # noqa: E402


_MAPPED = {}


def mapped(theme):
    """map_theme is a search; each theme is mapped once for the whole file."""
    if theme["id"] not in _MAPPED:
        _MAPPED[theme["id"]] = gen.map_theme(theme)
    return _MAPPED[theme["id"]]


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", newline="") as f:
        return f.read()


class PortalThemes(unittest.TestCase):
    def setUp(self):
        self.themes = json.loads(read("tools", "themes.json"))

    def test_the_generated_files_are_in_step_with_tools_themes_json(self):
        css, js, md = gen.build()
        for name, path, text in (("css", ("portal", "css", "themes.css"), css), ("js", ("portal", "js", "themetable.js"), js), ("doc", ("docs", "PORTAL-THEMES.md"), md)):
            self.assertTrue(gen.same(read(*path), text), "%s is out of date: run python tools/build_portal_themes.py" % "/".join(path))

    def test_every_console_theme_has_a_block_a_table_entry_and_a_swatch(self):
        css, table = read("portal", "css", "themes.css"), read("portal", "js", "themetable.js")
        ids = [t["id"] for t in self.themes]
        self.assertEqual(sorted(re.findall(r':root\[data-theme="([a-z0-9-]+)"\]', css)), sorted(ids))
        in_table = re.findall(r'"id": "([a-z0-9-]+)"', table)
        self.assertEqual(in_table[:2], ["dark", "light"])  # the built-in pair first: the default pair and the system's two answers
        self.assertEqual(sorted(in_table[2:]), sorted(ids))
        swatched = re.findall(r'\.theme-card\[data-id="([a-z0-9-]+)"\]', css)
        self.assertEqual(sorted(swatched), sorted(ids + ["dark", "light"]))
        for t in self.themes:
            self.assertIn('"name": %s' % json.dumps(t["name"], ensure_ascii=False), table)

    def test_no_console_theme_collides_with_the_built_in_pair_and_ids_are_plain(self):
        ids = [t["id"] for t in self.themes]
        self.assertEqual(len(ids), len(set(ids)))
        for i in ids:
            self.assertRegex(i, r"^[a-z0-9][a-z0-9-]*$")
        self.assertFalse({"dark", "light", "system"} & set(ids))

    def test_the_built_in_pair_is_still_the_default_and_stays_in_tokens_css(self):
        tokens = read("portal", "css", "tokens.css")
        self.assertIn(":root {", tokens)
        self.assertIn(':root[data-theme="light"]', tokens)
        self.assertNotIn(':root[data-theme="dark"]', read("portal", "css", "themes.css"))
        self.assertNotIn(':root[data-theme="light"]', read("portal", "css", "themes.css"))

    def test_the_generator_pulls_a_failing_colour_on_every_surface_and_never_drops_a_theme(self):
        self.assertEqual(len(self.themes), 66)
        for t in self.themes:
            tokens, report = mapped(t)
            d = dict(tokens)
            surfaces = [gen.parse(d[n]) for n in ("--c-ground", "--c-panel", "--c-raised", "--c-sunken", "--c-lift", "--c-hover")]
            for name in ("--c-text", "--c-dim", "--c-gold", "--c-spice", "--c-ok", "--c-warn", "--c-bad"):
                for g in surfaces:  # the lift and the hover shade too: a hovered button keeps its text and status chips
                    self.assertGreaterEqual(gen.ratio(gen.parse(d[name]), g), 4.5, "%s %s" % (t["id"], name))
            for name in ("--c-rule", "--c-focus"):
                for g in surfaces:
                    self.assertGreaterEqual(gen.ratio(gen.parse(d[name]), g), 3.0, "%s %s" % (t["id"], name))
            for g in surfaces[:4]:
                self.assertGreaterEqual(gen.ratio(gen.parse(d["--c-grid"]), g), 3.0, "%s --c-grid" % t["id"])
            self.assertLessEqual(report["darkened"], int(gen.MAX_DARKEN * 100))

    def test_the_accent_and_the_heading_colour_are_told_apart_in_every_theme(self):
        for t in self.themes:
            tokens, report = mapped(t)
            d = dict(tokens)
            k = {n: gen.parse(v) for n, v in t["tokens"].items() if not v.startswith("rgba")}
            need = min(gen.MIN_SPICE_GOLD, gen.ratio(gen.rnd(k["--accent"]), gen.rnd(k["--title"])))
            self.assertTrue(report["distinct"], t["id"])
            self.assertGreaterEqual(gen.ratio(gen.parse(d["--c-spice"]), gen.parse(d["--c-gold"])), need, t["id"])

    def test_a_colour_that_already_passes_is_not_moved(self):
        # the accent is only pulled while it fails somewhere: a theme whose accent needs no pull keeps it exactly
        moved_nothing = [t for t in self.themes if not [m for m in mapped(t)[1]["pulled"] if m[0] == "--c-spice"]]
        self.assertTrue(moved_nothing)
        for t in moved_nothing:
            self.assertEqual(dict(mapped(t)[0])["--c-spice"], gen.hexof(gen.rnd(gen.parse(t["tokens"]["--accent"]))), t["id"])

    def test_the_doc_states_the_real_limits_and_figures(self):
        md = read("docs", "PORTAL-THEMES.md")
        self.assertIn("Largest move / total", md)
        self.assertIn("Kept apart", md)
        self.assertIn("Safari 13", md)
        self.assertIn("Two tabs", md)
        self.assertNotIn("at most 30 in total", md)

    def test_a_pale_theme_that_cannot_hold_its_accent_gets_darker_surfaces_and_keeps_the_accent_hue(self):
        import colorsys
        theme = next(t for t in self.themes if t["id"] == "house-alexin")
        tokens, report = mapped(theme)
        self.assertGreater(report["darkened"], 0)
        hue = lambda c: colorsys.rgb_to_hsv(*[x / 255 for x in c])[0]
        before, after = gen.parse(theme["tokens"]["--accent"]), gen.parse(dict(tokens)["--c-spice"])
        self.assertLess(min(abs(hue(before) - hue(after)), 1 - abs(hue(before) - hue(after))), 0.04)  # a lighter tint of the same colour, not a white accent
        self.assertLess(min(after), 200)

    def test_the_new_files_are_ones_the_hosted_page_may_serve_to_a_signed_in_visitor(self):
        for path in ("/portal/css/themes.css", "/portal/js/themetable.js", "/portal/js/themepicker.js"):
            self.assertTrue(hosted_pilot.STATIC.fullmatch(path), path)

    def test_the_hosted_index_page_carries_the_theme_files_and_the_picker_button(self):
        index = read("portal", "index.html")
        self.assertIn('<link rel="stylesheet" href="css/themes.css">', index)
        self.assertLess(index.index("js/themetable.js"), index.index("js/theme.js"))  # the list is there before the head script reads it
        self.assertIn('id="theme-open"', index)


if __name__ == "__main__":
    unittest.main()
