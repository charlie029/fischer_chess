"""ChessTempo long-think claims for Fischer Chess.

ChessTempo can't be read by a script (it sits behind a Cloudflare bot check), so the kid
reports a long think himself: "I spent 10+ minutes on ChessTempo problem #N and solved it."
The claim waits as a sealed egg until a parent checks his ChessTempo stats page and
approves it; approval hatches the egg into a Pokémon and counts toward the Marathon
Thinker badge. Only Standard (untimed) tactics are meant to count; the form says so.
"""

import random
import re
import sqlite3

MIN_THINK_SECS = 10 * 60   # the whole point: reward a genuinely long think
MAX_THINK_SECS = 30 * 60   # longer usually means the puzzle was left open, not thought about

# A 10-minute think is a big effort, so the egg rolls on the "discovered attack" row of the
# first-try odds (45/38/14/3) with the deep-think preference for a not-yet-caught Pokémon.
CLAIM_DIFFICULTY = 2

_PROBLEM_RE = re.compile(r"^\d{1,12}$")
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")


class ClaimError(ValueError):
    """A claim the player or parent can fix; the message is shown on the page."""


def stats_url(chesstempo_username):
    return f"https://chesstempo.com/stats/{chesstempo_username}/" if chesstempo_username else None


def clean_username(raw):
    name = (raw or "").strip()
    if name and not _USERNAME_RE.match(name):
        raise ClaimError("That doesn't look like a ChessTempo username.")
    return name or None


def submit_claim(conn, user_id, problem_id, think_secs):
    """Create (or reopen a declined) claim. Caller commits. Returns the claim id."""
    problem_id = str(problem_id or "").strip().lstrip("#")
    if not _PROBLEM_RE.match(problem_id):
        raise ClaimError("Enter the ChessTempo problem number (digits only).")
    try:
        think_secs = int(think_secs)
    except (TypeError, ValueError):
        raise ClaimError("Enter how long you thought (minutes and seconds).")
    if think_secs < MIN_THINK_SECS:
        raise ClaimError("Long-think claims need at least 10 minutes. Keep going, you're building the habit!")
    if think_secs > MAX_THINK_SECS:
        raise ClaimError("Over 30 minutes usually means the puzzle was left open, so it doesn't count.")

    row = conn.execute("SELECT id, status FROM chesstempo_claims WHERE user_id = ? AND problem_id = ?",
                       (user_id, problem_id)).fetchone()
    if row and row["status"] in ("pending", "approved"):
        raise ClaimError(f"Problem #{problem_id} is already {row['status']}.")
    if row:  # declined before: let him claim again with a corrected time
        conn.execute("""UPDATE chesstempo_claims SET status = 'pending', think_secs = ?,
                        created_at = CURRENT_TIMESTAMP, resolved_at = NULL WHERE id = ?""",
                     (think_secs, row["id"]))
        return row["id"]
    try:
        cur = conn.execute("INSERT INTO chesstempo_claims (user_id, problem_id, think_secs) VALUES (?, ?, ?)",
                           (user_id, problem_id, think_secs))
    except sqlite3.IntegrityError:
        raise ClaimError(f"Problem #{problem_id} is already claimed.")
    return cur.lastrowid


def _pending(conn, claim_id, user_id):
    row = conn.execute("SELECT * FROM chesstempo_claims WHERE id = ? AND user_id = ?",
                       (claim_id, user_id)).fetchone()
    if not row:
        raise ClaimError("Claim not found.")
    if row["status"] != "pending":
        raise ClaimError(f"That claim is already {row['status']}.")
    return row


def approve_claim(conn, claim_id, user_id, rng=random):
    """Hatch the claim's egg. Caller commits. Returns the catch dict."""
    from pokedex import FIRST_TRY_ODDS, RARITY_ORDER, RARITY_POOLS, DEEP_THINK_PREFER_NEW, NAMES, sprite
    _pending(conn, claim_id, user_id)
    caught = {r[0] for r in conn.execute(
        "SELECT DISTINCT pokemon_id FROM pokedex_catches WHERE user_id = ?", (user_id,))}
    rarity = rng.choices(RARITY_ORDER, weights=FIRST_TRY_ODDS[CLAIM_DIFFICULTY], k=1)[0]
    pool = sorted(RARITY_POOLS[rarity])
    unseen = [p for p in pool if p not in caught]
    if unseen and rng.random() < DEEP_THINK_PREFER_NEW:
        pool = unseen
    pid = rng.choice(pool)
    # puzzle_id NULL: not a Fischer puzzle (NULLs don't collide on the unique key).
    cur = conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, puzzle_id, caught_by) "
                       "VALUES (?, ?, NULL, ?)", (user_id, pid, user_id))
    conn.execute("""UPDATE chesstempo_claims SET status = 'approved', catch_id = ?, pokemon_id = ?,
                    resolved_at = CURRENT_TIMESTAMP WHERE id = ?""", (cur.lastrowid, pid, claim_id))
    return {"id": pid, "name": NAMES[pid - 1], "rarity": rarity, "image": sprite(pid),
            "new": pid not in caught}


def decline_claim(conn, claim_id, user_id):
    _pending(conn, claim_id, user_id)
    conn.execute("UPDATE chesstempo_claims SET status = 'declined', resolved_at = CURRENT_TIMESTAMP "
                 "WHERE id = ?", (claim_id,))


def approved_count(conn, user_id):
    return conn.execute("SELECT COUNT(*) FROM chesstempo_claims WHERE user_id = ? AND status = 'approved'",
                        (user_id,)).fetchone()[0]


def list_claims(conn, user_id, limit=30):
    from pokedex import NAMES, rarity_of, sprite
    rows = conn.execute("""SELECT id, problem_id, think_secs, status, pokemon_id, created_at, resolved_at
                           FROM chesstempo_claims WHERE user_id = ?
                           ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC, id DESC
                           LIMIT ?""", (user_id, limit)).fetchall()
    out = []
    for r in rows:
        c = dict(r)
        pid = c.pop("pokemon_id")
        c["pokemon"] = ({"id": pid, "name": NAMES[pid - 1], "rarity": rarity_of(pid), "image": sprite(pid)}
                        if pid else None)
        out.append(c)
    return out
