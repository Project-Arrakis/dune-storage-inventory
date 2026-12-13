#!/usr/bin/env python3
"""The collector of the hosted Player Portal (issue 58): prepares a player's data when the player signs in and has none.

  python tools/hosted_collector.py --config FILE --key-file KEY.age --identity IDENTITY --datasets DIR --links FILE
                                   --state FILE --spool DIR --workdir DIR [--once]

A separate process, run as its own unprivileged user, with NO inbound port and nothing but the standard library (and the `age`
program, called as a child process). The portal (tools/hosted_pilot.py --spool DIR) appends one line per signed-in player who has
no data; this process reads those lines, finds the player on the operator's own game server through the console, and builds that
player's dataset with the EXISTING hosted allow-list (tools/build_hosted.py: nothing here cuts or filters data itself), then
writes the dataset file and one link row where the portal already reads them. Nothing about a player is ever sent anywhere.

The key. The operator's existing console key is kept in a file encrypted with age (the operator's PC makes it with
tools/encrypt_console_key.py, to this process's PUBLIC key). This process has its own age identity (made on the host, mode 0400, a
different folder from the encrypted file) and decrypts the key into memory at start, through pipes: the key is never written to a
disk, a log, an error text or a command line. Swapping the key is replacing the encrypted file and restarting; no code changes.
The key's scopes are NOT checked (the console has no route that says them), so a plain warning says so at start. What makes the key
harmless here is that this process only ever sends GET requests: the one connection class (console_api.Console) has no other method,
every path is checked, and a configuration that names another method is refused at start.

What a request has to be (every line is untrusted: the portal could be compromised, and the file could hold anything):
exactly the shape the portal writes, a 17-digit Steam id, no older than a day. A request is dropped, never retried in a loop, when:
the Steam id belongs to a player who deleted their data (a tombstone) or already has a row; no character on this server has it; or it was asked for in the last NEGATIVE seconds and failed (a character with no base still gets a dataset, without storage; a console failure is
not the player's failure: the ask waits, and is set aside only after MAX_BLIPS passes in a row). A player is found by reading the
console's player list (GET only) and then each profile (GET /api/players/<actor id>), keeping only a keyed hash of each platform id
in memory; the console has no GET route that maps a Steam id to a character directly (see docs/HOSTED-PORTAL-DEPLOYMENT.md).

Limits per run: console reads (and a pause between them), datasets built, wall-clock seconds, requests kept in the queue, rows in the
link table. A 429 makes the console client wait as the console asks, but only for a total of --max-slow-seconds in one pass; a pass
that has used --max-seconds starts no new read, keeps its queue and ends (`run-cut err=TimeUp` or `err=SlowDown`), and the next one
goes on, first-time players first (a pass cut inside the player list keeps the queries answered so far and the next one asks the next, issue 317); a console that keeps failing makes the whole run stop and the next one wait longer. The log holds event names and counts only: never an id, a name, a path or a key.
"""
import argparse, collections, errno, hashlib, hmac, itertools, json, os, re, secrets, shutil, signal, stat, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_hosted, build_portal, console_api, hosted_pilot, hosted_spool, look_reader, make_links  # noqa: E402

try:
    import fcntl
except ImportError:  # not on Windows servers; the tests there run without the lock
    fcntl = None

STEAM_ID = hosted_spool.STEAM_ID
AGE_ARMOR = b"-----BEGIN AGE ENCRYPTED FILE-----"
KEY_SHAPE = re.compile(r"[\x21-\x7e]{1,512}")  # one run of printable characters, as console_api.load_key requires
CONFIG_KEYS = {"url", "pin", "allowHttp", "methods", "serverLabel"}
_ID = r"[0-9]{1,20}"
# The collector's action list: every console route it may GET, and the Read scope the route needs (as this repository's README and
# docs/PORTAL.md name them; Guilds, Exchange and Landsraad are named here for the key dialog and must be confirmed there). A path
# that matches none of these is refused before any request is made, so the key only ever needs Read on the scopes listed here.
ROUTES = (
    ("Players", r"/api/players/search"),
    ("Players", r"/api/players/deleted-characters"),
    ("Players", r"/api/players/%s" % _ID),
    ("Players", r"/api/players/%s/(?:currency|progression|vitals|intel|solaris-coin|processed-ice|specs|vehicles|bases|inventory|factions|crafting-recipes|building-unlocks|research-items|journey|customizations)" % _ID),
    ("Bases", r"/api/bases"),
    ("Bases", r"/api/bases/permission-candidates"),
    ("Bases", r"/api/bases/%s/(?:water|permissions|inventory)" % _ID),
    ("Bases", r"/api/bases/%s/containers/%s" % (_ID, _ID)),
    ("Vehicles", r"/api/vehicles/%s/storage" % _ID),
    ("Sietches", r"/api/sietches/dimensions"),
    ("Server", r"/api/server/status"),
    ("Guilds", r"/api/guilds"),
    ("Guilds", r"/api/guilds/%s/members" % _ID),
    ("Exchange", r"/api/exchange/(?:stats|items|market)"),
    ("Landsraad", r"/api/admin/landsraad"),
    ("Landsraad", r"/api/admin/landsraad/terms"),
    ("Landsraad", r"/api/admin/landsraad/decrees"),
)
_ROUTE_RES = tuple((scope, re.compile(pattern)) for scope, pattern in ROUTES)
SCOPES = tuple(sorted({scope for scope, _ in ROUTES}))


SERVER_WIDE_SCOPES = ("Server", "Guilds", "Exchange", "Landsraad", "Sietches")  # reads that hold nothing of one character


def server_wide(path):
    """True for a route that says something about the whole server (its status, the market, the Landsraad, guild lists, Sietch
    names, deleted characters), not about one character. A 5xx on these leaves a part out of every build alike; it is no reason to
    refuse one player's build."""
    return path == "/api/players/deleted-characters" or scope_of(path) in SERVER_WIDE_SCOPES


def scope_of(path):
    """The Read scope the route needs, or None when the path is not on the action list."""
    if not isinstance(path, str) or len(path) > 200 or ".." in path:
        return None
    for scope, pattern in _ROUTE_RES:
        if pattern.fullmatch(path):
            return scope
    return None


# One harmless GET per route class, for --check-key: (scope, path, params, id 0 or an optional route). A real console answers an
# id of 0 with 400 or 500 (seen live, 2026-12-03) and one without the deleted-characters route with 404: for those, only a 403
# counts against the key. For every other route a 404 is NOT taken as "allowed" (this repository's own client reads a 404 from the
# server status as "the key may not read it"). The sietch route is not probed: the console runs a command to answer it.
NOT_FOUND_STATUSES = (200, 400, 404, 422, 500)
PROBES = (
    ("Players", "/api/players/search", {"q": "", "page": 0, "pageSize": 1}, False),
    ("Players", "/api/players/0", None, True),
    ("Players", "/api/players/deleted-characters", None, True),
    ("Bases", "/api/bases", {"q": "", "page": 0, "pageSize": 1}, False),
    ("Bases", "/api/bases/permission-candidates", {"q": "x", "limit": 1}, False),
    ("Vehicles", "/api/vehicles/0/storage", None, True),
    ("Server", "/api/server/status", None, False),
    ("Guilds", "/api/guilds", {"q": "x"}, False),
    ("Exchange", "/api/exchange/stats", None, False),
    ("Landsraad", "/api/admin/landsraad", None, False),
)
STATE_FILE, LOCK_FILE = "collector-state.json", "collector.lock"
FILE_MODE = 0o640            # datasets and the link table: the portal's user reads them through the shared group
LIST_TTL = 480               # seconds a COMPLETE read of the console's player list is reused at least: more than a default pass (PASS_SECONDS) plus the default interval, plus LIST_SLACK
LIST_SLACK = 120             # seconds added to a pass plus the interval for the list's reuse time (a read already under way is not held to the pass's limit)
LIST_PARTIAL_TTL = 3600      # seconds a partly read list is gone on from in a later pass; a walk that began longer ago starts again from the first query
ALONE_SHARE = 0.9            # a first-time build counts as having had the pass to itself when it began with at least this share of --max-seconds left
DEFAULT_INTERVAL = 60        # seconds between passes (the command line's default)
PROFILE_TTL = 24 * 3600      # seconds a read of one player's profile is reused (a platform id does not change)
MAX_LISTED = 5000            # players read from the list at most
SEARCH_CAP = 50              # rows the console's player search answers at most (it ignores paging)
MAX_LIST_QUERIES = 300       # player searches made to build one list, at most
MAX_LIST_DEPTH = 3           # characters in the longest query tried
LIST_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
LIST_EXTRA = " _-."
PROFILE_FAIL_TTL = 900       # seconds a profile that gave no Steam id (or could not be read) is trusted (a hiccup must not hide a player for a day)
UNKNOWN = object()           # in `profiles`: the console failed on this profile every try; nothing is known (never equal to a keyed hash)
MAX_STATE_FILE = 1 << 20     # the portal's state file is never read past this
MAX_LINK_FILE = 8 << 20
SIETCH_MAP = re.compile(r"[A-Za-z0-9_.-]{1,64}")  # the one route that makes the console run a command takes only this
STALE_TMP = hosted_pilot.STALE_TMP  # seconds before a leftover temporary file of a killed process is removed
MAX_QUEUE = 200              # requests kept waiting
PASS_SECONDS = 300           # wall-clock seconds one pass may take before it stops (a read already under way is not held to it; see Reader.get)
SLOW_DOWN_SECONDS = 180      # seconds one pass may spend waiting after the console's "slow down" answers, all reads together
MAX_LIMIT_SECONDS = 86400    # the two limits above are refused past a day at the command line (an absurd value would only fail inside a pass)
SPOOL_REREADS = 3            # times the spool's work file is read again when it grew while it was being taken in (a late append)
SPOOL_SCAN = 64              # entries of the spool folder looked at when the collector looks for the file the last pass kept
SPOOL_KEEP_PASSES = 3        # passes in a row the work file is kept because the queue cannot be saved; then it is let go so new asks can be taken in
MAX_BUILD_READS = 4000       # console reads one dataset may take
MAX_DATASET = hosted_pilot.MAX_DATASET
SCOPE_WARNING = ("the key's scopes were not checked for write access; this collector sends GET requests only, and a key that "
                 "cannot write is still the aim (see --check-key)")
MAX_REFRESH_QUEUE = 50          # refresh asks of linked players kept waiting: the rest of MAX_QUEUE is for first-time players
OPEN_REQUEST_MAX_AGE = 900      # a refresh ask older than this is not worth a console read: the player has long since looked
MAX_ALIASES = 3                  # operator-confirmed earlier player ids one link row may name ("player_ids", issue 97)
OPEN_REFRESH_MIN = 300         # a dataset the portal asks to have refreshed (the player opened the page) is rebuilt only if this old
NEGATIVE = {"missing": 15 * 60, "unbuildable": 60 * 60, "refused": 24 * 3600, "retry": 15 * 60}  # seconds a failed Steam id is not tried again
MAX_BLIPS = 3                # times one player's build (or one dataset's refresh) may end the whole pass on a console failure before it is set aside
MAX_BLIP_KEYS = 2000         # blip counters kept at most
# What shows_less looks at (issue 328): the parts of a dataset that come from reads that are the same for every player (the market, the
# Landsraad, the server): there an empty list is a failed read, not something the player lost; and the lists whose rows carry keys that a
# failed read leaves out (a vehicle's cargo, a base's water), compared row by row.
SERVER_PARTS = ("/player/market", "/player/landsraad", "/server")
OPTIONAL_READS = ("/player/look",)  # parts that come from a read that is optional by design (the look database, issue 399): a new file without one never "shows less", and never holds back the refresh of the rest
ROW_LISTS = ("/player/vehicles", "/player/bases")
DATA_SIDE = ("TooLarge", "Unusable")  # why a build was refused for the player's own data; the hour's wait is for these alone, not for the console's answers


class StartError(Exception):
    """The collector must not start; the message is safe to print (it never holds a key)."""


class Unsafe(Exception):
    """This run must stop without writing anything: the portal's state file or the link table cannot be read."""


class Fatal(Exception):
    """The console refused the key: stop, so that systemd waits before the next try (the operator may be swapping the key)."""


class Transient(Exception):
    """The console did not answer well; the queue is kept and the next run waits longer."""


class Refused(Exception):
    """This one request must not be answered (a tombstone appeared, the table is full): drop it, the run goes on."""


class Budget(Exception):
    """The run's console reads are used up."""


class TimeUp(Budget):
    """The pass has used its time: the wall-clock budget (`TimeUp`), or the most it may wait after "slow down" answers (`SlowDown`). The word
    is the message and is logged as it is. A Budget in every way that matters to the callers (the pass ends, the request waits), but
    never "too large": a slow console is not the player's data, so nobody is set aside for it and no blip is counted."""


# The one word of a skipped refresh (issue 89): the log line `refresh-skipped why=<word>` names exactly one of these and nothing else.
SKIP_REASONS = ("NotListed", "ReadsRanOut", "NameMoved", "TooLarge", "ConsoleAnswer", "Unusable", "Forgotten", "Degraded", "ConsoleFailed",
                "SetAside", "TimeUp", "SlowDown", "Poorer")


class Unbuildable(Exception):
    """This player's data cannot be built now (an unusable or too large answer, a name that moved): drop the request, try later."""


# ---------------------------------------------------------------------------------------------- logging

