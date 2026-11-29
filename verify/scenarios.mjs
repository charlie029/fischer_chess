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

scenario('battle-panel', 'Battle tab: stats panel fills in, Lowest Elo floor is 1700', async page => {
  await signIn(page);
  await pickUser(page, env.VERIFY_BATTLE_USER);
  await page.click('#tab-battle');
  await page.waitForSelector('#battle-panel', { state: 'visible' });
  await page.click('#bt-stats summary');
  await page.waitForFunction(() => document.getElementById('bt-stats-body').textContent.trim().length > 0,
                             null, { timeout: 10000 }).catch(() => { throw new Fail('stats panel stayed empty'); });
  const min = Number(await page.inputValue('#bt-f-min'));
  const stats = (await page.locator('#bt-stats-body').innerText()).split('\n')[0];
  check(min >= 1700, `Lowest Elo shows ${min}`);
  return { detail: `Lowest Elo ${min}; ${stats}`, shots: [await shot(page, 'battle-panel')] };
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
  const hp = b ? `${b.status}, partner HP ${b.hp}/${b.maxHp}, foe hits ${b.foeAttack}` : 'battle over';
  return { detail: `stayed on #${start.id} after ${moves.length} misses (${hp})`, shots };
});

// --- runner -----------------------------------------------------------------------------------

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
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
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
