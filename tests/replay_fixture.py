"""Export the replay fixture's pull and replay it on the simulator; write the export's pull, the replay summary, the
validation report's lines, the party-healing report and the enemy kill-time check as JSON to the file named on the
command line. tests/test_replay_fixture.py runs this in a child process with TZ set, because the combat log and the
SavedVariables give local clock times recorded at UTC-5."""
import contextlib
import gzip
import json
import os
import shutil
import sys
import tempfile

import checkout_paths  # noqa: F401

from pipeline import enemy_lifetimes
from pipeline import fpl_build
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline import healer_observations
from pipeline import pull_replay
from pipeline import replay_validation
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "replay")
LOG = "WoWCombatLog-121426_214428.txt"
# The anonymised character of tests/make_replay_fixture.py.
CHARACTER = dict(name="Tank", guid="Player-0001-00000001", log_name="Tank-Realm-Normal-US")
# The pull: Maraudon, 14 December 2026 23:58:34 local, 19.9 s, 6 attackers, level 50, snapshot 216's sheet.
SELECTION = dict(snapshot=216, since="2026-12-14T23:48:26", until="2026-12-14T23:58:58", instance="Maraudon")
RUNS = 20
LIFETIME_RUNS = 4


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
        data = json.loads(json.dumps(fpl_build.json_safe(export), default=str))
        result = pull_replay.validate(data, fpl_sv.load_sv(sv), consts, [log], runs=RUNS, seed=0)
        report = replay_validation.validation_lines(result, "fixture.json")
        healer_text, _ = healer_observations.report(healer_observations.scan(log, consts))
        lifetimes = enemy_lifetimes.validate_casts(data, fpl_sv.load_sv(sv), consts, LIFETIME_RUNS, paths=[log])
    pulls = [dict(start=p["start"], length=p["length"], n_attackers=p["n_attackers"], start_mana=p["start_mana"])
             for p in data["per_pull"] if not p.get("skip")]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(dict(pulls=pulls, summary=result["summary"], report=report, healer_report=healer_text,
                       lifetimes=lifetimes), fh)


if __name__ == "__main__":
    main(sys.argv[1])
