"""Tests for the World Tour masters. Run: python3 -m pytest tests -q"""

import json
import os
import random
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core_tactics  # noqa: E402
import db  # noqa: E402
import masters  # noqa: E402
from masters import TourError  # noqa: E402
from pokedex import LEGENDARY  # noqa: E402

T0 = "2026-12-12 12:00:00"      # the player starts
T_BEFORE = "2026-12-12 11:00:00"
T1 = "2026-12-12 12:30:00"      # a request is accepted
T2 = "2026-12-12 13:00:00"      # training after that
FORK = "fork"                    # a stored label core_tactics maps to "fork"
WON_FLAWLESS = json.dumps({"me": {"hp": 50, "cur_hp": 50}})
WON_HURT = json.dumps({"me": {"hp": 50, "cur_hp": 20}})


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
        random.seed(1)

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def _uid(self, name):
        return self.conn.execute("SELECT id FROM users WHERE username = ?", (name,)).fetchone()[0]

    # helpers
    def puzzle(self, uid=None, lichess=False, tactics=None):
        cur = self.conn.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, lichess_id, status, tactics) "
                                "VALUES (?, ?, 'e2e4', ?, ?, ?)",
                                (uid or self.uid, f"fen{random.random()}", "abc" if lichess else None,
                                 "battle" if lichess else "active", tactics))
        return cur.lastrowid

    def attempt(self, pid, at=T2, correct=1, hinted=0, no=1, uid=None, deep=0):
        self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, hinted, deep_think, created_at) "
                          "VALUES (?, ?, ?, 1000, ?, ?, ?, ?)", (uid or self.uid, pid, no, correct, hinted, deep, at))

    def solve(self, n=1, at=T2, uid=None, tactics=None, lichess=False, deep=0):
        for _ in range(n):
            self.attempt(self.puzzle(uid, lichess, tactics), at, uid=uid, deep=deep)
        self.conn.commit()

    def battle(self, at=T2, uid=None, status="won", st=WON_HURT):
        self.conn.execute("INSERT INTO battles (user_id, pokemon_id, status, state, ended_at) VALUES (?, 25, ?, ?, ?)",
                          (uid or self.uid, status, st, at))
        self.conn.commit()

    def state(self, now=T2, uid=None):
        s = masters.state(self.conn, uid or self.uid, now, random.Random(1))
        self.conn.commit()
        return s

    def start(self):
        return self.state(now=T0)

    def accept(self, rkey, now=T1, uid=None):
        out = masters.accept(self.conn, uid or self.uid, rkey, now)
        self.conn.commit()
        return out

    def master(self, s, key):
        return next(m for m in s["masters"] if m["key"] == key)

    def req(self, s, rkey):
        return next(r for m in s["masters"] for r in m.get("requests", []) if r["key"] == rkey)

    def catches(self):
        return self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ?", (self.uid,)).fetchone()[0]

    def food(self):
        return self.conn.execute("SELECT COUNT(*) FROM partner_food WHERE user_id = ?", (self.uid,)).fetchone()[0]

    def seal(self, *keys, uid=None):
        for k in keys:
            self.conn.execute("INSERT INTO tour_stamps (user_id, stop_key, earned_at, reward) VALUES (?, ?, ?, '{}')",
                              (uid or self.uid, k, T0))
        self.conn.commit()


