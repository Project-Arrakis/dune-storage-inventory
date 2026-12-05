#!/usr/bin/env python3
"""The static layer of the hosted Player Portal: the vendored page's files, served from a table built out of portal/vendor/MANIFEST.json.

Nothing here opens a socket. tools/hosted_pilot.py asks this module for an answer to a path and sends it; this module owns three things:

  * WHICH files may be served: only those the manifest names, mapped to a fixed address by a fixed rule (TREES), loaded into memory at
    the start and checked against the manifest's size and SHA-256. A file that differs, a manifest that cannot be read, two files with one
    address, or an address that would shadow one of the portal's own routes stops the table from being built: nothing is served
    from a table that was not whole. A request is looked up as an exact string in a dictionary; no part of it is ever a file name.
  * HOW each class of file is cached (headers_for): scripts, styles, HTML and JSON are `private, no-cache` with a strong ETag (the file's
    SHA-256), so a repeat costs a 304; a picture whose NAME is the first 12 hex digits of its own SHA-256 (checked here, not trusted) is
    `private, max-age=31536000, immutable`, because new content is a new name; everything else (a font, a map picture, an SVG, a picture
    with an ordinary name) is `private, no-cache` with the ETag. Never `public`: the edge in front of the portal must not store a file for
    a visitor who has no session.
  * WHAT is left out: the editor's own index.html and locked.html (the portal serves its own shell page instead), the design module's
    notes and licence files, and the notices (the Notices page serves those later, by name, not as a folder).

Design: docs/HOSTED-PORTAL-THREAT-MODEL.md section 11a; the plan is issue 131.
"""
import hashlib, json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(os.path.dirname(HERE), "portal", "vendor")

# manifest tree -> (folder inside the tree that is served, address prefix). The editor's server answers its own page at the root and its
# design module under /design/ (the module's `assets/` folder), so the vendored page asks for exactly these addresses.
TREES = {"tau": ("", "/"), "design": ("assets/", "/design/")}

# extension -> (Content-Type, kind). Only these are ever served; the kind picks the cache class.
TYPES = {".js": ("text/javascript; charset=utf-8", "script"), ".css": ("text/css; charset=utf-8", "style"),
         ".html": ("text/html; charset=utf-8", "html"), ".json": ("application/json", "json"),
         ".svg": ("image/svg+xml", "other"), ".png": ("image/png", "picture"), ".webp": ("image/webp", "picture"),
         ".ttf": ("font/ttf", "other")}

# manifest files that are in the table's trees and of a served type, and still not served, with the reason
NOT_SERVED = {"tau/index.html": "the editor's own page; the portal serves its shell page, which sets the read-only mode first",
              "tau/locked.html": "the editor's page for a locked save; the hosted page has no such state"}

# folders whose files are named by content: <first 12 hex digits of the SHA-256>.<png|webp>
HASH_NAMED = ("tau/item-pictures/", "tau/row-pictures/")
HASH_NAME = re.compile(r"([0-9a-f]{12})\.(?:png|webp)")
SEGMENT = re.compile(r"[A-Za-z0-9._-]+")  # one path segment in the manifest: anything else stops the table
MAX_FILE = 8 << 20

# What a manifest address must never shadow: the portal's own routes (see Handler.route) and the data routes nothing may be added under.
RESERVED_EXACT = frozenset({"/", "/login", "/auth/callback", "/logout", "/logout-all", "/unlink"})
RESERVED_PREFIX = ("/assets/", "/portal/", "/classic/", "/api/")

REVALIDATE = "private, no-cache"
IMMUTABLE = "private, max-age=31536000, immutable"

# The policy every static answer carries. It is the same as the pages' own, plus the typeface the vendored page loads (font-src 'self').
STATIC_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; "
                 "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class Entry:
    """One servable file: its bytes, type, kind, cache class and ETag."""
    __slots__ = ("url", "body", "content_type", "kind", "cache", "etag", "sha256", "immutable")

    def __init__(self, url, body, content_type, kind, immutable, sha256):
        self.url, self.body, self.content_type, self.kind, self.immutable = url, body, content_type, kind, immutable
        self.sha256 = sha256
        self.etag = '"%s"' % sha256
        self.cache = IMMUTABLE if immutable else REVALIDATE


