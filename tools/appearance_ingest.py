#!/usr/bin/env python3
"""The operator's tool for a player's appearance captures (the pictures the Appearance tab shows). Offline: it reads picture files and
writes the capture folder; it makes no network call and never touches the game, the Console or a dataset's data.

  python tools/appearance_ingest.py --captures DIR --token <dataset file name> add --source FILE --view card --variant hooded
        [--eyes ibad] [--weapon ITEM_KEY] [--crop X,Y,W,H] [--redact X,Y,W,H ... [--redact-blend]] [--captured-at ISO]
        [--depicts-from-dataset DATASETS_DIR | --gear KEY,KEY,...]
  python tools/appearance_ingest.py ... list
  python tools/appearance_ingest.py ... approve N        look at the picture first: only approved pictures are ever shown; it replaces the approved
                                                         picture of the same view, variant, eyes and weapon (that is how a player replaces a capture)
  python tools/appearance_ingest.py ... remove N
  python tools/appearance_ingest.py ... prefer [--variant hooded|unhooded] [--eyes default|ibad] [--weapon ITEM_KEY]
  python tools/appearance_ingest.py ... purge            delete the whole folder of this token

A capture is an in-game screenshot the player took of their own character (the character-select screen for the head and shoulders, the
inventory screen for the full body). `add` crops it to the character, paints out any rectangle you name with --redact (game windows, a
name plate, an account line), checks it, and writes a new WebP with no metadata. It never edits the person: no retouching, no new eyes,
no re-lighting. An Eyes of Ibad picture is a capture of the unhooded character with the Eyes of Ibad on (--eyes ibad), taken in the game.
The picture is not shown until `approve`. Replacing a capture changes only this folder: nothing in the game changes.

The player's folder is named by the first 32 hex digits of their dataset token (the file name of their dataset): `--token` takes that
name. The tool refuses anything else. The Pillow package is needed (requirements.txt).
"""
import argparse, hashlib, io, json, os, re, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE]

import appearance  # noqa: E402

MAX_SOURCE_BYTES = 40 << 20
MAX_SOURCE_PIXELS = 60_000_000
FORMATS = {"PNG", "JPEG", "WEBP"}
LIMITS = {"avatar": 768, "card": 1800}     # the longest side of what is kept
FILL = (27, 22, 18)                        # what a redacted rectangle is painted with: a dark neutral that reads as 'removed'
RECT = re.compile(r"(\d{1,5}),(\d{1,5}),(\d{1,5}),(\d{1,5})")


def rect(text):
    m = RECT.fullmatch(text or "")
    if not m:
        raise SystemExit("a rectangle is X,Y,W,H in whole pixels, like 120,40,900,1100")
    x, y, w, h = (int(v) for v in m.groups())
    if w < 1 or h < 1:
        raise SystemExit("a rectangle needs a width and a height")
    return x, y, w, h


