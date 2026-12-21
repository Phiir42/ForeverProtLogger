"""Write the between-pull recovery report (pipeline/recovery.py) from the combat logs and the addon's gap records,
outside the background refresh.

    python pipeline/recovery_report.py [--sv <ForeverProtLogger.lua>] [--out-dir inputs/auto]
"""
import argparse
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import fpl_common, fpl_sv, recovery


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sv", help="the addon's SavedVariables (default: constants.yaml's)")
    parser.add_argument("--out-dir", type=Path, default=recovery.ROOT)
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    sv = args.sv or consts["paths"]["saved_variables"]
    # The background refresh keeps the cumulative records beside its save copy; read and add to the same archive, so
    # this report covers the pulls the save no longer holds.
    archive = recovery.ROOT / "save-copy" / Path(sv).name
    result = recovery.refresh(consts, fpl_sv.load_sv(sv), args.out_dir, sv=str(archive))
    print(f"{len(result['rows'])} dungeon gaps; see {args.out_dir / 'recovery.md'}")


if __name__ == "__main__":
    main()
