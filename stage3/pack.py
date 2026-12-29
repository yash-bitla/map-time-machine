"""Format 2: how one piece is packed. The index and the header are the same as in format 1 (stage1/mtm.py).

A piece is one place for one period. It has three groups of bytes:
  meta    for each row: flags, id, number of its tag text, times. Ids and times are steps from the row before
  tags    each different tag text once. First the lists of keys, then all values of one key together
          Common texts are replaced by two characters that point into one word list for the whole file
  shapes  each shape once. A point is a whole number of 1e-7 degree, stored as a step from the point before
Whole numbers are varints: 7 bits per byte, the 8th bit says that more follows. A signed number is zigzag.
The first byte of a piece is 1 (all in one ZSTD frame) or 3 (one frame per group), whichever is smaller.
Nothing is rounded. A shape or a text that would not come back bit for bit is stored as it is.
"""
import json

import numpy as np
import shapely

DAY = 86400
WAY, DIARY, SAME = 1, 2, 4  # flags. SAME: the shape is that of the row before
RAW = "\2"  # the "key" of a tag text that is stored as it is
KEEP = 0  # the kind of a shape that is stored as WKB


LEADS, SECONDS = range(3, 8), range(8, 128)  # a word is one of 5 x 120 pairs of characters that no text has
PAIRS = [chr(a) + chr(b) for a in LEADS for b in SECONDS]


def words(tags, limit, group=40):
    """The word list: key lists and values that save the most bytes. tags: a sample of tag texts, neighbours together."""
    save = {}
    for k in range(0, len(tags), group):
        got = set()
        for keys, values in texts(tags[k:k + group]):
            if keys != (RAW,):
                got.add("\1".join(keys))
                got.update(values)
        for w in got:  # inside one cell ZSTD removes repeats, so a word counts once per cell
            save[w] = save.get(w, 0) + len(w.encode()) - 2
    return [w for w in sorted(save, key=lambda w: (-save[w], w)) if len(w.encode()) > 3][:min(limit, len(PAIRS))]


def varint(v):
    """Varints of an array. Returns the bytes and the length of each one."""
    v = np.asarray(v, "u8")
    n = np.ones(len(v), "i8")
    for k in range(1, 10):
        n += v >= np.uint64(1 << 7 * k)
    end = np.cumsum(n)
    out = np.empty(end[-1] if len(v) else 0, "u1")
    for k in range(int(n.max()) if len(v) else 0):
        i = np.flatnonzero(n > k)
        out[end[i] - n[i] + k] = (v[i] >> np.uint64(7 * k)).astype("u1") & 127 | (n[i] > k + 1).astype("u1") << 7
    return out.tobytes(), n


def zig(v):
    v = np.asarray(v, "i8")
    return ((v << 1) ^ (v >> 63)).astype("u8")


def slices(data, lengths, owner, count):
    """Cut the varints of a whole table into one byte string per owner."""
    size = np.bincount(owner, lengths, count).astype("i8")
    end = np.cumsum(size)
    return [data[a:b] for a, b in zip((end - size).tolist(), end.tolist())]


def texts(tags):
    """Tag texts to (keys, values)."""
    seen, out = {}, []
    for t in tags:
        got = seen.get(t)
        if got is None:
            s = t.decode()
            d = json.loads(s)
            ok = d and all(type(v) is str for v in d.values()) and json.dumps(d, separators=(",", ":"), ensure_ascii=False) == s
            joined = "".join(d) + "".join(d.values()) if ok else ""
            ok = ok and not any(c < " " for c in joined)
            got = seen[t] = (tuple(d), tuple(d.values())) if ok else ((RAW,), (s,))
        out.append(got)
    return out


