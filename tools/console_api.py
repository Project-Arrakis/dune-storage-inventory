#!/usr/bin/env python3
"""Read YOUR storage from a Dune console that issued you an API key.

Sends GET requests only. The key travels in the Authorization header over HTTPS (or plain http to
this machine, or wherever allowHttp says), is never printed or saved, and redirects are not followed.
The key needs Read on Bases, plus Read on Sietches if Sietch names should be filled in.
Bases are matched to you by character name, and by player ID where server.json gives one.

Returns the same shape as the Player Portal feed, so build_inventory.py handles both.
"""
import base64, collections, datetime, hashlib, hmac, http.client, ipaddress, json, math, os, re, ssl, sys, time, unicodedata
from urllib.parse import urlencode, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import regions  # noqa: E402  the place of a base or a vehicle as a region name (tools/regions.py)

MAX_WAIT = 120  # longest single pause after "too many requests", seconds
MAX_BODY = 20 * 1024 * 1024  # largest answer read, bytes
UNNAMED = ("", "Totem_Patent")
MAX_INVENTORY_ROWS = 600  # carried items kept (a backpack holds tens; the cap only stops a runaway answer)
MAX_RECIPE_ROWS = 1500   # unlocked recipes kept (the answer lists the whole catalog; only the ones the player has are kept)
MAX_RESEARCH_ROWS = 1500  # research entries kept that the character has (not "Missing")
MAX_JOURNEY_ROWS = 2000  # journey nodes kept per group (story, contract, codex, tutorial) that the character has progressed
MAX_CUSTOMIZATION_ROWS = 400  # unlocked or waiting cosmetics kept (the console lists about 70)
MAX_CURRENCIES = 40  # currencies kept (the console lists a handful)
MAX_VEHICLE_MODULES = 80  # parts kept per vehicle
MAX_CARGO_SLOTS = 100  # slot numbers kept per cargo row
WATER_STORES = {"watercistern", "mediumwatercistern", "largewatercistern", "watertower"}  # the water buildings that hold water; windtraps and blood purifiers make or convert it
MAX_BUILDING_SET_ROWS = 600  # owned or pending building sets kept
INVENTORY_KINDS = {0: "Backpack", 1: "Gear", 15: "Loadout", 30: "Schematics"}  # the console's inventory types, as Tau groups them (1 worn, 15 loadout: Tau lists them apart)
UNSET = "(unset)"  # what the console prints for a Sietch with no name


class ConsoleError(Exception):
    pass


# ---------- the key ----------

