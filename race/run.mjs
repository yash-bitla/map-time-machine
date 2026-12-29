// The race in real Chrome. A local server slows all answers in the same way and counts the bytes.
// Usage: node race/run.mjs tune out.json ours tiles_14_0 duck_8192_2.8      30 + 30 tuning views, fewer with N=12
//        node race/run.mjs test out.json ...                                48 test views, 4 of each group
// RTT=60 MBPS=20 is the default. RTT=0 MBPS=0 is as fast as possible.
import http from 'node:http';
import { open, readFile, writeFile, mkdtemp, rm } from 'node:fs/promises';
import { spawn } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const [set, out, ...names] = process.argv.slice(2);
const rtt = Number(process.env.RTT ?? 60), mbps = Number(process.env.MBPS ?? 20);
const cities = (process.env.CITY ?? 'mumbai,la').split(',');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const json = async f => JSON.parse(await readFile(path.join(root, f)));

const chosen = await json('race/chosen.json'); // one, periods and duck are short names for the chosen settings
const views = [], lists = {};
for (const city of cities) {
  const all = (await json(`data/${city}/views.json`)).map((v, i) => ({ ...v, city, key: `${city} ${i}` })).filter(v => v.set === set);
  // The first 4 of each group, with 2 of 1 km and 2 of 3 km. Tuning has 5 in each group.
  const groups = Map.groupBy(all, v => `${v.area} ${v.period}`);
  const each = Number(process.env.N ?? (set === 'test' ? 4 : 5));
  for (const g of groups.values()) views.push(...g.slice(0, each));
  for (const n of names) if (n !== 'ours') {
    const dir = chosen[city][n] ?? n;
    lists[`${city} ${n}`] = { ...await json(`data/${city}/race/${dir}/list.json`), at: `/data/${city}/race/${dir}/` };
  }
}
// Without this, DuckDB-WASM 1.32.0 downloads whole files.
const DUCK = { filesystem: { reliableHeadRequests: true, allowFullHTTPReads: false, forceFullHTTPReads: false } };
const types = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.wasm': 'application/wasm' };
let now = { bytes: 0, requests: 0 }, free = 0, finish;
const results = [], done = new Promise(r => { finish = r; });

const server = http.createServer(async (req, res) => {
  const url = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  if (req.method === 'POST') {
    let body = ''; for await (const c of req) body += c;
    body = JSON.parse(body || 'null');
    let reply = {};
    if (url === '/plan') reply = { names, lists, views, open: DUCK };
    else if (url === '/begin') now = { bytes: 0, requests: 0 };
    else if (url === '/end') { results.push({ ...body, ...now }); }
    else if (url === '/done') finish(body.error);
    res.end(JSON.stringify(reply));
    return;
  }
  let file;
  try {
    const target = path.join(root, url);
    if (!target.startsWith(root + path.sep) || !/^\/(race|web|data\/(mumbai|la)\/(race|test\.mtm))/.test(url)) throw new Error('outside');
    file = await open(target);
    const { size, mtime } = await file.stat(), data = url.startsWith('/data/');
    const m = /^bytes=(\d+)-(\d*)$/.exec(req.headers.range || '');
    const a = m ? +m[1] : 0, b = m ? Math.min(m[2] ? +m[2] + 1 : size, size) : size;
    const n = req.method === 'HEAD' ? 0 : b - a, buf = Buffer.alloc(n);
    if (n) await file.read(buf, 0, n, a);
    if (data) {
      const line = now; line.bytes += n; line.requests++;
      if (rtt) await sleep(rtt);
      if (mbps) { free = Math.max(free, Date.now()) + (n + 300) * 8 / (mbps * 1000); await sleep(Math.max(1, free - Date.now())); }
    }
    res.writeHead(m ? 206 : 200, {
      'Content-Type': types[path.extname(target)] ?? 'application/octet-stream', 'Content-Length': req.method === 'HEAD' && !m ? size : b - a,
      'Accept-Ranges': 'bytes', 'Last-Modified': mtime.toUTCString(), 'Cache-Control': data ? 'no-store' : 'max-age=3600', ...(m && { 'Content-Range': `bytes ${a}-${b - 1}/${size}` }),
    });
    res.end(buf);
  } catch { if (!res.headersSent) res.writeHead(404); res.end(); } finally { await file?.close(); }
});
await new Promise(r => server.listen(0, '127.0.0.1', r));
const profile = await mkdtemp(path.join(os.tmpdir(), 'race-'));
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', `--user-data-dir=${profile}`,
  '--no-first-run', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', `http://127.0.0.1:${server.address().port}/race/page.html`], { stdio: 'ignore' });
const error = await Promise.race([done, sleep(Number(process.env.LIMIT ?? 1800) * 1000).then(() => 'time limit')]);
chrome.kill(); server.closeAllConnections(); server.close();
await sleep(500); await rm(profile, { recursive: true, force: true, maxRetries: 5 });
await writeFile(out, JSON.stringify({ set, rtt, mbps, views, error, results }));
if (error) { console.error('error:', error); process.exitCode = 1; }

const median = a => { a = [...a].sort((x, y) => x - y); const m = a.length >> 1; return a.length % 2 ? a[m] : (a[m - 1] + a[m]) / 2; };
for (const city of cities) for (const n of names) {
  const r = results.filter(r => r.name === n && r.view.startsWith(city));
  if (r.length) console.log(city.padEnd(7), n.padEnd(20), `${r.length} views, median ${median(r.map(x => x.ms)).toFixed(0)} ms, ${(median(r.map(x => x.bytes)) / 1e3).toFixed(0)} KB, ${median(r.map(x => x.requests))} requests`,
    n === 'ours' ? '' : `${(lists[`${city} ${n}`].stored / 1e6).toFixed(0)} MB stored`);
}
process.exit();
