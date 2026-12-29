# How the format works

[Back to the README](../README.md)

There are two simple ways to store the past:

- **Photos:** save the full map on many dates. One read is small, but the storage is large.
- **A diary:** save one map and every change after it. The storage is small, but one read can need years of changes.

This format mixes them. Suppose that a cafe became a bank in 2015. A piece for 2014 to 2016 stores what stayed the same in that period once, as a photo. It stores the cafe and the bank as diary rows, each with its start and end date. A reader needs only one period per place, and never the years before it.

**Each place gets its own photo dates.** The builder starts with the full city and all years. It splits a piece by place, size or time while the split lowers this cost:

```
estimated bytes × (chance that a view reads the piece + price of storage)
```

So a busy street gets many short periods, and a quiet field gets a few long ones.

One file has three parts:

| Part | Content |
|---|---|
| Header | 80 bytes (104 for very large files): the box of all data and the size of each index level |
| Index | A small tree. Each node has up to 16 entries, grouped by place and time |
| Pieces | One place for one period: photo rows, then diary rows, compressed with ZSTD |

To show a view, the reader walks the tree from the top and keeps only the branches that match the box and the date. Then it fetches the matching pieces with HTTP range requests, which ask for only a part of a file. The exact layout is in [`stage1/mtm.py`](../stage1/mtm.py).

## Format 2

The table above describes format 1. The map page uses format 2, which has the same idea and two changes:

- **Smaller shapes.** OSM coordinates are whole numbers, so each point is stored as a small step from the point before.
- **A simpler index.** Each place has fixed cells and its own list of periods, so the index does not repeat boxes.

Format 2 needs 0.57 of the bytes of format 1. The builder is [`stage3/build.py`](../stage3/build.py), and the reader for both formats is [`web/reader.js`](../web/reader.js).

## The color of the sea

OpenStreetMap has only coastlines, so [`web/sea.js`](../web/sea.js) computes the sea from them. For a view with no coastline it uses [`web/hint.js`](../web/hint.js), a rough coast of today (made by [`web/sea_hint.mjs`](../web/sea_hint.mjs)).
