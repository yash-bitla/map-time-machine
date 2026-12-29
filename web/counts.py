# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb"]
# ///
"""Count the buildings on the map at the end of each month, for the timeline of the page.

Usage: uv run web/counts.py     (needs data/<city>/states.parquet. Run it again after each build)
Writes web/counts.json: for each city, one list for the full city and one for a 2 km square around each place.
Only drawn shapes count. In April 2010 about 19,500 single points in Colaba had the tag "building" for some weeks.
"""
import datetime as dt
import json
import math
import pathlib

import duckdb

ROOT = pathlib.Path(__file__).resolve().parent
SET = json.loads((ROOT / "cities.json").read_text())
KM = 1 / 111.32  # degrees of latitude

start, end = (dt.date.fromisoformat(SET[k]) for k in ("start", "end"))
months, y, m = [], start.year, start.month
while dt.date(y, m, 1) < end:
    y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    # The last day of the slider is one day before the end.
    last = min(dt.date(y, m, 1), end - dt.timedelta(days=1))
    months.append(int(dt.datetime(last.year, last.month, last.day, tzinfo=dt.UTC).timestamp()) * 1_000_000)

path = ROOT / "counts.json"
out = json.loads(path.read_text()) if path.exists() else {}
for city, c in SET["cities"].items():
    states = ROOT.parent / "data" / city / "states.parquet"
    if not states.exists():
        print(city, "no table, not changed")
        continue
    db = duckdb.connect()
    db.execute(f"""create table b as select t0, t1, xmin, ymin, xmax, ymax from '{states}'
        where geom_type in ('Polygon', 'MultiPolygon') and tags like '%"building"%'
        and coalesce(json_extract_string(tags, '$.building'), 'no') != 'no'""")
    counts = ", ".join(f"count(*) filter (t0 <= {t} and t1 > {t})" for t in months)

    def series(x0, y0, x1, y1):
        return list(db.execute(f"select {counts} from b where xmax >= ? and xmin <= ? and ymax >= ? and ymin <= ?", [x0, x1, y0, y1]).fetchall()[0])

    places = {}
    for name, (x, y) in c["places"].items():
        w = KM / math.cos(math.radians(y))
        places[name] = series(x - w, y - KM, x + w, y + KM)
    out[city] = {"all": series(*c["box"]), "places": places}
    for name, v in [("all", out[city]["all"]), *places.items()]:
        i = max(range(1, len(v)), key=lambda i: v[i] - v[i - 1])
        print(city, name, f"{start.year + (start.month - 1 + i) // 12}-{(start.month - 1 + i) % 12 + 1:02}", v[i - 1], "->", v[i], "| last", v[-1])
path.write_text(json.dumps({k: v for k, v in out.items() if k in SET["cities"]}, separators=(",", ":")) + "\n")