class Table:
    """The states of one part of the map, sorted by kind, id and start. Shapes are prepared once here."""

    def __init__(self, way, ids, t0, t1, tags, geoms, words=()):
        self.words = dict(zip(words, PAIRS))
        self.way, self.ids, self.t0, self.t1, self.geoms = way.astype("i8"), ids, t0, t1, geoms
        self.tags = texts(tags)
        n, number = len(ids), {}
        self.shape = np.array([number.setdefault(g, len(number)) for g in geoms])
        blobs = list(number)
        g = shapely.from_wkb(blobs)
        kind = shapely.get_type_id(g)
        kind = np.where(kind == 0, 1, np.where(kind == 1, 2, np.where(kind == 3, 3, KEEP)))
        xy, of = shapely.get_coordinates(g, return_index=True)
        q = np.rint(xy * 1e7)
        bad = np.bincount(of, ((q / 1e7).view("u8") != xy.view("u8")).any(1), len(g)) > 0
        kind[bad | shapely.is_empty(g)] = KEEP
        ok = kind != KEEP
        # Each ring of a polygon is a part. Lines and points have one part.
        poly = np.flatnonzero(kind == 3)
        rings, at = shapely.get_rings(g[poly], return_index=True)
        rest = np.flatnonzero((kind == 1) | (kind == 2))
        part = np.concatenate([g[rest], rings])
        owner = np.concatenate([rest, poly[at]])
        o = np.argsort(owner, kind="stable")
        part, owner = part[o], owner[o]
        c, of = shapely.get_coordinates(part, return_index=True)
        q = np.rint(c * 1e7).astype("i8")
        size = np.bincount(of, minlength=len(part))
        end = np.cumsum(size)
        start = end - size
        closed = (size > 3) & (q[start] == q[end - 1]).all(1) & (kind[owner] != 1)
        step = np.diff(q, axis=0, prepend=q[:1])
        first = np.zeros(len(q), bool)
        first[start] = True
        head = np.r_[True, owner[1:] != owner[:-1]]  # the first part of each shape
        ring = np.flatnonzero(~head)
        step[start[ring]] = q[start[ring]] - q[start[ring - 1]]  # a later ring starts from the start of the one before
        drop = np.zeros(len(q), bool)
        drop[end[closed] - 1] = True  # the last point of a closed ring is the first one
        drop[start[head]] = True      # the first point of a shape is stored apart, see encode
        keep = ~drop
        sx, sy = (varint(zig(step[keep, k])) for k in (0, 1))
        who = owner[of[keep]]
        self.sx, self.sy = (slices(*s, who, len(g)) for s in (sx, sy))
        # Per shape: kind + 4 x number of parts, then for each part 2 x points + closed. Points have only the first number.
        parts = np.bincount(owner, minlength=len(g))
        a, an = varint(kind + 4 * np.where(ok, parts, 0))
        b, bn = varint(size * 2 + closed)
        a, b = slices(a, an, np.arange(len(g)), len(g)), slices(b, bn, owner, len(g))
        self.head = [x if k == 1 else x + y for x, y, k in zip(a, b, kind.tolist())]
        self.first = np.zeros((len(g), 2), "i8")
        self.first[owner[head]] = q[start[head]]
        self.ok, self.blobs = ok, blobs
        assert len(self.shape) == n

    def groups(self, i, d0, d1):
        a, b = d0 * DAY, d1 * DAY
        t0, t1, shape = self.t0[i], self.t1[i], self.shape[i]
        diary = (t0 > a) | (t1 < b)
        same = np.r_[False, shape[1:] == shape[:-1]]
        number, rows = {}, []
        for k in i.tolist():
            rows.append(number.setdefault(self.tags[k], len(number)))
        u0, u1 = np.maximum(t0[diary] - a, 0), np.minimum(t1[diary], b) - a
        times = np.unique(np.concatenate([u0, u1]))
        meta = [(self.way[i] * WAY + diary * DIARY + same * SAME).astype("u1").tobytes(), varint(zig(np.diff(self.ids[i], prepend=0)))[0],
                varint(rows)[0], varint(np.diff(times, prepend=0))[0], varint(np.searchsorted(times, u0))[0], varint(np.searchsorted(times, u1))[0]]
        kinds, which, cols, w = {}, [], {}, self.words
        for keys, values in number:
            which.append(kinds.setdefault(keys, len(kinds)))
            for k, v in zip(keys, values):
                cols.setdefault(k, []).append(v)
        tags = [varint(which)[0], "\0".join(w.get("\1".join(k), "\1".join(k)) for k in kinds).encode(),
                "\0".join("\1".join(w.get(x, x) for x in v) for v in cols.values()).encode()]
        s = shape[~same]
        real = s[self.ok[s]]
        first = zig(np.diff(self.first[real], axis=0, prepend=np.zeros((1, 2), "i8")))
        s, keep = s.tolist(), s[~self.ok[s]].tolist()
        shapes = [b"".join([self.head[k] for k in s]), varint(first[:, 0])[0], varint(first[:, 1])[0],
                  b"".join([self.sx[k] for k in s]), b"".join([self.sy[k] for k in s]),
                  b"".join(varint([len(self.blobs[k])])[0] + self.blobs[k] for k in keep)]
        return [varint([len(i), len(times)] + [len(x) for x in g])[0] + b"".join(g) for g in (meta, tags, shapes)]

    def encode(self, i, d0, d1, comp):
        g = self.groups(i, d0, d1)
        one = varint([len(g[0]), len(g[1])])[0] + b"".join(g)
        one = b"\1" + comp.compress(one)
        z = [comp.compress(x) for x in g]
        three = b"\3" + varint([len(z[0]), len(z[1])])[0] + b"".join(z)
        return min(one, three, key=len)
