// node --test web/reader.test.mjs    (needs data/<city>/test.mtm and truth.json)
import test from 'node:test';
import assert from 'node:assert/strict';
import { openSync, readSync, readFileSync } from 'node:fs';
import { crc32 } from 'node:zlib';
import { Reader, merge } from './reader.js';

export function fileRange(path) {
  const fd = openSync(path);
  return async (a, b) => { const buf = new Uint8Array(b - a); return buf.subarray(0, readSync(fd, buf, 0, b - a, a)); };
}
const sum = r => crc32(r.geomBytes, crc32(r.tagBytes, crc32(`${r.way ? 'way' : 'node'} ${r.id} `)));

for (const city of ['mumbai', 'la']) for (const gap of [0, 4096]) {
  test(`${city}: every view equals the source table (gap ${gap})`, async () => {
    const views = JSON.parse(readFileSync(new URL(`../data/${city}/truth.json`, import.meta.url)));
    const fetchRange = fileRange(new URL(`../data/${city}/test.mtm`, import.meta.url));
    // One reader for all views on purpose: this also tests the cache and its limit.
    const reader = new Reader(fetchRange, { gap, keep: 300 });
    let things = 0;
    for (const v of views) {
      const { rows } = await reader.view(v.box, v.t / 1e6);
      assert.deepEqual(rows.map(sum).sort((a, b) => a - b), v.sums);
      assert.ok(rows.every(r => typeof r.tags === 'object'));
      things += rows.length;
    }
    assert.equal(views.length, 150);
    assert.ok(things > 10000 && reader.pieces.size <= 300);
  });
}

test('merge joins near ranges only', () => {
  const r = (at, len) => ({ at, len });
  assert.deepEqual(merge([r(100, 10), r(0, 10), r(15, 5)], 5).map(m => m.slice(0, 2)), [[0, 20], [100, 110]]);
  assert.equal(merge([r(0, 10), r(10, 10)], 0).length, 1);
});

test('a second look at the same view downloads nothing', async () => {
  const v = JSON.parse(readFileSync(new URL('../data/mumbai/views.json', import.meta.url)))[0];
  const reader = new Reader(fileRange(new URL('../data/mumbai/test.mtm', import.meta.url)));
  await reader.view(v.box, v.t / 1e6);
  const before = reader.total.bytes;
  await reader.view(v.box, v.t / 1e6);
  assert.equal(reader.total.bytes, before);
});
