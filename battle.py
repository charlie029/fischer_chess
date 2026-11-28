"""Puzzle Battles: the partner Pokémon fights a computer trainer, powered by puzzle solving.

The partner is the fighter. Each battle puzzle (a Lichess puzzle matched to the player's level,
see lichess_puzzles.py) is a turn:
  * a solve is the partner's attack; how it was solved sets the damage
      - deep think (first try, no hint, thought >= DEEP_THINK_SECS): critical hit, 2x
      - first try, no hint: normal hit, 1x
      - with a hint: weak hit, 0.5x
      - solved after a wrong move: no damage (the miss already cost HP)
  * every wrong move lets the trainer's Pokémon hit back
  * the partner's mastery of the puzzle's core tactic adds damage (see core_tactics.py):
    every MASTERY_STEP points in that tactic is +10%, up to +50%
First to 0 HP loses. A win sometimes earns a bonus catch and may make the beaten
Pokémon drop food of the tactic the player solved most; feeding it to the partner is how it
grows. A loss costs nothing. Cards are never lost in battle.

Damage is decided here from the attempt the server already recorded, not by the page. Each
puzzle can deal damage only once per battle, so re-solving one doesn't farm hits.
"""

import json
import random

import lichess_puzzles
import puzzle_filters
import core_tactics
import partner as partner_mod
from pokedex import NAMES, RARITY_ORDER, RARITY_POOLS, rarity_of, sprite

# Base stats by rarity. Rarity helps, but thinking (crits) matters more.
BASE = {"common": (30, 8), "uncommon": (34, 10), "rare": (38, 12), "legendary": (42, 14)}
HP_PER_LEVEL = 2       # the partner gets +2 HP per level and +1 attack every 3 levels
FOE_HP = 40            # at level 1 a common partner needs ~5 normal hits, or 3 deep-think crits
FOE_ATTACK = 8         # at level 1 a common partner survives 3 wrong moves; a legendary survives 5
FOE_HP_PER_LEVEL = 3   # the trainer's Pokémon grows with the partner, so battles stay ~5-8 puzzles
MASTERY_STEP = 20      # points in a tactic per +10% damage on puzzles of that tactic
MASTERY_PER_STEP = 0.10
MASTERY_MAX = 0.5
DROP_BASE = 0.6        # chance a won battle drops food
DROP_PER_CRIT = 0.1    # ...plus this per critical hit, up to DROP_CRIT_MAX
DROP_CRIT_MAX = 0.3
PITY_WINS = 2          # this many wins in a row without food guarantees the next drop
REWARD_CHANCE = 0.25   # chance a won battle also catches a Pokémon
REWARD_PITY_WINS = 4   # this many wins in a row without a catch guarantees the next one
REWARD_DAILY_CAP = 2   # battle catches per local day; extra wins just don't catch
REWARD_ODDS = (50, 35, 12, 3)   # common, uncommon, rare, legendary
PREFER_NEW = 0.6
START_RATING = 1000       # battle puzzle level at the start of a battle (Lichess puzzle rating)
MIN_PUZZLE_RATING, MAX_PUZZLE_RATING = 500, 1900

TRAINERS = ["Bug Catcher Rick", "Lass Janice", "Youngster Joey", "Hiker Marcos",
            "Swimmer Luis", "Picnicker Kelsey", "Ace Trainer Quinn", "Gym Leader Brock",
            "Gym Leader Misty", "Gym Leader Erika"]


class BattleError(ValueError):
    """A battle request that can't be carried out. Safe to show a kid."""


