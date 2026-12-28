"""Tests for Lichess battle puzzles. Run: python3 -m unittest discover -s tests"""

import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import battle  # noqa: E402
import db  # noqa: E402
import import_lichess_puzzles as imp  # noqa: E402
import lichess_games  # noqa: E402
import puzzle_filters as pf  # noqa: E402
import lichess_puzzles as lp  # noqa: E402

# Real Lichess rows (FEN is the position BEFORE the opponent's first move).
FORK = ("00008", "r6k/pp2r2p/4Rp1Q/3p4/8/1N1P2R1/PqP2bPP/7K b - - 0 24", "f2g3 e6e7 b2b1 b3c1 b1c1 h6c1", 1853, "crushing hangingPiece long middlegame")
MATE1 = ("m1", "6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", "a7a6 d1d8", 800, "mate mateIn1 backRankMate")


def row(p):
    return {"PuzzleId": p[0], "FEN": p[1], "Moves": p[2], "Rating": str(p[3]), "RatingDeviation": "75",
            "Popularity": "95", "NbPlays": "1000", "Themes": p[4]}


class BuildTest(unittest.TestCase):
    def test_setup_move_is_played_and_solution_is_second_move(self):
        p = lp.build_puzzle(MATE1[1], MATE1[2], MATE1[4])
        self.assertEqual(p["best_move_uci"], "d1d8")
        self.assertEqual(p["turn"], "white")
        self.assertEqual(p["best_move_san"], "Rd8#")
        self.assertEqual(p["fen"].split()[0], "6k1/5ppp/p7/8/8/8/5PPP/3RR1K1")   # setup move a7a6 was played
        self.assertIn("back rank mate", p["tactics"])
        self.assertIn("checkmate", p["tactics"])
        self.assertIn("check", p["tactics"])

    def test_bad_rows_are_rejected(self):
        self.assertIsNone(lp.build_puzzle(MATE1[1], "a7a6", ""))
        self.assertIsNone(lp.build_puzzle(MATE1[1], "a7a6 d1e2", ""))   # illegal solution move
        self.assertIsNone(lp.build_puzzle("not a fen", "e2e4 e7e5", ""))

    def test_other_mates_are_accepted(self):
        p = lp.build_puzzle(MATE1[1], MATE1[2], MATE1[4])
        self.assertEqual(p["acceptable_uci"].split(","), ["e1e8"])

    def test_non_mate_has_no_alternatives(self):
        p = lp.build_puzzle(MATE1[1], "a7a6 d1d7", "")
        self.assertEqual(p["acceptable_uci"], "")


class MultiMoveTest(unittest.TestCase):
    FEN = "6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1"
    LINE = "a7a6 d1d7 g8f8 d7d8"     # setup a6, Rd7, Kf8 (opponent reply), Rd8# (backed by Re1)

    def test_line_and_setup_are_returned(self):
        p = lp.build_puzzle(self.FEN, self.LINE, "")
        self.assertEqual(p["setup_uci"], "a7a6")
        self.assertEqual(p["pre_fen"], self.FEN)
        self.assertEqual(p["line"], ["d1d7", "g8f8", "d7d8"])
        self.assertEqual(p["best_move_uci"], "d1d7")
        self.assertEqual(p["turn"], "white")

    def test_illegal_sequence_is_rejected(self):
        self.assertIsNone(lp.build_puzzle(self.FEN, "a7a6 d1d7 g8f8 d7d9", ""))
        self.assertIsNone(lp.build_puzzle(self.FEN, "a7a6 d1d7 g8f8 d7e8", ""))

    def test_odd_or_long_lines_are_skipped(self):
        self.assertIsNone(lp.build_puzzle(self.FEN, "a7a6 d1d7 g8f8", ""))             # ends on the opponent
        self.assertIsNone(lp.build_puzzle(self.FEN, " ".join(["a7a6"] + ["d1d7"] * 8), ""))


