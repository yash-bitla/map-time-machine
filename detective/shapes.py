"""The things of one map tile through time, in tile units (0 to 1), from the source table."""
import json
import math
import pathlib
import struct

import duckdb
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
DAY = 86400 * 10 ** 6  # the table counts in microseconds
THIN = {"footway", "path", "steps", "pedestrian", "cycleway", "track", "corridor", "bridleway"}
ROADS = {"motorway": "motorway", "trunk": "trunk", "primary": "primary", "secondary": "secondary", "tertiary": "tertiary",
         "residential": "street", "unclassified": "street", "living_street": "street", "service": "service"}
PLANT = {"park", "garden", "pitch", "golf_course", "nature_reserve", "playground", "forest", "grass", "recreation_ground", "meadow",
         "cemetery", "village_green", "wood", "scrub", "grassland", "wetland", "farmland", "orchard", "heath"}


def kind(g, area):
    """What a map draws for these tags: (class, is it an area), or None."""
    if g.get("building", "no") != "no":
        return ("building", True) if area else None
    if "building:part" in g:
        return None
    if area:
        if g.get("natural") in ("water", "bay") or g.get("waterway") == "riverbank" or g.get("landuse") in ("reservoir", "basin"):
            return "water", True
        for key in ("leisure", "landuse", "natural"):
            if g.get(key) in PLANT:
                return {"wood": "wood", "forest": "wood", "scrub": "wood", "pitch": "pitch"}.get(g[key], "green"), True
        if g.get("natural") in ("beach", "sand"):
            return "sand", True
        if g.get("amenity") in ("school", "university", "college", "hospital", "kindergarten"):
            return "school", True
        if g.get("amenity") == "parking":
            return "parking", True
        if g.get("landuse") in ("residential", "commercial", "industrial", "retail", "military", "railway", "construction"):
            return g["landuse"], True
        if "aeroway" in g:
            return "aeroway", True
    h = g.get("highway")
    if h:
        return ("path", False) if h in THIN else (ROADS.get(h.replace("_link", ""), ""), False) if h.replace("_link", "") in ROADS else None
    if g.get("railway") in ("rail", "light_rail", "subway", "tram", "monorail"):
        return "rail", False
    if g.get("waterway") in ("river", "stream", "canal", "drain"):
        return "stream", False
    if g.get("aeroway") in ("runway", "taxiway"):
        return "runway", False
    return None


FINE = {"natural": {"water": "water", "bay": "water", "wetland": "wetland", "wood": "wood", "scrub": "scrub", "heath": "scrub", "grassland": "grass",
                    "beach": "sand", "sand": "sand", "bare_rock": "rock"},
        "waterway": {"riverbank": "water", "dock": "water"},
        "aeroway": {"terminal": "building", "aerodrome": "aerodrome", "apron": "apron", "helipad": "apron", "runway": "runway area", "taxiway": "runway area"},
        "leisure": {"pitch": "pitch", "track": "pitch", "park": "park", "garden": "park", "golf_course": "golf", "playground": "play",
                    "sports_centre": "sport", "stadium": "sport", "swimming_pool": "water"},
        "landuse": {"reservoir": "water", "basin": "water", "forest": "wood", "grass": "grass", "meadow": "grass", "village_green": "grass",
                    "recreation_ground": "grass", "cemetery": "cemetery", "farmland": "farm", "orchard": "farm", "farmyard": "farm",
                    "construction": "construction", "brownfield": "construction", "landfill": "construction", "greenfield": "construction",
                    "quarry": "rock", "religious": "religious", "garages": "garages", "residential": "residential", "commercial": "commercial",
                    "industrial": "industrial", "retail": "retail", "military": "military", "railway": "railway"},
        "amenity": {"school": "school", "university": "school", "college": "school", "hospital": "school", "kindergarten": "school", "parking": "parking"},
        "man_made": {"water_works": "industrial", "wastewater_plant": "industrial", "bridge": "bridge", "pier": "pier"},
        "highway": {"pedestrian": "square", "footway": "square"}}


def fine(g, area):
    """Like kind(), with more classes. The second version of the dater uses it."""
    if area and g.get("building", "no") == "no" and "building:part" not in g:
        for key, values in FINE.items():
            if g.get(key) in values and (key != "highway" or g.get("area") == "yes"):
                return values[g[key]], True
    k = kind(g, area)
    return k if k and (k[0] == "building" or not k[1]) else None


def parts(b, at=0):
    """Read one WKB shape: a list of (is it an area, rings), and the next position."""
    end = "<" if b[at] else ">"
    t, = struct.unpack_from(end + "I", b, at + 1)
    at += 5

    def line(at):
        n, = struct.unpack_from(end + "I", b, at)
        return np.frombuffer(b, end + "f8", n * 2, at + 4).reshape(-1, 2), at + 4 + n * 16
    if t == 1:
        return [], at + 16
    if t == 2:
        p, at = line(at)
        return [(False, [p])], at
    n, = struct.unpack_from(end + "I", b, at)
    at += 4
    if t == 3:
        rings = []
        for _ in range(n):
            p, at = line(at)
            rings.append(p)
        return [(True, rings)], at
    out = []
    for _ in range(n):
        more, at = parts(b, at)
        out += more
    return out, at


def load(city, z, x, y, edge=.06, kind=kind, relations=False):
    """Rows (first day, end day, class, is it an area, rings). Days are fractions, from 1970."""
    n = 2 ** z
    lon = lambda v: v / n * 360 - 180
    lat = lambda v: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v / n))))
    box = lon(x - edge), lat(y + 1 + edge), lon(x + 1 + edge), lat(y - edge)
    files = [f"{ROOT}/data/{city}/{n}.parquet" for n in (["states", "relations"] if relations else ["states"])]
    db = duckdb.connect(config={"threads": 2})
    db.execute("SET enable_progress_bar = false")
    rows = db.execute(
        f"""SELECT t0, t1, tags, geom::BLOB FROM read_parquet({files})
            WHERE osm_type <> 'node' AND xmax >= {box[0]} AND xmin <= {box[2]} AND ymax >= {box[1]} AND ymin <= {box[3]}
            ORDER BY osm_type, osm_id, t0""").fetchall()
    out = []
    for t0, t1, tags, geom in rows:
        g = json.loads(tags)
        for area, rings in parts(bytes(geom))[0]:
            k = kind(g, area)
            if not k:
                continue
            put = [np.column_stack([(r[:, 0] + 180) / 360 * n - x,
                                    (1 - np.arcsinh(np.tan(np.radians(r[:, 1]))) / math.pi) / 2 * n - y]) for r in rings]
            out.append((t0 / DAY, t1 / DAY, k[0], k[1], put))
    return out
