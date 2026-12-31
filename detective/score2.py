# /// script
# requires-python = "==3.12.*"
# dependencies = ["numpy", "pillow==13.0.0"]
# ///
"""Score the second test against detective/RULE2.md. Usage: uv run detective/score2.py  (after run2.py test2 real_test2 clean_test2)"""
import json
import pickle
from pathlib import Path

import numpy as np
import dater
import dater2

FOLDER = Path(__file__).resolve().parent.parent / "data" / "tiles"


def row(t, a):
    return {**{k: t[k] for k in ("file", "city", "z", "day")}, "error": abs(a[0] - t["day"]), "late": a[0] - t["day"] > 30,
            "hit": a[1] <= t["day"] <= a[2] + 1, "wide": a[2] - a[1], "best": a[0]}


def show(name, rows):
    e = np.array([t["error"] for t in rows])
    print(f"{name:15} {len(e):3} pictures  median error {np.median(e):6.1f}  mean {e.mean():6.1f}  within 90 days {(e <= 90).sum():3}  "
          f"over a year {(e > 365).sum():2}  in window {sum(t['hit'] for t in rows):3}  30 days too late {sum(t['late'] for t in rows):2}  "
          f"median window {np.median([t['wide'] for t in rows]):.0f} days")
    return float(np.median(e))


got = pickle.loads((FOLDER / "run2_test2.pickle").read_bytes())
rows = {s: [row(t, dater2.answer(t["got"])) for t in got if t["set"] == s] for s in ("real_test2", "clean_test2")}
real, clean = rows["real_test2"], rows["clean_test2"]
assert len(real) == len(clean) == 100
for t in real:
    print(f"{t['file']:48} {t['day']:9.1f} -> {t['best']}  error {t['best'] - t['day']:+7.0f}  window {t['wide']}")
c, r = show("clean", clean), show("real", real)
for city in ("la", "mumbai"):
    show("real " + city, [t for t in real if t["city"] == city])
for z in (14, 15):
    show(f"real zoom {z}", [t for t in real if t["z"] == z])
e = np.array([t["error"] for t in real])
m = np.median(np.random.default_rng(1).choice(e, (20000, len(e))), 1)
print("95% resampling range of the real median:", np.percentile(m, [2.5, 97.5]).round(1).tolist())
old = [row(t, dater.answer({int(k): v for k, v in t["curve"].items()})) for t in json.loads((FOLDER / "real_test2_curves_256.json").read_text())]
show("first version", old)
simple = json.loads((FOLDER / "real_test2_simple.json").read_text())
print("simple baselines, median error:", {k: round(float(np.median([abs(t[k] - t["day"]) for t in simple])), 1) for k in ("fixed", "area", "place")})
years, hits = int((e > 365).sum()), sum(t["hit"] for t in real)
result = "GO" if r <= 60 and years <= 10 and hits >= 70 and c <= 30 else "STOP" if r > 90 or years >= 20 else "BETWEEN"
print(f"RESULT: {result} (real {r:.1f}, limit 60; over a year {years}, limit 10; in window {hits}, limit 70 or more; clean {c:.1f}, limit 30)")
