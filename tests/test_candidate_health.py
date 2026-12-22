"""A candidate's maximum health leaves the group healer's heals at the amounts they have on the worn gear, in every
comparison that changes health: gear stats, talents, whole-run builds, held-out stat errors, the Wisdom gear table and
the replay's health override."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import gear_trials, holdout_trials, live_encounters, seal_planner, talent_builds
from pipeline import healer_observations
from pipeline.talent_effects import TalentEffects
from test_pull_sim import mobs, setup
from test_whole_runs import run_pull

WORN = 3000
QUIET = dict(RET=0, SPIKE_DMG=0.0)
HEALS = ("healer", "healer_over", "hot", "hot_over")


def sheet(hp=WORN):
    return setup(char=dict(HP=hp, SPEED=2.0), values=QUIET)


def encounter(seconds=40.0):
    return ps.Encounter(mobs=mobs(4, swing=300.0, speed=1.5, leave=seconds), max_seconds=seconds)


def heal_sizes(char, enc, runs=6):
    """The distinct healing amounts the healer sends, overheal included, over some runs."""
    seen = set()
    original = ps.Pull._healed

    def healed(pull, kind, amount):
        if kind in ("heal", "tick"):
            seen.add(round(amount, 6))
        return original(pull, kind, amount)
    with patch.object(ps.Pull, "_healed", healed):
        ps.simulate(char, enc, ps.Start(mana=0, seal=None), runs=runs, seed=3)
    return seen


class Cases(unittest.TestCase):
    def case(self, char=None):
        return live_encounters.healed((char or sheet(), encounter(), ps.Start(mana=0, seal=None)))

    def test_a_stamina_step_leaves_the_heal_amounts(self):
        char, enc, _ = self.case()
        fixed = replace(enc, healer=replace(enc.healer, size=(0.3,)))
        more = gear_trials.changed(char, {"HP": 15}, 10)
        self.assertEqual(more.char["HP"], WORN + 150)
        self.assertEqual(heal_sizes(more, fixed), heal_sizes(char, fixed))

    def test_the_worn_sheet_plays_as_it_did_without_a_reference(self):
        # The control: at the worn health the reference changes no field of any run.
        char, enc, start = self.case()
        plain = replace(enc, healer=replace(enc.healer, reference_hp=None))
        for seed in range(5):
            self.assertEqual(ps.simulate(char, enc, start, runs=4, seed=seed),
                             ps.simulate(char, plain, start, runs=4, seed=seed))

    def test_a_step_that_keeps_health_plays_as_it_did_without_a_reference(self):
        char, enc, start = self.case()
        armor = gear_trials.changed(char, {"ARMOR": 1.0}, 500)
        plain = replace(enc, healer=replace(enc.healer, reference_hp=None))
        self.assertEqual(ps.simulate(armor, enc, start, runs=4), ps.simulate(armor, plain, start, runs=4))

    def test_touch_of_the_grave_still_grows_with_the_candidates_health(self):
        enc = self.case()[1]
        worn, more = (ps.Pull(sheet(hp), enc, ps.Start(mana=0, seal=None)) for hp in (WORN, 2 * WORN))
        self.assertEqual(more.grave_heal(0), 2 * worn.grave_heal(0))
        self.assertEqual(more.healer.heal_hp, worn.healer.heal_hp)

    def test_a_case_on_a_changed_sheet_takes_the_worn_health(self):
        case = live_encounters.healed((sheet(3600), encounter(), ps.Start(mana=0, seal=None)), WORN)
        self.assertEqual(case[1].healer.reference_hp, WORN)


class Callers(unittest.TestCase):
    def test_a_talent_build_with_more_health_keeps_the_heals(self):
        ctx = SimpleNamespace(saved={}, per={}, nodes={}, base=None)
        for healer in (healer_observations.GROUP_HEALER,
                       replace(healer_observations.GROUP_HEALER, reference_hp=WORN)):
            enc = replace(encounter(), healer=healer)
            char, out = TalentEffects(ctx).build_case(sheet(), enc, {}, stamina=300)
            self.assertEqual((char.char["HP"], out.healer.reference_hp), (WORN + 300, WORN))
        self.assertIsNone(TalentEffects(ctx).build_case(sheet(), encounter(), {}, stamina=300)[1].healer)

    def test_a_whole_run_build_keeps_the_heals_of_the_recorded_pull(self):
        ctx = SimpleNamespace(saved={}, per={}, nodes={}, base=None)
        pull = run_pull(0.0)
        pull = replace(pull, encounter=replace(pull.encounter, healer=healer_observations.GROUP_HEALER))
        out, = talent_builds.with_build([pull], TalentEffects(ctx), {}, 300.0)
        self.assertEqual(out.setup.char["HP"], pull.setup.char["HP"] + 300)
        self.assertEqual(out.encounter.healer.reference_hp, pull.setup.char["HP"])

    def test_the_held_out_stamina_step_keeps_the_heals(self):
        seen = []
        original = ps.simulate

        def simulate(char, enc, *args, **kw):
            seen.append((char.char["HP"], enc.healer.reference_hp))
            return original(char, enc, *args, **kw)
        unit = dict(level=50, armor=None, name="Guard", first=0, focus=0, raw=100, hp=500, unit=0,
                    swing_times=[1], other=[], health_events=[(2, False, 500, 0)])
        fight = dict(MOB_LVL=50, MOB_SPEED=2, MOB_RAW_HIT=100)
        order = ([ps.SHIELD], False)
        orders = {"1 attacker": dict(threat=order, sustain=order, survival=order)}
        shape = dict(mobs=1, seconds=2, start=1, roster=[unit])
        char = setup()
        hp = char.char["HP"]
        with patch.dict(holdout_trials._JOB), patch.object(holdout_trials.ps, "simulate", simulate):
            row, = holdout_trials.play(char, orders, healer_observations.GROUP_HEALER, 1,
                                       {"1 attacker": (fight, [shape])}, {"Stamina": ({"HP": 15}, 10)})
        self.assertNotIn("error", row)
        self.assertEqual({h for h, _ in seen}, {hp, hp + 150})
        self.assertEqual({r for _, r in seen}, {hp})

    def test_the_wisdom_gear_table_sizes_heals_for_the_worn_sheet(self):
        seen = []

        def simulate(char, enc, *args, **kw):
            seen.append(enc.healer.reference_hp)
            raise StopIteration
        with patch.object(seal_planner.replay, "described_pull",
                          lambda char, *a: (char, encounter(), ps.Start(mana=0, seal=None))), \
                patch.object(seal_planner.ps, "simulate", simulate):
            for args in ({}, {"worn_hp": WORN}):
                with self.assertRaises(StopIteration):
                    seal_planner.comparison(sheet(3600), {}, 60, 50, **args)
        self.assertEqual(seen, [3600, WORN])

    def test_a_health_override_keeps_the_recorded_heals(self):
        enc = replace(encounter(), healer=healer_observations.GROUP_HEALER)
        row = dict(native=dict(health=dict(max=2800, start=1400), mana={}), trace=dict(player_max_hp=2800),
                   setup=sheet(), encounter=enc)
        size = healer_observations.recorded_size
        self.assertEqual(size(row, dict(HP=4000)).healer.reference_hp, 2800)
        self.assertEqual(size(dict(row, native={}), dict(HP=4000)).healer.reference_hp, WORN)
        self.assertIs(size(row), enc)


if __name__ == "__main__":
    unittest.main()
