"""Refresh the addon's gear scores and rotation orders from the latest saved data, and install them.

The game writes SavedVariables only on /reload or logout, and loads the addon's tables only on /reload
or launch, so a refresh shows in game on the next /reload after it finishes.

A refresh takes the latest complete snapshot (the current gear, talents and level) and the most recent
dungeon run recorded with combat logging. It exports that run, builds the gear score table and the
rotation comparison with the addon's orders, and copies the two tables into the installed addon. A run the score builder can't use
(for example enemies far below the character's level) is skipped for the next older one. Nothing is
installed unless every step succeeds. `--watch` repeats this whenever the SavedVariables file changes.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

import fpl_export as fe

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "inputs" / "auto"
PY = re.sub(r"pythonw(\.exe)?$", r"python\1", sys.executable)   # the steps print; pythonw has no console
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # run hidden under pythonw
RUN_GAP_S = 3600          # pulls further apart than this belong to different runs
MIN_PULLS = 5
STEP_TIMEOUT_S = 900      # a step that runs longer than this is stopped and counts as failed
RETRIES = 2               # refresh attempts after a failure before waiting for the next save


def runs(db):
    """Dungeon pulls grouped into runs, newest first: instance, first and last pull start, level, logged pulls."""
    out = []
    for p in sorted(fe.recorded_pulls(db), key=lambda p: p["start"]):
        inst = p.get("instance")
        name = inst.get("name") if isinstance(inst, dict) else None
        if not name:
            continue
        logged = 1 if p.get("logging") is True else 0     # the addon's reading; the log itself decides in the export
        last = out[-1] if out else None
        if last and last["instance"] == name and p["start"] - last["until"] <= RUN_GAP_S and last["level"] == p.get("level"):
            last["until"], last["pulls"] = p["start"], last["pulls"] + logged
        else:
            out.append(dict(instance=name, since=p["start"], until=p["start"], level=p.get("level"), pulls=logged))
    return [r for r in reversed(out) if r["pulls"] >= MIN_PULLS]


def local(epoch, pad=0):
    return dt.datetime.fromtimestamp(epoch + pad).strftime("%Y-%m-%dT%H:%M:%S")


def reference_snapshot(snaps, run):
    """The latest whole snapshot at the run's level taken before the run ended, for the rotation's reference."""
    found = None
    for s in snaps:
        if s.get("complete") and not s.get("slim") and fe.level_of(s) == run["level"] and s.get("time", 0) <= run["until"]:
            found = s
    return found


def saved_reference(run, export):
    """An earlier export of the same pulls made at the run's level (before the addon slimmed its snapshot)."""
    try:
        ledger = {(p["log"], p["index"]) for p in json.loads(export.read_text(encoding="utf-8"))["per_pull"]
                  if not p.get("skip")}
    except (OSError, ValueError, KeyError):
        return None
    for path in sorted((ROOT / "inputs").glob("*.json")) + sorted(WORK.glob("*_reference.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            if (d["snapshot"]["level"] == run["level"] and d["selection"].get("instance") == run["instance"]
                    and {(p["log"], p["index"]) for p in d["per_pull"] if not p.get("skip")} == ledger):
                return path
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def step(log, *args):
    started = time.monotonic()
    try:
        result = subprocess.run([PY, *map(str, args)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW,
                                timeout=STEP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        log.append(f"- `{Path(str(args[0])).name}` failed: stopped after {STEP_TIMEOUT_S} s")
        return False
    tail = (result.stdout + result.stderr).strip().splitlines()[-3:]
    log.append(f"- `{Path(str(args[0])).name}` {'ok' if result.returncode == 0 else 'failed'} "
               f"({time.monotonic() - started:.0f} s): " + " / ".join(tail))
    return result.returncode == 0


def addon_dir(sv):
    """The installed addon beside the save file: <game>/WTF/Account/<account>/SavedVariables/<file> ->
    <game>/Interface/AddOns/ForeverProtLogger."""
    return Path(sv).resolve().parents[4] / "Interface" / "AddOns" / "ForeverProtLogger"


def install_tables(sv, tables):
    """Copy only the generated tables into the installed addon, whatever branch the checkout is on: the addon's own
    code is deploy.ps1's job. A table the installed toc doesn't list yet needs deploy.ps1 and a game restart."""
    dest = addon_dir(sv)
    try:
        listed = set((dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").split())
    except OSError:
        return False, f"No installed addon at {dest}: run scripts/deploy.ps1."
    missing = [t.name for t in tables if t.name not in listed]
    if missing:
        return False, (f"The installed addon doesn't load {', '.join(missing)} yet: run scripts/deploy.ps1 once "
                       "and restart the game.")
    for t in tables:
        shutil.copyfile(t, dest / t.name)
    return True, "Installed " + ", ".join(t.name for t in tables) + " in the game: type /reload to load it."


def same(a, b):
    """Whether two files hold the same bytes (a missing one differs)."""
    try:
        return Path(a).read_bytes() == Path(b).read_bytes()
    except OSError:
        return False


def slug(run):
    return re.sub(r"[^A-Za-z0-9]+", "_", run["instance"]).strip("_") + dt.datetime.fromtimestamp(run["since"]).strftime("_%Y%m%d_%H%M")


def refresh(sv, deploy=True, refine=True):
    """One refresh. Returns (result, log lines): True when the tables were built (and installed, or already
    installed), False when a step or the install failed, None when there was no dungeon run to use."""
    consts = fe.load_constants()
    db = fe.load_sv(sv)
    snaps = fe.snapshots(db)
    current = fe.pick_snapshot(snaps)
    log = [f"Snapshot #{current['id']}, level {fe.level_of(current)}."]
    WORK.mkdir(parents=True, exist_ok=True)
    failed = False
    for run in runs(db):
        name = slug(run)
        window = ["--since", local(run["since"], -1), "--until", local(run["until"], 1), "--instance", run["instance"],
                  "--no-diff", "--sv", sv]
        log.append(f"Trying {run['instance']}, {run['pulls']} pulls from {local(run['since'])} at level {run['level']}.")
        export = WORK / f"{name}_snap{current['id']}.json"
        if not step(log, ROOT / "scripts" / "fpl_export.py", *window, "--out", export):
            failed = True
            continue
        scores, report = WORK / "ItemScoreData.lua", WORK / "encounter-gear-scores.md"
        if not step(log, ROOT / "scripts" / "build_item_scores.py", "--inputs", export, "--sv", sv,
                    "--out", scores, "--report", report):
            failed = True
            continue
        # The rotation projects from the gear worn during the run to today's, so its reference is the snapshot
        # in effect during the run, even at the same level.
        reference = WORK / f"{name}_reference.json"
        if not reference.exists():
            ref = reference_snapshot(snaps, run)
            if ref is None or not step(log, ROOT / "scripts" / "fpl_export.py", *window, "--snapshot", ref["id"],
                                       "--out", reference):
                reference = saved_reference(run, export)
                if reference is None:
                    log.append("No export at the run's level for the rotation's reference: rotation left as it was.")
                else:
                    log.append(f"Reference: {reference.name}.")
        rotation = WORK / "RotationData.lua"
        rotated = reference is not None and step(
            log, ROOT / "scripts" / "rotation_report.py", "--inputs", export, "--reference-inputs", reference,
            "--sv", sv, "--report", WORK / "rotation-comparison.md", "--addon-data", rotation, *(["--refine"] if refine else []))
        if reference is not None and not rotated:
            log.append("The rotation comparison failed: nothing installed.")
            return False, log
        if not deploy:
            log.append(f"Built in {WORK.relative_to(ROOT)}; not installed (--no-deploy).")
            return True, log
        built = [(scores, "ItemScoreData.lua"), (report, "encounter-gear-scores.md")]
        if rotated:
            built += [(rotation, "RotationData.lua"), (WORK / "rotation-comparison.md", "rotation-comparison.md")]
        tables = [src for src, name in built if name.endswith(".lua")]
        if all(same(src, addon_dir(sv) / src.name) for src in tables):     # compared with what the game loads
            log.append("The gear scores and rotation are unchanged: nothing to install.")
            return True, log
        for src, name in built:
            shutil.copyfile(src, ROOT / "inputs" / name)
        ok, note = install_tables(sv, tables)
        log.append(note)
        return ok, log
    if failed:
        log.append("Every dungeon run failed a step: nothing changed.")
        return False, log
    log.append("No usable dungeon run: nothing changed.")
    return None, log


def write_status(log):
    """Write last-refresh.md; a failure to write it is printed, not raised, so the watcher keeps going."""
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        WORK.mkdir(parents=True, exist_ok=True)
        (WORK / "last-refresh.md").write_text(f"# Refresh, {stamp}\n\n" + "\n".join(log) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"Cannot write the refresh status: {exc}", file=sys.stderr)


def mtime_of(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def load_seen(state):
    """The save time the last refresh handled; a missing or damaged state file means none."""
    try:
        return json.loads(state.read_text(encoding="utf-8")).get("mtime")
    except (OSError, ValueError, AttributeError):
        return None


def save_seen(state, mtime):
    try:
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"mtime": mtime}), encoding="utf-8")
    except OSError as exc:
        print(f"Cannot write {state}: {exc}", file=sys.stderr)


def check(sv, seen, failures, interval, refine, deploy, sleep=time.sleep):
    """One watch step. Returns the new (seen, failures).

    A save is handled once its time has held still for one interval (the game may still be writing it). An
    exception or a failed step (often a file read while the game rewrote it) is retried on the next checks,
    RETRIES times, before the watcher waits for the next save. A refresh that found nothing to do is not
    retried."""
    mtime = mtime_of(sv)
    if mtime is None or mtime == seen:
        return seen, failures
    sleep(interval)
    if mtime_of(sv) != mtime:
        return seen, failures
    try:
        ok, log = refresh(sv, deploy=deploy, refine=refine)
    except Exception as exc:                                   # keep watching after any failure
        ok, log = False, [f"Refresh failed: {exc!r}"]
    if ok is False:
        failures += 1
        if failures <= RETRIES:
            log.append(f"Trying again in {interval:g} s (attempt {failures + 1} of {RETRIES + 1}).")
            write_status(log)
            return seen, failures
    failures = 0
    write_status(log)
    return mtime, failures


def watch(sv, interval, refine, deploy=True):
    """Refresh after each save: the file's modification time changed and then held still for one interval."""
    state = WORK / "state.json"
    seen, failures = load_seen(state), 0
    while True:
        new, failures = check(sv, seen, failures, interval, refine, deploy)
        if new != seen:
            seen = new
            save_seen(state, seen)
        time.sleep(interval)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    ap.add_argument("--watch", action="store_true", help="keep running and refresh after each save")
    ap.add_argument("--interval", type=float, default=15, help="seconds between checks in --watch (default 15)")
    ap.add_argument("--no-deploy", action="store_true", help="build the tables but don't install them")
    ap.add_argument("--fast", action="store_true", help="skip the rotation search's finer second pass")
    args = ap.parse_args()
    sv = args.sv or fe.load_constants()["paths"]["saved_variables"]
    if args.watch:
        watch(sv, args.interval, not args.fast, not args.no_deploy)
    ok, log = refresh(sv, deploy=not args.no_deploy, refine=not args.fast)
    write_status(log)
    print("\n".join(log))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
