# /// script
# requires-python = ">=3.12"
# dependencies = ["pyarrow", "numpy", "shapely", "zstandard"]
# ///
"""Build our format and count its bytes.
Usage: uv run stage1/ours.py mumbai tune '{"lam": 1e-4}' ...   one or more settings, 30 tuning views
       uv run stage1/ours.py mumbai test                       the chosen setting, 120 test views

How the pieces are chosen: start with the whole city and all years. Split by place, by size of the
things, or by time, whichever lowers  bytes x (chance that a random view reads them + lam).
A split in time stores the things that are true on both sides twice, so lam is the price of storage.
Stop when no split helps. Busy places get more photos, quiet places get few. No view is used here.
"""
import json
import math
import mmap
import os
import statistics as st
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
import pathlib

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import zstandard

import mtm
from fetch import CITIES

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = dict(lam=1e-4, fixed=300, fan=64, level=12, years=0)
# Chosen on the tuning views, before the test views ran.
CHOSEN = {"mumbai": dict(lam=5e-5, fan=16, fixed=200), "la": dict(lam=1.2e-5, fan=16, fixed=400)}
W = {}


def prepare(city):
    """An uncompressed copy that all worker processes share through the page cache."""
    out = ROOT / "data" / city / "work.arrow"
    if not out.exists():
        t = pq.read_table(ROOT / "data" / city / "states.parquet").combine_chunks()
        c = {k: t[k].to_numpy() for k in ("osm_id", "xmin", "ymin", "xmax", "ymax", "t0", "t1")}
        way = np.asarray(t["osm_type"].to_numpy(zero_copy_only=False) == "way")
        o = np.lexsort((c["t0"], c["osm_id"], way))
        way, ids = way[o], c["osm_id"][o]
        thing = np.cumsum(np.r_[True, (ids[1:] != ids[:-1]) | (way[1:] != way[:-1])])
        tab = pa.table(dict(way=way.astype("u1"), id=ids, thing=thing, t0=c["t0"][o] // 10**6, t1=c["t1"][o] // 10**6,
                            **{k: c[k][o] for k in ("xmin", "ymin", "xmax", "ymax")},
                            tags=t["tags"].take(pa.array(o)).cast(pa.binary()), geom=t["geom"].take(pa.array(o)).cast(pa.binary())))
        tmp = out.with_suffix(".tmp")
        with pa.ipc.new_file(tmp, tab.schema) as f:
            f.write_table(tab.combine_chunks())
        tmp.rename(out)
    return out


def start(city, path, cfg):
    x0, y0, x1, y1 = CITIES[city][0]  # not from the data: a few very long lines would inflate it
    fill(pa.ipc.open_file(pa.memory_map(str(path))).read_all(), cfg, (x1 - x0) * (y1 - y0))


def fill(tab, cfg, area):
    """Make one table ready for split and grow. Each column must be one chunk."""
    W.update({k: tab[k].chunk(0).to_numpy() for k in tab.column_names if k not in ("tags", "geom")})
    W.update(cfg=cfg, tags=tab["tags"].chunk(0), geom=tab["geom"].chunk(0))
    size = lambda a: np.diff(np.frombuffer(a.buffers()[1], "i4", len(a) + 1, a.offset * 4))
    g, s = size(W["geom"]), size(W["tags"])
    # Rough compressed size of a row: the first version of a thing, and a further one next to it.
    W["new"], W["more"] = (.62 * g + .12 * s + 4).astype("f4"), (.12 * g + .04 * s + 8).astype("f4")
    W["cx"], W["cy"] = (W["xmin"] + W["xmax"]) / 2, (W["ymin"] + W["ymax"]) / 2
    W["size"] = np.maximum(W["xmax"] - W["xmin"], W["ymax"] - W["ymin"])
    lat = float(np.median(W["cy"][::97]))
    W["kx"], W["ky"] = 1 / (111.32 * math.cos(math.radians(lat))), 1 / 111.32
    W["area"] = area


def box(i):
    return W["xmin"][i].min(), W["ymin"][i].min(), W["xmax"][i].max(), W["ymax"][i].max()