class SelectTest(unittest.TestCase):
    def test_filters_and_spreads_over_rating_bands(self):
        rows = [row(MATE1), row(FORK)]
        weak = dict(row(MATE1), PuzzleId="w", Popularity="10")
        picked = imp.select(rows + [weak], 600, 1000, 10)
        self.assertEqual([p[0] for p in picked], ["m1"])   # FORK is out of range, weak is unpopular

    def test_per_band_cap(self):
        rows = [dict(row(MATE1), PuzzleId=str(i)) for i in range(20)]
        picked = imp.select(rows, 800, 900, 5)
        self.assertEqual(len(picked), 5)

    def test_theme_pass_with_fewer_plays(self):
        eq = dict(row(MATE1), PuzzleId="eq", Themes="equality defensiveMove", NbPlays="60")
        other = dict(row(MATE1), PuzzleId="o", NbPlays="60")
        rare = dict(row(MATE1), PuzzleId="r", Themes="equality", NbPlays="20")
        self.assertEqual(imp.select([eq, other, rare], 600, 1000, 10), [])          # 500 plays by default
        picked = imp.select([eq, other, rare], 600, 1000, 10, min_plays=50, theme="equality")
        self.assertEqual([p[0] for p in picked], ["eq"])     # other lacks the theme, rare has too few plays

    def test_battle_level_reaches_high_rated_puzzles(self):
        self.assertGreaterEqual(lp.MAX_RATING, 2600)


