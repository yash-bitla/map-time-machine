# Your own map

[Back to the README](../README.md)

First do the [setup](../README.md#set-it-up) in the README: the tools and the API key.

All cities and dates are in one file: [`web/cities.json`](../web/cities.json). The scripts and the page read it.

**Add a city.** This example adds a small part of Pune. I tested these steps from the download to the map: about 90 seconds and 8 requests to the API for the download, and a 20 MB map file.

1. Add an entry to `"cities"`. To open the page with your city, change `"open"`: a city, a place and a date.

   ```json
   "pune": {
     "name": "Pune", "box": [73.83, 18.50, 73.89, 18.55], "grid": [1, 1],
     "places": { "Shivajinagar": [73.85, 18.53] }
   }
   ```

   - `box`: west, south, east, north, in degrees.
   - `grid`: columns and rows for the download. Mumbai uses squares of about 0.055 degrees. If a square is too large for the API, the script splits it.
   - `places`: the buttons, as longitude and latitude. Give at least one.

2. Download the history and build the file:

   ```bash
   uv run stage1/fetch.py pune
   uv run stage1/clean.py pune
   WORDS=20 LAM=1e-5 CELL=8000 uv run stage3/build.py data/pune/f2.mtm data/pune/states.parquet
   ```

3. Run `node web/lists.mjs`. It puts the start of each map file into the page, which saves one trip. The page also works without this step.
4. Run `uv run web/counts.py`. It counts the buildings of each month for the timeline. Without this step, the timeline has no bars for your city.
5. Start the page with `node web/serve.mjs`.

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

4. Publish the folder `web/`. The workflow [`pages.yml`](../.github/workflows/pages.yml) does this for GitHub Pages when you start it by hand.

Keep the credit line on the page. The OpenStreetMap license requires it.
