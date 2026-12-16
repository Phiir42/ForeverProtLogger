"""Compare the addon's own records from play (SelfCheck.lua) with the installed addon, and write the result.

The addon saves, in FPLRotationDB, a row per login (the version that loaded, the generated tables it loaded with their
snapshot IDs, whether the styled panel attached, and at logout the client's blocked-action reports and the errors its
handlers raised) and, on each pull row, the panel's refresh time and the action bar highlight check. This script
checks those rows against the installed addon folder and writes a pass/fail list to inputs/auto/in-game-checks.md.
The refresh runs it on every build (fpl_refresh.refresh_calibrations).

    python pipeline/self_checks.py --sv <ForeverProtLogger.lua> [--addon <AddOns/ForeverProtLogger>] [--out FILE]
"""

import argparse
import re
from pathlib import Path

import fpl_common

import fpl_sv
from fpl_sv import lua
from generated import write_atomic

# Longest single panel refresh, in milliseconds, before the check fails: one frame at 60 frames a second, a judgement.
# The mock measures the refresh's Lua lines, not client time (tests/measure_scenarios.py).
FRAME_MS = 16.7
# Pull rows checked: the newest ones, as many as the addon keeps accuracy rows for.
PULLS = 200
TABLES = (("rotation_data", "RotationData.lua"), ("gear_scores", "ItemScoreData.lua"), ("advice", "AdviceData.lua"))


def rotation_db(path):
    """FPLRotationDB from the SavedVariables file, or {} when the file has none."""
    text = Path(path).read_text(encoding="utf-8")
    match = re.search(r"^FPLRotationDB\s*=", text, re.M)
    db = lua.decode(text[match.end():]) if match else {}
    return db if isinstance(db, dict) else {}


def installed_state(addon):
    """The installed addon's version and each generated table's snapshot ID (None when the file is missing)."""
    addon = Path(addon)
    state = {}
    try:
        toc = (addon / "ForeverProtLogger.toc").read_text(encoding="utf-8-sig")
        match = re.search(r"^## Version:\s*(\S+)", toc, re.M)
        state["version"] = match[1] if match else None
    except OSError:
        state["version"] = None
    for key, name in TABLES:
        try:
            table = (addon / name).read_text(encoding="utf-8")
            match = re.search(r'(?:\bsnapshot_id|\["snapshot_id"\])\s*=\s*(\d+)', table)
            state[key] = int(match[1]) if match else True
        except OSError:
            state[key] = None
    return state


def checks(db, recorder, installed):
    """[(name, "pass" | "fail" | "no data", detail)] for the newest session and the newest pulls."""
    out = []
    sessions = fpl_sv.as_list((db.get("self_checks") or {}).get("sessions"))
    if not sessions:
        return [("Self-check records", "no data", "no login since the self-check was installed (0.5.112)")]
    last = sessions[-1]
    version = installed.get("version")
    out.append(("Installed version loaded", "pass" if last.get("version") == version else "fail",
                f"loaded {last.get('version')}, installed {version}"))
    for key, name in TABLES:
        loaded, expected = last.get(key), installed.get(key)
        if expected is None and loaded is None:
            continue
        out.append((f"{name} loaded", "pass" if loaded == expected else "fail",
                    f"loaded snapshot {loaded}, installed snapshot {expected}"))
    out.append(("Styled panel attached", "pass" if last.get("view") and not last.get("view_error") else "fail",
                last.get("view_error") or ("attached" if last.get("view") else "not attached")))
    ended = [s for s in sessions if s.get("ended")]
    if ended:
        blocked = sum(s.get("blocked") or 0 for s in ended)
        first = next((s["blocked_first"] for s in ended if s.get("blocked_first")), None)
        out.append(("No action blocked by the client", "pass" if not blocked else "fail",
                    f"{blocked} in {len(ended)} sessions" + (f": {fpl_sv.as_list(first)[0]}" if first else "")))
        errors = sum(s.get("errors") or 0 for s in ended)
        listed = fpl_sv.as_list(recorder.get("errors"))[-3:]
        detail = f"{errors} in {len(ended)} sessions"
        if errors and listed:
            detail += "; latest: " + "; ".join(f"{e.get('where')}: {str(e.get('msg'))[:120]}" for e in listed)
        out.append(("No Lua error in the addon", "pass" if not errors else "fail", detail))
    else:
        out.append(("No action blocked by the client", "no data", "no logout recorded yet"))
    pulls = [p for p in fpl_sv.as_list(db.get("pulls"))[-PULLS:] if isinstance(p, dict) and p.get("check")]
    if not pulls:
        out.append(("Panel in pulls", "no data", "no pull since the self-check was installed"))
        return out
    failed = [p for p in pulls if p.get("error")]
    out.append(("Panel ran every pull without an error", "pass" if not failed else "fail",
                f"{len(failed)} of {len(pulls)} pulls" + (f": {failed[-1]['error']}" if failed else "")))
    refreshes = sum(p["check"].get("refreshes") or 0 for p in pulls)
    total = sum(p["check"].get("ms") or 0 for p in pulls)
    longest = max(p["check"].get("max_ms") or 0 for p in pulls)
    mean = total / refreshes if refreshes else 0.0
    out.append(("Panel refresh under one frame", "pass" if longest <= FRAME_MS else "fail",
                f"{refreshes} refreshes in {len(pulls)} pulls, mean {mean:.2f} ms, longest {longest:.2f} ms"))
    checked = sum(p["check"].get("glow_checked") or 0 for p in pulls)
    wrong = sum(p["check"].get("glow_wrong") or 0 for p in pulls)
    example = next((p["check"]["wrong"] for p in reversed(pulls) if p["check"].get("wrong")), None)
    out.append(("Highlight on the right button", "no data" if not checked else "pass" if not wrong else "fail",
                f"{wrong} of {checked} checks wrong" + (f"; latest: {example}" if example else "")))
    return out


def report(results):
    lines = ["# In-game self-checks", "", "Written by pipeline/self_checks.py from the addon's own records "
             "(SelfCheck.lua). A fail names what the client did differently from the mock.", "",
             "| Check | Result | Detail |", "|---|---|---|"]
    lines += [f"| {name} | {result} | {detail} |" for name, result, detail in results]
    return "\n".join(lines) + "\n"


def refresh(sv, addon, out, recorder=None):
    """Write the report for the save sv and the installed addon folder; returns the results. recorder is the save's
    ForeverProtLoggerDB when the caller has read it already."""
    results = checks(rotation_db(sv), recorder if recorder is not None else fpl_sv.load_sv(sv), installed_state(addon))
    write_atomic(out, report(results))
    return results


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
