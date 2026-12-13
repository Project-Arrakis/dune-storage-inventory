#!/usr/bin/env python3
"""The collector's read of a character's LOOK from the game database: hood shown, Eyes of Ibad, and each worn or hotbar item's applied armor
variant and swatch. Nothing else.

Why it exists. The Console's inventory route strips the item stats and the character's settings, so the Appearance tab could not say these
(tools/appearance.py). Live before/after diffs on a test character (2026-12-08) showed the game database stores them:
  * `actors.properties -> BP_DunePlayerCharacter_C -> m_bShowHelmet` (the hood/helmet toggle) and `m_bEyesOfIbadVisible`;
  * `items.stats -> FCustomizationStats`, a pair whose second member holds `VariantId` and `SwatchId`, on worn (inventory_type 1) and
    hotbar (15) items.
The drawn weapon is NOT stored anywhere (a drawn sword changed no row), so it is not read.

How it reads. One fixed statement (QUERY below) through the `psql` program as a child process, as a database role whose only way to the data is
one function, portal_look.look_of (deploy/look-db/look-role.sql; its body is deploy/look-db/look_of.sql). The inputs are the account number and
the actor number of ONE character, each checked to be digits first. The query returns one JSON value; this module re-checks every field of it
(names, lengths, kinds) and keeps only what the allow-list names. The database password is never on a command line or in an argument: the
config names a password FILE (psql's PGPASSFILE), and the child gets a small environment of its own. The server's certificate is always
verified against a CA file the config names (a connection that verifies nothing would let anyone on the path forge a look). A read that fails,
times out, answers anything odd, or is too large is None: the tab then says "Not reported" as before. After a few failures in a row the reader
stops asking for a while and says so once, so a database that is down costs nothing per player. Nothing is written, and no name, id, position
or backpack row is read or kept.
"""
import json, os, re, shutil, subprocess, threading, time

import build_hosted  # the shared platform-id shape; the server loads this module too, so nothing of the Console may be imported here

HERE = os.path.dirname(os.path.abspath(__file__))
QUERY_FILE = os.path.join(os.path.dirname(HERE), "deploy", "look-db", "look_of.sql")

# The one statement the reader runs. The allow-list itself lives in the database function it calls (deploy/look-db/look-role.sql, which the
# operator applies once): the reader's role can run nothing else, not even a SELECT of a table. deploy/look-db/look_of.sql holds the function's
# query as a plain SELECT for testing; tests/test_look_reader.py holds the two files equal.
QUERY = "select portal_look.look_of(:acct, :actor)::text;\n"

MAX_ITEMS = 40            # a character wears about ten things and holds seven; more is not a character
MAX_ANSWER = 32 << 10     # bytes of answer read from the child (no more than this is ever held)
TIMEOUT = 10              # seconds the child may run
PSQL_NO_CONNECTION = 2    # psql's exit status when it could not connect (1 is a fatal error of its own, 3 an error in the statement)
BREAK_AFTER = 3           # failed reads in a row after which the reader stops asking ...
BREAK_FOR = 300           # ... for this many seconds
SLOW = 4                  # seconds: an odd answer that took this long counts as the database not being reachable (a lock makes every read time out)
REFUSED = "the look database answers but refuses the read, or its answers are odd: if every player is affected, run deploy/look-db/look-role.sql again (the look settings stay Not reported)"
PAUSED = "the look database is not answering: the look settings are skipped for a while (the tab says Not reported)"
NO_PSQL = "the psql program cannot be run (missing or cannot be started): the look settings are skipped for a while (the tab says Not reported)"
NO_CONNECT = "cannot connect to the look database: check the password, the certificate, the role and the database name; the look settings are skipped for a while (the tab says Not reported)"
DROPPED = "the look database sent items or values the reader does not accept (a new id shape after a game update?): they are left out, so a tab can show fewer worn pieces with an applied look"
RESUMED = "the look database answers again"
STEAM = build_hosted.STEAM_ID  # the shape of a 17-digit platform id, the one every tool shares: a value that holds one is never kept
KEY = re.compile(r"[A-Za-z0-9_]{1,120}")
SWATCH = re.compile(r"[A-Za-z0-9_ .\-]{1,80}")
KINDS = ("worn", "hotbar")
CONFIG_KEYS = {"host", "port", "dbname", "user", "passfile", "psql", "sslmode", "sslrootcert"}
HOST = re.compile(r"[A-Za-z0-9._\-]{1,253}|\[[0-9A-Fa-f:]{2,45}\]")
NAME = re.compile(r"[A-Za-z0-9_]{1,63}")


