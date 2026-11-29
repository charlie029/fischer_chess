"""Catch chance per solve: the rolled rarity decides how likely a solve is to actually catch."""

import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import pokedex  # noqa: E402


class Fixed(random.Random):
    """random() always returns `value`; choices() picks the first rarity whose weight is non-zero."""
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

    def puzzle(self):
        self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics) VALUES (?, 'x', '')", (self.uid,))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        return pid

    def test_chances_match_the_spec(self):
        c = pokedex.CATCH_CHANCE
        self.assertLess(c["common"], 0.5)
        self.assertLess(c["uncommon"], 0.2)
        self.assertLess(c["rare"], 0.1)
        self.assertEqual(c["legendary"], 1.0)

    def test_roll_below_chance_catches_and_above_misses(self):
        self.assertIsNotNone(pokedex.catch_for_puzzle(self.conn, self.uid, self.puzzle(), True, rng=Fixed(0.0)))
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid, self.puzzle(), False, rng=Fixed(0.5)))

    def test_miss_is_spent_and_cannot_be_rerolled(self):
        pz = self.puzzle()
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid, pz, False, rng=Fixed(0.5)))
        self.assertEqual(self.conn.execute("SELECT catch_rolled FROM puzzles WHERE id = ?", (pz,)).fetchone()[0], 1)
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid, pz, False, rng=Fixed(0.0)))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0], 0)

    def test_overall_rate_is_well_below_100_percent(self):
        rng = random.Random(7)
        n = 600
        caught = sum(1 for _ in range(n)
                     if pokedex.catch_for_puzzle(self.conn, self.uid, self.puzzle(), True, rng=rng))
        self.assertLess(caught / n, 0.45)   # expected ~35% for an easy first-try solve
        self.assertGreater(caught / n, 0.1)


if __name__ == "__main__":
    unittest.main()
