import { Reader, httpRange, DAY } from './reader.js';
import { seaOf } from './sea.js';
import { HINT } from './hint.js';
import { LISTS } from './lists.js';

const [{ start, end, host, open: OPEN, cities: CITIES }, COUNTS] = await Promise.all([
  fetch('cities.json').then(r => r.json()),
  fetch('counts.json').then(r => r.json()).catch(() => ({})), // made by counts.py. Without it, the timeline has no bars
]);
const FIRST = Date.parse(start) / 1000 / DAY, LAST = Date.parse(end) / 1000 / DAY - 1; // days since 1970
// The page keeps a small distance from the edge of the data.
for (const c of Object.values(CITIES)) c.limits = c.box.map((v, i) => v + (i < 2 ? .01 : -.01));
const DATA = location.hostname === 'localhost' ? 'data/' : host; // serve.mjs or the storage of the public page
const MIN_KM = .3, MAX_KM = 5, KY = 1 / 111.32;
const $ = id => document.getElementById(id);
const FIRST_CITY = Object.keys(CITIES)[0];
const state = { city: FIRST_CITY, x: 0, y: 0, km: 2, day: 16071, fresh: false, split: .5 };
const city = () => CITIES[state.city];
// One reader for each city, made at the first visit. Gap, most and hole are the settings of the second race.
// The page has the start of each file (lists.js), so the first view needs one trip less. See lists.mjs.
function reader() {
  const c = city(), known = LISTS[state.city];
  if (c.reader) return c.reader;
  const list = known && Uint8Array.from(atob(known.start), x => x.charCodeAt(0));
  c.reader = new Reader(httpRange(`${DATA}${state.city}.mtm`, known?.size), { first: 8192, gap: 512, most: 6, hole: 8192, list });
  if (list) c.reader.total.bytes = list.length; // these bytes count too
  return c.reader;
}
const kx = () => KY / Math.cos(state.y * Math.PI / 180);
const say = day => new Date(day * DAY * 1000).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
const size = b => (b < 1e6 ? `${(b / 1e3).toFixed(b < 1e4 ? 1 : 0)} KB` : `${(b / 1e6).toFixed(1)} MB`);

// ---------- style ----------
const MAIN = { motorway: 11, trunk: 10, primary: 9, secondary: 7.5, tertiary: 6.5, residential: 4.5, unclassified: 4.5, living_street: 4, service: 2.8 };
const THIN = new Set(['footway', 'path', 'steps', 'pedestrian', 'cycleway', 'track', 'corridor', 'bridleway']);
const GREEN = new Set(['park', 'garden', 'pitch', 'golf_course', 'nature_reserve', 'playground', 'forest', 'grass', 'recreation_ground', 'meadow',
  'cemetery', 'village_green', 'wood', 'scrub', 'grassland', 'wetland', 'farmland', 'orchard', 'mangrove', 'heath']);
function kind(r) {
  const g = r.tags;
  if (r.type === 1) return { point: g.name || g.amenity || g.shop || g.tourism || g.railway === 'station' ? 2 : 1 };
  if (g.building && g.building !== 'no') return { area: 'house', z: 3 };
  if (g['building:part']) return {};
  if (r.type === 3 || r.type === 6) {
    if (g.natural === 'water' || g.natural === 'bay' || g.waterway === 'riverbank' || g.water || g.landuse === 'reservoir' || g.landuse === 'basin' || g.leisure === 'swimming_pool') return { area: 'water', z: 2 };
    if (g.leisure === 'nature_reserve') return { area: 'park', z: 0 };
    if (GREEN.has(g.leisure) || GREEN.has(g.landuse) || GREEN.has(g.natural)) return { area: 'park', z: 1 };
    if (g.highway) return g.area === 'yes' || THIN.has(g.highway) ? { area: 'road', z: 2 } : { road: MAIN[g.highway.replace('_link', '')] || 3 };
    if (g.natural === 'coastline') return { line: 'water', w: 3 };
    if (g.landuse || g.amenity || g.leisure || g.aeroway || g.man_made || g.tourism) return { area: 'area', z: (g.landuse || g.leisure === 'marina') && !g.man_made ? 0 : .5 };
    return {};
  }
  if (g.highway) return THIN.has(g.highway) ? { line: 'edge', w: 1.2, dash: true } : { road: MAIN[g.highway.replace('_link', '')] || 3 };
  if (g.railway && !['abandoned', 'disused', 'razed', 'proposed'].includes(g.railway)) return { line: 'rail', w: 1.8 };
  if (g.waterway || g.natural === 'coastline') return { line: 'water', w: 3 };
  if (g.barrier) return { line: 'edge', w: .8 };
  return {};
}

