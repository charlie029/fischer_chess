"""Tests for Pokémon card trading. Run: python3 -m unittest discover -s tests"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import pokedex  # noqa: E402
import trading  # noqa: E402
from trading import TradeError  # noqa: E402

PIKACHU, MEWTWO, EEVEE, MAGIKARP = 25, 150, 133, 129


class AlwaysCatch(__import__("random").Random):
    """random() is always 0.0, so every catch roll succeeds (rarity picks are deterministic too)."""
    def random(self):
        return 0.0


class TradingTest(unittest.TestCase):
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

    # helpers
    def give_card(self, user, pid, puzzle_id=None):
        u = self.uid[user]
        self.conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) "
                          "VALUES (?, ?, ?, ?)", (u, pid, puzzle_id, u))
        self.conn.commit()

    def count(self, user, pid):
        return self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ? AND pokemon_id = ?",
                                 (self.uid[user], pid)).fetchone()[0]

    def status(self, tid):
        return self.conn.execute("SELECT status FROM trades WHERE id = ?", (tid,)).fetchone()[0]

    def propose(self, *args, **kw):
        tid = trading.propose_trade(self.conn, *args, **kw)
        self.conn.commit()
        return tid

    # proposing
    def test_propose_creates_pending_trade(self):
        self.give_card("bobby", PIKACHU)
        self.give_card("lin", MEWTWO)
        tid = self.propose("bobby", "lin", [PIKACHU], [MEWTWO])
        self.assertEqual(self.status(tid), "pending")
        t = trading.list_trades(self.conn, "lin")
        self.assertEqual(len(t["incoming"]), 1)
        self.assertTrue(t["incoming"][0]["ready"])
        self.assertEqual(len(trading.list_trades(self.conn, "bobby")["outgoing"]), 1)

    def test_cannot_trade_with_yourself(self):
        self.give_card("bobby", PIKACHU)
        with self.assertRaises(TradeError):
            self.propose("bobby", "bobby", [PIKACHU], [])

    def test_cannot_offer_card_you_do_not_own(self):
        with self.assertRaises(TradeError):
            self.propose("bobby", "lin", [PIKACHU], [])

    def test_cannot_ask_for_card_they_do_not_own(self):
        self.give_card("bobby", PIKACHU)
        with self.assertRaises(TradeError):
            self.propose("bobby", "lin", [PIKACHU], [MEWTWO])

    def test_duplicates_must_be_owned_twice(self):
        self.give_card("bobby", PIKACHU)
        with self.assertRaises(TradeError):
            self.propose("bobby", "lin", [PIKACHU, PIKACHU], [])

    def test_must_offer_something_and_respect_limit(self):
        self.give_card("lin", MEWTWO)
        with self.assertRaises(TradeError):
            self.propose("bobby", "lin", [], [MEWTWO])
        for _ in range(4):
            self.give_card("bobby", MAGIKARP)
        with self.assertRaises(TradeError):
            self.propose("bobby", "lin", [MAGIKARP] * 4, [])

    def test_rejects_bad_pokemon_ids(self):
        for bad in ([0], [152], ["25"], [True], "25"):
            with self.assertRaises(TradeError):
                self.propose("bobby", "lin", bad, [])

    # accepting
    def test_accept_swaps_cards(self):
        self.give_card("bobby", PIKACHU)
        self.give_card("lin", MEWTWO)
        tid = self.propose("bobby", "lin", [PIKACHU], [MEWTWO])
        self.assertEqual(trading.accept_trade(self.conn, tid, "lin"), {"status": "accepted"})
        self.assertEqual((self.count("bobby", MEWTWO), self.count("bobby", PIKACHU)), (1, 0))
        self.assertEqual((self.count("lin", PIKACHU), self.count("lin", MEWTWO)), (1, 0))
        self.assertEqual(self.status(tid), "accepted")
        moved = self.conn.execute("SELECT COUNT(*) FROM trade_items WHERE trade_id = ? AND catch_id IS NOT NULL",
                                  (tid,)).fetchone()[0]
        self.assertEqual(moved, 2)

    def test_gift_moves_one_way(self):
        self.give_card("lin", EEVEE)
        tid = self.propose("lin", "bobby", [EEVEE], [], note="for you!")
        trading.accept_trade(self.conn, tid, "bobby")
        self.assertEqual((self.count("bobby", EEVEE), self.count("lin", EEVEE)), (1, 0))

    def test_giving_a_duplicate_keeps_first_catch(self):
        self.give_card("bobby", PIKACHU, puzzle_id=1)
        self.give_card("bobby", PIKACHU, puzzle_id=2)
        self.conn.execute("UPDATE pokedex_catches SET caught_at = '2026-01-01' WHERE puzzle_id = 1")
        self.conn.commit()
        tid = self.propose("bobby", "lin", [PIKACHU], [])
        trading.accept_trade(self.conn, tid, "lin")
        kept = self.conn.execute("SELECT puzzle_id FROM pokedex_catches WHERE user_id = ?",
                                 (self.uid["bobby"],)).fetchone()[0]
        self.assertEqual(kept, 1)

    def test_only_responder_can_accept_or_decline(self):
        self.give_card("bobby", PIKACHU)
        tid = self.propose("bobby", "lin", [PIKACHU], [])
        with self.assertRaises(TradeError):
            trading.accept_trade(self.conn, tid, "bobby")
        with self.assertRaises(TradeError):
            trading.decline_trade(self.conn, tid, "bobby")
        self.assertEqual(self.count("bobby", PIKACHU), 1)

    def test_accept_expires_if_ownership_changed(self):
        db.create_user("ak47")
        self.uid = {r[1]: r[0] for r in self.conn.execute("SELECT id, username FROM users")}
        self.give_card("bobby", PIKACHU)
        t1 = self.propose("bobby", "lin", [PIKACHU], [])
        t2 = self.propose("bobby", "ak47", [PIKACHU], [])
        trading.accept_trade(self.conn, t2, "ak47")
        self.assertFalse(trading.list_trades(self.conn, "lin")["incoming"][0]["ready"])
        result = trading.accept_trade(self.conn, t1, "lin")
        self.assertEqual(result["status"], "expired")
        self.assertEqual(self.status(t1), "expired")
        self.assertEqual((self.count("lin", PIKACHU), self.count("ak47", PIKACHU)), (0, 1))

    def test_closed_trade_cannot_be_reused(self):
        self.give_card("bobby", PIKACHU)
        tid = self.propose("bobby", "lin", [PIKACHU], [])
        trading.accept_trade(self.conn, tid, "lin")
        with self.assertRaises(TradeError):
            trading.accept_trade(self.conn, tid, "lin")

    def test_decline_and_cancel_change_nothing(self):
        self.give_card("bobby", PIKACHU)
        t1 = self.propose("bobby", "lin", [PIKACHU], [])
        trading.decline_trade(self.conn, t1, "lin")
        t2 = self.propose("bobby", "lin", [PIKACHU], [])
        with self.assertRaises(TradeError):
            trading.cancel_trade(self.conn, t2, "lin")  # only the proposer can cancel
        trading.cancel_trade(self.conn, t2, "bobby")
        self.conn.commit()
        self.assertEqual((self.status(t1), self.status(t2)), ("declined", "cancelled"))
        self.assertEqual(self.count("bobby", PIKACHU), 1)
        self.assertEqual(len(trading.list_trades(self.conn, "bobby")["history"]), 2)

    # interaction with catching
    def test_trading_away_does_not_allow_recatching_same_puzzle(self):
        self.conn.execute("INSERT INTO games (user_id, pgn) VALUES (?, '')", (self.uid["bobby"],))
        gid = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.conn.execute("INSERT INTO puzzles (user_id, game_id, fen, tactics) "
                          "VALUES (?, ?, 'x', 'fork')", (self.uid["bobby"], gid))
        pz = self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        first = pokedex.catch_for_puzzle(self.conn, self.uid["bobby"], pz, True, rng=AlwaysCatch(1))
        self.conn.commit()
        self.assertIsNotNone(first)
        tid = self.propose("bobby", "lin", [first["id"]], [])
        trading.accept_trade(self.conn, tid, "lin")
        self.assertIsNone(pokedex.catch_for_puzzle(self.conn, self.uid["bobby"], pz, True, rng=AlwaysCatch(1)))

    def test_pokedex_reflects_trade(self):
        self.give_card("lin", MEWTWO)
        tid = self.propose("lin", "bobby", [MEWTWO], [])
        trading.accept_trade(self.conn, tid, "bobby")
        self.assertEqual(pokedex.get_pokedex(self.conn, self.uid["bobby"])["unique"], 1)
        self.assertEqual(pokedex.get_pokedex(self.conn, self.uid["lin"])["unique"], 0)

    def test_delete_user_removes_their_trades(self):
        self.give_card("bobby", PIKACHU)
        self.propose("bobby", "lin", [PIKACHU], [])
        self.conn.close()
        db.delete_user("bobby")
        self.conn = db.get_db()
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM trade_items").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
