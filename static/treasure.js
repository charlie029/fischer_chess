// Daily treasure on the World Tour (see treasure.py). The server owns every rule; this file draws the
// treasure scene on the map, and the list beside it with the same actions (tap or keyboard).
// tour.js calls into window.TreasureUI; this file uses window.TourMap, which tour.js sets once it has loaded.
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const M = () => window.TourMap;
  const USER = () => M().user;
  const API = () => `/api/db/users/${encodeURIComponent(USER())}/treasure`;
  const SVGNS = 'http://www.w3.org/2000/svg';
  let T = null;                 // treasure state from the server
  let sceneEl = null;           // the <g> drawn on the map
  let focusPlatform = null;     // the request highlighted by a tap on its pin
  let pinKey = '';              // parent PIN typed in the panel (kept across redraws)

  const ICONS = {fischer: '\u265f', chesscom: '\u23f1', chesstempo: '\u{1f3af}'};
  const STATUS = {in_progress: ['In progress', '\u25cb'], waiting: ['Waiting for parent', '\u23f3'],
                  confirmed: ['Confirmed', '\u2713'], needs_review: ['Needs review', '!']};
  const KEYPLACE = {fischer: [-130, -55], chesscom: [110, -95], chesstempo: [-70, 105]};
  const XSPOT = [35, 30];
  const svgEl = (tag, attrs = {}, parent) => {
    const e = document.createElementNS(SVGNS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  };

  const UI = {
    active: true,

    async start() {
      await UI.load();
      if (location.hash === '#route' || /[?&]view=route/.test(location.search)) UI.active = false;
      const saved = localStorage.getItem(`tour-partner-at-${USER()}`);
      if (!saved && T) M().move(T.location.key);
      M().redraw();
      if (UI.active && T) M().focus(T.location.key, Math.max(M().view.z, 0.9));
    },

    async load() {
      const r = await fetch(API());
      if (!r.ok) return;
      T = await r.json();
    },

    setActive(on) {
      UI.active = !!on;
      if (UI.active && T) M().focus(T.location.key, Math.max(M().view.z, 0.9));
      M().redraw();
    },

    // The partner Pokémon was moved to another stop: today's treasure follows it, and progress comes along.
    async onPartnerMoved(key) {
      if (!T || key === T.location.key || !T.places.some(p => p.key === key)) return;
      const d = await call('POST', '/location', {key});
      if (d) { T = d; M().redraw(); }
    },

    // ---- the scene on the map ----
    draw() {
      sceneEl = null;
      if (!UI.active || !T) return;
      const M_ = M(), loc = T.location, [px, py] = M_.project(loc.lon, loc.lat);
      const root = svgEl('g', {transform: `translate(${px} ${py})`, class: 'tr-scene'}, M_.svg);
      const inner = svgEl('g', {}, root);
      const X = XSPOT, count = T.keys;
      // a clearing around the X grows with each key
      svgEl('circle', {cx: X[0], cy: X[1], r: 34 + count * 18, fill: '#fff6', stroke: '#ffffff99', 'stroke-width': 2, 'stroke-dasharray': count ? '0' : '6 6'}, inner);
      for (const r of T.requests) {
        const p = KEYPLACE[r.platform], lit = r.confirmed;
        svgEl('line', {x1: p[0], y1: p[1], x2: X[0], y2: X[1], stroke: lit ? '#f5b83d' : '#5b6178', 'stroke-width': lit ? 6 : 3,
                       'stroke-dasharray': lit ? '0' : '8 8', 'stroke-linecap': 'round'}, inner);
      }
      drawTreasure(inner, X);
      for (const r of T.requests) drawPin(inner, r, KEYPLACE[r.platform]);
      sceneEl = {root, inner, px, py};
      UI.rescale();
    },

    rescale() {
      if (!sceneEl) return;
      sceneEl.inner.setAttribute('transform', `scale(${1 / M().view.z})`);
    },

    // ---- the list beside (or below) the map ----
    renderPanel(panel) {
      if (!T) { panel.innerHTML = '<div class="p-hint">Loading today\'s treasure\u2026</div>'; return; }
      const loc = T.location;
      let h = `<div class="tr-switch"><button class="btn small ghost" id="tr-route">Your tour</button>
        <button class="btn small" id="tr-today" aria-pressed="true">Daily treasure</button></div>`;
      h += `<div class="p-sum"><h2>Today's treasure</h2><b class="tr-keys" aria-label="${T.keys} of 3 keys">\u{1f511} ${T.keys}/3 keys</b></div>`;
      h += `<div class="p-hint tr-where">\u{1f4cd} ${esc(loc.name)} \u00b7 move your partner to another stop and the treasure comes along. Your keys stay.</div>`;
      if (T.ready.length) {
        h += '<div class="p-card tr-ready"><b>Ready to open</b>' + T.ready.map(r =>
          `<div class="p-row"><span>${esc(r.day)} \u00b7 ${esc(r.city)}</span><button class="btn small" data-open="${esc(r.day)}">Open chest</button></div>`).join('') + '</div>';
      }
      h += T.requests.map(requestCard).join('');
      h += chestCard();
      h += keepsakes();
      h += parentBox();
      h += journal();
      panel.innerHTML = h;
      bind(panel);
    },
  };

  // ---- drawing helpers ----
  function drawTreasure(inner, X) {
    const g = svgEl('g', {transform: `translate(${X[0]} ${X[1]})`}, inner);
    const state = T.chest.state;
    if (state === 'none') {
      svgEl('path', {d: 'M-14 -14 L14 14 M14 -14 L-14 14', stroke: '#8a4b2a', 'stroke-width': 7, 'stroke-linecap': 'round', opacity: .55}, g);
      return;
    }
    const glow = state === 'unlocked';
    if (glow) svgEl('circle', {r: 36, fill: '#ffd93b55'}, g).setAttribute('class', 'tr-glow');
    const t = svgEl('text', {y: 12, 'text-anchor': 'middle', 'font-size': 34}, g);
    t.textContent = state === 'locked' ? '\u{1f512}' : state === 'opened' ? '\u2705' : '\u{1f381}';
    const cap = svgEl('text', {y: 40, 'text-anchor': 'middle', 'font-size': 12, 'font-weight': 800, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, g);
    cap.textContent = state === 'locked' ? 'Locked chest' : state === 'opened' ? 'Collected' : 'Open it!';
    g.setAttribute('role', 'button'); g.setAttribute('tabindex', '0'); g.style.cursor = 'pointer';
    const act = () => { if (state === 'unlocked') openChest(T.day); else document.getElementById('tr-chest')?.scrollIntoView({block: 'center'}); };
    g.addEventListener('click', e => { e.stopPropagation(); act(); });
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); act(); } });
    g.addEventListener('pointerdown', e => e.stopPropagation());
    if (state === 'unlocked' && T.mates) {   // the team gathers around the chest
      T.mates.forEach((m, i) => {
        const ang = Math.PI * (0.15 + 0.35 * i), x = -52 + i * 52, y = 54;
        const img = svgEl('image', {href: m.animated, x: x - 24, y: y - 24, width: 48, height: 48, style: 'image-rendering:pixelated', 'pointer-events': 'none'}, g);
        img.addEventListener('error', () => img.setAttribute('href', m.image), {once: true});
      });
    }
  }

  function drawPin(inner, r, p) {
    const g = svgEl('g', {transform: `translate(${p[0]} ${p[1]})`, role: 'button', tabindex: '0', style: 'cursor:pointer',
                          'aria-label': `${r.label}: ${STATUS[r.status][0]}, ${r.summary}`}, inner);
    const fill = {confirmed: '#4cc38a', waiting: '#fff3c4', needs_review: '#ffb0a8', in_progress: '#ffffff'}[r.status];
    svgEl('circle', {r: 25, fill, stroke: focusPlatform === r.platform ? '#2b2b6b' : '#fff', 'stroke-width': focusPlatform === r.platform ? 5 : 3,
                     'stroke-dasharray': r.status === 'waiting' ? '5 4' : '0'}, g);
    const ic = svgEl('text', {y: 8, 'text-anchor': 'middle', 'font-size': 22}, g); ic.textContent = ICONS[r.platform];
    // the key: filled when confirmed, an outline while it waits
    const k = svgEl('text', {x: 20, y: -14, 'text-anchor': 'middle', 'font-size': 18, opacity: r.confirmed ? 1 : .55}, g);
    k.textContent = r.confirmed ? '\u{1f511}' : (r.status === 'waiting' ? '\u25ef' : '\u25cb');
    const st = svgEl('text', {x: 0, y: 44, 'text-anchor': 'middle', 'font-size': 12, 'font-weight': 800, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, g);
    st.textContent = `${STATUS[r.status][1]} ${r.label}`;
    const sub = svgEl('text', {x: 0, y: 58, 'text-anchor': 'middle', 'font-size': 11, 'font-weight': 700, fill: '#2b2b6b', stroke: '#fff', 'stroke-width': 4, 'paint-order': 'stroke'}, g);
    sub.textContent = r.teammate ? r.teammate : 'Choose a teammate';
    const pick = () => { focusPlatform = r.platform; M().redraw(); document.getElementById('tr-' + r.platform)?.scrollIntoView({block: 'center', behavior: UI.calm ? 'auto' : 'smooth'}); };
    g.addEventListener('click', e => { e.stopPropagation(); pick(); });
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
    g.addEventListener('pointerdown', e => e.stopPropagation());
  }

  // ---- panel pieces ----
  function requestCard(r) {
    const pct = Math.round(100 * Math.min(r.have, r.need) / r.need);
    const [label, sym] = STATUS[r.status];
    let h = `<div class="p-req tr-req ${r.status}" id="tr-${r.platform}"><div class="tr-head"><span class="tr-ic" aria-hidden="true">${ICONS[r.platform]}</span>
      <b>${esc(r.label)}</b><span class="tr-teammate">${r.teammate ? '\u00b7 ' + esc(r.teammate) : '\u00b7 <i>Choose a teammate</i>'}</span></div>
      <div class="tr-status ${r.status}"><span aria-hidden="true">${sym}</span> ${esc(label)}${r.confirmed ? ' \u{1f511}' : ''}</div>
      <div class="p-row"><span>${esc(r.title)}</span><b>${r.have} / ${r.need}</b></div><div class="p-bar"><i style="width:${pct}%"></i></div>
      <div class="p-hint">${esc(r.text)}</div>`;
    if (r.replacement) h += `<div class="p-hint tr-sub">\u{1f504} ${esc(r.replacement)}</div>`;
    if (r.note) h += `<div class="p-hint tr-note">A parent sent this back: \u201c${esc(r.note)}\u201d</div>`;
    if (!r.confirmed) h += actions(r);
    return h + '</div>';
  }

  function actions(r) {
    if (r.platform === 'fischer') {
      return `<a class="btn small" href="/" target="fischer-main" rel="noopener" data-ext="1">Review your games</a>
              <div class="p-hint">Opens your puzzles in the training tab and leaves this map where it is.</div>`;
    }
    if (r.substitute) return '';
    if (r.platform === 'chesscom') {
      if (r.status === 'waiting') return `<div class="p-hint">\u23f3 A parent will check that you played.</div>`;
      return `<a class="btn small ghost" href="https://www.chess.com/play/online" target="_blank" rel="noopener noreferrer">Play on Chess.com</a>
        <button class="btn small" data-claim="chesscom">I played a game today</button>
        <div class="p-hint">Tap it after your game. A parent checks and approves.</div>`;
    }
    const open = r.categories.filter(c => c.enabled && !c.done && !c.waiting);
    let h = '<div class="tr-cats" role="group" aria-label="ChessTempo categories">' + r.categories.filter(c => c.enabled).map(c => {
      const st = c.done ? '\u2713 Confirmed' : c.waiting ? '\u23f3 Waiting for parent' : 'Not yet';
      return `<label class="tr-cat ${c.done ? 'done' : ''}"><input type="checkbox" data-cat="${c.key}" ${c.done || c.waiting ? 'disabled checked' : ''}>
        <span><b>${esc(c.label)}</b> ${c.need} ${esc(c.unit)}<br><small>${st}</small></span></label>`;
    }).join('') + '</div>';
    h += `<a class="btn small ghost" href="https://chesstempo.com/" target="_blank" rel="noopener noreferrer">Open ChessTempo</a>`;
    if (open.length) h += '<button class="btn small" data-claim="chesstempo">Send finished categories</button>';
    return h;
  }

  function chestCard() {
    const c = T.chest;
    let h = '<div class="p-req tr-chest ' + c.state + '" id="tr-chest"><div class="tr-head"><span class="tr-ic" aria-hidden="true">\u{1f381}</span><b>Treasure chest</b></div>';
    if (c.state === 'none') h += `<div class="p-hint">Three keys unlock it. Today's keepsake: <b>${esc(c.preview)}</b>. It never adds a Pok\u00e9mon.</div>`;
    if (c.state === 'locked') h += `<div class="tr-status waiting">\u{1f512} Locked \u00b7 1 key left</div><div class="p-hint">Keepsake: ${esc(c.preview)}.</div>`;
    if (c.state === 'unlocked') h += `<div class="tr-status confirmed">\u2713 All three partners are here</div><button class="btn" data-open="${esc(T.day)}">Open chest</button>`;
    if (c.state === 'opened') {
      h += '<div class="tr-status confirmed">\u2713 Collected</div>' + (c.reward ? swatch(c.reward) + descOf(c.reward) + equipBtn(c.reward) : '<div class="p-hint">You own every keepsake. This visit is in your travel journal.</div>');
    }
    return h + '</div>';
  }

  function swatch(item, big) {
    const s = big ? ' big' : '';
    if (item.kind === 'background') return `<div class="tr-sw bg${s}" style="--h:${item.hue}" role="img" aria-label="${esc(item.name)}">${window.Skyline ? Skyline.svg(item.key, {label: item.name}) : ''}<span>${esc(item.name)}</span></div>`;
    if (item.kind === 'aura') return `<div class="tr-sw aura${s}" style="--c:${esc(item.color)}" role="img" aria-label="${esc(item.name)}"><span>${esc(item.name)}</span></div>`;
    return `<div class="tr-sw trail${s}" role="img" aria-label="${esc(item.name)}">${window.Trails ? Trails.svg(item.key) : ''}<span>${esc(item.name)}</span></div>`;
  }
  // What a keepsake does, under its swatch (attack trails only show up in battles, so they need saying).
  const descOf = item => item.desc ? `<div class="p-hint tr-desc">${esc(item.desc)}</div>` : '';
  const wornKey = kind => T.wearing[kind] && T.wearing[kind].key;
  function equipBtn(item) {
    const worn = wornKey(item.kind) === item.key;
    return worn ? `<button class="btn small ghost" data-unequip="${item.kind}">Take off</button>` : `<button class="btn small" data-equip="${esc(item.key)}">Equip</button>`;
  }

  function keepsakes() {
    if (!T.items.length) return '';
    return '<div class="p-card"><b>Your keepsakes</b><div class="p-hint">Equip them from here. They are never used up.</div><div class="tr-items">' +
      T.items.map(item => `<div class="tr-item">${swatch(item)}${descOf(item)}${equipBtn(item)}</div>`).join('') + '</div></div>';
  }

  function parentBox() {
    const p = T.pending, c = T.config;
    let h = '<details class="p-card tr-parent"' + (p.length ? ' open' : '') + '><summary><b>\u{1f46a} Parents</b>' + (p.length ? ` \u00b7 ${p.length} waiting` : '') + '</summary>';
    h += '<label class="tr-lab" for="tr-pin">Parent PIN</label><input id="tr-pin" class="tr-in" type="password" inputmode="numeric" autocomplete="off" maxlength="12" value="' + esc(pinKey) + '">';
    if (p.length) {
      h += p.map(x => `<div class="p-row tr-pend"><span><b>${esc(x.label)}</b> \u00b7 ${esc(x.day)}<br><small>${x.platform === 'chesscom'
        ? 'played a game' : esc((x.payload.categories || []).join(', '))}</small></span>
        <span><input type="checkbox" data-sel="${x.id}" checked aria-label="Approve ${esc(x.label)} ${esc(x.day)}"> <button class="btn small ghost" data-return="${x.id}">Send back</button></span></div>`).join('');
      h += '<button class="btn small" id="tr-approve">Approve selected</button>';
    } else h += '<div class="p-hint">Nothing is waiting for you.</div>';
    h += '<div class="p-hint" style="margin-top:12px"><b>Replace a key</b> (a site is unavailable): solve more different puzzles instead.</div>';
    h += ['chesscom', 'chesstempo'].map(pl => `<button class="btn small ghost" data-sub="${pl}">Replace ${esc(({chesscom: 'Chess.com', chesstempo: 'ChessTempo'})[pl])} today</button>`).join(' ');
    h += `<div class="p-hint" style="margin-top:12px"><b>Targets for the next training day</b></div>
      <div class="tr-cfg"><label>Puzzles <input class="tr-in s" id="cf-f" type="number" min="1" max="10" value="${c.fischer_n}"></label>
      <label><input type="checkbox" id="cf-t" ${c.cats.includes('tactics') ? 'checked' : ''}> Tactics <input class="tr-in s" id="cf-tn" type="number" min="1" max="20" value="${c.tactics_n}"></label>
      <label><input type="checkbox" id="cf-e" ${c.cats.includes('endgames') ? 'checked' : ''}> Endgames <input class="tr-in s" id="cf-en" type="number" min="1" max="20" value="${c.endgames_n}"></label>
      <label><input type="checkbox" id="cf-o" ${c.cats.includes('openings') ? 'checked' : ''}> Openings <input class="tr-in s" id="cf-on" type="number" min="1" max="20" value="${c.openings_n}"></label>
      <button class="btn small" id="tr-cfg-save">Save for tomorrow</button></div>`;
    return h + '</details>';
  }

  function journal() {
    if (!T.journal.length) return '';
    return '<div class="p-card"><b>\u{1f4d4} Travel journal</b>' + T.journal.slice(0, 10).map(j =>
      `<div class="p-hint">${esc(j.day)} \u00b7 ${esc(j.city)} \u00b7 ${esc(j.team.join(', ') || 'no team')} \u00b7 ${j.reward ? esc(j.reward.name) : 'visit recorded'}</div>`).join('') + '</div>';
  }

  // ---- actions ----
  async function call(method, path, body) {
    const r = await fetch(API() + path, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
    const d = await r.json();
    if (!r.ok) { alert(d.error || 'That did not work.'); return null; }
    return d;
  }
  const withPin = () => { const el = $('tr-pin'); const pin = (el ? el.value : pinKey).trim(); pinKey = pin; if (!pin) { alert('Type the parent PIN first.'); el && el.focus(); return null; } return pin; };
  async function apply(d) { if (d) { T = d; M().redraw(); } }

  async function openChest(day) {
    const d = await call('POST', '/open', {day});
    if (!d) return;
    T = d; M().redraw();
    const o = d.opened, rw = o && o.reward;
    M().open(`<div class="m-eyebrow">Treasure chest</div><h2>${rw ? 'You found ' + esc(rw.name) + '!' : 'Chest opened'}</h2>` +
      (rw ? swatch(rw, true) + descOf(rw) + '<div class="m-sub">A keepsake for you. Equip it any time from the map or the team page.</div>'
          : '<div class="m-sub">You already own every keepsake. This visit is saved in your travel journal.</div>') +
      '<button class="btn" id="tour-modal-close">Great!</button>');
  }

  function bind(panel) {
    $('tr-route').onclick = () => UI.setActive(false);
    panel.querySelectorAll('[data-open]').forEach(b => b.onclick = () => openChest(b.dataset.open));
    panel.querySelectorAll('[data-equip]').forEach(b => b.onclick = async () => apply(await call('POST', '/equip', {key: b.dataset.equip})));
    panel.querySelectorAll('[data-unequip]').forEach(b => b.onclick = async () => apply(await call('POST', '/equip', {unequip: b.dataset.unequip})));
    panel.querySelectorAll('[data-claim]').forEach(b => b.onclick = async () => {
      if (b.dataset.claim === 'chesscom') apply(await call('POST', '/claims', {platform: 'chesscom', payload: {}}));
      else {
        const cats = [...panel.querySelectorAll('[data-cat]:checked:not(:disabled)')].map(x => x.dataset.cat);
        apply(await call('POST', '/claims', {platform: 'chesstempo', payload: {categories: cats}}));
      }
    });
    const pin = $('tr-pin'); if (pin) pin.oninput = () => { pinKey = pin.value; };
    const ap = $('tr-approve');
    if (ap) ap.onclick = async () => {
      const p = withPin(); if (!p) return;
      const ids = [...panel.querySelectorAll('[data-sel]:checked')].map(x => Number(x.dataset.sel));
      if (!ids.length) { alert('Tick the reports to approve.'); return; }
      apply(await call('POST', '/claims/approve', {ids, pin: p}));
    };
    panel.querySelectorAll('[data-return]').forEach(b => b.onclick = async () => {
      const p = withPin(); if (!p) return;
      const note = prompt('What should be fixed? (optional)') || '';
      apply(await call('POST', `/claims/${b.dataset.return}/return`, {pin: p, note}));
    });
    panel.querySelectorAll('[data-sub]').forEach(b => b.onclick = async () => {
      const p = withPin(); if (!p) return;
      if (!confirm(`Replace ${b.dataset.sub === 'chesscom' ? 'Chess.com' : 'ChessTempo'} today? The player will need to solve ${T.today_config.fischer_n} more different puzzles instead.`)) return;
      apply(await call('POST', '/substitute', {platform: b.dataset.sub, pin: p}));
    });
    const save = $('tr-cfg-save');
    if (save) save.onclick = async () => {
      const p = withPin(); if (!p) return;
      const cats = [['cf-t', 'tactics'], ['cf-e', 'endgames'], ['cf-o', 'openings']].filter(([id]) => $(id).checked).map(x => x[1]);
      const n = id => Number($(id).value);
      const d = await call('PUT', '/config', {pin: p, cfg: {fischer_n: n('cf-f'), tactics_n: n('cf-tn'), endgames_n: n('cf-en'), openings_n: n('cf-on'), cats}});
      if (d) { apply(d); alert('Saved. The new targets start tomorrow.'); }
    };
  }

  UI.calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.TreasureUI = UI;
})();