// ---------- drawing ----------
function draw(canvas, rows, sea, older) { // on a canvas that is not on the page, see paint()
  const css = getComputedStyle(document.documentElement), col = n => css.getPropertyValue('--' + n);
  const ratio = devicePixelRatio || 1, W = $('view').clientWidth, H = $('view').clientHeight;
  canvas.width = W * ratio; canvas.height = H * ratio;
  const c = canvas.getContext('2d');
  c.scale(ratio, ratio);
  c.fillStyle = col('land'); c.fillRect(0, 0, W, H);
  c.lineJoin = c.lineCap = 'round';
  const px = W / state.km, sx = px / kx(), sy = px / KY, X = x => (x - state.x) * sx + W / 2, Y = y => H / 2 - (y - state.y) * sy;
  const thick = Math.max(.3, Math.min(2.4, px / 560)); // line width follows the zoom
  const trace = r => {
    c.beginPath();
    for (const p of r.parts) { c.moveTo(X(p[0]), Y(p[1])); for (let i = 2; i < p.length; i += 2) c.lineTo(X(p[i]), Y(p[i + 1])); }
  };
  const isNew = r => older && !older.has((r.way ? 'w' : 'n') + r.id);
  // Always the same order, so that labels do not depend on the order in the file.
  const all = [...rows].sort((a, b) => a.way - b.way || a.id - b.id).map(r => ({ r, k: kind(r), fresh: isNew(r), area: (r.box[2] - r.box[0]) * (r.box[3] - r.box[1]) }));
  // Things that belong on the map but have no style yet are not drawn, only counted.
  // The sea covers land use and reserves (z 0), because a port or a reserve often includes water. All other things are above the sea.
  let wet = !sea?.length;
  const paintSea = () => { wet = true; trace({ parts: sea.map(s => s.ring) }); c.fillStyle = col('water'); c.fill('evenodd'); }; // islands are holes
  for (const a of all.filter(a => a.k.area).sort((a, b) => a.k.z - b.k.z || b.area - a.area)) {
    if (!wet && a.k.z > 0) paintSea();
    trace(a.r); c.fillStyle = col(a.fresh && a.k.area === 'house' ? 'new' : a.k.area); c.fill('evenodd');
    if (a.k.area === 'house' || a.fresh) { c.strokeStyle = col(a.fresh ? 'new' : 'edge'); c.lineWidth = a.fresh ? 1.4 : .5; c.stroke(); }
  }
  if (!wet) paintSea();
  for (const a of all) if (a.k.line) {
    trace(a.r); c.setLineDash(a.k.dash ? [4, 3] : []); c.strokeStyle = col(a.fresh ? 'new' : a.k.line); c.lineWidth = a.k.w * Math.max(.8, thick); c.stroke();
  }
  c.setLineDash([]);
  const roads = all.filter(a => a.k.road).sort((a, b) => a.k.road - b.k.road);
  for (const a of roads) { trace(a.r); c.strokeStyle = col('edge'); c.lineWidth = a.k.road * thick + 1.4; c.stroke(); }
  for (const a of roads) { trace(a.r); c.strokeStyle = col(a.fresh ? 'new' : 'road'); c.lineWidth = a.k.road * thick; c.stroke(); }
  for (const a of all) if (a.k.point) {
    if (state.km > (a.k.point === 1 ? 1.2 : 1.7) && !a.fresh) continue; // too many dots hide the houses
    const [x, y] = a.r.parts[0];
    c.beginPath(); c.arc(X(x), Y(y), a.k.point === 2 ? 3 : 1.7, 0, 7); c.fillStyle = col(a.fresh ? 'new' : a.k.point === 2 ? 'place' : 'edge'); c.fill();
  }
  // Names: large things first, and never one name on top of another.
  c.font = '600 12px -apple-system, "Segoe UI", sans-serif'; c.textAlign = 'center'; c.lineWidth = 3.5; c.strokeStyle = col('land'); c.fillStyle = col('maptext');
  const used = [], names = new Set();
  const rank = a => (a.k.road ? a.k.road * 1e-6 : a.r.type === 1 ? 1e-9 : a.area);
  for (const a of all.filter(a => (a.k.road || a.k.area || a.k.point === 2) && a.r.tags.name).sort((a, b) => rank(b) - rank(a))) {
    const name = a.r.tags['name:en'] || a.r.tags.name;
    if (used.length >= Math.min(24, W / 32)) break;
    if (names.has(name) || name.length > 40) continue;
    let x, y;
    if (a.k.road) { const p = a.r.parts[0], i = (p.length >> 2) * 2; x = X(p[i]); y = Y(p[i + 1]) + 4; }
    else { x = X((a.r.box[0] + a.r.box[2]) / 2); y = Y((a.r.box[1] + a.r.box[3]) / 2) + (a.k.point ? -7 : 4); }
    const w = c.measureText(name).width / 2 + 4;
    if (x - w < 0 || x + w > W || y < 40 || y > H - 22 || used.some(u => Math.abs(u[0] - x) < u[2] + w && Math.abs(u[1] - y) < 16)) continue;
    used.push([x, y, w]); names.add(name);
    c.strokeText(name, x, y); c.fillText(name, x, y);
  }
}