def guess(i, d0, d1):
    """Expected cost of one piece. Views are 1 km or 3 km wide."""
    if not len(i):
        return 0.
    x0, y0, x1, y1 = box(i)
    # Not limited to 1 on purpose. With a limit, one split of a group of very long lines seems to save
    # nothing, and the search stops before it can separate them.
    p = sum((x1 - x0 + k * W["kx"]) * (y1 - y0 + k * W["ky"]) for k in (1, 3)) / 2 / W["area"]
    p *= (d1 - d0) / (mtm.LAST - mtm.FIRST)
    th = W["thing"][i]
    first = np.r_[True, th[1:] != th[:-1]]
    size = np.where(first, W["new"][i], W["more"][i]).sum() + W["cfg"]["fixed"]
    return float(size) * (p + W["cfg"]["lam"])


def split(i, d0, d1):
    """The best split in two, or None."""
    best, two = guess(i, d0, d1), None
    if len(i) < 2:
        cuts = []
    else:
        cuts = [W["cx"][i], W["cy"][i], W["size"][i]]
    for v in cuts:
        m = np.median(v if len(v) < 20000 else v[::len(v) // 10000])
        left = v < m
        if not left.any() or left.all():
            left = v <= m
        if left.any() and not left.all():
            a, b = (i[left], d0, d1), (i[~left], d0, d1)
            c = guess(*a) + guess(*b)
            if c < best:
                best, two = c, (a, b)
    if not W["cfg"]["years"] and d1 - d0 > 1:
        t0, t1 = W["t0"][i], W["t1"][i]
        a, b = d0 * mtm.DAY, d1 * mtm.DAY
        events = np.r_[t0[t0 > a], t1[t1 < b]]
        if len(events):
            e = np.quantile(events if len(events) < 20000 else events[::len(events) // 10000], [.25, .5, .75]) // mtm.DAY
            for m in {int(v) for v in e} | {(d0 + d1) // 2}:
                if d0 < m < d1:
                    l, r = (i[t0 < m * mtm.DAY], d0, m), (i[t1 > m * mtm.DAY], m, d1)
                    c = guess(*l) + guess(*r)
                    if c < best:
                        best, two = c, (l, r)
    return two


def grow(i, d0, d1):
    """All pieces under one node, in place and time order."""
    out, stack = [], [(i, d0, d1)]
    while stack:
        node = stack.pop()
        two = split(*node)
        if two:
            stack += [two[1], two[0]]
        elif len(node[0]):
            out.append(node)
    return out


def job(node_file):
    """Split one part of the city down to pieces and write them to a temporary file."""
    i, d0, d1 = np.load(node_file + ".npy"), *json.load(open(node_file + ".json"))
    comp = zstandard.ZstdCompressor(level=W["cfg"]["level"], write_checksum=False)
    rows = []
    with open(node_file + ".bin", "wb") as f:
        for i, a, b in grow(i, d0, d1):
            take = pa.array(i)
            blob = mtm.encode_piece(W["way"][i], W["id"][i], W["t0"][i], W["t1"][i], W["tags"].take(take).to_pylist(),
                                    W["geom"].take(take).to_pylist(), a, b, comp)
            f.write(blob)
            rows.append((*box(i), a, b, len(blob), len(i)))
    return rows


def build(city, cfg, out, pool, tmp):
    """Write the file `out`. Returns facts about it."""
    a, b = mtm.FIRST, mtm.LAST
    alive = np.flatnonzero((W["t0"] < b * mtm.DAY) & (W["t1"] > a * mtm.DAY))
    klass = np.digitize(W["size"][alive], [.002, .01, .05])  # huge things never share a piece with small ones
    nodes = [(alive[klass == k], a, b) for k in range(4)]
    if cfg["years"]:  # the simple rival: a photo on fixed dates, the same for every place
        edge = np.linspace(a, b, cfg["years"] + 1).astype(int)
        nodes = [(i[(W["t0"][i] < v * mtm.DAY) & (W["t1"][i] > u * mtm.DAY)], int(u), int(v))
                 for i, _, _ in nodes for u, v in zip(edge, edge[1:])]
    big, done = max(20000, len(alive) // 60), []
    while nodes:  # split the large parts here, the rest in parallel
        n = nodes.pop(0)
        two = split(*n) if len(n[0]) > big else None
        if two:
            nodes = [*two, *nodes]
        elif len(n[0]):
            done.append(n)
    names = []
    for k, (i, u, v) in enumerate(done):
        names.append(os.path.join(tmp, f"{k:05}"))
        np.save(names[-1] + ".npy", i)
        json.dump([u, v], open(names[-1] + ".json", "w"))
    rows = [r for part in pool.map(job, names) for r in part]
    v = np.array(rows)
    p = dict(zip(("x0", "y0", "x1", "y1", "d0", "d1", "len"), v.T[:7]))
    p |= {k: p[k].astype("i8") for k in ("d0", "d1", "len")}
    o = mtm.tree_order(p, cfg["fan"], W["kx"], W["ky"])
    at = np.cumsum(p["len"]) - p["len"]
    joined = os.path.join(tmp, "all")
    with open(joined, "wb") as f:
        for n in names:
            f.write(open(n + ".bin", "rb").read())
    with open(out, "wb") as f, open(joined, "rb") as g, mmap.mmap(g.fileno(), 0, access=mmap.ACCESS_READ) as m:
        f.write(mtm.index({k: x[o] for k, x in p.items()}, cfg["fan"], zstandard.ZstdCompressor(level=19, write_checksum=False)))
        for j in o:
            f.write(m[at[j]:at[j] + p["len"][j]])
    return dict(stored=os.path.getsize(out), pieces=len(rows), rows=int(v[:, 7].sum()),
                days=float(np.median(v[:, 5] - v[:, 4])))


def truth(q):
    x0, y0, x1, y1 = q["box"]
    t = q["t"] // 10**6
    i = np.flatnonzero((W["t0"] <= t) & (W["t1"] > t) & (W["xmin"] <= x1) & (W["xmax"] >= x0) & (W["ymin"] <= y1) & (W["ymax"] >= y0))
    take = pa.array(i)
    return sorted(zip(W["way"][i].tolist(), W["id"][i].tolist(), W["tags"].take(take).to_pylist(), W["geom"].take(take).to_pylist()))


def main(city, mode, *settings):
    path = prepare(city)
    views = [v | {"i": k} for k, v in enumerate(json.loads((ROOT / "data" / city / "views.json").read_text())) if v["set"] == mode]
    # On the tuning views only: the bytes of the best GeoParquet, to compare settings.
    best = json.loads((ROOT / "data" / city / "tune_repeat.json").read_text()) if mode == "tune" else None
    for s in settings or ["{}"]:
        cfg = BASE | (CHOSEN[city] if mode == "test" else json.loads(s))
        start(city, path, cfg)
        began = time.time()
        out = ROOT / "data" / city / f"{mode}.mtm"
        with tempfile.TemporaryDirectory(dir=ROOT / "data" / city) as tmp, \
                ProcessPoolExecutor(int(os.environ.get("WORKERS", 8)), get_context("spawn"), start, (city, path, cfg)) as pool:
            facts = build(city, cfg, out, pool, tmp)
        with open(out, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            reader, res = mtm.Reader(lambda a, n: m[a:a + n]), []
            for q in views:
                rows, used = reader.view(q["box"], q["t"] // 10**6)
                assert sorted(rows) == truth(q), ("wrong answer", q)
                res.append({k: q[k] for k in ("i", "area", "period", "km", "n_alive")} | used | dict(total=used["index"] + used["data"]))
        med = lambda k: st.median(r[k] for r in res)
        if best:
            print(f"ours/best {st.median(r['total'] / b['total'] for r, b in zip(res, best)):.3f}  "
                  f"ours/floor {st.median(r['total'] / b['floor'] for r, b in zip(res, best)):.2f}", end="  ")
        print(f"{city} KB total {med('total')/1e3:7.1f}  index {med('index')/1e3:5.1f}  data {med('data')/1e3:6.1f}  "
              f"requests {med('requests'):4.0f}  stored {facts['stored']/1e6:6.0f} MB  pieces {facts['pieces']}  "
              f"rows {facts['rows']}  days {facts['days']:.0f}  {s if mode == 'tune' else cfg}  {time.time()-began:.0f}s  "
              f"{len(res)} answers correct", flush=True)
        (ROOT / "data" / city / ("test_ours.json" if mode == "test" else "tune_ours.json")).write_text(json.dumps(dict(cfg=cfg, **facts, correct=len(res), results=res)))


if __name__ == "__main__":
    main(*sys.argv[1:])