class Log:
    """One fixed-shape line: time, event, then name=value pairs whose values are numbers or short plain words. Anything else
    in a value is replaced, so no id, name, path or key can reach it."""
    LINE = re.compile(r"[0-9T:Z-]{20} collector event=[a-z-]+( [a-z]+=[A-Za-z0-9_-]{1,40})*( \| [ -~]{1,200})?")

    def __init__(self, stream=None, clock=time.time):
        self.stream, self.clock = stream if stream is not None else sys.stderr, clock

    def emit(self, event, **fields):
        parts = []
        for name, value in fields.items():
            text = str(value)
            parts.append("%s=%s" % (name, text if re.fullmatch(r"[A-Za-z0-9_-]{1,40}", text) else "x"))
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))
        print(" ".join(["%s collector event=%s" % (stamp, event)] + parts), file=self.stream, flush=True)

    def warn(self, text):
        """One of this module's own fixed sentences (a constant, never built from data)."""
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.clock()))
        print("%s collector event=warning | %s" % (stamp, text), file=self.stream, flush=True)


# ---------------------------------------------------------------------------------------------- the key

def find_age():
    """The age program as a command list, or raise StartError. The search path never includes the current folder (Windows looks
    there first, so a program of that name left in a downloads folder would be run with the key)."""
    here = os.path.normcase(os.path.abspath(os.curdir))
    folders = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and os.path.normcase(os.path.abspath(p)) != here]
    path = shutil.which("age", path=os.pathsep.join(folders))
    if not path:
        raise StartError("the age program was not found; install age and try again (the key cannot be read without it)")
    return [path]


def child_environment():
    return {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "LANG", "LC_ALL")}


def check_age(age):
    try:
        done = subprocess.run(list(age) + ["--version"], capture_output=True, timeout=20, env=child_environment())
    except (OSError, subprocess.SubprocessError):
        raise StartError("the age program cannot be run")
    if done.returncode != 0:
        raise StartError("the age program does not answer --version; it is not usable")


def private_file(path, what, need_mode=True):
    """The path's real file, or raise StartError: it must exist and be a plain file, and (on a system with file modes) the
    identity must not be readable by group or others."""
    try:
        info = os.stat(path)
    except OSError:
        raise StartError("%s does not exist or cannot be read" % what)
    if not stat.S_ISREG(info.st_mode):
        raise StartError("%s is not a plain file" % what)
    if need_mode and os.name != "nt" and info.st_mode & 0o077:
        raise StartError("%s may be read by others: set its mode to 0400" % what)
    return os.path.realpath(path)


def decrypt_key(age, identity, encrypted):
    """The console key, decrypted through pipes (the encrypted file goes in on standard input, the key comes out on standard
    output), or raise StartError. Nothing is written anywhere and the key is not in any argument or message: the only things on the
    command line are the program, `-d` and the path of the identity. Trailing white space (a newline, a carriage return) is cut;
    anything else that is not one run of printable characters is refused without saying what it was."""
    identity_path = private_file(identity, "the age identity")
    key_path = private_file(encrypted, "the encrypted key file", need_mode=False)
    if identity_path == key_path or os.path.dirname(identity_path) == os.path.dirname(key_path):
        raise StartError("the age identity and the encrypted key must be in different folders")
    try:
        with open(key_path, "rb") as f:
            cipher = f.read(65537)
    except OSError:
        raise StartError("the encrypted key file cannot be read")
    if not cipher or len(cipher) > 65536:
        raise StartError("the encrypted key file is empty or far too large")
    try:
        done = subprocess.run(list(age) + ["-d", "-i", identity_path], input=cipher, capture_output=True, timeout=30,
                              env=child_environment())
    except (OSError, subprocess.SubprocessError):
        raise StartError("the age program could not be run to read the key")
    if done.returncode != 0:
        raise StartError("age could not decrypt the key with that identity (wrong identity, or not a file made for it)")
    try:
        key = done.stdout.decode("ascii").strip()
    except UnicodeDecodeError:
        raise StartError("the decrypted key is not plain text")
    if not KEY_SHAPE.fullmatch(key):
        raise StartError("the decrypted key is empty, too long, or holds spaces or odd characters")
    return key


# ---------------------------------------------------------------------------------------------- the console

class Reader(console_api.Console):
    """The collector's only door to the console: GET only (the parent has no other method), a path check, a pause between
    reads, a count, and a hard limit. Failures are remembered so the caller can tell the console failing from a player's data
    being unusable."""

    def __init__(self, url, key, pin=None, allow_http=False, sleep=time.sleep, pause=0.5, hard=400, monotonic=time.monotonic, seconds=None,
                 slow=None):
        super().__init__(url, key, pin, allow_http, sleep)
        self.pause, self.hard, self.used, self.failed, self.refused = pause, hard, 0, False, False
        # The pass's time limits (issue 242), None for none (--check-key and the tests that do not set them): the wall-clock instant after
        # which no read starts (checked before each read), and the seconds the "slow down" waits of the whole pass may add up to.
        self.monotonic, self.deadline, self.slow_left = monotonic, None if seconds is None else monotonic() + seconds, slow
        # How many reads failed so far, by the kind of route. A build compares `failures` (the reads of one character: profile, specs,
        # inventory, vehicles, bases, status, boxes) with the count it started at, so an earlier failure is not its own. `server_wide`
        # counts the same failures on routes that are the same for every player (status, market, Landsraad, guilds, Sietch names).
        self.failures = self.server_wide_failures = 0

    def fail(self, path):
        self.failed = True
        if server_wide(path):
            self.server_wide_failures += 1
        else:
            self.failures += 1

    def out_of_time(self):
        return self.deadline is not None and self.monotonic() >= self.deadline

    def wait(self, seconds):
        """The console asked us to slow down: wait as it asks, unless the pass has no time left for it or has waited long enough already.
        Raises TimeUp before sleeping, so a wait that cannot be afforded is not made. (A read already under way is not cut short: the limit is
        checked before each read, not inside it, and the socket's own timeout of 60 seconds applies to each step of a read, not to the read.)"""
        if self.slow_left is not None and seconds > self.slow_left:
            raise TimeUp("SlowDown")
        if self.deadline is not None and self.monotonic() + seconds >= self.deadline:
            raise TimeUp("TimeUp")
        if self.slow_left is not None:
            self.slow_left -= seconds
        super().wait(seconds)

    def get(self, path, params=None):
        if scope_of(path) is None:
            raise console_api.ConsoleError("not a path this collector reads")
        if path == "/api/sietches/dimensions":  # the console builds this answer by running a command: its argument is checked
            ok = (isinstance(params, dict) and set(params) <= {"map", "ids"} and isinstance(params.get("map"), str)
                  and SIETCH_MAP.fullmatch(params["map"]) is not None and params.get("ids", "1") == "1")
            if not ok:
                raise console_api.ConsoleError("not a path this collector reads")
        if self.used >= self.hard:
            raise Budget()
        if self.out_of_time():
            raise TimeUp("TimeUp")
        if self.used:
            self.sleep(self.pause)
            if self.out_of_time():  # the pause itself may have been the last of the time
                raise TimeUp("TimeUp")
        self.used += 1
        try:
            answer = super().get(path, params)
        except console_api.ConsoleError as e:
            self.fail(path)  # also an exhausted 429 (the parent gives up on it with this error)
            self.refused = self.refused or "refused the key" in str(e)
            raise
        if answer[0] >= 500:
            self.fail(path)  # the console itself failed: a build that reads this is not the player's data being unusable
        return answer


def noop(text):
    pass


def check_key(reader, out):
    """Ask the console, with one harmless GET per route class, whether the key may read what the collector needs. Prints one plain
    line per probe (scope, route, allowed or refused; never a body, a name or the key) through `out`; returns how many were
    not shown to be allowed (refused or unclear). A GET cannot show whether the key could write: that is checked in the console's own key dialog (docs, section 8.5)."""
    refused = 0
    for scope, path, params, missing_ok in PROBES:
        try:
            status, _ = reader.get(path, params)
        except console_api.ConsoleError as e:
            if "refused the key" in str(e):
                out("the console refused the key itself (wrong, revoked or expired): nothing more was asked")
                return refused + 1
            out("%-9s %-34s could not be asked (%s)" % (scope, path, "console error"))
            refused += 1
            continue
        if status == 200:
            word = "allowed"
        elif missing_ok and status in NOT_FOUND_STATUSES:
            word = "allowed (answered %s: the probe's id 0 or optional route does not exist; the key was not refused)" % status
        elif status == 403:
            word = "REFUSED (no Read on %s)" % scope
            refused += 1
        else:  # a 404 where one is not expected, or anything else: it does not show that the key can read this
            word = "UNCLEAR (answer %s: the route may be absent, or the key may lack Read on %s)" % (status, scope)
            refused += 1
        out("%-9s %-34s %s" % (scope, path, word))
    return refused


def plain_file(path, limit):
    """Raise OSError unless path is a plain file (not a link, pipe or folder) of at most `limit` bytes: the files the portal's
    user may replace are never opened blind (a pipe would block the collector, a huge file would fill its memory)."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise OSError("not a plain file of a sane size")


NOFOLLOW = hosted_pilot.NOFOLLOW  # 0 where the platform has none (Windows): read_plain then compares the name with what it opened


def read_plain(path, limit):
    """The bytes of the plain file at `path`, or raise OSError (FileNotFoundError when it is not there). The one stall-proof open that the
    portal uses too (hosted_pilot.open_plain, issue 234): once, without following a link or blocking on a pipe, then the open descriptor is
    checked (one name, a regular file, at most `limit` bytes) and read. The module's NOFOLLOW is passed in, so a test can pretend the platform has none."""
    return hosted_pilot.read_plain(path, limit, NOFOLLOW)


def read_plain_json(path, limit, encoding="utf-8"):
    """The JSON value in the plain file at `path` (see read_plain). Raises OSError, or ValueError for text that is not JSON or not `encoding`."""
    return json.loads(read_plain(path, limit).decode(encoding))


def sweep_leftovers(*folders, now=None):
    """Remove `.tmp-*` files that a killed process left (they hold a complete or half written dataset or table): the portal's function, so the
    two services sweep by one rule (issue 333). Returns how many went."""
    return hosted_pilot.sweep_leftovers(*folders, now=now)


# ---------------------------------------------------------------------------------------------- the collector

class ListWalk:
    """One read of the console's player list, which may take more than one pass: where it began, the rows read so far, the console's own
    total, how many queries were answered, and the queries still to ask (None until the empty query was answered). Held in memory only; its
    rows are not a list of the server's players until the walk is done (see Collector.refresh_listing)."""
    __slots__ = ("at", "seen", "total", "asked", "todo", "passes")

    def __init__(self, at):
        self.at, self.seen, self.total, self.asked, self.todo, self.passes = at, {}, None, 0, None, 0  # passes: calls of walk_list that worked on it


