#!/usr/bin/env python3
"""Phase C of the hosted Player Portal, as code only: a single-operator pilot server. Nothing is deployed.

  python tools/hosted_pilot.py --datasets DIR --links FILE --state FILE        http://127.0.0.1:8090/ , this computer only
  python tools/hosted_pilot.py ... --public-url https://portal.example.test --allow-network       behind the operator's own TLS front

It serves the finished per-player datasets that tools/build_hosted.py wrote (one random-named file per player) to the player
who signs in with Steam and to nobody else. Design: docs/HOSTED-PORTAL-THREAT-MODEL.md; decisions:
docs/HOSTED-PORTAL-DECISIONS.md; the operator's steps: docs/HOSTED-PORTAL-DEPLOYMENT.md.

What it is not:
  * it holds NO console key, makes NO console call, reads no console, and imports no console code. Datasets arrive as files.
  * it makes NO outbound request except one: the server-to-server check that Steam itself answers "is_valid:true" for the
    sign-in (class SteamVerifier, the only code that opens a connection; a test replaces it with a stub).
  * it listens on 127.0.0.1 unless the operator adds --allow-network, and it never terminates TLS itself: a public address
    needs the operator's own TLS front and an https --public-url.

What it does (threat model sections 5 to 12):
  * Steam OpenID sign-in, verified server-side: a one-time `state` bound to the browser by a cookie, the exact return
    address, the exact Steam claimed id, the signed fields, a fresh unseen nonce, and Steam's own positive answer.
  * a session is opaque, random, kept on the server, rotated at login, idle and absolute expiry; the dataset a request may
    read is a function of the session alone (no path, query or header ever names a player, an id or a file).
  * the state-changing actions (sign out, sign out everywhere, unlink and delete) are POST only with a per-session token, an
    exact Origin and a same-origin fetch check.
  * the link table (Steam id -> dataset file token) is a file the operator maintains by hand. A dataset claimed by two Steam
    ids, a Steam id with two datasets, or a row marked "disputed" is frozen: shown to nobody, and nobody may unlink it.
  * a player can sign out, sign out everywhere, and unlink and delete their data: the file is removed, the token is recorded
    as revoked (so a later push of the same file is not served), and every session of that player ends.
  * the logging rule: a log line holds an event name, a status, a random request id, an opaque per-session player reference, a
    coarse error class and a duration. Never a path, a query, an address, an id, a name, a position or a dataset.
  * strict headers on every answer, no CORS, no caching, a rate limit by a rotating keyed hash of the client address.
"""
import argparse, calendar, hashlib, hmac, html, http.client, http.cookies, http.server, ipaddress, json, os, re, secrets
import socket, ssl, sys, tempfile, threading, time
from urllib.parse import parse_qsl, urlencode, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import build_hosted  # noqa: E402  (only for forbidden_keys: the same check a dataset passed when it was cut)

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
STATE = re.compile(r"[0-9a-f]{32}")
SESSION = re.compile(r"[A-Za-z0-9_-]{43}")
STATIC = re.compile(r"/portal/(index\.html|css/[a-z]+\.css|js/[a-z]+\.js)")
OMIT = b'credentials: "omit"'
KINDS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".json": "application/json"}

NONCE_WINDOW = 600           # seconds a sign-in assertion stays fresh; seen nonces are kept twice as long
STATE_LIFETIME = 600         # seconds from starting a sign-in to finishing it
IDLE_EXPIRY = 12 * 3600
ABSOLUTE_EXPIRY = 7 * 24 * 3600
MAX_BODY = 2048
MAX_QUERY = 4096
MAX_DATASET = 8 << 20
MAX_STATES = 2000
MAX_SESSIONS = 5000
MAX_NONCES = 5000
# name -> (burst, refill per second), counted per rotating keyed hash of the client address; "all" counts everyone together
DEFAULT_LIMITS = {"login": (5, 5 / 60), "callback": (10, 10 / 60), "read": (150, 5.0), "post": (10, 10 / 60), "all": (400, 40.0)}

