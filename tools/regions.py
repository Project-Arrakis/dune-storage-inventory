"""Region names for the places of a base or a vehicle: a name, never a coordinate.

The hosted portal says where a base or a vehicle stands in words ("Hagga Rift", "Deep Desert"). The collector reads each row's map and
position from the Console and works the name out here, on its own server; only the name goes into a dataset.

The rule (the same one the Console's vehicle list and the Tau editor use):
  * The Hagga Basin is cut into twelve named regions. Every fixed world marker of the map carries the number of the region it stands in.
    A position is given the region of the NEAREST marker that has a named region (tools/hagga_regions.json holds the marker positions and
    the twelve names). It is a good guess, not the game's own answer; no region has a stated border.
  * The Deep Desert is always exactly "Deep Desert": nothing finer, no grid cell.
  * A map with no named regions (Arrakeen, Harko Village, ...), a position that is missing or is not a finite number, and a map this
    table does not know all give the map's own name ("Arrakeen"), never a coordinate. A map with no usable name gives None.
  * No name this module returns holds a digit, so a name can never be mistaken for, or carry, a position.

The functions are pure: no file is read after import, nothing is logged, and no position is kept anywhere.
"""
import json, math, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(HERE, "hagga_regions.json")
DEEP_DESERT = "Deep Desert"
MAX_NAME = 60

# The game's own names of its maps, as the Console reports them (compared without case, spaces, "_" and "-").
MAP_NAMES = {"haggabasin": "Hagga Basin", "arrakeen": "Arrakeen", "harkovillage": "Harko Village"}


def _load():
    with open(DATA_FILE, encoding="utf-8") as handle:
        data = json.load(handle)
    names, markers = {}, {}
    for game_map, table in data["names"].items():
        names[game_map] = {int(area): str(name) for area, name in table.items()}
        for name in names[game_map].values():
            if re.search(r"[0-9]", name) or not name.strip() or len(name) > MAX_NAME:
                raise ValueError("a region name must have no digit and be short: %r" % name)
    for game_map, cols in data["markers"].items():
        points = list(zip(cols["x"], cols["y"], cols["area"]))
        if not points or any(area not in names[game_map] for _, _, area in points):
            raise ValueError("a marker of %s has no named region" % game_map)  # the rule skips a marker whose region has no name; the file holds none
        markers[game_map] = tuple(points)
    return names, markers


_NAMES, _MARKERS = _load()


def _key(text):
    return re.sub(r"[\s_-]+", "", text).casefold()


def map_label(game_map):
    """The map's own name as words ("HaggaBasin" -> "Hagga Basin", "DeepDesert_1" -> "Deep Desert"), or None when the text is not a
    usable name: not a text, empty, or holding a digit other than a trailing layout number."""
    if not isinstance(game_map, str):
        return None
    text = game_map.strip()
    if not text or len(text) > MAX_NAME:
        return None
    key = _key(text)
    if key.startswith("deepdesert"):  # every layout and copy of the Deep Desert: nothing finer
        return DEEP_DESERT
    if key in MAP_NAMES:
        return MAP_NAMES[key]
    stem = re.sub(r"[\s_-]*[0-9]+$", "", text)  # a trailing layout or copy number is not part of the name
    if not re.fullmatch(r"[A-Za-z][A-Za-z '\-_]*", stem):
        return None
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem.replace("_", " ").replace("-", " "))
    return " ".join(words.split()) or None


def _coordinate(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and abs(value) < 1e12 else None  # no map is that wide: such a value is not a position


def region_of(game_map, x, y):
    """The name of the place at a position on a map, or None when the map has no usable name (see the module text). x and y are
    the game's world coordinates (centimetres); only a name leaves this function."""
    label = map_label(game_map)
    if label is None or label == DEEP_DESERT:
        return label
    px, py = _coordinate(x), _coordinate(y)
    if px is None or py is None:
        return label
    for map_key, markers in _MARKERS.items():
        if _key(map_key) != _key(label):
            continue
        best, best_area = math.inf, None
        for mx, my, area in markers:
            d = (mx - px) ** 2 + (my - py) ** 2
            if d < best:  # on a tie the first marker of the table wins (the table is in a fixed order)
                best, best_area = d, area
        return _NAMES[map_key][best_area] if best_area is not None else label
    return label
