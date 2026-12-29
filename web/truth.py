# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb"]
# ///
"""The correct answer of each test view, straight from the source table and not from our file.
Usage: uv run web/truth.py    (used by web/reader.test.mjs)
       uv run web/truth.py 2  (views2.json, for the second race)"""
import json
import pathlib
import sys
import zlib

import duckdb

n = sys.argv[1] if len(sys.argv) > 1 else ""
for city in ("mumbai", "la"):
    d = pathlib.Path(__file__).resolve().parent.parent / "data" / city
    con = duckdb.connect()
    con.execute(f"CREATE TABLE s AS SELECT osm_type, osm_id, t0, t1, xmin, ymin, xmax, ymax, tags, geom FROM read_parquet('{d}/states.parquet')")
    out = []
    for v in json.loads((d / f"views{n}.json").read_text()):
        x0, y0, x1, y1 = v["box"]
        rows = con.execute("""SELECT osm_type, osm_id, tags, geom FROM s WHERE t0 <= ? AND t1 > ?
            AND xmin <= ? AND xmax >= ? AND ymin <= ? AND ymax >= ?""", [v["t"], v["t"], x1, x0, y1, y0]).fetchall()
        # One checksum per thing, over its kind, id, tags and shape.
        out.append(v | {"sums": sorted(zlib.crc32(f"{a} {b} ".encode() + c.encode() + g) for a, b, c, g in rows)})
    (d / f"truth{n}.json").write_text(json.dumps(out))
    print(city, len(out), "views,", sum(len(v["sums"]) for v in out), "things")
