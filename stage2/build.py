# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "pyarrow", "zstandard", "shapely"]
# ///
"""Build one map file from any number of state tables, with bounded memory.

Usage: uv run stage2/build.py out.mtm data/la/states.parquet [more.parquet ...]
       LAM=1.2e-5 FIXED=400 WORKERS=8 PART=150000    (these are the defaults)

  1. sample   read the boxes of a few states and cut the map into parts with about PART states each.
              Large things get their own parts, because they would stretch the boxes of small ones
  2. sort     read the tables once, in small batches, and append each state to the file of its part
  3. pieces   each worker loads ONE part, splits it with the cost rule of stage 1 and writes its pieces
  4. join     order all pieces, write the index, copy the pieces. Only the piece boxes are in memory

The price of storage (LAM) is tied to a fixed area of land and not to the size of the data.
Otherwise a larger region would make each piece seem less likely to be read, and views would get slower.
"""
import mmap
import os
import pathlib
import resource
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import zstandard

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "stage1"))
import mtm
import ours

AREA = .52 * .64  # square degrees of the Los Angeles box, where LAM was tuned
SIZES = [.002, .01, .05]  # degrees. The same classes as in stage 1
BOX = ["xmin", "ymin", "xmax", "ymax"]
LZ4 = pa.ipc.IpcWriteOptions(compression="lz4")


def middle(b):
    x0, y0, x1, y1 = (b[k].to_numpy() for k in BOX)
    return (x0 + x1) / 2, (y0 + y1) / 2, np.digitize(np.maximum(x1 - x0, y1 - y0), SIZES)


def plan(files, part):
    """For each size class a tree of cuts: (axis, value, low side, high side) or the number of a part."""
    got, every = [], 20
    for f in files:
        for b in pq.ParquetFile(f).iter_batches(2**17, columns=BOX):
            got.append(np.stack(middle(b))[:, ::every])
    s, n = np.concatenate(got, 1), 0

    def cut(p):
        nonlocal n
        if p.shape[1] * every > part:
            axis = int(np.ptp(p[1]) > np.ptp(p[0]))
            v = float(np.median(p[axis]))
            low = p[axis] < v
            if low.any() and not low.all():
                return axis, v, cut(p[:, low]), cut(p[:, ~low])
        n += 1
        return n - 1
    return [cut(s[:2, s[2] == k]) for k in range(len(SIZES) + 1)], n


def assign(tree, xy, i, out):
    if isinstance(tree, int):
        out[i] = tree
    elif len(i):
        axis, v, a, b = tree
        low = xy[axis][i] < v
        assign(a, xy, i[low], out)
        assign(b, xy, i[~low], out)


def scatter(files, trees, n, tmp):
    """One pass over the tables. Every state goes to the file of its part."""
    out, rows = [None] * n, 0
    for f in files:
        for b in pq.ParquetFile(f).iter_batches(2**17, columns=["osm_type", "osm_id", "t0", "t1", *BOX, "tags", "geom"]):
            t0, t1 = b["t0"].to_numpy() // 10**6, b["t1"].to_numpy() // 10**6
            keep = np.flatnonzero((t0 < mtm.LAST * mtm.DAY) & (t1 > mtm.FIRST * mtm.DAY))
            x, y, k = middle(b)
            to = np.empty(len(x), "i4")
            for c, tree in enumerate(trees):
                assign(tree, (x, y), np.flatnonzero(k == c), to)
            way = np.asarray(b["osm_type"].to_numpy(zero_copy_only=False) == "way").astype("u1")
            t = pa.table(dict(way=way, id=b["osm_id"], t0=t0, t1=t1, **{c: b[c] for c in BOX},
                              tags=b["tags"].cast(pa.binary()), geom=b["geom"].cast(pa.binary())))
            o = keep[np.argsort(to[keep], kind="stable")]
            t, ends = t.take(pa.array(o)), np.searchsorted(to[o], np.arange(n + 1))
            for p in np.flatnonzero(np.diff(ends)):
                if out[p] is None:
                    out[p] = pa.ipc.new_stream(os.path.join(tmp, f"{p:05}.part"), t.schema, options=LZ4)
                out[p].write_table(t.slice(ends[p], ends[p + 1] - ends[p]))
            rows += len(o)
    for w in out:
        if w:
            w.close()
    return [os.path.join(tmp, f"{p:05}") for p in range(n) if out[p]], rows


