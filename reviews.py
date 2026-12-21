"""Play as Your Opponent: a record of each review a player started.

The review itself runs in the page (templates/index.html). Nothing here touches puzzle status,
attempts, ratings, streaks, HP, XP or catches: a review is practice, and this table only counts
what happened so scripts/review_report.py can say whether the interruption is worthwhile.
"""
import chess

from db import get_db

SOURCES = ("wrong_move", "candidate")          # a wrong move on the board, or "Test this move" after a solve
OUTCOMES = ("offered", "declined", "started", "correct", "gave_up", "later")
FINAL = ("declined", "correct", "gave_up", "later")
MAX_TRIES = 50


class ReviewError(Exception):
    pass


def start(puzzle_id, tried_uci, source=None):
    """Log an offered review for the puzzle's owner. The tried move must be legal in the puzzle."""
    source = source if source in SOURCES else "wrong_move"
    conn = get_db()
    try:
        row = conn.execute("SELECT user_id, fen FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
        if not row:
            raise ReviewError("Unknown puzzle.")
        try:
            board = chess.Board(row["fen"])
            move = chess.Move.from_uci(str(tried_uci or ""))
        except ValueError:
            raise ReviewError("Bad move.")
        if move not in board.legal_moves:
            raise ReviewError("Bad move.")
        cur = conn.execute("INSERT INTO opponent_reviews (user_id, puzzle_id, tried_uci, source) VALUES (?, ?, ?, ?)",
                           (row["user_id"], puzzle_id, move.uci(), source))
        conn.commit()
        return {"review_id": cur.lastrowid}
    finally:
        conn.close()


def update(review_id, outcome, wrong_tries=None):
    """Set how a review ended. A finished review is never rewritten."""
    if outcome not in OUTCOMES:
        raise ReviewError("Bad outcome.")
    try:
        tries = max(0, min(int(wrong_tries or 0), MAX_TRIES))
    except (TypeError, ValueError):
        raise ReviewError("Bad count.")
    conn = get_db()
    try:
        row = conn.execute("SELECT outcome FROM opponent_reviews WHERE id = ?", (review_id,)).fetchone()
        if not row:
            raise ReviewError("Unknown review.")
        if row["outcome"] in FINAL:
            return {"outcome": row["outcome"]}
        conn.execute("UPDATE opponent_reviews SET outcome = ?, wrong_tries = ?, updated_at = CURRENT_TIMESTAMP "
                     "WHERE id = ?", (outcome, tries, review_id))
        conn.commit()
        return {"outcome": outcome}
    finally:
        conn.close()


def report(conn):
    """Per player: reviews and how they ended, split by where they began."""
    rows = conn.execute("""SELECT u.username AS player, r.source, r.outcome, COUNT(*) AS n,
                                  SUM(r.wrong_tries) AS wrong_tries
                           FROM opponent_reviews r JOIN users u ON u.id = r.user_id
                           GROUP BY u.username, r.source, r.outcome ORDER BY u.username, r.source, r.outcome""").fetchall()
    return [dict(r) for r in rows]
