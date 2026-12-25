"""Partner Pokémon for Fischer Chess.

A player picks one caught Pokémon as a partner. It is the fighter in Puzzle Battles. After a
won battle the beaten opponent may drop food (see battle.py). The player feeds it to the
partner, which gains points in the food's tactic, levels up, and evolves along its real Gen 1
evolution line. Solving puzzles on the main Puzzles tab does not grow the partner. Nothing
decays and nothing is ever taken away; a partner that is not played just waits.
"""

import core_tactics
from pokedex import NAMES, TOTAL, local_today, rarity_of, sprite

# Evolution lines, base form first. Eevee is handled separately in _chain().
_LINES = [
    (1, 2, 3), (4, 5, 6), (7, 8, 9), (10, 11, 12), (13, 14, 15), (16, 17, 18), (19, 20), (21, 22),
    (23, 24), (25, 26), (27, 28), (29, 30, 31), (32, 33, 34), (35, 36), (37, 38), (39, 40),
    (41, 42), (43, 44, 45), (46, 47), (48, 49), (50, 51), (52, 53), (54, 55), (56, 57), (58, 59),
    (60, 61, 62), (63, 64, 65), (66, 67, 68), (69, 70, 71), (72, 73), (74, 75, 76), (77, 78),
    (79, 80), (81, 82), (84, 85), (86, 87), (88, 89), (90, 91), (92, 93, 94), (96, 97),
    (98, 99), (100, 101), (102, 103), (104, 105), (109, 110), (111, 112), (116, 117),
    (118, 119), (120, 121), (129, 130), (138, 139), (140, 141), (147, 148, 149),
]
EEVEE = 133
EEVEELUTIONS = (134, 135, 136)
_LINE_OF = {pid: line for line in _LINES for pid in line}

# Total points needed to reach level n is 2.5*(n-1)*(n+4): L2=15, L5=90, L10=315, L20=1140, L30=2465.
MAX_LEVEL = 30
EVOLVE_AT = (5, 10)   # a partner moves up one stage at each of these levels

FOOD_POINTS = {"small": 6, "medium": 12, "large": 24}
DAILY_FOOD_CAP = 3    # drops per local day; battles stay unlimited, extra wins just drop nothing


# A solved standard puzzle can also turn up a food, on top of the Pokémon roll. It is one roll per puzzle (made
# together with the catch roll, so re-solving cannot re-roll), counts against the same daily food limit as battle
# drops, and is never given to a player who has no partner to feed.
FOOD_FIND_ODDS = {"first": 12, "retry": 6}        # % chance for a first-try solve and for a solve after a miss
FOOD_FIND_SIZES = (("small", 85), ("medium", 15))  # then how big it is (never large: that is a battle prize)


def find_food(conn, user_id, puzzle_id, first_try, rng=None):
    """Maybe find a food after solving a standard puzzle. Returns the food dict or None. Caller commits."""
    import random
    rng = rng or random
    import team
    if not team.members(conn, user_id):
        return None
    if food_today(conn, user_id) >= DAILY_FOOD_CAP:
        return None
    if rng.random() * 100 >= FOOD_FIND_ODDS["first" if first_try else "retry"]:
        return None
    row = conn.execute("SELECT tactics, lichess_id FROM puzzles WHERE id = ? AND user_id = ?", (puzzle_id, user_id)).fetchone()
    if not row or row["lichess_id"]:
        return None                                # battle puzzles drop food in battle, not here
    cores = core_tactics.of_puzzle(row["tactics"])
    tactic = rng.choice(cores) if cores else "general"
    x = rng.random() * 100
    size = FOOD_FIND_SIZES[-1][0]
    for name, pct in FOOD_FIND_SIZES:
        if x < pct:
            size = name
            break
        x -= pct
    food = grant_food(conn, user_id, None, tactic, size)
    food["found"] = True
    return food


class PartnerError(Exception):
    pass


def xp_for_level(level):
    return 5 * (level - 1) * (level + 4) // 2