def pieces(name, cfg):
    """All pieces of one part. Returns one row per piece: box, days, length, states."""
    with pa.OSFile(name + ".part") as f:
        t = pa.ipc.open_stream(f).read_all().combine_chunks()
    os.remove(name + ".part")
    way, ids, t0 = (t[c].to_numpy() for c in ("way", "id", "t0"))
    o = np.lexsort((t0, ids, way))
    thing = np.cumsum(np.r_[True, (np.diff(ids[o]) != 0) | (np.diff(way[o].astype("i2")) != 0)])
    ours.fill(t.take(pa.array(o)).append_column("thing", pa.array(thing)).combine_chunks(), cfg, AREA)
    W, comp, rows = ours.W, zstandard.ZstdCompressor(level=12, write_checksum=False), []
    with open(name + ".bin", "wb") as f:
        for i, a, b in ours.grow(np.arange(len(o)), mtm.FIRST, mtm.LAST):
            take = pa.array(i)
            blob = mtm.encode_piece(W["way"][i], W["id"][i], W["t0"][i], W["t1"][i], W["tags"].take(take).to_pylist(),
                                    W["geom"].take(take).to_pylist(), a, b, comp)
            f.write(blob)
            rows.append((*ours.box(i), a, b, len(blob), len(i)))
    return np.array(rows)


def join(out, names, parts, fan=16):
    v = np.concatenate(parts)
    p = dict(zip(("x0", "y0", "x1", "y1", "d0", "d1", "len"), v.T[:7].copy()))
    p |= {k: p[k].astype("i8") for k in ("d0", "d1", "len")}
    facts = dict(pieces=len(v), rows=int(v[:, 7].sum()))
    owner = np.repeat(np.arange(len(parts)), [len(x) for x in parts])
    at = np.concatenate([np.cumsum(x[:, 6]) - x[:, 6] for x in parts]).astype("i8")
    ky = 1 / 111.32
    o = mtm.tree_order(p, fan, ky / np.cos(np.radians(float(np.median(p["y0"])))), ky)
    files = [open(n + ".bin", "rb") for n in names]
    maps = [mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) for f in files]
    with open(out, "wb") as f:
        head = mtm.index({k: x[o] for k, x in p.items()}, fan, zstandard.ZstdCompressor(level=19, write_checksum=False))
        f.write(head)
        for w, a, b in zip(owner[o].tolist(), at[o].tolist(), (at + p["len"])[o].tolist()):
            f.write(maps[w][a:b])
    for m, f in zip(maps, files):
        m.close(), f.close()
    return facts | dict(stored=os.path.getsize(out), index=len(head))


def main(out, *files):
    env = lambda k, v: type(v)(os.environ.get(k, v))
    cfg = dict(lam=env("LAM", 1.2e-5), fixed=env("FIXED", 400), years=0)
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, min(hard, 8192)), hard))
    began, steps = time.time(), {}
    def done(k):
        steps[k] = round(time.time() - began - sum(steps.values()), 1)
    tmp = tempfile.mkdtemp(dir=pathlib.Path(out).resolve().parent)
    try:
        trees, n = plan(files, env("PART", 150000))
        done("sample")
        with ProcessPoolExecutor(1, get_context("spawn")) as pool:  # its memory goes back when it ends
            names, rows = pool.submit(scatter, files, trees, n, tmp).result()
        done("sort")
        names.sort(key=lambda n: -os.path.getsize(n + ".part"))  # the largest first, so that no worker ends late
        with ProcessPoolExecutor(env("WORKERS", 8), get_context("spawn"), max_tasks_per_child=8) as pool:  # a new process has no old memory
            parts = list(pool.map(pieces, names, [cfg] * len(names)))
        done("pieces")
        facts = join(out, names, parts)
        done("join")
    finally:
        shutil.rmtree(tmp)
    print(f"{out}: {rows} states in {n} parts, {facts['pieces']} pieces with {facts['rows']} rows, "
          f"{facts['stored']/1e6:.0f} MB, index {facts['index']/1e6:.1f} MB, seconds {steps}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
