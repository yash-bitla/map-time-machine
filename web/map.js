import { Reader, httpRange, DAY } from './reader.js';
import { seaOf } from './sea.js';
import { HINT } from './hint.js';
import { LISTS } from './lists.js';

const { start, end, host, cities: CITIES } = await (await fetch('cities.json')).json();
const FIRST = Date.parse(start) / 1000 / DAY, LAST = Date.parse(end) / 1000 / DAY - 1; // days since 1970
// The page keeps a small distance from the edge of the data.
for (const c of Object.values(CITIES)) c.limits = c.box.map((v, i) => v + (i < 2 ? .01 : -.01));
const DATA = location.hostname === 'localhost' ? 'data/' : host; // serve.mjs or the storage of the public page
const MIN_KM = .3, MAX_KM = 5, KY = 1 / 111.32;
const $ = id => document.getElementById(id);
const FIRST_CITY = Object.keys(CITIES)[0];
const state = { city: FIRST_CITY, x: 0, y: 0, km: 2, day: 16071, fresh: false, both: false };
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
function draw(canvas, rows, sea, older) {
  const css = getComputedStyle(document.documentElement), col = n => css.getPropertyValue('--' + n);
  const ratio = devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight;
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
    if (a.k.point === 1 && state.km > 1.2 && !a.fresh) continue;
    const [x, y] = a.r.parts[0];
    c.beginPath(); c.arc(X(x), Y(y), a.k.point === 2 ? 3 : 1.7, 0, 7); c.fillStyle = col(a.fresh ? 'new' : a.k.point === 2 ? 'place' : 'edge'); c.fill();
  }
  // Names: large things first, and never one name on top of another.
  c.font = '600 12px -apple-system, "Segoe UI", sans-serif'; c.textAlign = 'center'; c.lineWidth = 3.5; c.strokeStyle = col('land'); c.fillStyle = col('maptext');
  const used = [], names = new Set();
  const rank = a => (a.k.road ? a.k.road * 1e-6 : a.r.type === 1 ? 1e-9 : a.area);
  for (const a of all.filter(a => (a.k.road || a.k.area || a.k.point === 2) && a.r.tags.name).sort((a, b) => rank(b) - rank(a))) {
    const name = a.r.tags['name:en'] || a.r.tags.name;
    if (used.length >= 45) break;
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
let shown = null, dirty = false, running = null;
const viewBox = () => {
  const w = state.km / 2 * kx(), h = state.km / 2 * KY * $('mapA').clientHeight / $('mapA').clientWidth;
  return [state.x - w, state.y - h, state.x + w, state.y + h];
};
let addressTimer = 0;
function saveAddress() {
  history.replaceState(null, '', `#${state.x.toFixed(5)},${state.y.toFixed(5)},${state.km.toFixed(2)},${new Date(state.day * DAY * 1000).toISOString().slice(0, 10)}`);
}
function update() {
  $('date').textContent = say(state.day); $('day').value = state.day;
  // Within 100 m of a place, the menu names it. After a drag it does not, so the same place can be chosen again.
  $('place').value = Object.entries(city().places).find(([, [x, y]]) => Math.hypot((x - state.x) / kx(), (y - state.y) / KY) < .1)?.[0] ?? '';
  clearTimeout(addressTimer); addressTimer = setTimeout(saveAddress, 400); // Safari allows few changes
  if (shown) paint(); // move the old picture at once, then load
  dirty = true;
  return running ??= (async () => {
    while (dirty) {
      dirty = false;
      const file = reader(), hint = HINT[state.city], box = viewBox(), day = state.day, { bytes, requests } = file.total, began = performance.now();
      try {
        const now = await file.view(box, day * DAY);
        const past = state.fresh ? await file.view(box, (day - 365) * DAY) : null;
        const newest = state.both ? await file.view(box, LAST * DAY) : null;
        const sea = (rows, day) => seaOf(rows, box, day, hint);
        shown = { rows: now.rows, sea: sea(now.rows, day), newestSea: newest && sea(newest.rows, LAST), day, older: past && new Set(past.rows.map(r => (r.way ? 'w' : 'n') + r.id)), newest: newest?.rows };
        $('error').hidden = true;
      } catch (e) {
        if (e.changed) { // lists.js is older than the map file: load the start from the file
          for (const [id, c] of Object.entries(CITIES)) if (c.reader === file) { delete LISTS[id]; c.reader = null; }
          dirty = true; continue;
        }
        $('error').textContent = `Could not load this view: ${e.message}`; $('error').hidden = false; continue; }
      const b = file.total.bytes - bytes, n = file.total.requests - requests;
      paint();
      $('count').textContent = `${shown.rows.length.toLocaleString('en')} things in this view`;
      $('last').textContent = b ? `Last load: ${size(b)}, ${n} requests, ${Math.round(performance.now() - began)} ms` : 'Last load: 0 KB, all from memory';
      $('sum').textContent = `Total: ${size(file.total.bytes)}${file.fetchRange.size ? ` of a ${Math.round(file.fetchRange.size / 1e6).toLocaleString('en')} MB file` : ''}`;
    }
    running = null;
  })();
}
function paint() {
  draw($('mapA'), shown.rows, shown.sea, shown.older);
  $('capA').textContent = say(shown.day);
  if (state.both && shown.newest) { draw($('mapB'), shown.newest, shown.newestSea); $('capB').textContent = `${say(LAST)} (newest)`; }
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
  const c = $('mapA').getBoundingClientRect(), km = clamp(state.km * f, MIN_KM, MAX_KM), g = 1 - km / state.km;
  const dx = at ? (at[0] - c.left) / c.width - .5 : 0, dy = at ? .5 - (at[1] - c.top) / c.height : 0;
  move(state.x + dx * state.km * kx() * g, state.y + dy * state.km * KY * c.height / c.width * g, km);
};
for (const [id, c] of Object.entries(CITIES)) $('city').add(new Option(c.name, id));
function choose(id) {
  state.city = $('city').value = id;
  $('place').replaceChildren(Object.assign(new Option('Choose a place', ''), { disabled: true, hidden: true }), ...Object.keys(city().places).map(n => new Option(n)));
}
$('city').onchange = e => { $('thing').hidden = true; choose(e.target.value); move(...Object.values(city().places)[0], 2); }; // the date stays
$('place').onchange = e => { $('thing').hidden = true; move(...city().places[e.target.value], 2); };
Object.assign($('day'), { min: FIRST, max: LAST });
$('day').oninput = e => { stop(); state.day = +e.target.value; $('thing').hidden = true; update(); };
$('fresh').onchange = e => { state.fresh = e.target.checked; $('freshnote').hidden = !state.fresh; update(); };
$('both').onchange = e => { state.both = e.target.checked; $('figB').hidden = !state.both; update(); };
$('in').onclick = () => zoom(1 / 1.5); $('out').onclick = () => zoom(1.5);

let playing = 0;
function stop() { playing = 0; $('play').textContent = 'Play'; }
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
};

