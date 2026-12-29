# Format 2: rule

Written on 2026-12-29, after the lost race (`race/RULE.md`) and before any code of format 2.

## Why format 1 lost

1. It stores 16 bytes for each point and the whole tag text in each row.
2. It needs about 36 requests per view, and the period tiles need 5.

## Step 1: limit check (cheap, no format is built)

Floor = the bytes of only the things of the view that are true on its date, packed as well as we can in one block, with exact coordinates. No index and no unwanted things.

- 60 tuning views only.
- GO if the median of floor / bytes of the period tiles is at most **0.45**.
- STOP if it is more. Format 1 needed about 1.5 times its floor (Mumbai 48.5 KB against 31.3 KB, exact pieces), and 0.45 x 1.5 = 0.67, which is the limit of the race.

## Step 2: second race (only after GO)

The rule of the first race stays the same: at most 2/3 of the bytes of each rival, a lower median load time than each rival, and correct answers.

- The first test views are used up, because we know their results. The second race uses **new test views** with a new seed (240 for bytes, 48 of them for time).
- Our settings are chosen on the 60 tuning views only.
- The rivals keep their files from the first race. Our storage limit is the same: 3 times the slim GeoParquet.
- Our answers must be exact, bit for bit, as before.

If we win only a part (for example, less time but more than 2/3 of the bytes), the result is "not won", and the README says which part.

## Result of step 1, 2026-12-29: GO

Median of floor / period tiles: **0.28** (limit 0.45). Median KB: Mumbai 12.2 against 41.7, Los Angeles 25.0 against 76.5. The script is `limit.py`.

## Settings and conditions of the second race (2026-12-29, written before the new test views ran)

Chosen on the 60 tuning views (`race/chosen.json`):

- Mumbai: `WORDS=20 LAM=1e-5 CELL=8000`, the rest as the defaults of `build.py`. 240 MB.
- Los Angeles: `WORDS=60 LAM=3e-5 CELL=2000 BLOCK=250000 ROOT=3000`. 1,525 MB.
- Reader: join holes under 512 bytes, then the smallest holes up to 8 KB until at most 6 requests are left.

**One condition is different from the first race: the page has a list from the start.** In the first race the rivals had their list of periods for free, and our reader had to load its own list (header, word list, root of the index) with one more trip. Now both sides have their list from the start, and **the bytes of both lists count** (ours as stored, theirs with gzip). To show the effect, the result also has `cold`: our reader without its list.

On the tuning views our bytes are about 0.9 to 1.0 of the period tiles, so I expect to **fail** the limit of 2/3 and to pass the time limit. The limit does not change.

New test views: `stage1/views.py <city> 303 0 views2.json`.

## Result of the second race, 2026-12-29: not won

| Rival | New bytes / rival bytes (limit 0.67) | New time against the rival |
|---|---|---|
| PMTiles `one` | 0.28, pass | 212 against 489 ms, pass |
| PMTiles `periods` | 1.11, **fail** | 212 against 226 ms, pass |
| DuckDB-WASM | 0.04, pass | 212 against 2,998 ms, pass |

- Against `periods` the new format is faster in 33 of 48 views, and smaller in 104 of 240 (95% range of the median ratio: 1.01 to 1.21).
- The time point depends on the list. Without it (`cold`) the new format needs 284 ms and loses to `periods`.
- All 240 answers are exact, bit for bit. The tiles round coordinates and miss 2 invisible things of 410,456.
- Against format 1: 0.57 of the bytes, 212 against 731 ms.

The script is `race/verdict2.py`.
