/* Area around the crash: West Kite facts that say where footage is likely.
   Fetched when a live scan starts (any POST to /api/scan); static hosts call __witnessArea.show() with recorded facts. */
(function () {
  const params = new URLSearchParams(location.search);
  // A static host with a live backend (config.js) still fetches area facts; the wrapper only fires on a live scan.
  const practice = params.has('demo') || (/\.vercel\.app$/.test(location.hostname) && !window.WITNESS_API);
  const API = params.get('api') || window.WITNESS_API || (location.protocol === 'file:' ? 'http://127.0.0.1:8787' : '');

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let card = null, seq = 0, at = '';

  function mount() {
    if (card) return card;
    const aside = document.getElementById('rt-tips') || document.querySelector('aside');
    if (!aside) return null;
    card = document.createElement('details');
    card.className = 'area';
    card.open = false;
    card.hidden = true;
    card.innerHTML = '<summary>Tips for this area</summary><ul></ul>';
    aside.appendChild(card);
    return card;
  }

  async function load(lat, lng) {
    const el = mount();
    if (!el) return;
    const mine = ++seq;
    at = `${(+lat).toFixed(4)},${(+lng).toFixed(4)}`;
    el.hidden = true;
    try {
      const r = await fetch(`${API}/api/area?lat=${encodeURIComponent(lat)}&lng=${encodeURIComponent(lng)}`);
      if (!r.ok || mine !== seq) return;
      const bullets = ((await r.json()).bullets || []).slice(0, 5);
      if (!bullets.length || mine !== seq) return;
      el.querySelector('ul').innerHTML = bullets.map((b) =>
        `<li>${esc(b.text)} <span class="src">${esc(b.source || 'West Kite')}</span></li>`).join('');
      el.hidden = false;
    } catch (_) { /* no card rather than a broken one */ }
  }

  function show(data) { // recorded area facts on a static host
    const el = mount();
    if (!el) return;
    seq++;
    const bullets = ((data && data.bullets) || []).slice(0, 5);
    el.hidden = !bullets.length;
    el.querySelector('ul').innerHTML = bullets.map((b) =>
      `<li>${esc(b.text)} <span class="src">${esc(b.source || 'West Kite')}</span></li>`).join('');
  }
  window.__witnessArea = { show };
  if (practice) return;

  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : input.url;
      const m = /\/api\/businesses\?(.*)$/.exec(url);
      if (m && card) { // a search at a different place drops the old area; a contact refresh here keeps it
        const q = new URLSearchParams(m[1]);
        if (`${(+q.get('lat')).toFixed(4)},${(+q.get('lng')).toFixed(4)}` !== at) { seq++; card.hidden = true; }
      }
      if (/\/api\/scan(\?|$)/.test(url) && init && typeof init.body === 'string') {
        const b = JSON.parse(init.body);
        if (b && b.lat != null && b.lng != null) load(b.lat, b.lng);
      }
    } catch (_) { /* never get in the scan's way */ }
    return realFetch(input, init);
  };
})();
