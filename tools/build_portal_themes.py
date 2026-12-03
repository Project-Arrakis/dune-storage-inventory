#!/usr/bin/env python3
"""Generate the portal's theme table from the Dune Docker Console themes in tools/themes.json.

Colour themes and styling from Dune Docker Console, (c) 2026 RedBlink, MIT licence (see THIRD_PARTY_NOTICES.md).

The portal has its own colour names (portal/css/tokens.css: --c-ground, --c-panel, ...). Each Console theme's roles are mapped onto
those names here, then every colour that carries text, an edge or a focus ring is pulled toward the text side just far enough to
meet the portal's ratios (text 4.5:1 on every ground, control edges and plot lines 3:1, focus ring 3:1). No theme is dropped.
What was changed beyond small pulls is listed in docs/PORTAL-THEMES.md, so a reader can see exactly which themes were adjusted.

Writes three files, all generated (do not edit by hand; tests/test_portal_themes.py keeps them in step with tools/themes.json):
  portal/css/themes.css      one :root[data-theme="<id>"] block per Console theme (the page only sets the data-theme attribute,
                             so the strict content security policy needs no inline style)
  portal/js/themetable.js    the closed list of theme ids, names, groups and swatches (the picker and js/theme.js read it)
  docs/PORTAL-THEMES.md      the mapping and the list of adjusted themes

Usage: python tools/build_portal_themes.py [--check]   (--check writes nothing and exits 1 if the files are out of date)
"""
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "tools", "themes.json")
TOKENS_CSS = os.path.join(ROOT, "portal", "css", "tokens.css")
OUT_CSS = os.path.join(ROOT, "portal", "css", "themes.css")
OUT_JS = os.path.join(ROOT, "portal", "js", "themetable.js")
OUT_DOC = os.path.join(ROOT, "docs", "PORTAL-THEMES.md")

GROUP_ORDER = ["Default", "Console palettes", "Dune factions", "Houses", "Outfits and dyes"]
PORTAL_GROUP = "Imperium"
TEXT_RATIO, EDGE_RATIO, FOCUS_RATIO = 4.5, 3.0, 3.0
MAX_DARKEN = 0.6      # the most the panel surfaces are darkened toward the ground, so a Console accent colour can keep its hue
STEP_DARKEN = 0.05
MAX_PULL_SUM = 30     # the accent and status colours may be pulled this far in total before the surfaces start to darken
MATERIAL = 16         # an accent or status colour that moved by this much in any channel counts as adjusted in the report
ACCENTS = ("--c-spice", "--c-gold", "--c-ok", "--c-warn", "--c-bad")

# ---- colour arithmetic (the same formulas as portal/tests/contrast.test.mjs, on colours rounded to 8 bits) ----


def parse(value):
    value = value.strip()
    m = re.fullmatch(r"#([0-9a-fA-F]{6})", value)
    if m:
        return tuple(int(m.group(1)[i:i + 2], 16) for i in (0, 2, 4))
    raise ValueError("not a six-digit hex colour: %r" % value)


def rnd(c):
    return tuple(int(round(x)) for x in c)


