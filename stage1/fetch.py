# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow"]
# ///
"""Fetch the edit history of one city from the ohsome API, in small boxes.

Usage: uv run stage1/fetch.py mumbai
Writes data/<city>/cells/*.parquet. Run it again to resume.
User names, user ids and changesets are removed in memory and never saved.
"""
import concurrent.futures as cf
import io
import json
import pathlib
import sys
import threading
import time
import urllib.error
import urllib.request

import pyarrow.parquet as pq

ROOT = pathlib.Path(__file__).resolve().parent.parent
API = "https://api.heigit.org/ohsome-api/v2"
FILTER = "type:node or type:way"
_config = json.loads((ROOT / "web" / "cities.json").read_text())
START, END = "2007-10-08T00:00:00Z", _config["end"] + "T00:00:00Z"
# city: (xmin, ymin, xmax, ymax), columns, rows
CITIES = {name: (tuple(c["box"]), *c["grid"]) for name, c in _config["cities"].items()}
KEEP = ["osm_type", "osm_id", "edit_timestamp", "valid_to_timestamp", "version",
        "minor_version", "contribution_type", "tags", "geom_type", "bbox", "geom"]
WORKERS = 4
MIN_GAP = 4.5  # seconds between requests, because the API allows 15 a minute

_lock, _next = threading.Lock(), [0.0]


def api_key():
    file = ROOT / ".env"
    for line in file.read_text().splitlines() if file.exists() else []:
        name, _, value = line.partition("=")
        if name.strip() == "OHSOME_API_KEY" and value.strip(" \"'") not in ("", "your-key"):
            return value.strip(" \"'")
    raise SystemExit(f"No API key. Get a free one at https://account.heigit.org/signup and write this line in {file}:\nOHSOME_API_KEY=your-key")


def post(path, body):
    with _lock:
        wait = max(0.0, _next[0] - time.time())
        _next[0] = time.time() + wait + MIN_GAP
    time.sleep(wait)
    req = urllib.request.Request(API + path, json.dumps(body).encode(), {
        "Authorization": api_key(), "Content-Type": "application/json",
        "User-Agent": "map-history-research/0.1"})
    with urllib.request.urlopen(req, timeout=260) as r:
        return r.read()


def split(b):
    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    return [(b[0], b[1], x, y), (x, b[1], b[2], y), (b[0], y, x, b[3]), (x, y, b[2], b[3])]


def save(raw, out):
    # The API can return status 200 with a cut-off file. Reading it here finds that.
    table = pq.read_table(io.BytesIO(raw))
    if "contribution_type" not in table.column_names:
        table = table.append_column("contribution_type", [["EXISTING"] * table.num_rows])
    tmp = out.with_suffix(".tmp")
    pq.write_table(table.select(KEEP), tmp, compression="zstd")
    tmp.rename(out)
    return table.num_rows


def fetch(name, box, endpoint, when, out_dir):
    out = out_dir / f"{name}.parquet"
    if out.exists():
        return pq.read_metadata(out).num_rows
    if (out_dir / f"{name}.split").exists():
        return sum(fetch(f"{name}_{i}", b, endpoint, when, out_dir) for i, b in enumerate(split(box)))
    error = None
    for attempt in range(3):
        t = time.time()
        try:
            raw = post(f"/extraction/{endpoint}.parquet",
                       {"aoi": list(box), "filter": FILTER, "time": when})
            n = save(raw, out)
            print(f"{name}: {n} rows, {len(raw)/1e6:.1f} MB, {time.time()-t:.0f} s", flush=True)
            return n
        except urllib.error.HTTPError as e:
            error = f"HTTP {e.code} {e.read(200)!r}"
            if e.code in (401, 403):
                raise SystemExit(f"{name}: daily limit or key problem: {error}")
            if e.code == 504:
                break
            time.sleep(60 if e.code == 429 else 5)
        except Exception as e:  # cut-off file, timeout, lost connection
            error = repr(e)[:200]
        print(f"{name}: attempt {attempt + 1} failed: {error}", flush=True)
    if name.count("_") > 4:
        raise RuntimeError(f"{name}: {error}")
    print(f"{name}: split into 4 boxes after: {error}", flush=True)
    (out_dir / f"{name}.split").touch()
    return sum(fetch(f"{name}_{i}", b, endpoint, when, out_dir) for i, b in enumerate(split(box)))


def main(city):
    api_key()  # stop here if there is none
    box, nx, ny = CITIES[city]
    out = ROOT / "data" / city / "cells"
    out.mkdir(parents=True, exist_ok=True)
    dx, dy = (box[2] - box[0]) / nx, (box[3] - box[1]) / ny
    jobs = [("start", box, "features", START, out)]
    for i in range(nx):
        for j in range(ny):
            b = (box[0] + i * dx, box[1] + j * dy, box[0] + (i + 1) * dx, box[1] + (j + 1) * dy)
            jobs.append((f"c{i:02d}{j:02d}", tuple(round(v, 7) for v in b),
                         "contributions", {"start": START, "end": END}, out))
    t = time.time()
    with cf.ThreadPoolExecutor(WORKERS) as ex:
        try:
            total = sum(ex.map(lambda a: fetch(*a), jobs))
        except SystemExit:
            ex.shutdown(wait=False, cancel_futures=True)
            raise
    print(f"{city}: done, {total} rows (with repeats at box edges), {time.time()-t:.0f} s")


if __name__ == "__main__":
    main(sys.argv[1])