// ---------- loading: one at a time, always the newest wish ----------
let shown = null, newest = null, dirty = false, running = null;
const viewBox = () => {
  const w = state.km / 2 * kx(), h = state.km / 2 * KY * $('view').clientHeight / $('view').clientWidth;
  return [state.x - w, state.y - h, state.x + w, state.y + h];
};
let addressTimer = 0;
function saveAddress() {
  history.replaceState(null, '', `#${state.x.toFixed(5)},${state.y.toFixed(5)},${state.km.toFixed(2)},${new Date(state.day * DAY * 1000).toISOString().slice(0, 10)}`);
}
function update() {
  $('date').textContent = say(state.day); $('day').value = state.day;
  // Within 100 m of a place, its button is on.
  const here = Object.entries(city().places).find(([, [x, y]]) => Math.hypot((x - state.x) / kx(), (y - state.y) / KY) < .1)?.[0];
  for (const b of $('places').children) b.setAttribute('aria-pressed', b.textContent === here);
  timeline();
  clearTimeout(addressTimer); addressTimer = setTimeout(saveAddress, 400); // Safari allows few changes
  if (shown) paint(); // move the old picture at once, then load
  dirty = true;
  return running ??= (async () => {
    while (dirty) {
      dirty = false;
      const file = reader(), hint = HINT[state.city], box = viewBox(), day = state.day, { bytes, requests } = file.total, began = performance.now();
      const slow = setTimeout(() => { $('wait').hidden = false; }, 300);
      try {
        const same = newest?.file === file && newest.box.join() === box.join();
        // The newest map does not change with the date, so it loads only after a move.
        const [now, late, past] = await Promise.all([file.view(box, day * DAY), same ? null : file.view(box, LAST * DAY), state.fresh ? file.view(box, (day - 365) * DAY) : null]);
        if (late) newest = { file, box, rows: late.rows, sea: seaOf(late.rows, box, LAST, hint) };
        shown = { rows: now.rows, sea: seaOf(now.rows, box, day, hint), day, older: past && new Set(past.rows.map(r => (r.way ? 'w' : 'n') + r.id)) };
        $('error').hidden = true;
      } catch (e) {
        if (e.changed) { // lists.js is older than the map file: load the start from the file
          for (const [id, c] of Object.entries(CITIES)) if (c.reader === file) { delete LISTS[id]; c.reader = null; }
          dirty = true; continue;
        }
        $('error').textContent = `Could not load this view: ${e.message}`; $('error').hidden = false; continue;
      } finally { clearTimeout(slow); $('wait').hidden = true; }
      const b = file.total.bytes - bytes, n = file.total.requests - requests;
      paint();
      $('things').textContent = `${shown.rows.length.toLocaleString('en')} things in this view on the chosen date`;
      $('last').textContent = b ? `Last load: ${size(b)}, ${n} requests, ${Math.round(performance.now() - began)} ms` : 'Last load: 0 KB, all from memory';
      $('sum').textContent = `Loaded for ${city().name}: ${size(file.total.bytes)}${file.fetchRange.size ? ` of a ${Math.round(file.fetchRange.size / 1e6).toLocaleString('en')} MB file` : ''}`;
    }
    running = null;
  })();
}
const left = document.createElement('canvas'), right = document.createElement('canvas');
function paint() {
  draw(left, shown.rows, shown.sea, shown.older);
  draw(right, newest.rows, newest.sea);
  $('then').textContent = say(shown.day); $('now').textContent = say(LAST);
  join();
}
// The two maps are ready pictures, so the line follows the finger at once.
function join() {
  const c = $('view'), W = c.width = left.width, H = c.height = left.height, x = Math.round(W * state.split), g = c.getContext('2d');
  if (x > 0) g.drawImage(left, 0, 0, x, H, 0, 0, x, H);
  if (x < W) g.drawImage(right, x, 0, W - x, H, x, 0, W - x, H);
  $('split').style.left = `${state.split * 100}%`;
  $('split').setAttribute('aria-valuenow', Math.round(state.split * 100));
  $('then').style.opacity = state.split * c.clientWidth < 60 ? 0 : 1; $('now').style.opacity = (1 - state.split) * c.clientWidth < 60 ? 0 : 1;
}
function split(v) { state.split = clamp(v, 0, 1); if (shown) join(); }

