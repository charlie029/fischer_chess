"""World Tour: a virtual journey that normal training moves forward.

The player travels a fixed, linear itinerary of real places (ITINERARY). Nothing here changes how
puzzles or battles work. Progress is derived from rows those features already write:

  +1 travel point  per personal-game puzzle solved correctly without a hint, once per puzzle
                   (retries after a wrong move are fine; a puzzle already solved before the stop
                   became active never counts again)
  +3 travel points per Puzzle Battle won

Only activity at or after the moment a stop became active counts, so history cannot complete the
tour, and a wrong answer or a lost battle takes nothing away. Lichess battle puzzles earn through
the battle win, so a player with no personal puzzles left can still travel.

When the points reach a stop's cost the stop is complete: its passport stamp and reward are granted
exactly once (the stamp's primary key is the guard) and the player may travel to the next stop.
Seattle is the start: its stamp is granted the first time the tour is opened and Olympic becomes
active at that moment.
"""

import json
import random
from datetime import datetime, timezone

import partner
from pokedex import NAMES, sprite

POINTS_PUZZLE = 1
POINTS_BATTLE = 3

# Destinations are configuration. Names, order, costs and rewards are product proposals.
ITINERARY = [
    {"key": "seattle", "name": "Seattle", "place": "Washington, USA", "region": "pnw",
     "lat": 47.6062, "lon": -122.3321, "cost": 0, "reward": {"type": "stamp"},
     "fact": "Seattle sits between Puget Sound and Lake Washington, with mountains on both horizons."},
    {"key": "olympic", "name": "Olympic National Park", "place": "Washington, USA", "region": "pnw",
     "lat": 47.9690, "lon": -123.4980, "cost": 20, "habitat": "forest",
     "reward": {"type": "catch", "pool": [43, 10, 16, 1], "label": "A forest Pokémon"},
     "fact": "Olympic National Park holds glaciers, a rugged Pacific coastline and one of the few "
             "temperate rain forests in the world."},
    {"key": "vancouver", "name": "Vancouver", "place": "British Columbia, Canada", "region": "pnw",
     "lat": 49.2827, "lon": -123.1207, "cost": 24,
     "reward": {"type": "food", "tactic": "fork", "size": "medium"},
     "fact": "Vancouver is a harbor city where the Pacific, the mountains and a huge city park "
             "all meet."},
]
_BY_KEY = {s["key"]: s for s in ITINERARY}
_FMT = "%Y-%m-%d %H:%M:%S"    # SQLite CURRENT_TIMESTAMP format, so times compare as text


class TourError(ValueError):
    """A request that can't be carried out. Safe to show a kid."""


def _now(now):
    return now or datetime.now(timezone.utc).strftime(_FMT)


def points_since(conn, user_id, since):
    """Travel points earned by training at or after `since` (see the module docstring)."""
    puzzles = conn.execute(
        """SELECT COUNT(DISTINCT a.puzzle_id) FROM puzzle_attempts a
           JOIN puzzles p ON p.id = a.puzzle_id
           WHERE a.user_id = ? AND p.lichess_id IS NULL AND a.correct = 1 AND a.hinted = 0
             AND a.created_at >= ?
             AND NOT EXISTS (SELECT 1 FROM puzzle_attempts b
                             WHERE b.user_id = a.user_id AND b.puzzle_id = a.puzzle_id
                               AND b.correct = 1 AND b.created_at < ?)""",
        (user_id, since, since)).fetchone()[0]
    battles = conn.execute("SELECT COUNT(*) FROM battles WHERE user_id = ? AND status = 'won' AND ended_at >= ?",
                           (user_id, since)).fetchone()[0]
    return puzzles * POINTS_PUZZLE + battles * POINTS_BATTLE


def _pokemon(pid):
    return {"id": pid, "name": NAMES[pid - 1], "image": sprite(pid), "animated": f"/static/pokedex/anim/{pid}.gif"}


def _grant(conn, user_id, stop, rng):
    """Give the stop's one-time reward. Returns a JSON-able summary."""
    spec = stop["reward"]
    if spec["type"] == "catch":
        owned = {r[0] for r in conn.execute("SELECT pokemon_id FROM pokedex_catches WHERE user_id = ?", (user_id,))}
        fresh = [p for p in spec["pool"] if p not in owned]
        pid = rng.choice(fresh or spec["pool"])
        conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                     (user_id, pid, user_id))
        from badges import check_badges     # a new catch can complete a Pokédex badge
        check_badges(conn, user_id)
        return {"type": "catch", "label": spec["label"], "pokemon": _pokemon(pid), "new": pid in fresh or not fresh}
    if spec["type"] == "food":
        food = partner.grant_food(conn, user_id, None, spec["tactic"], spec["size"])
        return {"type": "food", "label": f"{food['emoji']} {food['label']} food", "food": food}
    return {"type": "stamp", "label": "Passport stamp"}


