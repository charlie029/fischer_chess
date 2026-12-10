"""Legendary Challenge: catch a legendary Pokémon by a few days of effort.

It starts at the beginning of a Puzzle Battle when the opponent is a legendary the player has not
caught (a small chance each battle, see APPEAR_CHANCE; a legendary partner meets legendary foes
anyway). The battle itself is a normal, winnable one. A checklist of five tasks starts with a
3-day clock:

  1. finish a chess.com rapid game            (claimed by the player, confirmed by a parent)
  2. 3 ChessTempo puzzles right in a row      (claimed, confirmed by a parent)
  3. 3 ChessTempo endgames right in a row     (claimed, confirmed by a parent)
  4. train 4 ChessTempo openings              (claimed, confirmed by a parent)
  5. win a Puzzle Battle with no mistakes     (checked automatically from the battle)

ChessTempo and chess.com are not read by a script, so a parent's confirmation (the same PIN as the
ChessTempo long-think claims) is the check. When all five are confirmed the player can throw the
ball: a catch chance that rises on every miss, and the third try always catches. If the clock runs
out before all five are done, the legendary flies away and nothing is lost. Once all five are done
there is no clock: the legendary waits until the player throws.
"""

import os
import random
from datetime import datetime, timedelta, timezone

from pokedex import LEGENDARY, NAMES, rarity_of, sprite

APPEAR_CHANCE = float(os.environ.get("FISCHER_LEGENDARY_CHANCE", "0.05"))   # per battle, when no challenge is running
WINDOW = timedelta(days=3)
CATCH_CHANCES = (0.35, 0.65, 1.0)          # tries 1, 2, 3. The third always catches.

TASKS = [
    {"key": "rapid", "label": "Finish a chess.com rapid game", "kind": "claim", "hint": "Play it on chess.com"},
    {"key": "puzzle_streak", "label": "3 ChessTempo puzzles right in a row", "kind": "claim", "hint": "Tactics streak"},
    {"key": "endgame_streak", "label": "3 ChessTempo endgames right in a row", "kind": "claim", "hint": "Endgame streak"},
    {"key": "opening_train", "label": "Train 4 ChessTempo openings", "kind": "claim", "hint": "ChessTempo opening training"},
    {"key": "flawless", "label": "Win a Puzzle Battle with no mistakes", "kind": "auto", "hint": "Checked automatically"},
]
TASK_KEYS = [t["key"] for t in TASKS]
_FMT = "%Y-%m-%dT%H:%M:%SZ"


class LegendaryError(ValueError):
    """A request that can't be carried out. Safe to show a kid."""


def _now(now):
    return now or datetime.now(timezone.utc)


def _iso(dt):
    return dt.strftime(_FMT)


def _parse(s):
    return datetime.strptime(s, _FMT).replace(tzinfo=timezone.utc)


def _caught(conn, user_id, pokemon_id):
    return conn.execute("SELECT 1 FROM pokedex_catches WHERE user_id = ? AND pokemon_id = ? LIMIT 1",
                        (user_id, pokemon_id)).fetchone() is not None


def _task_rows(conn, quest_id):
    return {r["task"]: r for r in conn.execute("SELECT * FROM legendary_tasks WHERE quest_id = ?", (quest_id,))}


def _is_ready(conn, quest_id):
    rows = _task_rows(conn, quest_id)
    return all(rows.get(k) is not None and rows[k]["status"] == "confirmed" for k in TASK_KEYS)


def _active_row(conn, user_id, now=None):
    """The player's running challenge, after letting an overdue one fly away."""
    now = _now(now)
    row = conn.execute("SELECT * FROM legendary_quests WHERE user_id = ? AND status = 'active'", (user_id,)).fetchone()
    if row and now > _parse(row["expires_at"]) and not _is_ready(conn, row["id"]):
        conn.execute("UPDATE legendary_quests SET status = 'expired', resolved_at = ? WHERE id = ?", (_iso(now), row["id"]))
        return None
    return row


def has_active(conn, user_id, now=None):
    return _active_row(conn, user_id, now) is not None


def roll_appearance(conn, user_id, exclude=(), rng=random, now=None):
    """At battle start: maybe pick a legendary foe. Returns a Pokémon id or None."""
    if has_active(conn, user_id, now):
        return None
    pool = sorted(p for p in LEGENDARY if p not in set(exclude) and not _caught(conn, user_id, p))
    if not pool or rng.random() >= APPEAR_CHANCE:
        return None
    return rng.choice(pool)


def maybe_start(conn, user_id, foe_id, battle_id, now=None):
    """Start the challenge if this battle's foe is an uncaught legendary and none is running.
    Returns the quest state for the page, or None."""
    now = _now(now)
    if rarity_of(foe_id) != "legendary" or _caught(conn, user_id, foe_id) or has_active(conn, user_id, now):
        return None
    cur = conn.execute("INSERT INTO legendary_quests (user_id, pokemon_id, battle_id, started_at, expires_at) "
                       "VALUES (?, ?, ?, ?, ?)", (user_id, foe_id, battle_id, _iso(now), _iso(now + WINDOW)))
    for k in TASK_KEYS:
        conn.execute("INSERT INTO legendary_tasks (quest_id, task) VALUES (?, ?)", (cur.lastrowid, k))
    return quest_state(conn, user_id, now)


