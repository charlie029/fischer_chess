// Team (three slots), keepsakes, team attacks and the ComboDex for the main page (see team.py, combos.py).
// The server decides everything; this file draws it. index.html calls teamRefresh(), teamMatesHtml(),
// teamBattleBind(), teamComboFx() and teamComboStill(). It reads index.html's globals (activeProfile, bEsc...)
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
  if (bg) document.body.style.setProperty('--tm-hue', bg.hue);
  document.body.style.setProperty('--tm-aura', aura ? aura.color : 'transparent');
  document.body.classList.toggle('tm-aura', !!aura);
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
      <div class="tm-row"><img class="tm-spr" src="${teamEsc(p.image)}" alt="${teamEsc(p.name)}"><div class="tm-info">
        <b style="color:${RARITY_COLORS[p.rarity]}">${teamEsc(p.name)}</b> <small>Lv ${p.level}</small>
        <div class="tm-xp" role="meter" aria-label="Points to next level" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><div style="width:${pct}%"></div></div>
        <div class="tm-key ${st}">${KEY_TEXT[st]}</div>
        ${st === 'confirmed' && TEAM.food.length ? `<button class="tm-feed" data-slot="${s.slot}">Feed this partner</button>` : ''}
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
  h += '<h3>Team attacks</h3>';
  if (T.members.length < 2) h += '<div class="tm-empty">With two teammates you can make a pair attack. With three, the whole team.</div>';
  else h += '<div class="tm-combos">' + T.combos.map(c => `<div class="tm-combo"><span>${c.types.map(t => TYPE_EMOJI[t]).join(' ')}</span> <b>${teamEsc(c.name)}</b> <small>${c.members.map(i => teamEsc(T.members[i].name)).join(' + ')}</small></div>`).join('') + '</div><small class="tm-hint">Seeing a name here does not unlock it. Use it in a Puzzle Battle to discover it.</small>';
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

// ---- Puzzle Battle: the whole team, energy and the attack choice ----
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
  const team = b.team || [], n = team.length, e = b.energy || 0, nx = b.next_attack || {}, plan = b.plan || {mode: 'save'};
  const after = Math.min(b.max_energy || 3, e + 1);
  const pips = '●'.repeat(e) + '○'.repeat((b.max_energy || 3) - e);
  const can = {pair: n >= 2 && after >= 2, trio: n >= 3 && after >= 3};
  const btn = (mode, label, on, off, title) => `<button class="tm-mode ${on ? 'on' : ''}" data-mode="${mode}" aria-pressed="${on}" ${off ? 'disabled' : ''} title="${teamEsc(title)}">${label}</button>`;
  let h = `<div class="tm-energy"><span class="tm-en" role="meter" aria-label="Team energy" aria-valuemin="0" aria-valuemax="3" aria-valuenow="${e}">⚡ Energy ${e}/${b.max_energy || 3} <span aria-hidden="true">${pips}</span></span>
    <span class="tm-modes">${btn('save', 'Save energy', plan.mode === 'save', false, 'Normal attack, keep the energy')}
    ${n >= 2 ? btn('pair', 'Pair · 2', plan.mode === 'pair', !can.pair, can.pair ? 'Two teammates attack together' : 'A pair needs 2 energy after your next solve') : ''}
    ${n >= 3 ? btn('trio', 'Trio · 3', plan.mode === 'trio', !can.trio, can.trio ? 'The whole team attacks' : 'The team attack needs 3 energy after your next solve') : ''}</span></div>`;
  if (plan.mode === 'pair' && n === 3) {
    h += '<div class="tm-pairs" role="group" aria-label="Which pair?">' + (b.pair_options || []).map(o => {
      const on = nx.members && nx.members.length === 2 && nx.members[0] === o.members[0] && nx.members[1] === o.members[1];
      return `<button class="tm-pairbtn ${on ? 'on' : ''}" data-pair="${o.members.join(',')}" aria-pressed="${on}">${teamEsc(team[o.members[0]].name)} + ${teamEsc(team[o.members[1]].name)} · ${teamEsc(o.name)}</button>`;
    }).join('') + '</div>';
  }
  const what = nx.name ? `<b>${teamEsc(nx.name)}</b> (${nx.kind === 'trio' ? 'whole team' : 'pair'}), energy ${e} → ${nx.energy_after}` : `Normal attack, energy ${e} → ${nx.energy_after != null ? nx.energy_after : after}`;
  h += `<div class="tm-next" role="status" aria-live="polite">Next correct solve: ${what}</div><div class="tm-dexrow"><button id="tm-dex2">ComboDex</button>
    <small>Teammates: ${team.map(m => `${teamEsc(m.icon)} ${teamEsc(m.name)}`).join(' · ')}</small></div>`;
  box.innerHTML = h;
  box.querySelectorAll('[data-mode]').forEach(x => x.onclick = () => teamSetPlan(x.dataset.mode));
  box.querySelectorAll('[data-pair]').forEach(x => x.onclick = () => teamSetPlan('pair', x.dataset.pair.split(',').map(Number)));
  const d = box.querySelector('#tm-dex2'); if (d) d.onclick = openComboDex;
}
async function teamSetPlan(mode, pair) {
  const r = await fetch(teamApi('/battle/plan'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mode, pair})});
  const d = await r.json();
  if (!r.ok) { chatMsg(bEsc(d.error || 'That attack is not ready.'), 'err'); return; }
  battleState = d.battle;
  renderBattleHud();
}

