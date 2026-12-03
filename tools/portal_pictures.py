#!/usr/bin/env python3
"""Copy the pictures the portal shows into portal/img/, with a manifest that says where each one came from.

  python tools/portal_pictures.py build --set specialization --keys <key map .json> --src <folder the map's files are under> [--compare <folder of extracted textures>, repeatable] [--strip <prefix>]
  python tools/portal_pictures.py verify

`build` reads a key map (entry key -> {texture, file, source}, the form the Dune Docker Console uses in
console/web/src/lib/gamePictures/), copies the picture each key names to portal/img/<set>/<key in lower case, letters and digits only>.png
("Scout Ornithopter" is scoutornithopter.png; with `--strip DA_House`, "DA_HouseAlexin" is alexin.png), and records
it in portal/img/manifest.json: the set, the key, the game texture the map names, where the file came from, the SHA-256 of the
source file, a pixel hash of it (SHA-256 over width, height and the raw 8-bit RGBA pixels), the SHA-256 of the file written, and
how it compares with the extracted texture of that name when one is given (the largest difference in any one 8-bit channel, or
that there was nothing to compare with; when the extracted texture is larger, also how far it is from the picture once scaled down
to the picture's size with a Lanczos filter, in `maxChannelDeltaScaled`: a measure of how close the picture is, not proof that it
is the same file). It is not assumed that a Console picture is the game's own texture.

The page picks a picture only by a key it looks up in portal/js/art.js; the file names here must be the ones that table lists
(tests/test_portal_pictures.py checks it). `verify` checks that every manifest entry has its file with the right hash and that no
other file sits in portal/img/. Nothing is fetched from anywhere.
"""
import argparse, hashlib, io, json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.join(os.path.dirname(HERE), "portal", "img")
NAME = re.compile(r"[a-z0-9]+")  # what a file name may be: the servers serve only img/<set>/<name>.png with letters and digits
SLUG = re.compile(r"[^a-z0-9]+")


def file_name(key, strip=""):
    """The file name for a key: lower case, only letters and digits (the Console's labels have spaces and underscores).
    `strip` is a prefix the key may start with that is not part of the name (the Console keys houses as DA_HouseAlexin)."""
    return SLUG.sub("", (key[len(strip):] if strip and key.startswith(strip) else key).lower())
SET = re.compile(r"[a-z]+")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def pixel_hash(image):
    image = image.convert("RGBA")
    return sha256(image.width.to_bytes(4, "big") + image.height.to_bytes(4, "big") + image.tobytes())


def compare(image, texture, compare_dir):
    """What the comparison with the extracted texture of that name found, as fields for the manifest. `compare_dir` is a folder
    or a list of folders; the first one that holds the texture is used and named in `comparedWith` (its last two path parts)."""
    from PIL import Image, ImageChops
    folders = [compare_dir] if isinstance(compare_dir, str) else list(compare_dir or [])
    path = next((os.path.join(d, texture + ".png") for d in folders if texture and os.path.isfile(os.path.join(d, texture + ".png"))), "")
    if not path:
        return {"comparison": "no extracted texture to compare with", "maxChannelDelta": None}
    with_ = {"comparedWith": "/".join(os.path.normpath(os.path.dirname(path)).split(os.sep)[-2:])}
    other = Image.open(path).convert("RGBA")
    if other.size != image.size:
        out = {**with_, "comparison": "size differs (%dx%d against %dx%d)" % (image.width, image.height, other.width, other.height), "maxChannelDelta": None}
        # only a texture of the same shape can be scaled down to the picture; one of another shape was cropped or padded, so no figure
        if other.width >= image.width and other.height >= image.height and other.width * image.height == other.height * image.width:
            scaled = other.resize(image.size, Image.LANCZOS)
            out["maxChannelDeltaScaled"] = max(hi for _, hi in ImageChops.difference(image.convert("RGBA"), scaled).getextrema())
        return out
    delta = max(hi for _, hi in ImageChops.difference(image.convert("RGBA"), other).getextrema())
    return {**with_, "comparison": "identical" if delta == 0 else "within 1 per channel" if delta == 1 else "differs", "maxChannelDelta": delta}


def check_keys(keys, strip=""):
    """{key: file name} for a key map, or SystemExit for a key that cannot be a safe file name, two keys that give one name, or a
    picture path that is absolute or leaves the source folder."""
    names, seen = {}, {}
    for key, entry in keys.items():
        name = file_name(key, strip)
        if not NAME.fullmatch(name) or key.startswith((".", "/", "\\")) or ".." in key:
            raise SystemExit("key %r cannot be a file name (letters and digits only)" % key)
        if name in seen:
            raise SystemExit("keys %r and %r give the same file name %s" % (seen[name], key, name))
        relative = str(entry.get("file", ""))
        if not relative or os.path.isabs(relative) or ".." in relative.replace("\\", "/").split("/"):
            raise SystemExit("%s: the picture path must be relative to the source folder" % key)
        seen[name], names[key] = key, name
    return names


