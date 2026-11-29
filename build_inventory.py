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
container names are picked up automatically. If the portal later adds a base id to
containers (any of baseId / base / baseName / baseId fields), it is used automatically.

Base resolution order per container:
  1. --bases "containers"  (by id)
  2. a base field on the container record itself, if the portal ever provides one
  3. --bases "names"       (by container name)
  4. container name equals the name of exactly ONE owned base in the feed (unambiguous)
  5. otherwise "unassigned"
"""
import argparse, csv, json, math, os, sys
from collections import defaultdict

BASE_FIELDS = ("baseId", "base_id", "baseName", "base")
DEFAULT_BASES = os.path.join("data", "container_bases.json")


def load(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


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
    if storage.get("truncated"):
        warnings.append(
            "Portal feed says storage is TRUNCATED (%d rows, %d containers). "
            "Inventory may be incomplete." % (len(rows), len(containers)))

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
    record_by_id = {str(b.get("id")): b for b in bases}
    # an owned base with partition 0 has no Sietch: it is left over, yet the portal still lists its boxes
    stale = [b for b in bases if b.get("ownership") == "Owned" and b.get("partitionId") == 0]
    if stale:
        warnings.append("%d owned base(s) in the feed are in no Sietch and are probably gone; the feed "
                        "does not say which boxes are theirs, so totals may be too high." % len(stale))

    def resolve_base(c):
        cid = str(c["id"])
        if cid in by_id_override:
            return by_id_override[cid], "override"
        for fld in BASE_FIELDS:
            if c.get(fld) not in (None, ""):
                v = str(c[fld])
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

    def sietch_of(c, base):
        """The Sietch of the one base record this box belongs to, if that is certain."""
        for fld in BASE_FIELDS:
            record = record_by_id.get(str(c.get(fld)))
            if record:
                return record.get("sietch") or ""
        same = [b for b in bases if base and shown(b) == base]
        return (same[0].get("sietch") or "") if len(same) == 1 else ""

    def add_container(c):
        base, how = resolve_base(c)
        cont[c["id"]] = {
            "containerId": c["id"], "container": c.get("name"), "map": c.get("map"),
            "base": base or "unassigned", "baseSource": how, "sietch": sietch_of(c, base),
        }
        return base

    for c in containers:
        add_container(c)

    # Rows can point at containers the feed does not list. Keep them in the rollups,
    # using what the row itself says about the container.
    unlisted = []
    for r in rows:
        cid = r["containerId"]
        if cid not in cont:
            unlisted.append(cid)
            if add_container({"id": cid, "name": r.get("containerName"), "map": r.get("map")}) is None:
                cont[cid]["baseSource"] = "missing-container"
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
            "group": cr[ix["group"]] if cr else "UNKNOWN",
            "maxStack": cr[ix["maxStack"]] if cr else None,
            "unitVolume": cr[ix["volume"]] if cr else None,
            "quantity": 0, "locations": defaultdict(int)})
        q = r["quantity"]
        h["quantity"] += q
        h["locations"][(r["containerId"], r.get("qualityLevel", 0))] += q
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
            cq[l["containerId"]] += l["quantity"]
    for c in cont.values():
        c["totalQuantity"] = cq[c["containerId"]]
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
        "flags": {"truncated": bool(storage.get("truncated")), "staleBases": len(stale),
                  "gradesRead": feed.get("grades") is not False},
        "totalQuantity": sum(h["quantity"] for h in out),
        "totalVolume": round(sum(h["totalVolume"] or 0 for h in out), 2),
        "totalStacks": sum(h["stacks"] or 0 for h in out),
        "byBase": [{"base": k[0], "map": k[1], **v} for k, v in sorted(base_roll.items(), key=lambda x: str(x[0]))],
        "holdings": out,
        "containers": sorted(cont.values(), key=lambda c: -c["totalQuantity"]),
    }


def write_outputs(result, out_dir):
    """storage_holdings.json and storage_inventory.csv for one result."""
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "storage_holdings.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1, ensure_ascii=False)

    def loc_txt(h):
        return "; ".join("%s [%s | %s | %s%s]: %s" % (
            l["containerId"], l["base"], l["container"], l["map"],
            ", " + l["grade"] if l.get("grade") else "", format(l["quantity"], ","))
            for l in h["locations"])
    with open(os.path.join(out_dir, "storage_inventory.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Item", "Group", "Quantity", "Stack Size", "Stacks", "Unit Volume",
                    "Total Volume", "Containers", "Locations (id [base | container | map]: qty)"])
        for h in result["holdings"]:
            w.writerow([h["name"], h["group"], h["quantity"], h["maxStack"], h["stacks"],
                        h["unitVolume"], h["totalVolume"], len(h["locations"]), loc_txt(h)])



def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("feed")
    ap.add_argument("items")
    ap.add_argument("--bases")
    ap.add_argument("--out", default="data")
    a = ap.parse_args()

    feed, cat = load(a.feed), load(a.items)
    bases_file = a.bases or (DEFAULT_BASES if os.path.isfile(DEFAULT_BASES) else None)
    result = build(feed, cat, load(bases_file) if bases_file else {})
    write_outputs(result, a.out)

    print("mapping: %s" % (bases_file or "none"))
    print("items %d  quantity %d  volume %s  stacks %d" % (
        len(result["holdings"]), result["totalQuantity"], result["totalVolume"], result["totalStacks"]))
    for b in result["byBase"]:
        print("  base=%-28s map=%-12s containers=%-4d qty=%d" % (b["base"], b["map"], b["containers"], b["quantity"]))
    for w_ in result["warnings"]:
        print("WARNING:", w_, file=sys.stderr)


if __name__ == "__main__":
    main()
