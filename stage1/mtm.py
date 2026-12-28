"""The smallest version of our format: one static file, read by byte ranges.

  header  80 bytes: "MTM1", the length of the root node, the box of everything, the size of each level.
          "MTM2" is the same with 104 bytes: room for 8 levels, not 5. The writer uses it only when needed
  index   a tree. A node has up to `fan` entries: box (2 bytes per side, inside the box of the node,
          rounded outwards), days, length. An entry points to a lower node or to a piece.
          Neighbours in the tree are near in place AND in time, so a view reads few nodes
  pieces  one place for one period. The photo rows (true for the whole period) carry no times.
          The diary rows (began or ended inside the period) carry both times.
Each part is one ZSTD frame. Shapes are WKB. A piece repeats what is still true from earlier,
so a reader needs exactly one period per place. Each place has its own periods (see plan).
"""
import struct

import numpy as np
import shapely
import zstandard

DAY = 86400
FIRST, LAST = 13879, 20788  # 2008-01-01 and 2026-12-01 in days since 1970: the range of the views
ENTRY = [("x0", "u2"), ("y0", "u2"), ("x1", "u2"), ("y1", "u2"), ("d0", "u2"), ("d1", "u2"), ("len", "u4")]
STEPS = 65535  # one byte per side was tried: too coarse, the reader fetched extra pieces
HEAD = "<4sI4d"


def planes(v, kind):
    """All first bytes, then all second bytes, and so on. High bytes repeat, so ZSTD removes them."""
    v = np.ascontiguousarray(v, "<" + kind)
    return v.view("u1").reshape(len(v), v.itemsize).T.tobytes()


def unplanes(buf, pos, n, kind):
    w = np.dtype(kind).itemsize
    v = np.frombuffer(buf, "u1", n * w, pos).reshape(w, n).T
    return np.ascontiguousarray(v).view("<" + kind).reshape(n), pos + n * w


def grid(lo, hi, u, v):
    """Box sides in 1/65535 of the parent's side (u to v), always rounded outwards."""
    step = max((v - u) / STEPS, 1e-12)
    a = np.clip(np.floor((lo - u) / step), 0, STEPS)
    a -= (ungrid(a, u, v) > lo) & (a > 0)
    b = np.clip(np.ceil((hi - u) / step), 0, STEPS)
    b += (ungrid(b, u, v) < hi) & (b < STEPS)
    return a, b


def ungrid(q, u, v):
    return np.where(q == STEPS, v, np.where(q == 0, u, u + q * max((v - u) / STEPS, 1e-12)))


def encode_piece(way, ids, t0, t1, tags, geoms, d0, d1, comp):
    """t0, t1 in seconds. tags and geoms are lists of bytes. Rows are sorted by thing and start."""
    a, b = d0 * DAY, d1 * DAY
    diary = (t0 > a) | (t1 < b)
    o = np.argsort(diary, kind="stable")
    n, k = len(o), int(diary.sum())
    delta = np.diff(ids[o], prepend=0)
    c = o[n - k:]
    return comp.compress(b"".join([
        struct.pack("<II", n, k), way[o].astype("u1").tobytes(), planes((delta << 1) ^ (delta >> 63), "u8"),
        planes(np.array([len(tags[i]) for i in o]), "u4"), planes(np.array([len(geoms[i]) for i in o]), "u4"),
        planes(np.maximum(t0[c] - a, 0), "u4"), planes(np.minimum(t1[c], b) - a, "u4"),
        *(tags[i] for i in o), *(geoms[i] for i in o)]))


