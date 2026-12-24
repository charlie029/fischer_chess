// World Tour page (see masters.py). The server owns all progress; this file draws the map and the panel.
(() => {
  const USER = window.TOUR_USER;
  const API = `/api/db/users/${encodeURIComponent(USER)}/tour`;
  const SVGNS = 'http://www.w3.org/2000/svg';
  const MIN_Z = 0.05, MAX_Z = 2.5;
  const R_AV = 22;                // marker radius in screen px
  const $ = id => document.getElementById(id);
  const svg = $('tour-map');
  let S = null;                  // tour state from the server
  let R = null;                  // map region (static/tour/world.json)
  let CREDITS = null;            // static/masters/CREDITS.json
  let selected = null;           // master key shown in the panel
  let view = {x: 0, y: 0, z: 1}; // top-left in map units, zoom (screen px per map unit)
  let markerEls = {};
  // The player's partner Pokémon walks the map. partnerPos is where it stands (map units, at the stop's marker);
  // the sprite is drawn beside the marker. It hops to a stop when the player picks that stop.
  let partnerPos = null, partnerEl = null, partnerAt = null, partnerRun = 0;
  const PKEY = `tour-partner-at-${USER}`;
  const calm = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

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
  // Seattle is the home stop: today's treasure starts there. It is not a master, so it has no seal or requests.
  const HOME = {key: 'seattle', name: 'Seattle', lat: 47.6062, lon: -122.3321, status: 'home'};
  const byKey = k => S.masters.find(m => m.key === k) || (k === 'seattle' ? HOME : null);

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
    for (const k in markerEls) {
      const m = markerEls[k];
      m.inner.setAttribute('transform', `scale(${1 / view.z})`);
      m.label.style.display = (view.z >= 0.55 || k === selected) ? '' : 'none';
    }
    if (partnerEl) partnerEl.inner.setAttribute('transform', `scale(${1 / view.z})`);
    if (window.TreasureUI) TreasureUI.rescale();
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
    const m = byKey(key); if (!m) return;
    const [px, py] = project(m.lon, m.lat), b = box();
    if (z) view.z = z;
    clampView();
    view.x = px - b.w / 2 / view.z; view.y = py - b.h / 2 / view.z;
    applyView();
  }

  // ---- drawing ----
  function activeCount(m) { return (m.requests || []).filter(r => r.state === 'active').length; }
  function drawMap() {
    svg.innerHTML = '';
    const [W, H] = R.size;
    const defs = el('defs', {}, svg);
    const pat = el('pattern', {id: 'wv', width: 96, height: 48, patternUnits: 'userSpaceOnUse'}, defs);
    el('path', {d: 'M0 24 q24 -20 48 0 t48 0', fill: 'none', stroke: '#ffffff66', 'stroke-width': 3}, pat);
    const g = el('radialGradient', {id: 'sea', cx: .5, cy: .5, r: .8}, defs);
    el('stop', {offset: 0, 'stop-color': '#7fd6ee'}, g); el('stop', {offset: 1, 'stop-color': '#3fa9d8'}, g);
    el('clipPath', {id: 'avclip', clipPathUnits: 'objectBoundingBox'}, defs).appendChild(el('circle', {cx: .5, cy: .5, r: .5}));
    el('rect', {width: W, height: H, fill: 'url(#sea)'}, svg);
    el('rect', {width: W, height: H, fill: 'url(#wv)'}, svg);
    el('path', {d: R.land, fill: 'none', stroke: '#ffffffcc', 'stroke-width': 18, 'stroke-linejoin': 'round'}, svg);
    el('path', {d: R.land, fill: '#8fd16a', stroke: '#4f9a3a', 'stroke-width': 4, 'stroke-linejoin': 'round'}, svg);
    for (const d of R.decor) {
      const [x, y] = project(d.lon, d.lat);
      if (d.poke) el('image', {href: `/static/pokedex/${d.poke}.png`, x: x - d.size / 2, y: y - d.size / 2, width: d.size, height: d.size, style: 'image-rendering:pixelated', 'pointer-events': 'none'}, svg);
      else { const t = el('text', {x, y, 'font-size': d.size, 'text-anchor': 'middle', 'pointer-events': 'none'}, svg); t.textContent = d.emoji; }
    }
    markerEls = {};
    // the selected master is drawn last so it sits on top of its neighbours
    const order = S.masters.slice().sort((a, b) => (a.key === selected) - (b.key === selected));
    for (const m of order) {
      const [x, y] = project(m.lon, m.lat);
      const outer = el('g', {transform: `translate(${x} ${y})`, 'data-key': m.key, style: 'cursor:pointer'}, svg);
      const inner = el('g', {}, outer);
      const col = m.status === 'sealed' ? '#4cc38a' : m.status === 'open' ? '#f5b83d' : '#8b93a8';
      if (m.key === selected) el('circle', {r: R_AV + 9, fill: '#ffffffaa'}, inner);
      el('circle', {r: R_AV + 3, fill: col, stroke: m.key === selected ? '#2b2b6b' : '#fff', 'stroke-width': 3}, inner);
      if (m.avatar) {
        el('image', {href: m.avatar, x: -R_AV, y: -R_AV, width: R_AV * 2, height: R_AV * 2, 'clip-path': 'url(#avclip)'}, inner);
      } else {
        el('circle', {r: R_AV, fill: '#2a3042'}, inner);
        const q = el('text', {y: 9, 'text-anchor': 'middle', 'font-size': 26, 'font-weight': 800, fill: '#cfd5e6'}, inner); q.textContent = '?';
      }
      if (m.status === 'sealed') {
        el('circle', {cx: 17, cy: -17, r: 9, fill: '#4cc38a', stroke: '#fff', 'stroke-width': 2}, inner);
        const t = el('text', {x: 17, y: -12, 'text-anchor': 'middle', 'font-size': 12, fill: '#fff', 'font-weight': 800}, inner); t.textContent = '✓';
      } else if (activeCount(m)) {
        el('circle', {cx: 17, cy: -17, r: 9, fill: '#ff7a1a', stroke: '#fff', 'stroke-width': 2}, inner);
        const t = el('text', {x: 17, y: -12.5, 'text-anchor': 'middle', 'font-size': 12, fill: '#fff', 'font-weight': 800}, inner); t.textContent = activeCount(m);
      }
      const label = el('text', {x: 0, y: R_AV + 20, 'text-anchor': 'middle', 'font-size': 13, 'font-weight': 800, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, inner);
      label.textContent = m.name;
      markerEls[m.key] = {outer, inner, label};
    }
    drawHome();
    if (window.TreasureUI) TreasureUI.draw();
    drawPartner();
    applyView();
    $('tour-credit').textContent = R.credit || '';
  }

  // The home stop (Seattle): a small house on the map, where the daily treasure starts.
  function drawHome() {
    const [x, y] = project(HOME.lon, HOME.lat);
    const outer = el('g', {transform: `translate(${x} ${y})`, 'data-key': HOME.key, style: 'cursor:pointer'}, svg);
    const inner = el('g', {}, outer);
    el('circle', {r: 17, fill: selected === 'seattle' ? '#ffffffcc' : '#ffffffaa', stroke: '#2b2b6b', 'stroke-width': 3}, inner);
    const t = el('text', {y: 7, 'text-anchor': 'middle', 'font-size': 20}, inner); t.textContent = '\u{1F3E0}';
    const label = el('text', {x: 0, y: 38, 'text-anchor': 'middle', 'font-size': 13, 'font-weight': 800, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, inner);
    label.textContent = 'Seattle';
    markerEls[HOME.key] = {outer, inner, label};
  }

  // ---- the partner Pokémon ----
  function drawPartner() {
    partnerEl = null;
    if (!S.partner || !partnerPos) return;
    const outer = el('g', {class: 't-partner', 'pointer-events': 'none', transform: `translate(${partnerPos.x} ${partnerPos.y})`}, svg);
    const inner = el('g', {}, outer);
    el('ellipse', {cx: 56, cy: 27, rx: 20, ry: 6, fill: '#0004'}, inner);
    const lift = el('g', {class: 'pp-lift'}, inner);
    const body = el('g', {class: 'pp-body' + (partnerRun ? ' moving' : '')}, lift);
    const img = el('image', {href: S.partner.animated, x: 28, y: -30, width: 56, height: 56, style: 'image-rendering:pixelated'}, body);
    img.addEventListener('error', () => img.setAttribute('href', S.partner.image), {once: true});
    partnerEl = {outer, inner, lift, body};
  }
  function standingAt(key) { const m = byKey(key); return m ? project(m.lon, m.lat) : null; }
  function firstPlace() {                 // where the partner starts: where it last stood, else the latest seal, else a request, else Fischer
    const saved = localStorage.getItem(PKEY);
    if (saved && byKey(saved) && byKey(saved).status !== 'locked') return saved;
    const sealed = S.masters.filter(m => m.status === 'sealed').sort((a, b) => (b.sealed_at || '').localeCompare(a.sealed_at || ''))[0];
    const active = S.masters.find(m => activeCount(m));
    return (sealed || active || byKey('fischer') || S.masters[0]).key;
  }
  function movePartnerTo(key) {
    const to = standingAt(key);
    if (!to || !S.partner || partnerAt === key) return;
    partnerAt = key;
    if (key.indexOf('secret') !== 0) localStorage.setItem(PKEY, key);
    if (window.TreasureUI) TreasureUI.onPartnerMoved(key);
    if (!partnerPos || calm()) { partnerPos = {x: to[0], y: to[1]}; if (partnerEl) partnerEl.outer.setAttribute('transform', `translate(${to[0]} ${to[1]})`); return; }
    const from = {x: partnerPos.x, y: partnerPos.y}, run = ++partnerRun;
    const dist = Math.hypot(to[0] - from.x, to[1] - from.y);
    const hops = Math.max(2, Math.min(10, Math.round(dist / 120)));
    const dur = Math.min(3200, 450 * hops), t0 = performance.now();
    if (partnerEl) partnerEl.body.classList.add('moving');
    const step = now => {
      if (run !== partnerRun) return;     // a newer trip took over
      const t = Math.min(1, (now - t0) / dur), e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      partnerPos = {x: from.x + (to[0] - from.x) * e, y: from.y + (to[1] - from.y) * e};
      if (partnerEl) {
        partnerEl.outer.setAttribute('transform', `translate(${partnerPos.x} ${partnerPos.y})`);
        partnerEl.lift.setAttribute('transform', `translate(0 ${-(t < 1 ? 18 * Math.abs(Math.sin(Math.PI * hops * t)) : 0)})`);
      }
      if (t < 1) requestAnimationFrame(step);
      else {
        partnerRun = 0;
        if (partnerEl) { partnerEl.body.classList.remove('moving'); partnerEl.body.classList.add('land'); setTimeout(() => partnerEl && partnerEl.body.classList.remove('land'), 400); }
      }
    };
    requestAnimationFrame(step);
  }

  // ---- panel ----
  function stampHtml(m, small) {
    return `<div class="stamp${small ? ' sm' : ''}"><small>SEAL</small><big>${esc(m.name.toUpperCase())}</big><small>${esc(m.place.split(',').pop().trim().toUpperCase())}</small></div>`;
  }
  function rewardHtml(r) {
    if (!r || !r.type) return '';
    if (r.type === 'catch') return `<div class="got done-reward"><img src="${esc(r.pokemon.image)}" alt=""><div><b>${esc(r.pokemon.name)}</b>${r.rare ? ' ✨' : ''}<br><span class="p-hint">Caught on the tour. It is in your Pokédex.</span></div></div>`;
    if (r.type === 'catches') return r.pokemon.map(p => `<div class="got done-reward"><img src="${esc(p.image)}" alt=""><div><b>${esc(p.name)}</b><br><span class="p-hint">Caught on the tour. It is in your Pokédex.</span></div></div>`).join('');
    if (r.type === 'foods') return `<div class="got done-reward"><span style="font-size:2.4em">${r.foods.map(f => esc(f.emoji)).join('')}</span><div><b>${r.foods.length} partner foods</b><br><span class="p-hint">In your partner's bag.</span></div></div>`;
    if (r.type === 'food') return `<div class="got done-reward"><span style="font-size:2.4em">${esc(r.food.emoji)}</span><div><b>${esc(r.food.label)}</b><br><span class="p-hint">In your partner's bag.</span></div></div>`;
    if (r.type === 'cash') return `<div class="got done-reward"><span style="font-size:2.4em">💵</span><div><b>${esc(r.label)}</b><br><span class="p-hint">A parent pays you.</span></div></div>`;
    return '';
  }
  function reqHtml(m, r) {
    const pct = Math.round(100 * r.have / r.need);
    let h = `<div class="p-req ${r.state}"><b>${esc(r.label)}</b>`;
    if (r.hint && r.state !== 'done') h += `<div class="p-hint">ℹ️ ${esc(r.hint)}</div>`;
    if (r.state === 'available') {
      const full = S.active >= S.max_active;
      h += `<div class="p-hint">🎁 ${esc(r.preview)}</div><button class="btn small" data-accept="${esc(r.key)}"${full ? ' disabled' : ''}>${full ? `${S.max_active} requests already` : 'Accept'}</button>`;
    } else if (r.state === 'active') {
      h += `<div class="p-row"><span>Progress</span><b>${r.have} / ${r.need}</b></div><div class="p-bar"><i style="width:${pct}%"></i></div>`;
      if (r.kind === 'homework' || r.kind === 'report') h += r.waiting ? '<div class="p-hint">⏳ Waiting for a parent to confirm.</div>'
        : r.can_claim ? `<button class="btn small" data-hw="${esc(r.key)}">${r.kind === 'report' ? '✅ I did it' : "📚 This week's homework is done"}</button>`
        : '<div class="p-hint">✅ Reported this week. Come back next week.</div>';
      h += `<button class="btn small ghost" data-drop="${esc(r.key)}">Drop it</button>`;
    } else {
      h += `<div class="p-hint">✅ Done</div>${rewardHtml(r.reward)}`;
    }
    return h + '</div>';
  }
  function overview() {
    let h = `<div class="p-sum"><h2>Your tour</h2><span class="p-hint">${S.seals} of ${S.total} seals</span></div>`;
    h += S.partner
      ? `<div class="p-partner"><img src="${esc(S.partner.animated)}" onerror="this.onerror=null;this.src='${esc(S.partner.image)}'" alt=""><div><b>${esc(S.partner.name)}</b> · Lv ${esc(S.partner.level)}<br><span class="p-hint">Travels with you. Tap a stop and watch it hop there.</span></div></div>`
      : '<div class="p-hint" style="margin-bottom:10px">Pick a partner Pokémon on your profile page and it will travel the map with you.</div>';
    const act = S.masters.flatMap(m => (m.requests || []).filter(r => r.state === 'active').map(r => [m, r]));
    h += `<div class="p-step">Active requests (${S.active} of ${S.max_active})</div>`;
    if (!act.length) h += '<div class="p-fact">Tap a master on the map and accept a request. Train as usual and your puzzles and battles count toward it.</div>';
    for (const [m, r] of act) h += `<div class="p-req"><button class="p-link" data-pick="${esc(m.key)}"><b>${esc(m.name)}</b></button>${esc(r.label)}<div class="p-bar"><i style="width:${Math.round(100 * r.have / r.need)}%"></i></div><span class="p-hint">${r.have} / ${r.need}</span></div>`;
    h += `<div class="p-rules"><b>How it works</b><br>• Pick up to ${S.max_active} requests from the masters.<br>• Train normally. Puzzles, Puzzle Battles and game analysis count. Homework counts when a parent confirms it. Some requests need Puzzle Battle filters, like rook endgames or Caro-Kann puzzles.<br>• Finish a master's two requests to earn their seal.<br>• Each master gives one prize, with their seal, when you finish both requests.<br>• Some stops are places, like the Great Pyramid or the Eiffel Tower.<br>• Some masters are hidden. Earn seals, win battles and raise your Puzzle Battle rating to find them.<br>Hints never lose progress, and neither do wrong answers.</div>`;
    return h;
  }
  function masterPanel(m) {
    if (m.status === 'locked') {
      const pct = Math.round(100 * m.have / m.need);
      return `<div class="p-hero"><div class="q">?</div><div><div class="p-name">A hidden master</div><div class="p-place">Somewhere around here</div></div></div>
        <div class="p-fact">Someone is waiting here. Keep training to meet them.</div>
        <div class="p-card"><div class="p-row"><span>🔒 To unlock</span><b>${m.have} / ${m.need}</b></div><div class="p-bar"><i style="width:${pct}%"></i></div><div class="p-hint">${esc(m.hint)}</div></div>`;
    }
    let h = `<div class="p-hero"><img src="${esc(m.avatar)}" alt="" class="${m.status === 'sealed' ? 'sealed' : ''}"><div><div class="p-name">${esc(m.name)}</div><div class="p-place">${esc(m.field)} · ${esc(m.place)}</div></div></div>`;
    h += `<div class="p-say">“${esc(m.say)}”</div>`;
    h += m.about ? `<div class="p-fact">${esc(m.about)}</div>` : `<div class="p-fact">${esc(m.fact)}</div>`;
    if (m.fun) h += `<div class="p-fun">💡 <b>Did you know?</b> ${esc(m.fun)}</div>`;
    if (m.status === 'sealed') h += `<div class="p-card"><div class="got">${stampHtml(m, true)}<div><b>Seal earned!</b><div class="p-hint">${esc((m.sealed_at || '').slice(0, 10))}</div></div></div></div>`;
    h += m.requests.map(r => reqHtml(m, r)).join('');
    return h;
  }
  function homeworkBox() {
    const w = S.homework_waiting || [], c = S.cash_owed || [];
    if (!w.length && !c.length) return '';
    let h = '<div class="p-card hw-box"><b>👪 Parents: confirm</b><div class="p-hint">Check that it was done, or pay the prize, then enter the PIN.</div>';
    h += w.map(x => `<div class="p-row"><span>${esc(x.text)} (${esc(x.master)})</span><span><button class="btn small" data-hwres="${x.id}:confirm">Confirm</button> <button class="btn small ghost" data-hwres="${x.id}:decline">Not yet</button></span></div>`).join('');
    h += c.map(x => `<div class="p-row"><span>💵 Pay $${(x.cents / 100).toFixed(0)} (${esc(x.master)})</span><span><button class="btn small" data-cashpaid="${x.id}">I paid</button></span></div>`).join('');
    h += `<label for="hw-pin" class="p-hint">Parent PIN</label><input id="hw-pin" type="password" inputmode="numeric" autocomplete="off" maxlength="12">`;
    if (!S.approvals_enabled) h += '<div class="p-hint">Parent approval is off. Set FISCHER_PARENT_PIN on the server.</div>';
    return h + '</div>';
  }
  function renderPanel() {
    if (window.TreasureUI && TreasureUI.active && (!selected || selected === 'seattle')) { TreasureUI.renderPanel($('tour-panel')); $('tour-stamp-count').textContent = `${S.seals}/${S.total}`; return; }
    const m = selected && byKey(selected) && selected !== 'seattle' ? byKey(selected) : null;
    $('tour-panel').innerHTML = (m ? `<button class="p-link" id="tour-all" style="margin-bottom:10px">← Your tour</button>` + masterPanel(m) : overview()) + homeworkBox();
    document.querySelectorAll('[data-hw]').forEach(b => b.onclick = () => post(`${API}/requests/${encodeURIComponent(b.dataset.hw)}/homework`, {}));
    document.querySelectorAll('[data-hwres]').forEach(b => b.onclick = () => {
      const [id, what] = b.dataset.hwres.split(':'), pin = $('hw-pin').value.trim();
      if (!pin) { alert('Type the parent PIN first.'); $('hw-pin').focus(); return; }
      post(`${API}/homework/${id}/${what}`, {pin});
    });
    document.querySelectorAll('[data-cashpaid]').forEach(b => b.onclick = () => {
      const pin = $('hw-pin').value.trim();
      if (!pin) { alert('Type the parent PIN first.'); $('hw-pin').focus(); return; }
      post(`${API}/cash/${b.dataset.cashpaid}/paid`, {pin});
    });
    $('tour-stamp-count').textContent = `${S.seals}/${S.total}`;
    document.querySelectorAll('[data-accept]').forEach(b => b.onclick = () => act('accept', b.dataset.accept));
    document.querySelectorAll('[data-drop]').forEach(b => b.onclick = () => act('abandon', b.dataset.drop));
    document.querySelectorAll('[data-pick]').forEach(b => b.onclick = () => { select(b.dataset.pick); focusOn(b.dataset.pick, Math.max(view.z, 0.7)); });
    const all = $('tour-all'); if (all) all.onclick = () => { selected = null; drawMap(); renderPanel(); };
  }

  // ---- modals ----
  function openModal(html) { $('tour-modal-box').innerHTML = html; $('tour-modal').hidden = false; const c = $('tour-modal-close'); if (c) c.onclick = closeModal; }
  function closeModal() { $('tour-modal').hidden = true; }
  $('tour-modal').addEventListener('click', e => { if (e.target.id === 'tour-modal') closeModal(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

  function rewardModal() {
    const fresh = S.masters.flatMap(m => (m.requests || []).filter(r => r.state === 'done' && r.unseen).map(r => [m, r]));
    if (!fresh.length) return;
    let h = '<div class="m-eyebrow">Request complete</div>';
    fresh.forEach(([m, r], i) => {
      const rw = r.reward || {};
      let prize = '';
      if (rw.type === 'catch') prize = `<div class="m-prize"><img src="${esc(rw.pokemon.animated)}" onerror="this.onerror=null;this.src='${esc(rw.pokemon.image)}'" alt=""><b>${esc(rw.pokemon.name)}${rw.rare ? ' ✨' : ''}</b><span class="p-hint">${rw.rare ? 'a rare one, ' : ''}added to your Pokédex</span></div>`;
      else if (rw.type === 'catches') prize = `<div class="m-prize">${rw.pokemon.map(p => `<img src="${esc(p.animated)}" onerror="this.onerror=null;this.src='${esc(p.image)}'" alt="">`).join('')}<b>${esc(rw.pokemon.map(p => p.name).join(' and '))}</b><span class="p-hint">added to your Pokédex</span></div>`;
      else if (rw.type === 'foods') prize = `<div class="m-prize"><span style="font-size:3em">${rw.foods.map(f => esc(f.emoji)).join('')}</span><b>${rw.foods.length} partner foods</b><span class="p-hint">in your partner's bag</span></div>`;
      else if (rw.type === 'cash') prize = `<div class="m-prize"><span style="font-size:4em">💵</span><b>${esc(rw.label)}</b><span class="p-hint">a parent pays you</span></div>`;
      else if (rw.type === 'food') prize = `<div class="m-prize"><span style="font-size:4em">${esc(rw.food.emoji)}</span><b>${esc(rw.food.label)}</b><span class="p-hint">in your partner's bag</span></div>`;
      h += `<h2>${esc(m.name)}: ${esc(r.label)}</h2>${prize}`;
      const lastOfMaster = !fresh.slice(i + 1).some(([mm]) => mm.key === m.key);
      if (m.status === 'sealed' && lastOfMaster)
        h += `<div style="display:flex;justify-content:center;margin:12px 0">${stampHtml(m)}</div><div class="m-sub"><b>You earned the ${esc(m.name)} seal!</b></div>`;
    });
    h += '<button class="btn" id="tour-modal-close">Great!</button>';
    openModal(h);
    fetch(`${API}/seen`, {method: 'POST'});
  }
  function passportModal() {
    const pages = S.masters.map(m => m.status === 'locked'
      ? `<div class="pp-page lock"><div style="font-size:2.4em">❓</div><b>Hidden master</b><span>Not found yet</span></div>`
      : m.status === 'sealed'
        ? `<div class="pp-page"><img class="av" src="${esc(m.avatar)}" alt=""><b>${esc(m.name)}</b><span>${esc((m.sealed_at || '').slice(0, 10))}</span></div>`
        : `<div class="pp-page lock"><img class="av" src="${esc(m.avatar)}" alt=""><b>${esc(m.name)}</b><span>No seal yet</span></div>`).join('');
    openModal(`<div class="m-eyebrow">Passport</div><h2>${esc(USER)}'s seals</h2><div class="m-sub">${S.seals} of ${S.total} masters sealed. Seals are permanent.</div><div class="pp-grid">${pages}</div><button class="btn" id="tour-modal-close">Close</button>`);
  }
  function creditsModal() {
    const rows = Object.entries(CREDITS || {}).map(([k, c]) => `<div><b>${esc(c.name)}</b>: <a href="${esc(c.page)}" target="_blank" rel="noopener">photo</a> by ${esc(c.author)}, ${esc(c.license)}</div>`).join('');
    openModal(`<div class="m-eyebrow">Credits</div><h2>Photo credits</h2><div class="m-sub">Portraits are photos and artworks from Wikimedia Commons, cropped and recolored for this game. Land shapes are from Natural Earth (public domain).</div><div class="cr-list">${rows}</div><button class="btn" id="tour-modal-close">Close</button>`);
  }

  // ---- actions ----
  async function load(first) {
    const r = await fetch(API);
    if (!r.ok) { $('tour-loading').textContent = 'Could not load the tour.'; return; }
    S = await r.json();
    if (first) {
      R = await (await fetch('/static/tour/world.json')).json();
      try { CREDITS = await (await fetch('/static/masters/CREDITS.json')).json(); } catch (e) { CREDITS = {}; }
    }
    if (S.partner && !partnerPos) { partnerAt = firstPlace(); const p0 = standingAt(partnerAt); partnerPos = {x: p0[0], y: p0[1]}; }
    drawMap(); renderPanel();
    if (first) {
      view.z = 0; applyView();   // clamps to the whole-world fit
      const a = S.masters.find(m => activeCount(m));
      if (a) focusOn(a.key, 0.7);
      else { const [px] = project(15, 30); view.x = px - box().w / 2 / view.z; applyView(); }   // Europe and Africa in the middle
      $('tour-loading').style.display = 'none';
    }
    if (S.unseen) rewardModal();
  }
  async function post(url, body) {
    const r = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    const d = await r.json();
    if (!r.ok) { alert(d.error || 'That did not work.'); return; }
    S = d; drawMap(); renderPanel();
    if (S.unseen) rewardModal();
  }
  const act = (what, rkey) => post(`${API}/requests/${encodeURIComponent(rkey)}/${what}`);
  function select(key) {
    selected = key; movePartnerTo(key);
    if (key === 'seattle' && window.TreasureUI) TreasureUI.setActive(true);   // the home stop opens today's treasure
    drawMap(); renderPanel();
  }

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
    if (!ptrs.size) {
      svg.classList.remove('drag');
      if (moved < 8) { if (downKey) select(downKey); else if (selected) { selected = null; drawMap(); renderPanel(); } }
      downKey = null;
    }
  };
  svg.addEventListener('pointerup', up); svg.addEventListener('pointercancel', up);
  svg.addEventListener('wheel', e => { e.preventDefault(); const r = svg.getBoundingClientRect(); zoomAt(e.deltaY < 0 ? 1.2 : 1 / 1.2, e.clientX - r.left, e.clientY - r.top); }, {passive: false});
  $('tour-zin').onclick = () => zoomAt(1.4); $('tour-zout').onclick = () => zoomAt(1 / 1.4);
  $('tour-home').onclick = () => { view.z = 0; applyView(); };
  $('tour-passport-btn').onclick = () => S && passportModal();
  $('tour-credits-btn').onclick = () => creditsModal();
  window.addEventListener('resize', () => R && applyView());
  // What the treasure view needs from the map (kept small on purpose).
  window.TourMap = {svg, el, project, esc, box, post, get S() { return S; }, get view() { return view; }, get R() { return R; },
                    byKey, redraw: () => { drawMap(); renderPanel(); }, focus: focusOn, select, move: movePartnerTo, user: USER,
                    open: openModal, close: closeModal, calm};
  load(true).then(() => { if (window.TreasureUI) TreasureUI.start(); });
})();
