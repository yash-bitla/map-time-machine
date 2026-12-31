# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "numpy", "pyarrow", "shapely"]
# ///
"""Build the rivals of the race from the same table of states that our format uses.

Usage: uv run race/rivals.py mumbai tiles 14 0      zoom 14, all history in one PMTiles file
       uv run race/rivals.py mumbai tiles 14 2.8    one file per period, about 2.8 times the rows
       uv run race/rivals.py mumbai duck 8192 2.8   GeoParquet for DuckDB, 8,192 rows in a row group
Writes data/<city>/race/<name>/ with list.json: the periods and their files.
Tiles need tippecanoe. The grid is the same for all zooms: zoom + detail = 26, about 0.6 m at the equator.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dig"))
import opponents as op
from fetch import CITIES


def spans(path, budget):
    if not budget:
        return [(op.T_MIN, op.T_MAX)]
    t = pq.read_table(path, columns=["t0", "t1"])
    return op.periods({k: t[k].to_numpy() for k in ("t0", "t1")}, budget)


def lines(path, tmp, part, parts, cuts):
    """GeoJSON, one state per line. The id has the kind of thing in its last bit, because MVT has numbers only."""
    f = pq.ParquetFile(path)
    out = [open(tmp / f"{i}_{part}.json", "w") for i in range(len(cuts))]
    for b in f.iter_batches(50000, row_groups=list(range(part, f.num_row_groups, parts)),
                            columns=["osm_type", "osm_id", "t0", "t1", "tags", "geom"]):
        t0, t1 = b["t0"].to_numpy(), b["t1"].to_numpy()
        way = np.asarray(b["osm_type"].to_numpy(zero_copy_only=False) == "way")
        ids = b["osm_id"].to_numpy() * 2 + way
        shapes = shapely.to_geojson(shapely.from_wkb(b["geom"].to_numpy(zero_copy_only=False)))
        text = [f'{{"type":"Feature","id":{i},"properties":{{"@t0":{a},"@t1":{z},{g[1:]},"geometry":{s}}}\n'
                for i, a, z, g, s in zip(ids, t0 // 10**6, t1 // 10**6, b["tags"].to_pylist(), shapes)]
        for (a, z), o in zip(cuts, out):
            o.writelines(text[k] for k in np.flatnonzero((t0 < z) & (t1 > a)))
    for o in out:
        o.close()


def tiles(city, d, zoom, budget):
    src, tmp = ROOT / "data" / city / "states.parquet", d / "tmp"
    tmp.mkdir()
    cuts, n = spans(src, budget), 8
    # Without this, long borders and sea routes make many tiles far away from the city, which no view needs.
    x0, y0, x1, y1 = CITIES[city][0]
    box = f"{x0 - .03},{y0 - .03},{x1 + .03},{y1 + .03}"
    with ProcessPoolExecutor(n, get_context("spawn")) as pool:
        for j in [pool.submit(lines, src, tmp, p, n, cuts) for p in range(n)]:
            j.result()
    for i in range(len(cuts)):
        subprocess.run(["tippecanoe", "-o", d / f"{i}.pmtiles", "-l", "osm", "-P", "-q", "-t", tmp,
                        f"-z{zoom}", f"-Z{zoom}", f"-d{26 - zoom}", "-b0", "-r1", f"--clip-bounding-box={box}",
                        "--no-feature-limit", "--no-tile-size-limit", "--no-line-simplification",
                        "--no-tiny-polygon-reduction", *(f for f in sorted(tmp.glob(f"{i}_*.json")) if f.stat().st_size)], check=True)
        for f in tmp.glob(f"{i}_*.json"):
            f.unlink()
    shutil.rmtree(tmp)
    return [dict(a=a / 1e6, b=b / 1e6, file=f"{i}.pmtiles") for i, (a, b) in enumerate(cuts)]


def duck(city, d, group, budget):
    """Sorted by place and time like the best GeoParquet of dig/opponents.py. DuckDB skips whole row groups, not pages."""
    _, _, slim, c, _ = op.load(city)
    ids, out = np.asarray(slim["osm_id"]), []
    for i, (a, b) in enumerate(op.periods(c, budget) if budget else [(op.T_MIN, op.T_MAX)]):
        keep = np.flatnonzero((c["t0"] < b) & (c["t1"] > a))
        part = {k: v[keep] for k, v in c.items()}
        o = op.order("kd", part, ids[keep], group, group, (a, b))
        pq.write_table(slim.take(pa.array(keep[o])), d / f"{i}.parquet", compression="zstd", compression_level=12,
                       row_group_size=group, use_dictionary=["osm_type"], store_schema=False,
                       column_encoding={k: "DELTA_BINARY_PACKED" for k in ("osm_id", "t0", "t1")},
                       write_statistics=op.FILTER)
        out.append(dict(a=a / 1e6, b=b / 1e6, file=f"{i}.parquet"))
    return out


def main(city, kind, size, budget):
    began, d = time.time(), ROOT / "data" / city / "race" / f"{kind}_{size}_{budget}"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    files = (tiles if kind == "tiles" else duck)(city, d, int(size), float(budget))
    stored = sum((d / f["file"]).stat().st_size for f in files)
    (d / "list.json").write_text(json.dumps(dict(stored=stored, files=files)))
    print(f"{city} {d.name}: {len(files)} files, {stored/1e6:.0f} MB, {time.time()-began:.0f} s", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])
