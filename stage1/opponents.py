# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow", "numpy"]
# ///
"""Build GeoParquet opponents and count the bytes that they need per view.

Usage: uv run stage1/opponents.py mumbai tune size 5   try a grid of layouts on the 30 tuning views
       uv run stage1/opponents.py mumbai test repeat 3   run one chosen layout on the 120 test views
The stop rule is in views.py. Three opponents:
  default - all columns, sorted by id, 32 MiB row groups (imitates the ohsome-planet writer settings)
  slim    - only the needed columns, one row per state, tuned order and page sizes
  repeat  - like slim, but one file set per period. A state is copied into each period where it is true
"""
import json
import math
import statistics as st
import sys
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from multiprocessing import get_context

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from limit import PERIODS, ROOT
from pqcost import FILTER, OUTPUT, File, cost, tests

T_MIN, T_MAX = 1199145600e6, 1796083200e6  # 2008-01-01 to 2026-12-01, the range of the views
GEO = {b"geo": json.dumps({"version": "1.1.0", "primary_column": "geom", "columns": {"geom": {
    "encoding": "WKB", "geometry_types": [], "covering": {"bbox": {
        k: [k] for k in ("xmin", "ymin", "xmax", "ymax")}}}}}).encode()}


def load(city):
    d = ROOT / "data" / city
    tab = pq.read_table(d / "states.parquet").combine_chunks()
    cols = {k: tab[k].to_numpy() for k in FILTER}
    down = lambda v: np.where(v.astype("f4") > v, np.nextafter(v.astype("f4"), np.float32(-np.inf)), v.astype("f4")).astype("f4")
    f4 = {k: down(cols[k]) for k in ("xmin", "ymin")} | {k: -down(-cols[k]) for k in ("xmax", "ymax")}
    slim = pa.table({**{k: tab[k] for k in OUTPUT}, **f4, "t0": tab["t0"], "t1": tab["t1"]})
    slim_cols = {**f4, "t0": cols["t0"], "t1": cols["t1"], "row": np.arange(tab.num_rows)}
    cols["row"] = slim_cols["row"]
    return tab, cols, slim, slim_cols, json.loads((d / "views.json").read_text())


def hilbert(cx, cy, bits=16):
    def grid(v):
        a, b = np.quantile(v, [.001, .999])
        return (np.clip((v - a) / (b - a), 0, 1) * (2**bits - 1)).astype("i8")
    x, y = grid(cx), grid(cy)
    out, s = np.zeros(len(x), "i8"), 2 ** (bits - 1)
    while s:
        rx, ry = (x & s) > 0, (y & s) > 0
        out += s * s * ((3 * rx) ^ ry)
        flip = ~ry & rx
        x, y = np.where(flip, s - 1 - (x & (s - 1)), x & (s - 1)), np.where(flip, s - 1 - (y & (s - 1)), y & (s - 1))
        x, y = np.where(~ry, y, x), np.where(~ry, x, y)
        s //= 2
    return out