def build(set_name, keys_path, src_dir, compare_dir=None, out=IMG, strip=""):
    if not SET.fullmatch(set_name):
        raise SystemExit("a set name is lower-case letters only")
    with open(keys_path, encoding="utf-8") as f:
        keys = json.load(f)
    names = check_keys(keys, strip)  # every key is checked before anything is read or written (and before Pillow is needed)
    from PIL import Image  # only building needs Pillow: a maintainer's job, so verify and the checks above run without it
    manifest_path = os.path.join(out, "manifest.json")
    manifest = json.load(open(manifest_path, encoding="utf-8")) if os.path.isfile(manifest_path) else {"pictures": {}}
    folder = os.path.join(out, set_name)
    os.makedirs(folder, exist_ok=True)
    mine = {}
    for key, entry in sorted(keys.items()):
        name = names[key]
        relative = entry["file"]
        source = os.path.join(src_dir, *relative.split("/"))
        if not os.path.isfile(source):
            raise SystemExit("%s: %s is not in %s" % (key, entry["file"], src_dir))
        raw = read_bytes(source)
        image = Image.open(io.BytesIO(raw))
        dest = os.path.join(folder, name + ".png")
        shutil.copyfile(source, dest)
        mine["%s/%s.png" % (set_name, name)] = {
            "key": key, "gameTexture": entry.get("texture", ""), "mapSource": entry.get("source", ""), "from": "console/web/public/" + ("" if entry["file"].startswith("assets/") else "images/") + entry["file"],
            "width": image.width, "height": image.height, "sourceSha256": sha256(raw), "sourcePixelSha256": pixel_hash(image), "sha256": sha256(read_bytes(dest)),
            **compare(image, entry.get("texture", ""), compare_dir)}
    pictures = {k: v for k, v in manifest["pictures"].items() if not k.startswith(set_name + "/")}
    pictures.update(mine)
    manifest = {"note": "Pictures the portal shows, by file. Each is a picture of a game thing; it is not claimed to be the game's own texture: "
                        "comparison and maxChannelDelta say what was measured against the extracted texture of the same name.",
                "pictures": dict(sorted(pictures.items()))}
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1)
        f.write("\n")
    for stray in os.listdir(folder):
        if "%s/%s" % (set_name, stray) not in mine:
            os.remove(os.path.join(folder, stray))
    print("%d pictures in %s" % (len(mine), folder))


def verify(out=IMG):
    """A list of problems; empty when every manifest entry has its file with the right hash and nothing else is in the folder."""
    path = os.path.join(out, "manifest.json")
    if not os.path.isfile(path):
        return ["no manifest.json in %s" % out]
    with open(path, encoding="utf-8") as f:
        pictures = json.load(f)["pictures"]
    problems = []
    for name, entry in pictures.items():
        file = os.path.join(out, *name.split("/"))
        if not os.path.isfile(file):
            problems.append("%s: file missing" % name)
        elif sha256(read_bytes(file)) != entry["sha256"]:
            problems.append("%s: file does not match its hash" % name)
        if not all(entry.get(k) for k in ("key", "from", "sourceSha256", "sourcePixelSha256", "sha256")):
            problems.append("%s: manifest entry incomplete" % name)
    on_disk = {"%s/%s" % (d, n) for d in os.listdir(out) if os.path.isdir(os.path.join(out, d)) for n in os.listdir(os.path.join(out, d))}
    problems.extend("%s: not in the manifest" % n for n in sorted(on_disk - set(pictures)))
    problems.extend("%s: not a letters-and-digits png name" % n for n in sorted(pictures) if not re.fullmatch(r"[a-z]+/[a-z0-9]+\.png", n))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--set", required=True)
    b.add_argument("--keys", required=True)
    b.add_argument("--src", required=True)
    b.add_argument("--compare", action="append")
    b.add_argument("--strip", default="")
    sub.add_parser("verify")
    a = ap.parse_args(argv)
    if a.cmd == "build":
        build(a.set, a.keys, a.src, a.compare, strip=a.strip)
        return 0
    problems = verify()
    for p in problems:
        print(p, file=sys.stderr)
    print("verify: %s" % ("clean" if not problems else "%d problems" % len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
