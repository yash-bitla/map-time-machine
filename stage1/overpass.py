# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "shapely", "zstandard"]
# ///
"""Compare our answers with the Overpass API, separate software with its own copy of the history.
Usage: uv run stage1/overpass.py

Five 1 km test views per city, spread over the dates after 2012-09-12 (Overpass has no older data).
Compares the ids of tagged nodes and ways whose real shape touches the view.
"""
import json
import mmap
import pathlib
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import shapely

import mtm

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
same = ours_n = theirs_n = 0
for city in ("mumbai", "la"):
    views = [v for v in json.loads((DATA / city / "views.json").read_text())
             if v["set"] == "test" and v["km"] == 1 and v["t"] > 1347500000e6]
    views.sort(key=lambda v: v["t"])
    with open(DATA / city / "test.mtm", "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        for v in views[::max(1, len(views) // 5)][:5]:
            t, (x0, y0, x1, y1) = v["t"] // 10**6, v["box"]
            rows, _ = mtm.Reader(lambda a, n: m[a:a + n]).view(v["box"], t)
            area = shapely.box(x0, y0, x1, y1)
            ours = {("way" if r[0] else "node", r[1]) for r in rows if shapely.from_wkb(r[3]).intersects(area)}
            when = datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            b = f"({y0},{x0},{y1},{x1})"
            q = f'[out:json][timeout:120][date:"{when}"];(node[~"."~"."]{b};way[~"."~"."]{b};);out ids;'
            for wait in (5, 30, 60, 0):
                try:
                    req = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                                 urllib.parse.urlencode({"data": q}).encode(), {"User-Agent": "format-test/0.1"})
                    got = json.load(urllib.request.urlopen(req, timeout=150))
                    break
                except Exception as e:
                    print("  retry after", type(e).__name__, getattr(e, "code", ""), flush=True)
                    if not wait:
                        raise
                    time.sleep(wait)
            theirs = {(e["type"], e["id"]) for e in got["elements"]}
            same += len(ours & theirs); ours_n += len(ours); theirs_n += len(theirs)
            print(f"{city:7} {when}  ours {len(ours):5}  Overpass {len(theirs):5}  only ours {sorted(ours - theirs)[:4]} "
                  f"({len(ours - theirs)})  only Overpass {sorted(theirs - ours)[:4]} ({len(theirs - ours)})", got.get("remark", ""), flush=True)
            time.sleep(3)
print(f"Total: ours {ours_n}, Overpass {theirs_n}, in both {same}")
