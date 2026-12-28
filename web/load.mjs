// Estimate the load time of a view with an empty cache. Usage: node web/load.mjs
// A MODEL, not a measurement on a real network. For each round trip of the reader:
//   time = ceil(requests / requests at once) x round trip + bytes / speed
// plus 3 round trips to connect, plus 300 bytes of headers per request (an assumption).
// The rounds, the requests and their bytes are real: the reader records them.
import { openSync, readSync, readFileSync } from 'node:fs';
import { Reader } from './reader.js';

const NETS = { 'fast 20 ms, 100 Mbit/s': [.02, 100e6], '4G 60 ms, 20 Mbit/s': [.06, 20e6], 'slow 4G 150 ms, 1.6 Mbit/s': [.15, 1.6e6] };
const median = a => { a = [...a].sort((x, y) => x - y); const m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
const p95 = a => [...a].sort((x, y) => x - y)[Math.ceil(a.length * .95) - 1];
const seconds = (log, [rtt, speed], atOnce) => 3 * rtt + log.reduce((s, round) =>
  s + Math.ceil(round.length / atOnce) * rtt + (round.reduce((a, b) => a + b + 300, 0) * 8) / speed, 0);

for (const city of ['mumbai', 'la']) {
  const fd = openSync(new URL(`../data/${city}/test.mtm`, import.meta.url));
  const range = async (a, b) => { const buf = new Uint8Array(b - a); readSync(fd, buf, 0, b - a, a); return buf; };
  const views = JSON.parse(readFileSync(new URL(`../data/${city}/views.json`, import.meta.url)));
  for (const set of ['tune', 'test']) for (const gap of [0, 1024, 4096, 16384, 65536]) {
    const runs = [];
    for (const v of views.filter(v => v.set === set)) {
      const r = new Reader(range, { gap });
      await r.view(v.box, v.t / 1e6);
      runs.push(r);
    }
    const cells = Object.values(NETS).flatMap(n => [6, 100].map(c => {
      const s = runs.map(r => seconds(r.log, n, c)); return `${median(s).toFixed(2)} (${p95(s).toFixed(1)})`.padStart(12);
    }));
    if (gap === 0) console.log(`\n${city} ${set}: median seconds (95th percentile), 6 or 100 requests at once\n     gap      KB requests rounds  ` +
      Object.keys(NETS).map(k => k.padEnd(26)).join(''));
    console.log(String(gap).padStart(8), (median(runs.map(r => r.total.bytes)) / 1e3).toFixed(0).padStart(7),
      String(median(runs.map(r => r.total.requests))).padStart(8), String(median(runs.map(r => r.log.length))).padStart(6), ' ', cells.join(' '));
  }
}
