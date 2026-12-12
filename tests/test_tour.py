"""Tests for the World Tour. Run: python3 -m pytest tests -q"""

import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import db  # noqa: E402
import tour  # noqa: E402
from tour import TourError  # noqa: E402

T0 = "2026-12-12 12:00:00"
T1 = "2026-12-12 12:30:00"      # after the stop became active
T_BEFORE = "2026-12-12 11:00:00"
T2 = "2026-12-12 13:00:00"


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        db.create_user("alex")
        self.conn = db.get_db()
        self.uid = self._uid("bobby")
        self.other = self._uid("alex")

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def _uid(self, name):
        return self.conn.execute("SELECT id FROM users WHERE username = ?", (name,)).fetchone()[0]

    # helpers
    def puzzle(self, uid=None, lichess=False):
        cur = self.conn.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, lichess_id, status) VALUES (?, ?, 'e2e4', ?, ?)",
                                (uid or self.uid, f"fen{random.random()}", "abc" if lichess else None,
                                 "battle" if lichess else "active"))
        return cur.lastrowid

    def attempt(self, pid, at=T1, correct=1, hinted=0, no=1, uid=None):
        self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, hinted, created_at) "
                          "VALUES (?, ?, ?, 1000, ?, ?, ?)", (uid or self.uid, pid, no, correct, hinted, at))

    def solve(self, n=1, at=T1, uid=None):
        for _ in range(n):
            self.attempt(self.puzzle(uid), at, uid=uid)
        self.conn.commit()

    def battle(self, status="won", at=T1, uid=None):
        self.conn.execute("INSERT INTO battles (user_id, pokemon_id, status, state, ended_at) VALUES (?, 25, ?, '{}', ?)",
                          (uid or self.uid, status, at))
        self.conn.commit()

    def state(self, now=T1, uid=None):
        s = tour.state(self.conn, uid or self.uid, now)
        self.conn.commit()
        return s

    def start(self):
        return self.state(now=T0)

    def catches(self):
        return self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ?", (self.uid,)).fetchone()[0]

    def food(self):
        return self.conn.execute("SELECT COUNT(*) FROM partner_food WHERE user_id = ?", (self.uid,)).fetchone()[0]


class StartTest(Base):
    def test_first_open_stamps_seattle_and_makes_olympic_current(self):
        s = self.start()
        self.assertEqual([x["status"] for x in s["stops"]], ["completed", "current", "locked"])
        self.assertEqual((s["current"], s["points"], s["cost"], s["arrived"]), ("olympic", 0, 10, False))
        self.assertEqual(s["stamps"], 1)

    def test_opening_again_changes_nothing(self):
        self.start()
        self.solve(2)
        a, b = self.state(), self.state()
        self.assertEqual(a, b)
        self.assertEqual(a["stamps"], 1)

    def test_itinerary_is_linear_with_real_coordinates(self):
        self.assertEqual([s["key"] for s in tour.ITINERARY], ["seattle", "olympic", "vancouver"])
        for s in tour.ITINERARY:
            self.assertTrue(-180 <= s["lon"] <= 180 and -90 <= s["lat"] <= 90)


class PointsTest(Base):
    def test_a_personal_puzzle_solved_without_a_hint_is_one_point(self):
        self.start()
        self.solve(3)
        self.assertEqual(self.state()["points"], 3)

    def test_hinted_wrong_and_lichess_attempts_earn_nothing(self):
        self.start()
        self.attempt(self.puzzle(), hinted=1)
        self.attempt(self.puzzle(), correct=0)
        self.attempt(self.puzzle(lichess=True))
        self.conn.commit()
        self.assertEqual(self.state()["points"], 0)

    def test_a_retry_solve_counts_and_a_wrong_move_first_does_not_hurt(self):
        self.start()
        p = self.puzzle()
        self.attempt(p, correct=0, no=1)
        self.attempt(p, correct=1, no=2)
        self.conn.commit()
        self.assertEqual(self.state()["points"], 1)

    def test_the_same_puzzle_counts_once_however_often_it_is_solved(self):
        self.start()
        p = self.puzzle()
        for _ in range(4):
            self.attempt(p)
        self.conn.commit()
        self.assertEqual(self.state()["points"], 1)

    def test_a_puzzle_already_solved_before_the_stop_does_not_count_again(self):
        self.start()
        p = self.puzzle()
        self.attempt(p, at=T_BEFORE)
        self.attempt(p, at=T1)       # re-solve after the stop opened
        self.conn.commit()
        self.assertEqual(self.state()["points"], 0)

    def test_history_before_the_stop_became_active_never_counts(self):
        self.start()
        self.solve(20, at=T_BEFORE)
        self.battle(at=T_BEFORE)
        s = self.state()
        self.assertEqual((s["points"], s["arrived"]), (0, False))

    def test_a_won_battle_is_three_points_and_a_loss_or_flee_nothing(self):
        self.start()
        self.battle("won")
        self.battle("lost")
        self.battle("fled")
        self.battle("active", at=None)
        self.assertEqual(self.state()["points"], 3)

    def test_a_player_with_no_personal_puzzles_can_still_travel_by_battles(self):
        self.start()
        for _ in range(4):
            self.battle("won")
        self.assertTrue(self.state()["arrived"])       # 12 points >= 10

    def test_players_are_independent(self):
        self.start()
        self.state(now=T0, uid=self.other)
        self.solve(5, uid=self.other)
        self.assertEqual(self.state()["points"], 0)
        self.assertEqual(self.state(uid=self.other)["points"], 5)


