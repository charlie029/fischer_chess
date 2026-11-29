"""Catch odds per solve: one flat table for every puzzle (SOLVE_ODDS), with retry and Kotov adjustments."""

import os
import random
import sys
import tempfile
import unittest
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import pokedex  # noqa: E402


class Fixed(random.Random):
    """random() always returns `value`."""
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


class CatchChanceTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "t.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old
        self._dir.cleanup()

    def puzzle(self, tactics=""):
        self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics) VALUES (?, 'x', ?)", (self.uid, tactics))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        return pid

    def test_table(self):
        self.assertEqual(pokedex.SOLVE_ODDS, {"common": 40, "uncommon": 15, "rare": 5, "legendary": 1})
        self.assertEqual(pokedex.solve_odds(False), {"common": 20, "uncommon": 7.5, "rare": 2.5, "legendary": 0.5})
        self.assertEqual(pokedex.solve_odds(True, kotov=True), {"common": 40, "uncommon": 15, "rare": 10, "legendary": 2})

    def test_roll_slices(self):
        # 0-1 legendary, 1-6 rare, 6-21 uncommon, 21-61 common, 61-100 nothing
        for x, want in ((0.005, "legendary"), (0.03, "rare"), (0.10, "uncommon"), (0.50, "common"), (0.70, None)):
            hit = pokedex.roll(True, set(), rng=Fixed(x))
            self.assertEqual(hit and hit[1], want, x)

    def test_puzzle_type_does_not_matter(self):
        for tactics in ("", "fork", "checkmate"):
            self.assertEqual(pokedex.catch_for_puzzle(self.conn, self.uid, self.puzzle(tactics), True,
                                                      rng=Fixed(0.005))["rarity"], "legendary")

    def test_miss_is_spent_and_cannot_be_rerolled(self):
        pz = self.puzzle()
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid, pz, True, rng=Fixed(0.9)))
        self.assertEqual(self.conn.execute("SELECT catch_rolled FROM puzzles WHERE id = ?", (pz,)).fetchone()[0], 1)
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid, pz, True, rng=Fixed(0.0)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0], 0)

    def test_overall_rates(self):
        rng = random.Random(7)
        n = 20000
        c = Counter((h[1] if h else None) for h in (pokedex.roll(True, set(), rng=rng) for _ in range(n)))
        for r, pct in pokedex.SOLVE_ODDS.items():
            self.assertAlmostEqual(100 * c[r] / n, pct, delta=1.2, msg=r)
        self.assertAlmostEqual(100 * c[None] / n, 39, delta=1.5)


if __name__ == "__main__":
    unittest.main()