class Collector:
    def __init__(self, url, key, datasets, links, state, spool, workdir, pin=None, allow_http=False, label=None, clock=time.time,
                 sleep=time.sleep, log=None, pause=0.5, max_reads=400, max_builds=3, max_players=500, refresh=0,
                 console_factory=None, max_seconds=PASS_SECONDS, slow_seconds=SLOW_DOWN_SECONDS, monotonic=time.monotonic,
                 interval=DEFAULT_INTERVAL, look=None):
        self.look = look                         # tools/look_reader.Reader or None: the character's look settings from the game database
        self.look_unasked = 0                    # characters of this pass whose look read was wanted but not asked: the search row has no usable account number (issue 402)
        self.look_missed = 0                     # characters of this pass whose look read was made and gave nothing (counted from portal_player's progress line, said once at the end of the pass)
        self.look_mark = (0, 0)                  # the reader's (failures, skipped) at the start of this pass
        self.url, self.key, self.pin, self.allow_http, self.label = url, key, pin, allow_http, label
        self.datasets, self.links, self.state_path, self.spool, self.workdir = (os.path.abspath(datasets), os.path.abspath(links),
                                                                               os.path.abspath(state), os.path.abspath(spool),
                                                                               os.path.abspath(workdir))
        self.clock, self.sleep, self.log = clock, sleep, log if log is not None else Log(clock=clock)
        self.pause, self.max_reads, self.max_builds, self.max_players, self.refresh = pause, max_reads, max_builds, max_players, refresh
        self.console_factory = console_factory
        self.max_seconds, self.slow_seconds, self.monotonic = max_seconds, slow_seconds, monotonic  # a pass's wall-clock budget; its "slow down" waits
        self.pepper = secrets.token_bytes(32)  # keys the hash of each platform id held in memory; new every start
        # The player list. `listing` is only ever a COMPLETE read (every query of one walk answered), stamped with the time it completed. A walk
        # that a pass leaves before it is done waits in `list_walk` (in memory only, like the list) and is gone on from in the next pass; nothing
        # but refresh_listing reads its rows, so a half-read list is never taken for the whole one (issue 317).
        self.listing, self.listing_at = {}, 0.0  # actor id -> character name
        self.list_walk = None
        self.walk_restarted = False              # a walk was dropped for its age and began again, and none has completed since: its queries are not counted as progress
        self.list_answered = 0                   # list queries answered in this pass (the run line says it when the list is still unfinished at the end of the pass)
        self.interval = interval                 # seconds between passes (the list is reused for longer than a pass plus this)
        self.profiles = {}                       # actor id -> (keyed hash of its Steam id, None, or UNKNOWN, when read)
        self.negative = {}                       # keyed hash of a Steam id -> when it may be tried again
        self.queue, self.built = [], {}          # [{"s", "t"}], {token: {"actor", "at"}}; saved in workdir
        self.open_tried = 0                      # how many datasets the last refresh-on-open request tried to rebuild
        self.open_done = 0                       # how many datasets the last refresh-on-open request rebuilt
        self.scrubbed = False                    # the datasets an earlier version built have been cleaned of positions (once per start)
        self.dropped = set()                     # tokens a refresh forgot: never adopted again (until a restart)
        self.adopt_skip = {}                     # keyed hash of a Steam id -> when adoption may look at it again
        self.fail_streak = 0
        # console failures in a row, in memory only: ("s", hash of a Steam id) for a first build, ("t", dataset file name) for a
        # refresh, ("p", actor id) for a profile read. One player whose own reads always fail must not end every pass for ever.
        self.blips = {}
        self.pass_no = 0                         # counts run_once calls: a blip counts once per pass, however often the pass meets it
        self.unread = set()                      # actors whose profile the console could not answer in the last read_profiles
        self.profile_failed = {}                 # actor id -> the pass in which its profile read failed: not read again in that pass
        self.degraded_taken = False              # the last build_dataset left out an optional part that keeps failing (see accept_degraded)
        self.shrunk = {}                         # dataset file name -> [passes in a row its new file showed less than the old one, the pass of the last] (see shows_less); the counts are saved in workdir, so a restart does not start them again
        self.cut_key = None                      # the work in hand when the last pass ran out of time (see cut_short)
        self.sit_out = None                      # a request that was cut twice in a row: it misses the next pass, so the others and the refreshes run
        self.cuts = {}                           # hash of a Steam id -> passes in which its build, with the pass to itself, ran out of time
        self.cut_in_build = False                # the TimeUp in flight came from building a first-time player's dataset
        self.cut_in_shared = False               # the TimeUp in flight came from the work every request shares (the player list, the profiles): see run_once
        self.work_taken = 0                      # the bytes of a kept spool work file that are already in the queue in memory (see ingest)
        self.work_id = None                      # (device, inode) of that kept work file: the offset is trusted only for the same file
        self.held_kept = 0                       # passes in a row a held file stayed because the queue could not be saved or the file could not be read
        self.aside_failed = 0                    # passes in a row an unreadable held file could not be set aside (see ingest)
        self.spool_failed = False                # the spool failed in a way the operator should know in this pass (see spool_event, run_once)
        self.work_kept = 0                       # passes in a row the work file was kept because the queue could not be saved
        self.lock_fd = None
        self.load_state()

    @property
    def list_ttl(self):
        """Seconds a complete read of the player list is reused: LIST_TTL, or more when a pass (--max-seconds) plus the wait before the next
        one plus LIST_SLACK is longer, so that a pass that uses its whole budget still finds the list of the one before it fresh."""
        return max(LIST_TTL, self.max_seconds + self.interval + LIST_SLACK)

    @property
    def partial_ttl(self):
        """Seconds a partly read list is gone on from before the walk starts again from the first query."""
        return max(LIST_PARTIAL_TTL, 3 * self.list_ttl)

    # -- own state ---------------------------------------------------------------------------------------------
    def blip(self, key, optional=False):
        """Count one more PASS in which this key met a console failure, and say how many in a row there are now. `optional` is True when
        the failure was only an optional part (a tab or the status); the entry remembers whether every failure so far was of that kind."""
        entry = self.blips.get(key)
        if entry is None:
            if len(self.blips) >= MAX_BLIP_KEYS:
                self.blips.pop(next(iter(self.blips)))  # the oldest key goes, never the whole table
            entry = self.blips[key] = [0, -1, True]
        if entry[1] != self.pass_no:
            entry[0], entry[1] = entry[0] + 1, self.pass_no
        entry[2] = entry[2] and optional
        return entry[0]

    def tolerates_optional(self, key):
        """True when the next try of this key may leave out an optional part that keeps failing: it has failed MAX_BLIPS - 1 passes in a
        row, every time only on an optional part. (A first build has no earlier file to protect; a refresh takes the same try only when
        the new file is no poorer than the old one: no_poorer.)"""
        entry = self.blips.get(key)
        return entry is not None and entry[0] >= MAX_BLIPS - 1 and entry[2]

    def cut_short(self, key):
        """A pass ran out of time while the work `key` ("s" and a request's Steam id, "t" and a dataset's file name) was in hand. True when the
        previous cut was in the same work too: it is then the one that always uses the pass up, and the caller moves it behind the others,
        so that one slow player cannot keep the head of the queue for ever (issue 242). In memory only."""
        again = self.cut_key == key
        self.cut_key = None if again else key
        return again

    def cut_alone(self, request):
        """The pass ran out of time inside this first-time player's build while the build had the pass to itself: it was the first work of
        the pass and began with at least ALONE_SHARE of the pass's time left, so the list and the profiles had not used it (issue 317; a
        build that began after them is not counted, it may fit in a pass of its own; a character after the first of the same player is
        counted, the player's own earlier characters being the player's own work). After MAX_BLIPS such passes the build does not fit in --max-seconds at all: it is set aside like any build that fails
        every time, instead of being tried again from the start for ever and keeping the console busy (issue 242). True when it was set
        aside. In memory only."""
        key = self.hash_of(request["s"])
        self.cuts[key] = self.cuts.get(key, 0) + 1
        if self.cuts[key] < MAX_BLIPS:
            return False
        self.log.emit("unbuildable", err="TimeUp")
        self.drop(request["s"], "retry")
        self.blips.pop(("s", key), None)
        self.cuts.pop(key, None)
        self.sit_out = None
        self.queue = [q for q in self.queue if q is not request]
        return True

    def hash_of(self, steam_id):
        return hmac.new(self.pepper, steam_id.encode("ascii"), hashlib.sha256).hexdigest()

    def lock(self):
        """Only one collector at a time may use the work folder. Returns False when another holds it."""
        if fcntl is None:
            return True
        self.lock_fd = os.open(os.path.join(self.workdir, LOCK_FILE), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.lock_fd)
            self.lock_fd = None
            return False
        return True

    def load_state(self):
        path = os.path.join(self.workdir, STATE_FILE)
        try:
            with open(path, encoding="utf-8") as f:
                value = json.load(f)
            queue = value["queue"]
            built = value["built"]
            if value.get("v") != 1 or set(value) - {"shrunk"} != {"v", "queue", "built"} or not isinstance(queue, list) or not isinstance(built, dict):
                raise ValueError("shape")
            shrunk = value.get("shrunk", {})  # absent in a file an earlier version wrote
            if not isinstance(shrunk, dict):
                raise ValueError("shape")
            self.queue = [{"s": q["s"], "t": q["t"]} for q in queue if isinstance(q, dict) and set(q) == {"s", "t"}
                          and isinstance(q["s"], str) and STEAM_ID.fullmatch(q["s"]) and type(q["t"]) is int][:MAX_QUEUE]
            self.built = {t: {"actor": b["actor"], "at": b["at"]} for t, b in built.items()
                          if build_hosted.TOKEN_FILE.fullmatch(t) and isinstance(b, dict) and set(b) == {"actor", "at"}
                          and isinstance(b["actor"], str) and console_api.is_id(b["actor"]) and type(b["at"]) is int}
            # pass 0 is never a pass of this process (run_once counts from 1), so a saved count is always one more pass when it is met again
            self.shrunk = {t: [n, 0] for t, n in shrunk.items() if t in self.built and type(n) is int and 0 < n < MAX_BLIPS}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            self.log.emit("state-reset", err="Unreadable")  # the queue and the refresh list start empty; nothing else depends on them

    def save_state(self):
        value = {"v": 1, "queue": self.queue[:MAX_QUEUE], "built": self.built}
        if self.shrunk:
            value["shrunk"] = {t: n[0] for t, n in self.shrunk.items() if t in self.built}
        hosted_pilot.atomic_write(os.path.join(self.workdir, STATE_FILE), json.dumps(value).encode("utf-8"), 0o600)

    def save_built(self):
        """Save the state right after a dataset was published (issue 326). The files are served from the moment the link table names them;
        if the process were killed before the pass ends, they would be served and unknown to the collector, and a player with several
        characters is never adopted again (a player with one is). What is left is the window between the link table's write (inside publish)
        and this save: a kill in it still leaves served files unknown. A save that fails here is not the end of the pass: it says so in one
        line (state-not-saved why=AfterPublish) and the end of the pass saves again, and says so too (run-stopped err=StateNotSaved) if that
        fails."""
        try:
            self.save_state()
        except OSError:
            self.log.emit("state-not-saved", why="AfterPublish")

    # -- what the portal's files say ---------------------------------------------------------------------------
    def portal_state(self):
        """(revoked token names, pepper, tombstones) from the portal's own state file, read as strictly as the portal reads it.
        Raises Unsafe when it cannot be read: without it a deleted player could be built again."""
        try:
            return hosted_pilot.Pilot.read_state(self.state_path, MAX_STATE_FILE)  # one stall-proof open, at most MAX_STATE_FILE bytes (issue 234)
        except Exception:
            raise Unsafe("StateUnreadable")

    def tombstoned(self, steam_id, state):
        _, pepper, tombstones = state
        return bool(pepper and tombstones and hosted_pilot.tombstone(pepper, steam_id) in tombstones)

    def link_table(self):
        """The link table as read now: (the whole JSON object, its rows). A missing file is an empty table; a file that is there
        and is not exactly what the portal reads raises Unsafe (it is never overwritten: it may hold the operator's own rows)."""
        try:
            value = read_plain_json(self.links, MAX_LINK_FILE, "utf-8-sig")
        except FileNotFoundError:
            return {"links": []}, []
        except (OSError, ValueError, RecursionError):
            raise Unsafe("LinksUnreadable")
        rows = value.get("links") if isinstance(value, dict) else None
        if not isinstance(rows, list):
            raise Unsafe("LinksUnreadable")
        return value, rows

    @staticmethod
    def has_row(rows, steam_id):
        return any(isinstance(r, dict) and r.get("steam_id") == steam_id for r in rows)

    @staticmethod
    def players_in(rows):
        """How many different Steam ids the table already names (a row that is not understood counts as one: it holds a place)."""
        return len({r.get("steam_id") if isinstance(r, dict) and isinstance(r.get("steam_id"), str) else id(r) for r in rows})

    # -- the spool ---------------------------------------------------------------------------------------------
    def ingest(self):
        """Move the portal's spool file aside and read it. Returns (kept, refused). Lines that are not exactly what the portal
        writes are counted and dropped; the queue is bounded; a Steam id already waiting or recently failed is not added again.

        The asks are in the saved queue before the work file is moved on (issue 241): a stop, a kill or a crash after the read loses
        nothing, because the next start reads the queue (or, if the queue could not be saved, the work file that is still there). A work
        file that grew while it was being taken in (an append that was already under way when it was renamed) is read again, up to
        SPOOL_REREADS times.

        The file is then not deleted but kept for one more pass, under a held name that carries N, the bytes that are in the saved
        queue (issue 309). The next pass reads what was written after byte N and only then deletes it (held_over). An append that
        landed after the last size check of this pass, or into a file that could not be read for a moment (the portal creates it and then sets
        its mode), is therefore still taken in, unless the portal stalls for longer than a whole pass between its open and its write."""
        source, work = os.path.join(self.spool, hosted_spool.FILE), os.path.join(self.spool, hosted_spool.WORK)
        now = int(self.clock())
        self.expire_set_aside(now)
        late, late_refused = self.held_over(now)
        try:
            if not os.path.lexists(work):
                os.rename(source, work)
        except FileNotFoundError:
            pass
        except OSError:
            self.spool_event("RenameFailed")
        kept = no_room = lines_refused = 0
        keep = False  # the work file stays when the queue could not be saved: the next pass reads what came after it, not all of it again
        released = False  # ... but not for ever: see SPOOL_KEEP_PASSES
        taken = self.work_taken if self.work_taken and self.spool_id(work) == self.work_id else 0  # only the very file this process kept: its first bytes are queued
        saved = 0     # the bytes of the work file that are in the SAVED queue (taken is the bytes in the queue in memory, saved or not)
        reads = 0
        while True:
            asks, bad, size, readable = [], 0, None, True
            if os.path.lexists(work):
                size = self.spool_size(work)
                if size is not None and taken > size:
                    taken = 0  # not the file that was kept: read all of it
                try:
                    asks, bad = hosted_spool.read_asks(work, now, taken)
                except OSError:
                    self.spool_event("Unreadable")
                    asks, bad, readable = [], 1, False
            more, extra = self.take_in(asks, now)
            kept, no_room, lines_refused = kept + more, no_room + extra, lines_refused + bad
            if size is None:
                break
            taken = size if readable else taken  # its asks are in the queue now, saved or not
            try:
                self.save_state()
            except OSError:
                self.spool_event("StateNotSaved")
                keep = True
                break
            saved = taken
            reads += 1
            if reads >= SPOOL_REREADS or self.spool_size(work) in (None, size):
                break
        if keep:
            self.work_taken, self.work_kept, self.work_id = taken, self.work_kept + 1, self.spool_id(work)
            if self.work_kept >= SPOOL_KEEP_PASSES:  # the queue could not be saved for several passes: new asks must not wait for ever behind this file
                self.spool_event("StateNotSaved", why="Released")
                keep, released = False, True
        if not keep:
            self.work_taken = self.work_kept = 0
            self.work_id = None
        if os.path.lexists(work) and not keep:
            if size is None or released:  # a link, a pipe or a folder in the file's place, or a file whose asks are not in the saved queue: it goes at once
                self.discard(work)
            else:
                held = os.path.join(self.spool, hosted_spool.held_name(saved))
                try:
                    move = True
                    if os.path.lexists(held):  # a file of that name is never replaced unread (it is then in the queue, which is saved first)
                        more, extra, lost = self.take_tail(held, now)
                        kept, lines_refused = kept + more, lines_refused + extra
                        self.save_state()
                        if lost and not self.set_aside(held):
                            move = False  # the unread file could not be moved out of the way: it is not replaced
                    if move:
                        os.rename(work, held)
                        self.aside_failed = 0
                    else:
                        # the work file stays (its asks are in the saved queue; the next pass reads only what is new in it); after a few
                        # passes in a row it goes anyway, so that new asks are taken in again
                        self.aside_failed += 1
                        if self.aside_failed >= SPOOL_KEEP_PASSES:
                            self.aside_failed = 0
                            self.discard(work)
                        else:
                            self.work_taken, self.work_id = saved, self.spool_id(work)
                except OSError:
                    self.discard(work)
        return kept + late, lines_refused + no_room + late_refused

    def held_over(self, now):
        """The files the last pass kept (the held names of hosted_spool, see ingest; one, unless something else put more in the folder): read
        what was written after byte N of each into the queue, save the queue once, and only then delete the files. Returns (asks added,
        lines refused). When the queue cannot be saved the files stay and the next pass reads the same parts again (an ask already waiting is
        never added twice); after SPOOL_KEEP_PASSES such passes in a row they are let go, so that nothing piles up behind a state file that
        cannot be written.

        A file that cannot be read is not deleted with its asks (issue 327): it stays, and is tried again, for SPOOL_KEEP_PASSES passes in a
        row (the portal creates the file and then sets its mode, and a read can fail for a moment); after that it is set aside under one fixed
        name (set_aside), where the operator can look at it, and the pass goes on. Each such failure is a failing pass (spool_event).

        A file that grew while it was being read, or while the queue was being saved, is read again from where it stood before the last read
        (issue 241); the files that grew are looked at again after each save, SPOOL_REREADS reads in all. A file is deleted right after a
        save that no growth followed, so what is left is an append that lands between the last size check and the delete (from a portal
        process that opened the file more than a whole pass earlier and stalled until then), and, for a writer that never stops, whatever
        it writes after the last of the SPOOL_REREADS reads. A bad line first met in a re-read is not counted in `refused` (the overlap of
        two reads could count one twice)."""
        try:
            with os.scandir(self.spool) as entries:
                names = sorted(e.name for e in itertools.islice(entries, SPOOL_SCAN) if hosted_spool.held_offset(e.name) is not None)
        except OSError:
            return 0, 0
        if not names:
            return 0, 0
        kept = refused = 0
        paths, unread = [os.path.join(self.spool, name) for name in names], []
        looked = {path: None for path in paths}  # the size each file had when it was last read from; None: not read yet (the first read starts at byte N)
        saved = True
        for rounds in range(SPOOL_REREADS):
            new = False
            for path in paths:
                if path in unread:
                    continue
                size = self.spool_size(path)
                if looked[path] is not None and (size is None or size <= looked[path]):
                    continue  # nothing came after the last read
                more, extra, lost = self.take_tail(path, now, looked[path])
                kept, refused = kept + more, refused + extra
                if lost:
                    unread.append(path)  # a file that could not be read stays, whatever else happens
                    continue
                looked[path], new = size if size is not None else 0, True
            if rounds and not new:
                break  # nothing grew since the last save
            try:
                self.save_state()
            except OSError:
                self.spool_event("StateNotSaved")
                saved = False
                break
            if not new:
                break
        if not saved or unread:
            self.held_kept += 1
            if self.held_kept < SPOOL_KEEP_PASSES:
                if saved:  # every ask of the readable files is in the saved queue: they go; the files that could not be read are tried again
                    for path in paths:
                        if path not in unread:
                            self.discard(path)
                return kept, refused
            if not saved:
                self.spool_event("StateNotSaved", why="Released")  # their asks are in memory only, as for the work file
        self.held_kept = 0
        for path in paths:
            if path in unread:
                self.set_aside(path)
            else:
                self.discard(path)
        return kept, refused

    def take_tail(self, path, now, start=None):
        """Read a held file from byte `start` (default: the byte its name says) and put the asks into the queue (not saved here). Returns
        (added, refused, lost): lost is True when a PLAIN file could not be read, so its asks are not in the queue and the file must not be
        deleted unread (a link, a pipe or a folder in its place is not a file of ours and is never kept). A read from `start` does not count
        the bad lines it meets (see held_over)."""
        asks, refused, lost = [], 0, False
        try:
            asks, refused = hosted_spool.read_asks(path, now, hosted_spool.held_offset(os.path.basename(path)) if start is None else start)
        except OSError:
            self.spool_event("Unreadable")
            refused, lost = 1, self.spool_size(path) is not None
        if start is not None:
            refused = 0
        more, extra = self.take_in(asks, now)
        return more, refused + extra, lost

    def spool_event(self, err, **fields):
        """One `spool` log line for something that went wrong with the spool. It also makes the pass a failing one: run_once says so once, as
        `run-stopped err=SpoolFailed`, which the watcher counts like any other early stop (it speaks after several in a row)."""
        self.spool_failed = True
        self.log.emit("spool", err=err, **fields)

    def set_aside(self, path):
        """Keep a spool file that could not be read, under the one fixed name hosted_spool.UNREADABLE, so that the operator can look at it
        and the file does not hold the pass back. Only the newest such file is kept: a newer one replaces an older one (with a lasting fault
        and new asks in every pass, that is every pass), and expire_set_aside removes it when its newest line is older than a request may be.
        Anything but a plain file (a link, a pipe, a folder put in the file's place) is deleted as before. Returns False when a plain file
        could not be renamed: it stays where it is, and the pass says so."""
        if self.spool_size(path) is None:
            self.discard(path)
            return True
        try:
            os.replace(path, os.path.join(self.spool, hosted_spool.UNREADABLE))
        except OSError:
            self.spool_event("RenameFailed")
            return False
        self.spool_event("Unreadable", why="SetAside")
        return True

    def expire_set_aside(self, now):
        """Remove the set-aside file when it was last written more than hosted_spool.MAX_AGE ago (every ask in it is stale by then, and it
        holds Steam ids, so it is kept no longer than the spool's own requests are worth), or when something that is not a plain file has
        been put in its place."""
        path = os.path.join(self.spool, hosted_spool.UNREADABLE)
        try:
            info = os.lstat(path)
        except OSError:
            return
        if not stat.S_ISREG(info.st_mode) or now - info.st_mtime > hosted_spool.MAX_AGE:
            self.discard(path)

    def discard(self, path):
        """Delete a spool file of ours, or the folder put in its place (by anything that can write the spool folder)."""
        try:
            os.remove(path)
        except OSError:
            try:
                os.rmdir(path)
            except OSError:
                self.spool_event("RemoveFailed")

    @staticmethod
    def spool_id(path):
        """(device, inode) of the spool's work file, or None when it cannot be told (it is gone, or is not a plain file)."""
        try:
            info = os.lstat(path)
        except OSError:
            return None
        return (info.st_dev, info.st_ino) if stat.S_ISREG(info.st_mode) else None

    @staticmethod
    def spool_size(path):
        """The size of the spool's work file, or None when it cannot be told (it is gone, or is not a plain file)."""
        try:
            info = os.lstat(path)
        except OSError:
            return None
        return info.st_size if stat.S_ISREG(info.st_mode) else None

    def take_in(self, asks, now):
        """Put the asks into the queue. Returns (how many were added, how many were refused for want of room)."""
        refused = 0
        try:
            rows = self.link_table()[1]
        except Unsafe:
            rows = None  # the pass stops on it later; until then every ask is kept as before
        if rows is not None:  # a refresh ask nobody will act on (refreshing off, or old: the player has long since looked) never waits
            gone = [q for q in self.queue if self.has_row(rows, q["s"]) and (not self.refresh or now - q["t"] > OPEN_REQUEST_MAX_AGE)]
            self.queue = [q for q in self.queue if q not in gone]
            for q in gone:  # an end of the request like any other: its blip count goes with it
                self.blips.pop(("s", self.hash_of(q["s"])), None)
        # An ask that needs no console read to be refused (the player deleted their data since it was queued, or it is older than the spool
        # allows) does not wait in the saved queue for a long walk of the player list to end: its Steam id would sit in the state file all that time.
        try:
            state = self.portal_state()
        except Unsafe:
            state = None  # the pass stops on it later
        stale = [q for q in self.queue if now - q["t"] > hosted_spool.MAX_AGE or (state is not None and self.tombstoned(q["s"], state))]
        if stale:
            self.queue = [q for q in self.queue if q not in stale]
            for q in stale:
                key = self.hash_of(q["s"])
                self.blips.pop(("s", key), None)
                self.cuts.pop(key, None)
        latest = {}
        for sid, at in asks:  # one entry per Steam id, with the newest time it was asked
            latest[sid] = max(at, latest.get(sid, at))
        waiting = {q["s"]: q for q in self.queue}
        kept = 0
        linked_waiting = sum(1 for q in self.queue if rows is not None and self.has_row(rows, q["s"]))
        for sid, at in latest.items():
            if sid in waiting:
                waiting[sid]["t"] = max(waiting[sid]["t"], at)
                continue
            if self.negative.get(self.hash_of(sid), 0) > now:
                continue
            if rows is not None and self.has_row(rows, sid):
                if not self.refresh or now - at > OPEN_REQUEST_MAX_AGE:
                    continue
                if linked_waiting >= MAX_REFRESH_QUEUE:
                    continue
                linked_waiting += 1
            if len(self.queue) >= MAX_QUEUE:
                refused += 1
                continue
            self.queue.append({"s": sid, "t": at})
            kept += 1
        return kept, refused

    # -- finding the player ------------------------------------------------------------------------------------
    def refresh_listing(self, reader):
        """The console's player list (actor id -> character name), read through GET /api/players/search. The console answers
        at most SEARCH_CAP rows whatever the paging says, so an empty query is read first, then, while the console's own total
        says players are still missing, one query per character (and, for any query that fills the cap, that query plus one more
        character), the union kept.

        A read that takes more than one pass (the pass ran out of time, of "slow down" allowance or of reads in the middle of it) is not lost:
        the queries answered so far wait in `list_walk` and the next pass goes on with the next query (issue 317). Only a walk that has
        answered every query it means to ask becomes `listing`, stamped with the time it completed and reused for `list_ttl` seconds (more
        than a pass plus the interval). Until then `listing` is the last complete read, or empty, and this method does not return: callers
        never see a half-read list, so none can conclude from it that a player is absent. A walk older than `partial_ttl` starts again. A
        list that stays short of the console's total is logged."""
        now = self.clock()
        if self.listing and now - self.listing_at < self.list_ttl:
            return
        walk = self.list_walk
        if walk is not None and now - walk.at > self.partial_ttl:
            self.log.emit("listing-restart", listed=len(walk.seen), queries=walk.asked)
            self.walk_restarted = True  # until a walk completes, the run line does not call its queries progress (see run_once)
            walk = None  # too old to go on from: its names may have changed hands
        if walk is None:
            walk = self.list_walk = ListWalk(now)
        try:
            self.walk_list(reader, walk)
        except Budget as e:  # TimeUp is one: the pass ends, the rows read so far wait in the walk for the next one
            self.log.emit("listing-partial", listed=len(walk.seen), queries=walk.asked)
            if isinstance(e, TimeUp):
                self.cut_in_shared = True
            raise
        self.list_walk, self.walk_restarted = None, False
        self.listing, self.listing_at = walk.seen, self.clock()  # stamped when it completes, not when it began
        self.log.emit("listing", listed=len(walk.seen), total=walk.total if walk.total is not None else "unknown", queries=walk.asked)
        if walk.total is not None and len(walk.seen) < walk.total:
            self.log.emit("listing-incomplete", listed=len(walk.seen), total=walk.total)

    def walk_list(self, reader, walk):
        """Ask the queries `walk` has not asked yet. A query leaves the walk's queue only after its answer was taken in, so a read that
        fails or is cut (any exception) leaves the walk as it was, to be gone on from."""
        worked = []

        def ask(q):
            status, data = reader.get("/api/players/search", {"q": q, "page": 0, "pageSize": SEARCH_CAP})
            rows = data.get("rows") if status == 200 and isinstance(data, dict) else None
            if status in (403, 404) or not isinstance(rows, list):
                raise Transient("PlayersUnavailable")
            if q == "":
                counts = [data.get(k) for k in ("totalPlayers", "totalCount")]
                counts = [c for c in counts if isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= MAX_LISTED]
                if counts or walk.total is None:
                    walk.total = max(counts) if counts else None
            for row in rows:
                if not isinstance(row, dict) or not console_api.is_id(row.get("actor_id")) or len(str(row["actor_id"])) > 20:
                    continue
                actor = str(int(str(row["actor_id"])))
                name = row.get("character_name")
                if actor not in walk.seen and isinstance(name, str) and 0 < len(name.strip()) <= 100 and len(walk.seen) < MAX_LISTED:
                    walk.seen[actor] = name.strip()
            self.list_answered += 1
            if not worked:  # this call of walk_list has made progress: it is one more pass of the walk (a call cut before its first answer is not)
                worked.append(True)
                walk.passes += 1
            return len(rows)

        def complete():
            return walk.total is not None and len(walk.seen) >= walk.total

        if walk.todo is None:  # the empty query has not been answered yet
            first = ask("")
            walk.asked = 1
            more = first >= SEARCH_CAP or (walk.total is not None and len(walk.seen) < walk.total)
            walk.todo = collections.deque(LIST_ALPHABET if more else ())
        rechecked = False
        while True:
            while walk.todo and walk.asked < MAX_LIST_QUERIES and not complete():
                q = walk.todo[0]
                filled = ask(q) >= SEARCH_CAP
                walk.todo.popleft()
                walk.asked += 1
                if filled and len(q) < MAX_LIST_DEPTH:
                    walk.todo.extend(q + c for c in LIST_ALPHABET + LIST_EXTRA)
            # A walk that took more than one pass read its first answer, and with it the console's total, some time ago; characters made since
            # may be missing from what it read. It stopped because it reached that old total (or its last query): the console is asked its total
            # again, once, and the walk goes on when the total has grown (so a list is never called whole for want of a character it never asked for).
            # Also when it ended on its very last query. A re-ask that is cut by the clock is made again by the next call.
            if rechecked or walk.passes < 2 or walk.asked >= MAX_LIST_QUERIES:
                break
            rechecked = True
            ask("")
            walk.asked += 1

    def read_profiles(self, reader):
        """_read_profiles, and a pass that runs out of time in it is marked as cut in shared work (see cut_in_shared)."""
        try:
            return self._read_profiles(reader)
        except TimeUp:
            self.cut_in_shared = True
            raise

    def _read_profiles(self, reader):
        """Read the profile of every listed player not read yet (or read long ago), keeping only a keyed hash of its Steam id.
        Returns True when every listed player has been read, False when the run's reads ran out first."""
        now = self.clock()
        ok = failed = 0
        self.unread = set()
        for key in [k for k in self.blips if k[0] == "p" and k[1] not in self.listing]:
            del self.blips[key]  # an actor that left the listing keeps no counter
        for actor in [a for a in self.profile_failed if a not in self.listing]:
            del self.profile_failed[actor]
        for actor in self.listing:
            have = self.profiles.get(actor)
            known = have is not None and have[0] not in (None, UNKNOWN)
            if have is not None and now - have[1] < (PROFILE_TTL if known else PROFILE_FAIL_TTL):
                continue
            if self.profile_failed.get(actor) == self.pass_no:
                self.unread.add(actor)  # it failed earlier in this very pass: not asked again for every request of the pass
                continue
            if reader.used >= self.max_reads:
                return False
            before = reader.failures
            sid, why = make_links.platform_of(reader, actor)
            if reader.failures > before:
                # The console failed on this read (a 5xx), which says nothing about the player. A good entry is kept (its Steam id does
                # not change), not overwritten with "no Steam id": a refresh would otherwise find the dataset no longer theirs and
                # forget it for ever. With no entry yet the read is tried again, MAX_BLIPS times, and then recorded as UNKNOWN: still
                # not "no Steam id" (a refresh of that character's dataset waits, it does not forget), and not read again for a while.
                if known:
                    self.profiles[actor] = (have[0], now)
                    continue
                if self.blip(("p", actor)) < MAX_BLIPS:
                    self.unread.add(actor)  # not known this pass; the others are read, and the callers that need it wait
                    self.profile_failed[actor] = self.pass_no
                    continue
                self.blips.pop(("p", actor), None)
                self.profiles[actor] = (UNKNOWN, now)
                continue
            self.blips.pop(("p", actor), None)
            self.profile_failed.pop(actor, None)
            if why and why.startswith("the key may not read"):
                failed += 1
                if failed >= 5 and not ok:
                    raise Transient("ProfilesUnavailable")
            else:
                ok += 1
            self.profiles[actor] = (self.hash_of(sid) if sid else None, now)
        return True

    def actors_for(self, steam_id):
        mine = self.hash_of(steam_id)
        return [a for a in self.listing if self.profiles.get(a, (None,))[0] == mine][:hosted_pilot.MAX_PLAYER_DATASETS]

    def fallback_number(self, actor):
        """The N of "Character N", the name a character gets when its own was dropped for holding the shape of a platform id (the dataset
        builder numbers it; it was always 1, so two such characters of one player shared a name). N is the place of this character among
        the player's characters that were dropped the same way, by actor number (the same on every pass and in every order the
        console lists them in), skipping a number that a name another of the player's characters really has already reads as. A character
        whose player is not known is the only one: 1."""
        who = self.profiles.get(actor, (None,))[0]
        siblings = [a for a in self.listing if a == actor or (who is not None and who is not UNKNOWN and self.profiles.get(a, (None,))[0] == who)]
        nameless = sorted((a for a in siblings if console_api.id_shaped(self.listing[a])), key=int)
        taken = {self.listing[a].strip().casefold() for a in siblings if not console_api.id_shaped(self.listing[a])}
        number = nameless.index(actor) + 1 if actor in nameless else 1
        while ("character %d" % number) in taken:
            number += 1
        return number

    # -- building ----------------------------------------------------------------------------------------------
    def build_dataset(self, reader, actor, aliases=(), accept_degraded=False):
        """One character's hosted dataset (a dict) through the existing hosted allow-list, or raise Unbuildable. Every read is a
        GET. The character is read under the actor id the Steam id matched; the name is only a search term (every per-character read goes to
        an actor-id route or must show that same actor id), and a name that now points at someone else is refused."""
        name = self.listing[actor]
        mark = reader.failures
        self.degraded_taken = False
        # Who the viewer is was settled by the Steam id (the profile's platform id, matched in read_profiles). The name is only a search
        # term from here on: every read of this character goes to an actor-id route, and nothing is taken from a row of another actor.
        # This one check only refuses (a stale listing: the console now has this name on someone else); it never decides whose data it is.
        try:
            found = console_api._find_player(reader, name, noop, "collector")
        except console_api.ConsoleError:
            if reader.failures > mark:
                raise Transient("ConsoleFailed")  # a transport error or a 429 that never ended, on the one search
            raise Unbuildable("ConsoleAnswer")
        if found is not None and found[0] != actor:
            raise Unbuildable("NameMoved")

        def degraded(optional=False):
            # A read of this character failed on the console's side (a 5xx or an exhausted 429). The optional tabs and the status
            # answer "left out" for it, so a file built from what is left would replace a complete one with a degraded one. Checked
            # after each step so the reads that would follow are not spent. Server-wide routes are counted apart and never come here.
            if reader.failures > mark:
                if optional and accept_degraded and not reader.refused:
                    # a build that has failed this way in earlier passes (and only this way) and whose key was not refused: the player gets
                    # the dataset without the part that keeps failing. The caller says so in the log once the file is really written, and a
                    # refresh checks first that the old file shows no more than this one (no_poorer).
                    self.degraded_taken = True
                    return
                blip = Transient("Degraded")
                blip.optional = optional  # only the tabs and the status are optional; a failed base or storage read never is
                raise blip

        degraded()
        try:
            # the ids a base's owner list may name for this viewer: the controller the console ties to this character, and any the
            # operator wrote into the link row; never an id the console lists as a character of its own
            try:
                controllers = tuple(console_api.controller_ids(reader, actor))
            except console_api.ConsoleError:
                # "could not ask" is not "has no other id": rebuilding without it would replace a good dataset with one that holds no
                # storage. Skip this build; the old file stays and the next pass asks again.
                raise Transient("ConsoleFailed")
            ids = tuple(dict.fromkeys(i for i in controllers + tuple(aliases) if i != actor and i not in self.listing))
            feed = console_api.fetch(reader, name, True, None, progress=noop, player_id=actor, bases_optional=True,
                                     also_ids=ids)
            storage = build_hosted.storage_view(feed)  # before the console's tabs replace the bases (their ids are what joins boxes)
            degraded()
            tabs = console_api.portal_player(reader, name, progress=self.look_progress, actor_id=actor, look=self.look)
            status = console_api.player_status(reader, name, progress=noop, actor_id=actor)
            degraded(optional=True)
            if not feed["player"]["bases"]:
                self.log.emit("built-without-bases")  # the dataset holds no storage: the console lists no base of this id
            feed = build_portal.with_console_parts(feed, tabs)
            data = build_hosted.hosted_dataset(feed, {"label": self.label} if self.label else {}, self.fallback_number(actor), "Server 1", status,
                                               storage=storage)
        except TimeUp:
            raise  # the pass is out of time: not "too large" and not the console's failure; the pass ends and the ask waits
        except Budget:
            if reader.failures > mark:
                raise Transient("ConsoleFailed")  # reads that failed were spent again: the console, not the dataset, used them up
            raise Unbuildable("TooLarge")  # one dataset may use MAX_BUILD_READS reads; more is dropped, not retried every pass
        except console_api.ConsoleError:
            if reader.failures > mark:
                raise Transient("ConsoleFailed")
            raise Unbuildable("ConsoleAnswer")
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise Unbuildable("Unusable")
        try:
            text = json.dumps(data, indent=1, allow_nan=False).encode("utf-8")
            again = json.loads(text)
        except (ValueError, RecursionError):
            raise Unbuildable("Unusable")
        # the portal's own test of a file before it serves it, applied before the file exists
        if len(text) > MAX_DATASET or not isinstance(again, dict) or again.get("person") is not None or build_hosted.forbidden_keys(again):
            raise Unbuildable("Unusable")
        return text

    def new_token(self, revoked, rows):
        named = {r.get("dataset") for r in rows if isinstance(r, dict) and isinstance(r.get("dataset"), str)}
        for _ in range(100):
            token = secrets.token_hex(16) + ".json"
            if token not in revoked and token not in named and not os.path.lexists(os.path.join(self.datasets, token)):
                return token
        raise Unsafe("NoToken")

    def publish(self, steam_id, items):
        """Write the dataset files, then the one link table with the new rows, atomically. items: [(token, bytes, actor)].
        Just before the table is written the portal's state is read again, so a tombstone made while the data was being built
        is honoured. Any failure removes the files written here. Returns the tokens."""
        written = []
        try:
            for token, text, _ in items:
                written.append(token)  # noted first: a stop landing just after the replace must still find the file to remove
                hosted_pilot.atomic_write(os.path.join(self.datasets, token), text, FILE_MODE)
            if self.tombstoned(steam_id, self.portal_state()):
                raise Refused("refused")
            value, rows = self.link_table()
            if self.has_row(rows, steam_id):
                raise Refused("linked")
            if self.players_in(rows) >= self.max_players:
                raise Refused("full")
            rows = rows + [{"steam_id": steam_id, "dataset": token, "status": "active", "note": "made by tools/hosted_collector.py"}
                           for token, _, _ in items]
            value = dict(value, links=rows)
            hosted_pilot.atomic_write(self.links, json.dumps(value, indent=1).encode("utf-8"), FILE_MODE)
        except BaseException:
            # A file the link table now names stays, whatever stopped this (issue 241): a stop signal arrives as KeyboardInterrupt and may
            # land just after the table's replace (in its folder sync, or on the way back here), when the row is already served. The
            # table is read again for the truth; if it cannot be read, no row can be served, and every file written here goes.
            try:
                kept = {r.get("dataset") for r in self.link_table()[1] if isinstance(r, dict)}
            except Exception:
                kept = set()
            for token in written:
                if token in kept:
                    continue
                try:
                    os.remove(os.path.join(self.datasets, token))
                except OSError:
                    pass
            raise
        return written

    # -- one request -------------------------------------------------------------------------------------------
    def drop(self, steam_id, why):
        self.negative[self.hash_of(steam_id)] = self.clock() + NEGATIVE.get(why, NEGATIVE["unbuildable"])
        return why

    def handle(self, request, reader, room=None):
        """What became of one request: "built", "wait" (kept in the queue), or the reason it was dropped. A console failure (Transient)
        leaves the player's blip count as it is; every other end of the request, whatever the word, clears it."""
        result = self.answer(request, reader, room)
        if result != "wait" and isinstance(request.get("s"), str):
            self.blips.pop(("s", self.hash_of(request["s"])), None)
            self.cuts.pop(self.hash_of(request["s"]), None)
        return result

    def answer(self, request, reader, room=None):
        sid, now = request["s"], self.clock()
        if STEAM_ID.fullmatch(sid) is None or now - request["t"] > hosted_spool.MAX_AGE:
            return "stale"
        if self.negative.get(self.hash_of(sid), 0) > now:
            return "recent"
        state = self.portal_state()
        if self.tombstoned(sid, state):
            return self.drop(sid, "refused")
        _, rows = self.link_table()
        if self.has_row(rows, sid):
            if not self.refresh or now - request["t"] > OPEN_REQUEST_MAX_AGE:
                return "linked"  # refreshing is off (--refresh-hours 0), or the ask is old: the request is simply answered
            return self.refresh_for_open(sid, rows, reader, self.max_builds if room is None else room)
        if self.players_in(rows) >= self.max_players:
            return "full"
        reader.hard = self.max_reads
        self.refresh_listing(reader)
        if not self.read_profiles(reader) or self.unread:
            return "wait"  # a profile the console could not answer may be this player's: not known yet
        actors = self.actors_for(sid)
        if not actors:
            return self.drop(sid, "missing")
        items, reasons, degraded = [], [], 0
        # Did the build have (nearly) the whole pass to itself? Measured in time, once, before the first character: the list or a profile read again
        # before it (one cheap re-read of a profile that gave no Steam id, every PROFILE_FAIL_TTL) must not clear the blame, and a second character
        # that is cut is cut after the first one's reads, which are this player's own work (issue 317).
        alone = reader.deadline is None or reader.deadline - reader.monotonic() >= ALONE_SHARE * self.max_seconds
        for actor in actors:
            reader.hard = reader.used + MAX_BUILD_READS
            try:
                text = self.build_dataset(reader, actor, accept_degraded=self.tolerates_optional(("s", self.hash_of(sid))))
                degraded += self.degraded_taken
            except TimeUp:
                self.cut_in_build = alone  # a cut after the list or the profiles had used the pass says nothing about whether the build fits: see run_once
                raise
            except Unbuildable as e:
                self.log.emit("unbuildable", err=str(e))
                reasons.append(str(e))
                continue
            except Transient as e:
                # The console failed on this player's reads. The pass ends and the ask waits, but only MAX_BLIPS times in a row: a
                # route that always fails for this one player must not hold the head of the queue and end every pass for ever.
                if (str(e) not in ("Degraded", "ConsoleFailed") or reader.refused
                        or self.blip(("s", self.hash_of(sid)), getattr(e, "optional", False)) < MAX_BLIPS):
                    raise  # a refused key is never "set aside": the pass ends and run_once stops the collector
                self.log.emit("unbuildable", err=str(e))
                return self.drop(sid, "retry")
            items.append((self.new_token(state[0], rows + [{"dataset": t} for t, _, _ in items]), text, actor))
        if not items:
            # the hour is for a player whose own data cannot be built; an answer of the console's own (odd, or a stale listing) is tried again soon
            return self.drop(sid, "unbuildable" if any(r in DATA_SIDE for r in reasons) else "retry")
        try:
            tokens = self.publish(sid, items)
        except Refused as e:
            return self.drop(sid, str(e)) if str(e) == "refused" else str(e)
        self.blips.pop(("s", self.hash_of(sid)), None)
        for token in tokens:
            self.built[token] = {"actor": next(a for t, _, a in items if t == token), "at": int(now)}
        self.save_built()  # the files are served from here on: a stop or a kill before the pass ends must not leave them unknown (issue 326)
        for _ in range(degraded):  # said only now: the file is written, every check passed
            self.log.emit("built-degraded")
        return "built"

    # -- refreshing --------------------------------------------------------------------------------------------
    @staticmethod
    def sound_row(rows, token, sid, single=False):
        """True when the portal itself would serve this row: it is the ONLY row naming the token, it is active, and no other row of
        the same Steam id is anything but active (such an id is frozen: the operator has not settled whose dataset is whose). With
        single, the Steam id also has no other row at all. Rows with a malformed token or status count as non-active."""
        named = [r for r in rows if isinstance(r, dict) and r.get("dataset") == token]
        mine = [r for r in rows if isinstance(r, dict) and r.get("steam_id") == sid]
        if len(named) != 1 or named[0].get("steam_id") != sid or named[0].get("status", "active") != "active":
            return False
        for r in mine:
            other = r.get("dataset")
            if r.get("status", "active") != "active" or not (isinstance(other, str) and build_hosted.TOKEN_FILE.fullmatch(other)):
                return False
            # the portal freezes a player when ANY dataset they claim is claimed by someone else too
            if any(isinstance(x, dict) and x.get("dataset") == other and x is not r for x in rows):
                return False
        return len(mine) == 1 or not single

    def refresh_for_open(self, sid, rows, reader, room):
        """A linked player opened the page and the portal asked for fresh data (issue 71). Rebuild that player's datasets the
        collector knows (built or adopted), each only if it is at least OPEN_REFRESH_MIN old, so one player cannot make the console
        be read more often than that. Every attempt counts against the pass's build room (room), whether it succeeds or not, and the
        reads stop at max_reads: what does not fit waits for the next ask. Every refresh keeps all of refresh_one's checks.
        open_tried and open_done say how many were tried and how many were rebuilt (set as it goes, so a pass that stops partway still
        counts them). Returns "refreshed" when at least one was rebuilt, "linked" otherwise (the request is simply answered)."""
        now, self.open_tried, self.open_done = self.clock(), 0, 0
        tokens = [t for t in dict.fromkeys(r["dataset"] for r in rows if isinstance(r, dict) and r.get("steam_id") == sid
                                           and r.get("dataset") in self.built)]
        for token in tokens[:hosted_pilot.MAX_PLAYER_DATASETS]:
            if self.open_tried >= room or reader.used >= self.max_reads:
                break
            if token not in self.built or now - self.built[token]["at"] < OPEN_REFRESH_MIN:
                continue
            self.open_tried += 1
            try:
                ok = self.refresh_one(token, reader)
            except (Budget, Unsafe, Transient, console_api.ConsoleError, OSError):
                raise  # the pass ends; what was rebuilt so far is already counted
            except Unbuildable as e:
                self.skipped(str(e))
                self.built[token]["at"] = int(now)
                continue
            except Exception:  # anything unforeseen in one dataset: that dataset waits another interval, the others go on
                self.log.emit("unbuildable", err="Unexpected")
                self.built[token]["at"] = int(now)
                continue
            if ok is None:
                self.built[token]["at"] = int(now)  # not known right now: try again after another interval
            elif ok:
                self.built[token]["at"] = int(now)
                self.open_done += 1
            else:
                self.forget(token)
        return "refreshed" if self.open_done else "linked"

    def adopt(self, reader):
        """Put into the refresh list the datasets the collector did not build itself (the operator's hand-made first dataset, or one
        built before a state reset). Only a player whose link table holds exactly ONE row in all, active, naming a dataset file that
        exists, is not revoked or tombstoned and is named by no other row, and whose Steam id matches exactly ONE character on the
        console: with several rows, a frozen id or several characters it cannot tell which dataset is which, so those are left alone,
        and are not looked at again for a while (so they cost no console reads every pass). A token a refresh forgot is never adopted
        again. The dataset's age is its file's age, so an old file is refreshed at once. The refresh runs every check again
        (refresh_one). Returns how many were adopted."""
        state = self.portal_state()
        _, rows = self.link_table()
        now = self.clock()
        self.adopt_skip = {h: t for h, t in self.adopt_skip.items() if t > now}
        todo = {}
        for r in rows:
            sid, token = (r.get("steam_id"), r.get("dataset")) if isinstance(r, dict) else (None, None)
            if not (isinstance(sid, str) and STEAM_ID.fullmatch(sid) and isinstance(token, str) and build_hosted.TOKEN_FILE.fullmatch(token)):
                continue
            if (token in self.built or token in self.dropped or token in state[0] or self.tombstoned(sid, state)
                    or self.hash_of(sid) in self.adopt_skip or not os.path.isfile(os.path.join(self.datasets, token))):
                continue
            if not self.sound_row(rows, token, sid, single=True):
                if self.sound_row(rows, token, sid):  # sound, but the Steam id has several rows (a player with several characters): which dataset is which cannot be told
                    self.adopt_skip[self.hash_of(sid)] = now + max(self.refresh, 3600)
                    self.log.emit("adopt-skipped", why="SeveralRows")  # at most once per wait: these datasets are not refreshed until the collector builds them again
                continue
            todo[sid] = token
        if not todo:
            return 0
        reader.hard = self.max_reads
        self.refresh_listing(reader)
        if not self.read_profiles(reader) or self.unread:
            return 0  # the reads ran out, or a profile could not be read: the next pass tries again
        adopted, wait = 0, now + max(self.refresh, 3600)
        for sid, token in todo.items():
            actors = self.actors_for(sid)
            if len(actors) != 1:
                self.adopt_skip[self.hash_of(sid)] = wait  # no or several characters: not looked at again for a while
                self.log.emit("adopt-skipped", why="NoCharacter" if not actors else "SeveralCharacters")  # said again at most once per wait: this dataset is not refreshed
                continue
            try:
                at = min(int(os.stat(os.path.join(self.datasets, token)).st_mtime), int(now))
            except OSError:
                continue
            self.built[token] = {"actor": actors[0], "at": at}
            adopted += 1
        return adopted

    def skipped(self, why):
        """The one log line of a refresh that gave up: a word from SKIP_REASONS (any other word is logged as Unusable), no data."""
        self.log.emit("refresh-skipped", why=why if why in SKIP_REASONS else "Unusable")

    def forget(self, token):
        """Drop a dataset from the refresh list for good (until a restart): the portal's files no longer support it."""
        self.skipped("Forgotten")
        self.blips.pop(("t", token), None)
        self.shrunk.pop(token, None)
        self.built.pop(token, None)
        self.dropped.add(token)

    def aliases_for(self, row, actor):
        """The player ids the operator wrote into this link row as "player_ids" (up to MAX_ALIASES digit strings): the same person's
        id from before a character was replaced (issue 97). An id is ignored when it is the actor itself, or when the console lists
        it as a current character (then it is somebody's own id, not an old one). Bases owned by such an id are read for this
        viewer only, and only through this operator-written row."""
        ids = row.get("player_ids") if isinstance(row, dict) else None
        if not isinstance(ids, list):
            return ()
        out = []
        for value in ids[:MAX_ALIASES]:
            if isinstance(value, str) and console_api.is_id(value) and len(value) <= 12:
                number = str(int(value))  # compare the way the listing's keys are written ("0102" is 102)
                if number != actor and number not in self.listing:
                    out.append(number)
        return tuple(out)

    def refresh_one(self, token, reader):
        """_refresh_one, and the dataset's blip count is cleared on every end but a console failure that ends the pass (Transient)."""
        try:
            result = self._refresh_one(token, reader)
        except TimeUp as e:
            self.skipped(str(e))  # one line for a refresh that gave up, whichever read the clock ran out in; no failure count moves
            raise
        except Transient:
            raise
        except BaseException:
            self.blips.pop(("t", token), None)
            raise
        self.blips.pop(("t", token), None)
        return result

    def _refresh_one(self, token, reader):
        """Build one existing dataset again under the same file name. Skips (and forgets) anything the portal's files no longer
        support: a revoked name, a vanished row or file, a Steam id with a tombstone, a character that now belongs to someone else."""
        state = self.portal_state()
        _, rows = self.link_table()
        row = next((r for r in rows if isinstance(r, dict) and r.get("dataset") == token), None)
        sid = row.get("steam_id") if row else None
        path = os.path.join(self.datasets, token)
        if (token in state[0] or not isinstance(sid, str) or STEAM_ID.fullmatch(sid) is None or self.tombstoned(sid, state)
                or not self.sound_row(rows, token, sid) or not os.path.isfile(path)):
            return False
        actor = self.built[token]["actor"]
        reader.hard = self.max_reads
        try:
            self.refresh_listing(reader)
        except TimeUp:
            raise  # logged once, by refresh_one
        except Budget:
            self.skipped("ReadsRanOut")  # the pass still ends (the callers let Budget through); the line says why nothing was rebuilt
            raise
        if actor not in self.listing:
            self.skipped("NotListed")  # a short listing, or a character the console no longer lists
            return None  # not known now: not a reason to forget it, try again later
        if not self.read_profiles(reader):
            self.skipped("ReadsRanOut")
            return None
        if actor in self.unread or self.profiles.get(actor, (None,))[0] is UNKNOWN:
            # this dataset's own character could not be confirmed now (a profile the console failed on, now or on every try since a
            # restart): not known is not "someone else's". The file stays; it is asked again after another interval.
            self.skipped("ConsoleFailed")
            return None
        if self.profiles.get(actor, (None,))[0] != self.hash_of(sid):
            return False
        reader.hard = reader.used + MAX_BUILD_READS
        try:
            text = self.build_dataset(reader, actor, self.aliases_for(row, actor),
                                      accept_degraded=self.tolerates_optional(("t", token)))
        except Transient as e:
            if str(e) not in ("Degraded", "ConsoleFailed") or reader.refused:
                raise
            count = self.blip(("t", token), getattr(e, "optional", False))
            if count < MAX_BLIPS:
                self.skipped(str(e))  # the old, complete file stays
                raise  # the pass ends and the next one tries again
            # the same dataset failed MAX_BLIPS passes in a row: the old file stays, the dataset waits another interval, the pass goes
            # on. A failure of optional parts only has its own word, so the operator can find these players.
            self.skipped("SetAside" if self.blips[("t", token)][2] else str(e))
            return None
        if self.degraded_taken and not self.no_poorer(text, path):
            # the third try of an optional part that keeps failing, but the old file shows something this one has not: it stays
            self.skipped("SetAside")
            return None
        poorer = self.shows_less(text, path)  # also for the third try of a failing optional part: its own check (no_poorer) does not see a failed read that is the same for every player
        if poorer:
            # Every refresh is compared with the file it would replace (issue 328), not only after a counted console failure: an optional
            # read the console answers with a refusal or "not available", or a failed read that is the same for every player (the market, the
            # Landsraad), leaves a part out without any failure being counted. The old file stays and the pass goes on; after MAX_BLIPS passes
            # in a row the new file is taken, as the degraded path does (the part may really be gone).
            seen = self.shrunk.get(token)
            count = (seen[0] if seen else 0) + (0 if seen and seen[1] == self.pass_no else 1)
            self.shrunk[token] = [count, self.pass_no]
            if count < MAX_BLIPS:
                self.skipped("Poorer")  # the old, complete file stays
                return None
        else:
            self.shrunk.pop(token, None)
        state = self.portal_state()  # again, just before the file is replaced
        _, rows = self.link_table()  # and the link table: the build may have taken a long time
        if token in state[0] or self.tombstoned(sid, state) or not self.sound_row(rows, token, sid) or not os.path.isfile(path):
            return False
        taken = self.degraded_taken
        hosted_pilot.atomic_write(path, text, FILE_MODE)
        self.shrunk.pop(token, None)
        if taken:
            self.log.emit("built-degraded")  # said once the file is written
        if poorer:
            self.log.emit("built-poorer")  # likewise: the third pass in a row, the file is replaced by one that shows less
        return True

    @staticmethod
    def shown_keys(data):
        """What a dataset shows of the optional parts, as a set: the keys of its player section, of the overview and of the status
        numbers, and for every list section (vehicles, bases, ...) how many rows carry each key, as (section, key, n) for n below that
        count, so a subset test also fails when fewer rows show a key (a vehicle's cargo or a base's water that failed inside a section
        that is still there). None when the dataset has no player section."""
        player = data.get("player") if isinstance(data, dict) else None
        if not isinstance(player, dict):
            return None
        keys = {("player", k) for k in player if "/player/" + k not in OPTIONAL_READS}
        for section, rows in player.items():
            if isinstance(rows, list):
                held = collections.Counter(k for row in rows if isinstance(row, dict) for k in row)
                keys |= {(section, k, n) for k, count in held.items() for n in range(count)}
        for part in ("overview", "console"):
            if isinstance(player.get(part), dict):
                keys |= {(part, k) for k in player[part]}
        return keys

    def no_poorer(self, text, path):
        """True when the dataset `text` shows at least everything the file at `path` shows (compared by the keys of shown_keys), so
        replacing the file with it loses no part. False for a file that cannot be read as a dataset."""
        try:
            old = self.shown_keys(read_plain_json(path, MAX_DATASET))
            new = self.shown_keys(json.loads(text))
        except (OSError, ValueError, RecursionError):
            return False
        return old is not None and new is not None and old <= new

    @staticmethod
    def outline(data):
        """(paths, rows, row_keys) of a dataset, for shows_less. paths: every key path in it, as "/player/overview/guild", with "[]" for a
        list's rows ("/player/vehicles[]/fuel_percent"; a list that has rows adds its own "[]" path). rows: for every list path, how many rows
        there are in all (the rows of a list inside a list are added up). row_keys: for the lists of ROW_LISTS, how many rows carry each key."""
        paths, rows, row_keys = set(), collections.Counter(), collections.Counter()

        def walk(value, path):
            if isinstance(value, dict):
                for key, inner in value.items():
                    paths.add(path + "/" + key)
                    walk(inner, path + "/" + key)
            elif isinstance(value, list):
                rows[path] += len(value)
                if value:
                    paths.add(path + "[]")
                for row in value:
                    if path in ROW_LISTS and isinstance(row, dict):
                        row_keys.update((path, key) for key in row)
                    walk(row, path + "[]")

        walk(data, "")
        return paths, rows, row_keys

    def look_progress(self, text):
        """The progress hook of the tab reads: every line is dropped except the one that says a look read gave nothing, which is only counted
        (issue 399: the hook was a no-op, so a look that was left out left no trace). Never a name, id or number goes anywhere from here."""
        if text == console_api.LOOK_LEFT_OUT:
            self.look_missed += 1
        elif text == console_api.LOOK_NO_ACCOUNT:
            self.look_unasked += 1

    def look_report(self):
        """One fixed-shape line at the end of a pass when the look reads of the pass lost anything: how many gave nothing, how many failed
        (also one character that fails every time among players that read fine), how many were not asked while the reader rested. Nothing
        is logged for a pass without a look reader or with nothing lost."""
        look = self.look
        if look is None:
            return
        failed, rested = look.failures - self.look_mark[0], look.skipped - self.look_mark[1]
        if self.look_missed or self.look_unasked or failed or rested:
            self.log.emit("look-read", missed=self.look_missed, failed=failed, rested=rested, unasked=self.look_unasked)

    def shows_less(self, text, path):
        """True when the dataset `text` shows less than the dataset file at `path`, which it is about to replace: a key path the file has and
        the text has not, or fewer rows of a vehicle or a base that carry a key. Not counted: what a list that has fewer rows than before
        no longer holds (a vehicle sold, an item used up, are the player's own changes), except in the parts that come from reads that are
        the same for every player (SERVER_PARTS), where an empty list is a failed read. False for a file that cannot be read as a dataset: a
        placeholder or a damaged file is replaced at once."""
        try:
            old = read_plain_json(path, MAX_DATASET)
            new = json.loads(text)
            if not isinstance(old, dict) or not isinstance(old.get("player"), dict):
                return False
            old_paths, old_rows, old_keys = self.outline(old)
            new_paths, new_rows, new_keys = self.outline(new)
        except (OSError, ValueError, RecursionError):
            return False
        for lost in old_paths - new_paths:
            if any(lost == part or lost.startswith((part + "/", part + "[")) for part in OPTIONAL_READS):
                continue  # the look read is optional: its absence (the database down or resting, the reader refusing) never holds back anything else
            if any(lost == part or lost.startswith((part + "/", part + "[")) for part in SERVER_PARTS):
                return True
            lists = [lost[:i] for i in range(len(lost)) if lost.startswith("[]", i)]  # the lists the key sits in (each is a path)
            if lists and lists[0] not in ROW_LISTS:
                continue  # a key that no row of some other list carries any more: rows differ from one refresh to the next (an item swapped), the list is not less
            if not any(new_rows[l] < old_rows[l] for l in lists):
                return True
        for (section, key), count in old_keys.items():
            if new_keys[(section, key)] < count - max(0, old_rows[section] - new_rows[section]):
                return True
        return False

    def scrub_allowed(self, name, path, raising=False):
        """True when the scrub may write the dataset `name` at `path` NOW (issue 357): the portal's state and the link table are read again for
        every write, never once for the whole loop, because the portal removes a dataset when a player deletes their data and an atomic write
        puts back a file that is no longer there. The name must not be revoked, must still be in a link row whose Steam id has no tombstone, and
        the file must still be a plain file. Anything else, and a file that cannot be looked at says no (a file that is not written is never a leak); a state file or link table that cannot be read raises Unsafe, as it always did here.
        With raising, a no is a Refused (the check hook of the atomic write)."""
        try:
            state = self.portal_state()
            _, rows = self.link_table()
            row = next((r for r in rows if isinstance(r, dict) and r.get("dataset") == name), None)
            sid = row.get("steam_id") if row else None
            if (name in state[0] or not isinstance(sid, str) or STEAM_ID.fullmatch(sid) is None or self.tombstoned(sid, state)):
                raise Refused("refused")
            plain_file(path, MAX_DATASET)  # last, so a file removed after the state was read is seen
        except Unsafe:
            if raising:
                raise Refused("refused")
            raise  # as before: a state or table that cannot be read stops the scrub, and it is tried again in the next pass
        except (OSError, Refused):
            if raising:
                raise Refused("refused")
            return False
        return True

    def scrub_old_datasets(self):
        """Take the positions out of the datasets an earlier version of this collector built (they carry x and y and `mapEnabled: true`), in
        place and without the console. The portal's server refuses a dataset that holds a position key (the lock behind the allow-list),
        and opening the page cannot repair that: the collector would only rebuild it on the refresh schedule. So at the first pass after a
        start every dataset file is read once, cleaned with build_hosted.scrub_positions and written back atomically, under the same name
        and mode, and only if the cleaned file passes the whole forbidden-key check; any other file is left as it is. Returns how many were
        rewritten; one fixed log line says how many (never a name)."""
        done = 0
        try:
            names = sorted(os.listdir(self.datasets))
        except OSError:
            return 0  # no folder yet: nothing to clean
        for name in names:
            if not build_hosted.TOKEN_FILE.fullmatch(name):
                continue
            path = os.path.join(self.datasets, name)
            try:
                data = read_plain_json(path, MAX_DATASET)
                clean, removed = build_hosted.scrub_positions(data) if isinstance(data, dict) else (None, 0)
            except (OSError, ValueError, RecursionError):
                continue
            if not removed or clean.get("person") is not None or build_hosted.forbidden_keys(clean):
                continue  # nothing to take out, or not clean for another reason: left as it is (the server's check decides)
            try:
                text = json.dumps(clean, indent=1, allow_nan=False).encode("utf-8")
            except (ValueError, RecursionError):
                continue
            if len(text) > MAX_DATASET or not self.scrub_allowed(name, path):
                continue
            try:
                # checked again inside the write, just before the rename: the portal may delete the dataset while the temporary file is made
                hosted_pilot.atomic_write(path, text, FILE_MODE, check=lambda: self.scrub_allowed(name, path, raising=True))
            except (OSError, Refused):
                continue  # gone, replaced or no longer ours to write: nothing was put in its place (atomic_write removes its temporary file)
            done += 1
        if done:
            self.log.emit("scrubbed", count=done)
        return done

    def sweep_temporary_files(self):
        """Remove the temporary files that a killed write left in every folder the collector shares or writes (issue 333): the datasets, the link
        table's folder, the spool, the portal's state folder (where the collector can only read: a file it cannot remove is skipped) and its own work
        folder. At the start and at the start of every pass; the portal does the same on its timer. Returns how many went."""
        return sweep_leftovers(self.datasets, os.path.dirname(self.links), self.spool, os.path.dirname(self.state_path), self.workdir, now=self.clock())

    # -- a run -------------------------------------------------------------------------------------------------
    def make_reader(self):
        if self.console_factory is not None:
            return self.console_factory()
        return Reader(self.url, self.key, self.pin, self.allow_http, self.sleep, self.pause, self.max_reads, self.monotonic, self.max_seconds,
                      self.slow_seconds)

    def run_once(self):
        """One pass: take in the spool, handle waiting requests up to the build cap, then refresh old datasets up to what is left.
        Returns a dict of counts. Raises Fatal when the console refuses the key; every other trouble ends the pass quietly and the
        next pass waits longer."""
        counts = {"kept": 0, "refused": 0, "built": 0, "dropped": 0, "waiting": 0, "refreshed": 0, "adopted": 0, "listed": 0}
        self.look_missed = self.look_unasked = 0
        self.look_mark = (self.look.failures, self.look.skipped) if self.look is not None else (0, 0)
        self.sweep_temporary_files()  # first, every pass (issue 333): a leftover of a killed write must not outlive a player's deletion, whatever the rest of the pass does
        self.pass_no += 1
        self.list_answered = 0
        now = self.clock()
        self.negative = {h: t for h, t in self.negative.items() if t > now}  # a remembered failure is forgotten when it expires
        self.spool_failed = False
        kept, refused = self.ingest()
        counts["kept"], counts["refused"] = kept, refused
        if self.spool_failed:  # a spool file that cannot be read, renamed or removed, or a queue that cannot be saved: a failing pass for the watcher, though the pass goes on (it does not wait longer: builds do not depend on the spool)
            self.log.emit("run-stopped", err="SpoolFailed")
        reader = None
        try:
            if not self.scrubbed:  # first thing after a start: no console is needed, and the server refuses a dataset that still holds a position
                self.scrub_old_datasets()
                self.scrubbed = True
            reader = self.make_reader()
            builds = 0
            if self.refresh:  # first, so a request from a player whose dataset was made by hand finds it in the refresh list
                counts["adopted"] = self.adopt(reader)
            queue = list(self.queue)
            if queue:  # first-time players before refresh asks of players who already have data: a new player is never starved
                _, link_rows = self.link_table()
                queue.sort(key=lambda r: self.has_row(link_rows, r["s"]))
            sits_out, self.sit_out = self.sit_out, None  # cut twice in a row last time: it misses this pass, so the rest and the refreshes run
            tried = 0
            for request in queue:  # a request leaves the queue the moment it is answered or dropped
                if builds >= self.max_builds or reader.used >= self.max_reads:
                    break
                if reader.out_of_time():
                    raise TimeUp("TimeUp")  # the rest waits in the queue (saved below) for the next pass
                if request["s"] == sits_out:
                    continue
                self.open_tried = self.open_done = 0
                self.cut_in_build = self.cut_in_shared = False
                alone, tried = tried == 0, tried + 1  # the first work of the pass has the whole pass to itself
                try:
                    result = self.handle(request, reader, self.max_builds - builds)
                except TimeUp:
                    if self.cut_in_build and alone and self.cut_alone(request):  # a build that had the whole pass and did not fit in it
                        counts["dropped"] += 1  # after MAX_BLIPS of them: set aside
                        self.log.emit("dropped", why="retry")
                    if self.cut_in_shared:
                        self.cut_key = None  # the list or the profiles ran out the clock, not this request: they go on in the next pass, nobody sits out
                    elif self.cut_short(("s", request["s"])) and request in self.queue:
                        self.sit_out = request["s"]  # the second pass in a row it was cut in: behind the others, and it misses the next pass
                        self.queue = [q for q in self.queue if q is not request] + [request]  # one assignment: a stop signal cannot lose it
                    raise
                except (Budget, Unsafe, Transient, console_api.ConsoleError, OSError):
                    raise  # the pass ends (below); the request waits
                except Exception:  # anything unforeseen in one request: that request is dropped and not tried again for a while
                    result = self.drop(request["s"], "unbuildable")
                    self.blips.pop(("s", self.hash_of(request["s"])), None)  # an end of the request like any other: its counter goes
                    self.log.emit("unbuildable", err="Unexpected")
                finally:  # a refresh-on-open request spent builds and rebuilt datasets even when the pass stops partway
                    builds += self.open_tried
                    counts["refreshed"] += self.open_done
                if result == "wait":
                    continue
                self.queue.remove(request)
                if result == "built":
                    builds += 1
                    counts["built"] += 1
                elif result == "refreshed" or (result == "linked" and self.open_tried):
                    pass  # counted above (a refresh that was tried and failed is not a dropped request either)
                else:
                    counts["dropped"] += 1
                    self.log.emit("dropped", why=result)
            if self.refresh:
                due = sorted((b["at"], t) for t, b in self.built.items() if self.clock() - b["at"] >= self.refresh)
                for _, token in due:
                    if builds >= self.max_builds or reader.used >= self.max_reads:
                        break
                    if reader.out_of_time():
                        raise TimeUp("TimeUp")  # the rest is due again at the next pass
                    builds += 1
                    self.cut_in_shared = False
                    try:
                        ok = self.refresh_one(token, reader)
                    except TimeUp:
                        if self.cut_in_shared:
                            self.cut_key = None  # the list or the profiles ran out the clock, not this dataset: it keeps its turn
                        elif self.cut_short(("t", token)) and token in self.built:
                            self.built[token]["at"] = int(self.clock())  # cut in twice in a row: it waits another interval, the others go first
                        raise
                    except Unbuildable as e:
                        self.skipped(str(e))
                        self.built[token]["at"] = int(self.clock())  # the old file stays; try again after another interval
                        continue
                    if ok is None:
                        self.built[token]["at"] = int(self.clock())  # try again after another interval
                    elif ok:
                        self.built[token]["at"] = int(self.clock())
                        counts["refreshed"] += 1
                    else:
                        self.forget(token)  # the portal's files no longer support it; never tried again
            self.fail_streak = 0
            self.cut_key = None  # a pass that ended whole: the next cut is a first cut again
        except TimeUp as e:
            # the pass used its time (or its share of "slow down" waits): what is waiting stays queued and saved, nobody is set aside for
            # the clock alone, and the next pass comes at the normal interval (fail_streak is not touched: a slow console is no reason to
            # wait longer to look again). Its own event, not run-stopped: a backlog is no failure and the FLAG watcher counts run-stopped.
            self.log.emit("run-cut", err=str(e))
        except Budget:
            pass
        except Unsafe as e:
            self.log.emit("run-stopped", err=str(e))
            self.fail_streak += 1
        except Transient as e:
            if reader is not None and reader.refused:
                raise Fatal()  # a Degraded or ConsoleFailed that was in fact the console refusing the key
            self.log.emit("run-stopped", err=str(e))
            self.fail_streak += 1
        except console_api.ConsoleError:
            if reader is not None and reader.refused:
                raise Fatal()
            self.log.emit("run-stopped", err="ConsoleFailed")
            self.fail_streak += 1
        except OSError:  # a folder or file the collector cannot write: the pass ends, the queue is kept, the next wait is longer
            self.log.emit("run-stopped", err="FilesFailed")
            self.fail_streak += 1
        except Exception:  # never a traceback (it would name paths and the console's address): one plain word, the next pass waits longer
            self.log.emit("run-stopped", err="Unexpected")
            self.fail_streak += 1
        finally:
            try:
                if reader is not None:
                    try:
                        reader.close()
                    except Exception:
                        pass
            finally:  # also when closing the reader is itself interrupted (a stop signal arrives as KeyboardInterrupt): the state is saved
                try:
                    self.save_state()
                except OSError:  # the queue is then only in memory; the pass still ends cleanly
                    self.log.emit("run-stopped", err="StateNotSaved")
        self.look_report()
        counts["waiting"] = len(self.queue)
        counts["listed"] = self.list_answered if self.list_walk is not None and not self.walk_restarted else 0  # list queries answered by a pass that left the list unfinished (the watcher counts them as progress)
        self.log.emit("run", **counts)
        return counts

    def delay(self, interval):
        """Seconds to wait before the next pass: the interval, doubled for each pass in a row that failed, up to an hour."""
        return min(3600, interval * (2 ** min(self.fail_streak, 6)))


