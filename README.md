# Map Time Machine

Choose a place and a date, and see [OpenStreetMap](https://www.openstreetmap.org) as it looked on that day. The page reads small parts of one static file. There is no database server.

**[Open the map](https://yashbitla.com/map-time-machine/)** (Mumbai and Los Angeles) · **[Read the blog post](https://yashbitla.com/blog/map-time-machine/)**

[![Venice, Los Angeles, on one map with a line in the middle. Left, on 1 April 2016, most blocks are empty. Right, on 30 November 2026, buildings fill the blocks.](docs/blog/venice.jpg)](https://yashbitla.com/map-time-machine/)

*Venice, Los Angeles. Left of the line: the map on 1 April 2016. Right: 30 November 2026. Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), history from [ohsome](https://ohsome.org/copyrights).*

> The slider shows when volunteers **mapped** a thing, not when it was built. It does not show how a city grew.

## Contents

- [Set it up](#set-it-up)
- [Make your own data](#make-your-own-data)
- [What is in this repo](#what-is-in-this-repo)
- [What I found](#what-i-found)
- [Known gaps](#known-gaps)
- [Data and licenses](#data-and-licenses)

## Set it up

You need [uv](https://docs.astral.sh/uv/), Node (I used version 26) and a free key for the [ohsome API](https://docs.ohsome.org/ohsome-api/v2/) from its [signup page](https://account.heigit.org/signup).

1. Get the code:

   ```bash
   git clone https://github.com/yash-bitla/map-time-machine.git
   cd map-time-machine
   ```

2. Save your key in a file named `.env` in this folder:

   ```
   OHSOME_API_KEY=your-key
   ```

3. Download the history of Mumbai, build the map file and start the page:

   ```bash
   uv run dig/fetch.py mumbai       # download the history (about 4 minutes)
   uv run dig/clean.py mumbai       # one table of states
   WORDS=20 LAM=1e-5 CELL=8000 uv run capsule/build.py data/mumbai/f2.mtm data/mumbai/states.parquet   # the map file (about 30 seconds)
   node web/serve.mjs                  # start the page
   ```

4. Open the Mumbai map: http://localhost:8137/#72.86500,19.06500,2.00,2015-06-01

The key has a daily limit. If the download stops, run the same command again later and it continues.

<details>
<summary>Add Los Angeles</summary>

The page also has a button for Los Angeles, and opens there without the address above. It works after you build its file. The download took about 34 minutes and the build about 4 minutes.

```bash
uv run dig/fetch.py la
uv run dig/clean.py la
WORDS=60 LAM=3e-5 CELL=2000 BLOCK=250000 ROOT=3000 uv run capsule/build.py data/la/f2.mtm data/la/states.parquet
```

</details>

The map data is not in this repo, because the two map files need 1.8 GB. The scripts build the same files on your computer.

## Make your own data

1. Add your city to [`web/cities.json`](web/cities.json): a name, a box and a few places for the buttons.
2. Run the same three commands (`fetch.py`, `clean.py`, `build.py`) with the name of your city.
3. Start the page with `node web/serve.mjs`.

[Your own map](docs/your-own-map.md) has a full example for a part of Pune. It also explains how to get newer data and how to put your map online.

## What is in this repo

| Folder | What it does |
|---|---|
| [`dig/`](dig) | Digs up the past: downloads and cleans the map history. Also has format 1 and the comparison with GeoParquet |
| [`forge/`](forge) | Makes the heavy things: larger map files with little memory, and a filter for the full OpenStreetMap history file |
| [`capsule/`](capsule) | The time capsule: format 2, the file that the map page opens |
| [`web/`](web) | The map page, and the reader that finds the right bytes in a map file |
| [`detective/`](detective) | Finds the date of a map picture from the clues in it ([blog post](https://yashbitla.com/blog/dating-map-pictures/)) |
| [`race/`](race) | The race against map tiles (PMTiles) and DuckDB in the browser |
| [`docs/`](docs) | The details |

The details:

- [How the format works](docs/format.md)
- [Results in detail](docs/results.md)
- [Repeat the benchmarks](docs/benchmarks.md) and run the tests
- [Your own map](docs/your-own-map.md)

## What I found

I raced my format against the usual ways to show old maps from static files. Medians per view:

| | Download, Mumbai | Download, Los Angeles | Load time | Coordinates |
|---|---:|---:|---:|---|
| **This format** | 57 KB | 121 KB | **212 ms** | exact |
| Map tiles, one file for each period | **47 KB** | **84 KB** | 226 ms | rounded to about 0.6 m |
| DuckDB in the browser, on GeoParquet | 1,897 KB | 5,449 KB | 2,998 ms | exact |

*Load times are from Chrome on a simulated 4G connection. The real internet is slower. The time to load the DuckDB program does not count.*

- **My format did not win by my own rule.** It is a little faster than the map tiles and returns exact shapes, but it needs about 11% more bytes. The rule asked for one third fewer.
- **To show old maps, use map tiles** with one file for each period. To get the exact data back, a format like this one makes sense.

The [blog post](https://yashbitla.com/blog/map-time-machine/) tells the full story. [Results in detail](docs/results.md) has all the numbers, the rules and the limits.

## Known gaps

- The page has two cities: Mumbai and Los Angeles. You can [add your own](#make-your-own-data).
- Things made of several parts (relations) are missing. This includes some lakes and large rivers.
- The sea has no color where the coastline of that day has a gap. This happens most in Los Angeles before 2013.
- "Mark new things" can mislead. If someone cut an old road in two, one part looks new.

## Data and licenses

The code is under the [MIT license](LICENSE). That license does not cover the map data, also not the small parts of it in `web/hint.js` and `web/lists.js`.

Map data is © OpenStreetMap contributors. According to [ohsome](https://ohsome.org/copyrights), data from 12 September 2012 is under the ODbL 1.0, and older data is under CC-BY-SA 2.0. The scripts never save user names or user ids. The filter for the full history file keeps changeset ids in its working files, because it needs them to build shapes. The tables and the map files do not have them.

The page includes [fzstd](https://github.com/101arrowz/fzstd) (MIT license) to decompress ZSTD in the browser.
