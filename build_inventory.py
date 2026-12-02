#!/usr/bin/env python3
"""Build a storage inventory (JSON + CSV) from the dunedocker.app Player Portal feed.

Usage:
  python3 build_inventory.py FEED.json ITEMS.json [--bases FILE] [--out DIR]

All JSON inputs and outputs live in data/ (git-ignored). --out defaults to data.

FEED.json   GET https://dunedocker.app/api/v1/servers/<server-id>/player-portal  (saved while signed in)
ITEMS.json  game item catalog: {"columns": [...], "items": [[id, name, group, volume, maxStack, sold], ...]}
--bases     optional hand-maintained map of container -> base, so a new base
            can be added later without touching code. Without this option,
            data/container_bases.json (relative to the current folder) is used if it
            exists; with it, only the named file is read. Either form works:
              {"containers": {"1001": "Example Base A", "1002": "Example Base B"},
               "names":      {"Example Base B": "Example Base B"}}
            "containers" maps container id -> base; "names" maps a container *name* -> base;
            "baseNames" maps a base id -> the name to show (for unnamed bases).
            An optional "focusBases" list limits the per-base table to those bases plus
            "unassigned". Without it, the table lists every base holding containers, and
            owned bases even when they hold none.

Nothing here is hard-coded to a base, map, container type or item. New maps, bases and
container names are picked up automatically. If the portal adds a base id to
containers (any of baseId / base / baseName / baseId fields), it is used automatically.

Base resolution order per container:
  1. --bases "containers"  (by id)
  2. a base field on the container record itself, if the portal ever provides one
  3. --bases "names"       (by container name)
  4. container name equals the name of exactly ONE owned base in the feed (unambiguous)
  5. otherwise "unassigned"
"""
import argparse, csv, json, math, os, sys, tempfile
from collections import defaultdict

BASE_FIELDS = ("baseId", "base_id", "baseName", "base")
DEFAULT_BASES = os.path.join("data", "container_bases.json")
# a spreadsheet may run a cell that starts with one of these as a formula (the last four are full-width)
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
LARGEST = 2 ** 53  # the page cannot count exactly beyond this


class CatalogError(ValueError):
    pass


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _text(value):
    # half of a surrogate pair is valid in JSON but cannot be written to a file
    return isinstance(value, str) and not any("\ud800" <= c <= "\udfff" for c in value)


def _ident(value):
    return _text(value) or (isinstance(value, int) and not isinstance(value, bool))


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= LARGEST


def _flag(value):
    return isinstance(value, bool)


KINDS = {_text: "text", _ident: "text or a whole number", _count: "a whole number", _flag: "true or false"}


def check_feed(feed):
    """Raise ValueError if anything the tool reads from a feed has the wrong shape or type, else return
    None. Optional fields may be left out or be null; fields that are never read are not checked."""
    def need(ok, where, what):
        if not ok:
            raise ValueError("the feed is not usable: %s must be %s" % (where, what))

    def fields(record, where, required, optional):
        need(isinstance(record, dict), where or "the feed", "an object")
        for key, kind in list(required.items()) + list(optional.items()):
            value = record.get(key)
            if value is not None or key in required:
                need(kind(value), (where + "." if where else "") + key, KINDS[kind])

    def rows(value, where, required, optional):
        need(isinstance(value, list), where, "a list")
        for number, row in enumerate(value):
            fields(row, "%s[%d]" % (where, number), required, optional)

    fields(feed, "", {}, {"observedAt": _text, "grades": _flag})
    if feed.get("warnings") is not None:
        need(isinstance(feed["warnings"], list) and all(map(_text, feed["warnings"])), "warnings", "a list of text")
    player = feed.get("player", feed)
    need(isinstance(player, dict), "player", "an object")
    storage = player.get("storage")
    fields(storage, "storage", {}, {"truncated": _flag, "omittedItemRows": _count, "omittedContainers": _count})
    rows(storage.get("items"), "storage.items", {"containerId": _ident, "templateId": _text, "quantity": _count},
         {"qualityLevel": _count, "containerName": _text, "map": _text})
    rows(storage.get("containers"), "storage.containers", {"id": _ident},
         dict({"name": _text, "map": _text}, **{field: _ident for field in BASE_FIELDS}))
    if "bases" in player:
        rows(player["bases"], "bases", {}, {"id": _ident, "name": _text, "map": _text, "ownership": _text,
                                            "partitionId": _ident, "sietch": _text})
    if player.get("skippedBases") is not None:
        rows(player["skippedBases"], "skippedBases", {}, {"id": _ident, "name": _text, "reason": _text})


