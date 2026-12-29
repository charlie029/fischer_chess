"""Find the Threat: last move, engine classification, the stored question and grading."""
import os
import random
import sys
import tempfile
import unittest

import chess
import chess.engine

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import threats  # noqa: E402

PGN = '[Event "t"]\n[White "w"]\n[Black "bobby"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 *\n'
FEN = "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3"   # Black to move; White threatens Qxf7#


class FakeEngine:
    """Scores the player's position `mine` (player's view); after a pass, the opponent's lines."""
    def __init__(self, mine, lines):
        self.mine, self.lines = mine, lines

    def analyse(self, board, limit, multipv=None):
        if multipv is None:
            return {"score": chess.engine.PovScore(chess.engine.Cp(self.mine), board.turn)}
        out = []
        for uci, sc in self.lines:
            score = chess.engine.Mate(sc[1]) if isinstance(sc, tuple) else chess.engine.Cp(sc)
            out.append({"pv": [chess.Move.from_uci(uci)], "score": chess.engine.PovScore(score, board.turn)})
        return out


THREAT = FakeEngine(0, [("h5f7", ("mate", 1)), ("c4f7", 300), ("h5e5", 150)])
QUIET = FakeEngine(30, [("g1f3", -10), ("d2d3", -20)])


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "t.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        gid = self.conn.execute("INSERT INTO games (user_id, pgn, white, black) VALUES (?, ?, 'w', 'bobby')",
                                (self.uid, PGN)).lastrowid
        self.pid = self.add(gid, "active")
        self.conn.commit()

    def add(self, gid, status, fen=FEN):
        return self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, best_move_uci, best_move_san, reason, "
                                 "drop_cp, move_number, turn, status) VALUES (?, ?, ?, 'd8e7', 'Qe7', 'x', 300, 3, "
                                 "'black', ?)", (self.uid, gid, fen, status)).lastrowid

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old
        self._dir.cleanup()

    def check(self, engine):
        k = threats.check_puzzle(self.conn, self.pid, engine, random.Random(1))
        self.conn.commit()
        return k


class ClassifyTest(Base):
    def test_last_move_comes_from_the_game(self):
        before, move = threats.last_move(PGN, FEN)
        self.assertEqual((move.uci(), before.san(move)), ("f1c4", "Bc4"))
        self.assertIsNone(threats.last_move(PGN, "8/8/8/8/8/8/8/K6k w - - 0 1"))

    def test_mate_threat_and_equivalents(self):
        r = threats.classify(chess.Board(FEN), THREAT)
        self.assertEqual((r["kind"], r["threat_san"]), ("threat", "Qxf7#"))
        self.assertEqual(r["ok_uci"], "h5f7")                   # only the mate counts when a mate is threatened

    def test_material_threat_accepts_close_moves(self):
        eng = FakeEngine(0, [("c4f7", 320), ("h5f7", 300), ("h5e5", 120)])
        r = threats.classify(chess.Board(FEN), eng)
        self.assertEqual(r["kind"], "threat")
        self.assertEqual(set(r["ok_uci"].split(",")), {"c4f7", "h5f7"})

    def test_quiet_unclear_and_decided(self):
        self.assertEqual(threats.classify(chess.Board(FEN), QUIET)["kind"], "quiet")
        self.assertEqual(threats.classify(chess.Board(FEN), FakeEngine(0, [("g1f3", 120)]))["reason"], "unclear")
        self.assertEqual(threats.classify(chess.Board(FEN), FakeEngine(2000, [("g1f3", -1990)]))["reason"],
                         "already decided")

    def test_in_check_is_skipped(self):
        b = chess.Board("4k3/8/8/8/8/8/4q3/4K3 w - - 0 1")
        self.assertEqual(threats.classify(b, THREAT)["reason"], "in check")


