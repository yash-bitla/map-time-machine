# Results in detail

[Back to the README](../README.md)

The [blog post](https://yashbitla.com/blog/map-time-machine/) tells the same story in plain words. This page has all the numbers.

**Short version:** this format beats GeoParquet and DuckDB-WASM. Against ordinary map tiles with one file for each period it is a little faster and exact, but it needs about 11% more bytes, so it did not win by my own rule. See [the race](#the-race-against-ordinary-map-tiles-and-duckdb). The GeoParquet, scale and load time sections are about format 1. The map page uses format 2.

## Against GeoParquet

I first compared the file format with GeoParquet, a common file format for map data. The test asks for the same 240 places and dates in Mumbai and Los Angeles. An empty cache is assumed, and every byte counts: header, index and data.

**The median download is 45% of the best GeoParquet layout that I found** (95% bootstrap range: 43% to 48%). The download is smaller in all 240 views.

| Median KB per view | Mumbai | Los Angeles |
|---|---:|---:|
| GeoParquet, one sorted copy | 258.6 | 626.1 |
| GeoParquet, one file set per period (best) | 125.8 | 306.9 |
| **This format** | **48.5** | **138.0** |
| Only the things on the map, with no index | 31.3 | 81.9 |

The costs and limits of this result:

- **More storage.** The files are 2.1 times (Mumbai, 228 MB) and 2.3 times (Los Angeles, 1,812 MB) the size of one sorted GeoParquet copy.
- **Part of the gain is a smaller index.** If the index is already in the cache, the median is 55%, not 45%.
- **The gain is smaller in busy places on late dates.** In the weakest group, busy parts of Los Angeles on late dates, the median is 57%.
- **The GeoParquet numbers come from an ideal reader.** It counts the bytes of the pages it needs in real files. No GeoParquet client ran, and I did not measure GeoParquet load time.

## The race: against ordinary map tiles and DuckDB

GeoParquet is not the only choice. So I also raced this format against two ready-made ways to do the same job in a browser. I wrote the rule before I built a rival, and I chose all settings on separate tuning views.

**Format 1 lost.** Ordinary map tiles in [PMTiles](https://docs.protomaps.com/pmtiles/), with one file for each period, needed about half its bytes and a third of its time ([rule and result](../race/RULE.md)). So I built format 2 and raced again on 240 new test views ([rule and result](../stage3/RULE.md)):

| Median per view | Download, Mumbai | Download, Los Angeles | Load time in Chrome | Coordinates |
|---|---:|---:|---:|---|
| **Format 2** | 57 KB | 121 KB | **212 ms** | exact |
| **PMTiles, one file for each period** | **47 KB** | **84 KB** | 226 ms | rounded to about 0.6 m |
| PMTiles, all history in one file | 245 KB | 415 KB | 489 ms | rounded to about 0.6 m |
| Format 1 | 97 KB | 185 KB | 731 ms | exact |
| DuckDB-WASM on GeoParquet | 1,897 KB | 5,449 KB | 2,998 ms | exact |

**By my rule, format 2 did not win either.** The rule asks for at most 2/3 of the bytes of each rival, and against the period tiles it needs 1.11 times the bytes (median ratio). It is a little faster than them, in 33 of 48 views, and it gives back each shape bit for bit.

- **What made format 2 smaller:** OSM coordinates are whole numbers, so each point is stored as a small step from the point before. Each place has fixed cells and its own list of periods, so the index does not repeat boxes. It needs 0.57 of the bytes of format 1.
- **The time depends on one condition.** Each page has a short list from the start: the periods for the tiles, and the top of the index for format 2. The bytes of both lists count. Without its list, format 2 needs 284 ms and is slower than the period tiles.
- **Exact coordinates cost bytes.** In a sample of Los Angeles, the shapes need about 30 bytes for each thing and hardly compress.
- **Storage.** Format 2 uses 240 MB (Mumbai) and 1,525 MB (Los Angeles). The period tiles use 249 and 2,125 MB.

Downloads use all 240 test views. DuckDB and all load times use 48 of them, on a local server that simulates 4G (60 ms per request, 20 Mbit/s). The time to load the DuckDB program (34 MB before compression) does not count.

## Scale

A second builder works on one small part of the map at a time, so the data does not have to fit in memory. I tested it on Los Angeles copied up to 20 times, side by side. **The copies are not real data.** They test memory, time and correct answers. They do not show the size of a real country.

| | 1 copy | 4 copies | 20 copies |
|---|---:|---:|---:|
| States (one version of one thing) | 5.8 million | 23.3 million | 116.4 million |
| File size | 1.8 GB | 7.3 GB | 36.2 GB |
| Median download per view | 137 KB | 135 KB | 133 KB |
| Median index download per view | 14.0 KB | 15.0 KB | 15.5 KB |
| Peak memory of the build | 3.6 GB | 5.0 GB | 6.8 GB |
| Build time (M3 Pro, 8 workers) | 63 s | 262 s | 25 min |
| Correct answers | 120 of 120 | 120 of 120 | 120 of 120 |

**The file grows 20 times, and the download per view stays the same.** The first run failed my rule: the builder used too much memory, and I had placed the copies too near each other. The rule, the failed run and the fixes are in [`stage2/scale.py`](../stage2/scale.py).

## Load time

Load time depends on round trips more than on bytes. So the browser reader also downloads small gaps (up to 4 KB) between nearby pieces. That needs more bytes but fewer requests:

| Mumbai, median per view | Exact pieces | With gaps joined |
|---|---:|---:|
| Download | 49 KB | 80 KB |
| Requests | 53 | 28 |
| Load time in a browser | 975 ms | 654 ms |

The download and request rows use the 120 Mumbai test views. The load times use 24 of them, on a local server that simulates 4G (60 ms per request, 20 Mbit/s). They do not include the time to connect. On the [live page](https://yashbitla.com/map-time-machine/) it is slower: about 2 seconds for a typical view with format 2, measured from one computer (20 views in each city, 30 December 2026). One request took about 0.4 seconds there, not 0.06. So the page has the start of each map file from the beginning ([`web/lists.js`](../web/lists.js)). In 28 pairs of views on the live host, this saved about half a second (median). The 45% result above is for exact pieces, without joined gaps.

## Correctness

- All 240 benchmark answers equal a full scan of the source table.
- The JavaScript reader gives the exact answer on all 540 views, for both formats (300 of the first benchmark and 240 of the second race).
- The map page draws the same five test maps from format 1 and format 2, pixel for pixel.
- On 10 dates, 3,395 of 3,396 things agree with the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API), which is separate software. The one difference is a closed way that covers the view. My data treats it as an area, but its outline does not touch the view.

## How I tested it

I wrote each rule and committed it before the result existed.

1. **Limit check:** is there enough to save, even with a perfect layout?
2. **Opponents first:** I tuned the GeoParquet layouts before I built my own format. The stop rule is in [`stage1/views.py`](../stage1/views.py).
3. **Go or no-go:** the format needed at most half the bytes of the best GeoParquet, no group worse, at most 3 times the storage, and every answer correct. The rule is in [`stage1/final.py`](../stage1/final.py).

I tuned all layouts on 60 separate views. The 240 test views cover quiet and busy areas, and early, middle and late dates.

## Closest existing work

I did a quick search on 28 December 2026. It was not a full review.

- [ohsome-planet](https://github.com/GIScience/ohsome-planet) converts OpenStreetMap history to GeoParquet.
- [OSM Undelete](https://github.com/iandees/undelete) shows recent changes in the browser with DuckDB-WASM and GeoParquet.
- [PMTiles](https://docs.protomaps.com/pmtiles/) stores map tiles in one static file. [powermap-tiles](https://github.com/kreed/powermap-tiles/pull/25) uses it for the history of power lines, with a start and an end date on each thing. The race above includes this method.
