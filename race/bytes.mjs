// Bytes of ours and of the tiles, for all views, without a browser. DuckDB is counted in race/run.mjs.
// Usage: node race/bytes.mjs tune mumbai out.json ours ours_rounded tiles_14_0 tiles_15_2.8
import { openSync, readSync, readFileSync, writeFileSync } from 'node:fs';
import { crc32, gzipSync, zstdCompressSync, constants } from 'node:zlib';
import { ours, tiles } from './readers.js';

const [set, city, out, ...names] = process.argv.slice(2);
const data = f => new URL(`../data/${city}/${f}`, import.meta.url);
const views = JSON.parse(readFileSync(data(`views${process.env.VIEWS ?? ''}.json`))).map((v, i) => ({ ...v, i })).filter(v => v.set === set);
const median = a => { a = [...a].sort((x, y) => x - y); const m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
const chosen = JSON.parse(readFileSync(new URL('chosen.json', import.meta.url)))[city];
const files = new Map();
let bytes, requests;
const rangeOf = f => {
  if (!files.has(f)) files.set(f, openSync(data(f)));
  return async (a, b) => { const u = new Uint8Array(b - a), n = readSync(files.get(f), u, 0, b - a, a); bytes += n; requests++; return u.subarray(0, n); };
};
const zstd = b => zstdCompressSync(b, { params: { [constants.ZSTD_c_compressionLevel]: 12 } }).length;
const sum = r => crc32(r.geomBytes, crc32(r.tagBytes, crc32(`${r.way ? 'way' : 'node'} ${r.id} `)));
const results = {};
for (const name of names) {
  const dir = typeof chosen[name] === 'string' ? chosen[name] : name;
  const list = /^(ours|new|cold)/.test(name) ? null : JSON.parse(readFileSync(data(`race/${dir}/list.json`)));
  const r = results[name] = [];
  // Second race: the page has the list of each format from the start, and its bytes count.
  let how, listed = 0;
  if (/^(new|cold)/.test(name)) {
    const { file, gap, hole } = chosen.new, head = Buffer.from(await rangeOf(file)(0, 80));
    how = { gap, hole, most: 6, first: 8192 };
    if (name === 'new') { listed = 80 + head.readUInt32LE(4) + Number(head.readBigUInt64LE(72)); how.list = await rangeOf(file)(0, listed); }
  } else if (list) listed = gzipSync(readFileSync(data(`race/${dir}/list.json`))).length;
  for (const v of views) {
    bytes = requests = 0;
    let gz = 0, zs = 0;
    const { rows } = list ? await tiles(f => rangeOf(`race/${dir}/${f}`), list, v, b => { gz += gzipSync(Buffer.from(b)).length; zs += zstd(Buffer.from(b)); })
      : how ? await ours(rangeOf(chosen.new.file), v, how) : await ours(rangeOf(name === 'ours' ? 'test.mtm' : `race/${name}.mtm`), v);
    r.push({ i: v.i, area: v.area, period: v.period, km: v.km, bytes, listed, requests, ...(how && { sums: rows.map(sum).sort((a, b) => a - b) }), gz, zs, ids: rows.map(x => list ? x.id : x.id * 2 + x.way) });
  }
  console.log(city.padEnd(7), name.padEnd(14), `median ${(median(r.map(x => x.bytes)) / 1e3).toFixed(1)} KB, ${median(r.map(x => x.requests))} requests`,
    list ? `${(list.stored / 1e6).toFixed(0)} MB; tiles with ZSTD instead of gzip x ${(median(r.filter(x => x.gz).map(x => x.zs / x.gz))).toFixed(2)}` : '');
}
writeFileSync(out, JSON.stringify(results));