# ---------------------------------------------------------------------------------------------- starting

def read_config(path):
    """The collector's settings file (a JSON object), checked strictly, or raise StartError. Only these keys exist; "methods", if
    given, must be exactly ["GET"]: a configuration that would allow another method is refused, not corrected."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            value = json.load(f)
    except (OSError, ValueError, RecursionError):
        raise StartError("the configuration file cannot be read as JSON")
    if not isinstance(value, dict) or set(value) - CONFIG_KEYS:
        raise StartError("the configuration file holds a setting this collector does not know")
    if "methods" in value and value["methods"] != ["GET"]:
        raise StartError("the configuration allows a method other than GET: refused (this collector only reads)")
    url = value.get("url")
    if not isinstance(url, str) or not url.strip():
        raise StartError('the configuration needs "url", the console address')
    for key in ("pin", "serverLabel"):
        if key in value and not isinstance(value[key], str):
            raise StartError('"%s" must be text' % key)
    if "allowHttp" in value and not isinstance(value["allowHttp"], bool):
        raise StartError('"allowHttp" must be true or false')
    try:
        console_api.Console(url, "x", value.get("pin") or None, value.get("allowHttp", False)).close()
    except console_api.ConsoleError as e:
        raise StartError(str(e))
    return value


def check_folders(a):
    for path, what in ((a.datasets, "the datasets folder"), (a.spool, "the spool folder"), (a.workdir, "the work folder")):
        if not os.path.isdir(path):
            raise StartError("%s does not exist" % what)
    if not os.access(a.workdir, os.W_OK | os.X_OK):
        raise StartError("the work folder cannot be written")
    if not os.path.isdir(os.path.dirname(os.path.abspath(a.links))):
        raise StartError("the folder of the link table does not exist")
    try:
        hosted_pilot.Pilot.read_state(a.state)
    except Exception:
        raise StartError("the portal's state file (the revoked list) is missing or not in its strict shape: without it a deleted "
                         "player could be built again")


def build_collector(a, log=None, find=find_age, **kw):
    """Everything start-up checks, then the collector with the decrypted key in memory. Raises StartError."""
    config = read_config(a.config)
    age = find()
    check_age(age)
    check_folders(a)
    key = decrypt_key(age, a.identity, a.key_file)
    log = log if log is not None else Log()
    log.warn(SCOPE_WARNING)
    look = kw.pop("look", None)
    if look is None and getattr(a, "look_db", None):
        try:
            look = look_reader.Reader(look_reader.load_config(a.look_db), log=log.warn)
        except look_reader.LookError as e:
            raise StartError(str(e))
    collector = Collector(config["url"], key, a.datasets, a.links, a.state, a.spool, a.workdir, config.get("pin") or None,
                          config.get("allowHttp", False), config.get("serverLabel"), log=log, pause=a.pause, max_reads=a.max_reads,
                          max_builds=a.max_builds, max_players=a.max_players, refresh=int(a.refresh_hours * 3600),
                          max_seconds=a.max_seconds, slow_seconds=a.max_slow_seconds,
                          interval=getattr(a, "interval", DEFAULT_INTERVAL), look=look, **kw)
    try:
        locked = collector.lock()
    except OSError as e:  # a work folder that cannot be written (a read-only mount, a full disk, the wrong owner): a plain refusal, never a traceback
        if isinstance(e, PermissionError) or e.errno in (errno.EROFS, errno.ENOSPC):
            raise StartError("the work folder cannot be written")
        raise StartError("the lock file in the work folder cannot be opened")
    if not locked:
        raise StartError("another collector is using the work folder")
    collector.sweep_temporary_files()
    return collector


def run_check_key(a, find=None, **kw):
    """--check-key: decrypt the key as a start does, make the probes of check_key, print them, and exit. Returns the exit status."""
    try:
        config = read_config(a.config)
        age = (find or find_age)()
        check_age(age)
        key = decrypt_key(age, a.identity, a.key_file)
    except StartError as e:
        print("collector: %s" % e, file=sys.stderr)
        return 2
    reader = Reader(config["url"], key, config.get("pin") or None, config.get("allowHttp", False), pause=a.pause, hard=len(PROBES) + 2, **kw)
    try:
        refused = check_key(reader, print)
    except Exception:  # never a traceback: it could name paths and the console's address
        print("collector: the check could not finish", file=sys.stderr)
        return 2
    finally:
        reader.close()
    print("Write access cannot be tested with a GET: confirm in the console's key dialog that no resource has Write or Admin, "
          "and that only these have Read: %s (Sietches is not probed)." % ", ".join(SCOPES))
    return 1 if refused else 0


def stop_on_term(*_):
    raise KeyboardInterrupt()


def serve(collector, interval, once=False, sleep=time.sleep):
    """Run passes until told to stop. Returns the exit status: 0 for a stop on request, 3 when the console refused the key.

    The stop signal is handled as the portal handles it (issue 241): systemd stops the service with SIGTERM, which leaves through the same
    path as Ctrl+C. A pass that is cut short ends in run_once's `finally`, which saves the queue, so nothing waiting is lost; a pass that
    is killed outright (SIGKILL, a memory kill) loses only what it did after the last save, and the asks read from the spool are saved
    before the spool's work file goes (ingest)."""
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, stop_on_term)
    try:
        while True:
            collector.run_once()
            if once:
                break
            sleep(collector.delay(interval))
    except Fatal:
        collector.log.emit("stopped", err="KeyRefused")
        return 3
    except KeyboardInterrupt:
        collector.log.emit("stopped", why="Signal")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="The collector of the hosted Player Portal: prepares data for players who sign in.")
    ap.add_argument("--config", required=True, help='JSON: {"url": "https://<console>", "pin": "...", "allowHttp": false, "serverLabel": "..."}')
    ap.add_argument("--check-key", action="store_true",
                    help="only ask the console, with one harmless GET per route class, which Read scopes the key has; needs --config, "
                         "--key-file and --identity only; exit 0 when none is refused, 1 when one is, 2 when it cannot start")
    ap.add_argument("--key-file", required=True, help="the console key, encrypted to this collector's age public key (tools/encrypt_console_key.py)")
    ap.add_argument("--identity", required=True, help="this collector's age identity file (mode 0400, in a different folder from the key file)")
    ap.add_argument("--datasets", default=None, help="the portal's datasets folder")
    ap.add_argument("--links", default=None, help="the portal's link table")
    ap.add_argument("--state", default=None, help="the portal's state file (revoked list, tombstones); only read here")
    ap.add_argument("--spool", default=None, help="the folder the portal appends requests to")
    ap.add_argument("--workdir", default=None, help="this collector's own folder (queue, lock)")
    ap.add_argument("--once", action="store_true", help="one pass, then stop")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL, help="seconds between passes (default %d)" % DEFAULT_INTERVAL)
    ap.add_argument("--pause", type=float, default=0.5, help="seconds between console reads (default 0.5)")
    ap.add_argument("--max-reads", type=int, default=400, help="console reads per pass before new work stops (default 400)")
    ap.add_argument("--max-builds", type=int, default=3, help="datasets built per pass (default 3)")
    ap.add_argument("--max-seconds", type=int, default=PASS_SECONDS,
                    help="wall-clock seconds one pass may take before no new console read starts (default %d); a pass that runs out "
                         "of time stops, keeps its queue and the next one goes on" % PASS_SECONDS)
    ap.add_argument("--max-slow-seconds", type=int, default=SLOW_DOWN_SECONDS,
                    help="seconds one pass may spend waiting after the console's \"slow down\" answers, in all (default %d)" % SLOW_DOWN_SECONDS)
    ap.add_argument("--max-players", type=int, default=500, help="Steam ids the link table may hold (default 500)")
    ap.add_argument("--refresh-hours", type=float, default=0, help="build a dataset again when it is this old (default 0: never)")
    ap.add_argument("--look-db", default=None, help="JSON naming the read-only database login that reads a character's look settings "
                    "(hood, Eyes of Ibad, armor variant, swatch): deploy/look-db/ and docs/HOSTED-PORTAL-DEPLOYMENT.md 8.11. "
                    "Without it those stay not reported")
    a = ap.parse_args(argv)
    if a.check_key:
        return run_check_key(a)
    for name in ("datasets", "links", "state", "spool", "workdir"):
        if getattr(a, name) is None:
            ap.error("--%s is required" % name)
    for name in ("interval", "max_reads", "max_builds", "max_players", "max_seconds", "max_slow_seconds"):
        if getattr(a, name) < 1:
            sys.exit("--%s must be at least 1" % name.replace("_", "-"))
    for name in ("max_seconds", "max_slow_seconds"):
        if getattr(a, name) > MAX_LIMIT_SECONDS:
            sys.exit("--%s must be at most %d" % (name.replace("_", "-"), MAX_LIMIT_SECONDS))
    if a.pause < 0 or a.refresh_hours < 0:
        sys.exit("--pause and --refresh-hours cannot be negative")
    try:
        collector = build_collector(a)
    except StartError as e:
        print("collector: %s" % e, file=sys.stderr)
        sys.exit(2)
    status = serve(collector, a.interval, a.once)
    if status:
        sys.exit(status)


if __name__ == "__main__":
    sys.exit(main())
