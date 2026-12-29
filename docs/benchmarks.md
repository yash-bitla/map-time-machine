# Repeat the benchmarks

[Back to the README](../README.md)

Each part needs only its own steps. The rules and the results are in [results.md](results.md).

## Tests that need no data

```bash
(cd stage2/history && go test .)
uv run stage1/test_clean.py
uv run stage1/test_pqcost.py
uv run stage1/test_mtm.py
```

## Repeat the full benchmark

Do the [setup](../README.md#set-it-up) in the README. Then run `stage1/fetch.py` and `stage1/clean.py` for `mumbai` and for `la`. The Los Angeles download took about 34 minutes. The data folder needs about 6 GB. Then run:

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

## Repeat the scale test

You need the cleaned Los Angeles data (`fetch.py` and `clean.py`) and about 90 GB of free disk space.

```bash
uv run stage2/copies.py 20
uv run stage2/scale.py 1
uv run stage2/scale.py 20           # about 30 minutes
```

To build a format 1 file from your own tables: `uv run stage2/build.py out.mtm table1.parquet table2.parquet`

## Cut a region out of the full history file

The full history file has 166.5 GB. The filter reads it once over the network and saves only one region. It needs [Go](https://go.dev). All bytes up to the relations (about 164 GB) still go through your connection, so a full run takes hours. If it stops, run the same command again and it continues.

```bash
cd stage2/history && go build -o ../../data/history/filter . && cd ../..
data/history/filter filter -dir data/history/india -box=68.1,6.5,97.4,35.7
data/history/filter edges -dir data/history/india       # far nodes of long ways
uv run stage2/history.py data/history/india data/history/india.parquet
uv run stage2/build.py data/history/india.mtm data/history/india.parquet
```

I have not done a full run yet. I tested the filter on 512 MB of real blocks from the file. All 36,478 ways and 140,035 nodes that I compared have exactly the same states as the ohsome API gives. The rule and the result are in `stage2/check_history.py`.

## Repeat the race

You need the data from [the full benchmark](#repeat-the-full-benchmark), Chrome, [tippecanoe](https://github.com/felt/tippecanoe) and about 60 GB of free disk space.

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

## Simulate a 4G network on the map page

```bash
RTT=60 MBPS=20 node web/serve.mjs
```
