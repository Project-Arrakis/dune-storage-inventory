"""The identifier and secret scan (issue 134), Python side: the rules are portal/tests/fixtures/scan-rules.json, the file the Node scan (portal/tests/helpers/scan.mjs) reads too.

scan_value(value) walks a JSON value (an answer) and returns findings (where, rule, sample); scan_text(text) matches the value rules against text; scan_bytes(data) does the
same for a file that may be a picture or a font (only the rules marked binary, on the bytes read as Latin-1). A sample is cut to 24 characters, so a failure message
never prints a whole secret.
"""
import json, os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(ROOT, "portal", "tests", "fixtures", "scan-rules.json"), encoding="utf-8") as _f:
    RULES = json.load(_f)
_COMPILED = [(r["name"], bool(r.get("binary")), re.compile(r["pattern"], re.I if "i" in r.get("flags", "") else 0)) for r in RULES["values"]]
_IDENT, _SECRET = set(RULES["identityKeys"]), set(RULES["secretKeys"])


def _cut(s):
    return s if len(s) <= 24 else s[:21] + "..."


def norm(key):
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def key_rule(key):
    n = norm(key)
    if not n:
        return None
    if n in _IDENT or any(n.endswith(s) for s in RULES["identitySuffixes"]):
        return "identity key"
    if n in _SECRET or any(n.endswith(s) for s in RULES["secretSuffixes"]):
        return "secret key"
    return None


def scan_text(text, binary=False):
    out = []
    for name, is_binary, rx in _COMPILED:
        if binary and not is_binary:
            continue
        m = rx.search(text)
        if m:
            out.append((name, _cut(m.group(0))))
    return out


def scan_bytes(data):
    return scan_text(data.decode("latin-1"), binary=True)


def scan_value(value, where="$"):
    out = []

    def visit(v, at):
        if isinstance(v, list):
            for i, x in enumerate(v):
                visit(x, "%s[%d]" % (at, i))
        elif isinstance(v, dict):
            for k, x in v.items():
                rule = key_rule(k)
                if rule:
                    out.append(("%s.%s" % (at, k), rule, _cut(str(k))))
                out.extend(("%s.%s (the key)" % (at, k), name, sample) for name, sample in scan_text(str(k)))
                visit(x, "%s.%s" % (at, k))
        else:
            text = v if isinstance(v, str) else json.dumps(v)
            out.extend((at, name, sample) for name, sample in scan_text(text))

    visit(value, where)
    return out


# What the planted-failure tests put into data and answers. Made at run time from pieces, so that no file of the repository holds a value that looks like a real one.
PLANT = {
    "steam": "7656" + "1190" + "0000" + "00001",
    "handle": "Plant" + "#" + "12345",
    "uuid": "-".join(["0a1b2c3d", "4e5f", "6789", "abcd", "ef0123456789"]),
    "hex": "ab12" * 10,
    "token": "ghp_" + "a1B2" * 9,
    "dak": "dak_" + "0123abcd" + "_" + "Z9y8" * 6,
    "winPath": "C:" + "\\" + "Users" + "\\" + "someone" + "\\" + "game.db",
    "unixPath": "/" + "home" + "/someone/saves",
    "host": "box-1." + "internal",
    "lan": "10." + "1." + "2." + "3",
    "mail": "someone" + "@" + "example.org",
}


def plant(v):
    """A copy of a JSON value with an identity or a secret of every kind added to every object in it, as a collector that forgot to cut would send it."""
    if isinstance(v, list):
        return [plant(x) for x in v]
    if isinstance(v, dict):
        o = {k: plant(x) for k, x in v.items()}
        o.update({"platformId": PLANT["steam"], "funcom_id": PLANT["handle"], "FlsId": PLANT["uuid"], "account_id": 987654321, "db_id": 424242, "session": PLANT["hex"],
                  "token": PLANT["token"], "consoleKey": PLANT["dak"], "savePath": PLANT["winPath"], "homePath": PLANT["unixPath"], "hostName": PLANT["host"],
                  "address": PLANT["lan"], "contact": PLANT["mail"]})
        return o
    return v


# ---- the position rule: a dataset keeps no position of any kind (decision 2026-12-03). Separate from the identity scan above: it runs over datasets and over what the collector writes,
# not over the adapter's answers (the Landsraad answer carries the fixed map pins of the Houses, which are facts of the map).
_POS_KEYS = set(RULES["positionKeys"])
_POS_VALUES = [(r["name"], re.compile(r["pattern"], re.I if "i" in r.get("flags", "") else 0)) for r in RULES["positionValues"]]


def position_findings(value, where="$"):
    """Findings (where, rule, sample) for every key that names a position and every text that reads like coordinates, anywhere in a JSON value."""
    out = []

    def check_text(text, at):
        for name, rx in _POS_VALUES:
            m = rx.search(text)
            if m:
                out.append((at, name, _cut(m.group(0))))

    def visit(v, at):
        if isinstance(v, list):
            for i, x in enumerate(v):
                visit(x, "%s[%d]" % (at, i))
        elif isinstance(v, dict):
            for k, x in v.items():
                if norm(k) in _POS_KEYS:
                    out.append(("%s.%s" % (at, k), "position key", _cut(str(k))))
                check_text(str(k), "%s.%s (the key)" % (at, k))
                visit(x, "%s.%s" % (at, k))
        elif isinstance(v, str):
            check_text(v, at)

    visit(value, where)
    return out


# What the position tests plant: odd numbers that appear nowhere else, so a copy of one anywhere (in a key's value, a text, a log line, a file) is found by value.
POSITION_PLANT = {"x": 987654.25, "y": -876543.5, "z": 765432.75}
POSITION_SENTINELS = ("987654", "876543", "765432")


def plant_position(v):
    """A copy of a JSON value with a position of every shape added to every object in it, as a collector or a feed that forgot to cut would send it."""
    if isinstance(v, list):
        return [plant_position(x) for x in v]
    if isinstance(v, dict):
        o = {k: plant_position(x) for k, x in v.items()}
        o.update({"x": POSITION_PLANT["x"], "y": POSITION_PLANT["y"], "z": POSITION_PLANT["z"], "position": {"x": 987654.25, "y": -876543.5},
                  "coordinates": [987654.25, -876543.5], "posX": 987654.25, "lat": 765432.75, "location": "987654, -876543"})
        return o
    return v
