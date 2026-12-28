# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "pyarrow", "shapely"]
# ///
"""Make shifted copies of the Los Angeles table, to test scale without a new download. Not real data.

Usage: uv run stage2/copies.py 20      writes data/scale/copy_00.parquet and so on (about 0.6 GB each)
Copy k lies 3 degrees x k further east (the city box is 0.52 wide), and its ids are larger by k x 10^12.
The first test had only 0.6 degrees between copies. Then long power lines of the neighbours lay in the views
of a city and made the correct answers larger. Things wider than 2 degrees are only in copy 0, for the same reason.
"""
import pathlib
import sys
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
STEP, IDS = 3, 10**12


def copy(k):
    out = DATA / "scale" / f"copy_{k:02}.parquet"
    if out.exists():
        return
    tmp, src = out.with_suffix(".tmp"), pq.ParquetFile(DATA / "la" / "states.parquet")
    with pq.ParquetWriter(tmp, src.schema_arrow, compression="zstd") as w:
        for b in src.iter_batches(2**16):
            if k:
                b = b.filter(pa.array(b["xmax"].to_numpy() - b["xmin"].to_numpy() <= 2))
            g = shapely.from_wkb(b["geom"].to_numpy(zero_copy_only=False))
            if k:
                g = shapely.transform(g, lambda c: c + [STEP * k, 0])
            c = {n: b[n] for n in b.schema.names} | {"osm_id": pa.array(b["osm_id"].to_numpy() + k * IDS)}
            c |= dict(zip(("xmin", "ymin", "xmax", "ymax"), map(pa.array, shapely.bounds(g).T)))
            w.write_table(pa.table(c | {"geom": pa.array(shapely.to_wkb(g), pa.binary())}, schema=src.schema_arrow), 2**17)
    tmp.rename(out)


if __name__ == "__main__":
    (DATA / "scale").mkdir(exist_ok=True)
    with ProcessPoolExecutor(6, get_context("spawn")) as pool:
        list(pool.map(copy, range(int(sys.argv[1]))))
