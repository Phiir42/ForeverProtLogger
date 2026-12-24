"""What a blessing changes on your sheet and what a teammate's extra damage changes in a pull (research/blessings.py)."""
from dataclasses import replace
import os
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import fpl_build
from pipeline import run_mana as rm
from research import blessings as bl
from test_aura_comparison import cases
from test_flip_trials import PACK, world

KINGS, MIGHT, WISDOM = "Blessing of Kings", "Blessing of Might", "Blessing of Wisdom"


def setUpModule():
    unittest.enterModuleContext(mock.patch.dict(os.environ, FPL_SIM_WORKERS="1"))


CH = SimpleNamespace(model=fpl_build.load_model())
LOST = dict(Strength=-20., Stamina=-30., Intellect=-10.)
OWN = {bl.OFF: LOST, KINGS: {}, MIGHT: LOST | {"Attack power": 100.}, WISDOM: LOST | {"MP5": 30.}}


class Sheets(unittest.TestCase):
    def test_a_blessing_moves_only_its_stats_and_keeps_the_share_of_mana(self):
        full = cases(1)
        (_, (sheet, enc, start)), = full
        self.assertIs(bl.blessed(CH, full, {})[0][1][0], sheet)
        (_, (new, same, opened)), = bl.blessed(CH, full, OWN[WISDOM])
        self.assertIs(same, enc)
        self.assertEqual(new.char["MP5"], sheet.char["MP5"] + 30)
        self.assertLess(new.char["HP"], sheet.char["HP"])
        self.assertAlmostEqual(opened.mana / new.char["MANA"], start.mana / sheet.char["MANA"])

    def test_more_group_damage_grows_every_hit_and_the_tail(self):
        (_, (_, enc, _)), = bl.stronger(cases(1), .1)
        before = cases(1)[0][1][1].mobs[0].party
        self.assertEqual(enc.mobs[0].party.totals, tuple(x * 1.1 for x in before.totals))
        self.assertAlmostEqual(enc.mobs[0].party.tail_dps, before.tail_dps * 1.1)


class Trials(unittest.TestCase):
    def test_every_blessing_and_share_plays_the_same_pulls(self):
        w = world(cases(4))
        with mock.patch.object(bl, "own_changes", return_value=OWN):
            found = bl.one_pull(CH, w)[PACK]
        self.assertEqual(list(found["own"]), [KINGS, MIGHT, WISDOM, bl.OFF])
        self.assertEqual(found["own"][KINGS]["cost_se"], 0)
        self.assertLess(found["group"]["0.1"]["seconds"], found["group"]["0"]["seconds"])
        # Less health must not make the group's own damage look dearer.
        kings, off = found["own"][KINGS], found["own"][bl.OFF]
        self.assertAlmostEqual(kings["cost"], kings["survival"])
        self.assertLessEqual(off["cost"], off["survival"])
        self.assertIn("| Wisdom |", bl.report({PACK: found}, []))


class Runs(unittest.TestCase):
    def test_wisdom_opens_later_pulls_with_more_mana_than_the_reference(self):
        sheet = cases(1)[0][1][0]
        low = SimpleNamespace(setup=sheet, start=SimpleNamespace(mana=100.), runs=1)
        links = [rm.Link(at=60. * i, zone="A", seconds=20., setup=sheet, mana_start=100., mana_end=50.) for i in range(2)]
        base = rm.Chain([low, low], links, outside=(0., 0.))
        same = bl.Blessed(base, [low, low])
        richer = replace(sheet, char=dict(sheet.char, MP5=sheet.char["MP5"] + 30))
        wise = bl.Blessed(base, [SimpleNamespace(setup=richer, start=low.start, runs=1)] * 2)
        carry = SimpleNamespace(mana=50., ended=20., spent=10.)
        self.assertEqual(same.opening(1, carry, carry, None), (100., 0.))
        self.assertAlmostEqual(wise.opening(1, carry, carry, None)[0], 100 + 30 / 5 * 40)


class Report(unittest.TestCase):
    def test_runs_count_by_their_pulls(self):
        def arm(cost):
            change = dict.fromkeys(bl.RUN_MEASURES, (0., 0.)) | dict(survival=(cost, .1))
            return dict(mean=dict.fromkeys(bl.RUN_MEASURES, 10.), change=change)
        runs = [dict(zone="A", date="2026-12-14", pulls=n, arms={KINGS: arm(0.), MIGHT: arm(c)})
                for n, c in ((30, 1.), (10, -1.))]
        self.assertIn("Might: survival cost +5.0%", bl.report({}, runs))


if __name__ == "__main__":
    unittest.main()
