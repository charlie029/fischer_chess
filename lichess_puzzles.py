"""Battle puzzles from the Lichess puzzle database (https://database.lichess.org/#puzzles).

The database is released under CC0. import_lichess_puzzles.py loads a rated sample into the
lichess_puzzles table. During a battle, pick_puzzle() hands the player one near their current
battle level and copies it into the puzzles table with status 'battle'. Because it is an
ordinary puzzles row, attempts, think time, deep-think and Kotov bonuses and battle damage all
work as they do for the player's own puzzles. 'battle' rows never count as solved puzzles, so
they don't touch streaks, badges, the Pokédex or the player's own queue.

Lichess stores a puzzle as the position before the opponent's last move plus a move list:
moves[0] is that opponent move (the "setup", played for you on screen) and the rest alternate
solver, opponent, solver ... ending on a solver move. The page plays the opponent's replies and
the player has to find every solver move. Long puzzles are skipped (MAX_MOVES) to keep
battles quick.
"""

import random

import re

import chess

import puzzle_filters

START_RATING = 1000
MIN_RATING, MAX_RATING = 500, 2100   # target clamp; the installed puzzles go up to ~2200
MAX_MOVES = 8           # setup move + at most 4 solver moves and 3 replies
BAND = 150              # first search window around the battle level, doubled up to 3 times

# Lichess theme -> the tactic labels the rest of the app (battle types, difficulty) uses.
THEME_TACTICS = {
    "fork": "fork", "pin": "pin", "skewer": "skewer", "discoveredAttack": "discovered attack",
    "trappedPiece": "trapped piece", "promotion": "promotion", "hangingPiece": "hanging piece",
    "capturingDefender": "capture", "doubleCheck": "double check", "backRankMate": "back rank mate",
    "smotheredMate": "smothered mate", "mate": "checkmate", "mateIn1": "checkmate",
    "mateIn2": "checkmate", "mateIn3": "checkmate", "mateIn4": "checkmate", "mateIn5": "checkmate",
}


class PuzzleError(ValueError):
    """A battle puzzle request that can't be carried out. Safe to show a kid."""


def build_puzzle(fen, moves, themes):
    """Turn a Lichess row into the fields of a one-move puzzle, or None if it is unusable."""
    parts = (moves or "").split()
    if len(parts) < 2 or len(parts) > MAX_MOVES or len(parts) % 2 == 1:
        return None   # a puzzle always ends on a solver move, so setup + pairs = an even count
    try:
        board = chess.Board(fen)
        for u in parts:            # every move must be legal in sequence
            board.push_uci(u)
        board = chess.Board(fen)
        board.push_uci(parts[0])
        solution = chess.Move.from_uci(parts[1])
        if solution not in board.legal_moves:
            return None
        san = board.san(solution)
        gives_mate = False
        tags = []
        for t in (themes or "").split():
            label = THEME_TACTICS.get(t)
            if label and label not in tags:
                tags.append(label)
        if board.is_capture(solution) and "capture" not in tags:
            tags.append("capture")
        board.push(solution)
        gives_mate = board.is_checkmate()
        if board.is_check() and "check" not in tags:
            tags.append("check")
        board.pop()
        acceptable = []
        if gives_mate:
            # Any other mate in one is as good as the book move.
            for m in list(board.legal_moves):
                if m == solution:
                    continue
                board.push(m)
                if board.is_checkmate():
                    acceptable.append(m.uci())
                board.pop()
        return {"fen": board.fen(), "pre_fen": fen, "setup_uci": parts[0], "line": parts[1:],
                "best_move_uci": solution.uci(), "best_move_san": san,
                "turn": "white" if board.turn == chess.WHITE else "black",
                "move_number": board.fullmove_number, "tactics": ",".join(tags),
                "acceptable_uci": ",".join(acceptable)}
    except (ValueError, AssertionError):
        return None


def count(conn):
    return conn.execute("SELECT COUNT(*) FROM lichess_puzzles").fetchone()[0]


_N_MOVES = "(length(moves) - length(replace(moves, ' ', '')) + 1)"
_GAME_URL = re.compile(r"^https://lichess\.org/(?:game/)?([A-Za-z0-9]{8})(?:/(white|black))?(?:#(\d{1,3}))?$")


def game_link(url):
    """Parse a puzzle's GameUrl into a safe link and parts, or None if it isn't a Lichess game."""
    m = _GAME_URL.match(url or "")
    if not m:
        return None
    gid, color, ply = m.groups()
    # Rebuilt from the validated parts, so the link is always plain https://lichess.org/<id>[/color][#ply].
    url = f"https://lichess.org/{gid}" + (f"/{color}" if color else "") + (f"#{ply}" if ply else "")
    return {"game_id": gid, "game_url": url, "game_color": color, "game_ply": int(ply) if ply else None}


def _weak_themes(conn, user_id, filters):
    if not filters or not filters.get("weak_spots"):
        return None
    return sorted({t for s in puzzle_filters.weak_spots(conn, user_id) for t in s["themes"]}) or None


