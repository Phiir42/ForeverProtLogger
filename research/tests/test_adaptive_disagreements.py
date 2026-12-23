"""An offline comparison of whole-run disagreements with and without cheaper replacement casts."""
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import checkout_paths  # noqa: F401
import test_run_mana as trm
from model import pull_sim as ps
from pipeline import run_mana as rm
from research import adaptive_disagreements as ad


def orders(*names, reserve=False):
    return {"1 attacker": {key: (names, reserve) for key in ("threat", "survival", "sustain")}}


def no_regen():
    setup = trm.regen_setup()
    return replace(setup, char=dict(setup.char, MP5=0), values=dict(setup.values, SS_REFUND=0), spirit_mps=0)


class Rules(unittest.TestCase):
    def test_a_wake_cannot_supply_a_threat_reading_or_change_the_order(self):
        case = trm.case("2026-12-18T19:40:00", 150, [])
        orders_by_band = orders(ps.FURY)
        orders_by_band["1 attacker"]["sustain"] = ((ps.STRIKE,), False)
        plan = ad.Replacements(case, orders_by_band)

        def choice(extra_event):
            # At the first contact both threat values are 0. At 1 s the rival has 50 against 100.
            # A real cast at 0.25 s would show the rival closing by 40 over the final 0.75 s.
            sim = SimpleNamespace(enc=case.encounter, spells=case.setup.spells, focus=0, engaged=1,
                                  mobs=[SimpleNamespace(rival=True)], now=0.0, mana=150, health=None, max_mana=300,
                                  threat=[0], rival_threat=lambda _: rival, seal=None, seal_end=0, seal_lock=False,
                                  crusader_on_target=lambda: False, crusader_target=lambda: True,
                                  casts=[], issues=[], heap=[], gcd_scale=1.0, gcd_ready=0.0, ready={},
                                  usable=lambda *a, **kw: True)

            def cast(name):
                sim.casts.append((sim.now, name))
                return True
            sim.cast = cast
            rival = 0
            plan(sim)
            sim.now, sim.threat[0], rival = 0.25, 100, 10
            if extra_event == "cast":
                sim.casts.append((sim.now, ps.JUDGE))
            if extra_event:
                plan(sim)
            sim.now, rival = 1.0, 50
            sim.issues.append((sim.now, ps.GROUND, "skipped: 138 mana missing"))
            plan(sim)
            sim.now = 1.25
            plan(sim)
            return sim.casts[-1][1], [r[1] for r in plan.auto.pressure.readings]

        plain, extra = choice(None), choice("wake")
        self.assertEqual(plain, extra)
        self.assertEqual(plain, (ps.STRIKE, [0.0, 1.0]))
        self.assertEqual(choice("cast"), (ps.FURY, [0.0, 0.25, 1.0]))

    def test_a_new_family_cooldown_must_fit_even_at_a_lower_rank(self):
        rank = "Consecration Rank 1"
        spells = {ps.GROUND: ps.Spell(cost=288, cooldown=8),
                  rank: ps.Spell(cost=30, cooldown=8, family=ps.GROUND)}
        sim = SimpleNamespace(now=1.0, heap=[], spells=spells, gcd_scale=1.0)
        for name, later in ((ps.GROUND, rank), (rank, ps.GROUND)):
            for when, fits in ((1.0, False), (8.99, False), (9.0, True)):
                sim.heap = [(when, 0, ps.EV_CAST, (later, None))]
                self.assertEqual(ad.fits(sim, name), fits)

    def test_a_gap_for_a_hasted_seal_may_be_too_short_for_holy_strike(self):
        sim = SimpleNamespace(now=1.0, spells=trm.regen_setup().spells, gcd_scale=0.8,
                              heap=[(2.2, 0, ps.EV_CAST, (ps.SHIELD, None)), (1.1, 1, ps.EV_WAKE, "extra"),
                                    (1.2, 2, ps.EV_CAST, (ps.JUDGE, None))])
        self.assertTrue(ad.fits(sim, ps.FURY))
        self.assertFalse(ad.fits(sim, ps.STRIKE))
        sim.heap = [(1.2, 2, ps.EV_CAST, ("Unknown utility", None))]
        self.assertFalse(ad.fits(sim, ps.FURY))
        self.assertTrue(ad.fits(sim, ps.SWIFT))

    def test_the_difference_uses_paired_trials_and_preserves_missing_data(self):
        def rows(*values):
            return [dict(survival=None, lowest=0.9, taken=0, threat=x, dealt=x, skipped=1) for x in values]
        fixed = ad.changes(rows(101, 303), rows(100, 300))
        adaptive = ad.changes(rows(206, 408), rows(200, 400))
        change = ad.estimate(ad.changes(adaptive, fixed))
        self.assertEqual(change["effect"]["threat"], 5)
        self.assertEqual(change["noise"]["threat"], 0)
        self.assertIsNone(change["effect"]["survival"])
        self.assertIsNone(ad.estimate(adaptive[:1])["noise"]["threat"])
        self.assertEqual(ad.estimate(fixed)["noise"]["threat"], 2)
        json.dumps(change, allow_nan=False)

    def test_the_population_includes_pulls_with_no_disagreement(self):
        first, second = "2026-12-18T19:40:00", "2026-12-18T19:40:30"
        cases = [(SimpleNamespace(when=when, level=54, runs=3), "1 attacker") for when in (first, second)]
        with mock.patch.object(ad, "compare", return_value=[]):
            doc = ad.document(cases, {}, (), "D", "S")
        self.assertEqual(doc["starts"], [first, second])
        self.assertEqual((doc["level"], doc["session"], doc["zone"]), (54, "S", "D"))
        self.assertIn("No disagreements", ad.report(doc))


