# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "duckdb", "pyarrow", "shapely", "zstandard"]
# ///
"""Does the format and its builder work for much more data than one city? The rule and the check.

Usage: uv run forge/scale.py 1       (also 4 and 20: Los Angeles copied side by side, see copies.py)

The copies are NOT real data. They test memory, time, correct answers and the depth of the index.
They say nothing about the bytes of a real country, which has more empty land and other habits of mapping.
20 copies have 116 million states. The India box has 19 times the edits of Los Angeles
(118,365,207 against 6,112,383, counted with the ohsome API on 2026-12-28).

RULE, written before the new builder had any result. GO needs all five:
  1. Same quality: for 1 copy, the median bytes per test view and the stored bytes are at most
     2% above the file of dig/ours.py.
  2. Bounded memory: at 20 copies, the peak memory of all processes together is at most 8 GB.
  3. Time grows in step with the data: seconds per state at 20 copies are at most 1.5 times those at 1 copy.
  4. The cost of a view does not follow the size of the file: at 20 copies, the median bytes per view
     are at most 1.1 times, and the median index bytes at most 1.5 times, those at 1 copy.
  5. Every answer equals a scan of the source tables.

FIRST RUN, 2026-12-28: NO-GO. At 20 copies: memory 8.68 GB (limit 8), bytes per view x 1.716 (limit 1.1),
index x 1.515 (limit 1.5). Time x 1.17 and all answers correct. Causes: the sort step and old workers kept
memory (fixed in build.py), and the copies lay too near each other (fixed in copies.py). The rule did not change.
SECOND RUN, 2026-12-28: GO. At 20 copies: memory 6.81 GB, time x 1.21, bytes per view x 0.968, index x 1.106,
120 of 120 answers correct. At 1 copy: bytes per view x 0.9956 and stored bytes x 1.0022 of the file of dig/ours.py.
"""
import ctypes
import json
import mmap
import pathlib
import statistics as st
import subprocess
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import duckdb

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dig"))
import mtm
from copies import STEP

DATA = ROOT / "data"
libc = ctypes.CDLL(None)


def footprint(pid):
    """Memory that macOS charges to one process, in bytes. Pages of files that are only mapped do not count."""
    buf = (ctypes.c_uint64 * 64)()
    return buf[2 + 7] if libc.proc_pid_rusage(pid, 0, ctypes.byref(buf)) == 0 else 0


def watched(cmd):
    """Run a command. Returns its seconds and the peak memory of it and all its children together."""
    p, peak, t = subprocess.Popen(cmd), 0, time.time()
    while p.poll() is None:
        kids = {}
        for line in subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.splitlines():
            a, b = map(int, line.split())
            kids.setdefault(b, []).append(a)
        todo, total = [p.pid], 0
        while todo:
            x = todo.pop()
            total += footprint(x)
            todo += kids.get(x, [])
        peak = max(peak, total)
        time.sleep(.25)
    assert p.returncode == 0
    return time.time() - t, peak


def truth(files, box, t):
    x0, y0, x1, y1 = box
    return sorted((w, i, tags.encode(), bytes(g)) for w, i, tags, g in duckdb.connect().execute(f"""
        SELECT (osm_type = 'way')::INT, osm_id, tags, geom FROM read_parquet({[str(f) for f in files]})
        WHERE xmin <= {x1!r}::DOUBLE AND xmax >= {x0!r}::DOUBLE AND ymin <= {y1!r}::DOUBLE AND ymax >= {y0!r}::DOUBLE
        AND t0 <= {t} AND t1 > {t}""").fetchall())


def main(n):
    files, out = [DATA / "scale" / f"copy_{k:02}.parquet" for k in range(n)], DATA / "scale" / f"la_{n}.mtm"
    secs, peak = watched([sys.executable, str(ROOT / "forge" / "build.py"), str(out), *map(str, files)])
    tests = [v for v in json.loads((DATA / "la" / "views.json").read_text()) if v["set"] == "test"]
    views = []
    for i, v in enumerate(tests):
        dx = STEP * (i * 7 % n)
        views.append((v["box"][0] + dx, v["box"][1], v["box"][2] + dx, v["box"][3]))
    with ThreadPoolExecutor(4) as pool:
        want = list(pool.map(lambda q: truth(files, q[0], q[1]["t"]), zip(views, tests)))
    res, wrong, sums = [], 0, []
    with open(out, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
        reader = mtm.Reader(lambda a, k: m[a:a + k])
        for box, v, w in zip(views, tests, want):
            rows, used = reader.view(box, v["t"] // 10**6)
            wrong += sorted(rows) != w
            res.append(used)
            sums.append(dict(box=box, t=v["t"], sums=sorted(
                zlib.crc32(g, zlib.crc32(s, zlib.crc32(f"{'way' if way else 'node'} {i} ".encode()))) for way, i, s, g in w)))
    (DATA / "scale" / f"truth_{n}.json").write_text(json.dumps(sums))
    states = duckdb.sql(f"SELECT count(*) FROM read_parquet({[str(f) for f in files]})").fetchall()[0][0]
    now = dict(copies=n, states=states, seconds=round(secs, 1), peak_gb=round(peak / 1e9, 2), stored=out.stat().st_size,
               total=st.median(r["index"] + r["data"] for r in res), index=st.median(r["index"] for r in res),
               requests=st.median(r["requests"] for r in res), wrong=wrong, views=len(res))
    (DATA / "scale" / f"result_{n}.json").write_text(json.dumps(now))
    print(now)
    one = DATA / "scale" / "result_1.json"
    if n == 1:
        old = json.loads((DATA / "la" / "test_ours.json").read_text())
        a, b = now["total"] / st.median(r["total"] for r in old["results"]), now["stored"] / old["stored"]
        print("pass" if max(a, b) <= 1.02 else "FAIL", f" 1 same quality: bytes per view x {a:.4f}, stored x {b:.4f}")
    elif one.exists():
        one = json.loads(one.read_text())
        speed = now["seconds"] / now["states"] / (one["seconds"] / one["states"])
        a, b = now["total"] / one["total"], now["index"] / one["index"]
        note = "" if n == 20 else "   (the rule is for 20 copies)"
        print("pass" if now["peak_gb"] <= 8 else "FAIL", f" 2 memory {now['peak_gb']} GB{note}")
        print("pass" if speed <= 1.5 else "FAIL", f" 3 seconds per state x {speed:.2f}{note}")
        print("pass" if a <= 1.1 and b <= 1.5 else "FAIL", f" 4 bytes per view x {a:.3f}, index x {b:.3f}{note}")
    print("pass" if not wrong else "FAIL", f" 5 {len(res) - wrong} of {len(res)} answers correct")


if __name__ == "__main__":
    main(int(sys.argv[1]))
