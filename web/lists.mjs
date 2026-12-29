// Writes web/lists.js: the start of each map file (header, word list, top of the index). With it, the first view needs one trip less.
// Usage: node web/lists.mjs     (needs data/<city>/f2.mtm. Run it again after each build)
import { existsSync, openSync, readSync, fstatSync, readFileSync, writeFileSync } from 'node:fs';
import { LISTS } from './lists.js';

const { cities } = JSON.parse(readFileSync(new URL('cities.json', import.meta.url))), out = {};
for (const city of Object.keys(cities)) {
  const file = new URL(`../data/${city}/f2.mtm`, import.meta.url);
  if (!existsSync(file)) { if (LISTS[city]) out[city] = LISTS[city]; console.log(city, 'no map file, not changed'); continue; }
  const fd = openSync(file), head = Buffer.alloc(80);
  readSync(fd, head, 0, 80, 0);
  const list = Buffer.alloc(80 + head.readUInt32LE(4) + Number(head.readBigUInt64LE(72)));
  readSync(fd, list, 0, list.length, 0);
  out[city] = { size: fstatSync(fd).size, start: list.toString('base64') };
  console.log(city, list.length, 'bytes');
}
writeFileSync(new URL('lists.js', import.meta.url), `// Made by lists.mjs. Map data © OpenStreetMap contributors, ODbL.\nexport const LISTS = ${JSON.stringify(out)};\n`);
