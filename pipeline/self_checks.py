"""Compare the addon's own records from play (SelfCheck.lua) with the installed addon, and write the result.

The addon saves, in FPLRotationDB, a row per login (the version that loaded, the generated tables it loaded with their
snapshot IDs, whether the styled panel attached, and at logout the client's blocked-action reports and the errors its
handlers raised) and, on each pull row, the panel's refresh time and the action bar highlight check. This script
checks those rows against the installed addon folder and writes a pass/fail list to inputs/auto/in-game-checks.md.
The refresh runs it on every build (fpl_refresh.refresh_calibrations).

    python pipeline/self_checks.py --sv <ForeverProtLogger.lua> [--addon <AddOns/ForeverProtLogger>] [--out FILE]
"""
import _paths  # noqa: F401
import argparse
from pathlib import Path
import fpl_common
from client_checks import refresh


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sv", type=Path, required=True, help="The addon's SavedVariables file")
    parser.add_argument("--addon", type=Path, help="Installed addon folder (default: beside the save's game folder)")
    parser.add_argument("--out", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/in-game-checks.md")
    args = parser.parse_args()
    addon = args.addon or Path(args.sv).resolve().parents[4] / "Interface" / "AddOns" / "ForeverProtLogger"
    for name, result, detail in refresh(args.sv, addon, args.out):
        print(f"{result:8} {name}: {detail}")


if __name__ == "__main__":
    main()
