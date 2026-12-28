# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Step A, the limit check. Usage: uv run stage1/limit.py mumbai

For random places and dates, compare:
  alive   - compressed bytes of the states true on that date (a perfect layout reads only these)
  started - also the states that ended before the date (a layout sorted by time could skip the rest)
  all     - every state in that place (what a table sorted only by place must read)

Rule, fixed before the first run: continue only if the median of alive/all is at most 0.5.
These samples use their own seed. They are not the 240 test queries.
"""
import json
import math
import pathlib
import random
import statistics as st
import sys
from datetime import datetime, timedelta, timezone

import duckdb
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from fetch import CITIES

ROOT = pathlib.Path(__file__).resolve().parent.parent
SEED, PER_GROUP = 101, 20
PERIODS = {"early": ("2008-01-01", "2014-01-01"), "middle": ("2014-01-01", "2020-01-01"),
           "late": ("2020-01-01", "2026-12-01")}


def size(table):
    """Compressed bytes of the data only, without the file footer."""
    if table.num_rows == 0:
        return 0
    sink = pa.BufferOutputStream()
    pq.write_table(table, sink, compression="zstd")
    m = pq.read_metadata(pa.BufferReader(sink.getvalue()))
    return sum(m.row_group(g).column(c).total_compressed_size
               for g in range(m.num_row_groups) for c in range(m.num_columns))


def main(city):
    d = ROOT / "data" / city
    con = duckdb.connect()
    con.execute("SET memory_limit='8GB'")
    con.execute(f"CREATE TABLE s AS SELECT * FROM read_parquet('{d}/states.parquet')")
    lat0 = con.sql("SELECT median((ymin+ymax)/2) FROM s").fetchall()[0][0]
    ky, kx = 1 / 111.32, 1 / (111.32 * math.cos(math.radians(lat0)))  # degrees in 1 km
    # Keep every view inside the fetched box. Outside it we hold only parts of long lines.
    bx0, by0, bx1, by1 = CITIES[city][0]
    bx0, by0, bx1, by1 = bx0 + 1.5 * kx, by0 + 1.5 * ky, bx1 - 1.5 * kx, by1 - 1.5 * ky
    cells = con.sql(f"""SELECT floor((xmin+xmax)/2/{kx})::INT x, floor((ymin+ymax)/2/{ky})::INT y, count(*) n
                        FROM s WHERE (xmin+xmax)/2 BETWEEN {bx0} AND {bx1}
                        AND (ymin+ymax)/2 BETWEEN {by0} AND {by1} GROUP BY ALL ORDER BY n, x, y""").fetchall()
    areas = {"quiet": cells[:len(cells) // 2], "busy": cells[-(len(cells) // 4):]}
    print(f"{city}: {len(cells)} squares of 1 km with data. States per square: quiet up to "
          f"{areas['quiet'][-1][2]}, busy from {areas['busy'][0][2]}")
    rng, rows = random.Random(f"{SEED}-{city}"), []
    for area, pool in areas.items():
        for period, (a, b) in PERIODS.items():
            a, b = (datetime.fromisoformat(v).replace(tzinfo=timezone.utc) for v in (a, b))
            for i in range(PER_GROUP):
                cx, cy, _ = rng.choice(pool)
                x = min(max((cx + rng.random()) * kx, bx0), bx1)
                y = min(max((cy + rng.random()) * ky, by0), by1)
                km = 1 if i % 2 == 0 else 3
                t = int((a + timedelta(seconds=rng.random() * (b - a).total_seconds())).timestamp() * 1e6)
                tab = con.sql(f"""SELECT * FROM s WHERE xmin <= {x + km*kx/2} AND xmax >= {x - km*kx/2}
                                  AND ymin <= {y + km*ky/2} AND ymax >= {y - km*ky/2}
                                  ORDER BY osm_type, osm_id, t0""").to_arrow_table()
                t0, t1 = tab["t0"], tab["t1"]
                started = tab.filter(pc.less_equal(t0, t))
                alive = started.filter(pc.greater(started["t1"], t))
                rows.append(dict(area=area, period=period, km=km, x=x, y=y, t=t,
                                 n_all=tab.num_rows, n_alive=alive.num_rows,
                                 all=size(tab), started=size(started), alive=size(alive)))
    (d / "limit.json").write_text(json.dumps(rows))
    use = [r for r in rows if r["all"]]
    ratio = lambda rs, k: st.median(r["alive"] / r[k] if r[k] else 1.0 for r in rs)
    print(f"{'group':14} alive/all  alive/started  median KB alive, all")
    for area in areas:
        for period in PERIODS:
            g = [r for r in use if r["area"] == area and r["period"] == period]
            print(f"{area+' '+period:14} {ratio(g,'all'):9.2f} {ratio(g,'started'):14.2f}"
                  f"  {st.median(r['alive'] for r in g)/1e3:10.1f}, {st.median(r['all'] for r in g)/1e3:.1f}")
    m = ratio(use, "all")
    print(f"{'ALL':14} {m:9.2f} {ratio(use,'started'):14.2f}   ({len(use)} of {len(rows)} places have data)")
    print("LIMIT CHECK:", "PASS" if m <= 0.5 else "FAIL", f"(median {m:.3f}, rule: at most 0.5)")


if __name__ == "__main__":
    main(sys.argv[1])
