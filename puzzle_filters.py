"""Filters for choosing battle puzzles (see lichess_puzzles.py).

Every filter is optional and the groups combine with AND. The choices come from the Lichess
puzzle themes and opening tags, so the whitelist below is the only input the SQL ever sees as a
pattern; values are always passed as parameters.
"""

import core_tactics

ELO_FLOOR = 1700          # battle puzzles never go below this; a lower or missing Lowest Elo becomes it
DEFAULT_MIN_ELO = ELO_FLOOR   # what the page starts with
ELO_LOW, ELO_HIGH = 500, 2800

# (value, label). Values are Lichess theme names, or opening tag families.
PHASES = [("opening", "Opening"), ("middlegame", "Middlegame"), ("endgame", "Endgame")]
ENDGAMES = [("pawnEndgame", "Pawn endgame"), ("rookEndgame", "Rook endgame"),
            ("bishopEndgame", "Bishop endgame"), ("knightEndgame", "Knight endgame"),
            ("queenEndgame", "Queen endgame"), ("queenRookEndgame", "Queen and rook endgame")]
SOURCES = [("master", "A master played in the game"), ("masterVsMaster", "Master vs master"),
           ("superGM", "Super grandmaster game")]
GOALS = [("crushing", "Crushing: win a decisive advantage"), ("advantage", "Advantage: get ahead"),
         ("equality", "Equality: save a worse position"), ("mate", "Mate: checkmate the king")]
OPENINGS = [("Sicilian_Defense", "Sicilian Defense"), ("French_Defense", "French Defense"),
            ("Queens_Pawn_Game", "Queen's Pawn Game"), ("Caro-Kann_Defense", "Caro-Kann Defense"),
            ("Italian_Game", "Italian Game"), ("Scandinavian_Defense", "Scandinavian Defense"),
            ("Queens_Gambit_Declined", "Queen's Gambit Declined"), ("English_Opening", "English Opening"),
            ("Ruy_Lopez", "Ruy Lopez"), ("Indian_Defense", "Indian Defense"),
            ("Scotch_Game", "Scotch Game"), ("Philidor_Defense", "Philidor Defense")]

CORES = core_tactics.FILTERABLE
_CHOICES = {"core": CORES, "phase": PHASES, "endgame": ENDGAMES, "source": SOURCES, "goal": GOALS, "opening": OPENINGS}

# The tactic labels the app records for a puzzle -> the Lichess themes that train them.
TACTIC_THEMES = {
    "fork": ["fork"], "pin": ["pin"], "skewer": ["skewer"],
    "discovered attack": ["discoveredAttack", "discoveredCheck"], "discovered check": ["discoveredCheck"],
    "trapped piece": ["trappedPiece"], "promotion": ["promotion"],
    "hanging piece": ["hangingPiece"], "double check": ["doubleCheck"],
    "back rank mate": ["backRankMate"], "smothered mate": ["smotheredMate"], "checkmate": ["mate"],
}
WEAK_MIN_ATTEMPTS = 3     # a tactic needs this many first tries before it can be called a weak spot
WEAK_TOP = 3


class FilterError(ValueError):
    """A filter choice that can't be used. Safe to show a kid."""


def options():
    return {k: [{"value": v, "label": l} for v, l in c] for k, c in _CHOICES.items()}


def _elo(raw, name):
    if raw in (None, ""):
        return None
    try:
        v = int(raw)
    except (TypeError, ValueError):
        raise FilterError(f"{name} must be a number.")
    if isinstance(raw, bool) or not ELO_LOW <= v <= ELO_HIGH:
        raise FilterError(f"{name} must be between {ELO_LOW} and {ELO_HIGH}.")
    return v


