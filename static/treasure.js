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
      h += lessonCard();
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
    if (r.video) return r.status === 'waiting' ? '<div class="p-hint">\u23f3 A parent will confirm the video.</div>'
                                             : '<a class="btn small" href="#tr-lesson">Go to today\'s video</a>';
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
    const p = T.pending, c = T.config, lp = T.lesson_pending || [];
    const waiting = p.length + lp.length;
    let h = '<details class="p-card tr-parent"' + (waiting || editQid || addMsg ? ' open' : '') + '><summary><b>\u{1f46a} Parents</b>' + (waiting ? ` \u00b7 ${waiting} waiting` : '') + '</summary>';
    h += '<label class="tr-lab" for="tr-pin">Parent PIN</label><input id="tr-pin" class="tr-in" type="password" inputmode="numeric" autocomplete="off" maxlength="12" value="' + esc(pinKey) + '">';
    h += lessonPending();
    if (p.length) {
      h += p.map(x => `<div class="p-row tr-pend"><span><b>${esc(x.label)}</b> \u00b7 ${esc(x.day)}<br><small>${x.platform === 'chesscom'
        ? 'played a game' : esc((x.payload.categories || []).join(', '))}</small></span>
        <span><input type="checkbox" data-sel="${x.id}" checked aria-label="Approve ${esc(x.label)} ${esc(x.day)}"> <button class="btn small ghost" data-return="${x.id}">Send back</button></span></div>`).join('');
      h += '<button class="btn small" id="tr-approve">Approve selected</button>';
    } else if (!lp.length) h += '<div class="p-hint">Nothing is waiting for you.</div>';
    h += '<div class="p-hint" style="margin-top:12px"><b>Replace a key</b> (a site is unavailable): solve more different puzzles instead.</div>';
    h += ['chesscom', 'chesstempo'].map(pl => `<button class="btn small ghost" data-sub="${pl}">Replace ${esc(({chesscom: 'Chess.com', chesstempo: 'ChessTempo'})[pl])} today</button>`).join(' ');
    h += `<div class="p-hint" style="margin-top:12px"><b>Targets for the next training day</b></div>
      <div class="tr-cfg"><label>Puzzles <input class="tr-in s" id="cf-f" type="number" min="1" max="10" value="${c.fischer_n}"></label>
      <label><input type="checkbox" id="cf-t" ${c.cats.includes('tactics') ? 'checked' : ''}> Tactics <input class="tr-in s" id="cf-tn" type="number" min="1" max="20" value="${c.tactics_n}"></label>
      <label><input type="checkbox" id="cf-e" ${c.cats.includes('endgames') ? 'checked' : ''}> Endgames <input class="tr-in s" id="cf-en" type="number" min="1" max="20" value="${c.endgames_n}"></label>
      <label><input type="checkbox" id="cf-o" ${c.cats.includes('openings') ? 'checked' : ''}> Openings <input class="tr-in s" id="cf-on" type="number" min="1" max="20" value="${c.openings_n}"></label>
      <div class="wl-days" role="group" aria-label="Video instead of ChessTempo on"><span>Video instead of ChessTempo on</span><div>` +
        DAYS.map((d, i) => `<button type="button" class="wl-day${(c.video_days || []).includes(i) ? ' on' : ''}" data-vd="${i}" aria-pressed="${(c.video_days || []).includes(i)}">${d}</button>`).join('') +
      `</div></div>
      <button class="btn small" id="tr-cfg-save">Save for tomorrow</button></div>`;
    h += videosBox();
    return h + '</details>';
  }

  function journal() {
    if (!T.journal.length) return '';
    return '<div class="p-card"><b>\u{1f4d4} Travel journal</b>' + T.journal.slice(0, 10).map(j =>
      `<div class="p-hint">${esc(j.day)} \u00b7 ${esc(j.city)} \u00b7 ${esc(j.team.join(', ') || 'no team')} \u00b7 ${j.reward ? esc(j.reward.name) : 'visit recorded'}</div>`).join('') + '</div>';
  }

  // ---- Watch & Learn (see lessons.py) ----
  let playing = false;          // the lesson's player is open in the card
  let editQid = null;           // the lesson open for editing in the parent list
  let addMsg = '';              // what the last paste did, shown under the box
  let pasteText = '';           // the paste box keeps its text across redraws
  let players = null;           // other profiles, for "Also offer to"
  const LAPI = () => `/api/db/users/${encodeURIComponent(USER())}/lessons`;
  const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

  function lessonCard() {
    const L = T.lesson;
    if (!L) return '';
    const tag = T.video_day ? ' \u00b7 <span class="wl-tag">Earns the ChessTempo key today</span>' : ' \u00b7 Optional';
    let h = `<div class="p-req wl-card ${esc(L.status)}" id="tr-lesson"><div class="wl-lab">Watch &amp; Learn${tag}</div>
      <div class="wl-name">${esc(L.name)}</div><div class="wl-meta">${esc(L.meta)}</div>`;
    if (L.long && L.status !== 'confirmed') h += `<div class="p-hint">Watch one example, up to ${L.long_min} minutes. You don't need the whole video.</div>`;
    if (playing && L.status !== 'confirmed') {
      h += `<div class="wl-player"><iframe src="${esc(L.embed_url)}" title="${esc(L.name)}" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe></div>`;
      if (!L.long) h += `<div class="p-hint">Starts at ${esc(L.start_clock)} and stops at ${esc(L.end_clock)}.</div>`;
    }
    if (L.status === 'returned' && L.note) h += `<div class="tr-status needs_review">\u21a9 A parent sent this back: \u201c${esc(L.note)}\u201d</div>`;
    if (L.status !== 'confirmed') h += `<div class="wl-q">${esc(L.prompt)}</div>`;
    if (L.status === 'pending') {
      h += '<div class="tr-status waiting">\u23f3 Waiting for parent</div><div class="wl-btns">' +
        `<button class="btn small ghost" data-wl="${playing ? 'close' : 'watch'}">${playing ? 'Close video' : '\u25b6 Watch again'}</button>` +
        '<button class="btn small ghost" data-wl="unavailable">Report unavailable</button></div>';
    } else if (L.status === 'confirmed') {
      h += '<div class="tr-status confirmed">\u2713 Watched. Nice learning!</div>' +
        `<div class="wl-btns"><button class="btn small ghost" data-wl="${playing ? 'close' : 'watch'}">${playing ? 'Close video' : '\u25b6 Watch again'}</button></div>`;
      if (playing) h += `<div class="wl-player"><iframe src="${esc(L.embed_url)}" title="${esc(L.name)}" allow="autoplay; encrypted-media; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe></div>`;
    } else {
      h += '<div class="wl-btns">' + (playing ? '<button class="btn small" data-wl="done">I\'m done</button><button class="btn small ghost" data-wl="close">Close video</button>'
                                             : '<button class="btn small" data-wl="watch">\u25b6 Watch lesson</button><button class="btn small ghost" data-wl="done">I\'m done</button>') +
        '<button class="btn small ghost" data-wl="unavailable">Report unavailable</button></div>';
    }
    h += `<div class="p-hint"><a href="${esc(L.watch_url)}" target="_blank" rel="noopener noreferrer">Open on YouTube \u2197</a> \u00b7 leaves Fischer Chess</div>`;
    return h + '</div>';
  }

  function lessonRow(v, kind) {
    const btn = (act, label, extra = '') => `<button class="btn small ghost" data-la="${act}" data-q="${v.queue_id}"${extra}>${label}</button>`;
    let b = '';
    if (kind === 'next') b = btn('up', '\u2191', ' aria-label="Move up"') + btn('down', '\u2193', ' aria-label="Move down"') + btn('edit', 'Edit') + btn('pause', 'Pause');
    if (kind === 'paused') b = btn('resume', 'Resume') + btn('edit', 'Edit') + btn('archive', 'Archive');
    if (kind === 'drafts') b = btn('approve', 'Approve') + btn('edit', 'Edit') + btn('archive', 'Archive');
    if (kind === 'watched') b = btn('review', 'Review again') + btn('offer', 'Offer to\u2026');
    if (kind === 'unavailable') b = btn('available', 'It works again') + btn('archive', 'Archive');
    if (kind === 'archived') b = btn('draft', 'Restore');
    if (kind === 'next' || kind === 'drafts' || kind === 'paused') b += btn('offer', 'Offer to\u2026');
    let h = `<div class="wl-row"><div class="wl-rt"><b>${esc(v.name)}</b><small>${esc(v.meta || '')}${v.watched_at ? ' \u00b7 ' + esc(v.watched_at) : ''}</small>
      ${v.needs_title ? '<small class="wl-warn">Needs a name before it can be approved.</small>' : ''}</div><div class="wl-rb">${b}</div></div>`;
    if (editQid === v.queue_id) h += editForm(v);
    return h;
  }

  function editForm(v) {
    return `<div class="wl-edit" data-edit="${v.queue_id}">
      <label>Name <input class="tr-in" data-f="name" maxlength="80" value="${esc(v.name === 'Untitled video' ? '' : v.name)}" placeholder="${esc(v.title || 'Name for the child')}"></label>
      <label>Question <input class="tr-in" data-f="prompt" maxlength="200" value="${esc(v.has_prompt ? v.prompt : '')}" placeholder="Show me one idea you learned."></label>
      <label>Topic <input class="tr-in" data-f="topic" maxlength="60" value="${esc(v.topic || '')}"></label>
      <div class="wl-clip"><label>Start <input class="tr-in s" data-f="start" value="${v.start ? esc(v.start_clock) : ''}" placeholder="0:00"></label>
      <label>End <input class="tr-in s" data-f="end" value="${esc(v.end_clock)}" placeholder="none"></label></div>
      <div class="wl-btns"><button class="btn small" data-la="save" data-q="${v.queue_id}">Save</button>
      <a class="btn small ghost" href="${esc(v.watch_url)}" target="_blank" rel="noopener noreferrer">\u25b6 Preview</a>
      <button class="btn small ghost" data-la="cancel" data-q="${v.queue_id}">Cancel</button></div></div>`;
  }

  function videosBox() {
    const V = T.lessons || {};
    const sec = (title, list, kind) => list && list.length ? `<div class="wl-sec">${title}</div>` + list.map(v => lessonRow(v, kind)).join('') : '';
    let h = `<details class="wl-videos"${editQid || addMsg ? ' open' : ''}><summary><b>\u{1f3ac} Videos</b> \u00b7 for <b>${esc(USER())}</b> \u00b7 ${V.left || 0} up next</summary>`;
    h += `<label class="tr-lab" for="wl-paste">Paste YouTube links (one per line)</label>
      <textarea id="wl-paste" class="tr-in" rows="2" placeholder="https://youtu.be/\u2026">${esc(pasteText)}</textarea>
      <div class="wl-btns"><button class="btn small" id="wl-add">Add to queue</button><button class="btn small ghost" id="wl-draft">Save as draft</button></div>`;
    if (addMsg) h += `<div class="wl-msg">${addMsg}</div>`;
    if (V.today) h += `<div class="wl-sec">Today</div><div class="wl-row"><div class="wl-rt"><b>${esc(V.today.name)}</b><small>${esc(V.today.meta || '')} \u00b7 ${esc({assigned: 'not started', pending: 'waiting for you', returned: 'sent back', confirmed: 'watched'}[V.today.day_status] || '')}</small></div>
      <div class="wl-rb">${V.today.day_status !== 'confirmed' ? '<button class="btn small ghost" id="wl-withdraw">Withdraw</button>' : ''}</div></div>`;
    h += sec(`Up next \u00b7 ${V.left || 0} left`, V.next, 'next');
    if ((V.left || 0) <= 2) h += '<div class="wl-warn">Only ' + (V.left || 0) + ' lesson' + (V.left === 1 ? '' : 's') + ' left. Add more videos.</div>';
    h += sec('Paused', V.paused, 'paused') + sec('Drafts', V.drafts, 'drafts') + sec('Watched', V.watched, 'watched') +
         sec('Unavailable', V.unavailable, 'unavailable') + sec('Archived', V.archived, 'archived');
    h += `<div class="wl-sec">Files</div><div class="wl-btns"><button class="btn small ghost" id="wl-starter">Load starter list</button>
      <label class="btn small ghost wl-file">Import CSV<input type="file" id="wl-import" accept=".csv,text/csv" hidden></label>
      <button class="btn small ghost" id="wl-export">Export CSV</button></div>`;
    return h + '</details>';
  }

  function lessonPending() {
    return (T.lesson_pending || []).map(x => `<div class="p-row tr-pend wl-pend"><span><b>Watch &amp; Learn \u00b7 ${esc(x.name)}</b> \u00b7 ${esc(x.day)}<br>
      <small>Ask: ${esc(x.prompt)}</small><br><a href="${esc(x.watch_url)}" target="_blank" rel="noopener noreferrer">\u25b6 Preview clip</a></span>
      <span><button class="btn small" data-wlc="${x.day_id}">Confirm</button> <button class="btn small ghost" data-wlr="${x.day_id}">Return with note</button></span></div>`).join('');
  }

  async function lcall(method, path, body) {
    const r = await fetch(LAPI() + path, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
    const d = await r.json();
    if (!r.ok) { alert(d.error || 'That did not work.'); return null; }
    return d;
  }

  function bindLessons(panel) {
    panel.querySelectorAll('[data-wl]').forEach(b => b.onclick = async () => {
      const a = b.dataset.wl;
      if (a === 'watch') { playing = true; M().redraw(); return; }
      if (a === 'close') { playing = false; M().redraw(); return; }
      if (a === 'done') { const d = await call('POST', '/lesson/done'); if (d) { playing = false; apply(d); } return; }
      if (a === 'unavailable' && confirm('Is this video not playing? It will be hidden and a parent will be told.')) {
        const d = await call('POST', '/lesson/unavailable'); if (d) { playing = false; apply(d); }
      }
    });
    const paste = $('wl-paste'); if (paste) paste.oninput = () => { pasteText = paste.value; };
    const add = async approve => {
      const p = withPin(); if (!p) return;
      const d = await lcall('POST', '/add', {pin: p, text: pasteText, approve});
      if (!d) return;
      const ok = d.added.filter(x => x.ok), bad = d.added.filter(x => !x.ok);
      const next = (d.lessons.next || []);
      addMsg = ok.map(x => {
        const pos = next.findIndex(v => v.queue_id === x.queue_id);
        const where = x.status === 'draft' ? (x.needs_title ? 'Saved as a draft. Give it a name to approve it.' : 'Saved as a draft.')
          : pos === 0 ? (d.lessons.today ? `It's next after ${esc(d.lessons.today.name)}.` : "It's first in line.")
          : pos > 0 ? `It's next after ${esc(next[pos - 1].name)}.` : '';
        return `${x.duplicate ? '\u2139 Already in the list' : '\u2713 Added'} <b>${esc(x.title)}</b>${x.channel ? ' \u00b7 ' + esc(x.channel) : ''}${x.start ? ' \u00b7 from ' + Math.floor(x.start / 60) + ':' + String(x.start % 60).padStart(2, '0') : ''}. ${where}` +
               (x.warning ? `<br><small class="wl-warn">${esc(x.warning)}</small>` : '');
      }).concat(bad.map(x => `\u2717 <b>${esc(x.line.slice(0, 60))}</b>: ${esc(x.error)}`)).join('<br>');
      if (ok.length && !bad.length) pasteText = '';
      apply(d);
    };
    const ab = $('wl-add'); if (ab) ab.onclick = () => add(true);
    const db = $('wl-draft'); if (db) db.onclick = () => add(false);
    const wd = $('wl-withdraw');
    if (wd) wd.onclick = async () => { const p = withPin(); if (!p) return; if (confirm("Take away today's lesson? The next one is offered instead.")) apply(await lcall('POST', '/withdraw', {pin: p})); };
    panel.querySelectorAll('[data-la]').forEach(b => b.onclick = async () => {
      const a = b.dataset.la, q = Number(b.dataset.q);
      if (a === 'edit') { editQid = q; M().redraw(); return; }
      if (a === 'cancel') { editQid = null; M().redraw(); return; }
      const p = withPin(); if (!p) return;
      if (a === 'save') {
        const box = panel.querySelector(`[data-edit="${q}"]`), f = {};
        box.querySelectorAll('[data-f]').forEach(i => { f[i.dataset.f] = i.value; });
        const d = await lcall('PUT', `/${q}`, {pin: p, fields: f});
        if (d) { editQid = null; apply(d); }
        return;
      }
      if (a === 'up' || a === 'down') { apply(await lcall('POST', `/${q}/move`, {pin: p, direction: a})); return; }
      if (a === 'offer') {
        if (!players) { try { players = (await (await fetch('/api/db/users')).json()).map(u => u.username || u).filter(n => n && n !== USER()); } catch (e) { players = []; } }
        if (!players.length) { alert('There are no other players.'); return; }
        const who = prompt(`Offer this lesson to which player?\n${players.join(', ')}`);
        if (!who) return;
        const d = await lcall('POST', `/${q}/offer`, {pin: p, user: who.trim()});
        if (d) { addMsg = d.offered ? `\u2713 Offered to <b>${esc(who.trim())}</b>.` : `\u2139 <b>${esc(who.trim())}</b> already has it.`; apply(d); }
        return;
      }
      apply(await lcall('POST', `/${q}/status`, {pin: p, action: a}));
    });
    const imp = async text => {
      const p = withPin(); if (!p) return;
      const d = await lcall('POST', '/import', {pin: p, csv: text});
      if (!d) return;
      const im = d.imported;
      addMsg = `Imported ${im.accepted.length} as drafts \u00b7 ${im.duplicate.length} already in the list \u00b7 ${im.invalid.length} skipped` +
        im.invalid.map(x => `<br><small class="wl-warn">Row ${x.line}: ${esc(x.reason)}</small>`).join('');
      apply(d);
    };
    const st = $('wl-starter'); if (st) st.onclick = async () => imp(await (await fetch('/static/lessons/starter.csv')).text());
    const fi = $('wl-import'); if (fi) fi.onchange = async () => { if (fi.files[0]) imp(await fi.files[0].text()); fi.value = ''; };
    const ex = $('wl-export');
    if (ex) ex.onclick = async () => {
      const p = withPin(); if (!p) return;
      const d = await lcall('POST', '/export', {pin: p});
      if (!d) return;
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([d.csv], {type: 'text/csv'}));
      a.download = `watch-and-learn-${USER()}.csv`;
      document.body.appendChild(a); a.click(); a.remove();
    };
    panel.querySelectorAll('[data-wlc]').forEach(b => b.onclick = async () => {
      const p = withPin(); if (!p) return;
      apply(await lcall('POST', `/reports/${b.dataset.wlc}/confirm`, {pin: p}));
    });
    panel.querySelectorAll('[data-wlr]').forEach(b => b.onclick = async () => {
      const p = withPin(); if (!p) return;
      const note = prompt('What should they try again? (optional)') || '';
      apply(await lcall('POST', `/reports/${b.dataset.wlr}/return`, {pin: p, note}));
    });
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
      const video_days = [...panel.querySelectorAll('[data-vd].on')].map(b => Number(b.dataset.vd));
      const d = await call('PUT', '/config', {pin: p, cfg: {fischer_n: n('cf-f'), tactics_n: n('cf-tn'), endgames_n: n('cf-en'), openings_n: n('cf-on'), cats, video_days}});
      if (d) { apply(d); alert('Saved. The new targets start tomorrow.'); }
    };
    panel.querySelectorAll('[data-vd]').forEach(b => b.onclick = () => { const on = !b.classList.contains('on'); b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
    bindLessons(panel);
  }

  UI.calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  window.TreasureUI = UI;
})();
