// Bytes, requests and a time estimate of files in format 2 on the tuning views, and a check of each answer.
// Usage: node capsule/tune.mjs mumbai file.mtm [more.mtm ...]     GAPS=2048 HOLES=0,8192,32768
// The header and the root of the index come with the page: no trip, but their bytes count.
import { openSync, readSync, readFileSync, statSync } from 'node:fs';
import { crc32 } from 'node:zlib';
import { ours } from '../race/readers.js';

const [city, ...files] = process.argv.slice(2);
const data = f => new URL(`../data/${city}/${f}`, import.meta.url);
const views = JSON.parse(readFileSync(data('truth.json'))).map((v, i) => ({ ...v, i })).filter(v => v.set === 'tune');
const rival = new Map(JSON.parse(readFileSync(data('race/tune.json'))).periods.map(r => [r.i, r]));
const median = a => { a = [...a].sort((x, y) => x - y); const m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
const sum = r => crc32(r.geomBytes, crc32(r.tagBytes, crc32(`${r.way ? 'way' : 'node'} ${r.id} `)));
for (const f of files) {
  const fd = openSync(f);
  const range = async (a, b) => { const u = new Uint8Array(b - a); return u.subarray(0, readSync(fd, u, 0, b - a, a)); };
  const head = await range(0, 80), dv = new DataView(head.buffer), root = 80 + dv.getUint32(4, true) + Number(dv.getBigUint64(72, true)), list = await range(0, root); // comes with the page
  for (const hole of (process.env.HOLES ?? '0,2048,8192').split(',').map(Number)) for (const gap of (process.env.GAPS ?? '512').split(',').map(Number)) {
    const out = []; let bad = 0, cpu = 0;
    for (const v of views) {
      const began = performance.now();
      const { rows, log } = await ours(range, v, { gap, most: 6, hole, list });
      cpu += performance.now() - began;
      bad += JSON.stringify(rows.map(sum).sort((a, b) => a - b)) !== JSON.stringify(v.sums);
      const all = log.flat(), bytes = all.reduce((a, b) => a + b, root);
      // 60 ms per round trip, at most 6 requests at a time, 20 Mbit/s
      const ms = log.reduce((a, r) => a + 60 * Math.ceil(r.length / 6), 0) + (bytes - root) / 2500;
      out.push({ r1: log[0]?.length ?? 0, r2: log[1]?.length ?? 0, over: +(log[0]?.length > 6) + +(log[1]?.length > 6), bytes, requests: all.length, rounds: log.length, ms, data: log.at(-1).reduce((a, b) => a + b, 0), ratio: bytes / rival.get(v.i).bytes });
    }
    const m = k => median(out.map(x => x[k]));
    console.log(`${f.split('/').at(-1).padEnd(22)} list ${root} gap ${String(gap).padStart(5)} hole ${String(hole).padStart(5)}  ${(m('bytes') / 1e3).toFixed(1)} KB (data ${(m('data') / 1e3).toFixed(1)}), ${m('requests')} requests, ${m('rounds')} rounds (${m('r1')} + ${m('r2')}, more than 6: ${out.reduce((a, x) => a + x.over, 0)}), about ${m('ms').toFixed(0)} ms, / tiles ${m('ratio').toFixed(2)}, ${(statSync(f).size / 1e6).toFixed(0)} MB, decode ${(cpu / views.length).toFixed(0)} ms, ${bad} wrong`);
  }
}
