"""Play as Your Opponent: review log, and Worth a 2nd Look for battle puzzles."""
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import battle  # noqa: E402
import db  # noqa: E402
import lichess_puzzles as lp  # noqa: E402
import partner  # noqa: E402
import puzzle_filters as pf  # noqa: E402
import reviews  # noqa: E402

FEN = "6k1/8/8/4n3/8/8/3Q2P1/6K1 w - - 0 1"
MATE1 = ("m1", "6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", "a7a6 d1d8", 800, "mate mateIn1 backRankMate")


class Base(unittest.TestCase):
    def setUp(self):
        self._floor, pf.ELO_FLOOR = pf.ELO_FLOOR, None
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        self.conn.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, best_move_san, reason, drop_cp, "
                          "move_number, turn, status) VALUES (?, ?, 'g1h1', 'Kh1', 'x', 300, 20, 'white', 'active')",
                          (self.uid, FEN))
        self.pid = self.conn.execute("SELECT MAX(id) FROM puzzles").fetchone()[0]
        self.conn.commit()

    def tearDown(self):
        pf.ELO_FLOOR = self._floor
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()


class ReviewLogTest(Base):
    def test_start_and_finish(self):
        r = reviews.start(self.pid, "g2g3")
        self.assertEqual(reviews.update(r["review_id"], "correct", 2)["outcome"], "correct")
        row = self.conn.execute("SELECT * FROM opponent_reviews").fetchone()
        self.assertEqual((row["user_id"], row["tried_uci"], row["outcome"], row["wrong_tries"]),
                         (self.uid, "g2g3", "correct", 2))

    def test_final_outcome_is_not_rewritten(self):
        r = reviews.start(self.pid, "g2g3")
        reviews.update(r["review_id"], "later")
        self.assertEqual(reviews.update(r["review_id"], "correct")["outcome"], "later")

    def test_illegal_move_and_bad_outcome_rejected(self):
        with self.assertRaises(reviews.ReviewError):
            reviews.start(self.pid, "a1a8")
        with self.assertRaises(reviews.ReviewError):
            reviews.start(99999, "g2g3")
        r = reviews.start(self.pid, "g2g3")
        with self.assertRaises(reviews.ReviewError):
            reviews.update(r["review_id"], "won_a_prize")

    def test_reviews_never_touch_puzzle_status_attempts_or_catches(self):
        r = reviews.start(self.pid, "g2g3")
        reviews.update(r["review_id"], "correct")
        self.assertEqual(self.conn.execute("SELECT status FROM puzzles WHERE id=?", (self.pid,)).fetchone()[0], "active")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM puzzle_attempts").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0], 0)

    def test_report_counts_per_player(self):
        for oc in ("correct", "later", "correct"):
            reviews.update(reviews.start(self.pid, "g2g3")["review_id"], oc)
        rows = {(r["outcome"]): r["n"] for r in reviews.report(self.conn)}
        self.assertEqual(rows, {"correct": 2, "later": 1})


class BattleSecondLookTest(Base):
    def setUp(self):
        super().setUp()
        for pid in (19, 16):
            self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                              (self.uid, pid, self.uid))
        self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes) "
                          "VALUES ('p0', ?, ?, 900, 90, ?)", (MATE1[1], MATE1[2], MATE1[4]))
        partner.set_partner(self.conn, self.uid, 19)
        self.conn.commit()
        battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        p, _ = battle.battle_puzzle(self.conn, self.uid)
        self.conn.commit()
        self.bid = p["id"]

    def queue_ids(self):
        return [r["id"] for r in db.get_queue_puzzles(self.uid)]

    def test_bookmark_adds_to_queue_without_changing_status(self):
        self.assertNotIn(self.bid, self.queue_ids())
        db.update_puzzle_status(self.bid, "bookmarked")
        self.assertIn(self.bid, self.queue_ids())
        self.assertEqual(self.conn.execute("SELECT status FROM puzzles WHERE id=?", (self.bid,)).fetchone()[0], "battle")

    def test_solving_from_queue_leaves_pool_and_pays_nothing(self):
        db.update_puzzle_status(self.bid, "bookmarked")
        res = db.update_puzzle_status(self.bid, "solved_retry", {"attempt_no": 2, "think_ms": 1000, "correct": True})
        self.assertNotIn(self.bid, self.queue_ids())
        self.assertIsNone(res["caught"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE caught_by=?", (self.uid,)).fetchone()[0], 2)

    def test_replay_of_an_old_battle_puzzle_never_fights(self):
        db.update_puzzle_status(self.bid, "bookmarked")
        st = battle.active_battle(self.conn, self.uid)
        st["current"] = None
        battle._save(self.conn, st["id"], st, "active")
        self.conn.commit()
        hp = battle.active_battle(self.conn, self.uid)["me"]["cur_hp"]
        res = db.update_puzzle_status(self.bid, "bookmarked", None)
        self.assertIsNone(battle.on_attempt(self.conn, self.bid, {"correct": False, "attempt_no": 1}, False))
        self.assertEqual(battle.active_battle(self.conn, self.uid)["me"]["cur_hp"], hp)


if __name__ == "__main__":
    unittest.main()
