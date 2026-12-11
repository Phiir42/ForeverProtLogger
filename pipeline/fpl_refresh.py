"""Refresh the addon's gear scores and rotation orders from the latest saved data, and install them.

The game writes SavedVariables only on /reload or logout, and loads the addon's tables only on /reload
or launch, so a refresh shows in game on the next /reload after it finishes.

A refresh takes the latest complete snapshot (the current gear, talents and level) and the most recent
dungeon run recorded with combat logging. It exports that run, builds the gear score table, the rotation
comparison with the addon's orders and the advice table (talent order and consumables), and copies the tables
into the installed addon. It also rewrites the upgrade plan for the candidate list (inputs/gear-plan.md), which
is a report and not a table the addon loads. A run the score builder can't use (for example enemies far below
the character's level) is skipped for the next older one. The gear scores must build for anything to be
installed; the rotation, the advice and the upgrade plan are each left as they were when their step fails.
`--watch` repeats this whenever the SavedVariables file changes.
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
PLAN_ITEMS = Path("config") / "candidates" / "levels_48_60.yaml"   # the upgrade plan's candidates, under ROOT
# The plan's second score: enemies 5 levels higher whose hits are 1.5 times as large. Against a run whose enemies
# are 2 to 3 levels below the character, that stands for enemies 2 to 3 levels above.
PLAN_HARDER = ("5", "1.5")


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
    """Local time text (YYYY-MM-DDTHH:MM:SS) of an epoch, plus pad seconds, as the exporters' --since and --until take
    it."""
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


class StepTimeout(Exception):
    """A step ran past STEP_TIMEOUT_S. Unlike a step that exits with an error, which means the run is unusable and
    the next older run is tried, this says nothing about the data, so the watcher retries the whole refresh."""

    def __init__(self, script, log):
        super().__init__(f"{script} stopped after {STEP_TIMEOUT_S} s")
        self.log = log


def part_output(args):
    """args with the --out file replaced by a .part file beside it, and the (part, final) pair, or None without
    --out. The step writes the part file, and only a step that succeeds replaces the final one, so a step that fails
    or is stopped part way leaves the last good output (a reference export that exists is reused later)."""
    args = [str(a) for a in args]
    if "--out" not in args[:-1]:
        return args, None
    i = args.index("--out") + 1
    final = Path(args[i])
    part = final.with_name(f"{final.stem}.{os.getpid()}.part{final.suffix}")   # a manual run and the watcher may overlap
    args[i] = str(part)
    return args, (part, final)


def drop(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def step(log, *args):
    """Run a pipeline script with the venv's console Python from the repo root; append its result and last 3 output
    lines to log. True on success; raises StepTimeout when it runs past STEP_TIMEOUT_S."""
    started = time.monotonic()
    name = Path(str(args[0])).name
    args, out = part_output(args)
    try:
        result = subprocess.run([PY, *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, "PYTHONIOENCODING": "utf-8"}, creationflags=NO_WINDOW,
                                timeout=STEP_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        log.append(f"- `{name}` failed: stopped after {STEP_TIMEOUT_S} s")
        if out:
            drop(out[0])
        raise StepTimeout(name, log)
    ok = result.returncode == 0
    if out:
        if ok and not out[0].exists():
            ok = False
            result.stderr += f"\nno output written to {out[1].name}"
        if ok:
            os.replace(*out)
        else:
            drop(out[0])
    tail = (result.stdout + result.stderr).strip().splitlines()[-3:]
    log.append(f"- `{name}` {'ok' if ok else 'failed'} "
               f"({time.monotonic() - started:.0f} s): " + " / ".join(tail))
    return ok


def addon_dir(sv):
    """The installed addon beside the save file: <game>/WTF/Account/<account>/SavedVariables/<file> ->
    <game>/Interface/AddOns/ForeverProtLogger."""
    return Path(sv).resolve().parents[4] / "Interface" / "AddOns" / "ForeverProtLogger"


def toc_lists(sv, tables):
    """Whether the installed addon's toc loads every one of tables (False when there is no installed addon)."""
    try:
        listed = set((addon_dir(sv) / "ForeverProtLogger.toc").read_text(encoding="utf-8").split())
    except OSError:
        return False
    return all(t.name in listed for t in tables)