// ---------- timeline ----------
const at0 = new Date(start), monthOf = day => { const d = new Date(day * DAY * 1000); return (d.getUTCFullYear() - at0.getUTCFullYear()) * 12 + d.getUTCMonth() - at0.getUTCMonth(); };
const firstDay = month => Date.UTC(at0.getUTCFullYear(), at0.getUTCMonth() + month, 1) / 1000 / DAY;
// The counts of the nearest place, or of the full city if no place is within 1 km.
function counts() {
  const all = COUNTS[state.city];
  if (!all) return null;
  const near = Object.entries(city().places).map(([name, [x, y]]) => [Math.hypot((x - state.x) / kx(), (y - state.y) / KY), name]).sort((a, b) => a[0] - b[0])[0];
  const name = near?.[0] <= 1 && all.places[near[1]] ? near[1] : null, list = name ? all.places[name] : all.all;
  let peak = 1;
  for (let i = 2; i < list.length; i++) if (list[i] - list[i - 1] > list[peak] - list[peak - 1]) peak = i;
  return { name, list, peak, plus: list[peak] - list[peak - 1] };
}
function timeline() {
  const c = $('bars'), ratio = devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight, g = c.getContext('2d'), css = getComputedStyle(document.documentElement), data = counts();
  c.width = W * ratio; c.height = H * ratio; g.scale(ratio, ratio);
  const inner = W - 14, X = day => 7 + (day - FIRST) / (LAST - FIRST) * inner; // the handle of the slider is 14 px wide
  $('jump').hidden = !data?.name || data.plus < 20;
  if (!data) { g.fillStyle = css.getPropertyValue('--bar'); g.fillRect(7, H / 2 - 2, inner, 4); $('count').textContent = ''; return; }
  const { name, list, peak, plus } = data, most = Math.max(...list, 1), now = monthOf(state.day);
  list.forEach((v, i) => {
    const x = X(firstDay(i)), w = X(Math.min(LAST, firstDay(i + 1))) - x, h = Math.max(2, v / most * (H - 4));
    g.fillStyle = css.getPropertyValue(i === peak && !$('jump').hidden ? '--new' : i <= now ? '--house' : '--bar');
    g.fillRect(x, H - h, w + .3, h);
  });
  // A bar has the number at the end of its month. On the first day of a month, the end of the month before is right.
  const i = state.day === firstDay(now) ? now - 1 : now, n = i < 0 ? 0 : list[i];
  $('count').replaceChildren(Object.assign(document.createElement('b'), { textContent: n.toLocaleString('en') }), ` buildings ${name ? 'around' : 'in all of'} ${name || city().name}`);
  $('jump').textContent = `Watch the biggest month: ${new Date(firstDay(peak) * DAY * 1000).toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' })} (+${plus.toLocaleString('en')})`;
}
for (let y = at0.getUTCFullYear(), stop = new Date(LAST * DAY * 1000).getUTCFullYear(); y <= stop; y += 3) {
  const s = Object.assign(document.createElement('span'), { textContent: y }), part = Math.max(0, (Date.UTC(y, 0, 1) / 1000 / DAY - FIRST) / (LAST - FIRST));
  s.style.left = `calc(7px + (100% - 14px) * ${part})`;
  $('years').append(s);
}

