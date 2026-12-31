"""Watch & Learn (v2.2): one optional chess video per training day on the Daily Treasure page.

A parent pastes YouTube links; each becomes a lesson in a shared catalog and a row in that player's queue.
The first approved, unwatched lesson is picked the first time a player opens a training day and kept for
that day. "I'm done" waits for a parent like the other treasure reports. A confirmed lesson goes into the
watched history. It is never a key, XP, a Pokémon or a keepsake, except on the weekly days a parent chose
in the treasure targets ("video_days"), where a confirmed lesson earns that day's ChessTempo key instead
of the ChessTempo work (see treasure.refresh). Everything lives in the database: no restart, deploy or
source edit is needed to add, change or retire a lesson.
"""
import csv
import io
import json
import os
import re
import urllib.parse
import urllib.request

DEFAULT_PROMPT = "Show me one idea you learned."
LONG_CLIP_MIN = 15                    # an un-clipped video: "watch one example, up to 15 minutes"
QUEUE_STATES = ("draft", "approved", "paused", "archived", "unavailable", "watched")
ACTIVE_DAY = ("assigned", "pending", "returned", "confirmed")   # a day's lesson that still stands
_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be",
          "youtube-nocookie.com", "www.youtube-nocookie.com"}
CSV_FIELDS = ["order", "url", "treasure_name", "title", "channel", "topic", "prompt", "start_seconds", "end_seconds", "status"]


class LessonError(ValueError):
    """A request that can't be carried out. Safe to show a kid or a parent."""


