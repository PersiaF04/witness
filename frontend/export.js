/* Witness: download the two lists as CSV files.
   Self-contained add-on — reads window.__witness, never touches app.js state. */
(() => {
'use strict';

const LABEL = 'Download lists (CSV)';
const EMPTY_MSG = 'Run a search first';

/* ---------- small helpers ---------- */
const w = () => (typeof window !== 'undefined' && window.__witness) || null;

const safe = fn => { try { return fn(); } catch { return null; } };

const esc = v => {
  const s = v == null ? '' : String(v);
  return /[",\r\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
};

const csv = rows => '\ufeff' + rows.map(r => r.map(esc).join(',')).join('\r\n') + '\r\n'; // BOM so Excel reads UTF-8

const download = (name, text) => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
};

const addr = p => {
  const a = p && p.address;
  if (!a) return '';
  return a.full || [a.line, a.city, a.state, a.zip].filter(Boolean).join(', ');
};

const evidence = url => {
  if (!url) return '';
  const s = String(url);
  if (s.startsWith('data:')) return 'practice image';
  if (s.startsWith('/')) return location.origin + s;
  return s;
};

const status = r => !r ? 'not checked' : r.camera_visible ? 'camera seen'
  : r.possible && !r.dismissed ? 'possible camera (unconfirmed)' : r.no_imagery ? 'no street imagery'
  : r.skipped || r.checked === false ? 'not checked' : 'no camera seen';

/* ---------- the two lists ---------- */
function businessesCsv() {
  const premises = safe(() => w().premises()) || [];
  const results = safe(() => w().results()) || {};
  const rows = [['name', 'address', 'status', 'phone', 'email_or_website', 'owner_of_record', 'owner_mailing_address', 'registered_agent', 'property_type', 'sources']];
  for (const p of premises) {
    rows.push([
      p.name,
      addr(p),
      status(results[p.id]),
      p.phone,
      p.email || p.website || '',
      (p.owner_of_record && p.owner_of_record.name) || '',
      (p.owner_of_record && p.owner_of_record.mailing_address) || '',
      [safe(() => p.owner_of_record.registered_agent.name), safe(() => p.owner_of_record.registered_agent.address)].filter(Boolean).join(', '),
      (p.property && p.property.type) || '',
      (p.sources || []).join(';')
    ]);
  }
  return csv(rows);
}

function camerasCsv() {
  const cameras = safe(() => w().cameras()) || [];
  const results = safe(() => w().results()) || {};
  const rows = [['name', 'address', 'camera_where', 'evidence_url']];
  for (const p of cameras) {
    const r = results[p.id] || {};
    rows.push([p.name, addr(p), r.where || '', evidence(r.evidence_url)]);
  }
  return csv(rows);
}

/* ---------- button ---------- */
function flash(btn, msg) {
  btn.textContent = msg;
  btn.disabled = true;
  setTimeout(() => { btn.textContent = LABEL; btn.disabled = false; }, 2500);
}

function onClick(btn) {
  const api = w();
  const n = api ? (safe(() => api.premises()) || []).length : 0;
  if (!api || !n) { flash(btn, EMPTY_MSG); return; }
  download('witness-list1-businesses.csv', businessesCsv());
  setTimeout(() => download('witness-list2-cameras.csv', camerasCsv()), 150);
}

function init() {
  const tabs = document.querySelector('.tabs');
  if (!tabs) return;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.id = 'tab-csv';
  btn.textContent = LABEL;
  btn.style.flex = '0 0 auto';
  btn.style.borderBottom = '3px solid transparent';
  btn.addEventListener('click', () => onClick(btn));
  tabs.appendChild(btn);
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
})();
