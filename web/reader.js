// Reads the Map Time Machine formats 1 (dig/mtm.py) and 2 (capsule/pack.py) by byte ranges. Runs in the browser and in Node.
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

// Format 2, see capsule/pack.py.
function decodePiece2(buf, d0, words) {
  let raw, p;
  const num = () => { let v = 0, m = 1, b; do { b = raw[p++]; v += (b & 127) * m; m *= 128; } while (b > 127); return v; };
  const signed = () => { const z = num(); return z % 2 ? -(z + 1) / 2 : z / 2; };
  const open = (bytes, k) => { // the two numbers and the start of each of the k streams of a group
    raw = bytes; p = 0;
    const n = num(), m = num(), at = Array.from({ length: k }, num);
    for (let i = 0, a = p; i < k; i++) { const len = at[i]; at[i] = a; a += len; }
    return [n, m, [...at, bytes.length]];
  };
  let groups;
  if (buf[0] === 1) {
    raw = decompress(buf.subarray(1)); p = 0;
    const a = num(), b = num();
    groups = [raw.subarray(p, p + a), raw.subarray(p + a, p + a + b), raw.subarray(p + a + b)];
  } else {
    raw = buf; p = 1;
    const a = num(), b = num();
    groups = [buf.subarray(p, p + a), buf.subarray(p + a, p + a + b), buf.subarray(p + a + b)].map(x => decompress(x));
  }

  const [n, m, at] = open(groups[0], 6);
  const flags = raw.subarray(at[0], at[1]);
  const list = (from, count, step) => { p = from; const v = new Array(count); for (let i = 0; i < count; i++) v[i] = step(); return v; };
  let last = 0, k = 0, same = 0;
  for (const f of flags) { k += f >> 1 & 1; same += f >> 2 & 1; }
  const ids = list(at[1], n, () => last += signed());
  const text = list(at[2], n, num);
  last = 0;
  const times = list(at[3], m, () => last += num());
  const t0 = list(at[4], k, num), t1 = list(at[5], k, num);

  const [, , ta] = open(groups[1], 3), utf = new TextDecoder();
  // Two characters, 3-7 and 8-127, point to a word.
  const text2 = (a, b) => utf.decode(raw.subarray(a, b)).replace(/[\x03-\x07][\x08-\x7f]/g, w => words[(w.charCodeAt(0) - 3) * 120 + w.charCodeAt(1) - 8]);
  const kinds = text2(ta[1], ta[2]).split('\x00').map(x => x.split('\x01'));
  const which = list(ta[0], text.reduce((a, b) => Math.max(a, b), 0) + 1, num);
  const values = text2(ta[2], ta[3]).split('\x00').map(x => x.split('\x01'));
  const col = new Map(), next = values.map(() => 0);
  for (const w of which) for (const key of kinds[w]) if (!col.has(key)) col.set(key, col.size);
  const pairs = which.map(w => kinds[w].map(key => { const c = col.get(key); return [key, values[c][next[c]++]]; }));

  const [, , sa] = open(groups[2], 6), shapes = [];
  const heads = [];
  p = sa[0];
  for (let i = 0; i < n - same; i++) {
    const h = num(), kind = h % 4, count = Math.floor(h / 4);
    heads.push([kind, kind > 1 ? Array.from({ length: count }, num) : [2]]);
  }
  const real = heads.filter(h => h[0]).length;
  last = 0; const fx = list(sa[1], real, () => last += signed());
  last = 0; const fy = list(sa[2], real, () => last += signed());
  let px = sa[3], py = sa[4], pr = sa[5], r = 0;
  for (const [kind, sizes] of heads) {
    if (!kind) {
      p = pr; const len = num(); pr = p + len;
      const geomBytes = raw.subarray(p, pr);
      shapes.push({ ...parseWkb(raw, p), geomBytes });
      continue;
    }
    let sx = fx[r], sy = fy[r++], fresh = true;
    const parts = [], box = [Infinity, Infinity, -Infinity, -Infinity];
    for (const s of sizes) {
      const count = s >> 1, stored = count - (s & 1), a = new Float64Array(2 * count);
      let x = sx, y = sy;
      p = px;
      for (let i = 0; i < stored; i++) { if (i || !fresh) x += signed(); if (!i) sx = x; a[2 * i] = x / 1e7; if (x < box[0]) box[0] = x; if (x > box[2]) box[2] = x; }
      px = p; p = py;
      for (let i = 0; i < stored; i++) { if (i || !fresh) y += signed(); if (!i) sy = y; a[2 * i + 1] = y / 1e7; if (y < box[1]) box[1] = y; if (y > box[3]) box[3] = y; }
      py = p;
      if (s & 1) { a[2 * count - 2] = a[0]; a[2 * count - 1] = a[1]; }
      parts.push(a); fresh = false;
    }
    shapes.push({ type: kind, parts, box: box.map(v => v / 1e7), get geomBytes() { return wkb(kind, parts); } });
  }

  const rows = [];
  for (let i = 0, j = 0, s = -1; i < n; i++) {
    if (!(flags[i] & 4)) s++;
    const g = shapes[s], own = pairs[text[i]], diary = flags[i] & 2;
    rows.push({
      way: (flags[i] & 1) === 1, id: ids[i], type: g.type, parts: g.parts, box: g.box,
      get geomBytes() { return g.geomBytes; },
      get tagBytes() {
        const s = own[0][0] === '\x02' ? own[0][1] : `{${own.map(([a, b]) => JSON.stringify(a) + ':' + JSON.stringify(b)).join()}}`;
        return new TextEncoder().encode(s);
      },
      get tags() {
        const v = own[0][0] === '\x02' ? JSON.parse(own[0][1]) : Object.fromEntries(own);
        Object.defineProperty(this, 'tags', { value: v }); return v;
      },
      t0: diary ? d0 * DAY + times[t0[j]] : -Infinity, t1: diary ? d0 * DAY + times[t1[j]] : Infinity,
    });
    if (diary) j++;
  }
  return rows;
}