def reserved(url):
    """True when an address would shadow one of the portal's own routes (or is a bare name of a reserved folder)."""
    return url in RESERVED_EXACT or url.startswith(RESERVED_PREFIX) or url + "/" in RESERVED_PREFIX


def etag_matches(header, etag):
    """RFC 9110 weak comparison of an If-None-Match value against our one strong ETag: `*`, or any listed tag (W/ ignored)."""
    if not header:
        return False
    for piece in header.split(","):
        piece = piece.strip()
        if piece == "*" or (piece[2:] if piece.startswith("W/") else piece) == etag:
            return True
    return False


class Table:
    """The addresses that may be served, and what answers each. Built once (load) and then only read."""

    def __init__(self):
        self.entries = {}

    def get(self, url):
        return self.entries.get(url)

    def __len__(self):
        return len(self.entries)

    def add(self, url, body, ext, immutable=False):
        """Put one file in the table. Refuses a reserved or repeated address and any type that is not served."""
        if not isinstance(url, str) or not url.startswith("/") or url.endswith("/") or "//" in url or not all(
                SEGMENT.fullmatch(s) and s not in (".", "..") for s in url[1:].split("/")):
            raise ValueError("not a servable address: %r" % (url,))
        if reserved(url):
            raise ValueError("%s would shadow a route of the portal" % url)
        if url in self.entries:
            raise ValueError("%s is in the table twice" % url)
        if ext not in TYPES:
            raise ValueError("%s: a type that is not served (%s)" % (url, ext))
        content_type, kind = TYPES[ext]
        self.entries[url] = Entry(url, body, content_type, kind, immutable, hashlib.sha256(body).hexdigest())

    @classmethod
    def load(cls, vendor_dir=VENDOR_DIR, not_served=NOT_SERVED):
        """The table of every file the manifest names that may be served. Raises ValueError (with a plain message) when the manifest is
        not what it should be or any file differs from it; the caller then serves nothing from the vendored tree."""
        table = cls()
        try:
            with open(os.path.join(vendor_dir, "MANIFEST.json"), "rb") as f:
                manifest = json.loads(f.read(32 << 20).decode("utf-8"))
        except (OSError, ValueError) as e:
            raise ValueError("the vendor manifest cannot be read (%s)" % e.__class__.__name__)
        files = manifest.get("files") if isinstance(manifest, dict) else None
        if not isinstance(files, list) or manifest.get("schema") != 1 or not files:
            raise ValueError("the vendor manifest is not schema 1 with a file list")
        root = os.path.realpath(vendor_dir)
        seen = set()
        for row in files:
            path, size, digest = (row.get("path"), row.get("size"), row.get("sha256")) if isinstance(row, dict) else (None, None, None)
            if not (isinstance(path, str) and type(size) is int and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)) \
                    or not all(SEGMENT.fullmatch(s) and s not in (".", "..") for s in path.split("/")) or path in seen:
                raise ValueError("a manifest row is not a path, a size and a SHA-256 (or repeats a path)")
            seen.add(path)
            tree, _, rest = path.partition("/")
            if tree not in TREES or not rest.startswith(TREES[tree][0]) or path in not_served:
                continue
            ext = os.path.splitext(rest)[1].lower()
            if ext not in TYPES:
                continue
            real = os.path.realpath(os.path.join(root, *path.split("/")))
            if os.path.commonpath([root, real]) != root:
                raise ValueError("%s leaves the vendor folder" % path)
            try:
                with open(real, "rb") as f:
                    body = f.read(MAX_FILE + 1)
            except OSError:
                raise ValueError("%s is in the manifest and cannot be read" % path)
            if len(body) > MAX_FILE or len(body) != size or hashlib.sha256(body).hexdigest() != digest:
                raise ValueError("%s differs from the manifest" % path)
            name = rest.rpartition("/")[2]
            named = HASH_NAME.fullmatch(name)
            immutable = bool(named) and path.startswith(HASH_NAMED) and digest.startswith(named.group(1))
            table.add(TREES[tree][1] + rest[len(TREES[tree][0]):], body, ext, immutable)
        if not len(table):
            raise ValueError("the vendor manifest names no file that may be served")
        return table