# What every answer carries. Pages with a form say form-action 'self'; everything else says 'none'.
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
FORM_POLICY = POLICY.replace("form-action 'none'", "form-action 'self'")
SECURITY_HEADERS = (("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                    ("Cross-Origin-Resource-Policy", "same-origin"), ("Cross-Origin-Opener-Policy", "same-origin"),
                    ("X-Frame-Options", "DENY"), ("Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()"))


def is_local(host):
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def atomic_write(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------------------------- the link table

class Links:
    """Who may read which dataset, from the operator's hand-made link table.

    The table is {"links": [{"steam_id": "<17 digits>", "dataset": "<32 hex>.json", "status": "active" | "disputed",
    "note": "<free text for the operator, never read here>"}]}. A Steam id is held only as a keyed hash of this process.
    Frozen (shown to nobody, unlink refused): a dataset claimed by two Steam ids (both claimants), a Steam id with two
    datasets (needs the operator: one character per Steam id in the pilot), and any row marked "disputed"."""

    def __init__(self, rows, key, revoked=()):
        self.flags, self.active = [], {}
        by_token, by_player, disputed = {}, {}, set()
        bad = 0
        for row in rows if isinstance(rows, list) else []:
            sid = row.get("steam_id") if isinstance(row, dict) else None
            token = row.get("dataset") if isinstance(row, dict) else None
            status = row.get("status", "active") if isinstance(row, dict) else None
            if not (isinstance(sid, str) and STEAM_ID.fullmatch(sid) and isinstance(token, str) and TOKEN_FILE.fullmatch(token)
                    and status in ("active", "disputed")):
                bad += 1
                continue
            player = hashlib.sha256(key + b"|player|" + sid.encode("ascii")).hexdigest()
            by_token.setdefault(token, set()).add(player)
            by_player.setdefault(player, set()).add(token)
            if status == "disputed":
                disputed.add((player, token))
        self.frozen_datasets = {t for t, ps in by_token.items() if len(ps) > 1} | {t for _, t in disputed}
        self.frozen_players = {p for p, ts in by_player.items() if len(ts) > 1} | {p for p, _ in disputed}
        self.frozen_players |= {p for t in self.frozen_datasets for p in by_token.get(t, ())}
        for player, tokens in by_player.items():
            if player in self.frozen_players or len(tokens) != 1:
                continue
            token = next(iter(tokens))
            if token not in self.frozen_datasets and token not in set(revoked):
                self.active[player] = token
        if bad:
            self.flags.append("%d link row%s ignored: not a Steam id, a dataset file token and a status" % (bad, "" if bad == 1 else "s"))
        n = sum(len(ps) > 1 for ps in by_token.values())
        if n:
            self.flags.append("%d dataset%s claimed by more than one Steam id: frozen for every claimant" % (n, "" if n == 1 else "s"))
        n = sum(len(ts) > 1 for ts in by_player.values())
        if n:
            self.flags.append("%d Steam id%s linked to more than one dataset: frozen, the operator decides" % (n, "" if n == 1 else "s"))
        if disputed:
            self.flags.append("%d link%s marked disputed: frozen" % (len(disputed), "" if len(disputed) == 1 else "s"))

    def dataset_for(self, player):
        return self.active.get(player)

    def is_frozen(self, player):
        return player in self.frozen_players


# ---------------------------------------------------------------------------------------------- limits and logging

class Limiter:
    """A token bucket per (name, client). The client is a keyed hash of the address that changes every day; nothing is stored
    durably and nothing is logged."""

    def __init__(self, limits, key, clock):
        self.limits, self.key, self.clock = dict(limits), key, clock
        self.buckets, self.lock = {}, threading.Lock()

    def who(self, address):
        day = str(int(self.clock() // 86400)).encode()
        return hmac.new(self.key + day, address.encode("utf-8", "replace"), hashlib.sha256).hexdigest()[:20]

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
                 limits=None, forwarded_header=None):
        self.datasets = os.path.realpath(datasets)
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
        self.key = secrets.token_bytes(32)
        self.limiter = Limiter(limits or DEFAULT_LIMITS, self.key, clock)
        self.lock = threading.RLock()
        self.sessions, self.states, self.nonces = {}, {}, {}
        self.cache = {}
        self._links, self._revoked, self._signature = Links([], self.key), set(), None
        self.cookie_session = "__Host-sid" if self.secure else "sid"
        self.cookie_state = "__Host-ls" if self.secure else "ls"
        self.refresh()

    # -- the link table ----------------------------------------------------------------------------------------
    @staticmethod
    def _stat(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def refresh(self):
        """Read the link table and the revoked list again when either file changed. A table that cannot be read or is not
        what it should be gives nobody anything (it fails closed)."""
        with self.lock:
            signature = (self._stat(self.links_path), self._stat(self.state_path))
            if signature == self._signature:
                return
            self._signature = signature
            rows, revoked = [], set()
            try:
                with open(self.links_path, encoding="utf-8-sig") as f:
                    value = json.load(f)
                rows = value.get("links") if isinstance(value, dict) else None
                if not isinstance(rows, list):
                    raise ValueError("no links list")
            except (OSError, ValueError, RecursionError):
                rows = []
                self.log.emit("links", 500, "00000000", err="LinksUnreadable")
            try:
                with open(self.state_path, encoding="utf-8-sig") as f:
                    value = json.load(f)
                revoked = {t for t in value.get("revoked", []) if isinstance(t, str) and TOKEN_FILE.fullmatch(t)} \
                    if isinstance(value, dict) else set()
            except (OSError, ValueError, RecursionError):
                if self._stat(self.state_path) is not None:  # present but damaged: serve nothing rather than guess
                    rows = []
                    self.log.emit("links", 500, "00000000", err="StateUnreadable")
            self._revoked = revoked
            self._links = Links(rows, self.key, revoked)
            for flag in self._links.flags:
                self.log.emit("links-flag", 200, "00000000", err="Flagged")
            self.cache.clear()

    def player_for(self, steam_id):
        return hashlib.sha256(self.key + b"|player|" + steam_id.encode("ascii")).hexdigest()

    def flags(self):
        self.refresh()
        return list(self._links.flags)

    def dataset_token(self, player):
        self.refresh()
        return self._links.dataset_for(player)

    # -- a dataset ---------------------------------------------------------------------------------------------
    def dataset_bytes(self, player):
        """The player's own dataset as compact JSON, or None (not linked, frozen, revoked, missing, or not clean)."""
        token = self.dataset_token(player)
        if token is None:
            return None
        path = os.path.realpath(os.path.join(self.datasets, token))
        if os.path.dirname(path) != self.datasets:
            return None
        try:
            st = os.stat(path)
            signature = (st.st_mtime_ns, st.st_size)
            with self.lock:
                hit = self.cache.get(token)
                if hit and hit[0] == signature:
                    return hit[1]
            if st.st_size > MAX_DATASET:
                return None
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, RecursionError):
            return None
        # defence in depth: whatever the file holds now must still pass the check it passed when it was cut
        if not isinstance(data, dict) or data.get("person") is not None or build_hosted.forbidden_keys(data):
            return None
        body = json.dumps(data, separators=(",", ":"), allow_nan=False).encode("utf-8")
        with self.lock:
            self.cache[token] = (signature, body)  # one entry per dataset: a new push replaces the old one
        return body

    # -- signing in --------------------------------------------------------------------------------------------
    def return_to(self, state):
        return "%s/auth/callback?state=%s" % (self.origin, state)

    def start_login(self):
        """(state, the address to send the browser to). The state is one-time, kept here, and tied to the browser by a cookie."""
        now = self.clock()
        with self.lock:
            for s in [s for s, t in self.states.items() if now - t > STATE_LIFETIME]:
                del self.states[s]
            if len(self.states) >= MAX_STATES:
                return None, None
            state = secrets.token_hex(16)
            self.states[state] = now
        query = urlencode({"openid.ns": OPENID_NS, "openid.mode": "checkid_setup", "openid.return_to": self.return_to(state),
                           "openid.realm": self.origin + "/", "openid.identity": IDENTIFIER_SELECT,
                           "openid.claimed_id": IDENTIFIER_SELECT})
        return state, STEAM_ENDPOINT + "?" + query

    def finish_login(self, pairs, cookie_state):
        """The player (a keyed hash) a genuine Steam assertion names, or (None, a coarse error class). Every refusal looks the
        same to the browser; the class goes to the log only."""
        params = {}
        for key, value in pairs:
            if key == "state" or key.startswith("openid."):
                if key in params:
                    return None, "Duplicate"
                params[key] = value
        state = params.get("state")
        if not (isinstance(state, str) and STATE.fullmatch(state) and isinstance(cookie_state, str)
                and hmac.compare_digest(state.encode(), cookie_state.encode())):
            return None, "State"
        now = self.clock()
        with self.lock:  # one use: consumed here whatever happens next
            started = self.states.pop(state, None)
        if started is None or now - started > STATE_LIFETIME:
            return None, "State"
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
        return self.player_for(match.group(1)), None

    # -- sessions ----------------------------------------------------------------------------------------------
    def new_session(self, player):
        now = self.clock()
        with self.lock:
            self.expire_sessions(now)
            if len(self.sessions) >= MAX_SESSIONS:
                return None
            sid = secrets.token_urlsafe(32)
            self.sessions[sid] = {"player": player, "created": now, "last": now, "csrf": secrets.token_urlsafe(32),
                                  "ref": secrets.token_hex(4)}  # the log's opaque reference: random, per session, not derived from anything
            return sid

    def expire_sessions(self, now):
        for sid in [s for s, v in self.sessions.items() if now - v["last"] > IDLE_EXPIRY or now - v["created"] > ABSOLUTE_EXPIRY]:
            del self.sessions[sid]

    def session(self, sid):
        if not isinstance(sid, str) or not SESSION.fullmatch(sid):
            return None
        now = self.clock()
        with self.lock:
            value = self.sessions.get(sid)
            if value is None:
                return None
            if now - value["last"] > IDLE_EXPIRY or now - value["created"] > ABSOLUTE_EXPIRY:
                del self.sessions[sid]
                return None
            value["last"] = now
            return dict(value)

    def end_session(self, sid):
        with self.lock:
            self.sessions.pop(sid, None)

    def end_player_sessions(self, player):
        with self.lock:
            for sid in [s for s, v in self.sessions.items() if v["player"] == player]:
                del self.sessions[sid]

    # -- unlink and delete -------------------------------------------------------------------------------------
    def unlink(self, player):
        """Delete the player's dataset, record its token as revoked, end every session. Refused (False) for a frozen link: a
        second claimant must not be able to delete the first one's data. Returns whether anything was deleted."""
        with self.lock:
            self.refresh()
            token = self._links.dataset_for(player)
            if token is None:
                return False
            revoked = sorted(self._revoked | {token})
            os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
            atomic_write(self.state_path, json.dumps({"revoked": revoked}, indent=1).encode("utf-8"))  # first: a failure here deletes nothing
            try:
                os.remove(os.path.join(self.datasets, token))
            except FileNotFoundError:
                pass
            self._signature = None
            self.refresh()
            self.end_player_sessions(player)
            return True


# ---------------------------------------------------------------------------------------------- HTTP

def page(title, body):
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width\">"
            "<title>%s</title></head><body><h1>%s</h1>%s</body></html>" % (html.escape(title), html.escape(title), body)).encode("utf-8")


NOTICE = ("<p>What this reads: your own character's finished portal data, prepared by the operator. What it shows: only you see it, "
          "after you sign in with Steam. Who can see it: you and the operator. It is kept until you delete it or the operator "
          "removes it. Nothing is sold or shared. To remove it yourself, sign in and choose \"Unlink and delete my data\".</p>")


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "PortalPilot"
    sys_version = ""
    protocol_version = "HTTP/1.0"
    timeout = 20  # a client that stops sending is dropped, not waited for

    def log_message(self, *args):  # the standard log lines hold the address and the whole path: never
        pass

    log_error = log_request = log_message

    # -- plumbing ----------------------------------------------------------------------------------------------
    @property
    def app(self):
        return self.server.app

    def address(self):
        peer = self.client_address[0]
        header = self.app.forwarded_header
        if header and is_local(peer):
            value = self.headers.get(header, "").split(",")[-1].strip()
            if value:
                return value[:64]
        return peer

    def cookies(self):
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return {}
        return {k: m.value for k, m in jar.items()}

    def cookie_text(self, name, value, max_age):
        parts = ["%s=%s" % (name, value), "Path=/", "HttpOnly", "SameSite=Lax", "Max-Age=%d" % max_age]
        if self.app.secure:
            parts.append("Secure")
        return "; ".join(parts)

    def send(self, status, body=b"", kind="text/html; charset=utf-8", cookies=(), extra=(), form=False):
        self.status = status
        self.log_once()  # before the answer reaches the client, so a log line never trails the response it describes
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in SECURITY_HEADERS:
            self.send_header(name, value)
        self.send_header("Content-Security-Policy", FORM_POLICY if form else POLICY)
        if self.app.secure:
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        for value in cookies:
            self.send_header("Set-Cookie", value)
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def plain(self, status, text, **kw):
        return self.send(status, page(text, ""), **kw)

    def redirect(self, where, status=303, cookies=()):
        return self.send(status, b"", cookies=cookies, extra=[("Location", where)])

    def session(self):
        sid = self.cookies().get(self.app.cookie_session)
        value = self.app.session(sid)
        return (sid, value) if value else (None, None)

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
        try:
            self.route(method)
        except Exception as e:  # nothing about the failure reaches the browser or the log but its class
            self.err = type(e).__name__[:40]
            try:
                self.plain(500, "Something went wrong")
            except Exception:
                pass
        self.log_once()

    def route(self, method):
        app = self.app
        if method == "OTHER":
            self.event = "method"
            return self.send(405, page("Only GET and POST", ""), extra=[("Allow", "GET, HEAD, POST")])
        if (self.headers.get("Host") or "").strip().lower() != app.host:  # a name that points here but is not ours (rebinding)
            self.event = "host"
            return self.plain(421, "Misdirected request")
        raw = self.path
        if len(raw) > MAX_QUERY or not raw.startswith("/") or "\\" in raw or "\x00" in raw:
            self.event = "path"
            return self.plain(404, "Not found")
        parts = urlsplit(raw)
        path = parts.path
        who = app.limiter.who(self.address())
        bucket = {"/login": "login", "/auth/callback": "callback"}.get(path, "post" if method == "POST" else "read")
        wait = app.limiter.allow(bucket, who) or app.limiter.allow("all", "*")  # the client's own limit first: a noisy one cannot spend everyone's
        if wait is not None:
            self.event = "limited"
            return self.send(429, page("Too many requests", ""), extra=[("Retry-After", str(wait))])
        sid, session = self.session()
        self.ref = session["ref"] if session else None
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
            return self.callback(parts.query, sid)
        if path in ("/portal", "/portal/"):
            self.event = "portal"
            return self.redirect("/") if session is None else self.static("/portal/index.html")
        if path in ("/portal/data/profile.json", "/portal/data/d1.json"):
            self.event = "data"
            return self.data(path, session)
        if STATIC.fullmatch(path):
            self.event = "static"
            return self.static(path) if session else self.plain(404, "Not found")
        self.event = "notfound"
        return self.plain(404, "Not found")

    # -- pages -------------------------------------------------------------------------------------------------
    def home(self, session):
        app = self.app
        if session is None:
            body = NOTICE + "<p><a href=\"/login\">Sign in with Steam</a></p>"
            return self.send(200, page("Player Portal pilot", body))
        ready = app.dataset_token(session["player"]) is not None
        csrf = html.escape(session["csrf"])
        out = ["<p><a href=\"/portal/\">Open my portal</a></p>" if ready
               else "<p>Nothing to show yet. If you expect your data here, ask the operator.</p>"]
        for action, label in (("/logout", "Sign out"), ("/logout-all", "Sign out everywhere")):
            out.append("<form method=\"post\" action=\"%s\"><input type=\"hidden\" name=\"csrf\" value=\"%s\">"
                       "<button type=\"submit\">%s</button></form>" % (action, csrf, label))
        out.append("<form method=\"post\" action=\"/unlink\"><input type=\"hidden\" name=\"csrf\" value=\"%s\">"
                   "<label><input type=\"checkbox\" name=\"confirm\" value=\"delete\"> I want my data deleted now</label> "
                   "<button type=\"submit\">Unlink and delete my data</button></form>" % csrf)
        return self.send(200, page("Player Portal pilot", NOTICE + "".join(out)), form=True)

    def login(self):
        state, where = self.app.start_login()
        if state is None:
            return self.plain(503, "Try again later")
        self.redirect(where, 302, [self.cookie_text(self.app.cookie_state, state, STATE_LIFETIME)])

    def callback(self, query, sid):
        app = self.app
        clear = [self.cookie_text(app.cookie_state, "", 0)]
        try:
            pairs = parse_qsl(query, keep_blank_values=True, max_num_fields=60)
        except ValueError:
            pairs = []
        player, err = app.finish_login(pairs, self.cookies().get(app.cookie_state))
        if player is None:
            self.err = err
            return self.send(400, page("Sign-in did not work. Please try again.", "<p><a href=\"/login\">Sign in with Steam</a></p>"),
                             cookies=clear)
        if sid:
            app.end_session(sid)  # never keep a session that was presented before sign-in (fixation)
        new = app.new_session(player)
        if new is None:
            return self.plain(503, "Try again later", cookies=clear)
        self.ref = app.session(new)["ref"]
        self.redirect("/", 303, clear + [self.cookie_text(app.cookie_session, new, ABSOLUTE_EXPIRY)])

    def data(self, path, session):
        body = self.app.dataset_bytes(session["player"]) if session else None
        if body is None:  # not signed in, not linked, frozen, revoked or missing: one answer for all of them
            return self.plain(404, "Nothing to show")
        if path.endswith("profile.json"):
            body = json.dumps({"schema": 1, "generated": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(self.app.clock())),
                               "datasets": [{"id": "d1", "file": "d1.json"}]}).encode("utf-8")
        self.send(200, body, "application/json")

    def static(self, path):
        match = STATIC.fullmatch(path)
        name = match.group(1)
        try:
            with open(os.path.join(self.app.portal_dir, *name.split("/")), "rb") as f:
                body = f.read(MAX_DATASET)
        except OSError:
            return self.plain(404, "Not found")
        if name == "js/load.js":
            # The page reads its data with credentials omitted, which suits a local server that has no sign-in. Here the
            # session cookie must go with each request to this same origin, so exactly that one word is changed on the way
            # out. If the page no longer says it, the file is not served: the change would be a guess.
            if OMIT not in body:
                self.err = "PageChanged"
                return self.plain(500, "Not available")
            body = body.replace(OMIT, b'credentials: "same-origin"', 1)
        self.send(200, body, KINDS[os.path.splitext(name)[1]])

    # -- the actions -------------------------------------------------------------------------------------------
    def post(self, path, sid, session):
        app = self.app
        self.event = {"/logout": "logout", "/logout-all": "logout-all", "/unlink": "unlink"}.get(path)
        if self.event is None:
            self.event = "notfound"
            return self.plain(404, "Not found")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or int(length) > MAX_BODY or \
                self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
            return self.plain(400, "Bad request")
        form = dict(parse_qsl(self.rfile.read(int(length)).decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=10))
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

    def __init__(self, address, app):
        self.app = app
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)