// ---------- controls ----------
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
function move(x, y, km = state.km) {
  // Outside the limits there are only parts of long roads.
  const [x0, y0, x1, y1] = city().limits;
  Object.assign(state, { x: clamp(x, x0, x1), y: clamp(y, y0, y1), km: clamp(km, MIN_KM, MAX_KM) });
  update();
}
const zoom = (f, at) => {
  const c = $('view').getBoundingClientRect(), km = clamp(state.km * f, MIN_KM, MAX_KM), g = 1 - km / state.km;
  const dx = at ? (at[0] - c.left) / c.width - .5 : 0, dy = at ? .5 - (at[1] - c.top) / c.height : 0;
  move(state.x + dx * state.km * kx() * g, state.y + dy * state.km * KY * c.height / c.width * g, km);
};
const button = (text, onclick) => Object.assign(document.createElement('button'), { textContent: text, onclick });
const cityButtons = Object.fromEntries(Object.entries(CITIES).map(([id, c]) => [id, button(c.name, () => { choose(id); go(Object.values(c.places)[0]); })]));
$('cities').append(...Object.values(cityButtons));
function choose(id) {
  state.city = id;
  for (const [k, b] of Object.entries(cityButtons)) b.setAttribute('aria-pressed', k === id);
  $('places').replaceChildren(...Object.entries(city().places).map(([name, at]) => button(name, () => go(at))));
}
function go(at) { stop(); $('thing').hidden = true; move(...at, 2); did('place'); } // the date stays
Object.assign($('day'), { min: FIRST, max: LAST });
$('day').oninput = e => { stop(); state.day = +e.target.value; $('thing').hidden = true; update(); };
$('day').onchange = () => did('time');
$('fresh').onclick = () => { state.fresh = !state.fresh; $('fresh').setAttribute('aria-pressed', state.fresh); $('freshnote').hidden = !state.fresh; update(); };
$('in').onclick = () => zoom(1 / 1.5); $('out').onclick = () => zoom(1.5);

