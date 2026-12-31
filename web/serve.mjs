// A static file server with byte ranges, for this computer only.
// The map file is data/<city>/f2.mtm (format 2, made by capsule/build.py).
// Usage: node web/serve.mjs            as fast as possible
//        RTT=60 MBPS=20 node web/serve.mjs     wait 60 ms per request, all answers share 20 Mbit/s
import http from 'node:http';
import { open } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const rtt = Number(process.env.RTT || 0), mbps = Number(process.env.MBPS || 0), port = Number(process.env.PORT || 8137);
const types = { '.json': 'application/json', '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript' };
const sleep = ms => new Promise(r => setTimeout(r, ms));
let free = 0; // when the shared line is free again

http.createServer(async (req, res) => {
  let file;
  try {
    const url = decodeURIComponent(new URL(req.url, 'http://x').pathname);
    const city = url.match(/^\/data\/([a-z0-9_-]+)\.mtm$/);
    const target = city ? path.join(here, '../data', city[1], 'f2.mtm') : path.join(here, url === '/' ? 'index.html' : url);
    if (!city && !target.startsWith(here + path.sep)) throw new Error('outside');
    file = await open(target);
    const { size } = await file.stat();
    const m = /^bytes=(\d+)-(\d+)$/.exec(req.headers.range || '');
    const a = m ? +m[1] : 0, b = m ? Math.min(+m[2] + 1, size) : size;
    if (a >= b) { res.writeHead(416, { 'Content-Range': `bytes */${size}` }).end(); return; }
    if (city && !m) { res.writeHead(400).end('ask for a byte range'); return; }
    const buf = Buffer.alloc(b - a);
    await file.read(buf, 0, b - a, a);
    if (city && (rtt || mbps)) {
      await sleep(rtt);
      const now = Date.now();
      free = Math.max(free, now) + (mbps ? (buf.length + 300) * 8 / (mbps * 1000) : 0);
      await sleep(free - now);
    }
    res.writeHead(m ? 206 : 200, {
      'Content-Type': types[path.extname(target)] || 'application/octet-stream', 'Content-Length': buf.length,
      'Accept-Ranges': 'bytes', 'Cache-Control': 'no-store', ...(m && { 'Content-Range': `bytes ${a}-${b - 1}/${size}` }),
    }).end(buf);
  } catch { if (!res.headersSent) res.writeHead(404); res.end('not found'); } finally { await file?.close(); }
}).listen(port, '127.0.0.1', () => console.log(`http://localhost:${port}  round trip ${rtt} ms, ${mbps || 'no limit'} Mbit/s`));
