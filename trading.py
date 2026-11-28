"""Pokémon card trading between Fischer Chess players.

A "card" is one row in pokedex_catches; its user_id is the current owner. A trade names
Pokémon species, not specific cards: the proposer offers up to MAX_PER_SIDE species to give
and asks for up to MAX_PER_SIDE in return (none = a gift). Nothing is locked while a trade is
pending. On accept, ownership is re-checked and every card moves in one transaction, so a
trade either completes fully or not at all.

There is no per-player login (the site has one shared password), so the player whose page
is open is the one acting. That matches how the rest of the app treats players.
"""

import sqlite3
from collections import Counter

from pokedex import NAMES, TOTAL, rarity_of, sprite

MAX_PER_SIDE = 3
MAX_PENDING_OUTGOING = 10


class TradeError(ValueError):
    """A trade request that can't be carried out. The message is safe to show a kid."""


def _user_id(conn, username):
    row = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if not row:
        raise TradeError(f"No player named {username}.")
    return row[0]


def _owned_counts(conn, user_id):
    return Counter({r[0]: r[1] for r in conn.execute(
        "SELECT pokemon_id, COUNT(*) FROM pokedex_catches WHERE user_id = ? GROUP BY pokemon_id",
        (user_id,))})


def _clean_ids(ids, label):
    if ids is None:
        ids = []
    if not isinstance(ids, list):
        raise TradeError(f"{label} must be a list of Pokémon.")
    out = []
    for i in ids:
        if isinstance(i, bool) or not isinstance(i, int) or not 1 <= i <= TOTAL:
            raise TradeError(f"{label} has an unknown Pokémon.")
        out.append(i)
    if len(out) > MAX_PER_SIDE:
        raise TradeError(f"You can trade at most {MAX_PER_SIDE} cards each way.")
    return out


def _missing(owned, wanted):
    """Species in `wanted` (a list, repeats allowed) that `owned` can't cover."""
    need = Counter(wanted)
    return [pid for pid, n in need.items() if owned.get(pid, 0) < n]


def _card(pid):
    return {"id": pid, "name": NAMES[pid - 1], "rarity": rarity_of(pid), "image": sprite(pid)}


def propose_trade(conn, proposer, responder, give_ids, get_ids, note=None):
    """Create a pending trade. Returns the new trade id. Caller commits."""
    proposer_id = _user_id(conn, proposer)
    responder_id = _user_id(conn, responder)
    if proposer_id == responder_id:
        raise TradeError("You can't trade with yourself.")
    give = _clean_ids(give_ids, "Your cards")
    get = _clean_ids(get_ids, "Their cards")
    if not give:
        raise TradeError("Pick at least one of your cards to offer.")
    if _missing(_owned_counts(conn, proposer_id), give):
        raise TradeError("You don't have all of those cards.")
    if _missing(_owned_counts(conn, responder_id), get):
        raise TradeError(f"{responder} doesn't have all of those cards.")
    pending = conn.execute("SELECT COUNT(*) FROM trades WHERE proposer_id = ? AND status = 'pending'",
                           (proposer_id,)).fetchone()[0]
    if pending >= MAX_PENDING_OUTGOING:
        raise TradeError(f"You already have {pending} offers waiting. Cancel one first.")
    note = (note or "").strip()[:140] or None
    cur = conn.execute("INSERT INTO trades (proposer_id, responder_id, note) VALUES (?, ?, ?)",
                       (proposer_id, responder_id, note))
    trade_id = cur.lastrowid
    conn.executemany("INSERT INTO trade_items (trade_id, side, pokemon_id) VALUES (?, ?, ?)",
                     [(trade_id, "give", p) for p in give] + [(trade_id, "get", p) for p in get])
    return trade_id


def _load(conn, trade_id):
    t = conn.execute("SELECT * FROM trades WHERE id = ?", (trade_id,)).fetchone()
    if not t:
        raise TradeError("That trade doesn't exist.")
    items = conn.execute("SELECT side, pokemon_id FROM trade_items WHERE trade_id = ? ORDER BY id",
                         (trade_id,)).fetchall()
    give = [r[1] for r in items if r[0] == "give"]
    get = [r[1] for r in items if r[0] == "get"]
    return t, give, get


def _resolve(conn, trade_id, status):
    conn.execute("UPDATE trades SET status = ?, resolved_at = CURRENT_TIMESTAMP WHERE id = ?",
                 (status, trade_id))


