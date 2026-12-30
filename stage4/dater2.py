"""Find the day of the map in a picture of one tile. Second version, after the first test showed misses of years.

The first version had only ways. Large areas (lakes, stadiums, ports) are often relations, so it saw holes. Now:
- relation areas are drawn too (relations.py). The sea is still missing, so the ground can have up to three colors (land, sea, a forest that we do not have),
- one small square of the picture can only say a limited amount against a day,
- areas are drawn from large to small, with more classes.
"""
import numpy as np
from PIL import Image, ImageDraw

N, S, B = 256, 4, 16  # compared at N x N pixels, drawn S times larger, squares of B x B pixels
FIRST, LAST = 13879, 20787  # 1 January 2008 and 30 November 2026
# Chosen on the tuning pictures only
SET = {"clip": 60.0, "grounds": 3, "cap": 10.0, "heat": 8.0}
AREAS = ["residential", "commercial", "industrial", "retail", "military", "railway", "construction", "aerodrome", "apron", "runway area", "school", "park",
         "grass", "golf", "cemetery", "farm", "wood", "scrub", "wetland", "sand", "rock", "religious", "garages", "sport", "play", "pitch", "parking",
         "water", "bridge", "pier", "square", "building"]
LINES = {"stream": 1.2, "path": .8, "service": 1.6, "rail": 1.2, "runway": 8, "street": 2.8, "tertiary": 5, "secondary": 5, "primary": 5,
         "trunk": 6, "motorway": 6}  # one width for the three main classes, or a new class of a road looks like evidence
CLASSES = ["ground"] + AREAS + list(LINES) + [k + " edge" for k in LINES]
NUMBER = {k: i for i, k in enumerate(CLASSES)}
SMALL = {"path", "service", "street"}  # their width changes apart from the larger roads
WIDTHS = (.5, .6, .7, .85, 1, 1.2, 1.4, 1.7, 2)


def picture(file):
    return np.asarray(Image.open(file).convert("RGB").resize((N, N), Image.BOX), "f4").reshape(-1, 3)


def size(p):
    x, y = p[0][:, 0], p[0][:, 1]
    return abs(float(x @ np.roll(y, 1) - y @ np.roll(x, 1))) / 2


