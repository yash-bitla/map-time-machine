# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow", "pytest"]
# ///
"""Run: uv run stage1/test_clean.py"""
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
import clean

COLS = "osm_type, osm_id, version, minor_version, contribution_type, edit_timestamp, valid_to_timestamp, tags, geom_type, geom, bbox"


def states(rows):
    con = clean.connect()
    vals = ",".join(
        f"('way',{i},{v},{m},{'NULL' if c is None else repr(c)},TIMESTAMPTZ '{a}-06-01 00:00+00',"
        f"TIMESTAMPTZ '{b}-06-01 00:00+00',MAP {tags},'Point','{g}'::BLOB,"
        "{'xmin':0.0,'ymin':0.0,'xmax':1.0,'ymax':1.0})"
        for i, v, m, c, a, b, tags, g in rows)
    con.execute(f"CREATE TABLE src AS SELECT * FROM (VALUES {vals}) t({COLS})")
    return con.sql(f"""SELECT osm_id, year(make_timestamp(t0)), year(make_timestamp(t1)), tags, geom::VARCHAR
                       FROM ({clean.STATES}) ORDER BY 1, 2""").fetchall()


CAFE, BANK = "{'shop':'cafe'}", "{'shop':'bank'}"


def test_street_story():
    got = states([
        (1, 1, 0, "CREATION", 2010, 2015, CAFE, "a"),
        (1, 2, 0, "TAG", 2015, 2020, BANK, "a"),
        (1, 2, 1, "GEOMETRY", 2020, 2222, BANK, "b"),
        (2, 1, 0, "CREATION", 2012, 2018, "{'natural':'tree'}", "t"),
        (2, 2, 0, "DELETION", 2018, 2222, "{'natural':'tree'}", "t"),
    ])
    assert [r[:3] for r in got] == [(1, 2010, 2015), (1, 2015, 2020), (1, 2020, 2222), (2, 2012, 2018)]
    assert got[1][3] == '{"shop":"bank"}' and got[2][4] == "b"


def test_repeat_from_box_edge_counts_once():
    row = (1, 1, 0, "CREATION", 2010, 2222, CAFE, "a")
    assert len(states([row, row])) == 1


def test_unchanged_versions_join():
    got = states([(1, 1, 0, "CREATION", 2010, 2012, CAFE, "a"), (1, 2, 0, None, 2012, 2222, CAFE, "a")])
    assert [r[:3] for r in got] == [(1, 2010, 2222)]


def test_deleted_then_restored_stays_two_states():
    got = states([(1, 1, 0, "CREATION", 2010, 2012, CAFE, "a"), (1, 2, 0, "DELETION", 2012, 2014, CAFE, "a"),
                  (1, 3, 0, "CREATION", 2014, 2222, CAFE, "a")])
    assert [r[:3] for r in got] == [(1, 2010, 2012), (1, 2014, 2222)]


def test_late_end_is_cut_at_next_start():
    got = states([(1, 1, 0, "CREATION", 2010, 2016, CAFE, "a"), (1, 2, 0, "TAG", 2015, 2222, BANK, "a")])
    assert [r[:3] for r in got] == [(1, 2010, 2015), (1, 2015, 2222)]


def test_untagged_removed():
    got = states([(1, 1, 0, "CREATION", 2010, 2222, "{}::MAP(VARCHAR,VARCHAR)", "a"),
                  (2, 1, 0, "CREATION", 2010, 2222, CAFE, "a")])
    assert [r[0] for r in got] == [2]


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
