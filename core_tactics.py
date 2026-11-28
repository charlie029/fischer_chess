"""The core tactics: the axes of a partner's strength radar, the food types, and a filter.

A puzzle's tactic labels (see lichess_puzzles.THEME_TACTICS) map onto these keys. "general" is
growth that isn't tied to one tactic: food with no clear tactic, and any XP earned before food
existed.
"""

CORE = [  # (key, label, emoji, Lichess themes that train it)
    ("fork", "Fork", "🍓", ["fork"]),
    ("pin", "Pin", "🍊", ["pin"]),
    ("skewer", "Skewer", "🍋", ["skewer"]),
    ("discovered", "Discovered attack", "🍏", ["discoveredAttack", "discoveredCheck"]),
    ("double_check", "Double check", "🫐", ["doubleCheck"]),
    ("hanging", "Hanging piece", "🍇", ["hangingPiece"]),
    ("trapped", "Trapped piece", "🍑", ["trappedPiece"]),
    ("general", "General", "🍎", []),
]
KEYS = [c[0] for c in CORE]
LABELS = {c[0]: c[1] for c in CORE}
EMOJI = {c[0]: c[2] for c in CORE}
THEMES = {c[0]: c[3] for c in CORE if c[3]}
FILTERABLE = [(k, l) for k, l, _, t in CORE if t]

_LABEL_TO_KEY = {"fork": "fork", "pin": "pin", "skewer": "skewer", "discovered attack": "discovered",
                 "discovered check": "discovered", "double check": "double_check",
                 "hanging piece": "hanging", "trapped piece": "trapped"}


def of_puzzle(tactics_csv):
    """Core tactic keys present in a puzzle's comma-separated tactic labels (may be empty)."""
    out = []
    for t in (tactics_csv or "").split(","):
        k = _LABEL_TO_KEY.get(t.strip())
        if k and k not in out:
            out.append(k)
    return out
