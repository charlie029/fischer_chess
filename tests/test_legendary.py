"""Tests for the Legendary Challenge. Run: python3 -m unittest discover -s tests"""

import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import battle  # noqa: E402
import db  # noqa: E402
import legendary  # noqa: E402
import partner  # noqa: E402
import puzzle_filters  # noqa: E402
from legendary import LegendaryError  # noqa: E402

RATTATA, ZAPDOS, ARTICUNO, MEWTWO = 19, 145, 144, 150
T0 = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)


class Rng(random.Random):
    """random() always returns `value`; choice() is the seeded one."""
    def __init__(self, value):
        super().__init__(1)
        self.value = value

    def random(self):
        return self.value


class Base(unittest.TestCase):
    def setUp(self):
        self._floor, puzzle_filters.ELO_FLOOR = puzzle_filters.ELO_FLOOR, None
        self._chance = legendary.APPEAR_CHANCE
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]
        self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes) "
                          "VALUES ('seed', '6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1', 'a7a6 d1d8', 1000, 90, 'mate')")
        self.conn.commit()

    def tearDown(self):
        puzzle_filters.ELO_FLOOR = self._floor
        legendary.APPEAR_CHANCE = self._chance
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    # helpers
    def quest(self, foe=ZAPDOS, now=T0):
        q = legendary.maybe_start(self.conn, self.uid, foe, None, now=now)
        self.conn.commit()
        return q

    def task(self, key):
        return self.conn.execute("SELECT status FROM legendary_tasks WHERE task = ?", (key,)).fetchone()[0]

    def confirm(self, keys, now=T0):
        for k in keys:
            legendary.claim_task(self.conn, self.uid, k, now=now)
            legendary.resolve_task(self.conn, self.uid, k, True, now=now)
        self.conn.commit()

    def finish_all(self, now=T0):
        self.confirm([k for k in legendary.TASK_KEYS if k != "flawless"], now=now)
        legendary.on_battle_won(self.conn, self.uid, True, now=now)
        self.conn.commit()

    def give(self, pid):
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)", (self.uid, pid, self.uid))
        self.conn.commit()


