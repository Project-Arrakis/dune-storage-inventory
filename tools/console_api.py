#!/usr/bin/env python3
"""Read YOUR storage from a Dune console that issued you an API key.

Sends GET requests only. The key travels in the Authorization header over HTTPS (or plain http to
this machine or a private address), is never printed or saved, and redirects are not followed.
The key needs Read on Bases, plus Read on Sietches if Sietch names should be filled in.

Returns the same shape as the Player Portal feed, so build_inventory.py handles both.
"""
import base64, collections, datetime, hashlib, hmac, http.client, ipaddress, json, os, re, ssl, time
from urllib.parse import urlencode, urlsplit

MAX_WAIT = 120  # longest single pause after "too many requests", seconds
UNNAMED = ("", "Totem_Patent")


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


def is_private(host):
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")  # includes Tailscale


class Console:
    def __init__(self, url, key, pin=None, allow_http=False, sleep=time.sleep):
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname or u.username:
            raise ConsoleError("the url must look like https://host or https://host:port")
        if u.scheme == "http" and not allow_http and not is_private(u.hostname):
            raise ConsoleError("plain http to this address would send the key unencrypted. Use https, "
                               "or set allowHttp if the path to it is already encrypted")
        if pin and u.scheme != "https":
            raise ConsoleError("pin only applies to an https url")
        self.u, self.key, self.sleep = u, key, sleep
        self.pin = pin.rstrip("=") if pin else None

    def _connect(self):
        if self.u.scheme == "http":
            conn = http.client.HTTPConnection(self.u.hostname, self.u.port, timeout=60)
        else:
            if self.pin:  # self-signed certificate: trust only the pinned key, checked below
                ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            else:
                ctx = ssl.create_default_context()
            # The rule warns that old Pythons skipped certificate checks. Here the context is explicit:
            # full verification, or the pin check below before anything is sent.
            conn = http.client.HTTPSConnection(self.u.hostname, self.u.port, timeout=60, context=ctx)  # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected
        conn.connect()
        if self.pin and not hmac.compare_digest(spki_pin(conn.sock.getpeercert(binary_form=True)), self.pin):
            conn.close()
            raise ConsoleError("the server's fingerprint does not match pin; the key was not sent")
        conn.auto_open = 0  # never reconnect without the check above
        return conn

    def get(self, path, params=None):
        """Return (status, parsed JSON or None). Waits when the console asks us to slow down."""
        target = self.u.path.rstrip("/") + path + ("?" + urlencode(params) if params else "")
        for _ in range(20):
            try:
                conn = self._connect()
                try:
                    conn.request("GET", target, headers={"Authorization": "Bearer " + self.key,
                                                         "Accept": "application/json",
                                                         "User-Agent": "dune-storage-inventory"})
                    res = conn.getresponse()
                    body = res.read()
                finally:
                    conn.close()
            except (OSError, http.client.HTTPException) as e:
                raise ConsoleError("could not reach the console (%s: %s)" % (type(e).__name__, e))
            if res.status == 429:
                wait = res.getheader("retry-after", "")
                self.sleep(min(int(wait) if wait.isdigit() else 60, MAX_WAIT))
                continue
            if res.status == 401:
                raise ConsoleError("the console refused the key (401): wrong, disabled or expired")
            try:
                return res.status, json.loads(body)
            except ValueError:
                return res.status, None
        raise ConsoleError("the console kept asking to slow down; try again later")

    def read(self, path, want, params=None):
        """GET that must succeed and hold a list under `want`."""
        status, data = self.get(path, params)
        if status == 403:
            raise ConsoleError("the key may not read %s (403)" % path)
        if status != 200 or not isinstance(data, dict) or not isinstance(data.get(want), list):
            raise ConsoleError("unexpected answer from %s (HTTP %s)" % (path, status))
        return data[want]


# ---------- what we read ----------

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
    if any(not str(b.get("base_id", "")).isdigit() for b in mine):
        raise ConsoleError("unexpected base id from the console")
    return mine


def in_game(base):
    """A base with no Sietch (partition 0, no map instance) is a leftover, not a base in the game."""
    return bool(base.get("partition_id")) and bool(base.get("partitionMap"))


def parse_sietches(table, ids):
    """Pair the console's `sietches dimensions` table with its --ids output: {partition id: name}."""
    clean = lambda text: re.sub(r"\x1b\[[0-9;]*m", "", str(text or ""))
    numbers = [line.strip() for line in clean(ids).splitlines() if line.strip().isdigit()]
    names = [m.group(1).strip() for m in (re.match(r"^\s*\d+\s+(.+?)\s+\((?:un)?set\)\s*$", line, re.I)
                                          for line in clean(table).splitlines()) if m]
    return dict(zip(numbers, names))


