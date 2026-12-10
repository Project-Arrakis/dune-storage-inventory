#!/usr/bin/env python3
"""Phase C of the hosted Player Portal, as code only: a single-operator pilot server. Nothing is deployed.

  python tools/hosted_pilot.py --datasets DIR [--links FILE] [--state FILE]    http://127.0.0.1:8090/ , this computer only
  python tools/hosted_pilot.py --datasets DIR --init-state                     the first run: creates the empty revoked list
  python tools/hosted_pilot.py ... --public-url https://portal.example.test --allow-network       behind the operator's own TLS front
  python tools/hosted_pilot.py ... --spool DIR      also ask the collector (tools/hosted_collector.py) to prepare a signed-in player's data

It serves the finished per-player datasets that tools/build_hosted.py wrote (one random-named file per character) to the player
who signs in with Steam and to nobody else. A Steam id may link to several datasets (several characters or servers of one
person); the page gets its own, numbered by position in that session's own list. Design: docs/HOSTED-PORTAL-THREAT-MODEL.md; decisions:
docs/HOSTED-PORTAL-DECISIONS.md; the operator's steps: docs/HOSTED-PORTAL-DEPLOYMENT.md.

What it is not:
  * it holds NO console key, makes NO console call, reads no console, and imports no console code. Datasets arrive as files,
    from the operator's machine or from the collector, a separate process that is the only one that holds a key.
  * with --spool DIR it APPENDS one small line ("this Steam id signed in and has no data") to DIR/requests.jsonl for the collector:
    bounded in size, at most one line per Steam id per SPOOL_INTERVAL, never for a player who has a row (frozen, revoked or
    served) or a tombstone. It never READS the spool, and nothing in a line is ever used as a path (tools/hosted_spool.py).
  * it makes NO outbound request except one: the server-to-server check that Steam itself answers "is_valid:true" for the
    sign-in (class SteamVerifier, the only code that opens a connection; a test replaces it with a stub).
  * it listens on 127.0.0.1 unless the operator adds --allow-network, and it never terminates TLS itself: a public address
    needs the operator's own TLS front and an https --public-url. When that front runs on ANOTHER machine, --host is the one
    address it connects to and --trusted-proxy names the front's own address(es): only a connection from one of those is
    believed about the client's address (--forwarded-header). Without --trusted-proxy only this computer is believed.

What it does (threat model sections 5 to 12):
  * Steam OpenID sign-in, verified server-side: a one-time `state` bound to the browser by a cookie (made by the server's key and the time, so
    nothing is stored when a sign-in starts; Pilot.new_state), the exact return address, the exact Steam claimed id, the signed fields, a
    fresh unseen nonce, and Steam's own positive answer.
  * a session is opaque, random, kept on the server, rotated at login, idle and absolute expiry; the datasets a request may
    read are a function of the session alone. The page asks for d1.json, d2.json, ... : a position in the session's own list,
    never a player, an id or a dataset file name (no path, query or header ever carries one).
  * the state-changing actions (sign out, sign out everywhere, unlink and delete) are POST only with a per-session token, an
    exact Origin and a same-origin fetch check.
  * the link table (Steam id -> dataset file tokens) is a file the operator makes (tools/make_links.py) or maintains by
    hand. A dataset claimed by two Steam ids, or a row marked "disputed", is frozen for every claimant (shown nothing, and
    nobody may unlink it). Several datasets for ONE Steam id are normal, not a freeze.
  * a player can sign out, sign out everywhere, and unlink and delete their data: EVERY dataset of that player is removed,
    every token is recorded as revoked (so a later push of the same file is not served), a tombstone of the player (a salted
    hash of the Steam id) is recorded too (so the same person is not served under a NEW token either), every row of the player is
    removed from the link table (the table is rewritten whole or not at all), and every session ends. The order is fixed: the state
    file first (the marker refuses the player whatever happens next), then the link table, then the files. A step that fails after
    the first leaves the player refused, logs one fixed line, and is finished by the sweep (maintain: at most hourly after a failure) or by `--purge-deleted-rows` (docs/HOSTED-PORTAL-DEPLOYMENT.md, section 3a).
  * the state file {"revoked": [...], "pepper": "<64 hex>", "tombstones": ["<sha256 hex>", ...]} is read strictly: any other
    shape serves nobody. A link row that cannot be understood freezes its dataset (and its Steam id) instead of vanishing.
  * a connection lives at most REQUEST_DEADLINE seconds (HEADER_DEADLINE of them for the request line and headers), at most MAX_CONNECTIONS
    are served at once and one client has at most MAX_PER_CLIENT in flight (and one signed-in player at most MAX_PER_PLAYER, not counting the static files, which have their own limits: MAX_PER_PLAYER_STATIC of them at once per player) once its headers are read. A 405, 421 or refused-path answer to a signed-in player takes no place of the player's (it is immediate and charged to the limiter first); a timer sweeps revoked
    files every SWEEP_INTERVAL seconds and flags (never deletes) token files that no link row names.
  * the logging rule: a log line holds an event name, a status, a random request id, an opaque per-session player reference, a
    coarse error class and a duration. Never a path, a query, an address, an id, a name, a position or a dataset.
  * strict headers on every answer, no CORS, no caching (but the six look-and-theme files under /assets/, which are `private, max-age=3600` with an ETag, issue 329), a rate limit by a rotating keyed hash of the client address.
  * the vendored page's files (tools/hosted_static.py, from portal/vendor/MANIFEST.json) are served only while the switch file says "on": exactly
    the manifest's addresses, to a signed-in player only, `private` with an ETag (a picture named by its own hash may be cached for a year),
    in static buckets of their own, never charging the data route's. The shell page (/new/), its Notices page (/new/notices) its five scripts and its style sheet (/shell/<name>) are in the same
    table, pinned by portal/shell/MANIFEST.json, and behind the same switch. The classic pages are also kept at /classic/ (the same pages and data
    routes as /portal/). Threat model section 11a.
  * the classic page's own files (index.html, css/, js/, img/: the files STATIC names) are served from a table of their own, built from the folder
    on first use and kept in memory (CLASSIC_FILES): `private, no-cache` with a strong ETag (the file's SHA-256) and a 304 on a repeat, to a
    signed-in player only, in the same `static` buckets as the new page's files (never the data route's `read` and `all`), and not behind the switch.
    The server itself does not compress; the front is expected to (docs/HOSTED-PORTAL-DEPLOYMENT.md). The data routes stay `no-store`.
"""
import argparse, calendar, collections, errno, hashlib, hmac, html, http.client, http.server, ipaddress, json, os, re, secrets
import signal, socket, ssl, stat, sys, tempfile, threading, time
from urllib.parse import parse_qsl, urlencode, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import appearance, build_hosted, hosted_spool, hosted_static  # noqa: E402  (build_hosted only for forbidden_keys: the same check a dataset passed when it was cut)

PORTAL_DIR = os.path.join(os.path.dirname(HERE), "portal")
STEAM_HOST = "steamcommunity.com"
STEAM_ENDPOINT = "https://%s/openid/login" % STEAM_HOST
OPENID_NS = "http://specs.openid.net/auth/2.0"
IDENTIFIER_SELECT = OPENID_NS + "/identifier_select"
# Steam names the account by this address. Both schemes are accepted (Steam has used both); the sign-in is checked by Steam
# itself either way, and the number must be exactly 17 digits of the Steam id shape and nothing else.
CLAIMED = re.compile(r"https?://steamcommunity\.com/openid/id/(7656119[0-9]{10})")
STEAM_ID = re.compile(r"7656119[0-9]{10}")
NONCE = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z[!-~]{0,100}")
REQUIRED_SIGNED = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce"}
TOKEN_FILE = build_hosted.TOKEN_FILE
STATE = re.compile(r"[0-9a-f]{64}")  # a sign-in state: 8 hex digits of issue time, 24 random, 32 of keyed MAC (Pilot.new_state); nothing is stored for it
STATE_LABEL, STATE_LABEL_SESSION = b"state|", b"state-s|"  # what the state's MAC covers besides the state: the second for a state made for a request with a session
HEX64 = re.compile(r"[0-9a-f]{64}")  # the pepper and every tombstone
SESSION = re.compile(r"[A-Za-z0-9_-]{43}")
STATIC = re.compile(r"/portal/(index\.html|css/[a-z]+\.css|js/[a-z]+\.js|img/[a-z]+/[a-z0-9]+\.png)")  # img: the pictures under portal/img, by exact name
# The files a signed-out visitor may read: the look of the sign-in pages and the theme, each matched in full with no part of the request in
# the file name (the name picks a fixed file from this table). Nothing else of the portal is readable without a session.
ASSET_FILES = {"imperium.css": ("hosted", "imperium.css"), "tokens.css": ("css", "tokens.css"), "themes.css": ("css", "themes.css"),
               "themetable.js": ("js", "themetable.js"), "theme.js": ("js", "theme.js"), "landing.js": ("hosted", "landing.js")}
ASSET = re.compile(r"/assets/(" + "|".join(re.escape(n) for n in ASSET_FILES) + ")")
SITE = "https://mentat-link.darkdante.org"  # the site this one belongs to (home, privacy and terms pages)
DATA = re.compile(r"/portal/data/(?:(profile)|d([1-9][0-9]?))\.json")  # d1 ... d99: a position in the session's own list
# The Appearance tab (tools/appearance.py): its answer and its approved pictures, by position in the session's own list, like a dataset. The picture
# is named by its number in the player's own capture manifest, never by a file name.
APPEARANCE = re.compile(r"/portal/data/d([1-9][0-9]?)/appearance(?:\.json|/i([1-9][0-9]?)\.webp)")
OMIT = b'credentials: "omit"'
# The portal page was written for one person on their own computer. Served here it must say Imperium and must not tell a visitor
# to run a local script or open the invented sample (the sample files are not served). Each line is replaced exactly once or the
# page is not served at all: a changed page is never guessed at.
BRAND = ((b"<title>Player Portal</title>", b"<title>Imperium</title>"),
         (b"Smuggler's Ledger<small>Player Portal</small>", b"Imperium<small>Your Dune: Awakening data</small>"),
         (b"Private, on this computer only", b"Private: only you can see this"),
         (b'<h1 class="heading">Player Portal</h1>', b'<h1 class="heading">Imperium</h1>'),
         (b"This page shows a copy of your own data, made by the Smuggler's Ledger tools.", b"This page shows a copy of your own data, prepared by the operator."),
         (b'<p class="dim">To look at invented data first, open <a href="./#sample">the sample</a>.</p>', b""),
         (b'aria-label="Player Portal sections"', b'aria-label="Imperium sections"'),
         # a way back to the signed-in home, where Sign out is (a POST with a token, so it stays there)
         (b'<span class="pill ro cut">Read-only view</span>', b'<a class="btn cut quiet" href="/">Imperium home</a><span class="pill ro cut">Read-only view</span>'))
LOCAL_STEP = re.compile(rb"<li>Run <code>python tools/[a-z_]+\.py</code>[^<]*</li>")  # the one line that tells a visitor to run a local script
# The same page also tells a person to run a local script in two messages of js/main.js (a character that could not be read, and none of them) and the empty page's
# list of two steps says "Reload this page." after the line above. Hosted, every one of them is the operator's to fix (issue 335). Each text is replaced exactly once or
# the page is not served at all, like the lines above.
RUN_LOCAL = b"Run python tools/fetch" + b"_servers.py again."  # the script name is split here only because a test keeps this file free of the local fetch tool's name
MAIN_JS_LINES = ((b'(${loaded.failed.join(", ")}). ' + RUN_LOCAL + b"`", b'(${loaded.failed.join(", ")}). Ask the operator.`'),
                 (b"none of it could be read. " + RUN_LOCAL + b"\"", b"none of it could be read. Ask the operator.\""))
LOCAL_STEP_TEXT = b"<li>Your data may not be ready yet, so reload this page in a few minutes.</li>"  # replaces LOCAL_STEP: the first of the empty page's two sentences
LOCAL_STEP_LAST = (b"<li>Reload this page.</li>", b"<li>If nothing shows, ask the operator.</li>")  # and the second
KINDS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json", ".png": "image/png"}

ASSET_MEMO = {}  # path of a look-and-theme file -> ((modified time, size), body, ETag): a file is read and hashed again only when its time or size changes
ASSET_CACHE = "private, max-age=3600"  # the six look-and-theme files under /assets/ (issue 329): an hour in the browser, then a revalidation (ETag); never public

NONCE_WINDOW = 600           # seconds a sign-in assertion stays fresh; seen nonces are kept twice as long
STATE_LIFETIME = 600         # seconds from starting a sign-in to finishing it
IDLE_EXPIRY = 12 * 3600
ABSOLUTE_EXPIRY = 7 * 24 * 3600
MAX_LINKS_FILE = 16 << 20    # the most the portal reads or rewrites as a link table
MAX_BODY = 2048
BODY_WAIT = 3.0              # seconds a request with a session may take to send its (at most MAX_BODY) bytes after its headers
MAX_QUERY = 4096
MAX_DATASET = 8 << 20
CACHE_ENTRIES = 256           # parsed datasets kept in memory: at most this many ...
CACHE_BYTES = 64 << 20        # ... and at most this many bytes in all (the least recently used go first)
MAX_SPENT_STATES = 5000      # sign-in states remembered as used, for the length of STATE_LIFETIME (the oldest go first when the table is full)
MAX_SESSIONS = 5000
MAX_PLAYER_DATASETS = 20     # datasets of one Steam id; a table that names more is cut here (and flagged)
MAX_PLAYER_SESSIONS = 5      # one Steam account's sessions; the oldest of its own is dropped for a new one
REFRESH_ASK_INTERVAL = 5 * 60  # seconds before the same linked player may ask for fresh data again (the collector keeps its own, equal, minimum)
SPOOL_INTERVAL = 30 * 60     # seconds before the same Steam id may ask the collector again
SYNC_OLD_ENOUGH = 5 * 60     # a snapshot younger than this is not rebuilt when the page opens (the collector's own minimum): nothing is "updating"
SYNC_WINDOW = 15 * 60        # seconds after an ask that the page says "updating" (the collector drops an ask older than this), then "delayed"
SYNC_KEEP = 60 * 60          # seconds after an ask that the page keeps saying "delayed" while the snapshot has not changed, then "current" again
PENDING_WINDOW = 60 * 60     # seconds the page says "being prepared" after a request, then the plain "nothing yet" again
SPOOL_WINDOW = 10 * 60       # the window and the number of requests ALL players together may add to the spool in it
SPOOL_WINDOW_MAX = 60
REFRESH_WINDOW_MAX = 30      # of those, at most this many may be refresh asks of players who already have data: first-time players always fit
MAX_REQUESTED = 5000         # players remembered as having asked (memory only)
STATE_MODE = 0o640           # the state file: the owner writes it, the group may read it (the collector reads it, to honour tombstones)
KEY_FILE, SESSIONS_FILE = "hosted-key", "hosted-sessions.json"  # beside the state file; only with --keep-sessions; owner alone (0600)
SESSIONS_SAVE_EVERY = 60     # seconds: the least a touched session's "last seen" time is saved late (sign-in and sign-out save at once)
MAX_NONCES = 5000
MAX_CONNECTIONS = 256        # connections served at the same time; the next one is closed at once (docs/HOSTED-PORTAL-THREAT-MODEL.md 11a)
STATIC_MAX_ACTIVE = 192      # of those, at most this many may be sending a static file at one moment: the rest are kept for the data and the pages
TLS_HANDSHAKE_TIMEOUT = 5    # seconds a client gets to finish the TLS handshake (only when --tls-cert is used)
REQUEST_DEADLINE = 30        # seconds from accept (from the end of the TLS handshake, when there is one) to the end of the answer: a client that drips bytes is cut off, not waited for
HEADER_DEADLINE = 10         # of those, seconds a client gets to finish the request line and headers: no address is known before that, so a slow start must not hold a place for the whole 30
MAX_PER_CLIENT = 96          # connections one client (the limiter's key: an address, so possibly several players behind it) may have in flight once its headers are read; a page boot is at most 38 requests (portal/tests/fixtures/shell-budgets.json), so two players sharing an address can both boot at once
MAX_PER_PLAYER_STATIC = 64   # static files one signed-in player may be sending at one moment, from any number of addresses (apart from MAX_PER_PLAYER, which does not count them): one account cannot take the STATIC_MAX_ACTIVE places that every player shares
MAX_PER_PLAYER = 48          # connections one signed-in player may have in flight, from any number of addresses (the static files of the pages are not counted: they have their own limits); room for a second tab's data and page requests
ROWS_RETRY_EVERY = 3600      # seconds between the portal's own tries to remove the link rows of a player who deleted their data
SWEEP_INTERVAL = 60          # seconds between the background sweeps (revoked files, files no link row names)
NEW_ENTRY = "/new/"          # the new page's one entry address: the only address that explains itself to a visitor with no session or while the switch is off
SWITCH_FILE = "hosted-new-portal"  # beside the state file: the word "on" turns the vendored page's files on; anything else, or no file, is off
# name -> (burst, refill per second), counted per rotating keyed hash of the client address; the shared buckets count everyone together.
# "static" (the vendored page's files) is counted per client and for everyone together, in buckets of its own: a static request charges
# neither "read" nor "all", so a page's files cannot use up what the data route needs (sized for a boot of about 50 files and a long scroll
# of pictures, tests/test_hosted_static.py)
# The session is looked up BEFORE anything is charged, and it decides what a request draws on (docs/HOSTED-PORTAL-THREAT-MODEL.md section 11):
#   a request with a valid session is charged its client's own bucket, then its player's ("player", "player_static": one account is one share
#   however many addresses it uses), then "all" (or "static_all" for the page's files) when the player has data here; a session of a player
#   with none (anyone with a Steam account has a session) is charged a small bucket of its player ("player_none") and then "none_all", so it
#   draws on nothing that visitors or players with data need;
#   a request without a session is charged one small bucket of its client ("anon") and then "anon_all";
#   "login_all" is the shared budget of starting a sign-in; "callback_all" is the shared budget of the way back from Steam, and a request draws
#   on it only by using up a state: the one in the browser's cookie, made here, fresh and unused (Pilot.claim_state).
#   "malformed" and "malformed_all" are the buckets of the library's own error answers (a bad request line, a target or header that is too
#   long, a method it does not know: 400, 414, 431, 501), counted by the connecting address because the headers may not be read yet; no
#   other answer draws on them (Handler.send_error, issue 315);
#   A bucket is empty only for the class it serves.
DEFAULT_LIMITS = {"login": (5, 5 / 60), "callback": (10, 10 / 60), "read": (150, 5.0), "post": (10, 10 / 60), "all": (400, 40.0),
                  "static": (400, 40.0), "static_all": (1200, 200.0), "anon": (30, 0.5), "player": (150, 5.0), "player_static": (400, 40.0),
                  "player_none": (120, 2.0), "none_all": (200, 20.0),
                  "anon_all": (400, 40.0), "login_all": (400, 40.0), "callback_all": (100, 10.0),
                  "malformed": (30, 0.5), "malformed_all": (400, 40.0)}