class RewardTest(Base):
    def finish_olympic(self):
        self.start()
        self.solve(10)
        return self.state()

    def test_reaching_the_cost_completes_the_stop_with_a_stamp_and_a_forest_catch(self):
        s = self.finish_olympic()
        olympic = s["stops"][1]
        self.assertEqual((olympic["status"], s["arrived"], s["can_travel"], s["stamps"]), ("completed", True, True, 2))
        self.assertEqual(olympic["reward"]["type"], "catch")
        self.assertIn(olympic["reward"]["pokemon"]["id"], tour.ITINERARY[1]["reward"]["pool"])
        self.assertEqual(self.catches(), 1)

    def test_the_reward_is_granted_exactly_once_however_often_the_page_is_opened(self):
        self.finish_olympic()
        for _ in range(5):
            self.state()
        self.solve(5)
        self.state()
        self.assertEqual(self.catches(), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tour_stamps WHERE user_id = ?", (self.uid,)).fetchone()[0], 2)

    def test_the_catch_prefers_a_pokemon_the_player_does_not_own(self):
        for pid in (43, 10, 16):
            self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)", (self.uid, pid, self.uid))
        self.conn.commit()
        s = self.finish_olympic()
        self.assertEqual(s["stops"][1]["reward"]["pokemon"]["id"], 1)

    def test_points_never_show_more_than_the_cost(self):
        self.start()
        self.solve(30)
        s = self.state()
        self.assertEqual((s["points"], s["cost"]), (10, 10))


class TravelTest(Base):
    def test_cannot_travel_before_the_stop_is_complete(self):
        self.start()
        with self.assertRaises(TourError):
            tour.travel(self.conn, self.uid, T1)

    def test_travel_opens_the_next_stop_and_only_new_training_counts(self):
        self.start()
        self.solve(10)
        self.state()
        self.solve(7, at=T1)                   # earned after arriving, before travelling: does not carry over
        s = tour.travel(self.conn, self.uid, T2)
        self.conn.commit()
        self.assertEqual((s["current"], s["points"], s["cost"], s["arrived"]), ("vancouver", 0, 12, False))
        self.assertEqual([x["status"] for x in s["stops"]], ["completed", "completed", "current"])
        self.solve(2, at=T2)
        self.assertEqual(self.state(now="2026-12-12 13:05:00")["points"], 2)

    def test_the_last_stop_gives_food_once_and_finishes_the_tour(self):
        self.start()
        self.solve(10)
        self.state()
        tour.travel(self.conn, self.uid, T2)
        self.conn.commit()
        for _ in range(4):
            self.battle("won", at=T2)
        for _ in range(3):
            s = self.state(now="2026-12-12 14:00:00")
        self.assertTrue(s["finished"])
        self.assertFalse(s["can_travel"])
        self.assertEqual(s["stamps"], 3)
        self.assertEqual(self.food(), 1)
        with self.assertRaises(TourError):
            tour.travel(self.conn, self.uid, "2026-12-12 14:00:00")

    def test_a_visited_stop_keeps_its_stamp_and_reward_details(self):
        self.start()
        self.solve(10)
        self.state()
        s = tour.travel(self.conn, self.uid, T2)
        olympic = s["stops"][1]
        self.assertEqual(olympic["status"], "completed")
        self.assertIn("pokemon", olympic["reward"])
        self.assertIn("earned_at", olympic)

    def test_deleting_a_player_removes_their_tour(self):
        self.start()
        self.conn.commit()
        db.delete_user("alex")
        db.delete_user("bobby")
        c = db.get_db()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tour_progress").fetchone()[0], 0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tour_stamps").fetchone()[0], 0)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
