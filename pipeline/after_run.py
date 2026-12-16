"""After each dungeon run, compare what the evidence before the run predicted with what the run did.

A run is one dungeon in one combat log (the dungeon history's session and zone) with MIN_RUN_PULLS or more pulls.
It counts as finished SETTLE_S after its last pull. For each finished run that has no row file yet,
holdout_runs.run_rows cuts the dungeon history, the enemy kinds and the projections of unrecorded dungeons at the
run's session and plays two predictions with the installed advice: "forecast", the run's dungeon (its catalog
projection on a first visit, its earlier pulls otherwise), and "planner", the near-level pulls the gear scores and
the advice are built from. The run's own pulls are played the same way, so the difference is the cost of not having
seen the run with the simulator held fixed, and once more with other seeds for the noise floor. The log's pulls are
replayed with the casts made and with the advice.

Outputs, under inputs/auto: after-run/rows/<session>_<zone>.json (holdout_runs rows), after-run/<session>_<zone>.md
(the run's summary), after-run.md (the newest summary and a list of the earlier ones) and weight-errors.json, each
stat's error in Stamina equivalents measured on every row file, which encounter_scores uses for the gear score
margins in place of its constants.

The background refresh (fpl_refresh.py --watch) starts `after_run.py --auto` while no save waits to be built and
stops it when one arrives; the next quiet moment starts it again.
"""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time
import traceback

import _paths  # noqa: F401
import model_modes
from generated import write_atomic
import fpl_common
import fpl_sv
import weight_error_file
import holdout_runs as hr
import rotation_cumulative as rc
from replay_experiment import load_orders

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "inputs" / "auto"
MIN_RUN_PULLS = 10         # fewer pulls give no band with hr.MIN_PULLS own pulls; a judgement
SETTLE_S = 1800            # a run is finished this long after its last pull; fpl_refresh.RUN_GAP_S is 3600
FIRST_LOOKBACK_S = 86400   # on the first start, runs finished up to this long ago are reported
RUNS = 20                  # simulator runs per shape; Maraudon (84 pulls) took 4 minutes on one core, as on Windows
SOURCES = {"dungeon": "Forecast", "level": "Planner"}
SHOWN = ("taken", "lowest", "threat", "healer", "seconds")
MIN_BAND_PULLS = 3         # bands with fewer own pulls are left out of the summary table
RETRIES = 2                # failed attempts at one run before it is skipped
SHORT = dict(seconds="Pull length (s)", threat="Threat/s", dealt="Damage dealt/s", taken="Damage taken/s",
             lowest="Lowest health", spent="Mana spent per pull", healer="Healer's pool spent on you per pull")


def folder(work=WORK):
    return work / "after-run"


def run_id(session, zone):
    return f"{session.replace(':', '')}_{''.join(c if c.isalnum() else '_' for c in zone)}"


def finished_runs(sessions, now, settle_s=SETTLE_S):
    """[{session, zone, pulls, end}] of every run in the dungeon history whose last pull ended settle_s ago."""
    out = []
    for key, session in sessions.items():
        by_zone = {}
        for row in session.get("rows", []):
            if row.get("zone") and row.get("t1"):
                by_zone.setdefault(row["zone"], []).append(row["t1"])
        for zone, ends in by_zone.items():
            if len(ends) >= MIN_RUN_PULLS and max(ends) <= now - settle_s:
                out.append(dict(session=key, zone=zone, pulls=len(ends), end=max(ends)))
    return sorted(out, key=lambda r: r["end"], reverse=True)


def load_state(work=WORK, now=None):
    path = folder(work) / "state.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return dict(since=(now or time.time()) - FIRST_LOOKBACK_S, failures={})


def save_state(state, work=WORK):
    write_atomic(folder(work) / "state.json", json.dumps(state, indent=1))


def pending(work=WORK, now=None, sessions=None):
    """Finished runs after the state's start time that have no row file and have not failed RETRIES + 1 times,
    newest first."""
    now = now or time.time()
    state = load_state(work, now)
    if sessions is None:
        try:
            sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
        except (OSError, ValueError, KeyError):
            return []
    rows = folder(work) / "rows"
    return [r for r in finished_runs(sessions, now)
            if r["end"] >= state["since"] and not (rows / f"{run_id(r['session'], r['zone'])}.json").exists()
            and state.get("failures", {}).get(run_id(r["session"], r["zone"]), 0) <= RETRIES]


