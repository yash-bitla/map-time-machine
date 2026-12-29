// Reads the Map Time Machine format (stage1/mtm.py) by byte ranges. Runs in the browser and in Node.
import { decompress } from './vendor/fzstd.js';

export const DAY = 86400;
const STEPS = 65535;

// All first bytes, then all second bytes, and so on, back to numbers.
function unplanes(raw, pos, n, width) {
  const out = new Float64Array(n);
  for (let b = width - 1; b >= 0; b--) for (let i = 0; i < n; i++) out[i] = out[i] * 256 + raw[pos + b * n + i];
  return out;
}
const ungrid = (q, u, v) => (q === STEPS ? v : q === 0 ? u : u + q * Math.max((v - u) / STEPS, 1e-12));

// WKB to { type, parts: [Float64Array of x, y, ...], box }. Rings of a polygon are parts.
export function parseWkb(raw, start) {
  const dv = new DataView(raw.buffer, raw.byteOffset);
  const parts = [], box = [Infinity, Infinity, -Infinity, -Infinity];
  let p = start;
  const points = n => {
    const a = new Float64Array(2 * n);
    for (let i = 0; i < n; i++, p += 16) {
      const x = a[2 * i] = dv.getFloat64(p, true), y = a[2 * i + 1] = dv.getFloat64(p + 8, true);
      if (x < box[0]) box[0] = x; if (y < box[1]) box[1] = y;
      if (x > box[2]) box[2] = x; if (y > box[3]) box[3] = y;
    }
    parts.push(a);
  };
  const count = () => { p += 4; return dv.getUint32(p - 4, true); };
  const shape = () => {
    if (raw[p] !== 1) throw new Error('big-endian WKB');
    p += 1;
    const type = count();
    if (type === 1) points(1);
    else if (type === 2) points(count());
    else if (type === 3) for (let r = count(); r > 0; r--) points(count());
    else if (type >= 4 && type <= 7) for (let k = count(); k > 0; k--) shape();
    else throw new Error('WKB type ' + type);
    return type;
  };
  const type = shape();
  return { type, parts, box };
}

function decodePiece(raw, d0) {
  const dv = new DataView(raw.buffer, raw.byteOffset);
  const n = dv.getUint32(0, true), k = dv.getUint32(4, true);
  let pos = 8 + n;
  // Ids need more than 32 bits. Every step stays below 2^53, so doubles are exact.
  const z = unplanes(raw, pos, n, 8); pos += 8 * n;
  const nt = unplanes(raw, pos, n, 4); pos += 4 * n;
  const ng = unplanes(raw, pos, n, 4); pos += 4 * n;
  const t0 = unplanes(raw, pos, k, 4); pos += 4 * k;
  const t1 = unplanes(raw, pos, k, 4); pos += 4 * k;
  let g = pos; for (let i = 0; i < n; i++) g += nt[i];
  const rows = [], text = new TextDecoder();
  for (let i = 0, id = 0, t = pos; i < n; i++) {
    id += z[i] % 2 ? -(z[i] + 1) / 2 : z[i] / 2;
    const j = i - (n - k), tagBytes = raw.subarray(t, t + nt[i]);
    rows.push({
      way: raw[8 + i] === 1, id, ...parseWkb(raw, g), tagBytes, geomBytes: raw.subarray(g, g + ng[i]),
      get tags() { const v = JSON.parse(text.decode(this.tagBytes)); Object.defineProperty(this, 'tags', { value: v }); return v; },
      t0: j < 0 ? -Infinity : d0 * DAY + t0[j], t1: j < 0 ? Infinity : d0 * DAY + t1[j],
    });
    t += nt[i]; g += ng[i];
  }
  return rows;
}

// Join ranges with a small hole between them into one request. Returns [start, end, members].
export function merge(ranges, gap) {
  const out = [];
  for (const r of [...ranges].sort((a, b) => a.at - b.at)) {
    const last = out[out.length - 1];
    if (last && r.at - last[1] <= gap) { last[1] = Math.max(last[1], r.at + r.len); last[2].push(r); }
    else out.push([r.at, r.at + r.len, [r]]);
  }
  return out;
}

export class Reader {
  // fetchRange(start, end) gives a Uint8Array of [start, end). keep: how many pieces stay in memory.
  constructor(fetchRange, { gap = 0, keep = 4000 } = {}) {
    Object.assign(this, { fetchRange, gap, keep, nodes: new Map(), pieces: new Map() });
    this.total = { bytes: 0, requests: 0 };
    this.log = []; // one entry per round trip: [[bytes of each request], ...]
  }