// ---- combined attack effects ----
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

let teamFxSkip = null;
function teamComboFx(arena, b, combo, target, done) {
  const members = combo.members, worn = (TEAM && TEAM.wearing && TEAM.wearing.trail) || null;
  let landed = 0, finished = false;
  const nodes = [];
  const add = (node, ms) => { arena.appendChild(node); nodes.push(node); if (ms) setTimeout(() => node.remove(), ms); return node; };
  const finish = () => { if (finished) return; finished = true; teamFxSkip = null; nodes.forEach(n => n.remove()); done(); };
  const skip = document.createElement('button');
  skip.className = 'tm-skip'; skip.textContent = 'Skip ⏭'; skip.type = 'button'; skip.onclick = e => { e.stopPropagation(); finish(); };
  add(skip);
  teamFxSkip = finish;
  const banner = document.createElement('div');
  banner.className = 'tm-banner'; banner.setAttribute('role', 'status');
  banner.innerHTML = `${combo.types.map(t => TYPE_EMOJI[t]).join(' ')} <b>${teamEsc(combo.name)}</b>${combo.new ? ' <span class="tm-new">New!</span>' : ''}`;
  add(banner);
  const r = arena.getBoundingClientRect();
  const land = () => {
    if (++landed < members.length) return;
    const bloom = document.createElement('div');
    bloom.className = 'tm-bloom'; bloom.innerHTML = bloomSvg(combo);
    bloom.style.left = target.x + 'px'; bloom.style.top = target.y + 'px';
    add(bloom, 900);
    setTimeout(finish, 650);
  };
  members.forEach((i, k) => {
    const img = teamImgOf(i), a = img.getBoundingClientRect();
    const from = {x: a.left - r.left + a.width / 2, y: a.top - r.top + a.height / 2};
    img.parentElement.classList.remove('tm-lunge'); void img.offsetWidth; img.parentElement.classList.add('tm-lunge');
    if (worn) for (let p = 0; p < 5; p++) {   // the equipped trail follows each attacker
      const part = document.createElement('div');
      part.className = 'tm-part'; part.textContent = TRAIL_PARTS[worn.key.split(':')[1]] || '✨';
      part.style.left = from.x + 'px'; part.style.top = from.y + 'px';
      add(part, 1300);
      setTimeout(() => { part.style.transform = `translate(${(target.x - from.x) * (p + 1) / 6}px, ${(target.y - from.y) * (p + 1) / 6 - 14}px)`; part.style.opacity = '1'; }, 30 + p * 70);
    }
    btaFx(arena, b.team[i].type, from, target, true, land);
  });
}
// Reduced motion (or no animation): the attack name, who made it and a still picture. It leaves by itself.
function teamComboStill(b, combo) {
  const log = document.getElementById('tm-battle');
  const names = combo.members.map(i => `${b.team[i].icon} ${teamEsc(b.team[i].name)}`).join(' + ');
  const note = document.createElement('div');
  note.className = 'tm-still'; note.setAttribute('role', 'status');
  note.innerHTML = `${bloomSvg(combo).replace('width="160" height="160"', 'width="64" height="64"')} <div><b>${teamEsc(combo.name)}</b>${combo.new ? ' <span class="tm-new">New!</span>' : ''}<br><small>${names}</small></div>`;
  if (log) log.prepend(note);
  setTimeout(() => note.remove(), 3500);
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
    <div class="tm-hint">${d.found} found. Use a pair or the whole team in a Puzzle Battle to discover more. Seeing a card here never unlocks it.</div>
    <h3>Pair attacks</h3><div class="dx-grid">${d.effects.filter(c => c.kind === 'pair').map(card).join('')}</div>
    <h3>Whole-team attacks</h3><div class="dx-grid">${d.effects.filter(c => c.kind === 'trio').map(card).join('')}</div>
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