def unprotect(blob):
    """Windows DPAPI: decrypt data protected for the current user."""
    if os.name != "nt":
        raise ConsoleError("an encrypted api.key only works on Windows; use keyEnv instead")
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                                           ctypes.POINTER(Blob)]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(blob, len(blob))
    source = Blob(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    if not crypt32.CryptUnprotectData(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(out)):
        raise ConsoleError("Windows could not decrypt api.key: it was saved by another user or PC")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        kernel32.LocalFree(out.data)


def load_key(key_file, key_env=None):
    """The key from an environment variable, or from a file saved with ConvertFrom-SecureString."""
    if key_env:
        key = os.environ.get(key_env, "").strip()
        if not key:
            raise ConsoleError("environment variable %s is empty" % key_env)
    else:
        try:
            with open(key_file, encoding="utf-8-sig") as f:
                text = f.read().strip()
        except FileNotFoundError:
            raise ConsoleError("no key: %s does not exist" % key_file)
        if not re.fullmatch(r"01000000d08c9ddf[0-9a-fA-F]+", text) or len(text) % 2:
            raise ConsoleError("%s is not an encrypted key; save it again with: Read-Host -AsSecureString "
                               "| ConvertFrom-SecureString | Set-Content <file>" % key_file)
        key = unprotect(bytes.fromhex(text)).decode("utf-16-le").strip()
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        raise ConsoleError("the key is empty or contains spaces or odd characters; save it again")
    return key


# ---------- the connection ----------

def _der(der, i):
    """One DER element at i: (tag, content start, end)."""
    tag, n, j = der[i], der[i + 1], i + 2
    if n & 0x80:
        k = n & 0x7F
        n, j = int.from_bytes(der[j:j + k], "big"), j + k
    return tag, j, j + n


def spki_pin(der):
    """The console's fingerprint: sha256/ + base64url(SHA-256(SubjectPublicKeyInfo))."""
    tbs = _der(der, _der(der, 0)[1])[1]
    tag, _, end = _der(der, tbs)
    at = end if tag == 0xA0 else tbs  # optional version field
    for _ in range(5):  # serial, signature, issuer, validity, subject
        at = _der(der, at)[2]
    digest = hashlib.sha256(der[at:_der(der, at)[2]]).digest()
    return "sha256/" + base64.urlsafe_b64encode(digest).decode().rstrip("=")


def url_safe_pin(pin):
    """A pin in the form spki_pin makes, also when it was written in standard base64."""
    pin = pin.strip().rstrip("=")
    if pin.startswith("sha256/"):
        pin = pin[:7] + pin[7:].translate(str.maketrans("+/", "-_"))
    return pin


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback


class Console:
    def __init__(self, url, key, pin=None, allow_http=False, sleep=time.sleep):
        bad_url = "the url must look like https://host or https://host:port"
        try:
            u = urlsplit(url)
            port = u.port
        except ValueError:
            raise ConsoleError(bad_url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username:
            raise ConsoleError(bad_url)
        if u.scheme == "http" and not allow_http and not is_loopback(u.hostname):
            raise ConsoleError("plain http to this address would send the key unencrypted. Use https, "
                               "or set allowHttp if the path to it is already encrypted")
        if pin and u.scheme != "https":
            raise ConsoleError("pin only applies to an https url")
        self.u, self.key, self.sleep = u, key, sleep
        # always given to http.client, which would otherwise read the end of an IPv6 address as a port
        self.port = port if port is not None else (443 if u.scheme == "https" else 80)
        self.pin = url_safe_pin(pin) if pin else None
        self.conn = None

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def _connect(self):
        if self.u.scheme == "http":
            conn = http.client.HTTPConnection(self.u.hostname, self.port, timeout=60)
        else:
            if self.pin:  # self-signed certificate: trust only the pinned key, checked below
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            else:
                ctx = ssl.create_default_context()
            # The rule warns that old Pythons skipped certificate checks. Here the context is explicit:
            # full verification, or the pin check below before anything is sent.
            conn = http.client.HTTPSConnection(self.u.hostname, self.port, timeout=60, context=ctx)  # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected
        try:
            conn.connect()
            if self.pin and not hmac.compare_digest(spki_pin(conn.sock.getpeercert(binary_form=True)), self.pin):
                raise ConsoleError("the server's fingerprint does not match pin; the key was not sent")
        except BaseException:
            conn.close()
            raise
        conn.auto_open = 0  # never reconnect without the check above
        return conn

    def _send(self, target):
        """One GET on the kept-open connection. Returns (response, body)."""
        while True:
            reused = self.conn is not None
            try:
                if not reused:
                    self.conn = self._connect()
                self.conn.request("GET", target, headers={"Authorization": "Bearer " + self.key,
                                                          "Accept": "application/json",
                                                          "User-Agent": "dune-storage-inventory"})
                res = self.conn.getresponse()
                body = res.read(MAX_BODY + 1)
                if len(body) <= MAX_BODY and res.length:  # fewer bytes than announced
                    raise http.client.IncompleteRead(body, res.length)
            except (OSError, http.client.HTTPException) as e:
                self.close()
                if reused:  # the console may have closed an idle connection: once more on a new one
                    continue
                raise ConsoleError("could not reach the console (%s: %s)" % (type(e).__name__, e))
            if len(body) > MAX_BODY:
                self.close()
                raise ConsoleError("the console's answer is over %d MB; nothing was saved" % (MAX_BODY >> 20))
            if res.will_close or not res.isclosed():
                self.close()
            return res, body

    def wait(self, seconds):
        """The pause after a "slow down" answer. A caller with a limit of its own (the hosted collector's pass) overrides this to refuse a
        wait that would go past it; here it is a plain sleep."""
        self.sleep(seconds)

    def get(self, path, params=None):
        """Return (status, parsed JSON or None). Waits when the console asks us to slow down."""
        target = self.u.path.rstrip("/") + path + ("?" + urlencode(params) if params else "")
        for _ in range(20):
            res, body = self._send(target)
            if res.status == 429:
                wait = res.getheader("retry-after", "")
                self.wait(min(int(wait) if re.fullmatch(r"[0-9]{1,6}", wait) else 60, MAX_WAIT))
                continue
            if res.status == 401:
                raise ConsoleError("the console refused the key (401): wrong, disabled or expired")
            try:
                return res.status, json.loads(body)
            except (ValueError, RecursionError):  # not JSON, or nested too deeply to read
                return res.status, None
        raise ConsoleError("the console kept asking to slow down; try again later")

    def read(self, path, want, params=None, need_supported=False):
        """GET that must succeed and hold a list under `want`; with need_supported, also say so."""
        status, data = self.get(path, params)
        if status == 403:
            raise ConsoleError("the key may not read %s (403)" % path)
        if status == 200 and isinstance(data, dict):
            # the console answers 200 with an empty list when its database cannot be read
            can = data.get("capabilities")
            if data.get("supported") is False or (isinstance(can, dict) and can.get("bases") is False):
                raise ConsoleError("the console says it cannot read %s (database query failed or not "
                                   "supported); try again later, or update the console" % path)
        if (status != 200 or not isinstance(data, dict) or not isinstance(data.get(want), list)
                or (need_supported and data.get("supported") is not True)):
            raise ConsoleError("unexpected answer from %s (HTTP %s)" % (path, status))
        return data[want]


# ---------- what we read ----------

def is_id(value):
    """Plain digits only: ids go into request paths."""
    return re.fullmatch(r"[0-9]+", str(value)) is not None


def owned_bases(console, character):
    found, page = {}, 0
    while page < 200:
        # q narrows the answer to this name; the server's totalCount is not relied on
        batch = console.read("/api/bases", "rows", {"q": character, "page": page, "pageSize": 50})
        new = {str(b.get("base_id")): b for b in batch if str(b.get("base_id")) not in found}
        found.update(new)
        page += 1
        if not new:
            break
    else:
        raise ConsoleError("the base list did not end")
    mine = [b for b in found.values() if str(b.get("owner_name", "")).casefold() == character.casefold()]
    if not all(is_id(b.get("base_id")) for b in mine):
        raise ConsoleError("unexpected base id from the console")
    return mine


def in_game(base):
    """A base with no Sietch (partition 0, no map instance) is a leftover, not a base in the game."""
    return bool(base.get("partition_id")) and bool(base.get("partitionMap"))


def base_water(console, base_id):
    """The water tanks of one base as [{"stored", "capacity", "percent", "type"?, "count"?}], or None when the console cannot say (a
    console without the route, a key that may not read it, or an answer that is not a list of numbers). An empty list is None too:
    a base with no tank is "not reported", never zero. GET only; the three numbers are kept, with the kind of building (the console's
    own name for it) and how many there are, where the console gives them."""
    status, data = console.get("/api/bases/%s/water" % base_id)
    if status != 200 or not isinstance(data, dict) or data.get("supported") is not True or not isinstance(data.get("containers"), list):
        return None
    tanks = []
    for entry in data["containers"]:
        if not isinstance(entry, dict):
            return None
        stored, capacity = _amount(entry.get("stored")), _amount(entry.get("capacity"))
        if stored is None or capacity is None or stored < 0 or capacity < 0:
            return None
        percent = _amount(entry.get("percent"))
        if percent is None and capacity > 0:
            percent = round(stored / capacity * 100, 1)
        count = _amount(entry.get("count"))
        tanks.append({"stored": stored, "capacity": capacity, "percent": percent, "type": _tag(entry.get("type"), 40),
                      "count": count if count is not None and count >= 0 else None})
    return [{k: v for k, v in t.items() if v is not None} for t in tanks] or None


def water_totals(tanks):
    """(stored, capacity) added up over the buildings that hold water (cisterns and towers) of one base's water answer, or None when the
    answer names none of them. Windtraps make water and blood purifiers convert it: they are left out of the sums, and so is a kind this
    code does not know (a made-up total would be worse than none)."""
    held = [t for t in tanks or [] if re.sub(r"[^a-z]", "", str(t.get("type") or "").casefold()) in WATER_STORES]
    if not held:
        return None
    return sum(t["stored"] for t in held), sum(t["capacity"] for t in held)


def controller_ids(console, actor):
    """The player id the console itself ties to this character: the controllerId of its specs answer, which is the id a base's
    owner list names when the character was replaced (the actor id changes, the controller keeps its bases; issue 97). Only when
    the answer names this very actor. () when the console says it has nothing for this character (an answer that is not a
    server error). A transport failure or a server error (5xx) raises ConsoleError: the caller must not mistake "could not ask"
    for "has no other id" and rebuild without it. GET only."""
    status, data = console.get("/api/players/%s/specs" % str(int(str(actor))))
    if status >= 500:
        raise ConsoleError("the console could not answer the specs read (%d)" % status)
    player = data.get("player") if status == 200 and isinstance(data, dict) else None
    if not isinstance(player, dict) or str(player.get("actorId")) != str(actor) or not is_id(player.get("controllerId")):
        return ()
    return (str(int(str(player["controllerId"]))),)


def deleted_base_keys(console):
    """{(base id, name)} of the bases the console says belong to deleted characters; empty when it cannot say (the route
    needs Read on Players, so a key without it, or an older console, simply gets no answer). Only the id and the name of a
    base are kept: nothing about the deleted characters themselves. GET only."""
    try:
        status, data = console.get("/api/players/deleted-characters")
    except ConsoleError:
        return set()
    if status != 200 or not isinstance(data, dict) or data.get("supported") is not True:
        return set()
    groups = [c.get("bases") for c in data.get("characters") or [] if isinstance(c, dict)]
    groups.append((data.get("unattributed") or {}).get("bases") if isinstance(data.get("unattributed"), dict) else None)
    found = set()
    for group in groups:
        for asset in group if isinstance(group, list) else []:
            if isinstance(asset, dict) and asset.get("kind") == "base" and is_id(asset.get("id")):
                found.add((str(int(str(asset["id"]))), str(asset.get("name") or "")))
    return found


def parse_sietches(table, ids):
    """Pair the console's `sietches dimensions` table with its --ids output: {partition id: name}.

    The two are paired by position, so None if they do not have the same number of rows."""
    clean = lambda text: re.sub(r"\x1b\[[0-9;]*m", "", str(text or ""))
    numbers = [line.strip() for line in clean(ids).splitlines() if line.strip().isdigit()]
    names = [m.group(1).strip() for m in (re.match(r"^\s*\d+\s+(.+?)\s+\((?:un)?set\)\s*$", line, re.I)
                                          for line in clean(table).splitlines()) if m]
    if len(numbers) != len(names):
        return None
    # paired row for row first; a row with no name is dropped only afterwards
    return {number: name for number, name in zip(numbers, names) if name.lower() != UNSET}


def sietch_advice(status, data):
    """Why a Sietch lookup failed and what to do, or None if the answer is usable."""
    by_hand = 'set "sietches" in server.json'
    if status == 403:
        return "(HTTP 403); give the key Read on Sietches, or " + by_hand
    if status >= 500:
        return "(HTTP %s, an error in the console); try again later, or %s" % (status, by_hand)
    if status != 200 or not isinstance(data, dict):
        return "(unexpected answer, HTTP %s); %s" % (status, by_hand)
    if data.get("exitCode") not in (0, None):
        return "(the console's Sietch command failed, exit code %s); check it on the console, or %s" % (
            data.get("exitCode"), by_hand)
    return None


def sietch_names(console, partition_maps, warnings):
    names = {}
    for partition_map in sorted(partition_maps):
        outputs = []
        for params in ({"map": partition_map}, {"map": partition_map, "ids": "1"}):
            status, data = console.get("/api/sietches/dimensions", params)
            advice = sietch_advice(status, data)
            if advice:
                warnings.append("Sietch names for %s not available %s" % (partition_map, advice))
                break
            outputs.append(data.get("stdout", ""))
        if len(outputs) == 2:
            paired = parse_sietches(*outputs)
            if paired is None:
                warnings.append("Sietch names for %s not available (the console's names and partition numbers "
                                'do not pair up); set "sietches" in server.json' % partition_map)
                continue
            for partition, name in paired.items():
                names[(partition_map, partition)] = name
    return names


def base_owners(console, base_id):
    """The player ids that own a base (rank 1 on its permission list). Nothing else from the list is kept."""
    status, data = console.get("/api/bases/%s/permissions" % base_id)
    if status == 403:
        raise ConsoleError("the key may not read who owns a base (403); give it Read on Bases")
    entries = data.get("entries") if (status == 200 and isinstance(data, dict)
                                      and data.get("supported") is True) else None
    if not isinstance(entries, list) or not all(
            isinstance(e, dict) and is_id(e.get("playerId")) and type(e.get("rank")) is int for e in entries):
        raise ConsoleError("the console could not say who owns a base (HTTP %s); try again later, or "
                           "update the console" % status)
    return {str(int(str(e["playerId"]))) for e in entries if e["rank"] == 1}


def players_named(console, character):
    """The ids of the players whose character has exactly this name, ignoring case. Empty if the console
    cannot say: a fetch without "playerId" does not depend on this list."""
    status, data = console.get("/api/bases/permission-candidates", {"q": character, "limit": 100})
    rows = data.get("rows") if status == 200 and isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    found = {str(row.get("playerId")) for row in rows if isinstance(row, dict) and is_id(row.get("playerId"))
             and str(row.get("name", "")).casefold() == character.casefold()}
    return sorted(found, key=int)


def refuse_shared_name(console, character, mine):
    """A base list names an owner without an id, so with two players of one name the user has to choose."""
    players = players_named(console, character)
    if len(players) < 2:
        return
    owned = {player: [] for player in players}
    try:
        for b in mine:
            name = b.get("name") or ""
            for owner in base_owners(console, str(b["base_id"])):
                if owner in owned:
                    owned[owner].append("unnamed" if name in UNNAMED else str(name))
        lines = ["  playerId %s: %d base%s%s" % (
            player, len(names), "" if len(names) == 1 else "s", " (%s)" % ", ".join(names) if names else "")
            for player, names in owned.items()]
    except ConsoleError as e:
        lines = ["  playerId %s" % player for player in players]
        lines.append("  Their bases could not be listed: %s" % e)
    raise ConsoleError("%d players on this server are named %s, and the base list does not say which of "
                       'them owns a base. Add your "playerId" to server.json:\n%s'
                       % (len(players), character, "\n".join(lines)))


TEMPLATE_ID = re.compile(r"[-A-Za-z0-9_.]{1,100}")


def slot_wear(slot):
    """(durability percent or None, number of applied augments) of one slot as the console reports it. The percent is only
    given when both numbers are there and the maximum is above zero: a missing number is "not reported", never 0% or 100%."""
    current, maximum = _amount(slot.get("currentDurability")), _amount(slot.get("maxDurability"))
    percent = None
    if current is not None and maximum is not None and maximum > 0 and current >= 0:
        percent = round(min(current / maximum, 1) * 100, 1)
    augments = slot.get("augments")
    return percent, len([a for a in augments if isinstance(a, dict)]) if isinstance(augments, list) else 0


def stacks_by_grade(console, base_id, box_id, wear=None):
    """{(item id, grade): [quantity, stacks]} for one box, or None if it no longer exists. A quantity (or a grade) that is no usable
    number (see _whole: in the range of platform ids, negative, not whole) makes that item and grade's quantity None, "not reported", and
    a grade that is none makes its grade None: nothing is guessed, and the box's other items are read as usual (issue 379).

    When wear is a dict it is filled with {(item id, grade): [lowest durability percent or None, augments]}: the worst
    stack of each kind and how many augments sit on all of them. Reading it needs no further request."""
    status, data = console.get("/api/bases/%s/containers/%s" % (base_id, box_id))
    if status == 200 and isinstance(data, dict) and data.get("supported") and data.get("found") is False:
        return None
    if (status != 200 or not isinstance(data, dict) or not data.get("supported")
            or not isinstance(data.get("inventories"), list)):
        raise ConsoleError("unexpected answer for box %s (HTTP %s)" % (box_id, status))
    found = collections.defaultdict(lambda: [0, 0])
    for inventory in data["inventories"]:
        for slot in inventory["slots"]:
            grade = _whole(slot.get("qualityLevel") or 0)  # None: a grade that is no usable number (issue 379), the stack is carried as not reported
            key = (str(slot["templateId"]), grade)
            entry = found[key]
            quantity = _whole(slot.get("quantity")) if grade is not None else None
            entry[0] = None if quantity is None or entry[0] is None else entry[0] + quantity
            entry[1] += 1
            if wear is not None:
                percent, augments = slot_wear(slot)
                seen = wear.setdefault(key, [None, 0])
                if percent is not None and (seen[0] is None or percent < seen[0]):
                    seen[0] = percent
                seen[1] += augments
    for entry in found.values():
        if entry[0] is not None and _amount(entry[0]) is None:
            entry[0] = None  # the sum of usable quantities can itself land in the range of platform ids
    return found


def vehicle_modules(value):
    """The parts of a vehicle from its list row, as [{item, name, condition, max_condition, condition_percent, estimated}] (at most 80). The part's
    template key goes under item (the console's own key for it, templateId, ends in "id" and is refused); a part with no usable key is dropped."""
    out = []
    for m in value[:MAX_VEHICLE_MODULES] if isinstance(value, list) else []:
        item = _tag(m.get("templateId", m.get("item")), 100) if isinstance(m, dict) else None
        if not item:
            continue
        row = {"item": item, "name": _label(m.get("name"), 80), "condition": _amount(m.get("condition")), "max_condition": _amount(m.get("maxCondition")),
               "condition_percent": _amount(m.get("conditionPercent")), "estimated": m.get("maxInferred") if isinstance(m.get("maxInferred"), bool) else None}
        out.append({k: v for k, v in row.items() if v is not None})
    return out


def vehicle_cargo(console, vehicle_id):
    """The cargo hold of one vehicle as {"maxSlots", "usedSlots", "items": [...]}, or None when the console cannot say (a
    key that may not read vehicles, an older console, a vehicle with no hold, an answer that is not a hold). An empty hold
    is an empty list, not None. Items are grouped like a box: one row per item and grade, with the lowest durability
    percent, the number of applied augments and the slot numbers the stacks sit in. The hold's volume (maxVolume, and currentVolume
    with volumeComplete saying whether every item's volume was known) is carried when the console gives it. GET only; no item id or
    inventory id is kept."""
    if not is_id(vehicle_id):
        return None
    status, data = console.get("/api/vehicles/%s/storage" % vehicle_id)
    if (status != 200 or not isinstance(data, dict) or data.get("supported") is not True or data.get("found") is not True
            or not isinstance(data.get("slots"), list)):
        return None
    groups = collections.OrderedDict()
    for slot in data["slots"]:
        if not isinstance(slot, dict) or not TEMPLATE_ID.fullmatch(str(slot.get("templateId", ""))):
            return None
        quantity, grade = _amount(slot.get("quantity")), _amount(slot.get("qualityLevel"))
        if quantity is None or quantity < 0 or (grade is None and _num(slot.get("qualityLevel")) is not None):
            return None  # a figure that was dropped makes the hold "not reported": never a stack under the wrong grade
        grade = grade or 0
        key = (str(slot["templateId"]), int(grade))
        row = groups.setdefault(key, {"templateId": key[0], "qualityLevel": key[1], "quantity": 0, "stackCount": 0})
        row["quantity"] += int(quantity)
        row["stackCount"] += 1
        place = _amount(slot.get("positionIndex"))
        if place is not None and place >= 0 and place == int(place) and len(row.setdefault("slots", [])) < MAX_CARGO_SLOTS:
            row["slots"].append(int(place))
        percent, augments = slot_wear(slot)
        if percent is not None and percent < row.get("lowestDurabilityPercent", 101):
            row["lowestDurabilityPercent"] = percent
        if augments:
            row["augmentCount"] = row.get("augmentCount", 0) + augments
    for row in groups.values():
        if "slots" in row:
            row["slots"].sort()
    out = {"items": sorted(groups.values(), key=lambda r: (r["templateId"], r["qualityLevel"]))}
    for key in ("maxSlots", "usedSlots"):
        value = _amount(data.get(key))
        if value is not None and value >= 0:
            out[key] = int(value)
    for key in ("maxVolume", "currentVolume"):
        value = _amount(data.get(key))
        if value is not None and value >= 0:
            out[key] = value
    if "maxVolume" in out and isinstance(data.get("volumeComplete"), bool):
        out["volumeComplete"] = data["volumeComplete"]
    return out


def fetch(console, character, grades=True, sietch_override=None, progress=lambda text: None, player_id=None,
          bases_optional=False, also_ids=()):
    """Everything the character owns on this server, as a feed. All or nothing.

    player_id tells apart players who share the character name. It is not put in the feed.
    bases_optional (the hosted collector only, with a player id it has matched to the viewer's Steam id): a character that owns
    no base gets a feed with no bases and no storage, and a warning, instead of an error (issue 92). Bases are still only those
    whose permission list names this exact player id.
    also_ids (the hosted collector, from a link row the operator wrote): further player ids the operator has confirmed are the
    same person (a character that was replaced keeps the player id its bases were built under); a base counts when its owner
    list names the player id or any of these (issue 97)."""
    try:
        return _fetch(console, character, grades, sietch_override, progress, player_id, bases_optional, also_ids)
    finally:
        console.close()


def server_title(console, progress):
    """The game server's own name, or None. It needs a key that may read the server status
    (scope server:read); without one the page uses the label from server.json. Everything else is
    already read, so a failure here only leaves the name out."""
    try:
        status, data = console.get("/api/server/status")
    except ConsoleError:
        return None
    if status in (403, 404):
        progress('  Server name: the key may not read it (it needs server:read); the page uses "label"')
        return None
    try:
        title = data["data"]["summary"]["title"]
    except (KeyError, TypeError):
        return None
    return _text(title, 200) or None  # a title shaped like a platform id is left out (issue 238)


# ---------- the character's own numbers, for the private portal ----------

def _num(value):
    """A finite number from a number or a numeric text (the console sends big counts as text), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,18}", value.strip()):
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,15}\.[0-9]{1,6}", value.strip()):
        value = float(value)
    if not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        return None
    return int(value) if float(value).is_integer() else round(value, 2)


def _pair(value):
    """Two finite numbers (the frostbite thresholds) as a list, else None."""
    if not isinstance(value, list) or len(value) != 2:
        return None
    nums = [_amount(v) for v in value]
    return nums if None not in nums else None


def _read_capable(console, path, capability, params=None):
    """The answer of a read route that says it can do it, else None (refused, missing or unsupported)."""
    status, data = console.get(path, params)
    can = data.get("capabilities") if isinstance(data, dict) else None
    if status != 200 or not isinstance(can, dict) or can.get(capability) is not True:
        return None
    return data


def _same_id(value, pinned):
    """True when value is the id `pinned` (plain digits, any leading zeros, at most 20 digits: a longer text is never an id here)."""
    return is_id(value) and len(str(value)) <= 20 and str(int(str(value))) == pinned


def _find_player(console, character, progress, what, actor_id=None):
    """(player id, search row) of the one player with exactly this character name, or None, saying why.

    With actor_id (the hosted collector, which has already matched the viewer's Steam id to this actor), the name is only a search
    term to find the row: the answer is always that actor, and the row counts only when its own actor_id IS that actor (a namesake's
    row is never used, so nothing of a namesake can reach the result). A search that fails or answers oddly gives that actor with an
    empty row (the reads that follow go to the actor's own routes). Without the id the name must belong to exactly one player.

    The id only ever goes into request paths; it is never saved."""
    pinned = str(int(str(actor_id))) if actor_id is not None else None
    status, data = console.get("/api/players/search", {"q": character})
    if status in (403, 404):
        progress("  %s: the key may not read players (it needs players:read), so the portal leaves them out" % what if not pinned
                 else "  %s: the player search was refused; the reads go to the character's own routes" % what)
        return (pinned, {}) if pinned else None  # pinned: the reads below go to the id's own routes and say for themselves
    rows = data.get("rows") if status == 200 and isinstance(data, dict) else None
    if not isinstance(rows, list):
        progress("  %s: unexpected answer from /api/players/search, left out" % what)
        return (pinned, {}) if pinned else None  # pinned: a search that fails (a 5xx, an odd answer) does not drop the tabs
    if pinned:
        own = [r for r in rows if isinstance(r, dict) and _same_id(r.get("actor_id"), pinned)]
        return pinned, (own[0] if own else {})
    wanted = character.strip().casefold()
    mine = [r for r in rows if isinstance(r, dict) and is_id(r.get("actor_id"))
            and str(r.get("character_name", "")).strip().casefold() == wanted]
    ids = sorted({str(r["actor_id"]) for r in mine}, key=int)
    if len(ids) != 1:
        progress("  %s: %s with the character name, so none was read" % (
            what, "no player" if not ids else "%d players share it" % len(ids)))
        return None
    return ids[0], next(r for r in mine if str(r["actor_id"]) == ids[0])


def player_status(console, character, progress=lambda text: None, actor_id=None):
    """XP, level, health, hydration, spice addiction, intel and the wallet of this character, as a small dict.

    Needs a key that may read players (players:read). Returns None, and says why through progress, when it
    cannot be read; this never stops a fetch. Only these numbers are kept: the player list holds more about
    other players, and none of it is copied."""
    try:
        found = _find_player(console, character, progress, "Level, XP and vitals", actor_id)
        if not found:
            return None
        base = "/api/players/%s/" % found[0]
        out = {}
        progression = _read_capable(console, base + "progression", "progression")
        if progression:
            out.update(xp=_amount(progression.get("xp")), level=_amount(progression.get("level")),
                       unspentSkillPoints=_amount(progression.get("unspentSkillPoints")),
                       totalSkillPoints=_amount(progression.get("totalSkillPoints")))
        vitals = _read_capable(console, base + "vitals", "vitals")
        if vitals:
            out.update(health=_amount(vitals.get("currentHealth")), maxHealth=_amount(vitals.get("maxHealth")),
                       maxHealthEstimated=vitals.get("maxHealthEstimated") is True,
                       hydration=_amount(vitals.get("hydration")), maxHydration=_amount(vitals.get("maxHydration")),
                       spiceAddiction=_amount(vitals.get("spiceAddictionLevel")),
                       maxSpiceAddiction=_amount(vitals.get("maxSpiceAddictionLevel")),
                       # The 1.6 mechanics (the console's own words, read as Tau reads them): Cold and its frostbite, and heat.
                       coldLevel=_amount(vitals.get("coldLevel")), maxColdLevel=_amount(vitals.get("maxColdLevel")),
                       maxColdLevelEstimated=vitals.get("maxColdLevelEstimated") if isinstance(vitals.get("maxColdLevelEstimated"), bool) else None,
                       frostbiteStage=_amount(vitals.get("frostbiteStage")), frostbiteStageName=_text(vitals.get("frostbiteStageName"), 24),
                       frostbiteStacks=_amount(vitals.get("frostbiteStacks")), frostbiteThresholds=_pair(vitals.get("frostbiteThresholds")),
                       heatExhaustion=_amount(vitals.get("heatExhaustion")), maxHeatExhaustion=_amount(vitals.get("maxHeatExhaustion")),
                       sunstroke=vitals.get("sunstroke") if isinstance(vitals.get("sunstroke"), bool) else None)
        intel = _read_capable(console, base + "intel", "intel")
        if intel:
            out.update(intel=_amount(intel.get("intel")), maxIntel=_amount(intel.get("maxIntel")))
        coin = _read_capable(console, base + "solaris-coin", "solarisCoin")
        if coin:
            out["solarisBackpack"] = _amount(coin.get("total"))
        ice = _read_capable(console, base + "processed-ice", "processedIce")  # the new currency, "Ice in backpack" next to Solari
        if ice:
            out["iceBackpack"] = _amount(ice.get("total"))
        wallet = console.get(base + "currency")[1]
        rows = wallet.get("rows") if isinstance(wallet, dict) and isinstance(wallet.get("rows"), list) else []
        labels, wallet_rows = [], []
        solari_seen = False  # the first Solari row decides: a later row is never taken in place of one whose balance was left out
        for row in rows:
            if not isinstance(row, dict):
                continue
            # a balance in the range of platform ids is no amount (issue 303): the field is left out, the other rows are kept
            label, balance = str(row.get("label", "")).casefold(), _amount(row.get("balance"))
            labels.append((_label(row.get("label"), 40) or "?").casefold())  # printed below: a label shaped like an id is not
            first_solari = "house" not in label and "solari" in label and not solari_seen
            solari_seen = solari_seen or first_solari
            if balance is None:
                continue
            # every currency the route lists, by its label and balance (the route's own currency key is not kept)
            if _label(row.get("label"), 40) and len(wallet_rows) < MAX_CURRENCIES:
                wallet_rows.append({"label": _label(row.get("label"), 40), "balance": balance})
            if "house" in label:
                out.setdefault("houseCredit", balance)
            elif first_solari:
                out["solarisWallet"] = balance
        if wallet_rows:
            out["currencies"] = wallet_rows
        if "solarisWallet" not in out:
            if solari_seen:
                progress("  Wallet: the Solari row's balance is no amount and was left out")
            else:
                progress("  Wallet: no Solari row found (the console names its rows: %s)" % (", ".join(labels) or "none"))
        out = {k: v for k, v in out.items() if v is not None}
        out["observedAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        return out
    except ConsoleError as e:
        progress("  Level, XP and vitals: %s, left out" % e)
        return None
    except (AttributeError, TypeError, ValueError, RecursionError) as e:
        progress("  Level, XP and vitals: the answer could not be used (%s), left out" % type(e).__name__)
        return None


# ---------- the character's own tabs, for the private portal ----------

STEAM_TEXT = re.compile(r"7656119[0-9]{10}")  # the shape of a 17-digit platform id, wherever it hides in a text
STEAM_LOW, STEAM_HIGH = 7656119 * 10 ** 10, 7656120 * 10 ** 10 - 1  # the same shape as a number


# An id written to look like something else is still an id to a reader (issue 359): other digits (full-width, Arabic-Indic and the like), a
# space, dash, dot, comma or any other mark between the digits, or a zero-width, combining or other invisible character inside the run. The
# text is tested again as a normalised copy: NFKC, every digit as 0-9, marks and invisible characters taken out, and whatever is no letter
# between two digits taken out.
# console_api.id_shaped and build_hosted.id_shaped are the same function (tests/test_collector_shaped_names.py pins the two together).
_BETWEEN_DIGITS = re.compile(r"(?<=[0-9])[\W_\u115f\u1160\u3164\uffa0]+(?=[0-9])")  # anything but a letter or a digit (and the blank Hangul letters)


def id_shaped(value):
    """True when the text holds the shape of a platform id as written, or once it is written plainly (see above): NFKC, a digit of any
    script (or style) as 0-9, marks and format and control characters taken out, then anything that is no letter between two digits taken
    out. Not a text: False. Not covered: a reversed id (behind a right-to-left override) and letters written for digits (O, l)."""
    if not isinstance(value, str):
        return False
    if STEAM_TEXT.search(value):
        return True
    text = unicodedata.normalize("NFKC", value)
    if not text.isascii():
        text = "".join("" if unicodedata.category(c) in ("Mn", "Me", "Cf", "Cc") else
                       str(unicodedata.digit(c, "")) if c.isdigit() else c for c in text)
    return bool(STEAM_TEXT.search(_BETWEEN_DIGITS.sub("", text)))


def _text(value, limit=80):
    """The console's text, trimmed and cut to `limit`, else None. A text shaped like a platform id is no text (issue 238): the hosted
    build refuses a whole dataset for one, so a name that holds one (a guild, a base, a vehicle, a character, a server) is dropped here,
    at the source, and only that one field is lost. The check runs on the whole trimmed text, before the cut (issue 302): an id that
    straddles the limit would otherwise keep up to 16 of its 17 digits, so a text that holds one anywhere is dropped whole, never cut."""
    text = value.strip() if isinstance(value, str) else None
    if text and id_shaped(text):
        return None
    return text[:limit] if text is not None else None


def _nameless(base):
    """True for a base the console gave no name (or the game's placeholder) and for one whose name was dropped because it holds the shape of
    a platform id: each is called "Unnamed base N" (N by the base's number, the same on the Bases tab and in the storage view), so that no two of
    one player's bases are told apart by nothing and the page cannot pair one with the other's containers (issue 304)."""
    name = base.get("name")
    return str(name or "").strip() in UNNAMED or (name is not None and _unshaped(name) is None)


def _numbering_key(player_id, character):
    """Whose numbers the reader keeps: the player's id when the caller has one (two players can have one character name), else the name."""
    if player_id is not None and is_id(player_id):
        return "id:" + str(int(str(player_id)))
    return "name:" + str(character or "").strip().casefold()


def _unnamed_numbers(console, who, bases):
    """{base id: N} for the nameless bases of `bases` (see _nameless): the number each is called by ("Unnamed base N"). The numbers are kept
    on the console reader per player (see _numbering_key, `who`), so the Bases tab and the storage view, which read their lists separately (and may list different
    bases, or in another order), give one base one number; a base seen for the first time takes the lowest number that no other nameless
    base holds and that no real name of a base in this list already says. Only a reader's own pass remembers them (nothing is written)."""
    book = vars(console).setdefault("_unnamed_book", {}).setdefault(who, {})
    real = {str(b.get("name")).strip().casefold() for b in bases if not _nameless(b) and b.get("name") is not None}
    for b in sorted((b for b in bases if _nameless(b)), key=lambda b: int(b["base_id"])):
        if str(b["base_id"]) not in book:
            n = 1
            while n in book.values() or ("unnamed base %d" % n) in real:
                n += 1
            book[str(b["base_id"])] = n
    return {str(b["base_id"]): book[str(b["base_id"])] for b in bases if _nameless(b)}


def _partition_fallback(partition, taken, odd=()):
    """The name of a Sietch the console gave none: "Partition N" for a short plain partition number (1 to 6 digits, so never an id), else
    "Partition (no number K)", K the place of that partition among the odd ones in `odd` (a sorted list), so two of them never share a name.
    The partition's own text is never shown unless it is that short plain number. When a real name (any text in `taken`, lower case) already
    reads the same, " (unnamed)" is added, and then " (unnamed 2)", " (unnamed 3)" and so on until no real name reads the same, so the
    fallback is never mistaken for a name somebody gave."""
    if re.fullmatch(r"[0-9]{1,6}", partition):
        base = "Partition %s" % partition
    else:
        base = "Partition (no number %d)" % (list(odd).index(partition) + 1 if partition in odd else 1)
    name, n = base, 0
    while name.casefold() in taken:
        n += 1
        name = "%s (unnamed%s)" % (base, "" if n == 1 else " %d" % n)
    return name


def _unshaped(value):
    """`value` unchanged, or None when it is shaped like a platform id (any type, checked as its text): for the names that are carried
    whole and uncut, which _text would trim. A dropped name leaves its field out; the caller never invents one."""
    return None if value is not None and id_shaped(str(value)) else value


TAG = re.compile(r"[A-Za-z0-9_.:-]{1,100}")  # a game's own name for a thing (a skill tag, an augment, a part, a state): one word, no spaces


def _tag(value, limit=100):
    """A game tag (Skills.Ability.AssaultSeeker, T1_Augment_X, VehicleBackup) as text, else None. A text shaped like a platform id is
    never a tag: the hosted build would refuse the whole dataset for one, so it is left out here, at the source."""
    text = value.strip() if isinstance(value, str) else ""
    return text if text and len(text) <= limit and TAG.fullmatch(text) and not id_shaped(text) else None


def _label(value, limit=80):
    """A name for people to read (a currency, a part, a kind of building) as text, else None; never one shaped like a platform id (_text
    already drops it; an empty text is None here, where _text keeps it)."""
    return _text(value, limit) or None


def _amount(value):
    """_num, but a number that is, or holds, a platform id is no amount (the hosted build refuses the dataset that holds one): one in the
    range whatever its sign, and one longer or negative whose digits hold the id shape anywhere (build_hosted.steam_number says the same)."""
    n = _num(value)
    if n is None:
        return None
    if STEAM_LOW <= abs(n) <= STEAM_HIGH or (isinstance(n, int) and STEAM_TEXT.search(str(abs(n)))):
        return None
    return n


def _whole(value):
    """A stack's quantity or grade as a whole number of at least 0, else None: _amount (so none in the range of platform ids, and none
    that holds the id shape), and neither negative nor a fraction. Used where the result is added up or carried as a count."""
    n = _amount(value)
    return int(n) if n is not None and n >= 0 and n == int(n) else None


def _iso(text):
    """The console's "2026-11-29 12:34:56.789+00" as "2026-11-29T12:34:56+00:00" (a browser cannot read the first), else None."""
    m = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})[ T]([0-9]{2}:[0-9]{2}:[0-9]{2})(?:\.[0-9]+)?(Z|[+-][0-9]{2}(?::?[0-9]{2})?)?",
                     str(text or "").strip())
    if not m:
        return None
    zone = m.group(3) or "Z"
    if zone != "Z":
        digits = zone[1:].replace(":", "")
        zone = "%s%s:%s" % (zone[0], digits[:2], digits[2:4] or "00")
    try:
        return datetime.datetime.fromisoformat("%sT%s%s" % (m.group(1), m.group(2), "+00:00" if zone == "Z" else zone)).isoformat()
    except ValueError:
        return None


def _augments(value):
    """The names of the augments on an item, as a list of game tags (at most 20, no repeats), or [] (an entry that is not a tag is dropped)."""
    out = []
    for entry in value[:60] if isinstance(value, list) else []:
        tag = _tag(entry)
        if tag and tag not in out:
            out.append(tag)
    return out[:20]


def player_inventory(console, base):
    """What the character carries ({"maxSlots", "maxVolume", "truncated", "rows"}) from GET <base>/inventory, or None.

    Row: item (the template key), name (the console's own, may be empty), category, stacks, quality, slot, kind (Backpack, Gear (worn), Loadout
    or Schematics), durability, maxDurability and augments (the game's names of the augments applied, at most 20; none when the
    console lists none). The console's item and inventory ids are not kept."""
    data = _read_capable(console, base + "/inventory", "inventory")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    out, cut = [], False
    for r in rows:
        if len(out) >= MAX_INVENTORY_ROWS:
            cut = True
            break
        item = _text(r.get("template_id"), 120) if isinstance(r, dict) else None
        if not item:
            continue
        row = {"item": item, "name": _text(r.get("item_name"), 120), "category": _text(r.get("category"), 60),
               "stacks": _amount(r.get("stack_size")), "quality": _amount(r.get("quality_level")), "slot": _amount(r.get("position_index")),
               "kind": INVENTORY_KINDS.get(_amount(r.get("inventory_type"))), "durability": _amount(r.get("current_durability")),
               "maxDurability": _amount(r.get("max_durability")), "augments": _augments(r.get("augments"))}
        out.append({k: v for k, v in row.items() if v not in (None, "", [])})
    # observedAt: when this read succeeded. A later dataset that could not read the route keeps the old section (the collector keeps the
    # old complete file), so this is the time of the LAST SUCCESSFUL gear read, which the Appearance tab shows apart from the picture's.
    return {"maxSlots": _amount(data.get("maxSlots")), "maxVolume": _amount(data.get("maxVolume")),
            "truncated": cut, "observedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "rows": out}


def player_reputation(console, base):
    """The character's standing with each faction from GET <base>/factions, as [{faction, reputation, rank, rankLimit}], or None.

    The answer also names the player by id; that is not kept. It does not say which faction the character stands with: the overview's
    faction does."""
    data = _read_capable(console, base + "/factions", "factions")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    out = []
    for r in rows:
        name = _text(r.get("faction_name"), 40) if isinstance(r, dict) else None
        if not name:
            continue
        row = {"faction": name, "reputation": _amount(r.get("reputation_amount")), "rank": _amount(r.get("estimated_rank")),
               "rankLimit": _amount(r.get("current_rank_limit"))}
        out.append({k: v for k, v in row.items() if v is not None})
    return out


def player_crafting(console, base):
    """The recipes the character has unlocked, from GET <base>/crafting-recipes: {"total", "unlocked", "truncated", "rows"} or None.

    The console lists its whole recipe catalog with an unlocked flag per row; only the unlocked rows are kept, with the catalog's
    size. Row: recipe (the recipe key), name, category, source, quality. The key is the console's own text, not an id of a player."""
    data = _read_capable(console, base + "/crafting-recipes", "craftingRecipes")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    mine = [r for r in rows if r.get("unlocked") is True]
    out = []
    for r in mine[:MAX_RECIPE_ROWS]:
        row = {"recipe": _text(r.get("recipeId"), 120), "name": _text(r.get("displayName"), 120), "category": _text(r.get("category"), 40),
               "source": _text(r.get("source"), 40), "quality": _amount(r.get("qualityLevel"))}
        if row["recipe"] or row["name"]:
            out.append({k: v for k, v in row.items() if v not in (None, "")})
    return {"total": len(rows), "unlocked": len(mine), "truncated": len(mine) > MAX_RECIPE_ROWS, "rows": out}


def player_building_sets(console, base):
    """The building sets the character owns or has waiting, from GET <base>/building-unlocks: {"total", "owned", "pending", "truncated",
    "rows"} or None (also when the console cannot tell ownership, so a page never reads "none owned" from "unknown").

    Row: item (the set's key), name, group, status (Owned or Pending). Sets the character does not have are only counted."""
    data = _read_capable(console, base + "/building-unlocks", "buildingUnlockOwnership")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    mine = [r for r in rows if r.get("status") in ("Owned", "Pending")]
    out = []
    for r in mine[:MAX_BUILDING_SET_ROWS]:
        row = {"item": _text(r.get("itemId"), 120), "name": _text(r.get("name"), 120), "group": _text(r.get("group"), 60),
               "status": r["status"]}
        if row["item"] or row["name"]:
            out.append({k: v for k, v in row.items() if v not in (None, "")})
    return {"total": len(rows), "owned": sum(1 for r in mine if r["status"] == "Owned"),
            "pending": sum(1 for r in mine if r["status"] == "Pending"), "truncated": len(mine) > MAX_BUILDING_SET_ROWS, "rows": out}


def player_research(console, base):
    """The character's research, from GET <base>/research-items: {"total", "purchased", "missingUnlock", "truncated", "rows"} or None.

    The console lists every research item with a per-player state. Rows are the items the character has an entry for (any state but
    "Missing"): key, name, category, group, type, state, isNew and unlocked (purchased AND the unlock it pays for is in place).
    missingUnlock counts purchased items whose unlock is not in place (the console's own repair flag). No recipe or unlock id is kept."""
    data = _read_capable(console, base + "/research-items", "researchItems")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    mine = [r for r in rows if _text(r.get("unlockedState"), 20) not in (None, "", "Missing")]
    out = []
    for r in mine[:MAX_RESEARCH_ROWS]:
        row = {"key": _text(r.get("itemKey"), 120), "name": _text(r.get("displayName"), 120), "category": _text(r.get("category"), 40),
               "group": _text(r.get("productGroup"), 60), "type": _text(r.get("type"), 40), "state": _text(r.get("unlockedState"), 20),
               "isNew": r.get("isNew") if isinstance(r.get("isNew"), bool) else None,
               "unlocked": r.get("unlocked") if isinstance(r.get("unlocked"), bool) else None}
        if row["key"] or row["name"]:
            out.append({k: v for k, v in row.items() if v not in (None, "")})
    return {"total": len(rows), "purchased": sum(1 for r in rows if r.get("researchPurchased") is True),
            "missingUnlock": sum(1 for r in rows if r.get("needsUnlockRepair") is True), "truncated": len(mine) > MAX_RESEARCH_ROWS, "rows": out}


JOURNEY_GROUPS = ("story", "contract", "codex", "tutorial")
JOURNEY_UNTOUCHED = ("Incomplete", "Not Started", "Untracked")  # the console's words for a node the character has not progressed (seen live)


def player_journey(console, base):
    """The character's journey, from GET <base>/journey: {"story", "contract", "codex", "tutorial"}, each {"total", "complete", "truncated",
    "rows"}, or None.

    The console lists every node of its catalog with the character's state; rows are the nodes the character has progressed (anything
    but "Incomplete", "Not Started" or "Untracked"), in the console's own order. Row: name (the console's wording, the one Tau shows), key (the node's own text),
    depth, status, pendingReward. Node ids, parent ids and tag counts are not kept. A node the console's data file does not know
    (newer than its catalog) is worded from its key by the console."""
    data = _read_capable(console, base + "/journey", "journey")
    groups = data.get("rows") if data else None
    if not isinstance(groups, dict):
        return None
    out = {}
    for group in JOURNEY_GROUPS:
        rows = [r for r in groups.get(group) or [] if isinstance(r, dict)] if isinstance(groups.get(group), list) else []
        done = [r for r in rows if _text(r.get("status"), 20) not in (None, "") + JOURNEY_UNTOUCHED]
        kept = []
        for r in done[:MAX_JOURNEY_ROWS]:
            row = {"name": _text(r.get("name"), 120), "key": _text(r.get("rawName"), 120), "depth": _amount(r.get("depth")),
                   "status": _text(r.get("status"), 20), "pendingReward": True if r.get("pendingReward") is True else None}
            if row["name"] or row["key"]:
                kept.append({k: v for k, v in row.items() if v not in (None, "")})
        out[group] = {"total": len(rows), "complete": sum(1 for r in rows if r.get("complete") is True),
                      "truncated": len(done) > MAX_JOURNEY_ROWS, "rows": kept}
    return out


def player_customizations(console, base):
    """The cosmetics the character has unlocked or has waiting, from GET <base>/customizations: {"total", "unlocked", "pending",
    "groups", "truncated", "rows"} or None.

    None when the console cannot tell what the character owns (an older console, or a character with no customization library), so a
    page never reads "none unlocked" from "unknown". Row: item (the cosmetic's key), name, group, status (Unlocked or Pending); the
    others are only counted, per set in groups [{name, total, unlocked}]. Unlocked means unlocked in this character, not an account
    entitlement. The console's set ids are not kept."""
    data = _read_capable(console, base + "/customizations", "customizationOwnership")
    rows = data.get("rows") if data else None
    if not isinstance(rows, list):
        return None
    rows = [r for r in rows if isinstance(r, dict)]
    mine = [r for r in rows if r.get("status") in ("Unlocked", "Pending")]
    out = []
    for r in mine[:MAX_CUSTOMIZATION_ROWS]:
        row = {"item": _text(r.get("itemId"), 120), "name": _text(r.get("name"), 120), "group": _text(r.get("group"), 60), "status": r["status"]}
        if row["item"] or row["name"]:
            out.append({k: v for k, v in row.items() if v not in (None, "")})
    groups = {}
    for r in rows:
        name = _text(r.get("group"), 60) or "Other"
        total, unlocked = groups.get(name, (0, 0))
        groups[name] = (total + 1, unlocked + (1 if r.get("status") == "Unlocked" else 0))
    return {"total": len(rows), "unlocked": sum(1 for r in mine if r["status"] == "Unlocked"),
            "pending": sum(1 for r in mine if r["status"] == "Pending"),
            "groups": [{"name": n, "total": t, "unlocked": u} for n, (t, u) in sorted(groups.items())],
            "truncated": len(mine) > MAX_CUSTOMIZATION_ROWS, "rows": out}


def skill_label(module_id):
    """("Assault Seeker", "Ability") from "Skills.Ability.AssaultSeeker": the console names a skill by its id only."""
    if not isinstance(module_id, str) or not re.fullmatch(r"[A-Za-z0-9_.]{1,100}", module_id):
        return None
    parts = module_id.split(".")
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_", " ", parts[-1]).strip()
    return words, (parts[1] if len(parts) > 2 else "")


def _own(rows):
    """Only the rows the console itself marks as this player's own (Owner), whatever it was asked.

    None when rows exist but none says whose it is (an older console): then nothing can be told to be mine."""
    rows = [r for r in rows if isinstance(r, dict)]
    if rows and not any("relationship" in r for r in rows):
        return None
    return [r for r in rows if str(r.get("relationship", "")).casefold() == "owner"]


STORED_STATES = ("vehiclebackup", "vehiclerecovery")  # the game's lifecycle states of a vehicle that is kept, not standing in the world


def is_stored(vehicle):
    return str(vehicle.get("lifecycle_state", "")).strip().casefold() in STORED_STATES


def place_name(row):
    """Where a base or a vehicle stands, as a region name (tools/regions.py), from the console row's own map and position. The row's own
    `region`, if the console sent one, is not read: one rule, here. None when the row names no usable map."""
    return regions.region_of(_text(row.get("map")), _amount(row.get("x")), _amount(row.get("y")))


def keystone_list(rows):
    """The keystones of one specialization track as [{name, owned}] (the game's keystone names), or None when the console sent no list.

    A name shaped like a platform id is dropped here, at the source."""
    if not isinstance(rows, list):
        return None
    out = []
    for k in rows[:100]:
        name = _label(k.get("name"), 80) if isinstance(k, dict) else None
        if name:
            out.append({"name": name, "owned": k.get("owned") is True})
    return out


LOOK_NO_ACCOUNT = "  Character tabs: the look settings were not asked for: the character's search row has no account number"  # the look read is wanted (a reader is set up, the character is pinned) but cannot be asked (issue 402); a fixed sentence, no number or name
LOOK_LEFT_OUT = "  Character tabs: the look settings could not be read, left out"  # the one progress line for a look read that was made and gave nothing (the collector counts it, issue 399)


def portal_player(console, character, progress=lambda text: None, actor_id=None, look=None):
    """The character's own overview, bases, vehicles, skills, specializations and guild from the console, in the
    shape of a Player Portal feed ({"observedAt", "playtimeSeconds", "player": {...}}), or None.

    For an api server that has no portal feed. GET only; needs players:read (and bases and vehicles for those parts).
    Whatever one route cannot say is left out and named through progress; this never stops a fetch. Ids go only into
    request paths. Nothing about any other player is kept except the member names of your own guild.

    look: None, or a callable (tools/look_reader.Reader) that takes the character's account number and actor number and gives {"helmetShown",
    "eyesOfIbad", "items"} from the game database (what the Console's inventory route strips). It is called only for the one pinned character and
    only with the account number of that character's own search row and its actor number; its answer is already cut to the allow-list, and None leaves the part out."""
    try:
        found = _find_player(console, character, progress, "Character tabs", actor_id)
        if not found:
            return None
        pid, row = found
        base = "/api/players/%s" % pid
        overview = {"characterName": _unshaped(character.strip())}  # None (dropped below) for a name shaped like a platform id
        player = {"overview": overview}
        status, data = console.get(base)
        profile = data.get("player") if status == 200 and isinstance(data, dict) else None
        if actor_id is not None and isinstance(profile, dict) and not _same_id(profile.get("actor_id"), pid):
            progress("  Character tabs: the player profile is for a different character or names none, left out")
            return None  # a pinned read that the console answers for another id, or for none, is not used
        if isinstance(profile, dict):
            overview["faction"] = _text(profile.get("faction")) if profile.get("faction_assigned") is True else None
            if isinstance(profile.get("guild"), str):  # a profile without the key says nothing about a guild
                overview["guild"] = _text(profile["guild"])
            overview["map"] = _text(profile.get("map"))
        else:
            progress("  Character tabs: the player profile could not be read")
        online = str(row.get("online_status", "")).casefold()
        if online in ("online", "offline"):
            overview["online"] = online == "online"
        if _iso(row.get("last_seen")):
            overview["lastSeen"] = _iso(row.get("last_seen"))
        overview = {k: v for k, v in overview.items() if v is not None or k == "faction"}
        player["overview"] = overview

        specs = _read_capable(console, base + "/specs", "specs")
        if specs:
            tracks = [{"name": _text(t.get("track_type"), 40), "level": _amount(t.get("level")), "xp": _amount(t.get("xp_amount")),
                       "keystones": _amount(t.get("keystone_count")), "keystoneTotal": _amount(t.get("keystone_total")),
                       "keystoneList": keystone_list(t.get("keystones"))}
                      for t in specs.get("rows") or [] if isinstance(t, dict) and _text(t.get("track_type"), 40)]
            for track in tracks:  # a console that does not send the list says nothing about it: the key is left out, never an empty list
                if track["keystoneList"] is None:
                    del track["keystoneList"]
            skills = []
            modules = [m for m in specs.get("skillModules") or [] if isinstance(m, dict)]
            spent_of = lambda m: (lambda n: n if n is not None and n >= 0 else None)(_amount(m.get("skill_points_spent")))
            for m in modules:
                label = skill_label(m.get("module_id"))
                if label and not id_shaped(str(m.get("module_id"))):
                    # the console's key is module_id, which the hosted build refuses (a key that ends in "id"): carried as module
                    skills.append({"name": label[0], "type": label[1], "module": _tag(m.get("module_id")), "rank": _amount(m.get("level")),
                                   "maxRank": _amount(m.get("max_level")), "pointsSpent": spent_of(m)})
            # Skill points spent in skills, as the console stores them per module: given only when every module gives its number
            # (a missing one is not 0). It is not worked out from the earned and unspent points, which the game does not keep in step.
            spent = [spent_of(m) for m in modules]
            player["specializations"] = {"unspentSkillPoints": _amount(specs.get("unspentPoints")),
                                         "spentSkillPoints": sum(spent) if modules and all(n is not None for n in spent) else None,
                                         "tracks": [{k: v for k, v in t.items() if v is not None} for t in tracks],
                                         "skills": [{k: v for k, v in s.items() if v not in (None, "")} for s in skills]}
            if player["specializations"]["spentSkillPoints"] is None:
                del player["specializations"]["spentSkillPoints"]
        else:
            progress("  Character tabs: skills and specializations could not be read")

        for key, read, what in (("inventory", player_inventory, "carried items"), ("reputation", player_reputation, "faction reputation"),
                                 ("crafting", player_crafting, "crafting recipes"), ("buildingSets", player_building_sets, "building sets"),
                                 ("research", player_research, "research"), ("journey", player_journey, "journey"),
                                 ("customizations", player_customizations, "customizations")):
            try:  # each optional on its own: one that fails leaves only itself out
                part = read(console, base)
            except (ConsoleError, AttributeError, TypeError, ValueError, KeyError, RecursionError):
                part = None
            if part is not None:
                player[key] = part
            else:
                progress("  Character tabs: the %s could not be read, left out" % what)

        account = row.get("account_id") if isinstance(row, dict) else None
        wanted = look is not None and actor_id is not None  # a reader is set up and the character is pinned
        askable = bool(row) and is_id(account) and len(str(account)) <= 18 and is_id(pid) and len(str(pid)) <= 18
        if wanted and not askable:
            progress(LOOK_NO_ACCOUNT)  # skipped, and now it says so (issue 402): without it "the read failed", "the game stores nothing" and "never asked" look the same
        if wanted and askable:
            # the row is this actor's own (_find_player): the account is this character's, and the query takes both, so a second character of
            # the same account (a deleted or re-created one) can never add to or replace this one's look
            seen = look(int(str(account)), int(str(pid)))
            if isinstance(seen, dict):
                seen = dict(seen, observedAt=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
                player["look"] = seen
            else:
                progress(LOOK_LEFT_OUT)

        vehicles = _read_capable(console, base + "/vehicles", "vehicles", {"access": "owner"})
        mine = _own(vehicles["rows"]) if vehicles and isinstance(vehicles.get("rows"), list) else None
        if mine is not None:
            player["vehicles"] = [{"type": _text(v.get("type")) or "Vehicle", "name": _text(v.get("name")) or "", "ownership": "Owned",
                                   "condition_percent": _amount(v.get("condition_percent")),
                                   "condition_estimated": v.get("condition_estimated") is True,
                                   "fuel_percent": _amount(v.get("fuel_percent")), "map": _text(v.get("map")),
                                   # fuel held and tank size (max_fuel is null when the console cannot tell the tank), the game's state for the
                                   # vehicle (Travel, VehicleBackup, VehicleRecovery ...), when it was stored, and its parts
                                   "fuel": _amount(v.get("current_fuel", v.get("fuel"))), "max_fuel": _amount(v.get("max_fuel")),
                                   "lifecycle_state": _tag(v.get("lifecycle_state"), 40), "stored_at": _iso(v.get("stored_at")),
                                   # why a recovery vehicle is stored (the console says it only for those); a vehicle that is stored has no position
                                   "stored_reason": _label(v.get("stored_reason"), 60),
                                   "modules": vehicle_modules(v.get("modules")),
                                   # where it stands, as a name; worked out here from the console's own map and position (read from the console's row, not
                                   # from the position keys above), never a coordinate. A stored vehicle is not in the world: no region.
                                   "region": None if is_stored(v) else place_name(v)}
                                  for v in mine]
            for shown in player["vehicles"]:  # a figure the console did not give is left out, never 0; the key is dropped
                for key in ("fuel", "max_fuel", "lifecycle_state", "stored_at", "stored_reason", "region"):
                    if shown[key] is None:
                        del shown[key]
                if not shown["modules"]:
                    del shown["modules"]
            blind = 0
            for shown, v in zip(player["vehicles"], mine):  # one read per standing own vehicle; a failure leaves only that cargo out
                if is_stored(v):
                    # a stored vehicle is in the backup or recovery list, not in the world: no cargo read
                    continue
                try:
                    cargo = vehicle_cargo(console, str(v.get("id", "")))
                except ConsoleError:
                    cargo = None
                if cargo is not None:
                    shown["cargo"] = cargo
                else:
                    blind += 1
            if blind:
                progress("  Character tabs: cargo could not be read for %d of %d vehicles" % (blind, len([v for v in mine if not is_stored(v)])))
        else:
            progress("  Character tabs: vehicles could not be read")

        bases = _read_capable(console, base + "/bases", "bases", {"access": "owner"})
        mine = _own(bases["rows"]) if bases and isinstance(bases.get("rows"), list) else None
        if mine is not None:
            live = [b for b in mine if in_game(b) and is_id(b.get("base_id"))]
            unnamed = _unnamed_numbers(console, _numbering_key(actor_id, character), live)
            water, blind = {}, 0
            for b in live:  # one read per base; one that fails leaves only that base's water out
                try:
                    tanks = base_water(console, str(b["base_id"]))
                except ConsoleError:
                    tanks = None
                if tanks:
                    water[str(b["base_id"])] = tanks
                else:
                    blind += 1
            if blind:
                progress("  Character tabs: water could not be read for %d of %d bases" % (blind, len(live)))
            totals = {k: water_totals(t) for k, t in water.items()}
            player["bases"] = [{"name": "Unnamed base %d" % unnamed[str(b["base_id"])] if str(b["base_id"]) in unnamed
                                else _text(b.get("name"), 120),
                                "type": _text(b.get("base_type")), "ownership": "Owned", "map": _text(b.get("map")),
                                "region": place_name(b),  # a name worked out from the console's own map and position, never a coordinate
                                "buildingCount": _amount(b.get("piece_count")), "placeableCount": _amount(b.get("placeable_count")),
                                "generatorCount": _amount(b.get("generatorCount")), "fuelCells": _amount(b.get("fuelCells")),
                                "generatorRuntimeSeconds": _amount(b.get("generatorRuntimeSeconds")),
                                # the most fuel the generators hold; false below means a floor (a generator with no cap is not counted)
                                "generatorFuelCapacity": _amount(b.get("generatorFuelCapacity")),
                                "generatorFuelCapacityComplete": b["generatorFuelCapacityComplete"] if isinstance(b.get("generatorFuelCapacityComplete"), bool) else None,
                                "generatorUnstockedCount": _amount(b.get("generatorUnstockedCount")),
                                "waterStored": (totals.get(str(b["base_id"])) or (None, None))[0],
                                "waterCapacity": (totals.get(str(b["base_id"])) or (None, None))[1],
                                "waterContainers": water.get(str(b["base_id"]))} for b in live]
            player["bases"] = [{k: v for k, v in b.items() if v is not None} for b in player["bases"]]
        else:
            progress("  Character tabs: bases could not be read")

        name = overview.get("guild")
        if name:
            own_ids = _own_ids(profile, pid) if actor_id is not None else None
            try:  # optional on top of optional: whatever goes wrong in the guild reads leaves only the guild's count and members out
                player["guild"] = _guild(console, name, progress, own_ids)
            except (ConsoleError, AttributeError, TypeError, ValueError, KeyError, RecursionError):
                progress("  Character tabs: the guild could not be read, only its name is kept")
                player["guild"] = {"name": name}
        try:  # optional on top of optional: whatever goes wrong here leaves only the board out
            board = _landsraad(console)
        except (ConsoleError, AttributeError, TypeError, ValueError, KeyError, RecursionError):
            board = None
        for key, read, what in (("exchangeStats", _exchange_stats, "exchange stats"), ("exchangeOverview", _exchange_items, "exchange items"),
                                ("marketBot", _market_bot, "exchange buyback settings"), ("serverInfo", _server_info, "server status")):
            try:  # each optional on its own: one that fails leaves only itself out
                part = read(console)
            except (ConsoleError, AttributeError, TypeError, ValueError, KeyError, RecursionError):
                part = None
            if part:
                player[key] = part
            else:
                progress("  Character tabs: the %s could not be read, left out" % what)
        if board:
            player["landsraad"] = board
        else:
            progress("  Character tabs: the Landsraad board could not be read (the key needs read on landsraad)")
        out = {"observedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "player": {k: v for k, v in player.items() if v is not None}}
        played = _amount(row.get("total_playtime_seconds"))
        if played is not None:
            out["playtimeSeconds"] = played
        return out
    except ConsoleError as e:
        progress("  Character tabs: %s, left out" % e)
        return None
    except (AttributeError, TypeError, ValueError, KeyError, RecursionError) as e:
        progress("  Character tabs: the answer could not be used (%s), left out" % type(e).__name__)
        return None


def _server_info(console):
    """What a player sees of the server: its state, the population and the maps that are up, in the shape of a portal
    feed's serverInfo. No address, port, container, battlegroup or listener is read."""
    status, data = console.get("/api/server/status")
    inner = data.get("data") if status == 200 and isinstance(data, dict) else None
    summary = inner.get("summary") if isinstance(inner, dict) else None
    if not isinstance(summary, dict):
        return None
    population = summary.get("population") if isinstance(summary.get("population"), dict) else {}
    out = {"overall": _text(summary.get("overall"), 40), "region": _text(summary.get("region"), 40), "mode": _text(summary.get("mode"), 40),
           "playersOnline": _amount(population.get("current")), "capacity": _amount(population.get("capacity"))}
    state = {k: v for k, v in out.items() if v is not None and v != ""}
    # the two server-wide figures keep their key when one was left out (not a usable number): a refresh that lost a key path would be held
    # as "poorer" for two passes for every player (issue 379); the page reads null as "not reported"
    for key in ("playersOnline", "capacity"):
        state.setdefault(key, None)
    servers = inner.get("gameServers") if isinstance(inner.get("gameServers"), list) else []
    maps = [{k: v for k, v in {"name": _text(g.get("map"), 60), "status": _text(g.get("status"), 40), "uptime": _text(g.get("uptime"), 40)}.items() if v}
            for g in servers[:20] if isinstance(g, dict) and _text(g.get("map"), 60)]
    if maps:
        state["maps"] = maps
    name = _text(summary.get("title"), 200)
    result = {k: v for k, v in {"name": name, "status": state or None}.items() if v}
    return result or None


def _exchange_stats(console):
    data = _read_capable(console, "/api/exchange/stats", "exchange")
    if not data:
        return None
    out = {k: _amount(data.get(k)) for k in ("totalListings", "playerListings", "botListings", "uniqueItems")}
    return {k: v for k, v in out.items() if v is not None} or None


def _exchange_items(console):
    """The first pages of the exchange's item list (lowest price, stock), in the console's own order, in the shape of a
    portal feed's exchangeOverview. At most 250 items; itemsTotal says how many there are."""
    items, total, complete = [], None, False  # complete: the last page read was a short one, so the list was read to its end
    for page in range(5):
        try:
            data = _read_capable(console, "/api/exchange/items", "exchange", {"page": page, "pageSize": 50})
        except ConsoleError:
            if not items:
                raise
            break  # keep the pages already read; itemsTotal still says how many there are
        rows = data.get("rows") if data else None
        if not isinstance(rows, list):
            break
        total = _amount(data.get("totalItems", data.get("totalCount"))) if total is None else total
        for r in rows:
            if isinstance(r, dict) and _text(r.get("display_name"), 120):
                # the prices and stock are set by other players, server-wide: a figure in the range of platform ids is left out (issue 303)
                items.append({"displayName": _text(r.get("display_name"), 120), "qualityLevel": _amount(r.get("quality_level")),
                              "listingCount": _amount(r.get("listing_count")), "totalUnits": _amount(r.get("total_stock")),
                              "lowestPrice": _amount(r.get("lowest_price"))})
        if len(rows) < 50:
            complete = True
            break
    if not items:
        return None
    out = {"available": True, "evaluatedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "items": [{k: v for k, v in i.items() if v is not None} for i in items[:250]]}
    # the console's own total, else the number of items read only when the whole list was read: a total that was dropped (or never sent)
    # for a list cut at 250 items is "not reported", never the number read (that would understate it)
    if total is not None:
        out["itemsTotal"] = total
    elif complete:
        out["itemsTotal"] = len(items)
    return out


def _market_bot(console):
    """The server's buyback settings. Nothing says which listings are yours, so no listings or history are claimed."""
    data = _read_capable(console, "/api/exchange/market", "exchangeMarket")
    buyback = data.get("buyback") if data else None
    if not isinstance(buyback, dict):
        return None
    out = {"enabled": buyback.get("enabled") if isinstance(buyback.get("enabled"), bool) else None, "buybackPercent": _amount(buyback.get("buybackPercent")),
           "buybackPriceBasis": _text(buyback.get("buybackPriceBasis"), 60), "maxBuys": _amount(buyback.get("maxBuys")),
           "evaluatedAt": _iso(buyback.get("lastRunAt")), "lastRunStatus": _text(buyback.get("lastRunStatus"), 40)}
    return {k: v for k, v in out.items() if v is not None and v != ""}


def _landsraad(console):
    """The world's Landsraad board (term, houses, reward tiers) from the console's overview route, or None.

    The console has no route that says what YOUR character contributed, so none is claimed. Named fields only."""
    data = _read_capable(console, "/api/admin/landsraad", "landsraad")
    if not data or not isinstance(data.get("term"), dict) or not isinstance(data.get("tasks"), list):
        return None
    term = data["term"]
    out_term = {"termId": _text(str(term["term_id"]), 20) if term.get("term_id") is not None else None,
                "start_time": _iso(term.get("start_time")), "end_time": _iso(term.get("end_time")),
                "reigning_faction": _text(term.get("reigning_faction")), "active_decree": _text(term.get("active_decree")),
                "elected_decree": _text(term.get("elected_decree")), "winning_faction": _text(term.get("winning_faction"))}
    tasks = [{"task_id": str(t["task_id"]), "board_index": _amount(t.get("board_index")), "display_name": _text(t.get("display_name")),
              "goal_amount": _amount(t.get("goal_amount")), "faction_progress": _amount(t.get("faction_progress")),
              "completed": t.get("completed") is True, "winning_faction": _text(t.get("winning_faction")),
              "sysselraad": t.get("sysselraad") is True}
             for t in data["tasks"][:200] if isinstance(t, dict) and is_id(t.get("task_id"))]
    rewards = [{"task_id": str(r["task_id"]), "threshold": _amount(r.get("threshold")), "template_id": _text(r.get("template_id")),
                "amount": _amount(r.get("amount"))}
               for r in (data["rewards"] if isinstance(data.get("rewards"), list) else [])[:2000]
               if isinstance(r, dict) and is_id(r.get("task_id"))]
    board = {"term": {k: v for k, v in out_term.items() if v}, "tasks": tasks, "rewards": rewards}
    for read in (_landsraad_terms, _landsraad_decrees):
        try:  # each optional on its own: a console without these routes leaves only its own part out
            part = read(console)
        except (ConsoleError, AttributeError, TypeError, ValueError, KeyError, RecursionError):
            part = None
        if part:
            board.update(part)
    return board


def _name(value):
    """A faction, house or decree name for people to read; "None" (the game's word for no faction) and empty are no name."""
    text = _label(value, 80)
    return text if text and text.casefold() != "none" else None


def _flag(value):
    return value if isinstance(value, bool) else None


def _landsraad_terms(console):
    """The earlier terms of the Landsraad from the console's terms route: who reigned and won, the decrees, how many houses were
    taken, each faction's progress and the houses. Newest first, at most 12. Names and numbers only; the route's keys carry no id."""
    data = _read_capable(console, "/api/admin/landsraad/terms", "terms", {"limit": 12})
    rows = data.get("terms") if data else None
    if not isinstance(rows, list):
        return None
    terms = []
    for t in rows[:12]:
        number = _amount(t.get("number")) if isinstance(t, dict) else None
        if number is None or number < 0:
            continue
        out = {"number": number, "current": _flag(t.get("current")), "startsAt": _iso(t.get("startTime")), "endsAt": _iso(t.get("endTime")),
               "reigningFaction": _name(t.get("reigningFaction")), "activeDecree": _name(t.get("activeDecree")),
               "electedDecree": _name(t.get("electedDecree")), "winningFaction": _name(t.get("winningFaction")),
               "houseCount": _amount(t.get("houseCount")), "housesCompleted": _amount(t.get("housesCompleted"))}
        factions = [{"name": _name(f.get("name")), "progress": _amount(f.get("progress")), "housesWon": _amount(f.get("housesWon"))}
                    for f in (t["factions"] if isinstance(t.get("factions"), list) else [])[:12] if isinstance(f, dict)]
        houses = [{"name": _name(h.get("name")), "completed": _flag(h.get("completed")), "winningFaction": _name(h.get("winningFaction"))}
                  for h in (t["houses"] if isinstance(t.get("houses"), list) else [])[:40] if isinstance(h, dict)]
        out["factions"] = [{k: v for k, v in f.items() if v is not None} for f in factions if f["name"]]
        out["houses"] = [{k: v for k, v in h.items() if v is not None} for h in houses if h["name"]]
        terms.append({k: v for k, v in out.items() if v is not None})
    return {"terms": terms} if terms else None


def _landsraad_decrees(console):
    """The decree pool and the rotation from the console's decrees route: each decree's weight and whether it is switched off, in
    the rotation, active or elected, and the names the rotation holds."""
    data = _read_capable(console, "/api/admin/landsraad/decrees", "decrees")
    if not data:
        return None
    pool = []
    for d in (data["decrees"] if isinstance(data.get("decrees"), list) else [])[:100]:
        name = _name(d.get("name")) if isinstance(d, dict) else None
        if name:
            row = {"name": name, "weight": _amount(d.get("weight")), "disabled": _flag(d.get("disabled")),
                   "inRotation": _flag(d.get("inRotation")), "active": _flag(d.get("active")), "elected": _flag(d.get("elected"))}
            pool.append({k: v for k, v in row.items() if v is not None})
    rotation = [n for n in (_name(x) for x in (data["rotation"] if isinstance(data.get("rotation"), list) else [])[:100]) if n]
    out = {}
    if pool:
        out["decreePool"] = pool
    if rotation:
        out["rotation"] = rotation
    return out or None


MAX_GUILD_CANDIDATES = 5  # guilds of the viewer's guild name whose member lists a pinned read looks at, at most
GUILD_SEARCH_CAP = 50     # rows the console's guild search answers at most: a full answer may be missing guilds


def _own_ids(profile, pid):
    """The ids the console's guild member rows may name this character by: its actor id, and the controller and account ids its own
    profile (already shown to be for pid) carries. Plain digits, never zero, as text without leading zeros."""
    out = {pid}
    if isinstance(profile, dict):
        for key in ("player_controller_id", "account_id"):
            value = profile.get(key)
            if is_id(value) and len(str(value)) <= 20 and int(str(value)) != 0:
                out.add(str(int(str(value))))
    return out


def _guild_members(console, guild_id):
    """The member rows of one guild, or None when the route does not answer a list."""
    status, data = console.get("/api/guilds/%s/members" % guild_id)
    rows = data.get("rows") if status == 200 and isinstance(data, dict) else None
    return rows if isinstance(rows, list) else None


def _holds(members, own_ids):
    """True when one of the member rows names the character by one of its own ids (a name is never looked at)."""
    return any(isinstance(m, dict) and is_id(m.get("player_id")) and len(str(m["player_id"])) <= 20
               and str(int(str(m["player_id"]))) in own_ids for m in members)


def _guild(console, name, progress, own_ids=None):
    """Your guild: its name, member count and member names. Only when exactly one guild has this name.

    With own_ids (a read pinned to one character: the hosted collector) a name is only a way to find candidates: a guild counts only
    when its own member list names this character by one of its ids, and only when exactly one of the guilds with the name does. A
    search that holds only another guild of the same name, a member list that does not name the character (or names no ids at all, as
    a key without the right to see them gets), or a failing read gives the name alone: no count and no member is taken from any guild
    that was not shown to be the character's own. So do a search that came back full (it may be missing guilds), a guild of the name
    that cannot be asked about, and more than MAX_GUILD_CANDIDATES guilds of the name (none of their member lists is read then)."""
    guild = {"name": name}
    status, data = console.get("/api/guilds", {"q": name})
    rows = data.get("rows") if status == 200 and isinstance(data, dict) else None
    same = [g for g in rows or [] if isinstance(g, dict) and str(g.get("guild_name", "")).strip().casefold() == name.casefold()]
    if own_ids is not None:
        # A guild counts only when the candidates are known to be complete and every one of them was read: a search that may be cut, a
        # candidate that cannot be asked about, a failing member read or more candidates than we read all give the name alone, so that
        # no other guild can be taken for the viewer's by being the only one that could be checked.
        usable = [g for g in same if is_id(g.get("guild_id")) and len(str(g["guild_id"])) <= 20]
        ids = list(dict.fromkeys(str(int(str(g["guild_id"]))) for g in usable))  # a guild the search lists twice is one candidate
        if len(rows or []) >= GUILD_SEARCH_CAP or len(usable) != len(same) or len(ids) > MAX_GUILD_CANDIDATES:
            progress("  Character tabs: the guilds named like yours could not all be checked, so no member list or count was kept")
            return guild
        held = {}
        for gid in ids:
            members = _guild_members(console, gid)
            if members is None:
                progress("  Character tabs: a member list of a guild named like yours could not be read, so none was kept")
                return guild
            if _holds(members, own_ids):
                held[gid] = members
        if len(held) != 1:
            progress("  Character tabs: no one guild named like yours was shown to hold your character, so no member list or count was kept")
            return guild
        (gid, members), = held.items()
        g = next(g for g in usable if str(int(str(g["guild_id"]))) == gid)
        count = _amount(g.get("member_count"))
        if count is not None:
            guild["membershipCount"] = count
        guild["members"] = [{"name": _text(m.get("character_name"))} for m in members[:500]
                            if isinstance(m, dict) and _text(m.get("character_name"))]
        return guild
    if len(same) != 1 or not is_id(same[0].get("guild_id")):
        progress("  Character tabs: %s named like your guild, so its member list was not read" % (
            "no guild" if not same else "%d guilds" % len(same)))
        return guild
    count = _amount(same[0].get("member_count"))
    if count is not None:
        guild["membershipCount"] = count
    status, data = console.get("/api/guilds/%s/members" % same[0]["guild_id"])
    members = data.get("rows") if status == 200 and isinstance(data, dict) else None
    if isinstance(members, list):
        guild["members"] = [{"name": _text(m.get("character_name"))} for m in members[:500]
                            if isinstance(m, dict) and _text(m.get("character_name"))]
    else:
        progress("  Character tabs: the member list of your guild could not be read")
    return guild


def _fetch(console, character, grades, sietch_override, progress, player_id, bases_optional=False, also_ids=()):
    warnings = []
    character = character.strip()  # the console trims its search, so compare the same way
    mine = owned_bases(console, character)
    # whose bases these are is settled here, before anything inside them is read
    if player_id is not None:
        player_id = str(int(player_id))
        ids = {player_id} | {str(int(str(i))) for i in also_ids if is_id(i)}
        mine = [b for b in mine if ids & base_owners(console, str(b["base_id"]))]
        if not mine and bases_optional:
            warnings.append("No base owned by this character was found, so no storage is shown.")
        elif not mine:
            raise ConsoleError('no base listed for %s is owned by player ID %s; check "playerId" and '
                               '"character" in server.json' % (character, player_id))
    elif mine:
        refuse_shared_name(console, character, mine)
    live = [b for b in mine if in_game(b)]
    left = [b for b in mine if not in_game(b)]
    # a leftover that the console itself lists under a deleted character is said so (id AND name must agree: a mismatch
    # can only ever leave the plain "no Sietch" reason)
    orphans = deleted_base_keys(console) if left else set()
    skipped = [{"id": str(b["base_id"]), "name": _unshaped(b.get("name")),
                "reason": "belongs to a deleted character" if (str(b["base_id"]), str(b.get("name") or "")) in orphans else "no Sietch"}
               for b in left]
    if not live and not (bases_optional and player_id is not None):
        raise ConsoleError("no base owned by %s is in a Sietch (%d owned without one); check the "
                           "character name" % (character, len(skipped)))
    if skipped:
        warnings.append("%d base%s in no Sietch %s left out, with everything stored there." % (
            len(skipped), "" if len(skipped) == 1 else "s", "was" if len(skipped) == 1 else "were"))
        gone = sum(1 for b in skipped if b["reason"] != "no Sietch")
        if gone:
            warnings.append("%d of %s the console lists under a deleted character." % (
                gone, "it is one" if len(skipped) == 1 and gone == 1 else "them %s" % ("is" if gone == 1 else "are")))
    numbered = {base_id: "Unnamed base %d" % n for base_id, n in _unnamed_numbers(console, _numbering_key(player_id, character), live).items()}
    # a name of the operator's that is shaped like a platform id is set aside before the console is asked, so the console's own clean
    # name is used for that partition (issue 302)
    override = {str(k): str(v) for k, v in (sietch_override or {}).items() if _unshaped(str(v)) is not None}
    for k, v in (sietch_override or {}).items():
        if _unshaped(str(v)) is None:  # said by the partition number only, never the value
            warnings.append("The Sietch name set for partition %s in server.json was left out (it is shaped like a platform id)." % (
                str(k) if re.fullmatch(r"[0-9]{1,6}", str(k)) else "?"))
    wanted = {b["partitionMap"] for b in live if str(b["partition_id"]) not in override}
    names = sietch_names(console, wanted, warnings)

    # the names that stand for a Sietch (the operator's or the console's), to keep the fallback for an unnamed one from matching any of them
    real_names = {str(n).casefold() for n in (override.get(str(b["partition_id"])) or _unshaped(names.get((b["partitionMap"], str(b["partition_id"]))))
                                              for b in live) if n}
    odd_partitions = sorted({str(b["partition_id"]) for b in live if not re.fullmatch(r"[0-9]{1,6}", str(b["partition_id"]))})
    bases, containers, rows = [], [], []
    unread = 0  # item rows left out because their quantity (or grade) was no usable number
    for b in live:
        base_id, partition = str(b["base_id"]), str(b["partition_id"])
        # the Sietch name (the operator's own or the console's) is cleaned like every other name: one shaped like a platform id would stop
        # the whole hosted dataset, so it is left out and the numbered name stands (issue 302). Not cut: its length is as it was.
        sietch = override.get(partition) or _unshaped(names.get((b["partitionMap"], partition))) or _partition_fallback(partition, real_names, odd_partitions)
        name = numbered.get(base_id) or b.get("name")
        # a name shaped like a platform id would stop the whole hosted dataset: the field is left out here, at the source (issue 238)
        # the partition number is carried only as a plain whole number: one in the range of platform ids (or no number) leaves the field out (issue 360)
        bases.append({"id": base_id, "name": _unshaped(name), "map": _unshaped(b.get("map")), "ownership": "Owned",
                      **({"partitionId": b["partition_id"]} if _whole(b["partition_id"]) is not None else {}), "sietch": sietch})
        boxes = console.read("/api/bases/%s/inventory" % base_id, "containers", need_supported=True)
        filled = sum(1 for c in boxes if c.get("items"))
        progress("  %s (%s): %d boxes%s" % (name, sietch, len(boxes),
                                             ", reading %d for item grades" % filled if grades else ""))
        for box in boxes:
            box_id = str(box.get("placeableId", ""))
            if not is_id(box_id):
                raise ConsoleError("unexpected box id from the console")
            items = box.get("items") or []
            wear = {}
            if not items:
                stacks = {}
            elif grades:
                stacks = stacks_by_grade(console, base_id, box_id, wear)
                if stacks is None:
                    warnings.append("Box %s was removed while reading and is left out." % box_id)
                    continue
            else:
                stacks = {(str(i["templateId"]), 0): [_whole(i.get("quantity")), None] for i in items}
            # a name shaped like a platform id is no name (issue 238): the box is called by its kind, or "Storage", like an unnamed one
            label = _unshaped(box.get("name")) or _unshaped(box.get("typeName")) or "Storage"
            container = {"id": box_id, "name": label, "map": _unshaped(b.get("map")), "baseId": base_id,
                         "itemTypes": len(stacks)}
            # a quantity that was left out makes the box's total "not reported" (a sum of what is left would understate it), issue 379
            total = None if any(q is None for q, _ in stacks.values()) else _amount(sum(q for q, _ in stacks.values()))
            if total is not None:
                container["totalQuantity"] = total
            # the kind of building, its group (storage, refining, crafting, other) and its room, where the console says them
            for key, value in (("type", _label(box.get("typeName"), 80)), ("group", _tag(box.get("group"), 40)),
                               ("maxSlots", _amount(box.get("maxSlots")))):
                if value is not None and not (key == "maxSlots" and value < 0):
                    container[key] = value
            containers.append(container)
            for (template, grade), (quantity, count) in sorted(stacks.items(), key=lambda kv: (kv[0][0], -1 if kv[0][1] is None else kv[0][1])):
                if quantity is None:
                    unread += 1  # no figure to show: the row is left out whole, never shown with a guess (issue 379)
                    continue
                row = {"containerId": box_id, "containerName": label, "map": _unshaped(b.get("map")),
                       "templateId": template, "qualityLevel": grade, "quantity": quantity,
                       "stackCount": count}
                lowest, augments = wear.get((template, grade), (None, 0))
                if lowest is not None:
                    row["lowestDurabilityPercent"] = lowest
                if augments:
                    row["augmentCount"] = augments
                rows.append(row)
    if unread:
        warnings.append("%d item rows were left out because a quantity or a quality level in the console's answer was not a usable number." % unread)
    if not grades:
        warnings.append("Item grades were not read (grades is false in server.json).")
    title = server_title(console, progress)
    return {"observedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "source": "console-api", "grades": grades, "warnings": warnings,
            **({"server": {"name": title}} if title else {}),
            "player": {"overview": {} if _unshaped(character) is None else {"characterName": character}, "bases": bases, "skippedBases": skipped,
                       "storage": {"truncated": False, "containers": containers, "items": rows}}}