class BattlePuzzleTest(unittest.TestCase):
    def setUp(self):
        self._floor, pf.ELO_FLOOR = pf.ELO_FLOOR, None   # fixtures are low-rated
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        for pid in (19, 16):
            self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                              (self.uid, pid, self.uid))
        for i, r in enumerate((700, 950, 1000, 1050, 1400)):
            self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes) "
                              "VALUES (?, ?, ?, ?, 90, ?)", (f"p{i}", MATE1[1], MATE1[2], r, MATE1[4]))
        import partner
        partner.set_partner(self.conn, self.uid, 19)
        self.conn.commit()

    def tearDown(self):
        pf.ELO_FLOOR = self._floor
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def start(self):
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.conn.commit()
        return st

    def test_no_puzzles_installed_says_so(self):
        self.conn.execute("DELETE FROM lichess_puzzles")
        with self.assertRaises(lp.PuzzleError):
            lp.pick_puzzle(self.conn, self.uid, 1000)

    def test_picks_near_level_and_never_repeats(self):
        seen = set()
        for _ in range(5):
            p = lp.pick_puzzle(self.conn, self.uid, 1000, rng=random.Random(3))
            self.conn.commit()
            seen.add(p["lichess_id"])
        self.assertEqual(len(seen), 5)    # all five served once before any repeat

    def test_solving_hits_but_never_counts_as_a_solve(self):
        self.start()
        p = lp.pick_puzzle(self.conn, self.uid, 1000)
        self.conn.commit()
        res = db.update_puzzle_status(p["id"], "solved_first_try",
                                      {"correct": True, "attempt_no": 1, "think_ms": 12000, "hinted": False})
        self.assertEqual(res["battle"]["last"]["kind"], "crit")        # deep think
        self.assertIsNone(res["caught"])
        self.assertNotIn("partner", res)
        c = db.get_db()
        try:
            self.assertEqual(c.execute("SELECT status FROM puzzles WHERE id = ?", (p["id"],)).fetchone()[0], "battle")
            self.assertEqual(c.execute("SELECT COUNT(*) FROM pokedex_catches WHERE puzzle_id = ?", (p["id"],)).fetchone()[0], 0)
        finally:
            c.close()
        self.assertEqual(db.get_user_stats(self.uid)["total_puzzles"], 0)
        self.assertEqual(db.get_queue_puzzles(self.uid), [])

    def test_bookmarking_or_skipping_a_battle_puzzle_changes_nothing(self):
        self.start()
        p = lp.pick_puzzle(self.conn, self.uid, 1000)
        self.conn.commit()
        res = db.update_puzzle_status(p["id"], "bookmarked")
        self.assertIsNone(res["battle"])
        c = db.get_db()
        try:
            self.assertEqual(c.execute("SELECT status FROM puzzles WHERE id = ?", (p["id"],)).fetchone()[0], "battle")
        finally:
            c.close()

    def test_rating_moves_on_first_tries_only(self):
        self.start()
        import ratings
        self.assertEqual(ratings.summary(self.conn, self.uid)["rating"], 1500)
        p = lp.pick_puzzle(self.conn, self.uid, ratings.target(self.conn, self.uid))
        self.conn.commit()
        self.assertEqual(p["rating"], 1400)            # rating - 100, like ChessTempo
        st = db.update_puzzle_status(p["id"], "solved_first_try", {"correct": True, "attempt_no": 1, "think_ms": 100})["battle"]
        self.assertTrue(st["last"]["rating"]["rated"])
        up = st["player_rating"]["rating"]
        self.assertGreater(up, 1500)
        q = lp.pick_puzzle(self.conn, self.uid, 1000)
        self.conn.commit()
        st = db.record_attempt(q["id"], {"correct": False, "attempt_no": 1, "think_ms": 100})["battle"]
        self.assertLess(st["player_rating"]["rating"], up)
        down = st["player_rating"]["rating"]
        st = db.update_puzzle_status(q["id"], "solved_retry", {"correct": True, "attempt_no": 2, "think_ms": 100})["battle"]
        self.assertNotIn("rating", st["last"])         # only the first try counts
        self.assertEqual(st["player_rating"]["rating"], down)
        h = lp.pick_puzzle(self.conn, self.uid, 1000)
        self.conn.commit()
        st = db.update_puzzle_status(h["id"], "solved_first_try",
                                     {"correct": True, "attempt_no": 1, "think_ms": 100, "hinted": True})["battle"]
        self.assertEqual(st["last"]["rating"], {"rated": False, "reason": "hint"})
        self.assertEqual(st["player_rating"]["rating"], down)

    def test_wrong_move_hurts_the_players_card(self):
        st = self.start()
        p = lp.pick_puzzle(self.conn, self.uid, 1000)
        self.conn.commit()
        out = db.record_attempt(p["id"], {"correct": False, "attempt_no": 1, "think_ms": 100})
        self.assertLess(out["battle"]["me"]["cur_hp"], st["me"]["hp"])

    def test_endpoint_needs_a_battle(self):
        import app as a
        c = a.app.test_client()
        c.post("/login", data={"password": a.APP_PASSWORD})
        self.assertEqual(c.post("/api/db/users/bobby/battle/puzzle").status_code, 400)
        self.start()
        r = c.post("/api/db/users/bobby/battle/puzzle")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["puzzle"]["status"], "battle")
        self.assertEqual(body["puzzle"]["line"], ["d1d8"])
        self.assertEqual(body["puzzle"]["setup_uci"], "a7a6")
        self.assertFalse(body["resumed"])
        first = body["puzzle"]["id"]
        # Coming back gives the same puzzle; "next" can't skip it before it's tried.
        again = c.post("/api/db/users/bobby/battle/puzzle").get_json()
        self.assertEqual((again["puzzle"]["id"], again["resumed"], again["pending"]), (first, True, False))
        skip = c.post("/api/db/users/bobby/battle/puzzle", json={"next": True}).get_json()
        self.assertEqual((skip["puzzle"]["id"], skip["pending"]), (first, True))
        db.record_attempt(first, {"correct": False, "attempt_no": 1, "think_ms": 100})
        back = c.post("/api/db/users/bobby/battle/puzzle").get_json()   # tried but unsolved: still there
        self.assertEqual((back["puzzle"]["id"], back["attempts"]), (first, 1))
        nxt = c.post("/api/db/users/bobby/battle/puzzle", json={"next": True}).get_json()
        self.assertNotEqual(nxt["puzzle"]["id"], first)
        self.assertEqual(c.post("/api/db/users/nobody/battle/puzzle").status_code, 404)

    def test_filter_endpoints(self):
        import app as a
        c = a.app.test_client()
        c.post("/login", data={"password": a.APP_PASSWORD})
        r = c.post("/api/db/users/bobby/battle/filter-count", json={"filters": {"min_elo": 1000}}).get_json()
        self.assertEqual(r["count"], 3)          # 1000, 1050, 1400 (the 700 and 950 puzzles are below)
        self.assertEqual(r["total"], 5)
        bad = c.post("/api/db/users/bobby/battle/filter-count", json={"filters": {"phase": "nope"}})
        self.assertEqual(bad.status_code, 400)
        info = c.get("/api/db/users/bobby/battle").get_json()
        self.assertEqual(info["filter_options"]["default_min_elo"], 1700)
        self.assertEqual(info["weak_spots"], [])
        self.assertEqual(c.get("/api/lichess/game/bad!id").status_code, 400)
        started = c.post("/api/db/users/bobby/battle", json={"pokemon_id": 19, "filters": {"min_elo": 3000}})
        self.assertEqual(started.status_code, 400)



