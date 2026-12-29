# /// script
# requires-python = ">=3.12"
# ///
"""The result of the race against the rule in race/RULE.md. Usage: python3 race/verdict.py"""
import json
import pathlib
import statistics as st

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
med = st.median
size = {c: json.loads((DATA / c / "race" / "bytes.json").read_text()) for c in ("mumbai", "la")}
run = json.loads((DATA / "race.json").read_text())
truth = {c: json.loads((DATA / c / "truth.json").read_text()) for c in size}
assert not run.get("error")
timed = {(r["name"], r["view"]): r for r in run["results"]}
views = [v["key"] for v in run["views"]]
assert len(views) == 48 and all(len(v["ours"]) == 120 for v in size.values())

print("Bytes, 240 test views     KB Mumbai   KB LA   requests   ours / rival")
for n in ("ours", "ours_rounded", "one", "periods"):
    ratio = [a["bytes"] / b["bytes"] for c in size for a, b in zip(size[c]["ours"], size[c][n])]
    req = [x["requests"] for c in size for x in size[c][n]]
    print(f"  {n:22} {med(x['bytes'] for x in size['mumbai'][n])/1e3:9.0f} {med(x['bytes'] for x in size['la'][n])/1e3:8.0f} {med(req):9.0f} {med(ratio):13.2f}")
rounded = [a["bytes"] / b["bytes"] for c in size for a, b in zip(size[c]["ours_rounded"], size[c]["periods"])]
print(f"  rounded ours / periods: {med(rounded):.2f}. Tiles with ZSTD and not gzip: x "
      f"{med(x['zs'] / x['gz'] for c in size for x in size[c]['periods'] if x['gz']):.2f}")

print("\nChrome, 48 test views     ms Mumbai   ms LA   ms all   slowest   KB all   ours / rival (bytes)")
ms, share = {}, {}
for n in ("ours", "one", "periods", "duck"):
    r = {v: timed[n, v] for v in views}
    ms[n] = med(x["ms"] for x in r.values())
    share[n] = med(timed["ours", v]["bytes"] / r[v]["bytes"] for v in views)
    city = lambda c: med(x["ms"] for v, x in r.items() if v.startswith(c))
    print(f"  {n:22} {city('mumbai'):9.0f} {city('la'):7.0f} {ms[n]:8.0f} {max(x['ms'] for x in r.values()):9.0f} {med(x['bytes'] for x in r.values())/1e3:8.0f} {share[n]:12.2f}")
exact = {n: sum(sorted(timed[n, v]["answer"]) == truth[v.split()[0]][int(v.split()[1])]["sums"] for v in views) for n in ("ours", "duck")}
print(f"\nExact answers in Chrome: ours {exact['ours']} of 48, DuckDB {exact['duck']} of 48. Tiles: see race/check.py")

all_ratio = lambda n: med(a["bytes"] / b["bytes"] for c in size for a, b in zip(size[c]["ours"], size[c][n]))
print()
for n, b in (("one", all_ratio("one")), ("periods", all_ratio("periods")), ("duck", share["duck"])):
    print(f"  against {n:8} bytes {'pass' if b <= 2/3 else 'FAIL'} ({b:.2f}, limit 0.67)   time {'pass' if ms['ours'] < ms[n] else 'FAIL'} ({ms['ours']:.0f} against {ms[n]:.0f} ms)")
won = all(b <= 2/3 for b in (all_ratio("one"), all_ratio("periods"), share["duck"])) and all(ms["ours"] < ms[n] for n in ("one", "periods", "duck")) and set(exact.values()) == {48}
print("THE RACE:", "WON" if won else "NOT WON")
