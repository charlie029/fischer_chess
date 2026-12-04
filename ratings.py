"""Battle puzzle rating, the ChessTempo way: Glicko-1 with each puzzle as the opponent.

Every battle puzzle is a Lichess puzzle with its own rating. Solving it on the first try is a
win (1), a first-try miss is a loss (0), exactly like ChessTempo's standard (untimed) mode:
time never changes the result. The puzzle's Lichess rating stays fixed; only the player's
rating moves.

Rules (decided with Lin, Dec 2026):
  * a puzzle is rated only the first time the player sees it (a repeat is unrated)
  * a hinted solve is unrated
  * giving up a battle with an unattempted puzzle on the board counts as a miss on it
  * new players start at 1500, RD 350; the rating is "provisional" (shown with ?) above RD 110
  * battle puzzles are picked near rating - 100, ChessTempo's default difficulty

A player with no rating row yet is rated from their past battle attempts the first time it
is needed, so existing players start from what they've already played.
"""

import math
from datetime import datetime

START_RATING = 1500.0
START_RD = 350.0
MIN_RD = 50.0                  # keeps the rating able to move for a player who has played a lot
MAX_RD = 350.0
PUZZLE_RD = 75.0               # the importer only takes Lichess puzzles with RD <= 100
PROVISIONAL_RD = 110.0         # above this the rating is shown with a "?"
TARGET_OFFSET = 100            # ChessTempo's default: puzzles ~100 below your rating
# Glicko's c: an idle year takes the RD from MIN_RD back to MAX_RD.
RD_PER_DAY = math.sqrt((MAX_RD ** 2 - MIN_RD ** 2) / 365)
Q = math.log(10) / 400


def _g(rd):
    return 1 / math.sqrt(1 + 3 * Q * Q * rd * rd / math.pi ** 2)


def expected(r, rj, rdj):
    """Expected score against an opponent rated rj with deviation rdj."""
    return 1 / (1 + 10 ** (-_g(rdj) * (r - rj) / 400))


def glicko_update(r, rd, games):
    """One Glicko-1 rating period. games: [(opponent rating, opponent RD, score 0..1)].

    Returns (new rating, new RD). The RD is not floored here (see apply()).
    """
    if not games:
        return r, rd
    d2_inv = 0.0
    total = 0.0
    for rj, rdj, s in games:
        g = _g(rdj)
        e = expected(r, rj, rdj)
        d2_inv += Q * Q * g * g * e * (1 - e)
        total += g * (s - e)
    denom = 1 / (rd * rd) + d2_inv
    return r + Q / denom * total, math.sqrt(1 / denom)


def age_rd(rd, days):
    """RD grows while a player is idle (Glicko step 1), capped at MAX_RD."""
    return min(MAX_RD, math.sqrt(rd * rd + RD_PER_DAY ** 2 * max(0.0, days)))


def apply(r, rd, puzzle_rating, puzzle_rd, score):
    """Rate one puzzle as its own rating period. Returns (rating, rd)."""
    r2, rd2 = glicko_update(r, rd, [(puzzle_rating, puzzle_rd, score)])
    return r2, max(MIN_RD, rd2)


def _parse(ts):
    try:
        return datetime.strptime(str(ts)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _days_between(a, b):
    a, b = _parse(a), _parse(b)
    if not a or not b:
        return 0.0
    return max(0.0, (b - a).total_seconds() / 86400)


def _now(conn):
    return conn.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]


def _first_sighting(conn, user_id, puzzle_id, lichess_id):
    """True if this puzzle row is the first time the player was given this Lichess puzzle."""
    earlier = conn.execute("SELECT 1 FROM puzzles WHERE user_id = ? AND lichess_id = ? AND id < ? LIMIT 1",
                           (user_id, lichess_id, puzzle_id)).fetchone()
    return earlier is None


def _puzzle_row(conn, lichess_id):
    row = conn.execute("SELECT * FROM lichess_puzzles WHERE id = ?", (lichess_id,)).fetchone()
    if not row:
        return None
    dev = row["rating_dev"] if "rating_dev" in row.keys() else None
    return row["rating"], float(dev or PUZZLE_RD)