def ensure_started(conn, user_id, now=None, rng=random):
    """First visit: stamp the start (Seattle) and make the next stop active."""
    if conn.execute("SELECT 1 FROM tour_progress WHERE user_id = ?", (user_id,)).fetchone():
        return
    now = _now(now)
    start = ITINERARY[0]
    conn.execute("INSERT OR IGNORE INTO tour_stamps (user_id, stop_key, earned_at, reward) VALUES (?, ?, ?, ?)",
                 (user_id, start["key"], now, '{"type": "stamp", "label": "Passport stamp"}'))
    conn.execute("INSERT INTO tour_progress (user_id, stop_index, activated_at, completed_at) VALUES (?, 1, ?, NULL)",
                 (user_id, now))


def _complete_if_due(conn, user_id, now, rng):
    row = conn.execute("SELECT * FROM tour_progress WHERE user_id = ?", (user_id,)).fetchone()
    if row["completed_at"]:
        return
    stop = ITINERARY[row["stop_index"]]
    if points_since(conn, user_id, row["activated_at"]) < stop["cost"]:
        return
    cur = conn.execute("INSERT OR IGNORE INTO tour_stamps (user_id, stop_key, earned_at, reward) VALUES (?, ?, ?, ?)",
                       (user_id, stop["key"], now, "{}"))
    if cur.rowcount:    # the stamp is the once-only guard: the reward is granted only with a new stamp
        conn.execute("UPDATE tour_stamps SET reward = ? WHERE user_id = ? AND stop_key = ?",
                     (json.dumps(_grant(conn, user_id, stop, rng)), user_id, stop["key"]))
    conn.execute("UPDATE tour_progress SET completed_at = ? WHERE user_id = ?", (now, user_id))


def travel(conn, user_id, now=None):
    """Move on to the next stop once the current one is complete."""
    now = _now(now)
    ensure_started(conn, user_id, now)
    _complete_if_due(conn, user_id, now, random)
    row = conn.execute("SELECT * FROM tour_progress WHERE user_id = ?", (user_id,)).fetchone()
    if not row["completed_at"]:
        raise TourError("Finish this stop first.")
    if row["stop_index"] + 1 >= len(ITINERARY):
        raise TourError("That was the last stop. More places are coming.")
    conn.execute("UPDATE tour_progress SET stop_index = stop_index + 1, activated_at = ?, completed_at = NULL "
                 "WHERE user_id = ?", (now, user_id))
    return state(conn, user_id, now)


def state(conn, user_id, now=None, rng=random):
    """The tour for the page. Opening it starts the tour and completes a stop that is due.
    The caller commits."""
    now = _now(now)
    ensure_started(conn, user_id, now, rng)
    _complete_if_due(conn, user_id, now, rng)
    prog = conn.execute("SELECT * FROM tour_progress WHERE user_id = ?", (user_id,)).fetchone()
    stamps = {r["stop_key"]: r for r in conn.execute("SELECT * FROM tour_stamps WHERE user_id = ?", (user_id,))}
    cur_i = prog["stop_index"]
    done_current = bool(prog["completed_at"])
    pts = points_since(conn, user_id, prog["activated_at"])
    stops = []
    for i, s in enumerate(ITINERARY):
        status = "completed" if s["key"] in stamps else ("current" if i == cur_i else "locked")
        d = {k: s[k] for k in ("key", "name", "place", "region", "lat", "lon", "cost", "fact")}
        d.update(index=i, status=status)
        if s["key"] in stamps:
            d["earned_at"] = stamps[s["key"]]["earned_at"]
            d["reward"] = json.loads(stamps[s["key"]]["reward"] or "{}")
        else:
            d["reward_preview"] = _preview(s)
        stops.append(d)
    cur = ITINERARY[cur_i]
    last = cur_i + 1 >= len(ITINERARY)
    return {"stops": stops, "current": cur["key"], "points": min(pts, cur["cost"]), "cost": cur["cost"],
            "arrived": done_current, "can_travel": done_current and not last,
            "next": None if last else ITINERARY[cur_i + 1]["name"],
            "finished": done_current and last, "stamps": len(stamps), "total": len(ITINERARY),
            "points_rules": {"puzzle": POINTS_PUZZLE, "battle": POINTS_BATTLE}}


def _preview(stop):
    r = stop["reward"]
    if r["type"] == "catch":
        return "Passport stamp + a forest Pokémon encounter"
    if r["type"] == "food":
        return "Passport stamp + a bag of partner food"
    return "Passport stamp"
