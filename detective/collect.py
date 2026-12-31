# /// script
# requires-python = ">=3.12"
# ///
"""List the tiles of openstreetmap.org that the Internet Archive saved in both cities.

Usage: uv run detective/collect.py list     ask the archive (slow, run it again to retry failed questions)
       uv run detective/collect.py pick     choose the tiles for tuning and for the test, by script
       uv run detective/collect.py pick2    choose 100 new tiles from other places for the second test
       uv run detective/collect.py get      download them
       uv run detective/collect.py mend     replace the tiles of the second test that the archive lost, then run get again
"""
import collections
import json
import math
import pathlib
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "tiles"
BOX = {"la": (-118.67, 33.70, -118.15, 34.34), "mumbai": (72.7732, 18.89, 72.99, 19.27)}
HOSTS = ["a.tile", "b.tile", "c.tile", "tile"]


def tile(lon, lat, z):
    n = 2 ** z
    return (lon + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n


def inside(city, z):
    """The tiles that are fully inside the box of the city."""
    a, b, c, d = BOX[city]
    x0, y1 = tile(a, b, z)
    x1, y0 = tile(c, d, z)
    return range(math.ceil(x0), math.floor(x1)), range(math.ceil(y0), math.floor(y1))


def ask(z, start, host):
    """One question: all saved tiles of a zoom whose x starts with these digits. Returns the seconds to wait after it."""
    file = OUT / "cdx" / f"{z}_{start}_{host}.json"
    if file.exists():
        return 0
    url = (f"http://web.archive.org/cdx/search/cdx?url={host}.openstreetmap.org/{z}/{start}&matchType=prefix"
           "&output=json&fl=original,timestamp,digest,length&filter=statuscode:200&filter=mimetype:image/png")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tile-date-check"}), timeout=300) as r:
            rows = json.load(r)
    except urllib.error.HTTPError as e:
        print(file.name, e.code, flush=True)
        return 600 if e.code == 429 else 60
    except Exception as e:
        print(file.name, e, flush=True)
        return 60
    file.write_text(json.dumps(rows[1:]))
    print(file.name, len(rows) - 1, flush=True)
    return 30


if __name__ == "__main__" and sys.argv[1:] == ["list"]:
    (OUT / "cdx").mkdir(parents=True, exist_ok=True)
    jobs = [(z, start, h) for z in (14, 15) for start in sorted({str(x)[:-1] for c in BOX for x in inside(c, z)[0]}) for h in HOSTS]
    end = time.time() + 5400
    for turn in range(6):
        for job in jobs:
            if time.time() < end:
                time.sleep(ask(*job))
    print(len(list((OUT / "cdx").glob("*.json"))), "of", len(jobs), "answered")

if __name__ == "__main__" and sys.argv[1:] in (["pick"], ["pick2"]):
    # First test: 40 from Los Angeles and 20 from Mumbai, one per place, years as even as possible. Nobody looks at a tile before this.
    second = sys.argv[1] == "pick2"
    r = random.Random(2027 if second else 2026)
    used = {str(t["place"]) for n in ("real_tune", "real_test") for t in json.loads((OUT / n / "truth.json").read_text())} if second else set()
    found = {c: {} for c in BOX}
    for file in sorted((OUT / "cdx").glob("*.json")):
        for url, when, digest, size in json.loads(file.read_text()):
            m = re.search(r"/(\d+)/(\d+)/(\d+)\.png$", url)
            if not m or int(size) < 8000 or when > "20261130":
                continue  # a small file is almost empty: sea or hills
            z, x, y = map(int, m.groups())
            for c in BOX:
                if x in inside(c, z)[0] and y in inside(c, z)[1] and str([x >> z - 14, y >> z - 14]) not in used:
                    found[c][digest] = {"city": c, "z": z, "x": x, "y": y, "url": url, "when": when, "place": [x >> z - 14, y >> z - 14]}
    for c, tiles in found.items():
        years = collections.Counter(t["when"][:4] for t in tiles.values())
        print(c, len(tiles), "different tiles,", len({str(t["place"]) for t in tiles.values()}), "places,", sorted(years.items()))
    picked = {"real_test2": []} if second else {"real_tune": [], "real_test": []}
    for c, want in (("la", 65), ("mumbai", 35)) if second else (("la", 40), ("mumbai", 20)):
        rest, got, per_year = [found[c][k] for k in sorted(found[c])], [], collections.Counter()
        r.shuffle(rest)
        while rest and len(got) < want:
            year = min({t["when"][:4] for t in rest}, key=lambda v: (per_year[v], v))
            t = next(t for t in rest if t["when"][:4] == year)
            got.append(t)
            per_year[year] += 1
            rest = [q for q in rest if q["place"] != t["place"]]
        got.sort(key=lambda t: t["when"])
        for i, t in enumerate(got):
            picked["real_test2" if second else "real_tune" if i % 3 == 1 else "real_test"].append(t)
    for name, tiles in picked.items():
        (OUT / name).mkdir(exist_ok=True)
        for t in tiles:
            t["file"] = f'{t["city"]}_{t["z"]}_{t["x"]}_{t["y"]}_{t["when"]}.png'
            t["day"] = datetime.strptime(t["when"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp() / 86400
        (OUT / name / "truth.json").write_text(json.dumps(tiles, indent=1))
        print(name, len(tiles), collections.Counter(t["city"] for t in tiles), sorted(collections.Counter(t["when"][:4] for t in tiles).items()))

if __name__ == "__main__" and sys.argv[1:] == ["get"]:
    for name in ("real_tune", "real_test", "real_test2"):
        for t in json.loads((OUT / name / "truth.json").read_text()):
            file = OUT / name / t["file"]
            for wait in (20, 120, 600):
                if file.exists():
                    break
                try:
                    url = f'http://web.archive.org/web/{t["when"]}id_/{t["url"]}'
                    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tile-date-check"}), timeout=60) as q:
                        data = q.read()
                    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG file"
                    file.write_bytes(data)
                    time.sleep(8)
                except Exception as e:
                    print(t["file"], e, flush=True)
                    time.sleep(wait)
        print(name, len(list((OUT / name).glob("*.png"))), "files")

if __name__ == "__main__" and sys.argv[1:] == ["mend"]:
    # A picked tile can be gone from the archive. Put the next unused tile of the same city and the nearest year in its place.
    file = OUT / "real_test2" / "truth.json"
    tiles, r = json.loads(file.read_text()), random.Random(2028)
    gone = [t for t in tiles if not (OUT / "real_test2" / t["file"]).exists()]
    used = {str(t["place"]) for n in ("real_tune", "real_test", "real_test2") for t in json.loads((OUT / n / "truth.json").read_text())}
    rest = []
    for f in sorted((OUT / "cdx").glob("*.json")):
        for url, when, digest, size in json.loads(f.read_text()):
            m = re.search(r"/(\d+)/(\d+)/(\d+)\.png$", url)
            if m and int(size) >= 8000 and when <= "20261130":
                z, x, y = map(int, m.groups())
                rest += [{"city": c, "z": z, "x": x, "y": y, "url": url, "when": when, "place": [x >> z - 14, y >> z - 14]}
                         for c in BOX if x in inside(c, z)[0] and y in inside(c, z)[1]]
    r.shuffle(rest)
    for old in gone:
        new = min((t for t in rest if t["city"] == old["city"] and str(t["place"]) not in used), key=lambda t: abs(int(t["when"][:4]) - int(old["when"][:4])))
        used.add(str(new["place"]))
        new["file"] = f'{new["city"]}_{new["z"]}_{new["x"]}_{new["y"]}_{new["when"]}.png'
        new["day"] = datetime.strptime(new["when"], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp() / 86400
        tiles[tiles.index(old)] = new
        print(old["file"], "is gone, now", new["file"])
    file.write_text(json.dumps(tiles, indent=1))