class LookError(Exception):
    """The reader cannot be set up (a bad config, no psql). Raised at start, never per player."""


def _flag(value):
    return value if isinstance(value, bool) else None


def shape(answer):
    """The look dict ({"helmetShown", "eyesOfIbad", "items": [{"item", "kind", "slot", "variant"?, "swatch"?}]}) from the query's answer (text
    or an already parsed dict), or None when the answer is not exactly that shape. Every value is checked; an item that fails is dropped,
    and an answer with a flag that is not a yes/no or null, or too many items, is refused whole."""
    return shaped(answer)[0]


def shaped(answer):
    """(look, dropped): the same look as shape(), and how many things the allow-list left out of it: items that failed and variant or
    swatch values that were given but refused (issue 399: a new id shape after a game update must not be silent). dropped is 0 for None."""
    try:
        data = json.loads(answer) if isinstance(answer, (str, bytes)) else answer
    except (ValueError, RecursionError):
        return None, 0
    if not isinstance(data, dict) or set(data) - {"helmetShown", "eyesOfIbad", "items"}:
        return None, 0
    for flag in ("helmetShown", "eyesOfIbad"):
        if data.get(flag) is not None and not isinstance(data.get(flag), bool):
            return None, 0
    rows = data.get("items", [])
    if not isinstance(rows, list) or len(rows) > MAX_ITEMS:
        return None, 0
    items, dropped = [], 0
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("item"), str) or not KEY.fullmatch(r["item"]) or STEAM.search(r["item"]):
            dropped += 1
            continue
        slot = r.get("slot")
        if r.get("kind") not in KINDS or not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot < 100:
            dropped += 1
            continue
        row = {"item": r["item"], "kind": r["kind"], "slot": slot}
        variant, swatch = r.get("variant"), r.get("swatch")
        if isinstance(variant, str) and KEY.fullmatch(variant) and not STEAM.search(variant):
            row["variant"] = variant
        elif variant not in (None, ""):  # nothing applied is null (or empty), not a drop
            dropped += 1
        if isinstance(swatch, str) and SWATCH.fullmatch(swatch) and not STEAM.search(swatch):
            row["swatch"] = swatch
        elif swatch not in (None, ""):
            dropped += 1
        items.append(row)
    return {"helmetShown": _flag(data.get("helmetShown")), "eyesOfIbad": _flag(data.get("eyesOfIbad")), "items": items}, dropped


def _not_others(info, what):
    """On a system with file modes: the file (its os.stat result) is owned by this user or by root and cannot be changed by its group or by others."""
    if os.name == "nt":
        return
    if info.st_mode & 0o022 or info.st_uid not in (0, os.geteuid()):
        raise LookError("%s must be owned by the collector's user (or root) and not writable by anyone else" % what)


