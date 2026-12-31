"""v2.0: team slots, daily treasure and team battles."""
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import battle  # noqa: E402
import combos  # noqa: E402
import db  # noqa: E402
import partner  # noqa: E402
import puzzle_filters as pf  # noqa: E402
import team  # noqa: E402
import treasure  # noqa: E402

MATE1 = ("m1", "6k1/p4ppp/8/8/8/8/5PPP/3RR1K1 b - - 0 1", "a7a6 d1d8", 800, "mate mateIn1 backRankMate")
CHARMANDER, SQUIRTLE, BULBASAUR, PIKACHU = 4, 7, 1, 25
NOON = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)          # noon in Seattle
YESTERDAY = NOON - timedelta(days=1)


def at(t):
    return t.strftime("%Y-%m-%d %H:%M:%S")


class Base(unittest.TestCase):
    def setUp(self):
        self._floor, pf.ELO_FLOOR = pf.ELO_FLOOR, None
        self._dir = tempfile.TemporaryDirectory()
        self._old = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "t.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        for pid in (CHARMANDER, SQUIRTLE, BULBASAUR, PIKACHU):
            self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                              (self.uid, pid, self.uid))
        partner.set_partner(self.conn, self.uid, CHARMANDER)
        self.conn.commit()

    def tearDown(self):
        pf.ELO_FLOOR = self._floor
        self.conn.close()
        db.DB_PATH = self._old
        self._dir.cleanup()

    def puzzle(self, battle_puzzle=False, status="active"):
        self.conn.execute(
            "INSERT INTO puzzles (user_id, fen, best_move_uci, best_move_san, reason, drop_cp, move_number, turn, status, lichess_id) "
            "VALUES (?, ?, 'g1h1', 'Kh1', 'x', 300, 20, 'white', ?, ?)",
            (self.uid, MATE1[1], "battle" if battle_puzzle else status, "lp" if battle_puzzle else None))
        return self.conn.execute("SELECT MAX(id) FROM puzzles").fetchone()[0]

    def solve(self, pid, when):
        self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct, created_at) "
                          "VALUES (?, ?, 1, 1000, 1, ?)", (self.uid, pid, at(when)))
        self.conn.execute("UPDATE puzzles SET status = 'solved_first_try' WHERE id = ? AND lichess_id IS NULL", (pid,))

    def state(self, now=NOON):
        s = treasure.state(self.conn, self.uid, now)
        self.conn.commit()
        return s

    def req(self, s, platform):
        return next(r for r in s["requests"] if r["platform"] == platform)

    def pokemon_rows(self):
        return self.conn.execute("SELECT COUNT(*) FROM pokedex_catches").fetchone()[0]


