// node --test web/reader.test.mjs    (needs data/<city>/test.mtm, f2.mtm, truth.json and truth2.json)
import test from 'node:test';
import assert from 'node:assert/strict';
import { openSync, readSync, readFileSync, fstatSync } from 'node:fs';
import { crc32 } from 'node:zlib';
import { Reader, merge, limit } from './reader.js';

export function fileRange(path) {
  const fd = openSync(path);
  return async (a, b) => { const buf = new Uint8Array(b - a); return buf.subarray(0, readSync(fd, buf, 0, b - a, a)); };
}
const sum = r => crc32(r.geomBytes, crc32(r.tagBytes, crc32(`${r.way ? 'way' : 'node'} ${r.id} `)));

const WAYS = [['test.mtm', { gap: 0 }], ['test.mtm', { gap: 4096 }], ['f2.mtm', {}], ['f2.mtm', { first: 4096, gap: 512, most: 6, hole: 8192 }]];
for (const city of ['mumbai', 'la']) for (const [file, how] of WAYS) {
  test(`${city} ${file}: every view equals the source table ${JSON.stringify(how)}`, async () => {
    // 150 views of the first benchmark and 120 of the second race
    const views = ['truth.json', 'truth2.json'].flatMap(f => JSON.parse(readFileSync(new URL(`../data/${city}/${f}`, import.meta.url))));
    const fetchRange = fileRange(new URL(`../data/${city}/${file}`, import.meta.url));
    // One reader for all views on purpose: this also tests the cache and its limit.
    const reader = new Reader(fetchRange, { ...how, keep: 300 });
    let things = 0;
    for (const v of views) {
      const { rows } = await reader.view(v.box, v.t / 1e6);
      assert.deepEqual(rows.map(sum).sort((a, b) => a - b), v.sums);
      assert.ok(rows.every(r => typeof r.tags === 'object'));
      things += rows.length;
    }
    assert.equal(views.length, 270);
    assert.ok(things > 10000 && reader.pieces.size <= 300);
  });
}

test('merge joins near ranges only', () => {
  const r = (at, len) => ({ at, len });
  assert.deepEqual(merge([r(100, 10), r(0, 10), r(15, 5)], 5).map(m => m.slice(0, 2)), [[0, 20], [100, 110]]);
  assert.equal(merge([r(0, 10), r(10, 10)], 0).length, 1);
});

test('limit closes the smallest holes first and never a large one', () => {
  const r = at => ({ at, len: 10 });
  const ranges = [r(0), r(15), r(40), r(1000)]; // holes: 5, 15, 950
  const cut = (most, hole) => limit(ranges, 0, most, hole).map(m => m.slice(0, 2));
  assert.deepEqual(cut(4, 100).length, 4);
  assert.deepEqual(cut(3, 100), [[0, 25], [40, 50], [1000, 1010]]);
  assert.deepEqual(cut(1, 100), [[0, 50], [1000, 1010]]);
  assert.equal(cut(1, 1).length, 4);
});

for (const file of ['test.mtm', 'f2.mtm']) test(`${file}: a second look at the same view downloads nothing`, async () => {
  const v = JSON.parse(readFileSync(new URL('../data/mumbai/views.json', import.meta.url)))[0];
  const reader = new Reader(fileRange(new URL(`../data/mumbai/${file}`, import.meta.url)));
  await reader.view(v.box, v.t / 1e6);
  const before = reader.total.bytes;
  await reader.view(v.box, v.t / 1e6);
  assert.equal(reader.total.bytes, before);
});

test('the page has the right start of each map file', async () => {
  const { LISTS } = await import('./lists.js');
  for (const [city, { size, start }] of Object.entries(LISTS)) {
    const fd = openSync(new URL(`../data/${city}/f2.mtm`, import.meta.url)), list = Buffer.from(start, 'base64'), same = Buffer.alloc(list.length);
    readSync(fd, same, 0, same.length, 0);
    assert.ok(same.equals(list));
    assert.equal(fstatSync(fd).size, size);
    const v = JSON.parse(readFileSync(new URL(`../data/${city}/truth2.json`, import.meta.url)))[0];
    const reader = new Reader(fileRange(new URL(`../data/${city}/f2.mtm`, import.meta.url)), { gap: 512, most: 6, hole: 8192, list: new Uint8Array(list) });
    assert.deepEqual((await reader.view(v.box, v.t / 1e6)).rows.map(sum).sort((a, b) => a - b), v.sums);
    assert.equal(reader.log.length, 2); // two trips
  }
});