# Every Pokémon starts with a basic radar so no one begins as an empty chart. The base depends on
# the rarity of the species the player picked, and two tactics per species get a small lean so
# different Pokémon look different. It is a starting shape only: it adds no XP and no level, and
# on its own it never reaches the first mastery step (20 points).
BASE_POINTS = {"common": 4, "uncommon": 6, "rare": 8, "legendary": 10}
BASE_LEAN = 3


def base_radar(pokemon_id):
    """Starting points per core tactic for a species (deterministic, same every time)."""
    base = BASE_POINTS[rarity_of(pokemon_id)]
    tactics = [k for k in core_tactics.KEYS if k != "general"]
    first = pokemon_id % len(tactics)
    second = (pokemon_id * 3 + 2) % len(tactics)
    if second == first:
        second = (second + 1) % len(tactics)
    out = {k: base for k in core_tactics.KEYS}
    out[tactics[first]] += BASE_LEAN
    out[tactics[second]] += BASE_LEAN
    return out


def level_of(xp):
    level = 1
    while level < MAX_LEVEL and xp >= xp_for_level(level + 1):
        level += 1
    return level


def _chain(pokemon_id, user_id):
    if pokemon_id == EEVEE:
        # Which Eeveelution is fixed per player so it never changes under their feet.
        return (EEVEE, EEVEELUTIONS[user_id % 3])
    return _LINE_OF.get(pokemon_id, (pokemon_id,))


def form_for(pokemon_id, level, user_id=0):
    """The species a partner currently looks like at this level."""
    chain = _chain(pokemon_id, user_id)
    start = chain.index(pokemon_id) if pokemon_id in chain else 0
    gained = sum(1 for lv in EVOLVE_AT if level >= lv)
    return chain[min(start + gained, len(chain) - 1)]


def next_evolution(pokemon_id, level, user_id=0):
    """(level, species id) of the next evolution, or None when fully evolved."""
    chain = _chain(pokemon_id, user_id)
    now = form_for(pokemon_id, level, user_id)
    if chain.index(now) == len(chain) - 1:
        return None
    reached = sum(1 for lv in EVOLVE_AT if level >= lv)
    if reached >= len(EVOLVE_AT):
        return None
    return EVOLVE_AT[reached], chain[chain.index(now) + 1]


# When an evolution level comes but the partner has nothing left to evolve into (Mew has no line;
# a Charizard is already the last stage; a Charmeleon runs out at Lv 10), it earns a cosmetic
# badge instead, so levelling up still changes how it looks. The first such level gives the Star,
# the second the Crown.
MISSED_EVOLUTION_BADGES = ((1, "Star", "\u2b50"), (2, "Crown", "\U0001f451"))
SINGLE_STAGE_BADGES = MISSED_EVOLUTION_BADGES   # old name


def single_stage(pokemon_id, user_id=0):
    return len(_chain(pokemon_id, user_id)) == 1


def _evolutions_left(pokemon_id, user_id):
    """How many stages the picked Pokémon can still evolve through."""
    chain = _chain(pokemon_id, user_id)
    start = chain.index(pokemon_id) if pokemon_id in chain else 0
    return len(chain) - 1 - start


def _missed_levels(pokemon_id, user_id):
    """The evolution levels at which this partner has nothing to evolve into."""
    return EVOLVE_AT[min(_evolutions_left(pokemon_id, user_id), len(EVOLVE_AT)):]


def cosmetic_badge(pokemon_id, level, user_id=0):
    """(tier, label, emoji) of the highest badge earned, or None if no evolution level was missed."""
    missed = sum(1 for lv in _missed_levels(pokemon_id, user_id) if level >= lv)
    if not missed:
        return None
    return MISSED_EVOLUTION_BADGES[min(missed, len(MISSED_EVOLUTION_BADGES)) - 1]


def next_badge_level(pokemon_id, level, user_id=0):
    """The next level that will bring a badge instead of an evolution, or None."""
    return next((lv for lv in _missed_levels(pokemon_id, user_id) if level < lv), None)