let playing = 0;
function stop() { playing = 0; $('play').textContent = 'Play'; }
const pause = ms => new Promise(r => setTimeout(r, ms));
$('play').onclick = async () => {
  if (playing) return stop();
  const me = playing = Date.now();
  $('play').textContent = 'Pause'; $('thing').hidden = true;
  if (state.day >= LAST) state.day = FIRST;
  while (playing === me && state.day < LAST) {
    state.day = Math.min(LAST, state.day + 30);
    await Promise.all([update(), new Promise(r => setTimeout(r, 110))]);
  }
  if (playing === me) stop();
  did('time');
};
// Shows the first and the last day of the biggest month.
$('jump').onclick = async () => {
  stop();
  const me = playing = Date.now(), { peak } = counts();
  $('play').textContent = 'Pause'; $('thing').hidden = true;
  if (state.split < .7) split(.7); // more room for the map that changes
  state.day = firstDay(peak);
  await update();
  await pause(1100);
  if (playing !== me) return;
  state.day = Math.min(LAST, firstDay(peak + 1));
  await update();
  if (playing === me) stop();
  did('time');
};

// The line between the two maps.
$('split').onpointerdown = e => { $('split').setPointerCapture(e.pointerId); e.preventDefault(); $('split').focus({ focusVisible: false }); };
$('split').onpointermove = e => { if (!$('split').hasPointerCapture(e.pointerId)) return; const c = $('view').getBoundingClientRect(); split((e.clientX - c.left) / c.width); };
$('split').onpointerup = () => did('line');
$('split').onkeydown = e => {
  const v = { ArrowLeft: state.split - .05, ArrowRight: state.split + .05, Home: 0, End: 1 }[e.key];
  if (v !== undefined) { e.preventDefault(); split(v); did('line'); }
};

{
  const canvas = $('view');
  const fingers = new Map(); let travelled = 0;
  canvas.onpointerdown = e => { canvas.setPointerCapture(e.pointerId); fingers.set(e.pointerId, [e.clientX, e.clientY]); if (fingers.size === 1) travelled = 0; };
  canvas.onpointermove = e => {
    const old = fingers.get(e.pointerId);
    if (!old) return;
    const now = [e.clientX, e.clientY], dx = now[0] - old[0], dy = now[1] - old[1];
    travelled += Math.abs(dx) + Math.abs(dy);
    if (fingers.size === 2) {
      const other = [...fingers].find(([id]) => id !== e.pointerId)[1], d = p => Math.hypot(p[0] - other[0], p[1] - other[1]);
      fingers.set(e.pointerId, now);
      return zoom(d(old) / Math.max(1, d(now)));
    }
    fingers.set(e.pointerId, now);
    if (travelled < 4) return;
    const s = state.km / canvas.clientWidth;
    move(state.x - dx * s * kx(), state.y + dy * s * KY);
  };
  canvas.onpointerup = e => { fingers.delete(e.pointerId); if (travelled < 4) pick(e); };
  canvas.onpointercancel = e => fingers.delete(e.pointerId);
  canvas.addEventListener('wheel', e => { e.preventDefault(); zoom(Math.exp(clamp(e.deltaY, -60, 60) / 300), [e.clientX, e.clientY]); }, { passive: false });
}
$('view').onkeydown = e => {
  const s = state.km / 6, go = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, s], ArrowDown: [0, -s] }[e.key];
  if (go) { e.preventDefault(); move(state.x + go[0] * kx(), state.y + go[1] * KY); }
  else if (e.key === '+' || e.key === '=') zoom(1 / 1.5);
  else if (e.key === '-') zoom(1.5);
};

