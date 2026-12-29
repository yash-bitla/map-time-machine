# The race: rule

Written on 2026-12-29, before any rival was built.

**Question:** a developer wants a map with a date slider from static files. Is our format better than the two ready-made ways?

## Rivals

1. **PMTiles**: vector tiles made with tippecanoe. Each thing has its start and end date as attributes, like [powermap-tiles](https://github.com/kreed/powermap-tiles/pull/25). The page loads the tiles of the view and hides what is not true on the date. Two versions:
   - `one`: all history in one file
   - `periods`: one file for each period, with copies of the things that are true in more than one period (the photo idea, inside PMTiles)
2. **DuckDB-WASM**: SQL in the browser on GeoParquet files, one file for each period, sorted by place.

The settings of each rival (zoom, number of periods, row group size) are chosen for each city on the 60 tuning views only. A rival can store at most 3 times the slim GeoParquet, the same limit as ours. Our file and reader stay as they are (`test.mtm`, gap 4096).

## We win only if all three are true

1. **Bytes.** The median of our bytes / rival bytes is at most 2/3, for each rival. PMTiles: all 240 test views. DuckDB: the 48 timed views. All bytes count, with headers and indexes, and an empty cache.
2. **Time.** Our median load time is lower than that of each rival. 48 test views (4 from each of the 12 groups) in real Chrome, on a local server with 60 ms per request and 20 Mbit/s. A load ends when all things of the view are decoded and filtered. Drawing does not count. Loading the DuckDB program does not count, but we report its size.
3. **Correct.** Every reader finds the things that the source table gives.

If we lose a point, the README says so.

## Help for the rivals

- Tiles have only one zoom level and no margin around each tile, which makes them smaller than usual.
- The list of periods costs a rival no bytes.
- DuckDB starts before the clock starts.

## Reported, but not part of the rule

- Tiles round coordinates and ours does not. So we also report our format with coordinates rounded to the grid of the chosen tiles.
- PMTiles uses gzip and we use ZSTD. So we also report the size of the same tiles with ZSTD.
