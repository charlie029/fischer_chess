"""Tests for ChessTempo long-think claims. Run: python3 -m unittest discover -s tests"""

import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import chesstempo  # noqa: E402
from chesstempo import ClaimError  # noqa: E402


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username = 'bobby'").fetchone()[0]

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def test_time_window(self):
        with self.assertRaises(ClaimError):
            chesstempo.submit_claim(self.conn, self.uid, "16750", 9 * 60 + 59)
        with self.assertRaises(ClaimError):
            chesstempo.submit_claim(self.conn, self.uid, "16750", 30 * 60 + 1)
        self.assertTrue(chesstempo.submit_claim(self.conn, self.uid, "16750", 10 * 60))

    def test_problem_id_validation(self):
        for bad in ("", "abc", "12 34", "1" * 13, None):
            with self.assertRaises(ClaimError):
                chesstempo.submit_claim(self.conn, self.uid, bad, 700)
        self.assertTrue(chesstempo.submit_claim(self.conn, self.uid, "#235266926", 694))

    def test_no_double_claim(self):
        chesstempo.submit_claim(self.conn, self.uid, "55905782", 605)
        with self.assertRaises(ClaimError):
            chesstempo.submit_claim(self.conn, self.uid, "55905782", 605)

    def test_approve_hatches_once_and_awards_badge(self):
        from badges import check_badges
        cid = chesstempo.submit_claim(self.conn, self.uid, "235266926", 694)
        caught = chesstempo.approve_claim(self.conn, cid, self.uid, rng=random.Random(1))
        self.conn.commit()
        self.assertIn(caught["rarity"], ("common", "uncommon", "rare", "legendary"))
        n = self.conn.execute("SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ?", (self.uid,)).fetchone()[0]
        self.assertEqual(n, 1)
        with self.assertRaises(ClaimError):
            chesstempo.approve_claim(self.conn, cid, self.uid)
        earned = {(b["type"], b["tier"]) for b in check_badges(self.conn, self.uid)}
        self.assertIn(("marathon", 1), earned)
        claim = chesstempo.list_claims(self.conn, self.uid)[0]
        self.assertEqual(claim["status"], "approved")
        self.assertEqual(claim["pokemon"]["id"], caught["id"])

    def test_decline_then_reclaim(self):
        cid = chesstempo.submit_claim(self.conn, self.uid, "16750", 650)
        chesstempo.decline_claim(self.conn, cid, self.uid)
        self.assertEqual(chesstempo.approved_count(self.conn, self.uid), 0)
        self.assertEqual(chesstempo.submit_claim(self.conn, self.uid, "16750", 700), cid)
        self.assertEqual(chesstempo.list_claims(self.conn, self.uid)[0]["status"], "pending")

    def test_other_users_claim_not_resolvable(self):
        db.create_user("sis")
        other = self.conn.execute("SELECT id FROM users WHERE username = 'sis'").fetchone()[0]
        cid = chesstempo.submit_claim(self.conn, self.uid, "16750", 650)
        with self.assertRaises(ClaimError):
            chesstempo.approve_claim(self.conn, cid, other)

    def test_username_validation(self):
        self.assertEqual(chesstempo.clean_username(" Bobbyarsenal "), "Bobbyarsenal")
        self.assertIsNone(chesstempo.clean_username(""))
        with self.assertRaises(ClaimError):
            chesstempo.clean_username("<script>")


class ApiTest(unittest.TestCase):
    """End-to-end through Flask: login gate, PIN gate (fail closed), approve flow."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old_path = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "test.db")
        db.init_db()
        db.create_user("bobby")
        import app as app_module
        self.app_module = app_module
        self._old_pin = app_module.PARENT_PIN
        app_module._pin_state.update(misses=0, locked_until=0.0)
        self.client = app_module.app.test_client()
        with self.client.session_transaction() as s:
            s["authenticated"] = True

    def tearDown(self):
        self.app_module.PARENT_PIN = self._old_pin
        db.DB_PATH = self._old_path
        self._dir.cleanup()

    def claim(self):
        r = self.client.post("/api/db/users/bobby/chesstempo/claims",
                             json={"problem_id": "235266926", "think_secs": 694,
                                   "chesstempo_username": "Bobbyarsenal"})
        self.assertEqual(r.status_code, 201, r.get_json())
        return r.get_json()["claims"][0]["id"]

    def test_requires_login(self):
        anon = self.app_module.app.test_client()
        self.assertEqual(anon.get("/api/db/users/bobby/chesstempo").status_code, 401)

    def test_fails_closed_without_pin(self):
        self.app_module.PARENT_PIN = ""
        cid = self.claim()
        r = self.client.post(f"/api/db/users/bobby/chesstempo/claims/{cid}/approve", json={"pin": ""})
        self.assertEqual(r.status_code, 503)

    def test_wrong_pin_then_lockout_then_approve(self):
        self.app_module.PARENT_PIN = "2468"
        cid = self.claim()
        url = f"/api/db/users/bobby/chesstempo/claims/{cid}/approve"
        for _ in range(4):
            self.assertEqual(self.client.post(url, json={"pin": "0000"}).status_code, 403)
        self.assertEqual(self.client.post(url, json={"pin": "0000"}).status_code, 403)
        self.assertEqual(self.client.post(url, json={"pin": "2468"}).status_code, 429)  # locked
        self.app_module._pin_state.update(misses=0, locked_until=0.0)
        r = self.client.post(url, json={"pin": "2468"})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertTrue(body["caught"])
        self.assertEqual(body["stats_url"], "https://chesstempo.com/stats/Bobbyarsenal/")
        self.assertIn("marathon", {b["type"] for b in body["new_badges"]})


if __name__ == "__main__":
    unittest.main()
