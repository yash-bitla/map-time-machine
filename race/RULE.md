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

## Chosen settings

Chosen on the tuning views on 2026-12-29, before the test views ran (`chosen.json`):

- `one`: zoom 16 in both cities (fewest bytes and least time).
- `periods`: zoom 15 with many periods (budget 8, see `rivals.py`) (fewest bytes and least time that we tried, inside the storage limit).
- DuckDB: 512 rows in a row group for Mumbai, 1,024 for Los Angeles. There, 2,048 was 3% faster but needed 21% more bytes.

All readers in the race ask Chrome not to use its cache (`no-store`). Without it, Chrome lets requests for the same file wait for each other. This change makes ours and the tiles faster. It came after the first tuning run.

## Help for the rivals

- Tiles have only one zoom level and no margin around each tile, which makes them smaller than usual.
- Tiles are clipped to the city, so the files do not hold far parts of long borders and sea routes. (Added before any result, because tippecanoe was too slow without it.)
- The list of periods costs a rival no bytes.
- DuckDB starts before the clock starts.

## Reported, but not part of the rule

- Tiles round coordinates and ours does not. So we also report our format with coordinates rounded to the grid of the chosen tiles.
- PMTiles uses gzip and we use ZSTD. So we also report the size of the same tiles with ZSTD.

## Result, 2026-12-29: not won

| Rival | Our bytes / rival bytes (limit 0.67) | Our time against the rival |
|---|---|---|
| PMTiles `one` | 0.56, pass | 649 against 459 ms, fail |
| PMTiles `periods` | 1.93, **fail** | 649 against 231 ms, **fail** |
| DuckDB-WASM | 0.07, pass | 649 against 2,974 ms, pass |

Correct: ours and DuckDB 48 of 48 in Chrome. Tiles miss 2 invisible things of 459,393. Our format on the grid of the tiles: 1.45 times the bytes of `periods`. ZSTD in place of gzip would make the tiles 2% smaller. The script is `verdict.py`.
