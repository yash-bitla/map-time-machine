# Map Time Machine

Choose a place and a date, and see [OpenStreetMap](https://www.openstreetmap.org) as it looked on that day. The page reads small parts of one static file. There is no database server.

![Bandra Kurla Complex in Mumbai, as mapped on 1 January 2011 and on 30 November 2026](docs/mumbai-2011-2026.jpg)

*Bandra Kurla Complex, Mumbai. Left: the map on 1 January 2011. Right: 30 November 2026. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), history from [ohsome](https://ohsome.org/copyrights).*

> The slider shows when volunteers **mapped** a thing, not when it was built. It does not show how a city grew.

## Results

I compared the file format with GeoParquet, a common file format for map data. The test asks for the same 240 places and dates in Mumbai and Los Angeles. An empty cache is assumed, and every byte counts: header, index and data.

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

### Load time

Load time depends on round trips more than on bytes. So the browser reader also downloads small gaps (up to 4 KB) between nearby pieces. That needs more bytes but fewer requests:

| Mumbai, median per view | Exact pieces | With gaps joined |
|---|---:|---:|
| Download | 49 KB | 80 KB |
| Requests | 53 | 28 |
| Load time in a browser | 975 ms | 654 ms |

The download and request rows use the 120 Mumbai test views. The load times use 24 of them, on a local server that simulates 4G (60 ms per request, 20 Mbit/s). They do not include the time to connect. **I did not measure a real host or a real network.** The 45% result above is for exact pieces, without joined gaps.

### Correctness

- All 240 benchmark answers equal a full scan of the source table.
- The JavaScript reader gives the exact answer on all 300 views (240 test and 60 tuning).
- On 10 dates, 3,395 of 3,396 things agree with the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API), which is separate software. The one difference is a closed way that covers the view. My data treats it as an area, but its outline does not touch the view.

## How the format works

There are two simple ways to store the past:

- **Photos:** save the full map on many dates. One read is small, but the storage is large.
- **A diary:** save one map and every change after it. The storage is small, but one read can need years of changes.

This format mixes them. Suppose that a cafe became a bank in 2015. A piece for 2014 to 2016 stores what stayed the same in that period once, as a photo. It stores the cafe and the bank as diary rows, each with its start and end date. A reader needs only one period per place, and never the years before it.

**Each place gets its own photo dates.** The builder starts with the full city and all years. It splits a piece by place, size or time while the split lowers this cost:

```
estimated bytes × (chance that a view reads the piece + price of storage)
```

So a busy street gets many short periods, and a quiet field gets a few long ones.

One file has three parts:

| Part | Content |
|---|---|
| Header | 80 bytes: the box of all data and the size of each index level |
| Index | A small tree. Each node has up to 16 entries, grouped by place and time |
| Pieces | One place for one period: photo rows, then diary rows, compressed with ZSTD |

To show a view, the reader walks the tree from the top and keeps only the branches that match the box and the date. Then it fetches the matching pieces with HTTP range requests, which ask for only a part of a file. The exact layout is in [`stage1/mtm.py`](stage1/mtm.py).

## How I tested it

I wrote each rule and committed it before the result existed.

1. **Limit check:** is there enough to save, even with a perfect layout?
2. **Opponents first:** I tuned the GeoParquet layouts before I built my own format. The stop rule is in [`stage1/views.py`](stage1/views.py).
3. **Go or no-go:** the format needed at most half the bytes of the best GeoParquet, no group worse, at most 3 times the storage, and every answer correct. The rule is in [`stage1/final.py`](stage1/final.py).

I tuned all layouts on 60 separate views. The 240 test views cover quiet and busy areas, and early, middle and late dates.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Node (I used version 26). The map data is not in this repo, so build it first. Get a free key for the [ohsome API](https://docs.ohsome.org/ohsome-api/v2/) and save it in a file named `.env`:

```
OHSOME_API_KEY=your-key
```

Build the Mumbai map and start the page:

```bash
uv run stage1/fetch.py mumbai       # download the history (about 4 minutes)
uv run stage1/clean.py mumbai       # one table of states
uv run stage1/views.py mumbai       # the benchmark places and dates
uv run stage1/ours.py mumbai test   # build the file and check 120 views
node web/serve.mjs                  # then open http://localhost:8137
```

To simulate the 4G network: `RTT=60 MBPS=20 node web/serve.mjs`

<details>
<summary>Repeat the full benchmark</summary>

Do the first four steps above for `mumbai` and for `la`. The Los Angeles download took about 34 minutes. The data folder needs about 6 GB. Then run:

```bash
for city in mumbai la; do
  for layout in default slim repeat; do
    uv run stage1/opponents.py $city test $layout 3
  done
done
uv run stage1/verdict.py            # the stop rule
uv run stage1/final.py              # the go or no-go rule
uv run stage1/overpass.py           # compare with Overpass
uv run web/truth.py                 # answers for the reader test
node --test web/reader.test.mjs
node web/load.mjs                   # load time model
```

</details>

These tests need no data:

```bash
uv run stage1/test_clean.py
uv run stage1/test_pqcost.py
uv run stage1/test_mtm.py
```

## Known gaps

- The page shows Mumbai only.
- Things made of several parts (relations) are missing. This includes some lakes and large rivers.
- The sea has the same color as the land.
- "Mapped in the last year" can mislead. If someone cut an old road in two, one part looks new.

## Closest existing work

I did a quick search on 28 December 2026. It was not a full review.

- [ohsome-planet](https://github.com/GIScience/ohsome-planet) converts OpenStreetMap history to GeoParquet.
- [OSM Undelete](https://github.com/iandees/undelete) shows recent changes in the browser with DuckDB-WASM and GeoParquet.
- [PMTiles](https://docs.protomaps.com/pmtiles/) stores map tiles in one static file.

## Data and licenses

Map data is © OpenStreetMap contributors. According to [ohsome](https://ohsome.org/copyrights), data from 12 September 2012 is under the ODbL 1.0, and older data is under CC-BY-SA 2.0. The scripts remove user names, user ids and changeset ids before they save anything.

The page includes [fzstd](https://github.com/101arrowz/fzstd) (MIT license) to decompress ZSTD in the browser.
