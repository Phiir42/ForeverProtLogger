#!/usr/bin/env python3
"""parse_combatlog.py: per-pull aggregates from WoW: Forever's advanced combat log.

Reads WoWCombatLog-*.txt (COMBAT_LOG_VERSION 22, advanced logging on), splits it into
pulls, and writes one record per pull (see docs/tools/capture.md).
`--summary` prints the model's LOG inputs aggregated over the selected pulls.
`--combatant` prints your COMBATANT_INFO (stats, ratings, armor, talents, gear) at each boss
encounter and adds it to the written records.

    .venv\\Scripts\\python pipeline\\parse_combatlog.py <log> [--since ...] [--until ...] [--zone ...]
        [--summary] [--gap-sensitivity] [--combatant] [--out inputs\\pulls_<log>.json]

Thresholds and names live in config/constants.yaml.
"""
import argparse
import collections
import datetime as dt
import json
import os
import statistics
import sys

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline.combatant_info import attach_combatants, format_encounters
from pipeline.combat_summary import summarize
from pipeline.combatlog_lines import read_constants
from pipeline.combatlog_pulls import Parser, SCHEMA_VERSION

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def in_window(start, zone, args):
    """True when a start time and zone pass --since, --until and --zone."""
    st = dt.datetime.fromisoformat(start)
    if args.since and st < args.since:
        return False
    if args.until and st > args.until:
        return False
    if args.zone and (zone or "").lower() != args.zone.lower():
        return False
    return True


def select_pulls(pulls, args):
    """Pulls that pass --since, --until, --zone and --min-mobs."""
    return [p for p in pulls if in_window(p["start"], p["zone"], args)
            and not (args.min_mobs and p["n_attackers"] < args.min_mobs)]


def select_encounters(encounters, args):
    """--since, --until and --zone apply to an encounter's start; --min-mobs doesn't apply."""
    return [enc for enc in encounters if in_window(enc["start"], enc["zone"], args)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", nargs="+", help="WoWCombatLog-*.txt file(s)")
    ap.add_argument("--since", type=dt.datetime.fromisoformat, help="e.g. 2026-12-06T23:15")
    ap.add_argument("--until", type=dt.datetime.fromisoformat)
    ap.add_argument("--zone", help="zone name as in ZONE_CHANGE, e.g. Uldaman")
    ap.add_argument("--min-mobs", type=int, default=0)
    ap.add_argument("--gap", type=float, help="override pulls.gap_s")
    ap.add_argument("--summary", action="store_true", help="print the LOG inputs over the selected pulls")
    ap.add_argument("--gap-sensitivity", action="store_true", help="pull counts and lengths for several gaps")
    ap.add_argument("--zones", action="store_true", help="list zones and pull counts")
    ap.add_argument("--combatant", action="store_true",
                    help="print your COMBATANT_INFO (stats, ratings, armor, talents, gear) at each boss encounter, "
                         "and add it to the written records (`encounters`, and `combatant` on boss pulls)")
    ap.add_argument("--out", help="write pull records to this JSON file (default inputs/pulls_<log>.json)")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args(argv)
    consts = read_constants()

    all_pulls, meta, all_encs = [], [], []
    for path in args.log:
        pr = Parser(consts, args.gap, combatant=args.combatant)
        pulls = pr.run(path)
        for p in pulls:
            p["log"] = os.path.basename(path)
        all_pulls += pulls
        st = pr.stats
        meta.append(dict(log=os.path.basename(path), header=st["header"], pulls=len(pulls),
                         unexpected_layout=dict(st["unexpected_layout"]), bad_lines=st["bad_lines"]))
        print(f"{os.path.basename(path)}: {len(pulls)} pulls; header {st['header']}", file=sys.stderr)
        if st["unexpected_layout"] or st["bad_lines"]:
            print(f"  WARNING unexpected layouts {dict(st['unexpected_layout'])}, bad lines {st['bad_lines']}",
                  file=sys.stderr)
        if args.combatant:
            for enc in pr.encounters:
                enc["log"] = os.path.basename(path)
            attach_combatants(pulls, pr.encounters)
            all_encs += pr.encounters
            for msg in st["combatant_errors"]:
                print(f"  WARNING COMBATANT_INFO {msg}", file=sys.stderr)

    sel = select_pulls(all_pulls, args)
    sel_encs = select_encounters(all_encs, args)

    if args.zones:
        z = collections.Counter((p["zone"], p["log"]) for p in all_pulls)
        for (zone, log), n in sorted(z.items(), key=lambda kv: kv[0][1]):
            print(f"{log}  {zone}: {n} pulls")

    if args.gap_sensitivity:
        print("gap_s  pulls  median_s  mean_s  (selection filters applied)")
        for gap in consts["pulls"]["gap_sensitivity"]:
            ps = []
            for path in args.log:
                ps += Parser(consts, gap).run(path)
            ps = select_pulls(ps, args)
            d = [p["duration_s"] for p in ps]
            print(f"{gap:5}  {len(ps):5}  {statistics.median(d) if d else 0:8.1f}  "
                  f"{statistics.mean(d) if d else 0:6.1f}")

    if args.combatant:
        print("\n".join(format_encounters(sel_encs, consts["character"]["guid"])))

    if args.summary:
        print(json.dumps(summarize(sel, consts), indent=1, default=str))

    if not args.no_write:
        out = args.out or os.path.join(locations.HOME, consts["paths"]["inputs_dir"],
                                       "pulls_" + os.path.splitext(os.path.basename(args.log[0]))[0] + ".json")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        doc = dict(schema_version=SCHEMA_VERSION, generated=dt.datetime.now().isoformat(timespec="seconds"),
                   source="combatlog", gap_s=args.gap if args.gap is not None else consts["pulls"]["gap_s"], logs=meta,
                   filters=dict(since=str(args.since), until=str(args.until), zone=args.zone,
                                min_mobs=args.min_mobs),
                   pulls=sel)
        if args.combatant:
            doc["encounters"] = sel_encs
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, default=str)
        print(f"wrote {len(sel)} pulls{f' and {len(sel_encs)} boss encounters' if args.combatant else ''} to {out}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
