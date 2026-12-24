"""Rules for Seal of Wisdom, Consecration and opening mana over whole runs (research/mana_rules.py)."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
from test_openers import ORDERS, pull
from test_whole_kills import mortal

from pipeline import run_trials as rt
from research import mana_rules, whole_kills

ps = mana_rules.ps
Rule = mana_rules.Rule
SPELLS = {ps.WISDOM: ps.Spell(cost=60), ps.GROUND: ps.Spell(cost=300, cooldown=8.0)}


def casts(p, rule, orders=ORDERS):
    """The casts before the enemies leave, since they leave one by one and the last alone counts as one enemy."""
    p = replace(p, setup=replace(p.setup, spells={**p.setup.spells, **SPELLS}))
    start = rule.begins(whole_kills.whole_openers.kind(p), p.start, p.setup.char["MANA"])
    sim = ps.Pull(p.setup, p.encounter, start, mana_rules.policy(p, orders, rule), (), 1)
    return [name for at, name in sim.run().casts if at < p.seconds]


class Wisdom(unittest.TestCase):
    def test_the_seal_goes_up_under_its_share_of_mana_and_only_up_to_its_number_of_enemies(self):
        for count, rule, wanted in ((1, Rule(wisdom=.5), True), (1, Rule(wisdom=.2), False), (1, Rule(wisdom=0.0), False),
                                    (1, Rule(wisdom=.5, kinds=(rt.BOSS,)), False), (3, Rule(wisdom=.5, most=1), False), (3, Rule(wisdom=.5, most=4), True)):
            p = pull(count=count)
            p = replace(p, start=replace(p.start, mana=.4 * p.setup.char["MANA"]))
            self.assertEqual(ps.WISDOM in casts(p, rule), wanted, (count, rule))

    def test_a_held_seal_stays_after_its_judgement(self):
        orders = {band: {n: ((ps.JUDGE, ps.FURY), False) for n in plans} for band, plans in ORDERS.items()}
        p = pull(seconds=25.0)
        p = replace(p, start=replace(p.start, mana=.4 * p.setup.char["MANA"]))
        for hold, back in ((0.0, True), (2.0, False)):
            played = casts(p, Rule(wisdom=.5, hold=hold), orders)
            self.assertEqual(ps.FURY in played[played.index(ps.WISDOM):], back)

    def test_the_seal_before_the_pull_changes_only_under_its_share(self):
        start = pull().start
        rule = Rule(seal={rt.KEYS[0]: ps.WISDOM}, sealed=.5)
        for share, seal in ((.4, ps.WISDOM), (.6, ps.FURY)):
            self.assertEqual(rule.begins(rt.KEYS[0], replace(start, mana=share * 2000), 2000).seal, seal)


class Spending(unittest.TestCase):
    def test_consecration_waits_for_the_mana_that_must_be_left(self):
        orders = {band: {n: ((ps.GROUND,), False) for n in plans} for band, plans in ORDERS.items()}
        p = pull(count=6)
        for share, wanted in ((0.0, True), (.99, False)):
            rule = Rule(wisdom=0.0, floor={rt.KEYS[2]: {ps.GROUND: share}})
            self.assertEqual(ps.GROUND in casts(p, rule, orders), wanted)

    def test_opening_mana_is_only_raised(self):
        rule = Rule(opens=.5)
        self.assertEqual([rule.begins("", replace(pull().start, mana=m), 2000).mana for m in (400, 1500)], [1000, 1500])

    def test_every_arm_plays_a_run_with_its_mana_carried(self):
        run = [mortal(), mortal(at=60.0)]
        known = {}
        for name, rule in mana_rules.arms(ORDERS).items():
            with self.subTest(name):
                got = whole_kills.play(run, ORDERS, rule, 1, 0, (0.0, 0.0), True, known, mana_rules.policy)[0]["all"]
                self.assertGreater(got["dealt"], 0)


if __name__ == "__main__":
    unittest.main()
