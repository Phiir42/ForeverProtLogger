"""Mana strategies over whole runs (pipeline/mana_strategies.py): the strategy named advice is the advice way the
whole-run tools play, the reserve changes touch only what they name, a strategy that changes nothing gives the
advice's results trial for trial, drinking counts its wait, and the summary sums runs."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import test_run_mana as trm

from model import pull_sim as ps
from pipeline import advice_trials as at
from pipeline import mana_strategies as ms
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm

BAND = "1 attacker"
ORDER = (ps.SHIELD, ps.GROUND, ps.JUDGE, ps.STRIKE, ps.FURY)


def orders(reserve):
    return {band: dict(threat=(ORDER, reserve), speed=(ORDER, reserve), sustain=(ORDER, reserve),
                       survival=(ORDER, True)) for band in (BAND, "2-4 attackers", "5+ attackers")}


class StrategiesTest(unittest.TestCase):
    def setUp(self):
        self.cases = [trm.case("2026-12-18T19:40:00", 900.0, trm.CASTS, seconds=20),
                      trm.case("2026-12-18T19:40:40", 300.0, trm.CASTS, seconds=20),
                      trm.case("2026-12-18T19:41:20", 150.0, trm.CASTS, seconds=20)]
        self.chain = trm.chain(self.cases)
        self.base = self.chain.play()

    def test_the_advice_strategy_is_the_advice_way_of_the_whole_run_tools(self):
        found = ms.play_strategies(self.chain, orders(True), 0.4, [s for s in ms.STRATEGIES if s[0] == ms.BASE],
                                   self.base)
        way = pd.way_policies(self.cases, orders(True), 0.4, rm.WAYS[1])
        expected = rm.totals(self.chain.play(policies=way, anchor=self.base), self.cases)
        self.assertEqual(found[ms.BASE], expected)

    def test_your_casts_are_the_anchored_chain_and_drinking_counts_its_wait(self):
        found = ms.play_strategies(self.chain, orders(True), 0.4,
                                   [s for s in ms.STRATEGIES if s[1] == "yours"], self.base)
        self.assertEqual(found[ms.YOURS], rm.totals(self.base, self.cases))
        drinking = found["your casts, drinking to 40%"]
        self.assertTrue(all(t["wait"] > 0 for t in drinking))
        self.assertTrue(all(d["time"] > y["time"] for d, y in zip(drinking, found[ms.YOURS])))

    def test_spend_with_no_reserve_to_clear_is_the_advice_trial_for_trial(self):
        plain = orders(False)
        for band in plain:
            plain[band]["survival"] = (ORDER, False)
        found = ms.play_strategies(self.chain, plain, 0.4,
                                   [s for s in ms.STRATEGIES if s[0] in (ms.BASE, "spend: no mana reserves")],
                                   self.base)
        self.assertEqual(found["spend: no mana reserves"], found[ms.BASE])

    def test_the_reserve_changes_touch_only_what_they_name(self):
        case = self.cases[0]
        spells, top = case.setup.spells, case.setup.char["MANA"]
        spent = ms.reserved(at.policies_for(orders(True), case.setup, case.encounter), "spend", None, spells, top)
        self.assertTrue(all(p.reserve == {} for p in spent.values()))
        policies = at.policies_for(orders(True), case.setup, case.encounter)
        before = dict(policies["survival"].reserve)
        kept = ms.reserved(policies, "conserve", 0.2, spells, top)
        for name in spells:
            reserve = kept["survival"].reserve
            if name == ps.SHIELD:
                self.assertEqual(reserve.get(name, 0.0), before.get(name, 0.0))
            else:
                self.assertEqual(reserve[name], max(before.get(name, 0.0), 0.2 * top))

    def test_wisdom_changes_the_play_only_where_you_know_the_seal(self):
        wisdom = [s for s in ms.STRATEGIES if s[0] in (ms.BASE, "Wisdom under 50%, hold to 70%")]
        found = ms.play_strategies(self.chain, orders(True), 0.4, wisdom, self.base)
        self.assertEqual(found["Wisdom under 50%, hold to 70%"], found[ms.BASE])
        for c in self.cases:
            c.setup = replace(c.setup, spells=dict(c.setup.spells, **{ps.WISDOM: ps.Spell(cost=153)}),
                              wisdom_seal_mana=71.0, wisdom_judged_mana=46.0)
        chain = trm.chain(self.cases)
        found = ms.play_strategies(chain, orders(True), 0.4, wisdom, chain.play())
        self.assertNotEqual(found["Wisdom under 50%, hold to 70%"], found[ms.BASE])

    def test_a_strategy_listed_before_the_advice_compares_with_it(self):
        played = ms.play_strategies(self.chain, orders(True), 0.4, base=self.base)
        self.assertEqual(list(played)[:3], [ms.YOURS, "your casts, drinking to 40%", ms.BASE])
        compared = ms.compare(played)
        self.assertEqual(set(compared), {s[0] for s in ms.STRATEGIES})
        self.assertIsNotNone(compared[ms.YOURS]["vs_advice"]["threat_per_s"][0])
        self.assertIn("| spend: no mana reserves |", ms.report([dict(pulls=3, seconds=60, zone="Maraudon",
                                                                      session="2026-12-18", strategies=compared)]))

    def test_the_drinking_set_drinks_free_in_the_gaps_and_reports_them(self):
        self.assertIsNone(ms.drink_for(None))
        self.assertEqual(ms.drink_for(0.4), rm.Drink(0.4, rm.DRINK, 0.0, ()))
        table = ((1, 100.0, 10.0),)
        self.assertEqual(ms.drink_for((0.4, 0.5), table), rm.Drink(0.4, rm.DRINK, 0.5, table))
        self.assertEqual(ms.gap_seconds(self.chain), [20.0, 20.0])
        found = ms.compare(ms.play_strategies(self.chain, orders(True), 0.4, ms.DRINKING, self.base))
        row = dict(pulls=3, seconds=60, gaps=ms.gap_seconds(self.chain), strategies=found)
        still = found["advice, drinking to 40%, 100% of gaps still"]["means"]["wait"]
        walking = found["advice, drinking to 40%, 0% of gaps still"]["means"]["wait"]
        self.assertLessEqual(still, walking)
        self.assertIn("median 20 s", ms.report([dict(row, zone="Maraudon", session="2026-12-18")]))

    def test_a_strategy_against_itself_differs_by_nothing_and_the_summary_sums_runs(self):
        played = ms.play_strategies(self.chain, orders(True), 0.4,
                                    [s for s in ms.STRATEGIES if s[0] in (ms.BASE, "Wisdom under 50%, hold to 70%")],
                                    self.base)
        compared = ms.compare(played)
        self.assertEqual(compared[ms.BASE]["vs_advice"]["threat"][0], 0.0)
        found = [dict(pulls=3, seconds=60, zone="Maraudon", session="2026-12-18", strategies=compared)] * 2
        summed = ms.overall(found)
        wisdom = "Wisdom under 50%, hold to 70%"
        self.assertAlmostEqual(summed[wisdom]["threat"][0], 2 * compared[wisdom]["vs_advice"]["threat"][0])
        self.assertEqual(summed[ms.BASE]["threat_pct"], 0.0)
        text = ms.report(found)
        self.assertIn("| Wisdom under 50%, hold to 70% |", text)
        self.assertIn("| Maraudon 2026-12-18 | 3 |", text)


if __name__ == "__main__":
    unittest.main()
