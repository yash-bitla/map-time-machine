# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "duckdb", "pyarrow", "shapely", "zstandard"]
# ///
"""Does the format and its builder work for much more data than one city? The rule and the check.

Usage: uv run stage2/scale.py 1       (also 4 and 20: Los Angeles copied side by side, see copies.py)

The copies are NOT real data. They test memory, time, correct answers and the depth of the index.
They say nothing about the bytes of a real country, which has more empty land and other habits of mapping.
20 copies have 116 million states. The India box has 19 times the edits of Los Angeles
(118,365,207 against 6,112,383, counted with the ohsome API on 2026-12-28).

RULE, written before the new builder had any result. GO needs all five:
  1. Same quality: for 1 copy, the median bytes per test view and the stored bytes are at most
     2% above the stage 1 file.
  2. Bounded memory: at 20 copies, the peak memory of all processes together is at most 8 GB.
  3. Time grows in step with the data: seconds per state at 20 copies are at most 1.5 times those at 1 copy.
  4. The cost of a view does not follow the size of the file: at 20 copies, the median bytes per view
     are at most 1.1 times, and the median index bytes at most 1.5 times, those at 1 copy.
  5. Every answer equals a scan of the source tables.
"""