// ---------- hints for the first visit ----------
const HINTS = {
  line: ['Drag this line', 'Left is the past. Right is the newest map.'],
  time: ['Now travel in time', 'Click or drag the bars below. Tall bars mean more buildings on the map.'],
  place: ['Go to another place', 'Choose one of the buttons above, or drag the map.'],
};
let step = null;
const seen = v => { try { return v ? localStorage.setItem('hints', v) : localStorage.getItem('hints'); } catch { return null; } }; // private windows can refuse it
function hint(name) {
  step = name; $('hint').hidden = !name;
  if (!name) return;
  $('hint').dataset.step = name;
  $('hint').querySelector('b').textContent = HINTS[name][0]; $('hint').querySelector('span').textContent = HINTS[name][1];
}
function did(name) { // the visitor did it, so the next hint comes
  if (step !== name) return;
  const all = Object.keys(HINTS), next = all[all.indexOf(name) + 1];
  hint(next); if (!next) seen('done');
}
$('hint').querySelector('button').onclick = () => { hint(null); seen('done'); };
$('help').onclick = () => { split(.5); $('thing').hidden = true; hint('line'); };
$('about').onclick = () => $('info').showModal();
$('info').onclick = e => { if (e.target === $('info') || e.target.className === 'close') $('info').close(); };

// ---------- click on a thing ----------
const ROADS = { motorway: 'Motorway', trunk: 'Main road', primary: 'Main road', secondary: 'Main road', tertiary: 'Road', residential: 'Street', living_street: 'Street', service: 'Service road',
  footway: 'Footpath', path: 'Path', pedestrian: 'Pedestrian street', cycleway: 'Cycle path', steps: 'Steps', bus_stop: 'Bus stop', traffic_signals: 'Traffic lights', crossing: 'Crossing' };
function plain(g) { // the kind of a thing in plain words
  const word = v => { const t = v.replaceAll('_', ' '); return t[0].toUpperCase() + t.slice(1); };
  if (g.highway) return ROADS[g.highway.replace('_link', '')] || 'Road';
  for (const k of ['amenity', 'shop', 'tourism', 'leisure', 'historic', 'office', 'railway', 'natural', 'waterway', 'landuse']) if (g[k] && g[k] !== 'yes') return k === 'shop' ? `Shop: ${g[k].replaceAll('_', ' ')}` : word(g[k]);
  return g.building ? 'Building' : g.place ? word(g.place) : 'Thing on the map';
}
// The first month in which the map file has this thing: a search by halves. It assumes that nobody deleted the thing and brought it back.
async function since(file, r, x, y, day) {
  const e = .15 * KY, box = [Math.max(r.box[0], x - e), Math.max(r.box[1], y - e), Math.min(r.box[2], x + e), Math.min(r.box[3], y + e)];
  const has = async d => (await file.view(box, d * DAY)).rows.some(o => o.id === r.id && o.way === r.way);
  let a = -1, b = monthOf(day); // not there at the start of month a, there on the day itself, in month b
  while (b - a > 1) { const m = (a + b) >> 1; if (await has(firstDay(m))) b = m; else a = m; }
  if (b === 0) return `${at0.getUTCFullYear()} or earlier`;
  // It is there on the first day of month b, so it came in the month before, or it came in the month of the day itself.
  const m = await has(firstDay(b)) ? b - 1 : b;
  return new Date(firstDay(m) * DAY * 1000).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });
}
function pick(e) {
  if (!shown) return;
  const c = $('view').getBoundingClientRect(), s = state.km / c.width; // km per pixel
  const x = state.x + (e.clientX - c.left - c.width / 2) * s * kx(), y = state.y - (e.clientY - c.top - c.height / 2) * s * KY;
  const px = (dx, dy) => Math.hypot(dx / kx(), dy / KY) / s;
  const old = (e.clientX - c.left) / c.width < state.split, day = old ? shown.day : LAST; // which of the two maps
  let best = null;
  for (const r of (old ? shown : newest).rows) {
    const k = kind(r);
    let score = Infinity;
    if (k.point) { if (state.km > (k.point === 1 ? 1.2 : 1.7)) continue; const d = px(r.parts[0][0] - x, r.parts[0][1] - y); if (d < 8) score = d / 100; }
    else if (k.area) {
      let inside = false;
      for (const p of r.parts) for (let i = 0, j = p.length - 2; i < p.length; j = i, i += 2)
        if ((p[i + 1] > y) !== (p[j + 1] > y) && x < (p[j] - p[i]) * (y - p[i + 1]) / (p[j + 1] - p[i + 1]) + p[i]) inside = !inside;
      if (inside) score = 2 + (r.box[2] - r.box[0]) * (r.box[3] - r.box[1]);
    } else if (k.road || k.line) for (const p of r.parts) for (let i = 2; i < p.length; i += 2) {
      const ax = (p[i - 2] - x) / kx() / s, ay = (p[i - 1] - y) / KY / s, bx = (p[i] - x) / kx() / s, by = (p[i + 1] - y) / KY / s;
      const l = (bx - ax) ** 2 + (by - ay) ** 2, f = l ? clamp(-(ax * (bx - ax) + ay * (by - ay)) / l, 0, 1) : 0;
      const d = Math.hypot(ax + f * (bx - ax), ay + f * (by - ay));
      if (d < 6) score = Math.min(score, 1 + d / 10);
    }
    if (score < (best?.score ?? Infinity)) best = { r, score };
  }
  const box = $('thing');
  box.hidden = !best;
  if (!best) return;
  // Names and tags come from volunteers, so they enter the page as text and never as HTML.
  const { r } = best, el = (n, t) => Object.assign(document.createElement(n), { textContent: t }), list = document.createElement('dl');
  for (const [k, v] of Object.entries(r.tags)) list.append(el('dt', k), el('dd', v));
  const link = Object.assign(el('a', 'All versions on openstreetmap.org'), { href: `https://www.openstreetmap.org/${r.way ? 'way' : 'node'}/${r.id}/history`, target: '_blank', rel: 'noopener' });
  const name = r.tags['name:en'] || r.tags.name, first = el('p', 'On the map since …'), more = document.createElement('details');
  more.append(el('summary', 'All details'), list, link);
  const close = Object.assign(el('button', '×'), { className: 'close', onclick: () => { box.hidden = true; } });
  close.setAttribute('aria-label', 'Close');
  box.replaceChildren(close, el('b', name || plain(r.tags)), ...(name ? [el('div', plain(r.tags))] : []), first, more);
  since(reader(), r, x, y, day).then(t => { first.textContent = `On the map since ${t}`; }, () => { first.remove(); });
}

