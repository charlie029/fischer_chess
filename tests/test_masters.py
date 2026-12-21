"""Tests for the World Tour masters. Run: python3 -m pytest tests -q"""

import datetime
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

DAY1, DAY2, DAY3, DAY4 = (datetime.date(2026, 12, d) for d in (12, 19, 26, 31))   # one in each of four ISO weeks
T0 = "2026-12-12 12:00:00"      # the player starts
T_BEFORE = "2026-12-12 11:00:00"
T1 = "2026-12-12 12:30:00"      # a request is accepted
T2 = "2026-12-12 13:00:00"      # training after that
FORK = "fork"                    # a stored label core_tactics maps to "fork"
WON_FLAWLESS = json.dumps({"me": {"hp": 50, "cur_hp": 50}})
WON_HURT = json.dumps({"me": {"hp": 50, "cur_hp": 20}})


# The roster's requests are product choices that change. Tests that walk the state machine pin the
# requests of the masters they use, then restore the real ones.
PINNED = {
    "fischer": [masters._req("puzzles", 5), masters._req("battles", 2)],
    "tal": [masters._req("tactic", 3, "fork"), masters._req("battles", 1)],
    "capablanca": [masters._req("tactic", 3, "pin"), masters._req("battles", 1)],
    "anand": [masters._req("puzzles", 8), masters._req("firsttry", 3)],
    "cleopatra": [masters._req("puzzles", 6), masters._req("battles", 1)],
}


class Base(unittest.TestCase):
    def setUp(self):
        self._real = {k: masters._BY_KEY[k]["requests"] for k in PINNED}
        for k, reqs in PINNED.items():
            masters._BY_KEY[k]["requests"] = reqs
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
        for k, reqs in self._real.items():
            masters._BY_KEY[k]["requests"] = reqs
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

    def lpuzzle(self, rating=1800, themes="", openings="", uid=None, at=T2, correct=1, think_ms=1000, no=1, hinted=0):
        """A solved Lichess puzzle: a lichess_puzzles row, the player's copy of it and one attempt."""
        lid = f"L{random.random()}"
        self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes, openings) "
                          "VALUES (?, ?, 'e2e4 e7e5', ?, 90, ?, ?)", (lid, f"lfen{random.random()}", rating, themes, openings))
        pid = self.conn.execute("INSERT INTO puzzles (user_id, fen, best_move_uci, lichess_id, status) VALUES (?, ?, 'e2e4', ?, 'battle')",
                                (uid or self.uid, f"fen{random.random()}", lid)).lastrowid
        self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, hinted, created_at) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?)", (uid or self.uid, pid, no, think_ms, correct, hinted, at))
        self.conn.commit()
        return pid

    def analyzed_game(self, imported=T2, analyzed=T2, uid=None):
        gid = self.conn.execute("INSERT INTO games (user_id, pgn, created_at) VALUES (?, '1. e4 e5', ?)",
                                (uid or self.uid, imported)).lastrowid
        if analyzed:    # None = imported only, never analyzed
            self.conn.execute("INSERT INTO game_analyses (user_id, game_id, analyzed_at) VALUES (?, ?, ?)",
                              (uid or self.uid, gid, analyzed))
        self.conn.commit()

    def count(self, req, since=T1):
        return masters.count(self.conn, self.uid, req, since)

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
        self.assertEqual((len(keys), sum(1 for m in masters.MASTERS if m["hidden"])), (38, 23))

    def test_every_master_is_well_formed(self):
        credits = json.load(open(os.path.join(ROOT, "static", "masters", "CREDITS.json")))
        for m in masters.MASTERS:
            self.assertTrue(os.path.exists(os.path.join(ROOT, "static", "masters", m["key"] + ".png")), m["key"])
            self.assertIn(m["key"], credits)
            self.assertTrue(-90 <= m["lat"] <= 90 and -180 <= m["lon"] <= 180)
            self.assertEqual(len(m["requests"]), 2, m["key"])
            self.assertIn(m["prize"], masters.REWARD_TYPES)
            self.assertTrue(m["about"] and m["fun"], m["key"])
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
        self.assertEqual((len(s["masters"]), s["seals"], s["active"]), (38, 0, 0))
        hidden = [m for m in s["masters"] if m["hidden"]]
        self.assertEqual(len(hidden), 23)
        for m in hidden:
            self.assertEqual((m["status"], m["name"]), ("locked", "???"))
            self.assertTrue(m["key"].startswith("secret"))
            self.assertNotIn("avatar", m)
            self.assertNotIn("requests", m)
        self.assertNotIn("carlsen", json.dumps(hidden).lower())
        self.assertEqual(self.master(s, "fischer")["status"], "open")

    def test_the_partner_is_on_the_tour_state(self):
        self.assertIsNone(self.start()["partner"])
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, 4, NULL, ?)", (self.uid, self.uid))
        self.conn.execute("INSERT INTO partner_active (user_id, pokemon_id) VALUES (?, 4)", (self.uid,))
        self.conn.commit()
        mate = self.state()["partner"]
        self.assertEqual((mate["id"], mate["name"], mate["animated"]), (4, "Charmander", "/static/pokedex/anim/4.gif"))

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

    def test_a_request_finished_by_training_frees_its_slot_without_opening_the_page(self):
        for k in ("fischer:0", "fischer:1", "tal:0"):
            self.accept(k)
        self.solve(5)                       # fischer:0 is done, but nothing has settled it yet
        s = self.accept("anand:0")
        self.assertEqual((self.req(s, "fischer:0")["state"], self.req(s, "anand:0")["state"], s["active"]), ("done", "active", 3))

    def test_two_taps_at_once_cannot_pass_the_limit(self):
        for k in ("fischer:0", "fischer:1", "tal:0"):
            self.accept(k)
        real = masters._rows
        masters._rows = lambda conn, uid: {}        # a stale read: the check in front of the INSERT sees no requests
        try:
            with self.assertRaises(TourError):
                self.accept("anand:0")
            with self.assertRaises(TourError):
                self.accept("tal:0")                # the same request twice
        finally:
            masters._rows = real
        n = self.conn.execute("SELECT COUNT(*) FROM tour_requests WHERE user_id = ? AND completed_at IS NULL", (self.uid,)).fetchone()[0]
        self.assertEqual(n, 3)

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
    def test_the_first_request_pays_nothing_and_only_once(self):
        self.accept("fischer:0")
        self.solve(5)
        s = self.state()
        r = self.req(s, "fischer:0")
        self.assertEqual((r["state"], r["reward"]["type"], s["completed_now"]), ("done", "none", ["fischer:0"]))
        self.assertEqual((self.food(), self.catches()), (0, 0))
        self.assertEqual(self.state()["completed_now"], [])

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


