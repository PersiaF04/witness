/* Area around the crash: West Kite facts that say where footage is likely.
   Fetched when a live scan starts (any POST to /api/scan); practice mode shows nothing. */
(function () {
  const params = new URLSearchParams(location.search);
  const practice = params.has('demo') || /\.vercel\.app$/.test(location.hostname);
  const API = params.get('api') || (location.protocol === 'file:' ? 'http://127.0.0.1:8787' : '');
  if (practice) return;

  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let card = null, seq = 0;

  function mount() {
    if (card) return card;
    const aside = document.querySelector('aside');
    if (!aside) return null;
    card = document.createElement('details');
    card.className = 'area';
    card.open = true;
    card.hidden = true;
    card.innerHTML = '<summary>Area around the crash</summary><ul></ul>';
    aside.appendChild(card);
    return card;
  }

  async function load(lat, lng) {
    const el = mount();
    if (!el) return;
    const mine = ++seq;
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

  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    try {
      const url = typeof input === 'string' ? input : input.url;
      if (/\/api\/businesses(\?|$)/.test(url) && card) { seq++; card.hidden = true; } // new search: drop the old area
      if (/\/api\/scan(\?|$)/.test(url) && init && typeof init.body === 'string') {
        const b = JSON.parse(init.body);
        if (b && b.lat != null && b.lng != null) load(b.lat, b.lng);
      }
    } catch (_) { /* never get in the scan's way */ }
    return realFetch(input, init);
  };
})();
