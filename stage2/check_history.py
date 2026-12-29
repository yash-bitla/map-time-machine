# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "numpy", "pyarrow"]
# ///
"""Compare the states from our history filter with the states from the ohsome API.

Usage: uv run stage2/check_history.py la data/history/la.parquet data/history/la_whole.txt

Go/no-go rule for the filter, written on 2026-12-29 before any result:
  1. Correct   Real parts of the history file with ways of Los Angeles and Mumbai, all needed nodes present.
               At least 99.5% of these ways must have exactly the same states as the API gave us
               (start, end, tags, shape to 1e-7 degrees). Each kind of difference must have an explanation.
  2. Restart   A run that is killed and started again must write the same bytes as a run without a stop.
  3. Speed     Without a network, the filter must read at least 25 MB/s of the compressed file.
               The connection gives 5 to 8 MB/s, so then the filter is never the slow part.
  4. Disk      The estimate for India, all files together, must be at most 150 GB (191 GB is free).
  5. Memory    The estimate for India must be at most 8 GB (the computer has 18).

Result on 2026-12-29: GO. All five points pass. Points 4 and 5 are estimates.
  1. First run: 99.624% of 17,039 ways (Los Angeles) and 99.547% of 19,439 ways (Mumbai). All differences had one
     cause: a new version of a node without a move gave the shape a later start. The API ignores such a version.
     After this correction: 100% of the ways, and 100% of 140,035 nodes with tags. The rule did not change.
  2. Same bytes after 4, 7 and 8 kills (stage2/check_restart.sh). Also over the network, with 2 kills.
  3. 224 MB/s on node blocks, 338 MB/s on way blocks.
  4. About 131 GB at the end: nodes 16 (4.1% of 16.3 billion versions, from 147 blocks), ways 33, tables 12,
     map file and its build files 70. The last three use the rates of Los Angeles, 19.4 times its edits.
  5. Filter about 3.3 GB: 1.8 for a mark on each node id, 1.5 for the rest. The builder used 6.8 for 116 million states.
  Not measured: how much the second step (edges) must read again for India. It stops at 2 GB and tells the number.

GO means: ask Yash for the full read. If one point fails, do not start the full read.
"""

import collections
import pathlib
import sys

import duckdb
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
START, END = 1191801600 * 10**6, 1796083200 * 10**6  # 2007-10-08 and 2026-12-01, the period that we asked from the API


def shape(b):
    """The type and the coordinates as whole numbers of 1e-7 degrees."""
    skip = {1: 5, 2: 9, 3: 13}[b[1]]
    return b[1], np.rint(np.frombuffer(b[skip:], "<f8") * 1e7).astype("i8").tobytes()


def load(con, table, thing="way"):
    out, raw = collections.defaultdict(list), {}
    for i, t0, t1, tags, geom in con.sql(f"""
            SELECT osm_id, greatest(t0, {START}), least(t1, {END}), tags, geom::BLOB FROM '{table}'
            WHERE osm_type = '{thing}' AND osm_id IN (SELECT id FROM ids) AND t1 > {START} AND t0 < {END}
            ORDER BY osm_id, t0""").fetchall():
        out[i].append((t0, t1, tags, shape(geom)))
        raw[i, t0] = geom
    return out, raw


def kind(a, b):
    """Why two lists of states differ, in a few words."""
    if not a or not b:
        return "only in the API table" if b else "only in our table"
    if len(a) != len(b):
        return f"{'more' if len(a) > len(b) else 'fewer'} states than the API"
    for n, name in enumerate(("start", "end", "tags", "shape")):
        if any(x[n] != y[n] for x, y in zip(a, b)):
            return name


def compare(con, city, ours, thing):
    a, ra = load(con, ours, thing)
    b, rb = load(con, ROOT / "data" / city / "states.parquet", thing)
    ids = sorted(a.keys() | b.keys())
    bad = {i: kind(a.get(i), b.get(i)) for i in ids if a.get(i) != b.get(i)}
    same = len(ids) - len(bad)
    both = ra.keys() & rb.keys()
    print(f"{city}: {len(ids)} {thing}s, {sum(map(len, a.values()))} states of ours, {sum(map(len, b.values()))} of the API")
    print(f"  {thing}s with exactly the same states: {same} ({100 * same / len(ids):.3f}%)")
    print(f"  shapes with the same bytes, among states with the same start: {sum(ra[k] == rb[k] for k in both)} of {len(both)}")
    for k, n in collections.Counter(bad.values()).most_common():
        print(f"  {n} {k}: {[i for i in bad if bad[i] == k][:5]}")


def main(city, ours, ids):
    con = duckdb.connect()
    con.execute(f"CREATE TABLE ids AS SELECT column0::BIGINT id FROM read_csv('{ids}', header=false)")
    compare(con, city, ours, "way")
    # Nodes with tags: all that are in our small file. One at the end of a block can miss versions.
    con.execute(f"CREATE OR REPLACE TABLE ids AS SELECT DISTINCT osm_id id FROM '{ours}' WHERE osm_type = 'node'")
    compare(con, city, ours, "node")


if __name__ == "__main__":
    main(*sys.argv[1:])
