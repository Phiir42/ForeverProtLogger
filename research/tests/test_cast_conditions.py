"""Other casts than the order's while a condition holds (research/cast_conditions.py)."""
import unittest

import checkout_paths  # noqa: F401
from test_openers import ORDERS, pull
from test_whole_kills import mortal

from pipeline import run_trials as rt
from research import cast_conditions as cc
from research import mana_rules, whole_kills

ps = cc.ps
NEVER, ALWAYS = (lambda sim: False), (lambda sim: True)


def total(run, orders, arm=None, look=None):
    played, rows = cc.play(run, orders, arm or cc.Arm(), 1, 0, (0.0, 0.0), {}, look)
    return played[0]["all"], rows


class Rules(unittest.TestCase):
    def test_without_a_rule_it_plays_as_the_installed_way_of_whole_kills(self):
        run = [mortal(), mortal(at=40.0)]
        other = whole_kills.play(run, ORDERS, whole_kills.arms(ORDERS)[whole_kills.BASE], 1, 0, (0.0, 0.0), True)[0]["all"]
        mine = total(run, ORDERS)[0]
        for name in ("survival", "threat", "seconds"):
            self.assertAlmostEqual(mine[name], other[name])

    def test_a_rule_changes_the_order_only_while_it_holds_and_only_in_its_bands(self):
        run, base = [mortal()], total([mortal()], ORDERS)[0]
        for when, bands, same in ((NEVER, (cc.ONE,), True), (ALWAYS, (cc.FEW,), True), (ALWAYS, (cc.ONE,), False)):
            arm = cc.Arm((cc.Rule(when, cc.without(ps.STRIKE), bands),))
            self.assertEqual(total(run, ORDERS, arm)[0] == base, same)

    def test_the_panel_plays_as_the_installed_way_of_mana_rules(self):
        run = [mortal(), pull(at=40.0, count=3, mana=400.0)]
        rule = mana_rules.arms(ORDERS)[whole_kills.BASE]
        other = whole_kills.play(run, ORDERS, rule, 1, 0, (0.0, 0.0), True, make=mana_rules.policy)[0]["all"]
        mine = cc.play(run, ORDERS, cc.Arm(), 1, 0, (0.0, 0.0), {}, panel=True)[0][0]["all"]
        for name in ("survival", "threat", "seconds"):
            self.assertAlmostEqual(mine[name], other[name])

    def test_the_arms_that_price_mana_change_the_mana_a_pull_opens_with(self):
        run, arms = [mortal(mana=500.0)], cc.arms()
        less, more = (total(run, ORDERS, arms[name])[0]["opening"] for name in ("mana -", "mana +"))
        self.assertAlmostEqual((more - less) * run[0].setup.char["MANA"], 2 * cc.DRAIN)


class Looks(unittest.TestCase):
    def test_looking_leaves_the_pull_as_it_was(self):
        for run in ([mortal()], [pull(count=3)]):
            plain, (looked, rows) = total(run, ORDERS)[0], total(run, ORDERS, look=(1.0, 2))
            self.assertEqual(plain, looked)
            self.assertTrue(rows)

    def test_a_spell_left_out_is_not_cast_until_its_time(self):
        until = {ps.JUDGE: 5.0}
        p = mortal(hp=20000.0)
        sim = ps.Pull(p.setup, p.encounter, p.start, cc.policy(p, ORDERS, (), until), (), 1)
        sim.run()
        first = next(t for t, name in sim.casts if name == ps.JUDGE)
        self.assertGreaterEqual(first, 5.0)

    def test_the_report_finds_a_condition_with_a_gain(self):
        rows = []
        for day in (1, 2):
            looks = [dict(cc_row(), pull=k, trial=0, kind=cc.ONE, gains={ps.GROUND: [-1.0 - k / 100, 5.0, -10.0]}) for k in range(12)]
            rows.append(dict(study="looks", start=f"2026-01-0{day}", pulls=12, level=54, template=54, share=1.0, looks=looks,
                             played={cc.BASE: [{"all": dict(survival=100.0, threat=1000.0)}]}))
        text = cc.looks_report(rows, (0.0, 0.0))
        self.assertIn(f"| {rt.KEYS[0]} | {ps.STRIKE} | {ps.GROUND} | all  |", text)
        self.assertNotIn(ps.GROUND, cc.looks_report(rows, (1.0, 0.0)))   # the mana it spends is worth more


def cc_row():
    return dict(first=ps.STRIKE, t=2.0, engaged=1, peak=1, coming=0, swinging=1, near=1, mana=.5, health=.9, target=.5, moving=False,
                lead=.2, lost=0, seal=None, seal_left=0.0, shield=0, shield_left=0.0, ground=0, left=10.0,
                **{f"{n} in": 0.0 for n in (ps.SHIELD, ps.GROUND, ps.STRIKE, ps.JUDGE, ps.SWIFT)})


if __name__ == "__main__":
    unittest.main()
