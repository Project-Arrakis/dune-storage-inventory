#!/usr/bin/env python3
"""Build one web page from the saved feed of every server in data/servers/.

  python tools/build_page.py                 data/smugglers-ledger.html
  python tools/build_page.py --hide-names    leave out Sietch, base and box names

The page is a single file that needs no server and loads nothing from anywhere. It holds only what
it shows: item names and their small pictures (art/items, built in as data), quantities, grades, where they are and when they were counted. No ids,
coordinates, other players, server addresses or folder names. Each server folder also gets
storage_holdings.json and storage_inventory.csv.

A server is marked "Out of date" when its last fetch failed or its count is more than 3 days old.
Exit code 1, with a message, if the item catalog is missing or bad, or no server folder is usable.
"""
import argparse, base64, datetime, json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_inventory, item_pictures, servers  # noqa: E402
from build_inventory import CatalogError, load_catalog  # noqa: E402

TEMPLATE = os.path.join(HERE, "page_template.html")
THEMES = os.path.join(HERE, "themes.json")
OUT = os.path.join("data", "smugglers-ledger.html")
SCHEMATICS = "Schematics"
UNKNOWN_BASE = "Base not known"
STALE_AFTER = datetime.timedelta(days=3)


def readable(name):
    """"MediumStorageContainer_Placeable", the portal's name for an unnamed box, as words."""
    if not name.endswith("_Placeable"):
        return name
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name[:-len("_Placeable")].replace("_", " "))


def read_time(stamp):
    """A feed's time in local time, or None if it cannot be read."""
    try:
        return datetime.datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone()
    except (ValueError, OverflowError, OSError):
        return None


def day(stamp, now):
    """"Nov 27" (with the year if it is not this year), or "an earlier day" if there is no time."""
    when = read_time(stamp)
    if when is None:
        return "an earlier day"
    year = "" if when.year == now.astimezone().year else ", %d" % when.year
    return "%s %d%s" % (when.strftime("%b"), when.day, year)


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


def last_fetch_failed(folder):
    """True if fetch_status.json says so. A missing or unreadable file means nothing is known."""
    try:
        return build_inventory.load(os.path.join(folder, "fetch_status.json"))["ok"] is False
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return False


def state_of(result, failed, observed, now, skipped=0):
    """(badge or None, notes) telling a viewer how far to trust one server's numbers."""
    states = []
    counted = read_time(observed)
    # a count with no readable date cannot be shown to be recent
    if failed or counted is None or now - counted > STALE_AFTER:
        states.append(("Out of date", "Out of date. Showing the count from %s." % day(observed, now)))
    if result["flags"]["truncated"]:
        states.append(("Incomplete", "Incomplete. The server cut this list off, so counts are low."))
    if result["flags"]["staleBases"]:
        states.append(("May be high", "May include boxes in bases that are no longer in the game."))
    notes = [note for _, note in states]
    if skipped:
        notes.append("%d %s in no Sietch %s left out." % (
            skipped, "base" if skipped == 1 else "bases", "was" if skipped == 1 else "were"))
    if not result["flags"]["gradesRead"]:
        notes.append("Grades were not counted.")
    return (states[0][0] if states else None), notes


def place_names(place):
    """(Sietch, base) as the page shows them."""
    base = UNKNOWN_BASE if place["base"] == "unassigned" else readable(str(place["base"]))
    return str(place.get("sietch") or ""), base


def base_labels(holdings):
    """{(Sietch, base, base id): label}. Bases that share a name get " #2", " #3" and so on."""
    ids = {}
    for holding in holdings:
        for place in holding["locations"]:
            ids.setdefault(place_names(place), set()).add(place.get("baseId"))
    labels, taken = {}, set(ids)
    for (sietch, base), found in sorted(ids.items()):
        number = 1
        # a box whose base id is not known comes first and keeps the plain name; then by id
        for n, base_id in enumerate(sorted(found, key=lambda i: (i is not None, len(i or ""), i or ""))):
            label = base
            while n and (label == base or (sietch, label) in taken):
                number += 1
                label = "%s #%d" % (base, number)
            taken.add((sietch, label))
            labels[(sietch, base, base_id)] = label
    return labels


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


def server_name(feed):
    """The game server's own name from a feed, tidied for display, or None."""
    server = feed.get("server") if isinstance(feed, dict) else None
    name = server.get("name") if isinstance(server, dict) else None
    if not isinstance(name, str):
        return None
    return " ".join("".join(c if c.isprintable() else " " for c in name).split())[:60].strip() or None


def unique_labels(entries):
    """Servers with the same label get " #2", " #3" and so on."""
    used = set()
    for entry in entries:
        label, number = entry["label"], 1
        while entry["label"] in used:
            number += 1
            entry["label"] = "%s #%d" % (label, number)
        used.add(entry["label"])


