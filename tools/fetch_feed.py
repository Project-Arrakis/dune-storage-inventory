#!/usr/bin/env python3
"""Fetch YOUR Player Portal storage feed once, using your own signed-in browser profile.

Each run opens your player page once and then sends one same-origin request of its own for your
feed. The page makes whatever requests it makes by itself, which may include that same one, so a run
is not guaranteed to be a single request. Schedule it at most daily. It reads only your own player
data.

First time (opens a visible browser; sign in to the portal, then press Enter):
    python3 tools/fetch_feed.py --server-id <uuid> --login
Every run after that (headless):
    python3 tools/fetch_feed.py --server-id <uuid> --out data/feed.json [--build data/items.json]

The profile directory holds your session cookies. Keep it out of git and out of cloud sync.
Replacing a saved feed keeps the old one beside it (feed.previous.json for feed.json). A feed with no
item rows never replaces one that has some.
Exit codes: 0 ok, 1 playwright missing or the file could not be saved, 2 session expired (run
--login again), 3 unexpected response, nothing saved. With --build, then build_inventory.py's code.
"""
import argparse, json, os, subprocess, sys, tempfile, time
from urllib.parse import urlsplit

sys.path.insert(1, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import build_inventory  # noqa: E402

ORIGIN = "https://dunedocker.app"
MAX_BODY = 20 * 1024 * 1024  # largest answer accepted, characters
ATTEMPTS = 10  # tries at a file another program holds open; about 5 seconds in all


def validate(feed):
    """Return None if the feed looks usable, else a reason string."""
    try:
        s = feed["player"]["storage"]
        if not isinstance(s["items"], list) or not isinstance(s["containers"], list):
            return "storage.items / storage.containers are not lists"
    except (KeyError, TypeError):
        return "missing player.storage"
    return None


class NotSaved(Exception):
    """A new feed that must not replace what is on disk."""


def _retry(action):
    """Run a file operation again for a moment if another program has the file locked."""
    for attempt in range(1, ATTEMPTS):
        try:
            return action()
        except PermissionError:
            time.sleep(0.1 * attempt)
    return action()


def write_atomic(path, data):
    """Replace a file in one step: never half written, and no temporary copy left behind."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        _retry(lambda: os.replace(tmp, path))
    finally:
        if os.path.exists(tmp):
            _retry(lambda: os.unlink(tmp))


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _has_items(saved):
    try:
        feed = json.loads(saved.decode("utf-8-sig"))
        return bool(feed.get("player", feed)["storage"]["items"])
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False  # not a readable feed, so there is no count to protect


def _replaces_count(saved, new):
    """False when keeping saved as the previous feed would only push out a better earlier one: it holds
    the same rows as the new feed, or both were cut short."""
    try:
        feed = json.loads(saved.decode("utf-8-sig"))
        old = feed.get("player", feed)["storage"]
        storage = new.get("player", new)["storage"]
        return old["items"] != storage["items"] and not (old.get("truncated") and storage.get("truncated"))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return True  # keep a copy of anything that cannot be compared


def previous_path(path):
    stem, extension = os.path.splitext(path)
    return stem + ".previous" + extension


def save_feed(feed, path):
    """Check a new feed, then put it at path, keeping the one it replaces. Raises NotSaved or OSError."""
    try:
        build_inventory.check_feed(feed)
        data = json.dumps(feed).encode("utf-8")
    except (ValueError, RecursionError) as e:
        raise NotSaved("the answer is not a usable feed, so it was not saved: %s" % e)
    old = _retry(lambda: _read(path))
    if not feed.get("player", feed)["storage"]["items"] and old is not None and _has_items(old):
        raise NotSaved("the new answer has no items but the saved feed does, so it was not saved. If the "
                       "storage really is empty, delete %s and fetch again" % path)
    if old is not None and _replaces_count(old, feed):
        write_atomic(previous_path(path), old)
    write_atomic(path, data)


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


def _on_portal(url):
    return urlsplit(url)[:2] == urlsplit(ORIGIN)[:2]


def _on_player_page(url):
    return _on_portal(url) and urlsplit(url).path.startswith("/player")


def fetch_portal(server_id, profile):
    """Open the player page, then ask once for the signed-in player's own feed. Raises PortalError."""
    sync_playwright = _browser()
    path = "/api/v1/servers/%s/player-portal" % server_id
    signed_out = PortalError("Session expired or not signed in. Run tools/fetch_feed.py with --login.", 2)
    try:
        with sync_playwright() as p:
            ctx, page = _open(p, profile, server_id, headless=True)
            res = None
            if _on_portal(page.url):  # a sign-in page elsewhere is never asked for the feed
                try:
                    res = page.evaluate(
                        "p => fetch(p, {credentials: 'same-origin'}).then(async r => "
                        "({status: r.status, text: await r.text()}))", path)
                except Exception:
                    if _on_player_page(page.url):
                        raise
            moved, away = not _on_player_page(page.url), not _on_portal(page.url)
            ctx.close()
    except Exception as e:  # the browser library raises its own error types
        raise PortalError("browser step failed: %s" % (str(e).splitlines() or [type(e).__name__])[0])
    if res is None or res["status"] in (401, 403):
        raise signed_out
    if len(res["text"]) > MAX_BODY:
        raise PortalError("Unexpected response: over %d MB" % (MAX_BODY >> 20))
    try:
        feed = json.loads(res["text"])
    except (ValueError, RecursionError):  # not JSON, or nested too deeply to read
        feed = None
    bad = "HTTP %s" % res["status"] if res["status"] != 200 else (validate(feed) if feed else "not JSON")
    # sent to another site, or from the player page to some other page, instead of the feed
    if bad and (away or (moved and res["status"] == 200)):
        raise signed_out
    if bad:
        raise PortalError("Unexpected response: %s" % bad)
    return feed


def saved_line(path, storage):
    """The line that says what was saved, with what a newer portal says it left out."""
    omitted = [storage.get("omittedItemRows"), storage.get("omittedContainers")]
    left = ", left out: %d item rows, %d containers" % tuple(n or 0 for n in omitted) if any(n is not None for n in omitted) else ""
    return "Saved %s (%d item rows, %d containers, truncated=%s%s)" % (
        path, len(storage["items"]), len(storage["containers"]), storage.get("truncated"), left)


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
    try:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        save_feed(feed, a.out)
    except (NotSaved, OSError) as e:
        kept = "Previous feed kept" if os.path.isfile(a.out) else "No feed saved"
        if isinstance(e, NotSaved):
            print("%s: %s" % (kept, e), file=sys.stderr)
            sys.exit(3)
        print("%s: could not write the file; close any program that has it open and run again (%s)" % (kept, e),
              file=sys.stderr)
        sys.exit(1)
    print(saved_line(a.out, feed["player"]["storage"]))
    if a.build:
        cmd = [sys.executable, os.path.join(os.path.dirname(__file__), "..", "build_inventory.py"),
               a.out, a.build, "--out", a.build_out]
        if a.bases:
            cmd += ["--bases", a.bases]
        sys.exit(subprocess.call(cmd))


if __name__ == "__main__":
    main()