def decode_piece(buf, d0, d1, t):
    """The rows true at second t: way flag, id, tags, shape."""
    raw = zstandard.decompress(buf)
    n, k = struct.unpack_from("<II", raw)
    way, pos = unplanes(raw, 8, n, "u1")
    z, pos = unplanes(raw, pos, n, "u8")
    ids = np.cumsum((z >> np.uint64(1)).astype("i8") ^ -(z & np.uint64(1)).astype("i8"))
    nt, pos = unplanes(raw, pos, n, "u4")
    ng, pos = unplanes(raw, pos, n, "u4")
    t0, pos = unplanes(raw, pos, k, "u4")
    t1, pos = unplanes(raw, pos, k, "u4")
    at = pos + np.concatenate([[0], np.cumsum(nt.astype("i8"))])
    ag = at[-1] + np.concatenate([[0], np.cumsum(ng.astype("i8"))])
    now = t - d0 * DAY
    alive = np.concatenate([np.ones(n - k, bool), (t0 <= now) & (t1 > now)])
    i = np.flatnonzero(alive)
    return way[i], ids[i], [raw[at[j]:at[j + 1]] for j in i], [raw[ag[j]:ag[j + 1]] for j in i]


def tree_order(p, fan, kx, ky):
    """Order the pieces so that each group of `fan`, `fan`^2, ... is small in place and in time."""
    size = np.maximum(p["x1"] - p["x0"], p["y1"] - p["y0"])
    keys = [p["x0"] + p["x1"], p["y0"] + p["y1"], size, p["d0"], p["d1"]]

    def chance(i):
        return ((p["x1"][i].max() - p["x0"][i].min() + 2 * kx) * (p["y1"][i].max() - p["y0"][i].min() + 2 * ky)
                * float(p["d1"][i].max() - p["d0"][i].min()))
    out, stack = [], [np.arange(len(size))]
    while stack:
        i = stack.pop()
        n = len(i)
        if n <= fan:
            out.append(i[np.lexsort((p["d0"][i], p["x0"][i]))])
            continue
        unit = fan
        while unit * fan < n:
            unit *= fan
        mid = max(1, -(-n // unit) // 2) * unit
        best = None
        for k in keys:
            o = i[np.argpartition(k[i], mid)]
            c = mid * chance(o[:mid]) + (n - mid) * chance(o[mid:])
            if best is None or c < best[0]:
                best = (c, o)
        stack += [best[1][mid:], best[1][:mid]]
    return np.concatenate(out)


def index(p, fan, comp):
    """p: columns x0 y0 x1 y1 (float64) d0 d1 len of the pieces, in tree order. Returns header and index."""
    levels = [p]
    while len(levels[-1]["d0"]) > fan:
        low = levels[-1]
        at = np.arange(0, len(low["d0"]), fan)
        levels.append({k: (np.minimum if k[1] == "0" else np.maximum).reduceat(low[k], at)
                       for k in ("x0", "y0", "x1", "y1", "d0", "d1")})
    piece_at = np.cumsum(p["len"]) - p["len"]
    whole = [float(p["x0"].min()), float(p["y0"].min()), float(p["x1"].max()), float(p["y1"].max())]
    # From the top: the box that the reader will compute for each node decides how its entries are stored.
    boxes, plan = [whole], []
    for e in levels[::-1]:
        nodes, below = [], []
        for k, (x0, y0, x1, y1) in enumerate(boxes):
            part = {c: v[k * fan:(k + 1) * fan] for c, v in e.items()}
            a, c = grid(part["x0"], part["x1"], x0, x1)
            b, d = grid(part["y0"], part["y1"], y0, y1)
            nodes.append(dict(x0=a, y0=b, x1=c, y1=d, d0=part["d0"], d1=part["d1"], len=part.get("len")))
            if e is not p:  # the boxes of the pieces themselves are not needed
                below += zip(ungrid(a, x0, x1).tolist(), ungrid(b, y0, y1).tolist(), ungrid(c, x0, x1).tolist(), ungrid(d, y0, y1).tolist())
        plan.append(nodes)
        boxes = below
    # From the bottom: lengths are known only after compression. "first" is the start of the first child,
    # counted from the start of the pieces, or from the end of the node's own level.
    packed, child = [], None
    for depth, nodes in enumerate(plan[::-1]):
        blobs = []
        for k, n in enumerate(nodes):
            if depth:
                n["len"] = child[k * fan:(k + 1) * fan]
                first = int(child[:k * fan].sum())
            else:
                first = int(piece_at[k * fan])
            blobs.append(comp.compress(struct.pack("<BQ", depth == 0, first)
                                       + b"".join(planes(np.asarray(n[c]).astype(t), t) for c, t in ENTRY)))
        child = np.array([len(b) for b in blobs])
        packed.append(blobs)
    body = b"".join(b"".join(blobs) for blobs in packed[::-1])
    # The reader needs the start of each level: one 8-byte number per level after the header.
    sizes = [sum(map(len, blobs)) for blobs in packed[::-1]]
    room = 5 if len(sizes) <= 5 else 8
    assert len(sizes) <= room, "too many index levels, use a larger fan"
    magic = b"MTM1" if room == 5 else b"MTM2"
    return struct.pack(HEAD, magic, sizes[0], *whole) + struct.pack(f"<{room}Q", *sizes, *[0] * (room - len(sizes))) + body


class Reader:
    """Answers a view with fetch(offset, length) only, and counts every byte. The cache starts empty."""

    def __init__(self, fetch):
        self.fetch = fetch

    def view(self, box, t):
        x0, y0, x1, y1 = box
        day, used = t // DAY, dict(index=0, data=0, requests=0)

        def get(ranges, kind):
            out, end = [], None
            for a, n in ranges:
                used[kind] += n
                used["requests"] += a != end  # neighbours come in one request
                end = a + n
                out.append(self.fetch(a, n))
            return out

        size = struct.calcsize(HEAD) + 40
        head = get([(0, size)], "index")[0]
        magic, n, *whole = struct.unpack_from(HEAD, head)
        assert magic in (b"MTM1", b"MTM2")
        if magic == b"MTM2":
            head += get([(size, 24)], "index")[0]
        levels = [v for v in struct.unpack_from(f"<{(len(head) - 40) // 8}Q", head, size - 40) if v]
        size = len(head)
        pieces_at, level_at = size + sum(levels), size
        nodes, want = [(size, n, whole)], []
        for depth in range(len(levels)):
            level_at += levels[depth]
            below = []
            for (_, _, (u0, v0, u1, v1)), buf in zip(nodes, get([x[:2] for x in nodes], "index")):
                raw = zstandard.decompress(buf)
                last, first = struct.unpack_from("<BQ", raw)
                m, pos, e = (len(raw) - 9) // 16, 9, {}
                for k, kind in ENTRY:
                    e[k], pos = unplanes(raw, pos, m, kind)
                a, c = ungrid(e["x0"], u0, u1), ungrid(e["x1"], u0, u1)
                b, d = ungrid(e["y0"], v0, v1), ungrid(e["y1"], v0, v1)
                at = (pieces_at if last else level_at) + first + np.cumsum(e["len"].astype("i8")) - e["len"]
                for j in np.flatnonzero((a <= x1) & (c >= x0) & (b <= y1) & (d >= y0) & (e["d0"] <= day) & (e["d1"] > day)):
                    if last:
                        want.append((int(at[j]), int(e["len"][j]), int(e["d0"][j]), int(e["d1"][j])))
                    else:
                        below.append((int(at[j]), int(e["len"][j]), (a[j], b[j], c[j], d[j])))
            nodes = below
        rows = []
        for (_, _, d0, d1), buf in zip(want, get([w[:2] for w in want], "data")):
            way, ids, tags, geoms = decode_piece(buf, d0, d1, t)
            if len(ids):
                b = shapely.bounds(shapely.from_wkb(geoms))
                for j in np.flatnonzero((b[:, 0] <= x1) & (b[:, 2] >= x0) & (b[:, 1] <= y1) & (b[:, 3] >= y0)):
                    rows.append((int(way[j]), int(ids[j]), tags[j], geoms[j]))
        return rows, used
