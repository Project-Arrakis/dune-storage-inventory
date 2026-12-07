"""The guards every browser test of the new portal page shares (issue 134): what the page may ask for, what it may do, and what it may show.

NetworkGuard watches every request a page makes, in the browser, and reports each one that is not (a) to this server, (b) a GET, (c) a file of the manifest, the page or its
scripts, or one of the two data routes. `audit` is the pure rule behind it, so the rule can be tried on a planted list of requests with no browser. The stand-in answers the page's
/api/ reads inside the page, so a request to /api/ that reaches the network at all is a failure. The helpers below it are the planted failures' tools: an inline style written as
text (the content security policy must refuse it), a control that writes (must be found), the scan of a page's text and answers (tests/portal_scan.py).
"""
import json
import os
import re
from urllib.parse import urlsplit

DATA_ROUTES = ("/portal/data/profile.json", "/portal/data/d1.json")  # the only two data reads the shell makes: the profile, then the first dataset it names


def data_routes(n):
    """The data routes of a reader who has n datasets: the profile, and each dataset by its position. A page that shows one character reads the profile and that dataset; with more than one dataset it also reads
    the others, one after the other, for the names on the character switch (issue 185). The same rule as the classic page's, which reads them all."""
    return ("/portal/data/profile.json",) + tuple("/portal/data/d%d.json" % i for i in range(1, n + 1))


SHELL_SCRIPTS = tuple("/shell/" + n for n in ("readonly.js", "standin.js", "adapter.js", "source.js", "livemap-stub.js", "shell.css"))  # every file the shell page loads from /shell/: its five scripts and its style sheet (issue 190)
WRITE_CONTROLS = "#main input:not([type=checkbox]), #main select, #main textarea, #main [data-faction], #pending, #btnDiscard, #autorefresh, #savename"


def audit(requests, origin, static, pages, data=DATA_ROUTES):
    """The problems in a list of (method, url) pairs, as plain sentences; an empty list is a page that kept to its rules.

    origin: "http://127.0.0.1:PORT" of this server. static: every path of the manifest (a set). pages: the page's own address(es). data: the data routes it may read."""
    problems = []
    for method, url in requests:
        if url.startswith("data:"):
            continue
        if not url.startswith(origin + "/"):
            problems.append("%s %s leaves this server" % (method, url.split("?", 1)[0][:80]))
            continue
        parts = urlsplit(url)
        path = parts.path
        if method != "GET":
            problems.append("%s %s is a write" % (method, path))
        if path.startswith("/api/"):
            problems.append("%s %s: an /api/ request reached the network (the stand-in answers these inside the page)" % (method, path))
        elif path.startswith(("/portal/", "/classic/")):
            if path not in data:
                problems.append("%s %s is a data route the page may not read" % (method, path))
            elif parts.query:
                problems.append("%s %s carries a query" % (method, path))
        elif path not in static and path not in pages:
            problems.append("%s %s is not in the manifest" % (method, path))
    return problems


class NetworkGuard:
    """Attach to a page before it loads anything. `problems()` is everything seen so far that breaks the rules; `take()` returns the problems and forgets them (a test that plants a
    failure takes it, after saying it was found, so the check at the end of the test sees a clean page). `reads()` is the set of data routes read."""

    def __init__(self, page, origin, static, pages, data=DATA_ROUTES, log=None):
        self.origin, self.static, self.pages, self.data = origin, frozenset(static), tuple(pages), tuple(data)
        self.requests, self.extra = [], []
        self.log, self.log_start = log, (len(log.getvalue()) if log is not None else 0)
        page.on("request", lambda r: self.requests.append((r.method, r.url)))
        page.on("websocket", lambda w: self.extra.append("a WebSocket to %s" % w.url.split("?", 1)[0][:80]))
        page.on("popup", lambda p: self.extra.append("a popup window"))
        page.on("worker", lambda w: self.extra.append("a worker"))

    def server_events(self):
        """The events the server logged since the guard was attached (the hosted server logs one fixed line per request, with its kind: static, data, ...)."""
        if self.log is None:
            return []
        return re.findall(r" event=([a-z-]+) ", self.log.getvalue()[self.log_start:])

    def problems(self):
        found = audit(self.requests, self.origin, self.static, self.pages, self.data) + list(self.extra)
        for event in self.server_events():
            if event in ("method", "unlink", "logout", "logout-all"):
                found.append("the server logged a %r request" % event)
        return found

    def take(self):
        found = self.problems()
        self.requests, self.extra = [], []
        self.log_start = len(self.log.getvalue()) if self.log is not None else 0
        return found

    def reads(self):
        return sorted({urlsplit(u).path for m, u in self.requests if urlsplit(u).path in self.data and u.startswith(self.origin)})

    def assert_clean(self, test):
        test.assertEqual(self.problems(), [], "the page made a request it may not make")


def plant_inline_style(page):
    """Write an element with a style attribute as text: the page's content security policy must refuse it. True if a violation was reported (the guard fires)."""
    page.evaluate("document.body.insertAdjacentHTML('beforeend', '<i id=ctl style=\"color:red\">c</i>')")
    page.wait_for_timeout(300)
    return bool(page.evaluate("window.__violations"))


def write_controls(page):
    """How many controls that write are drawn: a text field, a choice, a text area, the editor's own save and discard buttons. A read-only page draws none."""
    return page.locator(WRITE_CONTROLS).count()


# ---- the budgets (issue 134): how big the page is and how much one boot asks for, limits in portal/tests/fixtures/shell-budgets.json

def load_budgets():
    """The limits of portal/tests/fixtures/shell-budgets.json ('static' for the node test over the files, 'runtime' for a boot in the browser)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "portal", "tests", "fixtures", "shell-budgets.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def asset_kind(path):
    """What a requested path is, for the budget's byte counts: page, script, style, font, image, data or other."""
    if path.startswith("/portal/data/"):
        return "data"
    ext = os.path.splitext(path)[1].lower()
    return {".html": "page", "": "page", ".js": "script", ".css": "style", ".ttf": "font", ".woff": "font", ".woff2": "font",
            ".png": "image", ".webp": "image", ".jpg": "image", ".svg": "image", ".json": "data"}.get(ext, "other")


def over_budget(measured, limits):
    """The problems in a measurement against its limits, as plain sentences: a number over its limit, or a limit with nothing measured. The same rule as overBudget in portal/tests/helpers/shell-page.mjs."""
    problems = []
    for key, limit in limits.items():
        if key not in measured:
            problems.append("%s: has a limit (%s) but is not measured" % (key, limit))
        elif measured[key] > limit:
            problems.append("%s: %s is over its limit %s" % (key, measured[key], limit))
    return problems