def load_catalog(path):
    """The item catalog, or CatalogError with a message for the person running the tool."""
    advice = 'Put the item catalog (a JSON file with "columns" and "items", see README) there, ' \
             "or name another file."
    try:
        cat = load(path)
    except FileNotFoundError:
        raise CatalogError("No item catalog: %s does not exist. %s" % (path, advice))
    except OSError as e:
        raise CatalogError("The item catalog %s cannot be read (%s). %s" % (path, e.strerror, advice))
    except (ValueError, RecursionError):
        raise CatalogError("The item catalog %s is not valid JSON. %s" % (path, advice))
    if not _is_catalog(cat):
        raise CatalogError("%s is not an item catalog. %s" % (path, advice))
    return cat


def _is_catalog(cat):
    if not isinstance(cat, dict):
        return False
    cols, items = cat.get("columns"), cat.get("items")
    needed = ("id", "name", "group", "volume", "maxStack")
    if not isinstance(cols, list) or not isinstance(items, list) or not all(map(_text, cols)) \
            or not set(needed) <= set(cols):
        return False
    ix = {c: cols.index(c) for c in needed}
    number = lambda v: v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)
                                     and 0 <= v <= LARGEST)
    return all(
        isinstance(r, list) and len(r) > max(ix.values()) and _text(r[ix["id"]])
        and all(r[ix[c]] is None or _text(r[ix[c]]) for c in ("name", "group"))
        and number(r[ix["volume"]]) and number(r[ix["maxStack"]]) for r in items)


