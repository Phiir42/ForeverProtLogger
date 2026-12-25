"""Shieldsworn spell mitigation and the split between recorded and simulated blocks."""
from dataclasses import replace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import rotation_observations as ro
from pipeline import pull_replay as report
from test_pull_sim import setup, mobs, ps, one


class SpellBlocks(unittest.TestCase):
    def test_dodged_strike_opens_six_seconds_without_spending_a_charge(self):
        s = setup(char=dict(BLOCK=100), shieldsworn=True)
        s = replace(s, table=ps.fixed_table(dict(s.values, MOB_DODGE=100.)))
        enc = ps.Encounter(mobs=mobs(swing_times=(), magic_hits=((.1, 250), (5.999, 250), (6., 250))),
                           max_seconds=7)
        start = ps.Start(mana=400, shield_left=10, shield_charges=2)
        result = one(s, enc, start, casts=[(0, ps.STRIKE, 0)])
        self.assertGreater(result.counts["out_dodge"], 0)
        self.assertEqual(result.counts["spell_attempts"], 2)
        self.assertEqual(result.counts["spell_blocks"], 2)
        self.assertEqual(result.counts["shield_blocks"], 2)
        self.assertEqual(result.counts["refunds"], 2)
        self.assertEqual(result.counts["strike_refunds"], 0)
        self.assertGreater(result.damage_by_source["holy_shield"], 0)
        self.assertEqual(result.damage_by_source.get("shield_spike", 0), 0)
        self.assertAlmostEqual(result.taken["other"] + result.taken["blocked"], 750)
        self.assertEqual(result.taken["melee"], 0)

    def test_carry_in_respects_talent_cooldown_and_absorb_order(self):
        s = setup(char=dict(BLOCK=100), shieldsworn=True)
        enc = ps.Encounter(mobs=mobs(swing_times=(), magic_hits=((.1, 5), (.5, 5), (1., 5))), max_seconds=2)
        start = ps.Start(mana=500, spell_block_left=1, lf_left=2, lf_pool=10, seal=None)
        active = one(s, enc, start)
        self.assertEqual(active.counts["spell_blocks"], 2)
        self.assertEqual(active.counts["refunds"], 1)
        self.assertEqual(active.taken["blocked"], 10)
        self.assertEqual(active.taken["absorbed"], 5)
        plain = one(replace(s, shieldsworn=False), enc, start)
        self.assertEqual(plain.counts["spell_blocks"], 0)
        self.assertEqual(plain.taken["absorbed"], 10)
        self.assertEqual(plain.taken["other"], 5)

    def test_no_damage_or_refund_after_caster_leaves(self):
        s = setup(char=dict(BLOCK=100), shieldsworn=True)
        enc = ps.Encounter(mobs=mobs(swing_times=(), leave=1, magic_hits=((1.1, 40),)),
                           max_seconds=2, replay_to_end=True)
        result = one(s, enc, ps.Start(mana=100, spell_block_left=5))
        self.assertEqual(result.taken["other"], 0)
        self.assertEqual(result.counts["spell_blocks"], 0)
        self.assertEqual(result.counts["refunds"], 0)

    def test_spell_stream_reconstructs_partial_and_full_blocks_without_doubling_absorbs(self):
        direct = dict(event="SPELL_DAMAGE", target="a", school=4, amount=50, t=1)
        missed = dict(direct, event="SPELL_MISSED", miss_type="BLOCK", amount=30, t=2)
        trace = dict(incoming_damage=[dict(direct, blocked=60), missed,
                                      dict(missed, miss_type="ABSORB", t=3),
                                      dict(direct, target="b"), dict(direct, event="SPELL_PERIODIC_DAMAGE", t=4),
                                      dict(direct, school=1, t=5), dict(missed, miss_type="RESIST", t=6)],
                     absorbs=[dict(t=t, amount=20, target="a", melee=False) for t in (1, 3)])
        rest, magic = ro.split_magic_hits(trace)
        self.assertEqual(rest, ((4, 50), (5, 50)))
        self.assertEqual(magic, {"a": [(1, 130), (2, 30), (3, 20)], "b": [(1, 50)]})
        enc = ps.Encounter(mobs=mobs(guid="a"), other_hits=ro.other_hits(trace), max_seconds=7)
        active = report.with_spell_blocks(enc, trace)
        self.assertEqual(active.other_hits, ((1, 50), (4, 50), (5, 50)))
        self.assertEqual(active.mobs[0].magic_hits, tuple(magic["a"]))

    def test_cumulative_roster_preserves_direct_spell_damage_and_melee_only_omits_it(self):
        from pipeline import enemy_lifetimes
        from pipeline import rotation_cumulative
        unit = dict(unit=1, level=52, armor=None, name="Caster", first=0, focus=0, raw=100, hp=500,
                    swing_times=[], other=[[1, 20]], magic=[[1.5, 90]], health_events=[(2, False, 500, 0)])
        old = dict(unit)
        del old["magic"]
        self.assertFalse(enemy_lifetimes.finite(mobs()[0], old, {}).magic_hits)
        scaled = rotation_cumulative.lifted(unit, 2)
        mob = enemy_lifetimes.finite(mobs()[0], scaled, {})
        self.assertEqual(mob.magic_hits[0][0], 1.5)
        self.assertAlmostEqual(mob.magic_hits[0][1] / mob.other_hits[0][1], 4.5)
        melee = enemy_lifetimes.finite(mobs()[0], scaled, {}, melee_only=True)
        self.assertFalse(melee.magic_hits or melee.other_hits)

    def test_redoubt_retains_its_charges_on_a_spell_block(self):
        s = setup(char=dict(BLOCK=100), shieldsworn=True)
        enc = ps.Encounter(mobs=mobs(swing_times=(), magic_hits=((.5, 80),)), max_seconds=1)
        sim = ps.Pull(s, enc, ps.Start(mana=500, spell_block_left=1, redoubt_left=5, redoubt_charges=2))
        self.assertEqual(sim.run().counts["spell_blocks"], 1)
        self.assertEqual(sim.redoubt_charges, 2)

    def test_magic_swings_are_blocked_only_while_shieldsworn_is_up(self):
        s = setup(char=dict(BLOCK=100, DODGE=0, PARRY=0), shieldsworn=True)
        enemy = replace(mobs(swing_times=(.5, .9, 1.1, 1.5), swing_outcomes=("contact_noncrit",) * 4,
                             behind=(False,) * 4)[0], swing_school=4)
        enc = ps.Encounter(mobs=(enemy,), max_seconds=2)
        with patch("model.pull_incoming.REDOUBT_CHANCE", 0):    # a new Redoubt would refill its charges
            sim = ps.Pull(s, enc, ps.Start(mana=500, spell_block_left=1, redoubt_left=5, redoubt_charges=2, seal=None))
            result = sim.run()
        self.assertEqual((result.counts["block"], result.counts["hit"]), (2, 2))
        self.assertGreater(result.counts["refunds"], 0)
        self.assertEqual(sim.redoubt_charges, 2)
        plain = one(replace(s, shieldsworn=False), enc, ps.Start(mana=500, spell_block_left=1, seal=None))
        self.assertEqual(plain.counts["block"], 0)

    def test_ambiguous_absorbs_retain_the_recorded_total(self):
        hit = dict(event="SPELL_DAMAGE", target="a", school=4, amount=10, t=1)
        trace = dict(incoming_damage=[hit, hit], absorbs=[dict(t=1, target="a", amount=20, melee=False)])
        self.assertEqual(ro.split_magic_hits(trace), (((1, 40),), {}))
