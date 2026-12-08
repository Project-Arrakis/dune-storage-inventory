#!/usr/bin/env python3
"""The collector's read of a character's LOOK from the game database: hood shown, Eyes of Ibad, and each worn or hotbar item's applied armor
variant and swatch. Nothing else.

Why it exists. The Console's inventory route strips the item stats and the character's settings, so the Appearance tab could not say these
(tools/appearance.py). Live before/after diffs on a test character (2026-12-08) showed the game database stores them:
  * `actors.properties -> BP_DunePlayerCharacter_C -> m_bShowHelmet` (the hood/helmet toggle) and `m_bEyesOfIbadVisible`;
  * `items.stats -> FCustomizationStats`, a pair whose second member holds `VariantId` and `SwatchId`, on worn (inventory_type 1) and
    hotbar (15) items.
The drawn weapon is NOT stored anywhere (a drawn sword changed no row), so it is not read.

How it reads. One fixed statement (QUERY below) through the `psql` program as a child process, as a database role that can only call one function,
portal_look.look_of (deploy/look-db/look-role.sql; its body is deploy/look-db/look_of.sql). The account number is the only input and is
checked to be digits first. The query returns one JSON value; this module re-checks every field of it (names, lengths, kinds) and keeps only
what the allow-list names. The database password is never on a command line or in an argument: the config names a password FILE (psql's
PGPASSFILE), and the child gets a small environment of its own. A read that fails, times out, answers anything odd, or is too large is None:
the tab then says "Not reported" as before. Nothing is written, and no name, id, position or backpack row is read or kept.
"""
import json, os, re, shutil, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
QUERY_FILE = os.path.join(os.path.dirname(HERE), "deploy", "look-db", "look_of.sql")

# The one statement the reader runs. The allow-list itself lives in the database function it calls (deploy/look-db/look-role.sql, which the
# operator applies once): the reader's role can run nothing else, not even a SELECT of a table. deploy/look-db/look_of.sql holds the function's
# query as a plain SELECT for testing; tests/test_look_reader.py holds the two files equal.
QUERY = "select portal_look.look_of(:acct)::text;\n"

MAX_ITEMS = 40            # a character wears about ten things and holds seven; more is not a character
MAX_ANSWER = 32 << 10     # bytes of answer read from the child
TIMEOUT = 10              # seconds the child may run
KEY = re.compile(r"[A-Za-z0-9_]{1,120}")
SWATCH = re.compile(r"[A-Za-z0-9_ .\-]{1,80}")
KINDS = ("worn", "hotbar")
CONFIG_KEYS = {"host", "port", "dbname", "user", "passfile", "psql", "sslmode"}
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
    try:
        data = json.loads(answer) if isinstance(answer, (str, bytes)) else answer
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or set(data) - {"helmetShown", "eyesOfIbad", "items"}:
        return None
    for flag in ("helmetShown", "eyesOfIbad"):
        if data.get(flag) is not None and not isinstance(data.get(flag), bool):
            return None
    rows = data.get("items", [])
    if not isinstance(rows, list) or len(rows) > MAX_ITEMS:
        return None
    items = []
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("item"), str) or not KEY.fullmatch(r["item"]):
            continue
        slot = r.get("slot")
        if r.get("kind") not in KINDS or not isinstance(slot, int) or isinstance(slot, bool) or not 0 <= slot < 100:
            continue
        row = {"item": r["item"], "kind": r["kind"], "slot": slot}
        variant, swatch = r.get("variant"), r.get("swatch")
        if isinstance(variant, str) and KEY.fullmatch(variant):
            row["variant"] = variant
        if isinstance(swatch, str) and SWATCH.fullmatch(swatch):
            row["swatch"] = swatch
        items.append(row)
    return {"helmetShown": _flag(data.get("helmetShown")), "eyesOfIbad": _flag(data.get("eyesOfIbad")), "items": items}


def load_config(path):
    """The reader's config ({"host","port","dbname","user","passfile","psql"?,"sslmode"?}) checked, or raise LookError."""
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raise LookError("the look database config cannot be read as JSON")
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
    if os.name != "nt" and os.stat(passfile).st_mode & 0o077:
        raise LookError("the look database password file may be read by others: set its mode to 0600")
    sslmode = raw.get("sslmode", "verify-full")
    if sslmode not in ("require", "verify-ca", "verify-full"):
        raise LookError("sslmode must be require, verify-ca or verify-full")
    psql = raw.get("psql") or shutil.which("psql")
    if not psql or not os.path.isfile(psql):
        raise LookError("the psql program was not found")
    return {"host": host, "port": port, "dbname": db, "user": user, "passfile": os.path.abspath(passfile), "sslmode": sslmode, "psql": psql}


class Reader:
    """Callable: reader(account_id) -> look dict or None. One child process per call, read only, a few seconds at most."""

    def __init__(self, config, runner=None):
        self.config = config
        self.runner = runner or subprocess.run
        self.failures = 0

    def command(self, account):
        c = self.config
        return [c["psql"], "-X", "-q", "-A", "-t", "--no-psqlrc", "-v", "ON_ERROR_STOP=1", "-v", "acct=%d" % account,
                "-h", c["host"], "-p", str(c["port"]), "-U", c["user"], "-d", c["dbname"]]

    def environment(self):
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "LANG", "LC_ALL")}
        keep.update(PGPASSFILE=self.config["passfile"], PGSSLMODE=self.config["sslmode"], PGCONNECT_TIMEOUT="5",
                    PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=5000 -c idle_in_transaction_session_timeout=5000")
        return keep

    def __call__(self, account):
        text = str(account)
        if not text.isdigit() or len(text) > 18 or text != str(int(text)):
            return None  # never a value that is not an account number
        try:
            done = self.runner(self.command(int(text)), input=QUERY.encode("utf-8"), capture_output=True, timeout=TIMEOUT,
                               env=self.environment())
        except (OSError, subprocess.SubprocessError):
            self.failures += 1
            return None
        if done.returncode != 0 or not isinstance(done.stdout, bytes) or len(done.stdout) > MAX_ANSWER:
            self.failures += 1
            return None
        look = shape(done.stdout.decode("utf-8", "replace").strip())
        if look is None:
            self.failures += 1
        return look
