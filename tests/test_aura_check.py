"""Retribution Aura against Devotion Aura on the event simulator (live_encounters.aura_check)."""
import random
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import aura_comparison as auras
from pipeline import live_encounters as le
from model import pull_sim as ps
from test_pull_sim import ALL, mobs, setup


class DevotionArmor(unittest.TestCase):
    def test_armor_from_the_learned_ranks_tooltip(self):
        ch = SimpleNamespace(spells={le.DEVOTION: dict(tooltip="Gives 735 additional armor to party members within "
                                                               "30 yards. Players can only have one Aura on them "
                                                               "per Paladin at any one time.")})
        self.assertEqual(le.devotion_armor(ch), 735)
        self.assertIsNone(le.devotion_armor(SimpleNamespace(spells={})))
        self.assertIsNone(le.devotion_armor(SimpleNamespace(spells={le.DEVOTION: dict(tooltip="")})))


class AuraPick(unittest.TestCase):
    def test_worn_rank_is_removed_before_applying_the_learned_rank(self):
        buff = dict(name=le.DEVOTION, mine=True, effects=dict(armor=390))
        ch = SimpleNamespace(bases={le.RETRIBUTION: {4: {}}}, char=dict(LEVEL=50),
                             data=dict(buffs=dict(kept=[buff])))
        sheet = setup(char=dict(ARMOR=4938), values=dict(RET=False))
        worn = le.worn_devotion(ch, sheet)
        self.assertEqual(worn, 390)
        full = [(1., (sheet, ps.Encounter(mobs=mobs(2)), None))]
        row = dict(taken=100., value=400., dps=150., seconds=30., threat=400., spend=0., lowest=None)
        with mock.patch.object(le, "measure", return_value=row) as measure:
            le.aura_check(full, ((ps.SHIELD,), False), 2., 0, 505, worn)
        sheets = [call.args[0][0][1][0] for call in measure.call_args_list]
        self.assertEqual([(s.values["RET"], s.char["ARMOR"]) for s in [*sheets, sheet]],
                         [(True, 4548), (False, 5053), (False, 5053), (False, 4938)])
        # Both rows tie, so the pick is Retribution and the change starts from Devotion: armor comes off.
        self.assertEqual([s.aura_swap for s in sheets], [None, None, (0.0, True, -505)])
        buff["mine"] = False
        self.assertIsNone(le.worn_devotion(ch, sheet))
        buff.update(mine=True, effects={})
        self.assertIsNone(le.worn_devotion(ch, sheet))
        buff.update(effects=dict(armor=505))
        ch.bases.clear()
        self.assertIsNone(le.worn_devotion(ch, sheet))

    def check(self, ret, dev):
        seen = []

        def measure(full, key, mana_value, runs, seed, below=None, *, paired=False):
            sheet = full[0][1][0]
            seen.append((sheet.values["RET"], sheet.char["ARMOR"], runs))
            row = dev if seen[-1][0] is False else ret
            return dict(dict(seconds=30.0, spend=1000.0, threat=450.0, dps=150.0, value=400.0, lowest=None,
                             lowest_se=None, priority=key[0], reserve=key[1]), **row)
        sheet = setup(values=dict(RET=True))
        full = [(1.0, (sheet, ps.Encounter(mobs=mobs(2)), None))]
        with mock.patch.object(le, "measure", measure):
            tested = le.aura_check(full, ((ps.SHIELD,), False), 2.0, 0, 735)
        self.assertEqual(seen[:2], [(True, sheet.char["ARMOR"], auras.BLOCK_RUNS),
                                    (False, sheet.char["ARMOR"] + 735, auras.BLOCK_RUNS)])
        self.assertEqual(len(seen), 3)
        self.assertEqual((tested["pulls"], tested["armor"]), (1, 735))
        return tested["pick"]

    def test_devotion_when_it_takes_less_damage_past_the_tolerance(self):
        self.assertEqual(self.check(dict(taken=105.0, value=420.0), dict(taken=100.0, value=380.0)), le.DEVOTION)

    def test_retribution_keeps_a_tie_in_damage_taken_and_wins_on_threat(self):
        self.assertEqual(self.check(dict(taken=101.0, value=420.0), dict(taken=100.0, value=380.0)), le.RETRIBUTION)
        self.assertEqual(self.check(dict(taken=101.0), dict(taken=100.0)), le.RETRIBUTION)

    def test_lowest_health_comes_first(self):
        ret = dict(taken=100.0, value=420.0, lowest=0.40, lowest_se=0.005)
        dev = dict(taken=101.0, value=380.0, lowest=0.45, lowest_se=0.005)
        self.assertEqual(self.check(ret, dev), le.DEVOTION)

    def test_a_difference_hidden_by_shared_rolls_decides(self):
        """Both auras play the same rolls. Devotion costs 5% less in every run while the runs vary by 30%, which
        separate errors read as a tie."""
        def measure(full, key, mana_value, runs, seed, below=None, *, paired=False):
            base = 1.0 if full[0][1][0].values["RET"] else 0.95
            costs = [(1.0, [base * random.Random(seed + 100 * p + r).gauss(1, .3) for r in range(runs)])
                     for p in range(12)]
            stats = [ps.run_stats(c) for _, c in costs]
            return row(threat=450., spend=0., healer_mana=0., group_taken=0., value=400. if base == 1 else 380.,
                       survival=sum(s["mean"] for s in stats) / 12, **({"paired_costs": costs} if paired else {}),
                       survival_se=sum(s["se"] ** 2 for s in stats) ** .5 / 12)
        full = [(1.0, (setup(values=dict(RET=True)), ps.Encounter(mobs=mobs(2)), None))]
        with mock.patch.object(le, "measure", measure):
            self.assertEqual(le.aura_check(full, ((ps.SHIELD,), False), 2.0, 0, 735)["pick"], le.DEVOTION)