# IPv6 clients. One household holds a whole /64, but one rented host holds a /56 or a /48, which would look like 256 or 65,536 clients. When at least
# NET56_SPREAD different /64 networks of one /56 have been seen in the last NET_WINDOW seconds they are counted as one client (the /56); when at least
# NET48_SPREAD different /64 networks of one /48 have, as one client (the /48). Only networks that sent a request are counted; nothing is kept but
# a keyed hash of the /48 and the 16 bits of the network's number inside it, for NET_WINDOW seconds.
NET_WINDOW = 600
NET56_SPREAD = 8
NET48_SPREAD = 32
NET_FAMILY_MAX = 64          # networks remembered per /48 (more than NET48_SPREAD, so a full list still counts as a spread)
NET_SWEEP_EVERY = 10         # seconds between two cleanings of a full table of prefixes
NET_TRACK_MAX = 4000         # /48 prefixes remembered at one time; past that a new one is counted by its /64 until room is made

# What every answer carries. Pages with a form say form-action 'self'; everything else says 'none'.
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
FORM_POLICY = POLICY.replace("form-action 'none'", "form-action 'self'")
SECURITY_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                    ("Cross-Origin-Resource-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"),
                    ("X-Frame-Options", "DENY"), ("Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()"))


def classic_names(portal_dir):
    """The files of the classic page that may be served: index.html, css/*.css, js/*.js and img/<folder>/*.png under portal_dir, each only when its address
    is exactly one STATIC names. The names come from the folder's own listing, never from a request; a link or anything that is not a plain file is left out."""
    def listing(*parts):
        try:
            return sorted(os.listdir(os.path.join(portal_dir, *parts)))
        except OSError:
            return []
    found = ["index.html"]
    for top in ("css", "js"):
        found.extend(top + "/" + n for n in listing(top))
    for sub in listing("img"):
        found.extend("img/" + sub + "/" + n for n in listing("img", sub))
    return [n for n in found if STATIC.fullmatch("/portal/" + n) and os.path.isfile(os.path.join(portal_dir, *n.split("/")))
            and not os.path.islink(os.path.join(portal_dir, *n.split("/")))]


def build_classic(portal_dir=PORTAL_DIR):
    """The table of the classic page's files: {"/portal/<name>": hosted_static.Entry}. The page was written for one person on their own computer, so three
    things are changed on the way out, exactly (OMIT in js/load.js; the BRAND lines and the local steps in index.html; the two "run a local script" messages of js/main.js), and a file that no longer says
    what is expected is not served at all: this raises ValueError and the caller answers 500 (a changed page is never guessed at). A file bigger than
    MAX_DATASET is refused too. Entries are `private, no-cache` with the SHA-256 of the bytes sent as a strong ETag."""
    table = {}
    for name in classic_names(portal_dir):
        with open(os.path.join(portal_dir, *name.split("/")), "rb") as f:
            body = f.read(MAX_DATASET + 1)
        if len(body) > MAX_DATASET:
            raise ValueError("%s is too big" % name)
        if name == "js/load.js":
            # The page reads its data with credentials omitted, which suits a local server that has no sign-in. Here the session cookie must go with each
            # request to this same origin, so exactly that one word is changed on the way out.
            if OMIT not in body:
                raise ValueError("js/load.js no longer says what the server changes")
            body = body.replace(OMIT, b'credentials: "same-origin"', 1)
        if name == "index.html":
            for old, new in BRAND:
                if body.count(old) != 1:
                    raise ValueError("index.html no longer says what the server changes")
                body = body.replace(old, new, 1)
            body, steps = LOCAL_STEP.subn(LOCAL_STEP_TEXT, body)
            if steps != 1:
                raise ValueError("index.html no longer has the one local step the server replaces")
            if body.count(LOCAL_STEP_LAST[0]) != 1:
                raise ValueError("index.html no longer has the one last step the server replaces")
            body = body.replace(LOCAL_STEP_LAST[0], LOCAL_STEP_LAST[1], 1)
        if name == "js/main.js":
            for old, new in MAIN_JS_LINES:
                if body.count(old) != 1:
                    raise ValueError("js/main.js no longer says what the server changes")
                body = body.replace(old, new, 1)
        ext = os.path.splitext(name)[1]
        table["/portal/" + name] = hosted_static.Entry("/portal/" + name, body, KINDS[ext], "classic", False, hashlib.sha256(body).hexdigest())
    return table


def classic_key(path):
    """The table address of a classic-page request (/portal/... or /classic/..., the same files), or None. The page itself is "/portal/", "/classic/" and "/portal";
    everything else is an exact STATIC address. Nothing of the request is a file name: the key is looked up in the table."""
    if path.startswith("/classic/"):
        path = "/portal" + path[len("/classic"):]
    if path in ("/portal", "/portal/"):
        return "/portal/index.html"
    return path if STATIC.fullmatch(path) else None


