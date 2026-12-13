/* Witness frontend: plain JS, no build step. API contract: ../CONTRACT.md */
(() => {
'use strict';

const params = new URLSearchParams(location.search);
const FORCE_DEMO = params.has('demo') || /\.vercel\.app$/.test(location.hostname);
// Offline static hosts replay the recorded runs for the sample crashes from static-replay/.
const STATIC_REPLAY = 'static-replay/';
// Served by the backend at "/", so the API is same-origin. When opened from disk, try the default backend port.
const API = params.get('api') || window.WITNESS_API || (location.protocol === 'file:' ? 'http://127.0.0.1:8787' : '');
// Static hosts run offline (recorded/practice) unless config.js names a backend that answers /api/health.
let OFFLINE = FORCE_DEMO;
const RADIUS = 100;
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;

const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const sleep = ms => new Promise(r => setTimeout(r, ms));

/* ---------- state ---------- */
let S = fresh();
function fresh() {
  return { crash: null, premises: [], byId: {}, results: {}, sel: null, approved: new Set(), edits: {}, running: false, done: false, demo: false, cameras: 0, step: 0, tab: null, userTab: false, frames: {}, aviewId: null, aviewSel: null, aviewLatest: null, aviewUntil: 0, aviewFlash: 0, avdismissed: false };
}

/* ---------- map (MapLibre GL, pitched 3D) ---------- */
// Without WebGL MapLibre throws; fall back to a no-op map so search and letters still work.
const NOOP = new Proxy(function () {}, { get: () => NOOP, apply: () => undefined });
let MAP_OK = true, map;
try {
  map = new maplibregl.Map({
    container: 'map', style: 'https://tiles.openfreemap.org/styles/dark',
    center: [-98.35, 39.5], zoom: 3, maxPitch: 75, attributionControl: { compact: true }
  });
} catch (e) { console.warn('3D map unavailable', e); MAP_OK = false; map = NOOP; }
map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), 'top-left');
const EMPTY = { type: 'FeatureCollection', features: [] };
const srcData = { radius: EMPTY, premises: EMPTY };
function setSrc(id, data) { srcData[id] = data; const s = map.getSource(id); if (s) s.setData(data); }
const M_LAT = 111320, mLng = lat => M_LAT * Math.cos(lat * Math.PI / 180);
function distM(a, b) { return Math.hypot((b.lat - a.lat) * M_LAT, (b.lng - a.lng) * mLng(a.lat)); }
function circlePoly(c, r) {
  const ring = [];
  for (let i = 0; i <= 64; i++) { const t = i / 64 * 2 * Math.PI; ring.push([c.lng + r * Math.sin(t) / mLng(c.lat), c.lat + r * Math.cos(t) / M_LAT]); }
  return { type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [ring] } };
}
function squarePoly(p, half) {
  const dy = half / M_LAT, dx = half / mLng(p.lat);
  return [[[p.lng - dx, p.lat - dy], [p.lng + dx, p.lat - dy], [p.lng + dx, p.lat + dy], [p.lng - dx, p.lat + dy], [p.lng - dx, p.lat - dy]]];
}
map.on('load', () => {
  const layers = map.getStyle().layers, firstSymbol = layers.find(l => l.type === 'symbol')?.id;
  const ext = layers.filter(l => l.type === 'fill-extrusion');
  if (ext.length) for (const l of ext) { map.setPaintProperty(l.id, 'fill-extrusion-color', '#2b3d48'); map.setPaintProperty(l.id, 'fill-extrusion-opacity', 0.9); }
  else map.addLayer({ id: 'w-buildings', type: 'fill-extrusion', source: 'openmaptiles', 'source-layer': 'building', minzoom: 14,
    paint: { 'fill-extrusion-color': '#2b3d48', 'fill-extrusion-opacity': 0.9,
      'fill-extrusion-height': ['coalesce', ['get', 'render_height'], 8], 'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0] } }, firstSymbol);
  map.addSource('radius', { type: 'geojson', data: srcData.radius });
  map.addLayer({ id: 'radius-fill', type: 'fill', source: 'radius', paint: { 'fill-color': '#d6127e', 'fill-opacity': 0.1 } }, ext[0]?.id || 'w-buildings');
  map.addLayer({ id: 'radius-line', type: 'line', source: 'radius', paint: { 'line-color': '#e0904f', 'line-width': 2, 'line-dasharray': [3, 3] } });
  map.addSource('premises', { type: 'geojson', data: srcData.premises });
  const color = ['match', ['get', 'state'], 'cam', COLORS.cam, 'maybe', COLORS.maybe, 'no', COLORS.no, COLORS.wait];
  map.addLayer({ id: 'premises-3d', type: 'fill-extrusion', source: 'premises', filter: ['==', '$type', 'Polygon'],
    paint: { 'fill-extrusion-color': color, 'fill-extrusion-height': ['case', ['get', 'sel'], 20, 12], 'fill-extrusion-opacity': 0.95 } });
  // Dots draw above the extrusions so a premises inside a tall building stays visible and clickable.
  map.addLayer({ id: 'premises-dot', type: 'circle', source: 'premises', filter: ['==', '$type', 'Point'],
    paint: { 'circle-color': color, 'circle-radius': ['case', ['get', 'sel'], 11, 8], 'circle-stroke-color': '#fff', 'circle-stroke-width': 3, 'circle-pitch-alignment': 'viewport' } });
  map.on('click', 'premises-dot', e => { const id = e.features[0]?.properties.id; if (id) select(id, true); });
  map.on('mouseenter', 'premises-dot', e => { map.getCanvas().style.cursor = 'pointer'; showTip(e.features[0]?.properties.id); });
  map.on('mouseleave', 'premises-dot', () => { map.getCanvas().style.cursor = ''; if (S.sel) showTip(S.sel); else tip.remove(); });
});
const tip = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 14, className: 'w-tip' });
function showTip(id) { const p = S.byId[id]; if (p && MAP_OK) tip.setLngLat([p.lng, p.lat]).setText(p.name).addTo(map); }

/* Camera choreography: fly in, orbit a little per premises while walking, slow orbit when done until touched. */
let orbitRaf = 0, orbitGen = 0, camBearing = -20;
function stopOrbit() { cancelAnimationFrame(orbitRaf); orbitRaf = 0; orbitGen++; }
function startOrbit() {
  stopOrbit();
  if (REDUCED) return;
  const spin = () => { if (map.isEasing()) return stopOrbit(); map.setBearing(map.getBearing() + 0.04); orbitRaf = requestAnimationFrame(spin); };
  orbitRaf = requestAnimationFrame(spin);
}
for (const ev of ['mousedown', 'touchstart', 'wheel']) $('map').addEventListener(ev, stopOrbit, { passive: true, capture: true });
function flyToCrash() {
  stopOrbit(); camBearing = -20;
  map.flyTo({ center: [S.crash.lng, S.crash.lat], zoom: 17.2, pitch: 60, bearing: camBearing, duration: REDUCED ? 0 : 3500, essential: true });
}
function followAgent(lat, lng) {
  if (!S.running) return;
  camBearing += 15;
  map.easeTo({ center: [lng, lat], zoom: 17.6, pitch: 62, bearing: camBearing, duration: REDUCED ? 0 : 2200 });
}
function panToPremise(p) { stopOrbit(); map.easeTo({ center: [p.lng, p.lat], zoom: Math.max(map.getZoom(), 17.4), duration: REDUCED ? 0 : 900 }); }
/* End of a run: frame the 100 m circle and every premises (or the crash and its cameras) at a 3D pitch. */
function orbitOut() {
  if (!S.crash || !MAP_OK) return;
  stopOrbit();
  const gen = orbitGen, c = S.crash, dy = RADIUS / M_LAT, dx = RADIUS / mLng(c.lat);
  const found = cams(), pts = (found.length ? found : S.premises).map(p => [p.lng, p.lat]);
  const b = new maplibregl.LngLatBounds([c.lng, c.lat], [c.lng, c.lat]);
  if (!found.length) { b.extend([c.lng - dx, c.lat - dy]); b.extend([c.lng + dx, c.lat + dy]); }
  for (const pt of pts) b.extend(pt);
  const cv = map.getCanvas(), pad = Math.round(Math.min(64, cv.clientWidth * .12, cv.clientHeight * .12));
  // Fit at the final bearing; step back 0.5 zoom so pitch and the slow orbit keep every pin in view.
  const bearing = map.getBearing(), cam = map.cameraForBounds(b, { padding: { top: pad, bottom: pad + 24, left: pad, right: pad }, bearing, maxZoom: 18 });
  map.easeTo({ center: cam?.center || [c.lng, c.lat], zoom: cam ? cam.zoom - .5 : 16.8, bearing, pitch: 50, duration: REDUCED ? 0 : 2500 });
  if (!REDUCED) map.once('moveend', () => { if (S.done && gen === orbitGen) startOrbit(); });
}

const COLORS = { wait: '#a8551b', cam: '#d6127e', maybe: '#f0a020', no: '#8a979d' };
function pinState(p) {
  const r = S.results[p.id];
  if (!r) return 'wait';
  return r.camera_visible ? 'cam' : r.possible && !r.dismissed ? 'maybe' : 'no';
}
let pins = {}, agent = null, agentAnim = null, crashMk = [];
function drawPremises() {
  const features = [];
  for (const p of S.premises) {
    const properties = { id: p.id, state: pinState(p), sel: S.sel === p.id };
    features.push({ type: 'Feature', properties, geometry: { type: 'Polygon', coordinates: squarePoly(p, 3) } });
    features.push({ type: 'Feature', properties, geometry: { type: 'Point', coordinates: [p.lng, p.lat] } });
  }
  setSrc('premises', { type: 'FeatureCollection', features });
}
let pinT = 0;
function refreshPin(id) { if (S.byId[id] && pins[id]) { cancelAnimationFrame(pinT); pinT = requestAnimationFrame(drawPremises); } }

function clearMap() {
  stopOrbit(); hideAgent(); tip.remove();
  crashMk.forEach(m => m.remove()); crashMk = []; pins = {};
  setSrc('radius', EMPTY); setSrc('premises', EMPTY);
}
function drawCrash() {
  clearMap();
  if (!MAP_OK) return;
  const c = S.crash, el = document.createElement('div');
  el.className = 'crash-mk';
  el.innerHTML = '<span class="ring"></span><span class="core"></span><b>Crash</b>';
  crashMk.push(new maplibregl.Marker({ element: el }).setLngLat([c.lng, c.lat]).addTo(map));
  const lab = document.createElement('div');
  lab.className = 'radius-lab'; lab.textContent = RADIUS + ' m';
  crashMk.push(new maplibregl.Marker({ element: lab, anchor: 'bottom' }).setLngLat([c.lng, c.lat + RADIUS / M_LAT]).addTo(map));
  setSrc('radius', { type: 'FeatureCollection', features: [circlePoly(c, RADIUS)] });
}
function drawPins() {
  for (const p of S.premises) pins[p.id] = true;
  drawPremises();
}

function moveAgent(lat, lng) {
  if (!MAP_OK || lat == null || lng == null || Math.abs(lat) > 90) return;
  followAgent(lat, lng);
  if (!agent) {
    const el = document.createElement('div');
    el.className = 'agent-icon';
    el.innerHTML = '<div class="agent"><span class="ring"></span><span class="core"></span><span class="lab">walking</span></div>';
    agent = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(map);
    return;
  }
  if (agentAnim) cancelAnimationFrame(agentAnim);
  const from = agent.getLngLat();
  if (REDUCED) { agent.setLngLat([lng, lat]); return; }
  const t0 = performance.now(), dur = 1200;
  const step = now => {
    const k = Math.min(1, (now - t0) / dur), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    agent?.setLngLat([from.lng + (lng - from.lng) * e, from.lat + (lat - from.lat) * e]);
    if (k < 1) agentAnim = requestAnimationFrame(step);
  };
  agentAnim = requestAnimationFrame(step);
}
function hideAgent() { if (agentAnim) cancelAnimationFrame(agentAnim); if (agent) { agent.remove(); agent = null; } }

/* If list 1 arrived before contact enrichment finished, top it up once in place. */
function refreshContacts(crash) {
  setTimeout(async () => {
    try {
      const b = await getJSON(`/api/businesses?lat=${crash.lat}&lng=${crash.lng}&radius=${RADIUS}`);
      for (const np of b.premises || []) {
        const p = S.byId[np.id];
        if (!p) continue;
        p.phone = np.phone || p.phone;
        p.website = np.website || p.website;
        p.email = np.email || p.email;
        if (np.address?.full && !p.address?.full) p.address = np.address;
        if (np.sources) p.sources = np.sources;
        if (np.owner_of_record) p.owner_of_record = np.owner_of_record;
        if (np.property) p.property = np.property;
      }
      renderList();
    } catch (e) { console.warn('Contact refresh failed', e); }
  }, 20000);
}

/* ---------- status line ---------- */
const STEPS = ['Finding places nearby', 'Walking the street', 'Cameras found'];
function stepsHtml() {
  return STEPS.map((t, i) => {
    const n = i + 1, cls = n < S.step ? 'past' : n === S.step ? 'on' : '';
    const label = n === 3 && S.step === 3 ? `${S.cameras} ${S.cameras === 1 ? 'camera' : 'cameras'} found` : t;
    return `<span class="${cls}">${n < S.step ? '✓' : n}. ${label}</span>`;
  }).join('<span class="arr">→</span>');
}
function status(html, opts = {}) {
  const el = $('status');
  el.classList.toggle('done', !!opts.done);
  const steps = S.step ? `<div class="steps">${stepsHtml()}</div>` : '';
  el.innerHTML = steps + (opts.busy ? '<i class="pulse" aria-hidden="true"></i>' : '') + html + (S.recorded ? ` <span class="note">Recorded run · ${esc(S.recorded)}</span>` : S.demo ? ' <span class="note">(practice run with made-up places)</span>' : '');
}

/* ---------- API ---------- */
async function getJSON(path) {
  const r = await fetch(API + path, { headers: { Accept: 'application/json' } });
  if (!r.ok) throw await httpError(r);
  return r.json();
}
async function httpError(r) { // a 429 carries plain words for the person (public demo limit)
  const e = new Error('HTTP ' + r.status);
  if (r.status === 429) e.limited = (await r.json().catch(() => ({}))).detail || 'Live scans are limited right now.';
  return e;
}
async function scanStream(body, onEvent) {
  const r = await fetch(API + '/api/scan', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' }, body: JSON.stringify(body)
  });
  if (!r.ok || !r.body) throw await httpError(r);
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf('\n')) >= 0) {
      const line = buf.slice(0, i).replace(/\r$/, ''); buf = buf.slice(i + 1);
      if (!line.startsWith('data:')) continue;
      const data = line.slice(5).trim();
      if (!data) continue;
      try { onEvent(JSON.parse(data)); } catch (e) { console.warn('bad event', data, e); }
    }
  }
  const tail = buf.trim();
  if (tail.startsWith('data:')) { try { onEvent(JSON.parse(tail.slice(5).trim())); } catch {} }
}
const evidenceSrc = u => !u ? null : /^(data:|https?:)/.test(u) ? u : API + u;