def build(feed, cat, extra=None):
    """The inventory for one feed. Returns the result; its "warnings" and "flags" say what to doubt."""
    extra = extra or {}
    by_id_override = {str(k): v for k, v in extra.get("containers", {}).items()}
    by_name_override = extra.get("names", {})
    focus = extra.get("focusBases")  # optional: only these bases, plus unassigned, in the base table

    player = feed.get("player", feed)
    storage = player["storage"]
    rows, containers = storage["items"], storage["containers"]
    warnings = []
    omitted_rows, omitted_boxes = storage.get("omittedItemRows"), storage.get("omittedContainers")
    if storage.get("truncated"):
        # a newer portal says how much it left out; an older one only says that it did
        left = [text % n for n, text in ((omitted_rows, "%d more item rows"), (omitted_boxes, "%d more containers")) if n]
        warnings.append(
            "Portal feed says storage is TRUNCATED (%d rows, %d containers%s). "
            "Inventory may be incomplete." % (len(rows), len(containers), "; left out: " + " and ".join(left) if left else ""))

    elif omitted_rows or omitted_boxes:
        warnings.append("Portal feed says storage is not truncated, yet it names %d item rows and %d containers "
                        "left out. Inventory may be incomplete." % (omitted_rows or 0, omitted_boxes or 0))

    # catalog, case-insensitive on id
    cols = cat["columns"]
    ix = {c: cols.index(c) for c in cols}
    catalog = {}
    for r in cat["items"]:
        catalog[r[ix["id"]].lower()] = r

    # bases from the feed: name -> [base records]
    bases = player.get("bases", [])
    renames = {str(k): v for k, v in extra.get("baseNames", {}).items()}

    def shown(b):
        return renames.get(str(b.get("id")), b.get("name"))

    base_by_name = defaultdict(list)
    for b in bases:
        base_by_name[b.get("name")].append(b)
    base_by_id = {str(b.get("id")): shown(b) for b in bases}
    record_by_id = {str(b["id"]): b for b in bases if b.get("id") is not None}
    # an owned base with partition 0 has no Sietch: it is left over, and an older portal still listed its boxes
    stale = [b for b in bases if b.get("ownership") == "Owned" and b.get("partitionId") == 0]

    def resolve_base(c):
        cid = str(c["id"])
        if cid in by_id_override:
            return by_id_override[cid], "override"
        for fld in BASE_FIELDS:
            if c.get(fld) not in (None, ""):
                v = str(c[fld])
                if v not in base_by_id and fld in ("baseId", "base_id") and c.get("baseName") not in (None, ""):
                    return str(c["baseName"]), "feed"  # a base the feed's own list does not hold
                return base_by_id.get(v, v), "feed"
        n = c.get("name")
        if n in by_name_override:
            return by_name_override[n], "name-override"
        if len(base_by_name.get(n, [])) == 1:
            return shown(base_by_name[n][0]), "name-match"
        if len(base_by_name.get(n, [])) > 1:
            return None, "ambiguous-name"
        return None, "unassigned"

    cont = {}

    def only_named(base):
        same = [b for b in bases if base and shown(b) == base]
        return same[0] if len(same) == 1 else None

    def record_of(c, base):
        """The one base record this box belongs to, if that is certain."""
        for fld in BASE_FIELDS:
            record = record_by_id.get(str(c.get(fld)))
            if record:
                return record
        if any(c.get(fld) not in (None, "") for fld in ("baseId", "base_id")):
            return None  # the feed named a base its own list lacks: never borrow another base's id or Sietch
        return only_named(base)

    def add_container(c):
        base, how = resolve_base(c)
        record = record_of(c, base)
        if record and shown(record) != base:  # a mapping file put the box somewhere else
            record = only_named(base)
        sietch = (record.get("sietch") or "") if record else ""
        base_id = record.get("id") if record else None
        cont[str(c["id"])] = {
            "containerId": c["id"], "container": c.get("name"), "map": c.get("map"),
            "base": base or "unassigned", "baseSource": how, "sietch": sietch,
            "baseId": None if base_id is None else str(base_id),  # tells same-named bases apart
        }
        return base

    for c in containers:
        add_container(c)

    # Rows can point at containers the feed does not list. Keep them in the rollups,
    # using what the row itself says about the container.
    unlisted = []
    for r in rows:
        cid = r["containerId"]
        if str(cid) not in cont:
            unlisted.append(cid)
            if add_container({"id": cid, "name": r.get("containerName"), "map": r.get("map")}) is None:
                cont[str(cid)]["baseSource"] = "missing-container"
    # A portal that links each box to its base (and leaves out bases in no Sietch) needs no warning.
    # The warning stays for boxes that are not linked, and for boxes linked to a base in no Sietch.
    stale_ids = {str(b.get("id")) for b in stale}
    stale_names = {shown(b) for b in stale}
    unlinked = [c for c in cont.values() if c["baseSource"] != "feed"
                or (c["baseId"] is None and c["base"] in stale_names)]  # a name shared with a base in no Sietch
    linked = [c for c in cont.values() if c["baseSource"] == "feed" and c["baseId"] in stale_ids]
    stale_flag = len(stale) if stale and (unlinked or linked) else 0
    if stale_flag:
        warnings.append(
            "%d owned base(s) in the feed are in no Sietch and are probably gone; the feed does not say which "
            "boxes are theirs, so totals may be too high." % len(stale) if unlinked else
            "%d owned base(s) in the feed are in no Sietch and are probably gone, yet boxes are linked to them, "
            "so totals may be too high." % len(stale))

    if unlisted:
        warnings.append(
            "Containers that hold items but are not listed in the feed (included in the totals): "
            + ", ".join(str(c) for c in unlisted))

    hold = {}
    unknown = set()
    for r in rows:
        tid = r["templateId"]
        key = tid.lower()
        cr = catalog.get(key)
        if cr is None:
            unknown.add(tid)
        h = hold.setdefault(key, {
            "id": tid,
            "name": (cr[ix["name"]] if cr and cr[ix["name"]] else tid),
            "group": (cr[ix["group"]] or "Other") if cr else "UNKNOWN",
            "maxStack": cr[ix["maxStack"]] if cr else None,
            "unitVolume": cr[ix["volume"]] if cr else None,
            "quantity": 0, "locations": defaultdict(int)})
        q = r["quantity"]
        h["quantity"] += q
        # ids may be numbers or text, and an ungraded row may say null or 0
        h["locations"][(str(r["containerId"]), r.get("qualityLevel") or 0)] += q
    if unknown:
        warnings.append("Items missing from catalog (volume and stack size unknown, left out of "
                        "the stack and volume totals): " + ", ".join(sorted(unknown)))

    out = []
    for h in hold.values():
        vol, size = h["unitVolume"], h["maxStack"]
        h["totalVolume"] = None if vol is None else round(h["quantity"] * vol, 4)
        # a stack cannot span containers or grades, so round up for each one
        h["stacks"] = None if size is None else sum(
            math.ceil(q / size) if size else q for q in h["locations"].values())
        locs = []
        for (cid, ql), q in sorted(h["locations"].items(), key=lambda x: -x[1]):
            d = dict(cont[cid]); d["quantity"] = q
            if ql:
                d["grade"] = "Grade %d" % ql
                d["gradeLevel"] = ql
            locs.append(d)
        h["locations"] = locs
        out.append(h)
    out.sort(key=lambda h: -(h["totalVolume"] or 0))

    # per-container and per-base rollups (flexible: whatever bases/maps exist)
    cq = defaultdict(int)
    for h in out:
        for l in h["locations"]:
            cq[str(l["containerId"])] += l["quantity"]
    for cid, c in cont.items():
        c["totalQuantity"] = cq[cid]
    base_roll = defaultdict(lambda: {"containers": 0, "quantity": 0})
    for c in cont.values():
        k = (c["base"], c["map"])
        base_roll[k]["containers"] += 1
        base_roll[k]["quantity"] += c["totalQuantity"]
    for b in bases:  # wanted bases with no containers still get listed, so a gap is visible
        name = shown(b)
        if (name in focus) if focus else (b.get("ownership") == "Owned"):
            base_roll.setdefault((name, b.get("map")), {"containers": 0, "quantity": 0})
    if focus:  # other bases leave this table only; item and container lists stay complete
        keep = set(focus) | {"unassigned"}
        base_roll = {k: v for k, v in base_roll.items() if k[0] in keep}

    return {
        "source": {"feedObservedAt": feed.get("observedAt"), "catalog": cat.get("source")},
        "warnings": warnings,
        "flags": {"truncated": bool(storage.get("truncated")), "staleBases": stale_flag,
                  "omittedItemRows": omitted_rows, "omittedContainers": omitted_boxes,
                  "gradesRead": feed.get("grades") is not False},
        "totalQuantity": sum(h["quantity"] for h in out),
        "totalVolume": round(sum(h["totalVolume"] or 0 for h in out), 2),
        "totalStacks": sum(h["stacks"] or 0 for h in out),
        "byBase": [{"base": k[0], "map": k[1], **v} for k, v in sorted(base_roll.items(), key=lambda x: str(x[0]))],
        "holdings": out,
        "containers": sorted(cont.values(), key=lambda c: -c["totalQuantity"]),
    }


