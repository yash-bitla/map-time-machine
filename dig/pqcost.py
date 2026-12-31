"""Count the bytes that an ideal reader fetches from a Parquet file. No network, no guessing:
page sizes and positions come from the real footer and page index of the real file.

The ideal reader, per file:
  1. Reads the footer.
  2. Skips row groups by min/max of the filter columns.
  3. In each row group left, takes the cheaper of two ways:
     chunks - the filter columns, then the output columns if any row matches
     pages  - the page indexes, the filter pages that can match, then only the output pages
              that hold a matching row (plus dictionary pages)
Real readers do worse. This is on purpose: the opponent gets the best case.
"""
import struct

import numpy as np

FILTER = ["xmin", "ymin", "xmax", "ymax", "t0", "t1"]
OUTPUT = ["osm_type", "osm_id", "tags", "geom"]


def thrift(buf, pos):
    """Read one struct of the Thrift compact protocol into {field id: value}."""
    def varint(p):
        out = shift = 0
        while True:
            b = buf[p]; p += 1
            out |= (b & 127) << shift
            if b < 128:
                return out, p
            shift += 7

    def value(kind, p):
        if kind in (1, 2):
            return kind == 1, p
        if kind == 3:
            return buf[p], p + 1
        if kind in (4, 5, 6):
            v, p = varint(p)
            return (v >> 1) ^ -(v & 1), p
        if kind == 7:
            return struct.unpack_from("<d", buf, p)[0], p + 8
        if kind == 8:
            n, p = varint(p)
            return bytes(buf[p:p + n]), p + n
        if kind in (9, 10):
            head = buf[p]; p += 1
            n, item = head >> 4, head & 15
            if n == 15:
                n, p = varint(p)
            out = []
            for _ in range(n):
                if item in (1, 2):
                    v, p = buf[p] == 1, p + 1
                else:
                    v, p = value(item, p)
                out.append(v)
            return out, p
        if kind == 12:
            return struct_(p)
        raise ValueError(f"thrift type {kind}")

    def struct_(p):
        out, fid = {}, 0
        while True:
            head = buf[p]; p += 1
            if head == 0:
                return out, p
            if head >> 4:
                fid += head >> 4
            else:
                z, p = varint(p)
                fid = (z >> 1) ^ -(z & 1)
            out[fid], p = value(head & 15, p)

    return struct_(pos)[0]


class File:
    """One Parquet file in memory plus the filter values of its rows, in file order."""

    def __init__(self, buf, cols):
        self.buf, self.cols = buf, cols
        n = struct.unpack("<I", buf[-8:-4])[0]
        self.footer, self.size = n + 8, len(buf)
        meta = thrift(buf, len(buf) - 8 - n)
        self.groups, row = [], 0
        for g in meta[4]:
            chunks = {}
            for c in g[1]:
                m = c[3]
                first = min(m[9], m.get(11) or m[9])
                chunks[m[3][0].decode()] = dict(
                    start=first, dict=m[9] - first, size=m[7], oi=(c[4], c[5]), ci=c.get(7, 0))
            self.groups.append((row, row + g[3], chunks))
            row += g[3]
        self.starts = np.array([g[0] for g in self.groups])
        lo, hi = np.minimum.reduceat, np.maximum.reduceat
        self.lo = {k: lo(v, self.starts) for k, v in cols.items()}
        self.hi = {k: hi(v, self.starts) for k, v in cols.items()}
        self.pages = {}

    def page_table(self, g, col):
        """First row in the group and size of each data page."""
        if (g, col) not in self.pages:
            off, _ = self.groups[g][2][col]["oi"]
            locs = thrift(self.buf, off)[1]
            self.pages[g, col] = (np.array([p[3] for p in locs]), np.array([p[2] for p in locs]))
        return self.pages[g, col]


def tests(q):
    """Column, which extreme decides, and the test of one view."""
    # float64 on purpose: NumPy rounds a plain Python float to 32 bits next to a 32-bit column.
    x0, y0, x1, y1 = map(np.float64, q["box"])
    t = q["t"]
    return [("xmin", "lo", lambda v: v <= x1), ("xmax", "hi", lambda v: v >= x0),
            ("ymin", "lo", lambda v: v <= y1), ("ymax", "hi", lambda v: v >= y0),
            ("t0", "lo", lambda v: v <= t), ("t1", "hi", lambda v: v > t)]


def cost(f, q, bbox_columns=True):
    """Bytes for one view and the matching rows. bbox_columns=False models a file with the
    native Parquet GEOMETRY type: a box per row group in the footer, and no bbox columns."""
    rules = tests(q)
    keep = np.ones(len(f.groups), bool)
    for col, side, ok in rules:
        keep &= ok(getattr(f, side)[col])
    total = dict(footer=f.footer, index=0, data=0)
    if not bbox_columns:
        total["footer"] += 40 * len(f.groups)  # 4 doubles and field headers, estimated
    found = []
    for g in np.flatnonzero(keep):
        a, b, chunks = f.groups[g]
        n = b - a
        read = FILTER if bbox_columns else ["t0", "t1"]
        cand, hit = np.ones(n, bool), np.ones(n, bool)
        for col, side, ok in rules:
            v = f.cols[col][a:b]
            hit &= ok(v)
            if col in read:
                first, _ = f.page_table(g, col)
                red = np.minimum if side == "lo" else np.maximum
                cand &= np.repeat(ok(red.reduceat(v, first)), np.diff(np.append(first, n)))
        rows = np.flatnonzero(hit)
        found.append(rows + a)
        want = {c: cand for c in read}
        if not bbox_columns:  # the shape itself must be read to test the place
            v0, v1 = f.cols["t0"][a:b], f.cols["t1"][a:b]
            want["geom"] = cand & (v0 <= q["t"]) & (v1 > q["t"])
        for c in OUTPUT:
            want.setdefault(c, hit)
        index = sum(chunks[c]["oi"][1] for c in want) + sum(chunks[c]["ci"] for c in read)
        pages = whole = 0
        for c, mask in want.items():
            if not mask.any():
                continue
            first, size = f.page_table(g, c)
            pages += int(size[np.logical_or.reduceat(mask, first)].sum()) + chunks[c]["dict"]
        for c in want:
            if c in read or want[c].any():
                whole += chunks[c]["size"]
        if index + pages < whole:
            total["index"] += index
            total["data"] += pages
        else:
            total["data"] += whole
    return total, np.concatenate(found) if found else np.array([], int)
