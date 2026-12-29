# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "pyarrow", "zstandard", "shapely"]
# ///
"""Build one map file in format 2. The steps are those of stage2/build.py, the pieces are packed by pack.py.

Usage: uv run stage3/build.py out.mtm data/la/states.parquet [more.parquet ...]
       LAM=2e-5 BLOCK=150000 CELL=6000 FAN=1 WORKERS=8 PART=150000    (see main for the defaults)
"""
import importlib.util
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
import zstandard

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "stage1"), str(ROOT / "stage3")]
spec = importlib.util.spec_from_file_location("build1", ROOT / "stage2" / "build.py")
one = sys.modules["build1"] = importlib.util.module_from_spec(spec)
spec.loader.exec_module(one)
import index
import mtm
import ours
import pack

one.SIZES = [float(v) for v in os.environ.get("SIZES", ".03").split(",")]  # degrees. Larger things get blocks of their own


INF = float("inf")


def regions(tree, box, out):
    """The rectangle of each part."""
    if isinstance(tree, int):
        out[tree] = box
    else:
        axis, v, a, b = tree
        lo, hi = list(box), list(box)
        hi[axis + 2] = lo[axis] = v
        regions(a, tuple(box[:axis + 2]) + (v,) + tuple(box[axis + 3:]), out)
        regions(b, tuple(lo), out)
    return out


def touch(tree, b, i, out):
    """All parts that a box touches. A thing on a border belongs to both sides."""
    if isinstance(tree, int):
        out.append((i, np.full(len(i), tree)))
    elif len(i):
        axis, v, low, high = tree
        touch(low, b, i[b[axis][i] <= v], out)
        touch(high, b, i[b[axis + 2][i] >= v], out)
    return out


def scatter(files, trees, n, tmp):
    """One pass over the tables, as in stage2/build.py. Things of the first size class go to every part that they touch."""
    out, rows = [None] * n, 0
    for f in files:
        for b in one.pq.ParquetFile(f).iter_batches(2**17, columns=["osm_type", "osm_id", "t0", "t1", *one.BOX, "tags", "geom"]):
            t0, t1 = b["t0"].to_numpy() // 10**6, b["t1"].to_numpy() // 10**6
            keep = (t0 < mtm.LAST * mtm.DAY) & (t1 > mtm.FIRST * mtm.DAY)
            x, y, k = one.middle(b)
            got = touch(trees[0], [b[c].to_numpy() for c in one.BOX], np.flatnonzero(keep & (k == 0)), [])
            to = np.empty(len(x), "i8")
            for c, tree in enumerate(trees[1:], 1):
                i = np.flatnonzero(keep & (k == c))
                one.assign(tree, (x, y), i, to)
                got.append((i, to[i]))
            i, to = (np.concatenate(v) for v in zip(*got))
            way = np.asarray(b["osm_type"].to_numpy(zero_copy_only=False) == "way").astype("u1")
            t = pa.table(dict(way=way, id=b["osm_id"], t0=t0, t1=t1, **{c: b[c] for c in one.BOX},
                              tags=b["tags"].cast(pa.binary()), geom=b["geom"].cast(pa.binary())))
            o = np.argsort(to, kind="stable")
            t, ends = t.take(pa.array(i[o])), np.searchsorted(to[o], np.arange(n + 1))
            for p in np.flatnonzero(np.diff(ends)):
                if out[p] is None:
                    out[p] = pa.ipc.new_stream(os.path.join(tmp, f"{p:05}.part"), t.schema, options=one.LZ4)
                out[p].write_table(t.slice(ends[p], ends[p + 1] - ends[p]))
            rows += int(keep.sum())
    for w in out:
        if w:
            w.close()
    return [os.path.join(tmp, f"{p:05}") for p in range(n) if out[p]], rows


