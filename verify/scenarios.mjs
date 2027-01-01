// Browser scenarios for verify/verify.py. Each scenario drives the real page and checks real state.
// Run through verify.py (it starts a throwaway server and sets the VERIFY_* variables);
// `node verify/scenarios.mjs --list` prints the scenario names.
//
// The page's top-level script variables (puzzles, idx, game, current, attempts, battleState,
// activeTab) are readable from page.evaluate(); FEATURE_MAP.md lists them.

import { createRequire } from 'module';
import path from 'path';

const require = createRequire(import.meta.url);
const env = process.env;
const BASE = env.VERIFY_BASE, OUT = env.VERIFY_OUT || '.';

const scenarios = {};
function scenario(name, desc, fn) { scenarios[name] = { desc, fn }; }

// --- helpers ----------------------------------------------------------------------------------

class Fail extends Error {}
function check(cond, msg) { if (!cond) throw new Fail(msg); }

async function shot(page, name) {
  const file = path.join(OUT, `${name}.png`);
  await page.screenshot({ path: file });   // viewport only: 1280x900, safe to read back
  return file;
}

async function signIn(page) {
  await page.goto(BASE + '/login');
  await page.fill('input[name="password"]', env.VERIFY_PASSWORD);
  await Promise.all([page.waitForURL(BASE + '/'), page.press('input[name="password"]', 'Enter')]);
}

async function pickUser(page, user) {
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.waitForFunction(u => [...document.querySelectorAll('#user-select option')].some(o => o.value === u), user,
                             { timeout: 10000 }).catch(() => { throw new Fail(`user "${user}" is not in this database`); });
  await page.selectOption('#user-select', user);
  await page.click('#user-login-btn');
}

const puzzleReady = page => page.waitForFunction(() => puzzles.length > 0 && game && !(current && current.waiting),
                                                  null, { timeout: 15000 });

// Play the k-th legal move that is not a solution for the puzzle on the board. Returns its SAN.
async function wrongMove(page, k) {
  await page.waitForFunction(() => !(current && current.waiting), null, { timeout: 10000 });
  // Let a Play as Your Opponent check finish; if the engine stalls, drop the pending offer (oppSeq) and go on.
  await page.waitForFunction(() => !oppPending, null, { timeout: 30000 }).catch(() => page.evaluate(() => { oppSeq++; }));
  await page.evaluate(() => { if (opp) { window.__oppSeen = (window.__oppSeen || 0) + 1; oppClose('declined'); } });
  const san = await page.evaluate(k => {
    const p = puzzles[idx];
    const good = [p.solution_uci, ...(p.acceptable_uci || []), p.line && p.line[p.step]].filter(Boolean);
    const bad = game.moves({ verbose: true }).filter(m => !good.some(g => g.startsWith(m.from + m.to)));
    return bad.length ? bad[k % bad.length].san : null;
  }, k);
  check(san, 'no wrong move available in this position');
  await page.fill('#chat-input', san);
  await page.click('#chat-send');
  await page.waitForTimeout(500);
  return san;
}

const state = page => page.evaluate(() => ({
  id: puzzles[idx] && puzzles[idx].id, idx, total: puzzles.length, attempts,
  status: puzzles[idx] && puzzles[idx].status,
  counter: document.getElementById('counter-input').value,
  feedback: document.getElementById('feedback').textContent,
  battle: battleState && { status: battleState.status, hp: battleState.me.cur_hp, maxHp: battleState.me.hp,
                           foeAttack: battleState.foe.attack },
}));

// --- scenarios --------------------------------------------------------------------------------

scenario('smoke', 'sign in, pick a user, a puzzle loads with pieces on the board', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_PUZZLE_USER);
  await puzzleReady(page);
  const s = await state(page);
  const pieces = await page.locator('#board img').count();
  check(s.total > 0, 'no puzzles in the queue');
  check(pieces > 2, `only ${pieces} pieces drawn on the board`);
  check(await page.locator('#counter-total').textContent() === String(s.total), 'counter total does not match the queue');
  return { detail: `${s.total} puzzles, ${pieces} pieces drawn`, shots: [await shot(page, 'smoke')] };
});

scenario('random-start', 'the queue opens on a random new puzzle, not always the first one', async page => {
  await page.addInitScript(() => { Math.random = () => 0.999; });
  await signIn(page);
  await pickUser(page, env.VERIFY_PUZZLE_USER);
  await puzzleReady(page);
  const s = await page.evaluate(() => ({ idx, fresh: puzzles.filter(p => p.status === 'active').length, total: puzzles.length }));
  check(s.fresh > 1, `need at least 2 new puzzles to test this, have ${s.fresh}`);
  check(s.idx === s.fresh - 1, `with Math.random() at 0.999 the start should be new puzzle ${s.fresh}, got ${s.idx + 1}`);
  check(await page.locator('#counter-input').inputValue() === String(s.idx + 1), 'counter does not show the starting puzzle');
  return { detail: `started on puzzle ${s.idx + 1} of ${s.total} (${s.fresh} new)`, shots: [await shot(page, 'random-start')] };
});

scenario('three-miss', '3 wrong moves: stays on the puzzle, saved, moved to the end; Next goes on', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_PUZZLE_USER);
  await puzzleReady(page);
  const start = await state(page);
  check(start.total >= 2, 'needs at least 2 puzzles in the queue');
  const nextId = await page.evaluate(() => puzzles[idx + 1].id);
  for (let k = 0; k < 3; k++) await wrongMove(page, k);
  const s = await state(page);
  const shots = [await shot(page, 'three-miss')];
  check(s.id === start.id, `board switched puzzle (${start.id} -> ${s.id})`);
  check(s.total === start.total, `queue size changed (${start.total} -> ${s.total})`);
  check(s.idx === s.total - 1, `puzzle is at slot ${s.idx + 1}, not the end (${s.total})`);
  check(s.counter === String(s.total), `counter shows ${s.counter}, expected ${s.total}`);
  check(s.status === 'bookmarked', `status is ${s.status}, expected bookmarked`);
  check(/moved to the end/.test(s.feedback), `feedback says: ${s.feedback}`);
  await page.click('#next-btn');
  await puzzleReady(page);
  const after = await state(page);
  check(after.id === nextId, `Next loaded puzzle ${after.id}, expected ${nextId}`);
  return { detail: `stayed on #${start.id}, moved to ${s.total}/${s.total}; Next -> #${after.id}`, shots };
});

scenario('battle-panel', 'Battle tab: Lowest Elo floor is 1700, battle stats link points at the profile', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  await page.waitForSelector('#battle-panel', { state: 'visible' });
  check(await page.locator('#bt-stats-body').count() === 0, 'the stats panel should have moved to the profile page');
  const href = await page.getAttribute('#bt-stats-link', 'href');
  check(/\/player\/.+#battle$/.test(href), `stats link is ${href}`);
  const min = Number(await page.inputValue('#bt-f-min'));
  check(min >= 1700, `Lowest Elo shows ${min}`);
  return { detail: `Lowest Elo ${min}; stats link ${href}`, shots: [await shot(page, 'battle-panel')] };
});

scenario('profile-dex', 'profile: Pokédex and Trade Cards are on top, Battle stats are there, a card opens its details', async page => {
  await signIn(page);
  await page.goto(`${BASE}/player/${env.VERIFY_BATTLE_USER}`);
  await page.waitForSelector('#dex-grid .dex-card', { timeout: 10000 }).catch(() => { throw new Fail('no Pokédex cards on the profile'); });
  const order = await page.evaluate(() => [...document.querySelectorAll('h2')].map(h => h.textContent.trim()));
  const at = n => order.findIndex(t => t.toLowerCase().startsWith(n));
  check(at('pokédex') >= 0 && at('pokédex') < at('stats'), `Pokédex is not above Stats: ${order.join(' | ')}`);
  check(at('trade cards') > at('pokédex') && at('trade cards') < at('stats'), `Trade Cards is not right under the Pokédex: ${order.join(' | ')}`);
  check(at('puzzle battle') >= 0 && at('puzzle battle') < at('stats'), `Puzzle Battle stats are not on top: ${order.join(' | ')}`);
  await page.waitForFunction(() => /Rating|win rate/.test(document.getElementById('battle-stats').textContent), null, { timeout: 10000 })
    .catch(() => { throw new Fail('battle stats stayed empty on the profile'); });
  const first = page.locator('#dex-grid .dex-card').first();
  // A partner that has evolved shows its current form on the card (the fixture's Pidgeotto is level 10, so Pidgeot).
  const evo = page.locator('#dex-grid .dex-card[data-id="17"]');
  check(await evo.count() === 1, 'the fixture user should have Pidgeotto (#17)');
  const evoSrc = await evo.locator('img').getAttribute('src');
  const evoText = await evo.innerText();
  check(/\/18\.png$/.test(evoSrc) && /Pidgeot\b/.test(evoText) && /from Pidgeotto/.test(evoText),
        `Pidgeotto at level 10 should show as Pidgeot: img ${evoSrc}, text "${evoText.replace(/\s+/g, ' ')}"`);
  const shots0 = [await shot(page, 'profile-dex-evolved')];
  const name = await first.getAttribute('aria-label');
  await first.click();
  await page.waitForSelector('#dex-dialog[open] #dex-title', { timeout: 5000 }).catch(() => { throw new Fail('clicking a card did not open the details'); });
  check((await page.locator('#dex-title').innerText()).trim() === 'Pidgeot', 'the pop-up should be titled with the evolved form');
  const text = await page.locator('#dex-dialog').innerText();
  check(/Battle move/i.test(text) && /Copies caught/i.test(text), `details are missing sections: ${text.slice(0, 200)}`);
  const shots = [...shots0, await shot(page, 'profile-dex-dialog')];
  await page.keyboard.press('Escape');
  check(await page.locator('#dex-dialog[open]').count() === 0, 'Escape did not close the details');
  return { detail: `order: ${order.slice(0, 4).join(' > ')}; opened ${name}`, shots };
});

scenario('battle-resume', 'Battle: Next can\'t skip an untried puzzle, leaving and coming back keeps it, giving up is a loss', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  await page.waitForSelector('#bt-start:visible, #bt-flee:visible', { timeout: 10000 });
  if (!(await page.evaluate(() => !!(battleState && battleState.status === 'active')))) {
    await page.click('#bt-start');
    await page.waitForFunction(() => battleState && battleState.status === 'active', null, { timeout: 10000 })
      .catch(() => { throw new Fail('battle did not start (partner set? puzzles installed?)'); });
  }
  await page.waitForTimeout(800);
  if (!(await page.evaluate(() => !!(puzzles.length && puzzles[0].battle)))) await page.click('#bt-puzzle');
  await page.waitForFunction(() => puzzles.length && puzzles[0].battle, null, { timeout: 15000 });
  await puzzleReady(page);
  // Start from an untried puzzle: if this one was already tried, move on to a fresh one.
  if (await page.evaluate(() => attempts > 0)) {
    const old = await page.evaluate(() => current.id);
    await page.click('#bt-puzzle');
    await page.waitForFunction(o => current && current.id !== o, old, { timeout: 15000 });
    await puzzleReady(page);
  }
  const first = await page.evaluate(() => current.id);
  const info = await page.textContent('.bta-info');
  check(/Your rating \d+/.test(info), `arena doesn't show the rating: ${info}`);
  check(/this puzzle \d+/.test(info), `arena doesn't show the puzzle's rating: ${info}`);

  await page.click('#bt-puzzle');                      // Next without trying: must stay
  await page.waitForTimeout(1200);
  const afterNext = await page.evaluate(() => current.id);
  check(afterNext === first, `Next skipped an untried puzzle (${first} -> ${afterNext})`);
  const chat = await page.textContent('#chat-messages');
  check(/Try this puzzle first/.test(chat), 'no message saying to try the puzzle first');

  await page.click('#tab-puzzles');                    // leave the battle tab and come back
  await page.waitForTimeout(800);
  await page.click('#tab-battle');
  await page.waitForFunction(() => puzzles.length && puzzles[0].battle, null, { timeout: 15000 });
  await puzzleReady(page);
  const back = await page.evaluate(() => current.id);
  check(back === first, `coming back gave a different puzzle (${first} -> ${back})`);
  const shots = [await shot(page, 'battle-resume')];

  const before = await page.evaluate(() => battleState.player_rating.rating);
  page.once('dialog', d => d.accept());
  await page.click('#bt-flee');
  await page.waitForFunction(() => !(battleState && battleState.status === 'active'), null, { timeout: 10000 });
  const end = await page.evaluate(() => ({ status: battleState && battleState.status, r: battleState && battleState.player_rating.rating }));
  check(end.status === 'lost', `giving up left the battle "${end.status}", not lost`);
  check(end.r < before, `giving up with an untried puzzle didn't cost rating (${before} -> ${end.r})`);
  const chat2 = await page.textContent('#chat-messages');
  check(/counts as a loss/.test(chat2), 'no "counts as a loss" message');
  shots.push(await shot(page, 'battle-gave-up'));
  return { detail: `kept #${first} through Next and a tab switch; gave up: lost, rating ${before} -> ${end.r}`, shots };
});

