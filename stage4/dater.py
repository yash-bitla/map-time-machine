"""Find the day of the map in a picture of one tile.

For each candidate day we draw the map as layers (roads, buildings, water, ...), fit one color to each layer, and
measure how much of the picture stays unexplained. The colors come from the picture, so the map style does not matter.
"""
import os

import numpy as np
from PIL import Image, ImageDraw

N = int(os.environ.get("N", 256))  # the picture is compared at this size
S = 1024 // N    # drawn this many times larger, for soft edges
FIRST, LAST = 13879, 20787  # 1 January 2008 and 30 November 2026
SET = {"clip": 40.0, "heat": 60.0}  # settings, chosen on the tuning pictures only
AREAS = ["residential", "commercial", "industrial", "retail", "military", "railway", "construction", "aeroway", "school", "green",
         "wood", "sand", "pitch", "parking", "water", "building"]
LINES = {"stream": 1.2, "path": .8, "service": 1.6, "rail": 1.2, "runway": 8, "street": 2.8, "tertiary": 4.5, "secondary": 5, "primary": 5.5,
         "trunk": 6, "motorway": 6.5}
CLASSES = ["ground"] + AREAS + [k for k in LINES] + [k + " edge" for k in LINES]
NUMBER = {k: i for i, k in enumerate(CLASSES)}


def picture(file):
    return np.asarray(Image.open(file).convert("RGB").resize((N, N), Image.BOX), "f4").reshape(-1, 3)


class Tile:
    def __init__(self, rows):
        big = N * S
        self.t0 = np.array([r[0] for r in rows])
        self.t1 = np.array([r[1] for r in rows])
        order = {k: i for i, k in enumerate(AREAS + list(LINES))}
        self.items = sorted(((order[c], i, c, area, [[(a * big, b * big) for a, b in ring] for ring in rings])
                             for i, (_, _, c, area, rings) in enumerate(rows)), key=lambda q: q[:2])
        self.cell = (np.arange(big)[:, None] // S * N + np.arange(big)[None] // S).ravel() * len(CLASSES)
        self.wide = 1.0

    def layers(self, day):
        """The share of each class in each pixel of the picture on this day."""
        im = Image.new("L", (N * S, N * S), 0)
        d = ImageDraw.Draw(im)
        alive = (self.t0 <= day) & (self.t1 > day)
        now = [q for q in self.items if alive[q[1]]]
        lines = [q for q in now if not q[3]]
        for _, _, c, area, p in now:
            if area:
                d.polygon(p[0], fill=NUMBER[c])
                for hole in p[1:]:
                    d.polygon(hole, fill=0)
        for _, _, c, _, p in lines:
            if LINES[c] > 2:
                d.line(p[0], fill=NUMBER[c + " edge"], width=round((LINES[c] * self.wide + 1.4) * N * S / 256), joint="curve")
        for _, _, c, _, p in lines:
            d.line(p[0], fill=NUMBER[c], width=max(1, round(LINES[c] * self.wide * N * S / 256)), joint="curve")
        flat = np.asarray(im).ravel()
        return np.bincount(self.cell + flat, minlength=N * N * len(CLASSES)).reshape(N * N, -1).astype("f4") / (S * S)

    def loss(self, pic, day, only=None):
        """The unexplained part of the picture. Very wrong pixels (names, symbols) count only up to a limit."""
        a = self.layers(day)
        if only:
            a = np.column_stack([1 - a[:, NUMBER[only]], a[:, NUMBER[only]]])
        a = a[:, a.any(0)]
        w = np.ones(len(pic), "f4")
        for _ in range(4):
            aw = a * w[:, None]
            c = np.linalg.solve(aw.T @ a + np.eye(a.shape[1], dtype="f4") * .5, aw.T @ pic + .5 * np.median(pic, 0))
            e = ((pic - a @ c) ** 2).sum(1)
            w = (e < SET["clip"] ** 2).astype("f4") + 1e-3
        return float(np.minimum(e, SET["clip"] ** 2).sum()) / SET["clip"] ** 2  # in "lost pixels"

    def curve(self, pic, only=None):
        """The loss on many days: every 45 days first, then every 5 days around the three best."""
        few = {d: self.loss(pic, d, only) for d in range(FIRST, LAST + 1, 360)}
        near = min(few, key=few.get)

        def try_width(w):
            self.wide = w
            return self.loss(pic, near, only)
        self.wide = min((.5, .6, .7, .85, 1, 1.2, 1.4, 1.7, 2), key=try_width)  # each map style has its own street widths
        got = {d: self.loss(pic, d, only) for d in range(FIRST, LAST + 1, 45)}
        for best in sorted(got, key=got.get)[:3]:
            for d in range(max(FIRST, best - 60), min(LAST, best + 60) + 1, 6):
                if d not in got:
                    got[d] = self.loss(pic, d, only)
        best = min(got, key=got.get)
        for d in range(max(FIRST, best - 12), min(LAST, best + 12) + 1, 2):
            if d not in got:
                got[d] = self.loss(pic, d, only)
        return got


def answer(curve, heat=None):
    """(best day, first and last day of the window). The window holds 80% of the belief."""
    days = np.array(sorted(curve))
    loss = np.array([curve[d] for d in days])
    edges = np.concatenate([[days[0]], (days[1:] + days[:-1]) / 2, [days[-1]]])
    belief = np.exp(-(loss - loss.min()) / (heat or SET["heat"])) * np.diff(edges)
    share = np.cumsum(belief) / belief.sum()
    at = lambda q: int(days[min(len(days) - 1, int(np.searchsorted(share, q)))])
    return at(.5), at(.1), at(.9)