def row(**kw):
    return dict(dict(taken=100.0, value=400.0, dps=150.0, seconds=30.0, lowest=None, lowest_se=None), **kw)


class SwapSeconds(unittest.TestCase):
    """The pull time left from which a change of aura in combat pays for its global cooldown."""

    def test_survival_lead_against_the_global_cooldown(self):
        # Devotion takes 30 less damage over a 30 s pull; the change costs 5 of that: it pays from 5 s left.
        rows = [row(taken=130.0), row(taken=100.0)]
        self.assertEqual(le.swap_seconds(rows, 1, row(taken=105.0)), 5.0)

    def test_threat_lead_when_survival_is_tied(self):
        # Retribution: 3,000 more net threat per pull (100/s over 30 s); losing the first global cooldown costs 450.
        rows = [row(value=500.0), row(value=400.0)]
        self.assertEqual(le.swap_seconds(rows, 0, row(value=485.0)), 4.5)

    def test_a_pick_by_the_tie_rule_never_pays(self):
        self.assertIsNone(le.swap_seconds([row(), row()], 0, row(value=390.0)))
        self.assertIsNone(le.swap_seconds([row(dps=140.0), row()], 0, row()))
        # Damage within TOLERANCE (182.85 against 176.43 in the review's run) is still a tie.
        self.assertIsNone(le.swap_seconds([row(dps=182.85), row(dps=176.43)], 0, row(dps=180.0)))

    def test_damage_lead_past_the_tolerance(self):
        # Retribution: 30 more damage a second over 30 s; the first global cooldown costs 90 of the 900.
        rows = [row(dps=180.0), row(dps=150.0)]
        self.assertEqual(le.swap_seconds(rows, 0, row(dps=177.0)), 3.0)

    def test_a_change_that_is_not_safe_on_survival_never_pays(self):
        # Both auras are safe and Retribution wins on threat, but the run that changes to it takes past the tolerance
        # more survival cost than staying on Devotion (0.13066 against 0.15778 in the review's run).
        rows = [row(value=500.0, taken=101.0), row(value=400.0, taken=100.0)]
        self.assertIsNone(le.swap_seconds(rows, 0, row(value=490.0, taken=130.0)))
        self.assertEqual(le.swap_seconds(rows, 0, row(value=490.0, taken=101.0)), 3.0)

    def test_a_change_that_ties_on_survival_and_loses_on_threat_never_pays(self):
        # The second review's three-attacker run: Devotion wins the full pulls on survival, but with the global
        # cooldown charged the change only ties staying on Retribution for survival and loses on net threat.
        def surv(cost, value, dps):
            return row(survival=cost, survival_se=0.003, value=value, dps=dps)
        rows = [surv(0.09754, 554.55, 217.01), surv(0.08808, 447.16, 189.48)]
        self.assertIsNone(le.swap_seconds(rows, 1, surv(0.09086, 466.99, 181.56)))
        self.assertIsNotNone(le.swap_seconds(rows, 1, surv(0.08850, 446.0, 189.0)))

    def test_a_change_that_costs_nothing_pays_at_once(self):
        self.assertEqual(le.swap_seconds([row(taken=130.0), row(taken=100.0)], 1, row(taken=99.0)), 0.0)


