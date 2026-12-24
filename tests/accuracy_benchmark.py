"""Accuracy benchmark: score the simulator on fixed evidence and compare the scores with the committed baseline.

Three legs, all on the replay fixture (tests/fixtures/replay: 7 Maraudon pulls of 14 December 2026, level 50):

  replay       the pulls replayed with the casts made and the enemies' recorded swings (pull_replay.validate):
               the simulator's own error against the log
  first visit  the same pulls predicted from the evidence recorded before that session (tests/fixtures/benchmark,
               written by make_benchmark_fixture.py), as pipeline/holdout_runs.py predicts a held-out run: the
               "level" source (the planner's level-weighted history) and the "dungeon" source (Maraudon's projection,
               since it had never been recorded), each played with the advice in the fixture's RotationData.lua;
               "own pulls" plays the session's own history rows the same way
  planned      the session's own history rows played by the character that scores and advice use
               (pipeline/planned_sheet.py, from snapshot 216 saved without Kings or Fortitude), and its maximum
               health against the pulls'. The legs above use the log's character, so they can't detect an error in
               the planned one. The pulls also had buffs it leaves out (camp, food, elixirs, Divine Spirit)

Every score is an error, so a smaller absolute value is better. tests/test_accuracy_benchmark.py fails when a score's
absolute value grows past its baseline by more than the baseline's tolerance.

    python tests/accuracy_benchmark.py            print the table (runs with TZ=EST5EDT in a child process)
    python tests/accuracy_benchmark.py --update   also rewrite tests/fixtures/benchmark/baseline.json
"""
import argparse
import contextlib
import json
import lzma
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.join(HERE, "fixtures", "benchmark")
BASELINE = os.path.join(BENCH, "baseline.json")
ZONE = "Maraudon"
BAND = "5+ attackers"           # every fixture pull has 5 to 19 attackers
REPLAY_RUNS = 100               # trials per pull; at 20 the mean lowest health moved 2.5 points with the dice alone
PREDICTION_RUNS = 20              # trials per shape, as holdout_runs.py; the three sources take about 10 s
SOURCES = ("level", "dungeon")
# Allowed growth of each score's absolute value before the test fails, a judgement from the trial noise: the same
# predictions at 4 and at 20 trials per shape differed by up to 1.8 points of lowest health and 1.8% of damage taken,
# which at 20 trials leaves about 0.8 points and 0.8%. The replay leg is deterministic for a given seed. Rates and
# totals are relative errors, health in points of maximum health.
TOLERANCE = dict(relative=0.03, health=0.015)


def unit(name):
    return "health" if "lowest health" in name else "relative"


def _load(name):
    with lzma.open(os.path.join(BENCH, name + ".xz"), "rt", encoding="utf-8") as fh:
        return json.load(fh)


def replay_scores(result):
    """Errors of the replay with the casts made: bias of each total and the typical per-pull threat error, then the
    mean absolute and mean lowest-health difference on the pulls whose log reading is comparable."""
    summary = result["summary"]
    out = {f"replay: {m.lower()} bias": summary[m]["bias"]
           for m in ("Modeled threat", "Damage dealt", "Melee damage taken", "Mana at the end")}
    out["replay: threat error per pull"] = summary["Modeled threat"]["error"]
    paired = [p["health"] for p in result["pulls"] if p.get("health") and p["health"]["log_min"] is not None]
    gaps = [h["simulated_min"]["mean"] - h["log_min"] for h in paired]
    out["replay: lowest health mean absolute error"] = sum(map(abs, gaps)) / len(gaps)
    out["replay: lowest health bias"] = sum(gaps) / len(gaps)
    return out


def prediction_scores(row):
    """Errors of each prediction against the log's values on the replayed pulls (holdout_trials.report's "against
    the log"): rates per second relative, lowest health in points."""
    from pipeline import holdout_trials as ht
    logged = ht.logged_totals(row["pulls"], "log_values")[BAND]
    out = {}
    for source in ("own pulls", *SOURCES):
        predicted = ht.band_totals(row["sources"][source])[BAND]
        for m in ("threat", "taken", "dealt"):
            out[f"{source}: {ht.LABELS[m].lower()}"] = ht.relative(predicted[m], logged[m])
        out[f"{source}: lowest health"] = predicted["lowest"] - logged["lowest"]
    return out


def planned_scores(ch, row, sessions, orders, replay):
    """Errors of the planned character playing the session's own pulls, against the log as in prediction_scores."""
    import statistics
    from pipeline import healer_observations, pull_replay
    from pipeline import holdout_trials as ht
    from pipeline import rotation_cumulative as rc
    setup = pull_replay.event_setup(ch, ch.fight)
    level, key = setup.char["LEVEL"], row["session"]
    rows = [r for r in sessions[key]["rows"] if r.get("zone") == ZONE]
    behind = rc.behind_pools({k: s for k, s in sessions.items() if k < key})
    weighted = ht.unit_weight(rows, level, rc.zone_bases({key: {"rows": rows}}).get(ZONE), behind)
    healer = healer_observations.healer_on(min(p["start"] for p in row["pulls"]))
    played = ht.play(setup, orders, healer, PREDICTION_RUNS, ht.shapes_by_band(weighted, level, every=True), {},
                     rank=False)
    predicted, logged = ht.band_totals(played)[BAND], ht.logged_totals(row["pulls"], "log_values")[BAND]
    out = {f"planned: {ht.LABELS[m].lower()}": ht.relative(predicted[m], logged[m])
           for m in ("threat", "taken", "dealt")}
    out["planned: lowest health"] = predicted["lowest"] - logged["lowest"]
    out["planned: maximum health"] = setup.char["HP"] / statistics.median(
        p["health"]["maximum"] for p in replay["pulls"] if p.get("health")) - 1
    return out


