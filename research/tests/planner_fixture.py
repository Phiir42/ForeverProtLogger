"""Play the replay fixture's pulls through research/run_planner.py's arms and write what research/tests/test_run_planner.py checks
as JSON to the file named on the command line. Run in a child process with TZ set, as disagreement_fixture.py."""
import json
import os
import sys
import tempfile
from dataclasses import replace

import checkout_paths  # noqa: F401
import disagreement_fixture as df

from pipeline import lua_data
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline.run_trials import BOSS
from research import mana_plans as mp
from research import planner_arms as pa
from research import planner_report, run_planner

TRIALS, DICE = 2, 1


def main(out):
    with tempfile.TemporaryDirectory() as folder:
        found, orders, changes = df.cases(folder)
    cases = [replace(c, runs=TRIALS) for c, _ in found]
    links = rm.links(cases, changes)
    run = pa.Run("Maraudon", "2026-12-14", cases, links, [band == BOSS for _, band in found],
                 [None, *[4.0] * (len(cases) - 1)], pd.run_reaction(cases))
    limits = mp.rank_limits(lua_data.read_table(run_planner.Path(df.BENCH) / "RotationData.lua", "FPLRotationData"))
    study = ms.play_strategies(rm.Chain(cases, links), orders, run.reaction,
                               ((ms.YOURS, "yours", None, None), (ms.BASE, "advice", None, None)))
    chain = pa.RunChain(cases, links, run.still)
    own = pa.Visit(run.end, run.level, True, pa.tables(run, chain, pa.menus(run, orders, limits), DICE))
    row = run_planner.row_of(run, own, [], orders, limits, run.level)
    # The run itself and one a day later offer their tables, which must change nothing it plays.
    late = [own, replace(own, end=run.end + 86400)]
    again = run_planner.row_of(run, own, late, orders, limits, run.level)
    doc = dict(trials=TRIALS, dice=DICE, price=None, now=dict(snapshot=1, date="2026-12-15", level=run.level),
               runs=[row], left_out=[], worth=pa.worth(late, run.level), next_run=pa.next_run(late, run.level))
    played = row["played"]
    parts = [abs(sum(t[part] for part in pa.PARTS) - t["survival"]) for totals in played.values() for t in totals]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(dict(pulls=len(cases), joined=_same(played[mp.JOINED], study[ms.BASE]),
                       yours=_same(played[ms.YOURS], study[ms.YOURS]), parts=max(parts) < 1e-9,
                       first=played[pa.LEARNED] == played[mp.PANEL] and row["prior"] == 0,
                       future=played == again["played"] and row["chosen"] == again["chosen"],
                       report=planner_report.report(doc)), fh)


def _same(mine, study):
    return [{k: t[k] for k in s} for t, s in zip(mine, study, strict=True)] == study


if __name__ == "__main__":
    if os.environ.get("TZ") is None:
        sys.exit("set TZ=EST5EDT: the fixture's clock times were recorded at UTC-5")
    main(sys.argv[1])
