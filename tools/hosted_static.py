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
  * THE SHELL: the portal's own page, its five scripts, its style sheet and its Notices page (portal/shell/), served beside the vendored files from a second fixed table: the page
    at /new/, the Notices page at /new/notices (issue 186: static text, no script of its own) and the scripts and the style sheet at /shell/<name>. They are pinned the same way, by portal/shell/MANIFEST.json (size and SHA-256 of each),
    and they are part of the same table: one switch, all or nothing. Any other name under /shell/ is not in the table, so it is a 404.
  * THE CATEGORY PICTURES (issue 142): the Research and Crafting rails ask for 28 small pictures under /categories/ that are not vendored (the art
    notice does not offer them for the hosted use). Each of those 28 exact addresses (NEUTRAL, a fixed list) is answered with an empty 200 of type
    image/png instead of a 404: the browser cannot decode it, the page's own error handler puts the category's name on the button (the same
    fallback as a 404), and no console error is written. No file stands behind it, nothing is vendored, and any other name under /categories/ stays a 404.
  * THE TWO STANDARDS (issue 149): the Landsraad plaque asks for two cloth-standard pictures under /lcc/art/standards/ that are not vendored either. Those 2 exact
    addresses (NEUTRAL_STANDARDS) are answered the same way, with an empty 200 of type image/png; any other name under that folder stays a 404.
  * THE REWARD PICTURES (issue 192, answered with a picture since issue 212): the tier tooltips of the Landsraad board ask for a reward item's picture under /lcc/art/items/, which is not
    vendored (the art notice does not offer that folder). The 96 exact addresses of the page's own fixed list (REWARD_ADDRESSES) are each an ALIAS of the item picture the table
    already holds for that item: the same bytes as /item-pictures/<hash>.png, found through the item picture table's own ids (`/item-pictures/map.json`), served as image/png with
    `private, no-cache` and an ETag (the name is not a hash). No file is added. An address whose item the table cannot resolve is answered with an empty 200 of type image/png instead
    (the old answer: the tooltip's own error handler hides the picture); any other name under that folder stays a 404.
  * THE LICENCE TEXTS (issue 186): one text file of the notices folder, `notices/tau-HOSTED-NOTICES.txt` of the vendor manifest (SERVED_TEXT), is served as text/plain at /notices/tau-HOSTED-NOTICES.txt, so the Notices
    page can link to the licences of the work the site is built from. It is a manifest file like any other (size and SHA-256 checked); no other .txt file is ever served.
  * WHAT is left out: the editor's own index.html and locked.html (the portal serves its own shell page instead), the design module's
    notes and licence files, and the rest of the notices (the art notice and the editor's own licence file are not served as files; the Notices page says what they say).

Design: docs/HOSTED-PORTAL-THREAT-MODEL.md section 11a; the plan is issue 131.
"""
import hashlib, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR_DIR = os.path.join(os.path.dirname(HERE), "portal", "vendor")
SHELL_DIR = os.path.join(os.path.dirname(HERE), "portal", "shell")

# The shell page, its Notices page, its scripts and its style sheet: file in portal/shell/ -> address. These eight files are the whole of it; the manifest must name exactly these
# and nothing else is ever served under /shell/. The page is at /new/ (the classic pages are at /classic/).
SHELL_FILES = {"index.html": "/new/", "readonly.js": "/shell/readonly.js", "standin.js": "/shell/standin.js", "adapter.js": "/shell/adapter.js",
               "source.js": "/shell/source.js", "livemap-stub.js": "/shell/livemap-stub.js", "shell.css": "/shell/shell.css", "notices.html": "/new/notices"}
SHELL_PREFIX = "/shell/"

# The category pictures of the Research and Crafting rails (issue 142). These 28 addresses (the 14 categories of the editor's CATICONS table, each
# unselected and selected) are answered with an empty 200 of type image/png and nothing else: no picture is vendored or served. The list is fixed
# here and nothing is derived from a request; tests/test_hosted_static.py compares it with CATICONS in the vendored app.js, so a re-pin that adds a
# category fails a test instead of logging a 404 for a reader.
CATEGORY_PREFIX = "/categories/"
NEUTRAL_NAMES = ("all_categories_icon.png", "all_categories_selected.png") + tuple(
    "%s_icon%s.png" % (key, suffix) for key in (
        "essentials", "water_discipline", "combat", "construction", "exploration", "vehicles", "augmentations", "uniques", "trooper",
        "swordmaster", "bene_gesserit", "mentat", "planetologist") for suffix in ("", "_selected"))
NEUTRAL = tuple(CATEGORY_PREFIX + name for name in NEUTRAL_NAMES)

# The two cloth-standard pictures of the Landsraad board's plaque (issue 149): the editor's art notice does not offer `lcc/art/standards/` for the hosted use, so they are not
# vendored, and the board asks for each once. Answered the same way as the category pictures (an empty 200 of type image/png: the page's own error handler hides the picture).
# The list is fixed here; tests/test_hosted_static.py compares it with TIP_FILES in the vendored lcc.js.
STANDARD_PREFIX = "/lcc/art/standards/"
NEUTRAL_STANDARDS = (STANDARD_PREFIX + "atreides-tip.png", STANDARD_PREFIX + "harkonnen-tip.png")

# The 96 reward item pictures of the Landsraad board's tier tooltip (issues 192 and 212): the art notice does not offer `lcc/art/items/` for the hosted use, so nothing is vendored there,
# and the tooltip of a tier asks for the one picture of its reward. The page asks only for the names on its own fixed list (ITEM_PICS in the vendored lcc.js, each as <name>.webp), so these
# 96 exact addresses are every address it can ask for. Each name is also an item id of the item picture table, and the address is an alias of that item's picture (Table.add_alias); the
# list of names is fixed here and tests/test_hosted_static.py compares it with ITEM_PICS in the vendored lcc.js and checks that every one resolves.
ITEM_PREFIX = "/lcc/art/items/"
ITEM_NAMES = (
    "Bloodsack_Unique_Durable_06_Schematic", "BodyFluidExtractor_Unique_Water_05_Schematic", "BuggyEngine_Unique_Accelerate_06_Schematic",
    "BuggyInventory_Unique_Capacity_05_Schematic", "BuggyMining_Unique_YieldIncrease_05_Schematic", "BuggyMining_Unique_YieldIncrease_06_Schematic",
    "Combat_Heavy_Unique_PowerEfficient_Gloves_06_Schematic", "Combat_Heavy_Unique_PowerIncrease_Top_06_Schematic",
    "Combat_Light_Unique_DewReap_Gloves_06_Schematic", "Combat_Light_Unique_ReduceSuspensor_Top_06_Schematic",
    "Combat_Light_Unique_WormThreat_Boots_06_Schematic", "Combat_Neut_AtreidesDeserterUnique04_Boots_Schematic",
    "Combat_Neut_AtreidesDeserterUnique04_Bottom_Schematic", "Combat_Neut_AtreidesDeserterUnique04_Gloves_Schematic",
    "Combat_Neut_AtreidesDeserterUnique04_Helmet_Schematic", "Combat_Neut_AtreidesDeserterUnique04_Top_Schematic",
    "Combat_Neut_SmugglerDeserterUnique06_Boots_Schematic", "Combat_Neut_SmugglerDeserterUnique06_Bottom_Schematic",
    "Combat_Neut_SmugglerDeserterUnique06_Gloves_Schematic", "Combat_Neut_SmugglerDeserterUnique06_Helmet_Schematic",
    "Combat_Neut_SmugglerDeserterUnique06_Top_Schematic", "DewReaper_1h_Unique_Compact_06_Schematic",
    "DewReaper_2h_Unique_YieldIncrease_06_Schematic", "DewReaper_Unique_04_Schematic", "DewReaper_Unique_05_Schematic",
    "GlidePartialStabilizationBelt_05_Schematic", "HeavyPistol_Unique_Headshot_05_Schematic", "HighCapacityLiterjon_05_Schematic",
    "HighCapacityLiterjon_06_Schematic", "Kindjal_Unique_Blood_05_Schematic", "Kindjal_Unique_Stamina_05_Schematic", "LMG_Unique_Power_06_Schematic",
    "LMG_Unique_RapidFire_05_Schematic", "LongRifle_Unique_LargeMag_05_Schematic", "MiningTool_2h_Unique_04_Schematic",
    "OrnithopterLightLocomotion_Unique_Speed_6_Schematic", "OrnithopterMediumBoost_Unique_LessHeat_5_Schematic",
    "OrnithopterMediumBoost_Unique_LessHeat_6_Schematic", "OrnithopterMediumLocomotion_Unique_Strafe_5_Schematic",
    "OrnithopterMediumLocomotion_Unique_Strafe_6_Schematic", "PowerPack_Unique_Regen_05_Schematic", "PowerPack_Unique_Regen_06_Schematic",
    "SMG_Unique_LargeMag_06_Schematic", "SandbikeEngine_Unique_Speed_5_Schematic", "SandcrawlerEngine_Unique_Speed_06_Schematic",
    "SandcrawlerLocomotion_Unique_WormThreat_06_Schematic", "Schematic_UniqueCutteray5", "Schematic_UniqueFlamethrower",
    "Schematic_UniqueForgeChest", "Schematic_UniqueForgeFeet", "Schematic_UniqueForgeHands", "Schematic_UniqueForgeHead",
    "Schematic_UniqueForgeLegs", "Shotgun_Unique_Blood_06_Schematic", "Shotgun_Unique_Explosive_06_Schematic",
    "StaticCompactor_Unique_Compact_06_Schematic", "Stillsuit_Unique_Efficient_05_Boots_Schematic", "Stillsuit_Unique_Efficient_05_Gloves_Schematic",
    "Stillsuit_Unique_Efficient_05_Mask_Schematic", "Stillsuit_Unique_Efficient_05_Top_Schematic", "Stillsuit_Unique_Efficient_06_Boots_Schematic",
    "Stillsuit_Unique_Efficient_06_Gloves_Schematic", "Stillsuit_Unique_Efficient_06_Mask_Schematic", "Stillsuit_Unique_Efficient_06_Top_Schematic",
    "T6ArmorPlating", "T6BalisticWeave", "T6BladePart", "T6CarbidePladeParts", "T6DiamodineBladeParts", "T6FilteredFabric", "T6GunPart",
    "T6HeavyCalliberCompressor", "T6HoltzmanActuator", "T6HydraulicPiston", "T6IndustrialPump", "T6IrradiatedCore", "T6LightCalliberCompressor",
    "T6Machinery", "T6PowerRegulator", "T6RangeFinder", "T6RayAmplifier", "T6Watertube", "UniqueAr_Burst_05_Schematic",
    "UniqueAr_Burst_06_Schematic", "UniqueDirk_03_Schematic", "UniqueDirk_04_Schematic", "UniqueRapier_02_Schematic", "UniqueRapier_03_Schematic",
    "UniqueScattergun5_Schematic", "UniqueScattergun_Fire_05_Schematic", "UniqueSda5_Schematic", "UniqueSda6_Schematic",
    "UniqueSda_Doubleshot_06_Schematic", "UniqueSmg2_Schematic", "UniqueSword_04_Schematic", "UniqueSword_05_Schematic",
)
REWARD_ADDRESSES = tuple(ITEM_PREFIX + name + ".webp" for name in ITEM_NAMES)
ALL_NEUTRAL = NEUTRAL + NEUTRAL_STANDARDS  # every address that is always answered with an empty 200 (a reward address only when its item cannot be resolved)
ITEM_MAP = "/item-pictures/map.json"  # the item picture table: ids -> index, textures (file name without .png) -> index; the reward aliases are resolved through it
ITEM_FILE_PREFIX = "/item-pictures/"

# manifest tree -> (folder inside the tree that is served, address prefix). The editor's server answers its own page at the root and its
# design module under /design/ (the module's `assets/` folder), so the vendored page asks for exactly these addresses.
TREES = {"tau": ("", "/"), "design": ("assets/", "/design/"), "notices": ("", "/notices/")}  # the notices tree only ever gives SERVED_TEXT: its other files have no served type

# extension -> (Content-Type, kind). Only these are ever served; the kind picks the cache class.
TYPES = {".js": ("text/javascript; charset=utf-8", "script"), ".css": ("text/css; charset=utf-8", "style"),
         ".html": ("text/html; charset=utf-8", "html"), ".json": ("application/json", "json"),
         ".svg": ("image/svg+xml", "other"), ".png": ("image/png", "picture"), ".webp": ("image/webp", "picture"),
         ".ttf": ("font/ttf", "other"), ".txt": ("text/plain; charset=utf-8", "text")}

# The one .txt file that is served (the licence texts, issue 186): a .txt file of the manifest that is not on this list is left out, whatever tree it is in.
SERVED_TEXT = ("notices/tau-HOSTED-NOTICES.txt",)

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
        self.shell = {}  # the shell page and its scripts (SHELL_FILES), kept apart from the vendored files
        self.neutral = {}  # the category pictures' and the two standards' addresses (ALL_NEUTRAL), each an empty answer, kept apart too (and a reward address whose item cannot be resolved)
        self._item_index = None  # the item picture table's ids and textures, read by item_picture_for
        self.aliases = {}  # the 96 reward addresses (REWARD_ADDRESSES): the bytes of the item picture that stands behind each, under the reward's own address

    def get(self, url):
        return self.entries.get(url) or self.shell.get(url) or self.neutral.get(url) or self.aliases.get(url)

    def __len__(self):
        return len(self.entries) + len(self.shell) + len(self.neutral) + len(self.aliases)

    def add(self, url, body, ext, immutable=False):
        """Put one file in the table. Refuses a reserved or repeated address and any type that is not served."""
        if not isinstance(url, str) or not url.startswith("/") or url.endswith("/") or "//" in url or not all(
                SEGMENT.fullmatch(s) and s not in (".", "..") for s in url[1:].split("/")):
            raise ValueError("not a servable address: %r" % (url,))
        if reserved(url):
            raise ValueError("%s would shadow a route of the portal" % url)
        if url.startswith(SHELL_PREFIX):
            raise ValueError("%s is under %s, which only the shell's own files may use" % (url, SHELL_PREFIX))
        if url.startswith(CATEGORY_PREFIX):
            raise ValueError("%s is under %s, which only the fixed neutral answers may use" % (url, CATEGORY_PREFIX))
        if url in self.entries:
            raise ValueError("%s is in the table twice" % url)
        if ext not in TYPES:
            raise ValueError("%s: a type that is not served (%s)" % (url, ext))
        content_type, kind = TYPES[ext]
        self.entries[url] = Entry(url, body, content_type, kind, immutable, hashlib.sha256(body).hexdigest())

    def add_shell(self, name, body):
        """Put one of the shell's eight files in the table, at its fixed address. Never a name that is not in SHELL_FILES."""
        url = SHELL_FILES.get(name)
        if url is None:
            raise ValueError("%s is not one of the shell's files" % name)
        if url in self.shell or url in self.entries:
            raise ValueError("%s is in the table twice" % url)
        content_type, kind = TYPES[os.path.splitext(name)[1]]
        self.shell[url] = Entry(url, body, content_type, kind, False, hashlib.sha256(body).hexdigest())

    def add_neutral(self, url):
        """Put one picture's address in the table: an empty 200 of type image/png. Never an address that is not in ALL_NEUTRAL or REWARD_ADDRESSES."""
        if url not in ALL_NEUTRAL and url not in REWARD_ADDRESSES:
            raise ValueError("%s is not one of the category pictures' addresses" % url)
        if url in self.neutral or url in self.aliases:
            raise ValueError("%s is in the table twice" % url)
        self.neutral[url] = Entry(url, b"", TYPES[".png"][0], "neutral", False, hashlib.sha256(b"").hexdigest())

    def add_alias(self, url, target):
        """Put one reward address in the table with the bytes of an item picture already in it. Never an address that is not in REWARD_ADDRESSES, and never a target that is
        not a picture under /item-pictures/. The answer is `private, no-cache` with the picture's ETag (the reward's name is not a hash of its content)."""
        if url not in REWARD_ADDRESSES:
            raise ValueError("%s is not one of the reward pictures' addresses" % url)
        if url in self.aliases or url in self.neutral or url in self.entries:
            raise ValueError("%s is in the table twice" % url)
        source = self.entries.get(target)
        if source is None or not target.startswith(ITEM_FILE_PREFIX) or source.kind != "picture":
            raise ValueError("%s: %s is not a picture of the item table" % (url, target))
        self.aliases[url] = Entry(url, source.body, source.content_type, "alias", False, source.sha256)

    def item_picture_for(self, name):
        """The address of the vendored picture of the item `name`, through the item picture table's own ids (the table is read once), or None when the table, the id or the file is not there, the id's texture is one of the table's shared generic ones, or two textures claim one index."""
        if self._item_index is None:
            entry = self.entries.get(ITEM_MAP)
            try:
                data = json.loads(entry.body.decode("utf-8")) if entry else None
            except ValueError:
                data = None
            ids = data.get("ids") if isinstance(data, dict) else None
            textures = data.get("textures") if isinstance(data, dict) else None
            by_index = {}
            if isinstance(ids, dict) and isinstance(textures, dict):
                for t, n in textures.items():
                    if type(n) is int and isinstance(t, str) and re.fullmatch(r"[0-9a-f]{12}", t):
                        by_index.setdefault(n, []).append(t)
                generic = data.get("generic")
                self._item_index = ({k: v for k, v in ids.items() if type(v) is int}, by_index, {n for n in generic if type(n) is int} if isinstance(generic, list) else set())
            else:
                self._item_index = ({}, {}, set())
        ids, by_index, generic = self._item_index
        found = [] if ids.get(name) in generic else by_index.get(ids.get(name), [])  # a shared generic texture is never a reward's or a building's own picture
        url = ITEM_FILE_PREFIX + found[0] + ".png" if len(found) == 1 else None
        return url if url in self.entries else None

    @classmethod
    def load(cls, vendor_dir=VENDOR_DIR, not_served=NOT_SERVED, shell_dir=SHELL_DIR):
        """The table of every file the manifest names that may be served, and the shell's eight files. Raises ValueError (with a plain message)
        when a manifest is not what it should be or any file differs from it; the caller then serves nothing at all."""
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
            if ext not in TYPES or (ext == ".txt" and path not in SERVED_TEXT):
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
        if shell_dir is not None:
            for name, body in read_shell(shell_dir).items():
                table.add_shell(name, body)
        for url in ALL_NEUTRAL:
            table.add_neutral(url)
        for name, url in zip(ITEM_NAMES, REWARD_ADDRESSES):
            target = table.item_picture_for(name)
            if target:
                table.add_alias(url, target)
            else:
                table.add_neutral(url)  # the old answer, for a table with no picture for the item
        return table


def read_shell(shell_dir=SHELL_DIR):
    """The shell's files by name, each read and checked against portal/shell/MANIFEST.json (size and SHA-256). The manifest must name exactly the eight
    files of SHELL_FILES. Raises ValueError with a plain message for anything else: a file that differs, a missing or extra row, a link out of the
    folder, a manifest that cannot be read."""
    try:
        with open(os.path.join(shell_dir, "MANIFEST.json"), "rb") as f:
            manifest = json.loads(f.read(1 << 20).decode("utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError("the shell manifest cannot be read (%s)" % e.__class__.__name__)
    rows = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(manifest, dict) or manifest.get("schema") != 1 or not isinstance(rows, list) or len(rows) != len(SHELL_FILES):
        raise ValueError("the shell manifest is not schema 1 with exactly the shell's %d files" % len(SHELL_FILES))
    root, out = os.path.realpath(shell_dir), {}
    for row in rows:
        name, size, digest = (row.get("path"), row.get("size"), row.get("sha256")) if isinstance(row, dict) else (None, None, None)
        if name not in SHELL_FILES or name in out or type(size) is not int or not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("a shell manifest row is not one of the shell's files, a size and a SHA-256 (or repeats a file)")
        real = os.path.realpath(os.path.join(root, name))
        if os.path.dirname(real) != root:
            raise ValueError("%s leaves the shell folder" % name)
        try:
            with open(real, "rb") as f:
                body = f.read(MAX_FILE + 1)
        except OSError:
            raise ValueError("%s is in the shell manifest and cannot be read" % name)
        if len(body) > MAX_FILE or len(body) != size or hashlib.sha256(body).hexdigest() != digest:
            raise ValueError("%s differs from the shell manifest" % name)
        out[name] = body
    return out


def write_shell_manifest(shell_dir=SHELL_DIR):
    """Write portal/shell/MANIFEST.json for the files as they are now (run after any edit of a shell file, then commit both)."""
    rows = []
    for name in sorted(SHELL_FILES):
        with open(os.path.join(shell_dir, name), "rb") as f:
            body = f.read()
        rows.append({"path": name, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    with open(os.path.join(shell_dir, "MANIFEST.json"), "wb") as f:
        f.write((json.dumps({"schema": 1, "files": rows}, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    if sys.argv[1:] == ["write-shell-manifest"]:
        write_shell_manifest()
        print("portal/shell/MANIFEST.json written")
    else:
        sys.exit("usage: hosted_static.py write-shell-manifest")

