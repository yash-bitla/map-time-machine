# /// script
# requires-python = "==3.12.*"
# dependencies = ["duckdb", "numpy", "pillow==13.0.0"]
# ///
"""Draw clean map pictures with secret dates. Usage: uv run detective/clean.py tune|test|test2

The colors, the widths and the drawing are not those of the dater: random colors, random widths, sometimes no small roads.
"""
import io
import json
import random
import sys
from concurrent.futures import ProcessPoolExecutor

from PIL import Image, ImageDraw

from collect import BOX, inside
from shapes import ROOT, load

Z, SIZE, BIG = 14, 512, 2048
FIRST, LAST = 14610, 20787  # 1 January 2010 and 30 November 2026, in days from 1970
WIDE = {"motorway": 11, "trunk": 10, "primary": 9, "secondary": 7, "tertiary": 6, "street": 4, "service": 2, "path": 1, "rail": 2, "stream": 2, "runway": 14}
ORDER = ["residential", "commercial", "industrial", "retail", "military", "railway", "construction", "aeroway", "school", "green", "wood", "sand",
         "pitch", "parking", "water", "stream", "building", "path", "service", "rail", "runway", "street", "tertiary", "secondary", "primary", "trunk", "motorway"]


def paint(rows, day, seed):
    r = random.Random(seed)
    ground = tuple(r.randrange(205, 250) for _ in range(3))
    color = {k: tuple(r.randrange(90, 256) for _ in range(3)) for k in ORDER}
    for k in ("residential", "commercial", "industrial", "retail", "military", "railway", "construction"):
        color[k] = tuple(max(0, min(255, g + r.randrange(-14, 15))) for g in ground)
    factor, skip = r.uniform(.7, 1.4), {k for k in ("path", "service", "parking", "stream") if r.random() < .3}
    im = Image.new("RGB", (BIG, BIG), ground)
    d = ImageDraw.Draw(im)
    for k in ORDER:
        for t0, t1, c, area, rings in rows:
            if c != k or k in skip or not t0 <= day < t1:
                continue
            p = [[(a * BIG, b * BIG) for a, b in ring] for ring in rings]
            if area:
                d.polygon(p[0], fill=color[k])
                for hole in p[1:]:
                    d.polygon(hole, fill=ground)
            else:
                d.line(p[0], fill=color[k], width=max(1, round(WIDE[k] * factor * BIG / SIZE)), joint="curve")
    f = io.BytesIO()
    im.resize((SIZE, SIZE), Image.LANCZOS).save(f, "JPEG", quality=r.randrange(35, 75))
    return f.getvalue()


def make(job):
    city, x, y, day, seed, file = job
    rows = load(city, Z, x, y)
    if sum(t0 <= day < t1 for t0, t1, *_ in rows) < 100:
        return None  # almost empty: sea, or not mapped yet
    file.write_bytes(paint(rows, day, seed))
    return {"file": file.name, "city": city, "z": Z, "x": x, "y": y, "day": day}


if __name__ == "__main__":
    name = sys.argv[1]
    want, r = {"tune": (20, random.Random(71)), "test": (100, random.Random(72)), "test2": (100, random.Random(73))}[name]
    out = ROOT / "data" / "tiles" / f"clean_{name}"
    out.mkdir(parents=True, exist_ok=True)
    jobs = []
    for i in range(want * 14):
        city = ("la", "mumbai")[i % 2]
        xs, ys = inside(city, Z)
        x, y = r.choice(xs), r.choice(ys)
        if (x + y) % 3 == 0 and name != "tune" or (x + y) % 3 and name == "tune":
            continue  # no place is in both sets
        jobs.append((city, x, y, r.randrange(FIRST, LAST + 1), r.random(), out / f"{i:04}.jpg"))
    with ProcessPoolExecutor(6) as pool:
        done = [t for t in pool.map(make, jobs) if t]
    half = want // 2
    keep = [t for c in BOX for t in [t for t in done if t["city"] == c][:half]]
    for t in done:
        if t not in keep:
            (out / t["file"]).unlink()
    (out / "truth.json").write_text(json.dumps(keep, indent=1))
    print(len(keep), "pictures", {c: sum(t["city"] == c for t in keep) for c in BOX})
