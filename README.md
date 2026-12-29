# Map Time Machine

Choose a place and a date, and see [OpenStreetMap](https://www.openstreetmap.org) as it looked on that day. The page reads small parts of one static file. There is no database server.

**[Open the map](https://yashbitla.com/map-time-machine/)** (Mumbai and Los Angeles)

![Bandra Kurla Complex in Mumbai, as mapped on 1 January 2011 and on 30 November 2026](docs/mumbai-2011-2026.jpg)

*Bandra Kurla Complex, Mumbai. Left: the map on 1 January 2011. Right: 30 November 2026. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), history from [ohsome](https://ohsome.org/copyrights).*

> The slider shows when volunteers **mapped** a thing, not when it was built. It does not show how a city grew.

## Results

**Short version:** this format beats GeoParquet and DuckDB-WASM. Against ordinary map tiles with one file for each period it is a little faster and exact, but it needs about 11% more bytes, so it did not win by my own rule. See [the race](#the-race-against-ordinary-map-tiles-and-duckdb). The GeoParquet, scale and load time sections below are about format 1. The map page uses format 2.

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

### The race: against ordinary map tiles and DuckDB

GeoParquet is not the only choice. So I also raced this format against two ready-made ways to do the same job in a browser. I wrote the rule before I built a rival, and I chose all settings on separate tuning views.

**Format 1 lost.** Ordinary map tiles in [PMTiles](https://docs.protomaps.com/pmtiles/), with one file for each period, needed about half its bytes and a third of its time ([rule and result](race/RULE.md)). So I built format 2 and raced again on 240 new test views ([rule and result](stage3/RULE.md)):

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

### Scale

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

**The file grows 20 times, and the download per view stays the same.** The first run failed my rule: the builder used too much memory, and I had placed the copies too near each other. The rule, the failed run and the fixes are in [`stage2/scale.py`](stage2/scale.py).

### Load time

Load time depends on round trips more than on bytes. So the browser reader also downloads small gaps (up to 4 KB) between nearby pieces. That needs more bytes but fewer requests:

| Mumbai, median per view | Exact pieces | With gaps joined |
|---|---:|---:|
| Download | 49 KB | 80 KB |
| Requests | 53 | 28 |
| Load time in a browser | 975 ms | 654 ms |

The download and request rows use the 120 Mumbai test views. The load times use 24 of them, on a local server that simulates 4G (60 ms per request, 20 Mbit/s). They do not include the time to connect. On the [live page](https://yashbitla.com/map-time-machine/) it is slower: about 2 seconds for a typical view with format 2, measured from one computer (20 views in each city, 30 December 2026). One request took about 0.4 seconds there, not 0.06. So the page has the start of each map file from the beginning ([`web/lists.js`](web/lists.js)). In 28 pairs of views on the live host, this saved about half a second (median). The 45% result above is for exact pieces, without joined gaps.

### Correctness

- All 240 benchmark answers equal a full scan of the source table.
- The JavaScript reader gives the exact answer on all 540 views, for both formats (300 of the first benchmark and 240 of the second race).
- The map page draws the same five test maps from format 1 and format 2, pixel for pixel.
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
| Header | 80 bytes (104 for very large files): the box of all data and the size of each index level |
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

You need [uv](https://docs.astral.sh/uv/) and Node (I used version 26). The map data is not in this repo, because the two map files need 1.8 GB and GitHub blocks files over 100 MiB. The scripts download the history and build the same files on your computer. Get a free key for the [ohsome API](https://docs.ohsome.org/ohsome-api/v2/) from its [signup page](https://account.heigit.org/signup) and save it in a file named `.env` in this folder:

```
OHSOME_API_KEY=your-key
```

The key has a daily limit. If the download stops, run the same command again later and it continues.

Build the Mumbai map and start the page:

```bash
uv run stage1/fetch.py mumbai       # download the history (about 4 minutes)
uv run stage1/clean.py mumbai       # one table of states
WORDS=20 LAM=1e-5 CELL=8000 uv run stage3/build.py data/mumbai/f2.mtm data/mumbai/states.parquet   # the map file (about 30 seconds)
node web/serve.mjs                  # then open http://localhost:8137
```

For Los Angeles in the city menu, build its file too. The download took about 34 minutes and the build about 4 minutes:

```bash
uv run stage1/fetch.py la
uv run stage1/clean.py la
WORDS=60 LAM=3e-5 CELL=2000 BLOCK=250000 ROOT=3000 uv run stage3/build.py data/la/f2.mtm data/la/states.parquet
```

To simulate the 4G network: `RTT=60 MBPS=20 node web/serve.mjs`

## Make your own data

All cities and dates are in one file: [`web/cities.json`](web/cities.json). The scripts and the page read it.

**Add a city.** This example adds a small part of Pune. I tested these steps from the download to the map: about 90 seconds and 8 requests to the API for the download, and a 20 MB map file.

1. Add an entry to `"cities"`. The first city in the file is the one that the page opens with.

   ```json
   "pune": {
     "name": "Pune", "box": [73.83, 18.50, 73.89, 18.55], "grid": [1, 1],
     "places": { "Shivajinagar": [73.85, 18.53] }
   }
   ```

   - `box`: west, south, east, north, in degrees.
   - `grid`: columns and rows for the download. Mumbai uses squares of about 0.055 degrees. If a square is too large for the API, the script splits it.
   - `places`: the menu, as longitude and latitude. Give at least one.

2. Download the history and build the file:

   ```bash
   uv run stage1/fetch.py pune
   uv run stage1/clean.py pune
   WORDS=20 LAM=1e-5 CELL=8000 uv run stage3/build.py data/pune/f2.mtm data/pune/states.parquet
   ```

3. Run `node web/lists.mjs`. It puts the start of each map file into the page, which saves one trip. The page also works without this step.
4. Start the page with `node web/serve.mjs`.

For a city at the sea, also add `"sea"`: a box a little larger than `box`, in which the coastline has no gap. Then run `node web/sea_hint.mjs`. Without it, only a view of open water has no color.

**Get newer data.** Change `"end"` in `web/cities.json` to a later date that the API already has. The script keeps finished downloads, so delete the folder `data/<city>/cells` of each city and run the steps again. This changes the numbers in the benchmark.

**Compare settings.** `WORDS`, `LAM` and `CELL` change the size of the file and of each download. I chose them for Mumbai and Los Angeles on separate tuning views. For another city they are only a start.

## Put it online

The page needs no server program, only a host that supports byte ranges. The page itself fits on GitHub Pages. The map files are too large for it, so they need another host, for example Cloudflare R2.

1. Upload each `data/<city>/f2.mtm` as `<city>.mtm`.
2. Write the address of that host in `"host"` in `web/cities.json`, and in the `preconnect` line of `web/index.html`. Run `node web/lists.mjs`.
3. If the page and the files have different addresses, allow the page to read the files (CORS). For R2:

   ```json
   [{ "AllowedOrigins": ["https://your-page.example"], "AllowedMethods": ["GET", "HEAD"], "AllowedHeaders": ["range"], "ExposeHeaders": ["Content-Range"], "MaxAgeSeconds": 7200 }]
   ```

4. Publish the folder `web/`. The workflow [`pages.yml`](.github/workflows/pages.yml) does this for GitHub Pages when you start it by hand.

Keep the credit line on the page. The OpenStreetMap license requires it.

<details>
<summary>Repeat the full benchmark</summary>

Do the first two steps above for `mumbai` and for `la`. The Los Angeles download took about 34 minutes. The data folder needs about 6 GB. Then run:

```bash
for city in mumbai la; do
  uv run stage1/views.py $city        # the benchmark places and dates
  uv run stage1/ours.py $city test    # build format 1 and check 120 views
  for layout in default slim repeat; do
    uv run stage1/opponents.py $city test $layout 3
  done
done
uv run stage1/verdict.py            # the stop rule
uv run stage1/final.py              # the go or no-go rule
uv run stage1/overpass.py           # compare with Overpass
uv run web/truth.py                 # answers for the reader test
node web/load.mjs                   # load time model of format 1
```

</details>

<details>
<summary>Repeat the scale test</summary>

You need the Los Angeles data from the steps above and about 90 GB of free disk space.

```bash
uv run stage2/copies.py 20
uv run stage2/scale.py 1
uv run stage2/scale.py 20           # about 30 minutes
```

To build a file from your own tables: `uv run stage2/build.py out.mtm table1.parquet table2.parquet`

</details>

<details>
<summary>Cut a region out of the full history file</summary>

The full history file has 166.5 GB. The filter reads it once over the network and saves only one region. It needs [Go](https://go.dev). All bytes up to the relations (about 164 GB) still go through your connection, so a full run takes hours. If it stops, run the same command again and it continues.

```bash
cd stage2/history && go build -o ../../data/history/filter . && cd ../..
data/history/filter filter -dir data/history/india -box=68.1,6.5,97.4,35.7
data/history/filter edges -dir data/history/india       # far nodes of long ways
uv run stage2/history.py data/history/india data/history/india.parquet
uv run stage2/build.py data/history/india.mtm data/history/india.parquet
```

I have not done a full run yet. I tested the filter on 512 MB of real blocks from the file. All 36,478 ways and 140,035 nodes that I compared have exactly the same states as the ohsome API gives. The rule and the result are in `stage2/check_history.py`.

</details>

<details>
<summary>Repeat the race</summary>

You need the data from the steps above, Chrome, [tippecanoe](https://github.com/felt/tippecanoe) and about 60 GB of free disk space.

```bash
(cd race && npm install)
uv run race/rivals.py mumbai tiles 16 0
uv run race/rivals.py mumbai tiles 15 8
uv run race/rivals.py mumbai duck 512 2.8
uv run race/rounded.py mumbai
node race/bytes.mjs test mumbai data/mumbai/race/bytes.json ours ours_rounded one periods
uv run race/check.py mumbai data/mumbai/race/bytes.json
# the same for la, with duck 1024 2.8 (about 30 minutes)
node race/run.mjs test data/race.json ours one periods duck
python3 race/verdict.py

# second race, format 2
WORDS=20 LAM=1e-5 CELL=8000 uv run stage3/build.py data/mumbai/f2.mtm data/mumbai/states.parquet
WORDS=60 LAM=3e-5 CELL=2000 BLOCK=250000 ROOT=3000 uv run stage3/build.py data/la/f2.mtm data/la/states.parquet
uv run stage1/views.py mumbai 303 0 views2.json    # the same for la
uv run web/truth.py 2
VIEWS=2 node race/bytes.mjs test mumbai data/mumbai/race/bytes2.json new cold periods one ours    # the same for la
VIEWS=2 node race/run.mjs test data/race2.json new cold periods one ours duck
python3 race/verdict2.py
node --test web/reader.test.mjs     # both formats, 540 views
node --test web/sea.test.mjs        # the color of the sea
```

</details>

These tests need no data:

```bash
(cd stage2/history && go test .)
uv run stage1/test_clean.py
uv run stage1/test_pqcost.py
uv run stage1/test_mtm.py
```

## Known gaps

- The page has two cities: Mumbai and Los Angeles. You can [add your own](#make-your-own-data).
- Things made of several parts (relations) are missing. This includes some lakes and large rivers.
- The sea has no color where the coastline of that day has a gap. This happens most in Los Angeles before 2013. OpenStreetMap has only coastlines, so `web/sea.js` computes the sea from them. For a view with no coastline it uses `web/hint.js`, a rough coast of today (made by `web/sea_hint.mjs`).
- "Mapped in the last year" can mislead. If someone cut an old road in two, one part looks new.

## Closest existing work

I did a quick search on 28 December 2026. It was not a full review.

- [ohsome-planet](https://github.com/GIScience/ohsome-planet) converts OpenStreetMap history to GeoParquet.
- [OSM Undelete](https://github.com/iandees/undelete) shows recent changes in the browser with DuckDB-WASM and GeoParquet.
- [PMTiles](https://docs.protomaps.com/pmtiles/) stores map tiles in one static file. [powermap-tiles](https://github.com/kreed/powermap-tiles/pull/25) uses it for the history of power lines, with a start and an end date on each thing. The race above includes this method.

## Data and licenses

The code is under the [MIT license](LICENSE). That license does not cover the map data, also not the small parts of it in `web/hint.js` and `web/lists.js`.

Map data is © OpenStreetMap contributors. According to [ohsome](https://ohsome.org/copyrights), data from 12 September 2012 is under the ODbL 1.0, and older data is under CC-BY-SA 2.0. The scripts never save user names or user ids. The filter for the full history file keeps changeset ids in its working files, because it needs them to build shapes. The tables and the map files do not have them.

The page includes [fzstd](https://github.com/101arrowz/fzstd) (MIT license) to decompress ZSTD in the browser.
