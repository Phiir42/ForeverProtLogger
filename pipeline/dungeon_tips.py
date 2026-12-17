"""Written tips per dungeon, for what the addon cannot see inside one.

Inside an instance the client hides each enemy's name, ID and creature type (Blizzard's 12.0 API notes; Maraudon,
16 December 2026), so the live glows cannot tell one trash mob from another. The instance's own name stays readable,
so the panel shows these lists by dungeon and the player, who can see the mob, applies them:

- long: trash enemies expected to live at least LONG_SECONDS when alone (rotation_cumulative.lifetimes), the
  line from which opening with Seal of the Crusader and Judgement gains threat on a single target
  (docs/parser-validation.md, "Seal of the Crusader opener").
- exorcism: the Undead and Demons seen there (config/creature_types.txt by creature ID), which Exorcism and Holy
  Wrath can hit.
"""
from collections import Counter
from pathlib import Path

LONG_SECONDS = 15.0
MAX_NAMES = 5
TRASH_PROFILES = {"Solo", "2–4", "5+"}
TYPES_FILE = Path(__file__).resolve().parents[1] / "config" / "creature_types.txt"


def exorcism_ids(path=TYPES_FILE):
    """The creature IDs config/creature_types.txt lists as Undead or Demon."""
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split("|")
        if len(parts) >= 4 and parts[1].isdigit() and parts[3] in ("Undead", "Demon"):
            ids.add(int(parts[1]))
    return ids


def build(sessions, lifetimes, undead_ids):
    """{zone: {"long": [names], "exorcism": [names]}} over every recorded pull; a zone with neither list is left
    out. Names are ordered by expected lifetime (long) or by how often they were fought (exorcism)."""
    seen: dict[str, Counter[str]] = {}
    bosses = set()
    undead: dict[str, Counter[str]] = {}
    for session in (sessions or {}).values():
        for row in session.get("rows", []):
            zone = row.get("zone")
            if not zone:
                continue
            boss = row.get("profile") not in TRASH_PROFILES
            for enemy in row.get("enemies", []):
                name = enemy.get("name")
                if not name:
                    continue
                if boss:
                    bosses.add(name)
                seen.setdefault(zone, Counter())[name] += 1
                if enemy.get("id") in undead_ids:
                    undead.setdefault(zone, Counter())[name] += 1
    tips = {}
    for zone, names in seen.items():
        long = sorted((n for n in names if n not in bosses
                       and (lifetimes.get(n) or {}).get("seconds", 0) >= LONG_SECONDS),
                      key=lambda n: -lifetimes[n]["seconds"])[:MAX_NAMES]
        kinds = [n for n, _ in (undead.get(zone) or Counter()).most_common(MAX_NAMES)]
        if long or kinds:
            tips[zone] = dict(long=long, exorcism=kinds)
    return tips
