// Poké Ball catch animation and one-at-a-time popups, shared with the profile page.
// (The main page has its own older copy of the popup code; this file is the one to reuse.)
(function () {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const queue = [];
  let showing = false;

  function next() {
    const item = queue.shift();
    if (!item) { showing = false; return; }
    showing = true;
    const div = document.createElement('div');
    div.setAttribute('role', 'status');
    div.className = 'catch-popup';
    div.style.cssText = `position:fixed;top:20%;left:50%;transform:translateX(-50%);background:#16213e;border:2px solid ${item.border};border-radius:16px;padding:24px 32px;z-index:9999;text-align:center;cursor:pointer;max-width:92vw`;
    div.innerHTML = item.html;
    const done = () => { if (div.parentNode) { div.remove(); next(); } };
    div.onclick = done;
    document.body.appendChild(div);
    setTimeout(done, item.ms);
  }

  function popup(html, border, ms) {
    queue.push({html, border, ms});
    if (!showing) next();
  }

  function sparkles(delaySec, color) {
    let s = '';
    for (let i = 0; i < 10; i++) s += `<span class="spark" style="--a:${i * 36}deg;animation-delay:${delaySec}s;color:${color}">✦</span>`;
    return s;
  }

  // The ball drops in, shakes 3 times, clicks, then the Pokémon pops out (about 2.5 s).
  window.showCatchBall = function (c) {
    popup(`<div class="anim-stage legendary">
        <div class="pokeball"></div>
        <div class="flash" style="animation-delay:2.05s"></div>
        ${sparkles(2.05, '#ffd700')}
        <img class="poke-reveal" src="${esc(c.image)}" alt="${esc(c.name)}" style="animation-delay:2.1s">
      </div>
      <div class="anim-text" style="animation-delay:2.2s">
        <strong style="color:#ffd700;font-size:1.25em;">🌟 LEGENDARY! Gotcha! You caught ${esc(c.name)}!</strong><br>
        <span style="color:#ffd700;font-size:.85em;text-transform:uppercase;letter-spacing:1px;">legendary</span>
        <span style="background:#e94560;color:#fff;border-radius:4px;padding:1px 6px;font-size:.75em;margin-left:6px;">NEW</span><br>
        <span style="color:#888;font-size:.8em;">#${String(c.id).padStart(3, '0')} · added to your Pokédex</span>
      </div>`, '#ffd700', 6500);
  };

  // The ball shakes and bursts open: the legendary got away this time.
  window.showBrokeFree = function (m, nextChance) {
    popup(`<div class="anim-stage legendary lg-miss"><div class="pokeball"></div>
        <img class="poke-reveal" src="${esc(m.image)}" alt="${esc(m.name)}" style="animation-delay:1.5s"></div>
      <div class="anim-text" style="animation-delay:1.6s"><strong style="color:#ff9f6b;font-size:1.2em">Oh no! ${esc(m.name)} broke free!</strong><br>
      <span style="color:#ccc;font-size:.9em">Next try: ${Math.round(nextChance * 100)}% chance${nextChance >= 1 ? ' (a sure catch!)' : ''}</span></div>`, '#ff9f6b', 4600);
  };

  // The legendary's 3 days ran out before the checklist was done.
  window.showFlewAway = function (m) {
    popup(`<img src="${esc(m.image)}" alt="" style="width:80px;height:80px;image-rendering:pixelated;opacity:.6">
      <div><strong style="color:#ffb347">${esc(m.name)} flew away</strong></div>
      <div style="color:#aaa;font-size:.85em;margin-top:4px">The 3 days ran out. Nothing is lost. It can show up again in a later battle.</div>`, '#ffb347', 6000);
  };

  // Let the page wait for the popups to clear (tests use this) and dismiss them early.
  window.dismissCatchPopups = function () { document.querySelectorAll('body > div.catch-popup').forEach(d => d.click()); };
})();
