"""After each dungeon run, compare what the evidence before the run predicted with what the run did."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import statistics
import time
import traceback

from model import model_modes
from pipeline import locations
from pipeline.generated import write_atomic
from pipeline import error_ranges
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import weight_error_file
from pipeline import holdout_trials as hr
from pipeline import rotation_cumulative as rc
from pipeline import run_review
from pipeline.replay_experiment import orders_shown

ROOT = Path(__file__).resolve().parents[1]
WORK = locations.WORK
MIN_RUN_PULLS = 10         # fewer pulls give no band with hr.MIN_PULLS own pulls; a judgement
SETTLE_S = 1800            # a run is finished this long after its last pull; run_windows.RUN_GAP_S is 3600
FIRST_LOOKBACK_S = 86400   # on the first start, runs finished up to this long ago are reported
RUNS = 20                  # simulator runs per shape; Maraudon (84 pulls) took 4 minutes on one core, as on Windows
SOURCES = {"dungeon": "Forecast", "level": "Planner"}
SHOWN = ("taken", "lowest", "threat", "healer", "seconds")
MIN_BAND_PULLS = 3         # bands with fewer own pulls are left out of the summary table
LATER_S = 60               # a run whose last pull ends this much later than an attempt saw has more pulls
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
        by_zone: dict[str, list[float]] = {}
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
    """Finished runs after the state's start time, newest first, that have no row file and have not failed
    RETRIES + 1 times, or that have later pulls than their last attempt (`ends`) saw: while you play on the other PC,
    a part of a run arrives and looks finished until the rest comes."""
    now = now or time.time()
    state = load_state(work, now)
    if sessions is None:
        try:
            sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
        except (OSError, ValueError, KeyError):
            return []
    rows = folder(work) / "rows"
    out = []
    for run in finished_runs(sessions, now):
        name = run_id(run["session"], run["zone"])
        failed = state.get("failures", {}).get(name, 0)
        done = (rows / f"{name}.json").exists() or failed > RETRIES
        # Reports of earlier versions have no end. A written one stands; a run given up on gets another try.
        seen = state.get("ends", {}).get(name, 0 if failed else run["end"])
        if run["end"] >= state["since"] and (not done or run["end"] > seen + LATER_S):
            out.append(run)
    return out


def ended(run, name, failed, work=WORK):
    """Save the outcome of an attempt and how far the run went in it. Returns the failures on this much of the run:
    those on a shorter part of it no longer count."""
    state = load_state(work)
    failures, ends = state.setdefault("failures", {}), state.setdefault("ends", {})
    if run["end"] > ends.get(name, 0) + LATER_S:
        failures.pop(name, None)
        ends[name] = run["end"]
    if failed:
        failures[name] = failures.get(name, 0) + 1
    save_state(state, work)
    return failures.get(name, 0)


def log_for(consts, session):
    """The combat log whose history session key is `session`, the current folder before the archive."""
    from pipeline import enemy_observations as ep
    for key in ("combat_logs_dir", "combat_log_archive"):
        d = consts["paths"].get(key)
        if d and os.path.isdir(d):
            for path in sorted(Path(d).glob("*WoWCombatLog-*.txt")):
                if ep.session_key(path.name) == session:
                    return path
    return None


def template(consts, db, work=WORK):
    """A log_sheet_replays.Template from the newest export in `work` whose snapshot is still whole in the save."""
    from pipeline import recorded_encounters as lsr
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
    from pipeline import upcoming_dungeons as up
    log = log or log_for(consts, run["session"])
    if log is None:
        raise fpl_common.Stop(f"no combat log for the session {run['session']}")
    db = fpl_sv.load_sv(sv or consts["paths"]["saved_variables"])
    tmpl, _ = template(consts, db, work)
    scan = json.loads((work / "enemy-scan.json").read_text(encoding="utf-8"))
    orders = orders_shown(work / "RotationData.lua", run, sessions)
    jobs = jobs or max(1, min(4, (os.cpu_count() or 2) // 2))   # used only where processes can fork
    catalog = up.load_catalog(before=run["session"])
    rows = hr.run_rows(str(log), {run["zone"]}, sessions, scan, tmpl, orders, runs, jobs, catalog,
                       sources=tuple(SOURCES), boss_spells=held_boss_spells(run["session"], sessions, work))
    return rows[0] if rows else None


def held_boss_spells(session, sessions, work=WORK):
    """The boss spell catalog from the logs before the session (boss_spell_model.before), or None without a scan in
    work (the forecast then uses the installed catalog)."""
    from pipeline import boss_spell_model
    scan_file = work / "boss-spell-scan.json"
    if not scan_file.exists():
        return None
    return boss_spell_model.before(scan_file, session, {"sessions": sessions},
                                   boss_spell_model.caster_levels(work / "enemy-scan.json"))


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


def _prediction_lines(row):
    lines = []
    own = hr.band_totals(row["sources"]["own pulls"])
    noise = hr.band_totals(row["sources"].get(hr.RESEED, []))
    logged = hr.logged_totals(row["pulls"], "log_values")
    preds = {name: hr.band_totals(row["sources"][src]) for src, name in SOURCES.items() if src in row["sources"]}
    lines += ["| Band | Measure | Log | Run | " + " | ".join(preds) + " |",
              "|---|---|---:|---:|" + "---:|" * len(preds)]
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
        seed_text = (f"; two seed sets of the same pulls differ by "
                     f"{abs(seed):.1%}") if seed is not None and m != "lowest" else ""
        lines += [f"Largest miss: {name.lower()} {SHORT[m].lower()} on {band}{_error_text(err, m)}{seed_text}.", ""]
    return lines


def summary(row, errors=None, previous=None, review=None):
    """The run's Markdown summary. `errors` and `previous` are this and the earlier weight-errors.json, `review` the
    in-game review (run_review.review)."""
    first = min((p["start"] for p in row["pulls"] if p.get("start")), default=row["session"])
    when = dt.datetime.fromisoformat(first).strftime("%d %B %Y").lstrip("0")
    lines = [f"# {row['zone']}, {when}", "",
             f"Level {row['level']}, {len(row['pulls'])} pulls replayed from the log ({row['history_pulls']} in the "
             f"history), {'first visit' if row['first_visit'] else 'seen before'}, "
             f"{'with' if row['healer'] else 'without'} the group healer. Predicted from the "
             f"{row['prior_sessions']} sessions before the run.", ""]
    if review:
        lines += run_review.markdown(review)
    lines += ["## Forecast against the run", "",
              "Forecast is the dungeon's projection (its earlier pulls when it had been run); planner is the "
              "near-level pulls the gear scores and advice are built from. Both, and the run's own pulls (Run), are "
              "played by the simulator with the installed advice, so their difference is the forecast's error alone. "
              "Log is what the log recorded with your casts. Lowest health errors are in points.", ""]
    lines += _prediction_lines(row)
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


def _weight_pairs(runs, pairs):
    """Collect (predicted minus observed, observed) stat weights in Stamina equivalents."""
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


def weight_errors(runs):
    """{stat: {error, samples, measure}}: per stat, the RMS of (planner - own pulls) of its value per Stamina's
    value over the band samples, with the RMS of (other seeds - own pulls) removed as seed noise, over the RMS of
    the own-pull value. Survival by lowest health first; a stat whose error is inside the seed noise there takes
    survival by damage taken (holdout_runs.stat_effects). Same method as docs/parser-validation.md "Whole runs
    predicted before they were played"."""
    pairs: dict[tuple[int, str, str], list[tuple[float, float]]] = {}
    _weight_pairs(runs, pairs)
    return errors_from(pairs)