class ConfigTest(unittest.TestCase):
    def test_roster_shape(self):
        keys = [m["key"] for m in masters.MASTERS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual((len(keys), sum(1 for m in masters.MASTERS if m["hidden"])), (20, 5))

    def test_every_master_is_well_formed(self):
        credits = json.load(open(os.path.join(ROOT, "static", "masters", "CREDITS.json")))
        for m in masters.MASTERS:
            self.assertTrue(os.path.exists(os.path.join(ROOT, "static", "masters", m["key"] + ".png")), m["key"])
            self.assertIn(m["key"], credits)
            self.assertTrue(-90 <= m["lat"] <= 90 and -180 <= m["lon"] <= 180)
            self.assertEqual(len(m["requests"]), 2)
            for r in m["requests"]:
                self.assertIn(r["kind"], masters.KINDS)
                self.assertGreater(r["n"], 0)
                if r["kind"] == "tactic":
                    self.assertIn(r["tactic"], core_tactics.KEYS)
            self.assertIn(m["food"][0], core_tactics.KEYS)
            self.assertTrue(m["pool"] and all(1 <= p <= 151 and p not in LEGENDARY for p in m["pool"]), m["key"])

    def test_hidden_masters_have_a_hint(self):
        for m in masters.MASTERS:
            if m["hidden"]:
                self.assertTrue(m["hidden"]["hint"])


class StartAndMaskTest(Base):
    def test_first_open_lists_everyone_and_hides_the_hidden(self):
        s = self.start()
        self.assertEqual((len(s["masters"]), s["seals"], s["active"]), (20, 0, 0))
        hidden = [m for m in s["masters"] if m["hidden"]]
        self.assertEqual(len(hidden), 5)
        for m in hidden:
            self.assertEqual((m["status"], m["name"]), ("locked", "???"))
            self.assertTrue(m["key"].startswith("secret"))
            self.assertNotIn("avatar", m)
            self.assertNotIn("requests", m)
        self.assertNotIn("carlsen", json.dumps(hidden).lower())
        self.assertEqual(self.master(s, "fischer")["status"], "open")

    def test_opening_again_changes_nothing(self):
        self.start()
        self.solve(2)
        self.assertEqual(self.state(), self.state())

    def test_each_user_has_their_own_tour(self):
        self.start()
        self.accept("fischer:0")
        s = self.state(uid=self.other)
        self.assertEqual(s["active"], 0)


class AcceptTest(Base):
    def test_accept_makes_the_request_active(self):
        s = self.accept("fischer:0")
        self.assertEqual(self.req(s, "fischer:0")["state"], "active")
        self.assertEqual(s["active"], 1)

    def test_limit_of_three_active_requests(self):
        for k in ("fischer:0", "fischer:1", "tal:0"):
            self.accept(k)
        with self.assertRaises(TourError):
            self.accept("anand:0")

    def test_duplicate_and_unknown_requests_are_refused(self):
        self.accept("fischer:0")
        for bad in ("fischer:0", "fischer:9", "nobody:0", "fischer", "fischer:-1", ""):
            with self.assertRaises(TourError, msg=bad):
                self.accept(bad)

    def test_a_locked_hidden_master_cannot_be_accepted(self):
        with self.assertRaises(TourError):
            self.accept("rozman:0")

    def test_abandon_frees_the_slot_and_restarts_the_count(self):
        self.accept("fischer:0")
        self.solve(3, at=T2)
        masters.abandon(self.conn, self.uid, "fischer:0", T2)
        self.conn.commit()
        self.assertEqual(self.req(self.state(), "fischer:0")["state"], "available")
        self.accept("fischer:0", now="2026-12-12 14:00:00")
        self.assertEqual(self.req(self.state(now="2026-12-12 14:00:01"), "fischer:0")["have"], 0)

    def test_abandon_without_the_request_or_after_finishing_is_refused(self):
        with self.assertRaises(TourError):
            masters.abandon(self.conn, self.uid, "fischer:0", T1)
        self.accept("fischer:0")
        self.solve(5)
        self.state()
        with self.assertRaises(TourError):
            masters.abandon(self.conn, self.uid, "fischer:0", T2)

    def test_a_finished_request_cannot_be_taken_again(self):
        self.accept("fischer:0")
        self.solve(5)
        self.state()
        with self.assertRaises(TourError):
            self.accept("fischer:0", now="2026-12-12 15:00:00")


class CountingTest(Base):
    def test_only_training_after_accepting_counts(self):
        self.solve(3, at=T_BEFORE)
        self.accept("fischer:0")
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 0)
        self.solve(2, at=T2)
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 2)

    def test_a_puzzle_solved_before_accepting_never_counts_again(self):
        pid = self.puzzle()
        self.attempt(pid, T_BEFORE)
        self.accept("fischer:0")
        self.attempt(pid, T2)
        self.conn.commit()
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 0)

    def test_the_same_puzzle_counts_once(self):
        self.accept("fischer:0")
        pid = self.puzzle()
        self.attempt(pid, T2)
        self.attempt(pid, "2026-12-12 13:05:00")
        self.conn.commit()
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 1)

    def test_hints_and_wrong_answers_earn_nothing_and_cost_nothing(self):
        self.accept("fischer:0")
        self.attempt(self.puzzle(), T2, hinted=1)
        self.attempt(self.puzzle(), T2, correct=0)
        self.conn.commit()
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 0)
        self.solve(1)
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 1)

    def test_a_retry_after_a_miss_counts_for_puzzles_but_not_for_first_try(self):
        self.accept("fischer:0")
        self.accept("anand:1")       # first try
        pid = self.puzzle()
        self.attempt(pid, T2, correct=0, no=1)
        self.attempt(pid, T2, correct=1, no=2)
        self.conn.commit()
        s = self.state()
        self.assertEqual(self.req(s, "fischer:0")["have"], 1)
        self.assertEqual(self.req(s, "anand:1")["have"], 0)
        self.solve(1)
        self.assertEqual(self.req(self.state(), "anand:1")["have"], 1)

    def test_battle_puzzles_count_too(self):
        self.accept("fischer:0")
        self.solve(2, lichess=True)
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 2)

    def test_tactic_requests_count_only_that_tactic(self):
        self.accept("tal:0")          # 3 forks
        self.solve(2, tactics=FORK)
        self.solve(4, tactics="pin")
        self.solve(1, tactics=None)
        self.assertEqual(self.req(self.state(), "tal:0")["have"], 2)

    def test_battle_requests_count_wins_only(self):
        self.accept("fischer:1")      # 2 battles
        self.battle(status="lost")
        self.battle(at=T_BEFORE)
        self.battle()
        self.assertEqual(self.req(self.state(), "fischer:1")["have"], 1)

    def test_flawless_needs_no_damage(self):
        self.battle(st=WON_HURT)
        self.battle(st=WON_FLAWLESS)
        self.battle(st="{}")
        self.battle(st=WON_FLAWLESS, status="lost")
        flawless = {"kind": "flawless", "n": 2, "tactic": None}
        self.assertEqual(masters.count(self.conn, self.uid, flawless, T1), 1)

    def test_other_players_training_does_not_count(self):
        self.accept("fischer:0")
        self.solve(5, uid=self.other)
        self.assertEqual(self.req(self.state(), "fischer:0")["have"], 0)


