/* Download the two lists as CSV. Self-contained: reads window.__witness, no app.js changes. */
(() => {
'use strict';

const tabs = document.querySelector('.tabs');
if (!tabs) return;

const btn = document.createElement('button');
btn.type = 'button';
btn.id = 'dlbtn';
btn.textContent = 'Download lists (CSV)';
btn.style.flex = '0 0 auto';
tabs.appendChild(btn);

const csvCell = v => {
  const s = String(v ?? '');
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
};
const csv = rows => '﻿' + rows.map(r => r.map(csvCell).join(',')).join('\r\n'); // ﻿ is the UTF-8 BOM so Excel opens it cleanly

function evidenceUrl(u) {
  if (!u) return '';
  if (/^data:/.test(u)) return 'practice image';
  if (/^https?:/.test(u)) return u;
  return location.origin + u;
}

function save(name, text) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' }));
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}

btn.addEventListener('click', e => {
  e.stopPropagation(); // keep the app.js tab handler from treating this as a tab
  const w = window.__witness;
  const premises = w && w.premises();
  if (!premises || !premises.length) {
    const t = btn.textContent;
    btn.textContent = 'Run a search first';
    setTimeout(() => { btn.textContent = t; }, 2500);
    return;
  }
  const res = w.results();

  const list1 = [['name', 'address', 'phone', 'email_or_website', 'sources']]
    .concat(premises.map(p => [
      p.name,
      p.address?.full || '',
      p.phone || '',
      p.email || p.website || '',
      (p.sources || []).join(';')
    ]));
  save('witness-list1-businesses.csv', csv(list1));

  const list2 = [['name', 'address', 'camera_where', 'evidence_url']]
    .concat(w.cameras().map(p => {
      const r = res[p.id] || {};
      return [p.name, p.address?.full || '', r.where || '', evidenceUrl(r.evidence_url)];
    }));
  save('witness-list2-cameras.csv', csv(list2));
});
})();
