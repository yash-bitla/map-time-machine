# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Apply the stop rule of views.py to the saved test results. Usage: uv run stage1/verdict.py"""
import json
import statistics as st

from limit import PERIODS, ROOT

med = lambda rows, f: st.median(f(r) for r in rows)
res = {(c, o): json.loads((ROOT / "data" / c / f"test_{o}.json").read_text())
       for c in ("mumbai", "la") for o in ("default", "slim", "repeat")}
for c in ("mumbai", "la"):
    print(f"\n{c}: median KB per view")
    for o in ("default", "slim", "repeat"):
        r = res[c, o]["results"]
        print(f"  {o:8} total {med(r, lambda x: x['total'])/1e3:9.1f}  footer {med(r, lambda x: x['footer'])/1e3:6.1f}"
              f"  index {med(r, lambda x: x['index'])/1e3:6.1f}  data {med(r, lambda x: x['data'])/1e3:9.1f}"
              f"  floor {med(r, lambda x: x['floor'])/1e3:6.1f}  stored {res[c, o]['stored']/1e6:.0f} MB"
              f"  floor/total {med(r, lambda x: x['floor']/x['total']):.3f}")
    print("  against repeat:      floor/total  floor/data only  KB total  worst floor/total")
    for a in ("quiet", "busy"):
        for p in PERIODS:
            g = [x for x in res[c, "repeat"]["results"] if (x["area"], x["period"]) == (a, p)]
            print(f"    {a+' '+p:14} {med(g, lambda x: x['floor']/x['total']):13.2f} "
                  f"{med(g, lambda x: x['floor']/x['data']):14.2f} {med(g, lambda x: x['total'])/1e3:11.1f}"
                  f" {max(x['floor']/x['total'] for x in g):12.2f}")
best = [x for c in ("mumbai", "la") for x in res[c, "repeat"]["results"]]
m = med(best, lambda x: x["floor"] / x["total"])
print(f"\nAll {len(best)} views: floor/total {m:.3f}, floor/data only {med(best, lambda x: x['floor']/x['data']):.3f}, "
      f"views above 0.5: {sum(x['floor']/x['total'] > .5 for x in best)}")
print("STOP RULE:", "STOP" if m > 0.5 else "CONTINUE", f"(median {m:.3f}, stop if more than 0.5)")
