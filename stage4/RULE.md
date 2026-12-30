# Stage 4: how old is this map picture?

Give a street map picture of a known place. Get the date of the map in it.
Yash approved this rule on 2026-12-30, before any picture was collected.

## Pictures

- **Real:** 60 tiles of openstreetmap.org that the Internet Archive saved (Los Angeles and Mumbai, about 2 km wide or less). At most one per place, years as even as possible, chosen by a script before anyone looks at them. Split by place: 20 for tuning, 40 for the test.
- **Clean:** 100 pictures with random secret dates, drawn from the source table in other colors than the page, with no names and with JPEG loss.
- **Gate:** the 40 test tiles cover 6 or more years, and 10 or more are from Mumbai. If not, stop and ask.

The date of a real tile is the day when the archive saved it. The map in it can be older, by an unknown time.

## Method limits

The dater knows the place. It gives one best date and a window. No AI model. The settings are frozen in a commit before the test, and the test runs once.

## Go or no-go

Error = days between the best date and the true date. All limits are medians.

- **GO:** clean error is 30 days or less, and real error is 90 days or less, and real error is at most half of the best simple baseline.
- **STOP:** real error is above 180 days, or is not better than the best simple baseline.
- **Between:** build nothing more, decide with Yash.

Simple baselines, picked on the tuning tiles: one fixed date for all pictures, or the date from the building count (or building area) only.

Also report: the share of real tiles with the true date inside the window, and results per city and zoom.