def sietch_names(console, partition_maps, warnings):
    names = {}
    for partition_map in sorted(partition_maps):
        outputs = []
        for params in ({"map": partition_map}, {"map": partition_map, "ids": "1"}):
            status, data = console.get("/api/sietches/dimensions", params)
            if status != 200 or not isinstance(data, dict) or data.get("exitCode") not in (0, None):
                warnings.append("Sietch names for %s not available (HTTP %s); give the key Read on Sietches, "
                                'or set "sietches" in server.json' % (partition_map, status))
                break
            outputs.append(data.get("stdout", ""))
        if len(outputs) == 2:
            for partition, name in parse_sietches(*outputs).items():
                names[(partition_map, partition)] = name
    return names


def stacks_by_grade(console, base_id, box_id):
    """{(item id, grade): [quantity, stacks]} for one box, or None if it no longer exists."""
    status, data = console.get("/api/bases/%s/containers/%s" % (base_id, box_id))
    if status == 200 and isinstance(data, dict) and data.get("supported") and data.get("found") is False:
        return None
    if (status != 200 or not isinstance(data, dict) or not data.get("supported")
            or not isinstance(data.get("inventories"), list)):
        raise ConsoleError("unexpected answer for box %s (HTTP %s)" % (box_id, status))
    found = collections.defaultdict(lambda: [0, 0])
    for inventory in data["inventories"]:
        for slot in inventory["slots"]:
            entry = found[(str(slot["templateId"]), int(slot.get("qualityLevel") or 0))]
            entry[0] += int(slot["quantity"])
            entry[1] += 1
    return found


def fetch(console, character, grades=True, sietch_override=None, progress=lambda text: None):
    """Everything the character owns on this server, as a feed. All or nothing."""
    warnings = []
    mine = owned_bases(console, character)
    live = [b for b in mine if in_game(b)]
    skipped = [{"id": str(b["base_id"]), "name": b.get("name"), "reason": "no Sietch"}
               for b in mine if not in_game(b)]
    if not live:
        raise ConsoleError("no base owned by %s is in a Sietch (%d owned without one); check the "
                           "character name" % (character, len(skipped)))
    override = {str(k): str(v) for k, v in (sietch_override or {}).items()}
    wanted = {b["partitionMap"] for b in live if str(b["partition_id"]) not in override}
    names = sietch_names(console, wanted, warnings)

    bases, containers, rows = [], [], []
    for b in live:
        base_id, partition = str(b["base_id"]), str(b["partition_id"])
        sietch = (override.get(partition) or names.get((b["partitionMap"], partition))
                  or "Partition %s" % partition)
        name = b.get("name") or ""
        name = "Unnamed base %s" % base_id if name in UNNAMED else name
        bases.append({"id": base_id, "name": name, "map": b.get("map"), "ownership": "Owned",
                      "partitionId": b["partition_id"], "sietch": sietch})
        boxes = console.read("/api/bases/%s/inventory" % base_id, "containers")
        filled = sum(1 for c in boxes if c.get("items"))
        progress("  %s (%s): %d boxes%s" % (name, sietch, len(boxes),
                                             ", reading %d for item grades" % filled if grades else ""))
        for box in boxes:
            box_id = str(box.get("placeableId", ""))
            if not box_id.isdigit():
                raise ConsoleError("unexpected box id from the console")
            items = box.get("items") or []
            if not items:
                stacks = {}
            elif grades:
                stacks = stacks_by_grade(console, base_id, box_id)
                if stacks is None:
                    warnings.append("Box %s was removed while reading and is left out." % box_id)
                    continue
            else:
                stacks = {(str(i["templateId"]), 0): [int(i["quantity"]), None] for i in items}
            label = box.get("name") or box.get("typeName") or "Storage"
            containers.append({"id": box_id, "name": label, "map": b.get("map"), "baseId": base_id,
                               "itemTypes": len(stacks), "totalQuantity": sum(q for q, _ in stacks.values())})
            for (template, grade), (quantity, count) in sorted(stacks.items()):
                rows.append({"containerId": box_id, "containerName": label, "map": b.get("map"),
                             "templateId": template, "qualityLevel": grade, "quantity": quantity,
                             "stackCount": count})
    if not grades:
        warnings.append("Item grades were not read (grades is false in server.json).")
    return {"observedAt": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "source": "console-api", "grades": grades, "warnings": warnings,
            "player": {"overview": {"characterName": character}, "bases": bases, "skippedBases": skipped,
                       "storage": {"truncated": False, "containers": containers, "items": rows}}}