class TeamTest(Base):
    def test_existing_partner_is_kept_and_two_slots_are_open(self):          # A1
        s = team.state(self.conn, self.uid)
        self.assertEqual([x["slot"] for x in s["slots"]], ["fischer", "chesscom", "chesstempo"])
        self.assertEqual(s["slots"][0]["pokemon"]["pokemon_id"], CHARMANDER)
        self.assertIsNone(s["slots"][1]["pokemon"])
        self.assertEqual(s["slots"][2]["prompt"], "Choose a teammate")
        self.assertEqual(len({x["icon"] for x in s["slots"]}), 3)

    def test_assign_swap_and_one_slot_per_pokemon(self):
        team.assign(self.conn, self.uid, "chesscom", SQUIRTLE)
        team.assign(self.conn, self.uid, "chesstempo", PIKACHU)
        team.assign(self.conn, self.uid, "chesscom", PIKACHU)               # swaps with ChessTempo
        self.assertEqual(team.slot_ids(self.conn, self.uid),
                         {"fischer": CHARMANDER, "chesscom": PIKACHU, "chesstempo": SQUIRTLE})
        team.assign(self.conn, self.uid, "fischer", PIKACHU)                # swaps with the partner
        self.assertEqual(team.slot_ids(self.conn, self.uid)["chesscom"], CHARMANDER)

    def test_swap_moves_no_xp(self):
        self.conn.execute("INSERT INTO partner_xp (user_id, pokemon_id, xp) VALUES (?, ?, 50)", (self.uid, CHARMANDER))
        team.assign(self.conn, self.uid, "chesscom", SQUIRTLE)
        team.assign(self.conn, self.uid, "chesscom", CHARMANDER)          # swaps with the Fischer slot
        self.assertEqual(partner.describe(self.conn, self.uid, CHARMANDER)["xp"], 50)
        self.assertEqual(partner.describe(self.conn, self.uid, SQUIRTLE)["xp"], 0)

    def test_the_fischer_partner_cannot_be_moved_into_an_empty_slot(self):
        with self.assertRaises(team.TeamError):
            team.assign(self.conn, self.uid, "chesscom", CHARMANDER)
        self.assertEqual(team.slot_ids(self.conn, self.uid)["fischer"], CHARMANDER)

    def test_not_owned_and_during_battle(self):
        with self.assertRaises(team.TeamError):
            team.assign(self.conn, self.uid, "chesscom", 150)
        self.conn.execute("INSERT INTO battles (user_id, pokemon_id, state, status) VALUES (?, ?, '{}', 'active')",
                          (self.uid, CHARMANDER))
        with self.assertRaises(team.TeamError):
            team.assign(self.conn, self.uid, "chesscom", SQUIRTLE)

    def test_trade_away_leaves_the_slot_empty(self):
        team.assign(self.conn, self.uid, "chesstempo", SQUIRTLE)
        self.conn.execute("DELETE FROM pokedex_catches WHERE pokemon_id = ?", (SQUIRTLE,))
        self.assertIsNone(team.slot_ids(self.conn, self.uid)["chesstempo"])

    def test_feeding_a_teammate_only_grows_that_pokemon(self):               # A2
        team.assign(self.conn, self.uid, "chesscom", SQUIRTLE)
        partner.grant_food(self.conn, self.uid, None, "fork", "small")
        food = partner.bag(self.conn, self.uid)
        self.state()
        keys_before = treasure.key_count(self.conn, self.uid, treasure.today(NOON))
        res = partner.feed(self.conn, self.uid, food[0]["id"], SQUIRTLE)
        self.assertEqual(res["gain"], 6)
        self.assertEqual(partner.describe(self.conn, self.uid, SQUIRTLE)["xp"], 6)
        self.assertEqual(partner.describe(self.conn, self.uid, CHARMANDER)["xp"], 0)
        self.assertEqual(partner.bag(self.conn, self.uid), [])
        self.assertEqual(treasure.key_count(self.conn, self.uid, treasure.today(NOON)), keys_before)

    def test_only_teammates_can_eat(self):
        partner.grant_food(self.conn, self.uid, None, "fork", "small")
        with self.assertRaises(partner.PartnerError):
            partner.feed(self.conn, self.uid, partner.bag(self.conn, self.uid)[0]["id"], BULBASAUR)

    def test_default_feed_still_goes_to_the_partner(self):
        partner.grant_food(self.conn, self.uid, None, "fork", "medium")
        partner.feed(self.conn, self.uid, partner.bag(self.conn, self.uid)[0]["id"])
        self.assertEqual(partner.describe(self.conn, self.uid, CHARMANDER)["xp"], 12)


