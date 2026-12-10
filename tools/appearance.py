#!/usr/bin/env python3
"""Character appearance for the hosted Player Portal: what the Appearance tab shows, built on the server from two things only.

  1. the player's own dataset (the collector's read of the Console: what the character wears and carries), and
  2. a capture manifest, a small file the OPERATOR makes with tools/appearance_ingest.py: the approved pictures of the character
     (taken in the game by the player), when each was taken, what gear each one shows, and the player's display preferences.

Nothing here talks to the Console, to a player or to a renderer. The picture source is only a list in the manifest, so a later
renderer that writes the same manifest (source "renderer") changes nothing in this file, in the page or in the route.

What the Console does and does not say (inspected: the `GET /api/players/{playerId}/inventory` route of the Console source, v1.4.48):
  * It lists the carried containers, each row tagged with `inventory_type`: 0 backpack, 1 character (worn), 15 loadout (held
    weapons and tools), 30 unique-gear schematics. Emote and cosmetic containers (14, 27) are left out by the Console itself.
    The collector keeps this as `player.inventory.rows[].kind`: Backpack, Gear, Loadout, Schematics.
  * It strips the item's own stats blob. So an applied armor variant, a transmog (appearance override), a swatch, whether the
    helmet is shown or hidden, and Eyes of Ibad are NOT in any route this project reads. They come from the game database instead, by the
    collector's allow-listed read (tools/look_reader.py, kept as `player.look` in the dataset) when the operator has set that up. Where
    that read is missing or failed they are reported as "unknown", never guessed from the items or from the cosmetics the player has
    unlocked (`customizations` says what is owned, not what is applied).
  * Nothing says which weapon is drawn. A weapon in a hotbar slot is a "loadout option"; the display weapon is the player's own
    choice for the picture, never described as drawn.

Output rules (docs/PORTAL.md, Appearance): backpack rows and schematics never leave this module; no item id or inventory id is
carried (only the item's template key, which the Inventory tab already shows); times are ISO text, ages are whole seconds.
"""
import datetime, hashlib, json, os, re, shutil, stat

import look_reader

SCHEMA = 1
VIEWS = ("avatar", "card")
VARIANTS = ("hooded", "unhooded")
EYES = ("default", "ibad")
MAX_MANIFEST = 64 << 10
MAX_IMAGE = 2 << 20
MAX_IMAGES = 24
MAX_GEAR = 40            # equipped item keys one capture may say it shows (a character wears about ten things)
MAX_ROWS = 1000          # inventory rows read from a dataset (the collector keeps 600); beyond this the read counts as cut
STEM = re.compile(r"[0-9a-f]{32}")
KEY = re.compile(r"[A-Za-z0-9_]{1,120}")
SHA256 = re.compile(r"[0-9a-f]{64}")
ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,6})?(Z|[+-]\d{2}:\d{2})")
GEAR_READ_TOLERANCE = 15 * 60   # the dataset's own time and its gear read's time may differ by this much and still be one build
# What the Console cannot tell us (see the module text). Each is reported as unknown until a verified source exists.
APPLIED = ("armorVariant", "transmog", "swatch", "helmetVisibility", "eyesOfIbad")
SLOT_ORDER = ("Helmet", "Top", "Bottom", "Gloves", "Boots", "Stillsuit")
UNKNOWN_REASON = "The Console does not report this."
UNKNOWN_EYES = "The Console does not report Eyes of Ibad. The picture follows the preference set for the portal."

_ENTRY_KEYS = {"n", "view", "variant", "eyes", "weapon", "capturedAt", "width", "height", "bytes", "sha256", "approved", "depicts", "source"}
_DEPICTS_KEYS = {"gear", "weapon"}
_PREF_KEYS = {"variant", "eyes", "weapon"}


