"""Tests for puzzle battles with the partner Pokémon. Run: python3 -m unittest discover -s tests"""

import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import battle  # noqa: E402
import db  # noqa: E402
import partner  # noqa: E402
import puzzle_filters  # noqa: E402
from battle import BattleError  # noqa: E402

RATTATA = 19          # common, evolves at levels 5 and 10
MEWTWO = 150          # legendary


class Rng(random.Random):
    """random() always returns `value`, so a roll can be forced to pass or fail."""
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


class BattleTest(unittest.TestCase):
    def setUp(self):
        self._floor, puzzle_filters.ELO_FLOOR = puzzle_filters.ELO_FLOOR, None   # fixtures are low-rated
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]
        self.conn.execute("INSERT INTO games (user_id, pgn) VALUES (?, '')", (self.uid,))
        self.game = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        # Battles need battle puzzles installed.
        self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes) "
                          "VALUES ('seed', '6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1', 'a7a6 d1d8', 1000, 90, 'mate')")
        self.conn.commit()

    def tearDown(self):
        puzzle_filters.ELO_FLOOR = self._floor
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def pick(self, pid=RATTATA, xp=0, tactic_points=None):
        """Make `pid` the partner, with some growth already."""
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                          (self.uid, pid, self.uid))
        partner.set_partner(self.conn, self.uid, pid)
        if xp:
            self.conn.execute("INSERT OR REPLACE INTO partner_xp (user_id, pokemon_id, xp) VALUES (?, ?, ?)",
                              (self.uid, pid, xp))
        for tactic, pts in (tactic_points or {}).items():
            self.conn.execute("INSERT INTO partner_tactic_xp (user_id, pokemon_id, tactic, points) VALUES (?, ?, ?, ?)",
                              (self.uid, pid, tactic, pts))
        self.conn.commit()

    def puzzle(self, tactics="positional"):
        # Battle puzzles are the only puzzles that fight (lichess_id marks them).
        self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, tactics, status, lichess_id) "
                          "VALUES (?, NULL, 'x', ?, 'battle', ?)",
                          (self.uid, tactics, "t%d" % random.randrange(10 ** 9)))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        return pid

    def start(self, seed=1, filters=None):
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(seed), filters=filters)
        self.conn.commit()
        return st

    def hit(self, puzzle_id, correct=True, attempt_no=1, hinted=False, deep=False, rng=None):
        st = battle.on_attempt(self.conn, puzzle_id,
                               {"correct": correct, "attempt_no": attempt_no, "hinted": hinted},
                               deep, rng=rng or random.Random(2))
        self.conn.commit()
        return st

    def attempt(self, pid, **kw):
        """Log an attempt the way the server does, then apply it to the battle."""
        att = dict({"correct": True, "attempt_no": 1, "hinted": False, "think_ms": 4000}, **kw)
        bonus = db._insert_attempt(self.conn, pid, att)
        st = battle.on_attempt(self.conn, pid, att, bonus["deep_think"], rng=random.Random(2))
        self.conn.commit()
        return st

    def test_stats_empty(self):
        s = battle.battle_stats(self.conn, self.uid)
        self.assertEqual((s["puzzles"], s["first_try_rate"], s["weakest"], s["ratings"], s["recent"]),
                         (0, None, None, [], []))
        self.assertEqual(s["record"], {"won": 0, "lost": 0, "fled": 0, "win_rate": None})

    def test_stats_track_solves_by_tactic_and_battle(self):
        self.pick()
        st = self.start()
        for _ in range(3):
            self.attempt(self.puzzle("fork"))
        self.attempt(self.puzzle("pin"), correct=False)
        self.attempt(self.puzzle("pin"), hinted=True)
        s = battle.battle_stats(self.conn, self.uid)
        self.assertEqual((s["puzzles"], s["first_try"], s["first_try_rate"]), (5, 3, 60))
        by = {t["key"]: t for t in s["tactics"]}
        self.assertEqual((by["fork"]["puzzles"], by["fork"]["first_try"]), (3, 3))
        self.assertEqual((by["pin"]["puzzles"], by["pin"]["first_try"]), (2, 0))
        tagged = self.conn.execute("SELECT COUNT(*) FROM puzzle_attempts WHERE battle_id = ?", (st["id"],)).fetchone()[0]
        self.assertEqual(tagged, 5)

    def test_stats_record_and_recent(self):
        self.pick()
        self.start()
        battle.flee(self.conn, self.uid)
        self.start()
        pid = self.puzzle()
        for _ in range(10):
            if self.attempt(self.puzzle())["status"] != "active":
                break
        del pid
        s = battle.battle_stats(self.conn, self.uid)
        self.assertEqual(s["record"]["fled"], 0)            # giving up is a loss now
        self.assertEqual((s["record"]["won"], s["record"]["lost"]), (1, 1))
        self.assertEqual(s["record"]["win_rate"], 50)
        self.assertEqual(s["ratings"], [])                  # these test puzzles aren't Lichess rows
        self.assertEqual([r["status"] for r in s["recent"]], ["won", "lost"])
        self.assertEqual([r["gave_up"] for r in s["recent"]], [False, True])
        self.assertGreater(s["recent"][0]["puzzles"], 0)

    def test_stats_weakest_needs_enough_puzzles(self):
        self.pick()
        self.start()
        for _ in range(3):
            self.attempt(self.puzzle("fork"))
        for _ in range(3):
            self.attempt(self.puzzle("pin"), hinted=True)
        self.assertEqual(battle.battle_stats(self.conn, self.uid)["weakest"]["key"], "pin")

    def test_start_needs_a_partner_and_one_battle_at_a_time(self):
        with self.assertRaises(BattleError):
            self.start()
        self.pick()
        self.start()
        with self.assertRaises(BattleError):
            self.start()

    def test_stats_come_from_the_partner(self):
        self.pick()
        st = self.start()
        me, foe = st["me"], st["foe"]
        self.assertEqual((me["id"], me["level"], me["hp"], me["attack"]), (RATTATA, 1, 30, 8))
        self.assertEqual((foe["hp"], foe["attack"], foe["rarity"]), (40, 12, "common"))
        self.assertNotEqual(foe["id"], RATTATA)

    def test_stats_and_foe_scale_with_level_and_rarity(self):
        self.pick(xp=315)                   # level 10: evolved into Raticate (uncommon)
        st = self.start()
        self.assertEqual(st["me"]["level"], 10)
        self.assertEqual(st["me"]["id"], partner.form_for(RATTATA, 10))
        self.assertEqual(st["me"]["rarity"], "uncommon")
        self.assertEqual((st["me"]["hp"], st["me"]["attack"]), (34 + 18, 10 + 3))
        self.assertEqual((st["foe"]["hp"], st["foe"]["attack"]), (40 + 27, 12 + 3))

    def test_legendary_partner_is_sturdier(self):
        self.pick(MEWTWO)
        me = self.start()["me"]
        self.assertEqual((me["hp"], me["attack"], me["rarity"]), (42, 14, "legendary"))

    def start_with_roll(self, value):
        st = battle.start_battle(self.conn, self.uid, rng=Rng(value))
        self.conn.commit()
        return st

    def check_legendary_roll(self, partner_id, roll, expect_legendary):
        self.pick(partner_id)
        st = self.start_with_roll(roll)
        self.assertEqual(st["foe"]["rarity"] == "legendary", expect_legendary)
        self.assertEqual(st["legendary_new"], expect_legendary)
        self.assertNotEqual(st["foe"]["id"], partner_id)

    # The legendary foe chance is one roll, the same for every partner, legendary or not.
    def test_failed_roll_gives_no_legendary_foe_to_a_common_partner(self):
        self.check_legendary_roll(RATTATA, 0.99, False)

    def test_failed_roll_gives_no_legendary_foe_to_a_legendary_partner(self):
        self.check_legendary_roll(MEWTWO, 0.99, False)

    def test_passed_roll_gives_a_legendary_foe_to_a_common_partner(self):
        self.check_legendary_roll(RATTATA, 0.0, True)

    def test_passed_roll_gives_a_legendary_foe_to_a_legendary_partner(self):
        self.check_legendary_roll(MEWTWO, 0.0, True)

    def test_damage_by_solve_quality(self):
        self.pick()
        self.start()
        self.assertEqual(self.hit(self.puzzle(), deep=True)["last"]["damage"], 16)
        self.assertEqual(self.hit(self.puzzle())["last"]["damage"], 8)
        self.assertEqual(self.hit(self.puzzle(), attempt_no=2)["last"]["damage"], 0)
        self.assertEqual(self.hit(self.puzzle(), hinted=True)["last"]["damage"], 4)

    def test_wrong_move_lets_foe_hit(self):
        self.pick()
        st = self.start()
        st = self.hit(self.puzzle(), correct=False)
        self.assertEqual(st["me"]["cur_hp"], 30 - 12)
        self.assertEqual(st["last"]["by"], "foe")

    def test_mastery_adds_damage_on_matching_tactics_only(self):
        self.pick(xp=40, tactic_points={"fork": 40})
        st = self.start()
        self.assertEqual(st["me"]["mastery"]["fork"], 0.2)
        fork = self.hit(self.puzzle("fork"))
        self.assertEqual(fork["last"]["damage"], round(st["me"]["attack"] * 1.2))
        self.assertTrue(fork["last"]["super"])
        self.assertIn("Fork mastery", fork["log"][-1])
        pin = self.hit(self.puzzle("pin"))
        self.assertEqual(pin["last"]["damage"], st["me"]["attack"])
        self.assertFalse(pin["last"]["super"])

    def test_mastery_is_capped_at_fifty_percent(self):
        self.assertEqual(battle.mastery_bonus(0), 0)
        self.assertEqual(battle.mastery_bonus(19), 0)
        self.assertEqual(battle.mastery_bonus(20), 0.1)
        self.assertEqual(battle.mastery_bonus(100), 0.5)
        self.assertEqual(battle.mastery_bonus(10 ** 6), 0.5)

    def test_best_mastery_among_a_puzzles_tactics_counts(self):
        self.pick(tactic_points={"fork": 20, "pin": 60})
        self.start()
        st = self.hit(self.puzzle("fork,pin"))
        self.assertEqual(st["last"]["damage"], round(8 * 1.3))

    def test_same_puzzle_hits_only_once(self):
        self.pick()
        self.start()
        pid = self.puzzle()
        first = self.hit(pid)
        again = self.hit(pid)
        self.assertEqual(again["foe"]["cur_hp"], first["foe"]["cur_hp"])
        self.assertEqual(again["turns"], 1)

    def test_own_puzzles_never_fight(self):
        self.pick()
        self.start()
        self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, tactics) VALUES (?, ?, 'x', 'fork')",
                          (self.uid, self.game))
        own = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        self.assertIsNone(self.hit(own))
        self.assertIsNone(self.hit(own, correct=False))
        self.assertEqual(battle.active_battle(self.conn, self.uid)["turns"], 0)

    def win(self, tactic="positional", deep=True, rng=None):
        st = None
        while not st or st["status"] == "active":
            st = self.hit(self.puzzle(tactic), deep=deep, rng=rng)
        return st

    def test_win_never_catches_a_pokemon(self):
        self.pick()
        for roll in (0.0, 0.99):
            self.start()
            st = self.win(rng=Rng(roll))
            self.assertEqual(st["status"], "won")
            self.assertNotIn("reward", st)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0], 1)
        self.assertIsNone(battle.active_battle(self.conn, self.uid))
        self.assertEqual(battle.record(self.conn, self.uid), {"wins": 2, "losses": 0})

    def test_loss_keeps_everything(self):
        self.pick()
        self.start()
        st = None
        while not st or st["status"] == "active":
            st = self.hit(self.puzzle(), correct=False)
        self.assertEqual(st["status"], "lost")
        self.assertIsNone(st["drop"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0], 1)
        self.assertEqual(battle.record(self.conn, self.uid), {"wins": 0, "losses": 1})

    def test_giving_up_is_a_loss(self):
        self.pick()
        self.start()
        st = battle.give_up(self.conn, self.uid)
        self.conn.commit()
        self.assertEqual(st["status"], "lost")
        self.assertIsNone(battle.active_battle(self.conn, self.uid))
        self.assertEqual(battle.record(self.conn, self.uid), {"wins": 0, "losses": 1})
        with self.assertRaises(BattleError):
            battle.give_up(self.conn, self.uid)

    # ---- food drops ----

    def test_win_can_drop_food_of_the_most_solved_tactic(self):
        self.pick()
        self.start()
        # 3 forks, then a pin: fork is the tactic solved most
        for t in ("fork", "fork", "pin", "fork"):
            st = self.hit(self.puzzle(t), deep=False, rng=Rng(0.0))
            if st["status"] != "active":
                break
        while st["status"] == "active":
            st = self.hit(self.puzzle("fork"), deep=False, rng=Rng(0.0))
        self.assertEqual(st["drop"]["tactic"], "fork")
        self.assertEqual(st["drop"]["size"], "small")      # no critical hits
        self.assertEqual([f["tactic"] for f in partner.bag(self.conn, self.uid)], ["fork"])

    def test_crits_make_bigger_food(self):
        self.pick()
        self.start()
        st = self.win("pin", deep=True, rng=Rng(0.0))      # 3 crits to beat a level-1 foe
        self.assertEqual(st["drop"]["size"], "large")
        self.assertEqual(st["drop"]["points"], 24)

    def test_no_core_tactic_drops_general_food(self):
        self.pick()
        self.start()
        st = self.win("positional", rng=Rng(0.0))
        self.assertEqual(st["drop"]["tactic"], "general")

    def test_drop_is_a_chance(self):
        self.pick()
        self.start()
        st = self.win("fork", deep=False, rng=Rng(0.99))
        self.assertIsNone(st["drop"])
        self.assertIsNone(st["drop_note"])
        self.assertEqual(partner.bag(self.conn, self.uid), [])

    def test_daily_cap(self):
        self.pick()
        for _ in range(partner.DAILY_FOOD_CAP):
            partner.grant_food(self.conn, self.uid, None, "fork", "small")
        self.conn.commit()
        self.start()
        st = self.win("fork", rng=Rng(0.0))
        self.assertIsNone(st["drop"])
        self.assertIn("Daily food limit", st["drop_note"])
        self.assertEqual(st["status"], "won")                # the win still counts

    def test_pity_after_two_wins_without_food(self):
        self.pick()
        for _ in range(battle.PITY_WINS):
            self.start()
            self.assertIsNone(self.win("fork", deep=False, rng=Rng(0.99))["drop"])
        self.start()
        st = self.win("fork", deep=False, rng=Rng(0.99))     # a roll that would normally miss
        self.assertIsNotNone(st["drop"])

    def test_pity_does_not_trigger_after_a_drop(self):
        self.pick()
        self.start()
        self.win("fork", rng=Rng(0.0))
        self.start()
        self.assertIsNone(self.win("fork", deep=False, rng=Rng(0.99))["drop"])

    def test_crits_raise_the_drop_chance(self):
        self.pick()
        self.start()
        # base 60%, +10% per crit: 3 crits = 90%. A roll of 0.85 misses without crits and hits with them.
        st = self.win("fork", deep=True, rng=Rng(0.85))
        self.assertIsNotNone(st["drop"])
        self.start()
        st = self.win("fork", deep=False, rng=Rng(0.85))
        self.assertIsNone(st["drop"])


if __name__ == "__main__":
    unittest.main()