class LegendaryTest(Base):
    # appearance
    def test_a_legendary_foe_starts_a_three_day_challenge_with_five_tasks(self):
        q = self.quest()
        self.assertEqual((q["pokemon"]["name"], q["done"], q["total"], q["ready"]), ("Zapdos", 0, 5, False))
        self.assertEqual([t["key"] for t in q["tasks"]], ["rapid", "puzzle_streak", "endgame_streak", "opening_train", "flawless"])
        self.assertEqual(q["seconds_left"], 3 * 24 * 3600)
        self.assertEqual(q["expires_at"], "2026-12-12T12:00:00Z")

    def test_task_four_is_chesstempo_opening_training(self):
        t = next(t for t in self.quest()["tasks"] if t["key"] == "opening_train")
        self.assertEqual((t["label"], t["hint"], t["kind"]), ("Train 4 ChessTempo openings", "ChessTempo opening training", "claim"))

    def test_no_challenge_for_a_common_foe_or_a_legendary_already_caught(self):
        self.assertIsNone(self.quest(foe=RATTATA))
        self.give(ZAPDOS)
        self.assertIsNone(self.quest(foe=ZAPDOS))

    def test_only_one_challenge_at_a_time(self):
        self.assertIsNotNone(self.quest(foe=ZAPDOS))
        self.assertIsNone(self.quest(foe=ARTICUNO))

    def test_roll_respects_chance_exclusions_and_a_running_challenge(self):
        legendary.APPEAR_CHANCE = 0.05
        self.assertIsNone(legendary.roll_appearance(self.conn, self.uid, rng=Rng(0.5)))
        pid = legendary.roll_appearance(self.conn, self.uid, rng=Rng(0.01))
        self.assertIn(pid, {144, 145, 146, 150, 151})
        self.give(ZAPDOS)
        for seed in range(30):
            self.assertNotEqual(legendary.roll_appearance(self.conn, self.uid, {MEWTWO}, rng=Rng(0.0)) , ZAPDOS)
            self.assertNotEqual(legendary.roll_appearance(self.conn, self.uid, {MEWTWO}, rng=Rng(0.0)), MEWTWO)
        self.quest(foe=ARTICUNO)
        self.assertIsNone(legendary.roll_appearance(self.conn, self.uid, rng=Rng(0.0), now=T0))

    def test_nothing_to_roll_when_every_legendary_is_caught(self):
        for p in (144, 145, 146, 150, 151):
            self.give(p)
        self.assertIsNone(legendary.roll_appearance(self.conn, self.uid, rng=Rng(0.0)))

    # the clock
    def test_it_flies_away_after_three_days_and_a_new_one_can_come(self):
        self.quest()
        later = T0 + timedelta(days=3, seconds=1)
        self.assertIsNone(legendary.quest_state(self.conn, self.uid, now=later))
        self.assertEqual(self.conn.execute("SELECT status FROM legendary_quests").fetchone()[0], "expired")
        self.assertIsNotNone(legendary.maybe_start(self.conn, self.uid, ARTICUNO, None, now=later))

    def test_still_open_just_before_the_deadline(self):
        self.quest()
        q = legendary.quest_state(self.conn, self.uid, now=T0 + timedelta(days=3) - timedelta(seconds=1))
        self.assertEqual(q["seconds_left"], 1)

    def test_a_finished_checklist_has_no_clock(self):
        self.quest()
        self.finish_all()
        q = legendary.quest_state(self.conn, self.uid, now=T0 + timedelta(days=30))
        self.assertTrue(q["ready"])
        self.assertIsNone(q["seconds_left"])

    # tasks
    def test_claim_then_parent_confirms(self):
        self.quest()
        q = legendary.claim_task(self.conn, self.uid, "rapid", now=T0)
        self.assertEqual((self.task("rapid"), q["waiting"], q["done"]), ("claimed", 1, 0))   # a claim alone does not count
        q = legendary.resolve_task(self.conn, self.uid, "rapid", True, now=T0)
        self.assertEqual((self.task("rapid"), q["waiting"], q["done"]), ("confirmed", 0, 1))

    def test_a_declined_claim_can_be_sent_again(self):
        self.quest()
        legendary.claim_task(self.conn, self.uid, "rapid", now=T0)
        legendary.resolve_task(self.conn, self.uid, "rapid", False, now=T0)
        self.assertEqual(self.task("rapid"), "declined")
        legendary.claim_task(self.conn, self.uid, "rapid", now=T0)
        self.assertEqual(self.task("rapid"), "claimed")

    def test_bad_task_requests_are_refused(self):
        self.quest()
        with self.assertRaises(LegendaryError):
            legendary.claim_task(self.conn, self.uid, "flawless", now=T0)    # automatic
        with self.assertRaises(LegendaryError):
            legendary.claim_task(self.conn, self.uid, "nonsense", now=T0)
        with self.assertRaises(LegendaryError):
            legendary.resolve_task(self.conn, self.uid, "rapid", True, now=T0)   # nothing claimed yet
        legendary.claim_task(self.conn, self.uid, "rapid", now=T0)
        with self.assertRaises(LegendaryError):
            legendary.claim_task(self.conn, self.uid, "rapid", now=T0)           # already waiting

    def test_nothing_works_without_a_challenge(self):
        for fn in (lambda: legendary.claim_task(self.conn, self.uid, "rapid"),
                   lambda: legendary.confirm_all(self.conn, self.uid),
                   lambda: legendary.throw_ball(self.conn, self.uid)):
            with self.assertRaises(LegendaryError):
                fn()

    def test_confirm_all_takes_everything_waiting(self):
        self.quest()
        for k in ("rapid", "puzzle_streak"):
            legendary.claim_task(self.conn, self.uid, k, now=T0)
        q = legendary.confirm_all(self.conn, self.uid, now=T0)
        self.assertEqual((q["done"], q["waiting"]), (2, 0))

    def test_flawless_win_ticks_the_automatic_task_but_a_messy_one_does_not(self):
        self.quest()
        self.assertFalse(legendary.on_battle_won(self.conn, self.uid, False, now=T0))
        self.assertEqual(self.task("flawless"), "open")
        self.assertTrue(legendary.on_battle_won(self.conn, self.uid, True, now=T0))
        self.assertEqual(self.task("flawless"), "confirmed")

    # the catch
    def test_cannot_throw_until_all_five_are_confirmed(self):
        self.quest()
        self.confirm(["rapid", "puzzle_streak", "endgame_streak", "opening_train"])
        with self.assertRaises(LegendaryError):
            legendary.throw_ball(self.conn, self.uid, Rng(0.0), now=T0)

    def test_first_try_can_catch(self):
        self.quest()
        self.finish_all()
        r = legendary.throw_ball(self.conn, self.uid, Rng(0.34), now=T0)
        self.assertEqual((r["caught"], r["chance"], r["tries"], r["pokemon"]["name"]), (True, 0.35, 1, "Zapdos"))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE pokemon_id = ?", (ZAPDOS,)).fetchone()[0], 1)
        self.assertIsNone(legendary.quest_state(self.conn, self.uid, now=T0))

    def test_misses_raise_the_chance_and_the_third_try_always_catches(self):
        self.quest()
        self.finish_all()
        r1 = legendary.throw_ball(self.conn, self.uid, Rng(0.99), now=T0)
        self.assertEqual((r1["caught"], r1["chance"], r1["next_chance"]), (False, 0.35, 0.65))
        r2 = legendary.throw_ball(self.conn, self.uid, Rng(0.99), now=T0)
        self.assertEqual((r2["caught"], r2["chance"], r2["next_chance"]), (False, 0.65, 1.0))
        self.assertEqual(legendary.quest_state(self.conn, self.uid, now=T0)["tries"], 2)
        r3 = legendary.throw_ball(self.conn, self.uid, Rng(0.999999), now=T0)
        self.assertEqual((r3["caught"], r3["chance"], r3["tries"]), (True, 1.0, 3))

    def test_a_caught_legendary_does_not_come_back(self):
        self.quest()
        self.finish_all()
        legendary.throw_ball(self.conn, self.uid, Rng(0.0), now=T0)
        self.assertIsNone(legendary.maybe_start(self.conn, self.uid, ZAPDOS, None, now=T0))

    def test_a_missed_ball_survives_a_long_wait(self):
        self.quest()
        self.finish_all()
        legendary.throw_ball(self.conn, self.uid, Rng(0.99), now=T0)
        self.assertIsNotNone(legendary.quest_state(self.conn, self.uid, now=T0 + timedelta(days=10)))


