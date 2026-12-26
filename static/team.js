// Team (three slots), keepsakes, team attacks and the ComboDex for the main page (see team.py, combos.py).
// The server decides everything; this file draws it. index.html calls teamRefresh(), teamMatesHtml(),
// teamBattleBind(), teamNoteHit() and teamWatchLast(); the attack animations are in teamfx.js. It reads index.html's globals (activeProfile, bEsc...)
// only when a function runs, never while loading.
let TEAM = null;
const TEAM_ICONS = {fischer: '♟', chesscom: '⏱', chesstempo: '🎯'};
const TYPE_COLORS = {g: '#59d67a', f: '#ff7a1a', w: '#38b6ff', b: '#a8c93a', n: '#cfcfcf', p: '#b86ad8', e: '#ffd93b', d: '#c9a05a',
                     c: '#ff7fb5', r: '#b9a66a', h: '#8a6fd6', i: '#9be7f0', k: '#e0603a', x: '#6a7bff'};
const TYPE_EMOJI = {g: '🍃', f: '🔥', w: '💧', b: '🐛', n: '⭐', p: '☠️', e: '⚡', d: '⛰️', c: '🔮', r: '🪨', h: '👻', i: '❄️', k: '🥊', x: '🐉'};
const KEY_TEXT = {confirmed: '✓ Key earned', waiting: '⏳ Waiting for parent', needs_review: '! Needs review', in_progress: '○ Key to earn'};
const TRAIL_PARTS = {comet: '☄️', petals: '🌸', bubbles: '🫧', sparks: '✨', stardust: '⭐'};
const teamEsc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const teamCalm = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const teamApi = path => `/api/db/users/${encodeURIComponent(activeProfile)}${path}`;

async function teamRefresh() {
  if (!activeProfile) { TEAM = null; renderTeamStrip(); applyKeepsakes(); return; }
  try {
    const r = await fetch(teamApi('/team'));
    if (!r.ok) return;
    TEAM = await r.json();
    renderTeamStrip();
    applyKeepsakes();
    const m = document.getElementById('team-modal');
    if (m && m.style.display !== 'none') renderTeamModal();
  } catch (e) { /* the page works without the strip */ }
}

// Equipped keepsakes: a city background behind the page, an aura around the teammates.
function applyKeepsakes() {
  const w = (TEAM && TEAM.wearing) || {};
  const bg = w.background, aura = w.aura;
  document.body.classList.toggle('tm-bg', !!bg);
  document.body.style.setProperty('--tm-aura', aura ? aura.color : 'transparent');
  document.body.classList.toggle('tm-aura', !!aura);
  // The city skyline: animated artwork across the top of the page, fading into the page colour.
  let b = document.getElementById('city-banner');
  if (!bg) { if (b) b.remove(); return; }
  if (!b) { b = document.createElement('div'); b.id = 'city-banner'; b.setAttribute('aria-hidden', 'true'); document.body.prepend(b); }
  if (b.dataset.key !== bg.key && window.Skyline) { b.dataset.key = bg.key; b.innerHTML = Skyline.svg(bg.key, {label: bg.city || bg.name}); }
}

