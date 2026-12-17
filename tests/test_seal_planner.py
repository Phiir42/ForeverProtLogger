"""Single-target diagnostics use the live event policy and native Wisdom exposures."""
from dataclasses import replace
from itertools import product
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from model.pull_rules import FURY, WISDOM, JUDGE, SWIFT
from pipeline import seal_events as se
from pipeline import seal_planner as sp
from test_pull_sim import mobs, setup


def sheet(**options):
    base = setup(char=dict(MANA=1000, MP5=0), values=dict(MANA_SPRING=0), spirit_mps=0, **options)
    return replace(base, spells={WISDOM: ps.Spell(cost=20), FURY: ps.Spell(cost=20),
                                 JUDGE: ps.Spell(cost=0, cooldown=8, gcd=0)})


def play(plan, seconds=20, mana=250, up=False, base=None, cooldown=0.):
    base = base or sheet()
    policy = se.SealPolicy((JUDGE, SWIFT, FURY, ps.STRIKE), False, base.spells, plan)
    start = ps.Start(mana=mana, seal=FURY if up else None, cooldowns={JUDGE: cooldown})
    enc = ps.Encounter(mobs=mobs(swing=0, leave=seconds), max_seconds=seconds)
    return ps.simulate(base, enc, start, policy, runs=1, seed=0)[0]


class SealPlanner(unittest.TestCase):
    def test_active_seconds_include_zero_returns_and_omit_other_players(self):
        aura = dict(name=sp.JOW, source="me", target="enemy", event="applied", t=1)
        trace = dict(length=10, targets={"enemy": {}}, carry_in=dict(auras=[]),
                     aura_events=[aura, dict(aura, event="refresh", t=3), dict(aura, event="removed", t=5),
                                  dict(aura, source="other", t=6)],
                     mana_changes=[dict(name=sp.JOW, amount=40, source=who) for who in ("me", "other")])
        sample = sp.estimate([trace, dict(trace, mana_changes=[]), dict(trace, targets={"a": {}, "b": {}})],
                             "me", {WISDOM: dict(judgement_mana=40)})[sp.JOW]
        self.assertEqual(sample, dict(pulls=2, count=1, seconds=8, rate=5))

    def test_wisdom_and_judgement_end_independently(self):
        base = sheet(wisdom_seal_mana=40, wisdom_judged_mana=50)
        results = [play("Wisdom", 29, base=base)]
        self.assertEqual(results[0].casts[:3], [(0, WISDOM), (0, JUDGE), (1.5, FURY)])
        self.assertGreater(results[0].mana_gained["wisdom_judged"], 0)

    def test_hasted_reseal_and_judgement_cooldown(self):
        base = sheet()
        fast = replace(base, spells={**base.spells, WISDOM: ps.Spell(cost=20, gcd=1.5 / 1.15)})
        result = play("Wisdom", 12, base=fast)
        self.assertEqual(result.casts[2], (1.5 / 1.15, FURY))
        self.assertEqual(result.casts[3], (8, JUDGE))

    def test_hold_wakes_at_expiry_or_five_seconds_left(self):
        for duration, switch in ((2.27, 2.27), (30, 3.19)):
            result = play("Hold", 8.19, base=sheet(seal_seconds=duration))
            self.assertEqual(result.casts[2][1], FURY)
            self.assertAlmostEqual(result.casts[2][0], switch)

    def test_late_requires_active_fury_and_fifteen_seconds(self):
        for seconds, up, mana, allowed in ((15, True, 300, True), (14.99, True, 300, False),
                                            (15, False, 300, False), (15, True, 301, False)):
            result = play("Late", seconds, mana, up)
            self.assertEqual(WISDOM in [n for _, n in result.casts], allowed)

    def test_switch_and_hold(self):
        def fury_time(plan):
            return next(t for t, n in play(plan).casts if n == FURY)
        self.assertLess(fury_time("Wisdom"), fury_time("Hold"))

    def test_hold_and_late_return_to_fury_at_seal_expiry(self):
        for plan, up in (("Hold", False), ("Late", True)):
            result = play(plan, 60, up=up)
            self.assertEqual(result.casts[:4], [(0, WISDOM), (0, JUDGE), (30, FURY), (30, JUDGE)])
            self.assertEqual(result.mana_end, 210)

    def test_hold_switches_at_exactly_half_mana(self):
        self.assertEqual(play("Hold", mana=520).casts[2], (1.5, FURY))
        self.assertGreater(play("Hold", mana=519).casts[2][0], 1.5)

    def test_short_judgement_does_not_restart_wisdom(self):
        result = play("Hold", base=sheet(wisdom_seconds=3))
        self.assertEqual(sum(n == WISDOM for _, n in result.casts), 1)

    def test_unjudged_expiry_does_not_restart_wisdom(self):
        result = play("Wisdom", base=sheet(seal_seconds=3), cooldown=4)
        self.assertIn((3, FURY), result.casts)
        self.assertIn((4, JUDGE), result.casts)
        self.assertFalse(se.judged(result.casts, WISDOM, 3))

    def test_live_encoding_preserves_order_and_rejects_incomplete_tables(self):
        rows = [dict(up=u, percent=p, seconds=s, best="Hold", stable=True)
                for u, p, s in product((False, True), sp.LIVE_BANDS, sp.LIVE_SECONDS)]
        plan = dict(live_rows=rows, pulls=12)
        self.assertEqual(sp.encode(plan), "H" * 280)
        self.assertIn("1 attacker (12 encounters)", sp.history_report({"1 attacker": plan}))
        rows[1]["stable"] = False
        self.assertEqual(sp.encode(plan)[:3], "HFH")
        rows.reverse()
        with self.assertRaises(ValueError):
            sp.encode(plan)
        rows.reverse()
        rows.pop()
        with self.assertRaises(ValueError):
            sp.encode(plan)

    def test_prepaid_seal_charges_its_cost_and_uses_its_gcd(self):
        base = sheet()
        start = se.precast(base, 300, FURY)
        self.assertEqual(start.mana, 280)
        self.assertEqual(start.since_spend, 1.5)
        self.assertEqual(start.seal_left, 28.5)

    def test_wisdom_overflow_is_separate_from_usable_mana(self):
        result = play("Hold", seconds=55, mana=1000, base=sheet(wisdom_judged_mana=500))
        self.assertGreater(result.wisdom_overflow, 0)
        self.assertLessEqual(result.mana_end, 1000)
        total = result.mana_gained["wisdom_judged"] + result.wisdom_overflow
        self.assertAlmostEqual(total % 500, 0)