class FilterTest(unittest.TestCase):
    def setUp(self):
        self._floor, pf.ELO_FLOOR = pf.ELO_FLOOR, None   # fixtures are low-rated
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        rows = [  # id, rating, themes, game url, openings
            ("a", 1200, "fork middlegame short", "https://lichess.org/abcd1234/black#31", None),
            ("b", 1500, "fork endgame rookEndgame crushing", "https://lichess.org/efgh5678#40", None),
            ("c", 1600, "pin opening master advantage", "https://lichess.org/ijkl9012/white#12",
             "Sicilian_Defense Sicilian_Defense_Najdorf_Variation"),
            ("d", 2000, "mate mateIn1 endgame pawnEndgame masterVsMaster", None, "French_Defense"),
            ("e", 1450, "skewer middlegame equality superGM", None, "Sicilian_Defense_Dragon"),
        ]
        for i, (pid, rating, themes, url, op) in enumerate(rows):
            self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes, game_url, openings) "
                              "VALUES (?, ?, ?, ?, 90, ?, ?, ?)",
                              (pid, MATE1[1], MATE1[2], rating, themes, url, op))
        self.conn.commit()

    def tearDown(self):
        pf.ELO_FLOOR = self._floor
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def n(self, **f):
        return lp.count_matching(self.conn, self.uid, pf.clean(f))

    def test_each_filter_narrows(self):
        self.assertEqual(self.n(), 5)
        self.assertEqual(self.n(min_elo=1400), 4)
        self.assertEqual(self.n(min_elo=1400, max_elo=1600), 3)
        self.assertEqual(self.n(phase="endgame"), 2)
        self.assertEqual(self.n(endgame="rookEndgame"), 1)
        self.assertEqual(self.n(source="master"), 1)          # exact tag, not masterVsMaster
        self.assertEqual(self.n(source="masterVsMaster"), 1)
        self.assertEqual(self.n(goal="mate"), 1)
        self.assertEqual(self.n(opening="Sicilian_Defense"), 1)   # the Dragon variation has no family tag
        self.assertEqual(self.n(phase="endgame", min_elo=1800), 1)
        self.assertEqual(self.n(phase="opening", goal="crushing"), 0)

    def test_bad_filters_are_rejected(self):
        for bad in ({"phase": "x; DROP TABLE"}, {"min_elo": "abc"}, {"min_elo": 100}, {"min_elo": 1800, "max_elo": 1500},
                    {"opening": "Not_An_Opening"}, {"goal": ["mate"]}):
            with self.assertRaises(pf.FilterError):
                pf.clean(bad)
        self.assertEqual(pf.clean({"min_elo": ""}), {})
        self.assertEqual(pf.clean("junk"), {})

    def test_pick_respects_filters_and_floor(self):
        for _ in range(8):
            p = lp.pick_puzzle(self.conn, self.uid, 1000, filters=pf.clean({"min_elo": 1400, "phase": "endgame"}))
            self.assertIn(p["lichess_id"], ("b", "d"))
            self.assertGreaterEqual(p["rating"], 1400)

    def test_no_match_says_so(self):
        with self.assertRaises(lp.PuzzleError) as cm:
            lp.pick_puzzle(self.conn, self.uid, 1000, filters=pf.clean({"phase": "opening", "goal": "crushing"}))
        self.assertIn("filters", str(cm.exception))

    def test_game_link_and_opening_name(self):
        p = lp.pick_puzzle(self.conn, self.uid, 1600, filters=pf.clean({"opening": "Sicilian_Defense"}))
        self.assertEqual(p["game_id"], "ijkl9012")
        self.assertEqual(p["game_url"], "https://lichess.org/ijkl9012/white#12")
        self.assertEqual(p["game_ply"], 12)
        self.assertEqual(p["opening"], "Sicilian Defense: Najdorf Variation")
        self.assertIsNone(lp.game_link("https://evil.example/abcd1234"))
        self.assertIsNone(lp.game_link("https://lichess.org/abcd1234/black#31\"onmouseover=x"))
        self.assertIsNone(lp.game_link("javascript:alert(1)"))
        # The database writes links as lichess.org/game/<id>/<color>#<ply>; they come out canonical.
        self.assertEqual(lp.game_link("https://lichess.org/game/4MWQCxQ6/black#32")["game_url"],
                         "https://lichess.org/4MWQCxQ6/black#32")

    def test_weak_spots_need_enough_first_tries_and_rank_by_miss_rate(self):
        def attempt(tactic, correct, n=1):
            self.conn.execute("INSERT INTO puzzles (user_id, fen, tactics, status) VALUES (?, 'x', ?, 'battle')",
                              (self.uid, tactic))
            pid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct) "
                              "VALUES (?, ?, ?, 1000, ?)", (self.uid, pid, n, int(correct)))
        for ok in (0, 0, 1, 0):          # fork: 3 of 4 missed
            attempt("fork", ok)
        for ok in (1, 1, 0):             # pin: 1 of 3 missed
            attempt("pin", ok)
        for ok in (0, 0):                # skewer: only 2 tries -> not enough data
            attempt("skewer", ok)
        attempt("fork", 0, n=2)          # second tries are ignored
        attempt("positional", 0)         # tactics with no matching theme are ignored
        self.conn.commit()
        spots = pf.weak_spots(self.conn, self.uid)
        self.assertEqual([s["tactic"] for s in spots], ["fork", "pin"])
        self.assertEqual(spots[0]["miss_rate"], 75)
        # fork + pin themes only
        self.assertEqual(lp.count_matching(self.conn, self.uid, {"weak_spots": True}), 3)

    def test_start_battle_validates_filters(self):
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, 19, ?)", (self.uid, self.uid))
        self.conn.commit()
        import partner
        partner.set_partner(self.conn, self.uid, 19)
        self.conn.commit()
        with self.assertRaises(battle.BattleError):
            battle.start_battle(self.conn, self.uid, filters={"phase": "opening", "goal": "crushing"})
        with self.assertRaises(battle.BattleError):
            battle.start_battle(self.conn, self.uid, filters={"weak_spots": True})   # no history yet
        st = battle.start_battle(self.conn, self.uid, filters={"min_elo": 1400, "phase": "endgame"})
        self.assertEqual(st["filters"], {"min_elo": 1400, "phase": "endgame"})
        self.assertIn("Elo 1400+", st["filters_text"])


