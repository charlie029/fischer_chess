"""Watch & Learn: links, the catalog and queue, the daily pick, reports and the video-day ChessTempo key."""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import lessons  # noqa: E402
import treasure  # noqa: E402

NOON = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)      # Monday noon in Seattle
MON, TUE = "2026-12-21", "2026-12-22"
STARTER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "lessons", "starter.csv")
META = {"A1lREB7zVkY": {"title": "Prophylactic Thinking", "channel": "Remote Chess Academy"},
        "Gu1jnDjEXT8": {"title": "Pawn Races", "channel": "Daniel Naroditsky"}}


def meta(vid):
    return META.get(vid)


class Base(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._old = db.DB_PATH
        db.DB_PATH = os.path.join(self._dir.name, "t.db")
        db.init_db()
        db.create_user("bobby")
        db.create_user("sam")
        self.conn = db.get_db()
        self.uid = self.conn.execute("SELECT id FROM users WHERE username='bobby'").fetchone()[0]
        self.sam = self.conn.execute("SELECT id FROM users WHERE username='sam'").fetchone()[0]

    def tearDown(self):
        self.conn.close()
        db.DB_PATH = self._old
        self._dir.cleanup()

    def add(self, text, approve=True, uid=None):
        out = lessons.add_links(self.conn, uid or self.uid, text, approve, meta_fn=meta)
        self.conn.commit()
        return out

    def starter(self, uid=None):
        out = lessons.import_csv(self.conn, uid or self.uid, open(STARTER, encoding="utf-8").read())
        self.conn.commit()
        return out

    def approve_all(self, uid=None):
        for r in self.conn.execute("SELECT id FROM lesson_queue WHERE user_id = ? AND status = 'draft'", (uid or self.uid,)).fetchall():
            lessons.set_status(self.conn, uid or self.uid, r[0], "approve")
        self.conn.commit()

    def today(self, day=MON, uid=None):
        v = lessons.today_view(self.conn, uid or self.uid, day, day + " 12:00:00")
        self.conn.commit()
        return v


class LinkTest(Base):
    def test_links_people_share(self):
        P = lessons.parse_url
        self.assertEqual(P("https://youtu.be/k6vmpL1xRG0?si=abc&t=732"), {"video_id": "k6vmpL1xRG0", "start": 732})
        self.assertEqual(P("https://m.youtube.com/watch?v=k6vmpL1xRG0&t=12m12s&feature=share")["start"], 732)
        self.assertEqual(P("youtube.com/watch?v=k6vmpL1xRG0")["start"], 0)
        self.assertEqual(P("https://www.youtube.com/shorts/k6vmpL1xRG0")["video_id"], "k6vmpL1xRG0")
        for bad in ("https://vimeo.com/123", "https://www.youtube.com/playlist?list=PL123", "", "https://youtu.be/short"):
            with self.assertRaises(lessons.LessonError):
                P(bad)

    def test_clock(self):
        self.assertEqual(lessons.parse_clock("12:12"), 732)
        self.assertEqual(lessons.parse_clock("1:02:03"), 3723)
        self.assertEqual(lessons.parse_clock("", -1), -1)
        with self.assertRaises(lessons.LessonError):
            lessons.parse_clock("12:75")

    def test_embed_starts_and_stops_on_the_clip(self):
        u = lessons.embed_url("k6vmpL1xRG0", 732, 1372)
        self.assertTrue(u.startswith("https://www.youtube-nocookie.com/embed/k6vmpL1xRG0?"))
        self.assertIn("start=732", u)
        self.assertIn("end=1372", u)


class CatalogTest(Base):
    def test_paste_adds_and_dedupes(self):
        r = self.add("https://youtu.be/Gu1jnDjEXT8\nhttps://www.youtube.com/watch?v=Gu1jnDjEXT8&si=x\nnot a link")
        self.assertTrue(r[0]["ok"] and not r[0]["duplicate"] and r[0]["status"] == "approved")
        self.assertTrue(r[1]["duplicate"])                          # the same clip from another link
        self.assertFalse(r[2]["ok"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lessons").fetchone()[0], 1)
        r = self.add("https://youtu.be/Gu1jnDjEXT8?t=95")           # a different clip of the same video
        self.assertFalse(r[0]["duplicate"])
        self.assertIn("full lesson", r[0]["warning"])

    def test_no_title_stays_a_draft(self):
        r = self.add("https://youtu.be/zzzzzzzzzzz")
        self.assertEqual((r[0]["status"], r[0]["needs_title"]), ("draft", True))
        with self.assertRaises(lessons.LessonError):
            lessons.set_status(self.conn, self.uid, r[0]["queue_id"], "approve")
        lessons.edit(self.conn, self.uid, r[0]["queue_id"], {"name": "My lesson"})
        self.assertEqual(lessons.set_status(self.conn, self.uid, r[0]["queue_id"], "approve"), "approved")

    def test_starter_import_twice_is_six_drafts(self):              # BRD 02 and 12
        a = self.starter()
        self.assertEqual((len(a["accepted"]), len(a["invalid"])), (6, 0))
        lessons.edit(self.conn, self.uid, a["accepted"][0]["queue_id"], {"name": "Edited"})
        b = self.starter()
        self.assertEqual((len(b["accepted"]), len(b["duplicate"])), (0, 6))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lesson_queue WHERE status = 'draft'").fetchone()[0], 6)
        self.assertEqual(self.conn.execute("SELECT name FROM lessons WHERE video_id = 'A1lREB7zVkY'").fetchone()[0], "Edited")
        self.assertIsNone(self.today())                             # no child sees a draft

    def test_clip_times_and_card_meta(self):                         # BRD 04
        self.starter()
        q = self.conn.execute("SELECT q.id FROM lesson_queue q JOIN lessons l ON l.id = q.lesson_id WHERE l.video_id = 'k6vmpL1xRG0'").fetchone()[0]
        v = lessons.parent_view(self.conn, self.uid, MON)["drafts"]
        caro = next(x for x in v if x["queue_id"] == q)
        self.assertEqual(caro["meta"], "Hanging Pawns · 12:12–22:52 · 10 min 40 sec")
        self.assertIn("start=732", caro["embed_url"])
        with self.assertRaises(lessons.LessonError):
            lessons.edit(self.conn, self.uid, q, {"start": "20:00", "end": "10:00"})

    def test_bad_rows_are_reported(self):
        out = lessons.import_csv(self.conn, self.uid, "url,title\nhttps://vimeo.com/1,x\nhttps://youtu.be/Gu1jnDjEXT8,Pawns\n")
        self.assertEqual((len(out["accepted"]), len(out["invalid"])), (1, 1))
        self.assertEqual(out["invalid"][0]["line"], 2)

    def test_export_round_trip(self):
        self.starter()
        text = lessons.export_csv(self.conn, self.uid)
        out = lessons.import_csv(self.conn, self.sam, text)
        self.assertEqual(len(out["accepted"]), 6)


class DayTest(Base):
    def setUp(self):
        super().setUp()
        self.starter()
        self.approve_all()

    def test_first_lesson_is_picked_once_per_day(self):             # BRD 03 and 07
        v = self.today()
        self.assertEqual(v["name"], "Mind Reader")
        lessons.ensure_day(self.conn, self.uid, MON, "x")            # a second device
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lesson_days").fetchone()[0], 1)
        self.assertIsNone(self.today(uid=self.sam))                  # another player is unaffected

    def test_missed_day_keeps_the_lesson_first(self):
        self.today(MON)
        self.assertEqual(self.today(TUE)["name"], "Mind Reader")

    def test_done_waits_once_and_confirm_moves_on(self):            # BRD 05 and 06
        self.today()
        lessons.mark_done(self.conn, self.uid, MON)
        lessons.mark_done(self.conn, self.uid, MON)
        self.conn.commit()
        self.assertEqual(len(lessons.pending(self.conn, self.uid)), 1)
        self.assertEqual(self.today(TUE)["name"], "Guardian Shield")   # a pending lesson isn't reassigned
        rid = lessons.pending(self.conn, self.uid)[0]["day_id"]
        self.assertEqual(lessons.confirm(self.conn, self.uid, rid), MON)   # a late approval credits Monday
        lessons.confirm(self.conn, self.uid, rid)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM lesson_queue WHERE status = 'watched'").fetchone()[0], 1)
        self.assertEqual(self.today()["status"], "confirmed")       # today's completed card stays

    def test_returned_report_can_be_tried_again(self):
        self.today()
        lessons.mark_done(self.conn, self.uid, MON)
        rid = lessons.pending(self.conn, self.uid)[0]["day_id"]
        lessons.return_report(self.conn, self.uid, rid, "Which pawn?")
        v = self.today()
        self.assertEqual((v["status"], v["note"]), ("returned", "Which pawn?"))
        self.assertEqual(lessons.mark_done(self.conn, self.uid, MON), "pending")

    def test_unavailable_and_withdraw_offer_the_next(self):
        self.today()
        lessons.report_unavailable(self.conn, self.uid, MON)
        self.assertEqual(self.today()["name"], "Guardian Shield")
        self.assertEqual(len(lessons.parent_view(self.conn, self.uid, MON)["unavailable"]), 1)
        lessons.withdraw(self.conn, self.uid, MON)
        self.assertEqual(self.today()["name"], "Caro-Kann Fortress")

    def test_reorder_never_changes_today(self):                     # BRD 08
        self.today()
        nxt = lessons.parent_view(self.conn, self.uid, MON)["next"]
        lessons.move(self.conn, self.uid, nxt[1]["queue_id"], "up")
        self.assertEqual(self.today()["name"], "Mind Reader")
        self.assertEqual(lessons.parent_view(self.conn, self.uid, MON)["next"][0]["name"], nxt[1]["name"])

    def test_empty_queue_hides_the_card(self):
        self.assertIsNone(self.today(uid=self.sam))


class VideoDayTest(Base):
    """Weekly video days: a confirmed lesson earns the ChessTempo key instead of ChessTempo work."""

    def setUp(self):
        super().setUp()
        self.starter()
        self.approve_all()

    def cfg(self, days):
        treasure.set_config(self.conn, self.uid, {"video_days": days}, now=NOON - timedelta(days=1))
        self.conn.commit()

    def ct(self, now=NOON):
        st = treasure.state(self.conn, self.uid, now)
        self.conn.commit()
        return st, next(r for r in st["requests"] if r["platform"] == "chesstempo")

    def test_video_day_key_comes_from_the_lesson(self):
        self.cfg([0])                                                 # Mondays
        st, r = self.ct()
        self.assertTrue(st["video_day"] and r["video"])
        with self.assertRaises(treasure.TreasureError):
            treasure.submit_claim(self.conn, self.uid, "chesstempo", {"categories": ["tactics", "endgames"]}, NOON)
        lessons.mark_done(self.conn, self.uid, MON)
        st, r = self.ct()
        self.assertEqual(r["status"], "waiting")
        self.assertFalse(r["confirmed"])                              # I'm done alone is not a key
        rid = lessons.pending(self.conn, self.uid)[0]["day_id"]
        lessons.confirm(self.conn, self.uid, rid)
        self.assertEqual(treasure.refresh(self.conn, self.uid, MON, NOON), ["chesstempo"])
        st, r = self.ct()
        self.assertTrue(r["confirmed"])

    def test_late_approval_credits_the_video_day(self):
        self.cfg([0])
        self.ct()
        lessons.mark_done(self.conn, self.uid, MON)
        self.conn.commit()
        rid = lessons.pending(self.conn, self.uid)[0]["day_id"]
        lessons.confirm(self.conn, self.uid, rid)
        self.conn.commit()
        treasure.state(self.conn, self.uid, NOON + timedelta(days=1))   # settled on Tuesday
        self.assertTrue(self.conn.execute("SELECT 1 FROM treasure_keys WHERE day = ? AND platform = 'chesstempo' AND via = 'video'",
                                          (MON,)).fetchone())

    def test_other_days_and_empty_queue_keep_chesstempo(self):      # BRD 10
        self.cfg([1])                                                 # Tuesdays only
        st, r = self.ct()
        self.assertFalse(st["video_day"])
        self.assertTrue(r.get("categories"))
        lessons.mark_done(self.conn, self.uid, MON)
        lessons.confirm(self.conn, self.uid, lessons.pending(self.conn, self.uid)[0]["day_id"])
        self.assertEqual(treasure.refresh(self.conn, self.uid, MON, NOON), [])   # an ordinary day: no key from a video
        treasure.set_config(self.conn, self.sam, {"video_days": [0]}, now=NOON - timedelta(days=1))
        st = treasure.state(self.conn, self.sam, NOON)
        self.assertFalse(st["video_day"])                             # no lesson: ChessTempo as usual

    def test_bad_video_days(self):
        with self.assertRaises(treasure.TreasureError):
            treasure.set_config(self.conn, self.uid, {"video_days": [7]})


if __name__ == "__main__":
    unittest.main()