class NewKindsTest(Base):
    def test_days_counts_distinct_days_only(self):
        req = masters._req("days", 3)
        self.solve(3, at="2026-12-12 13:00:00")
        self.assertEqual(self.count(req), 1)
        self.solve(1, at="2026-12-13 09:00:00")
        self.solve(1, at="2026-12-14 09:00:00")
        self.assertEqual(self.count(req), 3)

    def test_deep_needs_first_try_after_thinking(self):
        req = masters._req("deep", 3)
        self.solve(2, deep=0)
        self.solve(2, deep=1)
        self.assertEqual(self.count(req), 2)

    def test_mix_counts_different_tactics(self):
        req = masters._req("mix", 3)
        self.solve(3, tactics="fork")
        self.assertEqual(self.count(req), 1)
        self.solve(1, tactics="pin")
        self.solve(1, tactics="skewer")
        self.assertEqual(self.count(req), 3)


class FilterRequestTest(Base):
    def test_rating_counts_only_puzzles_at_or_above_it(self):
        req = masters.F(3, min_elo=2000)
        self.lpuzzle(rating=1999)
        self.lpuzzle(rating=2000)
        self.lpuzzle(rating=2150)
        self.solve(3)                    # the player's own puzzles have no rating, so they never count
        self.assertEqual(self.count(req), 2)

    def test_phase_and_endgame_type(self):
        self.lpuzzle(themes="endgame rookEndgame short")
        self.lpuzzle(themes="endgame pawnEndgame")
        self.lpuzzle(themes="middlegame fork")
        self.assertEqual(self.count(masters.F(3, phase="endgame")), 2)
        self.assertEqual(self.count(masters.F(3, endgame="rookEndgame")), 1)
        self.assertEqual(self.count(masters.F(3, phase="middlegame")), 1)

    def test_opening_matches_the_family_exactly(self):
        self.lpuzzle(openings="Caro-Kann_Defense Caro-Kann_Defense_Advance_Variation")
        self.lpuzzle(openings="Sicilian_Defense")
        self.assertEqual(self.count(masters.F(3, opening="Caro-Kann_Defense")), 1)

    def test_master_games(self):
        self.lpuzzle(themes="master short")
        self.lpuzzle(themes="masterVsMaster master")
        self.lpuzzle(themes="short")
        self.assertEqual(self.count(masters.F(3, source="master")), 2)
        self.assertEqual(self.count(masters.F(3, source="masterVsMaster")), 1)

    def test_combined_filters_and_core_tactic(self):
        self.lpuzzle(rating=2100, themes="endgame fork")
        self.lpuzzle(rating=1800, themes="endgame fork")
        self.assertEqual(self.count(masters.F(3, min_elo=2000, phase="endgame", core="fork")), 1)

    def test_hints_misses_old_solves_and_other_players_do_not_count(self):
        req = masters.F(3, phase="endgame")
        self.lpuzzle(themes="endgame", hinted=1)
        self.lpuzzle(themes="endgame", correct=0)
        self.lpuzzle(themes="endgame", at=T_BEFORE)
        self.lpuzzle(themes="endgame", uid=self.other)
        self.assertEqual(self.count(req), 0)
        self.lpuzzle(themes="endgame")
        self.assertEqual(self.count(req), 1)

    def test_the_same_lichess_puzzle_counts_once(self):
        pid = self.lpuzzle(themes="endgame")
        self.attempt(pid, at="2026-12-12 14:00:00", no=2)
        self.conn.commit()
        self.assertEqual(self.count(masters.F(3, phase="endgame")), 1)

    def test_every_roster_filter_is_a_real_battle_filter(self):
        import puzzle_filters
        for m in masters.MASTERS:
            for r in m["requests"]:
                if r["kind"] != "filter":
                    continue
                for k, v in r["filter"].items():
                    if k == "min_elo":
                        self.assertTrue(puzzle_filters.ELO_FLOOR <= v <= puzzle_filters.ELO_HIGH, m["key"])
                    else:
                        self.assertIn(v, {c[0] for c in puzzle_filters._CHOICES[k]}, (m["key"], k, v))

    def test_labels(self):
        L = lambda *a, **k: masters.label(masters.F(*a, **k))
        self.assertEqual(L(2, min_elo=2000), "Solve 2 puzzles rated 2000+")
        self.assertEqual(L(3, endgame="rookEndgame"), "Solve 3 rook endgame puzzles")
        self.assertEqual(L(3, opening="Caro-Kann_Defense"), "Solve 3 Caro-Kann Defense puzzles")
        self.assertEqual(L(4, source="superGM"), "Solve 4 puzzles from super grandmaster games")
        self.assertEqual(L(1, phase="middlegame"), "Solve 1 middlegame puzzle")
        self.assertEqual(L(3, core="fork", min_elo=1900), "Solve 3 fork puzzles rated 1900+")


