# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest", "pyarrow", "numpy"]
# ///
"""Usage: uv run stage1/test_pqcost.py"""
import sys

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import pytest

import pqcost
from pqcost import FILTER, OUTPUT, File, cost


def make(n=20000, group=5000, page=200):
    r = np.random.default_rng(1)
    x, y = np.sort(r.random(n)), r.random(n)
    t0 = r.integers(0, 1000, n)
    cols = dict(xmin=x, ymin=y, xmax=x + .001, ymax=y + .001, t0=t0, t1=t0 + r.integers(1, 500, n))
    tab = pa.table({"osm_type": pa.array(["way"] * n), "osm_id": np.arange(n),
                    "tags": pa.array([f'{{"a":"{i % 300}"}}' for i in range(n)]),
                    "geom": pa.array([r.bytes(21) for _ in range(n)]), **cols})
    s = pa.BufferOutputStream()
    pq.write_table(tab, s, compression="zstd", write_page_index=True, max_rows_per_page=page,
                   write_batch_size=page, row_group_size=group, data_page_version="2.0")
    return tab, s.getvalue().to_pybytes(), cols


Q = dict(box=[.3, .3, .32, .5], t=600)


def test_parser_agrees_with_pyarrow():
    _, buf, cols = make()
    f, m = File(buf, cols), pq.read_metadata(pa.BufferReader(buf))
    assert len(f.groups) == m.num_row_groups == 4
    for g in range(4):
        for i in range(m.num_columns):
            c = m.row_group(g).column(i)
            mine = f.groups[g][2][c.path_in_schema]
            assert mine["size"] == c.total_compressed_size
            first, size = f.page_table(g, c.path_in_schema)
            assert size.sum() + mine["dict"] == mine["size"]  # every byte is in some page
            assert first[0] == 0 and (np.diff(first) <= 200).all()


@pytest.mark.parametrize("bbox", [True, False])
def test_rows_equal_a_full_scan(bbox):
    _, buf, c = make()
    _, rows = cost(File(buf, c), Q, bbox)
    x0, y0, x1, y1 = Q["box"]
    want = np.flatnonzero((c["xmin"] <= x1) & (c["xmax"] >= x0) & (c["ymin"] <= y1)
                          & (c["ymax"] >= y0) & (c["t0"] <= Q["t"]) & (c["t1"] > Q["t"]))
    assert len(want) and (rows == want).all()


def test_32_bit_columns_are_compared_without_rounding_the_view():
    v = np.array([72.8], "f4")
    edge = float(v[0]) - 1e-6  # the thing starts just after the view ends
    ok = dict((c, f) for c, _, f in pqcost.tests(dict(box=[0, 0, edge, 0], t=0)))["xmin"]
    assert not ok(v)[0]


def test_pages_beat_chunks_and_nothing_costs_only_the_footer():
    _, buf, c = make()
    f = File(buf, c)
    some, _ = cost(f, Q)
    chunks = f.groups[1][2]
    assert some["index"] > 0 and some["data"] < sum(chunks[k]["size"] for k in FILTER + OUTPUT)
    none, rows = cost(f, dict(box=[5, 5, 6, 6], t=600))
    assert none == dict(footer=f.footer, index=0, data=0) and len(rows) == 0


def test_the_counted_groups_are_enough_to_answer():
    """Blank every row group that the reader skips. The answer must still be readable."""
    tab, buf, c = make()
    f = File(buf, c)
    _, rows = cost(f, Q)
    used = {int(np.searchsorted(f.starts, r, "right") - 1) for r in rows}
    broken = bytearray(buf)
    for g, (_, _, chunks) in enumerate(f.groups):
        if g not in used:
            for ch in chunks.values():
                broken[ch["start"]:ch["start"] + ch["size"]] = b"\0" * ch["size"]
    got = pq.ParquetFile(pa.BufferReader(bytes(broken))).read_row_groups(sorted(used))
    ids = got["osm_id"].to_pylist()
    assert set(rows.tolist()) <= set(ids) and len(used) < len(f.groups)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