def load_config(path):
    """The reader's config ({"host","port","dbname","user","passfile","sslrootcert","psql"?,"sslmode"?}) checked, or raise LookError.
    The server's certificate is always verified: sslmode is verify-full (default) or verify-ca, never require, and the CA file is named."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
            info = os.fstat(f.fileno())  # the file that was read, not whatever the path names a moment later
    except (OSError, ValueError):
        raise LookError("the look database config cannot be read as JSON")
    _not_others(info, "the look database config")
    if not isinstance(raw, dict) or set(raw) - CONFIG_KEYS:
        raise LookError("the look database config has a key that is not allowed")
    host, port, db, user = raw.get("host"), raw.get("port", 5432), raw.get("dbname"), raw.get("user")
    if not isinstance(host, str) or not HOST.fullmatch(host) or host.startswith("-"):
        raise LookError("the look database host is not a plain host name or address")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise LookError("the look database port is not a port number")
    if not isinstance(db, str) or not NAME.fullmatch(db) or not isinstance(user, str) or not NAME.fullmatch(user):
        raise LookError("the look database name and user must be plain names")
    if user == "postgres":
        raise LookError("the look reader must not use the postgres superuser: use the role in deploy/look-db/look-role.sql")
    passfile = raw.get("passfile")
    if not isinstance(passfile, str) or not os.path.isfile(passfile):
        raise LookError("the look database password file does not exist")
    held = os.stat(passfile)
    if os.name != "nt" and (held.st_mode & 0o077 or held.st_uid != os.geteuid()):
        raise LookError("the look database password file must be owned by the collector's user and have mode 0600")
    sslmode = raw.get("sslmode", "verify-full")
    if sslmode not in ("verify-ca", "verify-full"):
        raise LookError("sslmode must be verify-full or verify-ca: a connection that does not verify the server lets anyone on the path forge a look")
    root = raw.get("sslrootcert")
    if not isinstance(root, str) or not os.path.isabs(root) or not os.path.isfile(root):
        raise LookError("sslrootcert must name, by its full path, the CA file that signed the database server's certificate (the collector cannot read a home folder)")
    _not_others(os.stat(root), "the CA file")
    _in_a_safe_place(root, "the CA file")
    psql = raw.get("psql") or shutil.which("psql")
    if not psql or not os.path.isabs(psql) or not os.path.isfile(psql) or not os.access(psql, os.X_OK):
        raise LookError("the psql program was not found by its full path or cannot be run")
    _not_others(os.stat(psql), "the psql program")
    _in_a_safe_place(psql, "the psql program")
    return {"host": host, "port": port, "dbname": db, "user": user, "passfile": os.path.abspath(passfile), "sslmode": sslmode,
            "sslrootcert": os.path.abspath(root), "psql": os.path.abspath(psql)}


def _in_a_safe_place(path, what):
    """The folder the path names, and the folder of the file it finally points at (the path may be a link), can be changed only by this user
    or root (a sticky folder is fine). The path itself is kept, not its target: a program such as Debian's psql chooses what to run by its name."""
    if os.name == "nt":
        return
    for where in {os.path.dirname(os.path.abspath(path)), os.path.dirname(os.path.realpath(path))}:
        folder = os.stat(where)
        if folder.st_mode & 0o022 and not folder.st_mode & 0o1000 or folder.st_uid not in (0, os.geteuid()):
            raise LookError("%s is in a folder that others, or a group, can change, or that another user owns" % what)


class Answer:
    """What the child said: its exit status and at most `limit` + 1 bytes of its output."""

    def __init__(self, code, out):
        self.returncode, self.stdout = code, out


def run_bounded(cmd, input=b"", env=None, timeout=TIMEOUT, limit=MAX_ANSWER):
    """Run cmd with `input` on its standard input and give back an Answer. Never more than limit + 1 bytes of output are read (the child is
    killed after that), its error output is thrown away, and a child still running after `timeout` seconds is killed and
    subprocess.TimeoutExpired is raised. A program that cannot be started raises OSError."""
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    box = []

    def pump():
        try:
            proc.stdin.write(input)
            proc.stdin.close()
        except OSError:
            pass
        try:
            box.append(proc.stdout.read(limit + 1))
        except (OSError, ValueError):
            box.append(b"")

    worker = threading.Thread(target=pump, daemon=True)
    worker.start()
    try:
        worker.join(timeout)
        if worker.is_alive():
            raise subprocess.TimeoutExpired(cmd, timeout)
        out = box[0] if box else b""
        if len(out) > limit:
            return Answer(1, out)
        return Answer(proc.wait(timeout=2), out)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass


def _number(value):
    """value as an int when it is an account or actor number (digits only, at most 18, no leading zero), else None."""
    text = str(value)
    if isinstance(value, bool) or not text.isascii() or not text.isdigit() or len(text) > 18 or text != str(int(text)):
        return None
    return int(text)