def replace_file(path, write, encoding="utf-8", newline=None):
    """Write through a temporary file, so the file is replaced whole or left as it was."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline=newline) as f:
            write(f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def plain_cell(value):
    """Text a spreadsheet will show rather than run."""
    return "'" + value if isinstance(value, str) and value.startswith(FORMULA_STARTS) else value


def write_outputs(result, out_dir):
    """storage_holdings.json and storage_inventory.csv for one result. Both are tried; OSError names
    those that could not be written."""
    os.makedirs(out_dir, exist_ok=True)

    def holdings(f):
        json.dump(result, f, indent=1, ensure_ascii=False)

    def loc_txt(h):
        return "; ".join("%s [%s | %s | %s%s]: %s" % (
            l["containerId"], l["base"], l["container"], l["map"],
            ", " + l["grade"] if l.get("grade") else "", format(l["quantity"], ","))
            for l in h["locations"])

    def table(f):
        w = csv.writer(f)
        w.writerow(["Item", "Group", "Quantity", "Stack Size", "Stacks", "Unit Volume",
                    "Total Volume", "Containers", "Locations (id [base | container | map]: qty)"])
        for h in result["holdings"]:
            w.writerow([plain_cell(v) for v in (
                h["name"], h["group"], h["quantity"], h["maxStack"], h["stacks"],
                h["unitVolume"], h["totalVolume"], len(h["locations"]), loc_txt(h))])

    failed = []
    # the byte order mark makes Excel read the CSV as UTF-8
    for name, write, options in (("storage_holdings.json", holdings, {}),
                                 ("storage_inventory.csv", table, {"encoding": "utf-8-sig", "newline": ""})):
        try:
            replace_file(os.path.join(out_dir, name), write, **options)
        except (OSError, ValueError) as e:
            failed.append("%s (%s)" % (name, getattr(e, "strerror", None) or type(e).__name__))
    if failed:
        raise OSError("not updated: %s. Close the file if another program has it open, then run again."
                      % ", ".join(failed))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("feed")
    ap.add_argument("items")
    ap.add_argument("--bases")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()

    try:
        cat = load_catalog(a.items)
    except CatalogError as e:
        sys.exit(str(e))
    feed = load(a.feed)
    try:
        check_feed(feed)
    except ValueError as e:
        sys.exit("%s: %s" % (a.feed, e))
    bases_file = a.bases or (DEFAULT_BASES if os.path.isfile(DEFAULT_BASES) else None)
    result = build(feed, cat, load(bases_file) if bases_file else {})
    try:
        write_outputs(result, a.out)
    except OSError as e:
        sys.exit(str(e))

    print("mapping: %s" % (bases_file or "none"))
    print("items %d  quantity %d  volume %s  stacks %d" % (
        len(result["holdings"]), result["totalQuantity"], result["totalVolume"], result["totalStacks"]))
    for b in result["byBase"]:
        print("  base=%-28s map=%-12s containers=%-4d qty=%d" % (b["base"], b["map"], b["containers"], b["quantity"]))
    for w_ in result["warnings"]:
        print("WARNING:", w_, file=sys.stderr)


if __name__ == "__main__":
    main()