class TreasureTest(Base):
    def test_zero_keys_shows_three_requests_and_a_preview(self):
        s = self.state()
        self.assertEqual((s["keys"], s["chest"]["state"]), (0, "none"))
        self.assertEqual([r["platform"] for r in s["requests"]], ["fischer", "chesscom", "chesstempo"])
        self.assertIn(s["chest"]["preview"], treasure.CATEGORY_NAMES.values())
        self.assertEqual(s["location"]["key"], "seattle")

    def test_fischer_key_needs_three_distinct_puzzles_and_a_replay_counts_once(self):
        ps = [self.puzzle() for _ in range(4)]
        self.solve(ps[0], NOON)
        self.solve(ps[0], NOON + timedelta(minutes=5))
        self.solve(ps[1], NOON)
        s = self.state()
        self.assertEqual((self.req(s, "fischer")["have"], s["keys"]), (2, 0))
        self.solve(ps[2], NOON)
        s = self.state()
        self.assertEqual((self.req(s, "fischer")["status"], s["keys"]), ("confirmed", 1))

    def test_other_days_do_not_count(self):
        for p in [self.puzzle() for _ in range(4)][:3]:
            self.solve(p, YESTERDAY)
        self.assertEqual(self.state()["keys"], 0)

    def test_battle_puzzles_fill_in_when_no_personal_puzzles_are_left(self):    # A4
        self.solve(self.puzzle(status="solved_first_try"), NOON)
        for _ in range(3):
            self.solve(self.puzzle(battle_puzzle=True), NOON)
        r = self.req(self.state(), "fischer")
        self.assertTrue(r["fallback"])
        self.assertEqual((r["have"], r["status"]), (3, "confirmed"))

    def test_battle_puzzles_do_not_fill_in_while_personal_puzzles_remain(self):
        for _ in range(5):
            self.puzzle()
        for _ in range(3):
            self.solve(self.puzzle(battle_puzzle=True), NOON)
        self.assertEqual(self.req(self.state(), "fischer")["have"], 0)

    def test_chesstempo_any_two_of_three_and_a_lost_game_count(self):           # A3
        treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics", "endgames"]}, NOON)
        s = self.state()
        self.assertEqual(self.req(s, "chesstempo")["status"], "waiting")
        self.assertEqual(s["keys"], 0)
        treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/123456"}, NOON)
        treasure.approve_claims(self.conn, self.uid, [p["id"] for p in treasure.pending_claims(self.conn, self.uid)], NOON)
        s = self.state()
        self.assertEqual(s["keys"], 2)
        self.assertEqual({r["platform"] for r in s["requests"] if r["confirmed"]}, {"chesscom", "chesstempo"})
        self.assertEqual(s["chest"]["state"], "locked")

    def test_one_category_is_not_enough_and_a_returned_report_can_be_fixed(self):
        cid = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics"]}, NOON)
        treasure.approve_claims(self.conn, self.uid, [cid], NOON)
        self.assertEqual(self.state()["keys"], 0)
        cid = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["openings"]}, NOON)
        treasure.return_claim(self.conn, self.uid, cid, "Check the number", NOON)
        r = self.req(self.state(), "chesstempo")
        self.assertEqual((r["status"], r["note"]), ("needs_review", "Check the number"))
        cid = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["endgames"]}, NOON)
        treasure.approve_claims(self.conn, self.uid, [cid], NOON)
        self.assertEqual(self.req(self.state(), "chesstempo")["status"], "confirmed")

    def test_rapid_game_from_an_import_counts_and_a_blitz_game_does_not(self):
        pgn = ('[Event "Live Chess"]\n[UTCDate "2026.12.21"]\n[UTCTime "19:00:00"]\n[TimeControl "{}"]\n'
               '[Result "0-1"]\n\n1. e4 e5 0-1')
        self.conn.execute("INSERT INTO games (user_id, pgn, chess_com_id) VALUES (?, ?, 'u0')", (self.uid, pgn.format("180")))
        self.assertEqual(self.req(self.state(), "chesscom")["status"], "in_progress")
        self.conn.execute("INSERT INTO games (user_id, pgn, chess_com_id) VALUES (?, ?, 'u1')", (self.uid, pgn.format("600")))
        self.assertEqual(self.req(self.state(), "chesscom")["status"], "confirmed")
        self.assertTrue(treasure.qualifies(pgn.format("900+10")))
        self.assertFalse(treasure.qualifies(pgn.format("1/86400")))
        self.assertFalse(treasure.qualifies(pgn.format("600").replace('"0-1"', '"*"')))

    def test_late_approval_unlocks_yesterdays_chest_only(self):                  # A5
        for p in [self.puzzle() for _ in range(3)]:
            self.solve(p, YESTERDAY)
        cid = treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/1"}, YESTERDAY)
        cid2 = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics", "openings"]}, YESTERDAY)
        self.conn.commit()
        s = self.state(YESTERDAY)
        self.assertEqual((s["keys"], s["chest"]["state"]), (1, "none"))
        treasure.approve_claims(self.conn, self.uid, [cid], NOON)
        self.assertEqual(treasure.key_count(self.conn, self.uid, "2026-12-20"), 2)
        treasure.approve_claims(self.conn, self.uid, [cid2], NOON)             # approved today, for yesterday
        s = self.state(NOON)
        self.assertEqual(s["keys"], 0)                                           # today untouched
        self.assertEqual([r["day"] for r in s["ready"]], ["2026-12-20"])         # "Ready to open"
        treasure.approve_claims(self.conn, self.uid, [cid2], NOON)               # a second approval changes nothing
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM treasure_chests").fetchone()[0], 1)

    def finish_day(self, now=NOON):
        for p in [self.puzzle() for _ in range(3)]:
            self.solve(p, now)
        c1 = treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/9"}, now)
        c2 = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics", "endgames"]}, now)
        treasure.approve_claims(self.conn, self.uid, [c1, c2], now)
        self.conn.commit()

    def test_chest_opens_once_gives_one_cosmetic_and_never_a_pokemon(self):      # A6
        before = self.pokemon_rows()
        self.finish_day()
        s = self.state()
        self.assertEqual((s["keys"], s["chest"]["state"]), (3, "unlocked"))
        a = treasure.open_chest(self.conn, self.uid, s["day"], NOON)
        b = treasure.open_chest(self.conn, self.uid, s["day"], NOON)
        self.conn.commit()
        self.assertFalse(a["again"])
        self.assertTrue(b["again"])
        self.assertEqual(a["reward"], b["reward"])
        self.assertIn(a["reward"]["kind"], treasure.CATEGORIES)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM treasure_items").fetchone()[0], 1)
        self.assertEqual(self.pokemon_rows(), before)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM daily_eggs").fetchone()[0], 0)
        treasure.set_location(self.conn, self.uid, "tal")                         # a new city: still one chest
        self.assertEqual(self.state()["chest"]["state"], "opened")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM treasure_chests").fetchone()[0], 1)

    def test_chest_cannot_open_before_three_keys(self):
        with self.assertRaises(treasure.TreasureError):
            treasure.open_chest(self.conn, self.uid, treasure.today(NOON), NOON)

    def test_the_last_report_names_the_chests_city(self):
        for p in [self.puzzle() for _ in range(3)]:
            self.solve(p, NOON)
        self.state()
        treasure.set_location(self.conn, self.uid, "tal")
        c1 = treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/7"}, NOON)
        treasure.set_location(self.conn, self.uid, "capablanca")
        c2 = treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics", "endgames"]}, NOON)
        treasure.set_location(self.conn, self.uid, "tal")
        treasure.approve_claims(self.conn, self.uid, [c1], NOON)
        treasure.approve_claims(self.conn, self.uid, [c2], NOON)
        self.assertEqual(self.state()["chest"]["city"], "Havana")

    def test_a_full_set_goes_to_the_journal(self):
        for c in treasure.catalog():
            self.conn.execute("INSERT INTO treasure_items (user_id, key, kind, name, earned_at, day, location) "
                              "VALUES (?, ?, ?, ?, 'x', 'd', 'seattle')", (self.uid, c["key"], c["kind"], c["name"]))
        self.finish_day()
        out = treasure.open_chest(self.conn, self.uid, treasure.today(NOON), NOON)
        self.conn.commit()
        self.assertIsNone(out["reward"])
        self.assertEqual(self.state()["journal"][0]["city"], "Seattle")

    def test_equip_never_consumes_and_needs_ownership(self):
        with self.assertRaises(treasure.TreasureError):
            treasure.equip(self.conn, self.uid, "aura:ember")
        self.conn.execute("INSERT INTO treasure_items (user_id, key, kind, name, earned_at, day, location) "
                          "VALUES (?, 'aura:ember', 'aura', 'Ember glow', 'x', 'd', 'seattle')", (self.uid,))
        treasure.equip(self.conn, self.uid, "aura:ember")
        self.assertEqual(treasure.wearing(self.conn, self.uid)["aura"]["key"], "aura:ember")
        treasure.unequip(self.conn, self.uid, "aura")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM treasure_items").fetchone()[0], 1)

    def test_every_attack_trail_says_what_it_does(self):
        trails = [c for c in treasure.catalog() if c["kind"] == "trail"]
        self.assertEqual(len(trails), 5)
        for t in trails:
            self.assertIn("battles", t.get("desc", ""), t["key"])
        self.conn.execute("INSERT INTO treasure_items (user_id, key, kind, name, earned_at, day, location) "
                          "VALUES (?, 'trail:bubbles', 'trail', 'Bubble trail', 'x', 'd', 'seattle')", (self.uid,))
        treasure.equip(self.conn, self.uid, "trail:bubbles")
        self.assertIn("bubbles", treasure.wearing(self.conn, self.uid)["trail"]["desc"])
        self.assertIn("bubbles", self.state()["items"][0]["desc"])

    def test_a_chest_opened_before_descriptions_still_shows_one(self):
        self.finish_day()
        day = treasure.today(NOON)
        self.conn.execute("UPDATE treasure_chests SET opened_at = 'x', reward = ? WHERE user_id = ? AND day = ?",
                          ('{"key": "trail:bubbles", "kind": "trail", "name": "Bubble trail"}', self.uid, day))
        self.assertIn("bubbles", self.state()["chest"]["reward"]["desc"])
        self.assertIn("bubbles", treasure.open_chest(self.conn, self.uid, day, NOON)["reward"]["desc"])

    def test_new_player_with_one_partner_can_finish(self):                      # A7
        self.assertEqual(sum(1 for v in team.slot_ids(self.conn, self.uid).values() if v), 1)
        self.finish_day()
        self.assertEqual(self.state()["chest"]["state"], "unlocked")

    def test_parent_targets_apply_from_the_next_day(self):
        treasure.set_config(self.conn, self.uid, {"fischer_n": 5, "cats": ["tactics"]}, NOON)
        self.conn.commit()
        self.assertEqual(self.req(self.state(), "fischer")["need"], 3)           # today stays as it was
        s2 = self.state(NOON + timedelta(days=1))
        self.assertEqual(self.req(s2, "fischer")["need"], 5)
        self.assertEqual(self.req(s2, "chesstempo")["need"], 1)                   # one category left: require it

    def test_config_is_validated(self):
        for bad in ({"fischer_n": 0}, {"tactics_n": "5"}, {"cats": []}, {"cats": ["blitz"]}):
            with self.assertRaises(treasure.TreasureError):
                treasure.set_config(self.conn, self.uid, bad, NOON)

    def test_parent_replacement_needs_distinct_extra_work(self):
        s = self.state()
        treasure.substitute(self.conn, self.uid, s["day"], "chesscom", NOON)
        self.conn.commit()
        ps = [self.puzzle() for _ in range(6)]
        for p in ps[:5]:
            self.solve(p, NOON)
        s = self.state()
        self.assertEqual({r["platform"] for r in s["requests"] if r["confirmed"]}, {"fischer"})
        self.assertIn("replaced", self.req(s, "chesscom")["replacement"])
        self.solve(ps[5], NOON)
        s = self.state()
        self.assertEqual({r["platform"] for r in s["requests"] if r["confirmed"]}, {"fischer", "chesscom"})

    def test_bad_reports_are_refused(self):
        for platform, payload in (("chesstempo", {"categories": []}), ("chesstempo", {"categories": ["blitz"]}),
                                  ("fischer", {})):
            with self.assertRaises(treasure.TreasureError):
                treasure.submit_claim(self.conn, self.uid, platform, payload, NOON)

    def test_a_chesscom_report_needs_no_link(self):
        cid = treasure.submit_claim(self.conn, self.uid, "chesscom", {}, NOON)
        self.assertEqual(treasure.pending_claims(self.conn, self.uid)[0]["payload"], {"played": True})
        self.assertEqual(self.req(self.state(), "chesscom")["status"], "waiting")
        treasure.approve_claims(self.conn, self.uid, [cid], NOON)
        self.assertEqual(self.req(self.state(), "chesscom")["status"], "confirmed")

    def test_resubmitting_does_not_add_a_claim(self):
        treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/5"}, NOON)
        treasure.submit_claim(self.conn, self.uid, "chesscom", {"game_url": "https://www.chess.com/game/live/6"}, NOON)
        self.assertEqual(len(treasure.pending_claims(self.conn, self.uid)), 1)


