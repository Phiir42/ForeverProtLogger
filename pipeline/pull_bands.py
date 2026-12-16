"""Pull-size bands and the level weighting shared by the dungeon history (rotation_cumulative) and the projected
dungeons (upcoming_dungeons)."""

# The pull-size bands of trash pulls, by the number of enemies attacking you.
PACKS = ("1 attacker", "2-4 attackers", "5+ attackers")
BANDS = ("2-4 attackers", "1 attacker", "5+ attackers", "Single boss")   # 2-4 first: it prices unspent mana
# The profile labels history_store.observation writes ("2–4" with an en dash, as stored in the history files).
PROFILE_BANDS = {"Solo": "1 attacker", "2–4": "2-4 attackers", "5+": "5+ attackers"}

# Levels between the character and a dungeon's median enemy when the run was at level. Zul'Farrak on 8 December:
# median enemy 45 against a level 47 snapshot. The logs do not carry the player's level, so earlier sessions use it.
ABOVE = 2
LEVEL_SCALE = 8     # levels after which a pull counts 1/e as much


def band_of(row):
    """The band of a recorded pull row from the addon's profile label; anything else is a single boss."""
    return PROFILE_BANDS.get(row["profile"], "Single boss")