class Reader:
    """Callable: reader(account, actor) -> look dict or None. One child process per call, read only, a few seconds at most.
    BREAK_AFTER reads in a row that could not reach the database, or that were refused and took SLOW seconds or more (a lock), make it stop asking for BREAK_FOR
    seconds (one fixed line to `log` when that starts and one when it ends), so a database that is down costs a few seconds in total, not a few seconds per player.
    BREAK_AFTER quick refusals or odd answers in a row never rest it: they are said once (REFUSED)."""

    def __init__(self, config, runner=None, log=None, clock=time.monotonic):
        self.config = config
        self.runner = runner or run_bounded
        self.log = log if log is not None else (lambda text: None)  # takes one of this module's own fixed sentences, never data
        self.clock = clock
        self.failures = 0     # reads that failed, in all
        self.skipped = 0      # reads not made because the reader was resting
        self.streak = 0       # failed reads in a row
        self.rest_until = None
        self.said_rest = False  # the PAUSED line was said and the RESUMED line has not been
        self.odd_streak = 0     # reads in a row that were answered but refused or odd
        self.said_odd = False   # the REFUSED line was said and no good read has followed
        self.dropped = 0        # items and values the allow-list left out of good answers, in all (issue 399)
        self.said_dropped = False  # the DROPPED line was said and no read without a drop has followed

    def command(self, account, actor):
        c = self.config
        return [c["psql"], "-X", "-q", "-A", "-t", "-w", "--no-psqlrc", "-v", "ON_ERROR_STOP=1", "-v", "acct=%d" % account,
                "-v", "actor=%d" % actor, "-h", c["host"], "-p", str(c["port"]), "-U", c["user"], "-d", c["dbname"]]

    def environment(self):
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "LANG", "LC_ALL")}
        keep.update(PGPASSFILE=self.config["passfile"], PGSSLMODE=self.config["sslmode"], PGSSLROOTCERT=self.config["sslrootcert"],
                    PGCONNECT_TIMEOUT="5",
                    PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=5000 -c idle_in_transaction_session_timeout=5000")
        return keep

    def _unreachable(self, say=PAUSED):
        """A read that could not reach the database (psql could not connect, ran out of time or could not be started): these, and only these,
        count toward resting. A character whose own data is odd (a bad value, too many rows) is not the database being down. `say` is the
        fixed sentence for the cause (issue 399: psql missing, a refused connection and a database that is slow each have their own); it is
        said once when the rest starts, not again by the one trial read after each rest (the line says "one line" and means it)."""
        self.failures += 1
        self.streak += 1
        if self.streak == BREAK_AFTER:
            self.rest_until = self.clock() + BREAK_FOR
            if not self.said_rest:
                self.said_rest = True
                self.log(say)
        return None

    def _answered(self):
        """The database answered (well or not): it is up."""
        self.streak = 0
        if self.said_rest:
            self.said_rest = False
            self.log(RESUMED)

    def _odd(self, took):
        """An answer that was refused or not usable. Quick, it is that character's own data (or the function is gone): never a reason to rest, but
        BREAK_AFTER in a row are said once, because then every player shows Not reported. Slow (a lock, a timeout), it is the database not coping."""
        if took >= SLOW:
            self.odd_streak = 0
            return self._unreachable()
        self.failures += 1
        self._answered()
        self.odd_streak += 1
        if self.odd_streak == BREAK_AFTER and not self.said_odd:
            self.said_odd = True
            self.log(REFUSED)
        return None

    def __call__(self, account, actor):
        acct, act = _number(account), _number(actor)
        if acct is None or act is None:
            return None  # never a value that is not an account or actor number
        if self.rest_until is not None:
            if self.clock() < self.rest_until:
                self.skipped += 1
                return None
            self.rest_until = None  # rested: one read is tried, and one more failure rests it again at once
            self.streak = BREAK_AFTER - 1
        began = self.clock()
        try:
            done = self.runner(self.command(acct, act), input=QUERY.encode("utf-8"), timeout=TIMEOUT, env=self.environment(),
                               limit=MAX_ANSWER)
        except OSError:  # psql is gone or cannot be started
            self.odd_streak = 0
            return self._unreachable(NO_PSQL)
        except subprocess.SubprocessError:  # it ran out of time
            self.odd_streak = 0
            return self._unreachable()
        took = self.clock() - began
        if done.returncode == PSQL_NO_CONNECTION:  # a wrong password, a bad or expired certificate, a missing role or database
            self.odd_streak = 0
            return self._unreachable(NO_CONNECT)
        if done.returncode != 0 or not isinstance(done.stdout, bytes) or len(done.stdout) > MAX_ANSWER:
            return self._odd(took)
        look, dropped = shaped(done.stdout.decode("utf-8", "replace").strip())
        if look is None:
            return self._odd(took)
        self._answered()
        self.odd_streak, self.said_odd = 0, False
        if dropped:
            self.dropped += dropped
            if not self.said_dropped:
                self.said_dropped = True
                self.log(DROPPED)
        else:
            self.said_dropped = False
        return look