def order_kd(c, ids, page, group, span=(T_MIN, T_MAX)):
    """Split again and again at the middle of the dimension that gives the lowest expected cost:
    rows x chance that a random view touches the part. Dimensions: place, start, end, size."""
    q = 2 / 111.32
    size = np.maximum(c["xmax"] - c["xmin"], c["ymax"] - c["ymin"])
    keys = [(c["xmin"] + c["xmax"]) / 2, (c["ymin"] + c["ymax"]) / 2, c["t0"], c["t1"], size]
    r = np.random.default_rng(0)

    def chance(i):
        w = c["xmax"][i].max() - c["xmin"][i].min()
        h = c["ymax"][i].max() - c["ymin"][i].min()
        t = min(c["t1"][i].max(), span[1]) - max(c["t0"][i].min(), span[0])
        return (w + q) * (h + q) * max(t, 0)

    out, stack = [], [np.arange(len(ids))]
    while stack:
        i = stack.pop()
        n = len(i)
        if n <= page:
            out.append(i[np.argsort(ids[i], kind="stable")])
            continue
        unit = group if n > group else page
        mid = max(1, math.ceil(n / unit) // 2) * unit
        s = i if n <= 8192 else i[r.integers(0, n, 8192)]
        m = max(1, round(len(s) * mid / n))
        best = None
        for k in keys:
            p = s[np.argpartition(k[s], min(m, len(s) - 1))]
            e = m * chance(p[:m]) + (len(s) - m) * chance(p[m:]) if m < len(s) else np.inf
            if best is None or e < best[0]:
                best = (e, k)
        p = i[np.argpartition(best[1][i], mid)]
        stack += [p[mid:], p[:mid]]
    return np.concatenate(out)


def order(kind, c, ids, page, group, span=(T_MIN, T_MAX)):
    if kind == "kd":
        return order_kd(c, ids, page, group, span)
    if kind == "id":
        return np.arange(len(ids))
    h = hilbert((c["xmin"] + c["xmax"]) / 2, (c["ymin"] + c["ymax"]) / 2)
    size = np.maximum(c["xmax"] - c["xmin"], c["ymax"] - c["ymin"])
    klass = np.clip(np.ceil(np.log2(np.maximum(size, 1e-9) / 0.01)), 0, 6)  # huge things apart
    if kind == "hilbert":
        return np.lexsort((c["t0"], h, klass))
    if kind == "tiletime":  # squares, and inside each square by start date
        return np.lexsort((c["t0"], h >> 20, klass))
    raise ValueError(kind)


def write(tab, cols, page, group, per_file, tags_dict=True, bbox=True, level=3, kb=32, slim=True):
    """Write one or more real Parquet files in memory. Returns the files and their list's size."""
    files, bounds = [], []
    step = per_file * group if per_file else tab.num_rows
    names = [n for n in tab.column_names if bbox or n not in FILTER[:4]]
    for a in range(0, tab.num_rows, step):
        part, sink = tab.slice(a, step).select(names), pa.BufferOutputStream()
        if slim:
            # The writer checks the page size after each batch, so big shapes need small batches.
            batch = int(np.clip(kb * 256 / max(1, part["geom"].nbytes / part.num_rows), 1, 64))
            opts = dict(use_dictionary=["osm_type"] + (["tags"] if tags_dict else []),
                        column_encoding={"osm_id": "DELTA_BINARY_PACKED", "t0": "DELTA_BINARY_PACKED",
                                         "t1": "DELTA_BINARY_PACKED"},
                        write_statistics=[n for n in FILTER if n in names], store_schema=False,
                        max_rows_per_page=page, write_batch_size=min(page, batch), data_page_size=kb * 1024)
        else:
            opts = {}
        pq.write_table(part.replace_schema_metadata(GEO), sink, compression="zstd", compression_level=level,
                       row_group_size=group, write_page_index=True, data_page_version="2.0", **opts)
        c = {k: v[a:a + step] for k, v in cols.items()}
        files.append(File(sink.getvalue().to_pybytes(), c))
        bounds.append([c["xmin"].min(), c["ymin"].min(), c["xmax"].max(), c["ymax"].max(),
                       c["t0"].min() / 864e8, c["t1"].max() / 864e8])
    b = np.array(bounds, "f4")
    listing = 0 if len(files) == 1 else len(pa.compress(b.T.tobytes(), "zstd", asbytes=True)) + 4 * len(files)
    return files, b, listing


def periods(c, budget):
    """Cut time into periods. Lowest expected rows read, with at most budget x rows stored."""
    edge = np.linspace(T_MIN, T_MAX, 228)  # about one month each
    s0, s1 = np.sort(c["t0"]), np.sort(c["t1"])
    begun, gone = np.searchsorted(s0, edge, "left"), np.searchsorted(s1, edge, "right")
    k = len(edge)

    def cut(lam):
        best, prev = [0.0] + [np.inf] * (k - 1), [0] * k
        for j in range(1, k):
            for i in range(j):
                rows = begun[j] - gone[i]
                v = best[i] + rows * ((j - i) / (k - 1) + lam)
                if v < best[j]:
                    best[j], prev[j] = v, i
        cuts, j = [k - 1], k - 1
        while j:
            j = prev[j]
            cuts.append(j)
        cuts = cuts[::-1]
        return cuts, sum(begun[j] - gone[i] for i, j in zip(cuts, cuts[1:]))
    lo, hi = 0.0, 1.0
    for _ in range(14):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if cut(mid)[1] <= budget * len(s0) else (mid, hi)
    return [(edge[i], edge[j]) for i, j in zip(*(lambda x: (x, x[1:]))(cut(hi)[0]))]


class Layout:
    def __init__(self, data, cfg, threads=1):
        tab, cols, slim, scols, _ = data
        self.cfg, self.sets, t = cfg, [], time.time()
        if cfg["kind"] == "default":
            raw = sum(tab[n].nbytes for n in tab.column_names) / tab.num_rows
            group = int(32 * 2**20 / raw)
            self.sets.append((T_MIN, np.inf, *write(tab, cols, 20000, group, 0, slim=False)))
        else:
            ids = np.asarray(slim["osm_id"])
            spans = periods(scols, cfg["repeat"]) if cfg.get("repeat") else [(T_MIN, T_MAX)]
            def build(span):
                a, b = span
                keep = np.flatnonzero((scols["t0"] < b) & (scols["t1"] > a)) if cfg.get("repeat") else np.arange(len(ids))
                c = {k: v[keep] for k, v in scols.items()}
                o = order(cfg["kind"], c, ids[keep], cfg["page"], cfg["group"], span)
                part = slim.take(pa.array(keep[o]))
                return (a, b, *write(part, {k: v[o] for k, v in c.items()}, cfg["page"], cfg["group"], cfg["per_file"],
                                     cfg.get("tags_dict", True), cfg.get("bbox", True), cfg.get("level", 3), cfg.get("kb", 32)))
            with ThreadPoolExecutor(threads) as pool:
                self.sets = list(pool.map(build, spans))
        self.stored = sum(sum(f.size for f in s[2]) + s[4] for s in self.sets)
        self.secs = time.time() - t

    def run(self, q):
        """Bytes, the matching source rows, and the files that hold them, for one view."""
        s = next(s for s in self.sets if s[0] <= q["t"] < s[1])
        out, hits, used = dict(footer=s[4], index=0, data=0), [], []
        x0, y0, x1, y1 = q["box"]
        day, b, e = q["t"] / 864e8, s[3], 0.01
        near = np.flatnonzero((b[:, 0] <= x1 + 1e-5) & (b[:, 2] >= x0 - 1e-5) & (b[:, 1] <= y1 + 1e-5)
                              & (b[:, 3] >= y0 - 1e-5) & (b[:, 4] <= day + e) & (b[:, 5] > day - e))
        for i in near if len(s[2]) > 1 else [0]:
            got, rows = cost(s[2][i], q, self.cfg.get("bbox", True))
            if len(rows):
                hits.append(s[2][i].cols["row"][rows])
                used.append(s[2][i])
            for k in out:
                out[k] += got[k]
        return out, np.sort(np.concatenate(hits)) if hits else np.array([], int), used


def floor(data, q, level=3):
    """Smallest size of the alive things over 2 orders and 2 tag encodings, no index."""
    _, _, slim, c, _ = data
    i = scan(c, q)
    sizes = []
    for o in (np.arange(len(i)), np.argsort(hilbert((c["xmin"][i] + c["xmax"][i]) / 2,
                                                    (c["ymin"][i] + c["ymax"][i]) / 2)) if len(i) > 1 else None):
        if o is None:
            continue
        part = slim.select(OUTPUT).take(pa.array(i[o]))
        for d in (["osm_type"], ["osm_type", "tags"]):
            sink = pa.BufferOutputStream()
            pq.write_table(part, sink, compression="zstd", compression_level=level, use_dictionary=d,
                           column_encoding={"osm_id": "DELTA_BINARY_PACKED"}, write_statistics=False,
                           data_page_size=2**28, row_group_size=2**30)
            m = pq.read_metadata(pa.BufferReader(sink.getvalue())).row_group(0)
            sizes.append(sum(m.column(k).total_compressed_size for k in range(4)))
    return min(sizes), i


def scan(cols, q):
    """The slow and simple answer: test every row."""
    keep = np.ones(len(cols["t0"]), bool)
    for col, _, ok in tests(q):
        keep &= ok(cols[col])
    return np.flatnonzero(keep)


def score(layout, data, views, floors):
    """All results of one layout. Stops if any answer is not exactly the rows of the full scan.
    The default layout has 64-bit boxes. The others have 32-bit boxes, rounded outwards by at most
    about 1.7 m, so they may return a few more things at the edge of the view, but never fewer."""
    res, exact = [], layout.cfg["kind"] == "default"
    for q, (f, want) in zip(views, floors):
        got, rows, _ = layout.run(q)
        true = scan(data[1], q)
        assert np.array_equal(rows, true if exact else want), layout.cfg
        assert np.isin(true, rows).all()
        res.append(dict(**got, total=sum(got.values()), floor=f, extra=len(rows) - len(true)))
    return res


def decode_check(layout, data, q):
    """Read the used files with PyArrow, filter the real values, compare with the source values."""
    source = data[0] if layout.cfg["kind"] == "default" else data[2]
    keys = lambda t: sorted(zip(*(t[c].to_pylist() for c in OUTPUT)))
    def alive(t):
        return keys(t.take(pa.array(scan({k: t[k].to_numpy() for k in FILTER}, q))))
    got = sorted(r for f in layout.run(q)[2] for r in alive(pq.read_table(pa.BufferReader(f.buf))))
    want = alive(source)
    assert got == want
    return len(want)


KD = dict(kind="kd", tags_dict=False)
GRIDS = {
    # Which order, and is a copy per period worth it? (first round, Mumbai)
    "order": [dict(kind="default")] + [
        dict(kind=k, page=p, group=g, per_file=f)
        for k in ("hilbert", "tiletime", "kd") for p, g, f in ((1024, 65536, 0), (1024, 16384, 1), (256, 16384, 1))]
        + [KD | dict(page=256, group=16384, per_file=1, **x) for x in ({}, dict(bbox=False), dict(repeat=2), dict(repeat=3))],
    # Page and group sizes
    "size": [KD | dict(page=p, group=g, per_file=f, kb=kb)
             for p in (64, 128, 256) for g, f in ((1024, 1), (2048, 1), (4096, 1), (8192, 1), (2048, 8)) for kb in (4, 16)],
    "repeat": [KD | dict(page=p, group=g, per_file=1, kb=kb, repeat=3)
               for p in (64, 128, 256) for g in (1024, 2048, 4096) for kb in (4, 16)],
    # Around the best ones
    "fine": [KD | dict(page=p, group=g, per_file=1, kb=kb, repeat=2.8, **x) for p, g, kb, x in (
        (64, 1024, 4, {}), (64, 1024, 1, {}), (64, 512, 1, {}), (32, 1024, 1, {}), (32, 512, 1, {}), (64, 512, 4, {}),
        (64, 1024, 1, dict(level=12)), (128, 1024, 1, {}), (128, 512, 1, {}))]
        + [KD | dict(page=64, group=1024, per_file=1, kb=1), KD | dict(page=32, group=1024, per_file=1, kb=1)],
    # Last round, both cities, stronger compression on both sides
    "last": [KD | dict(page=p, group=g, per_file=1, kb=kb, level=12, repeat=2.8) for p, g, kb in (
        (64, 512, 1), (64, 1024, 1), (64, 1024, 4), (128, 1024, 2))]
        + [KD | dict(page=64, group=1024, per_file=1, kb=4, level=12)],
    # Los Angeles is six times bigger, so it gets fewer trials
    "la": [KD | dict(page=p, group=g, per_file=f, kb=kb, **x) for p, g, f, kb, x in (
        (64, 1024, 1, 4, {}), (128, 2048, 1, 4, {}), (64, 4096, 1, 4, {}), (64, 4096, 1, 1, dict(repeat=2.8)),
        (64, 1024, 1, 4, dict(repeat=2.8)), (128, 2048, 1, 4, dict(repeat=2.8)))],
}
# Chosen on the tuning views, before the test views ran. Highest floor/total with at most
# 3 x the bytes of the same layout without copies (Mumbai 3 x 108 MB, LA 3 x 792 MB).
SLIM = KD | dict(page=64, group=1024, per_file=1, kb=4, level=12)
CHOSEN = {
    "mumbai": dict(default=dict(kind="default"), slim=SLIM,
                   repeat=KD | dict(page=64, group=512, per_file=1, kb=1, level=12, repeat=2.8)),
    "la": dict(default=dict(kind="default"), slim=SLIM, repeat=SLIM | dict(repeat=2.8)),
}
DATA = None


def start(city):
    global DATA
    DATA = load(city)
    DATA[4][:] = [v for v in DATA[4] if v["set"] == "tune"]


def trial(cfg, floors):
    lay = Layout(DATA, cfg)
    return cfg, lay.stored, lay.secs, score(lay, DATA, DATA[4], floors)


def main(city, mode, grid="order", workers="5"):
    d = ROOT / "data" / city
    if mode == "tune":
        start(city)
        # The floor uses the same compression level as the layout.
        floors = {lv: [floor(DATA, q, lv) for q in DATA[4]] for lv in {c.get("level", 3) for c in GRIDS[grid]}}
        print(f"{city} tuning views: median floor {[(lv, round(st.median(f for f, _ in v)/1e3, 1)) for lv, v in floors.items()]} (level, KB)", flush=True)
        print("floor/total  floor/data   KB total  footer index data   stored MB  layout", flush=True)
        with ProcessPoolExecutor(int(workers), get_context("spawn"), start, (city,)) as pool:
            jobs = [pool.submit(trial, c, floors[c.get('level', 3)]) for c in GRIDS[grid]]
            rows = [j.result() for j in as_completed(jobs)]
        rows.sort(key=lambda r: st.median(x["floor"] / x["total"] for x in r[3]))
        for cfg, stored, secs, r in rows:
            med = lambda k: st.median(x[k] for x in r) / 1e3
            print(f"{st.median(x['floor'] / x['total'] for x in r):11.3f} "
                  f"{st.median(x['floor'] / max(x['data'], 1) for x in r):11.3f} {med('total'):10.1f} "
                  f"{med('footer'):7.1f} {med('index'):5.1f} {med('data'):6.1f} {stored/1e6:9.1f}  "
                  f"{json.dumps(cfg)} {secs:.0f}s")
    if mode == "test":  # one opponent per call, so that calls can run side by side
        data, cfg = load(city), CHOSEN[city][grid]
        views = [v for v in data[4] if v["set"] == "test"]
        with ThreadPoolExecutor(3) as pool:
            floors = list(pool.map(lambda q: floor(data, q, cfg.get("level", 3)), views))
        lay = Layout(data, cfg, int(workers))
        res = score(lay, data, views, floors)
        ok = [decode_check(lay, data, q) for q in views[::20]]
        (d / f"test_{grid}.json").write_text(json.dumps(dict(cfg=cfg, stored=lay.stored, results=[
            {k: q[k] for k in ("area", "period", "km", "n_alive")} | r for q, r in zip(views, res)])))
        print(f"{city} {grid}: {len(res)} views, every answer equals the full scan. "
              f"{len(ok)} views decoded from the real files, {sum(ok)} things compared. "
              f"At most {max(r['extra'] for r in res)} extra at the edge. Stored {lay.stored/1e6:.0f} MB, {len(lay.sets)} periods, {lay.secs:.0f} s")


if __name__ == "__main__":
    main(*sys.argv[1:])