def make_server(datasets, links, state, host="127.0.0.1", port=8090, public_url=None, allow_network=False, **kw):
    """The server, not yet serving. Listens on this computer unless allow_network, and then needs an https public_url."""
    if not allow_network and not is_local(host):
        raise ValueError("%s is not this computer. Add --allow-network only behind your own TLS front, with an https --public-url" % host)
    if allow_network and not (public_url or "").startswith("https://") and not is_local(host):
        raise ValueError("--allow-network needs an https --public-url")
    server = Server((host, port), None)
    try:
        shown = "[%s]" % host if ":" in host else host
        server.app = Pilot(datasets, links, state, public_url or "http://%s:%d" % (shown, server.server_port), **kw)
    except BaseException:
        server.server_close()
        raise
    return server


def main(argv=None):
    ap = argparse.ArgumentParser(description="Local-only pilot server for hosted Player Portal datasets (nothing is deployed).")
    ap.add_argument("--datasets", default=os.path.join("data", "hosted"), help="folder of <token>.json files from tools/build_hosted.py")
    ap.add_argument("--links", default=os.path.join("data", "hosted-links.json"), help="the operator's hand-made link table")
    ap.add_argument("--state", default=os.path.join("data", "hosted-revoked.json"), help="where unlinked datasets are recorded")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--public-url", help="the address players use, like https://portal.example.test (needed with --allow-network)")
    ap.add_argument("--allow-network", action="store_true", help="listen on a non-local address; only behind your own TLS front")
    ap.add_argument("--forwarded-header", help="name of the header your own proxy sets to the client address (used only from this computer)")
    a = ap.parse_args(argv)
    if not 0 <= a.port < 65536:
        sys.exit("--port must be between 0 and 65535")
    try:
        server = make_server(a.datasets, a.links, a.state, a.host, a.port, a.public_url, a.allow_network,
                             forwarded_header=a.forwarded_header)
    except ValueError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit("Cannot listen on %s port %d (%s)" % (a.host, a.port, e.strerror or e))
    for flag in server.app.flags():
        print("FLAG:", flag, file=sys.stderr)
    print("Player Portal pilot: %s/ (nothing is deployed; Ctrl+C stops it)" % server.app.origin, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
