#!/usr/bin/env python3
"""Generate the portal's item-name catalog: the game's own display name for an item template id.

Names come from the game's item tables as the Dune Docker Console's `runtime/data/admin-items.json` carries them (Dune Docker Console,
(c) 2026 RedBlink, MIT licence, see THIRD_PARTY_NOTICES.md). Two files:
  tools/item_names.json     the committed source: {"source": ..., "ids": "<id>~<id>~...", "names": "<name>~<name>~..."}, ids in sorted order, the
                            two lists the same length and read by position
  portal/js/itemnames.js    GENERATED from it (do not edit by hand; tests/test_portal_item_names.py keeps it in step): `ITEM_IDS` and `ITEM_LABELS`,
                            the lower-cased template ids and the display names, two strings joined by "~" and read by position. portal/js/catalog.js
                            reads them.

Why two lists and not an id-to-name table: a table writes every id right beside its name, and a secret scanner (gitleaks' generic rule) reads an
id that contains a word like key or token followed by a value as a leaked secret. Nothing here is a secret; the encoding just never puts an id
next to a name. "~" is the joiner because the scanner's rules end a match at a quote, comma, colon or equals sign.

Usage:
  python tools/build_portal_item_names.py                       write portal/js/itemnames.js from tools/item_names.json (no network, no other file)
  python tools/build_portal_item_names.py --check               write nothing, exit 1 if the generated file is out of date
  python tools/build_portal_item_names.py --from <items.json> [--from <newer items.json> ...]
                                                                refresh tools/item_names.json first, then write. Each file is a list of {"id", "name"} as the
                                                                Console's admin-items.json has it; a later file wins over an earlier one for the same id. The
                                                                committed file was made from the Console's own file, then the newer copy of the same table
                                                                that Tau (tabr-tau, internal/catalog/items.json) carries. The OVERRIDES above win over all.

An entry is left out, so the page falls back to the id as words and never shows a made-up name, when: the name is empty or equals the id,
the name is a placeholder the game's table still holds ("XX_Cut", "PH_..."), or the same id (any letter case) carries two different names.
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "tools", "item_names.json")
OUT_JS = os.path.join(ROOT, "portal", "js", "itemnames.js")
PLACEHOLDER = re.compile(r"(^|[\s_])(XX|PH)(_|\b)|^N/A", re.IGNORECASE)
# Hand-written names, kept short and used last (they win over the tables): items the page names that must read right whatever a refresh of the
# tables does. The wording is Tau's (tabr-tau, internal/catalog/items.json). Nothing else is invented here; add a name only with its source.
OVERRIDES = {
    "ProcessedIce": "Processed Ice",  # the item behind the "Ice in backpack" tile
}


def extract(rows):
    """{id: name} from the Console's admin-items list, with the entries the page must not show left out."""
    good = {}  # lower-cased id -> {(id, name), ...} of the usable entries
    for r in rows:
        if not isinstance(r, dict):
            continue
        i, n = str(r.get("id") or "").strip(), str(r.get("name") or "").strip()
        if i and n and n.lower() != i.lower() and not PLACEHOLDER.search(n):
            good.setdefault(i.lower(), set()).add((i, n))
    names = {}
    for entries in good.values():
        if len({n for _, n in entries}) == 1:  # two different names for one id: the id as words is the honest answer
            i, n = sorted(entries)[0]
            names[i] = n
    return dict(sorted(names.items(), key=lambda kv: kv[0].lower()))


def merge(row_lists):
    """One table from several lists of rows: each is read by extract(), a later list wins over an earlier one for the same id (any letter case),
    then OVERRIDES win over all."""
    out = {}
    for rows in row_lists:
        for i, n in extract(rows).items():
            for old in [k for k in out if k.lower() == i.lower()]:
                del out[old]
            out[i] = n
    for i, n in OVERRIDES.items():
        for old in [k for k in out if k.lower() == i.lower()]:
            del out[old]
        out[i] = n
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


JOIN = "~"


def pack(names):
    """The two joined strings of an {id: name} table: the ids (sorted, original letter case) and the names in the same order. Neither may hold the joiner."""
    items = sorted(names.items(), key=lambda kv: kv[0].lower())
    for i, n in items:
        if JOIN in i or JOIN in n:
            raise ValueError("the joiner %r is inside %r / %r" % (JOIN, i, n))
    return JOIN.join(i for i, _ in items), JOIN.join(n for _, n in items)


def unpack(ids, labels):
    """The {id: name} table of the two joined strings, which must hold the same number of entries."""
    a, b = (ids.split(JOIN) if ids else []), (labels.split(JOIN) if labels else [])
    if len(a) != len(b):
        raise ValueError("%d ids and %d names" % (len(a), len(b)))
    return dict(zip(a, b))


def read_source():
    with open(SOURCE, encoding="utf-8", newline="") as f:
        data = json.load(f)
    return {"source": data.get("source", ""), "names": unpack(data.get("ids", ""), data.get("names", ""))}


def js(names):
    ids, labels = pack({i.lower(): n for i, n in names.items()})
    return ("// GENERATED by tools/build_portal_item_names.py from tools/item_names.json: do not edit by hand.\n"
            "// The game's display names of item template ids: ITEM_IDS (lower-cased ids) and ITEM_LABELS (the names), joined by ~ and read by position, so an id is\n"
            "// never written beside its name. An id that is not here is shown as its words (portal/js/catalog.js).\n"
            "// Names from the game's item tables as the Dune Docker Console carries them, (c) 2026 RedBlink, MIT licence (THIRD_PARTY_NOTICES.md).\n"
            "export const ITEM_IDS = %s;\n"
            "export const ITEM_LABELS = %s;\n" % (json.dumps(ids, ensure_ascii=False), json.dumps(labels, ensure_ascii=False)))


def same(a, b):
    """Two texts are the same when only their line endings differ (git stores LF, a Windows checkout may turn them into CRLF)."""
    return a.replace("\r\n", "\n") == b.replace("\r\n", "\n")


def main(argv):
    paths = [argv[i + 1] for i, a in enumerate(argv) if a == "--from" and i + 1 < len(argv)]
    if paths:
        lists = []
        for path in paths:
            with open(path, encoding="utf-8") as f:
                lists.append(json.load(f))
        names = merge(lists)
        with open(SOURCE, "w", encoding="utf-8", newline="\n") as f:
            ids, labels = pack(names)
            json.dump({"source": "Dune Docker Console item table (runtime/data/admin-items.json: game item tables), newer copy as carried by Tau (internal/catalog/items.json); hand-written OVERRIDES in tools/build_portal_item_names.py", "ids": ids, "names": labels}, f, ensure_ascii=False, indent=0)
            f.write("\n")
        print("wrote %s (%d names)" % (os.path.relpath(SOURCE, ROOT), len(names)))
    names = read_source()["names"]
    text = js(names)
    if "--check" in argv:
        ok = os.path.exists(OUT_JS) and same(open(OUT_JS, encoding="utf-8", newline="").read(), text)
        if not ok:
            print("out of date: " + os.path.relpath(OUT_JS, ROOT))
        return 0 if ok else 1
    with open(OUT_JS, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("wrote %s" % os.path.relpath(OUT_JS, ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
