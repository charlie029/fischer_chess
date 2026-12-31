// Attack trail keepsakes (see treasure.py TRAILS). Trails.fx() draws the equipped trail behind the
// player's own partner's attack in the battle arena; Trails.svg() draws the still picture for a swatch.
// btaFx() in index.html calls Trails.fx() when it is given {trail: true}. Reads team.js's TEAM global
// only when called.
const Trails = (() => {
  const LOOK = {comet: '#ff9a3c', petals: '#ff9ec7', bubbles: '#9fdcff', sparks: '#ffd93b', stardust: '#d7c2ff'};
  const EMIT_MS = 420, TOTAL_MS = 1500;
  const rand = (a, b) => a + Math.random() * (b - a);
  const kindOf = key => String(key || '').replace(/^trail:/, '');

  function worn() {
    const team = typeof TEAM !== 'undefined' ? TEAM : null;   // team.js's `let TEAM` is not on window
    const t = team && team.wearing && team.wearing.trail;
    const k = t && kindOf(t.key);
    return LOOK[k] ? k : null;
  }

  function spawn(kind, p) {
    const q = {x: p.x + rand(-3, 3), y: p.y + rand(-3, 3), vx: rand(-.02, .02), vy: rand(-.02, .02), life: 0, max: 700,
               size: rand(6, 10), rot: rand(0, 6.28), vr: 0, seed: rand(0, 6.28)};
    if (kind === 'comet') { q.vx = -.03; q.max = 500; q.size = rand(7, 11); }
    else if (kind === 'petals') { q.vy = rand(.02, .05); q.vr = rand(-.008, .008); q.max = 900; }
    else if (kind === 'bubbles') { q.vy = rand(-.05, -.02); q.max = rand(700, 1000); q.size = rand(4, 9); }
    else if (kind === 'sparks') { const a = rand(0, 6.28); q.vx = Math.cos(a) * .08; q.vy = Math.sin(a) * .08; q.max = 400; q.size = rand(4, 7); }
    else { q.max = 1100; q.size = rand(1.5, 2.8); }
    return q;
  }

  function draw(x, kind, q, f) {
    const col = LOOK[kind];
    x.save(); x.globalAlpha = Math.max(0, 1 - f);
    if (kind === 'comet') {
      const r = q.size * (1 - f * .7), g = x.createRadialGradient(q.x, q.y, 0, q.x, q.y, r);
      g.addColorStop(0, '#fff6d0'); g.addColorStop(.4, col); g.addColorStop(1, 'rgba(255,120,40,0)');
      x.fillStyle = g; x.beginPath(); x.arc(q.x, q.y, r, 0, 7); x.fill();
    } else if (kind === 'petals') {
      x.fillStyle = col; x.translate(q.x, q.y); x.rotate(q.rot); x.beginPath(); x.ellipse(0, 0, q.size * .7, q.size * .35, 0, 0, 7); x.fill();
    } else if (kind === 'bubbles') {
      x.strokeStyle = col; x.lineWidth = 1.5;
      if (f > .85) {     // the pop: a ring that grows and fades
        const g = (f - .85) / .15; x.globalAlpha = 1 - g; x.beginPath(); x.arc(q.x, q.y, q.size * (1 + g), 0, 7); x.stroke();
      } else {
        x.globalAlpha = .9; x.fillStyle = 'rgba(159,220,255,.12)'; x.beginPath(); x.arc(q.x, q.y, q.size, 0, 7); x.fill(); x.stroke();
        x.fillStyle = '#fff'; x.beginPath(); x.arc(q.x - q.size * .35, q.y - q.size * .35, q.size * .22, 0, 7); x.fill();
      }
    } else if (kind === 'sparks') {
      const r = q.size * (1 - f * .5); x.fillStyle = col; x.beginPath();
      for (let i = 0; i < 8; i++) { const a = i * Math.PI / 4, rr = i % 2 ? r * .35 : r; x.lineTo(q.x + Math.cos(a) * rr, q.y + Math.sin(a) * rr); }
      x.closePath(); x.fill();
    } else {
      x.globalAlpha = (1 - f) * (.5 + .5 * Math.sin(q.life / 60 + q.seed));
      x.fillStyle = q.seed > 3.14 ? '#fff' : col; x.beginPath(); x.arc(q.x, q.y, q.size, 0, 7); x.fill();
    }
    x.restore();
  }

  // The trail behind one attack from A to B (arena pixels). Never blocks the attack; removes itself.
  function fx(arena, A, B) {
    const kind = worn();
    if (!kind || !arena || (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches)) return;
    const w = arena.clientWidth, h = arena.clientHeight, d = window.devicePixelRatio || 1;
    const c = document.createElement('canvas');
    c.className = 'bta-fx bta-trail'; c.setAttribute('aria-hidden', 'true');
    c.width = w * d; c.height = h * d; c.style.cssText = `width:${w}px;height:${h}px;z-index:2`;
    arena.appendChild(c);
    const x = c.getContext('2d'); x.setTransform(d, 0, 0, d, 0, 0);
    const K = {x: (A.x + B.x) / 2, y: Math.min(A.y, B.y) - 40};
    const at = t => { const u = 1 - t; return {x: u * u * A.x + 2 * u * t * K.x + t * t * B.x, y: u * u * A.y + 2 * u * t * K.y + t * t * B.y}; };
    const rate = kind === 'stardust' ? 1 / 6 : 1 / 12;
    let parts = [], ms = 0, acc = 0, last = null;
    const step = ts => {
      if (!c.isConnected) return;
      const dt = last == null ? 16 : Math.min(ts - last, 40); last = ts; ms += dt;
      if (ms <= EMIT_MS) { acc += dt * rate; const p = at(ms / EMIT_MS); while (acc >= 1) { acc--; parts.push(spawn(kind, p)); } }
      parts.forEach(q => { q.life += dt; q.x += q.vx * dt + (kind === 'bubbles' ? Math.sin(q.life / 90 + q.seed) * .25 : 0); q.y += q.vy * dt; q.rot += q.vr * dt; });
      parts = parts.filter(q => q.life < q.max);
      x.clearRect(0, 0, w, h);
      parts.forEach(q => draw(x, kind, q, q.life / q.max));
      if (ms < TOTAL_MS) requestAnimationFrame(step); else c.remove();
    };
    requestAnimationFrame(step);
    setTimeout(() => c.remove(), TOTAL_MS + 500);   // a hidden tab pauses frames: clean up anyway
  }

  // A still picture of the trail for a keepsake swatch: an arc of particles ending in a glow.
  function svg(key) {
    const kind = kindOf(key), col = LOOK[kind];
    if (!col) return '';
    let s = 7 + kind.length;
    const rnd = () => { s = (s * 9301 + 49297) % 233280; return s / 233280; };
    const n = kind === 'stardust' ? 34 : 14, at = t => { const u = 1 - t; return {x: u * u * 10 + 2 * u * t * 70 + t * t * 146, y: u * u * 58 + 2 * u * t * 6 + t * t * 24}; };
    let g = '';
    for (let i = 0; i < n; i++) {
      const t = i / n, p = at(t), o = (.25 + t * .7).toFixed(2), z = (.5 + t * .7);
      const px = (p.x + (rnd() - .5) * 8).toFixed(1), py = (p.y + (rnd() - .5) * 8).toFixed(1);
      if (kind === 'comet') g += `<circle cx="${px}" cy="${py}" r="${(z * 6).toFixed(1)}" fill="url(#trg-${kind})" opacity="${o}"/>`;
      else if (kind === 'petals') g += `<ellipse cx="${px}" cy="${(+py + (1 - t) * 8).toFixed(1)}" rx="${(z * 4.5).toFixed(1)}" ry="${(z * 2.2).toFixed(1)}" fill="${col}" opacity="${o}" transform="rotate(${Math.round(rnd() * 180)} ${px} ${py})"/>`;
      else if (kind === 'bubbles') { const r = (z * 4.5).toFixed(1), by = (+py - (1 - t) * 8).toFixed(1);
        g += `<circle cx="${px}" cy="${by}" r="${r}" fill="${col}22" stroke="${col}" stroke-width="1.3" opacity="${o}"/><circle cx="${(px - r * .35).toFixed(1)}" cy="${(by - r * .35).toFixed(1)}" r="${(r * .22).toFixed(1)}" fill="#fff" opacity="${o}"/>`; }
      else if (kind === 'sparks') { const r = z * 4.5, pts = [];
        for (let j = 0; j < 8; j++) { const a = j * Math.PI / 4, rr = j % 2 ? r * .35 : r; pts.push(`${(+px + Math.cos(a) * rr).toFixed(1)},${(+py + Math.sin(a) * rr).toFixed(1)}`); }
        g += `<polygon points="${pts.join(' ')}" fill="${col}" opacity="${o}"/>`; }
      else g += `<circle cx="${px}" cy="${py}" r="${(1 + rnd() * 1.4).toFixed(1)}" fill="${rnd() < .5 ? '#fff' : col}" opacity="${o}"/>`;
    }
    return `<svg class="trail-art" viewBox="0 0 160 70" preserveAspectRatio="xMidYMid slice" aria-hidden="true">` +
      `<defs><radialGradient id="trg-${kind}"><stop offset="0" stop-color="#fff6d0"/><stop offset=".4" stop-color="${col}"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></radialGradient>` +
      `<radialGradient id="trh-${kind}"><stop offset="0" stop-color="#fff"/><stop offset=".4" stop-color="${col}"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></radialGradient></defs>` +
      `<rect width="160" height="70" fill="#1a1d29"/>${g}<circle cx="146" cy="24" r="10" fill="url(#trh-${kind})"/></svg>`;
  }

  return {fx, svg, worn};
})();
window.Trails = Trails;
