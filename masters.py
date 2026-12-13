"""World Tour: masters around the world give requests that normal training completes.

Nothing here changes how puzzles or battles work. Every request is counted from rows those features
already write, and only activity at or after the moment the player accepted the request counts, so
history cannot complete anything and a wrong answer or a lost battle takes nothing away.

A request is one of five kinds (see KINDS). Puzzle kinds count distinct puzzles solved correctly
without a hint that the player had not already solved before accepting. The player holds at most
MAX_ACTIVE requests at once. Finishing a request pays its reward exactly once (the completed_at
guard in the UPDATE is the once-only latch). Finishing both of a master's requests earns that
master's passport seal (tour_stamps' primary key is its guard).

Some masters are hidden. They show as a "?" on the map with a hint until the player's own training
unlocks them (the `hidden` field). Unlock conditions only ever grow, so they are computed, not stored.
"""

import json
import random
from datetime import datetime, timezone

import core_tactics
import partner
from pokedex import LEGENDARY, NAMES, sprite

MAX_ACTIVE = 3
_FMT = "%Y-%m-%d %H:%M:%S"    # SQLite CURRENT_TIMESTAMP format, so times compare as text

KINDS = {"puzzles", "firsttry", "tactic", "battles", "flawless"}


def _req(kind, n, tactic=None):
    return {"kind": kind, "n": n, "tactic": tactic}


def _m(key, name, field, place, lat, lon, fact, say, requests, pool, food, hidden=None):
    """food: (tactic, size) rewarded by the first request. pool: Pokémon the second request can catch."""
    return {"key": key, "name": name, "field": field, "place": place, "lat": lat, "lon": lon, "fact": fact,
            "say": say, "requests": requests, "pool": pool, "food": food, "hidden": hidden}


