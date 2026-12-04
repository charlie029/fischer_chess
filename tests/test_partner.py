"""Tests for the partner Pokémon and its food. Run: python3 -m unittest discover -s tests"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core_tactics  # noqa: E402
import db  # noqa: E402
import partner  # noqa: E402
from partner import PartnerError  # noqa: E402

CHARMANDER, CHARMELEON, CHARIZARD, EEVEE, ONIX = 4, 5, 6, 133, 95


class PartnerTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        db.create_user("alex")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]
        self.other = self.conn.execute("SELECT id FROM users WHERE username = 'alex'").fetchone()[0]
        self.conn.execute("INSERT INTO games (user_id, pgn) VALUES (?, '')", (self.uid,))
        self.game = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def card(self, pid, uid=None):
        uid = uid or self.uid
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                          (uid, pid, uid))
        self.conn.commit()

    def food(self, tactic="fork", size="small", uid=None):
        f = partner.grant_food(self.conn, uid or self.uid, None, tactic, size)
        self.conn.commit()
        return f

    def eat(self, food):
        r = partner.feed(self.conn, self.uid, food["id"])
        self.conn.commit()
        return r

    def test_levels(self):
        self.assertEqual(partner.level_of(0), 1)
        self.assertEqual(partner.level_of(14), 1)
        self.assertEqual(partner.level_of(15), 2)
        self.assertEqual(partner.level_of(89), 4)
        self.assertEqual(partner.level_of(90), 5)
        self.assertEqual(partner.level_of(315), 10)
        self.assertEqual(partner.xp_for_level(30), 2465)
        self.assertEqual(partner.level_of(10 ** 6), partner.MAX_LEVEL)

    def test_first_level_up_takes_three_small_foods(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        levels = [self.eat(self.food("fork", "small"))["partner"]["level"] for _ in range(3)]
        self.assertEqual(levels, [1, 1, 2])

    def test_every_pokemon_starts_with_a_base_radar(self):
        for pid in range(1, partner.TOTAL + 1):
            base = partner.base_radar(pid)
            self.assertEqual(set(base), set(core_tactics.KEYS))
            self.assertTrue(all(v > 0 for v in base.values()), pid)
            self.assertLess(max(base.values()), 20, pid)    # never a mastery bonus on its own
            self.assertEqual(base, partner.base_radar(pid))
        self.assertGreater(sum(partner.base_radar(150).values()), sum(partner.base_radar(19).values()))
        self.assertNotEqual(partner.base_radar(4), partner.base_radar(7))
        self.card(CHARMANDER)
        p = partner.set_partner(self.conn, self.uid, CHARMANDER)
        self.assertEqual(p["xp"], 0)
        self.assertEqual(p["level"], 1)
        self.assertEqual([x["points"] for x in p["radar"]], [partner.base_radar(CHARMANDER)[k] for k in core_tactics.KEYS])

    def test_must_own_the_pokemon(self):
        with self.assertRaises(PartnerError):
            partner.set_partner(self.conn, self.uid, CHARMANDER)
        for bad in (0, 152, "4", None, True):
            with self.assertRaises(PartnerError):
                partner.set_partner(self.conn, self.uid, bad)

    def test_feeding_grows_the_matching_slice(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        r = self.eat(self.food("fork", "medium"))
        self.assertEqual((r["gain"], r["tactic"], r["label"]), (12, "fork", "Fork"))
        base = partner.base_radar(CHARMANDER)
        radar = {x["key"]: x["points"] for x in r["partner"]["radar"]}
        self.assertEqual(radar["fork"], base["fork"] + 12)
        self.assertEqual(radar["pin"], base["pin"])
        self.assertEqual(radar["general"], base["general"])
        self.assertEqual(r["partner"]["xp"], 12)
        self.assertEqual([x["key"] for x in r["partner"]["radar"]], core_tactics.KEYS)

    def test_general_food_and_old_xp_are_the_general_slice(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        # XP earned before food existed has no tactic, so it shows up as General.
        self.conn.execute("INSERT INTO partner_xp (user_id, pokemon_id, xp) VALUES (?, ?, 200)", (self.uid, CHARMANDER))
        self.conn.commit()
        self.assertEqual(partner.get_partner(self.conn, self.uid)["level"], 7)
        self.eat(self.food("pin", "large"))
        self.eat(self.food("general", "small"))
        radar = {x["key"]: x["points"] for x in partner.get_partner(self.conn, self.uid)["radar"]}
        base = partner.base_radar(CHARMANDER)
        self.assertEqual(radar["pin"], base["pin"] + 24)
        self.assertEqual(radar["general"], base["general"] + 206)    # 200 old + 6 general food
        self.assertEqual(partner.get_partner(self.conn, self.uid)["xp"], 230)

    def test_food_is_eaten_once_and_only_by_its_owner(self):
        self.card(CHARMANDER)
        self.card(CHARMANDER, self.other)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        partner.set_partner(self.conn, self.other, CHARMANDER)
        f = self.food("fork")
        with self.assertRaises(PartnerError):
            partner.feed(self.conn, self.other, f["id"])         # not theirs
        self.eat(f)
        with self.assertRaises(PartnerError):
            partner.feed(self.conn, self.uid, f["id"])           # already eaten
        for bad in (None, "1", True, 99999):
            with self.assertRaises(PartnerError):
                partner.feed(self.conn, self.uid, bad)
        self.assertEqual(partner.get_partner(self.conn, self.uid)["xp"], 6)
        self.assertEqual(partner.bag(self.conn, self.uid), [])

    def test_needs_a_partner_to_eat(self):
        self.card(CHARMANDER)
        f = self.food()
        with self.assertRaises(PartnerError):
            partner.feed(self.conn, self.uid, f["id"])
        self.assertEqual(len(partner.bag(self.conn, self.uid)), 1)      # still in the bag

    def test_level_up_and_evolution(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        evolutions = []
        while partner.get_partner(self.conn, self.uid)["level"] < 10:
            r = self.eat(self.food("fork", "large"))
            if r["evolved"]:
                evolutions.append((r["from_name"], r["partner"]["name"], r["partner"]["level"]))
        self.assertEqual([e[:2] for e in evolutions], [("Charmander", "Charmeleon"), ("Charmeleon", "Charizard")])
        self.assertEqual([e[2] for e in evolutions], [5, 10])
        p = partner.get_partner(self.conn, self.uid)
        self.assertEqual((p["id"], p["base_name"]), (CHARIZARD, "Charmander"))
        self.assertIsNone(p["evolves_at"])

    def test_midline_pick_and_final_form(self):
        self.assertEqual(partner.form_for(CHARMELEON, 1), CHARMELEON)
        self.assertEqual(partner.form_for(CHARMELEON, 5), CHARIZARD)
        self.assertEqual(partner.form_for(CHARIZARD, 30), CHARIZARD)
        self.assertEqual(partner.form_for(ONIX, 30), ONIX)

    def test_eevee_is_stable_per_player(self):
        a = partner.form_for(EEVEE, 5, user_id=1)
        self.assertIn(a, (134, 135, 136))
        self.assertEqual(a, partner.form_for(EEVEE, 5, user_id=1))
        self.assertEqual(partner.form_for(EEVEE, 1, user_id=1), EEVEE)

    def test_growth_is_kept_per_species_when_swapping(self):
        self.card(CHARMANDER)
        self.card(ONIX)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        self.eat(self.food("pin", "medium"))
        partner.set_partner(self.conn, self.uid, ONIX)
        self.eat(self.food("fork", "small"))
        p = partner.get_partner(self.conn, self.uid)
        self.assertEqual({x["key"]: x["points"] for x in p["radar"]}["pin"], partner.base_radar(ONIX)["pin"])
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        p = partner.get_partner(self.conn, self.uid)
        self.assertEqual({x["key"]: x["points"] for x in p["radar"]}["pin"], partner.base_radar(CHARMANDER)["pin"] + 12)

    def test_partner_traded_away_goes_dormant_and_returns(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        self.eat(self.food("fork", "medium"))
        self.conn.execute("DELETE FROM pokedex_catches WHERE user_id = ?", (self.uid,))
        self.conn.commit()
        self.assertIsNone(partner.get_partner(self.conn, self.uid))
        self.card(CHARMANDER)
        self.assertEqual(partner.get_partner(self.conn, self.uid)["xp"], 12)

    def test_every_species_resolves(self):
        for pid in range(1, partner.TOTAL + 1):
            for lvl in (1, 5, 10, 30):
                self.assertTrue(1 <= partner.form_for(pid, lvl, user_id=2) <= partner.TOTAL)

    def test_main_puzzles_do_not_grow_the_partner(self):
        self.card(CHARMANDER)
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, tactics) VALUES (?, ?, 'x', 'fork')",
                          (self.uid, self.game))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        res = db.update_puzzle_status(pid, "solved_first_try",
                                      {"correct": True, "attempt_no": 1, "think_ms": 20000})
        self.assertNotIn("partner", res)
        self.assertEqual(partner.get_partner(self.conn, self.uid)["xp"], 0)

    def test_daily_food_counter(self):
        self.assertEqual(partner.food_today(self.conn, self.uid), 0)
        self.food()
        self.food()
        self.assertEqual(partner.food_today(self.conn, self.uid), 2)
        self.assertEqual(partner.food_today(self.conn, self.other), 0)

    def test_bad_food_is_rejected(self):
        with self.assertRaises(PartnerError):
            partner.grant_food(self.conn, self.uid, None, "nonsense", "small")
        with self.assertRaises(PartnerError):
            partner.grant_food(self.conn, self.uid, None, "fork", "huge")



class SingleStageBadgeTest(unittest.TestCase):
    """Pokémon with no evolution line earn a cosmetic badge at the evolution levels."""

    def test_mew_gets_star_then_crown(self):
        import partner
        self.assertIsNone(partner.cosmetic_badge(151, 4))
        self.assertEqual(partner.cosmetic_badge(151, 5)[1], "Star")
        self.assertEqual(partner.cosmetic_badge(151, 10)[1], "Crown")
        self.assertEqual(partner.next_badge_level(151, 1), 5)
        self.assertEqual(partner.next_badge_level(151, 5), 10)
        self.assertIsNone(partner.next_badge_level(151, 10))

    def test_evolving_pokemon_get_no_badge_while_they_can_still_evolve(self):
        import partner
        for pid in (4, 16):   # Charmander, Pidgey: evolve at 5 and at 10
            self.assertIsNone(partner.cosmetic_badge(pid, 10))
            self.assertIsNone(partner.next_badge_level(pid, 1))

    def test_last_stage_partners_get_badges_instead(self):
        import partner
        # Charizard is already the last stage: Star at 5, Crown at 10, never a new form.
        self.assertIsNone(partner.cosmetic_badge(6, 4))
        self.assertEqual(partner.cosmetic_badge(6, 5)[1], "Star")
        self.assertEqual(partner.cosmetic_badge(6, 10)[1], "Crown")
        self.assertEqual(partner.form_for(6, 10), 6)
        # Charmeleon evolves at 5, then has nothing left at 10.
        self.assertIsNone(partner.cosmetic_badge(5, 9))
        self.assertEqual(partner.next_badge_level(5, 1), 10)
        self.assertEqual(partner.cosmetic_badge(5, 10)[1], "Star")
        # Pikachu and Eevee are two-stage lines: evolve at 5, Star at 10.
        for pid in (25, 133):
            self.assertIsNone(partner.cosmetic_badge(pid, 9))
            self.assertEqual(partner.cosmetic_badge(pid, 10)[1], "Star")

    def test_describe_shows_the_next_evolution_before_a_later_badge(self):
        import partner
        self.assertEqual(partner.next_evolution(5, 1), (5, 6))      # Charmeleon -> Charizard at 5
        self.assertEqual(partner.next_badge_level(5, 1), 10)        # then a badge at 10


if __name__ == "__main__":
    unittest.main()
