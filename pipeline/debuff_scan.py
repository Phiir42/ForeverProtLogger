"""Measure the harmful effects enemies put on you and your group from the combat logs, and which of them a
paladin's Cleanse or Purify can remove.

For every debuff a creature applied to a player in your group (the destination's affiliation flag is mine, party
or raid) it records how long the effect lasted, the periodic damage it dealt and when, and whether a dispel ended it.
The combat log does not carry an aura's dispel type, so each effect's type comes from the dispels seen on it:
Dispel Magic removes Magic, Cure and Abolish Poison remove Poison, Cure and Abolish Disease remove Disease, Remove
Curse removes Curse. Purify removes Poison or Disease and Cleanse Poison, Disease or Magic; an effect seen removed
only by those keeps that wider label.

    python pipeline/debuff_scan.py --logs <dir or files> --out inputs/debuffs.json [--since 2026-12-06]
"""
import argparse
import csv
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import _paths  # noqa: F401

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
    running, effects, dispels, casts, zone = {}, [], [], [], None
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
        spell_id = int(r[9]) if r[9].isdigit() else None
        if event == "SPELL_CAST_SUCCESS":
            if src == me and name in REMOVES:
                casts.append(dict(t=t, spell=name, target=dst))
            continue
        if event == "SPELL_DISPEL":
            removed = int(r[12]) if len(r) > 13 and r[12].isdigit() else None
            if dst.startswith("Player-") and removed is not None:
                dispels.append(dict(t=t, spell=name, by_me=src == me, target=dst, removed_id=removed,
                                    removed=r[13]))
                effect = running.get((dst, removed))
                if effect is not None:
                    effect["dispelled"] = name
            continue
        if not dst.startswith("Player-") or not src.startswith("Creature-"):
            continue
        key = (dst, spell_id)
        if event == "SPELL_AURA_APPLIED":
            if r[12:13] != ["DEBUFF"] or int(r[7], 16) & 0xF not in GROUP:
                continue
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
    effects.extend(running.values())
    return dict(effects=effects, dispels=dispels, casts=casts)


def dispel_types(dispels):
    """The narrowest dispel type the logs show for each spell id."""
    seen = defaultdict(Counter)
    for d in dispels:
        seen[d["removed_id"]][TYPE_BY_DISPELLER.get(d["spell"], "?")] += 1
    out = {}
    for spell_id, kinds in seen.items():
        out[spell_id] = next((k for k in ("Magic", "Poison", "Disease", "Curse", "Poison/Disease",
                                          "Poison/Disease/Magic") if kinds.get(k)), "?")
    return out


def removable(kind, spell="Cleanse"):
    """Whether your spell removes an effect of this type. A Poison/Disease/Magic label (seen removed only by
    Cleanse) is not certain for Purify."""
    if not kind or kind == "?":
        return False
    return set(kind.split("/")) <= REMOVES[spell]


def summarize(scans, types):
    """One row per effect: applications on you and on the group, and for those that ran their course (ended
    without a dispel) the mean length, the mean periodic damage, the tick count and the seconds between ticks."""
    groups = defaultdict(list)
    for s in scans:
        for e in s["effects"]:
            groups[(e["spell_id"], e["name"])].append(e)
    rows = []
    for (spell_id, name), effects in groups.items():
        whole = [e for e in effects if e["end"] is not None and not e["dispelled"]]
        mine = [e for e in whole if e["on_me"]]
        sample = mine or whole
        gaps = [b[0] - a[0] for e in sample for a, b in zip(e["ticks"], e["ticks"][1:]) if b[0] > a[0]]
        rows.append(dict(
            spell_id=spell_id, name=name, type=types.get(spell_id), cleanse=removable(types.get(spell_id)),
            purify=removable(types.get(spell_id), "Purify"),
            on_me=sum(e["on_me"] for e in effects), on_group=sum(not e["on_me"] for e in effects),
            dispelled=sum(bool(e["dispelled"]) for e in effects),
            seconds=round(statistics.mean(e["end"] - e["t"] for e in sample), 2) if sample else None,
            damage=round(statistics.mean(sum(a for _, a in e["ticks"]) for e in sample), 1) if sample else 0.0,
            ticks=round(statistics.mean(len(e["ticks"]) for e in sample), 2) if sample else 0.0,
            first_tick=round(statistics.median(e["ticks"][0][0] for e in sample if e["ticks"]), 2)
            if any(e["ticks"] for e in sample) else None,
            interval=round(statistics.median(gaps), 2) if gaps else None,
            sample=len(sample), sample_on_me=bool(mine),
            zones=dict(Counter(e["zone"] for e in effects).most_common(3)),
            sources=dict(Counter(e["source"] for e in effects).most_common(3))))
    rows.sort(key=lambda r: -(r["on_me"] + r["on_group"]))
    return rows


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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--logs", nargs="+", required=True, help="Combat log files or folders")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--since", help="Summarize only logs started on or after this date (YYYY-MM-DD); the "
                        "dispel types still come from every log")
    parser.add_argument("--guid", help="Your player GUID (default: constants.yaml character.guid)")
    args = parser.parse_args()
    guid = args.guid
    if not guid:
        import fpl_common
        guid = fpl_common.load_constants()["character"]["guid"]
    recent = set(log_paths(args.logs, args.since))
    scans, dispels = [], []
    for path in log_paths(args.logs):
        with open(path, encoding="utf-8", errors="replace") as fh:
            result = scan(fh, guid)
        dispels.extend(result["dispels"])
        if path in recent:
            scans.append(result)
    rows = summarize(scans, dispel_types(dispels))
    casts = Counter(c["spell"] for s in scans for c in s["casts"])
    args.out.write_text(json.dumps(dict(logs=len(scans), casts=casts, effects=rows), indent=1))


if __name__ == "__main__":
    main()
