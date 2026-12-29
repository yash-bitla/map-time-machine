# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "pyarrow"]
# ///
"""Compare the states from our history filter with the states from the ohsome API.

Go/no-go rule for the filter, written on 2026-12-29 before any result:
  1. Correct   Real parts of the history file with ways of Los Angeles and Mumbai, all needed nodes present.
               At least 99.5% of these ways must have exactly the same states as the API gave us
               (start, end, tags, shape to 1e-7 degrees). Each kind of difference must have an explanation.
  2. Restart   A run that is killed and started again must write the same bytes as a run without a stop.
  3. Speed     Without a network, the filter must read at least 25 MB/s of the compressed file.
               The connection gives 5 to 8 MB/s, so then the filter is never the slow part.
  4. Disk      The estimate for India, all files together, must be at most 150 GB (191 GB is free).
  5. Memory    The estimate for India must be at most 8 GB (the computer has 18).
GO means: ask Yash for the full read. If one point fails, do not start the full read.
"""