def install_tables(sv, tables):
    """Copy only the generated tables into the installed addon, whatever branch the checkout is on: the addon's own
    code is deploy.ps1's job. A table the installed toc doesn't list yet needs deploy.ps1 and a game restart."""
    dest = addon_dir(sv)
    try:
        listed = set((dest / "ForeverProtLogger.toc").read_text(encoding="utf-8").split())
    except OSError:
        return False, f"No installed addon at {dest}: run tools/deploy.ps1."
    missing = [t.name for t in tables if t.name not in listed]
    if missing:
        return False, (f"The installed addon doesn't load {', '.join(missing)} yet: run tools/deploy.ps1 once "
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
    """File name stem for a run: instance name in letters and digits, then its start as _YYYYMMDD_HHMM."""
    return re.sub(r"[^A-Za-z0-9]+", "_", run["instance"]).strip("_") + dt.datetime.fromtimestamp(run["since"]).strftime("_%Y%m%d_%H%M")


def refresh(sv, deploy=True, refine=True):
    """One refresh. Returns (installed, log lines)."""
    consts = fe.load_constants()
    db = fe.load_sv(sv)
    snaps = fe.snapshots(db)
    current = fe.pick_snapshot(snaps)
    log = [f"Snapshot #{current['id']}, level {fe.level_of(current)}."]
    WORK.mkdir(parents=True, exist_ok=True)
    for run in runs(db):
        name = slug(run)
        window = ["--since", local(run["since"], -1), "--until", local(run["until"], 1), "--instance", run["instance"],
                  "--no-diff", "--sv", sv]
        log.append(f"Trying {run['instance']}, {run['pulls']} pulls from {local(run['since'])} at level {run['level']}.")
        export = WORK / f"{name}_snap{current['id']}.json"
        if not step(log, ROOT / "pipeline" / "fpl_export.py", *window, "--out", export):
            continue
        scores, report = WORK / "ItemScoreData.lua", WORK / "encounter-gear-scores.md"
        if not step(log, ROOT / "pipeline" / "build_item_scores.py", "--inputs", export, "--sv", sv,
                    "--out", scores, "--report", report):
            continue
        reference = WORK / f"{name}_reference.json"
        if run["level"] == fe.level_of(current):
            reference = export
        elif not reference.exists():
            ref = reference_snapshot(snaps, run)
            if ref is None or not step(log, ROOT / "pipeline" / "fpl_export.py", *window, "--snapshot", ref["id"],
                                       "--out", reference):
                reference = saved_reference(run, export)
                if reference is None:
                    log.append("No export at the run's level for the rotation's reference: rotation left as it was.")
                else:
                    log.append(f"Reference: {reference.name}.")
        rotation = WORK / "RotationData.lua"
        rotated = reference is not None and step(
            log, ROOT / "pipeline" / "rotation_report.py", "--inputs", export, "--reference-inputs", reference,
            "--sv", sv, "--report", WORK / "rotation-comparison.md", "--addon-data", rotation, *(["--refine"] if refine else []))
        # The talent order and the consumables: the order is searched (minutes) only when the plan file no longer
        # fits the saved build. A failure or a timeout here leaves the gear scores and rotation to install as
        # before, so this step's timeout is not the whole refresh's.
        advice = WORK / "AdviceData.lua"
        try:
            advised = step(log, ROOT / "pipeline" / "advice_data.py", "--inputs", export, "--sv", sv,
                           "--out", advice, "--plan", WORK / "talent-plan.json")
        except StepTimeout:
            advised = False
        # The upgrade plan is a report for reading, so a failure or a timeout leaves the last plan and holds back
        # nothing else. It scores every candidate twice: about a minute for 326 items and 16 pulls.
        plan = WORK / "gear-plan.md"
        try:
            planned = (ROOT / PLAN_ITEMS).exists() and step(
                log, ROOT / "pipeline" / "gear_plan.py", "--inputs", export, "--sv", sv, "--items", ROOT / PLAN_ITEMS,
                "--harder", *PLAN_HARDER, "--report", plan, "--quiet")
        except StepTimeout:
            planned = False
        if not deploy:
            log.append(f"Built in {WORK.relative_to(ROOT)}; not installed (--no-deploy).")
            return True, log
        built = [(scores, "ItemScoreData.lua"), (report, "encounter-gear-scores.md")]
        if rotated:
            built += [(rotation, "RotationData.lua"), (WORK / "rotation-comparison.md", "rotation-comparison.md")]
        tables = [src for src, name in built if name.endswith(".lua")]
        if advised:
            built.append((advice, "AdviceData.lua"))
            # An addon installed before this table existed doesn't load it: the other tables still go in, and
            # deploy.ps1 adds this one from inputs/.
            if toc_lists(sv, [advice]):
                tables.append(advice)
            else:
                log.append("AdviceData.lua is built; the installed addon loads it after tools/deploy.ps1 and a game "
                           "restart.")
        if planned:
            built.append((plan, "gear-plan.md"))
        # inputs/ gets every build, since deploy.ps1 installs from it. Whether to install is judged against the
        # installed copies: after a failed install inputs/ already matches the build and the next refresh must try.
        for src, name in built:
            shutil.copyfile(src, ROOT / "inputs" / name)
        if all(same(src, addon_dir(sv) / src.name) for src in tables) and toc_lists(sv, tables):
            log.append("The gear scores, rotation and advice are unchanged: nothing to install.")
            return True, log
        ok, note = install_tables(sv, tables)
        log.append(note)
        return ok, log
    log.append("No usable dungeon run: nothing changed.")
    return False, log


def write_status(log):
    """Write log to inputs/auto/last-refresh.md under a timestamp heading. A failure to write it is printed, not
    raised, so the watcher keeps going."""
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


NO_FAILURES = (None, 0)


def check(sv, seen, failures, interval, refine, deploy, sleep=time.sleep):
    """One watch step. Returns the new (seen, failures); failures is (save time, count) for the save whose
    refreshes have failed.

    A save is handled once its time has held still for one interval (the game may still be writing it). An
    exception (often a file read while the game rewrote it, or a step that timed out) is retried on the next checks,
    RETRIES times, before the watcher waits for the next save. A newer save starts its own count. A refresh that
    ran and found nothing to do is not retried."""
    mtime = mtime_of(sv)
    if mtime is None or mtime == seen:
        return seen, failures
    sleep(interval)
    if mtime_of(sv) != mtime:
        return seen, failures
    count = failures[1] if failures[0] == mtime else 0
    try:
        _, log = refresh(sv, deploy=deploy, refine=refine)
    except Exception as exc:                                   # keep watching after any failure
        count += 1
        log = getattr(exc, "log", []) + [f"Refresh failed: {exc!r}"]
        if count <= RETRIES:
            log.append(f"Trying again in {interval:g} s (attempt {count + 1} of {RETRIES + 1}).")
            write_status(log)
            return seen, (mtime, count)
    write_status(log)
    return mtime, NO_FAILURES


def watch(sv, interval, refine, deploy=True):
    """Refresh after each save: the file's modification time changed and then held still for one interval."""
    state = WORK / "state.json"
    seen, failures = load_seen(state), NO_FAILURES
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
    try:
        ok, log = refresh(sv, deploy=not args.no_deploy, refine=not args.fast)
    except StepTimeout as exc:
        ok, log = False, exc.log
    write_status(log)
    print("\n".join(log))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