class AuraSwapInThePull(unittest.TestCase):
    """Setup.aura_swap: the change waits for a free global cooldown, takes it, and changes nothing before."""

    def run_pull(self, swap, seed=3, **kw):
        sheet = setup(values=dict(RET=False), aura_swap=swap, **kw)
        pull = ps.Pull(sheet, ps.Encounter(mobs=mobs(2)), ps.Start(mana=sheet.char["MANA"]),
                       policy=ps.Priority(ALL), seed=seed)
        return pull, pull.run()

    def test_the_change_takes_a_global_cooldown(self):
        pull, result = self.run_pull((5.0, True, 0))
        at = pull.aura_swapped_at
        self.assertIsNotNone(at)
        self.assertGreaterEqual(at, 5.0)
        self.assertLess(at, 5.0 + ps.AURA_GCD + 1e-6)
        self.assertTrue(pull.ret_on)
        on_gcd = [t for t, name in result.casts if pull.spells[name].gcd]
        self.assertFalse([t for t in on_gcd if at - 1e-6 <= t < at + ps.AURA_GCD - 1e-6])
        self.assertTrue([t for t in on_gcd if t >= at + ps.AURA_GCD - 1e-6])

    def test_nothing_changes_before_the_change(self):
        _, plain = self.run_pull(None)
        pull, swapped = self.run_pull((1.5, True, 0))
        before = [c for c in plain.casts if c[0] < pull.aura_swapped_at]
        self.assertEqual(before, [c for c in swapped.casts if c[0] < pull.aura_swapped_at])
        self.assertNotEqual(plain.casts, swapped.casts)

    def test_no_change_is_the_plain_pull(self):
        _, a = self.run_pull(None)
        _, b = self.run_pull(None)
        self.assertEqual((a.casts, a.threat, a.taken), (b.casts, b.threat, b.taken))
        pull, _ = self.run_pull(None)
        self.assertIsNone(pull.aura_swapped_at)

    def test_armor_from_the_change_lowers_damage_after_it(self):
        pull, _ = self.run_pull((0.0, False, 2000))
        kept_after = pull.incoming[0][-1]
        plain, _ = self.run_pull(None)
        self.assertLess(kept_after, plain.incoming[0][-1])
        self.assertEqual(pull.c["ARMOR"], plain.c["ARMOR"] + 2000)
        self.assertEqual(pull.setup.char["ARMOR"], plain.c["ARMOR"])   # the shared sheet is not changed


if __name__ == "__main__":
    unittest.main()
