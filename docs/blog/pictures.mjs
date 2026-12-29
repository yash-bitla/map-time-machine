// Makes the pictures of the README, the blog post and the link previews from the map page.
// Usage: node web/serve.mjs     and in a second terminal: node docs/blog/pictures.mjs     (needs Chrome and the LA map file)
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const PAGE = process.env.PAGE || 'http://localhost:8137/';
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const out = new URL('../../', import.meta.url).pathname;
// file, width, height, pixels per point, address
const SHOTS = [
  ['docs/blog/venice.jpg', 1100, 720, 1.64, '#-118.46900,33.99000,2.00,2016-04-01'],
  ['docs/blog/hollywood.jpg', 1100, 720, 1.64, '#-118.33900,34.10160,2.00,2016-06-01'],
  ['web/preview.jpg', 1200, 630, 1, '#-118.46900,33.99000,2.00,2016-04-01'],
];
const home = mkdtempSync(path.join(tmpdir(), 'pictures-'));
const chrome = spawn(CHROME, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${home}`, '--no-first-run', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
try {
  const port = await new Promise((ok, no) => { let t = ''; chrome.stderr.on('data', d => { const m = /ws:\/\/[^:]+:(\d+)/.exec(t += d); if (m) ok(m[1]); }); chrome.on('exit', () => no(new Error('Chrome stopped'))); });
  const tab = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page');
  const ws = new WebSocket(tab.webSocketDebuggerUrl), waiting = new Map(); let n = 0;
  await new Promise(r => { ws.onopen = r; });
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) { waiting.get(m.id)(m); waiting.delete(m.id); } };
  const send = (method, params = {}) => new Promise((ok, no) => { waiting.set(++n, m => (m.error ? no(new Error(m.error.message)) : ok(m.result))); ws.send(JSON.stringify({ id: n, method, params })); });
  await send('Page.enable');
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
  await send('Page.addScriptToEvaluateOnNewDocument', { source: "try { localStorage.setItem('hints', 'done'); } catch {}" }); // no hints in the pictures
  for (const [i, [file, width, height, deviceScaleFactor, address]] of SHOTS.entries()) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor, mobile: false });
    await send('Page.navigate', { url: `${PAGE}?picture=${i}${address}` });
    for (let k = 0; ; k++) {
      await new Promise(r => setTimeout(r, 200));
      const { result } = await send('Runtime.evaluate', { expression: "location.search === '?picture=" + i + "' && !!document.getElementById('now')?.textContent && document.getElementById('wait').hidden && document.getElementById('error').hidden" });
      if (result.value) break;
      if (k > 100) throw new Error('the page did not load');
    }
    await new Promise(r => setTimeout(r, 300));
    const { data } = await send('Page.captureScreenshot', { format: 'jpeg', quality: 84 });
    writeFileSync(out + file, Buffer.from(data, 'base64'));
    console.log(file, Math.round(data.length * .75 / 1000), 'KB');
  }
  ws.close();
} finally {
  const gone = new Promise(r => { chrome.exitCode === null ? chrome.on('exit', r) : r(); });
  chrome.kill(); await gone; rmSync(home, { recursive: true, force: true, maxRetries: 5 });
}
