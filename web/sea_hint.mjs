// Writes web/hint.js: the newest coast of each city, simplified to about 50 m. The page needs it only for a view with no coastline.
// Usage: node web/sea_hint.mjs     (needs data/<city>/f2.mtm)
import { existsSync, openSync, readSync, readFileSync, writeFileSync } from 'node:fs';
import { Reader, DAY } from './reader.js';
import { seaOf } from './sea.js';
import { HINT } from './hint.js';

const { end, cities } = JSON.parse(readFileSync(new URL('cities.json', import.meta.url)));
// "sea" in cities.json: about half a view of 5 km more than the page, but the coast must have no gap in it. A city with no sea has no such line.
const BOX = Object.fromEntries(Object.entries(cities).filter(([, c]) => c.sea).map(([id, c]) => [id, c.sea]));
const NEWEST = Date.parse(end) / 1000 / DAY - 1, STEP = .0005;
function simple(p) { // Douglas-Peucker
  const keep = new Set([0, p.length - 2]), todo = [[0, p.length - 2]];
  while (todo.length) {
    const [a, b] = todo.pop(), dx = p[b] - p[a], dy = p[b + 1] - p[a + 1], n = Math.hypot(dx, dy); let far = 0, at = -1;
    for (let i = a + 2; i < b; i += 2) {
      const d = n ? Math.abs((p[i] - p[a]) * dy - (p[i + 1] - p[a + 1]) * dx) / n : Math.hypot(p[i] - p[a], p[i + 1] - p[a + 1]);
      if (d > far) { far = d; at = i; }
    }
    if (far > STEP) { keep.add(at); todo.push([a, at], [at, b]); }
  }
  return [...keep].sort((a, b) => a - b).flatMap(i => [+p[i].toFixed(4), +p[i + 1].toFixed(4)]);
}
const out = {};
for (const [city, box] of Object.entries(BOX)) {
  if (!existsSync(new URL(`../data/${city}/f2.mtm`, import.meta.url))) { if (HINT[city]) out[city] = HINT[city]; console.log(city, 'no map file, not changed'); continue; }
  const fd = openSync(new URL(`../data/${city}/f2.mtm`, import.meta.url));
  const reader = new Reader(async (a, b) => { const u = new Uint8Array(b - a); return u.subarray(0, readSync(fd, u, 0, b - a, a)); }, { keep: 300 });
  const coast = async day => { // in small squares, because a whole city does not fit in memory
    const found = new Map(), N = 10, w = (box[2] - box[0]) / N, h = (box[3] - box[1]) / N;
    for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
      const { rows } = await reader.view([box[0] + i * w, box[1] + j * h, box[0] + (i + 1) * w, box[1] + (j + 1) * h], day * DAY);
      for (const r of rows) if (r.tags.natural === 'coastline') found.set(`${r.way} ${r.id}`, r);
    }
    return [...found.values()];
  };
  const shapes = seaOf(await coast(NEWEST), box, NEWEST);
  if (!shapes?.length) throw new Error(`${city}: the coast has a gap`);
  let since = 13879; // the first month with a coastline in the data
  while (!(await coast(since)).length) since += 30;
  out[city] = { since, shapes: shapes.map(s => ({ ring: simple(s.ring), sea: s.sea })).filter(s => s.ring.length > 6) };
  console.log(city, 'since day', since, 'shapes', out[city].shapes.length, 'points', out[city].shapes.reduce((n, s) => n + s.ring.length / 2, 0));
}
const text = `// Made by sea_hint.mjs. Map data © OpenStreetMap contributors, ODbL.\nexport const HINT = ${JSON.stringify(out)};\n`;
writeFileSync(new URL('hint.js', import.meta.url), text);
console.log('hint.js', text.length, 'bytes');
