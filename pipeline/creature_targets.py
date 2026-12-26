"""Which enemies of a recorded pull are Undead or Demons, for the spells that work only on them."""

from dataclasses import replace
from functools import lru_cache

from pipeline import creature_races, dungeon_tips

UNDEAD_OR_DEMON = frozenset(("Undead", "Demon"))      # Exorcism and Holy Wrath (Wowhead /forever spells 879, 2812)
UNDEAD = frozenset(("Undead",))                      # Turn Undead (Wowhead /forever spell 2878)


@lru_cache(maxsize=1)
def creature_types():
    """{creature ID: type} for the Undead and Demon creatures of config/creature_types.txt."""
    return dungeon_tips.creature_types()


def shares(native_pulls):
    """{"Undead": share, "Demon": share} of the attackers of the given log pulls, or None when none of them is listed
    (outdoor pulls, dungeons missing from the list), where the addon's own readings are the better source."""
    found = creature_races.shares(native_pulls, creature_types())
    return {kind: found.get(kind, 0.0) for kind in sorted(UNDEAD_OR_DEMON)} if found else None


def history_shares(weighted_rows):
    """The same over dungeon history rows [(weight, row)]. Always given: a dungeon enemy that is not listed counts as
    neither, also in a dungeon missing from the list."""
    found = creature_races.history_shares(weighted_rows, creature_types())
    return {kind: found.get(kind, 0.0) for kind in sorted(UNDEAD_OR_DEMON)}


def typed_cases(full, kinds, target_only=False):
    """The cases the Undead and Demon checks play, and how they were typed. Each enemy takes its type from its creature
    ID (config/creature_types.txt), so a pack counts only its logged eligible enemies, and the pulls with none of
    `kinds` are left out: the addon adds these spells only against such a target. When no case has a logged eligible
    enemy (outdoor pulls, dungeons missing from the list), every enemy is typed Undead, an upper bound ("assumed").
    With `target_only` (a spell on your target, which the addon adds only while the target is eligible) the kept
    pulls type every enemy Undead, since the simulator's choice of target does not follow the enemies' types."""
    types = creature_types()
    logged = []
    for w, (sheet, enc, start) in full:
        mobs = tuple(replace(m, creature_type=types.get(m.creature_id)) for m in enc.mobs)
        if any(m.creature_type in kinds for m in mobs):
            if target_only:
                mobs = tuple(replace(m, creature_type="Undead") for m in enc.mobs)
            logged.append((w, (sheet, replace(enc, mobs=mobs), start)))
    if logged:
        return logged, "target" if target_only else "logged"
    return [(w, (sheet, replace(enc, mobs=tuple(replace(m, creature_type="Undead") for m in enc.mobs)), start))
            for w, (sheet, enc, start) in full], "assumed"


def eligible_share(cases, kinds):
    """The weighted mean share of each case's enemies whose type is in `kinds`."""
    total = sum(w for w, _ in cases)
    return sum(w * sum(m.creature_type in kinds for m in enc.mobs) / len(enc.mobs)
               for w, (_, enc, _) in cases if enc.mobs) / total if total else 0.0