def pieces(name, cfg, region):
    """All blocks of one part, packed. Returns the facts that the index needs."""
    with pa.OSFile(name + ".part") as f:
        t = pa.ipc.open_stream(f).read_all().combine_chunks()
    os.remove(name + ".part")
    way, ids, t0 = (t[c].to_numpy() for c in ("way", "id", "t0"))
    o = np.lexsort((t0, ids, way))
    thing = np.cumsum(np.r_[True, (np.diff(ids[o]) != 0) | (np.diff(way[o].astype("i2")) != 0)])
    t = t.take(pa.array(o)).append_column("thing", pa.array(thing)).combine_chunks()
    ours.fill(t, cfg, one.AREA)
    W = ours.W
    tags, geoms = t["tags"].to_pylist(), t["geom"].to_pylist()
    g, s = (np.array([len(x) for x in v]) for v in (geoms, tags))
    # Rough packed size of a row: the first version of a thing, and a further one next to it.
    new = np.r_[True, np.diff(W["thing"]) != 0]
    dg = np.array([True] + [a != b for a, b in zip(geoms[1:], geoms)]) | new
    W["new"], W["more"] = (.31 * g + .09 * s + 3).astype("f4"), (np.where(dg, .12 * g, 0) + .02 * s + 7).astype("f4")
    table = pack.Table(W["way"], W["id"], W["t0"], W["t1"], tags, geoms, cfg["words"])
    if region is None:
        return large(name, table)
    comp, blocks = zstandard.ZstdCompressor(level=19, write_checksum=False), []
    with open(name + ".bin", "wb") as f:
        for i, (x0, y0, x1, y1) in cut(np.arange(len(o)), cfg["block"], False, region):
            cells = near([j for j, _ in cut(i, cfg["cell"], True)])
            days = periods(i, len(cells), cfg)
            size = np.zeros((len(days), len(cells)), "i8")
            at = f.tell()
            for k, (a, b) in enumerate(zip(days, [*days[1:], mtm.LAST])):
                for c, j in enumerate(cells):
                    j = j[(W["t0"][j] < b * mtm.DAY) & (W["t1"][j] > a * mtm.DAY)]
                    if len(j):
                        blob = table.encode(j, a, b, comp)
                        f.write(blob)
                        size[k, c] = len(blob)
            # What lies outside of the block is also in the next block, so the boxes can stop at the border.
            clip = lambda b: (max(b[0], x0), max(b[1], y0), min(b[2], x1), min(b[3], y1))
            blocks.append(dict(box=clip(ours.box(i)), cells=np.array([clip(ours.box(j)) for j in cells]), days=days[1:], len=size, at=at, d0=mtm.FIRST, d1=mtm.LAST, wide=False))
    return blocks


