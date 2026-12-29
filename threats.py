"""Find the Threat: before an own-game puzzle, the player names what the opponent threatens.

The check is worked out ahead of time on the server (scripts/threat_backfill.py, and a small
background worker in app.py for puzzles imported later), so a puzzle never waits for the engine.
For each eligible puzzle we "pass" the player's turn and let Stockfish find the opponent's best
move. It is a threat when that move gains at least THREAT_CP over passing back (or mates), a
quiet position when nothing gains more than QUIET_CP, and anything in between is left out.

The page asks the question, then the ordinary puzzle starts. Nothing here touches puzzle status,
attempts, ratings, streaks, HP, XP, rewards or the think timer: this table only records the answer.
"""
import io
import os
import random
import shutil

import chess
import chess.engine
import chess.pgn


def get_db():
    import db   # db imports this module while it sets up its tables
    return db.get_db()

THREAT_CP = 200          # the opponent's move wins at least 2 pawns (or mates): a real threat
QUIET_CP = 50            # nothing gains more than half a pawn: a quiet position
MAX_TRIES = 3            # wrong tries before the answer is shown
EQUIV_CP = 50            # another opponent move this close to the best threat also counts as correct
ASK_THREAT = 1.0         # share of threat puzzles that get the question (one setting; 1.0 = every one)
ASK_QUIET = 1.0          # share of quiet puzzles that get it (quiet ones are rarer, so all of them)
OPEN_REASONS = ("unclear", "already decided")   # still asked (every puzzle looks the same), but not graded
DECIDED_CP = 1500        # the player is already winning or losing by this much: the question means nothing
LOOK_SECS = 0.6          # engine time per look; two looks per puzzle
MULTIPV = 5
MATE = 10000
PERSONAL = ("active", "bookmarked", "solved_retry")


class ThreatError(Exception):
    """A request that can't be carried out. Safe to show a kid."""


