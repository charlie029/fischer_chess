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
First to 0 HP loses. A win never catches a Pokémon; it may make the beaten
Pokémon drop food of the tactic the player solved most; feeding it to the partner is how it
grows. Cards are never lost in battle. Giving up counts as a loss.

Damage is decided here from the attempt the server already recorded, not by the page. Each
puzzle can deal damage only once per battle, so re-solving one doesn't farm hits.

Every battle puzzle is also rated (see ratings.py): the first try at a puzzle the player hasn't
seen before moves their Glicko rating. The battle remembers the puzzle on the board, so the
player can leave and come back to it, and can't skip it without trying.
"""

import json
import random

import lichess_puzzles
import puzzle_filters
import core_tactics
import ratings
import legendary as legendary_mod
import partner as partner_mod
import combos
import team as team_mod
from pokedex import NAMES, RARITY_POOLS, rarity_of, sprite

# Base stats by rarity. Rarity helps, but thinking (crits) matters more.
BASE = {"common": (30, 8), "uncommon": (34, 10), "rare": (38, 12), "legendary": (42, 14)}
HP_PER_LEVEL = 2       # the partner gets +2 HP per level and +1 attack every 3 levels
FOE_HP = 40            # at level 1 a common partner needs ~5 normal hits, or 3 deep-think crits
FOE_ATTACK = 12        # at level 1 a common partner survives 2 wrong moves; a legendary survives 3
FOE_ATTACK_STEP = 3    # the trainer's Pokémon gets +1 attack every 3 levels
FOE_HP_PER_LEVEL = 3   # the trainer's Pokémon grows with the partner, so battles stay ~5-8 puzzles
MASTERY_STEP = 20      # points in a tactic per +10% damage on puzzles of that tactic
MASTERY_PER_STEP = 0.10
MASTERY_MAX = 0.5
DROP_BASE = 0.6        # chance a won battle drops food
DROP_PER_CRIT = 0.1    # ...plus this per critical hit, up to DROP_CRIT_MAX
DROP_CRIT_MAX = 0.3
PITY_WINS = 2          # this many wins in a row without food guarantees the next drop
START_RATING = 1000       # fallback puzzle target if no player rating is available (see ratings.py)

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
    # A battle that started before team battles fights with its one partner.
    if "team" not in st:
        st["team"] = [dict(st["me"], slot="fischer", icon="\u265f", type=combos.type_letter(st["me"]["id"]))]
    st.setdefault("energy", 0)
    st.setdefault("plan", {"mode": "auto", "pair": None})
    return st


def _team_mon(m):
    """A teammate as the arena draws it (from team.members)."""
    return dict(_mon(m["id"], m["level"]), pokemon_id=m["pokemon_id"], slot=m["slot"], icon=m["slot_icon"],
                type=combos.type_letter(m["id"]))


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
    crew = team_mod.members(conn, user_id)
    if not crew:
        raise BattleError("Pick a partner Pokémon first. It is the one that fights.")
    pm = crew[0]        # the lead: the Fischer Chess partner, else the first filled slot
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
    # The trainer's Pokémon: same rarity as the partner, but never legendary (a legendary partner
    # gets rare foes), so every partner faces a legendary at the same chance, rolled below.
    tier = "rare" if me["rarity"] == "legendary" else me["rarity"]
    mine = {m["pokemon_id"] for m in crew} | {m["id"] for m in crew}
    pool = sorted(RARITY_POOLS[tier] - mine) or sorted(RARITY_POOLS["common"])
    foe_id = rng.choice(pool)
    # A small chance that the foe is a legendary: that starts the Legendary Challenge (legendary.py).
    foe_id = legendary_mod.roll_appearance(conn, user_id, mine, rng) or foe_id
    foe = _mon(foe_id, me["level"])
    foe.update({"hp": FOE_HP + FOE_HP_PER_LEVEL * (me["level"] - 1),
                "attack": FOE_ATTACK + (me["level"] - 1) // FOE_ATTACK_STEP})
    state = {
        "trainer": rng.choice(TRAINERS),
        "me": dict(me, cur_hp=me["hp"]),
        "foe": dict(foe, cur_hp=foe["hp"]),
        "turns": 0, "hit_puzzles": [], "log": [], "drop": None, "drop_note": None,
        "crits": 0, "tactics": {}, "filters": filters, "filters_text": puzzle_filters.describe(filters),
        "current": None,
        # Team battle: everyone is drawn, the lead's HP and damage rules are used, energy starts at zero.
        "team": [_team_mon(m) for m in crew], "energy": 0, "plan": {"mode": "auto", "pair": None},
    }
    cur = conn.execute("INSERT INTO battles (user_id, pokemon_id, state) VALUES (?, ?, ?)",
                       (user_id, pm["pokemon_id"], json.dumps(state)))
    state.update({"id": cur.lastrowid, "status": "active"})
    quest = legendary_mod.maybe_start(conn, user_id, foe_id, cur.lastrowid)
    state["legendary_new"] = quest is not None   # for the page's "a wild ... appeared" banner; not saved
    return with_rating(conn, user_id, state)


def with_rating(conn, user_id, st):
    """Add the player's current rating and the team's next attack to a battle state for the page (not saved)."""
    if st is not None:
        st["player_rating"] = ratings.summary(conn, user_id)
        st.update(_next_attack(st))
    return st


def _next_attack(st):
    """What the next solve will do (name, energy after) and the pairs the player can pick, for the page."""
    team = st.get("team") or []
    gained = min(MAX_ENERGY, st.get("energy", 0) + 1)
    members = _planned(team, gained, st.get("plan"))
    nxt = {"name": None, "kind": "normal", "members": [0], "cost": 0, "energy_after": gained}
    if members:
        d = combos.describe([team[i]["id"] for i in members])
        cost = ENERGY_COST["trio" if len(members) == 3 else "pair"]
        nxt = {"name": d["name"], "kind": d["kind"], "members": members, "cost": cost, "energy_after": gained - cost}
    options = []
    for i in range(len(team)):
        for j in range(i + 1, len(team)):
            options.append({"members": [i, j], "name": combos.describe([team[i]["id"], team[j]["id"]])["name"]})
    trio = combos.describe([m["id"] for m in team])["name"] if len(team) == 3 else None
    return {"next_attack": nxt, "pair_options": options, "trio_name": trio, "max_energy": MAX_ENERGY}


def _attempt_count(conn, puzzle_id):
    return conn.execute("SELECT COUNT(*) FROM puzzle_attempts WHERE puzzle_id = ?", (puzzle_id,)).fetchone()[0]


def _solved(conn, puzzle_id):
    return conn.execute("SELECT 1 FROM puzzle_attempts WHERE puzzle_id = ? AND correct = 1 LIMIT 1",
                        (puzzle_id,)).fetchone() is not None


def battle_puzzle(conn, user_id, want_next=False, rng=random):
    """The puzzle to put on the board for the active battle. Caller commits.

    The battle remembers its current puzzle. Coming back (want_next False) returns it again until
    it is solved, so the player can leave and keep thinking. Asking for the next one only gives a
    new puzzle once the current one has been tried; otherwise it hands back the same puzzle with
    pending=True. Returns (puzzle dict, info) where info has resumed, pending and attempts.
    """
    st = active_battle(conn, user_id)
    if not st:
        raise BattleError("Start a battle first.")
    cur = st.get("current")
    if cur:
        tries = _attempt_count(conn, cur)
        keep = (tries == 0) if want_next else not _solved(conn, cur)
        if keep:
            p = lichess_puzzles.serve_existing(conn, user_id, cur)
            if p:
                return p, {"resumed": True, "pending": bool(want_next), "attempts": tries}
    p = lichess_puzzles.pick_puzzle(conn, user_id, ratings.target(conn, user_id), rng=rng,
                                    filters=st.get("filters"))
    st["current"] = p["id"]
    _save(conn, st["id"], st, "active")
    return p, {"resumed": False, "pending": False, "attempts": 0}


def give_up(conn, user_id, hinted=False):
    """Quit the battle. It counts as a loss, and a puzzle left untried counts as a miss.

    hinted: the page used a hint on the untried puzzle (a hinted puzzle is unrated).
    """
    st = active_battle(conn, user_id)
    if not st:
        raise BattleError("You're not in a battle.")
    cur = st.get("current")
    rating = None
    if cur and _attempt_count(conn, cur) == 0:
        rating = ratings.rate(conn, user_id, cur, st["id"], 0.0, hinted=bool(hinted))
    st["fled"] = True
    st["last"] = {"by": None, "rating": rating}
    st["log"].append("You gave up. That counts as a loss.")
    _save(conn, st["id"], st, "lost")
    st["status"] = "lost"
    return with_rating(conn, user_id, st)


def flee(conn, user_id, hinted=False):
    """Old name for give_up()."""
    return give_up(conn, user_id, hinted)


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


MAX_ENERGY = 3
ENERGY_COST = {"pair": 2, "trio": 3}


def _valid_pair(team, pair):
    if (isinstance(pair, (list, tuple)) and len(pair) == 2 and all(isinstance(i, int) and not isinstance(i, bool) for i in pair)
            and pair[0] != pair[1] and all(0 <= i < len(team) for i in pair)):
        return sorted(pair)
    return None


def _planned(team, gained, plan):
    """Which teammates attack together on the next solve, or None to just save energy.

    The default (auto) fires the best attack the energy allows: the whole team at 3, a pair at 2. Choosing
    Save energy holds it back; choosing Pair or Trio picks that attack (and which pair) explicitly."""
    mode = (plan or {}).get("mode", "auto")
    if mode == "auto":
        if len(team) >= 3 and gained >= ENERGY_COST["trio"]:
            return [0, 1, 2]
        if len(team) >= 2 and gained >= ENERGY_COST["pair"]:
            return [0, 1]
        return None
    if mode == "pair" and len(team) >= 2 and gained >= ENERGY_COST["pair"]:
        return _valid_pair(team, plan.get("pair")) or [0, 1]
    if mode == "trio" and len(team) >= 3 and gained >= ENERGY_COST["trio"]:
        return [0, 1, 2]
    return None


def _fire_team(conn, user_id, st):
    """A solved puzzle earns one energy (up to 3). A queued pair or trio spends it on this very solve.

    The effect is presentation only: damage, HP, rating and food are decided elsewhere and never change here.
    Returns the combo event for the page, or None when the solve just saves energy."""
    team = st.get("team") or []
    gained = min(MAX_ENERGY, st.get("energy", 0) + 1)
    members = _planned(team, gained, st.get("plan"))
    combo = None
    spent = 0
    if members:
        spent = ENERGY_COST["trio" if len(members) == 3 else "pair"]
        d = combos.describe([team[i]["id"] for i in members])
        new = conn.execute("INSERT OR IGNORE INTO combodex (user_id, combo_key, name, kind, types, first_at) "
                           "VALUES (?, ?, ?, ?, ?, datetime('now'))",
                           (user_id, d["key"], d["name"], d["kind"], "".join(d["types"]))).rowcount == 1
        combo = dict(d, members=members, cost=spent, new=new)
    st["energy"] = gained - spent
    st["plan"] = {"mode": "auto", "pair": None}      # each solve starts from the default again
    return combo


def set_plan(conn, user_id, mode, pair=None):
    """Choose what the next solve does: save energy, fire a pair, or fire the whole team. Caller commits.

    The choice counts the energy the next solve earns, so a pair can be picked at 1 energy and a trio at 2."""
    st = active_battle(conn, user_id)
    if not st:
        raise BattleError("You're not in a battle.")
    team = st["team"]
    if mode not in ("auto", "save", "pair", "trio"):
        raise BattleError("Pick save, pair or team.")
    after = min(MAX_ENERGY, st["energy"] + 1)
    if mode == "pair":
        if len(team) < 2:
            raise BattleError("A pair needs two teammates.")
        if after < ENERGY_COST["pair"]:
            raise BattleError("A pair needs 2 energy.")
        pair = _valid_pair(team, pair) if pair is not None else [0, 1]
        if pair is None:
            raise BattleError("Pick two different teammates.")
    elif mode == "trio":
        if len(team) < 3:
            raise BattleError("The team attack needs all three teammates.")
        if after < ENERGY_COST["trio"]:
            raise BattleError("The team attack needs 3 energy.")
        pair = None
    else:
        pair = None            # save or auto
    st["plan"] = {"mode": mode, "pair": pair}
    _save(conn, st["id"], st, "active")
    return with_rating(conn, user_id, st)


def on_attempt(conn, puzzle_id, attempt, deep_think, rng=random):
    """Apply one puzzle attempt to the owner's active battle, if any. Caller commits.

    attempt: the dict the page sent ({"correct", "attempt_no", "hinted", ...}).
    deep_think: the server's verdict for this attempt.
    Returns the updated battle state, or None if no battle is running.
    """
    if not isinstance(attempt, dict):
        return None
    row = conn.execute("SELECT user_id, tactics, lichess_id, second_look FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
    if not row or not row["lichess_id"]:
        return None   # only battle puzzles fight; the player's own puzzles never do
    user_id = row["user_id"]
    st = active_battle(conn, user_id)
    if not st:
        return None
    if row["second_look"] and st.get("current") != puzzle_id:
        return None   # a puzzle replayed from Worth a 2nd Look never fights
    # Tag the attempt the caller just logged with this battle, for the stats.
    conn.execute("UPDATE puzzle_attempts SET battle_id = ? WHERE id = (SELECT MAX(id) FROM puzzle_attempts "
                 "WHERE user_id = ? AND puzzle_id = ?) AND battle_id IS NULL", (st["id"], user_id, puzzle_id))
    me, foe = st["me"], st["foe"]
    event = {"puzzle_id": puzzle_id}
    # The player's first try at the puzzle decides its rating (later tries never do).
    if _attempt_count(conn, puzzle_id) == 1:
        event["rating"] = ratings.rate(conn, user_id, puzzle_id, st["id"],
                                       1.0 if attempt.get("correct") else 0.0,
                                       hinted=bool(attempt.get("hinted")))

    if attempt.get("correct"):
        if puzzle_id in st["hit_puzzles"]:
            return with_rating(conn, user_id, st)  # this puzzle already hit once this battle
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
        foe["cur_hp"] = max(0, foe["cur_hp"] - dmg)
        event.update({"by": "me", "kind": kind, "damage": dmg, "super": bool(bonus) and not retry})
        st["log"].append(f"{me['name']} attacks for {dmg}. {text}")
        combo = _fire_team(conn, user_id, st)
        if combo:
            event["combo"] = combo
            st["log"].append(f"Team attack: {combo['name']}!")
    else:
        dmg = foe["attack"]
        me["cur_hp"] = max(0, me["cur_hp"] - dmg)
        event.update({"by": "foe", "kind": "hit", "damage": dmg})
        st["log"].append(f"Wrong move! {foe['name']} hits back for {dmg}.")

    st["turns"] += 1
    st["log"] = st["log"][-8:]
    st["last"] = event
    status = "active"
    if foe["cur_hp"] <= 0:
        status = "won"
        st["drop"], st["drop_note"] = _roll_drop(conn, user_id, st, rng)
        st["log"].append(f"{st['trainer']}'s {foe['name']} fainted. You win!")
        # No wrong move all battle (the trainer never hit back) is the Legendary Challenge's flawless win.
        legendary_mod.on_battle_won(conn, user_id, flawless=me["cur_hp"] >= me["hp"])
    elif me["cur_hp"] <= 0:
        status = "lost"
        st["log"].append(f"{me['name']} fainted. Nothing is lost: try again any time!")
    if status != "active":
        st["energy"] = 0            # energy never outlives its battle
        st["plan"] = {"mode": "auto", "pair": None}
    _save(conn, st["id"], st, status)
    st["status"] = status
    return with_rating(conn, user_id, st)


STATS_MIN_ATTEMPTS = 3   # a tactic needs this many puzzles before it can be called the weakest
STATS_RATING_POINTS = 60   # rated puzzles shown in the rating trend
STATS_RECENT = 5


def _pct(n, d):
    return round(100 * n / d) if d else None


def battle_stats(conn, user_id):
    """Solve stats for puzzle battles: record, first-try solves (overall and per tactic), rating trend."""
    counts = {r[0]: r[1] for r in conn.execute(
        "SELECT status, COUNT(*) FROM battles WHERE user_id = ? GROUP BY status", (user_id,))}
    won, lost = counts.get("won", 0), counts.get("lost", 0)
    # One row per battle puzzle shown: its first try.
    rows = conn.execute(
        "SELECT pa.correct, pa.hinted, pa.deep_think, pa.think_ms, p.tactics FROM puzzle_attempts pa "
        "JOIN puzzles p ON p.id = pa.puzzle_id WHERE pa.user_id = ? AND pa.attempt_no = 1 "
        "AND p.lichess_id IS NOT NULL", (user_id,)).fetchall()
    clean = lambda r: bool(r["correct"]) and not r["hinted"]
    per = {}
    for r in rows:
        for k in core_tactics.of_puzzle(r["tactics"]) or ["general"]:
            d = per.setdefault(k, [0, 0])
            d[0] += 1
            d[1] += clean(r)
    tactics = sorted(({"key": k, "label": core_tactics.LABELS[k], "puzzles": n, "first_try": ok,
                       "rate": _pct(ok, n)} for k, (n, ok) in per.items()), key=lambda t: -t["puzzles"])
    rated = [t for t in tactics if t["puzzles"] >= STATS_MIN_ATTEMPTS and t["key"] != "general"]
    weakest = min(rated, key=lambda t: t["rate"]) if len(rated) > 1 else None
    per_battle = {r["battle_id"]: (r["n"], r["ok"]) for r in conn.execute(
        "SELECT battle_id, COUNT(*) n, SUM(correct = 1 AND hinted = 0) ok FROM puzzle_attempts "
        "WHERE user_id = ? AND battle_id IS NOT NULL AND attempt_no = 1 GROUP BY battle_id", (user_id,))}
    recent = []
    for r in conn.execute("SELECT id, status, state FROM battles WHERE user_id = ? AND status != 'active' "
                          "ORDER BY id DESC LIMIT ?", (user_id, STATS_RECENT)):
        st = json.loads(r["state"])
        n, ok = per_battle.get(r["id"], (0, 0))
        recent.append({"status": r["status"], "trainer": st.get("trainer"), "turns": st.get("turns", 0),
                       "puzzles": n, "first_try": ok or 0, "crits": st.get("crits", 0),
                       "gave_up": bool(st.get("fled"))})
    thinks = [r["think_ms"] for r in rows]
    return {
        "record": {"won": won, "lost": lost, "fled": counts.get("fled", 0), "win_rate": _pct(won, won + lost)},
        "puzzles": len(rows), "first_try": sum(clean(r) for r in rows),
        "first_try_rate": _pct(sum(clean(r) for r in rows), len(rows)),
        "crit_rate": _pct(sum(r["deep_think"] for r in rows), len(rows)),
        "avg_think_secs": round(sum(thinks) / len(thinks) / 1000) if thinks else None,
        "tactics": tactics, "weakest": weakest,
        "rating": ratings.summary(conn, user_id),
        "ratings": ratings.history(conn, user_id, STATS_RATING_POINTS), "recent": recent,
    }
