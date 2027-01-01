"""Daily treasure on the World Tour (v2.0).

Three keys open one chest per training day: Fischer Chess (puzzles), Chess.com (one finished rapid or
classical game) and ChessTempo (any two of tactics, endgames, openings). The chest holds a cosmetic keepsake
(a city background, a partner aura or an attack trail). Nothing here ever adds a Pokémon, an egg, XP or a
catch boost, and nothing is taken away when a day is missed.

Fischer Chess work is counted automatically from the attempts the app already records. Chess.com games
count when an imported game qualifies; otherwise the player submits the game link. ChessTempo cannot be read
by a script, so the player reports finished categories. Both reports wait for a parent (the same PIN as the
other claims). A pending report stays with its own training day, so a late approval can unlock that day's chest.
"""

import json
import random
import re
from datetime import datetime, timedelta, timezone

from pokedex import LOCAL_TZ

PLATFORMS = ("fischer", "chesscom", "chesstempo")
LABELS = {"fischer": "Fischer Chess", "chesscom": "Chess.com", "chesstempo": "ChessTempo"}
CT_CATEGORIES = {"tactics": ("Tactics", "Standard problems"), "endgames": ("Endgames", "exercises"),
                 "openings": ("Openings", "repertoire lines")}
DEFAULT_CFG = {"fischer_n": 3, "tactics_n": 5, "endgames_n": 2, "openings_n": 4,
               "cats": ["tactics", "endgames", "openings"],
               "video_days": []}   # weekdays (0 = Monday) where a confirmed Watch & Learn lesson earns the ChessTempo key
HOME = "seattle"
MIN_RAPID_SECS = 600          # a game with 10+ minutes on the clock is rapid or classical
_FMT = "%Y-%m-%d %H:%M:%S"


class TreasureError(ValueError):
    """A request that can't be carried out. Safe to show a kid or a parent."""


# ---- time ----

def _utc(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc)


def today(now=None):
    return _utc(now).astimezone(LOCAL_TZ).date().isoformat()


def _iso(now=None):
    return _utc(now).strftime(_FMT)


def _window(day):
    """UTC [start, end) strings covering one local calendar day."""
    d = datetime.fromisoformat(day).replace(tzinfo=LOCAL_TZ)
    return d.astimezone(timezone.utc).strftime(_FMT), (d + timedelta(days=1)).astimezone(timezone.utc).strftime(_FMT)


# ---- places ----

def places():
    """Where today's treasure can be: Seattle (home) and the World Tour's open stops."""
    import masters
    out = {HOME: {"key": HOME, "name": "Seattle", "place": "Seattle, USA", "lat": 47.6062, "lon": -122.3321}}
    for m in masters.MASTERS:
        if not m["hidden"]:
            out[m["key"]] = {"key": m["key"], "name": m["place"].split(",")[0].strip(), "place": m["place"],
                             "lat": m["lat"], "lon": m["lon"]}
    return out


def location(conn, user_id):
    row = conn.execute("SELECT location FROM treasure_player WHERE user_id = ?", (user_id,)).fetchone()
    loc = row[0] if row else HOME
    return loc if loc in places() else HOME


def set_location(conn, user_id, key):
    """Move the treasure to another stop. Progress carries over; keys already earned keep their city."""
    if key not in places():
        raise TreasureError("The treasure can only be at an open stop on your tour.")
    conn.execute("INSERT INTO treasure_player (user_id, location) VALUES (?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET location = excluded.location", (user_id, key))
    return key


# ---- config and days ----

def _clean_cfg(raw):
    cfg = dict(DEFAULT_CFG)
    raw = raw if isinstance(raw, dict) else {}
    for k, lo, hi in (("fischer_n", 1, 10), ("tactics_n", 1, 20), ("endgames_n", 1, 20), ("openings_n", 1, 20)):
        if k in raw:
            v = raw[k]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise TreasureError(f"{k.replace('_n', '')} must be a number from {lo} to {hi}.")
            cfg[k] = v
    if "cats" in raw:
        cats = raw["cats"]
        if not isinstance(cats, list) or not cats or any(c not in CT_CATEGORIES for c in cats):
            raise TreasureError("Turn on at least one ChessTempo category.")
        cfg["cats"] = [c for c in CT_CATEGORIES if c in cats]
    if "video_days" in raw:
        vd = raw["video_days"]
        if not isinstance(vd, list) or any(isinstance(d, bool) or not isinstance(d, int) or not 0 <= d <= 6 for d in vd):
            raise TreasureError("Pick video days from Monday to Sunday.")
        cfg["video_days"] = sorted(set(vd))
    return cfg


