"""Team attacks for Puzzle Battle: which effect a lineup of two or three teammates makes.

The effect depends only on the teammates' Pokémon types, never on which training slot they hold,
and never on their order. It changes presentation and unlocks ComboDex entries. It has no damage
multiplier (BRD BATTLE-5). The page draws the effect; the names here are the contract.
"""

# Primary Gen 1 type of Pokémon #1..#151, one letter each (same table as the page's BTA_TYPES).
_TYPES = ["gggfffwwwb", "bbbbbnnnnn", "nnppeeddpp", "ppppnnffnn", "ppgggbbbbd", "dnnwwkkffw", "wwccckkkgg",
          "gwwrrrffww", "eennnwwppw", "whhhrccwwe", "eggddkknpp", "ddngnwwwww", "wcbiefbnww", "wnnwefnrrr",
          "rrniefxxxcc"]
TYPE_OF = "".join(_TYPES)

TYPE_NAMES = {"g": "Grass", "f": "Fire", "w": "Water", "b": "Bug", "n": "Normal", "p": "Poison", "e": "Electric",
              "d": "Ground", "c": "Psychic", "r": "Rock", "h": "Ghost", "i": "Ice", "k": "Fighting", "x": "Dragon"}

# Signature effects. Keys are the sorted type letters, so Fire + Water and Water + Fire are one effect.
PAIR_EFFECTS = {
    "fw": "Steam Ring", "fg": "Ember Cyclone", "gw": "Tidal Grove", "ew": "Thunderstorm",
    "ff": "Twin Flames", "ww": "Twin Tides", "gg": "Overgrowth", "ee": "Twin Bolts", "bb": "Swarm Wave",
    "nn": "Double Impact", "pp": "Toxic Cloud", "dd": "Quake", "cc": "Mind Meld", "rr": "Rockslide",
    "hh": "Phantom Pair", "ii": "Blizzard", "kk": "Double Strike", "xx": "Dragon Roar",
    "ef": "Plasma Flare", "ci": "Frost Mind",
}
TRIO_EFFECTS = {
    "fff": "Supernova", "www": "Tsunami", "ggg": "Verdant Bloom", "eee": "Thunder Crown", "bbb": "Hive Storm",
    "nnn": "Triple Impact", "ppp": "Venom Fog", "ddd": "Earthquake", "ccc": "Psychic Storm", "rrr": "Avalanche",
    "hhh": "Haunting", "iii": "Whiteout", "kkk": "Triple Strike", "xxx": "Dragon Dance",
    "fgw": "Royal Storm",
}
GENERIC = "Team Strike"


def type_letter(pokemon_id):
    return TYPE_OF[pokemon_id - 1] if 1 <= pokemon_id <= len(TYPE_OF) else "n"


def combo_key(letters):
    return "".join(sorted(letters))


def effect_name(letters):
    """Name of the attack for two or three type letters. Every lineup has one (Team Strike by default)."""
    key = combo_key(letters)
    table = PAIR_EFFECTS if len(key) == 2 else TRIO_EFFECTS
    return table.get(key, GENERIC)


def describe(pokemon_ids):
    """The combined effect of 2 or 3 Pokémon: name, kind, type letters and a stable ComboDex key."""
    letters = [type_letter(p) for p in pokemon_ids]
    key = combo_key(letters)
    name = effect_name(letters)
    kind = "trio" if len(letters) == 3 else "pair"
    # A named effect is one ComboDex entry however it is reached; Team Strike is one entry per type set.
    dex_key = f"{kind}:{key}" if name == GENERIC else f"{kind}:{name}"
    return {"name": name, "kind": kind, "types": letters, "key": dex_key,
            "signature": name != GENERIC}


def catalog():
    """Every signature effect, for the ComboDex gallery (silhouettes until discovered)."""
    out = [{"key": f"pair:{n}", "name": n, "kind": "pair", "types": list(k)} for k, n in PAIR_EFFECTS.items()]
    out += [{"key": f"trio:{n}", "name": n, "kind": "trio", "types": list(k)} for k, n in TRIO_EFFECTS.items()]
    return out
