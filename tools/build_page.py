#!/usr/bin/env python3
"""Build one web page from the saved feed of every server in data/servers/.

  python tools/build_page.py                 data/smugglers-ledger.html
  python tools/build_page.py --hide-names    leave out Sietch, base and box names

The page is a single file that needs no server and loads nothing from anywhere. It holds only what
it shows: item names, quantities, grades and where they are. No ids, coordinates, other players,
server addresses or folder names. Each server folder also gets storage_holdings.json and
storage_inventory.csv.
"""
import argparse, datetime, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_inventory, servers  # noqa: E402

TEMPLATE = os.path.join(HERE, "page_template.html")
THEMES = os.path.join(HERE, "themes.json")
OUT = os.path.join("data", "smugglers-ledger.html")
SCHEMATICS = "Schematics"


def readable(name):
    """"MediumStorageContainer_Placeable", the portal's name for an unnamed box, as words."""
    if not name.endswith("_Placeable"):
        return name
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name[:-len("_Placeable")].replace("_", " "))


def day(stamp):
    """"Nov 27" in local time, or "an earlier day" if the feed's time cannot be read."""
    try:
        when = datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return "an earlier day"
    return "%s %d" % (when.strftime("%b"), when.day)


def graded_by_id(item_id, name):
    """Some items are a separate item for each grade, such as "Schematic Pattern Grade 3" with an id
    ending QL3. For those: (shared id, shared name, grade). Otherwise None."""
    found = re.match(r"(.+ql)([1-5])$", item_id, re.I)
    if not found:
        return None
    suffix = " Grade " + found[2]
    if not name.endswith(suffix):
        return None
    return found[1], name[:-len(suffix)], int(found[2])


def state_of(result, failed, observed):
    """(badge or None, notes) telling a viewer how far to trust one server's numbers."""
    states = []
    if failed:
        states.append(("Out of date", "Out of date. Showing the count from %s." % day(observed)))
    if result["flags"]["truncated"]:
        states.append(("Incomplete", "Incomplete. The server cut this list off, so counts are low."))
    if result["flags"]["staleBases"]:
        states.append(("May be high", "May include boxes in bases that are no longer in the game."))
    notes = [note for _, note in states]
    if not result["flags"]["gradesRead"]:
        notes.append("Grades were not counted.")
    return (states[0][0] if states else None), notes


def label_items(items, catalog):
    """Give every held item a label that cannot be mistaken for another item."""
    name_ix, group_ix = catalog["columns"].index("name"), catalog["columns"].index("group")
    shared = {}
    for row in catalog["items"]:
        if row[group_ix] != SCHEMATICS:
            shared[row[name_ix]] = shared.get(row[name_ix], 0) + 1
    used = {}
    for item in sorted(items, key=lambda i: i["id"]):
        label = item["name"]
        if item["group"] == SCHEMATICS and "schematic" not in label.lower():
            label += " (Schematic)"
        elif item["group"] != SCHEMATICS and shared.get(label, 0) > 1:
            label += " (%s)" % item["group"]
        used[label] = used.get(label, 0) + 1
        item["label"] = label if used[label] == 1 else "%s %d" % (label, used[label])


def collect(root, catalog, failures=None, hide=False, problems=None):
    """The page's data for every server."""
    failures = failures or {}
    found, bad = servers.load(root)
    if problems is not None:
        problems.extend(bad)
    page_servers, items, rows = [], {}, []
    for number, server in enumerate(found):
        name, folder = server["name"], server["folder"]
        entry = {"label": server["config"].get("label") or "Server %d" % (number + 1),
                 "observedAt": None, "warning": "No count", "notes": ["No count yet."]}
        page_servers.append(entry)
        feed_path = os.path.join(folder, "feed.json")
        if not os.path.isfile(feed_path):
            if problems is not None:
                problems.append("%s: no feed.json yet" % name)
            continue
        try:
            feed = build_inventory.load(feed_path)
            mapping = os.path.join(folder, "container_bases.json")
            extra = build_inventory.load(mapping) if os.path.isfile(mapping) else {}
            result = build_inventory.build(feed, catalog, extra)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            if problems is not None:
                problems.append("%s: feed or mapping not usable (%s: %s)" % (name, type(e).__name__, e))
            entry["notes"] = ["The last count could not be read."]
            continue
        build_inventory.write_outputs(result, folder)
        if problems is not None:
            problems.extend("%s: %s" % (name, w) for w in list(feed.get("warnings", [])) + result["warnings"])
        observed = result["source"]["feedObservedAt"]
        badge, notes = state_of(result, name in failures, observed)
        entry.update(observedAt=observed, warning=badge, notes=notes)

        # box ids stay here; the page only gets a running number to keep same-named boxes apart
        box_ids = sorted({str(c["containerId"]) for c in result["containers"]})
        boxes = {box_id: n for n, box_id in enumerate(box_ids)}
        hidden_bases = {}
        for holding in result["holdings"]:
            item_id, name, id_grade = holding["id"].lower(), str(holding["name"]), None
            per_grade = graded_by_id(item_id, name)
            if per_grade:  # one line on the page, rolled up by grade
                item_id, name, id_grade = per_grade
            item = items.setdefault(item_id, {
                "id": item_id, "name": name, "group": str(holding["group"]), "volume": holding["unitVolume"]})
            for place in holding["locations"]:
                sietch = str(place.get("sietch") or "")
                base = "Base not known" if place["base"] == "unassigned" else readable(str(place["base"]))
                box = readable(str(place.get("container") or "Storage"))
                if hide:
                    base = hidden_bases.setdefault((sietch, base), "Base %d" % (len(hidden_bases) + 1))
                    sietch, box = "", "Box"
                rows.append([number, sietch, base, box, item["id"], id_grade or place.get("gradeLevel", 0),
                             place["quantity"], boxes[str(place["containerId"])]])
    label_items(items.values(), catalog)
    order = {item_id: n for n, item_id in enumerate(sorted(items))}
    for row in rows:
        row[4] = order[row[4]]
    page_items = [{k: items[i][k] for k in ("name", "label", "group", "volume")} for i in sorted(items)]
    return {"generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "servers": page_servers, "items": page_items, "rows": rows}


def render(data, template=TEMPLATE, themes=THEMES):
    # "<" is escaped so that nothing in a feed can end the script block it sits in
    embed = lambda value: json.dumps(value, separators=(",", ":")).replace("<", "\\u003c")
    with open(template, encoding="utf-8") as f:
        page = f.read()
    with open(themes, encoding="utf-8") as f:
        palette = json.load(f)
    return page.replace("__THEMES__", embed(palette), 1).replace("__DATA__", embed(data), 1)


def build_all(root, items_path, out=OUT, failures=None, hide=False):
    problems = []
    data = collect(root, build_inventory.load(items_path), failures, hide, problems)
    for problem in problems:
        print("WARNING:", problem, file=sys.stderr)
    if not data["servers"]:
        sys.exit("No usable server in %s; the page was not written" % root)
    page = render(data)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(out)), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(page)
    os.replace(tmp, out)
    print("page: %s (%d servers, %d items%s)" % (out, len(data["servers"]), len(data["items"]),
                                                 ", names hidden" if hide else ""))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join("data", "servers"))
    ap.add_argument("--items", default=os.path.join("data", "items.json"))
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--hide-names", action="store_true", help="leave out Sietch, base and box names")
    a = ap.parse_args(argv)
    build_all(a.root, a.items, a.out, hide=a.hide_names)


if __name__ == "__main__":
    main()
