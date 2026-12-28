# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "numpy", "shapely", "zstandard"]
# ///
"""Usage: uv run stage1/test_mtm.py"""
import sys

import numpy as np
import pytest
import shapely
import zstandard

import mtm

C = zstandard.ZstdCompressor(level=3)
A, B = mtm.FIRST, mtm.FIRST + 100


def piece(rows, d0=A, d1=B):
    """rows: (id, start day, end day, x)"""
    i, s, e, x = zip(*rows)
    g = [shapely.to_wkb(shapely.Point(v, v)) for v in x]
    return mtm.encode_piece(np.ones(len(i)), np.array(i), np.array(s) * mtm.DAY, np.array(e) * mtm.DAY,
                            [b'{"id":"%d"}' % k for k in i], g, d0, d1, C)


def ids(buf, day, d0=A, d1=B):
    return mtm.decode_piece(buf, d0, d1, day * mtm.DAY)[1].tolist()


def test_cafe_becomes_a_bank():
    p = piece([(7, A - 5, A + 10, 0), (7, A + 10, 10**5, 1), (9, A - 5, A + 20, 2), (3, A - 9, 10**5, 3)])
    way, i, tags, geoms = mtm.decode_piece(p, A, B, (A + 10) * mtm.DAY)
    got = {k: (t, g) for k, t, g in zip(i.tolist(), tags, geoms)}
    assert got[7] == (b'{"id":"7"}', shapely.to_wkb(shapely.Point(1, 1)))  # the new version, from its first second
    assert sorted(got) == [3, 7, 9]
    assert sorted(ids(p, A + 20)) == [3, 7]  # gone from its last second


def test_large_and_negative_steps_between_ids():
    p = piece([(13_000_000_000, A, B, 0), (1, A, B, 0), (2**40, A, B, 0)])
    assert ids(p, A) == [13_000_000_000, 1, 2**40]


def small_file(n=3000, fan=5):
    """Many one-place pieces with two periods, so that every piece edge is tested."""
    r = np.random.default_rng(2)
    x = np.sort(r.random(n)) + 72
    s = r.integers(A, B - 1, n)
    rows = [(k, s[k], s[k] + r.integers(1, 60), x[k]) for k in range(n)]
    blobs, cols = [], {k: [] for k in ("x0", "y0", "x1", "y1", "d0", "d1", "len")}
    for a in range(0, n, 50):
        for d0, d1 in ((A, A + 50), (A + 50, B + 100)):
            part = [v for v in rows[a:a + 50] if v[1] < d1 and v[2] > d0]
            if part:
                blobs.append(piece(part, d0, d1))
                lo, hi = min(v[3] for v in part), max(v[3] for v in part)
                for k, v in zip(cols, (lo, lo, hi, hi, d0, d1, len(blobs[-1]))):
                    cols[k].append(v)
    p = {k: np.array(v) for k, v in cols.items()}
    o = mtm.tree_order(p, fan, .01, .01)
    assert sorted(o) == list(range(len(blobs)))
    return rows, mtm.index({k: v[o] for k, v in p.items()}, fan, C) + b"".join(blobs[j] for j in o)


def test_boxes_only_grow_when_they_are_rounded():
    r = np.random.default_rng(4)
    for _ in range(300):
        u, v = np.sort(r.random(2) * 10.0 ** r.integers(-9, 3))
        lo = u + (v - u) * r.random(50)
        hi = lo + (v - lo) * r.random(50)
        lo[0], hi[0], hi[1] = u, v, lo[1]
        a, b = mtm.grid(lo, hi, u, v)
        assert (mtm.ungrid(a, u, v) <= lo).all() and (mtm.ungrid(b, u, v) >= hi).all()


@pytest.mark.parametrize("fan", [2, 3, 5, 64, 500])  # from seven levels to one
def test_reader_equals_a_full_scan_and_counts_all_bytes(fan):
    rows, data = small_file(fan=fan)
    r, seen = np.random.default_rng(3), []

    def fetch(a, n):
        seen.append(n)
        assert n > 0 and a + n <= len(data)
        return data[a:a + n]
    reader = mtm.Reader(fetch)
    for k in range(200):
        # Half of the views start or end exactly on a thing, and on the day where the period changes.
        x = rows[r.integers(len(rows))][3] if k % 2 else 72 + r.random()
        day = A + 50 if k % 5 == 0 else int(r.integers(A, B))
        seen.clear()
        got, used = reader.view((x, x, x + .02, x + .02), day * mtm.DAY)
        want = [v[0] for v in rows if v[1] <= day < v[2] and x <= v[3] <= x + .02]
        assert sorted(g[1] for g in got) == want
        assert used["index"] + used["data"] == sum(seen) and used["data"] < len(data) / 5


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