/* ---------- "What the agent sees" live view ---------- */
function onFrame(ev) {
  const id = ev.premise_id;
  if (!id || !ev.jpeg) return;
  const name = ev.name || S.byId[id]?.name || 'the next place';
  S.frames[id] = { src: /^(data:|https?:)/.test(ev.jpeg) ? ev.jpeg : 'data:image/jpeg;base64,' + ev.jpeg, at: Date.now(), name };
  S.aviewLatest = id;
  if (S.avdismissed) return;
  paintDots();
  if (Date.now() < S.aviewUntil) return;
  if (S.aviewSel && id !== S.aviewSel) return;
  showFrame(S.aviewSel || id);
}
function showFrame(id) {
  const f = S.frames[id];
  if (!f) return;
  S.aviewId = id;
  $('aview').hidden = false;
  $('aviewname').textContent = 'Looking at ' + f.name + '…';
  $('aviewimg').src = f.src;
  paintDots();
}
function paintDots() {
  const ids = Object.keys(S.frames);
  const dots = $('aviewdots');
  dots.hidden = ids.length < 2;
  if (ids.length >= 2) {
    dots.innerHTML = ids.map(p => `<button class="adot${p === S.aviewId ? ' on' : ''}" data-aprem="${esc(p)}" title="Watch this view; click again to follow the latest" aria-label="Show the view for ${esc(S.frames[p].name)}"></button>`).join('');
  }
}
function flashFound(r) {
  if (S.avdismissed) return;
  const el = $('aview'), name = S.byId[r.premise_id]?.name;
  el.hidden = false;
  el.classList.add('found');
  const img = evidenceSrc(r.evidence_zoom_url || r.evidence_url);
  if (img) $('aviewimg').src = img;
  $('aviewname').textContent = 'Camera found' + (name ? ' at ' + name : '');
  S.aviewUntil = Date.now() + 2000;
  const st = S, tok = ++S.aviewFlash;
  setTimeout(() => {
    if (st !== S || tok !== S.aviewFlash) return;
    el.classList.remove('found');
    S.aviewUntil = 0;
    if (S.done) { el.hidden = true; return; }
    const id = S.aviewSel || S.aviewLatest;
    if (id && S.frames[id]) showFrame(id);
  }, 2000);
}

