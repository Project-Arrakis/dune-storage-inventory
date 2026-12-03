#!/usr/bin/env python3
"""Make the small item pictures the inventory page shows, with a manifest that says where each one came from.

  python tools/item_pictures.py build --map item-pictures.tsv --b-dir <Console items folder> --c-dir <extracted textures folder>
  python tools/item_pictures.py verify

`build` reads the per-item picture map (one row per catalog item: template_id, best_source B or C, the Console picture
path, the extracted texture), shrinks each picture to 48 x 48 and writes it to art/items/<template id>.webp, and writes
art/items/manifest.json: for every file the item id, the source (B = the icon the Console ships, C = a texture
extracted from the game), where it came from, the SHA-256 of the source file and the SHA-256 of the file written here.
An item the map marks "none" gets no file and shows a plain placeholder, and so does an item whose Console picture is a
generated swatch tile (those are CC BY-NC-SA 4.0 palette previews, not game art). A texture that one generic picture shares
across a hundred or more items is not used: it would show the wrong thing.

`verify` checks that every file in the manifest exists and matches its hash, and that no stray file sits in the folder.
The pictures show game items (see THIRD_PARTY_NOTICES.md). That a Console picture is the game's own texture is not assumed: for
each one the manifest records which extracted texture it was compared with and the measured largest per-channel difference.
Nothing is fetched from anywhere.
"""
import argparse, csv, hashlib, io, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(os.path.dirname(HERE), "art", "items")
MANIFEST = os.path.join(ART, "manifest.json")
SIZE = 48
QUALITY = 80
GENERIC_AT = 100  # a texture shared by this many items or more is a stand-in, not the item's own picture
# The Console's palette-preview swatch tiles are not game art: they are generated from wiki palette data and licensed
# CC BY-NC-SA 4.0, which this repository does not take on. The Console names them in console/web/public/images/items/ATTRIBUTION.md
# (section "Generated Swatch Tiles"); build reads that list and leaves exactly those files out. Other pictures whose id ends in
# _Swatch are game icons and stay.


def compared(full, source, compare_path, texture_name):
    """How far a picture is from the extracted texture it was matched with, as measured here: the largest difference in any one
    8-bit channel (0 = every pixel the same). A C picture is that texture, so it has nothing to be compared with."""
    if source == "C":
        return {"comparedTexture": texture_name, "comparison": "is the texture", "maxChannelDelta": 0}
    if not compare_path or not os.path.isfile(compare_path):
        return {"comparedTexture": texture_name, "comparison": "no extracted texture to compare with", "maxChannelDelta": None}
    from PIL import Image, ImageChops
    other = Image.open(compare_path).convert("RGBA")
    if other.size != full.size:
        return {"comparedTexture": texture_name, "comparison": "size differs (%dx%d against %dx%d)" % (full.width, full.height, other.width, other.height), "maxChannelDelta": None}
    delta = max(hi for _, hi in ImageChops.difference(full, other).getextrema())
    return {"comparedTexture": texture_name, "comparison": "identical" if delta == 0 else "within 1 per channel" if delta == 1 else "differs", "maxChannelDelta": delta}