// ---- the strip under the player's name ----
function renderTeamStrip() {
  const el = document.getElementById('team-strip');
  if (!el) return;
  if (!TEAM) { el.style.display = 'none'; el.innerHTML = ''; return; }
  const key = Object.fromEntries(TEAM.keys.requests.map(r => [r.platform, r.status]));
  el.style.display = '';
  el.innerHTML = '<div class="tm-cards">' + TEAM.slots.map(s => {
    const p = s.pokemon, st = key[s.slot] || 'in_progress';
    if (!p) return `<div class="tm-card empty"><div class="tm-lab"><span aria-hidden="true">${s.icon}</span> ${teamEsc(s.label)}</div>
      <button class="tm-choose" data-slot="${s.slot}">Choose a teammate</button><div class="tm-key ${st}">${KEY_TEXT[st]}</div></div>`;
    const pct = p.max_level ? 100 : Math.round(p.xp_in_level / p.xp_to_next * 100);
    return `<div class="tm-card"><div class="tm-lab"><span aria-hidden="true">${s.icon}</span> ${teamEsc(s.label)}</div>
      <div class="tm-row"><img class="tm-spr" data-pid="${p.pokemon_id}" src="${teamEsc(p.image)}" alt="${teamEsc(p.name)}"><div class="tm-info">
        <b style="color:${RARITY_COLORS[p.rarity]}">${teamEsc(p.name)}</b> <small>Lv ${p.level}</small>
        <div class="tm-xp" role="meter" aria-label="Points to next level" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><div style="width:${pct}%"></div></div>
        <div class="tm-key ${st}">${KEY_TEXT[st]}</div>
        ${TEAM.food.length ? `<button class="tm-feed" data-slot="${s.slot}">🍎 Feed this partner</button>` : ''}
      </div></div></div>`;
  }).join('') + '</div>' + `<div class="tm-actions"><button id="tm-manage">Manage team</button>
      <a id="tm-tour" href="/tour/${encodeURIComponent(activeProfile)}" target="fischer-tour">🔑 World Tour · ${TEAM.keys.count}/3 keys</a>
      ${TEAM.keys.chest === 'unlocked' || TEAM.keys.ready ? `<a class="tm-chest" href="/tour/${encodeURIComponent(activeProfile)}" target="fischer-tour">🎁 Chest ready</a>` : ''}
      <button id="tm-dex">ComboDex</button></div>`;
  el.querySelector('#tm-manage').onclick = () => openTeamModal();
  el.querySelector('#tm-dex').onclick = openComboDex;
  el.querySelectorAll('.tm-choose').forEach(b => b.onclick = () => openTeamModal({pick: b.dataset.slot}));
  el.querySelectorAll('.tm-feed').forEach(b => b.onclick = () => openTeamModal({feed: b.dataset.slot}));
}

