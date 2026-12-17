"""Exorcism requires a known eligible target and the learned tooltip at this level."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from pipeline import exorcism_comparison as check
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup


class Exorcism(unittest.TestCase):
    def setUp(self):
        self.spell = ps.Spell(cost=212, cooldown=15, holy_range=(300, 300))
        self.sheet = setup(char=dict(SP=70))
        self.sheet = replace(self.sheet, spells={**self.sheet.spells, ps.EXORCISM: self.spell})
        self.policy = ps.Priority([ps.EXORCISM])
        self.enc = ps.Encounter(mobs=mobs(creature_type="Undead"), max_seconds=1)

    def test_tooltip_already_includes_spell_power(self):
        rule = dict(mana_cost=212, gcd=1.5, cooldown=15, cast_time=0,
                    tooltip="Causes 314 to 349 Holy damage to an Undead or Demon target.")
        ch = SimpleNamespace(spells={ps.EXORCISM: rule}, char=dict(LEVEL=49),
                             snap=dict(header=dict(level=49), stats=dict(GetSpellBonusDamage=[0, 67])))
        spell = check.spell_for(ch)
        for base, expected in zip(spell.holy_range, (349, 384)):
            self.assertAlmostEqual(base + ps.EXORCISM_COEFFICIENT * 147, expected, delta=1)
        for key in rule:
            ch.spells[ps.EXORCISM] = {k: v for k, v in rule.items() if k != key}
            with self.assertRaises(ValueError):
                check.spell_for(ch)
        ch.spells[ps.EXORCISM] = rule
        ch.char["LEVEL"] = 50
        with self.assertRaises(ValueError):
            check.spell_for(ch)

    def test_eligibility_depends_on_focus_not_other_enemies(self):
        for kind in ("Beast", "Humanoid", None, "<secret>"):
            enemies = mobs(creature_type=kind, leave=.5) + mobs(creature_type="Demon")
            r = one(self.sheet, replace(self.enc, mobs=enemies), policy=self.policy)
            self.assertEqual(r.casts, [(.5, ps.EXORCISM)])
            self.assertEqual(r.damage_by_source["exorcism"], 330)
        unknown = one(self.sheet, replace(self.enc, mobs=mobs()), policy=self.policy)
        self.assertEqual(unknown.paid, 0)

    def test_miss_costs_mana_and_critical_damage_uses_holy_threat(self):
        miss = replace(self.sheet, table=ps.fixed_table(dict(self.sheet.values, JUDGE_MISS=100)))
        r = one(miss, self.enc, policy=self.policy)
        self.assertEqual(r.paid, 212)
        self.assertEqual(r.damage_by_source["exorcism"], 0)
        crit = replace(self.sheet, char=dict(self.sheet.char, HOLY_CRIT=100))
        r = one(crit, self.enc, policy=self.policy)
        self.assertEqual(r.damage_by_source["exorcism"], 495)
        self.assertAlmostEqual(r.threat_by_source["exorcism"], 495 * ps.threat_multipliers(crit, True)["judgement"])

    def test_cooldown_and_global_cooldown(self):
        enc = replace(self.enc, max_seconds=15.1)
        r = one(self.sheet, enc, policy=ps.Priority([ps.EXORCISM, ps.STRIKE]))
        self.assertEqual([t for t, n in r.casts if n == ps.EXORCISM], [0, 15])
        self.assertEqual(r.casts[1], (1.5 * ps.gcd_scale(self.sheet.char), ps.STRIKE))

    def test_reserve_applies_to_optional_cast_and_preserves_baseline(self):
        case = (setup(), self.enc, ps.Start(220))
        for reserve, casts in ((True, [0, 0, 0]), (False, [0, 1, 0])):
            rows = check.compare([case], [ps.STRIKE], reserve, self.spell, 2, 0)
            self.assertEqual([r["casts"] for r in rows], casts)
        self.assertNotIn(ps.EXORCISM, case[0].spells)

    def test_enemy_can_die_earlier_and_partial_damage_is_never_ranked(self):
        enc = ps.Encounter(mobs=mobs(leave=None, hp=250), max_seconds=60, heal_per_second=0)
        # An opening cast at zero can end the fight. Delay it so all rates have elapsed time.
        case = (self.sheet, enc, ps.Start(1000, gcd_left=.2))
        rows = check.compare([case], [], False, self.spell, 2, 0, weights=[.2])
        self.assertLess(rows[1]["seconds"], rows[0]["seconds"])
        self.assertAlmostEqual(rows[1]["seconds"], .2)
        short = replace(enc, max_seconds=.1)
        with self.assertRaisesRegex(ValueError, "Unfinished encounter"):
            check.compare([(self.sheet, short, case[2])], [], False, self.spell, 1, 0, weights=[.2])