def init(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS puzzle_threats (
        puzzle_id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL,
        kind TEXT NOT NULL,              -- threat | quiet | skip
        reason TEXT,                     -- why a puzzle was skipped
        last_uci TEXT, last_san TEXT,    -- the opponent move that led to the puzzle
        threat_uci TEXT, threat_san TEXT, ok_uci TEXT,
        gain_cp INTEGER,
        asked INTEGER NOT NULL DEFAULT 0,
        answer TEXT, correct INTEGER,    -- the first try's answer and whether it was right
        tries INTEGER NOT NULL DEFAULT 0, ms INTEGER,
        answered_at TIMESTAMP,           -- set when the question is done (right, out of tries, or ungraded)
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_threats_user ON puzzle_threats(user_id)")
    if "tries" not in [r[1] for r in conn.execute("PRAGMA table_info(puzzle_threats)")]:
        conn.execute("ALTER TABLE puzzle_threats ADD COLUMN tries INTEGER NOT NULL DEFAULT 0")


def engine_path():
    """Stockfish on this machine, or None. Never downloads."""
    env = os.environ.get("FISCHER_STOCKFISH")
    if env and os.path.exists(env):
        return env
    found = shutil.which("stockfish")
    if found:
        return found
    try:
        import puzzles
        return puzzles.find_stockfish_binary(puzzles.STOCKFISH_DIR)
    except Exception:
        return None


def _key(fen):
    f = fen.split()
    return " ".join(f[:4])


def last_move(pgn, fen):
    """The move that led to `fen` in the game, as (board_before, move), or None."""
    try:
        game = chess.pgn.read_game(io.StringIO(pgn or ""))
    except Exception:
        return None
    if game is None:
        return None
    board, target = game.board(), _key(fen)
    for move in game.mainline_moves():
        before = board.copy(stack=False)
        board.push(move)
        if _key(board.fen()) == target:
            return before, move
    return None


def passed(board):
    """The same position with the other side to move (the player 'skips' a turn)."""
    b = board.copy(stack=False)
    b.push(chess.Move.null())
    return chess.Board(b.fen())   # drop the null move from the stack


def _cp(score):
    return max(-3000, min(3000, score.score(mate_score=MATE)))


def classify(board, engine, secs=LOOK_SECS):
    """Engine check for a position with the player to move.
    Returns {kind, threat_uci, threat_san, ok_uci, gain_cp, reason}."""
    if board.is_check():
        return {"kind": "skip", "reason": "in check"}
    if board.legal_moves.count() < 2:
        return {"kind": "skip", "reason": "one legal move"}
    if board.has_legal_en_passant():
        return {"kind": "skip", "reason": "en passant"}
    me = engine.analyse(board, chess.engine.Limit(time=secs))
    mine = _cp(me["score"].pov(board.turn))
    if abs(mine) >= DECIDED_CP:
        return {"kind": "skip", "reason": "already decided", "gain_cp": None}
    after = passed(board)
    infos = engine.analyse(after, chess.engine.Limit(time=secs), multipv=MULTIPV)
    lines = []
    for info in infos if isinstance(infos, list) else [infos]:
        pv = info.get("pv") or []
        if not pv:
            continue
        sc = info["score"].pov(after.turn)
        lines.append((pv[0], _cp(sc), sc.is_mate() and (sc.mate() or 0) > 0))
    if not lines:
        return {"kind": "skip", "reason": "no reply"}
    lines.sort(key=lambda x: -x[1])
    best, best_cp, best_mate = lines[0]
    gain = best_cp + mine
    if best_mate or gain >= THREAT_CP:
        ok = [m.uci() for m, cp, mate in lines if (mate if best_mate else cp >= best_cp - EQUIV_CP and cp + mine >= THREAT_CP)]
        return {"kind": "threat", "threat_uci": best.uci(), "threat_san": after.san(best),
                "ok_uci": ",".join(ok), "gain_cp": gain}
    if gain <= QUIET_CP:
        return {"kind": "quiet", "gain_cp": gain}
    return {"kind": "skip", "reason": "unclear", "gain_cp": gain}


def pending_ids(conn, limit=50, user_id=None):
    """Own-game puzzles in a queue that have not been checked yet."""
    sql = ("SELECT p.id FROM puzzles p LEFT JOIN puzzle_threats t ON t.puzzle_id = p.id "
           "WHERE t.puzzle_id IS NULL AND p.game_id IS NOT NULL AND p.status IN (?, ?, ?)")
    args = list(PERSONAL)
    if user_id is not None:
        sql += " AND p.user_id = ?"
        args.append(user_id)
    return [r[0] for r in conn.execute(sql + " ORDER BY p.id LIMIT ?", args + [limit])]


def check_puzzle(conn, puzzle_id, engine, rng=random, secs=LOOK_SECS):
    """Work out and store the check for one puzzle. Caller commits. Returns the stored kind."""
    row = conn.execute("SELECT p.id, p.user_id, p.fen, g.pgn FROM puzzles p JOIN games g ON g.id = p.game_id "
                       "WHERE p.id = ?", (puzzle_id,)).fetchone()
    if not row:
        return None
    found = last_move(row["pgn"], row["fen"])
    res = {"kind": "skip", "reason": "last move unknown"}
    last_uci = last_san = None
    if found:
        before, move = found
        last_uci, last_san = move.uci(), before.san(move)
        res = classify(chess.Board(row["fen"]), engine, secs)
    asked = 0
    if res["kind"] == "threat":
        asked = int(rng.random() < ASK_THREAT)
    elif res["kind"] == "quiet":
        asked = int(rng.random() < ASK_QUIET)
    elif res.get("reason") in OPEN_REASONS:
        asked = int(rng.random() < ASK_THREAT)   # asked like the rest so the question gives nothing away; not graded
    conn.execute("INSERT OR IGNORE INTO puzzle_threats (puzzle_id, user_id, kind, reason, last_uci, last_san, "
                 "threat_uci, threat_san, ok_uci, gain_cp, asked) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (row["id"], row["user_id"], res["kind"], res.get("reason"), last_uci, last_san,
                  res.get("threat_uci"), res.get("threat_san"), res.get("ok_uci"), res.get("gain_cp"), asked))
    return res["kind"]


def run_pending(conn, engine, limit=50, user_id=None, rng=random, secs=LOOK_SECS):
    """Check up to `limit` unchecked puzzles, committing after each. Returns {kind: count}."""
    out = {}
    for pid in pending_ids(conn, limit, user_id):
        try:
            k = check_puzzle(conn, pid, engine, rng, secs)
        except chess.engine.EngineError:
            continue
        conn.commit()
        out[k] = out.get(k, 0) + 1
    return out


def _askable(t):
    return t["kind"] in ("threat", "quiet") or (t["kind"] == "skip" and t["reason"] in OPEN_REASONS)


def state(puzzle_id):
    """What the page needs before the puzzle: the last move, and whether to ask. Never the answer."""
    conn = get_db()
    try:
        t = conn.execute("SELECT * FROM puzzle_threats WHERE puzzle_id = ?", (puzzle_id,)).fetchone()
        p = conn.execute("SELECT fen, status FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
    finally:
        conn.close()
    if not p:
        raise ThreatError("Unknown puzzle.")
    if not t:
        return {"ask": False, "last_uci": None}
    ask = bool(t["asked"]) and t["answered_at"] is None and _askable(t) and p["status"] in PERSONAL
    out = {"ask": ask, "last_uci": t["last_uci"], "last_san": t["last_san"]}
    if ask:
        out["fen"] = passed(chess.Board(p["fen"])).fen()
    return out


def answer(puzzle_id, given, ms=None):
    """Grade one try: a move in the passed position (uci) or 'none'.

    A wrong try keeps the question open (done: False, nothing revealed) until MAX_TRIES. The first
    try's answer and correctness are kept as the record; the question is done when a try is right,
    the tries run out, or the position is ungraded (any answer ends it)."""
    conn = get_db()
    try:
        t = conn.execute("SELECT * FROM puzzle_threats WHERE puzzle_id = ?", (puzzle_id,)).fetchone()
        p = conn.execute("SELECT fen FROM puzzles WHERE id = ?", (puzzle_id,)).fetchone()
        if not t or not p or not t["asked"] or not _askable(t):
            raise ThreatError("There is no question for this puzzle.")
        right = None
        if t["answered_at"] is None:
            given = str(given or "")
            if given != "none":
                after = passed(chess.Board(p["fen"]))
                try:
                    mv = chess.Move.from_uci(given)
                except ValueError:
                    raise ThreatError("Try a move for the other side.")
                if mv not in after.legal_moves:
                    raise ThreatError("Try a move for the other side.")
                given = mv.uci()
            if t["kind"] == "skip":
                right = None                  # an unclear or decided position: recorded, never graded
            elif t["kind"] == "quiet":
                right = given == "none"
            else:
                right = given != "none" and any(given[:4] == u[:4] for u in (t["ok_uci"] or t["threat_uci"]).split(","))
            try:
                ms = max(0, min(600000, int(ms))) if ms is not None else None
            except (TypeError, ValueError):
                ms = None
            tries = (t["tries"] or 0) + 1
            done = right is None or right or tries >= MAX_TRIES
            first = (t["tries"] or 0) == 0
            conn.execute("UPDATE puzzle_threats SET tries = ?, "
                         "answer = CASE WHEN ? THEN ? ELSE answer END, correct = CASE WHEN ? THEN ? ELSE correct END, "
                         "ms = ?, answered_at = CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END "
                         "WHERE puzzle_id = ? AND answered_at IS NULL",
                         (tries, first, given, first, None if right is None else int(right), ms, done, puzzle_id))
            conn.commit()
            t = conn.execute("SELECT * FROM puzzle_threats WHERE puzzle_id = ?", (puzzle_id,)).fetchone()
            if not done:
                return {"done": False, "correct": False, "tries": tries, "tries_left": MAX_TRIES - tries}
        graded = t["kind"] != "skip"
        if right is None and graded:          # asked again after it was finished: report the first try
            right = bool(t["correct"])
        return {"done": True, "correct": right if graded else None, "graded": graded,
                "kind": t["kind"] if graded else "open", "first_try": t["correct"] == 1 if graded else None,
                "tries": t["tries"], "threat_uci": t["threat_uci"], "threat_san": t["threat_san"]}
    finally:
        conn.close()