class QuestionTest(Base):
    def test_state_never_leaks_the_answer(self):
        self.assertEqual(self.check(THREAT), "threat")
        st = threats.state(self.pid)
        self.assertTrue(st["ask"])
        self.assertEqual((st["last_uci"], st["last_san"]), ("f1c4", "Bc4"))
        self.assertEqual(chess.Board(st["fen"]).turn, chess.WHITE)    # the player skips: the opponent moves
        self.assertFalse({"threat_uci", "threat_san", "ok_uci", "kind"} & set(st))

    def test_wrong_tries_ask_again_then_show_the_threat(self):
        self.check(THREAT)
        r = threats.answer(self.pid, "g1f3", 4000)
        self.assertEqual((r["done"], r["correct"], r["tries_left"]), (False, False, 2))
        self.assertNotIn("threat_san", r)                          # nothing revealed while it asks again
        self.assertTrue(threats.state(self.pid)["ask"])            # still pending after a reload
        threats.answer(self.pid, "none")
        r = threats.answer(self.pid, "d2d3")
        self.assertEqual((r["done"], r["correct"], r["threat_san"], r["first_try"]), (True, False, "Qxf7#", False))
        self.assertFalse(threats.state(self.pid)["ask"])           # never asked again, even on a retry
        self.assertEqual(threats.answer(self.pid, "h5f7")["correct"], False)   # finished: a late try changes nothing
        row = self.conn.execute("SELECT answer, correct, tries FROM puzzle_threats WHERE puzzle_id = ?", (self.pid,)).fetchone()
        self.assertEqual(tuple(row), ("g1f3", 0, 3))               # the first try is the record

    def test_right_on_the_second_try(self):
        self.check(THREAT)
        threats.answer(self.pid, "none")
        r = threats.answer(self.pid, "h5f7")
        self.assertEqual((r["done"], r["correct"], r["first_try"]), (True, True, False))
        self.assertFalse(threats.state(self.pid)["ask"])

    def test_answers_never_touch_the_puzzle(self):
        self.check(THREAT)
        threats.answer(self.pid, "g1f3", 4000)
        p = self.conn.execute("SELECT status FROM puzzles WHERE id = ?", (self.pid,)).fetchone()[0]
        self.assertEqual(p, "active")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM puzzle_attempts").fetchone()[0], 0)

    def test_right_answer_and_no_threat_on_a_threat(self):
        self.check(THREAT)
        self.assertTrue(threats.answer(self.pid, "h5f7")["correct"])
        pid2 = self.add(self.conn.execute("SELECT game_id FROM puzzles WHERE id = ?", (self.pid,)).fetchone()[0],
                        "active", FEN.replace(" 3 3", " 3 4"))   # same position, its own row
        self.conn.commit()
        threats.check_puzzle(self.conn, pid2, THREAT, random.Random(1)); self.conn.commit()
        r = threats.answer(pid2, "none")
        self.assertEqual((r["done"], r["correct"]), (False, False))

    def test_quiet_position(self):
        self.check(QUIET)
        self.assertTrue(threats.state(self.pid)["ask"])
        self.assertTrue(threats.answer(self.pid, "none")["correct"])

    def test_illegal_answer_records_nothing(self):
        self.check(THREAT)
        with self.assertRaises(threats.ThreatError):
            threats.answer(self.pid, "e8e7")                       # a black move: not the opponent's
        with self.assertRaises(threats.ThreatError):
            threats.answer(self.pid, "zz")
        self.assertTrue(threats.state(self.pid)["ask"])

    def test_only_own_game_queue_puzzles_are_checked(self):
        battle = self.add(None, "battle")
        solved = self.add(self.conn.execute("SELECT game_id FROM puzzles WHERE id = ?", (self.pid,)).fetchone()[0],
                          "solved_first_try", FEN.replace(" 3 3", " 3 5"))
        self.conn.commit()
        ids = threats.pending_ids(self.conn)
        self.assertIn(self.pid, ids)
        self.assertNotIn(battle, ids)
        self.assertNotIn(solved, ids)
        self.assertEqual(threats.run_pending(self.conn, THREAT), {"threat": 1})
        self.assertEqual(threats.pending_ids(self.conn), [])

    def test_unclear_position_is_asked_but_not_graded(self):
        self.assertEqual(self.check(FakeEngine(0, [("g1f3", 120)])), "skip")
        self.assertTrue(threats.state(self.pid)["ask"])             # every puzzle looks the same to the player
        r = threats.answer(self.pid, "g1f3")
        self.assertEqual((r["graded"], r["correct"], r["kind"], r["threat_uci"]), (False, None, "open", None))
        self.assertFalse(threats.state(self.pid)["ask"])

    def test_in_check_is_never_asked(self):
        self.check(FakeEngine(0, []))
        self.conn.execute("UPDATE puzzle_threats SET kind = 'skip', reason = 'in check', asked = 0")
        self.conn.commit()
        self.assertFalse(threats.state(self.pid)["ask"])

    def test_unchecked_puzzle_asks_nothing(self):
        self.assertEqual(threats.state(self.pid), {"ask": False, "last_uci": None})


if __name__ == "__main__":
    unittest.main()