function wkb(kind, parts) {
  const size = kind === 1 ? 21 : 9 + parts.reduce((a, x) => a + 8 * x.length, 0) + (kind === 3 ? 4 * (parts.length - 1) + 4 : 0);
  const out = new Uint8Array(size), dv = new DataView(out.buffer);
  let p = 5;
  out[0] = 1; dv.setUint32(1, kind, true);
  const count = v => { dv.setUint32(p, v, true); p += 4; };
  if (kind === 3) count(parts.length);
  for (const a of parts) {
    if (kind > 1) count(a.length / 2);
    for (const v of a) { dv.setFloat64(p, v, true); p += 8; }
  }
  return out;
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

// Join the ranges with the smallest holes until at most `most` requests are left. Never fill a hole larger than `hole`.
export function limit(ranges, gap, most, hole) {
  let out = merge(ranges, gap);
  if (out.length <= most) return out;
  const holes = out.slice(1).map((r, i) => r[0] - out[i][1]).filter(h => h <= hole).sort((a, b) => a - b);
  const size = holes[Math.min(out.length - most, holes.length) - 1];
  return size === undefined ? out : merge(ranges, size);
}

export class Reader {
  // fetchRange(start, end) gives a Uint8Array of [start, end). keep: how many pieces stay in memory.
  // first: bytes of the first request. If the root node of the index fits, it needs no request of its own.
  constructor(fetchRange, { gap = 0, keep = 4000, first = 512, most = Infinity, hole = 0, list = null } = {}) {
    // most, hole: see limit(). list: the first bytes of the file (header and root), if the page already has them.
    Object.assign(this, { fetchRange, gap, keep, first, most, hole, list, nodes: new Map(), pieces: new Map() });
    this.total = { bytes: 0, requests: 0 };
    this.log = []; // one entry per round trip: [[bytes of each request], ...]
  }

  async load(ranges, cache, decode) {
    const need = ranges.filter(r => !cache.has(r.at));
    if (!need.length) return;
    const jobs = limit(need, this.gap, this.most, this.hole);
    this.log.push(jobs.map(j => j[1] - j[0]));
    await Promise.all(jobs.map(async ([a, b, members]) => {
      const buf = await this.fetchRange(a, b);
      if (buf.length !== b - a) throw new Error(`asked for ${b - a} bytes, got ${buf.length}`);
      this.total.bytes += b - a; this.total.requests++;
      for (const r of members) cache.set(r.at, decode(buf.subarray(r.at - a, r.at - a + r.len), r));
    }));
  }

  open() {
    this.ready ??= (async () => {
      // In format 1 the root node has at most 16 entries, so the first 512 bytes hold the header and the root.
      let buf = this.list ?? await this.fetchRange(0, this.first), dv = new DataView(buf.buffer, buf.byteOffset);
      if (!this.list) { this.log.push([buf.length]); this.total.bytes += buf.length; this.total.requests++; }
      const magic = String.fromCharCode(...buf.subarray(0, 4));
      let head = { MTM1: 80, MTM2: 104, MTM3: 80 }[magic]; // room for 5 or 8 index levels
      this.second = magic > 'MTM2';
      if (!head) throw new Error('not an MTM file');
      this.box = [8, 16, 24, 32].map(p => dv.getFloat64(p, true));
      this.levels = Array.from({ length: (head - 40) / 8 }, (_, i) => Number(dv.getBigUint64(40 + i * 8, true))).filter(Boolean);
      if (this.second) { // the last number is the size of the word list, which is between the header and the root
        const size = Number(dv.getBigUint64(72, true)), all = head + size + dv.getUint32(4, true);
        if (all > buf.length) { // the first request was too small for the word list and the root
          const rest = await this.fetchRange(buf.length, all), both = new Uint8Array(all);
          both.set(buf); both.set(rest, buf.length);
          this.log.push([rest.length]); this.total.bytes += rest.length; this.total.requests++;
          buf = both; dv = new DataView(buf.buffer);
        }
        this.levels = [40, 48, 56, 64].map(p => Number(dv.getBigUint64(p, true))).filter(Boolean);
        this.words = new TextDecoder().decode(decompress(buf.subarray(80, 80 + size))).split('\x00');
        head += size;
      }
      this.piecesAt = head + this.levels.reduce((a, b) => a + b, 0);
      this.root = { at: head, len: dv.getUint32(4, true), box: this.box };
      if (head + this.root.len <= buf.length) this.nodes.set(head, this.node(decompress(buf.subarray(head, head + this.root.len))));
    })();
    return this.ready;
  }

  node(raw) {
    if (this.second) return this.node2(raw);
    const n = (raw.length - 9) / 16, first = Number(new DataView(raw.buffer, raw.byteOffset).getBigUint64(1, true));
    const col = [0, 2, 4, 6, 8, 10].map(o => unplanes(raw, 9 + o * n, n, 2));
    return { last: raw[0] === 1, first, col, len: unplanes(raw, 9 + 12 * n, n, 4) };
  }

  // Format 2, see capsule/index.py. A leaf has the cells and the periods of each block.
  node2(raw) {
    const dv = new DataView(raw.buffer, raw.byteOffset), last = raw[0] === 1, first = Number(dv.getBigUint64(1, true)), n = dv.getUint16(9, true);
    let pos = 11;
    const read = (count, width) => { pos += count * width; return unplanes(raw, pos - count * width, count, width); };
    const col = [0, 1, 2, 3, 4, 5].map(() => read(n, 2));
    if (!last) return { last, first, col, len: read(n, 4) };
    const cells = read(n, 2), periods = read(n, 2), sum = a => a.reduce((x, y) => x + y, 0), c = sum(cells);
    const wide = raw[pos++], sides = [0, 1, 2, 3].map(() => read(c, wide)), top = 256 ** wide - 1;
    const step = read(sum(periods) - n, 2), size = read(cells.reduce((a, x, i) => a + x * periods[i], 0), 4);
    const len = new Float64Array(n), blocks = [];
    for (let i = 0, at = 0, d = 0, s = 0; i < n; i++) {
      const C = cells[i], P = periods[i], days = [col[4][i]], own = new Float64Array(C * P); // own[period * C + cell]
      for (let k = 1; k < P; k++) days.push(days[k - 1] + step[d++]);
      for (let j = 0; j < C; j++) for (let k = 0, v = 0; k < P; k++) { const z = size[s++]; v += z % 2 ? -(z + 1) / 2 : z / 2; own[k * C + j] = v; }
      len[i] = sum(own);
      blocks.push({ days, own, sides: sides.map(x => x.subarray(at, at + C)) });
      at += C;
    }
    return { last, first, col, len, blocks, top };
  }

  // The pieces that a view needs. Reads the index only.
  async find([x0, y0, x1, y1], t) {
    await this.open();
    const day = Math.floor(t / DAY), want = [];
    let nodes = [this.root], levelAt = this.root.at;
    for (const size of this.levels) {
      levelAt += size;
      await this.load(nodes, this.nodes, buf => this.node(decompress(buf)));
      const below = [];
      for (const { at, box: [u0, v0, u1, v1] } of nodes) {
        const { last, first, col, len, blocks, top } = this.nodes.get(at);
        let pos = (last ? this.piecesAt : levelAt) + first;
        for (let i = 0; i < len.length; pos += len[i++]) {
          if (col[4][i] > day || col[5][i] <= day) continue;
          const b = [ungrid(col[0][i], u0, u1), ungrid(col[1][i], v0, v1), ungrid(col[2][i], u0, u1), ungrid(col[3][i], v0, v1)];
          if (b[0] > x1 || b[2] < x0 || b[1] > y1 || b[3] < y0) continue;
          if (blocks) { // format 2: the period of the day, and in it only the cells that touch the view
            const { days, own, sides } = blocks[i], C = sides[0].length;
            const sx = Math.max((b[2] - b[0]) / top, 1e-12), sy = Math.max((b[3] - b[1]) / top, 1e-12);
            let k = days.length - 1, p = pos;
            while (k > 0 && days[k] > day) k--;
            for (let j = 0; j < k * C; j++) p += own[j];
            for (let j = 0; j < C; p += own[k * C + j++]) {
              const c = [b[0] + sides[0][j] * sx, b[1] + sides[1][j] * sy, b[0] + sides[2][j] * sx, b[1] + sides[3][j] * sy];
              if (!own[k * C + j] || c[0] > x1 || c[2] < x0 || c[1] > y1 || c[3] < y0) continue;
              want.push({ at: p, len: own[k * C + j], box: c, d0: days[k], d1: days[k + 1] ?? col[5][i] });
            }
            continue;
          }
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
    await this.load(want, this.pieces, (buf, r) => this.second ? decodePiece2(buf, r.d0, this.words) : decodePiece(decompress(buf), r.d0));
    const [x0, y0, x1, y1] = box, rows = [], seen = new Set(); // format 2 has a thing twice if it crosses the border of two blocks
    for (const w of want) {
      const piece = this.pieces.get(w.at);
      this.pieces.delete(w.at); this.pieces.set(w.at, piece); // newest use last
      for (const r of piece) {
        if (r.t0 <= t && r.t1 > t && r.box[0] <= x1 && r.box[2] >= x0 && r.box[1] <= y1 && r.box[3] >= y0) {
          const key = r.id * 2 + r.way;
          if (!seen.has(key)) { seen.add(key); rows.push(r); }
        }
      }
    }
    for (const at of this.pieces.keys()) { if (this.pieces.size <= this.keep) break; this.pieces.delete(at); }
    return { rows, pieces: want };
  }
}

// expect: the size of the file that the caller knows. Another size means that the file changed.
export function httpRange(url, expect = 0) {
  const range = async (a, b) => {
    // Without no-store, Chrome lets requests for the same file wait for each other. The reader has its own cache.
    const res = await fetch(url, { cache: 'no-store', headers: { Range: `bytes=${a}-${b - 1}` } });
    if (res.status !== 206) throw new Error(`the server must support byte ranges (status ${res.status})`);
    range.size = +res.headers.get('Content-Range')?.split('/')[1] || 0; // 0: another host does not show this header
    if (expect && range.size && range.size !== expect) throw Object.assign(new Error('the map file changed'), { changed: true });
    return new Uint8Array(await res.arrayBuffer());
  };
  return range;
}
