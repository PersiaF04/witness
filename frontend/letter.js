/* Letter drawer: one preservation letter at a time, over the side panel (full screen on a phone).
   LetterDrawer.open(premise, draftText, onApprove, opts)
     onApprove(text) saves + approves; returns a function that opens the next letter, or null when all are done.
     opts: { img, where, source, index, total, approved, onEdit(text), onZoom() } */
(() => {
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const REDUCED = matchMedia('(prefers-reduced-motion: reduce)').matches;
let root = null, lastFocus = null, timer = 0, curId = null;

function place() {
  if (!root) return;
  const aside = document.querySelector('aside');
  const phone = matchMedia('(max-width:860px)').matches || !aside;
  root.classList.toggle('ld-phone', phone);
  if (phone) { root.style.left = root.style.top = root.style.width = ''; return; }
  const r = aside.getBoundingClientRect();
  root.style.left = r.left + 'px';
  root.style.width = r.width + 'px';
  root.style.top = Math.max(0, r.top) + 'px';
}

function focusables() {
  return [...root.querySelectorAll('button,textarea,a[href],[tabindex]:not([tabindex="-1"])')].filter(e => !e.disabled && e.offsetParent !== null);
}

function onKey(e) {
  if (!root || root.hidden || document.querySelector('dialog[open]')) return;
  if (e.key === 'Escape') { e.preventDefault(); close(); return; }
  if (e.key !== 'Tab') return;
  const f = focusables(); if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  else if (!root.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
}

function close(msg) {
  clearTimeout(timer);
  if (!root || root.hidden) return;
  if (msg) {
    root.querySelector('.ld-body').innerHTML = `<div class="ld-done" role="status"><b>${esc(msg)}</b><p>Nothing is sent from here. Print or export them from the side panel.</p></div>`;
    root.querySelector('.ld-foot').hidden = true;
    timer = setTimeout(() => close(), REDUCED ? 600 : 1400);
    return;
  }
  root.hidden = true;
  document.removeEventListener('keydown', onKey, true);
  removeEventListener('resize', place);
  // The list re-renders while the drawer is open, so the card that opened it may be gone: refocus its replacement.
  const back = lastFocus && document.contains(lastFocus) ? lastFocus
    : curId != null && document.querySelector(`.card[data-id="${CSS.escape(String(curId))}"]`);
  if (back) back.focus();
}

function recipient(p) {
  const a = p.address || {};
  const addr = a.full || [a.line, [a.city, a.state].filter(Boolean).join(', ') + (a.zip ? ' ' + a.zip : '')].filter(s => s && s.trim()).join(', ');
  const o = p.owner_of_record, ra = o?.registered_agent;
  return `<div class="ld-to"><span class="ld-k">To</span><b>${esc(p.name)}</b><span>${esc(addr || 'Address not listed')}</span>
    ${o?.name ? `<span class="ld-cc">cc: Owner of record — ${esc(o.name)}${o.mailing_address ? ', ' + esc(o.mailing_address) : ''}</span>` : ''}
    ${ra?.name ? `<span class="ld-cc">c/o registered agent ${esc(ra.name)}${ra.address ? ', ' + esc(ra.address) : ''}</span>` : ''}</div>`;
}

function open(p, draftText, onApprove, opts = {}) {
  clearTimeout(timer);
  if (!root) {
    root = document.createElement('section');
    root.className = 'ld';
    root.setAttribute('role', 'dialog');
    root.setAttribute('aria-modal', 'true');
    root.setAttribute('aria-labelledby', 'ld-title');
    root.hidden = true;
    document.body.appendChild(root);
  }
  if (root.hidden) lastFocus = document.activeElement;
  curId = p.id;
  const ok = !!opts.approved;
  root.innerHTML = `<div class="ld-head">
      <button type="button" class="ld-back" data-ld="back">‹ Back</button>
      <span class="ld-count">${opts.total ? `Letter ${opts.index} of ${opts.total}` : ''}</span>
    </div>
    <div class="ld-body">
      <h2 id="ld-title" class="ld-title">Letter to ${esc(p.name)}</h2>
      ${recipient(p)}
      ${opts.img ? `<button type="button" class="ld-ev" data-ld="zoom" aria-label="See the full street photo of ${esc(p.name)}">
        <img src="${esc(opts.img)}" alt="Street photo of ${esc(p.name)} with the camera ringed">
        <span><b>Camera seen:</b> ${esc(opts.where || 'on the front of the building')}<br><span class="ld-src">photo ${esc(opts.source || 'street view')} · tap to enlarge</span></span>
      </button>` : ''}
      <label class="ld-lab" for="ld-text">Letter — change anything you like</label>
      <textarea id="ld-text" class="ld-text" spellcheck="true">${esc(draftText)}</textarea>
    </div>
    <div class="ld-foot">
      <button type="button" class="ld-approve${ok ? ' ld-ok' : ''}" data-ld="approve" ${ok ? 'disabled' : ''}>${ok ? 'Approved ✓' : 'Approve letter'}</button>
      <button type="button" class="ld-back2" data-ld="back">Back</button>
    </div>`;
  const ta = root.querySelector('#ld-text');
  ta.addEventListener('input', () => opts.onEdit && opts.onEdit(ta.value));
  root.onclick = e => {
    const b = e.target.closest('[data-ld]'); if (!b) return;
    if (b.dataset.ld === 'back') close();
    else if (b.dataset.ld === 'zoom') opts.onZoom && opts.onZoom();
    else if (b.dataset.ld === 'approve' && !b.disabled) {
      b.disabled = true; b.classList.add('ld-ok'); b.textContent = 'Approved ✓';
      const next = onApprove ? onApprove(ta.value) : null;
      timer = setTimeout(() => next ? next() : close('All letters approved'), REDUCED ? 300 : 900);
    }
  };
  const wasHidden = root.hidden;
  root.hidden = false;
  place();
  if (wasHidden) {
    document.addEventListener('keydown', onKey, true);
    addEventListener('resize', place);
  }
  root.querySelector('.ld-body').scrollTop = 0;
  root.querySelector('.ld-back').focus({ preventScroll: true });
}

window.LetterDrawer = { open, close, isOpen: () => !!root && !root.hidden };
})();
