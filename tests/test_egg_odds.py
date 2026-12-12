"""Daily eggs never hatch legendaries. Run: python3 -m unittest discover -s tests"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pokedex  # noqa: E402


class EggOddsTest(unittest.TestCase):
    def test_legendary_weight_is_zero_at_every_streak(self):
        legendary = pokedex.RARITY_ORDER.index("legendary")
        for streak in range(0, 61):
            odds = pokedex.egg_odds(streak)
            self.assertEqual(len(odds), len(pokedex.RARITY_ORDER))
            self.assertEqual(odds[legendary], 0, f"streak {streak}")
            self.assertEqual(sum(odds), 100, f"streak {streak}")

    def test_guarantee_day_is_always_rare(self):
        rare = pokedex.RARITY_ORDER.index("rare")
        for streak in (7, 14, 21):
            self.assertEqual(pokedex.egg_odds(streak)[rare], 100)


if __name__ == "__main__":
    unittest.main()
