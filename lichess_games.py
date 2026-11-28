"""Who played the Lichess game a battle puzzle came from.

The puzzle database only gives a game id. The summary (players, ratings, date, opening, result)
comes from Lichess's public game export and is cached forever, since a finished game never
changes. A failed lookup is not cached, and never blocks play.
"""

import json
import re
import time
from datetime import datetime, timezone

import requests

_ID = re.compile(r"^[A-Za-z0-9]{8}$")
EXPORT_URL = "https://lichess.org/game/export/{id}"
_last_call = 0.0
MIN_GAP_SECS = 1.0      # Lichess asks API clients to make one request at a time, politely


def valid_id(game_id):
    return bool(_ID.match(game_id or ""))


def _player(p):
    user = p.get("user") or {}
    name = user.get("name") or ("Computer" if p.get("aiLevel") else "Anonymous")
    return {"name": name, "title": user.get("title"), "rating": p.get("rating")}


def summarize(game_id, data):
    """Pick out the few fields the page shows."""
    players = data.get("players") or {}
    winner = data.get("winner")
    result = {"white": "1-0", "black": "0-1"}.get(winner, "½-½" if data.get("status") in ("draw", "stalemate") else "*")
    created = data.get("createdAt")
    date = datetime.fromtimestamp(created / 1000, timezone.utc).strftime("%Y-%m-%d") if created else None
    return {"id": game_id, "white": _player(players.get("white") or {}), "black": _player(players.get("black") or {}),
            "speed": data.get("speed"), "rated": bool(data.get("rated")), "date": date,
            "opening": (data.get("opening") or {}).get("name"), "result": result,
            "url": f"https://lichess.org/{game_id}"}


def get_summary(conn, game_id, http=requests):
    """Cached summary, fetching it on first use. Returns None if Lichess can't be reached."""
    global _last_call
    row = conn.execute("SELECT summary FROM lichess_games WHERE id = ?", (game_id,)).fetchone()
    if row:
        return json.loads(row[0])
    wait = MIN_GAP_SECS - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()
    try:
        r = http.get(EXPORT_URL.format(id=game_id), timeout=8, headers={"Accept": "application/json"},
                     params={"pgnInJson": "false", "clocks": "false", "evals": "false",
                             "opening": "true", "moves": "false"})
        if r.status_code != 200:
            return None
        summary = summarize(game_id, r.json())
    except (requests.RequestException, ValueError):
        return None
    conn.execute("INSERT OR REPLACE INTO lichess_games (id, summary) VALUES (?, ?)",
                 (game_id, json.dumps(summary)))
    conn.commit()
    return summary
