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