class RewardTest(Base):
    def test_completing_pays_once(self):
        self.accept("fischer:0")
        self.solve(5)
        s = self.state()
        r = self.req(s, "fischer:0")
        self.assertEqual((r["state"], r["reward"]["type"], s["completed_now"]), ("done", "food", ["fischer:0"]))
        self.assertEqual(self.food(), 1)
        again = self.state()
        self.assertEqual((self.food(), again["completed_now"]), (1, []))
        self.solve(5, at="2026-12-12 14:00:00")
        self.state(now="2026-12-12 14:01:00")
        self.assertEqual(self.food(), 1)

    def test_the_second_request_pays_a_themed_catch(self):
        self.accept("fischer:1")
        self.battle()
        self.battle()
        s = self.state()
        self.assertEqual(self.req(s, "fischer:1")["reward"]["type"], "catch")
        self.assertEqual(self.catches(), 1)
        pid = self.req(s, "fischer:1")["reward"]["pokemon"]["id"]
        self.assertIn(pid, masters._BY_KEY["fischer"]["pool"])

    def test_catch_prefers_a_pokemon_the_player_lacks(self):
        pool = masters._BY_KEY["fischer"]["pool"]
        for p in pool[:3]:
            self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                              (self.uid, p, self.uid))
        self.conn.commit()
        self.accept("fischer:1")
        self.battle()
        self.battle()
        r = self.req(self.state(), "fischer:1")["reward"]
        self.assertEqual((r["pokemon"]["id"], r["new"]), (pool[3], True))

    def test_the_seal_comes_with_the_second_request_and_only_once(self):
        self.accept("fischer:0")
        self.accept("fischer:1")
        self.solve(5)
        s = self.state()
        self.assertEqual((self.master(s, "fischer")["status"], s["seals"]), ("open", 0))
        self.battle()
        self.battle()
        s = self.state()
        self.assertEqual((self.master(s, "fischer")["status"], s["seals"], s["sealed_now"]), ("sealed", 1, ["fischer"]))
        self.assertEqual(self.state()["sealed_now"], [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tour_stamps WHERE user_id = ?", (self.uid,)).fetchone()[0], 1)

    def test_mark_seen_clears_the_unseen_flag(self):
        self.accept("fischer:0")
        self.solve(5)
        self.assertTrue(self.state()["unseen"])
        masters.mark_seen(self.conn, self.uid, T2)
        self.conn.commit()
        self.assertFalse(self.state()["unseen"])


class HiddenTest(Base):
    def locked(self, key):
        s = self.state()
        return next(m for m in s["masters"] if m["name"] == "???" and m["lat"] == masters._BY_KEY[key]["lat"])

    def test_rozman_unlocks_at_three_seals(self):
        self.start()
        self.seal("fischer", "tal")
        self.assertEqual((self.locked("rozman")["have"], self.locked("rozman")["need"]), (2, 3))
        self.seal("anand")
        self.assertEqual(self.master(self.state(), "rozman")["status"], "open")

    def test_nakamura_needs_flawless_wins_since_the_start(self):
        self.battle(at=T_BEFORE, st=WON_FLAWLESS)
        self.start()
        self.battle(st=WON_FLAWLESS)
        self.battle(st=WON_HURT)
        self.assertEqual(self.locked("nakamura")["have"], 1)
        self.battle(st=WON_FLAWLESS)
        self.battle(st=WON_FLAWLESS)
        self.assertEqual(self.master(self.state(), "nakamura")["status"], "open")

    def test_ding_needs_deep_think_solves(self):
        self.start()
        self.solve(9, deep=1)
        self.solve(3, deep=0)
        self.assertEqual(self.locked("ding")["have"], 9)
        self.solve(1, deep=1)
        self.assertEqual(self.master(self.state(), "ding")["status"], "open")

    def test_kasparov_needs_eight_seals(self):
        self.start()
        self.seal("fischer", "tal", "anand", "hou", "curie", "mandela", "kahlo")
        self.assertEqual(self.locked("kasparov")["have"], 7)
        self.seal("hokusai")
        self.assertEqual(self.master(self.state(), "kasparov")["status"], "open")

    def test_carlsen_needs_three_masters_and_a_legendary(self):
        self.start()
        self.seal("kasparov", "ding", "nakamura")
        self.assertEqual(self.locked("carlsen")["have"], 3)
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by, caught_at) VALUES (?, 150, NULL, ?, ?)",
                          (self.uid, self.uid, T2))
        self.conn.commit()
        self.assertEqual(self.master(self.state(), "carlsen")["status"], "open")

    def test_a_legendary_caught_before_starting_does_not_count(self):
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by, caught_at) VALUES (?, 150, NULL, ?, ?)",
                          (self.uid, self.uid, T_BEFORE))
        self.conn.commit()
        self.start()
        self.seal("kasparov", "ding", "nakamura")
        self.assertEqual(self.locked("carlsen")["have"], 3)

    def test_an_unlocked_hidden_master_can_be_accepted(self):
        self.start()
        self.seal("fischer", "tal", "anand")
        s = self.accept("rozman:0")
        self.assertEqual(self.req(s, "rozman:0")["state"], "active")


class CleanupTest(Base):
    def test_deleting_a_user_removes_their_tour(self):
        self.start()
        self.accept("fischer:0")
        self.seal("tal")
        db.delete_user("bobby")
        c = db.get_db()
        try:
            for t in ("tour_player", "tour_requests", "tour_stamps"):
                self.assertEqual(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