for (const canvas of [$('mapA'), $('mapB')]) {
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
  canvas.onpointerup = e => { fingers.delete(e.pointerId); if (travelled < 4 && canvas.id === 'mapA') pick(e); };
  canvas.onpointercancel = e => fingers.delete(e.pointerId);
  canvas.addEventListener('wheel', e => { e.preventDefault(); zoom(Math.exp(clamp(e.deltaY, -60, 60) / 300), [e.clientX, e.clientY]); }, { passive: false });
}
$('mapA').onkeydown = e => {
  const s = state.km / 6, go = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, s], ArrowDown: [0, -s] }[e.key];
  if (go) { e.preventDefault(); move(state.x + go[0] * kx(), state.y + go[1] * KY); }
  else if (e.key === '+' || e.key === '=') zoom(1 / 1.5);
  else if (e.key === '-') zoom(1.5);
};

// ---------- click on a thing ----------
function pick(e) {
  if (!shown) return;
  const c = $('mapA').getBoundingClientRect(), s = state.km / c.width; // km per pixel
  const x = state.x + (e.clientX - c.left - c.width / 2) * s * kx(), y = state.y - (e.clientY - c.top - c.height / 2) * s * KY;
  const px = (dx, dy) => Math.hypot(dx / kx(), dy / KY) / s;
  let best = null;
  for (const r of shown.rows) {
    const k = kind(r);
    let score = Infinity;
    if (k.point) { if (k.point === 1 && state.km > 1.2) continue; const d = px(r.parts[0][0] - x, r.parts[0][1] - y); if (d < 8) score = d / 100; }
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
  const link = Object.assign(el('a', 'Its history on openstreetmap.org'), { href: `https://www.openstreetmap.org/${r.way ? 'way' : 'node'}/${r.id}/history`, target: '_blank', rel: 'noopener' });
  box.replaceChildren(el('b', r.tags['name:en'] || r.tags.name || (r.tags.building ? 'Building' : r.tags.highway ? 'Road' : 'No name')), el('div', `As mapped on ${say(shown.day)}`), list, link);
}

// ---------- start ----------
const link = location.hash.slice(1).split(','), when = Date.parse(link[3]) / 1000 / DAY;
if (link.length === 4 && [link[0], link[1], link[2], when].every(v => Number.isFinite(+v))) {
  const far = ({ limits: [x0, y0, x1, y1] }) => Math.hypot(+link[0] - (x0 + x1) / 2, +link[1] - (y0 + y1) / 2);
  choose(Object.keys(CITIES).reduce((a, b) => (far(CITIES[b]) < far(CITIES[a]) ? b : a))); // the nearest city
  state.day = clamp(Math.floor(when), FIRST, LAST); state.km = clamp(+link[2], MIN_KM, MAX_KM);
  move(+link[0], +link[1]);
} else { choose(FIRST_CITY); move(...Object.values(city().places)[0]); }
let area = ''; // the observer also fires once at the start, when nothing changed
new ResizeObserver(() => { const now = `${$('maps').clientWidth}x${$('maps').clientHeight}`; if (area && area !== now) update(); area = now; }).observe($('maps'));
matchMedia('(prefers-color-scheme: dark)').onchange = () => shown && paint();
window.mtm = { reader, state, update, CITIES }; // for checks in the console
