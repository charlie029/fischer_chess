// Team attack animations, played in the battle arena itself (not in a pop-up).
// Each teammate fires the move of its own type with btaFx() (water, laser, rocks...). How they fire together
// changes from attack to attack (a volley, all at once, a rain from above, a crossfire, an orbit, a relay), and a
// finisher on the opponent is built from the teammates' types (a wave, snow, rocks, embers, lightning...).
// teamComboFx() is called by playBattleHit() in index.html; it uses btaFx(), teamImgOf() and bloomSvg().
const TEAMFX_ICON = {g: '🍃', f: '🔥', w: '💧', b: '🐛', n: '⭐', p: '🫧', e: '⚡', d: '🪨', c: '🔮', r: '🪨', h: '👻', i: '❄️', k: '💥', x: '🐉'};
const TEAMFX_STYLES = ['volley', 'converge', 'rain', 'crossfire', 'orbit', 'relay'];
const TEAMFX_NAMED = {'Steam Ring': 'converge', 'Ember Cyclone': 'orbit', 'Tidal Grove': 'volley', 'Thunderstorm': 'rain',
                      'Royal Storm': 'relay', 'Supernova': 'converge', 'Plasma Flare': 'crossfire', 'Tsunami': 'volley',
                      'Earthquake': 'rain', 'Avalanche': 'rain', 'Whiteout': 'orbit', 'Dragon Dance': 'orbit'};
const tmxRand = (a, b) => a + Math.random() * (b - a);

function teamFxStyle(combo) {
  // Named attacks always look the same; a plain Team Strike picks a different style each time.
  return combo.style || TEAMFX_NAMED[combo.name] || TEAMFX_STYLES[Math.floor(Math.random() * TEAMFX_STYLES.length)];
}

function teamComboFx(arena, b, combo, B, done) {
  const team = b.team, mem = combo.members, n = mem.length, style = teamFxStyle(combo);
  const r = arena.getBoundingClientRect(), W = r.width, H = r.height;
  const centre = i => { const a = teamImgOf(i).getBoundingClientRect(); return {x: a.left - r.left + a.width / 2, y: a.top - r.top + a.height / 2}; };
  mem.forEach(i => {   // everyone springs forward
    const box = teamImgOf(i).parentElement;
    box.classList.remove('tm-lunge'); void box.offsetWidth; box.classList.add('tm-lunge');
  });
  let landed = 0;
  const land = need => () => { if (++landed < need) return; teamFinisher(arena, B, combo, team, W, H); setTimeout(done, 1000); };
  const fire = (i, from, delay, cb) => setTimeout(() => btaFx(arena, team[i].type, from, B, true, cb, {quiet: true, trail: i === 0}), delay);
  if (style === 'volley') {
    const cb = land(n);
    mem.forEach((i, k) => fire(i, centre(i), 120 + k * 300, cb));
  } else if (style === 'converge') {
    const cb = land(n);
    mem.forEach(i => fire(i, centre(i), 150, cb));
  } else if (style === 'rain') {          // the moves fall on the opponent from above
    const cb = land(n);
    mem.forEach((i, k) => fire(i, {x: B.x + (k - (n - 1) / 2) * 80, y: -20}, 150 + k * 170, cb));
  } else if (style === 'crossfire') {     // from the team, from the far corner and from the top: they cross on the target
    const cb = land(n), from = [null, {x: W * 0.1, y: H + 10}, {x: B.x, y: -20}, {x: W * 0.6, y: H + 10}];
    mem.forEach((i, k) => fire(i, k === 0 ? centre(i) : from[k], 150 + k * 200, cb));
  } else if (style === 'orbit') {         // they circle in from around the opponent
    const cb = land(n), base = tmxRand(0, 360);
    mem.forEach((i, k) => {
      const a = (base + k * 360 / n) * Math.PI / 180;
      fire(i, {x: B.x + Math.cos(a) * 130, y: B.y + Math.sin(a) * 90}, 150 + k * 180, cb);
    });
  } else {                                // relay: the move is handed along the line, the last one strikes
    const cb = land(1);
    const hop = k => {
      if (k >= n - 1) { btaFx(arena, team[mem[k]].type, centre(mem[k]), B, true, cb, {quiet: true, trail: mem[k] === 0}); return; }
      btaFx(arena, team[mem[k]].type, centre(mem[k]), centre(mem[k + 1]), false, () => hop(k + 1), {quiet: true, trail: mem[k] === 0});
    };
    setTimeout(() => hop(0), 150);
  }
}

