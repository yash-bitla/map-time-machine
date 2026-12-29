// The sea in a view. OSM has no sea shape, only coastlines: land is on the left of the line, water on the right.

const inside = (ring, x, y) => {
  let yes = false;
  for (let i = 0, j = ring.length - 2; i < ring.length; j = i, i += 2)
    if ((ring[i + 1] > y) !== (ring[j + 1] > y) && x < (ring[j] - ring[i]) * (y - ring[i + 1]) / (ring[j + 1] - ring[i + 1]) + ring[i]) yes = !yes;
  return yes;
};
const area = r => { let a = 0; for (let i = 0, j = r.length - 2; i < r.length; j = i, i += 2) a += r[j] * r[i + 1] - r[i] * r[j + 1]; return a / 2; }; // above 0: against the clock

// Join lines where one ends and the next starts.
function chains(lines) {
  const key = (l, i) => `${l[i]},${l[i + 1]}`, from = new Map(), into = new Set(), out = [];
  for (const l of lines) { const k = key(l, 0); if (!from.has(k)) from.set(k, []); from.get(k).push(l); into.add(key(l, l.length - 2)); }
  const used = new Set(), follow = first => {
    const all = [];
    for (let l = first; l; l = from.get(key(l, l.length - 2))?.find(n => !used.has(n))) { used.add(l); for (let i = all.length ? 2 : 0; i < l.length; i++) all.push(l[i]); }
    out.push(all);
  };
  for (const l of lines) if (!used.has(l) && !into.has(key(l, 0))) follow(l);
  for (const l of lines) if (!used.has(l)) follow(l); // rings
  return out;
}

// The part of the step a to b inside the box, as two fractions of the step.
function clip(ax, ay, bx, by, [x0, y0, x1, y1]) {
  let s = 0, e = 1;
  for (const [d, q] of [[ax - bx, ax - x0], [bx - ax, x1 - ax], [ay - by, ay - y0], [by - ay, y1 - ay]]) {
    if (d === 0) { if (q < 0) return null; } else if (d < 0) s = Math.max(s, q / d); else e = Math.min(e, q / d);
  }
  return s < e ? [s, e] : null;
}

// Returns shapes to fill in this order: [{ ring, sea }]. An empty list is all land. null: the coastline has a gap here, so nobody knows.
// hint: { since, shapes } for a view with no coastline, see sea_hint.mjs.
export function seaOf(rows, box, day, hint) {
  const [x0, y0, x1, y1] = box, w = x1 - x0, h = y1 - y0, lines = [];
  for (const r of rows) if (r.tags.natural === 'coastline' && r.type !== 1) for (const p of r.parts) if (p.length > 2) lines.push(p);
  const rings = [], cuts = [];
  for (const c of chains(lines)) {
    const closed = c[0] === c[c.length - 2] && c[1] === c[c.length - 1], pieces = [];
    let now = null;
    for (let i = 2; i < c.length; i += 2) {
      const ax = c[i - 2], ay = c[i - 1], bx = c[i], by = c[i + 1], k = clip(ax, ay, bx, by, box);
      if (!k) { now = null; continue; }
      if (!now || k[0] > 0) pieces.push(now = { line: [ax + (bx - ax) * k[0], ay + (by - ay) * k[0]], enters: k[0] > 0, leaves: false });
      now.line.push(ax + (bx - ax) * k[1], ay + (by - ay) * k[1]);
      if (k[1] < 1) { now.leaves = true; now = null; }
    }
    if (!pieces.length) continue;
    if (closed && pieces.length === 1 && !pieces[0].enters && !pieces[0].leaves) { rings.push(c); continue; }
    if (closed && pieces.length > 1 && !pieces[0].enters && !pieces.at(-1).leaves) { // the ring starts inside the box
      const last = pieces.pop(); pieces[0] = { line: [...last.line, ...pieces[0].line.slice(2)], enters: last.enters, leaves: pieces[0].leaves };
    }
    if (pieces.some(p => !p.enters || !p.leaves)) return null;
    cuts.push(...pieces.map(p => p.line));
  }
  const whole = [x0, y0, x0, y1, x1, y1, x1, y0], shapes = [];
  if (cuts.length) {
    // Places on the border of the box, with the clock: left side up, top, right side down, bottom. The sea is on the right hand all the way.
    const place = (x, y) => {
      const d = [(x - x0) / w, (y1 - y) / h, (x1 - x) / w, (y - y0) / h].map(Math.abs), side = d.indexOf(Math.min(...d));
      return side + [(y - y0) / h, (x - x0) / w, (y1 - y) / h, (x1 - x) / w][side];
    };
    const ends = cuts.map(l => ({ l, a: place(l[0], l[1]), b: place(l[l.length - 2], l[l.length - 1]) })), left = new Set(ends);
    const ahead = (a, b) => (b - a + 4) % 4;
    while (left.size) {
      const first = left.values().next().value, ring = [];
      for (let c = first; ;) {
        left.delete(c); for (const v of c.l) ring.push(v);
        const next = ends.reduce((m, n) => (ahead(c.b, n.a) < ahead(c.b, m.a) ? n : m));
        for (let k = Math.floor(c.b) + 1; k - c.b < ahead(c.b, next.a); k++) ring.push(whole[(k % 4) * 2], whole[(k % 4) * 2 + 1]);
        if (next === first) break;
        if (!left.has(next)) return null; // two lines cross: an error in the map of that day
        c = next;
      }
      shapes.push({ ring, sea: true });
    }
  } else if (rings.some(r => area(r) > 0)) shapes.push({ ring: whole, sea: true }); // an island has water all around
  else if (!rings.length && hint && day >= hint.since) {
    // No coastline at all: open sea or dry land. If the coast of today is in the middle of the view, that day has a gap.
    const middle = [x0 + w * .15, y0 + h * .15, x1 - w * .15, y1 - h * .15];
    for (const s of hint.shapes) for (let i = 0, j = s.ring.length - 2; i < s.ring.length; j = i, i += 2) if (clip(s.ring[j], s.ring[j + 1], s.ring[i], s.ring[i + 1], middle)) return null;
    let sea = false;
    for (const s of hint.shapes) if (inside(s.ring, (x0 + x1) / 2, (y0 + y1) / 2)) sea = s.sea;
    if (sea) shapes.push({ ring: whole, sea: true });
  }
  rings.sort((a, b) => Math.abs(area(b)) - Math.abs(area(a)));
  const all = [...shapes, ...rings.map(ring => ({ ring, sea: area(ring) < 0 }))];
  // If most houses and roads are in the sea, a part of the coast was missing on that day.
  let dry = 0, wet = 0;
  for (const r of all.length ? rows : []) if (r.type !== 1 && (r.tags.building || r.tags.highway) && !r.tags.bridge) {
    const p = r.parts[0], i = (p.length >> 2) * 2, x = p[i], y = p[i + 1];
    if (x < x0 || x > x1 || y < y0 || y > y1) continue;
    if (all.reduce((sea, s) => (inside(s.ring, x, y) ? s.sea : sea), false)) wet++; else dry++;
  }
  return wet >= 5 && wet > dry ? null : all;
}
export { inside };