def open_source(path):
    """The source picture as an RGB(A) image, or exit. Refuses a file that is too big, not PNG, JPEG or WebP, animated or truncated."""
    from PIL import Image  # imported here: the rest of the tool (list, approve, prefer) needs no picture library
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise SystemExit("cannot read %s (%s)" % (path, e.strerror))
    if size > MAX_SOURCE_BYTES:
        raise SystemExit("the picture is larger than %d MiB" % (MAX_SOURCE_BYTES >> 20))
    Image.MAX_IMAGE_PIXELS = MAX_SOURCE_PIXELS
    try:
        with open(path, "rb") as f:
            data = f.read()
        probe = Image.open(io.BytesIO(data))
        if probe.size[0] * probe.size[1] > MAX_SOURCE_PIXELS:  # Pillow itself only refuses beyond twice this
            raise SystemExit("the picture has more than %d million pixels" % (MAX_SOURCE_PIXELS // 1_000_000))
        if probe.format not in FORMATS:
            raise SystemExit("only PNG, JPEG and WebP pictures are accepted (this one is %s)" % probe.format)
        if getattr(probe, "n_frames", 1) != 1:
            raise SystemExit("an animated picture is not accepted")
        probe.verify()  # a damaged file stops here
        image = Image.open(io.BytesIO(data))
        image.load()
    except SystemExit:
        raise
    except Exception as e:  # Pillow raises many kinds for a bad file; none of them is worth more than the class name
        raise SystemExit("the picture could not be read (%s)" % type(e).__name__)
    return image.convert("RGBA" if "A" in image.getbands() or image.mode in ("P", "LA") else "RGB")


def surround(image, x, y, rw, rh, ring=3):
    """The middle colour of the pixels in a thin frame just outside a rectangle (the backdrop next to it), so a painted-out area blends in."""
    w, h = image.size
    seen = []  # only the backdrop's own (bluish, dark) pixels count: an arm or a boot at the edge must not tint the patch
    for py in range(max(0, y - ring), min(h, y + rh + ring)):
        for px in range(max(0, x - ring), min(w, x + rw + ring)):
            if not (x <= px < x + rw and y <= py < y + rh):
                c = image.getpixel((px, py))[:3]
                if c[2] >= c[0] + 6 and max(c) < 110:
                    seen.append(c)
    if not seen:
        return FILL
    return tuple(sorted(c[i] for c in seen)[len(seen) // 2] for i in range(3))


def prepare(image, view, crop=None, redact=(), blend=False):
    """The picture as it will be kept: cropped, redacted, resized to the limit, no metadata. The avatar must come out square."""
    from PIL import Image, ImageDraw
    w, h = image.size
    box = (0, 0, w, h)
    if crop:
        x, y, cw, ch = crop
        if x + cw > w or y + ch > h:
            raise SystemExit("the crop runs outside the picture (%d x %d)" % (w, h))
        box = (x, y, x + cw, y + ch)
    fills = [surround(image, *r) if blend else FILL for r in redact]  # read before anything is painted
    draw = ImageDraw.Draw(image)
    for (x, y, rw, rh), fill in zip(redact, fills):  # in the SOURCE picture's pixels, before the crop, so the numbers are read off the screenshot
        draw.rectangle((x, y, x + rw - 1, y + rh - 1), fill=tuple(fill) + ((255,) if image.mode == "RGBA" else ()))
    image = image.crop(box)
    if view == "avatar" and image.size[0] != image.size[1]:
        raise SystemExit("the avatar must be square after the crop (it is %d x %d): give --crop with an equal width and height" % image.size)
    limit = LIMITS[view]
    if max(image.size) > limit:
        scale = limit / max(image.size)
        image = image.resize((max(64, round(image.size[0] * scale)), max(64, round(image.size[1] * scale))), Image.LANCZOS)
    if min(image.size) < 64:
        raise SystemExit("the picture is smaller than 64 pixels on a side")
    clean = Image.new(image.mode, image.size)  # a new image: nothing of the source's metadata can come along
    clean.paste(image)
    return clean


def encode(image):
    """WebP bytes no larger than the portal serves (appearance.MAX_IMAGE): the quality comes down until it fits."""
    for quality in (88, 80, 72, 64, 56):
        out = io.BytesIO()
        image.save(out, "WEBP", quality=quality, method=4)  # no exif, icc or xmp argument: nothing is carried
        if out.tell() <= appearance.MAX_IMAGE:
            return out.getvalue()
    raise SystemExit("the picture is still larger than %d MiB at the lowest quality: crop it tighter" % (appearance.MAX_IMAGE >> 20))


# ------------------------------------------------------------------------------------------------ the folder
def folder_for(captures, token):
    stem = appearance.stem_of(token) or (token if appearance.STEM.fullmatch(token or "") else None)
    folder = appearance.folder_of(captures, stem)
    if folder is None:
        raise SystemExit("--token is the dataset's file name: 32 hex digits and .json")
    return folder


def read_raw(folder):
    path = os.path.join(folder, "manifest.json")
    if not os.path.exists(path):
        return {"schema": appearance.SCHEMA, "images": [], "preferences": {}}
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raise SystemExit("manifest.json cannot be read: not changed")
    if not isinstance(raw, dict) or raw.get("schema") != appearance.SCHEMA or not isinstance(raw.get("images"), list):
        raise SystemExit("manifest.json is not the shape this tool writes: not changed")
    return raw


def write_file(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".w-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, 0o640)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def save_manifest(folder, raw):
    checked = appearance.validate_manifest(raw)
    if checked is None or len(checked["images"]) != len(raw.get("images", ())):  # validate_manifest drops a bad entry quietly: that must not pass here
        raise SystemExit("the manifest would not be valid (two approved pictures for one slot, or a bad entry): not written")
    write_file(os.path.join(folder, "manifest.json"), json.dumps(raw, indent=1, sort_keys=True).encode("utf-8"))


def depicts_from(args, captures_token):
    """What the picture shows, for the out-of-date check: the keys of the worn items (from the dataset's last gear read, or --gear)."""
    if args.gear is not None:
        keys = [k for k in args.gear.split(",") if k]
    elif args.depicts_from_dataset:
        path = os.path.join(args.depicts_from_dataset, captures_token if captures_token.endswith(".json") else captures_token + ".json")
        try:
            with open(path, encoding="utf-8") as f:
                gear = appearance.gear_of(json.load(f))
        except (OSError, ValueError):
            raise SystemExit("the dataset cannot be read: use --gear instead")
        if gear is None:
            raise SystemExit("the dataset has no gear read yet: use --gear, or add the picture later")
        keys = [g["item"] for g in gear["equipped"]]
    else:
        return None
    if len(keys) > appearance.MAX_GEAR or not all(appearance.KEY.fullmatch(k) for k in keys):
        raise SystemExit("--gear is a comma-separated list of item keys (letters, digits and underscores)")
    return {"gear": sorted(set(keys)), "weapon": args.weapon}


def cmd_add(a, folder):
    if a.view == "avatar" and a.weapon:
        raise SystemExit("a weapon goes with the full-body card only")
    if a.eyes == "ibad" and a.variant != "unhooded":
        raise SystemExit("Eyes of Ibad is for the unhooded view; the hooded lenses stay as they are")
    if a.weapon and not appearance.KEY.fullmatch(a.weapon):
        raise SystemExit("--weapon is an item key (letters, digits and underscores)")
    captured = a.captured_at or appearance.iso(__import__("time").time())
    if appearance.parse_time(captured) is None:
        raise SystemExit("--captured-at is a time with a zone, like 2026-12-07T21:30:00-08:00")
    depicts = depicts_from(a, a.token)
    image = prepare(open_source(a.source), a.view, rect(a.crop) if a.crop else None, [rect(r) for r in a.redact], a.redact_blend)
    body = encode(image)
    raw = read_raw(folder)
    n = next((i for i in range(1, 100) if i not in {e.get("n") for e in raw["images"] if isinstance(e, dict)}), None)
    if n is None or len(raw["images"]) >= appearance.MAX_IMAGES:
        raise SystemExit("this player has the most pictures allowed: remove one first")
    entry = {"n": n, "view": a.view, "variant": a.variant, "eyes": a.eyes, "weapon": a.weapon or None, "capturedAt": captured,
             "width": image.size[0], "height": image.size[1], "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
             "approved": False, "depicts": depicts, "source": "capture"}
    write_file(os.path.join(folder, "i%d.webp" % n), body)
    raw["images"].append(entry)
    save_manifest(folder, raw)
    print("Added picture %d (%d x %d, %d KiB). It is not shown until you run: approve %d" % (n, entry["width"], entry["height"], len(body) >> 10, n))


def slot_of(e):
    return (e.get("view"), e.get("variant"), e.get("eyes", "default"), e.get("weapon"))


def cmd_approve(a, folder):
    raw = read_raw(folder)
    target = next((e for e in raw["images"] if isinstance(e, dict) and e.get("n") == a.n), None)
    if target is None:
        raise SystemExit("there is no picture %d" % a.n)
    gone = [e for e in raw["images"] if isinstance(e, dict) and e.get("n") != a.n and e.get("approved") and slot_of(e) == slot_of(target)]
    target["approved"] = True
    raw["images"] = [e for e in raw["images"] if e not in gone]
    save_manifest(folder, raw)
    for e in gone:  # the replaced picture goes with its file
        try:
            os.remove(os.path.join(folder, "i%d.webp" % e["n"]))
        except OSError:
            pass
    print("Picture %d is approved and shown.%s" % (a.n, " It replaced picture%s %s." % ("s" if len(gone) > 1 else "", ", ".join(str(e["n"]) for e in gone)) if gone else ""))


def cmd_remove(a, folder):
    raw = read_raw(folder)
    keep = [e for e in raw["images"] if not (isinstance(e, dict) and e.get("n") == a.n)]
    if len(keep) == len(raw["images"]):
        raise SystemExit("there is no picture %d" % a.n)
    raw["images"] = keep
    save_manifest(folder, raw)
    try:
        os.remove(os.path.join(folder, "i%d.webp" % a.n))
    except OSError:
        pass
    print("Removed picture %d." % a.n)


def cmd_prefer(a, folder):
    raw = read_raw(folder)
    prefs = dict(raw.get("preferences") or {})
    for key in ("variant", "eyes", "weapon"):
        value = getattr(a, key)
        if value == "none":
            prefs.pop(key, None)
        elif value is not None:
            if key == "weapon" and not appearance.KEY.fullmatch(value):
                raise SystemExit("--weapon is an item key")
            prefs[key] = value
    raw["preferences"] = prefs
    save_manifest(folder, raw)
    print("Preferences: %s" % (json.dumps(prefs, sort_keys=True) if prefs else "none"))


def cmd_list(a, folder):
    raw = read_raw(folder)
    print("schema %s, %d picture(s), preferences %s" % (raw.get("schema"), len(raw["images"]), json.dumps(raw.get("preferences") or {}, sort_keys=True)))
    for e in sorted((e for e in raw["images"] if isinstance(e, dict)), key=lambda e: e.get("n", 0)):
        print("  %2s  %-6s %-8s eyes=%-7s weapon=%-24s %s  %sx%s  %s" % (e.get("n"), e.get("view"), e.get("variant"), e.get("eyes", "default"), e.get("weapon") or "-",
                                                                     "APPROVED" if e.get("approved") else "waiting ", e.get("width"), e.get("height"), e.get("capturedAt")))


def cmd_purge(a, folder):
    stem = os.path.basename(folder)
    if not appearance.remove_captures(os.path.dirname(folder), stem):
        raise SystemExit("the folder could not be removed")
    print("Removed this player's capture folder.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Manage a player's appearance captures (offline).")
    ap.add_argument("--captures", required=True, metavar="DIR", help="the capture folder the portal is started with (--captures)")
    ap.add_argument("--token", required=True, help="the player's dataset file name (32 hex digits and .json)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("--source", required=True)
    add.add_argument("--view", required=True, choices=appearance.VIEWS)
    add.add_argument("--variant", required=True, choices=appearance.VARIANTS)
    add.add_argument("--eyes", default="default", choices=appearance.EYES)
    add.add_argument("--weapon")
    add.add_argument("--crop", metavar="X,Y,W,H")
    add.add_argument("--redact", action="append", default=[], metavar="X,Y,W,H")
    add.add_argument("--redact-blend", action="store_true", help="paint each --redact area with the backdrop colour next to it instead of the dark neutral")
    add.add_argument("--captured-at", metavar="ISO")
    group = add.add_mutually_exclusive_group()
    group.add_argument("--depicts-from-dataset", metavar="DATASETS_DIR")
    group.add_argument("--gear", metavar="KEY,KEY,...")
    for name in ("approve", "remove"):
        p = sub.add_parser(name)
        p.add_argument("n", type=int)
    prefer = sub.add_parser("prefer")
    prefer.add_argument("--variant", choices=appearance.VARIANTS + ("none",))
    prefer.add_argument("--eyes", choices=appearance.EYES + ("none",))
    prefer.add_argument("--weapon")
    sub.add_parser("list")
    sub.add_parser("purge")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.captures):
        raise SystemExit("--captures must be an existing folder")
    folder = folder_for(a.captures, a.token)
    {"add": cmd_add, "approve": cmd_approve, "remove": cmd_remove, "prefer": cmd_prefer, "list": cmd_list, "purge": cmd_purge}[a.cmd](a, folder)


if __name__ == "__main__":
    main()
