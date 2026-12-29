# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "numpy", "shapely"]
# ///
"""Are the answers of the tiles correct? Usage: uv run race/check.py mumbai bytes.json [2]

Tiles know the real shape of a thing. Our table search uses its box. So the two lists can differ, and the check is:
  missing  things whose real shape touches the view (1 m smaller), but the tiles do not have them
  extra    things in the tiles that are not true on this date, or whose box does not touch the view (1 m larger)
"""
import json
import pathlib
import sys

import duckdb
import shapely

ROOT = pathlib.Path(__file__).resolve().parent.parent
M = 1e-5  # degrees, about 1 m


def main(city, results, n=""):
    d, con = ROOT / "data" / city, duckdb.connect()
    con.execute(f"CREATE TABLE s AS SELECT osm_id * 2 + (osm_type = 'way')::INT id, t0, t1, xmin, ymin, xmax, ymax, geom::BLOB geom FROM '{d}/states.parquet'")
    views, res = json.loads((d / f"views{n}.json").read_text()), json.loads(pathlib.Path(results).read_text())
    count = {n: [0, 0, 0, 0] for n in res}
    for k in range(len(next(iter(res.values())))):
        v = views[next(iter(res.values()))[k]["i"]]
        x0, y0, x1, y1 = v["box"]
        rows = con.execute("SELECT id, geom FROM s WHERE t0 <= ? AND t1 > ? AND xmin <= ? AND xmax >= ? AND ymin <= ? AND ymax >= ?",
                           [v["t"], v["t"], x1 + M, x0 - M, y1 + M, y0 - M]).fetchall()
        box = shapely.box(x0 + M, y0 + M, x1 - M, y1 - M)
        may = {i for i, _ in rows}
        must = {i for i, g in rows if shapely.intersects(shapely.from_wkb(g), box)}
        for n, r in res.items():
            got, c = set(r[k]["ids"]), count[n]
            c[0] += len(must)
            c[1] += len(must - got)
            c[2] += len(got - may)
            c[3] += bool(must - got or got - may)
    for n, (must, missing, extra, bad) in count.items():
        print(f"{city:7} {n:14} {must} things must be there, {missing} missing, {extra} extra, {bad} views with a difference")


if __name__ == "__main__":
    main(*sys.argv[1:])