def is_local(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_proxies(values):
    """The set of trusted proxy addresses from --trusted-proxy values, or raise ValueError. Single addresses only: no network
    range, no wildcard, no name. An IPv4-mapped IPv6 form is the same address as its IPv4 form."""
    out = set()
    for value in values or ():
        try:
            address = ipaddress.ip_address(str(value).strip())
        except ValueError:
            raise ValueError("--trusted-proxy must be one IP address (not a name, a range or a wildcard)")
        if address.is_unspecified or address.is_multicast:
            raise ValueError("--trusted-proxy must be the address the proxy connects from, not a wildcard or a multicast address")
        out.add(getattr(address, "ipv4_mapped", None) or address)
    return frozenset(out)


def _take_folders_group(fd, folder):
    """Give the open file the group of its folder when the two differ and the process may (issue 319). A folder without the group bit
    (setgid) hands a new file the writer's own primary group, so a file meant for the folder's group to read (the state file, which the
    collector reads) would stay unreadable for it after a rewrite. Only the group changes, never a mode; where the system or the
    process does not allow it, nothing changes and nothing is raised."""
    try:
        folder_gid = os.stat(folder).st_gid
        if os.fstat(fd).st_gid != folder_gid:
            os.fchown(fd, -1, folder_gid)
    except (AttributeError, OSError):  # no fchown on this platform, or the process is not in that group
        pass


def atomic_write(path, data, mode=None, check=None):
    """Write the whole file or none of it, and make it durable: the temporary file is flushed to disk before the rename, and the
    folder after it (best effort: some platforms cannot open a folder, and then only the first part is done). mode, when given,
    is the file's permission bits (the collector makes files the portal's user may read); the default is the owner alone. check, when given, is
    called after the temporary file is complete and just before the rename: if it raises, nothing replaces the old file."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            if mode is not None and mode & 0o070:
                _take_folders_group(f.fileno(), folder)  # before the mode: a group-readable file must be in the group that is meant to read it
            if mode is not None and hasattr(os, "fchmod"):
                os.fchmod(f.fileno(), mode)  # only now: a temporary file left by a killed process is never group-readable
        if check is not None:
            check()
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dfd)
    except OSError:
        pass
    finally:
        os.close(dfd)


STALE_TMP = 3600  # seconds a temporary file may be old before it counts as left over by a write that was killed (a live write takes milliseconds)
FUTURE_TMP = 86400  # seconds a temporary file may be dated ahead of now before it counts as left over: a clock stepped back by hours must not make a write that is under way look stale


def sweep_leftovers(*folders, now=None):
    """Remove the temporary files (`.tmp-*`, the name atomic_write gives its file) that a killed write left in `folders`, and return how many went
    (issue 333). Such a file holds a whole dataset, link table or state file, so one left behind could outlive a player's deletion. Only a name
    that starts with `.tmp-`, that is not a folder and that is older than STALE_TMP is removed, so a write that is under way (a few milliseconds
    old) and every other file are never touched; a link or a pipe with such a name is removed as a name (the target is not followed). A time more than
    FUTURE_TMP (a day) in the future counts as old too: whoever can set it cannot keep a file by it, and a clock that was stepped back by hours cannot
    make a live write look left over. A folder or a file that cannot be read or removed is skipped, never fatal."""
    now = time.time() if now is None else now
    gone = 0
    for folder in folders:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if not name.startswith(".tmp-"):
                continue
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
                if not stat.S_ISDIR(info.st_mode) and (now - info.st_mtime > STALE_TMP or info.st_mtime - now > FUTURE_TMP):
                    os.remove(path)
                    gone += 1
            except OSError:
                pass
    return gone


def session_hash(sid):
    """What the server keeps of a session id: its SHA-256. The cookie holds the id; memory and the sessions file hold only this."""
    return hashlib.sha256(sid.encode("ascii")).hexdigest()


def read_key(path):
    """The server's stable key from its file (64 hex digits, owner-only), made first if the file does not exist. Raises
    ValueError or OSError when the file is there but is not what it should be: the caller then keeps no sessions across restarts."""
    folder = os.path.dirname(os.path.abspath(path))
    if os.name == "posix" and os.stat(folder).st_mode & 0o022:
        raise ValueError("state folder can be written by others")  # whoever can write it could swap the key and forge sessions
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0))
        with os.fdopen(fd, encoding="ascii") as f:
            if os.name == "posix" and (os.fstat(f.fileno()).st_uid != os.geteuid() or os.fstat(f.fileno()).st_mode & 0o077):
                raise ValueError("key file is not owner-only")
            text = f.read(200).strip()
    except FileNotFoundError:
        text = secrets.token_hex(32)
        atomic_write(path, text.encode("ascii"), 0o600)
        return bytes.fromhex(text)
    if not HEX64.fullmatch(text):
        raise ValueError("key shape")
    return bytes.fromhex(text)


def tombstone(pepper, steam_id):
    """What the state file records for a player who deleted their data: a salted hash, never the Steam id itself. The operator's
    tools compute the same value to refuse that Steam id under any new dataset name."""
    return hashlib.sha256((pepper + ":" + steam_id).encode()).hexdigest()


NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)  # 0 where the platform has none (Windows): open_plain then compares the name with what it opened
STATE_READ_LIMIT = 16 << 20  # the most the portal (and the tools that read the state file as it does) read of the state file


class NotPlain(OSError, ValueError):
    """A file in a shared folder that is not a plain file of a sane size (a link, a pipe, a folder, a file with a second name, one past its limit,
    or a name that changed while it was opened). An OSError for the callers that guard a read, a ValueError for the callers that guard a parse."""


def open_plain(path, limit, nofollow=None, follow=False):
    """(the bytes, the open file's stat) of the plain file at `path`, or raise OSError (FileNotFoundError when it is not there; NotPlain when it is
    there and is not what it should be). The way every read in a folder that another service user can write is done (issue 234), the pattern of
    the spool reader: the file is opened ONCE, without following a link (O_NOFOLLOW) and without blocking on a pipe (O_NONBLOCK), and the open
    descriptor itself is then checked (fstat: a regular file with one name, of at most `limit` bytes) and read, at most `limit` bytes. Nothing is
    checked by name and opened by name afterwards, so whoever can write the folder cannot swap a link or a pipe in between, and a pipe or a
    huge file cannot stall the reader or fill its memory. Where the platform has no O_NOFOLLOW, the name is looked at first (a link is refused)
    and must be the very file that was opened (same inode and device, where the platform gives them). A file with more than one name (a hard
    link) is refused: the files the two services write have exactly one. `nofollow` is for a test that pretends the platform has none.
    `follow` is for the one read that must work for an erasure to work (the Steam id of a player who deletes their data, from the link table): it
    follows a link and accepts a second name, but still never blocks on a pipe and still checks the open file and the limit."""
    nofollow = 0 if follow else (NOFOLLOW if nofollow is None else nofollow)
    flags = os.O_RDONLY | nofollow | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)
    named = None if nofollow or follow else os.lstat(path)
    if named is not None and not stat.S_ISREG(named.st_mode):
        raise NotPlain("not a plain file of a sane size")
    try:
        fd = os.open(path, flags)
    except OSError as e:
        if e.errno == errno.ELOOP:  # a link met by O_NOFOLLOW
            raise NotPlain("not a plain file of a sane size")
        raise
    try:  # every check is made on the descriptor BEFORE it is handed to a file object (os.open of a folder succeeds on Linux, and fdopen then raises: the descriptor must not leak)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit or (info.st_nlink != 1 and not follow):
            raise NotPlain("not a plain file of a sane size")
        if named is not None and named.st_ino and info.st_ino and (named.st_ino, named.st_dev) != (info.st_ino, info.st_dev):
            raise NotPlain("the name changed while it was opened")
        f = os.fdopen(fd, "rb")  # from here the file object owns the descriptor
    except BaseException:
        os.close(fd)
        raise
    with f:
        data = f.read(limit + 1)  # one byte more than allowed: a file that grew after the fstat is refused, not cut
    if len(data) > limit:
        raise NotPlain("not a plain file of a sane size")
    return data, info


def read_plain(path, limit, nofollow=None, follow=False):
    """The bytes of the plain file at `path` (see open_plain)."""
    return open_plain(path, limit, nofollow, follow)[0]


class LinksChanged(OSError):
    """The link table was replaced or written by someone else while it was being rewritten."""


REWRITE_TRIES = 4    # how often a rewrite starts over when the link table changed under it (the collector writes the same file)


def _read_links_file(path):
    """(the parsed table, its stat) read through one descriptor, refusing a link, a folder, a pipe and a file past MAX_LINKS_FILE. Never follows a symbolic link."""
    data, st = open_plain(path, MAX_LINKS_FILE)  # a symbolic link is refused: the rename would replace the link, not the file it points at (NotPlain is a ValueError too)
    return json.loads(data.decode("utf-8-sig")), st


def _same_file(a, b):
    return (a.st_ino, a.st_dev, a.st_size, a.st_mtime_ns) == (b.st_ino, b.st_dev, b.st_size, b.st_mtime_ns)


def rewrite_links(path, choose, dry_run=False):
    """Rewrite the link table without some rows and return (how many went, how many were held back). choose(rows) is given the table's list of rows and
    returns (the set of positions to drop, the number it held back). The whole table or none of it: the new file is written and flushed beside the old one
    and renamed over it (atomic_write), and nothing is written when nothing is dropped (or when dry_run: the count only). The file keeps its permission
    bits and every key other than "links"; it is written out again in one standard layout (indent of one space), so a hand-made layout (spacing, line
    breaks) is reformatted, though every value and every key order is kept. A table that is not exactly an object with a "links" list is never rewritten (ValueError):
    it may hold the operator's own rows. A symbolic link, a missing, unreadable or too big file raises as well; the caller decides what that means.
    The collector writes this file too (read, change, rename, with no lock the two share): the table's identity and size and time are looked at again
    just before the rename and the work starts over (REWRITE_TRIES times) if they moved. What is left is the instant between that look and the rename:
    a row the collector writes in it is lost. For a tombstoned player that is harmless (the marker still refuses them). For anyone else it is NOT put
    back: the collector treats a vanished row as unsupported and forgets that dataset until it restarts, so that player sees nothing until their next
    sign-in request is collected, and the old dataset file stays as a flagged orphan. The acceptance rests on that: the window is a few microseconds
    and the cost is one player's page, not data. It is accepted (docs/HOSTED-PORTAL-DEPLOYMENT.md, section 3a)."""
    for _ in range(REWRITE_TRIES):
        value, st = _read_links_file(path)
        rows = value.get("links") if isinstance(value, dict) else None
        if not isinstance(rows, list):
            raise ValueError("the link table has no links list")
        drop, held = choose(rows)
        if not drop or dry_run:
            return (len(drop) if dry_run else 0), held
        kept = [row for i, row in enumerate(rows) if i not in drop]

        def still_the_same():
            if not _same_file(os.lstat(path), st):
                raise LinksChanged("the link table changed while it was being rewritten")
        try:
            atomic_write(path, json.dumps(dict(value, links=kept), indent=1).encode("utf-8"), stat.S_IMODE(st.st_mode), check=still_the_same)
        except LinksChanged:
            continue
        return len(drop), held
    raise LinksChanged("the link table kept changing")


def steam_id_rows(steam_id):
    """choose() for rewrite_links: every row of one Steam id."""
    def choose(rows):
        return {i for i, row in enumerate(rows) if isinstance(row, dict) and row.get("steam_id") == steam_id}, 0
    return choose


def deleted_player_rows(pepper, tombstones):
    """choose() for rewrite_links: every row whose Steam id has a tombstone, except a row whose dataset another Steam id (or a row that cannot be read) also
    names: that is a frozen claim, the operator's to settle by hand, and it is counted as held back, not removed."""
    def choose(rows):
        owners = {}
        for row in rows:
            token = row.get("dataset") if isinstance(row, dict) else None
            if isinstance(token, str):
                owners.setdefault(token, []).append(row.get("steam_id"))
        drop, held = set(), 0
        for i, row in enumerate(rows):
            sid = row.get("steam_id") if isinstance(row, dict) else None
            if not (isinstance(sid, str) and STEAM_ID.fullmatch(sid) and tombstone(pepper, sid) in tombstones):
                continue
            token = row.get("dataset")  # a number, a list or an object here names no dataset (and a list cannot be looked up): nothing is shared
            if isinstance(token, str) and any(other != sid for other in owners.get(token, ())):
                held += 1
            else:
                drop.add(i)
        return drop, held
    return choose


def purge_deleted_rows(links_path, state_path, dry_run=False):
    """The operator's tool: remove from the link table every row of a Steam id that has a tombstone in the state file (what unlink does for one player), and
    return (how many rows went, how many were held back because another Steam id also names the dataset). With dry_run nothing is written and the first number
    is what would go. Needs a state file the server itself would read (read_state), so a damaged one removes nothing. Safe to run again. It runs as the user
    who runs it, so it needs the same write access to the link table's folder as the portal; run it with the server stopped, or accept the window described
    in rewrite_links. Raises ValueError or OSError with nothing changed."""
    _, pepper, tombstones = Pilot.read_state(state_path)
    if not pepper or not tombstones:
        return 0, 0
    return rewrite_links(links_path, deleted_player_rows(pepper, tombstones), dry_run)


# ---------------------------------------------------------------------------------------------- the link table

class Links:
    """Who may read which datasets, from the link table (made by tools/make_links.py or by hand).

    The table is {"links": [{"steam_id": "<17 digits>", "dataset": "<32 hex>.json", "status": "active" | "disputed",
    "note": "<free text for the operator, never read here>"}]}. A Steam id is held only as a keyed hash of this process.
    A Steam id may have SEVERAL rows (several characters or servers of one person); they are served in the table's order.
    Frozen (shown to nobody, unlink refused): a dataset claimed by two Steam ids (both claimants), any row marked "disputed",
    and any row that is malformed but still names a usable dataset file (an unknown status, a bad Steam id): a row that cannot
    be read must never leave a remaining claimant as the only one. A frozen dataset freezes its claimants entirely, not just that
    one dataset: a second claim is a reason to doubt the whole link, and a claimant must not be able to delete what the other
    one owns. Also frozen: every row of a Steam id that has a tombstone (it asked to be deleted: see Pilot.unlink), however
    many new dataset names the operator's tools have built for it since. Only a row whose dataset name is itself unusable is
    dropped (and flagged)."""

    def __init__(self, rows, key, revoked=(), tombstones=(), pepper=None):
        self.flags, self.active, self.owned, self.named = [], {}, {}, set()
        self.deleted_rows = 0  # rows of a Steam id that has a tombstone: refused, and noted at start (never a flag: it is not a fault of the table)
        by_token, by_player, disputed = {}, {}, set()
        bad, bad_tokens, bad_players, dead_players, dead_rows = 0, set(), set(), set(), 0
        tombstones = frozenset(tombstones)
        for row in rows if isinstance(rows, list) else []:
            sid = row.get("steam_id") if isinstance(row, dict) else None
            token = row.get("dataset") if isinstance(row, dict) else None
            status = row.get("status", "active") if isinstance(row, dict) else None
            sid_ok = isinstance(sid, str) and STEAM_ID.fullmatch(sid) is not None
            token_ok = isinstance(token, str) and TOKEN_FILE.fullmatch(token) is not None
            player = hashlib.sha256(key + b"|player|" + sid.encode("ascii")).hexdigest() if sid_ok else None
            if token_ok:
                self.named.add(token)
            if not (sid_ok and token_ok and status in ("active", "disputed")):
                bad += 1
                if token_ok:  # the dataset is known, the row is not understood: nobody is served it, and its claimant is on hold
                    bad_tokens.add(token)
                    if sid_ok:
                        bad_players.add(player)
                continue
            by_token.setdefault(token, set()).add(player)
            tokens = by_player.setdefault(player, [])
            if token not in tokens:  # the same row twice is one dataset
                tokens.append(token)
            if status == "disputed":
                disputed.add((player, token))
            if tombstones and pepper and tombstone(pepper, sid) in tombstones:
                dead_players.add(player)
                dead_rows += 1
        self.frozen_datasets = {t for t, ps in by_token.items() if len(ps) > 1} | {t for _, t in disputed} | bad_tokens
        self.frozen_players = {p for p, _ in disputed} | {p for t in self.frozen_datasets for p in by_token.get(t, ())}             | bad_players | dead_players
        cut = 0
        revoked = set(revoked)
        for player, tokens in by_player.items():
            if player in self.frozen_players:
                continue
            self.owned[player] = list(tokens)  # EVERY token this player owns (never cut), for unlink: even a revoked one, even past the limit
            if len(tokens) > MAX_PLAYER_DATASETS:
                cut += 1
                tokens = tokens[:MAX_PLAYER_DATASETS]  # only what is SERVED is cut
            live = [t for t in tokens if t not in revoked]
            if live:
                self.active[player] = live
        if bad:
            frozen = " (%d of them name a usable dataset file: frozen)" % len(bad_tokens) if bad_tokens else ""
            self.flags.append("%d link row%s ignored: not a Steam id, a dataset file token and a status%s"
                              % (bad, "" if bad == 1 else "s", frozen))
        n = sum(len(ps) > 1 for ps in by_token.values())
        if n:
            self.flags.append("%d dataset%s claimed by more than one Steam id: frozen for every claimant" % (n, "" if n == 1 else "s"))
        if disputed:
            self.flags.append("%d link%s marked disputed: frozen" % (len(disputed), "" if len(disputed) == 1 else "s"))
        self.deleted_rows = dead_rows
        if cut:
            self.flags.append("%d Steam id%s linked to more than %d datasets: the rest are ignored" % (cut, "" if cut == 1 else "s", MAX_PLAYER_DATASETS))

    def datasets_for(self, player):
        """The player's dataset tokens in table order (a new list), or [] when not linked, frozen, or all revoked."""
        return list(self.active.get(player, ()))

    def owned_by(self, player):
        """Every token of an unfrozen player's rows, including any past the serving limit (what unlink must revoke and delete), or []."""
        return list(self.owned.get(player, ()))

    def is_frozen(self, player):
        return player in self.frozen_players


# ---------------------------------------------------------------------------------------------- limits and logging

def client_address(address):
    """What one client is counted as: an IPv4-mapped IPv6 address is its IPv4 address, any other IPv6 address is its /64 (one
    household or one rented host holds a whole /64, so counting single addresses would give an attacker billions of buckets),
    an IPv4 address is itself. Anything that is not an address (a forwarded value that is not one) is counted as given."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        return str(mapped)
    if ip.version == 6:
        return "%s/64" % ipaddress.IPv6Address(int(ip) >> 64 << 64)
    return str(ip)


def ipv6_number(address):
    """The address as a number when it is a real IPv6 address (not an IPv4-mapped one), else None."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return None
    if ip.version != 6 or getattr(ip, "ipv4_mapped", None) is not None:
        return None
    return int(ip)


class Limiter:
    """A token bucket per (name, client). The client is a keyed hash of the address (see client_address and Limiter.width) that changes every
    day; nothing is stored durably and nothing is logged."""

    def __init__(self, limits, key, clock):
        self.limits, self.key, self.clock = dict(DEFAULT_LIMITS, **limits), key, clock  # a name the caller leaves out has its default
        self.buckets, self.lock = {}, threading.Lock()
        self.nets_swept = 0.0
        self.nets, self.nets_lock = {}, threading.Lock()  # keyed hash of a /48 -> {the network's number inside the /48 (16 bits): when it last sent a request}

    def width(self, number):  # (records that this /64 network sent a request, and says how wide its key is)
        """The prefix length (64, 56 or 48) an IPv6 address is counted at, and it remembers that this /64 network sent a request now. A /64 is
        one client until NET56_SPREAD different /64 networks of its /56 (or NET48_SPREAD of its /48) have sent a request within NET_WINDOW seconds:
        then the whole /56 (or /48) is one client, for everyone in it, until they go quiet. The 48 test comes first."""
        network = number >> 64
        inside = network & 0xFFFF
        label = hmac.new(self.key, b"net|" + (network >> 16).to_bytes(6, "big"), hashlib.sha256).digest()[:12]
        now = self.clock()
        with self.nets_lock:
            seen = self.nets.get(label)
            if seen is None:
                if len(self.nets) >= NET_TRACK_MAX:
                    if now - self.nets_swept >= NET_SWEEP_EVERY:  # a full table is cleaned at most this often, so a stream of new prefixes cannot make each request pay for a scan
                        self.nets_swept = now
                        for k in [k for k, v in self.nets.items() if all(now - t > NET_WINDOW for t in v.values())]:
                            del self.nets[k]
                    if len(self.nets) >= NET_TRACK_MAX:
                        return 64  # no room to count this /48: it keeps the /64 key it always had
                seen = self.nets[label] = {}
            for n in [n for n, t in seen.items() if now - t > NET_WINDOW]:
                del seen[n]
            if inside in seen or len(seen) < NET_FAMILY_MAX:
                seen[inside] = now
            in48 = len(seen)  # at most NET_FAMILY_MAX: a full list is still more than NET48_SPREAD
            in56 = sum(1 for n in seen if n >> 8 == inside >> 8)
        if in48 >= NET48_SPREAD:
            return 48
        return 56 if in56 >= NET56_SPREAD else 64

    def name(self, address, collapse=True):
        """What the client is called before it is hashed: see client_address; an IPv6 address may be its /56 or /48 instead (width), unless
        collapse is False: a request with a valid session is always counted by its /64 (and by its player), so that another network's
        crowd cannot use up a signed-in player's own limit. The network is recorded either way."""
        number = ipv6_number(address)
        if number is None:
            return client_address(address)
        width = self.width(number)
        if not collapse:
            width = 64
        return "%s/%d" % (ipaddress.IPv6Address(number >> (128 - width) << (128 - width)), width)

    def who(self, address, collapse=True):
        day = str(int(self.clock() // 86400)).encode()
        return hmac.new(self.key + day, self.name(address, collapse).encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:20]

    def allow(self, name, who):
        """None when allowed, else the whole seconds to wait."""
        burst, rate = self.limits[name]
        now = self.clock()
        with self.lock:
            if len(self.buckets) > 20000:
                for k in sorted(self.buckets, key=lambda k: self.buckets[k][1])[:10000]:
                    del self.buckets[k]
            level, then = self.buckets.get((name, who), (float(burst), now))
            level = min(float(burst), level + max(0.0, now - then) * rate)
            if level < 1.0:
                self.buckets[(name, who)] = (level, now)
                return max(1, int((1.0 - level) / rate) + 1)
            self.buckets[(name, who)] = (level - 1.0, now)
            return None


class Log:
    """One fixed-shape line per request. The only fields: time, event, status, request id, player reference, error class, ms."""
    LINE = re.compile(r"[0-9T:Z-]{20} event=[a-z-]+ status=[0-9]{3} rid=[0-9a-f]{8} ref=([0-9a-f]{8}|-) err=[A-Za-z]{0,40}-? ms=[0-9]+")

    def __init__(self, stream=None, clock=time.time):
        self.stream, self.clock, self.lock = stream if stream is not None else sys.stderr, clock, threading.Lock()

    def emit(self, event, status, rid, ref=None, err=None, ms=0):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))
        line = "%s event=%s status=%d rid=%s ref=%s err=%s ms=%d" % (stamp, event, status, rid, ref or "-", err or "-", ms)
        with self.lock:
            print(line, file=self.stream, flush=True)


# ---------------------------------------------------------------------------------------------- Steam

class SteamVerifier:
    """The one outbound call: send the sign-in back to Steam and accept only its explicit "is_valid:true".

    A fixed host, TLS with the default certificate and host name checks, no redirect followed, a short timeout, a small
    answer. Anything else (an error, a redirect, a long answer, "is_valid:false") is a refusal."""

    def verify(self, params):
        form = {k: v for k, v in params.items() if k.startswith("openid.")}
        form["openid.mode"] = "check_authentication"
        body = urlencode(form).encode("utf-8")
        try:
            context = ssl.create_default_context()
            connection = http.client.HTTPSConnection(STEAM_HOST, 443, timeout=10, context=context)  # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected  (default context: certificate and host name checked)
            try:
                connection.request("POST", "/openid/login", body, {"Content-Type": "application/x-www-form-urlencoded",
                                                                   "Content-Length": str(len(body)), "Accept": "text/plain"})
                response = connection.getresponse()
                if response.status != 200:  # a redirect is not followed and is not an answer
                    return False
                text = response.read(8193)
            finally:
                connection.close()
        except (OSError, http.client.HTTPException, ssl.SSLError, ValueError):
            return False
        if len(text) > 8192:
            return False
        lines = text.decode("utf-8", "replace").replace("\r", "").split("\n")
        return "is_valid:true" in lines and "is_valid:false" not in lines


# ---------------------------------------------------------------------------------------------- the application

class Pilot:
    """All state of the pilot. The handler asks it; it never sees an HTTP detail."""

    def __init__(self, datasets, links, state, public_url, portal_dir=PORTAL_DIR, verifier=None, clock=time.time, log=None,
                 limits=None, forwarded_header=None, trusted_proxies=(), spool=None, keep_sessions=False,
                 vendor_dir=hosted_static.VENDOR_DIR, switch_file=None, shell_dir=hosted_static.SHELL_DIR, captures=None):
        self.datasets = os.path.realpath(datasets)
        if captures is not None and not os.path.isdir(captures):
            raise ValueError("--captures must be an existing folder (the operator's appearance captures; the portal reads it and deletes a deleted player's folder in it)")
        self.captures = os.path.realpath(captures) if captures is not None else None
        if spool is not None and not os.path.isdir(spool):
            raise ValueError("--spool must be an existing folder (the portal appends requests there; the collector reads them)")
        self.spool = os.path.realpath(spool) if spool is not None else None
        self.requested, self.spool_times = {}, collections.deque()  # player -> when it asked; when requests were added (all players)
        self.refresh_times = collections.deque()  # when refresh asks were added (all players)
        self.refresh_asked = {}  # linked player -> when the portal last asked the collector to refresh their data (memory only)
        self.sync_asked = {}  # linked player -> when an ask was made for a snapshot old enough to be rebuilt (memory only): the page's "updating"
        self.links_path, self.state_path, self.portal_dir = links, state, portal_dir
        parts = urlsplit(public_url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment \
                or parts.username or parts.password:
            raise ValueError("--public-url must be just a scheme, a host and perhaps a port, like https://portal.example.test")
        if parts.scheme == "http" and not is_local(parts.hostname):
            raise ValueError("a public address must be https; plain http is for this computer only")
        self.secure = parts.scheme == "https"
        self.origin = "%s://%s" % (parts.scheme, parts.netloc.lower())
        self.host = parts.netloc.lower()
        self.verifier = verifier if verifier is not None else SteamVerifier()
        self.clock, self.log = clock, log if log is not None else Log(clock=clock)
        self.forwarded_header = forwarded_header
        # who may tell us the client's address: this computer, unless the operator names the proxies (then exactly those).
        # Without a forwarded header nothing is believed from anybody, so naming proxies alone is allowed and changes nothing.
        self.trusted_proxies = parse_proxies(trusted_proxies)
        self.key = secrets.token_bytes(32)
        # --keep-sessions: a stable key (so a player's keyed reference is the same after a restart) and a file of session hashes
        # beside the state file. Whatever is wrong with either, the portal still starts, with memory-only sessions.
        self.sessions_path, self._sessions_dirty, self._sessions_saved = None, False, 0.0
        self._rows_next = 0.0  # not before this time does the sweep try again to remove the link rows of players who deleted their data
        self._sessions_gen, self._sessions_written, self._save_lock = 0, 0, threading.Lock()
        if not keep_sessions:
            try:  # a run without the feature ends sessions without writing the file: its rows must not come back at a later start
                os.remove(os.path.join(os.path.dirname(os.path.abspath(state)), SESSIONS_FILE))
            except OSError:
                pass
        if keep_sessions:
            folder = os.path.dirname(os.path.abspath(state))
            try:
                self.key = read_key(os.path.join(folder, KEY_FILE))
                self.sessions_path = os.path.join(folder, SESSIONS_FILE)
            except (OSError, ValueError):
                self.log.emit("sessions", 500, "00000000", err="KeyUnusable")
                try:  # fail closed: a run without the feature must not leave rows of sessions that may be ended by then
                    os.remove(os.path.join(folder, SESSIONS_FILE))
                except OSError:
                    pass
        self.limiter = Limiter(limits or DEFAULT_LIMITS, self.key, clock)
        self.lock = threading.RLock()
        self.body_wait = BODY_WAIT
        self.state_key = secrets.token_bytes(32)  # new at every start, kept or not: a state made before a restart fails its MAC (the used-state table and the nonces start empty)
        self.sessions, self.spent, self.nonces = {}, collections.OrderedDict(), {}  # spent: sign-in states already used (state -> when it was made)
        self.cache, self.cache_bytes = collections.OrderedDict(), 0  # token -> (signature, body or None); see remember()
        self._links, self._revoked, self._signature = Links([], self.key), set(), None
        self._pepper, self._tombstones, self._healthy = None, set(), False
        self.cookie_session = "__Host-sid" if self.secure else "sid"
        self.cookie_state = "__Host-ls" if self.secure else "ls"
        # The vendored page's files (tools/hosted_static.py) are served only while the switch file says "on". The table is built when the
        # switch goes on, never before, and it is only ever replaced whole: self.vendored is the table or None.
        self.vendor_dir = vendor_dir
        self.shell_dir = shell_dir
        self.switch_path = switch_file or os.path.join(os.path.dirname(os.path.abspath(state)), SWITCH_FILE)
        self.vendored, self._switch_signature, self._switch_lock = None, "unread", threading.Lock()
        self.vendored_failure = None  # why the table could not be built at the last check (a public file name and a reason), for the start-up FLAG line only: never logged, never sent
        self.static_active, self.static_cap, self._static_lock = 0, STATIC_MAX_ACTIVE, threading.Lock()
        self._classic, self._classic_lock = None, threading.Lock()  # the classic page's files (build_classic): read once, on first use, never replaced
        self.check_switch()  # a switch that is on with files that do not match leaves the new routes off and says so; it never stops the start
        self.refresh()
        self.load_sessions()

    # -- the link table ----------------------------------------------------------------------------------------
    @staticmethod
    def _stat(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def refresh(self):
        """Read the link table and the revoked list again when either file changed, and then delete the files the revoked list names. A table
        that cannot be read or is not what it should be gives nobody anything (it fails closed). Returns whether it read the files again.
        The deleting is not done on a request that finds nothing changed: it costs one system call for each name ever revoked, under the
        lock, and the list only grows. The timer (maintain) sweeps every minute, and this does at a change of either file."""
        with self.lock:
            signature = (self._stat(self.links_path), self._stat(self.state_path))
            if signature == self._signature:
                return False
            self._reload(signature)
            self.sweep()
            return True

    def check_switch(self):
        """Read the switch file again when it changed (one stat per request). "on" builds the table of vendored files, which checks every
        file against the manifest; anything else, a missing file or a table that cannot be built leaves the vendored routes off (fail
        closed), at start and later alike: it is one fixed log line and the routes stay off until the file changes again. A bad checkout
        must not take down the sign-in and the classic page with it (a restart loop), so it never stops the start."""
        if self._stat(self.switch_path) == self._switch_signature:
            return
        with self._switch_lock:
            signature = self._stat(self.switch_path)
            if signature == self._switch_signature:
                return
            table, failure = None, None
            self.vendored_failure = None
            if signature is not None and self._switch_is_on():
                try:
                    table = hosted_static.Table.load(self.vendor_dir, shell_dir=self.shell_dir)
                except ValueError as e:
                    failure = e
            self._switch_signature, self.vendored = signature, table
            if failure is not None:
                self.vendored_failure = str(failure)
                self.log.emit("vendored", 500, "00000000", err="TableRefused")

    def _switch_is_on(self):
        try:
            with open(self.switch_path, "rb") as f:
                return f.read(17).strip() == b"on"
        except OSError:
            return False

    def classic(self):
        """The table of the classic page's files, built on the first request that needs it and kept. Raises ValueError (nothing is kept) when the page is not what the
        server expects; the next request tries again, so a repaired folder is served without a restart."""
        with self._classic_lock:
            if self._classic is None:
                self._classic = build_classic(self.portal_dir)
            return self._classic

    def static_enter(self):
        """A place to send a static file: at most static_cap at one moment, so the data and the pages always have places left."""
        with self._static_lock:
            if self.static_active >= self.static_cap:
                return False
            self.static_active += 1
            return True

    def static_leave(self):
        with self._static_lock:
            self.static_active -= 1

    def sweep(self):
        """Delete any dataset file whose token is on the revoked list, so a file pushed back after a player deleted their data
        does not stay on the disk (it is never served either way)."""
        if self.captures is not None and not self.remove_captures(list(self._revoked)):
            self.log.emit("sweep", 500, "00000000", err="SweepFailed")
        for token in list(self._revoked):
            path = os.path.join(self.datasets, token)
            try:
                os.remove(path)
            except FileNotFoundError:
                continue
            except OSError:
                self.log.emit("sweep", 500, "00000000", err="SweepFailed")
                continue
            self.log.emit("sweep", 200, "00000000")

    def sweep_temporary_files(self):
        """Remove the temporary files that a killed write left in every folder this server shares or writes: the datasets, the link table's folder, the
        spool and the state folder (issue 333). The collector sweeps the same folders on every pass; the portal does it on its own timer, so a leftover
        does not outlive a player's deletion even when the collector is stopped."""
        folders = [self.datasets, os.path.dirname(os.path.abspath(self.links_path)), os.path.dirname(os.path.abspath(self.state_path))]
        if self.spool is not None:
            folders.append(self.spool)
        return sweep_leftovers(*dict.fromkeys(folders), now=self.clock())

    def orphans(self):
        """How many token files in the datasets folder no link row names (and that are not revoked). Only counted while both
        files are readable: with a missing table every file would be one."""
        if not self._healthy:
            return 0
        try:
            names = os.listdir(self.datasets)
        except OSError:
            return 0
        return sum(1 for n in names if TOKEN_FILE.fullmatch(n) and n not in self._links.named and n not in self._revoked)

    def maintain(self):
        """The timer's tick (and a test's): read the files again if they changed, delete revoked files (the only regular sweep: a request
        does not), and say once, in one fixed-shape line, when files exist that no link row names. Orphans are never deleted: only the
        operator decides."""
        try:
            self.sweep_temporary_files()  # every tick, and outside the lock: a slow folder does not hold up a request
            with self.lock:
                if not self.refresh():  # a refresh that read the files again has just swept
                    self.sweep()
                self.finish_deleted_rows()
                orphans = self.orphans()
                self.expire_sessions(self.clock())
                due = self._sessions_dirty and self.clock() - self._sessions_saved >= SESSIONS_SAVE_EVERY
            if due:
                self.save_sessions()
            if orphans:
                self.log.emit("orphans-flag", 200, "00000000", err="Flagged")
        except Exception as e:  # a failing tick must not stop the next one
            self.log.emit("sweep", 500, "00000000", err=re.sub(r"[^A-Za-z]", "", type(e).__name__)[:40] or "Unknown")

    def finish_deleted_rows(self):
        """Called with the lock held, from the sweep: when the link table still holds a row of a player who deleted their data (an unlink that was killed
        between the marker and the rewrite, a failed rewrite, a table restored from an older copy), remove it, once, and not more often than every
        ROWS_RETRY_EVERY seconds (a pass that removed something does not wait). A failure logs the same fixed line as unlink does (LinkRowsKept), so the operator is alerted. The marker refuses the
        player all the while: this only takes the id and the note out of the table."""
        if not (self._healthy and self._links.deleted_rows and self._pepper and self._tombstones):
            return
        now = self.clock()
        if now < self._rows_next:
            return
        self._rows_next = now + ROWS_RETRY_EVERY
        try:
            removed, _ = rewrite_links(self.links_path, deleted_player_rows(self._pepper, self._tombstones))
        except Exception:
            self.log.emit("unlink", 500, "00000000", err="LinkRowsKept")
            return
        if removed:
            self._rows_next = 0.0  # done: a copy of the table restored later, with the row back in it, is dealt with at the next tick
            self._signature = None
            self.refresh()

    @staticmethod
    def read_state(path, limit=STATE_READ_LIMIT):
        """(revoked token names, pepper or None, tombstones) from the state file, or raise. Strict: anything that is not exactly
        the documented shape is an error (the caller then serves nobody), because a file that merely LOOKS empty is how a deleted
        player would be served again. "revoked" must be a list of token file names; "pepper", if there, 64 hex digits; "tombstones",
        if there, a list of 64 hex digits each and only with a pepper; no other key."""
        value = json.loads(read_plain(path, limit).decode("utf-8-sig"))  # opened the stall-proof way: a pipe or a link in its place is refused at once
        if not isinstance(value, dict) or set(value) - {"revoked", "pepper", "tombstones"}:
            raise ValueError("state shape")
        names = value.get("revoked")
        if not isinstance(names, list) or not all(isinstance(t, str) and TOKEN_FILE.fullmatch(t) for t in names):
            raise ValueError("revoked")
        pepper, tombs = None, []
        if "pepper" in value:
            pepper = value["pepper"]
            if not (isinstance(pepper, str) and HEX64.fullmatch(pepper)):
                raise ValueError("pepper")
        if "tombstones" in value:
            tombs = value["tombstones"]
            if not isinstance(tombs, list) or not all(isinstance(t, str) and HEX64.fullmatch(t) for t in tombs):
                raise ValueError("tombstones")
        if tombs and pepper is None:
            raise ValueError("tombstones without a pepper")
        return set(names), pepper, set(tombs)

    def _reload(self, signature):
        with self.lock:
            self._links, self._healthy = Links([], self.key), False  # until both files are read, nobody is served
            rows, ok = [], True
            try:
                value = json.loads(read_plain(self.links_path, MAX_LINKS_FILE).decode("utf-8-sig"))  # under the global lock: never a blocking open
                rows = value.get("links") if isinstance(value, dict) else None
                if not isinstance(rows, list):
                    raise ValueError("no links list")
            except Exception:
                rows, ok = [], False
                self.log.emit("links", 500, "00000000", err="LinksUnreadable")
            revoked, pepper, tombstones = set(), None, set()
            try:
                revoked, pepper, tombstones = self.read_state(self.state_path)
            except Exception:
                # missing (a restart from another folder, a restore without it), damaged or not the documented shape: it could
                # be hiding revoked datasets, so nobody is served until the operator puts it right
                rows, ok = [], False
                self.log.emit("links", 500, "00000000", err="StateMissing" if self._stat(self.state_path) is None else "StateUnreadable")
            self._revoked, self._pepper, self._tombstones = revoked, pepper, tombstones
            self._links = Links(rows, self.key, revoked, tombstones, pepper)
            for flag in self._links.flags:
                self.log.emit("links-flag", 200, "00000000", err="Flagged")
            if self._links.deleted_rows:  # its own event and class: the hourly alert is for faults, and a deleted player's leftover row is not one
                self.log.emit("links-note", 200, "00000000", err="Deleted")
            self.cache.clear()
            self.cache_bytes = 0
            self._healthy = ok
            self._signature = signature  # last: a reload that failed half way is tried again at the next request

    def trusts(self, peer):
        """Whether the forwarded-address header is believed from this TCP peer: only from a proxy the operator named with
        --trusted-proxy, or, when none was named, only from this computer."""
        if not self.trusted_proxies:
            return is_local(peer)
        try:
            address = ipaddress.ip_address(peer)
        except ValueError:
            return False
        return (getattr(address, "ipv4_mapped", None) or address) in self.trusted_proxies

    def player_for(self, steam_id):
        return hashlib.sha256(self.key + b"|player|" + steam_id.encode("ascii")).hexdigest()

    def flags(self):
        self.refresh()
        return list(self._links.flags)

    def notes(self):
        """Plain lines about the link table that are not faults (printed at start as NOTE, never alerted): rows left for a player who deleted their data."""
        self.refresh()
        n = self._links.deleted_rows
        return ["%d link row%s of a player who deleted their data: refused (remove %s with --purge-deleted-rows)" % (n, "" if n == 1 else "s", "it" if n == 1 else "them")] if n else []

    def dataset_tokens(self, player):
        self.refresh()
        return self._links.datasets_for(player)

    # -- a dataset ---------------------------------------------------------------------------------------------
    def dataset_bytes(self, token):
        """One dataset file as compact JSON, or None (missing, too big, not JSON, or not clean). The token comes only from the
        link table, never from a request."""
        if os.path.dirname(os.path.realpath(os.path.join(self.datasets, token))) != self.datasets:
            return None
        path = os.path.join(self.datasets, token)  # the name itself, never what it resolves to: _read_dataset opens it without following a link
        try:
            st = os.lstat(path)
        except OSError:
            return None
        signature = (st.st_mtime_ns, st.st_size)
        with self.lock:
            hit = self.cache.get(token)
            if hit and hit[0] == signature:  # the file is unchanged since it was read (or refused): do not read or parse it again
                self.cache.move_to_end(token)
                return hit[1]
        body = self._read_dataset(path, st)
        self.remember(token, signature, body)
        return body

    @staticmethod
    def _read_dataset(path, st):
        if st.st_size > MAX_DATASET:
            return None
        try:
            data = json.loads(read_plain(path, MAX_DATASET).decode("utf-8"))  # one stall-proof open: a pipe, a link or a file past the limit is refused
        except (OSError, ValueError, RecursionError):
            return None
        # defence in depth: whatever the file holds now must still pass the check it passed when it was cut
        if not isinstance(data, dict) or data.get("person") is not None or build_hosted.forbidden_keys(data):
            return None
        try:
            return json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except ValueError:
            return None

    def remember(self, token, signature, body):
        """Keep a dataset's answer (its body, or None when it is unreadable or not clean, so a bad file is not parsed again
        on every request) under a bound: at most CACHE_ENTRIES entries and CACHE_BYTES bytes, least recently used first."""
        size = len(body) if body is not None else 0
        with self.lock:
            old = self.cache.pop(token, None)
            if old and old[1] is not None:
                self.cache_bytes -= len(old[1])
            self.cache[token] = (signature, body)
            self.cache_bytes += size
            while self.cache and (len(self.cache) > CACHE_ENTRIES or self.cache_bytes > CACHE_BYTES):
                _, (_, gone) = self.cache.popitem(last=False)
                if gone is not None:
                    self.cache_bytes -= len(gone)

    def player_datasets(self, player):
        """This player's own datasets in the order of the link table: one slot per linked dataset, holding its body, or None when
        the file is missing, too big or not clean right now. A slot's position comes from the table alone, never from which
        files happen to be readable, so a half-written file cannot move another dataset to a different number between the
        profile request and the requests for the datasets. The list is a function of the session's player alone."""
        return [self.dataset_bytes(token) for token in self.dataset_tokens(player)]

    def appearance_source(self, player, number):
        """(capture folder name, dataset as a dict) for the player's own dataset at this position (1 is the first), or None: past the end, not
        linked, frozen, revoked, or a file that is unreadable right now. The position is looked up in the session's own list, nothing else names a player."""
        tokens = self.dataset_tokens(player)
        if not 1 <= number <= len(tokens):
            return None
        body = self.dataset_bytes(tokens[number - 1])
        stem = appearance.stem_of(tokens[number - 1])
        if body is None or stem is None:
            return None
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            return None
        return (stem, data) if isinstance(data, dict) else None

    def remove_captures(self, tokens):
        """Delete the capture folders of these dataset tokens (a player's pictures leave with the rest of their data). False when one stayed."""
        clean = True
        if self.captures is None:
            return True
        for token in tokens:
            stem = appearance.stem_of(token)
            if stem is not None and not appearance.remove_captures(self.captures, stem):
                clean = False
        return clean

    # -- signing in --------------------------------------------------------------------------------------------
    def return_to(self, state):
        return "%s/auth/callback?state=%s" % (self.origin, state)

    def new_state(self, now, signed_in=False):
        """A sign-in state that this server can tell it made, without keeping anything: the time it was made (8 hex digits, whole seconds),
        24 random hex digits and a 32 digit MAC of those two under a key made at this start (state_key). It is carried in the return address and
        in the browser's cookie, and nowhere else, so starting a sign-in costs the server no memory at all, whoever starts it and however often.
        A state made for a request that carried a session has a second label in its MAC: it finishes a sign-in like any other, but it cannot
        be used up for the budget of the way back (claim_state)."""
        body = "%08x%s" % (int(now), secrets.token_hex(12))
        return body + self._state_mac(body, STATE_LABEL_SESSION if signed_in else STATE_LABEL)

    def _state_mac(self, body, label=None):
        return hmac.new(self.state_key, (label or STATE_LABEL) + body.encode("ascii"), hashlib.sha256).hexdigest()[:32]

    def state_fresh(self, state, now, plain_only=False):
        """Whether this is a state this server made at this start (the MAC matches) not more than STATE_LIFETIME seconds ago, and not in the future.
        plain_only: only one made for a request without a session."""
        if not (isinstance(state, str) and STATE.fullmatch(state)):
            return False
        body, mac = state[:32], state[32:]
        ok = hmac.compare_digest(mac.encode(), self._state_mac(body).encode())
        if not ok and not plain_only:
            ok = hmac.compare_digest(mac.encode(), self._state_mac(body, STATE_LABEL_SESSION).encode())
        return ok and 0 <= now - int(body[:8], 16) <= STATE_LIFETIME

    def claim_state(self, state, cookie_state):
        """Use up a state for the way back that carries it, if it is the one in the browser's cookie (compared in constant time), made by this
        server, fresh and not used yet. One step under the lock, so a state is claimed by one request only; the answer is the right to draw on the
        budget of the way back. finish_login is told which state a request claimed and does not spend it again."""
        if not (isinstance(state, str) and isinstance(cookie_state, str) and STATE.fullmatch(state)
                and hmac.compare_digest(state.encode(), cookie_state.encode())):
            return False
        with self.lock:
            now = self.clock()
            return self.state_fresh(state, now, plain_only=True) and self.spend_state(state, now)

    def is_linked(self, player):
        """Whether this player has data served here right now (a memory lookup: no file is read)."""
        with self.lock:
            return player in self._links.active

    def spend_state(self, state, now):
        """Mark a state as used; False when it was used already. The table holds only states that came back with a good MAC and the cookie
        they were made for, never one that was merely started, and it is kept for STATE_LIFETIME (older states are refused as too old
        anyway); when it is full the oldest entry goes. A state forgotten that way can come back once more, but a genuine assertion cannot be
        used twice in any case: its nonce is checked and recorded by finish_login, which is the replay table of the threat model."""
        with self.lock:
            if state in self.spent:
                return False
            if len(self.spent) >= MAX_SPENT_STATES:
                for old in [s for s, made in self.spent.items() if now - made > STATE_LIFETIME]:
                    del self.spent[old]
                if len(self.spent) >= MAX_SPENT_STATES:
                    self.spent.popitem(last=False)
            self.spent[state] = int(state[:8], 16)
            return True

    def start_login(self, signed_in=False):
        """(state, the address to send the browser to). The state is stateless (new_state): it is tied to the browser by a cookie, expires
        after STATE_LIFETIME, and is used once (spend_state)."""
        state = self.new_state(self.clock(), signed_in)
        query = urlencode({"openid.ns": OPENID_NS, "openid.mode": "checkid_setup", "openid.return_to": self.return_to(state),
                           "openid.realm": self.origin + "/", "openid.identity": IDENTIFIER_SELECT,
                           "openid.claimed_id": IDENTIFIER_SELECT})
        return state, STEAM_ENDPOINT + "?" + query

    def finish_login(self, pairs, cookie_state, claimed=None):
        """The player (a keyed hash) a genuine Steam assertion names, or (None, a coarse error class). Every refusal looks the
        same to the browser; the class goes to the log only. `claimed` is the state this request has already used up (claim_state)."""
        params, repeated = {}, False
        for key, value in pairs:
            if key == "state" or key.startswith("openid."):
                if key in params:
                    if key == "state":
                        return None, "Duplicate"
                    repeated = True  # refused below, after the state is used up: a state that came back is never usable again
                else:
                    params[key] = value
        state = params.get("state")
        if not (isinstance(state, str) and STATE.fullmatch(state) and isinstance(cookie_state, str)
                and hmac.compare_digest(state.encode(), cookie_state.encode())):
            return None, "State"
        now = self.clock()
        if not self.state_fresh(state, now) or not (state == claimed or self.spend_state(state, now)):  # one use: consumed here whatever happens next
            return None, "State"
        if repeated:
            return None, "Duplicate"
        if params.get("openid.ns") != OPENID_NS or params.get("openid.mode") != "id_res" \
                or params.get("openid.op_endpoint") != STEAM_ENDPOINT or params.get("openid.return_to") != self.return_to(state):
            return None, "Params"
        match = CLAIMED.fullmatch(params.get("openid.claimed_id", ""))
        if not match or params.get("openid.identity") != params.get("openid.claimed_id"):
            return None, "Claimed"
        signed = set(params.get("openid.signed", "").split(","))
        if not REQUIRED_SIGNED <= signed or not params.get("openid.sig") or not params.get("openid.assoc_handle"):
            return None, "Signed"
        nonce = params.get("openid.response_nonce", "")
        n = NONCE.fullmatch(nonce)
        if not n:
            return None, "Nonce"
        try:
            at = calendar.timegm(tuple(int(x) for x in n.groups()) + (0, 0, 0))
        except (ValueError, OverflowError):
            return None, "Nonce"
        if abs(now - at) > NONCE_WINDOW:
            return None, "Nonce"
        with self.lock:
            for old in [k for k, t in self.nonces.items() if now - t > 2 * NONCE_WINDOW]:
                del self.nonces[old]
            if nonce in self.nonces or len(self.nonces) >= MAX_NONCES:
                return None, "Nonce"
        try:
            valid = self.verifier.verify({k: v for k, v in params.items() if k.startswith("openid.")}) is True
        except Exception:  # a failing verifier is a refusal, never a sign-in
            valid = False
        if not valid:
            return None, "Verify"
        with self.lock:
            self.nonces[nonce] = now
        player = self.player_for(match.group(1))
        self.note_request(match.group(1), player)
        return player, None

    # -- asking the collector ----------------------------------------------------------------------------------
    def note_request(self, steam_id, player):
        """When a spool is set and this genuine sign-in belongs to a player with NO row at all (never linked: not served, not
        frozen, not revoked, not tombstoned), append one request for the collector, at most once per SPOOL_INTERVAL, and only
        while the spool as a whole is under its caps. Never raises and never changes what the sign-in does. The Steam id goes
        into the one line and nowhere else: not a log, not a path, not memory beyond the keyed hash."""
        if self.spool is None:
            return
        try:
            now = self.clock()
            with self.lock:
                self.refresh()
                if not self._healthy or player in self._links.owned or player in self._links.frozen_players:
                    return
                if self._pepper and self._tombstones and tombstone(self._pepper, steam_id) in self._tombstones:
                    return
                for old in [p for p, t in self.requested.items() if now - t > PENDING_WINDOW]:
                    del self.requested[old]
                last = self.requested.get(player)
                if last is not None and now - last < SPOOL_INTERVAL:
                    return
                while self.spool_times and now - self.spool_times[0] > SPOOL_WINDOW:
                    self.spool_times.popleft()
                if len(self.spool_times) >= SPOOL_WINDOW_MAX or len(self.requested) >= MAX_REQUESTED:
                    self.log.emit("spool", 429, "00000000", err="Busy")
                    return
                result = hosted_spool.append(self.spool, steam_id, now)
                if result != "ok":
                    self.log.emit("spool", 503, "00000000", err="Full" if result == "full" else "Failed")
                    return
                self.spool_times.append(now)
                self.requested[player] = now
        except Exception:  # a failing spool must never stop a sign-in
            self.log.emit("spool", 500, "00000000", err="Failed")

    def request_refresh(self, player):
        """A linked player opened the page: ask the collector to build their data again (issue 71). Same line, same spool, same
        caps as note_request, and at most REFRESH_WINDOW_MAX of the spool's room; at most once per REFRESH_ASK_INTERVAL per player
        (an ask that could not be made counts too, so a full spool is not retried on every reload). The Steam id is read from the
        link table for this one purpose, goes into the one spool line and nowhere else. Never raises and never changes what the
        request does. The lock is held for the checks and the counting only: the link file is read and the spool is appended to
        outside it (the room is counted first and given back when no line is written), so a slow disk does not hold up every request. An unlink that finishes between the check and the append can leave one line for a player who just deleted their data; the collector drops it (it checks the tombstone before it builds and again before it writes), as it did for an ask written just before an unlink."""
        if self.spool is None:
            return
        try:
            now = self.clock()
            with self.lock:
                self.refresh()
                if not self._healthy or player not in self._links.owned:
                    return
                for old in [p for p, t in self.refresh_asked.items() if now - t >= REFRESH_ASK_INTERVAL]:
                    del self.refresh_asked[old]
                if player in self.refresh_asked or len(self.refresh_asked) >= MAX_REQUESTED:
                    return
                self.refresh_asked[player] = now
                while self.spool_times and now - self.spool_times[0] > SPOOL_WINDOW:
                    self.spool_times.popleft()
                while self.refresh_times and now - self.refresh_times[0] > SPOOL_WINDOW:
                    self.refresh_times.popleft()
                if len(self.spool_times) >= SPOOL_WINDOW_MAX or len(self.refresh_times) >= REFRESH_WINDOW_MAX:
                    self.log.emit("spool", 429, "00000000", err="Busy")
                    return
                self.spool_times.append(now)  # the room is taken before the lock is let go, so two asks cannot both count the same room
                self.refresh_times.append(now)
            steam_id, result = self._steam_id_of(player), None
            if steam_id is not None:
                result = hosted_spool.append(self.spool, steam_id, now)
            if result != "ok":
                with self.lock:
                    for times in (self.spool_times, self.refresh_times):  # no line was written: the room is given back
                        try:
                            times.remove(now)
                        except ValueError:
                            pass
                if steam_id is not None:
                    self.log.emit("spool", 503, "00000000", err="Full" if result == "full" else "Failed")
                return
            with self.lock:
                snapshot = self.snapshot_time(player)
                if snapshot is not None and now - snapshot >= SYNC_OLD_ENOUGH:  # a younger snapshot is not rebuilt, so nothing is coming
                    for old in [p for p, t in self.sync_asked.items() if now - t > SYNC_KEEP]:
                        del self.sync_asked[old]
                    first = self.sync_asked.get(player)
                    # an ask while the first one is still unanswered keeps the first time: a page that keeps polling must not restart the
                    # clock, or a refresh that never comes would say "updating" for ever instead of "delayed"
                    if first is None or snapshot >= first:
                        if len(self.sync_asked) < MAX_REQUESTED:
                            self.sync_asked[player] = now
        except Exception:
            self.log.emit("spool", 500, "00000000", err="Failed")

    def snapshot_time(self, player):
        """When this player's newest dataset file was written (seconds), or None. Read from the file's own time, for this player's
        own link rows only."""
        newest = None
        for token in self.dataset_tokens(player):
            path = os.path.realpath(os.path.join(self.datasets, token))
            if os.path.dirname(path) != self.datasets:
                continue
            try:
                written = os.stat(path).st_mtime
            except OSError:
                continue
            if newest is None or written > newest:
                newest = written
        return newest

    def sync_state(self, player):
        """What the page may say about this player's snapshot: {"state": "current" | "updating" | "delayed", "snapshotAt": ISO time or
        None, "requestedAt": ISO time (only when not current)}. "updating" from an ask for a snapshot old enough to be rebuilt until
        the file is newer than the ask (then "current") or SYNC_WINDOW passes (then "delayed", for SYNC_KEEP in all). It knows only
        what this portal did and the file's own time: no id, nothing of the collector, nothing of any other player."""
        now = self.clock()
        iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(t))
        with self.lock:
            snapshot = self.snapshot_time(player)
            out = {"state": "current", "snapshotAt": iso(snapshot) if snapshot is not None else None}
            asked = self.sync_asked.get(player)
            if asked is None:
                return out
            if (snapshot is not None and snapshot >= asked) or now - asked > SYNC_KEEP:
                del self.sync_asked[player]
                return out
            out["state"] = "updating" if now - asked <= SYNC_WINDOW else "delayed"
            out["requestedAt"] = iso(asked)
            return out

    def pending(self, player):
        """True while this player's request is fresh and they still have no row at all. Rows of any kind (served, frozen,
        revoked, tombstoned) end it, so those cases keep the plain message and look alike."""
        if self.spool is None:
            return False
        with self.lock:
            self.refresh()
            asked = self.requested.get(player)
            return (asked is not None and self.clock() - asked <= PENDING_WINDOW and self._healthy
                    and player not in self._links.owned and player not in self._links.frozen_players)

    # -- sessions ----------------------------------------------------------------------------------------------
    def new_session(self, player):
        now = self.clock()
        with self.lock:
            self.expire_sessions(now)
            mine = sorted((v["created"], s) for s, v in self.sessions.items() if v["player"] == player)
            while len(mine) >= MAX_PLAYER_SESSIONS:  # one Steam account cannot fill the table: its own oldest goes
                del self.sessions[mine.pop(0)[1]]
                self._sessions_dirty = True
            sid = None
            if len(self.sessions) < MAX_SESSIONS:
                sid = secrets.token_urlsafe(32)
                # keyed by the id's hash: neither memory nor the sessions file holds an id that could be put in a cookie
                self.sessions[session_hash(sid)] = {"player": player, "created": now, "last": now,
                                                    "ref": secrets.token_hex(4)}  # the log's opaque reference: random, per session
                self._sessions_dirty = True
        self.save_sessions()  # outside the table's lock: a slow disk does not hold up every request
        return sid

    def csrf_for(self, sid):
        """The session's form token: derived from the server key and the id, so it need not be stored anywhere."""
        return hmac.new(self.key, b"csrf|" + sid.encode("ascii"), hashlib.sha256).hexdigest()

    def expire_sessions(self, now):
        gone = [h for h, v in self.sessions.items() if now - v["last"] > IDLE_EXPIRY or now - v["created"] > ABSOLUTE_EXPIRY]
        for h in gone:
            del self.sessions[h]
        if gone:
            self._sessions_dirty = True

    def session(self, sid):
        if not isinstance(sid, str) or not SESSION.fullmatch(sid):
            return None
        now = self.clock()
        h = session_hash(sid)
        with self.lock:
            value = self.sessions.get(h)
            if value is None:
                return None
            if now - value["last"] > IDLE_EXPIRY or now - value["created"] > ABSOLUTE_EXPIRY:
                del self.sessions[h]
                self._sessions_dirty = True  # the sweep saves it; a load drops an expired row in any case
                return None
            value["last"] = now
            self._sessions_dirty = True  # saved by the next sweep, not on every request
            out = dict(value)
            out["csrf"] = self.csrf_for(sid)
            return out

    def end_session(self, sid):
        with self.lock:
            if isinstance(sid, str) and SESSION.fullmatch(sid):
                self.sessions.pop(session_hash(sid), None)
                self._sessions_dirty = True
        self.save_sessions()

    def end_player_sessions(self, player, save=True):
        with self.lock:
            for h in [h for h, v in self.sessions.items() if v["player"] == player]:
                del self.sessions[h]
                self._sessions_dirty = True
        if save:
            self.save_sessions()

    # -- keeping sessions across a restart (--keep-sessions) ---------------------------------------------------
    def save_sessions(self):
        """Write the sessions file (owner only, atomic) when the feature is on and something changed. The table is copied under
        its lock and written outside it (a slow disk does not hold up requests); a write that carries an older copy than one
        already on disk is skipped. If the write FAILS the old file would bring back sessions that were ended, so it is removed
        (a missing file means everybody signs in again) and the next sweep tries to write again at once. The portal carries on
        either way: at worst the sessions live in memory only, which is the behaviour without the flag."""
        if self.sessions_path is None:
            return
        with self.lock:
            dirty = self._sessions_dirty
            if dirty:
                self._sessions_gen += 1
                mine = self._sessions_gen
                self._sessions_dirty = False
                body = {"v": 1, "kid": self.key_id(), "sessions": [
                    {"h": h, "p": v["player"], "c": v["created"], "l": v["last"], "r": v["ref"]} for h, v in self.sessions.items()]}
        if not dirty:
            with self._save_lock:  # a write that already carries this change may be in flight: do not return before it is done
                return
        data = json.dumps(body, separators=(",", ":")).encode("ascii")
        stale = False
        with self._save_lock:
            if mine < self._sessions_written:
                return  # a newer copy is already on disk (or was refused and the old file removed): this one is older
            try:
                atomic_write(self.sessions_path, data, 0o600)
                failed = False
            except OSError:
                failed = True
                try:  # still under the save lock, so no older copy can be written back after this
                    os.remove(self.sessions_path)
                except FileNotFoundError:
                    pass
                except OSError:
                    stale = True
            self._sessions_written = mine
        with self.lock:
            if failed:
                self.log.emit("sessions", 500, "00000000", err="StaleKept" if stale else "NotSaved")
                self._sessions_dirty, self._sessions_saved = True, 0.0
            else:
                self._sessions_saved = self.clock()

    def key_id(self):
        return hashlib.sha256(self.key + b"|kid").hexdigest()[:16]

    def load_sessions(self):
        """Read the sessions file once, at start. Strict: a file that is not exactly the documented shape, was written under
        another key, or has a bad row gives nobody a session (everyone signs in again). Expired rows are dropped and the
        per-player and total caps are applied, so a file cannot hold more than a running portal would."""
        if self.sessions_path is None:
            return
        try:
            with open(self.sessions_path, encoding="ascii") as f:
                value = json.load(f)
        except FileNotFoundError:
            return
        except Exception:
            self.log.emit("sessions", 500, "00000000", err="Unreadable")
            return
        try:
            if not isinstance(value, dict) or set(value) != {"v", "kid", "sessions"} or type(value["v"]) is not int or value["v"] != 1 \
                    or not isinstance(value["sessions"], list):
                raise ValueError("shape")
            if value["kid"] != self.key_id():
                self.log.emit("sessions", 500, "00000000", err="KeyChanged")  # a new or restored key: those sessions cannot be ours
                return
            now, loaded = self.clock(), {}
            for row in value["sessions"]:
                if not isinstance(row, dict) or set(row) != {"h", "p", "c", "l", "r"}:
                    raise ValueError("row")
                h, p, c, l, r = row["h"], row["p"], row["c"], row["l"], row["r"]
                numbers = all(isinstance(n, (int, float)) and not isinstance(n, bool) and n == n and abs(n) < 4e9 for n in (c, l))
                if not (isinstance(h, str) and HEX64.fullmatch(h) and isinstance(p, str) and HEX64.fullmatch(p) and numbers
                        and isinstance(r, str) and re.fullmatch(r"[0-9a-f]{8}", r) and h not in loaded):
                    raise ValueError("row")
                if c > now or l > now + 60 or l < c or now - l > IDLE_EXPIRY or now - c > ABSOLUTE_EXPIRY:
                    continue  # expired, or a time that cannot be right: not restored
                loaded[h] = {"player": p, "created": c, "last": l, "ref": r}
        except (ValueError, KeyError, TypeError):
            self.log.emit("sessions", 500, "00000000", err="Unreadable")
            return
        newest = sorted(loaded.items(), key=lambda kv: kv[1]["created"], reverse=True)
        kept, per = {}, collections.Counter()
        for h, v in newest:
            if per[v["player"]] >= MAX_PLAYER_SESSIONS or len(kept) >= MAX_SESSIONS:
                continue
            per[v["player"]] += 1
            kept[h] = v
        with self.lock:
            self.sessions.update(kept)

    # -- unlink and delete -------------------------------------------------------------------------------------
    def _steam_id_of(self, player):
        """The 17-digit Steam id behind a player reference, read from the link table's own file for this one purpose (the
        server keeps only keyed hashes of ids in memory), or None when the file no longer says."""
        try:
            rows = json.loads(read_plain(self.links_path, MAX_LINKS_FILE, follow=True).decode("utf-8-sig")).get("links")  # follows a link, so a deletion still finds the id; never blocks on a pipe
        except Exception:
            return None
        for row in rows if isinstance(rows, list) else ():
            sid = row.get("steam_id") if isinstance(row, dict) else None
            if isinstance(sid, str) and STEAM_ID.fullmatch(sid) and self.player_for(sid) == player:
                return sid
        return None

    def unlink(self, player):
        done = self._unlink(player)
        if done:
            self.save_sessions()  # after the table's lock is released: a slow disk does not hold up every request
        return done

    def _unlink(self, player):
        """Delete ALL of the player's datasets, record every token as revoked and the player as a tombstone, remove the player's rows from the link
        table, end every session. In that order: the state file first, so that a failure of any later step leaves the player refused; the link table
        second (whole or not at all); the files last (a file that stays is revoked, so it is never served, and the sweep removes it).
        The tombstone (a salted hash of the Steam id, in the state file) is what keeps the player refused when the operator's
        tools later build their data under a NEW dataset name: revoking file names alone would serve it again. Refused (False)
        for a frozen or tombstoned link: a second claimant must not be able to delete the first one's data, and a player already
        deleted has nothing left to delete. Returns whether anything was done."""
        with self.lock:
            self.refresh()
            tokens = self._links.owned_by(player)
            if not tokens:  # nothing linked, frozen, or already deleted (tombstoned)
                return False
            steam_id = self._steam_id_of(player)
            if steam_id is None:  # the table changed under us: say nothing was done, the player may press again
                self.log.emit("unlink", 500, "00000000", err="LinkChanged")
                return False
            pepper = self._pepper or secrets.token_hex(32)  # made once, the first time it is needed, and kept in the state file
            revoked = sorted(self._revoked | set(tokens))
            tombstones = sorted(self._tombstones | {tombstone(pepper, steam_id)})
            os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
            atomic_write(self.state_path, json.dumps({"revoked": revoked, "pepper": pepper, "tombstones": tombstones},
                                                     indent=1).encode("utf-8"), STATE_MODE)  # first: a failure here deletes nothing
            try:  # second: the player's rows leave the link table (the marker above already refuses them, so a failure here keeps nobody served)
                rewrite_links(self.links_path, steam_id_rows(steam_id))
            except Exception:  # any failure at all: the one fixed line always fires; the portal tries again (maintain) and so can the operator
                self.log.emit("unlink", 500, "00000000", err="LinkRowsKept")
                self._rows_next = self.clock() + ROWS_RETRY_EVERY
            for token in tokens:
                try:
                    os.remove(os.path.join(self.datasets, token))
                except FileNotFoundError:
                    pass
                except OSError:  # the token is revoked already, so it is never served; the next sweep of the timer tries again
                    self.log.emit("unlink", 500, "00000000", err="DeleteFailed")
            if not self.remove_captures(tokens):  # the player's pictures: the token is revoked, so they are never served; the sweep tries again
                self.log.emit("unlink", 500, "00000000", err="DeleteFailed")
            self._signature = None
            self.refresh()
            self.requested.pop(player, None)
            self.end_player_sessions(player, save=False)
            return True


# ---------------------------------------------------------------------------------------------- HTTP

def asset_file(portal_dir, name):
    """(body, ETag) of one look-and-theme file (ASSET_FILES). The file is read and hashed again only when its modification time or size changes, so a repeat
    request, a 304 included, costs one stat. Raises OSError when the file cannot be read."""
    path = os.path.join(portal_dir, *ASSET_FILES[name])
    st = os.stat(path)
    stamp = (st.st_mtime_ns, st.st_size)
    hit = ASSET_MEMO.get(path)
    if hit is None or hit[0] != stamp:
        with open(path, "rb") as f:
            body = f.read(MAX_DATASET)
        hit = ASSET_MEMO[path] = (stamp, body, '"%s"' % hashlib.sha256(body).hexdigest())
    return hit[1], hit[2]


def asset_url(name):
    """The address a page names a look-and-theme file by: with the first 12 hex digits of its SHA-256 as a query, so a changed file has a new address and a
    browser that kept the old one for its hour never runs new HTML against old script or style (issue 329). The server ignores the query (the route matches
    the path only, and charges the request like any other). A file that cannot be read is named without it."""
    try:
        return "/assets/%s?v=%s" % (name, asset_file(PORTAL_DIR, name)[1][1:13])
    except OSError:
        return "/assets/" + name


def page(title, body):
    """Every page around the portal: one shell, same-origin stylesheets and three same-origin scripts (the theme, and its switch), nothing
    loaded from another site and no script written into the page."""
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
            "<meta name=\"robots\" content=\"noindex,nofollow\"><title>%s</title><link rel=\"stylesheet\" href=\"%s\">"
            "<link rel=\"stylesheet\" href=\"%s\"><link rel=\"stylesheet\" href=\"%s\">"
            "<script src=\"%s\"></script><script src=\"%s\"></script></head>"
            "<body class=\"im\"><header class=\"bar\"><a class=\"mark\" href=\"/\">Imperium</a>"
            "<span class=\"sub\">Your Dune: Awakening data, read-only</span><span class=\"themebox\" id=\"themebox\"></span></header>"
            "<main class=\"card\"><h1>%s</h1>%s</main>"
            "<footer class=\"foot\"><a href=\"%s/\">Mentat Link</a><a href=\"%s/privacy\">Privacy</a><a href=\"%s/terms\">Terms</a></footer>"
            "<script src=\"%s\"></script></body></html>" % (html.escape(title), asset_url("tokens.css"), asset_url("themes.css"), asset_url("imperium.css"),
                                                   asset_url("themetable.js"), asset_url("theme.js"), html.escape(title), body, SITE, SITE, SITE,
                                                   asset_url("landing.js"))).encode("utf-8")


# What the site tells a visitor before and after sign-in. Plain words; every line here is true of the code below.
NOTICE = ("<dl class=\"facts\">"
          "<div><dt>What it reads</dt><dd>Your own character's data, read from the game server's admin console by the operator, or by a read-only "
          "helper the operator runs. To find your character the helper lists the players on the server and reads each one's profile to compare the Steam id, "
          "so players who have never signed in here are read in passing too: it keeps only a scrambled copy (a keyed hash) of each id, in memory, and writes "
          "nothing down about anyone who has not signed in. It never touches your game or your Steam account.</dd></div>"
          "<div><dt>When it is read</dt><dd>When you sign in and have no data yet; when you open your page (it asks for fresh data at most every "
          "five minutes); and in the background every few hours, at the operator's setting.</dd></div>"
          "<div><dt>Who can see it</dt><dd>You, after you sign in with Steam, and the operator. Steam tells this site that you are you, "
          "and nothing else. The traffic to this site passes through a third-party service that ends the secure connection for the operator, "
          "so that service can technically see what is sent, including your pages and the return address of your Steam sign-in.</dd></div>"
          "<div><dt>How long it is kept</dt><dd>Until you delete it or the operator removes it. Nothing is sold or shared. The site's logs hold no names "
          "or Steam ids and are kept for 14 days. Nightly copies of the operator's link list and deletion markers are kept for up to 30 days.</dd></div>"
          "<div><dt>Your choice</dt><dd>Sign in and press \"Unlink and delete my data\". Your character data is deleted from this site at once "
          "and is never shown again. Your Steam id and the operator's note are taken out of the operator's link list when the unlink finishes; "
          "if that step fails the operator is alerted and removes them, and you are still not shown meanwhile. One thing is kept so that you are not "
          "shown again: a scrambled copy of your Steam id (a salted hash). The salt is kept in the same file and Steam ids are easy to enumerate, so "
          "whoever holds that file can work your id out from it; it is readable only by the operator's own accounts. "
          "Nightly copies made before you deleted can still hold your link row until they expire, within 30 days, and the operator may hold copies of "
          "their own, which they delete by hand.</dd></div>"
          "<div><dt>Cookies and storage</dt><dd>Only what signing in needs: one short-lived cookie while you sign in and one while you are signed in. "
          "No tracking, no ads, nothing loaded from other sites. The pages also keep your display choices (theme, look, motion, open tab, scroll position) "
          "in your browser's local and session storage; no player data is stored there.</dd></div>"
          "</dl>")
SIGN_IN = "<a class=\"btn\" href=\"/login\">Sign in with Steam</a>"
HOME_LINK = "<p><a href=\"/\">Imperium home</a></p>"
# One short plain sentence for every status this server draws itself, so no error page is a heading and nothing else. A status that is not here
# (the library's own 414, 431, 501) gets the last one.
ERROR_SENTENCES = {
    400: "That request could not be used. Go back and try again.",
    403: "That was not allowed. Open the page again, then try once more.",
    404: "There is nothing at this address.",
    405: "This address does not take that kind of request.",
    408: "The request took too long. Try again.",
    421: "This address is not served here.",
    429: "Too many requests right now. Wait a minute, then reload.",
    500: "Something went wrong on our side. Try again in a moment.",
    503: "The site is busy right now. Wait a moment, then try again.",
}
ERROR_FALLBACK = "That request could not be handled. Go back and try again."


def error_body(status, sign_in=False):
    """The body of an error page: the sentence for the status, the sign-in button when asked for (a visitor's), and a link to the home page."""
    return ("<p class=\"lead\">" + ERROR_SENTENCES.get(status, ERROR_FALLBACK) + "</p>" + ("<p>" + SIGN_IN + "</p>" if sign_in else "") + HOME_LINK)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "PortalPilot"
    sys_version = ""
    protocol_version = "HTTP/1.0"
    timeout = 20  # a client that stops sending is dropped, not waited for (each wait; the whole exchange has the server's deadline)

    def setup(self):
        super().setup()
        self.finished, self.timer, self.header_timer, self.headers_done, self.client_key, self.cutoff = False, None, None, False, None, False
        self.player_key = None
        deadline = getattr(self.server, "deadline", None)
        if deadline:  # one timer per connection, from accept: a client that sends a byte at a time cannot hold the thread
            self.timer = threading.Timer(deadline, self.cut)
            self.timer.daemon = True
            self.timer.start()
            head = getattr(self.server, "header_deadline", None)
            if head and head < deadline:  # and a shorter one until the request line and headers are complete (see dispatch)
                self.header_timer = threading.Timer(head, self.cut_headers)
                self.header_timer.daemon = True
                self.header_timer.start()

    def cut(self, err="Deadline"):
        """The deadline passed before the answer was sent: shut the connection down, which ends the read the thread is stuck in."""
        if self.finished:
            return
        self.cutoff = True  # a request that was cut off while its headers were still arriving is not run afterwards (see dispatch)
        try:
            self.server.app.log.emit("deadline", 408, secrets.token_hex(4), None, err, 0)
        except Exception:
            pass
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def cut_headers(self):
        if not self.headers_done:
            self.cut("Headers")

    def finish(self):
        self.finished = True
        for timer in (self.timer, self.header_timer):
            if timer is not None:
                timer.cancel()
        if self.client_key is not None:
            self.server.leave_client(self.client_key)  # the place is given back when the exchange is over, answered or not
            self.client_key = None
        if self.player_key is not None:
            self.server.leave_player(self.player_key)
            self.player_key = None
        super().finish()

    def log_message(self, *args):  # the standard log lines hold the address and the whole path: never
        pass

    log_error = log_request = log_message

    def send_error(self, code, message=None, explain=None):
        """The library's own error pages (a bad request line, 414, 431, 501) would carry no security headers and no log line.
        Charged too (issue 315). The headers may not be read yet, so the client is not known: the CONNECTING address is what is counted, in
        buckets of their own ("malformed", "malformed_all") that nothing but these answers draws on. A direct client is therefore limited as
        itself, and when the connecting address is the front door's (--trusted-proxy), a flood of malformed requests passed on by the front can
        only empty a bucket that no real request uses, so no visitor or signed-in player is ever refused because of it; the one effect is that
        the answer to a malformed request is then a 429 in place of the 400/414/431/501. Before the headers are complete the header deadline
        (10 seconds) still cuts a connection that sends them slowly."""
        self.started, self.rid, self.logged = time.monotonic(), secrets.token_hex(4), False
        self.event, self.ref, self.err = "error", None, None
        self.close_connection = True
        self.request_version = "HTTP/1.0"  # an HTTP/0.9 request would otherwise get no status line and no headers at all
        limiter = self.app.limiter
        wait = limiter.allow("malformed", limiter.who(self.client_address[0]))
        if wait is None:
            wait = limiter.allow("malformed_all", "*")
        if wait is not None:
            return self.too_many(wait, None)
        try:
            phrase = http.HTTPStatus(code).phrase
        except ValueError:
            phrase = "Error"
        self.plain(code, phrase)

    # -- plumbing ----------------------------------------------------------------------------------------------
    @property
    def app(self):
        return self.server.app

    def address(self):
        peer = self.client_address[0]
        header = self.app.forwarded_header
        if header and self.app.trusts(peer):
            lines = self.headers.get_all(header) or []  # a proxy appends: the last line and its last value are the proxy's own
            value = lines[-1].split(",")[-1].strip() if lines else ""
            try:
                ipaddress.ip_address(value[:64])  # fail closed: a missing value, or one that is not an address, is the proxy's own address
                return value[:64]
            except ValueError:
                pass
        return peer

    def cookies(self):
        """The two cookies this server sets, if and only if each is exactly right. A strict reader, not a cookie library: every
        Cookie header line is split on ";", each piece on its first "=", the name must be exactly ours (case counts), the name
        must occur ONCE (a second one, which a sibling site could add, hides the first), and the value must be exactly the shape
        we issued. There is no quoting: a quote is an odd character, and an odd value is the same as no cookie."""
        app = self.app
        seen = {}
        for line in self.headers.get_all("Cookie") or []:
            for piece in line.split(";"):
                name, sep, value = piece.strip(" \t").partition("=")
                if sep:
                    seen.setdefault(name, []).append(value)
        out = {}
        for name, shape in ((app.cookie_session, SESSION), (app.cookie_state, STATE)):
            values = seen.get(name, [])
            if len(values) == 1 and shape.fullmatch(values[0]):
                out[name] = values[0]
        return out

    def cookie_text(self, name, value, max_age):
        parts = ["%s=%s" % (name, value), "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=%d" % max_age]
        if self.app.secure:
            parts.append("Secure")
        return "; ".join(parts)

    def send(self, status, body=b"", kind="text/html; charset=utf-8", cookies=(), extra=(), form=False, cache=None, policy=None):
        self.status = status
        self.log_once()  # before the answer reaches the client, so a log line never trails the response it describes
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if status != 304:
            self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS:
            self.send_header(name, cache if cache and name == "Cache-Control" else value)  # cache: a static file's own class, in place of no-store
        self.send_header("Content-Security-Policy", policy or (FORM_POLICY if form else POLICY))
        if self.app.secure:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for value in cookies:
            self.send_header("Set-Cookie", value)
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD" and status != 304:
            self.wfile.write(body)

    def plain(self, status, text, **kw):
        return self.send(status, page(text, error_body(status)), **kw)

    def redirect(self, where, status=303, cookies=()):
        return self.send(status, b"", cookies=cookies, extra=[("Location", where)])

    def session(self):
        sid = self.cookies().get(self.app.cookie_session)
        value = self.app.session(sid)
        return (sid, value) if value else (None, None)

    def charge(self, own, who, session, shared, linked=True):
        """None when allowed, else the seconds to wait. The client's own bucket first, then the player's (a session only; a small one when the
        player has no data here), then the shared one: a noisy client or player cannot spend what others share."""
        limiter = self.app.limiter
        wait = limiter.allow(own, who)
        if wait is None and session is not None:
            wait = limiter.allow("player_none" if not linked else "player_static" if own == "static" else "player", session["player"])
        return wait if wait is not None else limiter.allow(shared, "*")

    def shared_bucket(self, path, session, linked, claimed):
        """The shared bucket a request spends: "all" for a request with a valid session whose player has data here, "none_all" for a session of
        a player with none. Without a session: "login_all" for the start of a sign-in, "callback_all" for a way back that has used up a state
        (claimed), "anon_all" for everything else."""
        if session is not None:
            return "all" if linked else "none_all"
        if path == "/login":
            return "login_all"
        return "callback_all" if claimed else "anon_all"

    def too_many(self, wait, session):
        self.event = "limited"
        return self.send(429, page("Too many requests", error_body(429, sign_in=session is None)), extra=[("Retry-After", str(wait))])

    # -- dispatch ----------------------------------------------------------------------------------------------
    def do_GET(self):
        self.dispatch("GET")

    do_HEAD = do_GET

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("OTHER")

    do_DELETE = do_PATCH = do_OPTIONS = do_PUT

    def log_once(self):
        if not self.logged:
            self.logged = True
            self.app.log.emit(self.event, self.status, self.rid, self.ref, self.err, int((time.monotonic() - self.started) * 1000))

    def dispatch(self, method):
        self.started, self.rid, self.logged = time.monotonic(), secrets.token_hex(4), False
        self.status, self.event, self.ref, self.err = 500, "request", None, None
        if self.cutoff:
            return
        self.headers_done = True  # the request line and headers are in: the header deadline is over, the whole-connection one runs on
        if self.header_timer is not None:
            self.header_timer.cancel()
        self.sid, self.sess = None, None
        try:
            self.sid, self.sess = self.session()  # first: the key of the in-flight places is the player's /64 with a session, a visitor's wider prefix without
            key = self.app.limiter.who(self.address(), collapse=self.sess is None)
            if not self.server.enter_client(key):  # one client may not hold more than its share of the places (every route, signed in or not)
                self.event, self.err = "limited", "Busy"
                self.plain(503, "Busy, try again", extra=[("Retry-After", "1")])
            else:
                self.client_key = key
                self.route(method)
        except Exception as e:  # nothing about the failure reaches the browser or the log but its class
            self.err = re.sub(r"[^A-Za-z]", "", type(e).__name__)[:40] or "Unknown"
            try:
                self.plain(500, "Something went wrong")
            except Exception:
                pass
        self.log_once()

    def refuse_path(self):
        """A request target this site never serves (too long, two slashes, a backslash, a NUL, one the parser refuses): a plain 404, but not a
        free one. It is charged like any other request that finds nothing (the client's bucket, then the player's, then the shared one), so a
        flood of them is limited like a flood of any other request."""
        return self.refuse("path", 404, "Not found")

    def refuse(self, event, status, text, extra=()):
        """A fixed answer to a request that is not served (a host name that is not ours, a method this site does not take, a target it never
        serves): charged first, like a request that finds nothing, so a flood of them is limited and costs the sender something (issue 315)."""
        self.event = event
        session = self.sess
        self.ref = session["ref"] if session else None
        linked = session is not None and self.app.is_linked(session["player"])
        wait = self.charge("anon" if session is None else "read", self.client_key, session, self.shared_bucket("", session, linked, None), linked)
        if wait is not None:
            return self.too_many(wait, session)
        return self.plain(status, text, extra=list(extra))

    def route(self, method):
        app = self.app
        if method == "OTHER":
            return self.refuse("method", 405, "Only GET and POST", [("Allow", "GET, HEAD, POST")])
        if (self.headers.get("Host") or "").strip().lower() != app.host:  # a name that points here but is not ours (rebinding)
            return self.refuse("host", 421, "Misdirected request")
        raw = self.path
        if len(raw) > MAX_QUERY or not raw.startswith("/") or raw.startswith("//") or "\\" in raw or "\x00" in raw:
            return self.refuse_path()
        try:
            parts = urlsplit(raw)
        except ValueError:  # a target the parser refuses is a visitor's mistake, not a failure here
            return self.refuse_path()
        path = parts.path
        app.check_switch()
        table = app.vendored
        entry = table.get(path) if table is not None and method == "GET" else None  # an exact match on the path as sent, nothing decoded
        if path == NEW_ENTRY and method == "GET":  # the new page's entry address, and only it: a small page for a visitor with no session, and while the switch is off
            return self.vendored(entry, self.entry_signed_out, self.entry_switch_off)
        if entry is not None:  # a file of the vendored page: its own limits, no link table, no sweep (it carries no player data)
            return self.vendored(entry)
        key = classic_key(path) if method == "GET" else None
        if key is not None:  # a file of the classic page: the static buckets, an ETag, no link table (it carries no player data)
            return self.classic(key, path)
        if self.sess is not None and method != "POST":  # one account may not hold more than a player may, from any number of addresses. Taken here, after the static files (they have their own limits, so a second tab's page start cannot starve the first one's scripts, issue 341); a POST (sign out everywhere) always gets through
            if not self.server.enter_player(self.sess["player"]):
                self.event, self.err = "limited", "Busy"
                return self.plain(503, "Busy, try again", extra=[("Retry-After", "1")])
            self.player_key = self.sess["player"]
        app.refresh()  # the link table and the revoked list, when either file changed (a revoked file that has come back is the timer's, issue 237)
        sid, session = self.sid, self.sess  # looked up before anything is charged: a valid session decides what a request draws on
        self.ref = session["ref"] if session else None
        who = self.client_key  # a session's client is its /64; a visitor's may be a wider prefix (dispatch)
        linked = session is not None and app.is_linked(session["player"])
        pairs, claimed = [], None
        if path == "/auth/callback":  # read once, here: what draws on the budget of the way back is what the sign-in then works on
            try:
                pairs = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=60)
            except ValueError:
                pairs = []
            states = [v for k, v in pairs if k == "state"]
            if session is None and method == "GET" and len(states) == 1 and app.claim_state(states[0], self.cookies().get(app.cookie_state)):
                claimed = states[0]
        bucket = {"/login": "login", "/auth/callback": "callback"}.get(path)
        if bucket is None:
            bucket = "anon" if session is None else "post" if method == "POST" else "read"
        wait = self.charge(bucket, who, session, self.shared_bucket(path, session, linked, claimed), linked)
        if wait is not None:
            return self.too_many(wait, session)
        if path == "/classic" and method == "GET":  # the classic pages: the same pages and data routes as /portal/, kept at their own address
            self.event = "portal"
            return self.redirect("/classic/", 302)
        if path.startswith("/classic/"):
            path = "/portal" + path[len("/classic"):]
        if method == "POST":
            return self.post(path, sid, session)
        if path == "/":
            self.event = "home"
            return self.home(session)
        if path == "/login":
            self.event = "login"
            return self.login()
        if path == "/auth/callback":
            self.event = "callback"
            return self.callback(pairs, sid, claimed)
        if DATA.fullmatch(path):
            self.event = "data"
            return self.data(path, session)
        if APPEARANCE.fullmatch(path):
            self.event = "appearance"
            return self.appearance(APPEARANCE.fullmatch(path), session)
        if ASSET.fullmatch(path):
            self.event = "asset"
            return self.asset(path)
        self.event = "notfound"
        return self.plain(404, "Not found")

    # -- pages -------------------------------------------------------------------------------------------------
    def home(self, session):
        app = self.app
        if session is None:
            body = "<p class=\"lead\">Your own characters, bases and storage, in one read-only place.</p>" + SIGN_IN + NOTICE
            return self.send(200, page("Imperium", body))
        ready = any(body is not None for body in app.player_datasets(session["player"]))
        csrf = html.escape(session["csrf"])
        out = ["<p class=\"lead\">You are signed in.</p><p><a class=\"btn\" href=\"/portal/\">Open my portal</a></p>" if ready
               else "<p class=\"lead\">Your data is being prepared.</p><p>This can take a few minutes. Check back soon.</p>"
               if app.pending(session["player"])
               else "<p class=\"lead\">Nothing to show yet.</p><p>If you expect your data here, ask the operator.</p>",
               "<div class=\"row\">"]
        for action, label in (("/logout", "Sign out"), ("/logout-all", "Sign out everywhere")):
            out.append("<form method=\"post\" action=\"%s\"><input type=\"hidden\" name=\"csrf\" value=\"%s\">"
                       "<button type=\"submit\" class=\"quiet\">%s</button></form>" % (action, csrf, label))
        out.append("</div><form class=\"zone\" method=\"post\" action=\"/unlink\"><input type=\"hidden\" name=\"csrf\" value=\"%s\">"
                   "<h2>Delete my data</h2><p>This deletes your character data from this site. It cannot be undone.</p>"
                   "<label><input type=\"checkbox\" name=\"confirm\" value=\"delete\"> I want my data deleted now</label>"
                   "<button type=\"submit\" class=\"danger\">Unlink and delete my data</button></form>" % csrf)
        return self.send(200, page("Imperium", "".join(out) + NOTICE), form=True)

    def login(self):
        state, where = self.app.start_login(self.sess is not None)
        self.redirect(where, 302, [self.cookie_text(self.app.cookie_state, state, STATE_LIFETIME)])

    def callback(self, pairs, sid, claimed=None):
        app = self.app
        clear = [self.cookie_text(app.cookie_state, "", 0)]
        player, err = app.finish_login(pairs, self.cookies().get(app.cookie_state), claimed)
        if player is None:
            self.err = err
            return self.send(400, page("Sign-in did not work. Please try again.", "<p>" + SIGN_IN + "</p>" + HOME_LINK),
                             cookies=clear)
        if sid:
            app.end_session(sid)  # never keep a session that was presented before sign-in (fixation)
        new = app.new_session(player)
        if new is None:
            return self.plain(503, "Try again later", cookies=clear)
        self.ref = app.session(new)["ref"]
        self.redirect("/", 303, clear + [self.cookie_text(app.cookie_session, new, ABSOLUTE_EXPIRY)])

    def vendored(self, entry, signed_out=None, switch_off=None):
        """A file of the vendored page, from the table. The client's own static limit comes first, then the shared static one: neither
        is "read" or "all", which the data route spends. A visitor with no session gets the same 404 as any other path, except at the
        entry address (signed_out says what it gets there). A repeat is a 304 on the ETag; every answer carries nosniff and the static
        policy. At most static_cap files are being sent at one moment. entry None is the entry address while the switch is off
        (switch_off answers it, to a signed-in player only: a visitor with no session never learns the state of the switch)."""
        self.event = "vendored"
        return self.serve_static(lambda: entry, hosted_static.STATIC_POLICY, signed_out, switch_off)

    def classic(self, key, path):
        """A file of the classic page (build_classic), through the same gate as the vendored files: the static buckets, the session check, the cap on files
        being sent, the ETag and the 304. No session: the page itself ("/portal", "/portal/", "/classic/") sends the visitor to the sign-in home, any other
        file is the plain 404. A page that is not what the server expects is a 500 (err=PageChanged), never a guess. The classic pages keep the strict policy
        of the pages (no font): the typeface is the new page's."""
        self.event = "portal" if key == "/portal/index.html" else "static"
        home = path in ("/portal", "/portal/", "/classic/")
        return self.serve_static(lambda: self.app.classic().get(key), None, (lambda: self.redirect("/")) if home else None)

    def serve_static(self, find, policy, signed_out=None, switch_off=None):
        """The shared answer of a file from a static table. `find` gives the entry (None is a 404; ValueError is a changed page). A visitor with no session gets
        signed_out() or the plain 404, and never a 304."""
        app = self.app
        sid, session = self.sid, self.sess  # looked up first: only a request with a valid session may spend a session's budgets
        self.ref = session["ref"] if session else None
        who = self.client_key
        if session is None:
            wait = self.charge("anon", who, None, "anon_all")
        else:
            linked = app.is_linked(session["player"])
            wait = self.charge("static", who, session, "static_all" if linked else "none_all", linked)
        if wait is not None:
            return self.too_many(wait, session)
        if session is None:
            return signed_out() if signed_out else self.plain(404, "Not found")
        player = session["player"]
        if not self.server.enter_static(player):  # one account may not take the places every player shares, from any number of addresses
            self.err = "Busy"
            return self.plain(503, "Busy, try again", extra=[("Retry-After", "1")])
        try:
            if not app.static_enter():
                self.err = "Busy"
                return self.plain(503, "Busy, try again", extra=[("Retry-After", "1")])
            try:
                try:
                    entry = find()
                except (ValueError, OSError):
                    self.err = "PageChanged"
                    return self.plain(500, "Not available")
                if entry is None:
                    return switch_off() if switch_off else self.plain(404, "Not found")
                extra = [("ETag", entry.etag), ("Vary", "Cookie")]
                body = entry.body
                status = 200
                if hosted_static.etag_matches(self.headers.get("If-None-Match"), entry.etag):
                    status, body = 304, b""
                self.send(status, body, entry.content_type, extra=extra, cache=entry.cache, policy=policy)
            finally:
                app.static_leave()
        finally:
            self.server.leave_static(player)

    def entry_signed_out(self):
        """The new page's entry address with no session (never signed in, signed out, or a session that ran out): a small page with the sign-in link. It names
        no file and does not say whether the new page is on: a visitor sees the same page either way."""
        return self.send(403, page("Sign in to see this page", "<p class=\"lead\">This page is for players who are signed in.</p><p>" + SIGN_IN + "</p>"
                                   "<p class=\"dim\">Once you are signed in, open this page again.</p><p><a href=\"/\">Imperium home</a></p>"))

    def entry_switch_off(self):
        """The new page's entry address for a signed-in player while the switch is off (or its files cannot be served): it is temporarily off."""
        self.err = "SwitchOff"
        return self.send(503, page("Temporarily off", "<p class=\"lead\">The new page is temporarily off.</p><p>Please try again later.</p>"
                                   "<p><a class=\"btn\" href=\"/\">Imperium home</a></p>"), extra=[("Retry-After", "300")])

    def data(self, path, session):
        """The profile of this session's own datasets, or one of them by its position (d1 is the first). Nothing in the request
        names a player or a file: the list comes from the session alone, and a position past its end is the same 404 as
        everything else that is not yours."""
        found = DATA.fullmatch(path)
        mine = self.app.player_datasets(session["player"]) if session else []
        number = int(found.group(2)) if found and found.group(2) else 0
        # not signed in, not linked, frozen, revoked, nothing readable, past the end, or this one's file is unreadable right now
        if not any(body is not None for body in mine) or (not found.group(1) and (not 1 <= number <= len(mine) or mine[number - 1] is None)):
            return self.plain(404, "Nothing to show")
        if found.group(1):
            self.app.request_refresh(session["player"])  # the page was opened: ask the collector for fresh data (a reload shows it)
            body = json.dumps({"schema": 1, "generated": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(self.app.clock())),
                               "datasets": [{"id": "d%d" % n, "file": "d%d.json" % n} for n in range(1, len(mine) + 1)],
                               "sync": self.app.sync_state(session["player"])}).encode("utf-8")
        else:
            body = mine[number - 1]
        self.send(200, body, "application/json")

    def appearance(self, found, session):
        """The Appearance tab of one of this session's own datasets (d1 is the first): its answer as JSON, or one of its approved pictures by number.
        Whose it is comes from the session alone, as for a dataset; a position past the end, a picture that is not approved or not there, or no
        capture folder configured is the same 404 as everything else that is not yours. The answer holds no backpack row and no schematic."""
        source = self.app.appearance_source(session["player"], int(found.group(1))) if session else None
        if source is None:
            return self.plain(404, "Nothing to show")
        stem, data = source
        if found.group(2) is None:
            manifest = appearance.load_manifest(self.app.captures, stem) if self.app.captures else None
            body = json.dumps(appearance.build(data, manifest, self.app.clock()), separators=(",", ":"), allow_nan=False).encode("utf-8")
            return self.send(200, body, "application/json")
        picture = appearance.read_image(self.app.captures, stem, int(found.group(2))) if self.app.captures else None
        if picture is None:
            return self.plain(404, "Nothing to show")
        body, digest = picture
        etag = '"%s"' % digest[:32]
        if hosted_static.etag_matches(self.headers.get("If-None-Match"), etag):
            return self.send(304, b"", "image/webp", extra=[("ETag", etag), ("Vary", "Cookie")], cache="private, no-cache")
        self.send(200, body, "image/webp", extra=[("ETag", etag), ("Vary", "Cookie")], cache="private, no-cache")

    def asset(self, path):
        name = ASSET.fullmatch(path).group(1)
        try:
            body, etag = asset_file(self.app.portal_dir, name)
        except OSError:
            return self.plain(404, "Not found")
        # The look of the pages (issue 329): the browser keeps these six files for an hour, so a second page view costs one charged request, not seven
        # (they carry no player data, and `private` keeps the front's edge from storing them). After the hour a repeat is a 304 on the ETag. Either
        # way a request that does reach the server is charged first, exactly as before: no limit is lowered.
        # The same bytes for everyone, no cookie set (Vary: Cookie like the other cacheable files). The pages name each file with its hash in the query (asset_url), so a
        # deploy that changes one is picked up at once, not after the hour.
        extra = [("ETag", etag), ("Vary", "Cookie")]
        if hosted_static.etag_matches(self.headers.get("If-None-Match"), etag):
            return self.send(304, b"", KINDS[os.path.splitext(name)[1]], extra=extra, cache=ASSET_CACHE)
        self.send(200, body, KINDS[os.path.splitext(name)[1]], extra=extra, cache=ASSET_CACHE)

    # -- the actions -------------------------------------------------------------------------------------------
    def post(self, path, sid, session):
        app = self.app
        self.event = {"/logout": "logout", "/logout-all": "logout-all", "/unlink": "unlink"}.get(path)
        if self.event is None:
            self.event = "notfound"
            return self.plain(404, "Not found")
        if session is None:  # nothing to act on: refused before a body is read, so a connection with no session holds no place waiting for one
            self.err = "Csrf"
            return self.plain(403, "Refused")
        length = self.headers.get("Content-Length", "")
        if not re.fullmatch(r"[0-9]{1,5}", length) or int(length) > MAX_BODY or \
                self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
            return self.plain(400, "Bad request")
        need, raw_body, end = int(length), b"", time.monotonic() + app.body_wait  # at most MAX_BODY bytes, in BODY_WAIT seconds in all (not per read)
        try:
            while len(raw_body) < need:
                left = end - time.monotonic()
                if left <= 0:
                    raise TimeoutError
                self.connection.settimeout(left)
                chunk = self.rfile.read1(need - len(raw_body))
                if not chunk:
                    break
                raw_body += chunk
        except TimeoutError:
            self.err, self.close_connection = "BodyTimeout", True
            self.connection.settimeout(self.timeout)
            return self.plain(408, "Request timeout")
        self.connection.settimeout(self.timeout)
        try:
            form = dict(parse_qsl(raw_body.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=10))
        except ValueError:  # more fields than the parser allows: the sender's mistake, a plain 400 (not a failure here)
            return self.plain(400, "Bad request")
        origin_ok = self.headers.get("Origin") == app.origin
        fetch_ok = self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
        token_ok = session is not None and hmac.compare_digest(str(form.get("csrf", "")).encode(), session["csrf"].encode())
        if not (origin_ok and fetch_ok and token_ok):
            self.err = "Csrf"
            return self.plain(403, "Refused")
        player = session["player"]
        gone = [self.cookie_text(app.cookie_session, "", 0)]
        if path == "/logout":
            app.end_session(sid)
            return self.redirect("/", 303, gone)
        if path == "/logout-all":
            app.end_player_sessions(player)
            return self.redirect("/", 303, gone)
        if form.get("confirm") != "delete":
            return self.plain(400, "Bad request")
        if app.unlink(player):
            return self.redirect("/", 303, gone)
        self.err = "Refused"
        return self.send(200, page("Nothing was deleted", "<p>There is nothing of yours to delete here, or your link is on hold. "
                                   "Ask the operator.</p>"))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128
    allow_reuse_address = os.name != "nt"
    BUSY_LOG_EVERY = 10  # seconds: a flood of refused connections leaves one line per this long, not one per connection

    def __init__(self, address, app, deadline=REQUEST_DEADLINE, max_connections=MAX_CONNECTIONS, tls=None,
                 header_deadline=HEADER_DEADLINE, per_client=MAX_PER_CLIENT, per_player=MAX_PER_PLAYER):
        self.app = app
        self.tls = tls  # an ssl.SSLContext, or None for plain http (see load_tls)
        self.deadline = deadline  # seconds from accept to the end of the answer, per connection (see Handler.setup)
        self.header_deadline = header_deadline  # seconds from accept until the request line and headers are complete
        self.in_flight_players = {}  # in-flight connections by player (a keyed hash): a cap of its own, whatever the number of addresses
        self.per_player = per_player
        self.in_flight_static, self.per_player_static = {}, MAX_PER_PLAYER_STATIC  # static files being sent, by player: a cap of its own, whatever the number of addresses
        self.per_client, self.in_flight, self.peak_client = per_client, {}, 0  # in-flight connections by limiter key; the most one client had at once
        self.slots = threading.BoundedSemaphore(max_connections)
        self.active, self.refused, self.slot_lock, self.last_busy, self.last_tls = 0, 0, threading.Lock(), None, None
        self.peak = 0  # the most connections served at one moment since the start (the load test reports it)
        self.sweeper, self.stop_sweep = None, threading.Event()
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)

    # -- how many connections at once ------------------------------------------------------------------------------
    def process_request(self, request, client_address):
        """Serve the connection in its own daemon thread, but never more than max_connections at the same time: when all places
        are taken the new connection is closed at once (nobody waits for a place, so nobody can queue up behind idle ones)."""
        if not self.slots.acquire(blocking=False):
            self.refuse(request)
            return
        with self.slot_lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.release_slot()
            self.shutdown_request(request)
            raise

    def process_request_thread(self, request, client_address):
        try:
            if self.tls is not None:
                request = self.handshake(request)
                if request is None:
                    return
            super().process_request_thread(request, client_address)
        finally:
            self.release_slot()

    def handshake(self, request):
        """The TLS handshake, in the connection's own thread (never in the accept loop, so a client that stalls in it holds one
        of the places and nothing else) and with a short time limit. Returns the wrapped socket, or None after closing a
        connection that did not complete it: a plain-http client, a scanner, a wrong protocol version."""
        try:
            request.settimeout(TLS_HANDSHAKE_TIMEOUT)
            wrapped = self.tls.wrap_socket(request, server_side=True)
            if wrapped.version() is None:  # the peer vanished before any handshake: never serve a socket that is not TLS
                wrapped.close()
                raise OSError("no handshake")
            return wrapped
        except (OSError, ValueError):
            self.shutdown_request(request)
            now = time.monotonic()
            with self.slot_lock:
                say = self.last_tls is None or now - self.last_tls >= self.BUSY_LOG_EVERY
                if say:
                    self.last_tls = now
            if say:  # a fixed shape, throttled like the busy line: no address, no reason text
                self.app.log.emit("tls", 400, secrets.token_hex(4), None, "Handshake", 0)
            return None

    def release_slot(self):
        with self.slot_lock:
            self.active -= 1
        self.slots.release()

    def enter_client(self, key):
        """Take one in-flight place for a client (its limiter key, known only once its headers are read). False when it already
        holds per_client of them: the rest of the places stay for everybody else."""
        with self.slot_lock:
            n = self.in_flight.get(key, 0)
            if n >= self.per_client:
                return False
            self.in_flight[key] = n + 1
            self.peak_client = max(self.peak_client, n + 1)
            return True

    def enter_player(self, player):
        """Take one in-flight place for a signed-in player (at most per_player of them). False when they hold that many."""
        with self.slot_lock:
            n = self.in_flight_players.get(player, 0)
            if n >= self.per_player:
                return False
            self.in_flight_players[player] = n + 1
            return True

    def enter_static(self, player):
        """Take one place for a static file a signed-in player is being sent (at most per_player_static of them, from any number of addresses). False when they hold that many."""
        with self.slot_lock:
            n = self.in_flight_static.get(player, 0)
            if n >= self.per_player_static:
                return False
            self.in_flight_static[player] = n + 1
            return True

    def leave_static(self, player):
        with self.slot_lock:
            n = self.in_flight_static.get(player, 0) - 1
            if n > 0:
                self.in_flight_static[player] = n
            else:
                self.in_flight_static.pop(player, None)

    def leave_player(self, player):
        with self.slot_lock:
            n = self.in_flight_players.get(player, 0) - 1
            if n > 0:
                self.in_flight_players[player] = n
            else:
                self.in_flight_players.pop(player, None)

    def leave_client(self, key):
        with self.slot_lock:
            n = self.in_flight.get(key, 0) - 1
            if n > 0:
                self.in_flight[key] = n
            else:
                self.in_flight.pop(key, None)

    def refuse(self, request):
        self.shutdown_request(request)
        now = time.monotonic()
        with self.slot_lock:
            self.refused += 1
            say = self.last_busy is None or now - self.last_busy >= self.BUSY_LOG_EVERY
            if say:
                self.last_busy = now
        if say:  # a fixed shape: no address, no count
            self.app.log.emit("busy", 503, secrets.token_hex(4), None, "Busy", 0)

    # -- the background sweep ----------------------------------------------------------------------------------------
    def start_sweeper(self, interval=SWEEP_INTERVAL):
        """Run Pilot.maintain() every `interval` seconds in a daemon thread, until server_close()."""
        if self.sweeper is not None or not interval:
            return

        def run():
            while not self.stop_sweep.wait(interval):
                self.app.maintain()
        self.sweeper = threading.Thread(target=run, name="sweeper", daemon=True)
        self.sweeper.start()

    def server_close(self):
        self.stop_sweep.set()
        if self.sweeper is not None and self.sweeper is not threading.current_thread():
            self.sweeper.join(5)
        try:
            if self.app is not None:
                self.app.save_sessions()  # the "last seen" times since the last sweep
        except Exception:
            pass
        super().server_close()

    def handle_error(self, request, client_address):
        """The standard version prints the client's address and a traceback to standard error, which is the log. One fixed-shape
        line with the exception's class name instead."""
        kind = sys.exc_info()[0]
        name = re.sub(r"[^A-Za-z]", "", kind.__name__)[:40] if kind else ""
        self.app.log.emit("conn", 499, secrets.token_hex(4), None, name or "Unknown", 0)