def _owned(conn, user_id, pokemon_id):
    return conn.execute("SELECT 1 FROM pokedex_catches WHERE user_id = ? AND pokemon_id = ? LIMIT 1",
                        (user_id, pokemon_id)).fetchone() is not None


def _xp(conn, user_id, pokemon_id):
    row = conn.execute("SELECT xp FROM partner_xp WHERE user_id = ? AND pokemon_id = ?",
                       (user_id, pokemon_id)).fetchone()
    return row[0] if row else 0


def tactic_points(conn, user_id, pokemon_id):
    """Points per core tactic. "general" is whatever total XP isn't in a specific tactic."""
    pts = {r[0]: r[1] for r in conn.execute(
        "SELECT tactic, points FROM partner_tactic_xp WHERE user_id = ? AND pokemon_id = ?",
        (user_id, pokemon_id))}
    out = {k: pts.get(k, 0) for k in core_tactics.KEYS if k != "general"}
    out["general"] = max(0, _xp(conn, user_id, pokemon_id) - sum(out.values()))
    return out


def describe(conn, user_id, pokemon_id):
    xp = _xp(conn, user_id, pokemon_id)
    earned = tactic_points(conn, user_id, pokemon_id)
    base = base_radar(pokemon_id)
    points = {k: earned[k] + base[k] for k in earned}
    level = level_of(xp)
    form = form_for(pokemon_id, level, user_id)
    base_xp, top_xp = xp_for_level(level), xp_for_level(level + 1)
    nxt = next_evolution(pokemon_id, level, user_id)
    badge = cosmetic_badge(pokemon_id, level, user_id)
    return {
        "pokemon_id": pokemon_id, "id": form, "name": NAMES[form - 1], "base_name": NAMES[pokemon_id - 1],
        "rarity": rarity_of(form), "image": sprite(form), "level": level, "xp": xp,
        "xp_in_level": xp - base_xp, "xp_to_next": None if level >= MAX_LEVEL else top_xp - base_xp,
        "max_level": level >= MAX_LEVEL,
        "evolves_at": nxt[0] if nxt else None,
        "evolves_into": NAMES[nxt[1] - 1] if nxt else None,
        "badge": {"tier": badge[0], "label": badge[1], "emoji": badge[2]} if badge else None,
        "badge_at": next_badge_level(pokemon_id, level, user_id),
        "radar": [{"key": k, "label": core_tactics.LABELS[k], "emoji": core_tactics.EMOJI[k],
                   "points": points[k], "base": base[k]} for k in core_tactics.KEYS],
    }


def get_partner(conn, user_id):
    """The active partner, or None if none is set or its species is no longer owned."""
    row = conn.execute("SELECT pokemon_id FROM partner_active WHERE user_id = ?", (user_id,)).fetchone()
    if not row or not _owned(conn, user_id, row[0]):
        return None
    return describe(conn, user_id, row[0])


def candidates(conn, user_id):
    ids = [r[0] for r in conn.execute(
        "SELECT DISTINCT pokemon_id FROM pokedex_catches WHERE user_id = ? ORDER BY pokemon_id", (user_id,))]
    return [describe(conn, user_id, p) for p in ids]


def set_partner(conn, user_id, pokemon_id):
    if not isinstance(pokemon_id, int) or isinstance(pokemon_id, bool) or not 1 <= pokemon_id <= TOTAL:
        raise PartnerError("Pick a Pokémon from your Pokédex.")
    if not _owned(conn, user_id, pokemon_id):
        raise PartnerError("You have not caught that Pokémon yet.")
    conn.execute("INSERT INTO partner_active (user_id, pokemon_id) VALUES (?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET pokemon_id = excluded.pokemon_id",
                 (user_id, pokemon_id))
    return describe(conn, user_id, pokemon_id)


