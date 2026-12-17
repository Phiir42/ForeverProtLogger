"""Outcomes of your attacks by enemy level gap, from combat logs.

Each damage or miss event from you on a creature inside one of the addon's recorded pulls is counted under (enemy
level - your level). The enemy's level comes from the advanced log block, whose last field is a creature's level
(for players it is the item level, so your own level comes from the pull record). White swings and Holy Strike share
the melee table, so
dodge, parry, miss and glancing are pooled over them; crits are listed per ability. ability_formulas'
MEASURED_AVOIDANCE and MEASURED_GLANCING come from this table.

    .venv\\Scripts\\python.exe pipeline\\level_gap_outcomes.py <log> [<log> ...] [--guid Player-...] [--min-n 40]
"""
import argparse
import bisect
import collections
import math
import time
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common

from pipeline import fpl_sv
from pipeline import combatlog_lines
KINDS = ("melee", "Holy Strike", "Seal of Fury", "Judgement of Fury")


def pull_levels(pulls):
    """Sorted (start, stop, your level) of the recorded pulls, in epoch seconds."""
    rows = [(p["start"], p["stop"], p["level"]) for p in fpl_sv.as_list(pulls)
            if isinstance(p, dict) and p.get("start") and p.get("stop") and p.get("level")]
    return sorted(rows)


def level_at(windows, starts, epoch):
    """Your level in the recorded pull window (start, end, level) that holds epoch, or None outside every window."""
    i = bisect.bisect_right(starts, epoch) - 1
    if i >= 0 and epoch <= windows[i][1]:
        return windows[i][2]
    return None


def count(paths, me, windows):
    """{(kind, gap): Counter} over the logs. Your level is the recorded pull's around each event; a log whose
    pulls all share one level gets it for its other events too, and a log with no recorded pull is left out."""
    out: collections.defaultdict[tuple[str, int], collections.Counter[str]]
    out = collections.defaultdict(collections.Counter)
    starts = [w[0] for w in windows]
    for path in paths:
        stats: dict = collections.defaultdict(collections.Counter)
        level, pending = {}, []
        for e in combatlog_lines.iter_events(str(path), stats):
            if e.adv and e.adv[combatlog_lines.A_GUID].startswith("Creature-"):
                try:
                    level[e.adv[combatlog_lines.A_GUID]] = int(e.adv[combatlog_lines.A_LEVEL])
                except ValueError:
                    pass
            if e.src == me and e.dst.startswith("Creature-") and e.ev in (
                    "SWING_DAMAGE", "SWING_MISSED", "SPELL_DAMAGE", "SPELL_MISSED"):
                kind = "melee" if e.ev.startswith("SWING") else e.spell_name
                if kind in KINDS:
                    mine = level_at(windows, starts, time.mktime(e.ts.timetuple()) + e.ts.microsecond / 1e6)
                    pending.append((kind, e.dst, e.ev, list(e.sfx), mine))
        # Enemy levels are read across the whole log: a creature's level can first appear after your hit on it.
        whole = {m for *_, m in pending if m}
        for kind, dst, ev, sfx, mine in pending:
            if not mine and len(whole) == 1:
                mine = next(iter(whole))
            if not mine or not level.get(dst):
                continue
            c = out[(kind, level[dst] - mine)]
            c["n"] += 1
            if ev.endswith("DAMAGE"):
                d = combatlog_lines.damage_fields(sfx)
                c["crit"] += d["crit"]
                c["glance"] += d["glancing"]
            else:
                c[combatlog_lines.miss_fields(sfx)["miss_type"].lower()] += 1
    return out


def table(counts, min_n):
    """Markdown tables of dodge, parry, miss and glancing rates by level gap (melee and Holy Strike), then crit by
    ability and gap, each with its standard error. Rows with fewer than min_n attacks are left out."""
    def pct(c, k):
        x = c[k] / c["n"]
        return f"{100 * x:.1f} ± {100 * math.sqrt(x * (1 - x) / c['n']):.1f}"
    lines = ["| Gap | Attacks | Dodge % | Parry % | Miss % | Glancing % |", "|---:|---:|---:|---:|---:|---:|"]
    melee: collections.defaultdict[int, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for (kind, gap), c in counts.items():
        if kind in ("melee", "Holy Strike"):
            melee[gap].update(c)
    for gap in sorted(melee):
        c = melee[gap]
        if c["n"] >= min_n:
            lines.append(f"| {gap:+d} | {c['n']} | {pct(c, 'dodge')} | {pct(c, 'parry')} | {pct(c, 'miss')} | "
                         f"{pct(c, 'glance')} |")
    lines += ["", "| Ability | Gap | Hits and misses | Crit % |", "|---|---:|---:|---:|"]
    for (kind, gap), c in sorted(counts.items()):
        if c["n"] >= min_n:
            lines.append(f"| {kind} | {gap:+d} | {c['n']} | {pct(c, 'crit')} |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", type=Path, nargs="+")
    parser.add_argument("--guid", help="Your player GUID (default: the SavedVariables snapshots')")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--min-n", type=int, default=40)
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    db = fpl_sv.load_sv(args.sv or consts["paths"]["saved_variables"])
    me = args.guid
    if not me:
        guids = {s["header"].get("guid") for s in fpl_sv.as_list(db.get("snapshots"))
            if isinstance(s, dict) and s.get("header")}
        guids.discard(None)
        if len(guids) != 1:
            parser.exit(2, f"Give --guid: the snapshots name {len(guids)} characters\n")
        me = guids.pop()
    print(table(count(args.logs, me, pull_levels(db.get("pulls"))), args.min_n))


if __name__ == "__main__":
    main()