def load_tls(cert, key):
    """The server-side TLS settings for the hop from the operator's own tunnel connector to this server, or None when neither
    file is given. TLS 1.2 or newer, no client certificate asked for (the port filter and the trusted-proxy address decide who
    may connect; the encryption keeps the sessions and datasets unreadable on the way). The certificate is the operator's:
    a self-signed one that the connector is told to trust is enough. Raises ValueError with a plain message when only one
    file is given or a file cannot be used."""
    if not cert and not key:
        return None
    if not (cert and key):
        raise ValueError("--tls-cert and --tls-key go together")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.options |= ssl.OP_NO_RENEGOTIATION  # a peer cannot make the server repeat the handshake's work inside one connection
    try:
        context.load_cert_chain(cert, key, password=lambda: b"")  # a key with a passphrase fails at once, it never waits for a prompt
    except (OSError, ssl.SSLError) as e:
        raise ValueError("cannot use the TLS certificate and key (%s)" % (getattr(e, "strerror", None) or e.__class__.__name__))
    return context


def tokens_in(folder):
    """The dataset token files in a folder (none when it does not exist)."""
    try:
        return [n for n in os.listdir(folder) if TOKEN_FILE.fullmatch(n)]
    except OSError:
        return []


def make_server(datasets, links, state, host="127.0.0.1", port=8090, public_url=None, allow_network=False, init_state=False,
                deadline=REQUEST_DEADLINE, max_connections=MAX_CONNECTIONS, sweep_interval=SWEEP_INTERVAL, header_deadline=HEADER_DEADLINE, per_client=MAX_PER_CLIENT,
                per_player=MAX_PER_PLAYER, tls_cert=None, tls_key=None, **kw):
    """The server, not yet serving. Listens on this computer unless allow_network, and then needs an https public_url.

    The revoked list (state) must already exist: a missing one would serve every dataset a player deleted. init_state=True
    creates an empty one, which is the operator's explicit word that nothing has been revoked yet, so it is refused when the
    link table, a dataset file or the state file is already there: the very first run has none of them, and an empty list made
    after a restore would serve every deleted player again."""
    if init_state and (os.path.exists(links) or os.path.exists(state) or tokens_in(datasets)):
        raise ValueError("--init-state is only for the very first run, before there is a link table, a dataset file or a state file. "
                         "One of them exists already: restore the revoked list from the backup, or if it was truly never made, "
                         "write {\"revoked\": []} into the state file yourself and start without --init-state")
    if not os.path.exists(state) and not init_state:
        raise ValueError("the revoked-datasets file %s does not exist. If this is the first run, start once with --init-state; "
                         "if it should exist, restore it: without it every dataset a player deleted would be served again" % state)
    if not allow_network and not is_local(host):
        raise ValueError("%s is not this computer. Add --allow-network only behind your own TLS front, with an https --public-url" % host)
    if allow_network and not (public_url or "").startswith("https://") and not is_local(host):
        raise ValueError("--allow-network needs an https --public-url")
    if kw.get("trusted_proxies"):
        try:
            wildcard = ipaddress.ip_address(host).is_unspecified
        except ValueError:
            wildcard = False
        if wildcard or host in ("", "0"):  # a proxy is trusted by its address, so listen on ONE address, not on every interface
            raise ValueError("with --trusted-proxy, --host must be the one address the proxy connects to, not a wildcard")
    tls = load_tls(tls_cert, tls_key)
    server = Server((host, port), None, deadline, max_connections, tls, header_deadline, per_client, per_player)
    try:
        if init_state:  # after every check above and the bind: a start that fails leaves nothing behind
            os.makedirs(os.path.dirname(os.path.abspath(state)), exist_ok=True)
            atomic_write(state, b'{"revoked": []}', STATE_MODE)
        shown = "[%s]" % host if ":" in host else host
        server.app = Pilot(datasets, links, state, public_url or "http://%s:%d" % (shown, server.server_port), **kw)
    except BaseException:
        server.server_close()
        raise
    server.start_sweeper(sweep_interval)
    return server


