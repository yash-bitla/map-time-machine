# /// script
# requires-python = ">=3.12"
# ///
"""The result of the second race against capsule/RULE.md. Usage: python3 race/verdict2.py"""
import json
import pathlib
import random
import statistics as st

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
med = st.median
size = {c: json.loads((DATA / c / "race" / "bytes2.json").read_text()) for c in ("mumbai", "la")}
truth = {c: json.loads((DATA / c / "truth2.json").read_text()) for c in size}
run = json.loads((DATA / "race2.json").read_text())
assert not run.get("error")
timed = {(r["name"], r["view"]): r for r in run["results"]}
views = [v["key"] for v in run["views"]]
assert len(views) == 48 and all(len(v["new"]) == 120 for v in size.values())
total = lambda x: x["bytes"] + x["listed"]
rng = random.Random(1)


def spread(v):
    """95% bootstrap range of the median."""
    m = sorted(med(rng.choices(v, k=len(v))) for _ in range(2000))
    return f"{m[50]:.2f} to {m[1949]:.2f}"


print("Bytes with the list, 240 new test views   KB Mumbai   KB LA   requests   new / this (95% range)   new is smaller in")
ratio = {}
for n in ("new", "cold", "periods", "one", "ours"):
    ratio[n] = [total(a) / total(b) for c in size for a, b in zip(size[c]["new"], size[c][n])]
    print(f"  {n:36} {med(map(total, size['mumbai'][n]))/1e3:9.0f} {med(map(total, size['la'][n]))/1e3:8.0f} "
          f"{med(x['requests'] for c in size for x in size[c][n]):9.1f} {med(ratio[n]):10.2f} ({spread(ratio[n])}) {sum(r < 1 for r in ratio[n]):10} of 240")
for c in size:
    r = [total(a) / total(b) for a, b in zip(size[c]["new"], size[c]["periods"])]
    print(f"  new / periods, {c}: {med(r):.2f}. " + ", ".join(
        f"{a} {p} {med(x for x, v in zip(r, size[c]['new']) if (v['area'], v['period']) == (a, p)):.2f}" for a, p in dict.fromkeys((v["area"], v["period"]) for v in size[c]["new"])))

print("\nChrome, 48 new test views   ms Mumbai   ms LA   ms all   slowest   new is faster in   new / this (bytes)")
ms, share = {}, {}
for n in ("new", "cold", "periods", "one", "ours", "duck"):
    r = {v: timed[n, v] for v in views}
    ms[n] = med(x["ms"] for x in r.values())
    b = lambda x: x["bytes"] + x["list"]
    share[n] = med(b(timed["new", v]) / b(r[v]) for v in views)
    city = lambda c: med(x["ms"] for v, x in r.items() if v.startswith(c))
    print(f"  {n:22} {city('mumbai'):11.0f} {city('la'):7.0f} {ms[n]:8.0f} {max(x['ms'] for x in r.values()):9.0f} "
          f"{sum(timed['new', v]['ms'] < r[v]['ms'] for v in views):10} of 48 {share[n]:16.2f}")
exact = {n: sum(sorted(timed[n, v]["answer"]) == truth[v.split()[0]][int(v.split()[1])]["sums"] for v in views) for n in ("new", "duck")}
every = sum(x["sums"] == truth[c][x["i"]]["sums"] for c in size for x in size[c]["new"])
print(f"\nExact answers: new {exact['new']} of 48 in Chrome and {every} of 240 in Node. DuckDB {exact['duck']} of 48. Tiles: see race/check.py\n")
won = exact["new"] == 48 and every == 240
for n, b in (("one", med(ratio["one"])), ("periods", med(ratio["periods"])), ("duck", share["duck"])):
    won = won and b <= 2 / 3 and ms["new"] < ms[n]
    print(f"  against {n:8} bytes {'pass' if b <= 2/3 else 'FAIL'} ({b:.2f}, limit 0.67)   time {'pass' if ms['new'] < ms[n] else 'FAIL'} ({ms['new']:.0f} against {ms[n]:.0f} ms)")
print("THE SECOND RACE:", "WON" if won else "NOT WON")
