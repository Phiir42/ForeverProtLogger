"""Tests of the defensive cooldowns and self-heals in model/pull_sim.py and their setup in
pipeline/pull_sim_report.py: immunities and Forbearance, Lay on Hands' heal and mana, heal casts with pushback, the
Emergency policy's threshold and reaction time, and the tooltip parsing."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import pull_replay as report
from test_pull_sim import SPELLS, mobs, one, setup

DEFENSIVE = dict(SPELLS, **{
    ps.BULWARK: ps.Spell(cost=99, cooldown=240.0, gcd=0.0),
    ps.LAY_ON_HANDS: ps.Spell(cost=0, cooldown=1200.0, lay_on_hands=True, mana_to_target=250.0),
    ps.HOLY_LIGHT: ps.Spell(cost=465, cast_time=2.2, heal=(973.0, 1072.0)),
    ps.FLASH: ps.Spell(cost=90, cast_time=1.3, heal=(217.0, 236.0)),
    ps.DIVINE_PROTECTION: ps.Spell(cost=32, cooldown=300.0),
    ps.DIVINE_SHIELD: ps.Spell(cost=68, cooldown=300.0),
    ps.PROTECTION: ps.Spell(cost=70, cooldown=300.0),
})


def sheet(**char):
    return replace(setup(char=dict(dict(HP=4000, MANA=2000), **char)), spells=DEFENSIVE)


class Scripted(ps.Priority):
    """Casts (second, name) pairs at their times, nothing else."""

    def __init__(self, plan):
        super().__init__(())
        self.plan, self.done = list(plan), set()

    def __call__(self, sim):
        for k, (when, name) in enumerate(self.plan):
            if k not in self.done and sim.now + 1e-9 >= when and sim.cast(name):
                self.done.add(k)
            elif k not in self.done:
                sim.wake_at(when)


class Immunity(unittest.TestCase):
    def enc(self, **kw):
        times = tuple(float(t) for t in range(1, 20))
        return ps.Encounter(mobs=mobs(swing_times=times, swing_outcomes=("hit",) * len(times), leave=20.0),
                            max_seconds=20.0, heal_per_second=0.0, **kw)

    def test_divine_shield_stops_swings_for_ten_seconds_and_halves_your_damage(self):
        base = one(sheet(), self.enc(), policy=Scripted(()))
        shield = one(sheet(), self.enc(), policy=Scripted([(0.5, ps.DIVINE_SHIELD)]))
        self.assertEqual(shield.counts["immune"], 10)          # swings at 1 to 10 s
        self.assertLess(shield.taken["melee"], base.taken["melee"] / 2)
        self.assertLess(shield.damage_by_source["white"], base.damage_by_source["white"])
        self.assertGreater(shield.counts["swings_out"], 0)       # white swings go on

    def test_divine_protection_stops_your_attacks(self):
        r = one(sheet(), self.enc(), policy=Scripted([(0.5, ps.DIVINE_PROTECTION)]))
        self.assertEqual(r.counts["immune"], 8)
        base = one(sheet(), self.enc(), policy=Scripted(()))
        self.assertLessEqual(r.counts["swings_out"], base.counts["swings_out"] - 3)

    def test_protection_lets_spell_damage_through(self):
        enc = self.enc(other_hits=((3.0, 100.0),))
        start = ps.Start(mana=2000, seal=None)        # no Light's Fury to absorb the hit
        bop = one(sheet(), enc, start, policy=Scripted([(0.5, ps.PROTECTION)]))
        dp = one(sheet(), enc, start, policy=Scripted([(0.5, ps.DIVINE_PROTECTION)]))
        self.assertEqual(bop.taken["other"], 100.0)
        self.assertEqual(dp.taken["other"], 0.0)

    def test_forbearance_blocks_the_others(self):
        r = one(sheet(), self.enc(), policy=Scripted([(0.5, ps.BULWARK), (2.0, ps.DIVINE_SHIELD)]))
        self.assertEqual([n for _, n in r.casts if n in (ps.BULWARK, ps.DIVINE_SHIELD)], [ps.BULWARK])
        self.assertEqual(r.counts["immune"], 0)


class Heals(unittest.TestCase):
    def test_lay_on_hands_heals_maximum_health_and_leaves_its_own_mana(self):
        enc = ps.Encounter(mobs=mobs(swing=0.0, leave=10.0), max_seconds=10.0, heal_per_second=0.0)
        r = one(sheet(), enc, ps.Start(mana=1500, health=500), policy=Scripted([(1.0, ps.LAY_ON_HANDS)]))
        self.assertEqual(r.healing[ps.LAY_ON_HANDS], 4000)
        self.assertEqual(r.healing[ps.LAY_ON_HANDS + "_over"], 500)
        self.assertEqual(r.mana_min, 0.0)
        self.assertGreaterEqual(r.mana_end, 250)
        self.assertGreater(r.threat_by_source["heal"], 0)

    def test_holy_light_heals_at_the_end_of_its_cast_and_hits_push_it_back(self):
        quiet = ps.Encounter(mobs=mobs(swing=0.0, leave=10.0), max_seconds=10.0, heal_per_second=0.0)
        r = one(sheet(), quiet, ps.Start(mana=2000, health=1000), policy=Scripted([(1.0, ps.HOLY_LIGHT)]))
        self.assertTrue(973 <= r.healing[ps.HOLY_LIGHT] <= 1072)
        self.assertEqual(r.paid, 465)
        times = (1.5, 3.0)
        hit = ps.Encounter(mobs=mobs(swing=100.0, swing_times=times, swing_outcomes=("hit", "hit"), leave=10.0),
                           max_seconds=10.0, heal_per_second=0.0)
        pushed = one(sheet(), hit, ps.Start(mana=2000, health=1000, seal=None),
                     policy=Scripted([(1.0, ps.HOLY_LIGHT)]))
        self.assertGreater(pushed.counts["pushback"], 1.0)      # both hits set it back
        self.assertGreater(pushed.casts[0][0], 0)


class EmergencyPolicy(unittest.TestCase):
    def enc(self):
        times = tuple(0.5 + 0.5 * k for k in range(40))
        return ps.Encounter(mobs=mobs(swing=400.0, swing_times=times, swing_outcomes=("hit",) * 40, leave=20.0),
                            max_seconds=20.0, heal_per_second=0.0)

    def test_fires_after_the_reaction_time_under_the_share(self):
        base = ps.Priority(())
        r = one(sheet(), self.enc(), policy=ps.Emergency(base, ((ps.LAY_ON_HANDS, 0.3),)))
        when = next(t for t, n in r.casts if n == ps.LAY_ON_HANDS)
        none = one(sheet(), self.enc(), policy=base)
        self.assertIsNotNone(none.died_at)
        self.assertGreater(r.died_at or 99, none.died_at)
        self.assertGreater(when, 0.5)

    def test_tooltips_give_the_spells(self):
        book = {
            ps.HOLY_LIGHT: dict(mana_cost=465, cast_time=2.2, cooldown=0.0,
                                tooltip="Holy Light 465 Mana 2.2 sec cast Heals a friendly target for 973 to 1,072."),
            ps.LAY_ON_HANDS: dict(mana_cost=0, cooldown=1200.0, tooltip="Heals a friendly target for an amount "
                                  "equal to the Paladin's maximum health and restores 250 of their mana."),
            ps.DIVINE_SHIELD: dict(mana_cost=68, cooldown=300.0, tooltip="Protects the paladin"),
            ps.FLASH: dict(mana_cost=90, cooldown=0.0, tooltip="no amounts"),
        }
        out = report.defensive_spells(book)
        self.assertEqual(out[ps.HOLY_LIGHT].heal, (973.0, 1072.0))
        self.assertEqual(out[ps.LAY_ON_HANDS].mana_to_target, 250.0)
        self.assertTrue(out[ps.LAY_ON_HANDS].lay_on_hands)
        self.assertEqual(out[ps.DIVINE_SHIELD].cost, 68)
        self.assertNotIn(ps.FLASH, out)


if __name__ == "__main__":
    unittest.main()
