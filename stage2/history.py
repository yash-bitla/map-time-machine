# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "pyarrow", "shapely"]
# ///
"""Write the table of states from the folder that the history filter made.

Usage: uv run stage2/history.py data/history/india data/history/india.parquet
The table has the same columns as the one from stage1/clean.py, so stage2/build.py can read it.
The Go program (stage2/history) builds the shapes. This script checks the areas and writes Parquet.
"""
import collections
import os
import pathlib
import struct
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

NAMES = np.array(["Point", "LineString", "Polygon"])


def blocks(f):
    """Each block: number of rows, then 13 columns as length + bytes."""
    while head := f.read(8):
        n, cols = struct.unpack("<Q", head)[0], []
        for _ in range(13):
            size = struct.unpack("<Q", f.read(8))[0]
            cols.append(f.read(size))
            assert len(cols[-1]) == size, "the Go program stopped early"
        yield n, cols


def fix(geom, kind):
    """An area with an invalid outline (for example one that crosses itself) becomes a line, as in the ohsome API."""
    i = np.flatnonzero(kind == 2)
    bad = i[~shapely.is_valid(shapely.from_wkb(geom.take(pa.array(i)).to_numpy(zero_copy_only=False)))]
    if len(bad):
        kind = kind.copy()
        kind[bad] = 1
        out = geom.to_pylist()
        for j in bad:
            out[j] = b"\x01\x02\0\0\0" + out[j][9:]  # the outline starts after the number of rings
        geom = pa.array(out, pa.binary())
    return geom, kind


def table(block):
    n, (way, kind, ids, t0, t1, x0, y0, x1, y1, ta, tags, ga, geom) = block
    num = lambda b, t: pa.Array.from_buffers(t, n, [None, pa.py_buffer(b)])
    text = lambda a, b, t: pa.Array.from_buffers(t, n, [None, pa.py_buffer(a), pa.py_buffer(b)])
    geom, kind = fix(text(ga, geom, pa.binary()), np.frombuffer(kind, "u1"))
    t = pa.table(dict(
        osm_type=pa.array(np.where(np.frombuffer(way, "u1") == 1, "way", "node"), pa.string()),
        osm_id=num(ids, pa.int64()), t0=num(t0, pa.int64()), t1=num(t1, pa.int64()),
        tags=text(ta, tags, pa.string()), geom_type=pa.array(NAMES[kind], pa.string()), geom=geom,
        **{k: num(b, pa.float64()) for k, b in zip(("xmin", "ymin", "xmax", "ymax"), (x0, y0, x1, y1))}))
    t.validate(full=True)
    return t


def main(folder, out, workers=6):
    here = pathlib.Path(__file__).resolve().parent / "history"
    prog = pathlib.Path(folder).resolve() / "history.bin"
    subprocess.run(["go", "build", "-o", prog, "."], cwd=here, check=True)
    go = subprocess.Popen([prog, "shapes", "-dir", folder], stdout=subprocess.PIPE, bufsize=1 << 20)
    tmp, rows, writer, wait, queue = out + ".tmp", 0, None, [], collections.deque()
    def put(t):
        nonlocal writer, rows, wait
        if t is not None:
            wait.append(t)
        if wait and (t is None or sum(len(x) for x in wait) > 200_000):
            group = pa.concat_tables(wait)
            writer = writer or pq.ParquetWriter(tmp, group.schema, compression="zstd")
            writer.write_table(group, row_group_size=len(group))
            rows, wait = rows + len(group), []
    with ProcessPoolExecutor(workers) as pool:
        for b in blocks(go.stdout):
            queue.append(pool.submit(table, b))
            if len(queue) > 2 * workers:
                put(queue.popleft().result())
        while queue:
            put(queue.popleft().result())
    put(None)
    if go.wait():
        raise SystemExit("the Go program failed")
    prog.unlink()
    if not writer:
        raise SystemExit("no states in this folder")
    writer.close()
    os.replace(tmp, out)
    print(f"{out}: {rows} states, {os.path.getsize(out)/1e6:.0f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:])
