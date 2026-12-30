# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Fetch the history of the areas that OSM stores as relations (lakes, parks, stadiums, ports). The source table has only ways.

Usage: uv run stage4/relations.py mumbai
Writes data/<city>/relations/*.parquet and data/<city>/relations.parquet. Same source and same rules as stage1/fetch.py: no user names, ids or changesets.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "stage1"))
import clean  # noqa: E402
import fetch  # noqa: E402

fetch.FILTER = ("type:relation and geometry:polygon and (building=* or landuse=* or natural=* or leisure=* or amenity=* "
                "or aeroway=* or waterway=* or man_made=*)")

if __name__ == "__main__":
    city = sys.argv[1]
    box, nx, ny = fetch.CITIES[city]
    out = ROOT / "data" / city / "relations"
    out.mkdir(parents=True, exist_ok=True)
    total = fetch.fetch("start", box, "features", fetch.START, out)
    total += fetch.fetch("all", box, "contributions", {"start": fetch.START, "end": fetch.END}, out)
    print(city, total, "rows", sum(f.stat().st_size for f in out.glob("*.parquet")) // 1000, "KB")
    con = clean.connect()
    con.execute(f"CREATE VIEW src AS SELECT * FROM read_parquet('{out}/*.parquet')")
    con.execute(f"COPY ({clean.STATES} ORDER BY osm_type, osm_id, t0) TO '{out}.parquet' (FORMAT parquet, COMPRESSION zstd)")
    print("states", con.execute(f"SELECT count(*), count(DISTINCT osm_id) FROM '{out}.parquet'").fetchone())
