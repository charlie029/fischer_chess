"""Three team slots: Fischer Chess, Chess.com and ChessTempo (v2.0).

The Fischer Chess slot is the existing partner (partner_active), so its progress is untouched.
The other two slots live in team_slots. A Pokémon sits in one slot at a time, and its growth
(partner_xp, partner_tactic_xp) belongs to the Pokémon, never to the slot, so moving it between
slots resets nothing and moves no XP. Every slot may be empty.
"""

import combos
import partner as partner_mod
from pokedex import NAMES

SLOTS = [  # (key, label, icon): each slot has its own icon as well as a label
    ("fischer", "Fischer Chess", "\u265f"),
    ("chesscom", "Chess.com", "\u23f1"),
    ("chesstempo", "ChessTempo", "\U0001f3af"),
]
SLOT_KEYS = [s[0] for s in SLOTS]


class TeamError(ValueError):
    """A team change that can't be made. Safe to show a kid."""


def _fischer_id(conn, user_id):
    p = partner_mod.get_partner(conn, user_id)
    return p["pokemon_id"] if p else None


def slot_ids(conn, user_id):
    """{slot: pokemon_id or None}. A slot whose Pokémon is no longer owned (a trade) reads as empty."""
    out = {"fischer": _fischer_id(conn, user_id), "chesscom": None, "chesstempo": None}
    for r in conn.execute("SELECT slot, pokemon_id FROM team_slots WHERE user_id = ?", (user_id,)):
        if r["slot"] in out and partner_mod._owned(conn, user_id, r["pokemon_id"]):
            out[r["slot"]] = r["pokemon_id"]
    return out


def members(conn, user_id):
    """The filled slots, lead (Fischer Chess) first, each as partner.describe plus its slot."""
    ids = slot_ids(conn, user_id)
    out = []
    for key, label, icon in SLOTS:
        if ids[key]:
            out.append(dict(partner_mod.describe(conn, user_id, ids[key]), slot=key, slot_label=label, slot_icon=icon))
    return out


def in_battle(conn, user_id):
    return conn.execute("SELECT 1 FROM battles WHERE user_id = ? AND status = 'active' LIMIT 1", (user_id,)).fetchone() is not None


def _put(conn, user_id, slot, pokemon_id):
    if slot == "fischer":
        if pokemon_id is None:
            conn.execute("DELETE FROM partner_active WHERE user_id = ?", (user_id,))
        else:
            conn.execute("INSERT INTO partner_active (user_id, pokemon_id) VALUES (?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET pokemon_id = excluded.pokemon_id", (user_id, pokemon_id))
    elif pokemon_id is None:
        conn.execute("DELETE FROM team_slots WHERE user_id = ? AND slot = ?", (user_id, slot))
    else:
        conn.execute("INSERT INTO team_slots (user_id, slot, pokemon_id) VALUES (?, ?, ?) "
                     "ON CONFLICT(user_id, slot) DO UPDATE SET pokemon_id = excluded.pokemon_id", (user_id, slot, pokemon_id))


def assign(conn, user_id, slot, pokemon_id):
    """Put an owned Pokémon in a slot. One already on the team swaps places. Not during a battle."""
    if slot not in SLOT_KEYS:
        raise TeamError("Pick one of the three team slots.")
    if isinstance(pokemon_id, bool) or not isinstance(pokemon_id, int) or not 1 <= pokemon_id <= len(NAMES):
        raise TeamError("Pick a Pokémon from your Pokédex.")
    if not partner_mod._owned(conn, user_id, pokemon_id):
        raise TeamError("You have not caught that Pokémon yet.")
    if in_battle(conn, user_id):
        raise TeamError("Finish or give up your battle before changing the team.")
    ids = slot_ids(conn, user_id)
    if ids[slot] == pokemon_id:
        return state(conn, user_id)
    if slot != "fischer" and ids["fischer"] == pokemon_id and ids[slot] is None:
        raise TeamError("That is your Fischer Chess partner. Pick a different Pokémon, or change the partner first.")
    for other, pid in ids.items():
        if pid == pokemon_id and other != slot:
            _put(conn, user_id, other, ids[slot])      # swap: the other slot takes this slot's old Pokémon (or empties)
    _put(conn, user_id, slot, pokemon_id)
    return state(conn, user_id)


def clear(conn, user_id, slot):
    if slot not in ("chesscom", "chesstempo"):
        raise TeamError("The Fischer Chess partner can be changed but not removed.")
    if in_battle(conn, user_id):
        raise TeamError("Finish or give up your battle before changing the team.")
    _put(conn, user_id, slot, None)
    return state(conn, user_id)


def next_milestone(d):
    """One line on what comes next for a Pokémon (from partner.describe)."""
    if d["evolves_at"]:
        return f"Evolves into {d['evolves_into']} at Lv {d['evolves_at']}"
    if d["badge_at"]:
        return f"Earns a badge at Lv {d['badge_at']}"
    if d["max_level"]:
        return "Top level"
    return f"Lv {d['level'] + 1} in {d['xp_to_next'] - d['xp_in_level']} points"


def previews(members_):
    """The attacks the current team can make: every pair, and the trio when all three are filled."""
    out = []
    for i in range(len(members_)):
        for j in range(i + 1, len(members_)):
            out.append(dict(combos.describe([members_[i]["id"], members_[j]["id"]]), members=[i, j]))
    if len(members_) == 3:
        out.append(dict(combos.describe([m["id"] for m in members_]), members=[0, 1, 2]))
    return out


def state(conn, user_id):
    ids = slot_ids(conn, user_id)
    slots = []
    for key, label, icon in SLOTS:
        pid = ids[key]
        d = partner_mod.describe(conn, user_id, pid) if pid else None
        slots.append({"slot": key, "label": label, "icon": icon, "pokemon": d,
                      "next": next_milestone(d) if d else None, "prompt": None if d else "Choose a teammate"})
    mem = members(conn, user_id)
    cands = []
    for c in partner_mod.candidates(conn, user_id):
        slot_of = next((k for k, v in ids.items() if v == c["pokemon_id"]), None)
        cands.append(dict(c, slot=slot_of))
    return {"slots": slots, "members": mem, "candidates": cands, "combos": previews(mem),
            "food": partner_mod.bag(conn, user_id), "locked": in_battle(conn, user_id)}