# Masters are configuration. Names, places, counts and rewards are product proposals.
MASTERS = [
    _m("fischer", "Bobby Fischer", "Chess", "Chicago, USA", 41.8781, -87.6298,
       "Bobby Fischer was born in Chicago in 1943 and became world chess champion in 1972.",
       "Show me you can find the best move.", [_req("puzzles", 5), _req("battles", 2)],
       [52, 81, 109, 100], ("fork", "small")),
    _m("capablanca", "José Raúl Capablanca", "Chess", "Havana, Cuba", 23.1136, -82.3666,
       "Capablanca was born in Havana in 1888. He was world champion and played so simply and clearly that chess looked easy.",
       "Keep it simple. Spot the pins.", [_req("tactic", 3, "pin"), _req("battles", 1)],
       [116, 54, 98, 114], ("pin", "small")),
    _m("tal", "Mikhail Tal", "Chess", "Riga, Latvia", 56.9496, 24.1052,
       "Mikhail Tal, the Magician from Riga, won the world title in 1960 at age 23 with wild attacks.",
       "Forks are my favorite trick.", [_req("tactic", 3, "fork"), _req("battles", 1)],
       [124, 87, 131, 86], ("fork", "small")),
    _m("anand", "Viswanathan Anand", "Chess", "Chennai, India", 13.0827, 80.2707,
       "Viswanathan Anand grew up in Chennai, became a five-time world champion and made chess hugely popular in India.",
       "Fast and accurate. That is the way.", [_req("puzzles", 8), _req("firsttry", 3)],
       [37, 77, 126, 4], ("general", "small")),
    _m("hou", "Hou Yifan", "Chess", "Xinghua, China", 32.9333, 119.8333,
       "Hou Yifan was born in Xinghua and became the youngest Women's World Chess Champion at age 16.",
       "Think before you move.", [_req("tactic", 3, "pin"), _req("firsttry", 5)],
       [69, 70, 43, 102], ("pin", "medium")),
    _m("cleopatra", "Cleopatra", "Queen of Egypt", "Alexandria, Egypt", 31.2001, 29.9187,
       "Cleopatra ruled Egypt from Alexandria. She was a clever leader who spoke many languages.",
       "A good ruler never stops learning.", [_req("puzzles", 6), _req("battles", 1)],
       [27, 50, 104, 105], ("general", "small")),
    _m("mandela", "Nelson Mandela", "Peacemaker", "Mvezo, South Africa", -31.9565, 28.3988,
       "Nelson Mandela was born in the village of Mvezo in 1918. He worked for fairness for everyone and became South Africa's president.",
       "Keep going, even when it is hard.", [_req("puzzles", 5), _req("battles", 2)],
       [111, 128, 115, 84], ("general", "small")),
    _m("ramanujan", "Srinivasa Ramanujan", "Mathematician", "Erode, India", 11.3410, 77.7172,
       "Srinivasa Ramanujan was born in Erode in 1887. He taught himself and found amazing patterns in numbers.",
       "Patterns are everywhere. Look closely.", [_req("firsttry", 6), _req("tactic", 2, "skewer")],
       [63, 96, 79, 64], ("skewer", "small")),
    _m("hokusai", "Katsushika Hokusai", "Artist", "Edo (Tokyo), Japan", 35.6762, 139.6503,
       "Hokusai painted The Great Wave off Kanagawa and kept getting better at drawing until he was almost 90.",
       "Practice a little every day.", [_req("puzzles", 6), _req("tactic", 2, "discovered")],
       [129, 118, 54, 72], ("discovered", "small")),
    _m("leonardo", "Leonardo da Vinci", "Artist and inventor", "Vinci, Italy", 43.7867, 10.9253,
       "Leonardo da Vinci was born near Vinci in 1452. He painted the Mona Lisa and sketched flying machines.",
       "Look at it from every side.", [_req("tactic", 4, "fork"), _req("puzzles", 8)],
       [132, 137, 133, 122], ("fork", "medium")),
    _m("curie", "Marie Curie", "Scientist", "Warsaw, Poland", 52.2297, 21.0122,
       "Marie Curie was born in Warsaw. She was the first person to win Nobel Prizes in two different sciences.",
       "Careful work, one step at a time.", [_req("puzzles", 10), _req("battles", 2)],
       [25, 100, 81, 125], ("general", "medium")),
    _m("kjohnson", "Katherine Johnson", "Mathematician at NASA", "White Sulphur Springs, USA", 37.7940, -80.2979,
       "Katherine Johnson grew up in West Virginia. She did the math for NASA's first trips to space.",
       "Check your work. Then check it again.", [_req("firsttry", 8), _req("puzzles", 5)],
       [12, 16, 21, 17], ("general", "small")),
    _m("kahlo", "Frida Kahlo", "Painter", "Coyoacán, Mexico", 19.3467, -99.1617,
       "Frida Kahlo was born and lived in Coyoacán, in Mexico City. She painted bold, colorful self-portraits.",
       "Find the piece with nowhere to go.", [_req("puzzles", 6), _req("tactic", 2, "trapped")],
       [46, 43, 102, 114], ("trapped", "small")),
    _m("santos", "Alberto Santos-Dumont", "Aviator", "Palmira, Brazil", -21.4586, -43.5469,
       "Alberto Santos-Dumont was born in Brazil in 1873. He built airships and flew one of the first airplanes in Paris.",
       "Dream big. Then build it.", [_req("puzzles", 6), _req("battles", 2)],
       [21, 16, 83, 84], ("general", "small")),
    _m("hillary", "Edmund Hillary", "Explorer", "Auckland, New Zealand", -36.8485, 174.7633,
       "Edmund Hillary, from Auckland, was one of the first two people to reach the top of Mount Everest in 1953.",
       "Big mountains, one step at a time.", [_req("puzzles", 10), _req("battles", 3)],
       [90, 86, 87, 91], ("general", "medium")),
    # Hidden chess masters: they unlock from the player's own training (the `hidden` field).
    _m("rozman", "Levy Rozman", "Chess teacher", "Brooklyn, USA", 40.6782, -73.9442,
       "Levy Rozman, known as GothamChess, teaches chess to millions of people online from New York City.",
       "Welcome to the club. Let us train.", [_req("puzzles", 10), _req("tactic", 3, "hanging")],
       [39, 52, 108, 143], ("hanging", "medium"),
       hidden={"kind": "seals", "n": 3, "hint": "Earn 3 passport seals."}),
    _m("nakamura", "Hikaru Nakamura", "Chess", "Hirakata, Japan", 34.8143, 135.6495,
       "Hikaru Nakamura was born in Hirakata, Japan. He became a grandmaster at 15 and is famous for lightning-fast chess.",
       "Speed matters. Accuracy matters more.", [_req("firsttry", 10), _req("battles", 3)],
       [106, 107, 66, 67], ("general", "medium"),
       hidden={"kind": "flawless", "n": 3, "hint": "Win 3 Puzzle Battles without losing any HP."}),
    _m("ding", "Ding Liren", "Chess", "Wenzhou, China", 27.9938, 120.6994,
       "Ding Liren, from Wenzhou, won the world title in 2023 and once played over 100 games in a row without a loss.",
       "Stay calm. Take your time.", [_req("puzzles", 12), _req("firsttry", 8)],
       [64, 97, 122, 96], ("general", "medium"),
       hidden={"kind": "deep", "n": 10, "hint": "Solve 10 puzzles on the first try after thinking for 10 seconds or more."}),
    _m("kasparov", "Garry Kasparov", "Chess", "Baku, Azerbaijan", 40.4093, 49.8671,
       "Garry Kasparov was born in Baku in 1963 and became the youngest undisputed world champion, at age 22.",
       "Only the bold move up.", [_req("battles", 4), _req("tactic", 4, "skewer")],
       [126, 59, 58, 78], ("skewer", "large"),
       hidden={"kind": "seals", "n": 8, "hint": "Earn 8 passport seals."}),
    _m("carlsen", "Magnus Carlsen", "Chess", "Tønsberg, Norway", 59.2675, 10.4076,
       "Magnus Carlsen was born in Tønsberg and became a grandmaster at 13. He was world champion from 2013 to 2023.",
       "You made it. Show me your best.", [_req("puzzles", 15), _req("flawless", 2)],
       [147, 148, 131, 142], ("fork", "large"),
       hidden={"kind": "elite", "n": 4,
               "hint": "Earn the seals of Kasparov, Ding Liren and Hikaru Nakamura, and catch a legendary Pokémon.",
               "needs": ["kasparov", "ding", "nakamura"]}),
]
_BY_KEY = {m["key"]: m for m in MASTERS}
_AVATAR = "/static/masters/{}.png"


