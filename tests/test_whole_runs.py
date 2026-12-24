"""Whole dungeon runs (pipeline/whole_runs.py): mana between pulls, cooldowns carried, the emergency ladder and boss
readiness of saved uses."""
import math
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_rules
from pipeline import whole_runs as wr
from test_pull_sim import SPELLS, mobs, setup

ps = wr.ps
LOH = ps.Spell(cost=0, cooldown=1200.0)


def run_pull(at, s=None, boss=None, seconds=20.0, mana=1000.0, casts=(), between=(), spent_before=-math.inf):
    s = s or setup()
    enc = ps.Encounter(mobs=mobs(1, swing_times=(), leave=seconds), max_seconds=seconds, no_melee=((0, seconds),))
    start = ps.Start(mana=mana, seal=ps.FURY)
    return wr.RunPull(at=at, stamp="", index=0, zone="Test", boss=boss, setup=s, encounter=enc, start=start,
                      casts=list(casts), recorded=list(casts), recorded_encounter=enc, recorded_start=start,
                      seconds=seconds, mana_start=mana, mana_end=None, between=tuple(between),
                      spent_before=spent_before)


class GapMana(unittest.TestCase):
    def test_regeneration_without_spends(self):
        s = setup()
        every, spirit = pull_rules.regen(s)
        self.assertAlmostEqual(wr.gap_mana(s, 100.0, 0.0, -math.inf, (), 10.0), 100.0 + 10 * (every + spirit))

    def test_a_spend_pauses_spirit_for_the_five_second_rule(self):
        s = setup()
        every, spirit = pull_rules.regen(s)
        got = wr.gap_mana(s, 500.0, 0.0, -math.inf, ((4.0, -50.0),), 20.0)
        rule = pull_rules.FIVE_SECONDS - pull_rules.SPIRIT_LEAD
        self.assertAlmostEqual(got, 500.0 + 20 * every + (20 - rule) * spirit - 50.0)

    def test_a_gain_does_not_start_the_rule_and_mana_stops_at_the_cap(self):
        s = setup()
        cap = s.char["MANA"]
        every, spirit = pull_rules.regen(s)
        self.assertAlmostEqual(wr.gap_mana(s, 100.0, 0.0, -math.inf, ((1.0, 150.0),), 3.0),
                               100.0 + 3 * (every + spirit) + 150.0)
        self.assertEqual(wr.gap_mana(s, cap - 1, 0.0, -math.inf, ((1.0, 500.0),), 3.0), cap)

    def test_outside_mana_adds_its_rate(self):
        s = setup()
        base = wr.gap_mana(s, 100.0, 0.0, -math.inf, (), 10.0)
        self.assertAlmostEqual(wr.gap_mana(s, 100.0, 0.0, -math.inf, (), 10.0, (0.0, 2.0)), base + 20.0)
        self.assertAlmostEqual(wr.gap_mana(s, 100.0, 0.0, -math.inf, (), 10.0, (25.0, 2.0)), base + 45.0)

    def test_fit_outside_is_a_line_with_both_parts_at_least_zero(self):
        run = [run_pull(0.0), run_pull(100.0), run_pull(200.0), run_pull(300.0)]
        line = [None, (230.0, 200.0, 10.0), (340.0, 300.0, 20.0), (460.0, 400.0, 40.0)]   # 20 + 1 per second
        step, rate = wr.fit_outside(run, line)
        self.assertAlmostEqual(step, 20.0, places=6)
        self.assertAlmostEqual(rate, 1.0, places=6)
        through_zero = [None, (210.0, 200.0, 20.0), (380.0, 300.0, 40.0), None]   # intercept below zero
        step, rate = wr.fit_outside(run, through_zero)
        self.assertEqual(step, 0.0)
        self.assertAlmostEqual(rate, (10 * 20 + 80 * 40) / (20 ** 2 + 40 ** 2))
        self.assertEqual(wr.fit_outside(run, [None, (100.0, 200.0, 20.0), None, None]), (0.0, 0.0))

    def test_a_drink_counts_in_its_own_gap_and_not_as_a_steady_gain(self):
        run = [run_pull(30.0 * i, mana=300.0) for i in range(5)]
        for pull in run:
            pull.mana_end = 200.0
        raw = wr.gap_check(run)
        for i, pull in enumerate(run[1:], 1):
            pull.mana_start = raw[i][1] + 20.0                     # the usual difference of the readings
        cap = run[2].setup.char["MANA"]
        run[2].mana_start = min(cap, raw[2][1] + 0.5 * cap)        # a drink
        wr.attach_between(run, [])
        self.assertEqual([len(p.between) for p in run], [0, 0, 1, 0, 0])
        checks = wr.gap_check(run)
        self.assertAlmostEqual(checks[2][0], checks[2][1])
        step, rate = wr.fit_outside(run, checks)
        self.assertLessEqual(step + 10.0 * rate, 20.0)


