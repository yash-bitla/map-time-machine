// node --test web/sea.test.mjs    (needs no map data)
import test from 'node:test';
import assert from 'node:assert/strict';
import { seaOf, inside } from './sea.js';

const box = [0, 0, 10, 10], coast = (...p) => ({ type: 2, parts: [p], tags: { natural: 'coastline' }, box: [] });
const at = (shapes, x, y) => shapes.reduce((sea, s) => (inside(s.ring, x, y) ? s.sea : sea), false);

test('the sea is on the right of the coast', () => {
  const up = seaOf([coast(4, -1, 4, 11)], box, 0), down = seaOf([coast(4, 11, 4, -1)], box, 0);
  assert.deepEqual([at(up, 1, 5), at(up, 8, 5)], [false, true]);
  assert.deepEqual([at(down, 1, 5), at(down, 8, 5)], [true, false]);
});
test('lines join, also in the wrong order', () => {
  const s = seaOf([coast(4, 5, 4, 11), coast(4, -1, 4, 5)], box, 0);
  assert.deepEqual([at(s, 1, 5), at(s, 8, 9)], [false, true]);
});
test('two coasts with water between them', () => {
  const s = seaOf([coast(3, -1, 3, 11), coast(7, 11, 7, -1)], box, 0);
  assert.deepEqual([at(s, 1, 5), at(s, 5, 5), at(s, 9, 5)], [false, true, false]);
});
test('a coast that cuts one corner', () => {
  const s = seaOf([coast(-1, 8, 3, 12)], box, 0); // the corner is on its left
  assert.deepEqual([at(s, .2, 9.8), at(s, 5, 5), at(s, 9, 1)], [false, true, true]);
});
test('an island, and an island that crosses the border', () => {
  const whole = seaOf([coast(4, 4, 6, 4, 6, 6, 4, 6, 4, 4)], box, 0), part = seaOf([coast(8, 4, 12, 4, 12, 6, 8, 6, 8, 4)], box, 0);
  assert.deepEqual([at(whole, 5, 5), at(whole, 1, 1)], [false, true]);
  assert.deepEqual([at(part, 9, 5), at(part, 1, 1), at(part, 9, 9)], [false, true, true]);
});
test('a gap in the coast gives no answer', () => assert.equal(seaOf([coast(4, -1, 4, 5)], box, 0), null));
test('houses in the sea give no answer', () => {
  const house = { type: 3, parts: [[8, 5, 8.1, 5, 8.1, 5.1, 8, 5]], tags: { building: 'yes' }, box: [] };
  assert.equal(seaOf([coast(4, -1, 4, 11), ...Array(6).fill(house)], box, 0), null);
});
test('with no coast in the view, the hint tells sea from land', () => {
  const hint = { since: 100, shapes: [{ ring: [-50, -50, -50, 50, 20, 50, 20, -50], sea: true }] };
  assert.equal(at(seaOf([], box, 200, hint), 5, 5), true);
  assert.deepEqual(seaOf([], [30, 0, 40, 10], 200, hint), []);
  assert.deepEqual(seaOf([], box, 50, hint), []); // before the first coast in the data
  assert.equal(seaOf([], [15, 0, 25, 10], 200, hint), null);
});