def init(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS lessons (            -- the catalog: one row per video clip
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL, start_s INTEGER NOT NULL DEFAULT 0, end_s INTEGER NOT NULL DEFAULT -1,  -- -1: no end
            title TEXT, channel TEXT, name TEXT, topic TEXT, prompt TEXT,
            meta_ok INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (video_id, start_s, end_s)
        );
        CREATE TABLE IF NOT EXISTS lesson_queue (       -- each player's own list and progress
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, lesson_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft', position REAL NOT NULL DEFAULT 0,
            watched_at TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (user_id, lesson_id)
        );
        CREATE TABLE IF NOT EXISTS lesson_days (        -- which lesson a training day showed, and how it went
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL, day TEXT NOT NULL, queue_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'assigned',    -- assigned, pending, returned, confirmed, withdrawn, unavailable
            note TEXT, created_at TEXT, done_at TEXT, resolved_at TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_lesson_day_one ON lesson_days(user_id, day)
            WHERE status IN ('assigned', 'pending', 'returned', 'confirmed');
        CREATE INDEX IF NOT EXISTS idx_lesson_days_user ON lesson_days(user_id, day);
    """)


# ---- links ----

def _secs(raw):
    """'732', '732s', '12m12s', '1h2m3s', '12:12' -> seconds, or None."""
    raw = str(raw or "").strip().lower()
    if not raw:
        return None
    if re.fullmatch(r"\d+s?", raw):
        return int(raw.rstrip("s"))
    m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", raw)
    if m and any(m.groups()):
        h, mi, s = (int(x or 0) for x in m.groups())
        return h * 3600 + mi * 60 + s
    return parse_clock(raw, None)


def parse_clock(raw, default=None):
    """'mm:ss' or 'h:mm:ss' or plain seconds -> seconds. Blank -> default. Bad -> LessonError."""
    raw = str(raw if raw is not None else "").strip()
    if not raw:
        return default
    if re.fullmatch(r"\d+", raw):
        return int(raw)
    parts = raw.split(":")
    if 2 <= len(parts) <= 3 and all(re.fullmatch(r"\d+", p) for p in parts) and all(int(p) < 60 for p in parts[1:]):
        out = 0
        for p in parts:
            out = out * 60 + int(p)
        return out
    raise LessonError(f"“{raw}” is not a time. Use mm:ss, for example 12:12.")


def clock(secs):
    secs = int(secs)
    h, rest = divmod(secs, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_url(url):
    """A YouTube link -> {"video_id", "start"}. Rejects other sites and playlist-only links."""
    url = str(url or "").strip()
    if not url:
        raise LessonError("Paste a YouTube link.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        raise LessonError("That doesn't look like a link.")
    host = (u.hostname or "").lower()
    if host not in _HOSTS:
        raise LessonError("Only YouTube video links can be added.")
    q = urllib.parse.parse_qs(u.query)
    path = [p for p in u.path.split("/") if p]
    vid = None
    if host.endswith("youtu.be"):
        vid = path[0] if path else None
    elif q.get("v"):
        vid = q["v"][0]
    elif len(path) >= 2 and path[0] in ("embed", "shorts", "live", "v"):
        vid = path[1]
    if not vid:
        raise LessonError("That's a playlist or channel link. Open one video and copy its link.")
    if not _ID.match(vid):
        raise LessonError("That YouTube link has no valid video in it.")
    start = None
    for key in ("t", "start"):
        if q.get(key):
            start = _secs(q[key][0])
            break
    if start is None and u.fragment.startswith("t="):
        start = _secs(u.fragment[2:])
    return {"video_id": vid, "start": start or 0}


def watch_url(video_id, start=0):
    return f"https://www.youtube.com/watch?v={video_id}" + (f"&t={int(start)}s" if start else "")


def embed_url(video_id, start=0, end=-1):
    q = {"rel": "0", "modestbranding": "1", "playsinline": "1", "autoplay": "1"}
    if start:
        q["start"] = str(int(start))
    if end is not None and end >= 0:
        q["end"] = str(int(end))
    return f"https://www.youtube-nocookie.com/embed/{video_id}?" + urllib.parse.urlencode(q)


def fetch_meta(video_id):
    """Title and channel from YouTube's public oEmbed answer, or None. No key, account or player data is sent."""
    if os.environ.get("FISCHER_OEMBED", "on") == "off":
        return None
    q = urllib.parse.urlencode({"url": watch_url(video_id), "format": "json"})
    try:
        with urllib.request.urlopen(f"https://www.youtube.com/oembed?{q}", timeout=6) as r:
            d = json.loads(r.read(200_000).decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 -- unavailable, private or offline: the lesson waits as a draft
        return None
    title, channel = str(d.get("title") or "")[:200], str(d.get("author_name") or "")[:120]
    return {"title": title, "channel": channel} if title else None


# ---- the catalog and a player's queue ----

def _clean_text(v, n):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    return v[:n] or None


def _check_clip(start, end):
    if start < 0 or (end != -1 and end < 0):
        raise LessonError("Times can't be negative.")
    if end != -1 and end <= start:
        raise LessonError("The end has to come after the start.")
    if start > 12 * 3600 or end > 12 * 3600:
        raise LessonError("That time is longer than any video.")


def _lesson_for(conn, video_id, start, end, meta=None, fields=None):
    """Find or make the catalog row for this clip. Returns (lesson_id, created)."""
    row = conn.execute("SELECT id FROM lessons WHERE video_id = ? AND start_s = ? AND end_s = ?",
                       (video_id, start, end)).fetchone()
    if row:
        return row[0], False
    f = fields or {}
    cur = conn.execute("INSERT INTO lessons (video_id, start_s, end_s, title, channel, name, topic, prompt, meta_ok) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (video_id, start, end, _clean_text((meta or {}).get("title") or f.get("title"), 200),
                        _clean_text((meta or {}).get("channel") or f.get("channel"), 120),
                        _clean_text(f.get("name"), 80), _clean_text(f.get("topic"), 60),
                        _clean_text(f.get("prompt"), 200), int(bool(meta))))
    return cur.lastrowid, True


def _next_pos(conn, user_id):
    return (conn.execute("SELECT MAX(position) FROM lesson_queue WHERE user_id = ?", (user_id,)).fetchone()[0] or 0) + 1


def _enqueue(conn, user_id, lesson_id, status):
    """Add a lesson to a player's list. An existing row is never overwritten. Returns (queue_id, created)."""
    row = conn.execute("SELECT id FROM lesson_queue WHERE user_id = ? AND lesson_id = ?", (user_id, lesson_id)).fetchone()
    if row:
        return row[0], False
    cur = conn.execute("INSERT INTO lesson_queue (user_id, lesson_id, status, position) VALUES (?, ?, ?, ?)",
                       (user_id, lesson_id, status, _next_pos(conn, user_id)))
    return cur.lastrowid, True


def _overlap_warning(conn, video_id, start, end, lesson_id):
    for r in conn.execute("SELECT id, start_s, end_s FROM lessons WHERE video_id = ? AND id != ?", (video_id, lesson_id)):
        if r["start_s"] == 0 and r["end_s"] == -1:
            return "This video is also in the list as a full lesson. This clip is added separately."
        a, b = r["start_s"], (r["end_s"] if r["end_s"] != -1 else 10 ** 9)
        if start < b and (end if end != -1 else 10 ** 9) > a:
            return "This clip overlaps another clip of the same video."
    return None


def add_links(conn, user_id, text, approve=True, meta_fn=None):
    """Paste one link or several (one per line). Returns one result per line. Caller commits."""
    meta_fn = meta_fn or fetch_meta
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if not lines:
        raise LessonError("Paste a YouTube link.")
    if len(lines) > 30:
        raise LessonError("Paste up to 30 links at a time.")
    out = []
    for ln in lines:
        try:
            p = parse_url(ln)
        except LessonError as e:
            out.append({"line": ln, "ok": False, "error": str(e)})
            continue
        start = p["start"]
        known = conn.execute("SELECT id FROM lessons WHERE video_id = ? AND start_s = ? AND end_s = -1",
                             (p["video_id"], start)).fetchone()
        meta = None if known else meta_fn(p["video_id"])
        lid, _ = _lesson_for(conn, p["video_id"], start, -1, meta)
        row = conn.execute("SELECT * FROM lessons WHERE id = ?", (lid,)).fetchone()
        status = "approved" if (approve and row["title"]) else "draft"
        qid, created = _enqueue(conn, user_id, lid, status)
        out.append({"line": ln, "ok": True, "queue_id": qid, "duplicate": not created, "status": status,
                    "needs_title": not row["title"], "title": display_name(row), "channel": row["channel"],
                    "start": start, "warning": _overlap_warning(conn, p["video_id"], start, -1, lid)})
    return out


def display_name(lesson):
    return lesson["name"] or lesson["title"] or "Untitled video"


def _queue_row(conn, user_id, queue_id):
    row = conn.execute("SELECT q.*, l.video_id, l.start_s, l.end_s FROM lesson_queue q JOIN lessons l ON l.id = q.lesson_id "
                       "WHERE q.id = ? AND q.user_id = ?", (queue_id, user_id)).fetchone()
    if not row:
        raise LessonError("That lesson was not found.")
    return row


def edit(conn, user_id, queue_id, fields):
    """Change a lesson's name, question, topic, title or clip. Never resets anyone's progress."""
    q = _queue_row(conn, user_id, queue_id)
    f = fields if isinstance(fields, dict) else {}
    start = parse_clock(f.get("start"), 0) if "start" in f else q["start_s"]
    end = parse_clock(f.get("end"), -1) if "end" in f else q["end_s"]
    _check_clip(start, end)
    if (start, end) != (q["start_s"], q["end_s"]):
        clash = conn.execute("SELECT id FROM lessons WHERE video_id = ? AND start_s = ? AND end_s = ? AND id != ?",
                             (q["video_id"], start, end, q["lesson_id"])).fetchone()
        if clash:
            raise LessonError("That clip of this video is already a lesson.")
    sets, args = ["start_s = ?", "end_s = ?"], [start, end]
    for k, n in (("name", 80), ("topic", 60), ("prompt", 200), ("title", 200)):
        if k in f:
            sets.append(f"{k} = ?")
            args.append(_clean_text(f[k], n))
    conn.execute(f"UPDATE lessons SET {', '.join(sets)} WHERE id = ?", args + [q["lesson_id"]])


def set_status(conn, user_id, queue_id, action):
    """approve, draft, pause, archive, resume, review, available (back from unavailable). Caller commits."""
    q = _queue_row(conn, user_id, queue_id)
    lesson = conn.execute("SELECT * FROM lessons WHERE id = ?", (q["lesson_id"],)).fetchone()
    if action == "approve":
        if not lesson["title"] and not lesson["name"]:
            raise LessonError("Give this lesson a name before approving it.")
        new = "approved"
    elif action in ("pause", "archive", "draft"):
        new = {"pause": "paused", "archive": "archived", "draft": "draft"}[action]
    elif action in ("resume", "available"):
        new = "approved"
    elif action == "review":
        if q["status"] != "watched":
            raise LessonError("Only a watched lesson can be scheduled for review.")
        new = "approved"
        conn.execute("UPDATE lesson_queue SET position = ? WHERE id = ?", (_front(conn, user_id), queue_id))
    else:
        raise LessonError("Unknown action.")
    conn.execute("UPDATE lesson_queue SET status = ? WHERE id = ?", (new, queue_id))
    return new


def _front(conn, user_id):
    return (conn.execute("SELECT MIN(position) FROM lesson_queue WHERE user_id = ?", (user_id,)).fetchone()[0] or 1) - 1


def move(conn, user_id, queue_id, direction):
    """Swap a lesson with its neighbour in Up next. Today's lesson never changes."""
    q = _queue_row(conn, user_id, queue_id)
    if direction not in ("up", "down"):
        raise LessonError("Move up or down.")
    op, order = ("<", "DESC") if direction == "up" else (">", "ASC")
    other = conn.execute(f"SELECT id, position FROM lesson_queue WHERE user_id = ? AND status IN ('approved', 'paused') "
                         f"AND position {op} ? ORDER BY position {order} LIMIT 1", (user_id, q["position"])).fetchone()
    if not other:
        return
    conn.execute("UPDATE lesson_queue SET position = ? WHERE id = ?", (other["position"], queue_id))
    conn.execute("UPDATE lesson_queue SET position = ? WHERE id = ?", (q["position"], other["id"]))


def offer_to(conn, user_id, queue_id, other_user_id):
    """Offer the same lesson to another player, with their own progress."""
    q = _queue_row(conn, user_id, queue_id)
    if other_user_id == user_id:
        raise LessonError("Pick another player.")
    status = "approved" if q["status"] in ("approved", "watched") else "draft"
    return _enqueue(conn, other_user_id, q["lesson_id"], status)[1]


# ---- a training day's lesson ----

def _today_row(conn, user_id, day):
    return conn.execute("SELECT * FROM lesson_days WHERE user_id = ? AND day = ? AND status IN "
                        "('assigned', 'pending', 'returned', 'confirmed')", (user_id, day)).fetchone()


def _eligible(conn, user_id):
    """The first approved, unwatched lesson that isn't waiting on a parent from an earlier day."""
    return conn.execute("""SELECT q.id FROM lesson_queue q
                           WHERE q.user_id = ? AND q.status = 'approved'
                             AND NOT EXISTS (SELECT 1 FROM lesson_days d WHERE d.queue_id = q.id AND d.status = 'pending')
                           ORDER BY q.position, q.id LIMIT 1""", (user_id,)).fetchone()


def ensure_day(conn, user_id, day, now_iso=None):
    """The lesson this training day shows, picked once on the first visit. Returns the lesson_days row or None."""
    row = _today_row(conn, user_id, day)
    if row:
        return row
    pick = _eligible(conn, user_id)
    if not pick:
        return None
    # Two devices loading at once: the partial unique index lets only one assignment stand.
    conn.execute("INSERT OR IGNORE INTO lesson_days (user_id, day, queue_id, created_at) VALUES (?, ?, ?, ?)",
                 (user_id, day, pick[0], now_iso))
    return _today_row(conn, user_id, day)


def has_lesson(conn, user_id, day):
    """Is there a lesson standing for this day (for the video-day ChessTempo key)?"""
    return _today_row(conn, user_id, day) is not None


def confirmed_on(conn, user_id, day):
    return conn.execute("SELECT 1 FROM lesson_days WHERE user_id = ? AND day = ? AND status = 'confirmed'",
                        (user_id, day)).fetchone() is not None


def mark_done(conn, user_id, day, now_iso=None):
    """The child taps I'm done: one report waits for a parent. Tapping again changes nothing."""
    row = ensure_day(conn, user_id, day, now_iso)
    if not row:
        raise LessonError("There's no lesson today.")
    if row["status"] in ("pending", "confirmed"):
        return row["status"]
    conn.execute("UPDATE lesson_days SET status = 'pending', done_at = ?, note = NULL WHERE id = ? AND status IN ('assigned', 'returned')",
                 (now_iso, row["id"]))
    return "pending"


def report_unavailable(conn, user_id, day, now_iso=None):
    """The video won't play: hide it, tell the parent, and offer the next lesson today if there is one."""
    row = _today_row(conn, user_id, day)
    if not row or row["status"] == "confirmed":
        raise LessonError("There's no lesson to report.")
    conn.execute("UPDATE lesson_days SET status = 'unavailable', resolved_at = ? WHERE id = ?", (now_iso, row["id"]))
    conn.execute("UPDATE lesson_queue SET status = 'unavailable' WHERE id = ?", (row["queue_id"],))
    ensure_day(conn, user_id, day, now_iso)


def withdraw(conn, user_id, day, now_iso=None):
    """A parent takes today's lesson away (it stays in the list). The next one is offered if there is one."""
    row = _today_row(conn, user_id, day)
    if not row or row["status"] == "confirmed":
        raise LessonError("There's no lesson to withdraw today.")
    conn.execute("UPDATE lesson_days SET status = 'withdrawn', resolved_at = ? WHERE id = ?", (now_iso, row["id"]))
    conn.execute("UPDATE lesson_queue SET status = 'paused' WHERE id = ? AND status = 'approved'", (row["queue_id"],))
    ensure_day(conn, user_id, day, now_iso)


def confirm(conn, user_id, day_id, now_iso=None):
    """A parent confirms a report: watched once, for the day it was assigned. Returns that day."""
    row = conn.execute("SELECT * FROM lesson_days WHERE id = ? AND user_id = ?", (day_id, user_id)).fetchone()
    if not row:
        raise LessonError("That report was not found.")
    if row["status"] == "confirmed":
        return row["day"]
    if row["status"] != "pending":
        raise LessonError("That report is not waiting for a parent.")
    conn.execute("UPDATE lesson_days SET status = 'confirmed', resolved_at = ? WHERE id = ?", (now_iso, day_id))
    conn.execute("UPDATE lesson_queue SET status = 'watched', watched_at = COALESCE(watched_at, ?) WHERE id = ?",
                 (row["day"], row["queue_id"]))
    return row["day"]


def return_report(conn, user_id, day_id, note=None, now_iso=None):
    """A parent sends a report back with a note. The lesson stays first in line."""
    row = conn.execute("SELECT * FROM lesson_days WHERE id = ? AND user_id = ?", (day_id, user_id)).fetchone()
    if not row:
        raise LessonError("That report was not found.")
    if row["status"] != "pending":
        raise LessonError("That report is not waiting for a parent.")
    conn.execute("UPDATE lesson_days SET status = 'returned', note = ?, resolved_at = ? WHERE id = ?",
                 (_clean_text(note, 200), now_iso, day_id))
    conn.execute("UPDATE lesson_queue SET position = ? WHERE id = ?", (_front(conn, user_id), row["queue_id"]))


# ---- views ----

def _lesson_view(r):
    start, end = r["start_s"], r["end_s"]
    meta = [r["channel"]] if r["channel"] else []
    if end != -1:
        meta.append(f"{clock(start)}–{clock(end)}")
        m, s = divmod(end - start, 60)
        meta.append(f"{m} min {s} sec" if s else f"{m} min")
    elif start:
        meta.append(f"from {clock(start)}")
    return {"name": display_name(r), "title": r["title"], "channel": r["channel"], "topic": r["topic"],
            "prompt": r["prompt"] or DEFAULT_PROMPT, "has_prompt": bool(r["prompt"]),
            "start": start, "end": end, "start_clock": clock(start), "end_clock": clock(end) if end != -1 else "",
            "meta": " · ".join(meta), "long": end == -1, "long_min": LONG_CLIP_MIN,
            "watch_url": watch_url(r["video_id"], start), "embed_url": embed_url(r["video_id"], start, end),
            "video_id": r["video_id"], "needs_title": not r["title"] and not r["name"]}


def today_view(conn, user_id, day, now_iso=None):
    """The child's card for today, or None when the queue is empty."""
    row = ensure_day(conn, user_id, day, now_iso)
    if not row:
        return None
    r = conn.execute("SELECT l.* FROM lesson_queue q JOIN lessons l ON l.id = q.lesson_id WHERE q.id = ?",
                     (row["queue_id"],)).fetchone()
    return dict(_lesson_view(r), status=row["status"], note=row["note"], day_id=row["id"])


def pending(conn, user_id):
    rows = conn.execute("""SELECT d.id, d.day, d.done_at, l.* FROM lesson_days d
                           JOIN lesson_queue q ON q.id = d.queue_id JOIN lessons l ON l.id = q.lesson_id
                           WHERE d.user_id = ? AND d.status = 'pending' ORDER BY d.day, d.id""", (user_id,)).fetchall()
    return [dict(_lesson_view(r), day_id=r[0], day=r[1]) for r in rows]


def parent_view(conn, user_id, day):
    """Today, Up next, Drafts, Watched and Unavailable for the parent's Videos section."""
    today_row = _today_row(conn, user_id, day)
    rows = conn.execute("""SELECT q.id AS queue_id, q.status AS qstatus, q.position, q.watched_at, l.*
                           FROM lesson_queue q JOIN lessons l ON l.id = q.lesson_id
                           WHERE q.user_id = ? ORDER BY q.position, q.id""", (user_id,)).fetchall()
    out = {"today": None, "next": [], "paused": [], "drafts": [], "watched": [], "unavailable": [], "archived": []}
    for r in rows:
        v = dict(_lesson_view(r), queue_id=r["queue_id"], status=r["qstatus"], watched_at=r["watched_at"])
        if today_row and r["queue_id"] == today_row["queue_id"]:
            out["today"] = dict(v, day_status=today_row["status"])
            if r["qstatus"] == "approved":
                continue
        key = {"approved": "next", "paused": "paused", "draft": "drafts", "watched": "watched",
               "unavailable": "unavailable", "archived": "archived"}[r["qstatus"]]
        out[key].append(v)
    out["watched"].sort(key=lambda v: v["watched_at"] or "", reverse=True)
    out["left"] = len(out["next"])
    return out


# ---- CSV ----

def import_csv(conn, user_id, text, meta_fn=None):
    """Load lessons from a CSV (the starter list or a backup). Safe to repeat: existing lessons, edits,
    queue order and history are never overwritten. Returns accepted, duplicate and invalid rows."""
    meta_fn = meta_fn or (lambda _vid: None)          # titles come from the file, so no lookups are needed
    try:
        rows = list(csv.DictReader(io.StringIO(str(text or "").lstrip("\ufeff"))))
    except csv.Error as e:
        raise LessonError(f"That file can't be read as CSV ({e}).")
    if not rows:
        raise LessonError("That file has no rows.")
    if "url" not in (rows[0].keys() if rows else []):
        raise LessonError("The file needs a 'url' column.")
    if len(rows) > 300:
        raise LessonError("Import up to 300 rows at a time.")

    def num(v):
        v = (v or "").strip()
        return int(float(v)) if v else None
    ordered = sorted(enumerate(rows), key=lambda x: (num(x[1].get("order")) if (x[1].get("order") or "").strip() else 10 ** 6, x[0]))
    out = {"accepted": [], "duplicate": [], "invalid": []}
    for n, r in ordered:
        line = n + 2
        try:
            p = parse_url(r.get("url"))
            start = num(r.get("start_seconds"))
            end = num(r.get("end_seconds"))
            start = p["start"] if start is None else start   # explicit clip fields win over the link's timestamp
            end = -1 if end is None else end
            _check_clip(start, end)
        except (LessonError, ValueError) as e:
            out["invalid"].append({"line": line, "url": (r.get("url") or "")[:120], "reason": str(e) or "Bad number."})
            continue
        fields = {"title": r.get("title"), "channel": r.get("channel"), "name": r.get("treasure_name"),
                  "topic": r.get("topic"), "prompt": r.get("prompt")}
        meta = None if (r.get("title") or "").strip() else meta_fn(p["video_id"])
        lid, _ = _lesson_for(conn, p["video_id"], start, end, meta, fields)
        status = "approved" if (r.get("status") or "").strip().lower() == "approved" else "draft"
        qid, created = _enqueue(conn, user_id, lid, status)
        name = display_name(conn.execute("SELECT * FROM lessons WHERE id = ?", (lid,)).fetchone())
        (out["accepted"] if created else out["duplicate"]).append({"line": line, "name": name, "queue_id": qid})
    return out


def export_csv(conn, user_id):
    """This player's lessons as CSV, in queue order, for backup or editing."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_FIELDS)
    rows = conn.execute("""SELECT q.status AS qstatus, l.* FROM lesson_queue q JOIN lessons l ON l.id = q.lesson_id
                           WHERE q.user_id = ? ORDER BY q.position, q.id""", (user_id,)).fetchall()
    for i, r in enumerate(rows, 1):
        w.writerow([i, watch_url(r["video_id"]), r["name"] or "", r["title"] or "", r["channel"] or "", r["topic"] or "",
                    r["prompt"] or "", r["start_s"] or "", "" if r["end_s"] == -1 else r["end_s"], r["qstatus"]])
    return buf.getvalue()