def large(name, table):
    """Long things: few, but edited often, and a view touches the box of many. So a block is one short time,
    and each thing is a cell. Split by place, size or time, whichever gives the lowest cost for a random view."""
    W, cfg, whole = ours.W, ours.W["cfg"], mtm.LAST - mtm.FIRST

    def chance(x0, y0, x1, y1):
        return np.minimum(1, sum((x1 - x0 + k * W["kx"]) * (y1 - y0 + k * W["ky"]) for k in (1, 3)) / 2 / W["area"])
    each = chance(*(W[c] for c in one.BOX))

    def cost(i, a, b):
        th = W["thing"][i]
        first = np.r_[True, th[1:] != th[:-1]]
        size = np.where(first, W["new"][i] + 30, W["more"][i])
        return ((b - a) / whole * (float((size * each[i]).sum()) + chance(*ours.box(i)) * (cfg["entry"] + 6.5 * first.sum()))
                + cfg["lam"] * float(size.sum()) + cfg["root"])  # root: each view reads the entry of each block
    comp, blocks, stack = zstandard.ZstdCompressor(level=19, write_checksum=False), [], [(np.arange(len(W["id"])), mtm.FIRST, mtm.LAST)]
    with open(name + ".bin", "wb") as f:
        while stack:
            i, a, b = stack.pop()
            best, two = cost(i, a, b), None
            options = []
            for v in (W["cx"][i], W["cy"][i], W["size"][i]) if len(i) > 1 else ():
                left = v < np.median(v)
                if left.any():
                    options.append(((i[left], a, b), (i[~left], a, b)))
            e = np.concatenate([W["t0"][i], W["t1"][i]]) / mtm.DAY
            e = e[(e > a) & (e < b)]
            for m in {int(v) for v in np.quantile(e, [.25, .5, .75])} | {(a + b) // 2} if len(e) else ():
                if a < m < b:
                    l, r = i[W["t0"][i] < m * mtm.DAY], i[W["t1"][i] > m * mtm.DAY]
                    if len(l) and len(r):
                        options.append(((l, a, m), (r, m, b)))
            for l, r in options:
                c = cost(*l) + cost(*r)
                if c < best:
                    best, two = c, (l, r)
            if two:
                stack += two[::-1]
                continue
            th, at = W["thing"][i], f.tell()
            cells = near(np.split(i, np.flatnonzero(np.diff(th)) + 1))
            blobs = [table.encode(j, a, b, comp) for j in cells]
            f.write(b"".join(blobs))
            blocks.append(dict(box=ours.box(i), cells=np.array([ours.box(j) for j in cells]), days=[], len=np.array([[len(x) for x in blobs]]), at=at, d0=a, d1=b, wide=True))
    return blocks


def near(cells):
    """Order cells so that neighbours on the map are neighbours in the file: halve them again and again."""
    c, out, stack = np.array([ours.box(j) for j in cells]), [], [np.arange(len(cells))]
    x, y = c[:, 0] + c[:, 2], c[:, 1] + c[:, 3]
    while stack:
        k = stack.pop()
        if len(k) < 3:
            out += k.tolist()
            continue
        v = x if np.ptp(x[k]) > np.ptp(y[k]) else y
        k = k[np.argsort(v[k], kind="stable")]
        stack += [k[len(k) // 2:], k[:len(k) // 2]]
    return [cells[k] for k in out]


def cut(i, fixed, size, region=None):
    """Cut rows by place, and by size if asked, never by time. fixed: the bytes that one more part costs.
    With a region the parts do not overlap, and a thing on a border goes to both sides. Returns (rows, region) pairs."""
    W, free = ours.W, (-INF, -INF, INF, INF)
    solid = region is not None

    def cost(j, r):
        if not len(j):
            return 0.
        a, b = ours.box(j), r
        x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
        p = sum((x1 - x0 + k * W["kx"]) * (y1 - y0 + k * W["ky"]) for k in (1, 3)) / 2 / W["area"]
        th = W["thing"][j]
        return float(np.where(np.r_[True, th[1:] != th[:-1]], W["new"][j], W["more"][j]).sum() + fixed) * p
    out, stack = [], [(i, region or free)]
    while stack:
        j, r = stack.pop()
        best, two = cost(j, r), None
        for axis, v in enumerate((W["cx"], W["cy"], W["size"])[:3 if size else 2]) if len(j) > 1 else ():
            v = v[j]
            m = float(np.median(v))
            if solid:
                if not r[axis] < m < r[axis + 2]:
                    continue
                lo, hi = (W[("xmin", "ymin")[axis]], W[("xmax", "ymax")[axis]])
                a, b = j[lo[j] <= m], j[hi[j] >= m]
                ra, rb = r[:axis + 2] + (m,) + r[axis + 3:], r[:axis] + (m,) + r[axis + 1:]
            else:
                left = v < m if (v < m).any() else v <= m
                a, b, ra, rb = j[left], j[~left], r, r
            if len(a) and len(b) and max(len(a), len(b)) < len(j):
                c = cost(a, ra) + cost(b, rb)
                if c < best:
                    best, two = c, ((a, ra), (b, rb))
        if two:
            stack += two[::-1]
        else:
            out.append((j, r))
    return out


def periods(i, cells, cfg):
    """The first days of the periods of one block. A new period makes a view read fewer rows that are not true on its
    date, but it repeats what stays true (price: lam per byte) and each view reads a longer list (idx bytes per cell)."""
    W = ours.W
    t0, t1, new, more, thing = (W[k][i] for k in ("t0", "t1", "new", "more", "thing"))
    x0, y0, x1, y1 = ours.box(i)
    p = sum((x1 - x0 + k * W["kx"]) * (y1 - y0 + k * W["ky"]) for k in (1, 3)) / 2 / W["area"]
    price, whole = cfg["lam"] / p, mtm.LAST - mtm.FIRST

    def cost(a, b):
        k = np.flatnonzero((t0 < b * mtm.DAY) & (t1 > a * mtm.DAY))
        if not len(k):
            return 0.
        th = thing[k]
        size = np.where(np.r_[True, th[1:] != th[:-1]], new[k], more[k]).sum() + cfg["frame"] * min(cells, len(k))
        return float(size) * ((b - a) / whole + price)
    out, stack = [], [(mtm.FIRST, mtm.LAST, cost(mtm.FIRST, mtm.LAST))]
    while stack:
        a, b, c = stack.pop()
        e = np.concatenate([t0, t1]) / mtm.DAY
        e = e[(e > a) & (e < b)]
        best = None
        if b - a > 1:
            for m in {int(v) for v in np.quantile(e, [.1, .25, .4, .5, .6, .75, .9])} | {(a + b) // 2} if len(e) else ():
                if a < m < b:
                    l, r = cost(a, m), cost(m, b)
                    if best is None or l + r < best[0]:
                        best = (l + r, m, l, r)
        if best and best[0] + cfg["idx"] * cells < c:
            stack += [(best[1], b, best[3]), (a, best[1], best[2])]
        else:
            out.append(a)
    return out


def sample(files, limit, n=400):
    """The word list, from n groups of 200 neighbours. A table is in the order of the ids, and near ids are often near places."""
    rng, tags = np.random.default_rng(1), []
    for f in files:
        f = one.pq.ParquetFile(f)
        for g in rng.permutation(f.num_row_groups)[:40]:
            t = f.read_row_group(int(g), columns=["tags"])["tags"]
            for a in rng.integers(0, max(1, len(t) - 200), n // min(40, f.num_row_groups)):
                tags += [x.encode() for x in t.slice(int(a), 200).to_pylist()]
    return pack.words(tags, limit)


def join(out, names, parts, fans, words):
    blocks = [b | dict(file=k) for k, part in enumerate(parts) for b in part]
    p = dict(zip(("x0", "y0", "x1", "y1", "d0", "d1"), np.array([(*b["box"], b["d0"], b["d1"]) for b in blocks]).T))
    ky = 1 / 111.32
    units = [fans[0] * fans[1] ** k for k in range(4)]
    o = index.order(p, units, ky / np.cos(np.radians(float(np.median(p["y0"])))), ky)
    blocks = [blocks[k] for k in o.tolist()]
    head, nodes, sizes = index.index(blocks, fans, words, zstandard.ZstdCompressor(level=19, write_checksum=False))
    files = [open(x + ".bin", "rb") for x in names]
    with open(out, "wb") as f:
        f.write(head)
        for b in blocks:
            files[b["file"]].seek(b["at"])
            f.write(files[b["file"]].read(int(b["len"].sum())))
    for f in files:
        f.close()
    return dict(blocks=len(blocks), cells=sum(len(b["cells"]) for b in blocks), pieces=sum(int((b["len"] > 0).sum()) for b in blocks),
                periods=float(np.median([len(b["len"]) for b in blocks])), stored=os.path.getsize(out), index=len(head), root=index.listed(head), nodes=nodes)


def main(out, *files):
    env = lambda k, v: type(v)(os.environ.get(k, v))
    cfg = dict(lam=env("LAM", 2e-5), block=env("BLOCK", 150000), cell=env("CELL", 6000), idx=env("IDX", 1.5), frame=env("FRAME", 60), entry=env("ENTRY", 300), root=env("ROOTCOST", 10), years=0, fixed=0)
    fan = [env("FAN", 1), env("ROOT", 800)]
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (max(soft, min(hard, 8192)), hard))
    began = time.time()
    cfg["words"] = sample(files, env("WORDS", 200))
    tmp = tempfile.mkdtemp(dir=pathlib.Path(out).resolve().parent)
    try:
        trees, n = one.plan(files, env("PART", 150000))
        with ProcessPoolExecutor(1, get_context("spawn")) as pool:
            names, rows = pool.submit(scatter, files, trees, n, tmp).result()
        place = regions(trees[0], (-INF, -INF, INF, INF), {})
        names.sort(key=lambda n: -os.path.getsize(n + ".part"))
        with ProcessPoolExecutor(env("WORKERS", 8), get_context("spawn"), max_tasks_per_child=8) as pool:
            parts = list(pool.map(pieces, names, [cfg] * len(names), [place.get(int(os.path.basename(n))) for n in names]))
        facts = join(out, names, parts, fan, cfg.pop("words"))
    finally:
        shutil.rmtree(tmp)
    print(f"{out}: {rows} states, {facts['blocks']} blocks with {facts['cells']} cells and {facts['periods']:.0f} periods (median), {facts['pieces']} pieces, {facts['stored']/1e6:.0f} MB, "
          f"index {facts['index']/1e6:.2f} MB (nodes per level {facts['nodes']}, list {facts['root']} bytes), {time.time()-began:.0f} s, {cfg} fan {fan}", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
