"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import argparse
from contextlib import nullcontext
from pathlib import Path
import sys
import yaml
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import gear_payload
from pipeline import inventory_review
from pipeline import inventory_verdicts
from pipeline import sampling_errors
from pipeline import candidate_items
from pipeline.generated import table_file, write_atomic
from pipeline.recordings import item_key, match_recordings
from model import model_modes
from pipeline import rotation_observations
from pipeline.score_tables import build, gear_inputs, history_argument
from model.run_rejected import EXIT_STATUS, RunRejected


def main() -> None:
    from pipeline import item_score_report
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Single-zone fpl_export.py model JSON")
    parser.add_argument("--sv", type=Path, help="Override the export's SavedVariables path")
    parser.add_argument("--logs", nargs="+", help="Override native log discovery")
    parser.add_argument("--out", type=Path, default=locations.INPUTS / "ItemScoreData.lua")
    parser.add_argument("--report", type=Path, help="Also write a readable swap comparison")
    parser.add_argument("--rate-only", action="store_true",
                        help="Use analytical stat weights instead of event measurements")
    history_argument(parser)
    parser.add_argument("--write-measurements", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--sampling-errors", type=Path,
                        help="Also write how far this build's simulations could move with other rolls or pulls "
                             "(sampling_errors.py). The scores are the same with and without it")
    parser.add_argument("--candidates", type=Path,
                        help="Also score this candidate list (config/candidates/*.yaml) into the table's catalog")
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        overlaps: dict = {}
        recordings = None
        if args.report:
            pairs = match_recordings(data, consts, args.logs)
            traces = rotation_observations.extract_timelines(pairs, consts, args.logs)
            recordings = pairs, traces
        with sampling_errors.recording(weights=True) if args.sampling_errors else nullcontext() as recorder:
            inputs = gear_inputs(data, db, consts, args.history, corrections=not args.rate_only,
                                 write=args.write_measurements)
        if recorder:
            try:
                recorder.write(args.sampling_errors)
            except Exception as exc:  # diagnostics never stop the build
                print(f"Sampling errors not written: {exc}", file=sys.stderr)
        inventory: dict = {}
        spec = yaml.safe_load(args.candidates.read_text(encoding="utf-8")) if args.candidates else {}
        cands = candidate_items.records(spec) if spec.get("items") else []
        cache = build(data, db, consts, args.logs, args.formulas, extra_bags=cands, overlaps=overlaps,
                      recordings=recordings, inventory=inventory,
                      repeats=recorder.repeats() if recorder else None, **inputs)
        if cands:
            cache["catalog"] = candidate_items.catalog(cache, cands, spec)
        notes = inventory_review.contribution_text(cache, inventory, item_key)
        cache["trade_ups"] = inventory_verdicts.trade_ups(cache, inventory)
        cache["verdicts"] = inventory_verdicts.verdicts(cache, inventory, item_key)
        # The refresh archives the save's texts before it builds (snapshot_archive.update); the addon then drops the
        # texts last seen at or before snapshot_id (Snap.archive).
        cache["texts_archived"] = True
        write_atomic(args.out, table_file("FPLGearScores", "pipeline/build_item_scores.py",
                                          gear_payload.for_addon(cache, notes)))
        if args.report:
            from pipeline import seal_planner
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
