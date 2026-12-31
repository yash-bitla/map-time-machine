# /// script
# requires-python = "==3.12.*"
# dependencies = ["duckdb", "numpy", "pillow==13.0.0"]
# ///
"""Measure the loss curves of a set of pictures. Usage: uv run detective/run.py clean_tune"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

os.environ["OMP_NUM_THREADS"] = os.environ["OPENBLAS_NUM_THREADS"] = "1"
from dater import SET, Tile, answer, picture  # noqa: E402
from shapes import ROOT, load  # noqa: E402

if "CLIP" in os.environ:  # only for tuning
    SET["clip"] = float(os.environ["CLIP"])


def one(job):
    folder, t = job
    tile, pic = Tile(load(t["city"], t["z"], t["x"], t["y"])), picture(ROOT / "data" / "tiles" / folder / t["file"])
    return {**t, "curve": tile.curve(pic), "wide": tile.wide}


if __name__ == "__main__":
    folder, start = sys.argv[1], time.time()
    truth = json.loads((ROOT / "data" / "tiles" / folder / "truth.json").read_text())
    with ProcessPoolExecutor(8) as pool:
        out = list(pool.map(one, [(folder, t) for t in truth]))
    (ROOT / "data" / "tiles" / f"{folder}_curves{os.environ.get("CLIP", "")}_{os.environ.get("N", 256)}.json").write_text(json.dumps(out))
    errors = []
    for t in out:
        best, a, b = answer(t["curve"])
        errors.append(abs(best - t["day"]))
        print(f'{t["file"]} {t["city"]:7}{t["day"]} -> {best} [{a}, {b}] error {best - t["day"]:+}  loss {min(t["curve"].values()):.0f} width {t["wide"]}')
    print("median error", sorted(errors)[len(errors) // 2], f"days, {time.time() - start:.0f} s")
