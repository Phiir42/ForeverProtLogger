"""Boss spell profiles: amounts, cast timing, the timeline a projected boss pull gets, and the catalog builder."""
import random
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
import boss_spell_build as build
import boss_spells as bs
import upcoming_dungeons as up

DATA = dict(
    scale=dict(levels=[40, 50], ratio=[2.0, 3.0], spells=[5, 5]),
    mitigation=dict(magic=dict(factor=0.9, avoid=0.0, hits=10), physical=dict(factor=0.5, avoid=0.0, hits=10),
                    periodic=dict(factor=1.0, avoid=0.0, hits=10)),
    rate=0.5,
    bosses={"900": dict(name="Chief", level=50, dungeon="Near Dungeon", source="test", spells=[
        dict(id=1, name="Bolt", school=4, event="timer", first=[0.0, 0.0], repeat=[4.0, 4.0], chance=1.0, tank=1.0,
             parts=[dict(kind="spell", base=100.0, level=40, cap=0, per_level=0.0, scaled=True)]),
        dict(id=2, name="Strike", school=1, event="timer", first=[5.0, 5.0], repeat=[10.0, 10.0], chance=1.0,
             tank=1.0, parts=[dict(kind="weapon", base=50.0, level=40, cap=0, per_level=0.0)]),
        dict(id=3, name="Enrage Burst", school=4, event="hp", hp=50, first=[0.0, 0.0], repeat=None, chance=1.0,
             tank=1.0, parts=[dict(kind="spell", base=10.0, level=1, cap=0, per_level=0.0,
                                               scaled=False)]),
    ])},
)


class AmountTest(unittest.TestCase):
    def test_scale_is_linear_between_levels_and_held_at_the_ends(self):
        self.assertEqual(bs.scale(30, DATA), 2.0)
        self.assertAlmostEqual(bs.scale(45, DATA), 2.5)
        self.assertEqual(bs.scale(60, DATA), 3.0)

    def test_parts(self):
        spell = DATA["bosses"]["900"]["spells"]
        self.assertAlmostEqual(bs.part_amount(spell[0]["parts"][0], 45, 300, DATA), 250.0)
        self.assertAlmostEqual(bs.part_amount(spell[1]["parts"][0], 45, 300, DATA), 350.0)
        self.assertAlmostEqual(bs.part_amount(dict(kind="percent", base=150.0), 45, 300, DATA), 450.0)

    def test_measured_amount_moves_with_the_scale(self):
        spell = dict(DATA["bosses"]["900"]["spells"][0], measured=dict(amount=200.0, level=40))
        self.assertAlmostEqual(bs.hit_amount(spell, spell["parts"][0], 50, 0, DATA), 300.0)


class TimingTest(unittest.TestCase):
    def test_health_threshold_fires_once_at_its_share_of_the_pull(self):
        spell = DATA["bosses"]["900"]["spells"][2]
        self.assertEqual(bs.casts(spell, 40.0, random.Random(1), DATA), [20.0])

    def test_cast_rate_comes_from_the_spell_then_the_bosses(self):
        bolt = DATA["bosses"]["900"]["spells"][0]
        self.assertEqual(bs.cast_rate(bolt, DATA), 0.5)
        self.assertEqual(bs.cast_rate(dict(bolt, rate=0.8), DATA), 0.8)
        self.assertEqual(bs.cast_rate(DATA["bosses"]["900"]["spells"][2], DATA), 1.0)

    def test_timeline_matches_expected_damage(self):
        seconds, total, runs = 40.0, 0.0, 400
        for seed in range(runs):
            magic, other = bs.timeline(900, 45, seconds, 300, random.Random(seed), DATA)
            self.assertEqual(magic, sorted(magic))
            self.assertTrue(all(t < seconds for t, _ in magic + other))
            total += sum(a for _, a in magic + other)
        expected = bs.expected_dps(900, 45, 300, seconds, DATA) * seconds
        self.assertAlmostEqual(total / runs / expected, 1.0, delta=0.08)

    def test_spells_with_a_cast_time_do_not_overlap(self):
        bolt = dict(DATA["bosses"]["900"]["spells"][0], cast=True, repeat=[1.0, 1.0], rate=1.0)
        data = dict(DATA, bosses={"901": dict(DATA["bosses"]["900"], spells=[bolt, dict(bolt, id=4)])})
        magic, _ = bs.timeline(901, 45, 12.0, 300, random.Random(1), data)
        times = [t for t, _ in magic]
        self.assertEqual(times, [0.0, 3.0, 6.0, 9.0])

    def test_unknown_boss_has_no_timeline(self):
        self.assertIsNone(bs.timeline(1, 45, 30.0, 300, random.Random(1), DATA))


