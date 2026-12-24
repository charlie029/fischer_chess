// Animated city skylines for the daily-treasure city backgrounds (see treasure.py catalog: keys bg:<stop>).
// Flat shapes with a dark outline, like the World Tour map and the pixel Pokémon on it. Everything moves a
// little (clouds, water, lights, birds, smoke) and stands still with reduced motion (skyline.css).
// Skyline.svg('seattle') returns an <svg> string, 800x240, that fills its box.
(() => {
  const OUT = '#2b2b6b';
  let N = 0;
  const f = n => Math.round(n * 10) / 10;
  const seeded = seed => { let s = seed * 9301 + 49297; return () => ((s = (s * 9301 + 49297) % 233280) / 233280); };

  // ---- shapes ----
  const sky = (id, top, bot) => `<defs><linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${top}"/><stop offset="1" stop-color="${bot}"/></linearGradient></defs><rect width="800" height="240" fill="url(#${id})"/>`;
  const sun = (x, y, r, fill = '#fff3b0', glow = '#ffe07a') => `<g class="sk-sun"><circle cx="${x}" cy="${y}" r="${r * 1.7}" fill="${glow}" opacity=".35"/><circle cx="${x}" cy="${y}" r="${r}" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/></g>`;
  const moon = (x, y, r) => `<g class="sk-sun"><circle cx="${x}" cy="${y}" r="${r}" fill="#fffbe0" stroke="${OUT}" stroke-width="1.5"/><circle cx="${x + r * .45}" cy="${y - r * .2}" r="${r * .8}" fill="#2a2f6b" opacity=".0"/></g>`;
  const cloud = (y, s, dur, delay, fill = '#fff') => `<g transform="translate(0 ${y}) scale(${s})"><g class="sk-cloud" style="animation-duration:${dur}s;animation-delay:-${delay}s"><ellipse cx="0" cy="12" rx="46" ry="12" fill="${fill}" opacity=".95"/><circle cx="-14" cy="6" r="14" fill="${fill}" opacity=".95"/><circle cx="12" cy="2" r="17" fill="${fill}" opacity=".95"/></g></g>`;
  const stars = (n, seed = 3) => { const r = seeded(seed); return Array.from({length: n}, (_, i) => `<circle class="sk-tw${i % 3}" cx="${f(r() * 800)}" cy="${f(r() * 110)}" r="${f(1 + r() * 1.2)}" fill="#fff"/>`).join(''); };
  const bird = (x, y, s = 1, d = 0) => `<g transform="translate(${x} ${y}) scale(${s})"><g class="sk-bird" style="animation-delay:-${d}s"><path d="M-8 0 Q-4 -6 0 0 Q4 -6 8 0" fill="none" stroke="${OUT}" stroke-width="1.6" stroke-linecap="round"/></g></g>`;
  const hill = (x, w, h, fill, base = 200) => `<path d="M${x} ${base} Q${x + w / 2} ${base - h * 1.35} ${x + w} ${base} Z" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/>`;
  const mount = (x, w, h, fill, cap, base = 200) => {
    const m = x + w / 2, capH = h * .32, cw = (w / 2) * .32;
    return `<path d="M${x} ${base} L${m} ${base - h} L${x + w} ${base} Z" fill="${fill}" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/>` +
      (cap ? `<path d="M${m - cw} ${base - h + capH} L${m} ${base - h} L${m + cw} ${base - h + capH} L${m + cw * .4} ${base - h + capH * .8} L${m} ${base - h + capH * 1.05} L${m - cw * .4} ${base - h + capH * .8} Z" fill="${cap}" stroke="${OUT}" stroke-width="1"/>` : '');
  };
  const wins = (x, y, w, h, seed, lit = '#ffe58a', cols = 0, rows = 0) => {
    cols = cols || Math.max(1, Math.floor((w - 6) / 9)); rows = rows || Math.max(1, Math.floor((h - 8) / 11));
    const r = seeded(seed + x); let o = '';
    for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) {
      const v = r(); if (v < .32) continue;
      o += `<rect class="sk-w${Math.floor(v * 9) % 3}" x="${f(x + 4 + i * ((w - 8) / cols))}" y="${f(y + 6 + j * ((h - 10) / rows))}" width="4" height="5" fill="${lit}"/>`;
    }
    return o;
  };
  const bld = (x, w, h, fill, o = {}) => {
    const base = o.base == null ? 200 : o.base, top = base - h;
    let s = `<rect x="${x}" y="${top}" width="${w}" height="${h}" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/>`;
    if (o.roof === 'peak') s += `<path d="M${x - 2} ${top} L${x + w / 2} ${top - w * .35} L${x + w + 2} ${top} Z" fill="${o.roofFill || '#c0583a'}" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/>`;
    if (o.roof === 'step') s += `<rect x="${x + w * .2}" y="${top - 8}" width="${w * .6}" height="8" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/>`;
    if (o.ant) s += `<line x1="${x + w / 2}" y1="${top}" x2="${x + w / 2}" y2="${top - o.ant}" stroke="${OUT}" stroke-width="2"/><circle class="sk-beacon" cx="${x + w / 2}" cy="${top - o.ant}" r="2.5" fill="#ff4d4d"/>`;
    if (o.win !== false) s += wins(x, top, w, h, o.seed || 1, o.lit);
    return s;
  };
  const tree = (x, y, s = 1, fill = '#3f9a4a') => `<g transform="translate(${x} ${y}) scale(${s})"><rect x="-2" y="-12" width="4" height="12" fill="#7a4a2a" stroke="${OUT}" stroke-width="1"/><circle cx="0" cy="-20" r="11" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/></g>`;
  const pine = (x, y, s = 1) => `<g transform="translate(${x} ${y}) scale(${s})"><rect x="-2" y="-8" width="4" height="8" fill="#6a4426"/><path d="M0 -44 L-12 -10 L12 -10 Z" fill="#2f7d4a" stroke="${OUT}" stroke-width="1.3" stroke-linejoin="round"/><path d="M0 -52 L-9 -26 L9 -26 Z" fill="#3c9456" stroke="${OUT}" stroke-width="1.2" stroke-linejoin="round"/></g>`;
  const cypress = (x, y, s = 1) => `<g transform="translate(${x} ${y}) scale(${s})"><ellipse cx="0" cy="-26" rx="6" ry="26" fill="#2f6d3c" stroke="${OUT}" stroke-width="1.3"/></g>`;
  const palm = (x, y, s = 1, d = 0) => `<g transform="translate(${x} ${y}) scale(${s})"><path d="M0 0 Q4 -24 -2 -48" fill="none" stroke="#8a5a30" stroke-width="5" stroke-linecap="round"/><g class="sk-sway" style="animation-delay:-${d}s" transform-origin="-2 -48">` +
    [-70, -35, 0, 35, 70].map(a => `<path d="M-2 -48 Q${f(24 * Math.sin(a * Math.PI / 180) * 1.2)} ${f(-60 - 10 * Math.cos(a * Math.PI / 180))} ${f(36 * Math.sin(a * Math.PI / 180))} ${f(-44 + 16 * (1 - Math.cos(a * Math.PI / 180)))}" fill="none" stroke="#2e9a4e" stroke-width="5" stroke-linecap="round"/>`).join('') + `</g></g>`;
  const water = (y, fill, wave = '#ffffff') => `<rect x="0" y="${y}" width="800" height="${240 - y}" fill="${fill}"/><g class="sk-wave"><path d="M-60 ${y + 10} q15 -8 30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0" fill="none" stroke="${wave}" stroke-width="2" opacity=".6"/><path d="M-90 ${y + 26} q15 -8 30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0 t30 0" fill="none" stroke="${wave}" stroke-width="2" opacity=".4"/></g>`;
  const land = (y, fill) => `<rect x="0" y="${y}" width="800" height="${240 - y}" fill="${fill}" stroke="${OUT}" stroke-width="1.5"/>`;
  const sailboat = (x, y, s, dur, delay, hull = '#fff', sail = '#ffffff') => `<g transform="translate(0 ${y})"><g class="sk-sail" style="animation-duration:${dur}s;animation-delay:-${delay}s"><g transform="translate(${x} 0) scale(${s})"><path d="M-14 0 L14 0 L9 7 L-9 7 Z" fill="${hull}" stroke="${OUT}" stroke-width="1.3"/><path d="M0 -3 L0 -26 L12 -4 Z" fill="${sail}" stroke="${OUT}" stroke-width="1.2" stroke-linejoin="round"/><path d="M-1 -3 L-1 -20 L-10 -4 Z" fill="${sail}" stroke="${OUT}" stroke-width="1.2" stroke-linejoin="round"/></g></g></g>`;
  const smoke = (x, y, n = 3) => Array.from({length: n}, (_, i) => `<circle class="sk-smoke" cx="${x}" cy="${y}" r="${5 + i}" fill="#fff" opacity=".7" style="animation-delay:-${i * 1.3}s"/>`).join('');
  const flag = (x, y, fill) => `<line x1="${x}" y1="${y}" x2="${x}" y2="${y - 20}" stroke="${OUT}" stroke-width="2"/><path class="sk-flag" d="M${x} ${y - 20} l14 4 l-14 5 z" fill="${fill}" stroke="${OUT}" stroke-width="1"/>`;
  const roofs = (x, w, h, wall, roof, seed) => `<rect x="${x}" y="${200 - h}" width="${w}" height="${h}" fill="${wall}" stroke="${OUT}" stroke-width="1.5"/><path d="M${x - 3} ${200 - h} L${x + w / 2} ${200 - h - w * .4} L${x + w + 3} ${200 - h} Z" fill="${roof}" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/>${wins(x, 200 - h, w, h, seed, '#fff2a8')}`;

  // ---- the scenes (x runs 0..800, the ground is y = 200) ----
  const scenes = {
    seattle: () => sky('a', '#8fd0ff', '#ffd9b0') + sun(640, 120, 26, '#fff1b8', '#ffd68a') + cloud(40, 1, 70, 10) + cloud(80, .8, 95, 55) + cloud(30, .7, 85, 30) +
      mount(20, 360, 150, '#93b6e6', '#ffffff') + mount(300, 220, 90, '#a8c4ee', '#ffffff') + hill(-40, 420, 40, '#5fae6a') + hill(380, 460, 36, '#6fba72') +
      bld(300, 34, 60, '#6b7fc0', {seed: 2}) + bld(338, 28, 82, '#5a6db2', {seed: 3}) + bld(370, 46, 112, '#37457f', {seed: 4, ant: 10}) + bld(420, 30, 70, '#6f86c9', {seed: 5}) + bld(454, 36, 92, '#4b5fa8', {seed: 6}) + bld(630, 40, 66, '#6b7fc0', {seed: 7}) + bld(676, 30, 88, '#4b5fa8', {seed: 8}) +
      // the Space Needle
      `<g><path d="M520 200 Q526 150 536 128 L544 128 Q554 150 560 200 Z" fill="#f4f1e6" stroke="${OUT}" stroke-width="1.5"/><path d="M536 128 Q540 120 544 128" fill="#f4f1e6" stroke="${OUT}" stroke-width="1.5"/><rect x="538" y="60" width="4" height="70" fill="#f4f1e6" stroke="${OUT}" stroke-width="1.3"/><ellipse cx="540" cy="58" rx="34" ry="8" fill="#e8e1cf" stroke="${OUT}" stroke-width="1.5"/><path d="M508 58 Q540 40 572 58 Q540 66 508 58 Z" fill="#d85a4a" stroke="${OUT}" stroke-width="1.5"/><path d="M536 40 L540 22 L544 40 Z" fill="#f4f1e6" stroke="${OUT}" stroke-width="1.3"/><circle class="sk-beacon" cx="540" cy="21" r="3" fill="#ff4d4d"/>${wins(514, 50, 52, 8, 9, '#fff6c0', 6, 1)}</g>` +
      land(196, '#4d9a5c') + water(200, '#4fb3d9') + sailboat(200, 214, 1.5, 38, 6, '#fff', '#fff') +
      `<g transform="translate(0 205)"><g class="sk-sail" style="animation-duration:52s;animation-delay:-30s"><g transform="translate(300 0)"><rect x="-30" y="-4" width="60" height="12" rx="3" fill="#f6f6f6" stroke="${OUT}" stroke-width="1.5"/><rect x="-18" y="-14" width="36" height="11" fill="#2f9a6a" stroke="${OUT}" stroke-width="1.5"/><rect x="-14" y="-11" width="6" height="5" fill="#cfeaff"/><rect x="-4" y="-11" width="6" height="5" fill="#cfeaff"/><rect x="6" y="-11" width="6" height="5" fill="#cfeaff"/></g></g></g>` +
      bird(160, 50, 1.2, 0) + bird(190, 62, 1, 1.2) + bird(430, 40, 1.1, .6),

    fischer: () => sky('a', '#ff9f6b', '#ffe3a0') + sun(150, 150, 34, '#fff0b0', '#ffc860') + cloud(40, 1, 80, 20, '#ffe9d0') + cloud(78, .8, 110, 70, '#ffe9d0') +
      bld(60, 44, 70, '#6d5aa8', {seed: 1}) + bld(110, 38, 96, '#5a4a96', {seed: 2}) + bld(150, 40, 82, '#7a68b8', {seed: 3}) + bld(436, 40, 78, '#6d5aa8', {seed: 4}) + bld(480, 36, 100, '#5a4a96', {seed: 5}) + bld(560, 44, 74, '#7a68b8', {seed: 6}) + bld(612, 40, 92, '#6d5aa8', {seed: 7}) +
      // Willis Tower: stepped tubes with two antennas
      bld(300, 24, 150, '#2f2f5a', {seed: 8, lit: '#ffd35a'}) + bld(326, 24, 118, '#363665', {seed: 9, lit: '#ffd35a'}) + bld(352, 24, 170, '#2a2a52', {seed: 10, lit: '#ffd35a', ant: 28}) + bld(378, 24, 98, '#363665', {seed: 11, lit: '#ffd35a'}) + bld(404, 24, 138, '#2f2f5a', {seed: 12, lit: '#ffd35a', ant: 24}) +
      bld(690, 34, 84, '#5a4a96', {seed: 13}) + bld(728, 40, 62, '#7a68b8', {seed: 14}) +
      land(196, '#7d6aa0') + water(204, '#4a8fd0', '#ffe9b0') + sailboat(120, 218, 1.4, 44, 3, '#fff', '#ffe9b0') + sailboat(520, 224, 1.1, 60, 25, '#fff', '#ffffff') +
      // the elevated train
      `<rect x="0" y="186" width="800" height="5" fill="#4a3f6a" stroke="${OUT}" stroke-width="1"/><g transform="translate(0 168)"><g class="sk-drive" style="animation-duration:14s"><rect x="0" y="0" width="90" height="16" rx="3" fill="#d8503c" stroke="${OUT}" stroke-width="1.5"/>${[8, 26, 44, 62].map(x => `<rect x="${x}" y="4" width="12" height="7" fill="#ffe9a0"/>`).join('')}</g></g>` + bird(240, 48, 1.1, .3) + bird(270, 40, 1, 1),

    capablanca: () => sky('a', '#4fb7ff', '#bfeaff') + sun(690, 54, 24, '#fff6c0', '#ffe27a') + cloud(40, 1, 75, 18) + cloud(70, .9, 100, 60) +
      // El Capitolio
      `<g><rect x="250" y="148" width="300" height="52" fill="#f3eee0" stroke="${OUT}" stroke-width="1.5"/>${Array.from({length: 11}, (_, i) => `<rect x="${262 + i * 26}" y="152" width="8" height="44" fill="#fffaf0" stroke="${OUT}" stroke-width="1"/>`).join('')}<path d="M240 148 L400 128 L560 148 Z" fill="#e6dfca" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="350" y="106" width="100" height="26" fill="#f3eee0" stroke="${OUT}" stroke-width="1.5"/><path d="M356 106 Q400 36 444 106 Z" fill="#cfe3f3" stroke="${OUT}" stroke-width="1.5"/><path d="M400 70 L400 52" stroke="${OUT}" stroke-width="2"/><circle class="sk-beacon" cx="400" cy="50" r="3" fill="#ffd35a"/>${[372, 392, 412, 432].map(x => `<rect x="${x - 6}" y="110" width="6" height="18" fill="#fffaf0" stroke="${OUT}" stroke-width="1"/>`).join('')}</g>` +
      palm(200, 200, 1.5, 0) + palm(130, 200, 1.2, 1.5) + palm(600, 200, 1.5, .8) + palm(670, 200, 1.1, 2.2) + land(196, '#c9b48a') + `<rect x="0" y="206" width="800" height="34" fill="#8b8f9a" stroke="${OUT}" stroke-width="1.5"/>` +
      `<g transform="translate(0 214)"><g class="sk-drive" style="animation-duration:11s"><path d="M0 14 L0 6 Q4 -6 18 -6 L40 -6 Q52 -6 56 6 L60 14 Z" fill="#ff6fa0" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="18" y="-3" width="22" height="7" fill="#cfeaff" stroke="${OUT}" stroke-width="1"/><circle cx="14" cy="14" r="6" fill="#222" stroke="${OUT}"/><circle cx="46" cy="14" r="6" fill="#222" stroke="${OUT}"/></g></g>` +
      `<g transform="translate(0 222)"><g class="sk-drive" style="animation-duration:17s;animation-delay:-8s"><path d="M0 12 L0 5 Q4 -5 16 -5 L36 -5 Q46 -5 50 5 L54 12 Z" fill="#33c7b8" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="16" y="-2" width="18" height="6" fill="#cfeaff" stroke="${OUT}" stroke-width="1"/><circle cx="12" cy="12" r="5" fill="#222"/><circle cx="42" cy="12" r="5" fill="#222"/></g></g>` + bird(500, 40, 1.1, 0) + bird(530, 52, 1, 1.4),

    tal: () => sky('a', '#8aa4cf', '#e6eef8') + cloud(36, 1.1, 90, 10, '#f4f7fb') + cloud(74, .9, 120, 60, '#f4f7fb') +
      // Riga: pastel guild houses with stepped gables, and St Peter's green spire
      [[40, 64, 78, '#ffd6a0'], [110, 54, 96, '#f6a8a0'], [170, 62, 70, '#b5e0c8'], [236, 56, 88, '#f6e08a'], [560, 60, 80, '#e8b0d0'], [626, 56, 98, '#a8d0f0'], [688, 64, 72, '#ffd6a0'], [756, 54, 84, '#b5e0c8']].map(([x, w, h, c], i) =>
        `<rect x="${x}" y="${200 - h}" width="${w}" height="${h}" fill="${c}" stroke="${OUT}" stroke-width="1.5"/><path d="M${x} ${200 - h} L${x + w * .2} ${200 - h - 10} L${x + w * .2} ${200 - h - 10} L${x + w * .4} ${200 - h - 20} L${x + w * .6} ${200 - h - 10} L${x + w * .8} ${200 - h - 20} L${x + w} ${200 - h} Z" fill="#b85a4a" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/>${wins(x, 200 - h, w, h, i + 20, '#fff6b0')}`).join('') +
      `<g><rect x="360" y="110" width="80" height="90" fill="#e4c9a0" stroke="${OUT}" stroke-width="1.5"/><rect x="380" y="88" width="40" height="30" fill="#e4c9a0" stroke="${OUT}" stroke-width="1.5"/><path d="M376 88 L400 20 L424 88 Z" fill="#4fae96" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><path d="M400 20 L400 6" stroke="${OUT}" stroke-width="2"/><path d="M392 90 L400 52 L408 90 Z" fill="#3a9680"/><path d="M360 110 L400 90 L440 110 Z" fill="#b85a4a" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="388" y="150" width="24" height="50" rx="12" fill="#6d5a3a" stroke="${OUT}" stroke-width="1.3"/><rect x="368" y="124" width="10" height="20" rx="5" fill="#8fb0d8"/><rect x="422" y="124" width="10" height="20" rx="5" fill="#8fb0d8"/></g>` +
      land(196, '#9aa7c4') + water(206, '#6f95c8', '#ffffff') +
      Array.from({length: 26}, (_, i) => `<circle class="sk-snow" cx="${(i * 31) % 800}" cy="${(i * 17) % 40}" r="${1.5 + (i % 3) * .7}" fill="#fff" style="animation-delay:-${(i * 0.7).toFixed(1)}s;animation-duration:${6 + i % 5}s"/>`).join('') + smoke(130, 118, 3) + smoke(660, 108, 3),

    anand: () => sky('a', '#ff8a5c', '#ffe08a') + sun(120, 150, 36, '#fff2a8', '#ffb35c') + cloud(40, 1, 80, 14, '#ffe3c8') + cloud(76, .8, 110, 66, '#ffe3c8') +
      // a gopuram: stepped, tapering tower with bright tiers
      (() => { let t = '<g>'; const cols = ['#d8503c', '#f2b83d', '#3aa6c8', '#d8503c', '#f2b83d', '#8f5bd0', '#d8503c']; let y = 200; let w = 170; cols.forEach((c, i) => { const h = 20; t += `<rect x="${400 - w / 2}" y="${y - h}" width="${w}" height="${h}" fill="${c}" stroke="${OUT}" stroke-width="1.4"/>${Array.from({length: Math.floor(w / 14)}, (_, k) => `<circle cx="${400 - w / 2 + 8 + k * 14}" cy="${y - h / 2}" r="3" fill="#fff6d0" stroke="${OUT}" stroke-width=".8"/>`).join('')}`; y -= h; w -= 18; }); t += `<path d="M${400 - w / 2} ${y} L400 ${y - 26} L${400 + w / 2} ${y} Z" fill="#f2b83d" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><circle cx="400" cy="${y - 30}" r="4" fill="#ffd35a" stroke="${OUT}"/>`; return t + '<rect x="384" y="170" width="32" height="30" rx="14" fill="#2b2b6b"/></g>'; })() +
      palm(150, 200, 1.5, 0) + palm(240, 200, 1.2, 1) + palm(620, 200, 1.4, .5) + palm(700, 200, 1.7, 2) + land(198, '#f2d9a0') + water(214, '#3aa6c8', '#ffffff') +
      [[560, 60, '#e8503c'], [600, 44, '#3aa6c8'], [650, 70, '#f2b83d']].map(([x, y, c], i) => `<g class="sk-kite" style="animation-delay:-${i * 1.4}s"><path d="M${x} ${y - 10} l9 10 l-9 12 l-9 -12 z" fill="${c}" stroke="${OUT}" stroke-width="1.2"/><path d="M${x} ${y + 12} q-6 22 4 40" fill="none" stroke="${OUT}" stroke-width="1"/></g>`).join('') + bird(300, 50, 1, .5),

    hou: () => sky('a', '#b8d8e8', '#f2f6e0') + sun(660, 70, 24, '#fffbe0', '#ffffff') + cloud(36, 1, 90, 12, '#ffffff') + cloud(70, .9, 120, 70, '#ffffff') +
      mount(60, 260, 120, '#a9c8c0', null) + mount(300, 260, 100, '#bcd6cc', null) + mount(540, 260, 130, '#a9c8c0', null) + hill(-40, 360, 34, '#86b86a') + hill(420, 440, 30, '#92c474') +
      // a pagoda
      (() => { let t = ''; let y = 200, w = 76; for (let i = 0; i < 5; i++) { const h = 22; t += `<rect x="${400 - w / 2 + 8}" y="${y - h}" width="${w - 16}" height="${h}" fill="#e8d0a0" stroke="${OUT}" stroke-width="1.3"/><rect x="${400 - 5}" y="${y - h + 5}" width="10" height="14" fill="#8a4a30"/><path d="M${400 - w / 2 - 10} ${y - h} Q${400} ${y - h - 8} ${400 + w / 2 + 10} ${y - h} L${400 + w / 2 + 2} ${y - h + 7} L${400 - w / 2 - 2} ${y - h + 7} Z" fill="#c8503a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/>`; y -= h + 4; w -= 9; } return t + `<path d="M400 ${y} L400 ${y - 22}" stroke="${OUT}" stroke-width="2.5"/><circle cx="400" cy="${y - 24}" r="3.5" fill="#ffd35a" stroke="${OUT}"/>`; })() +
      // rice terraces and a river
      land(196, '#7dbb5e') + [0, 1, 2].map(i => `<path d="M0 ${208 + i * 11} Q200 ${200 + i * 11} 400 ${208 + i * 11} T800 ${208 + i * 11}" fill="none" stroke="#5a9a44" stroke-width="2"/>`).join('') + water(224, '#7fc4d8', '#ffffff') +
      [[130, 0], [270, 2], [600, 1], [700, 3]].map(([x, d]) => `<g transform="translate(${x} 150)"><g class="sk-sway" style="animation-delay:-${d}s" transform-origin="0 0"><line x1="0" y1="0" x2="0" y2="8" stroke="${OUT}" stroke-width="1.5"/><ellipse cx="0" cy="18" rx="9" ry="12" fill="#e03a3a" stroke="${OUT}" stroke-width="1.4"/><rect x="-5" y="28" width="10" height="3" fill="#ffd35a"/></g></g>`).join('') + sailboat(480, 232, 1.1, 50, 8, '#c8a070', '#e8d0a0') + bird(180, 48, 1, .4),

    cleopatra: () => sky('a', '#ff9a6a', '#ffe9a8') + sun(640, 130, 34, '#fff0b0', '#ffb860') + cloud(40, 1, 90, 20, '#ffd9c0') + cloud(84, .8, 120, 70, '#ffd9c0') +
      // dunes
      hill(-60, 360, 30, '#f2d08a') + hill(280, 420, 24, '#ecc67a') + hill(560, 340, 28, '#f2d08a') +
      // the Pharos lighthouse: three tiers and a fire
      `<g><path d="M360 200 L372 130 L428 130 L440 200 Z" fill="#e8dcc0" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><path d="M374 130 L382 86 L418 86 L426 130 Z" fill="#efe4c8" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="384" y="58" width="32" height="30" fill="#f6ecd2" stroke="${OUT}" stroke-width="1.5"/><path d="M380 58 L400 44 L420 58 Z" fill="#d8b070" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><g class="sk-fire"><path d="M400 20 Q412 34 404 44 Q400 38 396 44 Q388 34 400 20 Z" fill="#ff8a2a" stroke="${OUT}" stroke-width="1.2"/><path d="M400 30 Q406 38 402 44 Q398 40 398 44 Q394 38 400 30 Z" fill="#ffe07a"/></g>${[160, 108, 70].map((y, i) => `<rect x="${394 - i * 2}" y="${y}" width="${12 + i * 4}" height="9" rx="4" fill="#8a6a4a"/>`).join('')}</g>` +
      land(200, '#f2d08a') + water(206, '#3aa6c8', '#ffffff') + `<path d="M0 206 Q200 198 400 206 T800 206 L800 200 L0 200 Z" fill="#f2d08a" stroke="${OUT}" stroke-width="1.5"/>` +
      `<g transform="translate(0 214)"><g class="sk-sail" style="animation-duration:46s"><g transform="translate(180 0)"><path d="M-26 0 L26 0 Q22 12 -22 12 Z" fill="#8a4a30" stroke="${OUT}" stroke-width="1.5"/><rect x="-1" y="-34" width="2" height="34" fill="${OUT}"/><path d="M0 -32 L22 -8 L0 -8 Z" fill="#f6ecd2" stroke="${OUT}" stroke-width="1.3"/><path d="M-1 -30 L-18 -8 L-1 -8 Z" fill="#d8503c" stroke="${OUT}" stroke-width="1.3"/></g></g></g>` + bird(560, 50, 1.1, 0) + bird(590, 60, 1, 1),

    mandela: () => sky('a', '#6fc8f0', '#ffeab0') + sun(150, 70, 30, '#fff3b0', '#ffe27a') + cloud(40, 1, 80, 18) + cloud(84, .8, 110, 60) +
      hill(-80, 460, 70, '#7fbf5a') + hill(300, 560, 90, '#8cc860') + hill(120, 400, 40, '#6aae4e') +
      // rondavels: round huts with thatched cones
      [[170, 1.1], [320, 1], [520, 1.3], [660, 1]].map(([x, s], i) => `<g transform="translate(${x} 200) scale(${s})"><rect x="-26" y="-34" width="52" height="34" rx="3" fill="${i % 2 ? '#e8c890' : '#f0d8a8'}" stroke="${OUT}" stroke-width="1.5"/><path d="M-34 -34 L0 -64 L34 -34 Z" fill="#c8a050" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><path d="M-14 -34 L-8 -52 M0 -34 L0 -58 M14 -34 L8 -52" stroke="#a88030" stroke-width="1.3"/><rect x="-7" y="-22" width="14" height="22" rx="7" fill="#6d4a2a"/><rect x="-24" y="-26" width="8" height="8" fill="#8fb0d8"/></g>`).join('') + smoke(320, 140, 3) + smoke(660, 134, 3) +
      // a flat-topped acacia
      `<g transform="translate(450 200)"><path d="M0 0 Q-2 -30 -6 -50 M0 -30 Q10 -40 18 -52" fill="none" stroke="#6a4426" stroke-width="5" stroke-linecap="round"/><ellipse cx="0" cy="-58" rx="40" ry="11" fill="#3f8a46" stroke="${OUT}" stroke-width="1.5"/></g>` + land(200, '#5f9a44') + `<path d="M0 222 Q200 210 400 224 T800 216" fill="none" stroke="#8fd0e8" stroke-width="10" stroke-linecap="round"/>` + bird(560, 50, 1.2, 0) + bird(590, 38, 1, 1) + bird(620, 56, 1, .5),

    ramanujan: () => sky('a', '#ffb070', '#fff0b8') + sun(660, 120, 30, '#fff3b0', '#ffc860') + cloud(40, 1, 90, 16, '#ffe9d0') + cloud(82, .8, 120, 66, '#ffe9d0') +
      hill(-60, 400, 36, '#8cc860') + hill(380, 480, 40, '#7fbf5a') +
      // a small temple with a gopuram, and a river with palms
      `<g><rect x="300" y="154" width="200" height="46" fill="#f2e0b8" stroke="${OUT}" stroke-width="1.5"/>${Array.from({length: 7}, (_, i) => `<rect x="${310 + i * 27}" y="162" width="12" height="38" rx="6" fill="#d8b070" stroke="${OUT}" stroke-width="1"/>`).join('')}${(() => { let t = '', y = 154, w = 110; ['#d8503c', '#f2b83d', '#3aa6c8', '#d8503c'].forEach(c => { t += `<rect x="${400 - w / 2}" y="${y - 18}" width="${w}" height="18" fill="${c}" stroke="${OUT}" stroke-width="1.4"/>${Array.from({length: Math.floor(w / 13)}, (_, k) => `<circle cx="${400 - w / 2 + 7 + k * 13}" cy="${y - 9}" r="2.6" fill="#fff6d0" stroke="${OUT}" stroke-width=".7"/>`).join('')}`; y -= 18; w -= 18; }); return t + `<path d="M${400 - w / 2} ${y} L400 ${y - 22} L${400 + w / 2} ${y} Z" fill="#f2b83d" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/>`; })()}</g>` +
      palm(120, 200, 1.6, 0) + palm(200, 200, 1.2, 1.4) + palm(600, 200, 1.5, .6) + palm(690, 200, 1.8, 2) + land(200, '#e8c878') + water(212, '#5ab8d0', '#ffffff') +
      [[260, 70], [300, 82], [520, 60]].map(([x, y], i) => `<g transform="translate(${x} ${y})"><g class="sk-bird" style="animation-delay:-${i * .5}s"><path d="M-9 0 Q-4 -7 0 0 Q4 -7 9 0" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"/></g></g>`).join(''),

    hokusai: () => sky('a', '#f6e2d2', '#fff6ea') + `<circle class="sk-sun" cx="620" cy="70" r="30" fill="#d8403a" stroke="${OUT}" stroke-width="1.5"/>` + cloud(50, 1, 100, 20, '#ffffff') + cloud(90, .8, 130, 80, '#ffffff') +
      // Mount Fuji with a snowy cap
      mount(120, 560, 150, '#7aa0d4', '#ffffff') + hill(-60, 420, 36, '#8ab868') + hill(400, 480, 30, '#7aae60') +
      // a castle keep with curved tile roofs
      `<g>${[[330, 140, 70], [346, 104, 56], [360, 74, 42]].map(([x, y, w], i) => `<rect x="${x + 5}" y="${y}" width="${w - 10}" height="${i === 0 ? 60 : 30}" fill="#fffaf0" stroke="${OUT}" stroke-width="1.4"/><path d="M${x - 12} ${y + 2} Q${x + w / 2} ${y - 12} ${x + w + 12} ${y + 2} L${x + w + 4} ${y + 10} L${x - 4} ${y + 10} Z" fill="#3a4a6a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/>`).join('')}<path d="M372 60 Q380 40 388 60" fill="#e8c850" stroke="${OUT}" stroke-width="1.3"/><rect x="390" y="170" width="20" height="30" fill="#6a4a30"/></g>` +
      // a red torii gate, cherry trees and falling petals
      `<g transform="translate(580 200)"><rect x="-30" y="-62" width="8" height="62" fill="#d8403a" stroke="${OUT}" stroke-width="1.3"/><rect x="22" y="-62" width="8" height="62" fill="#d8403a" stroke="${OUT}" stroke-width="1.3"/><path d="M-42 -66 Q0 -76 42 -66 L42 -58 L-42 -58 Z" fill="#d8403a" stroke="${OUT}" stroke-width="1.4"/><rect x="-26" y="-48" width="52" height="6" fill="#d8403a" stroke="${OUT}" stroke-width="1.2"/></g>` +
      [[120, 1.3], [210, 1], [700, 1.4], [760, 1]].map(([x, s]) => `<g transform="translate(${x} 200) scale(${s})"><rect x="-2.5" y="-22" width="5" height="22" fill="#6a4426"/><circle cx="-10" cy="-30" r="14" fill="#ffb8d0" stroke="${OUT}" stroke-width="1.3"/><circle cx="10" cy="-32" r="15" fill="#ffc6da" stroke="${OUT}" stroke-width="1.3"/><circle cx="0" cy="-42" r="13" fill="#ffb8d0" stroke="${OUT}" stroke-width="1.3"/></g>`).join('') +
      land(198, '#7aae60') + water(212, '#4a78b8', '#ffffff') + sailboat(300, 226, 1, 54, 5, '#c8a070', '#fff6e0') +
      Array.from({length: 18}, (_, i) => `<ellipse class="sk-petal" cx="${(i * 47) % 800}" cy="${(i * 13) % 30}" rx="3" ry="2" fill="#ffb8d0" style="animation-delay:-${(i * .9).toFixed(1)}s;animation-duration:${7 + i % 4}s"/>`).join(''),

    leonardo: () => sky('a', '#9fd8ff', '#fff0c8') + sun(680, 60, 24, '#fff6c0', '#ffe27a') + cloud(40, 1, 90, 12) + cloud(86, .8, 120, 64) +
      hill(-60, 360, 80, '#9fcf6a') + hill(260, 400, 96, '#8cc45a') + hill(520, 380, 76, '#a8d672') + hill(0, 300, 36, '#7fb850') +
      // vineyards, cypress trees and a stone farmhouse
      [0, 1, 2, 3].map(i => `<path d="M${40 + i * 40} 214 Q${240 + i * 40} ${196 + i * 3} ${440 + i * 40} 214" fill="none" stroke="#5a9a3a" stroke-width="3"/>`).join('') +
      [150, 175, 470, 495, 610, 690].map((x, i) => cypress(x, 200, 1 + (i % 3) * .2)).join('') +
      `<g><rect x="300" y="154" width="86" height="46" fill="#e8c8a0" stroke="${OUT}" stroke-width="1.5"/><path d="M292 154 L343 118 L394 154 Z" fill="#c0583a" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="336" y="170" width="16" height="30" rx="8" fill="#6a4a30"/><rect x="310" y="166" width="12" height="14" fill="#8fb0d8"/><rect x="360" y="166" width="12" height="14" fill="#8fb0d8"/><rect x="372" y="104" width="10" height="26" fill="#e8c8a0" stroke="${OUT}" stroke-width="1.3"/></g>` + smoke(377, 100, 3) +
      land(200, '#6aae46') +
      // Leonardo's flying machine glides across the sky
      `<g transform="translate(0 70)"><g class="sk-glide"><g transform="scale(1.1)"><path d="M-40 0 Q-20 -22 0 -4 Q20 -22 40 0 Q20 -10 0 4 Q-20 -10 -40 0 Z" fill="#e8d8a8" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><rect x="-5" y="2" width="10" height="12" rx="3" fill="#8a5a30" stroke="${OUT}" stroke-width="1.2"/><path d="M-40 0 L-52 -8 M40 0 L52 -8" stroke="${OUT}" stroke-width="1.4"/></g></g></g>`,

    curie: () => sky('a', '#9bb6dd', '#e8eef6') + cloud(36, 1.1, 90, 12, '#f4f7fb') + cloud(76, .9, 120, 66, '#f4f7fb') + sun(90, 80, 20, '#fffbe0', '#ffffff') +
      // Old Town houses and the Palace of Culture
      [[40, 52, 70, '#f6c8a0'], [96, 46, 88, '#e0a0a8'], [146, 54, 66, '#f6e090'], [204, 48, 80, '#a8d0c0'], [560, 54, 76, '#f6c8a0'], [618, 48, 92, '#e0a0a8'], [670, 56, 70, '#a8c8e8'], [730, 52, 84, '#f6e090']].map(([x, w, h, c], i) => roofs(x, w, h, c, '#b8503a', i + 40)).join('') +
      `<g><rect x="340" y="134" width="120" height="66" fill="#d8cdb8" stroke="${OUT}" stroke-width="1.5"/><rect x="362" y="96" width="76" height="42" fill="#cfc4ae" stroke="${OUT}" stroke-width="1.5"/><rect x="378" y="62" width="44" height="38" fill="#d8cdb8" stroke="${OUT}" stroke-width="1.5"/><rect x="388" y="38" width="24" height="28" fill="#cfc4ae" stroke="${OUT}" stroke-width="1.5"/><path d="M392 38 L400 6 L408 38 Z" fill="#8a96a8" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><circle cx="400" cy="50" r="7" fill="#fffbe0" stroke="${OUT}" stroke-width="1.2"/><line class="sk-hand" x1="400" y1="50" x2="400" y2="44" stroke="${OUT}" stroke-width="1.5"/>${wins(340, 134, 120, 66, 77, '#fff2a8', 11, 4)}${wins(362, 96, 76, 42, 78, '#fff2a8', 8, 2)}</g>` +
      land(196, '#9aa89a') + water(208, '#6f95c8', '#ffffff') + [[250, 60], [290, 72], [520, 56]].map(([x, y], i) => `<g transform="translate(${x} ${y})"><g class="sk-bird" style="animation-delay:-${i * .6}s"><path d="M-8 0 Q-4 -6 0 0 Q4 -6 8 0" fill="none" stroke="#6a6f8a" stroke-width="2" stroke-linecap="round"/></g></g>`).join(''),

    kjohnson: () => sky('a', '#5aa8f0', '#cfe8ff') + sun(120, 64, 22, '#fff6c0', '#ffe27a') + cloud(40, 1.2, 100, 14) + cloud(78, 1, 130, 70) +
      mount(-20, 380, 140, '#7a8fb8', '#ffffff') + mount(260, 340, 170, '#6a7fa8', '#ffffff') + mount(520, 380, 120, '#7a8fb8', '#ffffff') + hill(-60, 440, 40, '#4a8a56') + hill(380, 500, 38, '#55955f') +
      [60, 100, 140, 600, 640, 690, 740, 770].map((x, i) => pine(x, 200, .9 + (i % 3) * .25)).join('') +
      // a log cabin and a hot spring with steam
      `<g><rect x="330" y="166" width="90" height="34" fill="#a06a3a" stroke="${OUT}" stroke-width="1.5"/>${[174, 182, 190].map(y => `<line x1="330" y1="${y}" x2="420" y2="${y}" stroke="#7a4a26" stroke-width="1.5"/>`).join('')}<path d="M322 166 L375 130 L428 166 Z" fill="#7a4a2a" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><rect x="368" y="178" width="16" height="22" fill="#4a2f1a"/><rect x="396" y="136" width="10" height="22" fill="#8a8a96" stroke="${OUT}" stroke-width="1.3"/></g>` + smoke(401, 132, 3) +
      land(200, '#6aa05a') + `<ellipse cx="520" cy="216" rx="70" ry="14" fill="#7fd6e8" stroke="${OUT}" stroke-width="1.5"/>` + Array.from({length: 5}, (_, i) => `<path class="sk-steam" d="M${490 + i * 15} 212 q-5 -10 0 -18 q5 -8 0 -16" fill="none" stroke="#fff" stroke-width="3" stroke-linecap="round" opacity=".8" style="animation-delay:-${i * .7}s"/>`).join('') + bird(240, 54, 1.2, 0),

    kahlo: () => sky('a', '#4fb0f0', '#ffe8b8') + sun(660, 60, 22, '#fff6c0', '#ffe27a') + cloud(40, 1, 90, 14) +
      // Casa Azul and a church with two towers, under a garland of papel picado
      `<g><rect x="200" y="130" width="190" height="70" fill="#2a5fd0" stroke="${OUT}" stroke-width="1.5"/><rect x="200" y="124" width="190" height="8" fill="#e8503c" stroke="${OUT}" stroke-width="1.3"/>${[222, 262, 322, 352].map(x => `<rect x="${x}" y="146" width="22" height="30" fill="#ffe9a0" stroke="${OUT}" stroke-width="1.2"/><path d="M${x} 146 Q${x + 11} 136 ${x + 22} 146" fill="#e8503c" stroke="${OUT}" stroke-width="1.2"/>`).join('')}<rect x="290" y="160" width="26" height="40" rx="13" fill="#f2b83d" stroke="${OUT}" stroke-width="1.3"/></g>` +
      `<g><rect x="470" y="110" width="150" height="90" fill="#f6e4c0" stroke="${OUT}" stroke-width="1.5"/><rect x="480" y="70" width="34" height="44" fill="#f6e4c0" stroke="${OUT}" stroke-width="1.5"/><rect x="576" y="70" width="34" height="44" fill="#f6e4c0" stroke="${OUT}" stroke-width="1.5"/><path d="M476 70 L497 40 L518 70 Z" fill="#c8503a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><path d="M572 70 L593 40 L614 70 Z" fill="#c8503a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><circle cx="497" cy="88" r="7" fill="#8fb0d8" stroke="${OUT}"/><circle cx="593" cy="88" r="7" fill="#8fb0d8" stroke="${OUT}"/><rect x="530" y="150" width="30" height="50" rx="15" fill="#6a4a30" stroke="${OUT}" stroke-width="1.3"/><circle cx="545" cy="130" r="12" fill="#fff6d0" stroke="${OUT}" stroke-width="1.3"/></g>` +
      [[60, 1], [120, 1.3], [700, 1.2], [760, 1]].map(([x, s], i) => `<g transform="translate(${x} 200) scale(${s})"><rect x="-2.5" y="-24" width="5" height="24" fill="#6a4426"/><circle cx="-8" cy="-32" r="13" fill="#b08ae8" stroke="${OUT}" stroke-width="1.3"/><circle cx="9" cy="-34" r="14" fill="#c8a4f0" stroke="${OUT}" stroke-width="1.3"/><circle cx="0" cy="-44" r="12" fill="#b08ae8" stroke="${OUT}" stroke-width="1.3"/></g>`).join('') +
      `<path d="M0 36 Q200 62 400 36 T800 36" fill="none" stroke="${OUT}" stroke-width="1.5"/>` + Array.from({length: 16}, (_, i) => { const x = 25 + i * 50, y = 40 + 12 * Math.sin(i * .785); return `<g class="sk-flag" style="animation-delay:-${(i * .2).toFixed(1)}s"><path d="M${x} ${f(y)} l16 0 l0 14 l-4 -4 l-4 4 l-4 -4 l-4 4 z" fill="${['#e8503c', '#f2b83d', '#3aa6c8', '#e86fb0', '#4cc38a'][i % 5]}" stroke="${OUT}" stroke-width="1"/></g>`; }).join('') +
      land(200, '#d8b078') + [90, 160, 330, 420, 640].map((x, i) => `<circle cx="${x}" cy="${208 + (i % 2) * 8}" r="4" fill="#ffb02a" stroke="${OUT}" stroke-width="1"/>`).join('') + bird(420, 40, 1.1, 0),

    santos: () => sky('a', '#3aa6f0', '#c8ecff') + sun(700, 52, 22, '#fff6c0', '#ffe27a') + cloud(60, 1.2, 100, 18) + cloud(96, 1, 130, 74) +
      hill(-60, 420, 70, '#6fb858') + hill(300, 520, 88, '#7fc864') + hill(120, 360, 40, '#5aa848') +
      // a hill-town with a colonial church
      [[220, 40, 38, '#f6e4c0'], [262, 34, 50, '#f2b8a0'], [300, 44, 36, '#a8d0e8'], [520, 42, 44, '#f6e090'], [566, 36, 34, '#f2b8a0']].map(([x, w, h, c], i) => roofs(x, w, h, c, '#c8503a', i + 60)).join('') +
      `<g><rect x="370" y="140" width="100" height="60" fill="#fffaf0" stroke="${OUT}" stroke-width="1.5"/><rect x="380" y="100" width="24" height="44" fill="#fffaf0" stroke="${OUT}" stroke-width="1.5"/><rect x="436" y="100" width="24" height="44" fill="#fffaf0" stroke="${OUT}" stroke-width="1.5"/><path d="M376 100 L392 78 L408 100 Z" fill="#c8503a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><path d="M432 100 L448 78 L464 100 Z" fill="#c8503a" stroke="${OUT}" stroke-width="1.4" stroke-linejoin="round"/><path d="M404 140 L420 112 L436 140 Z" fill="#fffaf0" stroke="${OUT}" stroke-width="1.4"/><rect x="408" y="166" width="24" height="34" rx="12" fill="#6a4a30"/></g>` +
      land(200, '#5a9a44') + [0, 1, 2, 3].map(i => `<path d="M0 ${210 + i * 8} Q200 ${204 + i * 8} 400 ${210 + i * 8} T800 ${210 + i * 8}" fill="none" stroke="#3a7a34" stroke-width="3"/>`).join('') +
      // the 14-bis flies by
      `<g transform="translate(0 56)"><g class="sk-glide" style="animation-duration:22s"><g transform="scale(1.2)"><rect x="-26" y="-12" width="52" height="5" fill="#f6ecd2" stroke="${OUT}" stroke-width="1.3"/><rect x="-22" y="2" width="44" height="5" fill="#f6ecd2" stroke="${OUT}" stroke-width="1.3"/><line x1="-14" y1="-9" x2="-14" y2="4" stroke="${OUT}" stroke-width="1.3"/><line x1="14" y1="-9" x2="14" y2="4" stroke="${OUT}" stroke-width="1.3"/><rect x="-6" y="-2" width="12" height="8" rx="3" fill="#d8503c" stroke="${OUT}" stroke-width="1.2"/><line x1="26" y1="-6" x2="46" y2="-4" stroke="${OUT}" stroke-width="2"/><rect x="42" y="-9" width="3" height="10" class="sk-prop" fill="${OUT}"/></g></g></g>`,

    hillary: () => sky('a', '#ff9a78', '#ffe2a8') + sun(150, 128, 32, '#fff0b0', '#ffb860') + cloud(40, 1, 90, 14, '#ffd9c0') + cloud(84, .8, 120, 66, '#ffd9c0') +
      hill(-40, 300, 40, '#5aa86a') + hill(500, 360, 54, '#4a985c') +
      // Rangitoto's volcano cone, then the city and the Sky Tower
      `<path d="M420 200 Q520 80 640 200 Z" fill="#6a7fa8" stroke="${OUT}" stroke-width="1.5" stroke-linejoin="round"/><path d="M500 118 Q530 100 560 118 Q530 124 500 118 Z" fill="#8296bc"/>` +
      bld(250, 30, 62, '#5a68a8', {seed: 80}) + bld(284, 26, 84, '#6a78b8', {seed: 81}) + bld(314, 34, 70, '#4a5898', {seed: 82}) + bld(100, 34, 56, '#6a78b8', {seed: 83}) + bld(136, 30, 76, '#5a68a8', {seed: 84}) +
      `<g><path d="M372 200 L380 104 L388 104 L396 200 Z" fill="#e8e4f4" stroke="${OUT}" stroke-width="1.5"/><path d="M380 104 L384 40 L388 104 Z" fill="#e8e4f4" stroke="${OUT}" stroke-width="1.3"/><ellipse cx="384" cy="82" rx="22" ry="8" fill="#cfd4ee" stroke="${OUT}" stroke-width="1.5"/><ellipse cx="384" cy="74" rx="14" ry="6" fill="#8fb0e0" stroke="${OUT}" stroke-width="1.3"/><rect x="383" y="22" width="2" height="20" fill="${OUT}"/><circle class="sk-beacon" cx="384" cy="21" r="3" fill="#ff4d4d"/></g>` +
      land(196, '#4a985c') + water(204, '#3a8ec8', '#ffe9b0') + sailboat(120, 220, 1.5, 40, 4, '#fff', '#ffffff') + sailboat(300, 226, 1.2, 52, 18, '#fff', '#ffd9c0') + sailboat(560, 222, 1.4, 46, 30, '#fff', '#ffffff') + sailboat(700, 230, 1, 58, 9, '#fff', '#ffe9b0') + bird(240, 50, 1.1, 0) + bird(270, 62, 1, 1.1),
  };

  const generic = () => sky('a', '#7fb8f0', '#ffe9c0') + sun(660, 70, 24) + cloud(40, 1, 90, 16) + cloud(84, .8, 120, 66) +
    [[60, 40, 70, '#5a68a8'], [104, 34, 96, '#6a78b8'], [142, 44, 80, '#4a5898'], [200, 36, 110, '#5a68a8'], [330, 40, 74, '#6a78b8'], [376, 46, 120, '#4a5898'], [550, 38, 90, '#5a68a8'], [594, 44, 70, '#6a78b8'], [700, 40, 100, '#4a5898']].map(([x, w, h, c], i) => bld(x, w, h, c, {seed: i + 90})).join('') + land(200, '#5a9a5c') + bird(300, 50, 1, 0);

  window.Skyline = {
    names: Object.keys(scenes),
    // key: 'seattle', 'bg:seattle' or a stop key. Each call draws its own copy (unique gradient id).
    svg(key, o = {}) {
      key = String(key || '').replace(/^bg:/, '');
      const body = (scenes[key] || generic)().replace(/id="a"/g, `id="sk${++N}"`).replace(/url\(#a\)/g, `url(#sk${N})`);
      return `<svg class="skyline${o.still ? ' still' : ''}" viewBox="0 0 800 240" preserveAspectRatio="xMidYMax slice" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="${(o.label || key) + ' skyline'}">${body}</svg>`;
    },
  };
})();
