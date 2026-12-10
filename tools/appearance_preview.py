#!/usr/bin/env python3
"""A preview of the portal with the Appearance tab, for the operator's own computer: it builds a small static site from a capture folder and serves it.

  python tools/appearance_preview.py --captures DIR --token <dataset file name> [--dataset FILE] [--name TEXT] [--out DIR] [--port 8099] [--no-serve]

What it does: copies the classic page (portal/) into OUT/portal/, writes a dataset (the invented sample character unless --dataset names a hosted
dataset file) as the page's data, writes the Appearance answer by the same code the hosted server uses (tools/appearance.py: only approved
pictures, the gear panel without the backpack, the out-of-date check) and the approved pictures next to it, then serves OUT on 127.0.0.1. Open
http://127.0.0.1:PORT/portal/ and choose the Appearance tab.

It is a preview, not the hosted portal: there is no sign-in and no Console, the data is a file, and nothing leaves this computer. OUT holds the
pictures, so it is as private as the capture folder is. It never touches the game, a Console or a dataset's source.
"""
import argparse, http.server, json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import appearance  # noqa: E402

PORTAL = os.path.join(ROOT, "portal")


def build_site(captures, token, out, dataset=None, name=None, now=None):
    """Writes OUT/portal/... and returns the number of pictures written. Raises SystemExit with a plain message when something is missing."""
    stem = appearance.stem_of(token)
    if stem is None:
        raise SystemExit("--token is the player's dataset file name: 32 hex digits and .json")
    manifest = appearance.load_manifest(captures, stem)
    if manifest is None:
        raise SystemExit("no usable manifest in the capture folder for this token")
    site = os.path.join(out, "portal")
    if os.path.isdir(site):
        shutil.rmtree(site)
    for part in ("index.html", "css", "js", "img", "sample"):
        src, dst = os.path.join(PORTAL, part), os.path.join(site, part)
        if os.path.isdir(src):
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("tests", "fixtures"))
        elif os.path.isfile(src):
            os.makedirs(site, exist_ok=True)
            shutil.copy2(src, dst)
    with open(dataset or os.path.join(PORTAL, "sample", "d1.json"), encoding="utf-8") as f:
        data = json.load(f)
    if name and isinstance(data.get("player"), dict) and isinstance(data["player"].get("overview"), dict):
        data["player"]["overview"]["characterName"] = name
    inv = (data.get("player") or {}).get("inventory")
    when = appearance.iso(now if now is not None else time.time())
    if dataset is None:  # the invented sample character: say it was read just now, so the preview does not look like an outage
        data["observedAt"] = when
        if isinstance(inv, dict):
            inv["observedAt"] = when
    elif isinstance(inv, dict) and not inv.get("observedAt") and data.get("observedAt"):
        inv["observedAt"] = data["observedAt"]  # a dataset from before the collector stamped the gear read: the dataset's own time
    folder = os.path.join(site, "data")
    os.makedirs(os.path.join(folder, "d1", "appearance"))
    with open(os.path.join(PORTAL, "sample", "profile.json"), encoding="utf-8") as f:
        profile = json.load(f)
    profile["datasets"] = [d for d in profile.get("datasets", []) if d.get("id") == "d1"]  # one character here
    profile["generated"] = when
    for path, body in (("profile.json", profile), ("d1.json", data), (os.path.join("d1", "appearance.json"), appearance.build(data, manifest, now if now is not None else time.time()))):
        with open(os.path.join(folder, path), "w", encoding="utf-8") as f:
            json.dump(body, f)
    written = 0
    for e in manifest["images"]:
        if not e["approved"]:
            continue
        got = appearance.read_image(captures, stem, e["n"])
        if got is None:
            raise SystemExit("picture %d is missing or does not match the manifest" % e["n"])
        with open(os.path.join(folder, "d1", "appearance", "i%d.webp" % e["n"]), "wb") as f:
            f.write(got[0])
        written += 1
    return written


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build and serve a preview of the portal's Appearance tab from a capture folder.")
    ap.add_argument("--captures", required=True)
    ap.add_argument("--token", required=True)
    ap.add_argument("--dataset", help="a hosted dataset file for the character (default: the invented sample character)")
    ap.add_argument("--name", help="the character's name for the picture descriptions")
    ap.add_argument("--out", default=os.path.join(os.getcwd(), "appearance-preview"))
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--no-serve", action="store_true")
    a = ap.parse_args(argv)
    count = build_site(a.captures, a.token, a.out, a.dataset, a.name)
    print("Built %d picture(s) into %s" % (count, os.path.join(a.out, "portal")))
    if a.no_serve:
        return 0

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kw):
            super().__init__(*args, directory=a.out, **kw)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Quiet)
    print("Open http://127.0.0.1:%d/portal/  (Ctrl+C stops it)" % a.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
