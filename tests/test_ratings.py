"""Tests for the Glicko battle rating. Run: python3 -m unittest discover -s tests"""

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
import ratings  # noqa: E402

MATE1 = ("6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", "a7a6 d1d8", "mate mateIn1 backRankMate")


class GlickoMathTest(unittest.TestCase):
    def test_glickman_paper_example(self):
        # Glickman, "The Glicko system", worked example: 1500/200 beats 1400/30, loses to
        # 1550/100 and 1700/300 -> 1464, RD 151.4.
        r, rd = ratings.glicko_update(1500, 200, [(1400, 30, 1), (1550, 100, 0), (1700, 300, 0)])
        self.assertAlmostEqual(r, 1464, delta=1)
        self.assertAlmostEqual(rd, 151.4, delta=0.5)

    def test_win_up_loss_down_and_rd_shrinks(self):
        up, rd1 = ratings.apply(1500, 350, 1400, 75, 1.0)
        down, _ = ratings.apply(1500, 350, 1400, 75, 0.0)
        self.assertGreater(up, 1500)
        self.assertLess(down, 1500)
        self.assertLess(rd1, 350)
        self.assertGreater(1500 - down, up - 1500)    # losing to an easier puzzle costs more
        self.assertEqual(ratings.apply(1500, 50, 1500, 75, 1.0)[1], ratings.MIN_RD)

    def test_rd_grows_while_idle(self):
        self.assertEqual(ratings.age_rd(100, 0), 100)
        self.assertGreater(ratings.age_rd(100, 30), 100)
        self.assertAlmostEqual(ratings.age_rd(ratings.MIN_RD, 365), ratings.MAX_RD, delta=0.01)
        self.assertEqual(ratings.age_rd(300, 10_000), ratings.MAX_RD)


class RatingFlowTest(unittest.TestCase):
    def setUp(self):
        self._floor, pf.ELO_FLOOR = pf.ELO_FLOOR, None   # fixtures are low-rated
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, 19, ?)",
                          (self.uid, self.uid))
        partner.set_partner(self.conn, self.uid, 19)
        for i, r in enumerate((1300, 1350, 1400, 1450, 1500, 1550)):
            self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes, rating_dev) "
                              "VALUES (?, ?, ?, ?, 90, ?, ?)", (f"p{i}", MATE1[0], MATE1[1], r, MATE1[2], 80))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        pf.ELO_FLOOR = self._floor
        self._dir.cleanup()

    def start(self):
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.conn.commit()
        return st

    def serve(self, nxt=False):
        p, info = battle.battle_puzzle(self.conn, self.uid, want_next=nxt, rng=random.Random(4))
        self.conn.commit()
        return p, info

    def test_give_up_counts_an_untried_puzzle_as_a_miss(self):
        self.start()
        self.serve()
        st = battle.give_up(self.conn, self.uid)
        self.conn.commit()
        self.assertTrue(st["last"]["rating"]["rated"])
        self.assertLess(st["player_rating"]["rating"], 1500)

    def test_give_up_after_trying_or_with_a_hint_changes_nothing_more(self):
        self.start()
        p, _ = self.serve()
        db.record_attempt(p["id"], {"correct": False, "attempt_no": 1, "think_ms": 100})
        after_miss = ratings.summary(self.conn, self.uid)["rating"]
        st = battle.give_up(self.conn, self.uid)
        self.conn.commit()
        self.assertIsNone(st["last"]["rating"])
        self.assertEqual(st["player_rating"]["rating"], after_miss)
        self.start()
        self.serve()
        st = battle.give_up(self.conn, self.uid, hinted=True)
        self.conn.commit()
        self.assertEqual(st["last"]["rating"], {"rated": False, "reason": "hint"})

    def test_a_puzzle_is_rated_only_the_first_time(self):
        self.start()
        first = lp.pick_puzzle(self.conn, self.uid, 1400)
        self.conn.commit()
        self.assertTrue(ratings.rate(self.conn, self.uid, first["id"], None, 1.0)["rated"])
        # The same Lichess puzzle handed out again (a new puzzles row) is unrated.
        self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics, status, lichess_id) "
                          "VALUES (?, 'x', '', 'battle', ?)", (self.uid, first["lichess_id"]))
        again = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.assertEqual(ratings.rate(self.conn, self.uid, again, None, 1.0), {"rated": False, "reason": "seen"})
        self.assertEqual(ratings.summary(self.conn, self.uid)["rated"], 1)

    def test_targets_rating_minus_100(self):
        self.start()
        self.assertEqual(ratings.target(self.conn, self.uid), 1400)
        p, _ = self.serve()
        self.assertLessEqual(abs(p["rating"] - 1400), lp.BAND)   # picked within the search band

    def test_backfill_rates_past_battle_puzzles_once(self):
        # Past play from before ratings existed: three battle puzzles, one hinted, one repeat.
        rows = []
        for lid, ok, hint in (("p0", 1, 0), ("p1", 0, 0), ("p2", 1, 1), ("p0", 1, 0)):
            self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics, status, lichess_id) "
                              "VALUES (?, 'x', '', 'battle', ?)", (self.uid, lid))
            pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, hinted) "
                              "VALUES (?, ?, 1, 1000, ?, ?)", (self.uid, pid, ok, hint))
            rows.append(pid)
        s = ratings.summary(self.conn, self.uid)
        self.assertEqual(s["rated"], 2)                  # p0 win + p1 loss; hint and repeat skipped
        self.assertTrue(s["provisional"])
        again = ratings.summary(self.conn, self.uid)     # second call doesn't redo it
        self.assertEqual(again, s)
        hist = self.conn.execute("SELECT lichess_id, score FROM rating_history ORDER BY id").fetchall()
        self.assertEqual([tuple(h) for h in hist], [("p0", 1.0), ("p1", 0.0)])

    def test_first_rating_during_an_attempt_is_reported_not_doubled(self):
        # No rating row yet: the first rated attempt triggers the backfill, which already
        # includes this attempt. It is reported as rated, and only counted once.
        self.start()
        p, _ = self.serve()
        self.conn.execute("DELETE FROM player_ratings")
        self.conn.commit()
        st = db.record_attempt(p["id"], {"correct": True, "attempt_no": 1, "think_ms": 100})["battle"]
        self.assertTrue(st["last"]["rating"]["rated"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM rating_history").fetchone()[0], 1)

    def test_reset_user_clears_ratings(self):
        self.start()
        p, _ = self.serve()
        db.record_attempt(p["id"], {"correct": True, "attempt_no": 1, "think_ms": 100})
        self.conn.close()
        db.delete_user("bobby")
        self.conn = db.get_db()
        for t in ("player_ratings", "rating_history"):
            self.assertEqual(self.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