// ---------- start ----------
function follow() { // the address says the place, the size of the view and the date
  const link = location.hash.slice(1).split(','), when = Date.parse(link[3]) / 1000 / DAY;
  if (link.length !== 4 || ![link[0], link[1], link[2], when].every(v => Number.isFinite(+v))) return false;
  const far = ({ limits: [x0, y0, x1, y1] }) => Math.hypot(+link[0] - (x0 + x1) / 2, +link[1] - (y0 + y1) / 2);
  stop(); $('thing').hidden = true;
  choose(Object.keys(CITIES).reduce((a, b) => (far(CITIES[b]) < far(CITIES[a]) ? b : a))); // the nearest city
  state.day = clamp(Math.floor(when), FIRST, LAST); state.km = clamp(+link[2], MIN_KM, MAX_KM);
  move(+link[0], +link[1]);
  return true;
}
addEventListener('hashchange', follow); // a new link in a page that is already open
if (!follow()) {
  // "open" in cities.json is the first view: a city, a place and a date.
  choose(CITIES[OPEN?.city] ? OPEN.city : FIRST_CITY);
  if (OPEN) state.day = clamp(Date.parse(OPEN.date) / 1000 / DAY, FIRST, LAST);
  move(...(city().places[OPEN?.place] ?? Object.values(city().places)[0]));
}
if (!seen()) hint('line');
let area = ''; // the observer also fires once at the start, when nothing changed
new ResizeObserver(() => { const now = `${$('map').clientWidth}x${$('map').clientHeight}`; if (area && area !== now) update(); area = now; }).observe($('map'));
matchMedia('(prefers-color-scheme: dark)').onchange = () => { timeline(); if (shown) paint(); };
window.mtm = { reader, state, update, CITIES, counts, since }; // for checks in the console