def _backfill(conn, user_id):
    """Rate a player's past battle puzzles in order, so they don't start from scratch."""
    r, rd, last = START_RATING, START_RD, None
    rows = conn.execute(
        """SELECT p.id AS pid, p.lichess_id, a.correct, a.hinted, a.battle_id, a.created_at
           FROM puzzles p JOIN puzzle_attempts a ON a.id = (
               SELECT MIN(id) FROM puzzle_attempts WHERE puzzle_id = p.id)
           WHERE p.user_id = ? AND p.lichess_id IS NOT NULL ORDER BY a.id""", (user_id,)).fetchall()
    for row in rows:
        if row["hinted"] or not _first_sighting(conn, user_id, row["pid"], row["lichess_id"]):
            continue
        pz = _puzzle_row(conn, row["lichess_id"])
        if not pz:
            continue
        if last:
            rd = age_rd(rd, _days_between(last, row["created_at"]))
        before = r
        r, rd = apply(r, rd, pz[0], pz[1], 1.0 if row["correct"] else 0.0)
        conn.execute("""INSERT OR IGNORE INTO rating_history (user_id, puzzle_id, lichess_id, battle_id,
                            puzzle_rating, score, rating_before, rating_after, rd_after, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                     (user_id, row["pid"], row["lichess_id"], row["battle_id"], pz[0],
                      1.0 if row["correct"] else 0.0, before, r, rd, row["created_at"]))
        last = row["created_at"]
    conn.execute("INSERT INTO player_ratings (user_id, rating, rd, updated_at) VALUES (?, ?, ?, ?)",
                 (user_id, r, rd, last or _now(conn)))


def _load(conn, user_id):
    row = conn.execute("SELECT rating, rd, updated_at FROM player_ratings WHERE user_id = ?",
                       (user_id,)).fetchone()
    if not row:
        _backfill(conn, user_id)
        row = conn.execute("SELECT rating, rd, updated_at FROM player_ratings WHERE user_id = ?",
                           (user_id,)).fetchone()
    return row["rating"], row["rd"], row["updated_at"]


def summary(conn, user_id):
    """The player's current rating for display. Caller commits (a first call may backfill)."""
    r, rd, updated = _load(conn, user_id)
    rd = age_rd(rd, _days_between(updated, _now(conn)))
    rated = conn.execute("SELECT COUNT(*) FROM rating_history WHERE user_id = ?", (user_id,)).fetchone()[0]
    return {"rating": round(r), "rd": round(rd), "provisional": rd > PROVISIONAL_RD, "rated": rated}


def target(conn, user_id):
    """The puzzle rating to aim battle puzzles at: rating - 100 (filters still clamp it)."""
    return round(_load(conn, user_id)[0]) - TARGET_OFFSET


def rate(conn, user_id, puzzle_id, battle_id, score, hinted=False):
    """Rate one battle puzzle for the player, if it should be. Caller commits.

    Call it once, on the player's first attempt at the puzzle (or on giving up with it
    unattempted). Returns {"rated": True, "before", "after", "delta", "rd", "puzzle_rating",
    "provisional"} or {"rated": False, "reason": "hint" | "seen" | "unknown"}.
    """
    row = conn.execute("SELECT lichess_id FROM puzzles WHERE id = ? AND user_id = ?",
                       (puzzle_id, user_id)).fetchone()
    if not row or not row["lichess_id"]:
        return {"rated": False, "reason": "unknown"}
    r, rd, updated = _load(conn, user_id)
    lid = row["lichess_id"]
    if hinted:
        return {"rated": False, "reason": "hint"}
    already = conn.execute("SELECT * FROM rating_history WHERE user_id = ? AND lichess_id = ?",
                           (user_id, lid)).fetchone()
    if already and already["puzzle_id"] == puzzle_id:
        # Already rated (a first-time backfill just covered this attempt): report it, don't redo it.
        return {"rated": True, "before": round(already["rating_before"]), "after": round(already["rating_after"]),
                "delta": round(already["rating_after"]) - round(already["rating_before"]),
                "rd": round(already["rd_after"]), "puzzle_rating": already["puzzle_rating"],
                "provisional": already["rd_after"] > PROVISIONAL_RD}
    if already or not _first_sighting(conn, user_id, puzzle_id, lid):
        return {"rated": False, "reason": "seen"}
    pz = _puzzle_row(conn, lid)
    if not pz:
        return {"rated": False, "reason": "unknown"}
    now = _now(conn)
    rd = age_rd(rd, _days_between(updated, now))
    r2, rd2 = apply(r, rd, pz[0], pz[1], score)
    conn.execute("""INSERT INTO rating_history (user_id, puzzle_id, lichess_id, battle_id, puzzle_rating,
                        score, rating_before, rating_after, rd_after, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                 (user_id, puzzle_id, lid, battle_id, pz[0], score, r, r2, rd2, now))
    conn.execute("UPDATE player_ratings SET rating = ?, rd = ?, updated_at = ? WHERE user_id = ?",
                 (r2, rd2, now, user_id))
    return {"rated": True, "before": round(r), "after": round(r2), "delta": round(r2) - round(r),
            "rd": round(rd2), "puzzle_rating": pz[0], "provisional": rd2 > PROVISIONAL_RD}


def history(conn, user_id, limit=60):
    """The last `limit` ratings, oldest first, for the trend chart."""
    rows = conn.execute("SELECT rating_after FROM rating_history WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                        (user_id, limit)).fetchall()
    return [round(r[0]) for r in reversed(rows)]