def measure():
    """{score: value} for every leg. Needs TZ=EST5EDT (see replay_fixture)."""
    import replay_fixture as rf
    from pipeline import boss_spell_model
    from pipeline import enemy_observations as ep
    from pipeline import fpl_build, fpl_common, fpl_sv, pull_replay, rotation_character
    from pipeline import holdout_trials as ht
    from pipeline import recorded_encounters as lsr
    from pipeline import upcoming_dungeons as up
    from pipeline.replay_experiment import load_orders

    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **rf.CHARACTER}
    with tempfile.TemporaryDirectory() as folder:
        log, sv = rf.unpack(folder)
        args = fpl_build.options(sv=sv, logs=[log], no_write=True, no_diff=True, **rf.SELECTION)
        with contextlib.redirect_stdout(sys.stderr):
            export, _ = fpl_build.build(args, consts)
            data = json.loads(json.dumps(fpl_build.json_safe(export), default=str))
            db = fpl_sv.load_sv(sv)
            replay = pull_replay.validate(data, db, consts, [log], runs=REPLAY_RUNS, seed=0)
            scores = replay_scores(replay)
            history = _load("dungeon-history.json")
            key = ep.session_key(rf.LOG)
            scan_path = os.path.join(folder, "enemy-scan.json")
            scan = _load("enemy-scan.json")
            with open(scan_path, "w", encoding="utf-8") as fh:
                json.dump(scan, fh)
            boss_path = os.path.join(folder, "boss-spell-scan.json")
            with open(boss_path, "w", encoding="utf-8") as fh:
                json.dump(_load("boss-spell-scan.json"), fh)
            # The fixture's window ends 3 s before the session's first COMBATANT_INFO record of the character (level
            # 50 by its 41 talent points), which recorded_encounters.log_rows needs to give the pulls a sheet.
            with open(log, "a", encoding="utf-8") as fh, \
                    open(os.path.join(BENCH, "combatant-info.txt"), encoding="utf-8") as src:
                fh.write(src.read())
            held = boss_spell_model.before(boss_path, key, history, boss_spell_model.caster_levels(scan_path))
            orders = load_orders(os.path.join(BENCH, "RotationData.lua"))
            rows = ht.run_rows(log, {ZONE}, history["sessions"], scan, lsr.Template(data, db, consts), orders,
                               PREDICTION_RUNS, 1, up.load_catalog(before=key), sources=SOURCES, boss_spells=held,
                               rank=False)
    if len(rows) != 1 or not rows[0]["first_visit"]:
        raise ValueError(f"expected one first-visit run of {ZONE}, got {[(r['zone'], r['first_visit']) for r in rows]}")
    scores.update(prediction_scores(rows[0]))
    scores.update(planned_scores(rotation_character.Character(data, db, consts), rows[0], history["sessions"], orders,
                                 replay))
    return dict(scores=scores, pulls=len(rows[0]["pulls"]), prior_sessions=rows[0]["prior_sessions"])


def run_child():
    """measure() in a child process with the fixture's time zone; returns its JSON."""
    with tempfile.TemporaryDirectory() as folder:
        out = os.path.join(folder, "scores.json")
        run = subprocess.run([sys.executable, os.path.abspath(__file__), "--child", out],
                             env={**os.environ, "TZ": "EST5EDT", "PYTHONHASHSEED": "0"},
                             capture_output=True, text=True, timeout=1200, check=False)
        if run.returncode:
            raise RuntimeError(f"accuracy_benchmark.py failed:\n{run.stderr[-3000:]}")
        with open(out, encoding="utf-8") as fh:
            return json.load(fh)


def load_baseline():
    with open(BASELINE, encoding="utf-8") as fh:
        return json.load(fh)


def compare(scores, baseline):
    """[(score, baseline, now, allowed, worse)] for every baseline score. A score missing now counts as worse."""
    out = []
    for name, base in baseline["scores"].items():
        now = scores.get(name)
        allowed = abs(base) + TOLERANCE[unit(name)]
        out.append((name, base, now, allowed, now is None or abs(now) > allowed))
    return out


def table(rows):
    def fmt(name, v):
        if v is None:
            return "-"
        return f"{100 * v:+.2f} pts" if unit(name) == "health" else f"{100 * v:+.1f}%"
    lines = ["| Score | Baseline | Now | Result |", "|---|---:|---:|---|"]
    for name, base, now, _, worse in rows:
        lines.append(f"| {name} | {fmt(name, base)} | {fmt(name, now)} | {'worse' if worse else 'ok'} |")
    return "\n".join(lines)


def report(result, baseline):
    """Show the same scores in the suite and the standalone command, including new measures."""
    rows = compare(result["scores"], baseline)
    new = [(n, None, v, None, False) for n, v in result["scores"].items() if n not in baseline["scores"]]
    return table(rows + new)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="Rewrite the baseline with this run's scores")
    parser.add_argument("--child", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child:
        sys.path.insert(0, HERE)
        import checkout_paths  # noqa: F401
        with open(args.child, "w", encoding="utf-8") as fh:
            json.dump(measure(), fh)
        return
    result = run_child()
    baseline = load_baseline() if os.path.exists(BASELINE) else dict(scores={})
    print(report(result, baseline))
    if args.update:
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
            scores = {k: round(v, 5) for k, v in result["scores"].items()}
            json.dump(dict(scores=scores, pulls=result["pulls"], prior_sessions=result["prior_sessions"]), fh,
                      indent=1, sort_keys=True)
            fh.write("\n")
        print(f"Baseline written to {BASELINE}")


if __name__ == "__main__":
    main()