scenario('battle-three-miss', 'Battle: 3 wrong moves keep the same battle puzzle on the board', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  await page.waitForSelector('#battle-panel, #battle-hud', { state: 'visible' });
  const active = await page.evaluate(() => !!(battleState && battleState.status === 'active'));
  if (!active) {
    await page.click('#bt-start');
    await page.waitForFunction(() => battleState && battleState.status === 'active', null, { timeout: 10000 })
      .catch(() => { throw new Fail('battle did not start (partner set? puzzles installed?)'); });
  }
  await page.click('#bt-puzzle');
  await page.waitForFunction(() => puzzles.length && puzzles[0].battle, null, { timeout: 15000 });
  await puzzleReady(page);
  const start = await state(page);
  const moves = [];
  for (let k = 0; k < 3; k++) moves.push(await wrongMove(page, k));
  await page.waitForTimeout(1500);              // the old code switched puzzles after 1.2s
  const s = await state(page);
  const shots = [await shot(page, 'battle-three-miss')];
  const b = s.battle;
  check(b && b.status === 'active', `partner fainted (${b ? b.hp : '?'} HP), so this can't show what 3 misses do`);
  check(s.id === start.id, `board switched battle puzzle (${start.id} -> ${s.id})`);
  check(/Keep trying/.test(s.feedback), `feedback says: ${s.feedback}`);
  check(/2nd Look/.test(s.feedback), `feedback should say it was saved to Worth a 2nd Look: ${s.feedback}`);
  check(await page.evaluate(() => window.__oppSeen || 0) >= 1, 'no Play as Your Opponent offer on the battle puzzle');
  const queue = await page.evaluate(async () => (await (await fetch(`/api/db/users/${activeProfile}/puzzle-queue`)).json()).map(p => [p.id, p.status]));
  check(queue.some(([id, st]) => id === start.id && st === 'bookmarked'), `battle puzzle #${start.id} is not in the personal queue as bookmarked`);
  const hp = b ? `${b.status}, partner HP ${b.hp}/${b.maxHp}, foe hits ${b.foeAttack}` : 'battle over';
  return { detail: `stayed on #${start.id} after ${moves.length} misses (${hp}); saved to Worth a 2nd Look`, shots };
});

// ---- Play as Your Opponent ----
const OPP_FEN = '6k1/8/8/4n3/8/8/3Q2P1/6K1 w - - 0 1';   // BRD example: g3 allows ...Nf3+ forking king and queen
async function oppSetup(page) {
  await signIn(page);
  await pickUser(page, env.VERIFY_PUZZLE_USER);
  await puzzleReady(page);
  await page.evaluate(fen => {
    sessionStorage.clear();
    Object.assign(puzzles[idx], { fen, turn: 'white', solution_uci: 'g1h1', solution_san: 'Kh1', acceptable_uci: [], played: '', status: 'active' });
    loadPuzzle();
  }, OPP_FEN);
}
const cardText = page => page.locator('#opp-card').innerText();
const waitCard = (page, re) => page.waitForFunction(r => new RegExp(r).test(document.getElementById('opp-card').innerText), re, { timeout: 90000 });
const oppMove = (page, from, to) => page.evaluate(([f, t]) => { const r = onDrop(f, t); if (r !== 'snapback') onSnapEnd(); }, [from, to]);

scenario('opp-review', 'Play as Your Opponent: a wrong move offers a test, wrong and right replies are judged, the puzzle comes back, nothing is scored', async page => {
  await oppSetup(page);
  const fen0 = await page.evaluate(() => game.fen());
  await page.fill('#chat-input', 'g3'); await page.click('#chat-send');
  await waitCard(page, "Let's test your move");
  const shots = [await shot(page, 'opp-1-offer')];
  const chat = await page.locator('#chat-messages').innerText();
  check(!/Opponent answers|Why not/.test(chat), `old explanation is still shown: ${chat}`);
  check(await page.evaluate(() => board.position().g3 === 'wP' && !board.position().g2), 'the tried move g3 is not kept on the board');
  await page.click('#opp-card button[data-opp=test]');
  await waitCard(page, "you're the opponent");
  shots.push(await shot(page, 'opp-2-play'));
  check(await page.evaluate(() => game.turn()) === 'b', 'it should be the opponent\'s turn');
  await oppMove(page, 'e5', 'c6');                       // does not hurt White
  await waitCard(page, 'Not that one');
  shots.push(await shot(page, 'opp-3-wrong'));
  await oppMove(page, 'e5', 'f3');                       // Nf3+ forks king and queen
  await waitCard(page, 'Yes!');
  shots.push(await shot(page, 'opp-4-correct'));
  await page.click('#opp-card button[data-opp=done]');
  const s = await page.evaluate(() => ({ attempts, solved, fen: game.fen(), status: puzzles[idx].status, card: document.getElementById('opp-card').style.display }));
  check(s.fen === OPP_FEN && s.card === 'none', `puzzle not restored: ${JSON.stringify(s)}`);
  check(s.attempts === 1 && !s.solved && s.status === 'active', `opponent moves were scored: ${JSON.stringify(s)}`);
  await page.fill('#chat-input', 'Kh1'); await page.click('#chat-send');
  await page.waitForTimeout(500);
  check((await page.locator('#chat-messages').innerText()).includes('what can they do next'), 'finish message missing');
  shots.push(await shot(page, 'opp-5-finish'));
  return { detail: 'offer, wrong reply, right reply, back to the puzzle, solved; 1 attempt only', shots };
});

scenario('opp-leave', 'Play as Your Opponent: leaving mid-review restores normal play; Not now restores, a second miss is offered again', async page => {
  await oppSetup(page);
  await page.fill('#chat-input', 'g3'); await page.click('#chat-send');
  await waitCard(page, "Let's test your move");
  await page.click('#opp-card button[data-opp=decline]');
  check(await page.evaluate(() => !opp && game.fen()) === OPP_FEN, 'Not now did not restore the puzzle');
  await page.fill('#chat-input', 'Qd1'); await page.click('#chat-send');    // second miss on the same puzzle: offered again
  await waitCard(page, "Let's test your move");
  await page.click('#opp-card button[data-opp=decline]');
  await page.evaluate(() => loadPuzzle());
  await page.fill('#chat-input', 'g3'); await page.click('#chat-send');
  await waitCard(page, "Let's test your move");
  await page.click('#opp-card button[data-opp=test]');
  await page.click('#next-btn').catch(() => {});
  await page.evaluate(() => { if (puzzles.length > 1) { idx = (idx + 1) % puzzles.length; loadPuzzle(); } });
  const s = await page.evaluate(() => ({ opp: !!opp, card: document.getElementById('opp-card').style.display, fen: game.fen(), expected: puzzles[idx].fen }));
  check(!s.opp && s.card === 'none' && s.fen === s.expected, `stale review left behind: ${JSON.stringify(s)}`);
  return { detail: 'Not now restores, second miss offered again, switching puzzle clears the review', shots: [await shot(page, 'opp-leave')] };
});

scenario('opp-candidates', 'Candidate Moves: no written explanation; after solving a bad candidate has Test this move', async page => {
  await oppSetup(page);
  await page.evaluate(() => { setCandidateMode(true); attemptMove('g2', 'g3'); attemptMove('g1', 'h1'); });
  await page.evaluate(() => playCandidate(candidates.findIndex(c => c.san === 'Kh1')));
  await page.waitForSelector('#cand-list button:has-text("Test this move")', { timeout: 90000 });
  const list = await page.locator('#cand-list').innerText();
  check(!/Opponent answers|Show on board|Line:/.test(list), `explanation still shown: ${list}`);
  const shots = [await shot(page, 'opp-cand-1')];
  await page.click('#cand-list button:has-text("Test this move")');
  await waitCard(page, "you're the opponent");
  await oppMove(page, 'e5', 'f3');
  await waitCard(page, 'Yes!');
  await page.click('#opp-card button[data-opp=done]');
  const s = await page.evaluate(() => ({ solved, opp: !!opp, tests: document.querySelectorAll('#cand-list button').length }));
  check(s.solved && !s.opp, `puzzle state changed: ${JSON.stringify(s)}`);
  shots.push(await shot(page, 'opp-cand-2'));
  return { detail: 'Test this move ran and returned to the list', shots };
});

// Solve the battle puzzle on the board by playing its line (the opponent's replies play themselves).
async function solveBattle(page) {
  for (let i = 0; i < 12; i++) {
    await page.waitForFunction(() => !(current && current.waiting), null, { timeout: 10000 });
    const uci = await page.evaluate(() => solved ? null : puzzles[idx].line[puzzles[idx].step]);
    if (!uci) return;
    await page.fill('#chat-input', uci);
    await page.click('#chat-send');
    await page.waitForTimeout(400);
  }
  throw new Fail('could not finish the battle puzzle');
}

// Optional: VERIFY_FRAMES=1 streams frames of the real animation while action() runs (Chrome
// screencast), into frames-<name>/ with the arena's box, for turning into a GIF.
async function frames(page, name, action, ms = 1800) {
  if (!env.VERIFY_FRAMES) return action();
  const fs = await import('fs');
  const dir = path.join(OUT, 'frames-' + name);
  fs.mkdirSync(dir, { recursive: true });
  const cdp = await page.context().newCDPSession(page);
  const got = [];
  cdp.on('Page.screencastFrame', async f => {
    got.push({ data: f.data, t: f.metadata.timestamp });
    await cdp.send('Page.screencastFrameAck', { sessionId: f.sessionId }).catch(() => {});
  });
  await cdp.send('Page.startScreencast', { format: 'png', everyNthFrame: 1 });
  const result = await action();
  await page.waitForTimeout(ms);
  const box = await page.locator('#battle-hud').boundingBox();
  await cdp.send('Page.stopScreencast');
  got.forEach((f, k) => fs.writeFileSync(path.join(dir, `${String(k).padStart(3, '0')}.png`), Buffer.from(f.data, 'base64')));
  fs.writeFileSync(path.join(dir, 'meta.json'), JSON.stringify({ box, times: got.map(f => f.t),
    viewport: page.viewportSize() }));
  return result;
}

