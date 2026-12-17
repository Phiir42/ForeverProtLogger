"""Healing the character receives in recorded pulls: from the group's healer, from other players and from
the character's own effects, with the healer's mana.

Run once per combat log to write that log's rows (--log, --out), then once over the row files for the
report (--report). A row is one pull of combatlog_pulls.Parser with the heals that land on the character
from its start to the next pull or AFTER_S seconds after its end, whichever is first; healing after the
last hostile exchange is what the pull cost the healer to restore.

Log facts used here, read from the logs of 7 November to 13 December 2026: the advanced block of
SPELL_HEAL and SPELL_PERIODIC_HEAL describes the target (its health is after the heal), the block of
SPELL_CAST_SUCCESS describes the caster (its mana is after the cast, field 13 the cost), and a heal's
suffix is amount, base amount, overheal, absorbed, critical. A melee swing's SWING_DAMAGE block describes the
attacker; the character's health is read here at spell damage and heals and is carried between readings by the
logged damage and healing (health_at). (The swing's second line, SWING_DAMAGE_LANDED, carries the character's
block, which rotation_observations reads: there the health after every landed swing is known.) A party member's unit
flags carry 0x2 and a raid member's 0x4.
"""
import argparse
import json
from pathlib import Path
from statistics import mean
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import combatlog_lines
from pipeline.healer_observations import (LOOKBACK, SPLIT, THRESHOLD, calibration_lines, fit, report, scan,
                                          shipped_replays, validate, validation_table)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", help="one combat log to scan")
    ap.add_argument("--out", help="JSON file for the scanned log's rows")
    ap.add_argument("--report", nargs="+", help="row files to summarize")
    ap.add_argument("--summary-json", help="with --report, also write the per-pull summaries here")
    ap.add_argument("--validate", action="store_true",
                    help=f"with --report, fit the healer on logs before {SPLIT} and replay the later pulls")
    ap.add_argument("--calibration", action="store_true",
                    help="with --report, replay every healed pull with the shipped healer and print lowest health "
                         "and deaths by pull size (the survival target in ROADMAP.md)")
    ap.add_argument("--since", default="", help="with --calibration, only pulls starting at or after this ISO time")
    ap.add_argument("--lookback", type=float, default=LOOKBACK, help="seconds of damage the healer looks back on")
    ap.add_argument("--threshold", choices=("start", "land"), default=THRESHOLD,
                    help="fit the healer's threshold from its cast starts or from the missing health when its "
                         "heals land")
    ap.add_argument("--thresholds", nargs="*", default=("start", "land"),
                    help="with --validate and --lookbacks, the threshold kinds to compare")
    ap.add_argument("--lookbacks", type=float, nargs="*", default=(),
                    help="with --validate, compare these lookbacks on the earlier pulls first")
    args = ap.parse_args(argv)
    if args.log:
        rows = scan(args.log, combatlog_lines.read_constants())
        Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
        print(f"{args.log}: {len(rows)} pulls")
    if args.report:
        rows = [r for f in args.report for r in json.loads(Path(f).read_text(encoding="utf-8"))]
        text, pulls = report(rows)
        print(text)
        if args.summary_json:
            Path(args.summary_json).write_text(json.dumps(pulls, default=list), encoding="utf-8")
        if args.calibration:
            print("\n".join(calibration_lines(shipped_replays([r for r in rows if r["start"] >= args.since]))))
        if args.validate:
            train = [r for r in rows if r["start"] < SPLIT]
            test = [r for r in rows if r["start"] >= SPLIT]
            for threshold, lookback in [(t, lb) for t in args.thresholds for lb in args.lookbacks]:
                checked = validate(train, fit(train, lookback, threshold)[0], 60)
                err = {k: mean(abs(c["log"][k] - mean(r[k] for r in c["sim"])) for c in checked)
                       for k in ("healed", "raw", "low", "mana")}
                bias = {k: sum(mean(r[k] for r in c["sim"]) - c["log"][k] for c in checked) / len(checked)
                        for k in ("raw", "low", "true_low", "mana", "heals", "hots")}
                print(f"Threshold at {threshold}, lookback {lookback} s, bias per pull: healing with overheal "
                      f"{bias['raw']:+.0f}, lowest {100 * bias['low']:+.1f} read, {100 * bias['true_low']:+.1f} after "
                      f"any hit, mana {100 * bias['mana']:+.1f}, "
                      f"direct casts {bias['heals']:+.2f}, heals over time {bias['hots']:+.2f}")
                print(f"Lookback {lookback} s, fitted and replayed on the earlier pulls: mean abs. error per pull "
                      f"healing {err['healed']:.0f}, with overheal {err['raw']:.0f}, lowest health "
                      f"{100 * err['low']:.1f} points, healer mana {100 * err['mana']:.1f} points")
            healer, sizes = fit(train, args.lookback, args.threshold)
            print(f"Healer fitted on {len(train)} pulls before {SPLIT}: {healer}\nSamples: {sizes}\n")
            print(validation_table(validate(test, healer)))
            print()
            healer, sizes = fit(rows, args.lookback, args.threshold)
            print(f"Healer fitted on all {len(rows)} pulls: {healer}\nSamples: {sizes}")


if __name__ == "__main__":
    main()
