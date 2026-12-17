"""Debuffs creatures put on you and your group, read from combat log lines (shared by debuff_scan.py and
condition_shares.py)."""
import csv
from datetime import datetime
from pathlib import Path

TYPE_BY_DISPELLER = {"Dispel Magic": "Magic", "Cure Poison": "Poison", "Abolish Poison": "Poison",
                     "Cure Disease": "Disease", "Abolish Disease": "Disease", "Remove Curse": "Curse",
                     "Remove Lesser Curse": "Curse", "Purify": "Poison/Disease", "Cleanse": "Poison/Disease/Magic"}
# Types each of your spells removes (spell tooltips).
REMOVES = {"Purify": {"Poison", "Disease"}, "Cleanse": {"Poison", "Disease", "Magic"}}
# Affiliation bits of a unit flag: 0x1 mine, 0x2 party, 0x4 raid. 0x8 is a player outside your group.
GROUP = (1, 2, 4)
EVENTS = {"SPELL_AURA_APPLIED", "SPELL_AURA_REMOVED", "SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE",
          "SPELL_PERIODIC_DAMAGE", "SPELL_DISPEL", "SPELL_CAST_SUCCESS", "ZONE_CHANGE"}


def _seconds(stamp):
    text = stamp.rsplit("-", 1)[0] if stamp.count("-") == 1 and "/" in stamp else stamp
    for fmt in ("%m/%d/%Y %H:%M:%S.%f", "%m/%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text, fmt).timestamp()
        except ValueError:
            pass
    raise ValueError(stamp)


def scan(lines, me):
    """Effects, dispels and your Cleanse and Purify casts from combat log lines. Periodic damage is the amount
    after resistances (SPELL_PERIODIC_DAMAGE, field 31 with advanced logging)."""
    running: dict[tuple[str, int | None], dict] = {}
    effects: list[dict] = []
    dispels: list[dict] = []
    casts, zone = [], None
    for line in lines:
        stamp, sep, rest = line.rstrip("\r\n").partition("  ")
        if not sep:
            continue
        event = rest[:rest.find(",")]
        if event not in EVENTS:
            continue
        if event == "ZONE_CHANGE":
            parts = rest.split(",")
            zone = parts[2].strip('"') if len(parts) > 2 else None
            continue
        if "Player-" not in rest:
            continue
        try:
            r = next(csv.reader([rest]))
            t = _seconds(stamp)
        except (ValueError, StopIteration):
            continue
        if len(r) < 12:
            continue
        src, dst, name = r[1], r[5], r[10]
        if event == "SPELL_CAST_SUCCESS":
            if src == me and name in REMOVES:
                casts.append(dict(t=t, spell=name, target=dst))
        elif event == "SPELL_DISPEL":
            _dispel(t, r, me, running, dispels)
        elif dst.startswith("Player-") and src.startswith("Creature-"):
            _debuff_event(t, event, r, me, zone, running, effects)
    effects.extend(running.values())
    return dict(effects=effects, dispels=dispels, casts=casts)


def _dispel(t, r, me, running, dispels):
    """A dispel on a player: recorded, and the running effect it removed marked."""
    src, dst, name = r[1], r[5], r[10]
    removed = int(r[12]) if len(r) > 13 and r[12].isdigit() else None
    if dst.startswith("Player-") and removed is not None:
        dispels.append(dict(t=t, spell=name, by_me=src == me, target=dst, removed_id=removed, removed=r[13]))
        effect = running.get((dst, removed))
        if effect is not None:
            effect["dispelled"] = name


def _debuff_event(t, event, r, me, zone, running, effects):
    """A creature's debuff on a group member: applied, removed or ticking."""
    dst, name = r[5], r[10]
    spell_id = int(r[9]) if r[9].isdigit() else None
    key = (dst, spell_id)
    if event == "SPELL_AURA_APPLIED":
        if r[12:13] != ["DEBUFF"] or int(r[7], 16) & 0xF not in GROUP:
            return
        if key in running:
            effects.append(running.pop(key))
        running[key] = dict(t=t, end=None, spell_id=spell_id, name=name, source=r[2], on_me=dst == me,
                            zone=zone, ticks=[], dispelled=None)
    elif event == "SPELL_AURA_REMOVED":
        effect = running.pop(key, None)
        if effect is not None:
            effect["end"] = t
            effects.append(effect)
    elif event == "SPELL_PERIODIC_DAMAGE":
        effect = running.get(key)
        if effect is not None and len(r) > 31 and r[31].lstrip("-").isdigit():
            effect["ticks"].append((round(t - effect["t"], 3), int(r[31])))


def log_paths(items, since=None):
    paths = []
    for item in items:
        item = Path(item)
        paths.extend(sorted(item.rglob("*WoWCombatLog*.txt")) if item.is_dir() else [item])
    if since:
        cut = datetime.strptime(since, "%Y-%m-%d")
        paths = [p for p in paths if _log_date(p) is None or _log_date(p) >= cut]
    return paths


def _log_date(path):
    # WoWCombatLog-MMDDYY_HHMMSS.txt
    stem = path.stem.rsplit("-", 1)[-1]
    try:
        return datetime.strptime(stem.split("_")[0], "%m%d%y")
    except ValueError:
        return None
