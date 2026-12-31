// Where do the bytes of a view go? Usage: node capsule/waste.mjs la file.mtm     Means over the tuning views, by size of the cell.
import { openSync, readSync, readFileSync } from 'node:fs';
import { Reader } from '../web/reader.js';
const [city, f] = process.argv.slice(2);
const views = JSON.parse(readFileSync(new URL(`../data/${city}/views.json`, import.meta.url))).filter(v => v.set === 'tune');
const fd = openSync(f), range = async (a, b) => { const u = new Uint8Array(b - a); return u.subarray(0, readSync(fd, u, 0, b - a, a)); };
const H = {}, add = (k, o) => { H[k] ??= {}; for (const j in o) H[k][j] = (H[k][j] ?? 0) + o[j] / views.length; };
for (const v of views) {
  const r = new Reader(range, { gap: 0, first: 8192 }), t = v.t / 1e6, [x0, y0, x1, y1] = v.box;
  const { pieces } = await r.view(v.box, t);
  add('index', { pieces: r.nodes.size, bytes: r.log.slice(0, -1).flat().reduce((a, b) => a + b, 0) });
  for (const p of pieces) {
    const km = Math.max((p.box[2] - p.box[0]) * 105, (p.box[3] - p.box[1]) * 111), x = r.pieces.get(p.at);
    const now = x.filter(q => q.t0 <= t && q.t1 > t);
    add(km < .5 ? 'cell < 0.5 km' : km < 1 ? 'cell < 1 km' : km < 2 ? 'cell < 2 km' : km < 5 ? 'cell < 5 km' : 'cell > 5 km', {
      pieces: 1, bytes: p.len, rows: x.length, alive: now.length,
      used: now.filter(q => q.box[0] <= x1 && q.box[2] >= x0 && q.box[1] <= y1 && q.box[3] >= y0).length });
  }
}
for (const k in H) for (const j in H[k]) H[k][j] = +H[k][j].toFixed(1);
console.log(city, f.split('/').at(-1)); console.table(H);