def mastery_bonus(points):
    return min(MASTERY_MAX, (points // MASTERY_STEP) * MASTERY_PER_STEP)


def _mon(pokemon_id, level):
    return {"id": pokemon_id, "name": NAMES[pokemon_id - 1], "rarity": rarity_of(pokemon_id),
            "image": sprite(pokemon_id), "level": level}


def partner_fighter(partner):
    """Battle stats for a partner (the dict from partner.describe)."""
    base_hp, base_atk = BASE[partner["rarity"]]
    level = partner["level"]
    hp = base_hp + HP_PER_LEVEL * (level - 1)
    mastery = {r["key"]: mastery_bonus(r["points"]) for r in partner["radar"] if r["key"] != "general"}
    return dict(_mon(partner["id"], level), hp=hp, attack=base_atk + (level - 1) // 3, mastery=mastery)


def _row_to_state(row):
    if not row:
        return None
    st = json.loads(row["state"])
    st.update({"id": row["id"], "status": row["status"]})
    return st


def active_battle(conn, user_id):
    row = conn.execute("SELECT * FROM battles WHERE user_id = ? AND status = 'active' "
                       "ORDER BY id DESC LIMIT 1", (user_id,)).fetchone()
    return _row_to_state(row)


def record(conn, user_id):
    rows = conn.execute("SELECT status, COUNT(*) FROM battles WHERE user_id = ? GROUP BY status",
                        (user_id,)).fetchall()
    counts = {r[0]: r[1] for r in rows}
    return {"wins": counts.get("won", 0), "losses": counts.get("lost", 0)}


def _save(conn, battle_id, state, status):
    keep = {k: v for k, v in state.items() if k not in ("id", "status")}
    conn.execute("UPDATE battles SET state = ?, status = ?, "
                 "ended_at = CASE WHEN ? = 'active' THEN NULL ELSE CURRENT_TIMESTAMP END WHERE id = ?",
                 (json.dumps(keep), status, status, battle_id))


def start_battle(conn, user_id, rng=random, filters=None):
    """Start a battle with the player's partner. Caller commits. Returns the state."""
    if active_battle(conn, user_id):
        raise BattleError("You're already in a battle. Finish it or run away first.")
    pm = partner_mod.get_partner(conn, user_id)
    if not pm:
        raise BattleError("Pick a partner Pokémon first. It is the one that fights.")
    try:
        filters = puzzle_filters.clean(filters)
    except puzzle_filters.FilterError as e:
        raise BattleError(str(e))
    if lichess_puzzles.count_matching(conn, user_id, filters) == 0:
        raise BattleError("No battle puzzles match those filters. Try loosening one."
                          if lichess_puzzles.count(conn) else
                          "No battle puzzles are installed yet. A parent can run import_lichess_puzzles.py.")
    if filters.get("weak_spots") and not puzzle_filters.weak_spots(conn, user_id):
        raise BattleError("Not enough puzzles played yet to find your weak spots. Turn that filter off for now.")
    me = partner_fighter(pm)
    # The trainer's Pokémon: same rarity as the partner, so a legendary doesn't auto-win.
    pool = sorted(RARITY_POOLS[me["rarity"]] - {pm["pokemon_id"], me["id"]}) or sorted(RARITY_POOLS["common"])
    foe = _mon(rng.choice(pool), me["level"])
    foe.update({"hp": FOE_HP + FOE_HP_PER_LEVEL * (me["level"] - 1),
                "attack": FOE_ATTACK + (me["level"] - 1) // 4})
    state = {
        "trainer": rng.choice(TRAINERS),
        "me": dict(me, cur_hp=me["hp"]),
        "foe": dict(foe, cur_hp=foe["hp"]),
        "turns": 0, "hit_puzzles": [], "log": [], "reward": None, "drop": None, "drop_note": None,
        "crits": 0, "tactics": {}, "filters": filters, "filters_text": puzzle_filters.describe(filters),
        "rating": max(START_RATING, filters.get("min_elo") or 0),
    }
    cur = conn.execute("INSERT INTO battles (user_id, pokemon_id, state) VALUES (?, ?, ?)",
                       (user_id, pm["pokemon_id"], json.dumps(state)))
    state.update({"id": cur.lastrowid, "status": "active"})
    return state


def flee(conn, user_id):
    st = active_battle(conn, user_id)
    if not st:
        raise BattleError("You're not in a battle.")
    st["log"].append("You ran away. No harm done!")
    _save(conn, st["id"], st, "fled")
    st["status"] = "fled"
    return st


def _maybe_reward(conn, user_id, st, rng):
    """After a win: maybe catch a Pokémon. Rare on purpose, so collecting stays special."""
    today = partner_mod.local_today().isoformat()
    caught_today = conn.execute(
        "SELECT COUNT(*) FROM battles WHERE user_id = ? AND status = 'won' "
        "AND json_extract(state, '$.reward.day') = ?", (user_id, today)).fetchone()[0]
    if caught_today >= REWARD_DAILY_CAP:
        return None
    recent = conn.execute(
        "SELECT json_extract(state, '$.reward.id') FROM battles WHERE user_id = ? AND status = 'won' "
        "AND id < ? ORDER BY id DESC LIMIT ?", (user_id, st["id"], REWARD_PITY_WINS)).fetchall()
    due = len(recent) == REWARD_PITY_WINS and all(r[0] is None for r in recent)
    if not due and rng.random() >= REWARD_CHANCE:
        return None
    reward = _roll_reward(conn, user_id, rng)
    reward["day"] = today
    return reward


def _roll_reward(conn, user_id, rng):
    rarity = rng.choices(RARITY_ORDER, weights=REWARD_ODDS, k=1)[0]
    owned = {r[0] for r in conn.execute(
        "SELECT DISTINCT pokemon_id FROM pokedex_catches WHERE user_id = ?", (user_id,))}
    pool = sorted(RARITY_POOLS[rarity])
    unseen = [p for p in pool if p not in owned]
    if unseen and rng.random() < PREFER_NEW:
        pool = unseen
    pid = rng.choice(pool)
    conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) "
                 "VALUES (?, ?, NULL, ?)", (user_id, pid, user_id))
    return {"id": pid, "name": NAMES[pid - 1], "rarity": rarity, "image": sprite(pid),
            "new": pid not in owned}


def _roll_drop(conn, user_id, st, rng):
    """After a win: maybe drop food. Returns (food dict or None, note for the player)."""
    if partner_mod.food_today(conn, user_id) >= partner_mod.DAILY_FOOD_CAP:
        return None, f"Daily food limit reached ({partner_mod.DAILY_FOOD_CAP}). More tomorrow!"
    chance = DROP_BASE + min(DROP_CRIT_MAX, DROP_PER_CRIT * st.get("crits", 0))
    recent = [r[0] for r in conn.execute(
        "SELECT id FROM battles WHERE user_id = ? AND status = 'won' AND id < ? ORDER BY id DESC LIMIT ?",
        (user_id, st["id"], PITY_WINS))]
    fed = [conn.execute("SELECT 1 FROM partner_food WHERE battle_id = ?", (bid,)).fetchone() for bid in recent]
    if len(recent) == PITY_WINS and not any(fed):
        chance = 1.0      # two wins in a row without food: the next win always drops one
    if rng.random() >= chance:
        return None, None
    counts = {k: n for k, n in st.get("tactics", {}).items() if k in core_tactics.KEYS and k != "general"}
    if counts:
        top = max(counts.values())
        tactic = rng.choice(sorted(k for k, n in counts.items() if n == top))
    else:
        tactic = "general"
    crits = st.get("crits", 0)
    size = "large" if crits >= 3 else "medium" if crits >= 1 else "small"
    return partner_mod.grant_food(conn, user_id, st["id"], tactic, size), None


def on_attempt(conn, puzzle_id, attempt, deep_think, rng=random):
    """Apply one puzzle attempt to the owner's active battle, if any. Caller commits.

    attempt: the dict the page sent ({"correct", "attempt_no", "hinted", ...}).
    deep_think: the server's verdict for this attempt.
    Returns the updated battle state, or None if no battle is running.
    """
    if not isinstance(attempt, dict):
        return None
    row = conn.execute("SELECT user_id, tactics, lichess_id FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
    if not row or not row["lichess_id"]:
        return None   # only battle puzzles fight; the player's own puzzles never do
    user_id = row["user_id"]
    st = active_battle(conn, user_id)
    if not st:
        return None
    me, foe = st["me"], st["foe"]
    event = {"puzzle_id": puzzle_id}

    if attempt.get("correct"):
        if puzzle_id in st["hit_puzzles"]:
            return st  # this puzzle already hit once this battle
        st["hit_puzzles"].append(puzzle_id)
        retry = int(attempt.get("attempt_no") or 1) > 1
        first_try = not retry and not attempt.get("hinted")
        if retry:
            mult, kind, text = 0.0, "retry", "Solved after a wrong move, so no damage. Get it on the first try to strike!"
        elif deep_think:
            mult, kind, text = 2.0, "crit", "Critical hit! Deep thinking pays off."
        elif first_try:
            mult, kind, text = 1.0, "hit", "Direct hit!"
        else:
            mult, kind, text = 0.5, "weak", "A weak hit. Get it on the first try for more damage."
        cores = core_tactics.of_puzzle(row["tactics"])
        for k in cores or ["general"]:
            st.setdefault("tactics", {})[k] = st.get("tactics", {}).get(k, 0) + 1
        if kind == "crit":
            st["crits"] = st.get("crits", 0) + 1
        bonus_by = {k: me.get("mastery", {}).get(k, 0) for k in cores}
        best = max(bonus_by, key=bonus_by.get) if bonus_by else None
        bonus = bonus_by[best] if best else 0
        if bonus and not retry:
            mult *= 1 + bonus
            text += f" 🎯 {core_tactics.LABELS[best]} mastery: +{round(bonus * 100)}% damage!"
        dmg = 0 if retry else max(1, round(me["attack"] * mult))
        if first_try:   # battle puzzles get harder as you play well
            st["rating"] = min(MAX_PUZZLE_RATING, st.get("rating", START_RATING) + 50)
        foe["cur_hp"] = max(0, foe["cur_hp"] - dmg)
        event.update({"by": "me", "kind": kind, "damage": dmg, "super": bool(bonus) and not retry})
        st["log"].append(f"{me['name']} attacks for {dmg}. {text}")
    else:
        dmg = foe["attack"]
        st["rating"] = max(MIN_PUZZLE_RATING, st.get("rating", START_RATING) - 40)
        me["cur_hp"] = max(0, me["cur_hp"] - dmg)
        event.update({"by": "foe", "kind": "hit", "damage": dmg})
        st["log"].append(f"Wrong move! {foe['name']} hits back for {dmg}.")

    st["turns"] += 1
    st["log"] = st["log"][-8:]
    st["last"] = event
    status = "active"
    if foe["cur_hp"] <= 0:
        status = "won"
        st["reward"] = _maybe_reward(conn, user_id, st, rng)
        st["drop"], st["drop_note"] = _roll_drop(conn, user_id, st, rng)
        st["log"].append(f"{st['trainer']}'s {foe['name']} fainted. You win!")
    elif me["cur_hp"] <= 0:
        status = "lost"
        st["log"].append(f"{me['name']} fainted. Nothing is lost: try again any time!")
    _save(conn, st["id"], st, status)
    st["status"] = status
    return st