class Tile:
    def __init__(self, rows):
        big = N * S
        self.t0 = np.array([r[0] for r in rows])
        self.t1 = np.array([r[1] for r in rows])
        rank = {k: i for i, k in enumerate(LINES)}
        order = [(2, rank[c]) if not area else (1, 0) if c == "building" else (0, -size(rings)) for _, _, c, area, rings in rows]
        self.items = [(i, rows[i][2], rows[i][3], [[(a * big, b * big) for a, b in ring] for ring in rows[i][4]])
                      for i in sorted(range(len(rows)), key=lambda i: order[i])]
        self.cell = (np.arange(big)[:, None] // S * N + np.arange(big)[None] // S).ravel() * len(CLASSES)
        self.square = (np.arange(N)[:, None] // B * (N // B) + np.arange(N)[None] // B).ravel()
        self.wide = [1.0, 1.0]  # small roads, large roads
        self.ground = None

    def layers(self, day):
        """The share of each class in each pixel of the picture on this day."""
        im = Image.new("L", (N * S, N * S), 0)
        d = ImageDraw.Draw(im)
        alive = (self.t0 <= day) & (self.t1 > day)
        now = [q for q in self.items if alive[q[0]]]
        wide = {c: LINES[c] * self.wide[c not in SMALL] for c in LINES}
        for _, c, area, p in now:
            if area and len(p) == 1:
                d.polygon(p[0], fill=NUMBER[c])
            elif area:  # with holes: what lies below stays visible in them
                mask = Image.new("1", im.size, 0)
                m = ImageDraw.Draw(mask)
                m.polygon(p[0], fill=1)
                for hole in p[1:]:
                    m.polygon(hole, fill=0)
                im.paste(NUMBER[c], mask=mask)
        for _, c, area, p in now:
            if not area and LINES[c] > 2:
                d.line(p[0], fill=NUMBER[c + " edge"], width=round((wide[c] + 1.4) * S * N / 256), joint="curve")
        for _, c, area, p in now:
            if not area:
                d.line(p[0], fill=NUMBER[c], width=max(1, round(wide[c] * S * N / 256)), joint="curve")
        flat = np.asarray(im).ravel()
        return np.bincount(self.cell + flat, minlength=N * N * len(CLASSES)).reshape(N * N, -1).astype("f4") / (S * S)

    def fit(self, pic, day):
        """The error of each pixel (0 to 1), the layers, the colors, and the names of the layers."""
        a = self.layers(day)
        used = a.any(0)
        used[0] = True
        a, clip = a[:, used], SET["clip"] ** 2
        w, usual = np.ones(len(pic), "f4"), np.median(pic, 0)
        many = self.ground is not None and len(self.ground) > 1
        if many:
            rest, g = a[:, 1:], a[:, :1]
            pick = ((pic[:, None] - self.ground[None]) ** 2).sum(2).argmin(1)
        for _ in range(4):
            if many:
                rw, goal = rest * w[:, None], pic - g * self.ground[pick]
                c = np.linalg.solve(rw.T @ rest + np.eye(rest.shape[1], dtype="f4") * .5, rw.T @ goal + .5 * usual)
                left = pic - rest @ c
                each = np.stack([((left - g * k) ** 2).sum(1) for k in self.ground], 1)
                pick = each.argmin(1)
                e = each[np.arange(len(pick)), pick]
            else:
                aw = a * w[:, None]
                c = np.linalg.solve(aw.T @ a + np.eye(a.shape[1], dtype="f4") * .5, aw.T @ pic + .5 * usual)
                e = ((pic - a @ c) ** 2).sum(1)
            w = (e < clip).astype("f4") + 1e-3
        if many:
            c = np.vstack([self.ground[0], c])
        return np.minimum(e, clip) / clip, a, c, [k for k, u in zip(CLASSES, used) if u]

    def loss(self, pic, day):
        """The unexplained part of each square of the picture, in lost pixels."""
        return np.bincount(self.square, self.fit(pic, day)[0], (N // B) ** 2)

    def find_ground(self, pic, day):
        """The colors that fill large parts of the ground: land, sea, or an area that the source table does not have."""
        self.ground = None
        _, a, c, names = self.fit(pic, day)
        free = pic[a[:, 0] > .99]
        taken = [c[i] for i, k in enumerate(names) if k in ("building", "street")]
        found = []
        while len(free) and len(found) < SET["grounds"]:
            key = (free // 6).astype(int) @ [10000, 100, 1]
            v, n = np.unique(key, return_counts=True)
            color = np.median(free[key == v[n.argmax()]], 0)
            near = (np.abs(free - color).max(1) < 9)
            if near.sum() < .015 * N * N:
                break
            if not any(np.abs(color - t).max() < 9 for t in taken):
                found.append(color)
            free = free[~near]
        self.ground = np.array(found, "f4") if len(found) > 1 else None

    def curve(self, pic):
        """The loss of each square on many days: {day: array}."""
        few = {d: self.loss(pic, d) for d in range(FIRST, LAST + 1, 360)}
        near = best_of(few)
        if SET["grounds"] > 1:
            self.find_ground(pic, near)
        for _ in range(2):
            for which in (1, 0):
                def try_width(w):
                    self.wide[which] = w
                    return self.loss(pic, near).sum()
                self.wide[which] = min(WIDTHS, key=try_width)
        got = {d: self.loss(pic, d) for d in range(FIRST, LAST + 1, 45)}
        total = score(got)
        for best in sorted(total, key=total.get)[:4]:
            for d in range(max(FIRST, best - 60), min(LAST, best + 60) + 1, 6):
                if d not in got:
                    got[d] = self.loss(pic, d)
        best = best_of(got)
        for d in range(max(FIRST, best - 12), min(LAST, best + 12) + 1, 2):
            if d not in got:
                got[d] = self.loss(pic, d)
        return got


def score(got, cap=None):
    """One number for each day. A square can say at most `cap` lost pixels against a day."""
    days = sorted(got)
    m = np.array([got[d] for d in days])
    m = np.minimum(m - m.min(0), cap or SET["cap"]).sum(1)
    return dict(zip(days, m.tolist()))


def best_of(got):
    total = score(got)
    return min(total, key=total.get)


def answer(got, cap=None, heat=None):
    """(best day, first and last day of the window). The window holds 80% of the belief."""
    total = score(got, cap)
    days = np.array(sorted(total))
    loss = np.array([total[d] for d in days])
    edges = np.concatenate([[days[0]], (days[1:] + days[:-1]) / 2, [days[-1]]])
    belief = np.exp(-(loss - loss.min()) / (heat or SET["heat"])) * np.diff(edges)
    share = np.cumsum(belief) / belief.sum()
    at = lambda q: int(days[min(len(days) - 1, int(np.searchsorted(share, q)))])
    return at(.5), at(.1), at(.9)
