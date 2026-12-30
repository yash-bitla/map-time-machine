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


def load(city, z, x, y, edge=.06):
    """Rows (first day, end day, class, is it an area, rings). Days are fractions, from 1970."""
    n = 2 ** z
    lon = lambda v: v / n * 360 - 180
    lat = lambda v: math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * v / n))))
    box = lon(x - edge), lat(y + 1 + edge), lon(x + 1 + edge), lat(y - edge)
    rows = duckdb.connect(config={"threads": 2}).execute(
        f"""SELECT t0, t1, tags, geom::BLOB FROM '{ROOT}/data/{city}/states.parquet'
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
