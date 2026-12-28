"""Written tips per dungeon, for what the addon cannot see inside one.

Inside an instance the client hides each enemy's name, ID and creature type (Blizzard's 12.0 API notes; Maraudon,
16 December 2026), so the live glows cannot tell one trash mob from another. The instance's own name stays readable,
so the Preparation page shows these lists by dungeon and the player, who can see the mob, applies them:

- long: trash enemies expected to live at least LONG_SECONDS when alone (rotation_cumulative.lifetimes), the
  line from which opening with Seal of the Crusader and Judgement gains threat on a single target
  (docs/parser-validation.md, "Seal of the Crusader opener").
- exorcism: the Undead and Demons seen there (config/creature_types.txt by creature ID), which Exorcism and Holy
  Wrath can hit. Creatures immune to everything (pull_bands.IMMUNE) are in none of the lists.
- mana: trash kinds with a mana bar in the combat log's advanced fields (enemy_observations kind profiles,
  "power" 0), most of them casters or healers. Inside an instance UnitPowerType stays plain on the target and on
  nameplates (Ragefire Chasm, 17 December 2026: 30 of 30 target reads; MANA on the Searing Blade cultists and
  Ragefire Shamans, RAGE on troggs, enforcers, Voidwalker Minions and Taragaman, as the log's fields say), so the
  player can match the list to the mana bars on the plates in front of them. An enemy without a kind profile, such
  as every enemy of a projected dungeon Chris has not run, counts by config/dungeon_mana.txt (the classic unit
  class, which agreed with the log's power field on all 485 logged kinds, docs/parser-validation.md).

A dungeon's list is also given under the other names the game may use for its instance (ALIASES), so the page finds
it whichever name GetInstanceInfo returns.
"""
from collections import Counter
from pathlib import Path

from pipeline.pull_bands import IMMUNE, fought
from pipeline.upcoming_dungeons import mana_ids as mana_ids  # rotation_data reads it here

LONG_SECONDS = 15.0
MAX_NAMES = 5
TRASH_PROFILES = {"Solo", "2–4", "5+"}
MANA = 0                    # the advanced log fields' power type for mana
TYPES_FILE = Path(__file__).resolve().parents[1] / "config" / "creature_types.txt"
# Other instance names for a catalog dungeon. Wowhead's WoW Forever zone 1477 is "The Temple of Atal'Hakkar"
# (read 17 December 2026); the catalog and the classic map call it Sunken Temple. GetInstanceInfo returns "Sunken
# Temple" too, which the addon turns into the log's name (L.LOG_NAMES in Rotation.lua).
ALIASES = {"Sunken Temple": ("The Temple of Atal'Hakkar",)}


def creature_types(path=TYPES_FILE):
    """{creature ID: "Undead" or "Demon"} from config/creature_types.txt, without the creatures that are immune to the
    spells for these types (pull_bands.IMMUNE)."""
    types = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if len(parts) >= 4 and parts[1].isdigit() and parts[3] in ("Undead", "Demon") and int(parts[1]) not in IMMUNE:
            types[int(parts[1])] = parts[3]
    return types


def exorcism_ids(path=TYPES_FILE):
    """The creature IDs of creature_types."""
    return set(creature_types(path))


def has_mana(enemy, mana):
    """True when the enemy has a mana bar: by its kind profile's power type, else by the catalog's unit class."""
    power = (enemy.get("kind") or {}).get("power")
    return power == MANA if power is not None else enemy.get("id") in mana


def build(sessions, lifetimes, undead_ids, mana_list=frozenset()):
    """{zone: {"long": [names], "exorcism": [names], "mana": [names]}} over every recorded pull; a zone with no list
    is left out. Names are ordered by expected lifetime (long) or by how often they were fought (exorcism, mana).
    mana_list holds the creature IDs with a mana bar for enemies without a kind profile (mana_ids)."""
    seen: dict[str, Counter[str]] = {}
    bosses = set()
    undead: dict[str, Counter[str]] = {}
    mana: dict[str, Counter[str]] = {}
    for session in (sessions or {}).values():
        for row in session.get("rows", []):
            zone = row.get("zone")
            if not zone:
                continue
            boss = row.get("profile") not in TRASH_PROFILES
            for enemy in fought(row.get("enemies", [])):
                name = enemy.get("name")
                if not name:
                    continue
                if boss:
                    bosses.add(name)
                seen.setdefault(zone, Counter())[name] += 1
                if enemy.get("id") in undead_ids:
                    undead.setdefault(zone, Counter())[name] += 1
                if not boss and has_mana(enemy, mana_list):
                    mana.setdefault(zone, Counter())[name] += 1
    tips = {}
    for zone, names in seen.items():
        long = sorted((n for n in names if n not in bosses
                       and (lifetimes.get(n) or {}).get("seconds", 0) >= LONG_SECONDS),
                      key=lambda n: -lifetimes[n]["seconds"])[:MAX_NAMES]
        kinds = [n for n, _ in (undead.get(zone) or Counter()).most_common(MAX_NAMES)]
        casters = [n for n, _ in (mana.get(zone) or Counter()).most_common(MAX_NAMES)]
        if long or kinds or casters:
            tips[zone] = dict(long=long, exorcism=kinds, mana=casters)
    return with_aliases(tips)


def with_aliases(tips):
    """tips with each dungeon's list also under its other instance names (ALIASES), where no list has that name."""
    out = dict(tips)
    for zone, aliases in ALIASES.items():
        for alias in aliases:
            if zone in tips and alias not in out:
                out[alias] = tips[zone]
    return out
