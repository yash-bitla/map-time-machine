# /// script
# requires-python = "==3.12.*"
# dependencies = ["duckdb", "numpy", "pillow==13.0.0"]
# ///
"""Measure sets of pictures with the second version. Usage: uv run detective/run2.py <name of the run> real_tune real_test clean_tune"""
import json
import os
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor

os.environ["OMP_NUM_THREADS"] = os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np  # noqa: E402
from dater2 import Tile, answer, picture  # noqa: E402
from shapes import ROOT, fine, load  # noqa: E402

FOLDER = ROOT / "data" / "tiles"


def one(job):
    folder, t = job
    tile, pic = Tile(load(t["city"], t["z"], t["x"], t["y"], kind=fine, relations=True)), picture(FOLDER / folder / t["file"])
    got = tile.curve(pic)
    return {**t, "set": folder, "got": got, "wide": tile.wide, "ground": 1 if tile.ground is None else len(tile.ground)}


def line(rows):
    e, hit = [], 0
    for t in rows:
        best, a, b = answer(t["got"])
        e.append(abs(best - t["day"]))
        hit += a <= t["day"] <= b + 1
    return f"median {np.median(e):6.1f}  mean {np.mean(e):6.1f}  over a year {sum(v > 365 for v in e)}  in window {hit}  of {len(e)}"


if __name__ == "__main__":
    start = time.time()
    jobs = [(f, t) for f in sys.argv[2:] for t in json.loads((FOLDER / f / "truth.json").read_text())]
    with ProcessPoolExecutor(8) as pool:
        out = list(pool.map(one, jobs))
    (FOLDER / f"run2_{sys.argv[1]}.pickle").write_bytes(pickle.dumps(out))
    for f in sys.argv[2:]:
        print(sys.argv[1], f, line([t for t in out if t["set"] == f]))
    print(f"{time.time() - start:.0f} s")