class Replacements(unittest.TestCase):
    def play(self, mana, casts, *names, seal=None, reserve=False, extra_wake=False, setup=None, moving=False):
        case = trm.case("2026-12-18T19:40:00", mana, casts)
        case.setup = setup or no_regen()
        if moving:
            case.encounter = replace(case.encounter, no_melee=((0, 12),))
        plan = ad.Replacements(case, orders(*names, reserve=reserve))
        sim = ps.Pull(case.setup, case.encounter, replace(case.start, seal=seal), policy=plan,
                      casts=ps.afford_casts(casts, case.setup, case.encounter.max_seconds), seed=case.seed)
        if extra_wake:
            sim.wake_at(1.001)
        return sim.run(), plan.counts

    def test_one_replacement_per_unpaid_press_and_no_extra_cast_at_a_wake(self):
        args = ([(1.0, ps.GROUND, None), (2.5, ps.FURY, None)], ps.STRIKE, ps.SWIFT)
        # The seal waits until the last 0.25 s check before 12 s. Holy Strike is ready again at 11 s.
        for mana in (15, 90):
            with self.subTest(mana=mana):
                result, counts = self.play(mana, *args)
                again, other = self.play(mana, *args, extra_wake=True)
                expected = {(ps.GROUND, ps.STRIKE): 1}
                casts = [(1.0, ps.STRIKE)]
                if mana == 90:
                    expected[ps.FURY, ps.STRIKE] = 1
                    casts.append((11.75, ps.STRIKE))
                self.assertEqual(counts, expected)
                self.assertEqual(result.casts, casts)
                self.assertEqual(result.paid, 15 * len(casts))
                self.assertEqual((again.casts, again.threat, again.paid, other),
                                 (result.casts, result.threat, result.paid, counts))
                self.assertAlmostEqual(again.mana_end, result.mana_end)

    def test_an_affordable_or_delayed_original_wins_even_with_a_cheaper_choice(self):
        for mana in (288, 250):
            result, counts = self.play(mana, [(1.0, ps.GROUND, None)], ps.STRIKE, setup=trm.regen_setup())
            self.assertEqual(counts, {})
            self.assertEqual([n for _, n in result.casts], [ps.GROUND])
            self.assertEqual(result.casts[0][0] > 1, mana == 250)

    def test_an_unaffordable_utility_cast_and_a_missing_seal_do_not_buy_a_cast(self):
        setup = no_regen()
        setup = replace(setup, spells={**setup.spells, "Cleanse": ps.Spell(cost=140, dispel=True)})
        for name in ("Cleanse", ps.JUDGE):
            result, counts = self.play(50, [(1.0, name, None)], ps.SWIFT, ps.STRIKE, setup=setup)
            self.assertEqual((result.casts, counts), ([], {}))

    def test_the_replacement_respects_the_order_reserve_and_the_next_recorded_cooldown(self):
        casts = [(1.0, ps.GROUND, None), (2.5, ps.STRIKE, None)]
        result, counts = self.play(160, casts, ps.STRIKE, ps.SHIELD, ps.FURY)
        self.assertEqual(counts, {(ps.GROUND, ps.SHIELD): 1})
        self.assertEqual(result.casts, [(1.0, ps.SHIELD), (2.5, ps.STRIKE)])
        self.assertFalse(any("cooldown" in why for _, _, why in result.issues))
        rank = "Consecration Rank 1"
        setup = no_regen()
        setup = replace(setup, spells={**setup.spells, rank: ps.Spell(cost=100, cooldown=8, family=ps.GROUND)})
        self.assertEqual(self.play(160, casts, rank, reserve=True, setup=setup)[1], {})

    def test_movement_no_mana_and_the_off_global_timer(self):
        casts = [(1.0, ps.GROUND, None), (2.5, ps.SHIELD, None)]
        for mana, moving in ((0, False), (50, True)):
            self.assertEqual(self.play(mana, casts, ps.STRIKE, moving=moving)[1], {})
        off = [(1.0, ps.JUDGE, None), (9.0, ps.JUDGE, None)]
        result, counts = self.play(5, off, ps.STRIKE, ps.SWIFT, seal=ps.FURY)
        self.assertEqual(counts, {(ps.JUDGE, ps.SWIFT): 1})
        self.assertEqual(result.casts[0], (1.0, ps.SWIFT))

    def test_a_seal_cost_reaches_the_next_pull_and_the_comparison_keeps_the_fixed_replay(self):
        opening = trm.case("2026-12-18T19:40:00", 500, [])
        later = trm.case("2026-12-18T19:40:15", 300, [(1.0, ps.GROUND, None), (2.5, "Cleanse", None)])
        opening.setup = no_regen()
        later.setup = replace(opening.setup, spells={**opening.setup.spells, "Cleanse": ps.Spell(cost=5)})
        chain = trm.chain([opening, later])
        edits = {0: [(1.0, ps.FURY, None)]}
        base = chain.play()
        fixed = chain.play(casts=edits, base=base, anchor=base)
        own = rm.totals(base, chain.cases)
        expect = ad.estimate(ad.changes(rm.totals(fixed, chain.cases), own))
        result = ad.experiment(chain, orders(ps.STRIKE), base, ad.replay(chain, orders(ps.STRIKE)), edits)
        self.assertEqual(result["fixed"], expect)
        self.assertEqual(result["replacements"], 1)
        self.assertEqual(result["control_replacements"], 0)
        self.assertGreater(result["difference"]["effect"]["threat"], 0)
        self.assertEqual(base, chain.play())
        json.dumps(result, allow_nan=False)

    def test_the_same_unpaid_cast_on_both_sides_has_no_effect(self):
        case = trm.case("2026-12-18T19:40:00", 90, [(1.0, ps.GROUND, None)])
        case.setup = no_regen()
        chain = trm.chain([case])
        order = orders(ps.STRIKE)
        result = ad.experiment(chain, order, chain.play(), ad.replay(chain, order), {0: case.casts})
        self.assertEqual((result["replacements"], result["control_replacements"]), (1, 1))
        self.assertEqual(result["difference"]["effect"]["threat"], 0)


if __name__ == "__main__":
    unittest.main()