/* ---------- event handling (shared by live + demo) ---------- */
let scanTotal = 0, scanIdx = 0;
function onEvent(ev) {
  if (ev.type === 'start') {
    scanTotal = ev.total || S.premises.length; scanIdx = 0;
    S.step = 2;
    status(`Walking the street to look for cameras at ${scanTotal} places…`, { busy: true });
  } else if (ev.type === 'walking') {
    const p = S.byId[ev.premise_id];
    if (p && p._seen !== true) { p._seen = true; scanIdx++; }
    if (ev.total) scanTotal = ev.total;
    const n = ev.index != null ? ev.index : scanIdx;
    moveAgent(ev.lat ?? p?.lat, ev.lng ?? p?.lng);
    const name = ev.name || (p ? p.name : 'the next place');
    status(`Looking at <b>${esc(name)}</b> from the street, ${Math.max(n, 1)} of ${scanTotal}`, { busy: true });
  } else if (ev.type === 'frame') {
    onFrame(ev);
  } else if (ev.type === 'result') {
    S.results[ev.premise_id] = ev;
    if (ev.camera_visible) { S.cameras++; flashFound(ev); if (!S.userTab) S.tab = 'cams'; }
    refreshPin(ev.premise_id);
    renderList(); counts();
  } else if (ev.type === 'done') {
    for (const id of Object.keys(ev.unchecked || {})) {
      if (!S.results[id] && S.byId[id]) { S.results[id] = { premise_id: id, camera_visible: false, checked: false }; refreshPin(id); }
    }
    finish(ev.cameras ?? S.cameras);
  } else if (ev.type === 'error') {
    status(esc(ev.message || 'Something went wrong while looking.'));
  }
}
function finish(n) {
  if (S.done) return;
  S.done = true; S.running = false; hideAgent(); orbitOut();
  if (Date.now() >= S.aviewUntil) $('aview').hidden = true;
  if (Object.keys(S.frames).length) $('avreplay').hidden = false;
  // Anything never looked at counts as skipped.
  for (const p of scanned()) if (!S.results[p.id]) { S.results[p.id] = { premise_id: p.id, camera_visible: false, skipped: true }; refreshPin(p.id); }
  S.step = 3; S.cameras = n;
  status(n
    ? `<span>${n === 1 ? 'A camera nearby may have filmed the crash. Its letter is ready to check.' : `${n} cameras nearby may have filmed the crash. Their letters are ready to check.`}</span><button type="button" class="go rt-next" data-letter>${n === 1 ? '1 camera found' : `${n} cameras found`} → Review letter</button>`
    : maybes().length ? `No clear cameras, but ${maybes().length} possible ${maybes().length === 1 ? 'camera is' : 'cameras are'} worth a look — check each photo under Worth a look.` : 'No clear cameras found near the crash. Everyone nearby lists every place you could still contact — download it as a list.', { done: true });
  $('go').disabled = false; $('go').textContent = 'Find footage';
  if (n && !S.sel) { const first = cams()[0]; if (first) select(first.id, false, true); }
  renderList(); counts();
}