class ProjectionTest(unittest.TestCase):
    def test_projected_boss_casts_its_own_spells_from_its_first_second(self):
        enemy = dict(id=5, name="Old Boss", first=3.0, life=30.0, magic=[(4.0, 999)], other=[])
        with mock.patch.object(bs, "load", return_value=DATA):
            magic, other = up.boss_timeline(enemy, 900, 45, 300)
        self.assertTrue(magic and other)
        self.assertNotIn((4.0, 999), magic)
        self.assertTrue(all(3.0 <= t < 33.0 for t, _ in magic + other))
        self.assertEqual(min(t for t, _ in magic), 3.0)

    def test_boss_without_profile_keeps_the_template(self):
        with mock.patch.object(bs, "load", return_value=DATA):
            self.assertIsNone(up.boss_timeline(dict(first=0.0, life=30.0), 1, 45, 300))


SPELL_ROW = {f"{k}{n}": "0" for n in (1, 2, 3) for k in (
    "Effect", "EffectBasePoints", "EffectDieSides", "EffectApplyAuraName", "EffectAmplitude",
    "EffectImplicitTargetA", "EffectImplicitTargetB", "EffectTriggerSpell")}
SPELL_ROW.update({f"EffectRealPointsPerLevel{n}": "0" for n in (1, 2, 3)})


def spell_row(**fields):
    row = dict(SPELL_ROW, SpellName="Test", School="4", SpellLevel="30", MaxLevel="0", ProcChance="0", DmgClass="1",
               CastingTimeIndex="5")
    row.update(fields)
    return row


class BuilderTest(unittest.TestCase):
    def test_parts_reads_damage_and_follows_triggers(self):
        spells = {1: spell_row(Effect1="2", EffectBasePoints1="99", EffectDieSides1="21"),
                  2: spell_row(Effect1="6", EffectApplyAuraName1="23", EffectAmplitude1="2000", EffectTriggerSpell1="1",
                               EffectImplicitTargetA1="22")}
        found, area = build.parts(spells, 1)
        self.assertEqual([(p["kind"], p["base"], p["scaled"]) for p in found], [("spell", 110.0, True)])
        found, area = build.parts(spells, 2)
        self.assertTrue(area)
        self.assertEqual((found[0]["hits"], found[0]["tick"]), (bs.DEFAULT_TICKS, 2.0))

    def test_ranged_attack_is_one_cast_at_the_start(self):
        spells = {7: spell_row(Effect1="2", EffectBasePoints1="9", DmgClass=str(build.RANGED))}
        spell = build.entry(spells, 7, (0.0, 5.0), (3.0, 4.0), 1.0)
        self.assertEqual((spell["first"], spell["repeat"]), ([0.0, 0.0], None))

    def test_logged_casts_set_the_spell_rate(self):
        spell = dict(DATA["bosses"]["900"]["spells"][0], parts=[dict(kind="spell", base=1.0)])
        rec = dict(success=5, start=6, first=[0.0], gaps=[4.0, 4.0, 4.0, 4.0], hits=5, miss={}, periodic=0,
                   hit_list=[(0, 100)] * 5)
        build.measured(spell, rec, 45, 38.0)
        self.assertAlmostEqual(spell["rate"], 0.5)
        self.assertEqual(spell["measured"]["amount"], 100)

    def test_scale_fit_leaves_out_bosses_and_mismatched_parts(self):
        part = dict(kind="spell", base=100.0, level=30, cap=0, per_level=0.0, scaled=True)
        obs = [dict(npc=str(k), sid=k, level=41, part=part, amount=200.0 + k, hits=3, boss=False) for k in range(5)]
        obs += [dict(npc="b", sid=9, level=41, part=part, amount=900.0, hits=3, boss=True),
                dict(npc="c", sid=10, level=41, part=part, amount=50.0, hits=3, boss=False)]
        fit = build.fit_scale(obs)
        self.assertEqual(fit["levels"], [40])
        self.assertAlmostEqual(fit["ratio"][0], 2.02)


if __name__ == "__main__":
    unittest.main()