def log_for(consts, session):
    """The combat log whose history session key is `session`, the current folder before the archive."""
    import enemy_profiles as ep
    for key in ("combat_logs_dir", "combat_log_archive"):
        d = consts["paths"].get(key)
        if d and os.path.isdir(d):
            for path in sorted(Path(d).glob("*WoWCombatLog-*.txt")):
                if ep.session_key(path.name) == session:
                    return path
    return None


def template(consts, db, work=WORK):
    """A log_sheet_replays.Template from the newest export in `work` whose snapshot is still whole in the save."""
    import log_sheet_replays as lsr
    exports = sorted(work.glob("*_snap*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    errors = []
    for path in exports[:8]:
        try:
            return lsr.Template(model_modes.load_inputs(path), db, consts), path
        except Exception as exc:  # an export whose snapshot was slimmed or that an older exporter wrote
            errors.append(f"{path.name}: {exc}")
    raise fpl_common.Stop("no export with a whole snapshot: " + "; ".join(errors[:3]))


def analyse(run, consts, sessions, work=WORK, runs=RUNS, jobs=None, sv=None, log=None):
    """The holdout row of one run, or None when the log has no replayable pull of it."""
    import upcoming_dungeons as up
    log = log or log_for(consts, run["session"])
    if log is None:
        raise fpl_common.Stop(f"no combat log for the session {run['session']}")
    db = fpl_sv.load_sv(sv or consts["paths"]["saved_variables"])
    tmpl, _ = template(consts, db, work)
    scan = json.loads((work / "enemy-scan.json").read_text(encoding="utf-8"))
    orders = load_orders(work / "RotationData.lua")
    jobs = jobs or max(1, min(4, (os.cpu_count() or 2) // 2))   # used only where processes can fork
    catalog = up.load_catalog(before=run["session"])
    rows = hr.run_rows(str(log), {run["zone"]}, sessions, scan, tmpl, orders, runs, jobs, catalog,
                       sources=tuple(SOURCES))
    return rows[0] if rows else None


# ----- summary -----

def _cell(value, measure):
    if value is None:
        return "-"
    if measure == "lowest":
        return f"{value:.0%}"
    if measure == "healer":
        return f"{value:.1%}"
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.1f}"


def _error(pred, own, measure):
    if pred is None or own is None:
        return None
    return pred - own if measure == "lowest" else hr.relative(pred, own)


def _error_text(err, measure):
    if err is None:
        return ""
    return f" ({round(err * 100) or 0:+d} pts)" if measure == "lowest" else f" ({err:+.0%})"


def summary(row, errors=None, previous=None):
    """The run's Markdown summary. `errors` and `previous` are this and the earlier weight-errors.json."""
    first = min((p["start"] for p in row["pulls"] if p.get("start")), default=row["session"])
    when = dt.datetime.fromisoformat(first).strftime("%d %B %Y").lstrip("0")
    lines = [f"# {row['zone']}, {when}", "",
             f"Level {row['level']}, {len(row['pulls'])} pulls replayed from the log ({row['history_pulls']} in the "
             f"history), {'first visit' if row['first_visit'] else 'seen before'}, "
             f"{'with' if row['healer'] else 'without'} the group healer. Predicted from the "
             f"{row['prior_sessions']} sessions before the run.", "",
             "Forecast is the dungeon's projection (its earlier pulls when it had been run); planner is the "
             "near-level pulls the gear scores and advice are built from. Both, and the run's own pulls (Run), are "
             "played by the simulator with the installed advice, so their difference is the forecast's error alone. "
             "Log is what the log recorded with your casts. Lowest health errors are in points.", ""]
    own = hr.band_totals(row["sources"]["own pulls"])
    noise = hr.band_totals(row["sources"].get(hr.RESEED, []))
    logged = hr.logged_totals(row["pulls"], "log_values")
    preds = {name: hr.band_totals(row["sources"][src]) for src, name in SOURCES.items() if src in row["sources"]}
    lines += ["| Band | Measure | Log | Run | " + " | ".join(preds) + " |", "|---|---|---:|---:|" + "---:|" * len(preds)]
    worst = []
    for band in rc.BANDS:
        if band not in own or own[band]["pulls"] < MIN_BAND_PULLS:
            continue
        for i, m in enumerate(SHOWN):
            o = own[band].get(m)
            if m == "healer" and o is None:
                continue
            cells = [_cell(logged.get(band, {}).get(m), m), _cell(o, m)]
            seed = _error(noise.get(band, {}).get(m), o, m)
            for name, totals in preds.items():
                p = totals.get(band, {}).get(m)
                err = _error(p, o, m)
                cells.append(_cell(p, m) + _error_text(err, m))
                if err is not None and m in ("taken", "lowest", "threat"):
                    worst.append((abs(err) / (0.01 if m == "lowest" else 0.05), name, band, m, err, seed))
            label = f"{band} ({own[band]['pulls']})" if i == 0 else ""
            lines.append(f"| {label} | {SHORT[m]} | " + " | ".join(cells) + " |")
    lines.append("")
    if worst:
        _, name, band, m, err, seed = max(worst, key=lambda w: w[0])
        seed_text = f"; two seed sets of the same pulls differ by {abs(seed):.1%}" if seed is not None and m != "lowest" else ""
        lines += [f"Largest miss: {name.lower()} {SHORT[m].lower()} on {band}{_error_text(err, m)}{seed_text}.", ""]
    lines += advice_lines(row)
    lines += margin_lines(errors, previous)
    return "\n".join(lines) + "\n"


def advice_lines(row):
    """The log's pulls replayed with the advice against the casts you made, per band."""
    recorded = hr.logged_totals(row["pulls"], "recorded")
    advice = hr.logged_totals(row["pulls"], "advice")
    out = []
    for band in rc.BANDS:
        if band not in recorded or band not in advice:
            continue
        r, a = recorded[band], advice[band]
        parts = []
        for m in ("taken", "lowest", "threat"):
            err = _error(a.get(m), r.get(m), m)
            if err is not None:
                parts.append(f"{SHORT[m].lower()}{_error_text(err, m)}")
        # Mana regeneration can make net spending zero or negative, reversing percentage comparisons.
        if a.get("spent") is not None and r.get("spent") is not None:
            parts.append(f"net mana spent per pull ({a['spent'] - r['spent']:+.0f})")
        if parts:
            out.append(f"- {band} ({r['pulls']} pulls): " + ", ".join(parts))
    if not out:
        return []
    return ["Advice against your casts, the log's pulls replayed both ways (advice minus your casts):", ""] + out + [""]


def margin_lines(errors, previous):
    if not errors or not errors.get("stats"):
        return []
    old = (previous or {}).get("stats", {})
    parts = []
    for stat, e in sorted(errors["stats"].items()):
        before = old.get(stat, {}).get("error")
        used = "" if e["samples"] >= weight_error_file.MEASURED_MIN_SAMPLES else ", not used yet"
        change = f" (was {before:.2f})" if before is not None and abs(before - e["error"]) >= 0.005 else ""
        parts.append(f"{stat} {e['error']:.2f}{change}{used}")
    return [f"Gear score margins: each stat's error in Stamina equivalents, measured on {errors['runs']} runs "
            f"({errors['by']}): " + "; ".join(parts) + ".", ""]


# ----- stat errors for the gear margins -----

def _rms(values):
    return math.sqrt(statistics.fmean(v * v for v in values)) if values else None


def weight_errors(runs):
    """{stat: {error, samples, measure}}: per stat, the RMS of (planner - own pulls) of its value per Stamina's
    value over the band samples, with the RMS of (other seeds - own pulls) removed as seed noise, over the RMS of
    the own-pull value. Survival by lowest health first; a stat whose error is inside the seed noise there takes
    survival by damage taken (holdout_runs.stat_effects). Same method as docs/parser-validation.md "Whole runs
    predicted before they were played"."""
    out = {}
    pairs = {}         # (index, stat, source) -> [(predicted - own, own)]
    for run in runs:
        own = run["sources"].get("own pulls")
        if not own:
            continue
        for band in rc.BANDS:
            base = hr.stat_effects(own, band)
            for i in (0, 1):
                st0 = base.get("Stamina", (None, None, None))[i]
                if not st0 or st0 <= 0:
                    continue
                for source in ("level", hr.RESEED):
                    if source not in run["sources"]:
                        continue
                    pred = hr.stat_effects(run["sources"][source], band)
                    st1 = pred.get("Stamina", (None, None, None))[i]
                    if not st1 or st1 <= 0:
                        continue
                    for name, values in base.items():
                        if name == "Stamina" or name not in pred:
                            continue
                        if values[i] is None or pred[name][i] is None:
                            continue
                        pairs.setdefault((i, name, source), []).append(
                            (pred[name][i] / st1 - values[i] / st0, values[i] / st0))
    for name in sorted({k[1] for k in pairs}):
        for i, label in ((0, "lowest health"), (1, "damage taken")):
            level = pairs.get((i, name, "level"))
            if not level:
                continue
            own_rms = _rms([b for _, b in level])
            err = _rms([a for a, _ in level])
            noise = _rms([a for a, _ in pairs.get((i, name, hr.RESEED), [])]) or 0.0
            corrected = math.sqrt(max(0.0, err * err - noise * noise))
            if corrected > 0 and own_rms:
                out[name] = dict(error=round(corrected / own_rms, 2), samples=len(level), measure=label)
                break
    return out


def write_weight_errors(work=WORK):
    """Recompute weight-errors.json from every row file. Returns (new, previous)."""
    path = work / "weight-errors.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = None
    runs = []
    for p in sorted((folder(work) / "rows").glob("*.json")):
        runs += json.loads(p.read_text(encoding="utf-8"))["rows"]
    stats = weight_errors(runs)
    if not stats:
        return None, previous
    new = dict(runs=len(runs), by="survival by lowest health, else by damage taken", stats=stats,
               written=dt.datetime.now().isoformat(timespec="seconds"))
    write_atomic(path, json.dumps(new, indent=1))
    return new, previous


def write_index(work=WORK):
    """after-run.md: the newest run's summary, then the earlier ones by name."""
    reports = sorted(folder(work).glob("*.md"), reverse=True)
    if not reports:
        return
    text = reports[0].read_text(encoding="utf-8")
    if len(reports) > 1:
        text += "\nEarlier runs: " + ", ".join(f"after-run/{p.name}" for p in reports[1:]) + "\n"
    write_atomic(work / "after-run.md", text)


def report_run(run, consts, sessions, work=WORK, **kwargs):
    row = analyse(run, consts, sessions, work, **kwargs)
    name = run_id(run["session"], run["zone"])
    if row is None:
        raise fpl_common.Stop(f"no replayable pull of {run['zone']} in the log")
    write_atomic(folder(work) / "rows" / f"{name}.json", json.dumps(dict(runs=kwargs.get("runs", RUNS), rows=[row])))
    errors, previous = write_weight_errors(work)
    write_atomic(folder(work) / f"{name}.md", summary(row, errors, previous))
    write_index(work)
    return name


def auto(work=WORK):
    """Report every pending run, newest first. Returns the number of runs reported."""
    consts = fpl_common.load_constants()
    state = load_state(work)
    save_state(state, work)
    sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    done = 0
    for run in pending(work, sessions=sessions):
        name = run_id(run["session"], run["zone"])
        print(f"{dt.datetime.now():%H:%M:%S} {run['zone']} ({run['session']}), {run['pulls']} pulls", flush=True)
        try:
            report_run(run, consts, sessions, work)
            done += 1
            print(f"{dt.datetime.now():%H:%M:%S} wrote after-run/{name}.md", flush=True)
        except Exception as exc:  # one run's failure must not stop the others; counted, then skipped
            state = load_state(work)
            state.setdefault("failures", {})[name] = state.get("failures", {}).get(name, 0) + 1
            save_state(state, work)
            traceback.print_exc()
            if state["failures"][name] > RETRIES:
                write_atomic(folder(work) / f"{name}.md", f"# {run['zone']}, {run['session'][:10]}\n\n"
                             f"No report: the comparison failed {state['failures'][name]} times. Last error: {exc}\n")
                write_index(work)
    return done


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--auto", action="store_true", help="report every finished run that has no report yet")
    ap.add_argument("--pending", action="store_true", help="list the finished runs that have no report yet")
    ap.add_argument("--summary", type=Path, help="print the summary of a row file in after-run/rows")
    args = ap.parse_args()
    if args.pending:
        for r in pending():
            print(f"{r['session']} {r['zone']}: {r['pulls']} pulls")
    elif args.summary:
        errors = json.loads((WORK / "weight-errors.json").read_text(encoding="utf-8")) \
            if (WORK / "weight-errors.json").is_file() else None
        for row in json.loads(args.summary.read_text(encoding="utf-8"))["rows"]:
            print(summary(row, errors))
    elif args.auto:
        sys.exit(0 if auto() is not None else 1)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
