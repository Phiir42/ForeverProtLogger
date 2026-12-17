"""Model checks without inputs: Retribution Aura as a swap from no aura (the rotation display's out-of-combat
glow), Holy Strike's damage against the logs, and the armor constant."""
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import forever_prot_weights_model as m


class RetributionAuraSwap(unittest.TestCase):
    def test_turning_the_aura_on_matches_the_model_with_it_on(self):
        off = m.model(RET=False, swaps={"ret": {"Retribution Aura": 1}})
        on = m.model(RET=True)
        self.assertEqual(off["dmg"]["ret_aura"], 0.0)
        self.assertGreater(on["dmg"]["ret_aura"], 0.0)
        self.assertGreater(off["swaps"]["ret"]["value"], 0.0)
        self.assertAlmostEqual(off["swaps"]["ret"]["threat"], on["threat"], places=6)


class HolyStrike(unittest.TestCase):
    """Per-cast damage against the Wailing Caverns log of 9 December (level 48, Sacrificial Sword 25-47 at 1.9 s,
    white swings of 114.0 on average: 575 attack power)."""

    def per_hit(self, **kw):
        # no misses and no crits, so the per-cast value is one hit's damage
        c = dict(m.CHAR, AP=575, SP=147, W_MIN=25 + 575 / 14 * 1.9, W_MAX=47 + 575 / 14 * 1.9, SPEED=1.9, HOLY_CRIT=0.0)
        r = m.model(c=c, OWN_MISS=0.0, MOB_DODGE=0.0, MOB_PARRY=0.0, RF_ALL=0.0, RF_HOLY=0.0,
                    only_stamina_weight=True, **kw)
        return r["info"]["holy_strike_per_cast"]

    def test_attack_power_counts_at_a_two_point_four_second_swing(self):
        # 0.43 x (36 + 575 / 14 x 2.4) + 24.9 + 0.1875 x 147 = 110.3; the 49 non-crit hits in that state averaged
        # 109.4 before the target's modifiers. At the sword's own 1.9 s the formula gives 101.5.
        self.assertAlmostEqual(self.per_hit(), 110.3, delta=0.1)
        self.assertAlmostEqual(self.per_hit(), 109.4, delta=1.0)
        self.assertAlmostEqual(self.per_hit(HSTRIKE_NORM_SPEED=1.9), 101.5, delta=0.1)

    def test_weapon_speed_changes_only_the_weapons_own_damage(self):
        from model import model_modes
        cur, slow = dict(min=25, max=47, speed=1.9), dict(min=25, max=47, speed=2.8)
        part = m.CHAR["AP"] / 14 * 1.9          # the sheet's weapon damage is rounded; this one is exact
        c = dict(m.CHAR, W_MIN=25 + part, W_MAX=47 + part, SPEED=1.9, HOLY_CRIT=0.0)
        kw = dict(OWN_MISS=0.0, MOB_DODGE=0.0, MOB_PARRY=0.0, only_stamina_weight=True)
        a = m.model(c=c, **kw)["info"]["holy_strike_per_cast"]
        b = m.model(c=model_modes.weapon_char(c, cur, slow), **kw)["info"]["holy_strike_per_cast"]
        self.assertAlmostEqual(a, b)

    def test_crusader_adds_three_sevenths_of_its_value(self):
        # +54.35 per hit under the 127 debuff (n 49), +39.35 under 92 (n 165)
        self.assertAlmostEqual(self.per_hit(target_holy=127) - self.per_hit(), 54.4, delta=0.1)
        self.assertAlmostEqual(self.per_hit(target_holy=92) - self.per_hit(), 39.4, delta=0.1)

    def test_crusader_adds_each_other_abilitys_coefficient_and_nothing_to_retribution_aura(self):
        kw = dict(only_stamina_weight=True, MANA_LIMITED=False)
        off, on = m.model(**kw), m.model(target_holy=127, **kw)
        a = m.ASSUMPTIONS
        self.assertAlmostEqual(on["dmg"]["seal"] / off["dmg"]["seal"],
                               (a["SOF_BASE"] + a["C_SOF"] * (m.CHAR["SP"] + 127))
                               / (a["SOF_BASE"] + a["C_SOF"] * m.CHAR["SP"]))
        for name, base, coef in (("judgement", "JOF_BASE", "C_JOF"), ("holy_shield", "HSHIELD_DMG", "C_HSHIELD")):
            self.assertAlmostEqual(on["dmg"][name] / off["dmg"][name],
                                   (a[base] + a[coef] * (m.CHAR["SP"] + 127)) / (a[base] + a[coef] * m.CHAR["SP"]))
        self.assertEqual(on["dmg"]["ret_aura"], off["dmg"]["ret_aura"])


class ArmorConstant(unittest.TestCase):
    def test_one_line_at_every_level(self):
        self.assertEqual(m.armor_constant(41), 3885)
        self.assertEqual(m.armor_constant(60), 5500)
        # the talent planner's 52.24% for 6,294 armor against a level 63 attacker
        self.assertAlmostEqual(6294 / (6294 + m.armor_constant(63)), 0.5224, places=4)


if __name__ == "__main__":
    unittest.main()
