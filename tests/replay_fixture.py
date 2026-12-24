"""Export the replay fixture's pull and replay it on the simulator; write the export's pull, the replay summary, the
validation report's lines, the party-healing report, the enemy kill-time check and the replay experiments' rows as
JSON to the file named on the command line. tests/test_replay_fixture.py runs this in a child process with TZ set,
because the combat log and the SavedVariables give local clock times recorded at UTC-5."""
import contextlib
import copy
import gzip
import json
import os
import shutil
import sys
import tempfile
from unittest import mock

import checkout_paths  # noqa: F401

from pipeline import advice_trials
from pipeline import carried_runs
from pipeline import defensive_thresholds
from pipeline import enemy_lifetimes
from pipeline import fpl_build
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import healer_observations
from pipeline import pull_replay
from pipeline import replay_validation
from pipeline import seal_planner
from pipeline import simulation_residuals
from pipeline import switch_trials
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "replay")
LOG = "WoWCombatLog-121426_214428.txt"
# The anonymised character of tests/make_replay_fixture.py.
CHARACTER = dict(name="Tank", guid="Player-0001-00000001", log_name="Tank-Realm-Normal-US")
# The pull: Maraudon, 14 December 2026 23:58:34 local, 19.9 s, 6 attackers, level 50, snapshot 216's sheet.
SELECTION = dict(snapshot=216, since="2026-12-14T23:48:26", until="2026-12-14T23:58:58", instance="Maraudon")
RUNS = 20
LIFETIME_RUNS = 4
EXPERIMENT_RUNS = 3


def experiment_rows(data, db, consts, log):
    """{experiment: (row count, sorted keys of the first row)} for each row_for that replays recorded pulls, every
    band and objective playing seal_planner.ORDER. carried_runs.collector keeps RunPulls and returns no rows, so its
    entry counts the kept pulls."""
    order = tuple(seal_planner.ORDER)
    orders = {band: dict(threat=(order, False), speed=(order, False), sustain=(order, False), survival=(order, True))
              for band in ("1 attacker", "2-4 attackers", "5+ attackers")}
    kept = []
    makers = dict(replay=None, advice=advice_trials.experiment_row(orders, EXPERIMENT_RUNS),
                  defensive=defensive_thresholds.experiment_row(orders, EXPERIMENT_RUNS),
                  switch=switch_trials.experiment_row(orders, EXPERIMENT_RUNS),
                  collector=carried_runs.collector([], kept))
    out = {}
    for name, row_for in makers.items():
        rows = simulation_residuals.pull_rows(data, db, consts, paths=[log], runs=EXPERIMENT_RUNS, row_for=row_for)
        rows = [r for r in rows if r is not None]
        out[name] = (len(rows), sorted(rows[0]) if rows else [])
    out["collector"] = (len(kept), [])
    # Whether each kept pull with a healer holds her heals at the recorded maximum health, for studies of other gear.
    out["heals held"] = [p.encounter.healer.reference_hp == p.setup.char["HP"] for p in kept if p.encounter.healer]
    return out


def damaged_records(args, consts, export):
    """{case: names of the export's sections that change} when the save also holds damaged, older or partly read
    records. None of them may stop the export."""
    clean = fpl_sv.load_sv(args.sv)

    def built(db):
        with mock.patch.object(fpl_build, "load_sv", lambda *_: db), contextlib.redirect_stdout(sys.stderr):
            got, _ = fpl_build.build(args, consts)
        return {k: k for k in export if k != "generated" and
                json.dumps(fpl_build.json_safe(got[k]), default=str) != json.dumps(fpl_build.json_safe(export[k]),
                                                                                  default=str)}
    out = {}
    first, last = clean["pulls"][0]["start"], clean["pulls"][-1]["start"]
    for name, times in (("before", (1.0, first - 1)), ("between", (last - 1e-3, "hidden")), ("after", (4e9, None))):
        db = copy.deepcopy(clean)
        lists = ([{}], {"x": {}}, ["hidden", None, {}], "hidden", None)
        for t in times:
            db["pulls"] += [dict(id=-1, start=t, zone="Elsewhere", buffs=b, buffs_source=source)
                            for b in lists for source in ("live", "cache", "unknown")]
            db["snapshots"].append(dict(id=-1, time=t if t is not None else "hidden", auras=[{}, "hidden"]))
        out[name] = sorted(built(db))
    db = copy.deepcopy(clean)
    snap = next(s for s in db["snapshots"] if s["id"] == SELECTION["snapshot"])
    snap["stats"].update({k: "hidden" for k in ("GetDodgeChance", "GetCritChance", "UnitHealthMax", "UnitAttackPower",
                                                "UnitDamage", "UnitArmor", "UnitPowerMax", "GetSpellCritChance")
                          if k in snap["stats"]})
    out["stats unread"] = sorted(built(db))
    return out


def unpack(folder):
    """Paths of the gunzipped log and SavedVariables in folder."""
    paths = []
    for name in (LOG, "ForeverProtLogger.lua"):
        path = os.path.join(folder, name)
        with gzip.open(os.path.join(FIXTURE, name + ".gz"), "rb") as src, open(path, "wb") as dst:
            shutil.copyfileobj(src, dst)
        paths.append(path)
    return paths


def main(out):
    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **CHARACTER}
    with tempfile.TemporaryDirectory() as folder:
        log, sv = unpack(folder)
        args = fpl_build.options(sv=sv, logs=[log], no_write=True, no_diff=True, **SELECTION)
        with contextlib.redirect_stdout(sys.stderr):
            export, _ = fpl_build.build(args, consts)
        damaged = damaged_records(args, consts, export)
        data = json.loads(json.dumps(fpl_build.json_safe(export), default=str))
        result = pull_replay.validate(data, fpl_sv.load_sv(sv), consts, [log], runs=RUNS, seed=0)
        report = replay_validation.validation_lines(result, "fixture.json")
        healer_text, _ = healer_observations.report(healer_observations.scan(log, consts))
        lifetimes = enemy_lifetimes.validate_casts(data, fpl_sv.load_sv(sv), consts, LIFETIME_RUNS, paths=[log])
        experiments = experiment_rows(data, fpl_sv.load_sv(sv), consts, log)
    pulls = [dict(start=p["start"], length=p["length"], n_attackers=p["n_attackers"], start_mana=p["start_mana"])
             for p in data["per_pull"] if not p.get("skip")]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(dict(pulls=pulls, summary=result["summary"], report=report, healer_report=healer_text,
                       lifetimes=lifetimes, experiments=experiments, damaged=damaged), fh)


if __name__ == "__main__":
    main(sys.argv[1])
