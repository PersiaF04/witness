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
    set('witness.firm', info.firm);
    set('witness.para', info.para);
    set('witness.date', info.date);
    d.close();
    buildPrintView(d._list || [], info);
    window.print();
  });
  document.body.appendChild(d);
  return d;
}

function buildPrintView(list, info) {
  let pv = document.getElementById('printview');
  if (!pv) {
    pv = document.createElement('div');
    pv.id = 'printview';
    document.body.appendChild(pv);
  }
  const w = window.__witness;
  const res = w.results();
  pv.innerHTML = list.map(p => {
    const r = res[p.id] || {};
    const body = w.letterText(p)
      .split('[Paralegal name]').join(info.para)
      .split('[Firm name, phone]').join(info.firm);
    return `<section class="page">
  <header class="phead">${esc(info.firm)} · ${esc(info.para)} · Incident date: ${esc(info.date)}</header>
  <div class="lbody">${esc(body)}</div>
  <footer class="pfoot">${esc(p.name)} · ${esc(p.address?.full || '')} · Camera seen: ${esc(r.where || 'on the front')}</footer>
</section>`;
  }).join('');
}

btn.addEventListener('click', e => {
  e.stopPropagation(); // keep the app.js tab handler from treating this as a tab
  const w = window.__witness;
  if (!w) return;
  const list = w.cameras().filter(p => w.approved().has(p.id));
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
  dlg.querySelector('#p-date').value = get('witness.date') || today();
  if (dlg.showModal) dlg.showModal(); else dlg.setAttribute('open', '');
});
})();