// ---- Manage team ----
let teamUi = {pick: null, feedFood: null, feedTo: null};
function ensureTeamModal() {
  let m = document.getElementById('team-modal');
  if (m) return m;
  m = document.createElement('div');
  m.id = 'team-modal'; m.className = 'tm-modal'; m.style.display = 'none';
  m.setAttribute('role', 'dialog'); m.setAttribute('aria-modal', 'true'); m.setAttribute('aria-label', 'Your team');
  m.addEventListener('click', e => { if (e.target === m) closeTeamModal(); });
  document.body.appendChild(m);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeTeamModal(); closeComboDex(); } });
  return m;
}
function closeTeamModal() { const m = document.getElementById('team-modal'); if (m) m.style.display = 'none'; }
async function openTeamModal(opts = {}) {
  await teamRefresh();
  if (!TEAM) return;
  teamUi = {pick: opts.pick || null, feedFood: null, feedTo: opts.feed ? TEAM.slots.find(s => s.slot === opts.feed)?.pokemon?.pokemon_id || null : null};
  const m = ensureTeamModal();
  m.style.display = 'flex';
  renderTeamModal();
}
function renderTeamModal() {
  const m = ensureTeamModal(), T = TEAM;
  let h = '<div class="tm-box"><button class="tm-x" aria-label="Close" id="tm-close">✕</button><h2>Your team</h2>';
  if (T.locked) h += '<div class="tm-note">A battle is on, so the team is locked until it ends.</div>';
  h += '<div class="tm-slots">' + T.slots.map(s => {
    const p = s.pokemon;
    let r = `<div class="tm-slot"><div class="tm-lab"><span aria-hidden="true">${s.icon}</span> <b>${teamEsc(s.label)}</b></div>`;
    if (p) {
      const pct = p.max_level ? 100 : Math.round(p.xp_in_level / p.xp_to_next * 100);
      r += `<div class="tm-row"><img class="tm-spr" src="${teamEsc(p.image)}" alt=""><div class="tm-info"><b style="color:${RARITY_COLORS[p.rarity]}">${teamEsc(p.name)}</b> <small>Lv ${p.level}</small>
        <div class="tm-xp"><div style="width:${pct}%"></div></div><small>${p.max_level ? 'Max level' : `${p.xp_in_level}/${p.xp_to_next} points`} · ${teamEsc(s.next)}</small></div></div>`;
    } else r += `<div class="tm-empty">${teamEsc(s.prompt)}</div>`;
    r += `<div class="tm-btns"><button data-pick="${s.slot}" ${T.locked ? 'disabled' : ''}>${p ? 'Change' : 'Choose'}</button>`;
    if (p && s.slot !== 'fischer') r += `<button data-clear="${s.slot}" ${T.locked ? 'disabled' : ''}>Clear</button>`;
    return r + '</div></div>';
  }).join('') + '</div>';
  if (teamUi.pick) {
    const slot = T.slots.find(s => s.slot === teamUi.pick);
    h += `<h3>Choose for ${teamEsc(slot.label)}</h3><div class="tm-grid">` + T.candidates.map(c => {
      const note = c.slot === teamUi.pick ? 'Here now' : c.slot ? `Swaps with the ${teamEsc(T.slots.find(s => s.slot === c.slot).label)} slot` : '';
      return `<button class="tm-cand" data-assign="${c.pokemon_id}" aria-label="${teamEsc(c.name)} level ${c.level}"><img src="${teamEsc(c.image)}" alt=""><b>${teamEsc(c.name)}</b><small>Lv ${c.level}${note ? '<br>' + note : ''}</small></button>`;
    }).join('') + '</div>';
  }
  h += '<h3>Food bag</h3>';
  if (!T.food.length) h += '<div class="tm-empty">No food right now. Win a Puzzle Battle to find some.</div>';
  else {
    h += '<div class="tm-foods">' + T.food.map(f => `<button class="tm-food ${teamUi.feedFood === f.id ? 'on' : ''}" data-food="${f.id}">${f.emoji} ${teamEsc(f.label)} +${f.points}</button>`).join('') + '</div>';
    if (teamUi.feedFood) {
      h += '<div class="tm-who" role="group" aria-label="Who eats it?">' + T.members.map(mm => `<button class="tm-pick ${teamUi.feedTo === mm.pokemon_id ? 'on' : ''}" data-to="${mm.pokemon_id}">${mm.slot_icon} ${teamEsc(mm.name)}</button>`).join('') + '</div>';
      const food = T.food.find(f => f.id === teamUi.feedFood), to = T.members.find(mm => mm.pokemon_id === teamUi.feedTo);
      if (to) h += `<div class="tm-note"><b>${teamEsc(to.name)}</b> (${teamEsc(to.slot_label)}) will receive +${food.points} ${teamEsc(food.label)} points. Nobody else gains anything.</div><button class="tm-go" id="tm-confirm-feed">Feed ${teamEsc(to.name)}</button>`;
      else h += '<div class="tm-note">Pick who eats it.</div>';
    }
  }
  h += '<h3>Team attack</h3>';
  if (T.members.length < 2) h += '<div class="tm-empty">Add a second teammate to unlock Team Power: solve puzzles to fill it, then your next solve is a team attack.</div>';
  else h += '<div class="tm-combos">' + T.combos.map(c => `<div class="tm-combo"><span>${c.types.map(t => TYPE_EMOJI[t]).join(' ')}</span> <b>${teamEsc(c.name)}</b> <small>${T.members.map(mm => teamEsc(mm.name)).join(' + ')}</small></div>`).join('') + '</div><small class="tm-hint">Solve puzzles in a Puzzle Battle to fill Team Power. When it is full, your next solve fires this attack. Seeing its name here does not unlock it.</small>';
  const w = T.wearing, worn = ['background', 'aura', 'trail'].filter(k => w[k]).map(k => teamEsc(w[k].name));
  h += `<h3>Keepsakes</h3><div class="tm-hint">${worn.length ? 'Wearing: ' + worn.join(', ') : 'Open the daily treasure chest on the World Tour to earn some.'}</div></div>`;
  m.innerHTML = h;
  m.querySelector('#tm-close').onclick = closeTeamModal;
  m.querySelectorAll('[data-pick]').forEach(b => b.onclick = () => { teamUi.pick = b.dataset.pick; renderTeamModal(); });
  m.querySelectorAll('[data-assign]').forEach(b => b.onclick = async () => teamPut('PUT', `/team/${teamUi.pick}`, {pokemon_id: Number(b.dataset.assign)}, () => { teamUi.pick = null; }));
  m.querySelectorAll('[data-clear]').forEach(b => b.onclick = () => teamPut('DELETE', `/team/${b.dataset.clear}`));
  m.querySelectorAll('[data-food]').forEach(b => b.onclick = () => { teamUi.feedFood = Number(b.dataset.food); renderTeamModal(); });
  m.querySelectorAll('[data-to]').forEach(b => b.onclick = () => { teamUi.feedTo = Number(b.dataset.to); renderTeamModal(); });
  const go = m.querySelector('#tm-confirm-feed');
  if (go) go.onclick = async () => {
    const r = await fetch(teamApi('/team/feed'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({food_id: teamUi.feedFood, pokemon_id: teamUi.feedTo})});
    const d = await r.json();
    if (!r.ok) { alert(d.error || 'Could not feed.'); return; }
    TEAM = d.team; teamUi.feedFood = null;
    renderTeamStrip(); renderTeamModal();
    if (typeof loadPartner === 'function') loadPartner();
    if (d.leveled_up || d.evolved) alert(d.evolved ? `${d.from_name} evolved!` : `Level up! Now level ${d.partner.level}.`);
  };
}
async function teamPut(method, path, body, after) {
  const r = await fetch(teamApi(path), {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
  const d = await r.json();
  if (!r.ok) { alert(d.error || 'That did not work.'); return; }
  TEAM = d; if (after) after();
  renderTeamStrip(); renderTeamModal();
  if (typeof loadPartner === 'function') loadPartner();
}

// ---- Puzzle Battle: the whole team and its Team Power meter ----
function teamMatesHtml(b) {
  const t = b.team || [];
  return t.slice(1).map((m, i) => `<div class="bta-mon mate mate${i + 1}"><img id="bt-mate${i + 1}-img" src="${btaSprite(m, true)}" alt="${bEsc(m.name)} (${bEsc(m.slot)})"></div>`).join('');
}
function teamSizeImg(img) {
  const narrow = document.getElementById('battle-hud').clientWidth < 600;
  const k = narrow ? 0.95 : 1.25;
  const still = img.naturalWidth >= 96 && !img.src.endsWith('.gif');
  img.style.width = Math.round(still ? 96 * k * 0.75 : img.naturalWidth * k) + 'px';
}
function teamImgOf(i) { return document.getElementById(i === 0 ? 'bt-me-img' : `bt-mate${i}-img`); }

function teamBattleBind(b, opts = {}) {
  const arena = document.getElementById('bt-arena');
  if (arena && (b.team || []).length > 1) arena.classList.add('team');
  (b.team || []).slice(1).forEach((m, i) => {
    const img = document.getElementById(`bt-mate${i + 1}-img`);
    if (!img) return;
    img.onload = () => teamSizeImg(img);
    img.onerror = () => { if (!img.src.endsWith(m.image)) img.src = m.image; };
    if (img.complete && img.naturalWidth) teamSizeImg(img);
  });
  const box = document.getElementById('tm-battle');
  if (!box) return;
  if (opts.final || b.status !== 'active') { box.innerHTML = ''; return; }
  const pend = teamWatchPending && teamWatchPending.bid === b.id ? teamWatchPending : null;
  const showBtn = pend && (pend.combo || !teamCalm());      // a single attack has nothing to replay with reduced motion
  let h = showBtn ? `<button id="tm-watch-btn" class="tm-watchbtn">▶ Watch ${pend.combo ? teamEsc(pend.combo.name) + (pend.combo.new ? ' · New!' : '') : 'attack'}</button>` : '';
  if (b.has_meter) {
    const p = b.power || 0, max = b.max_power || 3, ready = !!b.team_ready;
    const pips = Array.from({length: max}, (_, i) => `<span class="tm-pip ${i < p ? 'on' : ''}"></span>`).join('');
    const label = ready ? `FULL! Your next solve is a team attack${b.next_attack ? ': ' + teamEsc(b.next_attack.name) : ''}`
                        : `${max - p} more solve${max - p === 1 ? '' : 's'} to fill it`;
    h += `<div class="tm-power ${ready ? 'ready' : ''}" role="meter" aria-label="Team Power" aria-valuemin="0" aria-valuemax="${max}" aria-valuenow="${p}">
      <b>⚡ Team Power</b><span class="tm-pips" aria-hidden="true">${pips}</span><span class="tm-plabel">${label}</span>
      <button id="tm-dex2" class="tm-dexbtn">ComboDex</button></div>`;
  } else {
    h += '<div class="tm-power"><button id="tm-dex2" class="tm-dexbtn">ComboDex</button></div>';
  }
  box.innerHTML = h;
  const d = box.querySelector('#tm-dex2'); if (d) d.onclick = openComboDex;
  const w = box.querySelector('#tm-watch-btn'); if (w) w.onclick = teamWatchLast;
}

// ---- combined attack effects: shown only when the player taps Watch ----
function bloomSvg(c) {
  const cols = c.types.map(t => TYPE_COLORS[t] || '#fff'), n = c.name;
  const ring = (r, col, w = 6) => `<circle r="${r}" fill="none" stroke="${col}" stroke-width="${w}" opacity=".9"/>`;
  let body;
  if (n === 'Royal Storm') body = `<circle r="46" fill="#ffd93b33"/><text y="26" text-anchor="middle" font-size="84" fill="#ffd93b" stroke="#fff6c2" stroke-width="2">♞</text>${cols.map((col, i) => ring(30 + i * 9, col, 4)).join('')}`;
  else if (n === 'Supernova') body = `<circle r="26" fill="#fff6c2"/>` + Array.from({length: 12}, (_, i) => `<line x1="0" y1="-34" x2="0" y2="-64" stroke="${cols[i % cols.length]}" stroke-width="7" stroke-linecap="round" transform="rotate(${i * 30})"/>`).join('');
  else if (n === 'Steam Ring') body = ring(44, '#e8f6ff', 10) + ring(30, cols[0]) + ring(58, cols[1], 3);
  else if (n === 'Ember Cyclone') body = `<path d="M0 0 C 16 -4 22 12 8 22 C -14 34 -38 8 -26 -16 C -14 -40 24 -42 40 -20" fill="none" stroke="${cols[0]}" stroke-width="8" stroke-linecap="round"/><text y="-30" font-size="26" text-anchor="middle">🍃</text><text x="30" y="30" font-size="22" text-anchor="middle">🍃</text>`;
  else if (n === 'Tidal Grove') body = `<path d="M-60 12 q15 -30 30 0 t30 0 t30 0 t30 0" fill="none" stroke="${cols[0]}" stroke-width="9" stroke-linecap="round"/><text x="-26" y="-12" font-size="26">🍃</text><text x="2" y="-26" font-size="26">🍃</text><text x="30" y="-12" font-size="26">🍃</text>`;
  else if (n === 'Thunderstorm') body = `<path d="M-60 20 q15 -26 30 0 t30 0 t30 0 t30 0" fill="none" stroke="${cols[0]}" stroke-width="8"/><polygon points="6,-52 -16,2 2,2 -8,50 24,-12 6,-12" fill="#ffd93b" stroke="#fff6c2" stroke-width="3"/>`;
  else if (c.kind === 'trio') body = Array.from({length: 8}, (_, i) => `<polygon points="0,-62 12,-18 0,-26 -12,-18" fill="${cols[i % cols.length]}" transform="rotate(${i * 45})"/>`).join('') + '<circle r="16" fill="#fff"/>';
  else body = ring(44, cols[0], 9) + ring(28, cols[1] || cols[0], 7) + `<circle r="10" fill="#fff"/>`;
  return `<svg viewBox="-80 -80 160 160" width="160" height="160" aria-hidden="true">${body}</svg>`;
}


let teamWatchPending = null;           // my last attack in this battle: {bid, combo|null, b}
function teamNoteHit(b) {
  const last = b.last || {};
  if (last.by !== 'me') return;
  teamWatchPending = {bid: b.id, combo: last.combo || null, b: JSON.parse(JSON.stringify(b))};
}
// Every attack of mine waits for the player's tap, then plays in the arena (a team attack with everyone in it).
function teamWatchLast() {
  const p = teamWatchPending;
  if (!p || !battleState || battleState.id !== p.bid || battleState.status !== 'active') return;
  const snap = JSON.parse(JSON.stringify(p.b));
  snap.me.cur_hp = battleState.me.cur_hp; snap.foe.cur_hp = battleState.foe.cur_hp;     // never roll the bars back
  if (teamCalm() && p.combo) { teamComboStill(snap, p.combo); return; }
  const arena = document.getElementById('bt-arena');
  if (arena) arena.scrollIntoView({block: 'center', behavior: teamCalm() ? 'auto' : 'smooth'});
  playBattleHit(snap);
}

// ---- ComboDex ----
function closeComboDex() { const m = document.getElementById('dex-modal'); if (m) m.style.display = 'none'; }
async function openComboDex() {
  if (!activeProfile) return;
  const r = await fetch(teamApi('/combodex'));
  if (!r.ok) return;
  const d = await r.json();
  let m = document.getElementById('dex-modal');
  if (!m) {
    m = document.createElement('div'); m.id = 'dex-modal'; m.className = 'tm-modal';
    m.setAttribute('role', 'dialog'); m.setAttribute('aria-modal', 'true'); m.setAttribute('aria-label', 'ComboDex');
    m.addEventListener('click', e => { if (e.target === m) closeComboDex(); });
    document.body.appendChild(m);
  }
  const card = c => c.found
    ? `<div class="dx found"><div class="dx-fig">${bloomSvg(c).replace('width="160" height="160"', 'width="72" height="72"')}</div><b>${teamEsc(c.name)}</b>
        <small>${c.kind === 'trio' ? 'Whole team' : 'Pair'} · ${c.types.map(t => TYPE_EMOJI[t] + ' ' + (d.type_names[t] || t)).join(' + ')}</small><button class="dx-replay" data-replay="${teamEsc(c.key)}">Replay</button></div>`
    : `<div class="dx"><div class="dx-fig sil" aria-hidden="true">◇</div><b>Undiscovered</b><small>${c.kind === 'trio' ? 'A whole-team attack' : 'A pair attack'}</small></div>`;
  window.__dexAll = d.effects.concat(d.team_strikes);
  m.innerHTML = `<div class="tm-box"><button class="tm-x" aria-label="Close" id="dx-close">✕</button><h2>ComboDex</h2>
    <div class="tm-hint">${d.found} found. Fill Team Power in a Puzzle Battle to fire a team attack and discover more. Seeing a card here never unlocks it.</div>
    <h3>Teams of two</h3><div class="dx-grid">${d.effects.filter(c => c.kind === 'pair').map(card).join('')}</div>
    <h3>Teams of three</h3><div class="dx-grid">${d.effects.filter(c => c.kind === 'trio').map(card).join('')}</div>
    ${d.team_strikes.length ? `<h3>Team Strikes you found</h3><div class="dx-grid">${d.team_strikes.map(card).join('')}</div>` : ''}<div id="dx-stage"></div></div>`;
  m.style.display = 'flex';
  m.querySelector('#dx-close').onclick = closeComboDex;
  m.querySelectorAll('[data-replay]').forEach(b => b.onclick = () => {
    const c = window.__dexAll.find(x => x.key === b.dataset.replay);
    const stage = m.querySelector('#dx-stage');
    stage.innerHTML = `<div class="dx-big ${teamCalm() ? '' : 'play'}">${bloomSvg(c)}<b>${teamEsc(c.name)}</b></div>`;
    stage.scrollIntoView({block: 'nearest'});
  });
}
