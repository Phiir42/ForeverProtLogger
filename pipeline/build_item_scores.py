"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import _paths  # noqa: F401
import argparse
from pathlib import Path
import sys
import yaml
import fpl_common
import fpl_sv
import gear_payload
import inventory_review
import inventory_verdicts
import candidate_items
from generated import lua, write_atomic
from recordings import item_key, match_recordings
import model_modes
import rotation_observations
from score_tables import ROOT, build, gear_inputs, history_argument
from run_rejected import EXIT_STATUS, RunRejected


def main():
    import item_score_report
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Single-zone fpl_export.py model JSON")
    parser.add_argument("--sv", type=Path, help="Override the export's SavedVariables path")
    parser.add_argument("--logs", nargs="+", help="Override native log discovery")
    parser.add_argument("--out", type=Path, default=ROOT / "inputs" / "ItemScoreData.lua")
    parser.add_argument("--report", type=Path, help="Also write a readable swap comparison")
    parser.add_argument("--rate-only", action="store_true",
                        help="Use analytical stat weights instead of event measurements")
    history_argument(parser)
    parser.add_argument("--write-measurements", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--candidates", type=Path,
                        help="Also score this candidate list (config/candidates/*.yaml) into the table's catalog")
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        overlaps = {}
        recordings = None
        if args.report:
            pairs = match_recordings(data, consts, args.logs)
            traces = rotation_observations.extract_timelines(pairs, consts, args.logs)
            recordings = pairs, traces
        inputs = gear_inputs(data, db, consts, args.history, corrections=not args.rate_only,
                             write=args.write_measurements)
        inventory = {}
        spec = yaml.safe_load(args.candidates.read_text(encoding="utf-8")) if args.candidates else {}
        cands = candidate_items.records(spec) if spec.get("items") else []
        cache = build(data, db, consts, args.logs, args.formulas, extra_bags=cands, overlaps=overlaps,
                      recordings=recordings, inventory=inventory, **inputs)
        if cands:
            cache["catalog"] = candidate_items.catalog(cache, cands, spec)
        notes = inventory_review.contribution_text(cache, inventory, item_key)
        cache["verdicts"] = inventory_verdicts.verdicts(cache, inventory, item_key)
        # The refresh archives the save's texts before it builds (snapshot_archive.update); the addon then drops the
        # texts last seen at or before snapshot_id (Snap.archive).
        cache["texts_archived"] = True
        payload = lua(gear_payload.for_addon(cache, notes))
        write_atomic(args.out,
                     "-- Generated locally by pipeline/build_item_scores.py\nFPLGearScores = " + payload + "\n")
        if args.report:
            import seal_planner
            plan = seal_planner.build(data, db, consts, pairs, traces, gear_only=True)
            extra = seal_planner.gear_lines((plan or {}).get("gear"))
            write_atomic(args.report, item_score_report.report(cache, overlaps, inventory) + "\n".join(extra) + "\n")
    except RunRejected as exc:
        parser.exit(EXIT_STATUS, f"Cannot build item scores: {exc}\n")
    except (ValueError, fpl_common.Stop, OSError) as exc:
        parser.exit(2, f"Cannot build item scores: {exc}\n")
    print(f"{cache['zone']}: {len(cache['profiles'])} encounter profiles, {len(cache['items'])} scored items, "
          f"{len(cache.get('catalog') or {})} listed items -> {args.out}")
    for name, reason in cache["omitted"].items():
        print(f"No survival weights available for {name}. {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
