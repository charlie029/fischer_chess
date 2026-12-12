// World Tour page (see tour.py). The server owns all progress; this file draws the map and the panel.
(() => {
  const USER = window.TOUR_USER;
  const API = `/api/db/users/${encodeURIComponent(USER)}/tour`;
  const SVGNS = 'http://www.w3.org/2000/svg';
  const MIN_Z = 0.4, MAX_Z = 3;
  const $ = id => document.getElementById(id);
  const svg = $('tour-map');
  let S = null;                  // tour state from the server
  let R = null;                  // map region (static/tour/<name>.json)
  let selected = null;           // stop key shown in the panel
  let view = {x: 0, y: 0, z: 1}; // top-left in map units, zoom (screen px per map unit)
  let markerEls = {};

  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const el = (tag, attrs = {}, parent) => {
    const e = document.createElementNS(SVGNS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  };

  // Web Mercator at the region's zoom, relative to the region's top-left corner.
  function project(lon, lat) {
    const n = 256 * Math.pow(2, R.zoom);
    const x = (lon + 180) / 360 * n;
    const y = (1 - Math.log(Math.tan(lat * Math.PI / 180) + 1 / Math.cos(lat * Math.PI / 180)) / Math.PI) / 2 * n;
    return [x - R.origin[0], y - R.origin[1]];
  }

  // ---- view (pan and zoom by changing the SVG viewBox) ----
  function box() { const r = svg.getBoundingClientRect(); return {w: r.width || 1, h: r.height || 1}; }
  function minZoom() { const b = box(); return Math.max(MIN_Z, b.w / R.size[0], b.h / R.size[1]); }
  function clampView() {
    const b = box();
    view.z = Math.max(minZoom(), Math.min(MAX_Z, view.z));
    view.x = Math.max(0, Math.min(R.size[0] - b.w / view.z, view.x));
    view.y = Math.max(0, Math.min(R.size[1] - b.h / view.z, view.y));
  }
  function applyView() {
    clampView();
    const b = box();
    svg.setAttribute('viewBox', `${view.x} ${view.y} ${b.w / view.z} ${b.h / view.z}`);
    for (const k in markerEls) markerEls[k].inner.setAttribute('transform', `scale(${1 / view.z})`);
  }
  function zoomAt(factor, sx, sy) {      // sx, sy: screen point (px) that stays put
    const b = box();
    if (sx == null) { sx = b.w / 2; sy = b.h / 2; }
    const mx = view.x + sx / view.z, my = view.y + sy / view.z;
    view.z *= factor;
    clampView();
    view.x = mx - sx / view.z; view.y = my - sy / view.z;
    applyView();
  }
  function focusOn(key, z) {
    const s = S.stops.find(x => x.key === key); if (!s) return;
    const [px, py] = project(s.lon, s.lat), b = box();
    if (z) view.z = z;
    clampView();
    view.x = px - b.w / 2 / view.z; view.y = py - b.h / 2 / view.z;
    applyView();
  }

  // ---- drawing ----
  function drawMap() {
    svg.innerHTML = '';
    const [W, H] = R.size;
    const defs = el('defs', {}, svg);
    const pat = el('pattern', {id: 'wv', width: 48, height: 24, patternUnits: 'userSpaceOnUse'}, defs);
    el('path', {d: 'M0 12 q12 -10 24 0 t24 0', fill: 'none', stroke: '#ffffff88', 'stroke-width': 2}, pat);
    const g = el('radialGradient', {id: 'sea', cx: .5, cy: .5, r: .8}, defs);
    el('stop', {offset: 0, 'stop-color': '#7fd6ee'}, g); el('stop', {offset: 1, 'stop-color': '#3fa9d8'}, g);
    el('rect', {width: W, height: H, fill: 'url(#sea)'}, svg);
    el('rect', {width: W, height: H, fill: 'url(#wv)'}, svg);
    el('path', {d: R.land, fill: 'none', stroke: '#ffffffcc', 'stroke-width': 22, 'stroke-linejoin': 'round'}, svg);
    el('path', {d: R.land, fill: '#8fd16a', stroke: '#4f9a3a', 'stroke-width': 5, 'stroke-linejoin': 'round'}, svg);
    el('path', {d: R.land, fill: 'none', stroke: '#b8e68f', 'stroke-width': 2, 'stroke-dasharray': '3 9', 'stroke-linecap': 'round'}, svg);
    for (const d of R.decor) {
      const [x, y] = project(d.lon, d.lat);
      if (d.poke) el('image', {href: `/static/pokedex/${d.poke}.png`, x: x - d.size / 2, y: y - d.size / 2, width: d.size, height: d.size, style: 'image-rendering:pixelated', 'pointer-events': 'none'}, svg);
      else { const t = el('text', {x, y, 'font-size': d.size, 'text-anchor': 'middle', 'pointer-events': 'none'}, svg); t.textContent = d.emoji; }
    }
    // the journey: solid once travelled, dashed ahead
    const stops = S.stops, pts = stops.map(s => project(s.lon, s.lat));
    for (let i = 0; i + 1 < stops.length; i++) {
      const [ax, ay] = pts[i], [bx, by] = pts[i + 1];
      const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1;
      const cx = (ax + bx) / 2 - dy / len * len * .18, cy = (ay + by) / 2 + dx / len * len * .18;
      const done = stops[i + 1].status !== 'locked';
      el('path', {d: `M${ax} ${ay} Q${cx} ${cy} ${bx} ${by}`, fill: 'none', 'stroke-linecap': 'round', 'stroke-width': 7,
                  stroke: done ? '#ff9f1c' : '#8a5a2b', 'stroke-dasharray': done ? '' : '2 16'}, svg);
    }
    markerEls = {};
    stops.forEach((s, i) => {
      const [x, y] = pts[i];
      const outer = el('g', {transform: `translate(${x} ${y})`, 'data-key': s.key, style: 'cursor:pointer'}, svg);
      const inner = el('g', {}, outer);
      const col = s.status === 'completed' ? '#4cc38a' : s.status === 'current' ? '#ffb703' : '#b0b7c8';
      if (s.status === 'current') el('circle', {r: 44, fill: '#ffd166', class: 'pulse'}, inner);
      const ring = el('circle', {r: 26, fill: col, stroke: s.key === selected ? '#2b2b6b' : '#fff', 'stroke-width': 5}, inner);
      const ic = el('text', {y: 9, 'text-anchor': 'middle', 'font-size': 24, fill: '#fff'}, inner);
      ic.textContent = s.status === 'completed' ? '✓' : s.status === 'current' ? '📍' : '🔒';
      const lab = el('text', {x: 0, y: -38, 'text-anchor': 'middle', 'font-size': 21, 'font-weight': 800, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, inner);
      lab.textContent = s.name;
      markerEls[s.key] = {outer, inner, ring};
    });
    applyView();
    $('tour-credit').textContent = R.credit || '';
  }

  // ---- panel ----
  function stampHtml(s, small) {
    return `<div class="stamp${small ? ' sm' : ''}"><small>VISITED</small><big>${esc(s.name.toUpperCase())}</big><small>${esc(s.place.split(',').pop().trim().toUpperCase())}</small></div>`;
  }
  function rewardHtml(r) {
    if (!r || !r.type) return '';
    if (r.type === 'catch') return `<div class="got"><img src="${esc(r.pokemon.image)}" alt=""><div><b>${esc(r.pokemon.name)}</b><br><span class="p-hint">Caught on the tour. It is in your Pokédex.</span></div></div>`;
    if (r.type === 'food') return `<div class="got"><span style="font-size:2.4em">${esc(r.food.emoji)}</span><div><b>${esc(r.food.label)} food</b><br><span class="p-hint">In your partner's bag.</span></div></div>`;
    return `<div class="p-hint">${esc(r.label || 'Passport stamp')}</div>`;
  }
  function renderPanel() {
    const s = S.stops.find(x => x.key === selected) || S.stops.find(x => x.key === S.current);
    const rules = S.points_rules;
    let h = `<div class="p-step">${s.status === 'current' ? 'Current destination' : s.status === 'completed' ? 'Visited' : 'Coming up'} · Stop ${s.index + 1} of ${S.total}</div>`;
    h += `<div class="p-name">${esc(s.name)}</div><div class="p-place">${esc(s.place)}</div><div class="p-fact">${esc(s.fact)}</div>`;
    if (s.status === 'current') {
      const pct = S.cost ? Math.round(100 * S.points / S.cost) : 100;
      h += `<div class="p-card"><div class="p-row"><span>🧭 Travel meter</span><b>${S.points} / ${S.cost}</b></div><div class="p-bar"><i style="width:${pct}%"></i></div>`;
      h += S.arrived ? '<div class="p-hint">You made it!</div>' : '<div class="p-hint">Fills as you train. No separate tasks.</div>';
      h += '</div>';
      if (S.arrived) {
        h += `<div class="p-card"><div class="got">${stampHtml(s, true)}<div>${rewardHtml(s.reward)}</div></div></div>`;
        h += S.can_travel ? `<button class="btn" id="tour-go">Travel to ${esc(S.next)} ✈️</button>` : '<div class="p-hint">That was the last stop for now. More places are coming!</div>';
      } else {
        h += `<div class="p-reward">🎁 Arrive to earn: ${esc(s.reward_preview)}</div>`;
        h += `<div class="p-rules"><b>How you earn travel points</b><br>• New puzzle solved from your games: +${rules.puzzle}<br>• Puzzle Battle won: +${rules.battle}<br>• Solves with a hint: no points<br>Wrong answers and lost battles never lose points.</div>`;
        const next = S.stops[s.index + 1];
        if (next) h += `<div class="p-hint" style="margin-top:14px">Next stop: ${esc(next.name)} 🔒</div>`;
      }
    } else if (s.status === 'completed') {
      h += `<div class="p-card"><div class="got">${stampHtml(s, true)}<div>${rewardHtml(s.reward)}<div class="p-hint">Visited ${esc((s.earned_at || '').slice(0, 10))}</div></div></div></div>`;
      if (s.key === S.current) h += S.can_travel ? `<button class="btn" id="tour-go">Travel to ${esc(S.next)} ✈️</button>` : '<div class="p-hint">That was the last stop for now. More places are coming!</div>';
    } else {
      const prev = S.stops[s.index - 1];
      h += `<div class="p-card"><div class="p-row"><span>🔒 Locked</span><b>${s.cost} points</b></div><div class="p-hint">Finish ${esc(prev ? prev.name : 'the stop before')} first. Then ${s.cost} travel points get you here.</div></div>`;
      h += `<div class="p-reward">🎁 Arrive to earn: ${esc(s.reward_preview)}</div>`;
    }
    $('tour-panel').innerHTML = h;
    const go = $('tour-go'); if (go) go.onclick = travel;
    $('tour-stamp-count').textContent = `${S.stamps}/${S.total}`;
  }

  // ---- modals ----
  function openModal(html) { $('tour-modal-box').innerHTML = html; $('tour-modal').hidden = false; }
  function closeModal() { $('tour-modal').hidden = true; }
  $('tour-modal').addEventListener('click', e => { if (e.target.id === 'tour-modal') closeModal(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

  function arrivalModal() {
    const s = S.stops.find(x => x.key === S.current);
    const seenKey = `tour_seen_${USER}_${s.key}`;
    if (sessionStorage.getItem(seenKey)) return;
    sessionStorage.setItem(seenKey, '1');
    const r = s.reward || {};
    let prize = '';
    if (r.type === 'catch') prize = `<div class="m-prize"><img src="${esc(r.pokemon.animated)}" onerror="this.onerror=null;this.src='${esc(r.pokemon.image)}'" alt=""><b>${esc(r.pokemon.name)}</b><span class="p-hint">added to your Pokédex</span></div>`;
    else if (r.type === 'food') prize = `<div class="m-prize"><span style="font-size:4em">${esc(r.food.emoji)}</span><b>${esc(r.food.label)} food</b><span class="p-hint">in your partner's bag</span></div>`;
    openModal(`<div class="m-eyebrow">Destination complete</div><div style="display:flex;justify-content:center;margin:14px 0">${stampHtml(s)}</div>
      <h2>You earned the ${esc(s.name)} stamp!</h2><div class="m-sub">${esc(s.fact)}</div>${prize}
      ${S.can_travel ? `<button class="btn" id="tour-modal-go">Travel to ${esc(S.next)} ✈️</button> <button class="btn ghost" id="tour-modal-close">Stay here</button>`
        : `<div class="m-sub"><b>You finished the whole tour so far!</b> More places are coming.</div><button class="btn" id="tour-modal-close">Close</button>`}`);
    const g = $('tour-modal-go'); if (g) g.onclick = travel;
    $('tour-modal-close').onclick = closeModal;
  }
  function passportModal() {
    const pages = S.stops.map(s => s.status === 'completed'
      ? `<div class="pp-page">${stampHtml(s, true)}<b>${esc(s.name)}</b><span>${esc((s.earned_at || '').slice(0, 10))}</span></div>`
      : `<div class="pp-page lock"><div style="font-size:2.4em">🔒</div><b>${esc(s.name)}</b><span>${s.status === 'current' ? 'You are heading here' : 'Not visited yet'}</span></div>`).join('');
    openModal(`<div class="m-eyebrow">Passport</div><h2>${esc(USER)}'s stamps</h2><div class="m-sub">${S.stamps} of ${S.total} places visited. Stamps are permanent.</div><div class="pp-grid">${pages}</div><button class="btn" id="tour-modal-close">Close</button>`);
    $('tour-modal-close').onclick = closeModal;
  }

  // ---- actions ----
  async function load(first) {
    const r = await fetch(API);
    if (!r.ok) { $('tour-loading').textContent = 'Could not load the tour.'; return; }
    S = await r.json();
    if (first) {
      selected = S.current;
      const reg = await (await fetch(`/static/tour/${S.stops[0].region}.json`)).json();
      R = reg;
    }
    drawMap(); renderPanel();
    if (first) { view.z = 1; focusOn(S.current, 1); $('tour-loading').style.display = 'none'; }
    if (S.arrived) arrivalModal();
  }
  async function travel() {
    const r = await fetch(`${API}/travel`, {method: 'POST'});
    const d = await r.json();
    if (!r.ok) { alert(d.error || 'Could not travel.'); return; }
    closeModal(); S = d; selected = S.current; drawMap(); renderPanel(); focusOn(S.current);
  }
  function select(key) { selected = key; drawMap(); renderPanel(); }

  // ---- pointer input: drag to pan, wheel and pinch to zoom, tap a marker ----
  const ptrs = new Map(); let moved = 0, pinch = 0, downKey = null;
  svg.addEventListener('pointerdown', e => {
    svg.setPointerCapture(e.pointerId);
    ptrs.set(e.pointerId, {x: e.clientX, y: e.clientY});
    moved = 0; pinch = 0;
    if (ptrs.size === 1) { const m = e.target.closest('[data-key]'); downKey = m ? m.getAttribute('data-key') : null; svg.classList.add('drag'); }
  });
  svg.addEventListener('pointermove', e => {
    const p = ptrs.get(e.pointerId); if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (ptrs.size === 1) {
      moved += Math.abs(dx) + Math.abs(dy);
      view.x -= dx / view.z; view.y -= dy / view.z; applyView();
    } else if (ptrs.size === 2) {
      const [a, b] = [...ptrs.values()], d = Math.hypot(a.x - b.x, a.y - b.y);
      moved += 10;
      if (pinch) { const r = svg.getBoundingClientRect(); zoomAt(d / pinch, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top); }
      pinch = d;
    }
  });
  const up = e => {
    ptrs.delete(e.pointerId); pinch = 0;
    if (!ptrs.size) { svg.classList.remove('drag'); if (moved < 8 && downKey) select(downKey); downKey = null; }
  };
  svg.addEventListener('pointerup', up); svg.addEventListener('pointercancel', up);
  svg.addEventListener('wheel', e => { e.preventDefault(); const r = svg.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - r.left, e.clientY - r.top); }, {passive: false});
  $('tour-zin').onclick = () => zoomAt(1.4); $('tour-zout').onclick = () => zoomAt(1 / 1.4);
  $('tour-home').onclick = () => { selected = S.current; drawMap(); renderPanel(); focusOn(S.current, 1); };
  $('tour-passport-btn').onclick = () => S && passportModal();
  window.addEventListener('resize', () => R && applyView());
  load(true);
})();
