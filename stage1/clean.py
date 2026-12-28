# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Turn the fetched boxes into one table of states.

Usage: uv run stage1/clean.py mumbai
A state is one thing with one set of tags and one shape, true from t0 until t1.
Both formats in the benchmark are built from this table.
"""
import pathlib
import sys

import duckdb

ROOT = pathlib.Path(__file__).resolve().parent.parent

STATES = """
WITH raw AS (
  -- The same version arrives twice when a thing crosses a box edge.
  SELECT DISTINCT ON (osm_type, osm_id, version, minor_version)
    osm_type, osm_id, version, minor_version, contribution_type,
    epoch_us(edit_timestamp) t0, epoch_us(valid_to_timestamp) t1,
    CAST(to_json(map_from_entries(list_sort(map_entries(tags)))) AS VARCHAR) tags,
    cardinality(tags) n_tags, geom_type, geom::BLOB geom,
    bbox.xmin xmin, bbox.ymin ymin, bbox.xmax xmax, bbox.ymax ymax
  FROM src
), alive AS (
  -- A DELETION row keeps the old shape and an end date in 2222, so it must go.
  -- Untagged things are not drawn. Rows with no length are never visible.
  SELECT * FROM (
    -- In a few source rows the end is some seconds after the next start. End them at the next start.
    SELECT * REPLACE (least(t1, coalesce(lead(t0) OVER (PARTITION BY osm_type, osm_id
      ORDER BY t0, version, minor_version), t1)) AS t1) FROM raw)
  WHERE contribution_type IS DISTINCT FROM 'DELETION' AND n_tags > 0
    AND t0 < t1 AND geom IS NOT NULL
), marked AS (
  SELECT *, coalesce(tags = lag(tags) OVER w AND geom = lag(geom) OVER w
                     AND t0 = lag(t1) OVER w, false) same
  FROM alive WINDOW w AS (PARTITION BY osm_type, osm_id ORDER BY t0, version, minor_version)
), grouped AS (
  SELECT *, sum((NOT same)::INT) OVER (PARTITION BY osm_type, osm_id
                                       ORDER BY t0, version, minor_version) run
  FROM marked
)
-- Join neighbour rows whose tags and shape did not change.
SELECT osm_type, osm_id, min(t0) t0, max(t1) t1, any_value(tags) tags,
  any_value(geom_type) geom_type, any_value(geom) geom,
  any_value(xmin) xmin, any_value(ymin) ymin, any_value(xmax) xmax, any_value(ymax) ymax
FROM grouped GROUP BY osm_type, osm_id, run
"""


def connect():
    con = duckdb.connect()
    con.execute("SET memory_limit='8GB'; SET TimeZone='UTC'")
    return con


def main(city):
    con, d = connect(), ROOT / "data" / city
    con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{d}/cells/*.parquet')")
    con.execute(f"CREATE TABLE states AS {STATES}")
    con.execute(f"""COPY (SELECT * FROM states ORDER BY osm_type, osm_id, t0)
                    TO '{d}/states.parquet' (FORMAT parquet, COMPRESSION zstd)""")
    one = lambda q: con.sql(q).fetchall()[0]
    print("fetched rows", one("SELECT count(*) FROM src")[0])
    print("states, things", *one("SELECT count(*), count(DISTINCT (osm_type, osm_id)) FROM states"))
    print("overlapping states (must be 0)", one("""SELECT count(*) FROM (
        SELECT t0 < lag(t1) OVER (PARTITION BY osm_type, osm_id ORDER BY t0) o FROM states)
        WHERE o""")[0])
    for y in range(2008, 2027, 3):
        n = one(f"""SELECT count(*) FROM states WHERE t0 <= epoch_us(TIMESTAMP '{y}-01-01')
                    AND t1 > epoch_us(TIMESTAMP '{y}-01-01')""")[0]
        print(f"alive on {y}-01-01: {n}")


if __name__ == "__main__":
    main(sys.argv[1])
