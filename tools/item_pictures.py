#!/usr/bin/env python3
"""Make the small item pictures the inventory page shows, with a manifest that says where each one came from.

  python tools/item_pictures.py build --art-manifest <console/web/public/images/items/art-manifest.json> --src <console/web/public>
  python tools/item_pictures.py verify

`build` reads the Console's item-art manifest (version 2: one entry per catalog item with its source, picture file, pixel hash
and how the picture compares with the game's texture). It copies only the entries whose source is `shipped` (a picture the
Console ships), `extracted` (a texture extracted from the game) or `generic-fallback` (the one shared texture the game names for
the item), shrinks each to 48 x 48 and writes it to art/items/<item id in lower case>.webp, and writes art/items/manifest.json.
Entries marked `generated-swatch` (palette previews generated from wiki data, CC BY-NC-SA 4.0) and `no-picture` are left out;
an item without a picture shows a plain placeholder, and so does an item whose file name the Console's ATTRIBUTION.md lists as a
generated swatch tile (build refuses to copy one). Before shrinking, every source file is checked against the manifest: its file
SHA-256 and its pixel SHA-256 (over width, height as 4-byte big-endian numbers and the raw 8-bit RGBA pixels) are recomputed and
must match. The manifest of the written set keeps, per picture, the source label, the original file, the game texture named, the
manifest's own comparison with the game's picture (pixel hashes equal, or the largest per-channel difference and why) and our hashes.
Nothing is claimed beyond that: a picture is "the game's texture" only where the pixel hashes are equal.

`verify` checks that every file in the manifest exists and matches its hash, and that no stray file sits in the folder.
The pictures show game items (see THIRD_PARTY_NOTICES.md). Nothing is fetched from anywhere.
"""
import argparse, hashlib, io, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(os.path.dirname(HERE), "art", "items")
MANIFEST = os.path.join(ART, "manifest.json")
SIZE = 48
QUALITY = 80
COPIED = ("shipped", "extracted", "generic-fallback")  # the sources of the Console's item-art manifest that may be used
HASH = re.compile(r"[0-9a-f]{64}")
# The Console's palette-preview swatch tiles are not game art: they are generated from wiki palette data and licensed
# CC BY-NC-SA 4.0, which this repository does not take on. The art manifest marks them `generated-swatch`; as a second check,
# build also reads the file names ATTRIBUTION.md (next to the manifest) lists under "Generated Swatch Tiles" and refuses to copy any.
# Other pictures whose id ends in _Swatch are game icons and stay.


def comparison(entry):
    """What the art manifest says about the picture and the game's own picture of the item, in a few fixed words."""
    game = entry.get("game_pixel_sha256") or ""
    if not game:
        return "no game picture to compare with"
    if game == entry["pixel_sha256"]:
        return "identical to the game picture"
    return "within 1 per channel of the game picture" if entry.get("max_delta") == 1 else "differs from the game picture"


def pixel_hash(image):
    """SHA-256 over the width, the height and the raw 8-bit RGBA pixels: the same picture gives the same hash however its PNG was written."""
    image = image.convert("RGBA")
    return sha256(image.width.to_bytes(4, "big") + image.height.to_bytes(4, "big") + image.tobytes())


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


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