class SpeedStreakAnalyzeTest(Base):
    def test_fast_needs_first_try_under_the_limit(self):
        req = masters.FAST(3, 10)
        self.lpuzzle(think_ms=9999)
        self.lpuzzle(think_ms=10000)             # not under 10 seconds
        self.lpuzzle(think_ms=2000, correct=0)
        self.lpuzzle(think_ms=2000, hinted=1)
        self.lpuzzle(think_ms=2000, no=2)        # a retry is not a first try
        self.assertEqual(self.count(req), 1)

    def test_streak_is_the_best_run_and_a_mistake_never_takes_progress_away(self):
        req = masters.STREAK(3)
        for i in range(2):
            self.lpuzzle(at=f"2026-12-12 13:0{i}:00")
        self.lpuzzle(at="2026-12-12 13:05:00", correct=0)
        self.assertEqual(self.count(req), 2)
        for i in range(3):
            self.lpuzzle(at=f"2026-12-12 13:1{i}:00")
        self.assertEqual(self.count(req), 3)
        self.lpuzzle(at="2026-12-12 13:20:00", correct=0)
        self.assertEqual(self.count(req), 3)

    def test_a_hint_or_a_retry_breaks_the_run(self):
        self.lpuzzle(at="2026-12-12 13:00:00")
        self.lpuzzle(at="2026-12-12 13:01:00", hinted=1)
        self.lpuzzle(at="2026-12-12 13:02:00")
        self.lpuzzle(at="2026-12-12 13:03:00", no=2)
        self.lpuzzle(at="2026-12-12 13:04:00")
        self.assertEqual(self.count(masters.STREAK(3)), 1)

    def test_streak_ignores_training_before_accepting(self):
        for i in range(4):
            self.lpuzzle(at=f"2026-12-12 10:0{i}:00")
        self.assertEqual(self.count(masters.STREAK(3)), 0)

    def test_import_counts_games_imported_after_accepting(self):
        req = masters.IMPORT_GAMES(2)
        self.analyzed_game(imported=T_BEFORE, analyzed=None)    # imported before accepting
        self.analyzed_game(imported=T2, analyzed=None, uid=self.other)
        self.assertEqual(self.count(req), 0)
        self.analyzed_game(analyzed=None)                       # no analysis needed
        self.assertEqual(self.count(req), 1)
        self.analyzed_game()
        self.assertEqual(self.count(req), 2)

    def test_labels(self):
        self.assertEqual(masters.label(masters.FAST(5, 15)), "Solve 5 puzzles on the first try in under 15 seconds each")
        self.assertEqual(masters.label(masters.STREAK(5)), "Solve 5 puzzles in a row without an error")
        self.assertEqual(masters.label(masters.IMPORT_GAMES(1)), "Import 1 new game")
        self.assertEqual(masters.label(masters.IMPORT_GAMES(3)), "Import 3 new games")


