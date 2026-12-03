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
MAX_DARKEN = 0.9      # the most the panel surfaces are darkened toward the ground, so a Console accent colour can keep its hue
STEP_DARKEN = 0.05
MAX_PULL_SUM = 30     # the accent and heading colours may be pulled this far in total before the surfaces start to darken
MIN_SPICE_GOLD = 1.12  # the accent and the heading colour keep at least this contrast ratio between them (or the one the Console theme had)
MATERIAL = 16         # an accent or status colour that moved by this much in any channel counts as adjusted in the report
ACCENTS = ("--c-spice", "--c-gold", "--c-ok", "--c-warn", "--c-bad")
IDENTITY = ("--c-spice", "--c-gold")   # the colours that make a theme look like itself; the status colours may be pulled freely (they come with a word)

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


def map_theme(theme, darken=None, separate=True):
    """Return (tokens in the order tokens.css lists them, report) for one Console theme.

    report = {"darkened": percent the panel surfaces were darkened, "pulled": [(name, from, to, how far)], "distinct": spice and
    heading gold are still told apart}. With darken=None the least darkening is chosen at which the accent and heading colours
    stay close to their own value (MAX_PULL_SUM) and the accent and the heading colour come out distinct (MIN_SPICE_GOLD) without
    help. If no darkening up to MAX_DARKEN gets both, the one with the smallest total pull is kept and, with separate=True, the
    lighter of the two colours is pushed further toward the text side until they are told apart (the report says so)."""
    if darken is None:
        best = None
        for i in range(int(round(MAX_DARKEN / STEP_DARKEN)) + 1):
            t = i * STEP_DARKEN
            tokens, report = map_theme(theme, t, separate=False)
            pull = sum(m[3] for m in report["pulled"] if m[0] in IDENTITY)
            if pull <= MAX_PULL_SUM and report["distinct"]:
                return map_theme(theme, t)
            if best is None or (report["distinct"], -pull) > (best[1], -best[2]):
                best = (t, report["distinct"], pull)
        return map_theme(theme, best[0])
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
    plain = grounds + [rnd(lift), rnd(hover)]   # every surface a text colour can sit on (a hovered button is --c-hover)
    # The colours that carry text, each pulled toward the text side one step at a time, and only while it fails somewhere it is used.
    # The washes are made of the accent, status and heading colours themselves, so all are settled together until none fails.
    orig = {"--c-spice": rnd(k["--accent"]), "--c-gold": rnd(k["--title"]), "--c-ok": rnd(k["--success-text"]), "--c-warn": rnd(k["--warning"]),
            "--c-bad": rnd(k["--danger-text"]), "--c-text": rnd(text), "--c-dim": rnd(k["--muted"])}
    steps = {n: 0 for n in orig}
    need = min(MIN_SPICE_GOLD, ratio(orig["--c-spice"], orig["--c-gold"]))
    pushed = False
    pull = lambda n: rnd(mix(orig[n], toward, steps[n] / 40))

    def washes_for(c):
        """The panel with each wash laid over it (a wash replaces the background, so the panel is what shows through)."""
        spec = (("--w-spice-soft", c["--c-spice"], .06), ("--w-spice", c["--c-spice"], .12), ("--w-spice-strong", c["--c-spice"], .22),
                ("--w-warn", c["--c-warn"], .07), ("--w-bad", c["--c-bad"], .08), ("--w-gold", c["--c-gold"], .08))
        return {n: over(rgb, a, grounds[1]) for n, rgb, a in spec}

    while True:
        cur = {n: pull(n) for n in orig}
        washed = washes_for(cur)
        every, without_strong = list(washed.values()), [v for n, v in washed.items() if n != "--w-spice-strong"]
        failing = []
        for n in orig:
            # a status word (ok, warn, bad) is never set on the strong accent wash: the pressed button and the selected row show text, dim, gold, spice
            surfaces = plain + (without_strong if n in ("--c-ok", "--c-warn", "--c-bad") else every)
            if min(ratio(cur[n], s) for s in surfaces) < TEXT_RATIO:
                failing.append(n)
        moving = [n for n in failing if steps[n] < 40]
        if not moving:
            lighter = max(("--c-spice", "--c-gold"), key=lambda n: lum(cur[n]))
            if separate and ratio(cur["--c-spice"], cur["--c-gold"]) < need and steps[lighter] < 40:
                steps[lighter] += 1   # told apart by lightening the lighter of the two, never by darkening the other
                pushed = True
                continue
            break
        for n in moving:
            steps[n] += 1
    pulled = [(n, hexof(orig[n]), hexof(cur[n]), distance(orig[n], cur[n])) for n in orig if cur[n] != orig[n]]
    edge = settle(mix(k["--border-strong"], text, .15), plain, EDGE_RATIO, toward)[0]
    grid = settle(k["--border-strong"], grounds, EDGE_RATIO, toward)[0]
    focus_from = k["--accent-strong"] if ratio(k["--accent-strong"], rnd(panel)) >= ratio(k["--accent"], rnd(panel)) else k["--title"]
    focus = settle(focus_from, plain, FOCUS_RATIO, toward)[0]
    bar1, bar2, bar3 = mix(k["--accent"], ground, .3), k["--accent"], mix(k["--accent"], text, .55)
    spice_i, gold = cur["--c-spice"], cur["--c-gold"]
    # the accent (selected, pressed) and the heading colour must not collapse into one colour; a theme that never had two apart is not held to it
    distinct = ratio(spice_i, gold) >= need

    tokens = [
        ("--c-ground", hexof(ground)), ("--c-panel", hexof(panel)), ("--c-raised", hexof(raised)), ("--c-sunken", hexof(sunken)),
        ("--c-lift", hexof(lift)), ("--c-hover", hexof(hover)), ("--c-scrim", rgba(black, .72)),
        ("--c-art", hexof(mix(ground, panel, .5))),
        ("--c-rule", edge), ("--c-hair", hexof(k["--border"])), ("--c-grid", grid), ("--c-bronze", hexof(k["--accent"])),
        ("--c-text", hexof(cur["--c-text"])), ("--c-dim", hexof(cur["--c-dim"])),
        ("--c-spice", hexof(spice_i)), ("--c-gold", hexof(gold)), ("--c-glow", rgba(spice_i, .34)), ("--c-focus", focus),
        ("--c-ok", hexof(cur["--c-ok"])), ("--c-warn", hexof(cur["--c-warn"])), ("--c-bad", hexof(cur["--c-bad"])),
        ("--w-spice-soft", rgba(spice_i, .06)), ("--w-spice", rgba(spice_i, .12)), ("--w-spice-strong", rgba(spice_i, .22)),
        ("--w-warn", rgba(cur["--c-warn"], .07)), ("--w-bad", rgba(cur["--c-bad"], .08)), ("--w-gold", rgba(gold, .08)),
        ("--w-glow", rgba(spice_i, .09)),
        ("--bar-1", hexof(bar1)), ("--bar-2", hexof(bar2)), ("--bar-3", hexof(bar3)),
    ]
    return tokens, {"darkened": int(round(darken * 100)), "pulled": pulled, "distinct": distinct, "pushed": pushed}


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
        "Every colour that carries text, a status word, an edge or the focus ring is held to the portal's ratios on every surface it can sit on:",
        "the four grounds, the lift (the top of a panel's gradient) and the hover shade, and, for text, the washes laid over the panel.",
        "",
        "1. A colour that misses its ratio somewhere is pulled toward white in 1/40 steps, one step at a time and only while it still fails, so a",
        "   colour that already passes is never moved. Text, quiet text, edges and the focus ring are pulled by whatever small amount that takes;",
        "   that is not listed below, because it does not change what the theme looks like. The accent, heading and status colours are settled",
        "   together, because the washes (the pressed button, the selected row, the winning house, the alerts) are made of those same colours.",
        "2. Some Console themes (the Houses above all) use a mid-grey panel, and no accent of their own hue can be read as text on it: pulling",
        "   it far enough would turn the accent near-white. For those the panel and raised surfaces are darkened toward the ground, in steps of",
        "   %d%% up to %d%%, to the least darkening at which the accent and heading colours move by no more than %d channel units in total" % (round(STEP_DARKEN * 100), round(MAX_DARKEN * 100), MAX_PULL_SUM),
        "   and the accent and heading colour still come out apart (step 3). Darker surfaces are preferred to washed-out accents. Where %d%% was not" % round(MAX_DARKEN * 100),
        "   enough, the surfaces stay at %d%% and the rest is pulled as in step 1: that is why some themes below move by more than %d; the" % (round(MAX_DARKEN * 100), MAX_PULL_SUM),
        "   figures are in the table (largest move of one colour, and the total over the five).",
        "3. The accent (the selected tab, the pressed button) and the heading colour must stay two different colours: at least %.2f:1 apart, or as" % MIN_SPICE_GOLD,
        "   far apart as the Console theme had them if that was less (the least any theme had is 1.06:1). Pulling both toward white brings them",
        "   together, so a theme that would collapse is first given darker surfaces (step 2); if that is not enough the lighter of the two is",
        "   lightened further. Those themes are marked \"kept apart\" in the table.",
        "",
        "## Themes that were adjusted",
        "",
        "A theme is listed when its panel surfaces were darkened, or when one of its accent or status colours (`--c-spice`, `--c-gold`, `--c-ok`,",
        "`--c-warn`, `--c-bad`) moved by %d or more in any channel. **%d of %d** Console themes are listed%s"
        % (MATERIAL, len(adjusted), len(themes), "; the other %d needed only the small pulls of step 1." % (len(themes) - len(adjusted)) if len(adjusted) < len(themes) else "."),
        "",
        "| Theme | Surfaces darkened | Accent and status colours pulled (from, to) | Largest move / total | Kept apart |",
        "| --- | --- | --- | --- | --- |",
    ]
    for t, report in adjusted:
        moved = [m for m in report["pulled"] if m[0] in ACCENTS]
        moves = "; ".join("`%s` %s to %s" % m[:3] for m in moved if m[3] >= MATERIAL) or "none"
        figures = "%d / %d" % (max([m[3] for m in moved], default=0), sum(m[3] for m in moved))
        lines.append("| %s (`%s`) | %s | %s | %s | %s |" % (t["name"], t["id"], ("%d%%" % report["darkened"]) if report["darkened"] else "no", moves, figures,
                                                         "yes" if report["pushed"] else "no"))
    lines += [
        "",
        "## Limits",
        "",
        "- The picker keeps the choice per browser. Two tabs open at once do not follow each other: a theme chosen in one is picked up by the",
        "  other on its next load, not live.",
        "- \"Follow the system\" uses `matchMedia(\"(prefers-color-scheme: light)\")` and its change event; a browser without them (Safari 13 and",
        "  older lack the change event) stays on whatever the page loaded with.",
        "- All Console themes are dark (they were made for the Console's dark controls); the only light theme is Dayside.",
        "- Keyboard in the picker: the arrow keys move one card at a time in reading order (Up and Down are the same as Left and Right, not a",
        "  move by row); Alt, Ctrl and Meta combinations are left to the browser.",
        "",
    ]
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
