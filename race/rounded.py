# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "pyarrow", "shapely", "zstandard"]
# ///
"""Our format, with coordinates on the grid of the tiles (360 / 2^26 degrees). Tiles round too, ours does not.
Usage: uv run race/rounded.py mumbai      writes data/mumbai/race/ours_rounded.mtm"""
import pathlib
import subprocess
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

GRID = 360 / 2**26


def main(city):
    d = pathlib.Path(__file__).resolve().parent.parent / "data" / city
    f, tmp, w = pq.ParquetFile(d / "states.parquet"), d / "race" / "rounded.parquet", None
    for b in f.iter_batches(200_000):
        g = shapely.transform(shapely.from_wkb(b["geom"].to_numpy(zero_copy_only=False)), lambda p: np.rint(p / GRID) * GRID)
        t = pa.Table.from_batches([b])
        new = dict(geom=pa.array(shapely.to_wkb(g), pa.binary())) | dict(zip(("xmin", "ymin", "xmax", "ymax"), map(pa.array, shapely.bounds(g).T)))
        for k, v in new.items():
            t = t.set_column(t.column_names.index(k), k, v)
        w = w or pq.ParquetWriter(tmp, t.schema, compression="zstd")
        w.write_table(t)
    w.close()
    subprocess.run(["uv", "run", "-q", d.parent.parent / "stage2" / "build.py", d / "race" / "ours_rounded.mtm", tmp], check=True)
    tmp.unlink()


if __name__ == "__main__":
    main(sys.argv[1])