def errors_from(pairs):
    """weight_errors from collected _weight_pairs."""
    out = {}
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


def weight_error_ranges(runs):
    """error_ranges.ranges of weight_errors over whole runs."""
    by_run = []
    for run in runs:
        pairs: dict[tuple[int, str, str], list[tuple[float, float]]] = {}
        _weight_pairs([run], pairs)
        by_run.append(pairs)
    return error_ranges.ranges(by_run, errors_from)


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
    try:
        write_atomic(work / "weight-error-ranges.json", json.dumps(weight_error_ranges(runs), indent=1))
    except Exception:  # diagnostics no score reads: the run's row is saved, so a stop here would lose its review
        traceback.print_exc()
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


def report_run(run, consts, sessions, work=WORK, tips=None, **kwargs):
    """Write one run's row, summary and review. `tips(run, consts, sessions, work)` gives the disagreement patterns that
    the review's tips come from (disagreement_report.run_patterns); without it the review has none."""
    row = analyse(run, consts, sessions, work, **kwargs)
    name = run_id(run["session"], run["zone"])
    if row is None:
        raise fpl_common.Stop(f"no replayable pull of {run['zone']} in the log")
    # The row file marks the run as reported, so the long analysis comes first: a job stopped during it starts over.
    patterns = tips(run, consts, sessions, work) if tips else None
    write_atomic(folder(work) / "rows" / f"{name}.json", json.dumps(dict(runs=kwargs.get("runs", RUNS), rows=[row])))
    errors, previous = write_weight_errors(work)
    table = run_review.review(row, patterns)
    write_atomic(folder(work) / f"{name}.md", summary(row, errors, previous, table))
    write_index(work)
    if newest(work) == name:
        print(install_review(table, consts, work), flush=True)
    return name


def newest(work=WORK):
    """The run id of the newest row file: an older run reported late doesn't replace the review shown in game."""
    rows = sorted((folder(work) / "rows").glob("*.json"))
    return rows[-1].stem if rows else None


def install_review(table, consts, work=WORK):
    """Write RunReviewData.lua into inputs/ and copy it into the installed addon. Returns a line for the log."""
    from pipeline import table_install
    path = run_review.write(table, work.parent)
    sv = consts["paths"].get("saved_variables")
    if not sv:
        return f"Wrote {path.name}; no saved_variables path to install it beside."
    ok, note = table_install.install_tables(sv, [path])
    return note if ok else f"Wrote {path.name}, not installed: {note}"


def auto(work=WORK, tips=None):
    """Report every pending run, newest first, with `tips` as in report_run. Returns the number of runs reported."""
    consts = fpl_common.load_constants()
    state = load_state(work)
    save_state(state, work)
    sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    done = 0
    for run in pending(work, sessions=sessions):
        name = run_id(run["session"], run["zone"])
        print(f"{dt.datetime.now():%H:%M:%S} {run['zone']} ({run['session']}), {run['pulls']} pulls", flush=True)
        try:
            report_run(run, consts, sessions, work, tips)
            ended(run, name, False, work)
            done += 1
            print(f"{dt.datetime.now():%H:%M:%S} wrote after-run/{name}.md", flush=True)
        except Exception as exc:  # one run's failure must not stop the others; counted, then skipped
            failures = ended(run, name, True, work)
            traceback.print_exc()
            if failures > RETRIES:
                write_atomic(folder(work) / f"{name}.md", f"# {run['zone']}, {run['session'][:10]}\n\n"
                             f"No report: the comparison failed {failures} times. Last error: {exc}\n")
                write_index(work)
    return done
