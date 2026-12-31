# /// script
# requires-python = "==3.12.*"
# dependencies = ["numpy", "pillow==13.0.0"]
# ///
"""Score the final test against detective/RULE.md. Usage: uv run detective/score.py  (after run.py and simple.py on the test sets)"""
import json

import numpy as np
from dater import answer
from pathlib import Path

FOLDER = Path(__file__).resolve().parent.parent / "data" / "tiles"


def read(name):
    out = []
    for t in json.loads((FOLDER / f"{name}_curves_256.json").read_text()):
        best, a, b = answer({int(k): v for k, v in t["curve"].items()})
        out.append({**t, "error": abs(best - t["day"]), "hit": a <= t["day"] <= b + 1, "wide": b - a, "late": best - t["day"]})
    return out


def show(name, rows):
    e = [t["error"] for t in rows]
    print(f"{name:14} {len(e):3} pictures  median error {np.median(e):6.1f}  mean {np.mean(e):6.1f}  "
          f"within 90 days {sum(v <= 90 for v in e)}  true date in window {sum(t['hit'] for t in rows)}  "
          f"median window {np.median([t['wide'] for t in rows]):.0f} days")
    return float(np.median(e))


clean, real = read("clean_test"), read("real_test")
assert len(clean) == 100 and len(real) == 40
c, r = show("clean", clean), show("real", real)
for city in ("la", "mumbai"):
    show("real " + city, [t for t in real if t["city"] == city])
for z in (14, 15):
    if any(t["z"] == z for t in real):
        show(f"real zoom {z}", [t for t in real if t["z"] == z])
simple = json.loads((FOLDER / "real_test_simple.json").read_text())
base = {k: float(np.median([abs(t[k] - t["day"]) for t in simple])) for k in ("fixed", "area", "place")}
print("simple baselines, median error:", {k: round(v, 1) for k, v in base.items()})
best = min(base.values())
print("RESULT:", "GO" if c <= 30 and r <= 90 and r <= best / 2 else "STOP" if r > 180 or r >= best else "BETWEEN",
      f"(clean {c:.1f}, limit 30; real {r:.1f}, limit 90; half of the best baseline {best / 2:.1f})")
