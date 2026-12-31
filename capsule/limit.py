# /// script
# requires-python = ">=3.12"
# dependencies = ["duckdb", "numpy", "zstandard"]
# ///
"""Step 1 of capsule/RULE.md: how small can the things of a view become, with exact coordinates?
Usage: uv run capsule/limit.py    (needs data/<city>/race/tune.json from race/bytes.mjs)"""
import json
import pathlib
import statistics as st
import struct
import sys

import duckdb
import numpy as np
import zstandard

ROOT = pathlib.Path(__file__).resolve().parent.parent
C = zstandard.ZstdCompressor(level=19, write_checksum=False, write_content_size=False)
Z = lambda b: len(C.compress(b)) if b else 0


def zig(v):
    v = np.asarray(v, "i8")
    return ((v << 1) ^ (v >> 63)).astype("u8")


def varint(v):
    out = bytearray()
    for x in v.tolist():
        while x > 127:
            out.append(x & 127 | 128)
            x >>= 7
        out.append(x)
    return bytes(out)


def planes(v):
    """Only the byte planes that are not zero everywhere."""
    if not len(v):
        return []
    b = v.astype("<u8").view("u1").reshape(-1, 8).T
    return [p.tobytes() for p in b if p.any()]


def rings(g):
    """WKB to (type, [arrays of whole numbers of 1e-7 degree])."""
    kind = struct.unpack_from("<I", g, 1)[0]
    if kind == 1:
        parts = [np.frombuffer(g, "<f8", 2, 5)]
    elif kind == 2:
        parts = [np.frombuffer(g, "<f8", 2 * struct.unpack_from("<I", g, 5)[0], 9)]
    else:
        assert kind == 3, kind
        pos, parts = 9, []
        for _ in range(struct.unpack_from("<I", g, 5)[0]):
            n = struct.unpack_from("<I", g, pos)[0]
            parts.append(np.frombuffer(g, "<f8", 2 * n, pos + 4))
            pos += 4 + 16 * n
    return kind, [np.rint(p.reshape(-1, 2) * 1e7).astype("i8") for p in parts]


def shapes(geoms, corner):
    """Counts, the first point of each thing against the thing before, and the steps between points."""
    counts, firsts, steps, last = [], [], [], np.zeros(2, "i8")
    for g in geoms:
        kind, parts = rings(g)
        counts.append(kind)
        for p in parts:
            closed = kind == 3 or len(p) > 3 and (p[0] == p[-1]).all()
            counts += [len(p) * 2 + closed]
            firsts.append(p[0] - last)
            last = p[0]
            q = p[:-1] if closed else p
            d = np.diff(q, axis=0)
            if corner and len(d) > 2:  # guess that a side is the opposite of the side before the last one
                r = d.copy()
                r[2:] += d[:-2]
                d = r if np.abs(r).sum() < np.abs(d).sum() else d
            steps.append(d)
    f, s = np.array(firsts), np.concatenate(steps) if steps else np.zeros((0, 2), "i8")
    return np.array(counts, "u8"), zig(f), zig(s)


def tag_columns(tags):
    """The list of keys of each row once, then all values of one key together."""
    kinds, which, cols = {}, [], {}
    for t in tags:
        d = json.loads(t)
        which.append(kinds.setdefault(tuple(d), len(kinds)))
        for k, v in d.items():
            cols.setdefault(k, []).append(v)
    head = "\0".join("\1".join(k) for k in kinds).encode()
    return varint(np.array(which, "u8")), head + b"\0" + "\0".join("\1".join(v) for v in cols.values()).encode()


def curve(xy):
    """Order along a Z curve, so that neighbours in the list are neighbours on the map."""
    q = ((xy - xy.min(0)) >> 4).astype("u8")
    k = np.zeros(len(q), "u8")
    for b in range(20):
        k |= ((q[:, 0] >> np.uint64(b)) & np.uint64(1)) << np.uint64(2 * b) | ((q[:, 1] >> np.uint64(b)) & np.uint64(1)) << np.uint64(2 * b + 1)
    return np.argsort(k)


def parts(rows):
    """Bytes of ids, tags and shapes, each with the best of the ways that we try."""
    ids = np.array([r[0] for r in rows], "i8")
    out = {}
    for name, o in (("by id", np.argsort(ids)), ("by place", curve(np.array([rings(r[2])[1][0][0] for r in rows])))):
        r = [rows[i] for i in o]
        d = zig(np.diff(ids[o], prepend=0))
        text = "\n".join(x[1] for x in r).encode()
        out[name, "ids"] = min(Z(varint(d)), Z(b"".join(planes(d))))
        which, cols = tag_columns([x[1] for x in r])
        out[name, "tags"] = min(Z(text), Z(which + cols), Z(which) + Z(cols))
        for corner in (0, 1):
            c, f, s = shapes([x[2] for x in r], corner)
            xy = [f[:, 0], f[:, 1], s[:, 0], s[:, 1]]
            both = f.ravel(), s.ravel()
            out[name, "shapes", corner] = Z(varint(c)) + min(
                sum(Z(varint(v)) for v in xy), sum(Z(varint(v)) for v in both), Z(b"".join(varint(v) for v in both)),
                sum(Z(p) for v in xy for p in planes(v)), sum(Z(b"".join(planes(v))) for v in both))
    best = min(("by id", "by place"), key=lambda n: out[n, "ids"] + out[n, "tags"] + min(out[n, "shapes", 0], out[n, "shapes", 1]))
    return best, out


def main():
    ratio = {}
    for city in ("mumbai", "la"):
        con, d = duckdb.connect(), ROOT / "data" / city
        con.execute(f"CREATE TABLE s AS SELECT osm_id * 2 + (osm_type = 'way')::INT id, tags, geom::BLOB geom, t0, t1, xmin, ymin, xmax, ymax FROM '{d}/states.parquet'")
        views = json.loads((d / "views.json").read_text())
        rival, res = json.loads((d / "race" / "tune.json").read_text())["periods"], []
        for r in rival:
            v = views[r["i"]]
            x0, y0, x1, y1 = v["box"]
            rows = con.execute("SELECT id, tags, geom FROM s WHERE t0 <= ? AND t1 > ? AND xmin <= ? AND xmax >= ? AND ymin <= ? AND ymax >= ?",
                               [v["t"], v["t"], x1, x0, y1, y0]).fetchall()
            best, p = parts([(a, b, bytes(c)) for a, b, c in rows])
            row = dict(things=len(rows), ids=p[best, "ids"], tags=p[best, "tags"], plain=p[best, "shapes", 0], corner=p[best, "shapes", 1], place=best == "by place")
            row["floor"] = row["ids"] + row["tags"] + min(row["plain"], row["corner"])
            res.append(row | dict(rival=r["bytes"]))
        m = lambda k: st.median(x[k] for x in res)
        ratio[city] = [x["floor"] / x["rival"] for x in res]
        print(f"{city:7} {m('things'):.0f} things; KB: ids {m('ids')/1e3:.1f}, tags {m('tags')/1e3:.1f}, shapes {m('plain')/1e3:.1f} "
              f"(with corners guessed {m('corner')/1e3:.1f}), floor {m('floor')/1e3:.1f}, period tiles {m('rival')/1e3:.1f}, "
              f"floor / tiles {st.median(ratio[city]):.2f}, order by place is best in {sum(x['place'] for x in res)} of {len(res)}")
    r = st.median(ratio["mumbai"] + ratio["la"])
    print(f"RULE: median floor / period tiles {r:.3f}, limit 0.45: {'GO' if r <= .45 else 'STOP'}")


if __name__ == "__main__":
    main()