def quest_state(conn, user_id, now=None):
    """The running challenge for the page, or None."""
    now = _now(now)
    q = _active_row(conn, user_id, now)
    if not q:
        return None
    rows = _task_rows(conn, q["id"])
    tasks = [dict(t, status=rows[t["key"]]["status"], claimed_at=rows[t["key"]]["claimed_at"]) for t in TASKS]
    done = sum(t["status"] == "confirmed" for t in tasks)
    ready = done == len(TASKS)
    left = None if ready else max(0, int((_parse(q["expires_at"]) - now).total_seconds()))
    pid = q["pokemon_id"]
    return {"id": q["id"], "pokemon": {"id": pid, "name": NAMES[pid - 1], "image": sprite(pid), "animated": f"/static/pokedex/anim/{pid}.gif"},
            "started_at": q["started_at"], "expires_at": q["expires_at"], "seconds_left": left,
            "tasks": tasks, "done": done, "total": len(TASKS), "ready": ready, "tries": q["tries"],
            "next_chance": CATCH_CHANCES[min(q["tries"], len(CATCH_CHANCES) - 1)],
            "waiting": sum(t["status"] == "claimed" for t in tasks)}


def _need_quest(conn, user_id, now):
    q = _active_row(conn, user_id, now)
    if not q:
        raise LegendaryError("There is no legendary challenge right now.")
    return q


def claim_task(conn, user_id, task, now=None):
    """The player says they did a task. Nothing counts until a parent confirms it."""
    now = _now(now)
    q = _need_quest(conn, user_id, now)
    spec = next((t for t in TASKS if t["key"] == task), None)
    if not spec:
        raise LegendaryError("Unknown task.")
    if spec["kind"] != "claim":
        raise LegendaryError("That one is checked automatically.")
    row = _task_rows(conn, q["id"])[task]
    if row["status"] == "confirmed":
        raise LegendaryError("A parent already confirmed that one.")
    if row["status"] == "claimed":
        raise LegendaryError("Already sent. Waiting for a parent.")
    conn.execute("UPDATE legendary_tasks SET status = 'claimed', claimed_at = ?, resolved_at = NULL "
                 "WHERE quest_id = ? AND task = ?", (_iso(now), q["id"], task))
    return quest_state(conn, user_id, now)


def resolve_task(conn, user_id, task, approve, now=None):
    """A parent confirms or declines a claimed task (the caller checked the PIN)."""
    now = _now(now)
    q = _need_quest(conn, user_id, now)
    if task not in TASK_KEYS:
        raise LegendaryError("Unknown task.")
    row = _task_rows(conn, q["id"])[task]
    if row["status"] != "claimed":
        raise LegendaryError("That task is not waiting for a parent.")
    conn.execute("UPDATE legendary_tasks SET status = ?, resolved_at = ? WHERE quest_id = ? AND task = ?",
                 ("confirmed" if approve else "declined", _iso(now), q["id"], task))
    return quest_state(conn, user_id, now)


def confirm_all(conn, user_id, now=None):
    """A parent confirms every task that is waiting. Returns the quest state."""
    now = _now(now)
    q = _need_quest(conn, user_id, now)
    conn.execute("UPDATE legendary_tasks SET status = 'confirmed', resolved_at = ? WHERE quest_id = ? AND status = 'claimed'",
                 (_iso(now), q["id"]))
    return quest_state(conn, user_id, now)


def on_battle_won(conn, user_id, flawless, now=None):
    """A battle was won: a win with no mistakes ticks the automatic task."""
    if not flawless:
        return False
    now = _now(now)
    q = _active_row(conn, user_id, now)
    if not q:
        return False
    cur = conn.execute("UPDATE legendary_tasks SET status = 'confirmed', resolved_at = ? "
                       "WHERE quest_id = ? AND task = 'flawless' AND status != 'confirmed'", (_iso(now), q["id"]))
    return cur.rowcount > 0


def throw_ball(conn, user_id, rng=random, now=None):
    """Try to catch the legendary once all five tasks are confirmed."""
    now = _now(now)
    q = _need_quest(conn, user_id, now)
    if not _is_ready(conn, q["id"]):
        raise LegendaryError("Finish all five tasks first.")
    tries = q["tries"] + 1
    chance = CATCH_CHANCES[min(tries, len(CATCH_CHANCES)) - 1]
    caught = rng.random() < chance
    pid = q["pokemon_id"]
    if caught:
        conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) VALUES (?, ?, NULL, ?)",
                     (user_id, pid, user_id))
        conn.execute("UPDATE legendary_quests SET status = 'caught', tries = ?, resolved_at = ? WHERE id = ?",
                     (tries, _iso(now), q["id"]))
    else:
        conn.execute("UPDATE legendary_quests SET tries = ? WHERE id = ?", (tries, q["id"]))
    return {"caught": caught, "chance": chance, "tries": tries,
            "next_chance": None if caught else CATCH_CHANCES[min(tries, len(CATCH_CHANCES) - 1)],
            "pokemon": {"id": pid, "name": NAMES[pid - 1], "image": sprite(pid), "animated": f"/static/pokedex/anim/{pid}.gif"},
            "quest": None if caught else quest_state(conn, user_id, now)}