class TourError(ValueError):
    """A request that can't be carried out. Safe to show a kid."""


def _now(now):
    return now or datetime.now(timezone.utc).strftime(_FMT)


def request_key(master_key, idx):
    return f"{master_key}:{idx}"


def _lookup(rkey):
    mk, _, i = (rkey or "").partition(":")
    m = _BY_KEY.get(mk)
    if not m or not i.isdigit() or int(i) >= len(m["requests"]):
        raise TourError("There is no such request.")
    return m, int(i), m["requests"][int(i)]


def label(req):
    n, kind = req["n"], req["kind"]
    s = "" if n == 1 else "s"
    if kind == "puzzles":
        return f"Solve {n} puzzle{s}"
    if kind == "firsttry":
        return f"Solve {n} puzzle{s} on the first try"
    if kind == "tactic":
        return f"Solve {n} {core_tactics.LABELS[req['tactic']].lower()} puzzle{s}"
    if kind == "battles":
        return f"Win {n} Puzzle Battle{s}"
    return f"Win {n} Puzzle Battle{s} without losing any HP"


# ---- counting (derived from rows the training features already write) ----

def _solved_puzzles(conn, user_id, since, first_try=False):
    """(puzzle_id, tactics) for puzzles solved correctly without a hint at or after `since` that the
    player had not already solved before `since`."""
    return conn.execute(
        f"""SELECT a.puzzle_id, p.tactics FROM puzzle_attempts a JOIN puzzles p ON p.id = a.puzzle_id
            WHERE a.user_id = ? AND a.correct = 1 AND a.hinted = 0 AND a.created_at >= ?
              {"AND a.attempt_no = 1" if first_try else ""}
              AND NOT EXISTS (SELECT 1 FROM puzzle_attempts b WHERE b.user_id = a.user_id
                              AND b.puzzle_id = a.puzzle_id AND b.correct = 1 AND b.created_at < ?)
            GROUP BY a.puzzle_id""", (user_id, since, since)).fetchall()


def _battles_won(conn, user_id, since):
    return conn.execute("SELECT state FROM battles WHERE user_id = ? AND status = 'won' AND ended_at >= ?",
                        (user_id, since)).fetchall()