def video_day(conn, user_id, day, cfg, subs):
    """Does a Watch & Learn lesson stand in for the ChessTempo key on this day? Only on a chosen weekday,
    when a lesson is assigned, and when a parent hasn't already replaced ChessTempo with puzzles."""
    import lessons
    if "chesstempo" in subs or datetime.fromisoformat(day).weekday() not in cfg.get("video_days", []):
        return False
    return lessons.has_lesson(conn, user_id, day)


def get_config(conn, user_id):
    row = conn.execute("SELECT cfg FROM treasure_config WHERE user_id = ?", (user_id,)).fetchone()
    try:
        return _clean_cfg(json.loads(row[0])) if row else dict(DEFAULT_CFG)
    except (ValueError, TreasureError):
        return dict(DEFAULT_CFG)


def ensure_day(conn, user_id, day, now=None):
    """The day's row: the targets it uses (frozen when the day first opens) and its default city."""
    row = conn.execute("SELECT * FROM treasure_days WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()
    if not row:
        conn.execute("INSERT INTO treasure_days (user_id, day, cfg, location) VALUES (?, ?, ?, ?)",
                     (user_id, day, json.dumps(get_config(conn, user_id)), location(conn, user_id)))
        row = conn.execute("SELECT * FROM treasure_days WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()
    return {"cfg": _clean_cfg(json.loads(row["cfg"])), "location": row["location"], "subs": json.loads(row["subs"])}


def set_config(conn, user_id, raw, now=None):
    """Parents change targets for the NEXT training day: today's targets are frozen first."""
    ensure_day(conn, user_id, today(now), now)
    cfg = _clean_cfg(raw)
    conn.execute("INSERT INTO treasure_config (user_id, cfg) VALUES (?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET cfg = excluded.cfg", (user_id, json.dumps(cfg)))
    return cfg


# ---- what the player did ----

def fischer_work(conn, user_id, day):
    """Distinct puzzles answered correctly on a local day: (personal, battle, personal still unsolved)."""
    lo, hi = _window(day)
    rows = conn.execute("""SELECT DISTINCT a.puzzle_id, (p.lichess_id IS NOT NULL) AS battle
                           FROM puzzle_attempts a JOIN puzzles p ON p.id = a.puzzle_id
                           WHERE a.user_id = ? AND a.correct = 1 AND a.created_at >= ? AND a.created_at < ?""",
                        (user_id, lo, hi)).fetchall()
    personal = sum(1 for r in rows if not r["battle"])
    battle = sum(1 for r in rows if r["battle"])
    left = conn.execute("SELECT COUNT(*) FROM puzzles WHERE user_id = ? AND lichess_id IS NULL "
                        "AND status IN ('active', 'bookmarked')", (user_id,)).fetchone()[0]
    return personal, battle, left


def fischer_progress(conn, user_id, day, cfg, subs):
    """How far the Fischer Chess key is: have/need, and the fallback in use when personal puzzles run short."""
    n = cfg["fischer_n"]
    personal, battle, left = fischer_work(conn, user_id, day)
    short = personal + left < n                  # not enough personal puzzles exist to fill the request
    have = personal + (min(battle, n - personal) if short and personal < n else 0)
    return {"have": min(n, have), "need": n, "personal": personal, "battle": battle, "fallback": short,
            "distinct": personal + battle}


def _header(pgn, tag):
    m = re.search(r'\[%s "([^"]*)"\]' % tag, pgn or "")
    return m.group(1) if m else ""


def game_day(pgn):
    """The local training day a Chess.com game belongs to (its UTC start converted to local time)."""
    d, t = _header(pgn, "UTCDate"), _header(pgn, "UTCTime")
    try:
        if d and t:
            dt = datetime.strptime(f"{d} {t}", "%Y.%m.%d %H:%M:%S").replace(tzinfo=timezone.utc)
            return dt.astimezone(LOCAL_TZ).date().isoformat()
        return datetime.strptime(_header(pgn, "Date"), "%Y.%m.%d").date().isoformat()
    except ValueError:
        return None


def qualifies(pgn):
    """A finished rapid or classical game: 10+ minutes of base time and a real result (not aborted)."""
    tc = _header(pgn, "TimeControl")
    m = re.match(r"^(\d+)(\+\d+)?$", tc)
    if not m or int(m.group(1)) < MIN_RAPID_SECS:
        return False
    return _header(pgn, "Result") in ("1-0", "0-1", "1/2-1/2") and "abort" not in _header(pgn, "Termination").lower()


def chesscom_games(conn, user_id, day):
    rows = conn.execute("SELECT id, pgn FROM games WHERE user_id = ? AND chess_com_id IS NOT NULL "
                        "ORDER BY id DESC LIMIT 400", (user_id,)).fetchall()
    return [r["id"] for r in rows if qualifies(r["pgn"]) and game_day(r["pgn"]) == day]


# ---- claims (Chess.com and ChessTempo) ----

def _claims(conn, user_id, day, platform=None):
    q = "SELECT * FROM treasure_claims WHERE user_id = ? AND day = ?" + (" AND platform = ?" if platform else "") + " ORDER BY id"
    rows = conn.execute(q, (user_id, day) + ((platform,) if platform else ())).fetchall()
    return [dict(r, payload=json.loads(r["payload"])) for r in rows]


def submit_claim(conn, user_id, platform, payload, now=None):
    """The player reports Chess.com or ChessTempo work for today. It waits for a parent. Caller commits."""
    day = today(now)
    day_row = ensure_day(conn, user_id, day, now)
    if platform not in ("chesscom", "chesstempo"):
        raise TreasureError("Only Chess.com and ChessTempo work is reported by hand.")
    payload = payload if isinstance(payload, dict) else {}
    if conn.execute("SELECT 1 FROM treasure_keys WHERE user_id = ? AND day = ? AND platform = ?",
                    (user_id, day, platform)).fetchone():
        raise TreasureError("That key is already earned today.")
    if platform == "chesscom":
        clean = {"played": True}          # no link: a parent checks with the player, then taps Approve
    else:
        if video_day(conn, user_id, day, day_row["cfg"], day_row["subs"]):
            raise TreasureError("Today the ChessTempo key comes from today's video.")
        cats = payload.get("categories")
        if not isinstance(cats, list) or not cats or any(c not in day_row["cfg"]["cats"] for c in cats):
            raise TreasureError("Tick the ChessTempo categories you finished.")
        done = _ct_confirmed(conn, user_id, day)
        cats = [c for c in dict.fromkeys(cats) if c not in done]
        if not cats:
            raise TreasureError("Those categories are already confirmed.")
        clean = {"categories": cats}
    # One open report per platform per day: sending again replaces a pending or returned one.
    conn.execute("DELETE FROM treasure_claims WHERE user_id = ? AND day = ? AND platform = ? AND status IN ('pending', 'returned')",
                 (user_id, day, platform))
    cur = conn.execute("INSERT INTO treasure_claims (user_id, day, platform, payload, location, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (user_id, day, platform, json.dumps(clean), location(conn, user_id), _iso(now)))
    return cur.lastrowid


def pending_claims(conn, user_id):
    out = []
    for r in conn.execute("SELECT * FROM treasure_claims WHERE user_id = ? AND status = 'pending' ORDER BY day, id", (user_id,)):
        c = dict(r, payload=json.loads(r["payload"]))
        out.append({"id": c["id"], "day": c["day"], "platform": c["platform"], "label": LABELS[c["platform"]],
                    "payload": c["payload"], "created_at": c["created_at"]})
    return out


def approve_claims(conn, user_id, ids, now=None):
    """A parent confirms one or several reports at once. Returns the keys it earned."""
    earned = []
    days = set()
    for cid in ids:
        row = conn.execute("SELECT * FROM treasure_claims WHERE id = ? AND user_id = ?", (cid, user_id)).fetchone()
        if not row:
            raise TreasureError("That report was not found.")
        if row["status"] != "pending":
            continue
        conn.execute("UPDATE treasure_claims SET status = 'approved', resolved_at = ? WHERE id = ?", (_iso(now), cid))
        days.add(row["day"])
    for day in sorted(days):
        earned += refresh(conn, user_id, day, now)
    return earned


def return_claim(conn, user_id, claim_id, note=None, now=None):
    """A parent sends one report back for correction. Confirmed work stays."""
    row = conn.execute("SELECT status FROM treasure_claims WHERE id = ? AND user_id = ?", (claim_id, user_id)).fetchone()
    if not row:
        raise TreasureError("That report was not found.")
    if row["status"] != "pending":
        raise TreasureError("That report is not waiting for a parent.")
    conn.execute("UPDATE treasure_claims SET status = 'returned', note = ?, resolved_at = ? WHERE id = ?",
                 (str(note or "")[:200] or None, _iso(now), claim_id))


def substitute(conn, user_id, day, platform, now=None):
    """A parent swaps an unavailable platform's key for extra distinct Fischer Chess work (shown before it starts)."""
    if platform not in ("chesscom", "chesstempo"):
        raise TreasureError("Only Chess.com or ChessTempo can be replaced.")
    row = ensure_day(conn, user_id, day, now)
    if platform in row["subs"]:
        return row["subs"]
    subs = row["subs"] + [platform]
    conn.execute("UPDATE treasure_days SET subs = ? WHERE user_id = ? AND day = ?", (json.dumps(subs), user_id, day))
    refresh(conn, user_id, day, now)
    return subs


# ---- keys and chests ----

def _ct_confirmed(conn, user_id, day):
    done = set()
    for c in _claims(conn, user_id, day, "chesstempo"):
        if c["status"] == "approved":
            done |= set(c["payload"].get("categories", []))
    return done


def ct_need(cfg):
    return min(2, len(cfg["cats"]))


def _earn(conn, user_id, day, platform, loc, via, now):
    cur = conn.execute("INSERT OR IGNORE INTO treasure_keys (user_id, day, platform, earned_at, location, via) VALUES (?, ?, ?, ?, ?, ?)",
                       (user_id, day, platform, _iso(now), loc, via))
    return cur.rowcount == 1


def refresh(conn, user_id, day, now=None):
    """Award any key whose request is now met, and unlock the chest at three. Safe to call any time.

    Returns the platforms that earned a key just now. A key is never removed, so changing partners,
    cities or targets later cannot take one away or earn a second one."""
    row = ensure_day(conn, user_id, day, now)
    cfg, subs = row["cfg"], row["subs"]
    have = {r["platform"] for r in conn.execute("SELECT platform FROM treasure_keys WHERE user_id = ? AND day = ?", (user_id, day))}
    loc_now = location(conn, user_id)
    new = []
    if "fischer" not in have:
        fp = fischer_progress(conn, user_id, day, cfg, subs)
        if fp["have"] >= fp["need"] and _earn(conn, user_id, day, "fischer", loc_now, "auto", now):
            new.append("fischer")
    for platform in ("chesscom", "chesstempo"):
        if platform in have:
            continue
        if platform in subs:                      # replaced by a parent: more distinct Fischer Chess work instead
            fp = fischer_progress(conn, user_id, day, cfg, subs)
            need = cfg["fischer_n"] * (2 + subs.index(platform))
            if fp["distinct"] >= need and _earn(conn, user_id, day, platform, loc_now, "substitute", now):
                new.append(platform)
        elif platform == "chesstempo" and video_day(conn, user_id, day, cfg, subs):
            import lessons                        # a video day: the confirmed lesson earns the key
            if lessons.confirmed_on(conn, user_id, day) and _earn(conn, user_id, day, platform, loc_now, "video", now):
                new.append(platform)
        elif platform == "chesscom":
            if chesscom_games(conn, user_id, day):
                if _earn(conn, user_id, day, platform, loc_now, "game", now):
                    new.append(platform)
            else:
                ok = next((c for c in _claims(conn, user_id, day, "chesscom") if c["status"] == "approved"), None)
                if ok and _earn(conn, user_id, day, platform, ok["location"], "parent", now):
                    new.append(platform)
        elif len(_ct_confirmed(conn, user_id, day) & set(cfg["cats"])) >= ct_need(cfg):
            last = [c for c in _claims(conn, user_id, day, "chesstempo") if c["status"] == "approved"][-1]
            if _earn(conn, user_id, day, platform, last["location"], "parent", now):
                new.append(platform)
    keys = conn.execute("SELECT platform, location FROM treasure_keys WHERE user_id = ? AND day = ? "
                        "ORDER BY earned_at, rowid", (user_id, day)).fetchall()
    if len(keys) >= 3:       # one chest per player per day, kept where the final key was earned
        conn.execute("INSERT OR IGNORE INTO treasure_chests (user_id, day, location, unlocked_at) VALUES (?, ?, ?, ?)",
                     (user_id, day, keys[-1]["location"], _iso(now)))
    return new


def key_count(conn, user_id, day):
    return conn.execute("SELECT COUNT(*) FROM treasure_keys WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()[0]


# ---- cosmetics ----

AURAS = [("ember", "Ember glow", "#ff7a1a"), ("tide", "Tide shimmer", "#38b6ff"), ("leaf", "Leaf wisp", "#59d67a"),
         ("spark", "Spark halo", "#ffd93b"), ("mist", "Mist veil", "#c9a7ff"), ("star", "Starlight", "#ffffff")]
TRAILS = [("comet", "Comet trail", "In battles, your partner's attacks leave a glowing comet tail."),
          ("petals", "Petal trail", "In battles, your partner's attacks scatter flower petals that drift down."),
          ("bubbles", "Bubble trail", "In battles, your partner's attacks leave bubbles that float up and pop."),
          ("sparks", "Spark trail", "In battles, your partner's attacks throw off bright sparks."),
          ("stardust", "Stardust trail", "In battles, your partner's attacks leave twinkling stardust.")]
CATEGORIES = ("background", "aura", "trail")
CATEGORY_NAMES = {"background": "City background", "aura": "Partner aura", "trail": "Attack trail"}


def _hue(key):
    return sum(ord(c) * (i + 3) for i, c in enumerate(key)) % 360


def catalog():
    """Every cosmetic: [{key, kind, name, hue/color}]."""
    out = [{"key": f"bg:{k}", "kind": "background", "name": f"{p['name']} skyline", "city": p["name"], "hue": _hue(k)}
           for k, p in places().items()]
    out += [{"key": f"aura:{k}", "kind": "aura", "name": n, "color": c} for k, n, c in AURAS]
    out += [{"key": f"trail:{k}", "kind": "trail", "name": n, "desc": d} for k, n, d in TRAILS]
    return out


def preview_category(user_id, day):
    return random.Random(f"cat:{user_id}:{day}").choice(CATEGORIES)


def _fresh(item):
    """A stored reward with today's catalog fields (a description added later reaches old chests too)."""
    cur = next((i for i in catalog() if i["key"] == item.get("key")), None)
    return dict(item, **cur) if cur else item


def _pick_reward(conn, user_id, day, loc):
    owned = {r[0] for r in conn.execute("SELECT key FROM treasure_items WHERE user_id = ?", (user_id,))}
    cat = preview_category(user_id, day)
    items = catalog()
    rng = random.Random(f"reward:{user_id}:{day}")
    order = [cat] + [c for c in CATEGORIES if c != cat]
    for kind in order:
        pool = [i for i in items if i["kind"] == kind and i["key"] not in owned]
        if kind == "background" and any(i["key"] == f"bg:{loc}" for i in pool):
            pool = [i for i in pool if i["key"] == f"bg:{loc}"]       # the city's own skyline first
        if pool:
            return rng.choice(pool)
    return None


def open_chest(conn, user_id, day, now=None):
    """Open a day's chest once. A second open returns the same reward and records nothing new."""
    chest = conn.execute("SELECT * FROM treasure_chests WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()
    if not chest:
        raise TreasureError("This chest is still locked. Earn all three keys first.")
    if chest["opened_at"]:
        return {"reward": _fresh(json.loads(chest["reward"])) if chest["reward"] else None, "again": True, "day": day}
    reward = _pick_reward(conn, user_id, day, chest["location"])
    from team import members
    names = [m["name"] for m in members(conn, user_id)]
    cur = conn.execute("UPDATE treasure_chests SET opened_at = ?, reward = ?, team = ? WHERE user_id = ? AND day = ? AND opened_at IS NULL",
                       (_iso(now), json.dumps(reward) if reward else None, json.dumps(names), user_id, day))
    if cur.rowcount and reward:
        conn.execute("INSERT OR IGNORE INTO treasure_items (user_id, key, kind, name, earned_at, day, location) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (user_id, reward["key"], reward["kind"], reward["name"], _iso(now), day, chest["location"]))
    return {"reward": reward, "again": False, "day": day}


def equip(conn, user_id, key):
    """Wear an owned cosmetic. Never consumes it."""
    item = conn.execute("SELECT kind FROM treasure_items WHERE user_id = ? AND key = ?", (user_id, key)).fetchone()
    if not item:
        raise TreasureError("You have not earned that yet.")
    conn.execute("INSERT INTO treasure_equipped (user_id, kind, key) VALUES (?, ?, ?) "
                 "ON CONFLICT(user_id, kind) DO UPDATE SET key = excluded.key", (user_id, item["kind"], key))


def unequip(conn, user_id, kind):
    if kind not in CATEGORIES:
        raise TreasureError("Unknown keepsake type.")
    conn.execute("DELETE FROM treasure_equipped WHERE user_id = ? AND kind = ?", (user_id, kind))


def wearing(conn, user_id):
    cat = {i["key"]: i for i in catalog()}
    return {r["kind"]: cat[r["key"]] for r in conn.execute("SELECT kind, key FROM treasure_equipped WHERE user_id = ?", (user_id,))
            if r["key"] in cat}


# ---- the page's view ----

def _request_view(conn, user_id, day, cfg, subs, platform, team_names, have_key):
    claims = _claims(conn, user_id, day, platform) if platform != "fischer" else []
    pending = [c for c in claims if c["status"] == "pending"]
    returned = [c for c in claims if c["status"] == "returned"]
    out = {"platform": platform, "label": LABELS[platform], "teammate": team_names.get(platform),
           "confirmed": have_key, "substitute": platform in subs}
    if platform == "fischer":
        fp = fischer_progress(conn, user_id, day, cfg, subs)
        out.update(title="Review your games", have=fp["need"] if have_key else fp["have"], need=fp["need"], fallback=fp["fallback"],
                   text=f"Correct {fp['need']} different puzzles. Hints and retries are fine, and a replay counts once."
                        + (" You have fewer own-game puzzles left, so Puzzle Battle puzzles can fill the rest." if fp["fallback"] else ""))
    elif platform == "chesscom":
        auto = bool(chesscom_games(conn, user_id, day))
        out.update(title="Play one game", have=1 if have_key else 0, need=1, auto=auto,
                   text="Finish one rapid or classical game on Chess.com. A win, draw or loss counts.")
    elif video_day(conn, user_id, day, cfg, subs):
        import lessons
        lv = lessons.today_view(conn, user_id, day) or {}
        out.update(title="Watch today's video", have=1 if have_key else 0, need=1, video=True,
                   text=f"Today the ChessTempo key comes from Watch & Learn: watch “{lv.get('name', 'today’s lesson')}” "
                        "and tap I'm done. A parent confirms it.")
        out["summary"] = f"{out['title']} \u00b7 {out['have']}/{out['need']}"
        st = lv.get("status")
        out["status"] = "confirmed" if have_key else "waiting" if st == "pending" else "needs_review" if st == "returned" else "in_progress"
        out["note"] = lv.get("note") if st == "returned" else None
        out["claim"] = None
        return out
    else:
        done = _ct_confirmed(conn, user_id, day)
        waiting = {c2 for c in pending for c2 in c["payload"].get("categories", [])}
        cats = [{"key": k, "label": CT_CATEGORIES[k][0], "unit": CT_CATEGORIES[k][1], "need": cfg[f"{k}_n"],
                 "enabled": k in cfg["cats"], "done": k in done, "waiting": k in waiting and k not in done} for k in CT_CATEGORIES]
        need = ct_need(cfg)
        have_n = len(done & set(cfg["cats"]))
        out.update(title="Train two skills" if need == 2 else "Train a skill", have=need if have_key else min(have_n, need),
                   need=need, categories=cats,
                   text=f"Finish any {need} of the categories below on ChessTempo. The third is optional.")
    out["summary"] = f"{out['title']} \u00b7 {out['have']}/{out['need']}"
    out["status"] = "confirmed" if have_key else "waiting" if pending else "needs_review" if returned else "in_progress"
    out["note"] = returned[-1]["note"] if returned else None
    out["claim"] = pending[-1] if pending else None
    if out["substitute"]:
        fp = fischer_progress(conn, user_id, day, cfg, subs)
        out["replacement"] = (f"A parent replaced this key: solve {cfg['fischer_n']} more different puzzles "
                              f"({fp['distinct']}/{cfg['fischer_n'] * (2 + subs.index(platform))} today).")
    return out


def state(conn, user_id, now=None):
    """Everything the World Tour needs for today's treasure."""
    from team import slot_ids
    from pokedex import NAMES
    import lessons
    day = today(now)
    ensure_day(conn, user_id, day, now)
    lessons.ensure_day(conn, user_id, day, _iso(now))     # today's Watch & Learn lesson, picked once
    # Settle today and any older day that has a report, so a late approval or fresh work shows up.
    for d in {day} | {r[0] for r in conn.execute("SELECT DISTINCT day FROM treasure_claims WHERE user_id = ? UNION "
                                                 "SELECT DISTINCT day FROM lesson_days WHERE user_id = ? AND status IN "
                                                 "('pending', 'confirmed')", (user_id, user_id))}:
        refresh(conn, user_id, d, now)
    row = ensure_day(conn, user_id, day, now)
    cfg, subs = row["cfg"], row["subs"]
    ids = slot_ids(conn, user_id)
    team_names = {k: (NAMES[v - 1] if v else None) for k, v in ids.items()}
    keys = {r["platform"]: dict(r) for r in conn.execute("SELECT * FROM treasure_keys WHERE user_id = ? AND day = ?", (user_id, day))}
    reqs = [_request_view(conn, user_id, day, cfg, subs, p, team_names, p in keys) for p in PLATFORMS]
    chest = conn.execute("SELECT * FROM treasure_chests WHERE user_id = ? AND day = ?", (user_id, day)).fetchone()
    count = len(keys)
    pl = places()
    loc = location(conn, user_id)
    ready = [{"day": r["day"], "city": pl.get(r["location"], pl[HOME])["name"], "location": r["location"]}
             for r in conn.execute("SELECT day, location FROM treasure_chests WHERE user_id = ? AND opened_at IS NULL AND day < ? "
                                   "ORDER BY day", (user_id, day))]
    chest_state = "opened" if chest and chest["opened_at"] else "unlocked" if chest else "locked" if count == 2 else "none"
    cat = {i["key"]: i for i in catalog()}
    items = [dict(r, **{k: v for k, v in cat.get(r["key"], {}).items() if k in ("hue", "color", "city", "desc")})
             for r in conn.execute("SELECT key, kind, name, earned_at, day, location FROM treasure_items WHERE user_id = ? ORDER BY earned_at", (user_id,))]
    journal = [{"day": r["day"], "city": pl.get(r["location"], pl[HOME])["name"], "team": json.loads(r["team"] or "[]"),
                "reward": json.loads(r["reward"]) if r["reward"] else None}
               for r in conn.execute("SELECT day, location, team, reward FROM treasure_chests WHERE user_id = ? AND opened_at IS NOT NULL "
                                     "ORDER BY day DESC LIMIT 60", (user_id,))]
    return {"day": day, "location": dict(pl[loc]), "places": list(pl.values()), "keys": count, "requests": reqs,
            "chest": {"state": chest_state, "city": pl.get(chest["location"], pl[loc])["name"] if chest else None,
                      "reward": _fresh(json.loads(chest["reward"])) if chest and chest["reward"] else None,
                      "preview": CATEGORY_NAMES[preview_category(user_id, day)]},
            "ready": ready, "items": items, "wearing": wearing(conn, user_id), "journal": journal,
            "config": get_config(conn, user_id), "today_config": cfg, "pending": pending_claims(conn, user_id),
            "lesson": lessons.today_view(conn, user_id, day, _iso(now)), "video_day": video_day(conn, user_id, day, cfg, subs),
            "lesson_pending": lessons.pending(conn, user_id), "lessons": lessons.parent_view(conn, user_id, day),
            "team": team_names,
            "mates": [{"slot": m["slot"], "name": m["name"], "image": m["image"], "animated": f"/static/pokedex/anim/{m['id']}.gif"}
                      for m in __import__("team").members(conn, user_id)]}