def _move_card(conn, trade_id, side, pokemon_id, from_id, to_id):
    """Move one card of this species. Gives away the newest copy, so a player keeps the
    first one they caught. Returns False if the owner no longer has one."""
    row = conn.execute("""SELECT id FROM pokedex_catches WHERE user_id = ? AND pokemon_id = ?
                          ORDER BY caught_at DESC, id DESC LIMIT 1""",
                       (from_id, pokemon_id)).fetchone()
    if not row:
        return False
    conn.execute("UPDATE pokedex_catches SET user_id = ? WHERE id = ?", (to_id, row[0]))
    conn.execute("""UPDATE trade_items SET catch_id = ? WHERE id = (
                      SELECT id FROM trade_items WHERE trade_id = ? AND side = ? AND pokemon_id = ?
                      AND catch_id IS NULL ORDER BY id LIMIT 1)""",
                 (row[0], trade_id, side, pokemon_id))
    return True


def accept_trade(conn, trade_id, username):
    """Accept a pending trade as `username` (must be the responder). Commits on success.

    Returns {"status": "accepted"} or {"status": "expired", "reason": ...} when someone no
    longer has a card the trade needs.
    """
    user_id = _user_id(conn, username)
    t, give, get = _load(conn, trade_id)
    if t["responder_id"] != user_id:
        raise TradeError("Only the player this offer was sent to can accept it.")
    if t["status"] != "pending":
        raise TradeError("This trade is already closed.")
    proposer_id, responder_id = t["proposer_id"], t["responder_id"]
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")  # no other write can slip in between check and move
        reason = None
        if _missing(_owned_counts(conn, proposer_id), give):
            reason = "The other player no longer has all the cards they offered."
        elif _missing(_owned_counts(conn, responder_id), get):
            reason = "You no longer have all the cards they asked for."
        if reason:
            _resolve(conn, trade_id, "expired")
            conn.commit()
            return {"status": "expired", "reason": reason}
        for pid in give:
            if not _move_card(conn, trade_id, "give", pid, proposer_id, responder_id):
                raise sqlite3.IntegrityError("card vanished mid-trade")
        for pid in get:
            if not _move_card(conn, trade_id, "get", pid, responder_id, proposer_id):
                raise sqlite3.IntegrityError("card vanished mid-trade")
        _resolve(conn, trade_id, "accepted")
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise TradeError("The trade couldn't be completed. Nothing was changed.")
    return {"status": "accepted"}


def decline_trade(conn, trade_id, username):
    user_id = _user_id(conn, username)
    t, _, _ = _load(conn, trade_id)
    if t["responder_id"] != user_id:
        raise TradeError("Only the player this offer was sent to can decline it.")
    if t["status"] != "pending":
        raise TradeError("This trade is already closed.")
    _resolve(conn, trade_id, "declined")


def cancel_trade(conn, trade_id, username):
    user_id = _user_id(conn, username)
    t, _, _ = _load(conn, trade_id)
    if t["proposer_id"] != user_id:
        raise TradeError("Only the player who made this offer can cancel it.")
    if t["status"] != "pending":
        raise TradeError("This trade is already closed.")
    _resolve(conn, trade_id, "cancelled")


def list_trades(conn, username, history_limit=20):
    """Pending incoming/outgoing offers plus recent closed trades for one player.

    Each pending trade carries `ready`: whether both sides still own the cards, so the page
    can warn before someone taps Accept.
    """
    user_id = _user_id(conn, username)
    names = {r[0]: r[1] for r in conn.execute("SELECT id, username FROM users")}
    owned_cache = {}

    def owned(uid):
        if uid not in owned_cache:
            owned_cache[uid] = _owned_counts(conn, uid)
        return owned_cache[uid]

    def shape(t):
        _, give, get = _load(conn, t["id"])
        out = {"id": t["id"], "status": t["status"], "note": t["note"],
               "created_at": t["created_at"], "resolved_at": t["resolved_at"],
               "proposer": names.get(t["proposer_id"], "?"),
               "responder": names.get(t["responder_id"], "?"),
               "give": [_card(p) for p in give], "get": [_card(p) for p in get]}
        if t["status"] == "pending":
            out["ready"] = not _missing(owned(t["proposer_id"]), give) and \
                not _missing(owned(t["responder_id"]), get)
        return out

    pending = conn.execute("""SELECT * FROM trades WHERE status = 'pending'
                              AND (proposer_id = ? OR responder_id = ?) ORDER BY id DESC""",
                           (user_id, user_id)).fetchall()
    closed = conn.execute("""SELECT * FROM trades WHERE status != 'pending'
                             AND (proposer_id = ? OR responder_id = ?)
                             ORDER BY resolved_at DESC, id DESC LIMIT ?""",
                          (user_id, user_id, history_limit)).fetchall()
    return {
        "incoming": [shape(t) for t in pending if t["responder_id"] == user_id],
        "outgoing": [shape(t) for t in pending if t["proposer_id"] == user_id],
        "history": [shape(t) for t in closed],
        "max_per_side": MAX_PER_SIDE,
    }


def tradeable_cards(conn, username):
    """The cards one player holds, grouped by species, for the trade picker."""
    user_id = _user_id(conn, username)
    owned = _owned_counts(conn, user_id)
    return [dict(_card(pid), count=n) for pid, n in sorted(owned.items())]
