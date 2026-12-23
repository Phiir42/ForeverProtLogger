"""List each Holy Wrath cast in combat logs: its length against the pushback rule, the hits that set it back and the
enemies it hit.

    python -m research.holy_wrath_casts --guid Player-... LOG [LOG ...]

A cast counts as before the pull when nothing damaged you or took damage from you in the 6 s before it began, a
judgement of how long a pack takes to reach you. The predicted length is the unpushed length (the shortest cast in
the files) with pull_rules.PUSHBACK applied to each damaging hit on you during the cast, as model/pull_incoming.py
applies it. Prints one row per cast and the mean absolute error of the pushed casts.
"""
import argparse
import csv
from pathlib import Path

from model.pull_rules import PUSHBACK
from pipeline.combatlog_lines import parse_time

DAMAGE = ("SWING_DAMAGE", "SPELL_DAMAGE", "RANGE_DAMAGE")
QUIET = 6.0            # seconds without damage to or from you before a cast made before the pull


def amount(f):
    """Damage after armor, absorbs and blocks in the advanced log fields (9 base fields, 19 advanced)."""
    i = 28 if f[0] == "SWING_DAMAGE" else 31
    try:
        return int(f[i])
    except (IndexError, ValueError):
        return 0


def rows(paths):
    for path in paths:
        with Path(path).open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                stamp, sep, body = line.rstrip("\n").partition("  ")
                if sep:
                    yield parse_time(stamp).timestamp(), next(csv.reader([body]))


def casts(paths, guid):
    out, cur, recent = [], None, -1e9
    for t, f in rows(paths):
        ev = f[0]
        mine = len(f) > 10 and f[1] == guid and f[10] == "Holy Wrath"
        if ev in DAMAGE and len(f) > 8 and (f[1] == guid or f[5] == guid):
            if cur and f[5] == guid and amount(f) > 0:
                cur["hits"].append(t - cur["start"])
            if not mine:
                recent = t
        if mine and ev == "SPELL_CAST_START":
            cur = dict(start=t, hits=[], before=t - recent > QUIET, targets=[])
        elif mine and ev == "SPELL_CAST_SUCCESS" and cur:
            cur["length"] = t - cur["start"]
            out.append(cur)
            cur = None
        elif mine and ev == "SPELL_CAST_FAILED":
            cur = None
        elif mine and ev == "SPELL_DAMAGE" and out and t - out[-1]["start"] - out[-1]["length"] < 1.0:
            out[-1]["targets"].append((f[6], amount(f), f[38] == "1"))
    return out


def predicted(hits, base):
    """The cast's length with each damaging hit setting it back by the k-th PUSHBACK value, never by more than the
    time already cast."""
    end = base
    for k, at in enumerate(sorted(hits)):
        if at >= end:
            break
        done = at - (end - base)
        end += min(PUSHBACK[min(k, len(PUSHBACK) - 1)], max(0.0, done))
    return end


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--guid", required=True, help="your character's GUID in the log")
    ap.add_argument("logs", nargs="+", help="combat log files")
    args = ap.parse_args(argv)
    found = casts(args.logs, args.guid)
    if not found:
        print("No Holy Wrath cast.")
        return
    base = min(c["length"] for c in found)
    errors = []
    print("| Cast | Before the pull | Hits on you | Length | Predicted | Enemies hit | Damage | Crits |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for n, c in enumerate(found, 1):
        p = predicted(c["hits"], base)
        if c["hits"]:
            errors.append(abs(p - c["length"]))
        print(f"| {n} | {'yes' if c['before'] else 'no'} | {len(c['hits'])} | {c['length']:.2f} s | {p:.2f} s | "
              f"{len(c['targets'])} | {sum(a for _, a, _ in c['targets'])} | {sum(x for *_, x in c['targets'])} |")
    if errors:
        print(f"\nUnpushed length {base:.2f} s. Mean absolute error of {len(errors)} pushed casts: "
              f"{sum(errors) / len(errors):.3f} s.")


if __name__ == "__main__":
    main()
