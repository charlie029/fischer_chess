"""Tests for the Pokédex detail data. Run: python3 -m unittest discover -s tests"""

import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import db  # noqa: E402
import pokedex  # noqa: E402

PIKACHU, CHARMANDER, MEWTWO = 25, 4, 150


class DetailTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        db.create_user("lin")
        self.conn = db.get_db()
        self.uid = {r[1]: r[0] for r in self.conn.execute("SELECT id, username FROM users")}

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def give(self, user, pid, caught_by=None):
        u = self.uid[user]
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                          (u, pid, self.uid[caught_by] if caught_by else u))
        self.conn.commit()

    def test_types(self):
        self.assertEqual(pokedex.type_of(PIKACHU), ("Electric", "Thunderbolt"))
        self.assertEqual(pokedex.type_of(CHARMANDER), ("Fire", "Flamethrower"))
        self.assertEqual(pokedex.type_of(MEWTWO)[0], "Psychic")
        self.assertEqual(len(pokedex.TYPE_LETTERS), pokedex.TOTAL)

    def test_battle_page_uses_the_same_type_table(self):
        html = open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
        block = re.search(r"const BTA_TYPES = \[(.*?)\]\.join", html, re.S).group(1)
        self.assertEqual("".join(re.findall(r"'([a-z]+)'", block)), pokedex.TYPE_LETTERS)

    def test_uncaught_pokemon_has_no_copies_or_growth(self):
        d = pokedex.get_detail(self.conn, self.uid["bobby"], PIKACHU)
        self.assertEqual((d["name"], d["type"], d["move"], d["count"]), ("Pikachu", "Electric", "Thunderbolt", 0))
        self.assertEqual(d["copies"], [])
        self.assertIsNone(d["partner"])
        self.assertFalse(d["is_partner"])

    def test_caught_pokemon_lists_copies_and_trade_origin(self):
        self.give("bobby", PIKACHU)
        self.give("bobby", PIKACHU, caught_by="lin")   # arrived by trade
        d = pokedex.get_detail(self.conn, self.uid["bobby"], PIKACHU)
        self.assertEqual(d["count"], 2)
        self.assertEqual([c["traded_in"] for c in d["copies"]], [False, True])
        self.assertEqual(d["copies"][1]["caught_by"], "lin")
        self.assertEqual(d["partner"]["level"], 1)
        self.assertEqual([x["name"] for x in d["line"]], ["Pikachu", "Raichu"])
        self.assertTrue(d["line"][0]["here"] and d["line"][0]["owned"] and not d["line"][1]["owned"])

    def test_partner_flag(self):
        self.give("bobby", CHARMANDER)
        self.conn.execute("INSERT INTO partner_active (user_id, pokemon_id) VALUES (?, ?)", (self.uid["bobby"], CHARMANDER))
        self.conn.commit()
        self.assertTrue(pokedex.get_detail(self.conn, self.uid["bobby"], CHARMANDER)["is_partner"])

    def test_out_of_range(self):
        self.assertIsNone(pokedex.get_detail(self.conn, self.uid["bobby"], 0))
        self.assertIsNone(pokedex.get_detail(self.conn, self.uid["bobby"], 152))


if __name__ == "__main__":
    unittest.main()