def build(art_manifest, src_dir, out=ART):
    from PIL import Image
    with open(art_manifest, encoding="utf-8") as f:
        art = json.load(f)
    if art.get("version") != 2 or not isinstance(art.get("items"), dict):
        raise SystemExit("not a version 2 item-art manifest")
    os.makedirs(out, exist_ok=True)
    swatches = listed_swatches(os.path.dirname(os.path.abspath(art_manifest)))
    items, skipped, seen = {}, {}, set()
    for item, entry in sorted(art["items"].items()):
        if entry.get("id") != item:
            raise SystemExit("%s: the entry names another id" % item)
        if entry.get("source") not in COPIED:
            skipped[item] = ("generated swatch tile, CC BY-NC-SA 4.0, not used" if entry.get("source") == "generated-swatch"
                             else entry.get("reason") or "no picture")
            continue
        relative = str(entry.get("file", ""))
        if not relative or os.path.isabs(relative) or ".." in relative.replace("\\", "/").split("/"):
            raise SystemExit("%s: the picture path must be relative to the source folder" % item)
        if os.path.basename(relative) in swatches:
            raise SystemExit("%s: %s is listed as a generated swatch tile (CC BY-NC-SA 4.0) and cannot be copied" % (item, relative))
        if not (HASH.fullmatch(entry.get("pixel_sha256", "")) and HASH.fullmatch(entry.get("file_sha256", ""))):
            raise SystemExit("%s: the manifest entry has no usable hashes" % item)
        key = item.lower()
        if key in seen:
            raise SystemExit("two entries for %s once case is ignored" % item)
        seen.add(key)
        path = os.path.join(src_dir, *relative.split("/"))
        if not os.path.isfile(path):
            raise SystemExit("%s: %s is not in %s" % (item, relative, src_dir))
        raw = read_bytes(path)
        if sha256(raw) != entry["file_sha256"]:
            raise SystemExit("%s: %s does not match the manifest's file hash" % (item, relative))
        full = Image.open(io.BytesIO(raw)).convert("RGBA")
        if pixel_hash(full) != entry["pixel_sha256"]:
            raise SystemExit("%s: %s does not match the manifest's pixel hash" % (item, relative))
        buf = io.BytesIO()
        full.resize((SIZE, SIZE), Image.LANCZOS).save(buf, "WEBP", quality=QUALITY, method=6)
        name = key + ".webp"
        with open(os.path.join(out, name), "wb") as f:
            f.write(buf.getvalue())
        items[key] = {"file": name, "source": entry["source"], "from": "console/web/public/" + relative, "gameTexture": entry.get("texture", ""),
                      "comparison": comparison(entry), "gamePixelSha256": entry.get("game_pixel_sha256", ""),
                      "maxChannelDelta": entry.get("max_delta"), "maxChannelDeltaShown": entry.get("max_delta_shown"), "reason": entry.get("reason", ""),
                      "sourceSha256": entry["file_sha256"], "sourcePixelSha256": entry["pixel_sha256"], "sha256": sha256(buf.getvalue())}
    manifest = {"format": "webp", "size": SIZE, "quality": QUALITY, "artManifest": {"version": art["version"], "generated": art.get("generated", "")},
                "sources": {"shipped": "a picture the Console ships (console/web/public/images/items)",
                            "extracted": "a texture extracted from the game",
                            "generic-fallback": "the one shared texture the game names for the item (it can stand for many items)"},
                "fields": {"gameTexture": "the icon texture the Console's manifest names for the item (empty when none)",
                           "comparison": "the manifest's comparison with the game's own picture of the item: identical (pixel hashes equal), within 1 per channel, differs, or no game picture to compare with",
                           "gamePixelSha256": "pixel hash of the game's picture of the item (empty when there is none); equal to sourcePixelSha256 when identical",
                           "maxChannelDelta": "the largest difference in any one 8-bit RGBA channel against the game's picture (null when not measured)",
                           "maxChannelDeltaShown": "the same, as the picture looks (null when not measured)",
                           "reason": "why a picture differs, when the Console's manifest says",
                           "sourcePixelSha256": "SHA-256 over width, height and the raw 8-bit RGBA pixels of the source picture, the same however the PNG was written"},
                "leftOut": {"generatedSwatchTiles": len([s for s in skipped.values() if s.startswith("generated swatch")]),
                            "noPicture": len([s for s in skipped.values() if not s.startswith("generated swatch")]),
                            "why": "palette previews generated from wiki data are CC BY-NC-SA 4.0 (Console ATTRIBUTION.md) and are not used; the rest have no picture"},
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
        if entry["file"] != key + ".webp" or entry["source"] not in COPIED or not all(HASH.fullmatch(str(entry.get(n, ""))) for n in ("sourceSha256", "sourcePixelSha256", "sha256")) or not entry.get("from"):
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
    b.add_argument("--art-manifest", required=True)
    b.add_argument("--src", required=True)
    sub.add_parser("verify")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build(a.art_manifest, a.src)
        return 0
    problems = verify()
    for p in problems:
        print(p, file=sys.stderr)
    print("verify: %s" % ("clean" if not problems else "%d problems" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