def default_paths(datasets, links=None, state=None):
    """Absolute paths of the datasets folder, the link table and the revoked list. The two files default to a place next to
    the datasets folder, not to the working directory, so a restart from another folder finds the same files."""
    datasets = os.path.abspath(datasets)
    base = os.path.dirname(datasets)
    return (datasets, os.path.abspath(links) if links else os.path.join(base, "hosted-links.json"),
            os.path.abspath(state) if state else os.path.join(base, "hosted-revoked.json"))


def stop_on_term(*_):
    raise KeyboardInterrupt()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Pilot server for the hosted Player Portal (Imperium): one operator, datasets pushed by hand.")
    ap.add_argument("--datasets", default=os.path.join("data", "hosted"), help="folder of <token>.json files from tools/build_hosted.py")
    ap.add_argument("--links", help="the operator's hand-made link table (default: hosted-links.json next to the datasets folder)")
    ap.add_argument("--state", help="where unlinked datasets are recorded (default: hosted-revoked.json next to the datasets folder)")
    ap.add_argument("--init-state", action="store_true", help="create the empty revoked list; only for the very first run: refused when "
                    "the link table, a dataset file or the state file already exists")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--public-url", help="the address players use, like https://portal.example.test (needed with --allow-network)")
    ap.add_argument("--allow-network", action="store_true", help="listen on a non-local address; only behind your own TLS front")
    ap.add_argument("--forwarded-header", help="name of the header your own proxy sets to the client address (used only from this computer, "
                    "or from the --trusted-proxy addresses)")
    ap.add_argument("--trusted-proxy", action="append", default=[], metavar="ADDRESS",
                    help="an address your proxy connects from (repeatable); the forwarded header is then believed only from these, "
                         "not from this computer. Only used with --forwarded-header; --host must be one address, not a wildcard")
    ap.add_argument("--spool", metavar="DIR", help="a folder the portal appends sign-in requests to for the collector "
                    "(tools/hosted_collector.py); without it a player with no data sees the plain 'nothing yet' page")
    ap.add_argument("--keep-sessions", action="store_true", help="keep signed-in players signed in across a restart: a stable key and a file "
                    "of session hashes (owner-only) are kept beside the state file; without it a restart signs everyone out")
    ap.add_argument("--tls-cert", help="a PEM certificate: serve https on this port instead of http (for the hop from your own tunnel "
                    "connector; the players' address stays the https public-url)")
    ap.add_argument("--tls-key", help="the PEM private key of --tls-cert (readable by the service user only)")
    ap.add_argument("--switch-file", metavar="FILE", help="the file whose word 'on' turns the vendored page's files on (default: %s next to "
                    "the state file); missing, or any other content, is off" % SWITCH_FILE)
    ap.add_argument("--captures", metavar="DIR", help="the folder of the operator's appearance captures, one folder per dataset (tools/appearance_ingest.py "
                    "writes it); the portal reads it, to show a player their own approved pictures on the Appearance tab, and deletes a player's folder when that player deletes their data (so the folder must be writable by the portal). Without it the tab shows the gear and says there are no captures")
    ap.add_argument("--purge-deleted-rows", action="store_true", help="do not start the server: remove from the link table every row of a Steam id "
                    "that has a tombstone (what unlink does for one player; the operator's tool after a restore or a failed unlink), say how many, and stop. "
                    "A row whose dataset another Steam id also names is left alone and counted apart")
    ap.add_argument("--dry-run", action="store_true", help="with --purge-deleted-rows: change nothing, only say how many rows it would remove")
    a = ap.parse_args(argv)
    if a.purge_deleted_rows:
        _, links, state = default_paths(a.datasets, a.links, a.state)
        try:
            n, held = purge_deleted_rows(links, state, a.dry_run)
        except Exception as e:
            sys.exit("Nothing was removed: the state file or the link table cannot be used (%s)" % re.sub(r"[^A-Za-z]", "", e.__class__.__name__)[:40])
        print("%s %d link row%s of players who deleted their data." % ("Would remove" if a.dry_run else "Removed", n, "" if n == 1 else "s"))
        if held:
            print("Left alone: %d row%s whose dataset another Steam id also names (a frozen claim: settle it by hand)." % (held, "" if held == 1 else "s"))
        return
    if not 0 <= a.port < 65536:
        sys.exit("--port must be between 0 and 65535")
    datasets, links, state = default_paths(a.datasets, a.links, a.state)
    try:
        server = make_server(datasets, links, state, a.host, a.port, a.public_url, a.allow_network, a.init_state,
                             forwarded_header=a.forwarded_header, trusted_proxies=a.trusted_proxy,
                             tls_cert=a.tls_cert, tls_key=a.tls_key, spool=a.spool, keep_sessions=a.keep_sessions,
                             switch_file=os.path.abspath(a.switch_file) if a.switch_file else None,
                             captures=os.path.abspath(a.captures) if a.captures else None)
    except ValueError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit("Cannot listen on %s port %d (%s)" % (a.host, a.port, e.strerror or e))
    for flag in server.app.flags():
        print("FLAG:", flag, file=sys.stderr)
    for note in server.app.notes():
        print("NOTE:", note, file=sys.stderr)
    if server.app.vendored_failure:  # the log line names only the class; the operator who starts the server sees which file
        print("FLAG: the switch is on but the new page's files are off:", server.app.vendored_failure, file=sys.stderr)
    print("Imperium pilot: %s/ (Ctrl+C stops it); vendored page files: %s" % (server.app.origin, "on" if server.app.vendored else "off"), flush=True)
    if hasattr(signal, "SIGTERM"):  # systemd stops the service with SIGTERM: leave through the same path as Ctrl+C, so the sessions are saved
        signal.signal(signal.SIGTERM, stop_on_term)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