def _is_flawless(state_json):
    try:
        me = json.loads(state_json or "{}").get("me") or {}
        return bool(me) and me["cur_hp"] >= me["hp"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def count(conn, user_id, req, since):
    kind = req["kind"]
    if kind == "puzzles":
        return len(_solved_puzzles(conn, user_id, since))
    if kind == "firsttry":
        return len(_solved_puzzles(conn, user_id, since, first_try=True))
    if kind == "tactic":
        return sum(1 for r in _solved_puzzles(conn, user_id, since) if req["tactic"] in core_tactics.of_puzzle(r["tactics"]))
    rows = _battles_won(conn, user_id, since)
    if kind == "battles":
        return len(rows)
    return sum(1 for r in rows if _is_flawless(r["state"]))


# ---- hidden masters ----

def _seal_keys(conn, user_id):
    return {r[0] for r in conn.execute("SELECT stop_key FROM tour_stamps WHERE user_id = ?", (user_id,))}


def _unlock_progress(conn, user_id, rule, started, seals):
    """(have, need) toward a hidden master's unlock."""
    kind, need = rule["kind"], rule["n"]
    if kind == "seals":
        return len(seals), need
    if kind == "flawless":
        return min(need, sum(1 for r in _battles_won(conn, user_id, started) if _is_flawless(r["state"]))), need
    if kind == "deep":
        have = conn.execute("SELECT COUNT(*) FROM puzzle_attempts WHERE user_id = ? AND deep_think = 1 AND created_at >= ?",
                            (user_id, started)).fetchone()[0]
        return min(need, have), need
    legend = conn.execute(f"SELECT COUNT(*) FROM pokedex_catches WHERE user_id = ? AND caught_at >= ? "
                          f"AND pokemon_id IN ({','.join(str(i) for i in sorted(LEGENDARY))})",
                          (user_id, started)).fetchone()[0] > 0
    have = sum(1 for k in rule["needs"] if k in seals) + (1 if legend else 0)
    return have, need


def is_unlocked(conn, user_id, master, started, seals):
    if not master["hidden"]:
        return True
    have, need = _unlock_progress(conn, user_id, master["hidden"], started, seals)
    return have >= need


# ---- rewards ----

def _pokemon(pid):
    return {"id": pid, "name": NAMES[pid - 1], "image": sprite(pid), "animated": f"/static/pokedex/anim/{pid}.gif"}


def _reward_spec(master, idx):
    """Request 0 pays partner food, request 1 pays a themed Pokémon."""
    if idx == 0:
        return {"type": "food", "tactic": master["food"][0], "size": master["food"][1]}
    return {"type": "catch", "pool": master["pool"]}


def _grant(conn, user_id, spec, rng):
    if spec["type"] == "catch":
        owned = {r[0] for r in conn.execute("SELECT pokemon_id FROM pokedex_catches WHERE user_id = ?", (user_id,))}
        fresh = [p for p in spec["pool"] if p not in owned]
        pid = rng.choice(fresh or spec["pool"])
        conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                     (user_id, pid, user_id))
        from badges import check_badges     # a new catch can complete a Pokédex badge
        check_badges(conn, user_id)
        return {"type": "catch", "pokemon": _pokemon(pid), "new": pid in fresh}
    food = partner.grant_food(conn, user_id, None, spec["tactic"], spec["size"])
    return {"type": "food", "label": f"{food['emoji']} {food['label']} food", "food": food}


def _preview(spec):
    return "A partner food bag" if spec["type"] == "food" else "A Pokémon encounter"


# ---- state machine ----

def ensure_started(conn, user_id, now):
    conn.execute("INSERT OR IGNORE INTO tour_player (user_id, started_at) VALUES (?, ?)", (user_id, now))
    return conn.execute("SELECT started_at FROM tour_player WHERE user_id = ?", (user_id,)).fetchone()[0]


def _rows(conn, user_id):
    return {r["request_key"]: r for r in conn.execute("SELECT * FROM tour_requests WHERE user_id = ?", (user_id,))}


def _settle(conn, user_id, now, rng, started):
    """Complete due requests, then award seals. Returns what happened, for the caller's toast."""
    done = []
    for rkey, row in _rows(conn, user_id).items():
        if row["completed_at"]:
            continue
        m, idx, req = _lookup(rkey)
        if count(conn, user_id, req, row["accepted_at"]) < req["n"]:
            continue
        cur = conn.execute("UPDATE tour_requests SET completed_at = ?, reward = '{}' "
                           "WHERE user_id = ? AND request_key = ? AND completed_at IS NULL", (now, user_id, rkey))
        if cur.rowcount:    # the latch: only the call that flips completed_at pays
            reward = _grant(conn, user_id, _reward_spec(m, idx), rng)
            conn.execute("UPDATE tour_requests SET reward = ? WHERE user_id = ? AND request_key = ?",
                         (json.dumps(reward), user_id, rkey))
            done.append(rkey)
    finished = {r["request_key"] for r in conn.execute(
        "SELECT request_key FROM tour_requests WHERE user_id = ? AND completed_at IS NOT NULL", (user_id,))}
    sealed = []
    for m in MASTERS:
        if all(request_key(m["key"], i) in finished for i in range(len(m["requests"]))):
            cur = conn.execute("INSERT OR IGNORE INTO tour_stamps (user_id, stop_key, earned_at, reward) VALUES (?, ?, ?, ?)",
                               (user_id, m["key"], now, '{"type": "stamp"}'))
            if cur.rowcount:
                sealed.append(m["key"])
    return done, sealed