class EloFloorTest(unittest.TestCase):
    """Battle filters never go below ELO_FLOOR (1700)."""

    def test_floor_applies(self):
        self.assertEqual(pf.ELO_FLOOR, 1700)
        self.assertEqual(pf.DEFAULT_MIN_ELO, 1700)
        self.assertEqual(pf.clean({}), {"min_elo": 1700})
        self.assertEqual(pf.clean({"min_elo": ""}), {"min_elo": 1700})
        self.assertEqual(pf.clean({"min_elo": 1400}), {"min_elo": 1700})    # old saved filters are lifted
        self.assertEqual(pf.clean({"min_elo": 1750}), {"min_elo": 1750})
        self.assertEqual(pf.clean({"max_elo": 1800}), {"min_elo": 1700, "max_elo": 1800})
        with self.assertRaises(pf.FilterError):
            pf.clean({"max_elo": 1600})


class GameInfoTest(unittest.TestCase):
    DATA = {"id": "8gDESBCS", "rated": True, "speed": "rapid", "createdAt": 1554824083550, "status": "resign",
            "players": {"white": {"user": {"name": "Nedalkanaan", "title": None}, "rating": 1921},
                        "black": {"user": {"name": "DanPo"}, "rating": 2016}},
            "winner": "white", "opening": {"name": "Grünfeld Defense"}}

    class Resp:
        def __init__(self, code, data): self.status_code, self._d = code, data
        def json(self): return self._d

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        self.conn = db.get_db()
        lichess_games.MIN_GAP_SECS = 0

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def test_summary_is_fetched_once_then_cached(self):
        calls = []
        class Http:
            @staticmethod
            def get(url, **kw):
                calls.append(url); return GameInfoTest.Resp(200, GameInfoTest.DATA)
        s = lichess_games.get_summary(self.conn, "8gDESBCS", http=Http)
        self.assertEqual((s["white"]["name"], s["white"]["rating"], s["black"]["name"]), ("Nedalkanaan", 1921, "DanPo"))
        self.assertEqual((s["result"], s["date"], s["opening"], s["speed"]), ("1-0", "2019-04-09", "Grünfeld Defense", "rapid"))
        lichess_games.get_summary(self.conn, "8gDESBCS", http=Http)
        self.assertEqual(len(calls), 1)

    def test_failures_return_none_and_are_not_cached(self):
        class Bad:
            @staticmethod
            def get(url, **kw): return GameInfoTest.Resp(404, {})
        self.assertIsNone(lichess_games.get_summary(self.conn, "8gDESBCS", http=Bad))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lichess_games").fetchone()[0], 0)

    def test_ids_are_validated(self):
        self.assertTrue(lichess_games.valid_id("8gDESBCS"))
        for bad in ("short", "8gDESBCS/../x", "8gDESBC!", "", None):
            self.assertFalse(lichess_games.valid_id(bad))


if __name__ == "__main__":
    unittest.main()