# ------------------------------------------------------------------------------------------------ times
def parse_time(value):
    """Seconds since the epoch for an ISO 8601 text with a zone, else None (a text without a zone is not a time we can compare)."""
    if not isinstance(value, str):
        return None
    m = ISO.fullmatch(value.strip())
    if not m:
        return None
    try:
        return datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def iso(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------------ the manifest
def _is_key(value):
    return isinstance(value, str) and KEY.fullmatch(value) is not None


def _entry(raw):
    """One validated image entry, or None. Strict: any key, type or value outside the closed lists drops the entry."""
    if not isinstance(raw, dict) or set(raw) - _ENTRY_KEYS:
        return None
    n, view, variant, eyes = raw.get("n"), raw.get("view"), raw.get("variant"), raw.get("eyes", "default")
    weapon, captured = raw.get("weapon"), raw.get("capturedAt")
    if not (isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 99) or view not in VIEWS or variant not in VARIANTS or eyes not in EYES:
        return None
    if weapon is not None and not _is_key(weapon):
        return None
    if weapon is not None and view != "card":
        return None  # a weapon belongs to the full-body card only
    if eyes == "ibad" and variant != "unhooded":
        return None  # the hooded lenses stay as they are: there is no Eyes of Ibad capture of the hooded view
    if parse_time(captured) is None or raw.get("approved") is not True and raw.get("approved") is not False:
        return None
    size = {}
    for key, low, high in (("width", 64, 4096), ("height", 64, 4096), ("bytes", 1, MAX_IMAGE)):
        v = raw.get(key)
        if not (isinstance(v, int) and not isinstance(v, bool) and low <= v <= high):
            return None
        size[key] = v
    if not (isinstance(raw.get("sha256"), str) and SHA256.fullmatch(raw["sha256"])):
        return None
    source = raw.get("source", "capture")
    if source not in ("capture", "renderer"):
        return None
    depicts = raw.get("depicts")
    if depicts is not None:
        if not isinstance(depicts, dict) or set(depicts) - _DEPICTS_KEYS:
            return None
        gear = depicts.get("gear")
        if not (isinstance(gear, list) and len(gear) <= MAX_GEAR and all(_is_key(g) for g in gear)):
            return None
        dw = depicts.get("weapon")
        if dw is not None and not _is_key(dw):
            return None
        depicts = {"gear": sorted(set(gear)), "weapon": dw}
    return {"n": n, "view": view, "variant": variant, "eyes": eyes, "weapon": weapon, "capturedAt": captured, **size,
            "sha256": raw["sha256"], "approved": raw["approved"], "depicts": depicts, "source": source}


def validate_manifest(raw):
    """The manifest as a clean dict, or None when it is not exactly the shape this version writes. A bad entry is dropped by itself;
    a duplicate number or a duplicate slot (same view, variant, eyes and weapon, both approved) makes the whole file unusable, because
    which one is meant cannot be told."""
    if not isinstance(raw, dict) or set(raw) - {"schema", "images", "preferences"} or raw.get("schema") != SCHEMA:
        return None
    rows = raw.get("images")
    if not isinstance(rows, list) or len(rows) > MAX_IMAGES:
        return None
    images, numbers, slots = [], set(), set()
    for r in rows:
        e = _entry(r)
        if e is None:
            continue
        slot = (e["view"], e["variant"], e["eyes"], e["weapon"])
        if e["n"] in numbers or (e["approved"] and slot in slots):
            return None
        numbers.add(e["n"])
        if e["approved"]:
            slots.add(slot)
        images.append(e)
    prefs = raw.get("preferences") or {}
    if not isinstance(prefs, dict) or set(prefs) - _PREF_KEYS:
        return None
    clean = {}
    if prefs.get("variant") in VARIANTS:
        clean["variant"] = prefs["variant"]
    if prefs.get("eyes") in EYES:
        clean["eyes"] = prefs["eyes"]
    if _is_key(prefs.get("weapon")):
        clean["weapon"] = prefs["weapon"]
    return {"schema": SCHEMA, "images": images, "preferences": clean}


def folder_of(captures, stem):
    """The player's capture folder (a path), or None when the stem is not a dataset token's 32 hex digits."""
    if not captures or not isinstance(stem, str) or not STEM.fullmatch(stem):
        return None
    folder = os.path.join(os.path.realpath(captures), stem)
    if os.path.islink(folder) or os.path.realpath(folder) != folder:  # a player's folder is a real folder inside the captures folder, never a link out of it
        return None
    return folder


def stem_of(token):
    """The folder name for a dataset file name (`<32 hex>.json`), or None."""
    m = re.fullmatch(r"([0-9a-f]{32})\.json", token or "")
    return m.group(1) if m else None


def load_manifest(captures, stem):
    """The player's validated manifest, or None (no folder, no file, too big, not JSON, not the expected shape)."""
    folder = folder_of(captures, stem)
    if folder is None:
        return None
    path = os.path.join(folder, "manifest.json")
    try:
        if os.path.islink(path) or os.path.getsize(path) > MAX_MANIFEST:
            return None
        with open(path, encoding="utf-8") as f:
            return validate_manifest(json.load(f))
    except (OSError, ValueError, RecursionError):
        return None


def read_image(captures, stem, n):
    """(bytes, sha256) of approved image number n, or None. The size, the WebP header and the SHA-256 the manifest recorded must all
    agree: a file swapped or damaged after approval is not served."""
    manifest = load_manifest(captures, stem)
    folder = folder_of(captures, stem)
    entry = next((e for e in manifest["images"] if e["n"] == n and e["approved"]), None) if manifest else None
    if entry is None or folder is None:
        return None
    path = os.path.join(folder, "i%d.webp" % n)
    try:
        if os.path.islink(path) or os.path.getsize(path) != entry["bytes"] or entry["bytes"] > MAX_IMAGE:
            return None
        with open(path, "rb") as f:
            body = f.read(MAX_IMAGE + 1)
    except OSError:
        return None
    if len(body) != entry["bytes"] or body[:4] != b"RIFF" or body[8:12] != b"WEBP" or hashlib.sha256(body).hexdigest() != entry["sha256"]:
        return None
    return body, entry["sha256"]


def remove_captures(captures, stem):
    """Delete the player's whole capture folder (their pictures and manifest). True when nothing of theirs is left under the captures folder.

    Looks at the name itself (lstat), not at what folder_of() will serve: a name that is a link is removed as a link and what it points at is
    never touched (it may be another player's folder or a place outside the captures folder), and a name that is a real folder is removed with
    what is in it (a link inside it is removed as a link, never followed)."""
    if not captures or not isinstance(stem, str) or not STEM.fullmatch(stem):
        return True
    folder = os.path.join(os.path.realpath(captures), stem)
    try:
        if stat.S_ISLNK(os.lstat(folder).st_mode):
            os.remove(folder)
        else:
            shutil.rmtree(folder)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    try:
        os.lstat(folder)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return False


# ------------------------------------------------------------------------------------------------ gear
def _words(key):
    return {w.lower() for w in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", key)}


def slot_label(item, category=""):
    """A plain slot word for a worn item, from its template key (the Console gives no slot name): Helmet, Top, Bottom, Gloves, Boots,
    Stillsuit, else its category, else 'Worn item'. Used only for the order and the label in the gear panel."""
    words = _words(item)
    for label in SLOT_ORDER:
        if label.lower() in words:
            return label
    return category if isinstance(category, str) and 0 < len(category) <= 40 else "Worn item"


def _row_name(row):
    name = row.get("name")
    return name if isinstance(name, str) and 0 < len(name) <= 120 else None


def gear_of(data):
    """What the dataset's last successful gear read shows: {"observedAt", "truncated", "equipped", "weapons", "tools"} or None when the
    dataset has no inventory section (never read). Only rows of kind Gear (worn) and Loadout (hotbar) are used: backpack and
    schematic rows are dropped here and go no further. Rows are returned as {"item", "name"?, "slot"} with the slot as a number or label."""
    player = data.get("player") if isinstance(data, dict) else None
    inv = player.get("inventory") if isinstance(player, dict) else None
    rows = inv.get("rows") if isinstance(inv, dict) else None
    if not isinstance(rows, list):
        return None
    equipped, weapons, tools = [], [], []
    for r in rows[:MAX_ROWS]:
        if not isinstance(r, dict) or not _is_key(r.get("item")):
            continue
        kind, item = r.get("kind"), r["item"]
        number = r.get("slot") if isinstance(r.get("slot"), int) and not isinstance(r.get("slot"), bool) and r["slot"] >= 0 else None
        out = {"item": item}
        if _row_name(r):
            out["name"] = _row_name(r)
        if kind == "Gear":
            out["slot"] = slot_label(item, r.get("category") or "")
            out["position"] = number
            equipped.append(out)
        elif kind == "Loadout":
            out["position"] = number
            category = r.get("category") if isinstance(r.get("category"), str) else ""
            (weapons if "weapon" in category.lower() else tools).append(out)
    order = {label: i for i, label in enumerate(SLOT_ORDER)}
    equipped.sort(key=lambda g: (order.get(g["slot"], len(order)), g["position"] if g["position"] is not None else 999, g["item"]))
    for group in (weapons, tools):
        group.sort(key=lambda g: (g["position"] if g["position"] is not None else 999, g["item"]))
    observed = inv.get("observedAt") if isinstance(inv.get("observedAt"), str) and parse_time(inv.get("observedAt")) is not None else None
    return {"observedAt": observed, "truncated": inv.get("truncated") is True or len(rows) > MAX_ROWS, "equipped": equipped, "weapons": weapons, "tools": tools}


# ------------------------------------------------------------------------------------------------ choosing a picture
def pick(images, view, variant, eyes="default", weapon=None):
    """The picture to show and what could not be matched: {"image", "eyesMatched", "weaponMatched"} or None.

    `images` are the approved images (any order). The rules, which portal/js/appearanceview.js repeats and portal/tests/fixtures/appearance-pick.json
    holds both to:
      * only pictures of the asked view and variant are considered; none gives None;
      * the hooded view has no Eyes of Ibad picture (the lenses stay as they are): eyes is ignored there and eyesMatched is True;
      * unhooded with eyes "ibad": the Eyes of Ibad picture, else the standard one with eyesMatched False; with eyes "default": the
        standard one only (an Eyes of Ibad picture is never shown for a request for the standard eyes; with only that one, None);
      * the card with a weapon: the picture that shows that weapon, else the unarmed picture with weaponMatched False; a picture that
        shows another weapon is never used for this one. The avatar and a card with no weapon ignore weapons (an armed picture is not
        used when the request names no weapon: weaponMatched True for it).
    """
    pool = [i for i in images if i["view"] == view and i["variant"] == variant]
    if not pool:
        return None
    want_ibad = variant == "unhooded" and eyes == "ibad"
    eye_ok = [i for i in pool if i["eyes"] == ("ibad" if want_ibad else "default")]
    eyes_matched = True
    if not eye_ok and want_ibad:
        eye_ok, eyes_matched = [i for i in pool if i["eyes"] == "default"], False
    if not eye_ok:
        return None
    if view == "card" and weapon:
        armed = [i for i in eye_ok if i["weapon"] == weapon]
        if armed:
            return {"image": armed[0], "eyesMatched": eyes_matched, "weaponMatched": True}
        bare = [i for i in eye_ok if i["weapon"] is None]
        return {"image": bare[0], "eyesMatched": eyes_matched, "weaponMatched": False} if bare else None
    bare = [i for i in eye_ok if i["weapon"] is None]
    return {"image": bare[0], "eyesMatched": eyes_matched, "weaponMatched": True} if bare else None


# ------------------------------------------------------------------------------------------------ the answer
def _state_of(image, gear):
    """How a picture's depicted gear compares with the last read: current, out-of-date (a verified change) or unknown (cannot tell)."""
    depicts = image.get("depicts")
    if depicts is None or gear is None:
        return {"state": "unknown", "added": [], "removed": []}
    now_keys = {g["item"]: g for g in gear["equipped"]}
    then = set(depicts["gear"])
    added = [{"item": k, **({"name": now_keys[k]["name"]} if "name" in now_keys[k] else {})} for k in sorted(set(now_keys) - then)]
    removed = [{"item": k} for k in sorted(then - set(now_keys))]
    if gear.get("truncated"):
        # the Console's list was cut: an item that is missing may only be missing from the cut list, so "no longer worn" is not verified. An item
        # that is there is really worn, so a new one still shows; with nothing new the picture cannot be called current either.
        return {"state": "out-of-date" if added else "unknown", "added": added, "removed": []}
    return {"state": "out-of-date" if added or removed else "current", "added": added, "removed": removed}


def look_of(data):
    """The dataset's look settings re-checked on the way out ({"observedAt", "helmetShown", "eyesOfIbad", "items"}), or None when the dataset
    has none or they are not of the allow-listed shape (the same check the collector made, made again here)."""
    player = data.get("player") if isinstance(data, dict) else None
    raw = player.get("look") if isinstance(player, dict) else None
    if not isinstance(raw, dict):
        return None
    seen = look_reader.shape({k: raw.get(k) for k in ("helmetShown", "eyesOfIbad", "items") if k in raw})
    if seen is None:
        return None
    seen["observedAt"] = raw["observedAt"] if isinstance(raw.get("observedAt"), str) and parse_time(raw["observedAt"]) is not None else None
    return seen


def _look_words(text):
    """A variant or swatch key as words for a person: underscores to spaces, nothing else changed."""
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip()


def _attach_look(rows, kind, look):
    """The gear rows with the applied variant and swatch the game stores for the same item in the same slot (only when both match)."""
    by = {(i["item"], i["slot"]): i for i in look["items"] if i["kind"] == kind}
    out = []
    for r in rows:
        got = by.get((r["item"], r.get("position")))
        if got:
            r = dict(r, **{k: _look_words(got[k]) for k in ("variant", "swatch") if k in got})
        out.append(r)
    return out


def _verified(look, gear):
    """The APPLIED keys the game's own settings settle, as {key: text}, from a look and the gear rows (see build)."""
    out = {}
    if look is None:
        return out
    if look["helmetShown"] is not None:
        out["helmetVisibility"] = "Shown" if look["helmetShown"] else "Hidden"
    if look["eyesOfIbad"] is not None:
        out["eyesOfIbad"] = "On" if look["eyesOfIbad"] else "Off"
    worn = [i for i in look["items"] if i["kind"] == "worn" and i["item"] in {g["item"] for g in (gear["equipped"] if gear else [])}]
    if worn or look["items"]:
        with_variant = [i for i in worn if "variant" in i]
        with_swatch = [i for i in worn if "swatch" in i]
        out["armorVariant"] = "%d of %d worn pieces carry an applied look" % (len(with_variant), len(worn)) if worn else "No worn pieces"
        out["transmog"] = "The game keeps an applied look as the item's variant: see each piece under Worn"
        out["swatch"] = ", ".join(sorted({_look_words(i["swatch"]) for i in with_swatch})[:4]) or "None applied"
    return out


def build(data, manifest, now, verified=None):
    """The Appearance tab's answer for one dataset, as plain data. Nothing in it is an account, an inventory row or a backpack item.

    data: the player's dataset (a dict). manifest: validate_manifest's result or None. now: epoch seconds. verified: reserved for a
    verified source of the applied appearance; a dict of the APPLIED keys to text. Default: what the dataset's `player.look` settles."""
    images = [i for i in (manifest["images"] if manifest else []) if i["approved"]]
    prefs = manifest["preferences"] if manifest else {}
    gear = gear_of(data)
    look = look_of(data)
    if gear is not None and look is not None:
        gear = dict(gear, equipped=_attach_look(gear["equipped"], "worn", look), weapons=_attach_look(gear["weapons"], "hotbar", look),
                    tools=_attach_look(gear["tools"], "hotbar", look))
    if verified is None:
        verified = _verified(look, gear)
    data_time = parse_time(data.get("observedAt")) if isinstance(data, dict) else None
    out = {"schema": SCHEMA, "source": images[0]["source"] if images else None}
    gear_time = parse_time(gear["observedAt"]) if gear else None
    if gear is None:
        out["gear"] = None
    else:
        read_now = None if gear_time is None or data_time is None else abs(data_time - gear_time) <= GEAR_READ_TOLERANCE or data_time < gear_time
        out["gear"] = {"observedAt": gear["observedAt"], "ageSeconds": None if gear_time is None else max(0, int(now - gear_time)),
                       "readAtLatestUpdate": read_now, "truncated": gear["truncated"],
                       "equipped": [{k: v for k, v in g.items() if k != "position"} for g in gear["equipped"]],
                       "weapons": [{k: v for k, v in g.items() if k != "position"} for g in gear["weapons"]],
                       "tools": [{k: v for k, v in g.items() if k != "position"} for g in gear["tools"]]}
    # the display weapon: the player's preference when it is still in the hotbar, else the first hotbar weapon; never "drawn"
    weapons = gear["weapons"] if gear else []
    chosen, how = None, None
    if prefs.get("weapon") and any(w["item"] == prefs["weapon"] for w in weapons):
        chosen, how = next(w for w in weapons if w["item"] == prefs["weapon"]), "preference"
    elif weapons:
        chosen, how = weapons[0], "default"
    out["displayWeapon"] = None if chosen is None else {"item": chosen["item"], **({"name": chosen["name"]} if "name" in chosen else {}), "source": how}
    out["weaponNote"] = "The Console lists the weapons in your hotbar. It does not say which one is drawn."
    # the pictures, each with how it compares with the last gear read
    listed = []
    for i in sorted(images, key=lambda x: x["n"]):
        s = _state_of(i, gear)
        entry = {"src": "appearance/i%d.webp" % i["n"], "view": i["view"], "variant": i["variant"], "eyes": i["eyes"], "weapon": i["weapon"],
                 "capturedAt": i["capturedAt"], "width": i["width"], "height": i["height"], "state": s["state"],
                 "added": s["added"], "removed": s["removed"]}
        if i["weapon"] is not None:  # an armed picture whose weapon left the hotbar shows a weapon the character no longer has there
            entry["weaponInLoadout"] = None if gear is None else any(w["item"] == i["weapon"] for w in weapons)
        if i["depicts"] is not None:
            entry["depictsWeapon"] = i["depicts"]["weapon"]
        listed.append(entry)
    out["images"] = listed
    out["variants"] = {v: [x for x in VARIANTS if any(i["view"] == v and i["variant"] == x for i in images)] for v in VIEWS}
    default_variant = prefs.get("variant") if prefs.get("variant") in out["variants"]["card"] + out["variants"]["avatar"] else None
    stored = None if look is None or look["helmetShown"] is None else ("hooded" if look["helmetShown"] else "unhooded")
    if default_variant is None and stored in out["variants"]["card"] + out["variants"]["avatar"]:
        default_variant = stored  # no choice of the player's own yet: the picture that matches the character's saved hood setting
    if default_variant is None:
        both = [x for x in VARIANTS if any(i["variant"] == x for i in images)]
        default_variant = "hooded" if "hooded" in both else (both[0] if both else None)
    eyes_default = prefs.get("eyes") or ("ibad" if look is not None and look["eyesOfIbad"] is True and any(i["eyes"] == "ibad" for i in images) else "default")
    out["defaults"] = {"variant": default_variant, "eyes": eyes_default,
                       "weapon": out["displayWeapon"]["item"] if out["displayWeapon"] else None}
    known = look is not None and look["eyesOfIbad"] is not None
    out["eyesOfIbad"] = {"pictureAvailable": any(i["eyes"] == "ibad" for i in images), "source": "game" if known else "preference",
                         "note": "Eyes of Ibad is %s in your character's saved settings. The picture follows the choice made here." % ("on" if look["eyesOfIbad"] else "off") if known else UNKNOWN_EYES}
    out["look"] = None if look is None else {"observedAt": look["observedAt"], "ageSeconds": None if parse_time(look["observedAt"]) is None else max(0, int(now - parse_time(look["observedAt"])))}
    applied = {}
    for key in APPLIED:
        value = (verified or {}).get(key)
        applied[key] = {"status": "unknown", "reason": UNKNOWN_EYES if key == "eyesOfIbad" else UNKNOWN_REASON} if value is None \
            else {"status": "verified", "value": value if isinstance(value, str) else ("On" if value else "Off")}
    out["applied"] = applied
    return out