// ---- the finisher on the opponent: the named shape plus one effect for each type on the team ----
function teamFinisher(arena, B, combo, team, W, H) {
  const live = [];
  const put = (html, x, y, css) => { const d = document.createElement('div'); d.className = 'tmx'; d.style.cssText = `left:${x}px;top:${y}px;${css || ''}`; d.innerHTML = html; arena.appendChild(d); live.push(d); return d; };
  const go = (node, frames, opt) => node.animate(frames, Object.assign({duration: 900, fill: 'both', easing: 'ease-out'}, opt));
  const wash = (color, ms, peak = .5) => { const n = document.createElement('div'); n.className = 'bta-flashall tmx'; n.style.background = color; n.style.opacity = '0';
    arena.appendChild(n); live.push(n); n.animate([{opacity: 0}, {opacity: peak, offset: .3}, {opacity: 0}], {duration: ms}); setTimeout(() => n.remove(), ms + 60); };
  const part = (emoji, size, from, to, delay, rot = 360, dur = 900) => {
    const n = put(`<div style="font-size:${size}px;transform:translate(-50%,-50%)">${emoji}</div>`, from.x, from.y, 'opacity:0');
    go(n, [{transform: 'translate(0,0) rotate(0)', opacity: 0}, {opacity: 1, offset: .2}, {transform: `translate(${to.x - from.x}px,${to.y - from.y}px) rotate(${rot}deg)`, opacity: 0}], {duration: dur, delay});
  };
  const ring = (color, delay = 0, size = 150) => {
    const n = put(`<div style="width:${size}px;height:${size}px;margin:${-size / 2}px 0 0 ${-size / 2}px;border-radius:50%;border:6px solid ${color};box-shadow:0 0 18px ${color}"></div>`, B.x, B.y, 'opacity:0');
    go(n, [{transform: 'scale(.15)', opacity: 1}, {transform: 'scale(1.5)', opacity: 0}], {duration: 700, delay});
  };
  const FINISH = {
    w() { const n = put('<div style="width:130%;height:60px;border-radius:50% 50% 0 0;background:linear-gradient(#bfe3ff,#2a7bd8 60%);box-shadow:0 0 18px #4aa8ff"></div>', -W * .15, H - 52, 'width:' + W + 'px');
          go(n, [{transform: 'translateX(-110%)', opacity: 0}, {opacity: 1, offset: .2}, {transform: 'translateX(115%)', opacity: .9}], {duration: 900});
          for (let i = 0; i < 8; i++) part('💧', 18, {x: B.x, y: B.y}, {x: B.x + tmxRand(-90, 90), y: B.y + tmxRand(-80, 20)}, i * 40, 0); },
    e() { wash('#fff3a0', 500, .4);          // one soft flash, never a strobe
          for (let i = 0; i < 4; i++) part('⚡', 30, {x: B.x + tmxRand(-60, 60), y: 0}, {x: B.x + tmxRand(-40, 40), y: B.y + 20}, i * 90, 0, 450); },
    i() { for (let i = 0; i < 16; i++) part('❄️', tmxRand(14, 26), {x: tmxRand(0, W), y: -10}, {x: tmxRand(0, W), y: H}, i * 45, 200, 1100); wash('#a0e8ff', 700, .35); },
    r() { for (let i = 0; i < 7; i++) part('🪨', tmxRand(22, 34), {x: B.x + tmxRand(-100, 100), y: -20}, {x: B.x + tmxRand(-100, 100), y: B.y + 30}, i * 70, 200, 600); },
    d() { FINISH.r(); },
    f() { for (let i = 0; i < 9; i++) part('🔥', tmxRand(18, 30), {x: B.x + tmxRand(-40, 40), y: B.y + 40}, {x: B.x + tmxRand(-70, 70), y: B.y - tmxRand(60, 140)}, i * 55, 40, 900); wash('#ff7a00', 600, .35); },
    g() { for (let i = 0; i < 10; i++) { const a = i / 10 * Math.PI * 2; part('🍃', 22, {x: B.x + Math.cos(a) * 20, y: B.y + Math.sin(a) * 20}, {x: B.x + Math.cos(a + 1.6) * 110, y: B.y + Math.sin(a + 1.6) * 80}, i * 45, 540, 1000); } },
    c() { ring('#ff7ad9', 0, 110); ring('#c471ed', 120, 170); ring('#ff7ad9', 240, 230); },
    h() { const n = put('<div style="position:absolute;inset:0"></div>', 0, 0, `width:${W}px;height:${H}px;background:radial-gradient(circle at ${B.x}px ${B.y}px,#0000 0,#1a0a2e 80%)`);
          go(n, [{opacity: 0}, {opacity: .85, offset: .4}, {opacity: 0}], {duration: 900}); for (let i = 0; i < 3; i++) part('👻', 28, {x: B.x + (i - 1) * 40, y: B.y + 30}, {x: B.x + (i - 1) * 60, y: B.y - 110}, i * 120, 20, 1000); },
    p() { for (let i = 0; i < 9; i++) part('🫧', tmxRand(14, 28), {x: B.x + tmxRand(-50, 50), y: B.y + 50}, {x: B.x + tmxRand(-70, 70), y: B.y - tmxRand(60, 130)}, i * 60, 0, 1000); wash('#8e24aa', 700, .3); },
    b() { for (let i = 0; i < 12; i++) { const a = tmxRand(0, 6.28); part('🐛', 16, {x: B.x + Math.cos(a) * 110, y: B.y + Math.sin(a) * 80}, {x: B.x, y: B.y}, i * 50, 0, 600); } },
    k() { for (let i = 0; i < 5; i++) part('💥', tmxRand(28, 44), {x: B.x, y: B.y}, {x: B.x + tmxRand(-70, 70), y: B.y + tmxRand(-60, 60)}, i * 80, 90, 500); },
    x() { ring('#5b8cff', 0, 130); ring('#ffd93b', 150, 200); part('🐉', 44, {x: B.x - 80, y: B.y + 40}, {x: B.x + 60, y: B.y - 40}, 0, 0, 900); },
    n() { for (let i = 0; i < 8; i++) { const a = i / 8 * Math.PI * 2; part('⭐', 26, {x: B.x, y: B.y}, {x: B.x + Math.cos(a) * 120, y: B.y + Math.sin(a) * 90}, i * 25, 360, 800); } },
  };
  // the picture of the attack itself, then each type's effect in turn
  const bloom = put(bloomSvg(combo), B.x, B.y, 'width:170px;height:170px;margin:-85px 0 0 -85px;opacity:0');
  go(bloom, [{transform: 'scale(.15) rotate(-40deg)', opacity: 0}, {opacity: 1, offset: .35}, {transform: 'scale(1.3) rotate(15deg)', opacity: 0}], {duration: 1000});
  ring(TYPE_COLORS[team[combo.members[0]].type] || '#fff', 0, 160);
  [...new Set(combo.members.map(i => team[i].type))].forEach((t, k) => setTimeout(() => (FINISH[t] || FINISH.n)(), 80 + k * 140));
  arena.classList.remove('bta-shake'); void arena.offsetWidth; arena.classList.add('bta-shake');
  setTimeout(() => live.forEach(n => n.remove()), 2200);
}

// With reduced motion there is nothing to play: the attack's name and a still picture, in the battle panel.
function teamComboStill(b, combo) {
  const box = document.getElementById('tm-battle');
  if (!box) return;
  const old = box.querySelector('.tm-still'); if (old) old.remove();
  const note = document.createElement('div');
  note.className = 'tm-still'; note.setAttribute('role', 'status');
  note.innerHTML = `<span class="tm-still-pic">${bloomSvg(combo)}</span><div><b>${teamEsc(combo.name)}</b>${combo.new ? ' <span class="tm-new">New!</span>' : ''}<br><small>${combo.members.map(i => teamEsc(b.team[i].name)).join(' + ')}</small></div>`;
  box.prepend(note);
  setTimeout(() => note.remove(), 4000);
}
