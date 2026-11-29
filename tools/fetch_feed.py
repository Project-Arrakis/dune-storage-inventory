#!/usr/bin/env python3
"""Fetch YOUR Player Portal storage feed once, using your own signed-in browser profile.

It sends the same single same-origin request the portal page itself makes when you open it.
One request per run; schedule it at most daily. It reads only your own player data.

First time (opens a visible browser; sign in to the portal, then press Enter):
    python3 tools/fetch_feed.py --server-id <uuid> --login
Every run after that (headless):
    python3 tools/fetch_feed.py --server-id <uuid> --out data/feed.json [--build data/items.json]

The profile directory holds your session cookies. Keep it out of git and out of cloud sync.
Exit codes: 0 ok, 2 session expired (run --login again), 3 unexpected response.
"""
import argparse, json, os, subprocess, sys, tempfile

ORIGIN = "https://dunedocker.app"


def validate(feed):
    """Return None if the feed looks usable, else a reason string."""
    try:
        s = feed["player"]["storage"]
        if not isinstance(s["items"], list) or not isinstance(s["containers"], list):
            return "storage.items / storage.containers are not lists"
    except (KeyError, TypeError):
        return "missing player.storage"
    return None


def default_profile():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "dune-storage-inventory", "browser-profile")


class PortalError(Exception):
    def __init__(self, message, code=3):
        super().__init__(message)
        self.code = code


def _browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise PortalError("Install first: pip install playwright && python -m playwright install chromium", 1)
    return sync_playwright


def _open(playwright, profile, server_id, headless):
    os.makedirs(profile, exist_ok=True)
    ctx = playwright.chromium.launch_persistent_context(profile, headless=headless)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(ORIGIN + "/player.html?id=" + server_id)
    return ctx, page


def login(server_id, profile):
    """Open a visible browser so the user can sign in once."""
    with _browser()() as p:
        ctx, _ = _open(p, profile, server_id, headless=False)
        input("Sign in to the portal in the browser window, then press Enter here... ")
        ctx.close()


def fetch_portal(server_id, profile):
    """One request for the signed-in player's own feed. Raises PortalError."""
    sync_playwright = _browser()
    path = "/api/v1/servers/%s/player-portal" % server_id
    try:
        with sync_playwright() as p:
            ctx, page = _open(p, profile, server_id, headless=True)
            res = page.evaluate(
                "p => fetch(p, {credentials: 'same-origin'}).then(async r => ({status: r.status, text: await r.text()}))",
                path)
            ctx.close()
    except Exception as e:  # the browser library raises its own error types
        raise PortalError("browser step failed: %s" % str(e).splitlines()[0])
    if res["status"] in (401, 403):
        raise PortalError("Session expired or not signed in. Run tools/fetch_feed.py with --login.", 2)
    try:
        feed = json.loads(res["text"])
    except ValueError:
        feed = None
    bad = "HTTP %s" % res["status"] if res["status"] != 200 else (validate(feed) if feed else "not JSON")
    if bad:
        raise PortalError("Unexpected response: %s" % bad)
    return feed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--server-id", required=True)
    ap.add_argument("--profile", default=default_profile())
    ap.add_argument("--out", default="data/feed.json")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--build", metavar="ITEMS_JSON", help="run build_inventory.py afterwards")
    ap.add_argument("--bases", help="mapping file for --build (default: data/container_bases.json if present)")
    ap.add_argument("--build-out", default="data")
    a = ap.parse_args()
    try:
        if a.login:
            login(a.server_id, a.profile)
            print("Session saved to", a.profile)
            return
        feed = fetch_portal(a.server_id, a.profile)
    except PortalError as e:
        print(e, file=sys.stderr)
        sys.exit(e.code)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(a.out)), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(feed, f)
    os.replace(tmp, a.out)  # never leave a half-written feed behind
    print("Saved %s (%d item rows, %d containers, truncated=%s)" % (
        a.out, len(feed["player"]["storage"]["items"]), len(feed["player"]["storage"]["containers"]),
        feed["player"]["storage"].get("truncated")))
    if a.build:
        cmd = [sys.executable, os.path.join(os.path.dirname(__file__), "..", "build_inventory.py"),
               a.out, a.build, "--out", a.build_out]
        if a.bases:
            cmd += ["--bases", a.bases]
        sys.exit(subprocess.call(cmd))


if __name__ == "__main__":
    main()
