# /// script
# requires-python = "==3.12.*"
# dependencies = ["numpy", "pillow==13.0.0"]
# ///
"""Correct the save dates and score the same answers again. Usage: uv run detective/check_dates.py

The Internet Archive can answer with the capture of another day when the asked one is not available. collect.py did not notice that.
The archive list has a fingerprint (SHA-1) of each picture, so the real capture is known. The answers of the dater do not change.
"""
import base64
import hashlib
import json
import pickle
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import dater
import dater2

FOLDER = Path(__file__).resolve().parent.parent / "data" / "tiles"
listed, by = {}, {}
for f in (FOLDER / "cdx").glob("*.json"):
    for url, when, digest, _ in json.loads(f.read_text()):
        listed[url, when] = digest
        by.setdefault((digest, url.split("openstreetmap.org")[1]), set()).add(when)


def number(when):
    return datetime.strptime(when, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp() / 86400


def real_day(name, t):
    digest = base64.b32encode(hashlib.sha1((FOLDER / name / t["file"]).read_bytes()).digest()).decode()
    if digest == listed[t["url"], t["when"]]:
        return t["day"]
    when = min(by[digest, t["url"].split("openstreetmap.org")[1]])
    print(f"  {t['file']} is really the capture of {when}")
    return number(when)


def show(name, rows):
    e = np.array([abs(a[0] - d) for a, d in rows])
    print(f"{name:42} median error {np.median(e):6.1f}  over a year {(e > 365).sum():2}  in window "
          f"{sum(a[1] <= d <= a[2] + 1 for a, d in rows):3}  30 days too late {sum(a[0] - d > 30 for a, d in rows):2}  of {len(e)}")


second = [t for t in pickle.loads((FOLDER / "run2_test2.pickle").read_bytes()) if t["set"] == "real_test2"]
days = {t["file"]: real_day("real_test2", t) for t in second}
new = [(dater2.answer(t["got"]), t) for t in second]
old = [(dater.answer({int(k): v for k, v in t["curve"].items()}), t) for t in json.loads((FOLDER / "real_test2_curves_256.json").read_text())]
for name, rows in (("second version", new), ("first version", old)):
    show(name + ", recorded dates", [(a, t["day"]) for a, t in rows])
    show(name + ", correct dates", [(a, days[t["file"]]) for a, t in rows])
for city in ("la", "mumbai"):
    show(f"second version, correct dates, {city}", [(a, days[t["file"]]) for a, t in new if t["city"] == city])
first = json.loads((FOLDER / "real_test_curves_256.json").read_text())
fixed = {t["file"]: real_day("real_test", t) for t in first}
rows = [(dater.answer({int(k): v for k, v in t["curve"].items()}), t) for t in first]
show("first test, recorded dates", [(a, t["day"]) for a, t in rows])
show("first test, correct dates", [(a, fixed[t["file"]]) for a, t in rows])
same = [t["file"] for t in second if len(by.get((listed[t["url"], t["when"]], t["url"].split("openstreetmap.org")[1]), ())) > 1]
print("pictures of the second test that the archive saved more than once without a change:", len(same))
e = np.array([abs(a[0] - days[t["file"]]) for a, t in new])
m = np.median(np.random.default_rng(1).choice(e, (20000, len(e))), 1)
print("second version, correct dates: within 30 days", int((e <= 30).sum()), " within 90 days", int((e <= 90).sum()),
      " 95% resampling range of the median", np.percentile(m, [2.5, 97.5]).round(1).tolist())
simple = json.loads((FOLDER / "real_test2_simple.json").read_text())
print("simple baselines, correct dates, median error:", {k: round(float(np.median([abs(t[k] - days[t["file"]]) for t in simple])), 1) for k in ("fixed", "area", "place")})
