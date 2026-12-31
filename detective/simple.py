# /// script
# requires-python = "==3.12.*"
# dependencies = ["duckdb", "numpy", "pillow==13.0.0"]
# ///
"""The simple baselines. Usage: uv run detective/simple.py real_tune

fixed   the same date for every picture (the median date of the real tuning pictures)
area    the day when the drawn building area is closest to the building area in the picture
place   the dater, but it sees only buildings and "everything else" (harder to beat than the area)
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

os.environ["OMP_NUM_THREADS"] = os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np  # noqa: E402
from dater import FIRST, LAST, NUMBER, Tile, answer, picture  # noqa: E402
from shapes import ROOT, load  # noqa: E402

FOLDER = ROOT / "data" / "tiles"


def one(job):
    folder, t = job
    tile, pic = Tile(load(t["city"], t["z"], t["x"], t["y"])), picture(FOLDER / folder / t["file"])
    place = answer(tile.curve(pic, "building"))[0]
    # The building color is the usual color of the pixels that are buildings on the last day.
    b = NUMBER["building"]
    days = list(range(FIRST, LAST + 1, 45))
    drawn = np.array([tile.layers(d)[:, b].mean() for d in days])
    sure = tile.layers(LAST)[:, b] > .9
    area = None
    if sure.any():
        color = np.median(pic[sure], 0)
        seen = (np.abs(pic - color).max(1) < 12).mean()
        gap = np.abs(drawn - seen)
        area = int(np.median(np.array(days)[gap <= gap.min() + 1e-6]))
    return {"file": t["file"], "day": t["day"], "area": area, "place": place}


if __name__ == "__main__":
    fixed = float(np.median([t["day"] for t in json.loads((FOLDER / "real_tune" / "truth.json").read_text())]))
    folder = sys.argv[1]
    truth = json.loads((FOLDER / folder / "truth.json").read_text())
    with ProcessPoolExecutor(8) as pool:
        out = list(pool.map(one, [(folder, t) for t in truth]))
    for t in out:
        t["fixed"] = fixed
        t["area"] = fixed if t["area"] is None else t["area"]  # no building in the place
    (FOLDER / f"{folder}_simple.json").write_text(json.dumps(out))
    for k in ("fixed", "area", "place"):
        print(k, "median error", round(float(np.median([abs(t[k] - t["day"]) for t in out])), 1), "days")
