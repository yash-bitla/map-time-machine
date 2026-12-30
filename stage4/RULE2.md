# Stage 4, second test: did the repair of the large misses work?

Written on 2026-12-30, before the repair and before any new picture was chosen.

## Pictures

- **Tuning:** the 60 real pictures of the first test (all of them are used now) and the 20 clean tuning pictures.
- **Real test:** 100 new saved tiles of openstreetmap.org, 65 from Los Angeles and 35 from Mumbai. No place (zoom 14 square) from the first test. At most one per place, years as even as possible, chosen by a script. Nobody looks at them before the freeze.
- **Clean test:** 100 new pictures with random secret dates.
- Settings, scoring and baselines are frozen in a commit. The test runs once.
- The first version of the dater (commit 9bccfd4) runs on the same 100 real pictures for comparison.

## Go or no-go

The date of a real tile is its save date. Error = days between the best date and the save date.

- **GO:** real median error is 60 days or less, and at most 10 of the 100 errors are above one year, and the window holds the save date in 70 or more of the 100, and the clean median error is 30 days or less.
- **STOP:** real median error is above 90 days, or 20 or more of the 100 errors are above one year (the first test had 8 of 40).
- **Between:** build nothing more, decide with Yash.

Also report: results per city and zoom, the 95% resampling range of the median, the number of answers more than 30 days after the save date, and the first version on the same pictures.