class HomeworkTest(Base):
    """Homework is reported by the player and confirmed by a parent, once a week per request."""
    RK = "kjohnson:1"          # finish this week's math homework

    def claim(self, today, now=T2, rk=None):
        out = masters.claim_homework(self.conn, self.uid, rk or self.RK, now, today=today)
        self.conn.commit()
        return out

    def resolve(self, claim_id, action="confirm", now=T2):
        out = masters.resolve_homework(self.conn, self.uid, claim_id, action, now)
        self.conn.commit()
        return out

    def claim_id(self):
        return self.conn.execute("SELECT MAX(id) FROM tour_homework").fetchone()[0]

    def test_labels(self):
        self.assertEqual(masters.label(masters.HOMEWORK(1, "math")), "Finish this week's math homework")
        self.assertEqual(masters.label(masters.HOMEWORK(1, "french")), "Finish this week's French homework")
        self.assertEqual(masters.label(masters.HOMEWORK(3, "french")), "Finish your French homework for 3 weeks")

    def test_a_claim_counts_only_after_a_parent_confirms(self):
        self.accept(self.RK)
        s = self.claim(masters.local_today())
        r = self.req(s, self.RK)
        self.assertEqual((r["state"], r["have"], r["waiting"], r["can_claim"]), ("active", 0, True, False))
        self.assertEqual([w["subject"] for w in s["homework_waiting"]], ["math"])
        s = self.resolve(self.claim_id())
        r = self.req(s, self.RK)
        self.assertEqual((r["state"], s["homework_waiting"]), ("done", []))

    def test_one_report_a_week_and_a_new_week_opens_it_again(self):
        masters._BY_KEY["kjohnson"]["requests"][1] = masters.HOMEWORK(3, "math")     # a 3-week request, put back below
        try:
            self.accept(self.RK)
            self.claim(DAY1)
            with self.assertRaises(TourError):
                self.claim(DAY1 + datetime.timedelta(days=1))      # the same ISO week
            self.resolve(self.claim_id())
            with self.assertRaises(TourError):
                self.claim(DAY1)                                    # confirmed this week: not again
            self.claim(DAY2)                                        # next week
        finally:
            masters._BY_KEY["kjohnson"]["requests"][1] = masters.HOMEWORK(1, "math")

    def test_a_declined_claim_can_be_sent_again_the_same_week(self):
        self.accept(self.RK)
        self.claim(DAY1)
        s = self.resolve(self.claim_id(), "decline")
        self.assertEqual(self.req(s, self.RK)["have"], 0)
        self.claim(DAY1)
        s = self.resolve(self.claim_id())
        self.assertEqual(self.req(s, self.RK)["state"], "done")

    def test_a_confirmed_or_declined_claim_cannot_be_resolved_again(self):
        self.accept(self.RK)
        self.claim(DAY1)
        cid = self.claim_id()
        self.resolve(cid)
        for action in ("confirm", "decline"):
            with self.assertRaises(TourError):
                self.resolve(cid, action)
        with self.assertRaises(TourError):
            self.resolve(cid, "approve")

    def test_a_claim_needs_an_active_homework_request(self):
        with self.assertRaises(TourError):
            self.claim(DAY1)                       # not accepted
        self.accept("fischer:0")
        with self.assertRaises(TourError):
            self.claim(DAY1, rk="fischer:0")       # not a homework request

    def test_finishing_both_requests_pays_the_prize_and_the_seal(self):
        self.accept("kjohnson:0")                  # streak 4
        self.accept(self.RK)
        self.claim(DAY1)
        s = self.resolve(self.claim_id())
        self.assertEqual(self.req(s, self.RK)["state"], "done")
        self.assertEqual(s["seals"], 0)
        for i in range(4):
            self.lpuzzle(at=f"2026-12-12 13:0{i}:00")
        s = self.state()
        self.assertEqual((s["seals"], self.master(s, "kjohnson")["status"]), (1, "sealed"))

    def test_other_players_cannot_resolve_my_claim(self):
        self.accept(self.RK)
        self.claim(DAY1)
        with self.assertRaises(TourError):
            masters.resolve_homework(self.conn, self.other, self.claim_id(), "confirm", T2)

    def test_dropping_the_request_clears_its_claims(self):
        self.accept(self.RK)
        self.claim(DAY1)
        masters.abandon(self.conn, self.uid, self.RK, T2)
        self.conn.commit()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM tour_homework").fetchone()[0], 0)
        self.accept(self.RK, now="2026-12-12 15:00:00")
        self.claim(DAY1, now="2026-12-12 15:01:00")          # the same week works again

    def test_the_roster_has_weekly_math_and_french_homework(self):
        hw = [r for m in masters.MASTERS for r in m["requests"] if r["kind"] == "homework"]
        self.assertEqual({r["subject"] for r in hw}, {"math", "french"})
        self.assertTrue(all(r["n"] == 1 for r in hw))