def clean(raw):
    """Validate user-chosen filters. Returns the filters that are set; min_elo is always at least ELO_FLOOR."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    lo = _elo(raw.get("min_elo"), "Lowest Elo")
    hi = _elo(raw.get("max_elo"), "Highest Elo")
    if ELO_FLOOR:   # tests can set ELO_FLOOR = None to exercise the filters on easy fixtures
        lo = max(ELO_FLOOR, lo or 0)
        if hi is not None and hi < ELO_FLOOR:
            raise FilterError(f"Highest Elo must be at least {ELO_FLOOR}.")
    if lo is not None:
        out["min_elo"] = lo
    if hi is not None:
        out["max_elo"] = hi
    if lo is not None and hi is not None and lo > hi:
        raise FilterError("Lowest Elo can't be higher than the highest Elo.")
    for key, choices in _CHOICES.items():
        v = raw.get(key)
        if v in (None, ""):
            continue
        if not isinstance(v, str) or v not in {c[0] for c in choices}:
            raise FilterError(f"Unknown {key} choice.")
        out[key] = v
    if raw.get("weak_spots") is True:
        out["weak_spots"] = True
    return out


def describe(f):
    """Short human summary, for the battle status bar."""
    bits = []
    if f.get("min_elo") or f.get("max_elo"):
        lo, hi = f.get("min_elo"), f.get("max_elo")
        bits.append(f"Elo {lo}+" if hi is None else f"Elo {lo or ELO_LOW}-{hi}")
    for key, choices in _CHOICES.items():
        if key in f:
            bits.append(dict(choices)[f[key]].split(":")[0])
    if f.get("weak_spots"):
        bits.append("my weak spots")
    return " · ".join(bits)


def weak_spots(conn, user_id):
    """The tactics this player misses most on the first try, worst first.

    Counts every first attempt (own puzzles and battle puzzles). A tactic needs at least
    WEAK_MIN_ATTEMPTS first tries to count. Returns [{tactic, themes, attempts, misses, miss_rate}].
    """
    rows = conn.execute("""SELECT p.tactics AS tactics, a.correct AS correct
                           FROM puzzle_attempts a JOIN puzzles p ON p.id = a.puzzle_id
                           WHERE a.user_id = ? AND a.attempt_no = 1 AND p.tactics IS NOT NULL""",
                        (user_id,)).fetchall()
    seen, missed = {}, {}
    for r in rows:
        for t in {x.strip() for x in (r["tactics"] or "").split(",")}:
            if t in TACTIC_THEMES:
                seen[t] = seen.get(t, 0) + 1
                missed[t] = missed.get(t, 0) + (0 if r["correct"] else 1)
    spots = [{"tactic": t, "themes": TACTIC_THEMES[t], "attempts": n, "misses": missed[t],
              "miss_rate": round(100 * missed[t] / n)}
             for t, n in seen.items() if n >= WEAK_MIN_ATTEMPTS and missed[t] > 0]
    spots.sort(key=lambda s: (-s["miss_rate"], -s["misses"], s["tactic"]))
    return spots[:WEAK_TOP]


def _has_word(column):
    return f"(' ' || {column} || ' ') LIKE ?"


def where(f, weak_themes=None):
    """SQL fragment (starting with ' AND ') and its parameters for a cleaned filter dict."""
    sql, args = "", []
    if f.get("min_elo") is not None:
        sql += " AND rating >= ?"; args.append(f["min_elo"])
    if f.get("max_elo") is not None:
        sql += " AND rating <= ?"; args.append(f["max_elo"])
    if "core" in f:
        themes = core_tactics.THEMES[f["core"]]
        sql += " AND (" + " OR ".join(_has_word("themes") for _ in themes) + ")"
        args += [f"% {t} %" for t in themes]
    for key in ("phase", "endgame", "source", "goal"):
        if key in f:
            sql += " AND " + _has_word("themes"); args.append(f"% {f[key]} %")
    if "opening" in f:
        sql += " AND " + _has_word("openings"); args.append(f"% {f['opening']} %")
        # a family tag also appears as the prefix of its variations: match the family exactly
    if f.get("weak_spots") and weak_themes:
        sql += " AND (" + " OR ".join(_has_word("themes") for _ in weak_themes) + ")"
        args += [f"% {t} %" for t in weak_themes]
    return sql, args
