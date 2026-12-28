# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""A harder look at the limit check. Usage: uv run stage1/limit_small.py mumbai

Added AFTER the first Mumbai result, because a few huge things (coastline, metro lines)
filled most of the bytes in every view. Same places and dates as limit.json, but without
things that were ever wider or taller than 0.01 degrees (about 1 km).
This does not replace the rule in limit.py.
"""
import json
import statistics as st
import sys

import duckdb
import pyarrow.compute as pc

from limit import PERIODS, ROOT, size


def main(city):
    d = ROOT / "data" / city
    con = duckdb.connect()
    con.execute("SET memory_limit='8GB'")
    con.execute(f"""CREATE TABLE s AS SELECT * FROM read_parquet('{d}/states.parquet')
        QUALIFY max(greatest(xmax-xmin, ymax-ymin)) OVER (PARTITION BY osm_type, osm_id) <= 0.01""")
    kept, gone = con.sql(f"""SELECT (SELECT count(*) FROM s),
        (SELECT count(*) FROM read_parquet('{d}/states.parquet')) - (SELECT count(*) FROM s)""").fetchall()[0]
    print(f"{city}: {kept} states kept, {gone} states of huge things left out")
    import math
    lat0 = con.sql("SELECT median((ymin+ymax)/2) FROM s").fetchall()[0][0]
    ky, kx = 1 / 111.32, 1 / (111.32 * math.cos(math.radians(lat0)))
    rows = []
    for r in json.loads((d / "limit.json").read_text()):
        h = r["km"] / 2
        tab = con.sql(f"""SELECT * FROM s WHERE xmin <= {r['x']+h*kx} AND xmax >= {r['x']-h*kx}
            AND ymin <= {r['y']+h*ky} AND ymax >= {r['y']-h*ky} ORDER BY osm_type, osm_id, t0""").to_arrow_table()
        started = tab.filter(pc.less_equal(tab["t0"], r["t"]))
        alive = started.filter(pc.greater(started["t1"], r["t"]))
        rows.append({**r, "all": size(tab), "started": size(started), "alive": size(alive)})
    use = [r for r in rows if r["all"]]
    print(f"{len(rows) - len(use)} of {len(rows)} views have no small things at all")
    ratio = lambda rs, k: st.median(r["alive"] / r[k] if r[k] else 1.0 for r in rs)
    print(f"{'group':14} alive/all  alive/started  median KB alive, all")
    for area in ("quiet", "busy"):
        for p in PERIODS:
            g = [r for r in use if (r["area"], r["period"]) == (area, p)]
            print(f"{area+' '+p:14} {ratio(g,'all'):9.2f} {ratio(g,'started'):14.2f}  "
                  f"{st.median(r['alive'] for r in g)/1e3:10.1f}, {st.median(r['all'] for r in g)/1e3:.1f}")
    print(f"{'ALL':14} {ratio(use,'all'):9.2f} {ratio(use,'started'):14.2f}")


if __name__ == "__main__":
    main(sys.argv[1])