class PrizeTest(Base):
    """A master gives one prize, with the seal. The prize type varies from master to master."""

    def test_the_roster_cycles_prize_types(self):
        self.assertEqual({m["prize"] for m in masters.MASTERS}, {"catch", "foods", "rare", "double"})

    def test_a_food_pack_comes_with_the_seal_only(self):
        self.accept("capablanca:0")     # pin puzzles, then a battle
        self.accept("capablanca:1")
        self.solve(3, tactics="pin")
        s = self.state()
        self.assertEqual((self.food(), s["seals"]), (0, 0))
        self.battle()
        s = self.state()
        r = self.req(s, "capablanca:1")["reward"]
        self.assertEqual((r["type"], len(r["foods"]), self.food(), s["seals"]), ("foods", 3, 3, 1))
        self.state(now="2026-12-12 15:00:00")
        self.assertEqual(self.food(), 3)

    def test_a_rare_prize(self):
        from pokedex import RARE
        self.accept("anand:0")
        self.accept("anand:1")
        self.solve(8)                   # 8 puzzles, all on the first try
        r = self.req(self.state(), "anand:1")["reward"]
        self.assertEqual((r["type"], r["rare"], r["pokemon"]["id"] in RARE, self.catches()), ("catch", True, True, 1))

    def test_a_double_prize_is_two_different_pokemon(self):
        self.accept("cleopatra:0")
        self.accept("cleopatra:1")
        self.solve(6)
        self.battle()
        s = self.state()
        r = self.req(s, "cleopatra:1")["reward"]
        ids = [p["id"] for p in r["pokemon"]]
        self.assertEqual((r["type"], len(set(ids)), self.catches(), self.food()), ("catches", 2, 2, 0))
        self.assertTrue(all(p in masters._BY_KEY["cleopatra"]["pool"] for p in ids))


