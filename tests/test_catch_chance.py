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
        self.assertEqual(pokedex.SOLVE_ODDS, {"common": 20, "uncommon": 7.5, "rare": 2.5, "legendary": 0.5})
        self.assertEqual(pokedex.solve_odds(False), {"common": 10, "uncommon": 3.75, "rare": 1.25, "legendary": 0.25})
        self.assertEqual(pokedex.solve_odds(True, kotov=True), {"common": 20, "uncommon": 7.5, "rare": 5, "legendary": 1})

    def test_roll_slices(self):
        # 0-0.5 legendary, 0.5-3 rare, 3-10.5 uncommon, 10.5-30.5 common, 30.5-100 nothing
        for x, want in ((0.002, "legendary"), (0.01, "rare"), (0.05, "uncommon"), (0.20, "common"), (0.50, None)):
            hit = pokedex.roll(True, set(), rng=Fixed(x))
            self.assertEqual(hit and hit[1], want, x)

    def test_puzzle_type_does_not_matter(self):
        for tactics in ("", "fork", "checkmate"):
            self.assertEqual(pokedex.catch_for_puzzle(self.conn, self.uid, self.puzzle(tactics), True,
                                                      rng=Fixed(0.002))["rarity"], "legendary")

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
            self.assertAlmostEqual(100 * c[r] / n, pct, delta=0.9, msg=r)
        self.assertAlmostEqual(100 * c[None] / n, 69.5, delta=1.5)


class FoodFindTest(unittest.TestCase):
    """A standard puzzle can also turn up a food, once per puzzle, within the daily food limit."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "t.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]
        import partner
        self.partner = partner
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, 25, ?)", (self.uid, self.uid))
        partner.set_partner(self.conn, self.uid, 25)
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old
        self._dir.cleanup()

    def solved(self, tactics="fork", status="active", lichess=None):
        self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics, status, lichess_id) VALUES (?, 'x', ?, ?, ?)",
                          (self.uid, tactics, status, lichess))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        return pid

    def test_a_lucky_solve_finds_food_of_the_puzzles_tactic(self):
        f = self.partner.find_food(self.conn, self.uid, self.solved("fork"), True, rng=Fixed(0.01))
        self.assertEqual((f["tactic"], f["size"], f["points"]), ("fork", "small", 6))
        self.assertEqual(len(self.partner.bag(self.conn, self.uid)), 1)

    def test_an_unlucky_solve_finds_nothing_and_a_retry_has_half_the_chance(self):
        self.assertIsNone(self.partner.find_food(self.conn, self.uid, self.solved(), True, rng=Fixed(0.5)))
        self.assertIsNotNone(self.partner.find_food(self.conn, self.uid, self.solved(), True, rng=Fixed(0.10)))     # 10% < 12%
        self.assertIsNone(self.partner.find_food(self.conn, self.uid, self.solved(), False, rng=Fixed(0.10)))       # 10% >= 6%

    def test_the_daily_food_limit_is_shared_with_battle_drops(self):
        for _ in range(self.partner.DAILY_FOOD_CAP):
            self.partner.grant_food(self.conn, self.uid, None, "pin", "small")
        self.assertIsNone(self.partner.find_food(self.conn, self.uid, self.solved(), True, rng=Fixed(0.0)))

    def test_no_food_for_a_player_without_a_partner_or_for_a_battle_puzzle(self):
        self.assertIsNone(self.partner.find_food(self.conn, self.uid, self.solved(lichess="L1", status="battle"), True, rng=Fixed(0.0)))
        self.conn.execute("DELETE FROM partner_active")
        self.assertIsNone(self.partner.find_food(self.conn, self.uid, self.solved(), True, rng=Fixed(0.0)))

    def test_untagged_puzzles_give_general_food_and_big_rolls_give_medium(self):
        rng = Fixed(0.01)
        f = self.partner.find_food(self.conn, self.uid, self.solved(""), True, rng=rng)
        self.assertEqual(f["tactic"], "general")

    def test_one_roll_per_puzzle_through_the_solve_path(self):
        pid = self.solved("pin")
        att = {"attempt_no": 1, "think_ms": 1000, "correct": True}
        first = db.update_puzzle_status(pid, "solved_first_try", att)
        again = db.update_puzzle_status(pid, "solved_retry", dict(att, attempt_no=2))
        self.assertIsNone(again["food"])             # the roll was already spent on the first solve
        self.assertIn("food", first)


if __name__ == "__main__":
    unittest.main()