class TeamBattleTest(Base):
    def setUp(self):
        super().setUp()
        self.conn.execute("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes) VALUES ('p0', ?, ?, 900, 90, ?)",
                          (MATE1[1], MATE1[2], MATE1[4]))
        team.assign(self.conn, self.uid, "chesscom", SQUIRTLE)
        team.assign(self.conn, self.uid, "chesstempo", BULBASAUR)
        self.conn.commit()

    def start(self):
        st = battle.start_battle(self.conn, self.uid, rng=random.Random(1))
        self.conn.commit()
        return st

    def hit(self, ok=True):
        """One battle puzzle: log an attempt, then apply it (as the server does)."""
        p = battle.lichess_puzzles.pick_puzzle(self.conn, self.uid, 900)
        st = battle.active_battle(self.conn, self.uid)
        st["current"] = p["id"]
        battle._save(self.conn, st["id"], st, "active")
        self.conn.execute("INSERT INTO puzzle_attempts (user_id, puzzle_id, attempt_no, think_ms, correct) VALUES (?, ?, 1, 1, ?)",
                          (self.uid, p["id"], int(ok)))
        out = battle.on_attempt(self.conn, p["id"], {"correct": ok, "attempt_no": 1}, False, rng=random.Random(2))
        self.conn.commit()
        return out

    def test_three_teammates_one_hp_pool_one_damage_event(self):           # B1
        st = self.start()
        self.assertEqual([m["slot"] for m in st["team"]], ["fischer", "chesscom", "chesstempo"])
        self.assertEqual(st["me"]["id"], CHARMANDER)
        self.assertEqual(st["power"], 0)
        hp = st["foe"]["cur_hp"]
        out = self.hit()
        self.assertEqual(out["foe"]["cur_hp"], hp - out["last"]["damage"])
        self.assertEqual(out["me"]["cur_hp"], out["me"]["hp"])

    def test_three_solves_fill_the_meter_and_the_next_solve_is_a_team_attack(self):    # B2
        self.start()
        for n in (1, 2, 3):
            out = self.hit()
            self.assertEqual((out["power"], "combo" in out["last"]), (n, False))
        self.assertTrue(out["team_ready"])
        self.assertEqual(out["next_attack"]["name"], combos.describe([CHARMANDER, SQUIRTLE, BULBASAUR])["name"])
        out = self.hit()
        self.assertEqual(out["last"]["combo"]["kind"], "trio")
        self.assertEqual(out["last"]["combo"]["members"], [0, 1, 2])
        self.assertEqual((out["power"], out["team_ready"]), (0, False))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM combodex").fetchone()[0], 1)

    def test_a_miss_keeps_the_meter_and_a_full_meter_waits(self):             # B3
        self.start()
        for _ in range(3):
            self.hit()
        out = self.hit(ok=False)
        self.assertEqual((out["power"], out["team_ready"], "combo" in out["last"]), (3, True, False))
        out = battle.active_battle(self.conn, self.uid)
        self.assertEqual(out["power"], 3)                                    # a refresh keeps it
        out = self.hit()
        self.assertIn("combo", out["last"])

    def test_the_same_lineup_is_one_discovery_however_often_it_fires(self):
        self.start()
        for _ in range(4):
            out = self.hit()
            if out["status"] != "active":
                break
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM combodex").fetchone()[0], 1)

    def test_reversed_pair_is_the_same_effect(self):
        self.assertEqual(combos.describe([SQUIRTLE, CHARMANDER])["key"], combos.describe([CHARMANDER, SQUIRTLE])["key"])

    def test_power_is_capped_and_cleared_at_the_end(self):
        self.start()
        out = None
        for _ in range(8):
            out = self.hit()
            self.assertLessEqual(out["power"], 3)
            if out["status"] != "active":
                break
        if out["status"] != "active":
            self.assertEqual(out["power"], 0)

    def test_two_teammates_make_a_pair_attack_and_one_has_no_meter(self):    # TEAM-3
        self.conn.execute("DELETE FROM team_slots WHERE slot = 'chesstempo'")
        st = self.start()
        self.assertEqual(len(st["team"]), 2)
        for _ in range(3):
            self.hit()
        out = self.hit()
        self.assertEqual((out["last"]["combo"]["kind"], out["last"]["combo"]["members"]), ("pair", [0, 1]))
        battle.give_up(self.conn, self.uid)
        self.conn.execute("DELETE FROM team_slots")
        self.conn.commit()
        st = self.start()
        self.assertFalse(st["has_meter"])
        for _ in range(5):
            out = self.hit()
            if out["status"] != "active":
                break
            self.assertEqual((out["power"], "combo" in out["last"]), (0, False))

    def test_every_legal_pairing_and_trio_has_an_effect(self):
        types = "gfwbnpedcrhikx"
        for a in types:
            for b in types:
                self.assertTrue(combos.effect_name([a, b]))
                for c in types:
                    self.assertTrue(combos.effect_name([a, b, c]))
        self.assertEqual(combos.effect_name(["f", "f", "f"]), "Supernova")
        self.assertEqual(combos.effect_name(["g", "f", "w"]), "Royal Storm")
        self.assertEqual(combos.effect_name(["e", "w"]), "Thunderstorm")
        self.assertEqual(combos.effect_name(["f", "f", "w"]), "Team Strike")

    def test_a_battle_without_a_fischer_partner_uses_the_first_filled_slot(self):
        self.conn.execute("DELETE FROM partner_active")
        st = self.start()
        self.assertEqual(st["team"][0]["slot"], "chesscom")
        self.assertEqual(st["me"]["id"], SQUIRTLE)

    def test_damage_is_unchanged_by_a_team_attack(self):
        self.start()
        hits = [self.hit() for _ in range(4)]
        self.assertIn("combo", hits[3]["last"])
        self.assertEqual({h["last"]["damage"] for h in hits}, {hits[0]["last"]["damage"]})


if __name__ == "__main__":
    unittest.main()
