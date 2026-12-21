"""Run play_disagreements on the replay fixture's pulls and write the run's document and two invariant checks as JSON
to the file named on the command line. tests/test_play_disagreements.py runs this in a child process with TZ set, as
test_replay_fixture runs replay_fixture.py, because the log and the SavedVariables give local clock times recorded
at UTC-5."""
import contextlib
import json
import lzma
import os
import sys
import tempfile

import checkout_paths  # noqa: F401
import replay_fixture as rf

from pipeline import carried_runs, fpl_build, fpl_common, fpl_sv
from pipeline import play_disagreements as pd
from pipeline import recorded_encounters as lsr
from pipeline.replay_experiment import load_orders

BENCH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "benchmark")
RUNS = 6


def cases(folder):
    """[(ReplayCase, band)] of the fixture's pulls and the fixture's installed orders."""
    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **rf.CHARACTER}
    log, sv = rf.unpack(folder)
    args = fpl_build.options(sv=sv, logs=[log], no_write=True, no_diff=True, **rf.SELECTION)
    with contextlib.redirect_stdout(sys.stderr):
        export, _ = fpl_build.build(args, consts)
    data = json.loads(json.dumps(fpl_build.json_safe(export), default=str))
    # The window ends before the session's first COMBATANT_INFO record of the character (accuracy_benchmark.py).
    with open(os.path.join(BENCH, "combatant-info.txt"), encoding="utf-8") as src:
        record = src.read()
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(record)
    with lzma.open(os.path.join(BENCH, "dungeon-history.json.xz"), "rt", encoding="utf-8") as fh:
        sessions = json.load(fh)["sessions"]
    with contextlib.redirect_stdout(sys.stderr):
        found = pd.collect_cases(lsr.Template(data, fpl_sv.load_sv(sv), consts), log, rf.SELECTION["instance"],
                                 sessions, RUNS)
    changes = carried_runs.own_mana(log, consts["character"]["guid"])
    return found, load_orders(os.path.join(BENCH, "RotationData.lua")), changes


def shadow_drift(case, orders):
    """Largest difference in threat, damage taken and ending mana between your casts replayed alone and replayed
    with the advice asked along the way (it must cast nothing)."""
    tm = pd.timing(case)
    plain, _ = pd.replay(case)
    shadow = pd.Shadow(pd.advice_policy(orders, case), pd.query_times(case, tm, 0.25))
    asked, _ = pd.replay(case, policy=shadow)
    return max(abs(plain[k] - asked[k]) for k in ("threat", "taken", "mana_end")), len(shadow.queries)


def main(out):
    with tempfile.TemporaryDirectory() as folder:
        found, orders, changes = cases(folder)
        drift = [shadow_drift(c, orders) for c, _ in found]
        unchanged = all(pd.apply(c.casts, [], pd.timing(c), c.encounter.max_seconds) == [tuple(x) for x in c.casts]
                        for c, _ in found)
        doc = pd.analyse_run(found, orders, rf.SELECTION["instance"], "2026-12-14T21:44:28", found[0][0].level,
                             changes)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(dict(doc=doc, drift=drift, unchanged=unchanged), fh, default=str)


if __name__ == "__main__":
    main(sys.argv[1])