def collect(root, catalog, failures=None, hide=False, problems=None, now=None, pictures=None):
    """The page's data for every server. `pictures` maps a lower-case item id to a picture file (item_pictures.load())."""
    failures = failures or {}
    now = now or datetime.datetime.now(datetime.timezone.utc)
    found, bad = servers.load(root)
    if problems is not None:
        problems.extend(bad)
    page_servers, items, rows = [], {}, []
    for number, server in enumerate(found):
        name, folder = server["name"], server["folder"]
        chosen = (server["config"].get("label") or "").strip()  # what the person wrote wins
        entry = {"label": chosen or "Server %d" % (number + 1),
                 "observedAt": None, "warning": "No count", "notes": ["No count yet."]}
        page_servers.append(entry)
        feed_path = os.path.join(folder, "feed.json")
        if not os.path.isfile(feed_path):
            if problems is not None:
                problems.append("%s: no feed.json yet" % name)
            continue
        try:
            feed = build_inventory.load(feed_path)
            build_inventory.check_feed(feed)
            if not chosen and not hide:  # hidden names must not give the server away either
                entry["label"] = server_name(feed) or entry["label"]
            mapping = os.path.join(folder, "container_bases.json")
            extra = build_inventory.load(mapping) if os.path.isfile(mapping) else {}
            result = build_inventory.build(feed, catalog, extra)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as e:
            if problems is not None:
                problems.append("%s: feed or mapping not usable (%s: %s)" % (name, type(e).__name__, e))
            entry["notes"] = ["The last count could not be read."]
            continue
        try:
            build_inventory.write_outputs(result, folder)
        except OSError as e:  # the page can still be built
            if problems is not None:
                problems.append("%s: %s" % (name, e))
        if problems is not None:
            problems.extend("%s: %s" % (name, w) for w in (feed.get("warnings") or []) + result["warnings"])
        observed = result["source"]["feedObservedAt"]
        # fetch_status.json only describes servers this tool fetches
        failed = name in failures or (server["config"]["source"] != "file" and last_fetch_failed(folder))
        skipped = len(feed.get("player", feed).get("skippedBases") or [])
        badge, notes = state_of(result, failed, observed, now, skipped)
        entry.update(observedAt=observed or "unknown", warning=badge, notes=notes)

        # box ids stay here; the page only gets a running number to keep same-named boxes apart
        box_ids = sorted({str(c["containerId"]) for c in result["containers"]})
        boxes = {box_id: n for n, box_id in enumerate(box_ids)}
        labels, hidden_bases = base_labels(result["holdings"]), {}
        for holding in result["holdings"]:
            item_id, name, id_grade = holding["id"].lower(), str(holding["name"]), None
            per_grade = graded_by_id(item_id, name)
            if per_grade:  # one line on the page, rolled up by grade
                item_id, name, id_grade = per_grade
            item = items.setdefault(item_id, {
                "id": item_id, "name": name, "group": str(holding["group"]), "volume": holding["unitVolume"]})
            for place in holding["locations"]:
                sietch, base = place_names(place)
                base = labels[(sietch, base, place.get("baseId"))]
                box = readable(str(place.get("container") or "Storage"))
                if hide:
                    if place["base"] != "unassigned":  # "Base not known" gives nothing away
                        base = hidden_bases.setdefault((sietch, base), "Base %d" % (len(hidden_bases) + 1))
                    sietch, box = "", "Box"
                rows.append([number, sietch, base, box, item["id"], id_grade or place.get("gradeLevel", 0),
                             place["quantity"], boxes[str(place["containerId"])]])
    label_items(items.values(), catalog)
    order = {item_id: n for n, item_id in enumerate(sorted(items))}
    for row in rows:
        row[4] = order[row[4]]
    page_items = [{k: items[i][k] for k in ("name", "label", "group", "volume")} for i in sorted(items)]
    # The game's own icon for each item that has one, as a small picture inside the page (the page loads nothing from anywhere).
    # An item says which picture it uses by a running number; its id stays out of the page. An item with no picture shows a plain square.
    pics, missing = [], []
    for item, shown in zip(sorted(items), page_items):
        path = (pictures or {}).get(items[item]["id"])
        if path:
            with open(path, "rb") as f:
                pics.append("data:image/webp;base64," + base64.b64encode(f.read()).decode("ascii"))
            shown["pic"] = len(pics) - 1
        else:
            missing.append(items[item]["id"])
    if pictures is not None and missing and problems is not None:
        problems.append("%d of %d items have no picture and show a plain square: %s" % (len(missing), len(items), ", ".join(missing[:40]) + (" ..." if len(missing) > 40 else "")))
    unique_labels(page_servers)
    return {"generated": now.isoformat(timespec="seconds"),
            "servers": page_servers, "items": page_items, "pics": pics, "rows": rows}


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
    try:
        catalog = load_catalog(items_path)
    except CatalogError as e:
        sys.exit("%s The page was not written." % e)
    data = collect(root, catalog, failures, hide, problems, pictures=item_pictures.load())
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
