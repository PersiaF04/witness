/* Print lane: collects approved letters, fills in firm details, prints them. */
(() => {
'use strict';

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const get = k => { try { return localStorage.getItem(k) || ''; } catch { return ''; } };
const set = (k, v) => { try { localStorage.setItem(k, v); } catch { /* private mode etc. */ } };
const today = () => {
  const t = new Date();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}-${String(t.getDate()).padStart(2, '0')}`;
};
/* Incident dates are only meaningful for the crash they were confirmed against. */
const crashKey = () => {
  const c = window.__witness?.crash();
  return c ? (c.label || `${c.lat},${c.lng}`) : '';
};
let lastInfo = null; // last confirmed dialog submission, kept in memory so a blocked-storage session still prints it

const tabs = document.querySelector('.tabs');
if (!tabs) return;

const btn = document.createElement('button');
btn.type = 'button';
btn.id = 'printbtn';
btn.textContent = 'Print letters';
tabs.appendChild(btn);

let dlg = null;
function buildDialog() {
  const d = document.createElement('dialog');
  d.id = 'printdlg';
  d.innerHTML = `<form>
    <h2 style="margin:0 0 12px;font:800 20px Overpass,sans-serif">Print preservation letters</h2>
    <p style="margin:0 0 10px"><label for="p-firm" style="display:block;font:600 14px Overpass,sans-serif">Firm name</label>
      <input id="p-firm" style="width:100%;min-height:40px;padding:0 10px;font:16px Overpass,sans-serif;box-sizing:border-box"></p>
    <p style="margin:0 0 10px"><label for="p-para" style="display:block;font:600 14px Overpass,sans-serif">Paralegal name</label>
      <input id="p-para" style="width:100%;min-height:40px;padding:0 10px;font:16px Overpass,sans-serif;box-sizing:border-box"></p>
    <p style="margin:0 0 14px"><label for="p-date" style="display:block;font:600 14px Overpass,sans-serif">Incident date</label>
      <input id="p-date" type="date" style="width:100%;min-height:40px;padding:0 10px;font:16px Overpass,sans-serif;box-sizing:border-box"></p>
    <p style="margin:0;display:flex;gap:10px;justify-content:flex-end">
      <button type="button" id="p-cancel">Cancel</button>
      <button type="submit" class="go">Print</button></p>
  </form>`;
  d.style.cssText = 'border:1px solid #d8d0c4;border-radius:12px;padding:20px;max-width:380px;width:90%';
  d.addEventListener('click', e => { if (e.target === d) d.close(); });
  d.querySelector('#p-cancel').addEventListener('click', () => d.close());
  d.querySelector('form').addEventListener('submit', e => {
    e.preventDefault();
    const info = {
      firm: d.querySelector('#p-firm').value.trim(),
      para: d.querySelector('#p-para').value.trim(),
      date: d.querySelector('#p-date').value.trim()
    };
    info.datefor = crashKey();
    lastInfo = info;
    set('witness.firm', info.firm);
    set('witness.para', info.para);
    set('witness.date', info.date);
    set('witness.datefor', info.datefor);
    d.close();
    buildPrintView(d._list || [], info);
    document.body.classList.add('printing');
    window.print();
    document.body.classList.remove('printing'); // afterprint also covers async cases
  });
  document.body.appendChild(d);
  return d;
}

function buildPrintView(list, info) {
  let pv = document.getElementById('printview');
  if (!pv) {
    pv = document.createElement('div');
    pv.id = 'printview';
    pv.style.display = 'none'; // hidden on screen; the !important print rule overrides this on paper
    document.body.appendChild(pv);
  }
  const w = window.__witness;
  const res = w.results();
  // app.js only stores approval, not textarea edits — but the selected letter's
  // edits still live in #lettertext, so pick those up for the letter on screen.
  // .row.on only exists on the Cameras tab; on the business list fall back to
  // matching the letter heading ("Letter to <name>") to the premise being printed.
  const editedId = document.querySelector('.row.on')?.dataset.id
    || (() => {
      const m = (document.querySelector('#letter h2')?.textContent || '').match(/^Letter to (.*)$/);
      return m ? list.find(p => p.name === m[1])?.id : undefined;
    })();
  const ta = document.getElementById('lettertext');
  const letterOpen = !document.getElementById('letter')?.hidden;
  pv.innerHTML = list.map(p => {
    const r = res[p.id] || {};
    const body = (ta && letterOpen && editedId === p.id ? ta.value : w.letterText(p))
      .split('[Paralegal name]').join(info.para)
      .split('[Firm name, phone]').join(info.firm);
    return `<section class="page">
  <header class="phead">${esc(info.firm)} · ${esc(info.para)} · Incident date: ${esc(info.date || '____________')}</header>
  <div class="lbody">${esc(body)}</div>
  <footer class="pfoot">${esc(p.name)} · ${esc(p.address?.full || '')} · Camera seen: ${esc(r.where || 'on the front')}</footer>
</section>`;
  }).join('');
}

const approvedLetters = w => w ? w.cameras().filter(p => w.approved().has(p.id)) : [];

btn.addEventListener('click', e => {
  e.stopPropagation(); // keep the app.js tab handler from treating this as a tab
  const list = approvedLetters(window.__witness);
  if (!list.length) {
    const t = btn.textContent;
    btn.textContent = 'Approve letters first';
    setTimeout(() => { btn.textContent = t; }, 2500);
    return;
  }
  if (!dlg) dlg = buildDialog();
  dlg._list = list;
  dlg.querySelector('#p-firm').value = get('witness.firm');
  dlg.querySelector('#p-para').value = get('witness.para');
  dlg.querySelector('#p-date').value = (get('witness.datefor') === crashKey() ? get('witness.date') : '') || today();
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
});

/* Browser Print (Ctrl+P / menu): rebuild the letter pages fresh so the printout
   is never blank or stale; with nothing approved, print the app as normal.
   The confirmed details come from the in-memory submission first (a storage-
   blocked session still prints them, and an intentionally blank date stays
   blank); the incident date is dropped when it was confirmed for a different
   crash, so an old date can't label a new incident. */
window.addEventListener('beforeprint', () => {
  const list = approvedLetters(window.__witness);
  const pv = document.getElementById('printview');
  if (!list.length) {
    document.body.classList.remove('printing');
    if (pv) pv.remove();
    return;
  }
  const base = lastInfo || { firm: get('witness.firm'), para: get('witness.para'), date: get('witness.date'), datefor: get('witness.datefor') };
  const info = { firm: base.firm, para: base.para, date: base.datefor === crashKey() ? base.date : '' };
  buildPrintView(list, info);
  document.body.classList.add('printing');
});
window.addEventListener('afterprint', () => document.body.classList.remove('printing'));
})();
