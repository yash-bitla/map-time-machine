# Stage 4, second test: BETWEEN

One run on 2026-12-30 with the version frozen in commit d2da610, on 100 new places. The full output is in `final_test2.txt`. The rule is in `RULE2.md`.

| Limit for GO | Result | Pass |
|---|---|---|
| Real pictures: median error 60 days or less | 50.4 days | yes |
| Real pictures: 10 or fewer of 100 above one year | 10 | yes, at the limit |
| Real pictures: save date in the window in 70 or more of 100 | 66 | **no** |
| Clean pictures: median error 30 days or less | 28.5 days | yes |

No limit for STOP was reached. The rule for this case: build nothing more, decide with Yash.

| The same 100 real pictures | Median error | Above one year | In the window |
|---|---|---|---|
| First version (9bccfd4) | 90.2 days | 25 | 46 |
| Second version (d2da610) | 50.4 days | 10 | 66 |

| Second version | Count | Median error | 90 days or less |
|---|---|---|---|
| Los Angeles | 65 | 91.8 days | 32 |
| Mumbai | 35 | 28.0 days | 29 |
| Zoom 14 | 53 | 39.8 days | 37 |
| Zoom 15 | 47 | 81.5 days | 24 |

- Simple baselines, median error: one fixed date 964.1 days, building area 1,729.7 days, buildings only with their positions 249.9 days.
- 95% resampling range of the real median: 37.2 to 83.9 days.
- 37 of 100 answers are more than 30 days after the save date, which is not possible for a saved picture.
- The first test called the first version GO with 63.7 days on 40 pictures. On these 100 pictures it has 90.2 days. The first result was partly luck, as its range (24.6 to 168.1 days) allowed.
- Two picked tiles were gone from the archive. `collect.py mend` replaced them before the run.