scenario('battle-arena', 'arena: sprites load, a solve hits, a miss gets hit back, the partner faints at 0 HP', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  // Wait until the page knows whether a battle is open: Start or Give up is on screen.
  await page.waitForSelector('#bt-start:visible, #bt-flee:visible', { timeout: 10000 });
  // Start fresh at full HP: give up a battle an earlier scenario left open.
  if (await page.evaluate(() => !!(battleState && battleState.status === 'active'))) {
    page.once('dialog', d => d.accept());
    await page.waitForSelector('#bt-flee', { state: 'visible', timeout: 10000 });
    await page.click('#bt-flee');
    await page.waitForFunction(() => !(battleState && battleState.status === 'active'), null, { timeout: 10000 });
    await page.waitForTimeout(2700);   // leaveBattlePuzzles() redraws the tab after 2.5s
  }
  await page.waitForSelector('#bt-start', { state: 'visible', timeout: 10000 });
  await page.click('#bt-start');
  await page.waitForFunction(() => battleState && battleState.status === 'active', null, { timeout: 10000 });
  await page.waitForSelector('#bt-arena', { state: 'visible', timeout: 10000 });
  await page.waitForFunction(() => ['bt-me-img', 'bt-foe-img'].every(id => { const i = document.getElementById(id); return i.complete && i.naturalWidth > 0; }),
                             null, { timeout: 10000 }).catch(() => {});   // a GIF can still be loading; the check below says which
  const sprites = await page.evaluate(() => ['bt-me-img', 'bt-foe-img'].map(id => {
    const i = document.getElementById(id); return { src: i.getAttribute('src'), w: i.naturalWidth, shown: i.clientWidth }; }));
  check(sprites[0].src.includes('/anim/back/') && sprites[1].src.includes('/anim/'), `not the animated sprites: ${sprites.map(x => x.src)}`);
  check(sprites.every(x => x.w > 0 && x.shown > 0), `a sprite did not load: ${JSON.stringify(sprites)}`);
  await page.evaluate(() => document.getElementById('battle-hud').scrollIntoView({ block: 'start' }));
  const shots = [await shot(page, 'battle-arena-start')];

  // A solve: the foe's HP text drops and a damage number appears.
  await page.click('#bt-puzzle');
  await page.waitForFunction(() => puzzles.length && puzzles[0].battle, null, { timeout: 15000 });
  await puzzleReady(page);
  const firstId = (await state(page)).id;
  const foeHp0 = await page.evaluate(() => battleState.foe.cur_hp);
  // Record every damage number the arena shows (they vanish after a second).
  await page.evaluate(() => {
    window.__dmg = [];
    new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => {
      if (n.classList && n.classList.contains('bta-dmg')) window.__dmg.push({ cls: n.className, text: n.textContent });
    }))).observe(document.getElementById('battle-hud'), { childList: true, subtree: true });
  });
  await frames(page, 'hit', async () => {
    await solveBattle(page);
    await page.waitForSelector('#tm-watch-btn', { timeout: 5000 }).catch(() => { throw new Fail('a solve should offer a Watch button'); });
    check(await page.evaluate(() => window.__dmg.length) === 0, 'the attack must wait for the Watch button');
    await page.click('#tm-watch-btn');
    await page.waitForFunction(() => window.__dmg.length > 0, null, { timeout: 5000 })
      .catch(() => { throw new Fail('no damage number after a solve'); });
    await page.waitForTimeout(250);
    shots.push(await shot(page, 'battle-arena-hit'));
  });
  const foeHp1 = await page.evaluate(() => battleState.foe.cur_hp);
  const foeText = await page.textContent('#bt-foe-hptext').catch(() => '');
  check(foeHp1 < foeHp0, `foe HP did not drop (${foeHp0} -> ${foeHp1})`);
  check(foeText.includes(`HP ${foeHp1}/`) || (await page.evaluate(() => battleState.status)) !== 'active', `foe box says "${foeText}", server says ${foeHp1}`);

  // Misses until the partner faints: the foe hits back each time, then the faint plays.
  if ((await page.evaluate(() => battleState.status)) !== 'active') return { detail: 'won on the first solve', shots };
  await page.click('#bt-puzzle');
  await page.waitForFunction(id => puzzles.length && puzzles[0].battle && puzzles[0].id !== id, firstId, { timeout: 15000 });
  await puzzleReady(page);
  let misses = 0, sawOuch = false, sawFaint = false;
  for (; misses < 12; misses++) {
    if (misses === 0) await frames(page, 'ouch', () => wrongMove(page, misses));
    else await wrongMove(page, misses);
    sawOuch = sawOuch || await page.waitForFunction(() => window.__dmg.some(d => d.cls.includes('ouch')), null, { timeout: 2500 }).then(() => true).catch(() => false);
    if ((await page.evaluate(() => battleState.status)) === 'lost') {
      sawFaint = await page.waitForSelector('.bta-mon.me.bta-faint', { timeout: 2000 }).then(() => true).catch(() => false);
      shots.push(await shot(page, 'battle-arena-faint'));
      break;
    }
  }
  check(sawOuch, 'no "foe hits back" damage number on a miss');
  check(sawFaint, 'the partner did not faint in the arena');
  const fb = await page.textContent('#feedback');
  check(/fainted/.test(fb) && !/Keep trying/.test(fb), `after the faint the message says: ${fb}`);
  await page.waitForFunction(() => document.getElementById('battle-hud').style.display === 'none', null, { timeout: 5000 })
    .catch(() => { throw new Fail('the arena stayed up after the battle ended'); });
  return { detail: `hit ${foeHp0}->${foeHp1}, fainted after ${misses + 1} misses, message: "${fb.trim()}"`, shots };
});

scenario('battle-win', 'solve until the foe faints: only the foe HP drops, and the arena shows it on the foe', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  // Wait until the page knows whether a battle is open: Start or Give up is on screen.
  await page.waitForSelector('#bt-start:visible, #bt-flee:visible', { timeout: 10000 });
  if (await page.evaluate(() => !!(battleState && battleState.status === 'active'))) {
    page.once('dialog', d => d.accept());
    await page.waitForSelector('#bt-flee', { state: 'visible', timeout: 10000 });
    await page.click('#bt-flee');
    await page.waitForFunction(() => !(battleState && battleState.status === 'active'), null, { timeout: 10000 });
    await page.waitForTimeout(2700);
  }
  await page.waitForSelector('#bt-start', { state: 'visible', timeout: 10000 });
  await page.click('#bt-start');
  await page.waitForFunction(() => battleState && battleState.status === 'active', null, { timeout: 10000 });
  await page.evaluate(() => {
    window.__log = [];
    new MutationObserver(ms => ms.forEach(m => m.addedNodes.forEach(n => {
      if (n.classList && n.classList.contains('bta-dmg')) {
        const r = n.getBoundingClientRect(), foe = document.getElementById('bt-foe-img').getBoundingClientRect();
        window.__log.push({ text: n.textContent, cls: n.className, onFoe: Math.abs(r.left - foe.left) < 160 && r.top < foe.bottom + 40,
          meText: document.getElementById('bt-me-hptext').textContent, foeText: document.getElementById('bt-foe-hptext').textContent,
          server: { me: battleState.me.cur_hp, foe: battleState.foe.cur_hp, by: battleState.last && battleState.last.by } });
      }
    }))).observe(document.getElementById('battle-hud'), { childList: true, subtree: true });
  });
  const meStart = await page.evaluate(() => battleState.me.cur_hp);
  let lastId = null, rounds = 0, sawFinal = null;
  for (; rounds < 15; rounds++) {
    await page.click('#bt-puzzle');
    await page.waitForFunction(id => puzzles.length && puzzles[0].battle && puzzles[0].id !== id, lastId, { timeout: 15000 });
    await puzzleReady(page);
    lastId = (await state(page)).id;
    await solveBattle(page);
    await page.waitForTimeout(500);
    if ((await page.evaluate(() => battleState.status)) === 'active') {
      await page.click('#tm-watch-btn');        // my attack plays when the player taps Watch
      await page.waitForTimeout(1500);
    }
    if ((await page.evaluate(() => battleState.status)) === 'won') {
      sawFinal = await page.evaluate(() => ({ foeText: (document.getElementById('bt-foe-hptext') || {}).textContent,
                                              meText: (document.getElementById('bt-me-hptext') || {}).textContent }));
      await shot(page, 'battle-win-final');
      break;
    }
    await page.waitForTimeout(700);
  }
  const log = await page.evaluate(() => window.__log);
  console.log(JSON.stringify({ meStart, log, sawFinal }, null, 1));
  check(sawFinal, `no win after ${rounds} solves`);
  check(log.every(l => l.server.by === 'me' && l.onFoe), 'a solve damage number appeared on my Pokémon');
  check(log.every(l => l.meText === `HP ${meStart}/` + l.meText.split('/')[1]), 'my HP box changed during a run of solves');
  return { detail: `won in ${rounds + 1} solves; my HP stayed ${meStart}; final boxes ${JSON.stringify(sawFinal)}`,
           shots: [path.join(OUT, 'battle-win-final.png')] };
});

