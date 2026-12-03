#!/usr/bin/env python3
"""Show the Smuggler's Ledger at a web address on this computer.

  python tools/serve_page.py                  http://localhost:8080/, this computer only
  python tools/serve_page.py --port 9000      another port
  python tools/serve_page.py --page FILE      another page file (default data/smugglers-ledger.html)
  python tools/serve_page.py --allow-network  also reachable from other devices on your network

It serves that one file and nothing else, and reads it again on every visit, so a new
fetch_servers.py run shows up on a reload. Stop it with Ctrl+C.

It also serves the private Player Portal at http://localhost:8080/portal/ : the page's own files from
portal/ and the data tools/build_portal.py wrote to data/portal/ (--portal-data), by an exact list of
names and nothing else. That data is about you personally (wallet, guild, bases), so the portal is
answered only to this computer, also with --allow-network: other devices get "Not found".

There is no sign-in. By default it only listens on this computer, so only you can open it. With
--allow-network anyone on that network can read the page, which says what you own and where.
Never forward its port to the internet; to share outside your home, put the page behind a sign-in.
"""
import argparse, http.server, ipaddress, os, re, socket, sys
from urllib.parse import urlsplit

DEFAULT_PAGE = os.path.join("data", "smugglers-ledger.html")
MAX_PAGE = 64 << 20  # a page is a few hundred kilobytes; anything over this is not one
LOCAL_NAMES = ("localhost", "127.0.0.1", "[::1]")
# the page's own policy (see page_template.html), and nobody may frame it
POLICY = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
          "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


# the portal: strict policy, because it is served and so needs no inline script or style
PORTAL_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
                 "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
PORTAL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "portal")
DEFAULT_PORTAL_DATA = os.path.join("data", "portal")
PORTAL_FILE = re.compile(r"/portal/(index\.html|css/[a-z]+\.css|js/[a-z]+\.js|img/[a-z]+/[a-z0-9]+\.png|sample/(?:profile|d[0-9]+)\.json)")
PORTAL_DATA = re.compile(r"/portal/data/(profile\.json|d[0-9]+\.json)")
KINDS = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".json": "application/json", ".png": "image/png"}
MAX_PORTAL_FILE = 32 << 20


def is_local(host):
    """True for localhost and loopback addresses."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def host_name(header):
    """The name in a Host header, lower case, without the port: "[::1]" or "localhost"."""
    header = header.strip().lower()
    return header.split("]")[0] + "]" if header.startswith("[") else header.split(":")[0]


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "LedgerPage"
    sys_version = ""

    def send(self, status, body=b"", kind="text/plain; charset=utf-8", extra=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def page(self):
        try:
            if os.path.getsize(self.server.page) > MAX_PAGE:
                return None
            with open(self.server.page, "rb") as f:
                return f.read()
        except OSError:
            return None

    def portal(self, path):
        """Answer a /portal/ request. Only this computer, never because of --allow-network."""
        if host_name(self.headers.get("Host") or "") not in LOCAL_NAMES or not is_local(self.client_address[0]):
            return self.send(404, b"Not found\n")
        if path == "/portal":
            return self.send(301, b"", extra=[("Location", "/portal/")])
        if path == "/portal/":
            path = "/portal/index.html"
        match = PORTAL_FILE.fullmatch(path)
        if match:
            base, name = self.server.portal_dir, match.group(1)
        else:
            match = PORTAL_DATA.fullmatch(path)
            if not match:
                return self.send(404, b"Not found\n")
            base, name = self.server.portal_data, match.group(1)
        try:
            full = os.path.join(base, *name.split("/"))
            if os.path.getsize(full) > MAX_PORTAL_FILE:
                raise OSError
            with open(full, "rb") as f:
                body = f.read()
        except OSError:
            return self.send(404, b"Not there yet. Run: python tools/fetch_servers.py\n" if "/data/" in path
                             else b"Not found\n")
        self.send(200, body, KINDS[os.path.splitext(name)[1]], [("Content-Security-Policy", PORTAL_POLICY),
                                                              ("X-Frame-Options", "DENY")])

    def handle_request(self):
        if urlsplit(self.path).path.startswith("/portal"):
            return self.portal(urlsplit(self.path).path)
        # a page on the internet must not be able to read this one through a name that points here
        if not self.server.allow_network and host_name(self.headers.get("Host") or "") not in LOCAL_NAMES:
            return self.send(421, b"Open this at http://localhost:%d/\n" % self.server.server_port)
        path = urlsplit(self.path).path
        if path == "/favicon.ico":
            return self.send(204)
        if path not in ("/", "/index.html"):
            return self.send(404, b"Not found\n")
        body = self.page()
        if body is None:
            return self.send(503, b"The page is not there yet. Run: python tools/fetch_servers.py\n")
        self.send(200, body, "text/html; charset=utf-8", [("Content-Security-Policy", POLICY),
                                                         ("X-Frame-Options", "DENY")])

    def refuse(self):
        self.send(405, b"Only GET and HEAD\n", extra=[("Allow", "GET, HEAD")])

    do_GET = do_HEAD = handle_request
    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = refuse


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    # The portal page loads about thirty module files at once. The default queue of five refused some of those connections
    # (on Windows at once), and a module that fails to load leaves the page blank. One visit at a time is still all it serves.
    request_queue_size = 128
    # on Windows this setting lets a second copy share the port, and the first one then gets only some visits
    allow_reuse_address = os.name != "nt"

    def __init__(self, address, page, allow_network=False, portal_dir=PORTAL_DIR, portal_data=DEFAULT_PORTAL_DATA):
        self.page, self.allow_network = page, allow_network
        self.portal_dir, self.portal_data = portal_dir, portal_data
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, Handler)


def make_server(page, host="127.0.0.1", port=8080, allow_network=False, portal_dir=PORTAL_DIR,
                portal_data=DEFAULT_PORTAL_DATA):
    """The server, not yet serving. Raises ValueError for a host that needs allow_network."""
    if not allow_network and not is_local(host):
        raise ValueError("%s is not this computer. Add --allow-network to let your network read the "
                         "page; it has no sign-in" % host)
    return Server((host, port), page, allow_network, portal_dir, portal_data)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", default=DEFAULT_PAGE)
    ap.add_argument("--portal-data", default=DEFAULT_PORTAL_DATA, help="folder tools/build_portal.py wrote")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--allow-network", action="store_true")
    a = ap.parse_args(argv)
    if not 0 < a.port < 65536:
        sys.exit("--port must be between 1 and 65535")
    try:
        server = make_server(a.page, a.host, a.port, a.allow_network, PORTAL_DIR, a.portal_data)
    except ValueError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit("Cannot listen on %s port %d (%s). Is another copy running, or use --port?"
                 % (a.host, a.port, e.strerror or e))
    if not os.path.isfile(a.page):
        print("Note: %s does not exist yet. Run python tools/fetch_servers.py" % a.page, file=sys.stderr)
    shown = "localhost" if is_local(a.host) else a.host
    print("The Smuggler's Ledger: http://%s:%d/" % (shown, server.server_port))
    print("The Player Portal (this computer only): http://localhost:%d/portal/" % server.server_port)
    if a.allow_network:
        print("WARNING: anyone on your network can read it, there is no sign-in.", file=sys.stderr)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