  async load(ranges, cache, decode) {
    const need = ranges.filter(r => !cache.has(r.at));
    if (!need.length) return;
    const jobs = merge(need, this.gap);
    this.log.push(jobs.map(j => j[1] - j[0]));
    await Promise.all(jobs.map(async ([a, b, members]) => {
      const buf = await this.fetchRange(a, b);
      if (buf.length !== b - a) throw new Error(`asked for ${b - a} bytes, got ${buf.length}`);
      this.total.bytes += b - a; this.total.requests++;
      for (const r of members) cache.set(r.at, decode(decompress(buf.subarray(r.at - a, r.at - a + r.len)), r));
    }));
  }

  open() {
    this.ready ??= (async () => {
      // The root node has at most 16 entries, so the first 512 bytes hold the header and the root.
      const buf = await this.fetchRange(0, 512), dv = new DataView(buf.buffer, buf.byteOffset);
      this.log.push([512]); this.total.bytes += 512; this.total.requests++;
      const head = { MTM1: 80, MTM2: 104 }[String.fromCharCode(...buf.subarray(0, 4))]; // room for 5 or 8 index levels
      if (!head) throw new Error('not an MTM file');
      this.box = [8, 16, 24, 32].map(p => dv.getFloat64(p, true));
      this.levels = Array.from({ length: (head - 40) / 8 }, (_, i) => Number(dv.getBigUint64(40 + i * 8, true))).filter(Boolean);
      this.piecesAt = head + this.levels.reduce((a, b) => a + b, 0);
      this.root = { at: head, len: dv.getUint32(4, true), box: this.box };
      if (head + this.root.len <= 512) this.nodes.set(head, this.node(decompress(buf.subarray(head, head + this.root.len))));
    })();
    return this.ready;
  }

  node(raw) {
    const n = (raw.length - 9) / 16, first = Number(new DataView(raw.buffer, raw.byteOffset).getBigUint64(1, true));
    const col = [0, 2, 4, 6, 8, 10].map(o => unplanes(raw, 9 + o * n, n, 2));
    return { last: raw[0] === 1, first, col, len: unplanes(raw, 9 + 12 * n, n, 4) };
  }

  // The pieces that a view needs. Reads the index only.
  async find([x0, y0, x1, y1], t) {
    await this.open();
    const day = Math.floor(t / DAY), want = [];
    let nodes = [this.root], levelAt = this.root.at;
    for (const size of this.levels) {
      levelAt += size;
      await this.load(nodes, this.nodes, raw => this.node(raw));
      const below = [];
      for (const { at, box: [u0, v0, u1, v1] } of nodes) {
        const { last, first, col, len } = this.nodes.get(at);
        let pos = (last ? this.piecesAt : levelAt) + first;
        for (let i = 0; i < len.length; pos += len[i++]) {
          if (col[4][i] > day || col[5][i] <= day) continue;
          const b = [ungrid(col[0][i], u0, u1), ungrid(col[1][i], v0, v1), ungrid(col[2][i], u0, u1), ungrid(col[3][i], v0, v1)];
          if (b[0] > x1 || b[2] < x0 || b[1] > y1 || b[3] < y0) continue;
          (last ? want : below).push({ at: pos, len: len[i], box: b, d0: col[4][i], d1: col[5][i] });
        }
      }
      nodes = below;
    }
    return want;
  }

  // Everything that is on the map in the box at second t.
  async view(box, t) {
    const want = await this.find(box, t);
    await this.load(want, this.pieces, (raw, r) => decodePiece(raw, r.d0));
    const [x0, y0, x1, y1] = box, rows = [];
    for (const w of want) {
      const piece = this.pieces.get(w.at);
      this.pieces.delete(w.at); this.pieces.set(w.at, piece); // newest use last
      for (const r of piece) {
        if (r.t0 <= t && r.t1 > t && r.box[0] <= x1 && r.box[2] >= x0 && r.box[1] <= y1 && r.box[3] >= y0) rows.push(r);
      }
    }
    for (const at of this.pieces.keys()) { if (this.pieces.size <= this.keep) break; this.pieces.delete(at); }
    return { rows, pieces: want };
  }
}

export function httpRange(url) {
  return async (a, b) => {
    // Without no-store, Chrome lets requests for the same file wait for each other. The reader has its own cache.
    const res = await fetch(url, { cache: 'no-store', headers: { Range: `bytes=${a}-${b - 1}` } });
    if (res.status !== 206) throw new Error(`the server must support byte ranges (status ${res.status})`);
    return new Uint8Array(await res.arrayBuffer());
  };
}
