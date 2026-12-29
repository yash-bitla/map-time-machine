# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Choose the places and dates of the benchmark. Usage: uv run stage1/views.py mumbai
       uv run stage1/views.py mumbai 303 0 views2.json      new test views for the second race

Per city: 2 areas (quiet, busy) x 3 periods x (20 test + 5 tuning) views = 150.
Two cities give 240 test and 60 tuning views. The seed is fixed and is not the seed of limit.py.
A view with nothing alive on its date is drawn again, because an empty map tests nothing.

STOP RULE for the opponents step, fixed before any opponent was built:
  floor    = compressed bytes of only the things alive in the view, with only the columns
             that a map needs. The smallest result over several encodings. No index counted.
  opponent = bytes that an ideal reader fetches from the best GeoParquet layout, with footer
             and index. The layout is chosen per city on the TUNING views only.
  An opponent may store at most 3 times the bytes of the slim table, the same limit as ours.
  STOP if the median of floor/opponent over the 240 test views is more than 0.5.
  Then no format with this encoding can reach the go rule (at most half of the best GeoParquet).
  A pass does not mean that our format wins. It means only that a win is possible.
"""
import json
import math
import random
import sys
from datetime import datetime, timedelta, timezone

import duckdb

from fetch import CITIES
from limit import PERIODS, ROOT

SEED, TEST, TUNE = 202, 20, 5


def main(city, seed=SEED, tune=TUNE, out="views.json"):
    d = ROOT / "data" / city
    con = duckdb.connect()
    con.execute(f"CREATE TABLE s AS SELECT xmin, ymin, xmax, ymax, t0, t1 FROM read_parquet('{d}/states.parquet')")
    lat0 = con.sql("SELECT median((ymin+ymax)/2) FROM s").fetchall()[0][0]
    ky, kx = 1 / 111.32, 1 / (111.32 * math.cos(math.radians(lat0)))  # degrees in 1 km
    bx0, by0, bx1, by1 = CITIES[city][0]
    bx0, by0, bx1, by1 = bx0 + 1.5 * kx, by0 + 1.5 * ky, bx1 - 1.5 * kx, by1 - 1.5 * ky
    cells = con.sql(f"""SELECT floor((xmin+xmax)/2/{kx})::INT x, floor((ymin+ymax)/2/{ky})::INT y, count(*) n
                        FROM s WHERE (xmin+xmax)/2 BETWEEN {bx0} AND {bx1}
                        AND (ymin+ymax)/2 BETWEEN {by0} AND {by1} GROUP BY ALL ORDER BY n, x, y""").fetchall()
    areas = {"quiet": cells[:len(cells) // 2], "busy": cells[-(len(cells) // 4):]}
    rng, views, redrawn = random.Random(f"{seed}-{city}"), [], 0
    for area, pool in areas.items():
        for period, (a, b) in PERIODS.items():
            a, b = (datetime.fromisoformat(v).replace(tzinfo=timezone.utc) for v in (a, b))
            for i in range(TEST + int(tune)):
                km = 1 if i % 2 == 0 else 3
                while True:
                    cx, cy, _ = rng.choice(pool)
                    x = min(max((cx + rng.random()) * kx, bx0), bx1)
                    y = min(max((cy + rng.random()) * ky, by0), by1)
                    t = int((a + timedelta(seconds=rng.random() * (b - a).total_seconds())).timestamp() * 1e6)
                    box = [x - km * kx / 2, y - km * ky / 2, x + km * kx / 2, y + km * ky / 2]
                    n = con.sql(f"""SELECT count(*) FROM s WHERE xmin <= {box[2]} AND xmax >= {box[0]}
                        AND ymin <= {box[3]} AND ymax >= {box[1]} AND t0 <= {t} AND t1 > {t}""").fetchall()[0][0]
                    if n:
                        break
                    redrawn += 1
                views.append(dict(set="test" if i < TEST else "tune", area=area, period=period,
                                  km=km, box=box, t=t, n_alive=n))
    (d / out).write_text(json.dumps(views))
    print(f"{city}: {len(views)} views, {redrawn} empty draws repeated")


if __name__ == "__main__":
    main(*sys.argv[1:])