class RatingTierTest(Base):
    """Some stops stay hidden until the player's Puzzle Battle rating reaches a tier (1900, 2000, 2100)."""

    def rate(self, rating, history=None):
        self.conn.execute("INSERT OR REPLACE INTO player_ratings (user_id, rating, rd, updated_at) VALUES (?, ?, 50, ?)",
                          (self.uid, rating, T0))
        for i, after in enumerate(history or ()):
            self.conn.execute("INSERT INTO rating_history (user_id, puzzle_id, lichess_id, battle_id, puzzle_rating, score, "
                              "rating_before, rating_after, rd_after, created_at) VALUES (?, ?, ?, 1, 1800, 1, 1500, ?, 50, ?)",
                              (self.uid, i + 1, f"x{i}", after, T0))
        self.conn.commit()

    def keys(self, s):
        return {m["key"] for m in s["masters"]}

    def test_tiers_are_1900_2000_2100_and_cover_only_real_stops(self):
        self.assertEqual(sorted(masters.RATING_TIERS), [1900, 2000, 2100])
        for need, keys in masters.RATING_TIERS.items():
            for k in keys:
                self.assertEqual(masters._BY_KEY[k]["hidden"]["n"], need)

    def test_a_low_rating_hides_every_tier_with_a_progress_hint(self):
        self.rate(1761)
        s = self.state()
        self.assertFalse({"morphy", "einstein", "giza"} & self.keys(s))
        locked = [m for m in s["masters"] if m["status"] == "locked" and m["hint"].startswith("Reach a Puzzle Battle rating")]
        self.assertEqual(len(locked), 18)
        self.assertEqual({(m["have"], m["need"]) for m in locked}, {(1761, 1900), (1761, 2000), (1761, 2100)})
        self.assertNotIn("einstein", json.dumps(locked).lower())

    def test_a_tier_opens_at_its_rating_and_not_before(self):
        self.rate(1899)
        self.assertNotIn("morphy", self.keys(self.state()))
        self.rate(1900)
        s = self.state()
        self.assertTrue({"morphy", "euwe", "polgar", "lasker", "alekhine"} <= self.keys(s))
        self.assertNotIn("einstein", self.keys(s))
        self.rate(2100)
        self.assertTrue({"einstein", "giza"} <= self.keys(self.state()))

    def test_the_best_rating_counts_so_a_stop_never_hides_again(self):
        self.rate(1850, history=[1700, 1960, 1850])
        self.assertIn("morphy", self.keys(self.state()))

    def test_a_locked_stop_cannot_be_accepted(self):
        self.rate(1800)
        with self.assertRaises(TourError):
            self.accept("morphy:0")
        self.rate(1950)
        self.accept("morphy:0")

    def test_other_players_ratings_do_not_count(self):
        self.conn.execute("INSERT INTO player_ratings (user_id, rating, rd, updated_at) VALUES (?, 2300, 50, ?)", (self.other, T0))
        self.conn.commit()
        self.assertNotIn("morphy", self.keys(self.state()))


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
        self.accept("kjohnson:1")
        masters.claim_homework(self.conn, self.uid, "kjohnson:1", T2, today=DAY1)
        self.conn.commit()
        db.delete_user("bobby")
        c = db.get_db()
        try:
            for t in ("tour_player", "tour_requests", "tour_stamps", "tour_homework"):
                self.assertEqual(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0], 0, t)
        finally:
            c.close()


