"""The two live seal grids and the event policy's once-per-pull setup."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import seal_events as se
from test_pull_sim import setup, ALL, mobs


def character():
    sheet = setup(wisdom_seal_mana=50, wisdom_judged_mana=40)
    return replace(sheet, spells=dict(sheet.spells, **{ps.WISDOM: ps.Spell(cost=50)}))


class EventSeals(unittest.TestCase):
    def test_judgement_must_follow_the_right_seal_before_it_expires(self):
        casts = [(0, ps.FURY), (1, ps.JUDGE), (3, ps.WISDOM)]
        self.assertFalse(se.judged(casts, ps.WISDOM, 30))
        self.assertFalse(se.judged(casts + [(33, ps.SWIFT)], ps.WISDOM, 30))
        self.assertFalse(se.judged(casts + [(6, ps.FURY), (7, ps.SWIFT)], ps.WISDOM, 30))
        self.assertTrue(se.judged(casts + [(5, ps.SWIFT)], ps.WISDOM, 30))

    def test_each_trial_opens_once_then_returns_to_the_band_order(self):
        sheet = character()
        enc = ps.Encounter(mobs=mobs(leave=45), max_seconds=45)
        for name, spell in [("Wisdom", ps.WISDOM), ("Crusader", ps.CRUSADER)]:
            policy = se.SealPolicy(ALL, False, sheet.spells, name)
            results = ps.simulate(sheet, enc, ps.Start(mana=sheet.char["MANA"], seal=None), policy, runs=3)
            for result in results:
                order = [n for _, n in result.casts]
                self.assertEqual(order[:2], [spell, ps.JUDGE])
                self.assertEqual(order.count(spell), 1)
                self.assertIn(ps.FURY, order)

    def test_fury_keeps_the_bands_order_and_never_reopens_crusader(self):
        policy = se.SealPolicy((ps.CRUSADER, *ALL), False, character().spells, "Fury")
        self.assertEqual(policy.order, ALL)

    def test_only_a_boss_gets_crusader_and_late_needs_low_mana_and_active_fury(self):
        seen = []
        def capture(case, policies, *args):
            seen.append([p.plan for p in policies])
            return "Fury"
        fight = dict(MOB_LVL=50, MOB_ARMOR=3000, MOB_RAW_HIT=300, MOB_SPEED=2)
        with patch.object(se, "pick", capture), patch.object(se, "LIVE_BANDS", (30, 80)), \
                patch.object(se, "LIVE_SECONDS", (10, 30)):
            for boss in (False, True):
                seen.clear()
                rows = se.grid(character(), fight, dict(priority=ALL, reserve=False), boss, 0)
                self.assertEqual(len(seen), 8)
                for row, plans in zip(rows, seen):
                    self.assertEqual("Crusader" in plans, boss and row["seconds"] >= 15)
                    self.assertEqual("Late" in plans, row["up"] and row["percent"] <= 30 and row["seconds"] >= 15)

    def test_confirmation_can_reject_a_winner_of_the_short_trials(self):
        fight = dict(MOB_LVL=50, MOB_ARMOR=3000, MOB_RAW_HIT=300, MOB_SPEED=2)
        with patch.object(se, "pick", side_effect=["Wisdom", "Wisdom", "Wisdom", "Fury", "Fury"]) as pick, \
                patch.object(se, "LIVE_BANDS", (80,)), patch.object(se, "LIVE_SECONDS", (30,)):
            rows = se.grid(character(), fight, dict(priority=ALL, reserve=False), False, 0)
        self.assertFalse(rows[0]["stable"])
        self.assertEqual(pick.call_args_list[3].args[3], se.le.CONFIRM_RUNS)
        self.assertEqual([p.plan for p in pick.call_args_list[3].args[1]], ["Fury", "Wisdom"])

    def test_small_advantage_keeps_fury(self):
        sheet = character()
        case = (sheet, None, None)
        base = dict(best="Fury", spend=300)
        alt = dict(best="Wisdom", spend=300 - .005 * sheet.char["MANA"])
        with patch.object(se, "score", side_effect=[base, alt]), patch.object(se.le, "select", return_value=alt):
            self.assertEqual(se.pick(case, [1, 2], 0, 2, 0), "Fury")


class BossSeals(unittest.TestCase):
    def test_precast_charges_mana_and_starts_regeneration_delay_only_when_paid(self):
        sheet = character()
        start = se.precast(sheet, 1000, ps.CRUSADER)
        self.assertEqual(start.mana, 1000 - sheet.spells[ps.CRUSADER].cost)
        self.assertAlmostEqual(start.since_spend + start.seal_left, sheet.seal_seconds)
        self.assertEqual(se.precast(sheet, 1000, None), ps.Start(mana=1000, seal=ps.FURY))

    def test_order_without_crusader_stays_fury(self):
        self.assertEqual(se.boss_opener(character(), {}, dict(priority=ALL), 35, 2), dict(seal=ps.FURY))

    def test_boss_opener_compares_both_fury_states_without_recasting_crusader(self):
        sheet = character()
        fight = dict(MOB_LVL=50, MOB_ARMOR=3000, MOB_RAW_HIT=300, MOB_SPEED=2)
        choice = dict(priority=(ps.CRUSADER, *ALL), reserve=False)
        plan = se.boss_opener(sheet, fight, choice, 20, 2, runs=2)
        self.assertIn(100, plan["by_mana"])
        self.assertEqual(plan["seal"], plan["by_mana"][100])
        self.assertEqual(plan["by_mana"].keys(), plan["with_fury"].keys())
        for pct in plan["by_mana"]:
            self.assertGreaterEqual(sheet.char["MANA"] * pct / 100, 126 + 65)
        policy = se.SealPolicy(choice["priority"], False, sheet.spells, "Fury")
        enc = ps.Encounter(mobs=mobs(leave=60, boss=True), max_seconds=60)
        result, = ps.simulate(sheet, enc, se.precast(sheet, sheet.char["MANA"], ps.CRUSADER), policy, runs=1)
        self.assertEqual(result.casts[0][1], ps.JUDGE)
        self.assertNotIn(ps.CRUSADER, [name for _, name in result.casts])
