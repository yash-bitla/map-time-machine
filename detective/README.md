# Detective: how old is this map picture?

Give it a picture of a street map and the place. It draws the place as OpenStreetMap had it on about 200 days, compares each drawing with the picture, and answers with the best day and a date range. The [blog post](https://yashbitla.com/blog/dating-map-pictures/) explains the idea.

## Result

On 100 saved map tiles from new places in Los Angeles and Mumbai, the median error is 43.5 days. 8 answers miss by more than a year, and the date range holds the saved date for 68. My own rule asked for 70, so this is not a pass. [RESULT2.md](RESULT2.md) has all numbers, also the corrected save dates and the first version.

## Files

| File | What it does |
|---|---|
| `dater2.py`, `run2.py`, `score2.py` | The final version, the run and the score. The rule is in [RULE2.md](RULE2.md) |
| `dater.py`, `run.py`, `score.py` | The first version. The rule is in [RULE.md](RULE.md), the result in [RESULT.md](RESULT.md) |
| `shapes.py`, `relations.py` | Read the history of one place, and fetch the areas that OpenStreetMap stores as relations |
| `collect.py`, `clean.py` | Collect saved tiles from the Internet Archive, and draw clean test pictures |
| `simple.py`, `check_dates.py` | The simple baselines, and the check of the save dates |

First do the [setup](../README.md#set-it-up) for `mumbai` and `la` up to `clean.py`. The pictures are not in this repo.

```bash
uv run detective/relations.py mumbai    # the same for la
uv run detective/collect.py list        # slow, the archive limits the questions
uv run detective/collect.py pick
uv run detective/collect.py pick2
uv run detective/collect.py get
uv run detective/clean.py test2
uv run detective/run2.py test2 real_test2 clean_test2
```