class ReportTest(Base):
    """Real-world requests: the player reports, a parent confirms with the PIN, and the prize is $1 a parent pays."""
    RK = "hou:1"        # play in a chess tournament, for every player

    def claim(self, rk=None, now=T2, uid=None):
        out = masters.claim_homework(self.conn, uid or self.uid, rk or self.RK, now, today=DAY1)
        self.conn.commit()
        return out

    def confirm(self, now=T2, action="confirm"):
        cid = self.conn.execute("SELECT MAX(id) FROM tour_homework").fetchone()[0]
        out = masters.resolve_homework(self.conn, self.uid, cid, action, now)
        self.conn.commit()
        return out

    def test_labels(self):
        self.assertEqual(masters.label(masters.REPORT("tournament")), "Play in a chess tournament")
        self.assertEqual(masters.label(masters.REPORT("chesscom")), "Play in a chess.com tournament")
        self.assertEqual(masters.label(masters.REPORT("python")), "Complete a Python program")
        self.assertEqual(masters.label(masters.REPORT("gym")), "Do gym training")

    def test_the_roster_has_four_real_world_requests(self):
        found = {}
        for m in masters.MASTERS:
            for r in (self._real.get(m["key"]) or m["requests"]):
                if r["kind"] == "report":
                    found[m["key"]] = r["what"]
        self.assertEqual(found, {"anand": "chesscom", "hou": "tournament", "hillary": "gym", "lovelace": "python"})

    def test_a_player_sees_the_real_world_request_only_if_it_is_theirs(self):
        gym = masters.MASTERS[[m["key"] for m in masters.MASTERS].index("hillary")]["requests"][1]
        py = masters._BY_KEY["lovelace"]["requests"][1]
        self.assertEqual(masters.label(masters._resolve(gym, "bobby")), "Do gym training")
        self.assertEqual(masters.label(masters._resolve(gym, "BobHill67")), "Do gym training")
        self.assertEqual(masters.label(masters._resolve(gym, "alex")), "Solve 5 endgame puzzles")
        self.assertEqual(masters.label(masters._resolve(py, "alex")), "Complete a Python program")
        self.assertEqual(masters.label(masters._resolve(py, "ak47")), "Complete a Python program")
        self.assertEqual(masters.label(masters._resolve(py, "bobby")), "Finish this week's math homework")
        self.assertEqual(masters.label(masters._resolve(py, "Lin")), "Finish this week's math homework")
        s_bobby, s_alex = self.state(), self.state(uid=self.other)
        self.assertEqual(self.req(s_bobby, "hillary:1")["label"], "Do gym training")
        self.assertEqual(self.req(s_alex, "hillary:1")["label"], "Solve 5 endgame puzzles")

    def test_only_the_real_world_request_pays_cash(self):
        m = masters._BY_KEY["hillary"]
        gym, alt = m["requests"][1], m["requests"][1]["alt"]
        self.assertEqual(masters._reward_spec(m, 1, gym), {"type": "cash", "cents": 100})
        self.assertNotEqual(masters._reward_spec(m, 1, alt)["type"], "cash")
        self.assertEqual(masters._reward_spec(m, 0, gym), {"type": "none"})      # the first request pays nothing

    def test_a_report_counts_only_after_a_parent_confirms_and_pays_one_dollar(self):
        self.accept(self.RK)
        s = self.claim()
        r = self.req(s, self.RK)
        self.assertEqual((r["state"], r["have"], r["waiting"], r["can_claim"]), ("active", 0, True, False))
        self.assertEqual([w["text"] for w in s["homework_waiting"]], ["Play in a chess tournament"])
        self.assertEqual(s["cash_owed"], [])
        s = self.confirm()
        r = self.req(s, self.RK)
        self.assertEqual((r["state"], r["reward"]["type"], r["reward"]["cents"], s["homework_waiting"]), ("done", "cash", 100, []))
        self.assertEqual([(c["master"], c["cents"]) for c in s["cash_owed"]], [("Hou Yifan", 100)])
        self.assertEqual(self.catches(), 0)        # $1 replaces the master's Pokémon prize

    def test_a_parent_marks_the_prize_paid_once(self):
        self.accept(self.RK)
        self.claim()
        cid = self.confirm()["cash_owed"][0]["id"]
        s = masters.resolve_cash(self.conn, self.uid, cid, T2)
        self.conn.commit()
        self.assertEqual(s["cash_owed"], [])
        with self.assertRaises(TourError):
            masters.resolve_cash(self.conn, self.uid, cid, T2)
        s = self.state(now="2026-12-13 10:00:00")        # settling again never pays a second time
        self.assertEqual((s["cash_owed"], self.conn.execute("SELECT COUNT(*) FROM tour_cash").fetchone()[0]), ([], 1))

    def test_another_players_prize_cannot_be_marked_paid(self):
        self.accept(self.RK)
        self.claim()
        cid = self.confirm()["cash_owed"][0]["id"]
        with self.assertRaises(TourError):
            masters.resolve_cash(self.conn, self.other, cid, T2)

    def test_one_report_at_a_time_and_a_declined_one_can_be_sent_again(self):
        self.accept(self.RK)
        self.claim()
        with self.assertRaises(TourError):
            self.claim()
        s = self.confirm(action="decline")
        self.assertEqual((self.req(s, self.RK)["state"], self.req(s, self.RK)["can_claim"]), ("active", True))
        self.claim()
        self.assertEqual(self.req(self.confirm(), self.RK)["state"], "done")

    def test_deleting_a_user_removes_their_prizes(self):
        self.accept(self.RK)
        self.claim()
        self.confirm()
        db.delete_user("bobby")
        c = db.get_db()
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tour_cash").fetchone()[0], 0)
        finally:
            c.close()


if __name__ == "__main__":
    unittest.main()