/* ---------- panel ---------- */
const cams = () => S.premises.filter(p => S.results[p.id]?.camera_visible);
// Near misses (0.35-0.7): shown for a human to judge; never lettered until promoted.
const maybes = () => S.premises.filter(p => { const r = S.results[p.id]; return r?.possible && !r.camera_visible && !r.dismissed; });
let scanSet = null;
const scanned = () => scanSet || S.premises;
function curTab() { return S.tab || (cams().length || maybes().length ? 'cams' : 'all'); }
function counts() {
  $('rt-n-cams').textContent = cams().length;
  $('rt-n-cams').classList.toggle('hot', cams().length > 0);
  $('rt-n-all').textContent = S.premises.length;
  const t = curTab();
  $('rt-tab-cams').setAttribute('aria-selected', String(t === 'cams'));
  $('rt-tab-all').setAttribute('aria-selected', String(t === 'all'));
}
function chip(p) {
  const r = S.results[p.id];
  if (!r) return S.running ? '<span class="rt-chip wait">Checking…</span>' : '<span class="rt-chip">Not checked (time limit)</span>';
  if (r.camera_visible) return '<span class="rt-chip cam">Camera seen</span>';
  if (r.possible && !r.dismissed) return '<span class="rt-chip maybe">Possible camera</span>';
  if (r.no_imagery) return '<span class="rt-chip">No street imagery</span>';
  if (r.skipped || r.checked === false) return '<span class="rt-chip">Not checked (time limit)</span>';
  return '<span class="rt-chip">No camera seen</span>';
}
const confWords = c => c == null ? '' : c >= .9 ? 'Very sure it is a camera' : c >= .7 ? 'Fairly sure it is a camera' : c >= .5 ? 'Could be a camera' : 'Not sure it is a camera';
function photoLine(r) {
  const src = r.source === 'mapillary' ? 'Mapillary street photo' : r.street_view_url || r.evidence_url ? 'Google Street View photo' : '';
  const when = r.captured_at ? new Date(r.captured_at).toLocaleDateString('en-US', { year: 'numeric', month: 'short' }) : '';
  const txt = [src, when && 'taken ' + when].filter(Boolean).join(', ');
  const link = r.street_view_url ? ` · <a href="${esc(r.street_view_url)}" target="_blank" rel="noopener">Open it</a>` : '';
  return txt ? `<p class="rt-src">${esc(txt)}${link}</p>` : '';
}
function renderList() {
  const el = $('list');
  counts();
  if (!S.premises.length) {
    el.innerHTML = `<p class="empty">${S.crash ? 'No businesses found within 100 m of this crash.' : 'Nothing here yet — cameras and businesses will appear as we find them.'}</p>`;
    return;
  }
  const list = cams(), approved = list.filter(p => S.approved.has(p.id)).length;
  if (curTab() === 'cams') {
    const head = `<div class="rt-head"><span>${list.length} ${list.length === 1 ? 'camera' : 'cameras'} · ${approved} ${approved === 1 ? 'letter' : 'letters'} approved</span><button type="button" class="go rt-act" data-act="print">Print approved letters</button></div>`;
    const cards = list.length ? list.map(p => {
      const r = S.results[p.id];
      return `<div class="rt-card${S.sel === p.id ? ' on' : ''}" data-id="${esc(p.id)}" tabindex="0" role="button" aria-label="${esc(p.name)}, show on map">
      <button class="rt-img" data-zoom="${esc(p.id)}" title="See the full photo" aria-label="See the full street photo of ${esc(p.name)}"><img src="${esc(evidenceSrc(r.evidence_zoom_url || r.evidence_url))}" alt="Close-up of the camera at ${esc(p.name)}"></button>
      <div class="rt-body"><h3>${esc(p.name)}</h3><p class="rt-addr">${esc(p.address?.full || 'Address not listed')}</p>${ownerLine(p)}
      <p class="rt-where">Camera: ${esc(r.where || 'seen on the front')}</p>${photoLine(r)}
      ${r.confidence != null ? `<p class="rt-conf">${confWords(r.confidence)}</p>` : ''}
      ${S.approved.has(p.id) ? '<span class="tag ok">Letter approved</span> ' : ''}<button type="button" class="go rt-review" data-review="${esc(p.id)}">Review letter</button></div></div>`;
    }).join('') : `<p class="empty">${S.running ? 'Cameras will appear here as they are found.' : 'No clear cameras found. <b>Everyone nearby</b> lists places you could contact anyway.'}</p>`;
    const mb = maybes(), worth = mb.length ? `<h3 class="rt-sub">Worth a look (${mb.length})</h3>` + mb.map(p => {
      const r = S.results[p.id];
      return `<div class="rt-card maybe${S.sel === p.id ? ' on' : ''}" data-id="${esc(p.id)}" tabindex="0" role="button" aria-label="${esc(p.name)}, show on map">
      <button class="rt-img" data-zoom="${esc(p.id)}" title="See the full photo" aria-label="See the full street photo of ${esc(p.name)}"><img src="${esc(evidenceSrc(r.evidence_zoom_url || r.evidence_url))}" alt="Close-up of a possible camera at ${esc(p.name)}"></button>
      <div class="rt-body"><h3>${esc(p.name)}</h3><p class="rt-addr">${esc(p.address?.full || 'Address not listed')}</p>
      <p class="rt-where">Possible camera: ${esc(r.where || 'on the front')} · ${confWords(r.confidence)}</p>${photoLine(r)}
      <button type="button" class="go rt-review" data-promote="${esc(p.id)}">It's a camera → draft letter</button> <button type="button" class="rt-dismiss" data-dismiss="${esc(p.id)}">Not a camera</button></div></div>`;
    }).join('') : '';
    el.innerHTML = head + cards + worth;
    return;
  }
  const all = S.premises.slice().sort((a, b) => (a.distance_m ?? 0) - (b.distance_m ?? 0));
  const head = `<div class="rt-head"><span>${all.length} ${all.length === 1 ? 'place' : 'places'} within ${RADIUS} m</span><button type="button" class="go rt-act" data-act="csv">Download list (CSV)</button></div>`;
  el.innerHTML = head + all.map(p => {
    const a = p.address || {}, n = norm(p.name), same = n.length > 3 && (norm(a.line) === n || norm(a.full) === n);
    const place = [[a.city, a.state].filter(Boolean).join(', '), a.zip].filter(Boolean).join(' ');
    const bits = [same ? esc(place) : esc(a.full || 'Address not listed'),
      p.phone ? `<a href="tel:${esc(p.phone.replace(/[^+\d]/g, ''))}">${esc(p.phone)}</a>` : '',
      p.website ? `<a href="${esc(p.website)}" target="_blank" rel="noopener">${esc(p.website.replace(/^https?:\/\/(www\.)?/, '').replace(/\/.*$/, ''))}</a>` : ''].filter(Boolean);
    return `<div class="rt-row${S.sel === p.id ? ' on' : ''}" data-id="${esc(p.id)}" tabindex="0" role="button" aria-label="${esc(p.name)}, show on map">
    <div class="rt-rmain"><h3>${esc(p.name)}</h3>${chip(p)}<span class="rt-dist">${p.distance_m != null ? Math.round(p.distance_m) + ' m' : ''}</span></div>
    ${bits.length ? `<p>${bits.join(' · ')}</p>` : ''}${ownerLine(p)}</div>`;
  }).join('');
}

