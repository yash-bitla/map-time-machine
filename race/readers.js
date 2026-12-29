// The three ways to load one view. Runs in the browser. ours and tiles also run in Node.
// Each gives { rows }: the things of the view on its date, decoded and filtered.
import { PMTiles, SharedPromiseCache } from 'pmtiles';
import { VectorTile } from '@mapbox/vector-tile';
import { PbfReader } from 'pbf';
import { Reader, parseWkb } from '../web/reader.js';

const period = (list, t) => list.files.find(f => f.a <= t && t < f.b) ?? list.files.at(-1);
const inside = (b, [x0, y0, x1, y1]) => b[0] <= x1 && b[2] >= x0 && b[1] <= y1 && b[3] >= y0;

export async function ours(range, v, how = { gap: 4096 }) {
  const r = new Reader(range, how);
  const { rows } = await r.view(v.box, v.t / 1e6);
  for (const x of rows) void x.tags; // the tags are decoded on first use, so use them here
  return { rows, rounds: r.log.length, log: r.log };
}

// rangeOf(file) gives a function (start, end) => bytes, like the reader of our format.
export async function tiles(rangeOf, list, v, look = () => {}) {
  const f = period(list, v.t / 1e6), range = rangeOf(f.file), t = v.t / 1e6;
  const file = new PMTiles({
    getKey: () => f.file,
    getBytes: async (at, n) => { const b = await range(at, at + n); return { data: b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength) }; },
  }, new SharedPromiseCache(1000));
  const z = (await file.getHeader()).maxZoom, n = 2 ** z;
  const col = x => (x + 180) / 360 * n;
  const row = y => (1 - Math.asinh(Math.tan(y * Math.PI / 180)) / Math.PI) / 2 * n;
  const [x0, y0, x1, y1] = v.box, jobs = [];
  for (let x = Math.floor(col(x0)); x <= Math.floor(col(x1)); x++) {
    for (let y = Math.floor(row(y1)); y <= Math.floor(row(y0)); y++) jobs.push(file.getZxy(z, x, y).then(r => [x, y, r]));
  }
  const rows = new Map();
  for (const [tx, ty, r] of await Promise.all(jobs)) {
    if (!r) continue;
    look(r.data);
    const layer = new VectorTile(new PbfReader(new Uint8Array(r.data))).layers.osm;
    for (let i = 0; i < layer.length; i++) {
      const f = layer.feature(i), p = f.properties;
      if (p['@t0'] > t || p['@t1'] <= t) continue;
      const parts = f.loadGeometry(), e = layer.extent;
      const b = [Infinity, Infinity, -Infinity, -Infinity];
      for (const part of parts) for (const q of part) {
        if (q.x < b[0]) b[0] = q.x; if (q.y < b[1]) b[1] = q.y;
        if (q.x > b[2]) b[2] = q.x; if (q.y > b[3]) b[3] = q.y;
      }
      if (b[2] / e + tx < col(x0) || b[0] / e + tx > col(x1) || b[3] / e + ty < row(y1) || b[1] / e + ty > row(y0)) continue;
      const have = rows.get(f.id); // a thing on a tile edge has a part in each tile
      if (have) have.parts.push(...parts); else rows.set(f.id, { id: f.id, tags: p, parts });
    }
  }
  return { rows: [...rows.values()] };
}

export async function duck(con, url, list, v) {
  const [x0, y0, x1, y1] = v.box, f = period(list, v.t / 1e6);
  const got = await con.query(`SELECT osm_type, osm_id, tags, geom FROM read_parquet('${url(f.file)}')
    WHERE xmin <= ${x1} AND xmax >= ${x0} AND ymin <= ${y1} AND ymax >= ${y0} AND t0 <= ${v.t} AND t1 > ${v.t}`);
  const cols = ['osm_type', 'osm_id', 'tags', 'geom'].map(c => got.getChild(c)), rows = [];
  for (let i = 0; i < got.numRows; i++) {
    const geomBytes = cols[3].get(i), g = parseWkb(geomBytes, 0);
    if (!inside(g.box, v.box)) continue; // the file has 32-bit boxes, which are a little larger
    const text = cols[2].get(i);
    rows.push({ way: cols[0].get(i) === 'way', id: Number(cols[1].get(i)), ...g, geomBytes, text, tags: JSON.parse(text) });
  }
  return { rows };
}