// An iPad-like context: touch only, so the board must move by taps.
async function ipadPage(page) {
  const ctx = await page.context().browser().newContext({ viewport: { width: 820, height: 1180 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
  return { ctx, p: await ctx.newPage() };
}

scenario('tap-move', 'iPad (touch): tap a piece, tap its square to move; promotion shows a picker', async page => {
  const { ctx, p } = await ipadPage(page);
  const errors = [];
  p.on('pageerror', e => errors.push(e.message));
  try {
    await signIn(p);
    await pickUser(p, env.VERIFY_PUZZLE_USER);
    await puzzleReady(p);
    check(await p.evaluate(() => TOUCH_BOARD), 'a touch screen should use tap-to-move');
    const sol = await p.evaluate(() => (puzzles[idx].line ? puzzles[idx].line[puzzles[idx].step] : puzzles[idx].solution_uci));
    const from = sol.slice(0, 2), to = sol.slice(2, 4);
    // Tap an empty square first: nothing is selected.
    await p.tap(`#board [data-square="${from}"]`);
    check(await p.locator('#board .tap-sel').count() === 1, 'tapping the piece did not select it');
    const dots = await p.locator('#board .tap-dot, #board .tap-cap').count();
    check(dots > 0, 'no legal-move markers shown');
    const shots = [await shot(p, 'tap-selected')];
    // Tapping the same piece again deselects.
    await p.tap(`#board [data-square="${from}"]`);
    check(await p.locator('#board .tap-sel').count() === 0, 'tapping the selected piece again did not deselect');
    await p.tap(`#board [data-square="${from}"]`);
    await p.tap(`#board [data-square="${to}"]`);
    await p.waitForFunction(() => puzzles.length === 0 || solved || attempts > 0 || (puzzles[idx] && puzzles[idx].status === 'solved') || /✓|Correct|Solved/i.test(document.getElementById('feedback').textContent), null, { timeout: 8000 })
      .catch(() => { throw new Fail('the tapped solution move was not judged'); });
    check(await p.locator('#board .tap-sel').count() === 0, 'selection stayed after the move');
    shots.push(await shot(p, 'tap-moved'));

    // Promotion: set up a pawn on the 7th rank (post-solve explore mode so nothing is judged).
    await p.evaluate(() => { solved = true; game.load('4k3/P7/8/8/8/8/8/4K3 w - - 0 1'); board.position(game.fen(), false); });
    await p.tap('#board [data-square="a7"]');
    await p.tap('#board [data-square="a8"]');
    check(await p.locator('#promo-picker button').count() === 4, 'the promotion picker did not show 4 pieces: ' + JSON.stringify(await p.evaluate(() => ({ waiting: !!(current && current.waiting), tapFrom, fen: game.fen(), solved, sel: document.querySelectorAll('#board .tap-sel').length, dots: document.querySelectorAll('#board .tap-dot').length }))));
    shots.push(await shot(p, 'tap-promotion'));
    await p.tap('#promo-picker button[data-promo="n"]');
    const last = await p.evaluate(() => game.history({ verbose: true }).pop());
    check(last && last.promotion === 'n', `promoted to ${last && last.promotion}, expected n`);
    check(await p.locator('#promo-picker').count() === 0, 'the picker stayed open');
    check(errors.length === 0, `page error: ${errors[0]}`);
    return { detail: `tapped ${from}->${to}, ${dots} markers, picker promoted to a knight`, shots };
  } finally { await ctx.close(); }
});

scenario('battle-fx', 'every attack type plays, lands (calls back) and cleans up after itself', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  const res = await page.evaluate(async () => {
    const arena = document.createElement('div');
    arena.className = 'bta'; arena.id = 'fx-test';
    arena.style.cssText = 'position:fixed;left:20px;top:20px;width:700px;height:250px;z-index:9999';
    document.body.appendChild(arena);
    const A = { x: 140, y: 170 }, B = { x: 540, y: 90 };
    const out = {};
    for (const t of 'efwgibnxchpdkr') {
      const t0 = performance.now();
      await new Promise(r => btaFx(arena, t, A, B, false, r));
      out[t] = { ms: Math.round(performance.now() - t0) };
    }
    await new Promise(r => setTimeout(r, 200));
    out.left = arena.querySelectorAll('.bta-fx, .bta-flashall').length;
    out.types = [1, 4, 7, 25, 94, 130, 150].map(id => btaTypeOf(id)).join('');
    arena.remove();
    return out;
  });
  check(res.left === 0, `${res.left} effect nodes left behind`);
  // The spotlight lifts the battle panel above a dimmed page, then puts everything back.
  const spot = await page.evaluate(async () => {
    const hud = document.getElementById('battle-hud');
    const arena = document.createElement('div'); arena.className = 'bta'; hud.appendChild(arena);
    const off = btaSpotlight(arena);
    await new Promise(r => setTimeout(r, 300));
    const on = { front: hud.classList.contains('bta-front'), dim: +getComputedStyle(document.querySelector('.bta-backdrop')).opacity };
    off();
    await new Promise(r => setTimeout(r, 500));
    const after = { front: hud.classList.contains('bta-front'), backdrops: document.querySelectorAll('.bta-backdrop').length };
    arena.remove();
    return { on, after };
  });
  check(spot.on.front && spot.on.dim > 0.9, `spotlight did not come on: ${JSON.stringify(spot.on)}`);
  check(!spot.after.front && spot.after.backdrops === 0, `spotlight did not clean up: ${JSON.stringify(spot.after)}`);
  check(res.types.slice(0, 5) === 'gfweh', `type lookups ${res.types}: expected gfweh...`);
  const slow = Object.entries(res).filter(([k, v]) => v && v.ms > 900);
  check(!slow.length, `too slow: ${JSON.stringify(slow)}`);
  // Screenshots of three moves mid-flight.
  const shots = [];
  for (const t of ['e', 'n', 'f']) {
    await page.evaluate(t => {
      const arena = document.createElement('div');
      arena.className = 'bta'; arena.id = 'fx-test';
      arena.style.cssText = 'position:fixed;left:20px;top:20px;width:700px;height:250px;z-index:9999';
      document.body.appendChild(arena);
      btaFx(arena, t, { x: 140, y: 170 }, { x: 540, y: 90 }, false, () => {});
    }, t);
    await page.waitForTimeout(260);
    shots.push(await shot(page, 'battle-fx-' + t));
    await page.waitForTimeout(700);
    await page.evaluate(() => document.getElementById('fx-test').remove());
  }
  return { detail: 'all 14 effects ran: ' + Object.entries(res).filter(([k, v]) => v && v.ms).map(([k, v]) => `${k}:${v.ms}ms`).join(' '), shots };
});

// --- Legendary Challenge ---------------------------------------------------------------------
// A real legendary foe is random, so this plants the quest in the throwaway database (never the
// real one) and then drives the page: checklist, claims, parent confirmation, throwing the ball.
const { execFileSync } = require('child_process');
const py = (code) => execFileSync('python3', ['-c', code, env.VERIFY_DB, env.VERIFY_BATTLE_USER], { encoding: 'utf8' }).trim();
const PY_HEAD = `
import sqlite3, sys
from datetime import datetime, timedelta, timezone
db, user = sys.argv[1], sys.argv[2]
c = sqlite3.connect(db)
uid = c.execute("SELECT id FROM users WHERE username = ?", (user,)).fetchone()[0]
`;
const PLANT_QUEST = PY_HEAD + `
c.execute("UPDATE battles SET status = 'fled' WHERE user_id = ? AND status = 'active'", (uid,))
c.execute("DELETE FROM legendary_tasks WHERE quest_id IN (SELECT id FROM legendary_quests WHERE user_id = ?)", (uid,))
c.execute("DELETE FROM legendary_quests WHERE user_id = ?", (uid,))
c.execute("DELETE FROM pokedex_catches WHERE user_id = ? AND pokemon_id = 145", (uid,))
now = datetime.now(timezone.utc); f = "%Y-%m-%dT%H:%M:%SZ"
cur = c.execute("INSERT INTO legendary_quests (user_id, pokemon_id, started_at, expires_at) VALUES (?, 145, ?, ?)",
                (uid, now.strftime(f), (now + timedelta(days=3)).strftime(f)))
for k in ["rapid", "puzzle_streak", "endgame_streak", "opening_train", "flawless"]:
    c.execute("INSERT INTO legendary_tasks (quest_id, task) VALUES (?, ?)", (cur.lastrowid, k))
c.commit()
`;
const TICK_FLAWLESS = PY_HEAD + `
c.execute("UPDATE legendary_tasks SET status = 'confirmed' WHERE task = 'flawless' AND quest_id IN "
          "(SELECT id FROM legendary_quests WHERE user_id = ? AND status = 'active')", (uid,))
c.commit()
`;
const dismissPopups = async page => {
  await page.evaluate(() => document.querySelectorAll('body > div[role=status]').forEach(d => d.click()));
  await page.waitForFunction(() => !document.querySelector('body > div[role=status]'), null, { timeout: 12000 });
};

const dismissCatch = async page => {
  await page.evaluate(() => dismissCatchPopups());
  await page.waitForFunction(() => !document.querySelector('body > div.catch-popup'), null, { timeout: 12000 });
};

scenario('legendary-flow', 'Legendary Challenge: banner + link on the main page, checklist, PIN and catch on the profile page', async page => {
  py(PLANT_QUEST);
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  await page.click('#tab-battle');
  await page.waitForSelector('#legend-card.on', { timeout: 10000 }).catch(() => { throw new Fail('the challenge link did not appear on the Battle tab'); });
  const shots = [];

  // Main page: only a banner and a one-line link. No checklist, no claim buttons, no ball.
  const strip = await page.locator('#legend-card').innerText();
  check(/Zapdos/.test(strip) && /0 of 5 done/.test(strip), `the link line says "${strip}"`);
  check((await page.getAttribute('#legend-card a', 'href')) === `/player/${user}#legendary`, 'the link should go to the profile checklist');
  check(await page.locator('#legend-card [data-claim], #lg-throw, #legend-card .lg-row').count() === 0, 'the main page must not hold the checklist or the ball');
  check(await page.locator('#tab-battle.legend-live').count() === 1, 'the Battle tab should carry the gold marker');
  await page.evaluate(() => showLegendAppear(legendQuest));
  await page.waitForFunction(() => /A wild Zapdos appeared!/.test(document.body.innerText), null, { timeout: 5000 });
  await page.waitForFunction(() => { const i = document.querySelector('.lg-appear img'); return i && i.complete && i.naturalWidth > 0; }, null, { timeout: 5000 })
    .catch(() => { throw new Fail('the legendary sprite did not load in the "appeared" banner'); });
  check(/profile page/.test(await page.locator('body > div[role=status]').innerText()), 'the banner should point at the profile page');
  shots.push(await shot(page, 'legendary-appear'));
  await dismissPopups(page);
  shots.push(await shot(page, 'legendary-main-link'));

  // Follow the link to the profile page: that is where the whole challenge happens.
  await page.click('#legend-card a');
  await page.waitForSelector('#legendary #lg-throw', { timeout: 10000 }).catch(() => { throw new Fail('no checklist on the profile page'); });
  check(await page.locator('#legendary [data-claim]').count() === 4, 'four tasks should be claimable');
  check(await page.locator('#lg-throw').isDisabled(), 'the ball must not be throwable at the start');
  check(/5 tasks left/.test(await page.locator('#lg-throw').innerText()), `button says "${await page.locator('#lg-throw').innerText()}"`);
  shots.push(await shot(page, 'legendary-profile-checklist'));

  // The player claims four tasks; none counts yet.
  for (const [i, k] of ['rapid', 'puzzle_streak', 'endgame_streak', 'opening_train'].entries()) {
    await page.click(`#legendary [data-claim="${k}"]`);
    await page.waitForFunction(n => document.querySelectorAll('#legendary .lg-wait').length === n, i + 1, { timeout: 5000 });
  }
  check(/0 of 5 done/.test(await page.locator('#legendary').innerText()), 'a claim must not count before a parent confirms');
  check(await page.locator('#lg-throw').isDisabled(), 'still not throwable');

  // A parent types the PIN on this page: a wrong PIN is refused, the right one works.
  await page.fill('#lg-pin', '0000');
  await page.click('#lg-confirm-all');
  await page.waitForFunction(() => /Wrong parent PIN/.test(document.getElementById('lg-msg').textContent), null, { timeout: 5000 })
    .catch(() => { throw new Fail('a wrong PIN was not refused'); });
  check(/0 of 5 done/.test(await page.locator('#legendary').innerText()), 'a wrong PIN must not confirm anything');
  await page.fill('#lg-pin', env.VERIFY_PIN);
  await page.click('#lg-confirm-all');
  await page.waitForFunction(() => /4 of 5 done/.test(document.getElementById('legendary').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('the parent PIN did not confirm the tasks'); });
  shots.push(await shot(page, 'legendary-parent'));

  // The flawless-battle task ticks by itself (the win logic itself is covered by the unit tests).
  py(TICK_FLAWLESS);
  await page.reload();
  await page.waitForSelector('#lg-throw:not([disabled])', { timeout: 10000 }).catch(() => { throw new Fail('the ball stayed locked with all five done'); });
  check(/35% chance/.test(await page.locator('#lg-throw').innerText()), `button says "${await page.locator('#lg-throw').innerText()}"`);
  await page.waitForTimeout(500);
  shots.push(await shot(page, 'legendary-ready'));

  // The broke-free popup, on demand (the real throw is random).
  await page.evaluate(() => showBrokeFree(legendQuest.pokemon, 0.65));
  await page.waitForFunction(() => /broke free/.test(document.body.innerText), null, { timeout: 5000 });
  await page.waitForTimeout(1900);
  shots.push(await shot(page, 'legendary-broke-free'));
  await dismissCatch(page);

  // Throw until caught on this page: never more than 3 tries, each miss raises the chance.
  let tries = 0, caught = false; const chances = [];
  while (!caught && tries < 3) {
    chances.push(((await page.locator('#lg-throw').innerText()).match(/(\d+)% chance/) || [])[1]);
    await page.click('#lg-throw');
    tries++;
    await page.waitForSelector('body > div.catch-popup', { timeout: 5000 });
    if (tries === 1) { await page.waitForTimeout(2800); shots.push(await shot(page, 'legendary-throw-result')); }
    await dismissCatch(page);
    caught = await page.locator('#legendary').isHidden();
  }
  check(caught, `not caught after ${tries} tries (the 3rd must always catch)`);
  check(chances.every((c, i) => i === 0 || Number(c) > Number(chances[i - 1])), `chance did not rise after a miss: ${chances}`);
  await page.waitForSelector('#dex-grid .dex-card[data-id="145"]', { timeout: 8000 }).catch(() => { throw new Fail('the caught Zapdos did not show in the Pokédex'); });
  shots.push(await shot(page, 'legendary-caught-dex'));
  const dex = await page.evaluate(async u => (await (await fetch(`/api/db/users/${u}/pokedex/145`)).json()).count, user);
  check(dex === 1, `Zapdos should be in the Pokédex once, found ${dex}`);

  // Back on the main page the link and the gold marker are gone.
  await page.goto(`${BASE}/`);
  await pickUser(page, user);
  await page.click('#tab-battle');
  await page.waitForTimeout(800);
  check(await page.locator('#legend-card.on').count() === 0 && await page.locator('#tab-battle.legend-live').count() === 0,
        'the link and the marker should be gone once it is caught');
  return { detail: `caught Zapdos on the profile page, try ${tries} (chances ${chances.join('%, ')}%)`, shots };
});

// --- runner -----------------------------------------------------------------------------------

// --- World Tour ------------------------------------------------------------------------------
// Progress is derived from real training rows, so this plants solved puzzles and won battles in the
// throwaway database (never the real one), then drives the world map: markers, hidden masters,
// accepting a request, the reward screen paying once, the seal, the passport and the credits.
const RESET_TOUR = PY_HEAD + `
for t in ("tour_player", "tour_requests", "tour_stamps", "tour_homework", "tour_cash", "rating_history"):
    c.execute("DELETE FROM %s WHERE user_id = ?" % t, (uid,))
c.execute("INSERT OR REPLACE INTO player_ratings (user_id, rating, rd, updated_at) VALUES (?, 1500, 50, datetime('now'))", (uid,))   # below every rating tier
c.commit()
`;
const PLANT_RATING = PY_HEAD + `
c.execute("INSERT OR REPLACE INTO player_ratings (user_id, rating, rd, updated_at) VALUES (?, 2300, 50, datetime('now'))", (uid,))
c.commit()
`;
const PLANT_LICHESS = PY_HEAD + `
import random
for i in range(3):
    lid = "tour%s" % random.random()
    c.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes, openings) VALUES (?, ?, 'e2e4 e7e5', 2000, 90, 'master masterVsMaster middlegame', '')", (lid, "tour-fen-" + lid))
    cur = c.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, lichess_id, status) VALUES (?, ?, 'e2e4', ?, 'battle')", (uid, "tour-%s" % lid, lid))
    c.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, hinted) VALUES (?, ?, 1, 1000, 1, 0)", (uid, cur.lastrowid))
c.commit()
`;
const COUNT_TOUR = PY_HEAD + `
q = lambda sql: c.execute(sql, (uid,)).fetchone()[0]
print(q("SELECT COUNT(*) FROM tour_stamps WHERE user_id = ?"),
      q("SELECT COUNT(*) FROM partner_food WHERE user_id = ?"),
      q("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ? AND puzzle_id IS NULL AND pokemon_id IN (52, 81, 109, 100)"))
`;

scenario('world-tour', 'World Tour: masters on a world map, hidden masters, accept a request, rewards pay once, seal, passport, credits', async page => {
  py(RESET_TOUR);
  const base = py(COUNT_TOUR).split(' ').map(Number);     // the copy already holds other scenarios' food and catches
  const gained = () => py(COUNT_TOUR).split(' ').map((n, i) => Number(n) - base[i]).join(' ');
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  check((await page.getAttribute('#user-tour-link', 'href')) === `/tour/${user}`, 'the main page should link to the World Tour');
  const shots = [];

  await page.goto(`${BASE}/tour/${user}?view=route`);
  await page.waitForFunction(() => document.querySelectorAll('#tour-map [data-key]:not([data-key="seattle"])').length === 38, null, { timeout: 10000 })
    .catch(() => { throw new Fail('the map did not show its 38 stops'); });
  check(await page.locator('#tour-map [data-key] image').count() === 15, 'the 15 open stops should show a portrait, the 23 hidden ones a question mark');
  let panel = await page.locator('#tour-panel').innerText();
  check(/Your tour/.test(panel) && /0 of 38 seals/.test(panel), `the panel says "${panel.slice(0, 120)}"`);
  shots.push(await shot(page, 'tour-world'));

  // A master: tap the marker, see the requests, accept one.
  await page.locator('#tour-map [data-key="fischer"]').click();
  await page.waitForFunction(() => /Bobby Fischer/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  panel = await page.locator('#tour-panel').innerText();
  check(/Solve 3 puzzles rated 1900\+/.test(panel) && /master vs master games/.test(panel), `Fischer's requests are missing: "${panel.slice(0, 200)}"`);
  check(/Did you know/.test(panel) && /Solve 3 puzzles rated 1900\+/.test(panel), `Fischer's story or fun fact is missing: \"${panel.slice(0, 300)}\"`);
  shots.push(await shot(page, 'tour-master'));

  // Rating-gated stops show only a hint until the Puzzle Battle rating reaches their tier; then they appear.
  await page.locator('#tour-map [data-key="secret20"]').click();
  await page.waitForFunction(() => /hidden master/i.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  panel = await page.locator('#tour-panel').innerText();
  check(/Puzzle Battle rating of 1900/.test(panel) && !/Morphy/.test(panel), `a rating-locked stop should only show its hint: "${panel.slice(0, 200)}"`);
  shots.push(await shot(page, 'tour-rating-locked'));
  py(PLANT_RATING);
  await page.reload();
  await page.waitForFunction(() => document.querySelectorAll('#tour-map [data-key] image').length === 33, null, { timeout: 10000 })
    .catch(() => { throw new Fail('a Puzzle Battle rating of 2300 should open every rating tier (33 portraits)'); });

  // A place of interest is a stop like any master.
  await page.locator('#tour-map [data-key="giza"]').click();
  await page.waitForFunction(() => /Great Pyramid of Giza/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  panel = await page.locator('#tour-panel').innerText();
  check(/Wonder of the world/.test(panel) && /Did you know/.test(panel), `the Great Pyramid should show its story: \"${panel.slice(0, 200)}\"`);
  shots.push(await shot(page, 'tour-place'));

  // The partner Pokémon is on the map and hops to the stop that was just picked.
  check(await page.locator('#tour-map .t-partner image').count() === 1, 'the partner Pokémon should stand on the map');
  await page.waitForFunction(() => !document.querySelector('#tour-map .pp-body.moving'), null, { timeout: 8000 })
    .catch(() => { throw new Fail('the partner never stopped hopping'); });
  const where = await page.evaluate(() => [document.querySelector('#tour-map .t-partner').getAttribute('transform'),
                                           document.querySelector('#tour-map [data-key="giza"]').getAttribute('transform')]);
  check(where[0] === where[1], `the partner should stand at the Great Pyramid, got ${where[0]} vs ${where[1]}`);
  shots.push(await shot(page, 'tour-partner'));
  await page.locator('#tour-map [data-key="fischer"]').click();

  // A hidden master shows only a hint.
  await page.locator('#tour-map [data-key="secret15"]').click();
  await page.waitForFunction(() => /hidden master/i.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  panel = await page.locator('#tour-panel').innerText();
  check(/Earn 3 passport seals/.test(panel) && !/Rozman/.test(panel), `the hidden master should only show a hint: "${panel.slice(0, 200)}"`);
  shots.push(await shot(page, 'tour-hidden'));

  // Accept; the progress starts at zero.
  await page.locator('#tour-map [data-key="fischer"]').click();
  await page.click('[data-accept="fischer:0"]');
  await page.waitForFunction(() => /0 \/ 3/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('accepting did not start the request at 0 / 3'); });
  const vb0 = await page.getAttribute('#tour-map', 'viewBox');
  await page.click('#tour-zin');
  check((await page.getAttribute('#tour-map', 'viewBox')) !== vb0, 'zoom in should change the view');
  await page.click('#tour-home');

  // Enough training: the reward screen, one bag of food, however often the page is opened.
  py(PLANT_LICHESS);
  await page.reload();
  await page.waitForSelector('#tour-modal:not([hidden]) #tour-modal-close', { timeout: 10000 })
    .catch(() => { throw new Fail('finishing a request did not open the reward screen'); });
  check(/request complete/i.test(await page.locator('#tour-modal-box').innerText()), 'the reward screen should say the request is complete');
  await page.waitForTimeout(800);
  shots.push(await shot(page, 'tour-reward'));
  await page.click('#tour-modal-close');
  await page.reload(); await page.reload();
  check(await page.locator('#tour-modal:not([hidden])').count() === 0, 'the reward screen should show only once');
  check(gained() === '0 0 0', `stamps/food/catches gained after reloads should be (the first request pays nothing) "0 1 0", got "${gained()}"`);

  // The second request finishes the master: a themed Pokémon and the seal.
  await page.locator('#tour-map [data-key="fischer"]').click();
  await page.click('[data-accept="fischer:1"]');
  await page.waitForFunction(() => /0 \/ 3/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  py(PLANT_LICHESS);
  await page.reload();
  await page.waitForSelector('#tour-modal:not([hidden]) .stamp', { timeout: 10000 })
    .catch(() => { throw new Fail('earning the seal did not show it'); });
  check(/bobby fischer seal/i.test(await page.locator('#tour-modal-box').innerText()), 'the reward screen should name the seal');
  await page.waitForFunction(() => { const i = document.querySelector('#tour-modal-box .m-prize img'); return i && i.complete && i.naturalWidth > 0; }, null, { timeout: 8000 })
    .catch(() => { throw new Fail('the reward Pokémon picture did not load'); });
  await page.waitForTimeout(800);
  shots.push(await shot(page, 'tour-seal'));
  await page.click('#tour-modal-close');
  await page.reload();
  check(gained() === '1 0 1', `stamps/food/catches gained should be "1 1 1", got "${gained()}"`);
  check(/1\/38/.test(await page.locator('#tour-stamp-count').innerText()), 'the passport count should be 1/38');

  await page.click('#tour-passport-btn');
  await page.waitForSelector('#tour-modal:not([hidden]) .pp-grid');
  check(await page.locator('.pp-page:not(.lock)').count() === 1 && await page.locator('.pp-page.lock').count() === 37, 'the passport should show one seal and 37 empty pages');
  shots.push(await shot(page, 'tour-passport'));
  await page.click('#tour-modal-close');

  await page.click('#tour-credits-btn');
  await page.waitForSelector('#tour-modal:not([hidden]) .cr-list a');
  check(await page.locator('.cr-list a').count() === 38 && /Wikimedia/.test(await page.locator('#tour-modal-box').innerText()), 'the credits should list all 38 photos');
  shots.push(await shot(page, 'tour-credits'));
  return { detail: 'world map, hidden masters, request, reward once, seal, passport and credits all work', shots };
});

scenario('tour-homework', 'World Tour: a homework request is reported by the player and counts only after a parent confirms with the PIN', async page => {
  py(RESET_TOUR);
  py(PLANT_RATING);     // Einstein is in the 2000 rating tier
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  const shots = [];
  await page.goto(`${BASE}/tour/${user}?view=route`);
  await page.waitForSelector('#tour-map [data-key="einstein"]', { timeout: 10000 });
  for (let i = 0; i < 4; i++) await page.click('#tour-zin');     // Europe is crowded at world zoom: spread the markers
  await page.locator('#tour-map [data-key="einstein"]').click();
  await page.waitForFunction(() => /Albert Einstein/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  check(/Finish this week's math homework/.test(await page.locator('#tour-panel').innerText()), 'Einstein should ask for math homework');
  await page.click('[data-accept="einstein:1"]');
  await page.waitForSelector('[data-hw="einstein:1"]', { timeout: 5000 }).catch(() => { throw new Fail('an accepted homework request should offer the "I did my homework" button'); });
  await page.click('[data-hw="einstein:1"]');
  await page.waitForSelector('#hw-pin', { timeout: 5000 }).catch(() => { throw new Fail('reporting homework should show the parent box'); });
  let panel = await page.locator('#tour-panel').innerText();
  check(/Waiting for a parent/.test(panel) && /0 \/ 1/.test(panel) && await page.locator('[data-hw="einstein:1"]').count() === 0,
        `the report should wait for a parent and not count yet: "${panel.slice(0, 300)}"`);
  shots.push(await shot(page, 'tour-homework-waiting'));

  // A wrong PIN is refused and nothing counts; the right one confirms.
  let alerted = '';
  page.once('dialog', d => { alerted = d.message(); d.accept(); });
  await page.fill('#hw-pin', '0000x');
  await page.click('[data-hwres$=":confirm"]');
  await page.waitForTimeout(600);
  check(/Wrong parent PIN/.test(alerted), `a wrong PIN should be refused, got "${alerted}"`);
  check(/0 \/ 1/.test(await page.locator('#tour-panel').innerText()), 'a wrong PIN must not count the homework');
  await page.fill('#hw-pin', env.VERIFY_PIN);
  await page.click('[data-hwres$=":confirm"]');
  await page.waitForFunction(() => /Done/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('the right PIN did not finish the weekly homework request'); });
  check(await page.locator('#hw-pin').count() === 0, 'the parent box should go away once nothing is waiting');
  shots.push(await shot(page, 'tour-homework-confirmed'));
  return { detail: 'homework is reported, refused with a wrong PIN, finished after the right PIN', shots };
});

scenario('tour-report', 'World Tour: a real-world request is reported, confirmed with the PIN, and its $1 prize is marked paid by a parent', async page => {
  py(RESET_TOUR);
  py(PLANT_RATING);     // Lovelace is in the 2000 rating tier
  const user = env.VERIFY_BATTLE_USER;     // alex: the Python request is his
  await signIn(page);
  await pickUser(page, user);
  const shots = [];
  await page.goto(`${BASE}/tour/${user}?view=route`);
  await page.waitForSelector('#tour-map [data-key="lovelace"]', { timeout: 10000 });
  for (let i = 0; i < 4; i++) await page.click('#tour-zin');
  await page.mouse.move(400, 600); await page.mouse.down(); await page.mouse.move(600, 640, { steps: 8 }); await page.mouse.up();     // London sits west of Einstein: pan it into view
  await page.locator('#tour-map [data-key="lovelace"]').click();
  await page.waitForFunction(() => /Ada Lovelace/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 });
  let panel = await page.locator('#tour-panel').innerText();
  check(/Complete a Python program/.test(panel) && /\$1, paid by a parent/.test(panel), `Lovelace should ask alex for a Python program and show the $1 prize: "${panel.slice(0, 300)}"`);
  await page.click('[data-accept="lovelace:1"]');
  await page.waitForSelector('[data-hw="lovelace:1"]', { timeout: 5000 }).catch(() => { throw new Fail('an accepted real-world request should offer the "I did it" button'); });
  await page.click('[data-hw="lovelace:1"]');
  await page.waitForSelector('#hw-pin', { timeout: 5000 }).catch(() => { throw new Fail('reporting should show the parent box'); });
  panel = await page.locator('#tour-panel').innerText();
  check(/Waiting for a parent/.test(panel) && /0 \/ 1/.test(panel), `the report should wait for a parent: "${panel.slice(0, 300)}"`);
  shots.push(await shot(page, 'tour-report-waiting'));
  await page.fill('#hw-pin', env.VERIFY_PIN);
  await page.click('[data-hwres$=":confirm"]');
  await page.waitForSelector('[data-cashpaid]', { timeout: 5000 }).catch(() => { throw new Fail('a confirmed real-world request should show "Pay $1" to the parent'); });
  panel = await page.locator('#tour-panel').innerText();
  check(/Done/.test(panel) && /\$1/.test(panel) && /Pay \$1/.test(panel), `the request should be done with a $1 prize owed: "${panel.slice(0, 400)}"`);
  shots.push(await shot(page, 'tour-report-cash-owed'));
  await page.getByRole('button', { name: 'Great!' }).click();     // the "Request complete" screen shows the $1 first
  await page.fill('#hw-pin', env.VERIFY_PIN);
  await page.click('[data-cashpaid]');
  await page.waitForFunction(() => !document.querySelector('[data-cashpaid]'), null, { timeout: 5000 })
    .catch(() => { throw new Fail('marking the prize paid should clear it from the parent box'); });
  return { detail: 'a Python request is reported, confirmed with the PIN, and its $1 is marked paid', shots };
});

// ---- v2.0: team slots, daily treasure and team battles ----
const RESET_V2 = PY_HEAD + `
c.execute("UPDATE battles SET status = 'fled' WHERE user_id = ? AND status = 'active'", (uid,))
for t in ("team_slots", "treasure_keys", "treasure_claims", "treasure_chests", "treasure_items", "treasure_equipped", "treasure_days", "treasure_config", "treasure_player", "combodex"):
    c.execute("DELETE FROM %s WHERE user_id = ?" % t, (uid,))
# Puzzles solved earlier in this run must not count toward today's Fischer Chess key.
c.execute("UPDATE puzzle_attempts SET created_at = datetime(created_at, '-3 days') WHERE user_id = ?", (uid,))
c.commit()
`;
const apiGet = (page, p) => page.evaluate(async u => (await fetch(u)).json(), p);
const apiSend = (page, method, p, body) => page.evaluate(async ([m, u, b]) => {
  const r = await fetch(u, { method: m, headers: { 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
  return { ok: r.ok, status: r.status, body: await r.json() };
}, [method, p, body]);

scenario('team-battle', 'Team: choose two teammates, fight with all three, Team Power fills in three solves and the next solve is a team attack played in the arena, ComboDex records it', async page => {
  py(RESET_V2);
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  await page.waitForSelector('#team-strip .tm-card', { timeout: 15000 });
  const shots = [];
  // Fill the two empty slots from the Pokédex through the page.
  await page.click('#tm-manage');
  for (const slot of ['chesscom', 'chesstempo']) {
    await page.click(`[data-pick="${slot}"]`);
    const id = await page.evaluate(() => TEAM.candidates.find(c => !c.slot).pokemon_id);
    await page.click(`[data-assign="${id}"]`);
    await page.waitForFunction(s => TEAM.slots.find(x => x.slot === s).pokemon, slot, { timeout: 5000 });
  }
  shots.push(await shot(page, 'team-manage'));
  await page.keyboard.press('Escape');
  check(await page.locator('#team-strip .tm-spr').count() === 3, 'the strip should show three teammates');
  check(/Fischer Chess/.test(await page.locator('#team-strip').innerText()) && /Chess\.com/.test(await page.locator('#team-strip').innerText()) && /ChessTempo/.test(await page.locator('#team-strip').innerText()), 'each slot is labeled');
  shots.push(await shot(page, 'team-strip'));

  await page.click('#tab-battle');
  await page.waitForSelector('#bt-start', { state: 'visible', timeout: 10000 });
  await page.click('#bt-start');
  await page.waitForFunction(() => battleState && battleState.status === 'active', null, { timeout: 10000 });
  await page.waitForSelector('#bt-arena.team', { timeout: 5000 }).catch(() => { throw new Fail('the arena should show the whole team'); });
  const imgs = await page.evaluate(() => ['bt-me-img', 'bt-mate1-img', 'bt-mate2-img'].map(id => !!document.getElementById(id)));
  check(imgs.every(Boolean), `all three teammates must be drawn: ${imgs}`);
  check(await page.locator('#bt-me-hpbar .bt-hp').count() === 1, 'there must be one shared HP bar');
  let txt = await page.locator('#tm-battle').innerText();
  check(/Team Power/.test(txt) && /3 more solves to fill it/.test(txt), `a new battle starts with an empty Team Power meter: ${txt}`);
  check(await page.locator('#tm-battle .tm-pip.on').count() === 0 && await page.locator('#tm-battle .tm-pip').count() === 3, 'three empty pips');
  check(await page.locator('[data-mode]').count() === 0, 'there is nothing to choose: no Save, Pair or Trio buttons');
  shots.push(await shot(page, 'team-battle-start'));

  // Three solves fill the meter. Every solve offers a Watch button and nothing plays by itself.
  const hp0 = await page.evaluate(() => battleState.foe.cur_hp);
  let lastId = null;
  for (let k = 1; k <= 3; k++) {
    await page.click('#bt-puzzle');
    await page.waitForFunction(id => puzzles.length && puzzles[0].battle && puzzles[0].id !== id, lastId, { timeout: 15000 });
    await puzzleReady(page);
    lastId = (await state(page)).id;
    await solveBattle(page);
    await page.waitForFunction(n => battleState.power === n, k, { timeout: 5000 }).catch(() => { throw new Fail(`solve ${k} should fill pip ${k}`); });
    const hit = await page.evaluate(() => ({ foe: battleState.foe.cur_hp, dmg: battleState.last.damage, combo: !!battleState.last.combo }));
    check(!hit.combo, `no team attack before the meter is full: ${JSON.stringify(hit)}`);
    await page.waitForSelector('#tm-watch-btn', { timeout: 5000 }).catch(() => { throw new Fail('even a single attack should offer a Watch button'); });
    check(/Watch attack/.test(await page.locator('#tm-watch-btn').innerText()), 'a normal attack is called "Watch attack"');
    check(await page.locator('#bt-arena .bta-fx, #bt-arena .bta-dmg').count() === 0, 'the attack must wait for the Watch button');
    await page.waitForTimeout(500);
  }
  check(await page.evaluate(() => battleState.foe.cur_hp) < hp0, 'the opponent lost HP right away');
  txt = await page.locator('#tm-battle').innerText();
  check(/FULL! Your next solve is a team attack/.test(txt) && await page.locator('#tm-battle .tm-pip.on').count() === 3, `a full meter says so: ${txt}`);
  shots.push(await shot(page, 'team-battle-full'));

  // The fourth solve is the team attack. It plays in the arena when the player taps Watch.
  await page.click('#bt-puzzle');
  await page.waitForFunction(id => puzzles.length && puzzles[0].battle && puzzles[0].id !== id, lastId, { timeout: 15000 });
  await puzzleReady(page);
  await solveBattle(page);
  await page.waitForFunction(() => battleState.last && battleState.last.combo, null, { timeout: 5000 }).catch(() => { throw new Fail('a full meter should fire a team attack on the next solve'); });
  const after = await page.evaluate(() => ({ name: battleState.last.combo.name, power: battleState.power, members: battleState.last.combo.members.length, status: battleState.status }));
  check(after.members === 3 && after.power === 0, `the team attack uses everyone and empties the meter: ${JSON.stringify(after)}`);
  await page.waitForSelector('#tm-watch-btn', { timeout: 5000 });
  check((await page.locator('#tm-watch-btn').innerText()).includes(after.name), 'the Watch button names the team attack');
  check(await page.locator('#bt-arena .tmx, #bt-arena .bta-fx').count() === 0, 'the attack must not play until the player taps Watch');
  await page.click('#tm-watch-btn');
  await page.waitForFunction(() => document.querySelectorAll('#bt-arena .bta-fx').length >= 3, null, { timeout: 4000 })
    .catch(() => { throw new Fail('every teammate should fire its own move in the arena'); });
  await page.waitForTimeout(1500);
  shots.push(await shot(page, 'team-battle-combo'));
  check(await page.locator('#tm-watch, .tw-card').count() === 0, 'the team attack plays in the battle screen, not in a pop-up');
  await page.waitForFunction(() => document.querySelectorAll('#bt-arena .bta-fx, #bt-arena .tmx').length === 0, null, { timeout: 6000 })
    .catch(() => { throw new Fail('the effects should clean up after themselves'); });
  check(await page.locator('#bt-puzzle').isEnabled(), 'the next puzzle must stay playable');
  check(await page.locator('#tm-watch-btn').count() === 1, 'the attack can be watched again');

  // ComboDex: one discovery, the rest silhouettes.
  const dex = await apiGet(page, `/api/db/users/${user}/combodex`);
  check(dex.found === 1 && dex.effects.filter(e => e.found).length + dex.team_strikes.length === 1, `exactly one discovery: ${dex.found}`);
  await page.click('#tm-dex2');
  await page.waitForSelector('#dex-modal .dx.found', { timeout: 5000 });
  check(await page.locator('#dex-modal .dx:not(.found)').count() > 10 && /Undiscovered/.test(await page.locator('#dex-modal').innerText()), 'undiscovered attacks show as silhouettes');
  shots.push(await shot(page, 'combodex'));
  return { detail: `lead + 2 teammates, one HP bar, Team Power filled, then ${after.name} fired in the arena; one ComboDex entry`, shots };
});

// ---- v2.1: Find the Threat ----
const THREAT_FEN = 'r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 ';   // + move number
const PLANT_THREATS = PY_HEAD + `
import json
pgn = '[Event "Threat test"]\\n[White "w"]\\n[Black "b"]\\n\\n1. e4 e5 2. Qh5 Nc6 3. Bc4 *\\n'
c.execute("DELETE FROM puzzle_threats WHERE user_id = ?", (uid,))
c.execute("DELETE FROM puzzles WHERE user_id = ? AND reason = 'threat-test'", (uid,))
gid = c.execute("INSERT INTO games (user_id, pgn, white, black, event, date) VALUES (?, ?, 'w', 'b', 'Threat test', '2026.12.28')", (uid, pgn)).lastrowid
ids = []
for n, kind in ((3, 'threat'), (4, 'quiet'), (5, 'threat'), (6, 'skip')):
    pid = c.execute("INSERT INTO puzzles (user_id, game_id, fen, best_move_uci, best_move_san, reason, drop_cp, move_number, turn, status) "
                    "VALUES (?, ?, ?, 'd8e7', 'Qe7', 'threat-test', 300, 3, 'black', 'active')", (uid, gid, "${THREAT_FEN}" + str(n))).lastrowid
    c.execute("INSERT INTO puzzle_threats (puzzle_id, user_id, kind, reason, last_uci, last_san, threat_uci, threat_san, ok_uci, gain_cp, asked) "
              "VALUES (?, ?, ?, ?, 'f1c4', 'Bc4', ?, ?, ?, 900, 1)", (pid, uid, kind, 'unclear' if kind == 'skip' else None, 'h5f7' if kind == 'threat' else None,
              'Qxf7#' if kind == 'threat' else None, 'h5f7' if kind == 'threat' else None))
    ids.append(pid)
c.commit()
print(json.dumps(ids))
`;
const jumpTo = (page, id) => page.evaluate(id => { idx = puzzles.findIndex(p => p.id === id); loadPuzzle(); }, id);
// The same path a finished drag takes (onDrop -> attemptMove), then the board redraw.
const dropMove = (page, a, b) => page.evaluate(([a, b]) => { const r = onDrop(a, b); board.position(game.fen()); return r || null; }, [a, b]);
const thCard = page => page.locator('#threat-card').innerText();

scenario('threat-check', 'Find the Threat: the question replaces the prompt, a wrong answer shows the threat, the board comes back for normal solving, nothing is scored, it is never asked twice', async page => {
  const ids = JSON.parse(py(PLANT_THREATS));
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await puzzleReady(page);
  check(await page.evaluate(ids => ids.every(id => puzzles.some(p => p.id === id)), ids), 'the planted puzzles are in the queue');
  const shots = [];
  // 1. The question.
  await jumpTo(page, ids[0]);
  await page.waitForFunction(() => threat, null, { timeout: 5000 }).catch(() => { throw new Fail('a selected puzzle should ask the threat question'); });
  const q = await thCard(page);
  check(/Move White/.test(q) && /What is White threatening\?/.test(q) && /White just played Bc4\./.test(q) && /No immediate threat/.test(q), `question text: ${q}`);
  check(await page.evaluate(() => ['hint-btn', 'cand-btn', 'engine-btn'].every(id => document.getElementById(id).disabled)), 'Hint, Candidates and Engine are off during the question');
  check(await page.locator('#board .last-move').count() === 2, 'the last move is highlighted');
  check(await page.evaluate(() => board.orientation()) === 'black', 'the player keeps their side at the bottom');
  check(await page.locator('#chat-input').getAttribute('placeholder') === 'Your move as White', 'typed input is for the opponent');
  shots.push(await shot(page, 'threat-question'));
  // A black piece is not an answer.
  check(await dropMove(page, 'e8', 'e7') === 'snapback', 'a black piece snaps back');
  check(/Try a white piece/.test(await thCard(page)), 'tapping a black piece says to try a white one');
  check(await page.evaluate(() => !!threat), 'the question stays open');
  // 2. Wrong answers ask again; the third shows the threat.
  await dropMove(page, 'g1', 'f3');
  await page.waitForFunction(() => /Try again/.test(document.getElementById('threat-card').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('a wrong answer should ask again'); });
  check(await page.evaluate(() => !!threat && game.fen() === threat.fen), 'the question stays open on the same practice board');
  check(!/Qxf7/.test(await thCard(page)), 'nothing is revealed while it asks again');
  shots.push(await shot(page, 'threat-try-again'));
  await page.click('#th-none');
  await page.waitForFunction(() => /One more try/.test(document.getElementById('threat-card').innerText), null, { timeout: 5000 });
  await dropMove(page, 'd2', 'd3');
  await page.waitForFunction(() => !threat, null, { timeout: 5000 }).catch(() => { throw new Fail('the third wrong answer should end the question'); });
  const res = await thCard(page);
  check(/Not quite\./.test(res) && /The threat was Qxf7#/.test(res), `the third wrong answer shows the threat: ${res}`);
  const st = await page.evaluate(() => ({ fen: game.fen(), turn: game.turn(), hint: document.getElementById('hint-btn').disabled, att: attempts }));
  check(st.fen === THREAT_FEN + '3' && st.turn === 'b' && !st.hint && st.att === 0, `the original puzzle comes back for Black: ${JSON.stringify(st)}`);
  check(await page.locator('#board .threat-flash').count() === 2, 'the threat move flashes on the board');
  shots.push(await shot(page, 'threat-wrong'));
  const rows = JSON.parse(py(PY_HEAD + `
import json
print(json.dumps([c.execute("SELECT COUNT(*) FROM puzzle_attempts WHERE puzzle_id = ?", (${ids[0]},)).fetchone()[0],
                  c.execute("SELECT answer, correct FROM puzzle_threats WHERE puzzle_id = ?", (${ids[0]},)).fetchone()]))
`));
  check(rows[0] === 0 && rows[1][0] === 'g1f3' && rows[1][1] === 0, `no puzzle attempt, the answer is recorded: ${JSON.stringify(rows)}`);
  // Normal solving works right away; the result line goes on the first real move.
  await dropMove(page, 'd8', 'e7');
  await page.waitForFunction(() => solved, null, { timeout: 5000 }).catch(() => { throw new Fail('the real move should solve the puzzle as usual'); });
  check(await page.locator('#threat-card').isHidden(), 'the result line clears on the first real move');
  // 3. Never asked twice.
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await puzzleReady(page);
  // 4. Quiet position: No immediate threat is graded.
  await jumpTo(page, ids[1]);
  await page.waitForFunction(() => threat, null, { timeout: 5000 });
  await page.click('#th-none');
  await page.waitForFunction(() => !threat, null, { timeout: 5000 });
  check(/✓ Correct!/.test(await thCard(page)) && /no immediate threat/.test(await thCard(page)), 'a right No immediate threat says Correct');
  // 5. Pending survives navigation; a typed answer works.
  await jumpTo(page, ids[2]);
  await page.waitForFunction(() => threat, null, { timeout: 5000 });
  await page.click('#next-btn');
  await jumpTo(page, ids[2]);
  await page.waitForFunction(() => threat, null, { timeout: 5000 }).catch(() => { throw new Fail('a pending question should come back after navigating away'); });
  await page.fill('#chat-input', 'Qxf7#');
  await page.press('#chat-input', 'Enter');
  await page.waitForFunction(() => !threat, null, { timeout: 5000 });
  check(/✓ Correct!/.test(await thCard(page)) && /That's the threat: Qxf7#/.test(await thCard(page)), 'typing the threat is right');
  shots.push(await shot(page, 'threat-correct'));
  // An unclear position is asked the same way but not graded.
  await jumpTo(page, ids[3]);
  await page.waitForFunction(() => threat, null, { timeout: 5000 }).catch(() => { throw new Fail('every eligible puzzle asks, graded or not'); });
  await page.click('#th-none');
  await page.waitForFunction(() => !threat, null, { timeout: 5000 });
  check(/Good look!/.test(await thCard(page)), 'an ungraded answer gets the friendly line');
  // The answered puzzle never asks again.
  await jumpTo(page, ids[1]);
  await page.waitForTimeout(800);
  check(await page.evaluate(() => !threat), 'an answered puzzle never asks again');
  return { detail: 'question, black piece refused, wrong answer showed Qxf7# and restored the board, quiet graded, pending kept, typed answer, no repeat', shots };
});

scenario('team-feed', 'Team cards: all three show Feed this partner while there is food; the one tapped eats and only it gains', async page => {
  py(RESET_V2 + `
c.execute("DELETE FROM partner_food WHERE user_id = ? AND eaten_at IS NULL", (uid,))
for t in ("fork", "pin"):
    c.execute("INSERT INTO partner_food (user_id, tactic, points, day) VALUES (?, ?, 5, date('now'))", (uid, t))
c.commit()
`);
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.waitForSelector('#team-strip .tm-card', { timeout: 15000 });
  const base = `/api/db/users/${encodeURIComponent(env.VERIFY_BATTLE_USER)}`;
  for (const slot of ['chesscom', 'chesstempo']) {
    const t = await apiGet(page, base + '/team');
    const id = t.candidates.find(c => !c.slot).pokemon_id;
    check((await apiSend(page, 'PUT', `${base}/team/${slot}`, { pokemon_id: id })).ok, `fill ${slot}`);
  }
  await page.evaluate(() => teamRefresh());
  await page.waitForFunction(() => TEAM && TEAM.members.length === 3 && document.querySelectorAll('#team-strip .tm-feed').length === 3, null, { timeout: 8000 })
    .catch(() => { throw new Fail('all three teammate cards should offer Feed this partner while there is food (no key needed)'); });
  const shots = [await shot(page, 'feed-cards')];
  const before = await page.evaluate(() => TEAM.members.map(m => [m.pokemon_id, m.xp]));
  await page.click('#team-strip .tm-feed[data-slot="chesscom"]');
  await page.waitForSelector('#team-modal .tm-food', { timeout: 5000 });
  await page.locator('#team-modal .tm-food').first().click();
  await page.waitForSelector('#tm-confirm-feed', { timeout: 3000 }).catch(() => { throw new Fail('the Chess.com teammate should already be chosen'); });
  const name = await page.evaluate(() => TEAM.members[1].name);
  check((await page.locator('#tm-confirm-feed').innerText()).includes(name), 'the confirm button names the tapped teammate');
  shots.push(await shot(page, 'feed-confirm'));
  await page.click('#tm-confirm-feed');
  await page.waitForFunction(() => TEAM.food.length === 1, null, { timeout: 5000 }).catch(() => { throw new Fail('one food should be eaten'); });
  const after = await page.evaluate(() => TEAM.members.map(m => [m.pokemon_id, m.xp]));
  check(after[1][1] === before[1][1] + 5, `the chosen teammate gains 5: ${JSON.stringify([before, after])}`);
  check(after[0][1] === before[0][1] && after[2][1] === before[2][1], `nobody else gains: ${JSON.stringify([before, after])}`);
  return { detail: 'Feed on all 3 cards; the Chess.com teammate ate and gained +5, the others did not', shots };
});

// ---- v2.3: Watch & Learn ----
const RESET_LESSONS = RESET_V2 + `
c.execute("DELETE FROM lesson_days WHERE user_id = ?", (uid,))
c.execute("DELETE FROM lesson_queue WHERE user_id = ?", (uid,))
c.execute("DELETE FROM lessons WHERE id NOT IN (SELECT lesson_id FROM lesson_queue)")
c.commit()
`;

scenario('watch-learn', 'Watch & Learn: the parent loads the starter list and approves it, the first lesson plays inside the card, I\'m done waits for the PIN, a video day earns the ChessTempo key, a pasted link without a title stays a draft', async page => {
  py(RESET_LESSONS);
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  await page.goto(`${BASE}/tour/${user}`);
  await page.waitForSelector('.tr-req', { timeout: 15000 });
  const shots = [];
  check(await page.locator('#tr-lesson').count() === 0, 'with no lessons there is no video card');
  const openParents = () => page.evaluate(() => { document.querySelector('.tr-parent').open = true; const v = document.querySelector('.wl-videos'); if (v) v.open = true; });
  page.on('dialog', d => d.accept());
  // The parent loads the six starter lessons: drafts, so the child still sees nothing.
  await openParents();
  await page.fill('#tr-pin', env.VERIFY_PIN);
  await page.click('#wl-starter');
  await page.waitForFunction(() => /Imported 6 as drafts/.test(document.querySelector('.wl-videos').innerText), null, { timeout: 8000 })
    .catch(() => { throw new Fail('the starter list should import six drafts'); });
  check(await page.locator('#tr-lesson').count() === 0, 'drafts are never shown to the child');
  await page.click('#wl-starter');                                       // a second import adds nothing
  await page.waitForFunction(() => /Imported 0 as drafts · 6 already in the list/.test(document.querySelector('.wl-videos').innerText), null, { timeout: 8000 })
    .catch(() => { throw new Fail('importing again should not duplicate'); });
  shots.push(await shot(page, 'wl-parent-drafts'));
  for (let i = 0; i < 6; i++) {
    await openParents();
    await page.locator('[data-la="approve"]').first().click();
    await page.waitForFunction(n => document.querySelectorAll('[data-la="approve"]').length === n, 5 - i, { timeout: 5000 });
  }
  // Today's video day: the lesson stands in for ChessTempo (set on today's frozen targets, as tomorrow's would be).
  py(PY_HEAD + `
import json, datetime
from zoneinfo import ZoneInfo
day = datetime.datetime.now(ZoneInfo("America/Los_Angeles")).date()
row = c.execute("SELECT cfg FROM treasure_days WHERE user_id = ? AND day = ?", (uid, day.isoformat())).fetchone()
cfg = json.loads(row[0]); cfg["video_days"] = [day.weekday()]
c.execute("UPDATE treasure_days SET cfg = ? WHERE user_id = ? AND day = ?", (json.dumps(cfg), uid, day.isoformat()))
c.commit()
`);
  await page.reload();
  await page.waitForSelector('#tr-lesson', { timeout: 10000 }).catch(() => { throw new Fail('an approved lesson should show today'); });
  let card = await page.locator('#tr-lesson').innerText();
  check(/Mind Reader/.test(card) && /earns the chesstempo key today/i.test(card), `the first lesson, tagged as a video day: ${card}`);
  check(/Watch today's video/.test(await page.locator('#tr-chesstempo').innerText()), 'the ChessTempo key points at the video');
  check(await page.locator('#tr-chesstempo [data-cat]').count() === 0, 'no ChessTempo categories on a video day');
  shots.push(await shot(page, 'wl-card'));
  // It plays inside the card, from YouTube's no-cookie player.
  await page.click('[data-wl="watch"]');
  const src = await page.locator('#tr-lesson iframe').getAttribute('src');
  check(src.startsWith('https://www.youtube-nocookie.com/embed/A1lREB7zVkY'), `the player is embedded: ${src}`);
  shots.push(await shot(page, 'wl-playing'));
  await page.click('[data-wl="done"]');
  await page.waitForFunction(() => /Waiting for parent/.test(document.getElementById('tr-lesson').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail("I'm done should wait for a parent"); });
  check(!/✓ Confirmed/.test(await page.locator('#tr-chesstempo').innerText()), "I'm done alone is not a key");
  // The parent confirms with the PIN: watched, and today's ChessTempo key.
  await openParents();
  await page.fill('#tr-pin', env.VERIFY_PIN);
  await page.locator('[data-wlc]').first().click();
  await page.waitForFunction(() => /Watched\. Nice learning!/.test(document.getElementById('tr-lesson').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('a confirmed lesson shows as watched'); });
  check(/Confirmed/.test(await page.locator('#tr-chesstempo').innerText()), 'the video day earns the ChessTempo key');
  const rows = JSON.parse(py(PY_HEAD + `
import json
print(json.dumps([c.execute("SELECT COUNT(*) FROM lesson_queue WHERE user_id = ? AND status = 'watched'", (uid,)).fetchone()[0],
                  c.execute("SELECT via FROM treasure_keys WHERE user_id = ? AND platform = 'chesstempo'", (uid,)).fetchone()[0]]))
`));
  check(rows[0] === 1 && rows[1] === 'video', `one watched lesson, key earned by the video: ${JSON.stringify(rows)}`);
  shots.push(await shot(page, 'wl-confirmed'));
  // A pasted link with no title from YouTube (lookups are off here) waits as a draft.
  await openParents();
  await page.fill('#tr-pin', env.VERIFY_PIN);
  await page.fill('#wl-paste', 'https://youtu.be/dQw4w9WgXcQ?si=share');
  await page.click('#wl-add');
  await page.waitForFunction(() => /Saved as a draft\. Give it a name/.test(document.querySelector('.wl-videos').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('a link with no title should wait as a draft'); });
  await openParents();
  await page.fill('#wl-paste', 'https://vimeo.com/123');
  await page.click('#wl-add');
  await page.waitForFunction(() => /Only YouTube video links/.test(document.querySelector('.wl-videos').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('another site is refused with a reason'); });
  shots.push(await shot(page, 'wl-parent-paste'));
  return { detail: 'starter 6 drafts (repeat adds 0), approved, Mind Reader embedded, I\'m done waited, PIN confirm watched + ChessTempo key via video, untitled link kept as draft, Vimeo refused', shots };
});

scenario('treasure-day', 'Daily treasure: map pins, a Chess.com report waits for the parent PIN, approval earns the key, three keys open one chest with a cosmetic (no Pokémon)', async page => {
  py(RESET_V2);
  const user = env.VERIFY_BATTLE_USER;
  await signIn(page);
  await pickUser(page, user);
  await page.goto(`${BASE}/tour/${user}`);
  await page.waitForSelector('.tr-req', { timeout: 15000 });
  const shots = [];
  check(await page.locator('.tr-scene [role="button"]').count() >= 3, 'three request pins on the map');
  const panel = () => page.locator('#tour-panel').innerText();
  let p = await panel();
  check(/0\/3 keys/.test(p) && /Seattle/.test(p), `starts at zero keys in Seattle: ${p.slice(0, 200)}`);
  shots.push(await shot(page, 'treasure-0'));
  const caught0 = Number(py(PY_HEAD + 'print(c.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ?", (uid,)).fetchone()[0])'));

  // Chess.com: the player reports a game; it waits for the parent.
  await page.click('[data-claim="chesscom"]');
  await page.waitForFunction(() => /Waiting for parent/.test(document.getElementById('tr-chesscom').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('a sent report should show Waiting for parent'); });
  check(!/1\/3 keys/.test(await panel()), 'a waiting report must not count yet');
  // ChessTempo: two categories reported together.
  await page.check('[data-cat="tactics"]');
  await page.check('[data-cat="endgames"]');
  await page.click('[data-claim="chesstempo"]');
  await page.waitForFunction(() => /Waiting for parent/.test(document.getElementById('tr-chesstempo').innerText), null, { timeout: 5000 });
  // The parent approves both at once (and a wrong PIN is refused).
  await page.evaluate(() => document.querySelector('.tr-parent').open = true);
  let alerted = '';
  page.once('dialog', d => { alerted = d.message(); d.accept(); });
  await page.fill('#tr-pin', '0000x');
  await page.click('#tr-approve');
  await page.waitForTimeout(500);
  check(/Wrong parent PIN/.test(alerted), `a wrong PIN is refused: ${alerted}`);
  await page.evaluate(() => document.querySelector('.tr-parent').open = true);
  await page.fill('#tr-pin', env.VERIFY_PIN);
  await page.click('#tr-approve');
  await page.waitForFunction(() => /2\/3 keys/.test(document.getElementById('tour-panel').innerText), null, { timeout: 5000 })
    .catch(() => { throw new Fail('approving both reports should give two keys'); });
  check(/Locked/.test(await panel()), 'two keys show a locked chest');
  shots.push(await shot(page, 'treasure-2'));

  // The third key: Fischer Chess puzzles (planted as solved today), then the chest opens once.
  py(PY_HEAD + `
for i in range(3):
    cur = c.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, best_move_san, reason, drop_cp, move_number, turn, status) VALUES (?, '6k1/8/8/8/8/8/8/6K1 w - - 0 1', 'g1h1', 'Kh1', 'x', 0, 1, 'white', 'solved_first_try')", (uid,))
    c.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct) VALUES (?, ?, 1, 1000, 1)", (uid, cur.lastrowid))
c.commit()
`);
  await page.reload();
  await page.waitForSelector('.tr-req', { timeout: 15000 });
  await page.waitForSelector('[data-open]:visible', { timeout: 5000 }).catch(() => { throw new Fail('three keys should unlock the chest'); });
  shots.push(await shot(page, 'treasure-3'));
  await page.click('.tr-chest [data-open]');
  await page.waitForFunction(() => /You found/.test(document.getElementById('tour-modal-box').innerText), null, { timeout: 5000 });
  shots.push(await shot(page, 'treasure-opened'));
  await page.click('#tour-modal-close');
  const items1 = Number(py(PY_HEAD + 'print(c.execute("SELECT COUNT(*) FROM treasure_items WHERE user_id = ?", (uid,)).fetchone()[0])'));
  const caught1 = Number(py(PY_HEAD + 'print(c.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ?", (uid,)).fetchone()[0])'));
  check(items1 === 1 && caught1 === caught0, `one cosmetic and no new Pokémon: items ${items1}, caught ${caught0} -> ${caught1}`);
  const again = await apiSend(page, 'POST', `/api/db/users/${user}/treasure/open`, {});
  check(again.ok && again.body.opened.again, 'opening again must not give another reward');
  check(Number(py(PY_HEAD + 'print(c.execute("SELECT COUNT(*) FROM treasure_items WHERE user_id = ?", (uid,)).fetchone()[0])')) === 1, 'still one keepsake');
  // Equip, then the main page wears it.
  await page.waitForSelector('[data-equip]', { timeout: 5000 });
  await page.click('.tr-chest [data-equip]');
  await page.waitForSelector('.tr-chest [data-unequip]', { timeout: 5000 });
  await page.goto(BASE + '/');
  await page.waitForSelector('#team-strip .tm-card', { timeout: 15000 });
  const worn = await page.evaluate(() => document.body.className);
  check(/tm-bg|tm-aura/.test(worn) || (await page.evaluate(() => Object.keys(TEAM.wearing).length)) === 1, `the equipped keepsake should show: ${worn}`);
  return { detail: 'two reports waited for the PIN, three keys opened one chest with one keepsake, no Pokémon', shots };
});

scenario('treasure-phone', 'Daily treasure and team at phone width: no sideways scrolling and the actions stay reachable', async page => {
  py(RESET_V2);
  const user = env.VERIFY_BATTLE_USER;
  await page.setViewportSize({ width: 390, height: 800 });
  await signIn(page);
  await pickUser(page, user);
  await page.waitForSelector('#team-strip .tm-card', { timeout: 15000 });
  const wide = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  const strip = await page.evaluate(() => { const r = document.getElementById('team-strip').getBoundingClientRect(); return { l: r.left, r: r.right, w: window.innerWidth }; });
  check(strip.l >= -1 && strip.r <= strip.w + 1, `the team strip must fit the phone screen: ${JSON.stringify(strip)}`);   // the chessboard itself is a fixed 400px, as before
  const pet = await page.evaluate(() => { const e = document.getElementById('pt-info'); return e ? Math.round(e.getBoundingClientRect().right) : 0; });
  check(pet <= strip.w + 1, `the partner buttons must wrap on a phone: right edge ${pet}`);
  const shots = [await shot(page, 'phone-team')];
  await page.goto(`${BASE}/tour/${user}`);
  await page.waitForSelector('.tr-req', { timeout: 15000 });
  check(await wide() <= 2, `the tour scrolls sideways by ${await wide()}px`);
  await page.locator('.tr-req').first().scrollIntoViewIfNeeded();
  check(await page.locator('.tr-req a.btn').first().isVisible(), 'the first request action is reachable by scrolling');
  shots.push(await shot(page, 'phone-treasure'));
  return { detail: 'no sideways scroll on the main page or the tour at 390px', shots };
});


scenario('treasure-skyline', 'City keepsake: the equipped skyline is animated artwork across the top of the page, shown big in the chest and still with reduced motion', async page => {
  py(RESET_V2);
  const user = env.VERIFY_BATTLE_USER;
  py(PY_HEAD + `
c.execute("INSERT INTO treasure_items (user_id, key, kind, name, earned_at, day, location) VALUES (?, 'bg:seattle', 'background', 'Seattle skyline', 'x', 'd', 'seattle')", (uid,))
c.execute("INSERT INTO treasure_equipped (user_id, kind, key) VALUES (?, 'background', 'bg:seattle')", (uid,))
c.commit()
`);
  await signIn(page);
  await pickUser(page, user);
  await page.waitForSelector('#city-banner svg.skyline', { timeout: 15000 }).catch(() => { throw new Fail('an equipped city background should draw its skyline across the top'); });
  const info = await page.evaluate(() => { const s = document.querySelector('#city-banner svg.skyline'); const r = s.getBoundingClientRect();
    return { w: Math.round(r.width), h: Math.round(r.height), clouds: s.querySelectorAll('.sk-cloud').length, anim: getComputedStyle(s.querySelector('.sk-cloud')).animationName, label: s.getAttribute('aria-label') }; });
  check(info.w >= 1000 && info.h >= 150 && info.clouds >= 1 && info.anim === 'sk-drift', `the skyline should span the page and move: ${JSON.stringify(info)}`);
  check(/Seattle/i.test(info.label), 'the skyline is labelled for screen readers');
  await page.waitForTimeout(1500);   // let the board finish drawing its pieces
  const shots = [await shot(page, 'skyline-main')];
  await page.goto(`${BASE}/tour/${user}`);
  await page.waitForSelector('.tr-item .tr-sw.bg svg.skyline', { timeout: 15000 }).catch(() => { throw new Fail('the keepsake list should show the skyline artwork'); });
  await page.locator('.tr-items').scrollIntoViewIfNeeded();
  shots.push(await shot(page, 'skyline-keepsakes'));
  await page.emulateMedia({ reducedMotion: 'reduce' });
  const still = await page.evaluate(() => getComputedStyle(document.querySelector('.skyline .sk-cloud')).animationName);
  check(still === 'none', `with reduced motion the skyline must hold still, got ${still}`);
  return { detail: 'Seattle skyline: animated banner on the main page, artwork in the keepsake list, still with reduced motion', shots };
});

scenario('treasure-trail', 'Attack trail keepsake: its swatch is a picture with a description, and only the partner\'s own attack draws it', async page => {
  py(RESET_V2);
  const user = env.VERIFY_BATTLE_USER;
  py(PY_HEAD + `
c.execute("INSERT INTO treasure_items (user_id, key, kind, name, earned_at, day, location) VALUES (?, 'trail:bubbles', 'trail', 'Bubble trail', 'x', 'd', 'seattle')", (uid,))
c.execute("INSERT INTO treasure_equipped (user_id, kind, key) VALUES (?, 'trail', 'trail:bubbles')", (uid,))
c.commit()
`);
  await signIn(page);
  await page.goto(`${BASE}/tour/${user}`);
  await page.waitForSelector('.tr-item .tr-sw.trail svg.trail-art', { timeout: 15000 }).catch(() => { throw new Fail('the keepsake list should draw the bubble trail picture'); });
  const desc = await page.locator('.tr-item .tr-desc').first().innerText();
  check(/battles/i.test(desc) && /bubbles/i.test(desc), `the bubble trail should say what it does, got: ${desc}`);
  await page.locator('.tr-items').scrollIntoViewIfNeeded();
  const shots = [await shot(page, 'trail-keepsakes')];
  await page.goto(BASE);
  await pickUser(page, user);
  await page.waitForFunction(() => typeof TEAM !== 'undefined' && TEAM && TEAM.wearing && TEAM.wearing.trail, null, { timeout: 15000 })
    .catch(() => { throw new Fail('the main page should know the equipped trail'); });
  const res = await page.evaluate(async () => {
    const arena = document.createElement('div');
    arena.className = 'bta'; arena.style.cssText = 'position:fixed;left:20px;top:20px;width:700px;height:250px;z-index:9999';
    document.body.appendChild(arena);
    const A = { x: 140, y: 170 }, B = { x: 540, y: 90 };
    const fire = trail => new Promise(r => btaFx(arena, 'w', A, B, false, r, trail ? { trail: true } : {}));
    const p = fire(false); await new Promise(r => setTimeout(r, 120));
    const foe = arena.querySelectorAll('.bta-trail').length; await p;
    const q = fire(true); await new Promise(r => setTimeout(r, 250));
    const mine = arena.querySelectorAll('.bta-trail').length;
    const c = arena.querySelector('.bta-trail');
    const drawn = c ? Array.from(c.getContext('2d').getImageData(0, 0, c.width, c.height).data).some((v, i) => i % 4 === 3 && v > 0) : false;
    await q; await new Promise(r => setTimeout(r, 1800));
    const left = arena.querySelectorAll('.bta-trail').length;
    arena.remove();
    return { foe, mine, drawn, left };
  });
  check(res.foe === 0, 'an attack without the trail flag (the opponent\'s) must not draw the trail');
  check(res.mine === 1 && res.drawn, `the partner's attack should draw the bubble trail: ${JSON.stringify(res)}`);
  check(res.left === 0, `the trail must clean up after itself: ${res.left} left`);
  await page.evaluate(async () => {   // a frame mid-attack, for the screenshot
    const arena = document.createElement('div');
    arena.className = 'bta'; arena.id = 'trail-shot'; arena.style.cssText = 'position:fixed;left:20px;top:20px;width:700px;height:250px;z-index:9999;background:#1a1d29';
    document.body.appendChild(arena);
    btaFx(arena, 'w', { x: 140, y: 170 }, { x: 540, y: 90 }, false, () => {}, { trail: true });
    await new Promise(r => setTimeout(r, 420));
  });
  shots.push(await shot(page, 'trail-attack'));
  await page.evaluate(() => document.getElementById('trail-shot').remove());
  return { detail: 'bubble trail: picture and description in the keepsake list, drawn behind the partner\'s attack only, cleaned up', shots };
});

if (process.argv.includes('--list')) {
  for (const [name, s] of Object.entries(scenarios)) console.log(`${name.padEnd(18)} ${s.desc}`);
  process.exit(0);
}

const { chromium } = require(env.PLAYWRIGHT_PATH || 'playwright');
const only = (env.VERIFY_ONLY || '').split(',').filter(Boolean);
const browser = await chromium.launch({ headless: !env.VERIFY_HEADED });
let failed = 0;
for (const [name, s] of Object.entries(scenarios)) {
  if (only.length && !only.includes(name)) continue;
  const context = await browser.newContext({ viewport: { width: Number(env.VERIFY_WIDTH) || 1280, height: 900 } });   // VERIFY_WIDTH=390: phone
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  let result;
  try {
    const r = await s.fn(page);
    if (errors.length) throw new Fail(`page error: ${errors[0]}`);
    result = { name, ok: true, ...r };
  } catch (e) {
    failed++;
    let shots = [];
    try { shots = [await shot(page, name + '-FAILED')]; } catch (_) { /* page gone */ }
    result = { name, ok: false, detail: e instanceof Fail ? e.message : `error: ${e.message.split('\n')[0]}`, shots };
  }
  console.log('RESULT ' + JSON.stringify(result));
  await context.close();
}
await browser.close();
process.exit(failed ? 1 : 0);
