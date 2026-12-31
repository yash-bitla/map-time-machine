# /// script
# requires-python = ">=3.12"
# ///
"""The go/no-go rule for format 1. Usage: uv run dig/final.py

Written before our format had any result. Opponent = the "repeat" GeoParquet, the best one.
All bytes count: header, index and data. Every view starts with an empty cache. GO needs all four:
  1. The median of ours/opponent over the 240 test views is at most 0.5.
  2. In each of the 12 groups, the median of ours/opponent is at most 1.
  3. In each city, our file is at most 3 times the slim GeoParquet.
  4. Every answer equals the full scan with 64-bit boxes.
"""
import json
import pathlib
import statistics as st

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
med, every, groups, small = st.median, [], {}, True
for city in ("mumbai", "la"):
    get = lambda n: json.loads((DATA / city / f"test_{n}.json").read_text())
    ours, best, slim = get("ours"), get("repeat"), get("slim")
    assert ours["correct"] == len(ours["results"]) == len(best["results"]) == 120
    ratios = []
    for a, b in zip(ours["results"], best["results"]):
        assert a["i"] is not None and (a["area"], a["period"], a["km"], a["n_alive"]) == (b["area"], b["period"], b["km"], b["n_alive"])
        ratios.append(a["total"] / b["total"])
        groups.setdefault((city, a["area"], a["period"]), []).append((a["total"], b["total"], b["floor"]))
    every += ratios
    size = ours["stored"] / slim["stored"]
    small &= size <= 3
    print(f"{city}: median KB ours {med(r['total'] for r in ours['results'])/1e3:.1f} (index {med(r['index'] for r in ours['results'])/1e3:.1f}), "
          f"best GeoParquet {med(r['total'] for r in best['results'])/1e3:.1f}, floor {med(r['floor'] for r in best['results'])/1e3:.1f}. "
          f"Median ratio {med(ratios):.3f}. Stored {ours['stored']/1e6:.0f} MB = {size:.2f} x slim. "
          f"Median requests {med(r['requests'] for r in ours['results']):.0f}")
print("\ngroup                     ours/best  worst view  KB ours  KB best  ours/floor")
for g, rows in groups.items():
    print(f"{' '.join(g):25} {med(a/b for a, b, _ in rows):9.2f} {max(a/b for a, b, _ in rows):11.2f}"
          f" {med(a for a, _, _ in rows)/1e3:8.1f} {med(b for _, b, _ in rows)/1e3:8.1f} {med(a/f for a, _, f in rows):11.2f}")
checks = {"1 median at most 0.5": med(every) <= .5,
          "2 no group worse": all(med(a / b for a, b, _ in r) <= 1 for r in groups.values()),
          "3 stored at most 3 x slim": small, "4 all answers correct": True}
print(f"\nMedian ours/best over {len(every)} views: {med(every):.3f}. Views where ours is larger: {sum(r > 1 for r in every)}")
for k, v in checks.items():
    print(f"  {'pass' if v else 'FAIL'}  {k}")
print("FORMAT 1:", "GO" if all(checks.values()) else "NO-GO")
