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
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.debuff_lines import EVENTS, GROUP, REMOVES, TYPE_BY_DISPELLER, log_paths, scan  # noqa: F401


def dispel_types(dispels):
    """The narrowest dispel type the logs show for each spell id."""
    seen: defaultdict[int, Counter[str]] = defaultdict(Counter)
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


def _tick_stats(sample, mine):
    """Duration and periodic damage on applications that ended without a dispel."""
    gaps = [b[0] - a[0] for e in sample for a, b in zip(e["ticks"], e["ticks"][1:]) if b[0] > a[0]]
    return dict(
        seconds=round(statistics.mean(e["end"] - e["t"] for e in sample), 2) if sample else None,
        damage=round(statistics.mean(sum(a for _, a in e["ticks"]) for e in sample), 1) if sample else 0.0,
        ticks=round(statistics.mean(len(e["ticks"]) for e in sample), 2) if sample else 0.0,
        first_tick=round(statistics.median(e["ticks"][0][0] for e in sample if e["ticks"]), 2)
        if any(e["ticks"] for e in sample) else None,
        interval=round(statistics.median(gaps), 2) if gaps else None,
        sample=len(sample), sample_on_me=bool(mine))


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
        rows.append(dict(
            spell_id=spell_id, name=name, type=types.get(spell_id), cleanse=removable(types.get(spell_id)),
            purify=removable(types.get(spell_id), "Purify"),
            on_me=sum(e["on_me"] for e in effects), on_group=sum(not e["on_me"] for e in effects),
            dispelled=sum(bool(e["dispelled"]) for e in effects),
            **_tick_stats(sample, mine),
            zones=dict(Counter(e["zone"] for e in effects).most_common(3)),
            sources=dict(Counter(e["source"] for e in effects).most_common(3))))
    rows.sort(key=lambda r: -(r["on_me"] + r["on_group"]))
    return rows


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
        from pipeline import fpl_common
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
