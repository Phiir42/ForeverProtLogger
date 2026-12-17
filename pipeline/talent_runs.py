"""Talent builds compared over whole recorded dungeon runs, with mana, cooldowns and Forbearance carried from pull to
pull: the command line of talent_builds.py, whose docstring says how builds are played and read."""
import argparse
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import replay_experiment as rx
from pipeline import talent_builds
from pipeline.talent_builds import RUNS, SAVED, WORK, parse_build, play_builds, report


def main():
    parser = argparse.ArgumentParser(description=talent_builds.__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", type=Path, required=True,
                        help="An export whose snapshot is whole; its saved talents are the base build")
    parser.add_argument("--sv", type=Path, help="SavedVariables matching the template")
    parser.add_argument("--history", type=Path, default=WORK / "dungeon-history.json")
    parser.add_argument("--rotation-data", type=Path, default=WORK / "RotationData.lua",
                        help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--logs", type=Path, nargs="+", required=True, help="Combat logs holding the runs")
    parser.add_argument("--build", action="append", default=[], metavar="LABEL=TALENT+N,...",
                        help="A build: the saved build plus these points (repeatable)")
    parser.add_argument("--runs", type=int, default=RUNS, help="Paired trials per run and build")
    parser.add_argument("--level", type=int, help="The level the runs are weighted to (default: the template's)")
    parser.add_argument("--workers", type=int, help="Logs played at once (default: one fewer than the processors)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        builds: list[tuple[str, dict[str, int]]] = [(SAVED, {})] + [parse_build(b) for b in args.build]
    except ValueError as exc:
        parser.error(str(exc))
    rows = play_builds(args.template, args.sv, args.history, args.rotation_data, args.logs, builds, args.runs,
                       args.level, args.workers)
    if not rows:
        parser.exit(2, "No near dungeon run in these logs.\n")
    level = args.level or max(r["level"] for r in rows)
    rx.emit(report(rows, builds, level), args.report)


if __name__ == "__main__":
    main()