def pixel_hash(image):
    """SHA-256 over the width, the height and the raw 8-bit RGBA pixels: the same picture gives the same hash however its PNG was written."""
    image = image.convert("RGBA")
    return sha256(image.width.to_bytes(4, "big") + image.height.to_bytes(4, "big") + image.tobytes())


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def pictures(map_path, b_dir, c_dir, excluded=frozenset()):
    """[(item id, source letter, source path, origin, game texture name, extracted texture to compare with or "")] for the rows that have a usable picture; `excluded` is a set of file names not to use."""
    out, skipped = [], {}
    with open(map_path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            item, best = row["template_id"], row["best_source"]
            if best == "B" and os.path.basename(row["console_picture"]) in excluded:
                skipped[item] = "generated swatch tile, CC BY-NC-SA 4.0, not used"
                continue
            if best == "B":
                out.append((item, "B", os.path.join(b_dir, os.path.basename(row["console_picture"])), "console/web/public/images/items/" + os.path.basename(row["console_picture"]), row.get("rendered_texture") or row.get("icon_texture") or "",
                            os.path.join(c_dir, os.path.basename(row["extracted_picture"].replace("\\", "/"))) if row.get("extracted_picture") else ""))
            elif best == "C":
                shared = int(row.get("c_texture_shared_by_items") or 0)
                if shared >= GENERIC_AT:
                    skipped[item] = "generic texture shared by %d items" % shared
                    continue
                out.append((item, "C", os.path.join(c_dir, os.path.basename(row["extracted_picture"].replace("\\", "/"))), row["c_texture"], row["c_texture"], ""))
            else:
                skipped[item] = row.get("reason") or "no picture"
    return out, skipped


def listed_swatches(b_dir):
    """The file names ATTRIBUTION.md (next to the Console pictures) lists as generated swatch tiles."""
    path = os.path.join(b_dir, "ATTRIBUTION.md")
    if not os.path.isfile(path):
        raise SystemExit("no ATTRIBUTION.md next to the Console pictures: cannot tell which are the licensed swatch tiles")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    names = set(re.findall(r"^- `([^`/]+\.png)`\s*$", text.split("## Generated Swatch Tiles", 1)[-1], re.MULTILINE))
    if not names:
        raise SystemExit("ATTRIBUTION.md names no generated swatch tiles: it has changed shape, so the licensed ones cannot be left out reliably")
    return names


def build(map_path, b_dir, c_dir, out=ART):
    from PIL import Image
    os.makedirs(out, exist_ok=True)
    swatches = listed_swatches(b_dir)
    found, skipped = pictures(map_path, b_dir, c_dir, swatches)
    with open(map_path, encoding="utf-8", newline="") as f:
        rows_by_id = {r["template_id"]: r.get("c_texture") or "" for r in csv.DictReader(f, delimiter="\t")}
    items, seen = {}, set()
    for item, source, path, origin, texture, compare in found:
        key = item.lower()
        if key in seen:
            raise SystemExit("two rows for %s once case is ignored" % item)
        seen.add(key)
        if not os.path.isfile(path):
            skipped[item] = "file not found: %s" % os.path.basename(path)
            continue
        with open(path, "rb") as f:
            raw = f.read()
        full = Image.open(io.BytesIO(raw)).convert("RGBA")
        image = full.resize((SIZE, SIZE), Image.LANCZOS)
        buf = io.BytesIO()
        image.save(buf, "WEBP", quality=QUALITY, method=6)
        name = key + ".webp"
        with open(os.path.join(out, name), "wb") as f:
            f.write(buf.getvalue())
        items[key] = {"file": name, "source": source, "from": origin, "gameTexture": texture, **compared(full, source, compare, rows_by_id.get(item, "")), "sourceSha256": sha256(raw),
                       "sourcePixelSha256": pixel_hash(full), "sha256": sha256(buf.getvalue())}
    manifest = {"format": "webp", "size": SIZE, "quality": QUALITY,
                "sources": {"B": "the icon the Console ships (console/web/public/images/items)",
                            "C": "a texture extracted from the game (T_UI_Icon...)"},
                "fields": {"gameTexture": "the icon texture the game's item table names for the item, as found by the picture audit (empty when none); for B it can differ from the shipped file",
                           "comparedTexture": "the extracted texture (T_UI_Icon...) the picture was compared with, empty when there is none",
                           "comparison": "what the comparison found: identical, within 1 per channel, differs, size differs, or nothing to compare with; a Console picture is not assumed to be the game's own texture",
                           "maxChannelDelta": "the largest difference in any one 8-bit RGBA channel against that texture at the same size (null when not comparable)",
                           "sourcePixelSha256": "SHA-256 over width, height and the raw 8-bit RGBA pixels of the source picture, the same however the PNG was written"},
                "leftOut": {"generatedSwatchTiles": len([s for s in skipped.values() if s.startswith("generated swatch")]),
                            "why": "palette previews generated from wiki data, CC BY-NC-SA 4.0 (Console ATTRIBUTION.md); not used"},
                "items": dict(sorted(items.items()))}
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1, sort_keys=False)
        f.write("\n")
    for stray in os.listdir(out):
        if stray != "manifest.json" and stray not in {v["file"] for v in items.values()}:
            os.remove(os.path.join(out, stray))
    print("%d pictures written, %d items without one" % (len(items), len(skipped)))
    return items, skipped


def load(folder=ART):
    """{lower-case item id: file path} for the pictures that are there; {} when the folder has no manifest."""
    path = os.path.join(folder, "manifest.json")
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    return {k: os.path.join(folder, v["file"]) for k, v in manifest["items"].items() if os.path.isfile(os.path.join(folder, v["file"]))}


def verify(folder=ART):
    """A list of problems; empty when every manifest entry has its file with the right hash and no other file is there."""
    path = os.path.join(folder, "manifest.json")
    if not os.path.isfile(path):
        return ["no manifest.json in %s" % folder]
    with open(path, encoding="utf-8") as f:
        manifest = json.load(f)
    problems, listed = [], set()
    for key, entry in manifest["items"].items():
        listed.add(entry["file"])
        if entry["file"] != key + ".webp" or entry["source"] not in ("B", "C") or not all(entry.get(n) for n in ("from", "sourceSha256", "sourcePixelSha256", "sha256")):
            problems.append("%s: manifest entry incomplete" % key)
            continue
        file = os.path.join(folder, entry["file"])
        if not os.path.isfile(file):
            problems.append("%s: file missing" % key)
        elif sha256(read_bytes(file)) != entry["sha256"]:
            problems.append("%s: file does not match its hash" % key)
    problems.extend("%s: not in the manifest" % n for n in sorted(set(os.listdir(folder)) - listed - {"manifest.json"}))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--map", required=True)
    b.add_argument("--b-dir", required=True)
    b.add_argument("--c-dir", required=True)
    sub.add_parser("verify")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build(a.map, a.b_dir, a.c_dir)
        return 0
    problems = verify()
    for p in problems:
        print(p, file=sys.stderr)
    print("verify: %s" % ("clean" if not problems else "%d problems" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