def hexof(rgb):
    return "#" + "".join("%02x" % max(0, min(255, int(round(c)))) for c in rgb)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def lum(rgb):
    def chan(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (chan(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def over(rgb, alpha, base):
    """A colour at some opacity laid over a base, rounded to 8 bits the way the test does."""
    return tuple(int(math.floor(rgb[i] * alpha + base[i] * (1 - alpha) + .5)) for i in range(3))   # half rounds up, as Math.round does


def rgba(rgb, alpha):
    return "rgba(%d, %d, %d, %s)" % (rgb[0], rgb[1], rgb[2], ("%g" % alpha).lstrip("0"))


def distance(a, b):
    return max(abs(a[i] - b[i]) for i in range(3))


def settle(colour, surfaces, need, toward):
    """Pull colour toward `toward` in 1/40 steps until it reaches `need` on every surface. Returns (hex, moved)."""
    start = rnd(colour)
    worst = lambda c: min(ratio(c, s) for s in surfaces)
    if worst(start) >= need:
        return hexof(start), False
    for step in range(1, 41):
        candidate = rnd(mix(start, toward, step / 40))
        if worst(candidate) >= need:
            return hexof(candidate), True
    return hexof(toward), True


# ---- the mapping ----


def map_theme(theme, darken=None):
    """Return (tokens in the order tokens.css lists them, report) for one Console theme.

    report = {"darkened": percent the panel surfaces were darkened, "pulled": [(name, from, to, how far)]}. With darken=None the
    least darkening is chosen that keeps the five accent and status colours close to their own value."""
    if darken is None:
        for i in range(int(round(MAX_DARKEN / STEP_DARKEN)) + 1):
            t = i * STEP_DARKEN
            _, report = map_theme(theme, t)
            if sum(m[3] for m in report["pulled"] if m[0] in ACCENTS) <= MAX_PULL_SUM:
                break
        return map_theme(theme, t)
    k = {name: parse(value) for name, value in theme["tokens"].items() if not value.startswith("rgba")}
    black, white = (0, 0, 0), (255, 255, 255)
    ground, text = k["--bg"], k["--text"]
    toward = white if lum(ground) < 0.4 else black
    panel = mix(k["--panel"], ground, darken)
    raised = mix(k["--surface-a"], ground, darken)
    sunken = mix(ground, black, .35)
    lift = mix(panel, text, .04)
    hover = mix(raised, text, .10)
    grounds = [rnd(x) for x in (ground, panel, raised, sunken)]
    plain = grounds + [rnd(lift), rnd(hover)]
    pulled = []

    def fix(name, colour, surfaces, need):
        out, did = settle(colour, surfaces, need, toward)
        if did:
            pulled.append((name, hexof(rnd(colour)), out, distance(rnd(colour), parse(out))))
        return out

    c_ok = fix("--c-ok", k["--success-text"], grounds, TEXT_RATIO)
    c_warn = fix("--c-warn", k["--warning"], grounds, TEXT_RATIO)
    c_bad = fix("--c-bad", k["--danger-text"], grounds, TEXT_RATIO)
    warn_i, bad_i = parse(c_warn), parse(c_bad)

    def washes_for(spice_rgb, gold_rgb):
        """The panel with each wash laid over it: text drawn on a wash must still read."""
        spec = ((spice_rgb, .06), (spice_rgb, .12), (spice_rgb, .22), (warn_i, .07), (bad_i, .08), (gold_rgb, .08))
        return [over(rgb, a, grounds[1]) for rgb, a in spec]

    # the accent and the heading colour each sit on washes made of themselves, so they are pulled together, a step at a time, until
    # both pass on the grounds and on every wash
    spice0, gold0 = rnd(k["--accent"]), rnd(k["--title"])
    pull = lambda c0, n: rnd(mix(c0, toward, n / 40))
    i = j = 0
    while True:
        spice, gold = pull(spice0, i), pull(gold0, j)
        washes = washes_for(spice, gold)
        spice_ok = min(ratio(spice, x) for x in grounds + washes) >= TEXT_RATIO
        gold_ok = min(ratio(gold, x) for x in plain + washes) >= TEXT_RATIO
        if (spice_ok and gold_ok) or (i >= 40 and j >= 40):
            break
        if not spice_ok and i < 40:
            i += 1
        elif not gold_ok and j < 40:
            j += 1
        else:
            i, j = min(40, i + 1), min(40, j + 1)
    c_spice, c_gold = hexof(spice), hexof(gold)
    for name, first, last in (("--c-spice", spice0, spice), ("--c-gold", gold0, gold)):
        if first != last:
            pulled.append((name, hexof(first), hexof(last), distance(first, last)))
    spice_i = spice
    on_text = plain + washes_for(spice_i, gold)
    c_text = fix("--c-text", text, on_text, TEXT_RATIO)
    c_dim = fix("--c-dim", k["--muted"], on_text, TEXT_RATIO)
    edge = settle(mix(k["--border-strong"], text, .15), grounds, EDGE_RATIO, toward)[0]
    grid = settle(k["--border-strong"], grounds, EDGE_RATIO, toward)[0]
    focus_from = k["--accent-strong"] if ratio(k["--accent-strong"], rnd(panel)) >= ratio(k["--accent"], rnd(panel)) else k["--title"]
    focus = settle(focus_from, grounds, FOCUS_RATIO, toward)[0]
    bar1, bar2, bar3 = mix(k["--accent"], ground, .3), k["--accent"], mix(k["--accent"], text, .55)

    tokens = [
        ("--c-ground", hexof(ground)), ("--c-panel", hexof(panel)), ("--c-raised", hexof(raised)), ("--c-sunken", hexof(sunken)),
        ("--c-lift", hexof(lift)), ("--c-hover", hexof(hover)), ("--c-scrim", rgba(black, .72)),
        ("--c-art", hexof(mix(ground, panel, .5))),
        ("--c-rule", edge), ("--c-hair", hexof(k["--border"])), ("--c-grid", grid), ("--c-bronze", hexof(k["--accent"])),
        ("--c-text", c_text), ("--c-dim", c_dim),
        ("--c-spice", c_spice), ("--c-gold", c_gold), ("--c-glow", rgba(spice_i, .34)), ("--c-focus", focus),
        ("--c-ok", c_ok), ("--c-warn", c_warn), ("--c-bad", c_bad),
        ("--w-spice-soft", rgba(spice_i, .06)), ("--w-spice", rgba(spice_i, .12)), ("--w-spice-strong", rgba(spice_i, .22)),
        ("--w-warn", rgba(warn_i, .07)), ("--w-bad", rgba(bad_i, .08)), ("--w-gold", rgba(gold, .08)),
        ("--w-glow", rgba(spice_i, .09)),
        ("--bar-1", hexof(bar1)), ("--bar-2", hexof(bar2)), ("--bar-3", hexof(bar3)),
    ]
    return tokens, {"darkened": int(round(darken * 100)), "pulled": pulled}


def order(themes):
    rank = {g: i for i, g in enumerate(GROUP_ORDER)}
    return sorted(themes, key=lambda t: (rank.get(t["group"], len(rank)), t["name"].lower()))


def portal_pair():
    """The two built-in themes' swatches, read from tokens.css so they cannot drift."""
    with open(TOKENS_CSS, encoding="utf-8", newline="") as f:
        css = f.read()
    cut = css.rindex(':root[data-theme="light"]')

    def pick(block):
        return [re.search(re.escape(n) + r":\s*(#[0-9a-fA-F]{6})", block).group(1).lower() for n in ("--c-ground", "--c-panel", "--c-spice", "--c-gold")]
    return pick(css[:cut]), pick(css[cut:])


def build():
    themes = json.load(open(SOURCE, encoding="utf-8"))
    ids = [t["id"] for t in themes]
    assert len(ids) == len(set(ids)), "duplicate theme id"
    for t in themes:
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]*", t["id"]), t["id"]
        assert t["id"] not in ("dark", "light", "system"), "id %s collides with a built-in theme" % t["id"]
    css = ["/* GENERATED by tools/build_portal_themes.py from tools/themes.json. Do not edit by hand.",
           "   The Console's colour themes (Dune Docker Console, (c) 2026 RedBlink, MIT licence), mapped onto the portal's colour names. The",
           "   built-in pair (dark \"Arrakis night\", light \"Dayside\") stays in tokens.css. Only colour names are set here, never a size or a font. */"]
    entries, adjusted, swatches = [], [], {}
    for t in order(themes):
        tokens, report = map_theme(t)
        lines = [":root[data-theme=\"%s\"] {" % t["id"], "  color-scheme: dark;"] + ["  %s: %s;" % kv for kv in tokens] + ["}"]
        css.append("\n".join(lines))
        d = dict(tokens)
        entries.append({"id": t["id"], "name": t["name"], "group": t["group"]})
        swatches[t["id"]] = [d["--c-ground"], d["--c-panel"], d["--c-spice"], d["--c-gold"]]
        if report["darkened"] or any(m[3] >= MATERIAL for m in report["pulled"] if m[0] in ACCENTS):
            adjusted.append((t, report))
    dark, light = portal_pair()
    builtin = [{"id": "dark", "name": "Arrakis night", "group": PORTAL_GROUP},
               {"id": "light", "name": "Dayside", "group": PORTAL_GROUP}]
    swatches["dark"], swatches["light"] = dark, light
    # a swatch is four colours in a card of the picker; set as custom properties here because the page may carry no inline style
    css.append("/* The four swatches of each theme's card in the picker (ground, panel, accent, heading): colours of other themes, shown, not applied. */")
    for tid in ["dark", "light"] + [e["id"] for e in entries]:
        css.append(".theme-card[data-id=\"%s\"] { %s }" % (tid, " ".join("--sw-%d: %s;" % (i + 1, c) for i, c in enumerate(swatches[tid]))))
    js = ["// GENERATED by tools/build_portal_themes.py from tools/themes.json. Do not edit by hand.",
          "// The closed list of themes the page knows: the built-in pair first, then the Dune Docker Console's themes (c) 2026 RedBlink, MIT.",
          "// js/theme.js accepts only an id from this list; the picker (js/themepicker.js) draws it. Plain script: it sets one global name.",
          "// The built-in pair is in the group \"%s\"; the rest keep the Console's own group names and order." % PORTAL_GROUP,
          "window.IMPERIUM_THEMES = Object.freeze([",
          ",\n".join("  " + json.dumps(e, separators=(", ", ": "), ensure_ascii=False) for e in builtin + entries),
          "]);"]
    return "\n".join(css) + "\n", "\n".join(js) + "\n", doc(themes, adjusted, len(entries))


def doc(themes, adjusted, count):
    lines = [
        "# Portal themes (generated)",
        "",
        "Generated by `tools/build_portal_themes.py` from `tools/themes.json`; do not edit by hand. The Console's colour themes are",
        "(c) 2026 RedBlink, MIT licence (see `THIRD_PARTY_NOTICES.md`).",
        "",
        "The portal ships the built-in pair (dark \"Arrakis night\", light \"Dayside\"; `portal/css/tokens.css`) and the **%d** Dune Docker Console themes" % count,
        "(`portal/css/themes.css`). Every one of them is held to the same ratios by `portal/tests/contrast.test.mjs`: text 4.5:1 on every ground,",
        "control edges and plot lines 3:1, focus ring 3:1.",
        "",
        "## Mapping",
        "",
        "| Portal name | From the Console theme |",
        "| --- | --- |",
        "| `--c-ground`, `--c-panel`, `--c-raised` | `--bg`, `--panel`, `--surface-a` (panel and raised darkened toward the ground where needed, see below) |",
        "| `--c-sunken` | `--bg` darkened 35% |",
        "| `--c-lift`, `--c-hover` | the panel and raised surfaces lightened toward the text colour (4% and 10%) |",
        "| `--c-art` | halfway between `--bg` and the panel |",
        "| `--c-hair` | `--border` |",
        "| `--c-rule`, `--c-grid` | `--border-strong` (rule: 15% toward the text colour) |",
        "| `--c-text`, `--c-dim` | `--text`, `--muted` |",
        "| `--c-spice`, `--c-bronze`, `--c-glow`, washes, bars | `--accent` |",
        "| `--c-gold` | `--title` |",
        "| `--c-focus` | `--accent-strong` or `--title`, whichever stands out more on the panel |",
        "| `--c-ok`, `--c-warn`, `--c-bad` | `--success-text`, `--warning`, `--danger-text` |",
        "",
        "## How a theme is made to pass",
        "",
        "1. A colour that carries text, an edge or the focus ring and misses its ratio on a ground it sits on is pulled toward white in 1/40",
        "   steps until it passes. Text, quiet text, edges and the focus ring are pulled by whatever small amount that takes; that is not listed",
        "   below, because it does not change what the theme looks like. The accent and heading colours are also pulled until they read on the",
        "   washes laid over the panel (the pressed button, the selected row, the winning house), which are made of those same colours.",
        "2. Some Console themes (the Houses above all) use a mid-grey panel, and no accent of their own hue can be read as text on it: pulling",
        "   it far enough would turn the accent near-white. For those the panel and raised surfaces are darkened toward the ground, in steps of",
        "   %d%% up to %d%%, just far enough that the accent and status colours move by at most %d in total; whatever is left is pulled as in step 1."
        % (round(STEP_DARKEN * 100), round(MAX_DARKEN * 100), MAX_PULL_SUM),
        "",
        "## Themes that were adjusted",
        "",
        "A theme is listed when its panel surfaces were darkened, or when one of its accent or status colours (`--c-spice`, `--c-gold`, `--c-ok`,",
        "`--c-warn`, `--c-bad`) moved by %d or more in any channel. **%d of %d** Console themes are listed; the other %d needed only the small pulls of step 1."
        % (MATERIAL, len(adjusted), len(themes), len(themes) - len(adjusted)),
        "",
        "| Theme | Surfaces darkened | Accent and status colours pulled (from, to) |",
        "| --- | --- | --- |",
    ]
    for t, report in adjusted:
        moves = "; ".join("`%s` %s to %s" % m[:3] for m in report["pulled"] if m[0] in ACCENTS and m[3] >= MATERIAL) or "none"
        lines.append("| %s (`%s`) | %s | %s |" % (t["name"], t["id"], ("%d%%" % report["darkened"]) if report["darkened"] else "no", moves))
    return "\n".join(lines) + "\n"


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def same(a, b):
    """Two texts are the same when only their line endings differ: git stores the files with LF and a Windows checkout may turn them into CRLF."""
    return a.replace("\r\n", "\n") == b.replace("\r\n", "\n")


def main(argv):
    css, js, md = build()
    outputs = ((OUT_CSS, css), (OUT_JS, js), (OUT_DOC, md))
    if "--check" in argv:
        stale = [p for p, text in outputs if not os.path.exists(p) or not same(read(p), text)]
        for p in stale:
            print("out of date: " + os.path.relpath(p, ROOT))
        return 1 if stale else 0
    for p, text in outputs:
        with open(p, "w", encoding="utf-8", newline="\n") as f:   # LF, as git stores the files
            f.write(text)
        print("wrote " + os.path.relpath(p, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
