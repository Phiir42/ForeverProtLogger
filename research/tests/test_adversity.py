"""Pulls with something going wrong (research/adversity.py): without trouble they are the ordinary ones, and trouble
changes what it names and nothing else."""
from dataclasses import replace
import math
import unittest

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import pull_replay as replay
from research import adversity as ad
from test_aura_comparison import KEY, cases

QUIET = ad.BY_KEY["ordinary"]


def pull(count=3, damage=1.):
    out = []
    for w, (sheet, enc, start) in cases(count):
        enemies = tuple(replace(m, swing=m.swing * damage, swing_times=tuple(1. + j + .3 * i for j in range(40)))
                        for i, m in enumerate(enc.mobs))
        spells = {**sheet.spells, ps.BULWARK: ps.Spell(cost=0, cooldown=240., gcd=0.)}
        out.append((w, (replace(sheet, spells=spells, values={**sheet.values, "POTION_HEAL": 800.}),
                        replace(enc, mobs=enemies), start)))
    return out


def played(case, trouble=QUIET, rules=(), seed=3, opening=()):
    sheet, enc, start = ad.troubled([(1., case)], trouble)[0][1]
    player = ad.Player(replay.policy_for(*KEY, sheet.spells), rules, trouble.reaction, opening)
    sim = ad.TroubledPull(sheet, enc, start, player, seed, trouble, 20.)
    return sim, sim.run()


class Trouble(unittest.TestCase):
    def test_a_pull_without_trouble_is_the_simulators_own(self):
        for _, (sheet, enc, start) in pull():
            plain = ps.Pull(sheet, enc, start, replay.policy_for(*KEY, sheet.spells), (), 3).run()
            _, r = played((sheet, enc, start))
            self.assertEqual((r.threat, r.health_min, r.taken, r.casts), (plain.threat, plain.health_min, plain.taken,
                                                                          plain.casts))

    def test_an_absent_healer_starts_nothing_and_returns(self):
        case = pull(damage=3.)[2][1]
        away = ad.Trouble("x", "x", healer_out=((.2, .2), 6.))
        sim, _ = played(case, away)
        self.assertEqual(sim.healer.away, (4., 10.))
        gone, r = played(case, replace(away, healer_out=((0., 0.), ad.FOREVER)))
        self.assertEqual(gone.healer.mana, 0)
        self.assertEqual(r.healing["healer"], 0)

    def test_the_needed_healer_leaves_when_you_fall_under_the_line(self):
        sim, _ = played(pull(damage=3.)[2][1], ad.Trouble("x", "x", healer_out=("needed", 5.)))
        self.assertLess(sim.healer.away[0], math.inf)
        self.assertAlmostEqual(sim.healer.away[1] - sim.healer.away[0], 5.)

    def test_you_cast_nothing_while_silenced(self):
        _, r = played(pull()[2][1], ad.Trouble("x", "x", you_out=((.1, .1), 6.)))
        self.assertFalse([t for t, _ in r.casts if 2 <= t < 8 - 1e-6])
        self.assertTrue([t for t, _ in r.casts if t >= 8 - 1e-6])

    def test_added_enemies_arrive_later_and_hit_as_hard(self):
        enc = pull()[2][1][1]
        more = ad.with_adds(enc, .5, 0)
        self.assertEqual(more.mobs[:3], enc.mobs)
        self.assertEqual(len(more.mobs), 5)
        for m in more.mobs[3:]:
            self.assertGreater(m.arrive, 0)
            self.assertGreater(m.party.end, max(x.party.end for x in enc.mobs))
            self.assertAlmostEqual(m.swing, enc.mobs[0].swing, delta=.03 * m.swing)
            self.assertTrue(all(m.arrive <= t <= m.party.end + 1e-6 for t in m.swing_times))


class Cues(unittest.TestCase):
    def test_a_cue_waits_for_its_share_and_your_reaction(self):
        case = pull(damage=3.)[2][1]
        _, r = played(case, rules=((ps.BULWARK, .7, ()),))
        self.assertIn(ps.BULWARK, [n for _, n in r.casts])
        _, at_once = played(case, opening=((ps.BULWARK, 1),), rules=((ps.BULWARK, .7, ()),))
        when = {n: t for t, n in reversed(at_once.casts)}
        self.assertLess(when[ps.BULWARK], {n: t for t, n in reversed(r.casts)}[ps.BULWARK])

    def test_one_potion_a_pull(self):
        _, r = played(pull(damage=3.)[2][1], rules=((ad.POTION, .9, ()),))
        self.assertEqual([n for _, n in r.casts].count(ad.POTION), 1)
        self.assertEqual(r.healing["self"], 800.)

    def test_the_installed_cues_are_the_addons(self):
        from pipeline import carried_runs
        self.assertEqual(tuple(r for r in ad.CUES if r[0] != ad.POTION), carried_runs.LADDER)


if __name__ == "__main__":
    unittest.main()
