"""Write one export per recorded run for replaying it with the character sheet of its day.

The addon keeps only the newest snapshots whole (settings.keep_full_snapshots, 3, and those the PC has not archived)
and slims the rest, and an export of a run needs a whole one, so a run could only be replayed with a later sheet,
and once every snapshot of its level was slimmed, not at all. Here each run (run_windows.runs: one dungeon instance
or one outdoor zone, no gap over an hour, no level-up) is exported with `fpl_export.py --restored` and the newest
snapshot taken at or before its first pull, or the first one taken during the run when none was. The exports feed
`sim_errors.py --inputs` and `pull_sim_report.py --validate`, never gear scores or advice.

    python pipeline/replay_exports.py --sv <SavedVariables> [<older copy> ...] [--out-dir inputs/replay]

With several files, a run found in an earlier one is not exported again from a later one.
"""
import argparse
import contextlib
import io
import sys
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import fpl_build
from pipeline import fpl_sv
from pipeline import run_windows


def run_sheet(snaps, run):
    """The snapshot whose sheet a replay of the run uses, or None."""
    done = [s for s in snaps if s.get("complete") and s.get("stats") and s.get("time")]
    before = [s for s in done if s["time"] <= run["since"]]
    if before:
        return before[-1]
    return next((s for s in done if s["time"] <= run["until"]), None)


def export_runs(sv_paths, out_dir, force=False, out=sys.stdout):
    """Export every run of the save files; returns [(name, outcome)]."""
    out_dir.mkdir(parents=True, exist_ok=True)
    seen, results = set(), []
    for sv in sv_paths:
        db = fpl_sv.load_sv(str(sv))
        snaps = fpl_sv.snapshots(db)
        for run in sorted(run_windows.runs(db), key=lambda r: r["since"]):
            stem = run_windows.slug(run)
            if stem in seen:
                continue
            seen.add(stem)
            sheet = run_sheet(snaps, run)
            if sheet is None:
                results.append((stem, "no snapshot at or before the run"))
                continue
            path = out_dir / f"{stem}_snap{sheet['id']}.json"
            if path.exists() and not force:
                results.append((path.name, "kept"))
                continue
            args = fpl_build.options(sv=str(sv), snapshot=sheet["id"], restored=True,
                                     since=run_windows.local(run["since"], -1),
                                     until=run_windows.local(run["until"], 1), instance=run["instance"], no_diff=True,
                                     out=str(path))
            printed, errors = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
                code = fpl_build.run(args)
            pulls = next((ln.strip() for ln in printed.getvalue().splitlines() if ln.startswith("pulls:")), "")
            results.append((path.name, pulls.rsplit(": ", 1)[-1] if code == 0 else errors.getvalue().strip()))
    for name, outcome in results:
        print(f"{name}: {outcome}", file=out)
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", nargs="+", required=True,
                    help="SavedVariables files, newest first (the live save, then older copies)")
    ap.add_argument("--out-dir", type=Path, default=locations.INPUTS / "replay",
                    help="Where the exports go (default inputs/replay)")
    ap.add_argument("--force", action="store_true", help="Export again a run whose file exists")
    args = ap.parse_args(argv)
    export_runs(args.sv, args.out_dir, args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