class LegendaryBattleTest(Base):
    """The challenge wired into battles."""

    def setUp(self):
        super().setUp()
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)", (self.uid, RATTATA, self.uid))
        partner.set_partner(self.conn, self.uid, RATTATA)
        self.conn.commit()

    def puzzle(self):
        self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, tactics, status, lichess_id) "
                          "VALUES (?, NULL, 'x', 'positional', 'battle', ?)", (self.uid, "t%d" % random.randrange(10 ** 9)))
        pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.commit()
        return pid

    def play(self, wrong_first=False):
        """Play the battle to the end; returns the final state."""
        st = None
        if wrong_first:
            pid = self.puzzle()
            att = {"correct": False, "attempt_no": 1, "hinted": False, "think_ms": 4000}
            bonus = db._insert_attempt(self.conn, pid, att)
            st = battle.on_attempt(self.conn, pid, att, bonus["deep_think"], rng=random.Random(2))
        for _ in range(40):
            pid = self.puzzle()
            att = {"correct": True, "attempt_no": 1, "hinted": False, "think_ms": 4000}
            bonus = db._insert_attempt(self.conn, pid, att)
            st = battle.on_attempt(self.conn, pid, att, bonus["deep_think"], rng=random.Random(2))
            self.conn.commit()
            if st["status"] != "active":
                break
        return st

    def test_a_battle_can_start_with_a_legendary_foe_and_a_challenge(self):
        legendary.APPEAR_CHANCE = 1.0
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.conn.commit()
        self.assertEqual(st["foe"]["rarity"], "legendary")
        self.assertTrue(st["legendary_new"])
        q = legendary.quest_state(self.conn, self.uid)
        self.assertEqual(q["pokemon"]["id"], st["foe"]["id"])

    def test_a_normal_battle_has_no_challenge(self):
        legendary.APPEAR_CHANCE = 0.0
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.assertFalse(st["legendary_new"])
        self.assertIsNone(legendary.quest_state(self.conn, self.uid))

    def test_the_battle_after_that_does_not_start_a_second_challenge(self):
        legendary.APPEAR_CHANCE = 1.0
        battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.conn.execute("UPDATE battles SET status = 'lost'")
        self.conn.commit()
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(2))
        self.assertFalse(st["legendary_new"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM legendary_quests").fetchone()[0], 1)

    def test_a_flawless_win_completes_the_battle_task(self):
        legendary.APPEAR_CHANCE = 1.0
        battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        st = self.play()
        self.assertEqual((st["status"], st["me"]["cur_hp"] == st["me"]["hp"]), ("won", True))
        self.assertEqual(self.task("flawless"), "confirmed")

    def test_a_win_with_a_mistake_does_not(self):
        legendary.APPEAR_CHANCE = 1.0
        battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        st = self.play(wrong_first=True)
        self.assertEqual(st["status"], "won")
        self.assertEqual(self.task("flawless"), "open")


if __name__ == "__main__":
    unittest.main()
