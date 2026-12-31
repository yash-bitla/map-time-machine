# Stage 4 result: GO

One run on 2026-12-30 with the settings frozen in commit 9bccfd4. The full output is in `final_test.txt`. The rule is in `RULE.md`.

| Limit | Result | Pass |
|---|---|---|
| Clean pictures: median error 30 days or less | 21.5 days (100 pictures) | yes |
| Real pictures: median error 90 days or less | 63.7 days (40 pictures) | yes |
| At most half of the best simple baseline (441.0 / 2 = 220.5 days) | 63.7 days | yes |

Baselines on the 40 real pictures, median error: one fixed date 1,284.2 days, building area 1,627.5 days, buildings only with their positions 441.0 days.

| Real pictures | Count | Median error | Error of 90 days or less | Save date in the window |
|---|---|---|---|---|
| All | 40 | 63.7 days | 21 | 22 |
| Los Angeles | 27 | 107.8 days | 12 | 14 |
| Mumbai | 13 | 31.1 days | 9 | 8 |
| Zoom 14 | 29 | 36.3 days | 17 | 18 |
| Zoom 15 | 11 | 167.1 days | 4 | 4 |

## Weak points

- **The real result is not certain.** Resampling the 40 pictures (20,000 times) gives a 95% range of 24.6 to 168.1 days for the median. 61.5% of the resamples are at 90 days or less.
- **The window is too narrow.** It should hold the date in 80% of the pictures. It holds the save date in 22 of 40 (55%), and the true date in 87 of 100 clean pictures.
- **Some answers are years wrong.** 8 of the 40 errors are above one year.
- **Many misses are faults of the dater, not old tiles.** 12 answers are more than 30 days after the save date, which is not possible for a saved picture.
- **The clean pictures are easy.** The same drawing code made them and reads them.
- The dater knows the place. It was tested on tiles of openstreetmap.org in two cities only.

The resampling and the count of late answers were added after the run. They do not change the result.

**Correction of 2026-12-31:** 2 of the 40 save dates were wrong. With correct dates the median error is 39.8 days, not 63.7. See `RESULT2.md`.