def accept(conn, user_id, rkey, now=None):
    now = _now(now)
    started = ensure_started(conn, user_id, now)
    m, idx, req = _lookup(rkey)
    seals = _seal_keys(conn, user_id)
    if not is_unlocked(conn, user_id, m, started, seals):
        raise TourError("You have not met this master yet.")
    rows = _rows(conn, user_id)
    if rkey in rows:
        raise TourError("You already have this request." if not rows[rkey]["completed_at"] else "You already finished this request.")
    if sum(1 for r in rows.values() if not r["completed_at"]) >= MAX_ACTIVE:
        raise TourError(f"You can have {MAX_ACTIVE} requests at a time. Finish or drop one first.")
    conn.execute("INSERT INTO tour_requests (user_id, request_key, accepted_at) VALUES (?, ?, ?)", (user_id, rkey, now))
    return state(conn, user_id, now)


def abandon(conn, user_id, rkey, now=None):
    now = _now(now)
    _lookup(rkey)
    row = conn.execute("SELECT completed_at FROM tour_requests WHERE user_id = ? AND request_key = ?",
                       (user_id, rkey)).fetchone()
    if not row:
        raise TourError("You do not have this request.")
    if row["completed_at"]:
        raise TourError("That request is already finished.")
    conn.execute("DELETE FROM tour_requests WHERE user_id = ? AND request_key = ? AND completed_at IS NULL", (user_id, rkey))
    return state(conn, user_id, now)


def mark_seen(conn, user_id, now=None):
    conn.execute("UPDATE tour_requests SET seen = 1 WHERE user_id = ? AND completed_at IS NOT NULL", (user_id,))
    return state(conn, user_id, now)


def state(conn, user_id, now=None, rng=random):
    """The tour for the page. Opening it starts the tour and settles whatever is due. The caller commits."""
    now = _now(now)
    started = ensure_started(conn, user_id, now)
    done, sealed = _settle(conn, user_id, now, rng, started)
    rows = _rows(conn, user_id)
    seals = {r["stop_key"]: r for r in conn.execute("SELECT * FROM tour_stamps WHERE user_id = ?", (user_id,))}
    masters = []
    for i, m in enumerate(MASTERS):
        base = {"lat": m["lat"], "lon": m["lon"], "hidden": bool(m["hidden"])}
        if not is_unlocked(conn, user_id, m, started, set(seals)):
            have, need = _unlock_progress(conn, user_id, m["hidden"], started, set(seals))
            masters.append(dict(base, key=f"secret{i}", name="???", status="locked", place="A hidden master",
                                hint=m["hidden"]["hint"], have=have, need=need))
            continue
        reqs = []
        for j, req in enumerate(m["requests"]):
            rk, row = request_key(m["key"], j), rows.get(request_key(m["key"], j))
            spec = _reward_spec(m, j)
            d = {"key": rk, "label": label(req), "need": req["n"], "kind": req["kind"], "preview": _preview(spec)}
            if not row:
                d.update(state="available", have=0)
            elif row["completed_at"]:
                d.update(state="done", have=req["n"], reward=json.loads(row["reward"] or "{}"), unseen=not row["seen"])
            else:
                d.update(state="active", have=min(req["n"], count(conn, user_id, req, row["accepted_at"])))
            reqs.append(d)
        masters.append(dict(base, key=m["key"], name=m["name"], field=m["field"], place=m["place"], fact=m["fact"],
                            say=m["say"], avatar=_AVATAR.format(m["key"]), requests=reqs,
                            status="sealed" if m["key"] in seals else "open",
                            sealed_at=seals[m["key"]]["earned_at"] if m["key"] in seals else None))
    active = sum(1 for r in rows.values() if not r["completed_at"])
    return {"masters": masters, "active": active, "max_active": MAX_ACTIVE, "seals": len(seals),
            "total": len(MASTERS), "completed_now": done, "sealed_now": sealed,
            "unseen": any(rq.get("unseen") for mm in masters for rq in mm.get("requests", []))}
