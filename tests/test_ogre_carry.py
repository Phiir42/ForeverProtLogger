"""Ogre Dominance stacks carried into the next pull, and the Krol'dok five-piece trial that starts from them."""
from dataclasses import replace
import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import gear_trials
from pipeline import healer_observations
from pipeline import history_store as history
from pipeline import rotation_cumulative as rc
from test_pull_sim import mobs, one, setup


class Openings(unittest.TestCase):
    def test_the_chain_counts_one_stack_per_cooldown_and_carries_it_into_the_next_pull(self):
        # Contacts at 101, 102, 104 and 107 s: the 3 s cooldown leaves gains at 101, 104 and 107.
        out = history.ogre_openings([100., 120., 200.], [[101., 102., 104., 107.], [], []])
        self.assertEqual(out, [(0, 0.0), (3, 13.0), (0, 0.0)])

    def test_stacks_lapse_thirty_seconds_after_the_last_gain(self):
        self.assertEqual(history.ogre_openings([0., 31.], [[1.], []]), [(0, 0.0), (0, 0.0)])
        self.assertEqual(history.ogre_openings([0., 30.9], [[1.], []]), [(0, 0.0), (1, 29.9)])

    def test_a_tail_that_overlaps_the_next_pull_counts_each_contact_once(self):
        # The first pull's damage tail holds the second pull's contact at 21 s; that contact is after its start.
        out = history.ogre_openings([0., 20., 40.], [[1., 21.], [21.], []])
        self.assertEqual(out, [(0, 0.0), (1, 19.0), (2, 19.0)])

    def test_the_cap_holds_at_twenty(self):
        out = history.ogre_openings([0., 100.], [[1. + 3 * k for k in range(30)], []])
        self.assertEqual(out[1][0], 20)

    def test_contacts_are_landed_or_fully_prevented_melee_and_marked_physical_spells(self):
        self.assertTrue(history.ogre_contact(dict(event="SWING_DAMAGE")))
        self.assertTrue(history.ogre_contact(dict(event="SWING_MISSED", miss_type="BLOCK")))
        self.assertTrue(history.ogre_contact(dict(event="SWING_MISSED", miss_type="ABSORB")))
        self.assertFalse(history.ogre_contact(dict(event="SWING_MISSED", miss_type="DODGE")))
        self.assertFalse(history.ogre_contact(dict(event="SPELL_DAMAGE")))
        self.assertTrue(history.ogre_contact(dict(event="SPELL_DAMAGE", ogre_contact=True)))


class Shapes(unittest.TestCase):
    def row(self, **extra):
        return dict(profile="2–4", seconds=30.0, mana=None, enemies=[], **extra)

    def test_a_shape_keeps_its_pulls_opening_stacks(self):
        self.assertEqual(rc.pull_shape(self.row(ogre_open=[7, 4.5]), 1.0)["ogre"], (7, 4.5))

    def test_no_opening_stacks_leave_the_shape_unchanged(self):
        self.assertNotIn("ogre", rc.pull_shape(self.row(ogre_open=[0, 0.0]), 1.0))
        self.assertEqual(rc.pull_shape(self.row(ogre_open=[0, 0.0]), 1.0), rc.pull_shape(self.row(), 1.0))


class PricedTrial(unittest.TestCase):
    def run_pull(self, ogre, damage_at, *, health=None, amount=1100):
        enc = ps.Encounter(mobs=mobs(swing=0, leave=40, swing_times=()), max_seconds=40, heal_per_second=0,
                           other_hits=((damage_at, amount),))
        return one(setup(char=dict(HP=1000), ogre=ogre), enc, ps.Start(mana=0, seal=None, health=health))

    def test_opening_stacks_raise_maximum_health_until_they_lapse(self):
        # 10 carried stacks of 15 health: 1,150 at full health survives 1,100 at 2 s.
        carried = ps.Ogre(3, stacks=10, age=5, health=15)
        self.assertIsNone(self.run_pull(carried, 2).died_at)
        self.assertEqual(self.run_pull(ps.Ogre(3, health=15), 2).died_at, 2)
        # Gained 5 s before the pull, they lapse at 25 s.
        self.assertEqual(self.run_pull(carried, 26).died_at, 26)

    def test_opening_stacks_keep_the_starting_health_fraction(self):
        # 500 of 1,000 is 575 of 1,150; 100 damage at 2 s leaves 475.
        r = self.run_pull(ps.Ogre(3, stacks=10, age=5, health=15), 2, health=500, amount=100)
        self.assertAlmostEqual(r.health_min, 475)

    def test_the_healers_heal_size_stays_at_the_sheet_health(self):
        # Heal size grows with maximum health only weakly (Healer.reference_hp), so carried stacks change the healer's
        # thresholds, not its heal size: stacks that lapse at once leave the pull as it was without them.
        enc = ps.Encounter(mobs=mobs(3, leave=60), max_seconds=60, healer=healer_observations.GROUP_HEALER)
        sheet = setup(char=dict(HP=1000))
        plain = one(replace(sheet, ogre=ps.Ogre(3, health=15)), enc)
        lapsing = one(replace(sheet, ogre=ps.Ogre(3, stacks=20, age=29.999, health=15)), enc)
        self.assertEqual(lapsing.healing["healer"], plain.healing["healer"])
        self.assertAlmostEqual(lapsing.lowest_share, plain.lowest_share)

    def test_replays_with_recorded_stacks_keep_their_recorded_maximum(self):
        r = self.run_pull(ps.Ogre(3, stacks=10, age=5), 2)
        self.assertEqual(r.died_at, 2)

    def test_carried_stacks_lapse_at_their_exact_expiry(self):
        # Gained 29.9 s before the pull, the stacks expire at 0.1 s: a contact then starts again at one stack.
        state = ps.OgreState(ps.Ogre(3, stacks=20, age=29.9, health=15))
        state.contact(0.1)
        self.assertEqual((state.stacks, state.gains), (1, 1))

    def test_stacks_older_than_the_duration_add_nothing(self):
        self.assertEqual(self.run_pull(ps.Ogre(3, stacks=10, age=30, health=15), 2).died_at, 2)

    def test_the_bonus_trial_starts_each_case_from_its_opening(self):
        sheet = setup()
        cases = [(1., (sheet, ps.Encounter(mobs=mobs()), ps.Start(mana=0)))] * 2
        seen = []

        def play(trials):
            seen.extend(case.ogre for _, (case, _, _) in trials)
            return dict(survival=1.0, value=1.0)
        gear_trials.ogre_dominance(cases, play, lambda row, step: (step, 0.), [(12, 4.0), None])
        self.assertEqual([(o.stacks, o.age) for o in seen], [(12, 4.0), (0, 0.0)])


if __name__ == "__main__":
    unittest.main()