const norm = t => String(t || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
function ownerLine(p) { return p.owner_of_record?.name ? `<p class="owner">Owner of record: ${esc(p.owner_of_record.name)}</p>` : ''; }
function ccOwner(p) {
  const o = p.owner_of_record;
  if (!o?.name) return '';
  const ra = o.registered_agent;
  return `\n\ncc: Owner of record, ${o.name}${o.mailing_address ? `\n    ${o.mailing_address}` : ''}${ra?.name ? `\n    c/o registered agent ${ra.name}${ra.address ? `, ${ra.address}` : ''}` : ''}`;
}
function crashWhere() { return S.crash?.label || `${S.crash.lat.toFixed(5)}, ${S.crash.lng.toFixed(5)}`; }
function letterText(p) {
  const r = S.results[p.id];
  const today = new Date().toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' });
  return `${today}

${p.name}
${p.address?.line || ''}
${[p.address?.city, p.address?.state].filter(Boolean).join(', ')} ${p.address?.zip || ''}

Re: Request to preserve video footage

To the owner or manager:

Our firm represents a person injured in a motor vehicle collision near your premises, at ${crashWhere()}.

A security camera at your property (${(r.where || 'on the front of the building').replace(/\.$/, '')}) may have recorded the collision or the moments before it. We ask that you keep all video from that camera, and any other camera facing the street, for the date and time of the collision, and that you do not delete or record over it.

Many systems overwrite footage within days, so please act now. We will pay any reasonable cost of making a copy. Please contact our office to arrange this.

Thank you for your help.

Sincerely,

[Paralegal name]
[Firm name, phone]${ccOwner(p)}`;
}
function renderLetter() { $('letter').hidden = true; }
function openLetter(id) {
  const p = S.byId[id], r = S.results[id];
  if (!p || !r?.camera_visible || !window.LetterDrawer) return;
  const list = cams(), when = r.captured_at ? new Date(r.captured_at).toLocaleDateString('en-US', { year: 'numeric', month: 'short' }) : '';
  LetterDrawer.open(p, S.edits[id] ?? letterText(p), text => {
    S.edits[id] = text; S.approved.add(id); afterApprove();
    const nx = cams().find(c => !S.approved.has(c.id));
    return nx ? () => { select(nx.id, false, true); openLetter(nx.id); } : null;
  }, { img: evidenceSrc(r.evidence_zoom_url || r.evidence_url), where: r.where, source: [r.source === 'mapillary' ? 'Mapillary' : 'Google Street View', when].filter(Boolean).join(', '),
    index: list.findIndex(c => c.id === id) + 1, total: list.length, approved: S.approved.has(id),
    onEdit: t => { S.edits[id] = t; }, onZoom: () => zoom(id) });
}
function saveEdit() {
  const t = $('lettertext');
  if (t && S.sel && !$('letter').hidden) S.edits[S.sel] = t.value;
}
function select(id, fromMap, quiet) {
  saveEdit();
  const prev = S.sel; S.sel = id;
  if (prev) refreshPin(prev);
  refreshPin(id);
  const p = S.byId[id];
  if (p && fromMap && !S.results[id]?.camera_visible) { S.tab = 'all'; S.userTab = true; }
  if (p && pins[id]) showTip(id);
  renderList(); renderLetter();
  const row = document.querySelector(`[data-id="${CSS.escape(id)}"]`);
  if (row && fromMap) row.scrollIntoView({ block: 'nearest', behavior: REDUCED ? 'auto' : 'smooth' });
  if (!quiet) openLetter(id);
}

/* ---------- zoom dialog ---------- */
function zoom(id) {
  const p = S.byId[id], r = S.results[id];
  if (!p || !r) return;
  $('zoomimg').src = evidenceSrc(r.evidence_url || r.evidence_zoom_url);
  $('zoomimg').alt = `Street view of ${p.name} showing the camera`;
  $('zoomcap').innerHTML = `<b>${esc(p.name)}</b>. ${esc(r.where || '')}${r.street_view_url ? ` · <a href="${esc(r.street_view_url)}" target="_blank" rel="noopener">See it on Street View</a>` : ''}`;
  const d = $('zoom');
  if (d.showModal) d.showModal(); else d.setAttribute('open', '');
}

/* ---------- events ---------- */
for (const [t, id] of [['cams', 'rt-tab-cams'], ['all', 'rt-tab-all']]) $(id).addEventListener('click', () => { S.tab = t; S.userTab = true; renderList(); });
$('list').addEventListener('click', e => {
  const act = e.target.closest('[data-act]');
  if (act) { e.stopPropagation(); $(act.dataset.act === 'csv' ? 'tab-csv' : 'printbtn')?.click(); return; }
  const z = e.target.closest('[data-zoom]');
  if (z) { e.stopPropagation(); select(z.dataset.zoom, false, true); zoom(z.dataset.zoom); return; }
  const pm = e.target.closest('[data-promote]'), dm = e.target.closest('[data-dismiss]');
  if (pm || dm) {
    e.stopPropagation();
    const id = (pm || dm).dataset[pm ? 'promote' : 'dismiss'], r = S.results[id];
    if (r) { if (pm) { r.camera_visible = true; r.promoted = true; S.cameras++; } else r.dismissed = true; }
    refreshPin(id); renderList(); counts();
    if (pm) { select(id); openLetter(id); }
    return;
  }
  const rv = e.target.closest('[data-review]');
  if (rv) {
    e.stopPropagation(); select(rv.dataset.review);
    status(`Read the letter to <b>${esc(S.byId[rv.dataset.review]?.name || '')}</b>, change anything, then press Approve.`, { done: true });
    return;
  }
  if (e.target.closest('a')) return;
  const row = e.target.closest('[data-id]');
  if (!row) return;
  const id = row.dataset.id;
  select(id, false, true);
  const p = S.byId[id];
  if (p) panToPremise(p);
});
$('list').addEventListener('keydown', e => {
  if ((e.key === 'Enter' || e.key === ' ') && (e.target.classList.contains('rt-row') || e.target.classList.contains('rt-card'))) { e.preventDefault(); select(e.target.dataset.id); }
});
function afterApprove() {
  renderList(); renderLetter();
  const left = cams().filter(c => !S.approved.has(c.id)).length;
  status(left
    ? `Letter approved — ${left} ${left === 1 ? 'letter still needs' : 'letters still need'} a look. Pick the next camera in the list.`
    : 'All letters approved — that is everything. Nothing is sent from here.', { done: !left });
}
$('letter').addEventListener('click', e => {
  if (e.target.id === 'approve') { saveEdit(); S.approved.add(S.sel); }
  else if (e.target.id === 'approveall') { saveEdit(); cams().forEach(c => S.approved.add(c.id)); }
  else return;
  afterApprove();
});
$('status').addEventListener('click', e => {
  if (!e.target.closest('[data-letter]')) return;
  const next = cams().find(c => !S.approved.has(c.id)) || cams()[0];
  if (next) select(next.id);
});
$('zoom').addEventListener('click', e => { if (e.target === $('zoom')) $('zoom').close(); });
$('aviewdots').addEventListener('click', e => {
  const b = e.target.closest('[data-aprem]');
  if (!b || !S.frames[b.dataset.aprem]) return;
  const id = b.dataset.aprem;
  if (S.aviewSel === id) { S.aviewSel = null; showFrame(S.aviewLatest); }
  else { S.aviewSel = id; showFrame(id); }
});
$('avclose').addEventListener('click', () => {
  $('aview').hidden = true; $('aview').classList.remove('found');
  S.avdismissed = true; S.aviewSel = null;
});
$('avreplay').addEventListener('click', () => {
  S.avdismissed = false; $('avreplay').hidden = true;
  const id = S.aviewSel || S.aviewLatest;
  if (id) showFrame(id);
});

$('f').addEventListener('submit', e => {
  e.preventDefault();
  if (S.running) return;
  const q = $('addr').value.trim();
  if (!q) { status('Please type the crash address or coordinates first.'); $('addr').focus(); return; }
  run(q);
});

/* ---------- main flow ---------- */
function reset() {
  S = fresh(); scanSet = null; scanTotal = 0; scanIdx = 0;
  clearMap();
  $('letter').hidden = true;
  window.LetterDrawer?.close();
  $('aview').hidden = true; $('aview').classList.remove('found');
  $('avreplay').hidden = true;
  counts(); renderList();
}
function begin(crash, premises) {
  S.crash = crash;
  S.premises = premises; S.byId = Object.fromEntries(premises.map(p => [p.id, p]));
  // Bad coordinates must not lock the search; the list still works without the map.
  try { drawCrash(); flyToCrash(); } catch (e) { console.warn('Map could not show the crash', e); }
  drawPins(); counts();
  $('legend').hidden = false;
}

async function run(q) {
  reset();
  S.running = true; S.step = 1;
  const go = $('go'); go.disabled = true; go.textContent = 'Looking…';
  if (OFFLINE) {
    const rec = await loadStaticReplay(q);
    return rec ? runStatic(rec) : runDemo(q);
  }

  status('Finding the crash on the map…', { busy: true });
  let crash, premises;
  try {
    const g = await getJSON('/api/geocode?q=' + encodeURIComponent(q));
    crash = { lat: +g.lat, lng: +g.lng, label: g.label || q };
    S.crash = crash; drawCrash();
    flyToCrash();
    status('Finding shops and homes near the crash…', { busy: true });
    const b = await getJSON(`/api/businesses?lat=${crash.lat}&lng=${crash.lng}&radius=${RADIUS}`);
    premises = b.premises || [];
    if (b.enriched === false) refreshContacts(crash);
  } catch (err) {
    if (err.limited) return stopLimited(err);
    if (!/^HTTP /.test(err.message)) {
      console.warn('Backend not reachable, showing practice run', err);
      return runDemo(q, true);
    }
    console.warn('Lookup failed', err);
    S.running = false;
    status(`We could not find <b>${esc(q)}</b> on the map. Check the spelling, or paste coordinates like <code>29.7966, -95.3985</code>.`);
    $('go').disabled = false; $('go').textContent = 'Find footage';
    return;
  }
  begin(crash, premises);
  renderList();
  if (!premises.length) { finish(0); return; }
  status(`Found ${premises.length} businesses near the crash. Now looking for cameras…`, { busy: true });
  const limit = 8;
  scanSet = premises.slice(0, limit);
  try {
    const final = !PRESETS.some(c => Math.abs(c.lat - crash.lat) < 1e-4 && Math.abs(c.lng - crash.lng) < 1e-4);
    await scanStream({ lat: crash.lat, lng: crash.lng, premises, limit, final }, onEvent);
  } catch (err) {
    console.warn('Scan stopped', err);
    if (err.limited) return stopLimited(err);
    if (!S.done && !Object.keys(S.results).length) {
      S.running = false;
      status('The camera check lost its connection before it found anything. Press <b>Find footage</b> to try again.');
      $('go').disabled = false; $('go').textContent = 'Find footage';
      return;
    }
  }
  if (!S.done) finish(S.cameras);
}

function stopLimited(err) {
  S.running = false;
  status(esc(err.limited) + '.');
  $('go').disabled = false; $('go').textContent = 'Find footage';
}

/* ---------- demo mode: scripted replay ---------- */
function streetSvg(name, where, cam, seed) {
  const hue = [28, 200, 12, 160, 45, 260, 90, 330][seed % 8];
  const camEl = cam ? `<rect x="520" y="118" width="44" height="22" rx="6" fill="#1b1b1b"/><rect x="556" y="124" width="16" height="10" rx="3" fill="#333"/><circle cx="545" cy="129" r="46" fill="none" stroke="#d6127e" stroke-width="6"/><text x="600" y="100" font-size="22" font-weight="800" fill="#d6127e" font-family="sans-serif">camera</text>` : '';
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 520"><rect width="800" height="520" fill="#bfe3ee"/><rect x="60" y="90" width="680" height="330" fill="hsl(${hue},35%,82%)"/><rect x="60" y="80" width="680" height="24" fill="hsl(${hue},30%,45%)"/><rect x="110" y="250" width="110" height="170" fill="#6b4a2b"/><rect x="270" y="200" width="200" height="120" fill="#9fc3cf" stroke="#fff" stroke-width="6"/><rect x="510" y="200" width="180" height="120" fill="#9fc3cf" stroke="#fff" stroke-width="6"/><rect x="60" y="150" width="680" height="34" fill="hsl(${hue},45%,38%)"/><text x="400" y="174" font-size="22" font-weight="700" text-anchor="middle" fill="#fff" font-family="sans-serif">${esc(name).toUpperCase()}</text><rect y="420" width="800" height="100" fill="#8d8d86"/><rect y="466" width="800" height="6" fill="#e9e1cf"/>${camEl}<text x="16" y="508" font-size="16" fill="#fff" font-family="sans-serif">Practice image, not a real photo</text></svg>`;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}
const DEMO_CRASH = { lat: 30.2496, lng: -97.7494, label: 'South Congress Ave, Austin, TX 78704' };
// Made-up businesses for the practice run (not real premises).
const DEMO = [
  ['Congress Avenue Fuel', '1500 S Congress Ave', 0.00030, 0.00042, '(512) 555-0142', 'https://example.com/congressfuel', 0.94, 'Dome camera above the pump canopy, facing the road'],
  ['SoCo Liquor', '1512 S Congress Ave', -0.00022, -0.00050, '(512) 555-0188', null, 0.88, 'Camera over the front door, pointed at the junction'],
  ['Bluebonnet Dry Cleaners', '1530 S Congress Ave', -0.00040, 0.00060, '(512) 555-0161', null, 0.42, 'A shape on the wall, too unclear to say'],
  ['Taqueria del Sur', '1525 S Congress Ave', 0.00052, -0.00020, '(512) 555-0107', 'https://example.com/taqueriadelsur', 0.81, 'Camera under the awning, west corner, faces the street'],
  ['Riverside Dental', '402 W Monroe St', 0.00070, 0.00012, '(512) 555-0119', 'https://example.com/riversidedental', 0.05, ''],
  ['Pecan Street Books', '1490 S Congress Ave', -0.00058, -0.00012, '(512) 555-0133', null, 0.77, 'Camera on the building corner, looking down South Congress'],
  ['Corner Bean Cafe', '318 W Monroe St', 0.00012, -0.00078, null, 'https://example.com/cornerbean', 0.1, ''],
  ['SoCo Laundromat', '1540 S Congress Ave', -0.00010, 0.00082, '(512) 555-0175', null, 0.5, 'Something round by the sign, not clear enough']
];
function demoPremises(crash) {
  return DEMO.map(([name, line, dlat, dlng, phone, website], i) => {
    const lat = crash.lat + dlat, lng = crash.lng + dlng;
    return {
      id: 'demo-' + i, name, kind: 'business', lat, lng,
      distance_m: Math.round(distM(crash, { lat, lng })),
      address: { line, city: 'Austin', state: 'TX', zip: '78704', full: `${line}, Austin, TX 78704` },
      phone, website, email: null, sources: ['openstreetmap']
    };
  });
}
async function runDemo(q, fellBack) {
  S.demo = true; window.__witnessArea?.show(null);
  // Use real coordinates when the user typed "lat, lng", otherwise the built-in Austin crash.
  const m = q && q.match(/^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/);
  const crash = m ? { lat: +m[1], lng: +m[2], label: `${(+m[1]).toFixed(5)}, ${(+m[2]).toFixed(5)}` } : DEMO_CRASH;
  const note = fellBack ? 'The live service is not reachable, so this is a practice run. ' : 'Practice run. ';
  status(note + 'Finding the crash on the map…', { busy: true });
  await sleep(900);
  const premises = demoPremises(crash);
  begin(crash, premises);
  renderList();
  status(`${note}Found ${premises.length} businesses within 100 m. Now looking for cameras…`, { busy: true });
  await sleep(1500);
  const gap = 1500;
  onEvent({ type: 'start', total: premises.length });
  for (let i = 0; i < premises.length; i++) {
    const p = premises[i], d = DEMO[i];
    onEvent({ type: 'walking', premise_id: p.id, name: p.name, index: i + 1, total: premises.length, lat: p.lat, lng: p.lng, heading: 0, step: 'Opening Street View' });
    onEvent({ type: 'frame', premise_id: p.id, name: p.name, jpeg: streetSvg(p.name, '', false, i) });
    await sleep(gap);
    const cam = d[6] >= 0.7;
    onEvent({ type: 'result', premise_id: p.id, camera_visible: cam, where: d[7], confidence: d[6], evidence_url: cam ? streetSvg(p.name, d[7], true, i) : null });
    await sleep(350);
  }
  onEvent({ type: 'done', cameras: cams().length });
}

/* ---------- static replay: the recorded run for a sample crash, no backend ---------- */
async function loadStaticReplay(q) {
  const m = q && q.match(/^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$/);
  if (!m) return null;
  const lat = +m[1], lng = +m[2];
  try {
    const index = await (await fetch(STATIC_REPLAY + 'index.json')).json();
    const key = Object.keys(index).find(k => Math.abs(index[k].lat - lat) < 1e-4 && Math.abs(index[k].lng - lng) < 1e-4);
    if (!key) return null;
    const get = async f => { const r = await fetch(`${STATIC_REPLAY}${key}/${f}.json`); if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); };
    const [biz, events, area] = await Promise.all([get('businesses'), get('scan'), get('area')]);
    for (const ev of events) for (const f of ['evidence_url', 'evidence_zoom_url']) if (ev[f]) ev[f] = new URL(ev[f], location.href).href; // full links for CSVs
    const preset = PRESETS.find(c => Math.abs(c.lat - lat) < 1e-4 && Math.abs(c.lng - lng) < 1e-4);
    return { crash: { lat, lng, label: preset?.label || `${lat.toFixed(5)}, ${lng.toFixed(5)}` }, biz, events, area, recorded: index[key].recorded };
  } catch (e) { console.warn('No recorded run here', e); return null; }
}
async function runStatic(rec) {
  S.recorded = new Date(rec.recorded + 'T12:00:00Z').toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
  status('Finding the crash on the map…', { busy: true });
  S.crash = rec.crash; drawCrash(); flyToCrash();
  await sleep(900);
  const st = S, premises = rec.biz.premises || [];
  begin(rec.crash, premises);
  renderList();
  window.__witnessArea?.show(rec.area);
  if (!premises.length) { finish(0); return; }
  status(`Found ${premises.length} businesses near the crash. Now looking for cameras…`, { busy: true });
  scanSet = premises.slice(0, 8);
  await sleep(1500);
  // Same rhythm as the server's cached replay, stretched so a run takes about 45 s.
  for (const [i, ev] of rec.events.entries()) {
    if (i && (ev.type === 'walking' || ev.type === 'done')) await sleep(2600);
    else if (ev.type === 'result') await sleep(1300);
    if (st !== S) return; // a new search started
    onEvent(ev);
  }
  if (!S.done) finish(S.cameras);
}

/* ---------- preset crash locations ---------- */
const PRESETS = [
  { area: 'Austin · South Congress', lat: 30.2496, lng: -97.7494, label: 'South Congress Ave, Austin, TX' },
  { area: 'Phoenix · Camelback', lat: 33.5093, lng: -112.0475, label: 'Camelback Rd & 16th St, Phoenix, AZ' },
  { area: 'Atlanta · Midtown', lat: 33.7815, lng: -84.3836, label: 'Peachtree St, Midtown Atlanta, GA' },
  { area: 'Houston · Heights', lat: 29.7966, lng: -95.3985, label: 'W 14th St, Houston Heights, TX' },
  { area: 'Columbus · Clintonville', lat: 40.0384, lng: -83.0153, label: 'Arden Rd, Clintonville, Columbus, OH' }
];
function normPreset(c) {
  const lat = +(c.lat ?? c.latitude), lng = +(c.lng ?? c.lon ?? c.longitude);
  if (!isFinite(lat) || !isFinite(lng)) return null;
  const label = c.label || c.address || c.name || '';
  return { lat, lng, label, area: c.area || c.short || c.title || c.name || label.split(',').slice(-2).join(',').trim() || `${lat}, ${lng}` };
}
function renderPresets(list) {
  const el = $('presets');
  el.innerHTML = '<span>Try a sample crash:</span>' + list.map((c, i) =>
    `<button type="button" class="chip" data-i="${i}" aria-pressed="false" title="${esc(c.label)}">${esc(c.area)}</button>`).join('');
  el.onclick = e => {
    const b = e.target.closest('.chip'); if (!b || S.running) return;
    const c = list[+b.dataset.i];
    el.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
    $('addr').value = `${c.lat}, ${c.lng}`;
    run($('addr').value);
  };
}
async function loadPresets() {
  renderPresets(PRESETS);
  if (OFFLINE) return;
  try {
    const r = await getJSON('/api/crashes');
    const list = (Array.isArray(r) ? r : r.crashes || []).map(normPreset).filter(Boolean);
    if (list.length) renderPresets(list);
  } catch { /* keep the built-in copy */ }
}

/* ---------- boot ---------- */
/* Data hook for self-contained add-on lanes (export.js, print.js). */
window.__witness = {
  crash: () => S.crash,
  premises: () => S.premises,
  results: () => S.results,
  approved: () => S.approved,
  cameras: cams,
  byId: () => S.byId,
  sel: () => S.sel,
  edits: () => S.edits,
  letterText
};
async function pickMode() { // static host + configured backend: go live when it answers within 3 s
  if (!OFFLINE || params.has('demo') || !(params.get('api') || window.WITNESS_API)) return;
  try {
    const r = await fetch(API + '/api/health', { signal: AbortSignal.timeout(3000) });
    if (r.ok && (await r.json()).ok) OFFLINE = false;
  } catch { /* stay on the recorded run */ }
}
renderList(); counts();
pickMode().then(() => {
  const b = document.createElement('span');
  b.className = 'mode-badge'; b.textContent = OFFLINE ? 'Recorded run' : 'Live';
  document.querySelector('.brand h1')?.append(' ', b);
  loadPresets();
  if (OFFLINE) status('Pick a sample crash to replay its recorded run, or type an address for a practice run.');
  if (params.has('autorun')) $('f').requestSubmit();
});
})();
