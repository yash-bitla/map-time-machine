"""Format 2: header and index.

  header  80 bytes, as in format 1 (stage1/mtm.py): magic "MTM3", length of the root, box of everything, size of each level
          (the last number is the size of the word list)
  words   the word list of the tag texts, see pack.py
  nodes   a tree. An entry is a box (2 bytes per side, inside the box of the node), days and a length
  leaves  one entry per block. A block is one place with its own cells and its own periods:
          box, number of cells, number of periods. Then the box of each cell (1 byte per side, 2 for long things, inside
          the box of the block), the days between the periods, and the length of each cell in each period
          (as the difference from the same cell in the period before, because it changes little)
Small things: a block has all years. Long things: a block has one short period, see large() in build.py.
Header and root come with the first request. After the leaves, the reader knows each byte range that it needs.
The data of a block is ordered by period, then by cell, so one view needs about one range per block.
"""
import struct

import numpy as np

import mtm

BOX = ("x0", "y0", "x1", "y1")
DAYS = ("d0", "d1")


def order(p, units, kx, ky):
    """Put blocks near in place and alike in size together. units = [blocks in a leaf, blocks below a node above it, ...]."""
    size = np.maximum(p["x1"] - p["x0"], p["y1"] - p["y0"])
    keys = [p["x0"] + p["x1"], p["y0"] + p["y1"], size, p["d0"], p["d1"]]

    def chance(i):
        return ((p["x1"][i].max() - p["x0"][i].min() + 2 * kx) * (p["y1"][i].max() - p["y0"][i].min() + 2 * ky)
                * (p["d1"][i].max() - p["d0"][i].min()))
    out, stack = [], [np.arange(len(size))]
    while stack:
        i = stack.pop()
        n = len(i)
        if n <= units[0]:
            out.append(i)
            continue
        unit = max(u for u in units if u < n)
        mid = max(1, -(-n // unit) // 2) * unit
        best = None
        for k in keys:
            o = i[np.argpartition(k[i], mid)]
            c = mid * chance(o[:mid]) + (n - mid) * chance(o[mid:])
            if best is None or c < best[0]:
                best = (c, o)
        stack += [best[1][mid:], best[1][:mid]]
    return np.concatenate(out)


def small(lo, hi, u, v, top):
    """Sides of cells in 1/255 (or 1/65535, for long things) of the block, rounded outwards. u and v are the sides that the reader has."""
    step = max((v - u) / top, 1e-12)
    a = np.clip(np.floor((lo - u) / step), 0, top)
    a -= (u + a * step > lo) & (a > 0)
    b = np.clip(np.ceil((hi - u) / step), 0, top)
    b += (u + b * step < hi) & (b < top)
    return a, b


def zig(v):
    return ((v << 1) ^ (v >> 63)).astype("u4")


def listed(head):
    """The bytes that a page has from the start: header, word list and root."""
    return 80 + struct.unpack_from("<I", head, 4)[0] + struct.unpack_from("<Q", head, 72)[0]


def index(blocks, fans, words, comp):
    """blocks, in tree order: dict(box, cells: array of boxes, days: starts of the periods after the first, len: [period, cell])."""
    p = dict(zip(BOX, np.array([b["box"] for b in blocks]).T))
    p |= {k: np.array([b[k] for b in blocks]) for k in DAYS}
    levels = [p]
    while len(levels) == 1 or len(levels[-1]["x0"]) > fans[1]:
        low = levels[-1]
        at = np.arange(0, len(low["x0"]), fans[0] if len(levels) == 1 else fans[1])
        levels.append({k: (np.minimum if k[1] == "0" else np.maximum).reduceat(low[k], at) for k in BOX + DAYS})
    whole = [float(p["x0"].min()), float(p["y0"].min()), float(p["x1"].max()), float(p["y1"].max())]
    boxes, plan = [whole], []
    for e in levels[::-1]:
        fan = fans[0] if e is p else fans[1]
        nodes, below = [], []
        for k, (x0, y0, x1, y1) in enumerate(boxes):
            part = {c: v[k * fan:(k + 1) * fan] for c, v in e.items()}
            a, c = mtm.grid(part["x0"], part["x1"], x0, x1)
            b, d = mtm.grid(part["y0"], part["y1"], y0, y1)
            nodes.append((a, b, c, d, part["d0"], part["d1"]))
            below.append(np.stack([mtm.ungrid(a, x0, x1), mtm.ungrid(b, y0, y1), mtm.ungrid(c, x0, x1), mtm.ungrid(d, y0, y1)], 1))
        plan.append(nodes)
        boxes = np.concatenate(below).tolist()
    size = np.array([int(b["len"].sum()) for b in blocks])
    start = np.cumsum(size) - size
    packed, child = [], None
    for depth, nodes in enumerate(plan[::-1]):
        blobs, fan = [], fans[1] if depth else fans[0]
        for k, sides in enumerate(nodes):
            m, j = len(sides[0]), k * fan
            body = b"".join(mtm.planes(s.astype("u2"), "u2") for s in sides)
            if depth:
                first = int(child[:j].sum())
                body += mtm.planes(child[j:j + m].astype("u4"), "u4")
            else:
                first, own = int(start[j]), blocks[j:j + m]
                cells, kind = [], "u2" if any(b["wide"] for b in own) else "u1"
                top = np.iinfo(kind).max
                for b, (x0, y0, x1, y1) in zip(own, boxes[j:j + m]):  # boxes: the blocks as the reader computes them
                    c = b["cells"]
                    a, z = small(c[:, 0], c[:, 2], x0, x1, top)
                    s, t = small(c[:, 1], c[:, 3], y0, y1, top)
                    cells.append(np.stack([a, s, z, t]))
                body += mtm.planes(np.array([len(b["cells"]) for b in own]), "u2") + mtm.planes(np.array([len(b["len"]) for b in own]), "u2")
                body += bytes([len(np.zeros(1, kind).tobytes())]) + b"".join(mtm.planes(x.astype(kind), kind) for x in np.concatenate(cells, 1))
                body += mtm.planes(np.concatenate([np.diff(b["days"], prepend=b["d0"]) for b in own]).astype("u2"), "u2")
                body += mtm.planes(np.concatenate([zig(np.diff(b["len"].astype("i8"), axis=0, prepend=0)).T.ravel() for b in own]), "u4")
            blobs.append(comp.compress(struct.pack("<BQH", depth == 0, first, m) + body))
        child = np.array([len(x) for x in blobs])
        packed.append(blobs)
    sizes = [sum(map(len, blobs)) for blobs in packed[::-1]]
    assert len(sizes) <= 4
    text = comp.compress("\0".join(words).encode())
    return struct.pack(mtm.HEAD, b"MTM3", sizes[0], *whole) + struct.pack("<5Q", *sizes, *[0] * (4 - len(sizes)), len(text)) \
        + text + b"".join(b"".join(x) for x in packed[::-1]), [len(x) for x in packed[::-1]], sizes