def count_matching(conn, user_id, filters):
    """How many installed puzzles fit these filters (ignores the battle level and repeats)."""
    extra, fargs = puzzle_filters.where(filters or {}, _weak_themes(conn, user_id, filters))
    return conn.execute(f"SELECT COUNT(*) FROM lichess_puzzles WHERE {_N_MOVES} BETWEEN 2 AND ? "
                        f"AND {_N_MOVES} % 2 = 0{extra}", [MAX_MOVES] + fargs).fetchone()[0]


def _find(conn, user_id, target, rng, unseen_only, filters):
    seen = "AND id NOT IN (SELECT lichess_id FROM puzzles WHERE user_id = ? AND lichess_id IS NOT NULL)" \
        if unseen_only else ""
    extra, fargs = puzzle_filters.where(filters or {}, _weak_themes(conn, user_id, filters))
    band = BAND
    for _ in range(4):
        args = [target - band, target + band, MAX_MOVES] + ([user_id] if unseen_only else [])
        rows = conn.execute(f"SELECT * FROM lichess_puzzles WHERE rating BETWEEN ? AND ? "
                            f"AND {_N_MOVES} BETWEEN 2 AND ? AND {_N_MOVES} % 2 = 0 {seen}{extra} "
                            "ORDER BY RANDOM() LIMIT 50", args + fargs).fetchall()
        if rows:
            return rng.choice(rows)
        band *= 2
    return None


def pick_puzzle(conn, user_id, target, rng=random, filters=None):
    """Copy a fresh Lichess puzzle near `target` into the puzzles table. Caller commits.

    Returns a dict shaped like a queue row, plus rating and lichess_id.
    """
    if not count(conn):
        raise PuzzleError("No battle puzzles are installed yet. A parent can run "
                          "import_lichess_puzzles.py to add them.")
    filters = filters or {}
    target = max(MIN_RATING, min(MAX_RATING, int(target or START_RATING)))
    if filters.get("min_elo") is not None:      # the battle level never drops below the chosen floor
        target = max(target, filters["min_elo"])
    if filters.get("max_elo") is not None:
        target = min(target, filters["max_elo"])
    row = (_find(conn, user_id, target, rng, True, filters)
           or _find(conn, user_id, target, rng, False, filters))
    if row is None:
        raise PuzzleError("No puzzles match these filters. Try loosening one." if filters
                          else "Couldn't find a battle puzzle. Try again.")
    p = build_puzzle(row["fen"], row["moves"], row["themes"])
    if p is None:   # a bad row should never reach here; drop it so it can't come back
        conn.execute("DELETE FROM lichess_puzzles WHERE id = ?", (row["id"],))
        return pick_puzzle(conn, user_id, target, rng, filters)
    cur = conn.execute(
        """INSERT INTO puzzles (user_id, game_id, fen, best_move_uci, best_move_san, reason, drop_cp,
                                move_number, turn, tactics, acceptable_uci, status, lichess_id)
           VALUES (?, NULL, ?, ?, ?, 'Lichess puzzle', 0, ?, ?, ?, ?, 'battle', ?)""",
        (user_id, p["fen"], p["best_move_uci"], p["best_move_san"], p["move_number"], p["turn"],
         p["tactics"], p["acceptable_uci"], row["id"]))
    # pre_fen / setup_uci / line go to the page only: it plays the setup move, then the opponent's
    # replies. Damage is still decided server-side from the attempts the page reports.
    return dict(p, id=cur.lastrowid, status="battle", reason="Lichess puzzle",
                lichess_id=row["id"], rating=row["rating"], themes=row["themes"],
                opening=_opening_name(row["openings"]), **(game_link(row["game_url"]) or {}))


def serve_existing(conn, user_id, puzzle_id):
    """Rebuild an already-issued battle puzzle (same puzzles row), or None if it's gone."""
    row = conn.execute("SELECT lp.*, p.id AS pid FROM puzzles p JOIN lichess_puzzles lp ON lp.id = p.lichess_id "
                       "WHERE p.id = ? AND p.user_id = ?", (puzzle_id, user_id)).fetchone()
    if not row:
        return None
    p = build_puzzle(row["fen"], row["moves"], row["themes"])
    if p is None:
        return None
    return dict(p, id=row["pid"], status="battle", reason="Lichess puzzle",
                lichess_id=row["id"], rating=row["rating"], themes=row["themes"],
                opening=_opening_name(row["openings"]), **(game_link(row["game_url"]) or {}))


def _opening_name(tags):
    """'Sicilian_Defense Sicilian_Defense_Najdorf_Variation' -> 'Sicilian Defense: Najdorf Variation'."""
    parts = (tags or "").split()
    if not parts:
        return None
    family = parts[0]
    name = family.replace("_", " ")
    if len(parts) > 1 and parts[-1].startswith(family + "_"):
        name += ": " + parts[-1][len(family) + 1:].replace("_", " ")
    return name