class Carrying(unittest.TestCase):
    def test_cooldowns_and_forbearance_carry_into_the_next_pull(self):
        pull = run_pull(1000.0)
        carry = wr.Carry(mana=400.0, ready={ps.LAY_ON_HANDS: 1300.0, ps.SHIELD: 990.0}, forbearance=1030.0,
                         ended=980.0, spent=979.0)
        start = wr.opening(pull, pull.start, carry)
        self.assertAlmostEqual(start.cooldowns[ps.LAY_ON_HANDS], 300.0)
        self.assertNotIn(ps.SHIELD, start.cooldowns)
        self.assertAlmostEqual(start.forbearance_left, 30.0)
        self.assertGreater(start.mana, 400.0)

    def test_a_recorded_lay_on_hands_is_cooling_down_at_the_next_pull(self):
        s = setup()
        s = replace(s, spells=dict(SPELLS, **{ps.LAY_ON_HANDS: LOH}))
        first = run_pull(0.0, s, casts=[(1.0, ps.LAY_ON_HANDS, None)])
        second = run_pull(60.0, s)
        trials = wr.play_run([first, second], None, "recorded", 1)
        self.assertEqual(trials[0][0]["used"][ps.LAY_ON_HANDS], 1)
        self.assertFalse(trials[0][1]["ready"][ps.LAY_ON_HANDS])
        self.assertTrue(trials[0][0]["ready"][ps.LAY_ON_HANDS])

    def test_split_runs_by_zone_and_long_breaks(self):
        pulls = [run_pull(0.0), run_pull(100.0), run_pull(100.0 + wr.RUN_BREAK_S + 200.0)]
        self.assertEqual([len(r) for r in wr.split_runs(pulls)], [2, 1])


class FakeSim:
    def __init__(self, health, ready):
        self.spells = {ps.BULWARK: 1, ps.LAY_ON_HANDS: 1, ps.DIVINE_SHIELD: 1}
        self.health, self.max_hp, self.now, self.died_at = health, 100.0, 10.0, None
        self.ready, self.cast_names = ready, []

    def usable(self, name, check_mana=True):
        return self.ready.get(name, False)

    def cast(self, name):
        self.cast_names.append(name)
        return True

    def wake_at(self, when):
        pass


class LadderRules(unittest.TestCase):
    def press(self, sim, held=()):
        ladder = wr.Ladder(lambda s: None, wr.LADDER, held, reaction=0.0)
        ladder(sim)
        return sim.cast_names

    def test_divine_shield_waits_while_lay_on_hands_is_ready(self):
        sim = FakeSim(25.0, {ps.LAY_ON_HANDS: True, ps.DIVINE_SHIELD: True})
        self.assertEqual(self.press(sim), [])
        sim = FakeSim(25.0, {ps.LAY_ON_HANDS: False, ps.DIVINE_SHIELD: True})
        self.assertEqual(self.press(sim), [ps.DIVINE_SHIELD])

    def test_held_spells_are_not_cast(self):
        sim = FakeSim(10.0, {ps.LAY_ON_HANDS: True})
        self.assertEqual(self.press(sim, held=(ps.LAY_ON_HANDS,)), [])
        self.assertEqual(self.press(FakeSim(10.0, {ps.LAY_ON_HANDS: True})), [ps.LAY_ON_HANDS])


class BossReady(unittest.TestCase):
    def test_a_use_spent_on_every_boss_it_is_ready_for(self):
        shares = wr.boss_ready([[0.0, 200.0, 400.0], [1000.0]], cooldowns=(300, 100))
        self.assertAlmostEqual(shares[300], 3 / 4)
        self.assertAlmostEqual(shares[100], 1.0)



class Report(unittest.TestCase):
    """run_row plays a short run every way and report writes its three tables."""

    def test_a_run_row_and_its_report(self):
        orders = {band: dict(threat=((ps.JUDGE, ps.SHIELD), False), speed=((ps.JUDGE,), False),
                             sustain=((ps.JUDGE,), False), survival=((ps.SHIELD, ps.JUDGE), True))
                  for band in ("1 attacker", "2-4 attackers", "5+ attackers", "Single boss")}
        run = [run_pull(0.0, mana=1000.0), replace(run_pull(60.0, boss="Boss", mana=900.0), index=1)]
        row = wr.run_row(run, orders, 2)
        self.assertEqual(set(row["ways"]), set(wr.WAYS))
        self.assertEqual(row["boss_starts"], [60.0])
        carried = row["ways"]["carried"]
        self.assertEqual(len(carried["pulls"]), 2)
        self.assertEqual(len(carried["trials"]), 2)
        self.assertIsNotNone(carried["trials"][0]["boss_lowest"])
        text = wr.report([dict(row, start="2026-12-16T21:00:00")])
        for heading in ("## Opening mana", "## Ways of playing the run", "## Use effects saved for bosses"):
            self.assertIn(heading, text)
        self.assertIn("| carried |", text)
        self.assertIn("| favor |", text)
        self.assertIn("Test, 2026-12-16T21:00: 2 pulls, 1 on bosses", text)


if __name__ == "__main__":
    unittest.main()
