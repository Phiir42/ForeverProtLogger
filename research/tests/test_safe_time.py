"""The fastest of the safe choices (research/safe_time.py): the arms differ from the installed way as their names say, two
pulls as one hold every enemy, and the report's sums give known answers."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401

from research import safe_time as st

ORDERS = {"2-4 attackers": dict(threat=(("Judgement", st.ps.SHIELD), False))}


def row(**kw):
    base = dict(cost=.5, threat=1000., dealt=200., seconds=10., healer=.1, spend=.2, died=0, low20=0, low35=0, lowest=.7, taken=1,
                open=.8)
    return [{**base, **kw}[n] for n in st.FIELDS]


class Sums(unittest.TestCase):
    pull = dict(n=3, boss=False, fight=True, hp=1000.)

    def test_more_damage_saves_what_the_group_no_longer_has_to_do(self):
        # The group deals 800 in 10 s, 80 a second. At 40 a second from you 1,000 take 1000 / 120 s.
        self.assertAlmostEqual(st.moves_on(self.pull, row(), row()), 10)
        self.assertAlmostEqual(st.moves_on(self.pull, row(), row(dealt=400.)), 1000 / 120)

    def test_run_seconds_add_the_pause_of_both_mana_pools(self):
        self.assertAlmostEqual(st.run_seconds(self.pull, row(), row(healer=.2, spend=.4)), 12 * .1 + 5 * .2)

    def test_equal_values_say_nothing(self):
        self.assertEqual(st.auc([0, 0], [0, 0, 0]), .5)
        self.assertEqual(st.auc([2], [0, 1]), 1)
        self.assertNotEqual(st.correlation([0, 0, 0], [1, 2, 3]), st.correlation([0, 0, 0], [1, 2, 3]))     # nan

    def test_the_arms_start_with_the_installed_way_and_name_each_choice_once(self):
        arms = st.arms(ORDERS, {n: None for n in ("Judgement", st.ps.SHIELD, st.ps.HAMMER)}, {"off": {"Stamina": -5.}})
        names = [a.name for a in arms]
        self.assertEqual(names[0], "installed")
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("order, 2-4 attackers: without Holy Shield", names)
        self.assertEqual([a.unknown for a in arms if a.unknown], [st.ps.HAMMER])


class Command(unittest.TestCase):
    def test_a_recorded_visit_is_played_and_reported(self):
        # The fixture's log gives local clock times recorded at UTC-5, so the command runs in a child process.
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out.json"
            subprocess.run([sys.executable, __file__, str(out)], check=True, capture_output=True, text=True,
                           env={**os.environ, "TZ": "America/New_York"})
            doc = json.loads(out.read_text(encoding="utf-8"))
        played = {name: rows for _, name, _, rows in doc["played"]}
        cost, seconds = st.IX["cost"], st.IX["seconds"]
        total = {n: [sum(r[i] for r in rows) for i in (cost, seconds)] for n, rows in played.items()}
        self.assertLess(total["+20 Stamina"][0], total["installed"][0])
        self.assertGreater(total["trade: 60 Stamina for 90 spell power"][0], total["installed"][0])
        text = "\n".join(st.report([doc]))
        self.assertIn("| +20 Stamina |", text)
        self.assertIn("The installed way by number of enemies", text)


def main(out):
    from unittest import mock

    import cooldown_fixture as cf
    import replay_fixture as rf
    from pipeline import fpl_common
    consts = fpl_common.load_constants()
    consts["character"] = {**consts["character"], **rf.CHARACTER}
    with tempfile.TemporaryDirectory() as folder:
        work, logs = cf.work_folder(folder, consts)
        consts["paths"] = {**consts["paths"], "combat_logs_dir": str(logs), "combat_log_archive": None}
        with mock.patch.object(fpl_common, "load_constants", lambda *_: consts):
            st.main(["--work", str(work), "--out", out, "--workers", "1", "--trials", "16", "--harder", "1", "--only",
                     "Stamina"])


if __name__ == "__main__":
    main(sys.argv[1]) if len(sys.argv) == 2 and sys.argv[1].endswith(".json") else unittest.main()