def food_today(conn, user_id):
    return conn.execute("SELECT COUNT(*) FROM partner_food WHERE user_id = ? AND day = ?",
                        (user_id, local_today().isoformat())).fetchone()[0]


def grant_food(conn, user_id, battle_id, tactic, size):
    """Put a food drop in the player's bag. Caller commits."""
    if tactic not in core_tactics.KEYS or size not in FOOD_POINTS:
        raise PartnerError("Bad food.")
    cur = conn.execute("INSERT INTO partner_food (user_id, battle_id, tactic, points, day) VALUES (?, ?, ?, ?, ?)",
                       (user_id, battle_id, tactic, FOOD_POINTS[size], local_today().isoformat()))
    return _food_dict(cur.lastrowid, tactic, FOOD_POINTS[size])


def _food_dict(food_id, tactic, points):
    size = next((n for n, p in FOOD_POINTS.items() if p == points), "small")
    return {"id": food_id, "tactic": tactic, "points": points, "size": size,
            "label": core_tactics.LABELS[tactic], "emoji": core_tactics.EMOJI[tactic]}


def bag(conn, user_id):
    """Food that has not been eaten yet, oldest first."""
    return [_food_dict(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT id, tactic, points FROM partner_food WHERE user_id = ? AND eaten_at IS NULL ORDER BY id",
        (user_id,))]


def feed(conn, user_id, food_id, pokemon_id=None):
    """A team member eats one food (the Fischer partner unless pokemon_id names another teammate).
    Returns what changed, or raises PartnerError. Caller commits. Only that Pokémon gains."""
    if pokemon_id is None:
        row = conn.execute("SELECT pokemon_id FROM partner_active WHERE user_id = ?", (user_id,)).fetchone()
        if not row or not _owned(conn, user_id, row[0]):
            raise PartnerError("Pick a partner first.")
        pid = row[0]
    else:
        import team
        if isinstance(pokemon_id, bool) or not isinstance(pokemon_id, int) or pokemon_id not in team.slot_ids(conn, user_id).values():
            raise PartnerError("Only a teammate can eat. Put that Pokémon on your team first.")
        pid = pokemon_id
    food = conn.execute("SELECT id, tactic, points FROM partner_food "
                        "WHERE id = ? AND user_id = ? AND eaten_at IS NULL", (food_id, user_id)).fetchone() \
        if isinstance(food_id, int) and not isinstance(food_id, bool) else None
    if not food:
        raise PartnerError("That food isn't in your bag.")
    # Claim it first: if two taps race, only one UPDATE finds it still uneaten.
    claimed = conn.execute("UPDATE partner_food SET eaten_at = CURRENT_TIMESTAMP, pokemon_id = ? "
                           "WHERE id = ? AND eaten_at IS NULL", (pid, food_id)).rowcount
    if not claimed:
        raise PartnerError("That food isn't in your bag.")
    before = _xp(conn, user_id, pid)
    old_level = level_of(before)
    old_form = form_for(pid, old_level, user_id)
    gain = food["points"]
    conn.execute("INSERT INTO partner_xp (user_id, pokemon_id, xp) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id, pokemon_id) DO UPDATE SET xp = xp + excluded.xp", (user_id, pid, gain))
    if food["tactic"] != "general":
        conn.execute("INSERT INTO partner_tactic_xp (user_id, pokemon_id, tactic, points) VALUES (?, ?, ?, ?) "
                     "ON CONFLICT(user_id, pokemon_id, tactic) DO UPDATE SET points = points + excluded.points",
                     (user_id, pid, food["tactic"], gain))
    state = describe(conn, user_id, pid)
    evolved = state["id"] != old_form
    return {"food_id": food["id"], "gain": gain, "tactic": food["tactic"], "label": core_tactics.LABELS[food["tactic"]],
            "emoji": core_tactics.EMOJI[food["tactic"]], "leveled_up": state["level"] > old_level,
            "old_level": old_level, "evolved": evolved,
            "from_name": NAMES[old_form - 1] if evolved else None, "partner": state}
