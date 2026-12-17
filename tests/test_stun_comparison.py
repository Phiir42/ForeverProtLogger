"""Recorded Hammer of Justice windows and conditional melee simulations."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import pull_replay as replay
from pipeline import stun_comparison as check
from test_pull_sim import mobs, one, setup


class StunComparison(unittest.TestCase):
    def setUp(self):
        self.stun = ps.Spell(cost=68, cooldown=60, stun_seconds=5)
        self.sheet = setup()
        self.sheet = replace(self.sheet, spells={**self.sheet.spells, ps.JUSTICE: self.stun})

    def test_incomplete_spellbook_is_not_a_free_stun(self):
        rule = dict(mana_cost=68, cooldown=60, gcd=1.5, duration=5)
        ch = SimpleNamespace(spells={ps.JUSTICE: rule})
        self.assertEqual(check.spell_for(ch), self.stun)
        rule.pop("duration")
        with self.assertRaises(ValueError):
            check.spell_for(ch)

    def test_an_overdue_swing_resumes_once_and_only_on_its_target(self):
        encounter = ps.Encounter(mobs=mobs(2, speed=2), max_seconds=5.1)
        r = one(self.sheet, encounter, casts=[(0, ps.JUSTICE, 1)])
        self.assertEqual(r.by_mob[1]["swings"], 1)
        self.assertGreaterEqual(r.by_mob[0]["swings"], 2)
        self.assertEqual(r.paid, 68)
        earlier = one(self.sheet, replace(encounter, max_seconds=4.99), casts=[(0, ps.JUSTICE, 1)])
        self.assertEqual(earlier.by_mob[1]["swings"], 0)

    def test_a_stun_delay_cannot_match_a_dispelled_effect_index(self):
        sheet = replace(self.sheet, spells={**self.sheet.spells, "Cleanse": ps.Spell(cost=79, dispel=True)})
        # The first effect has expired. Cleanse removes effect 1 before the enemy's
        # 4-second hit is delayed by 1 second to the end of Hammer of Justice.
        encounter = ps.Encounter(mobs=mobs(swing_times=(), other_hits=((4, 300),)), max_seconds=7,
                                 dispellable=((0, ((1, 2),)), (1, ((6, 100),))))
        casts = [(0, ps.JUSTICE, 0), (2, "Cleanse", None)]
        with mock.patch.object(ps, "JUSTICE_MISS", 0), mock.patch.object(ps, "JUSTICE_HALF", 0):
            result = one(sheet, encounter, casts=casts)
            expected = one(sheet, replace(encounter, dispellable=encounter.dispellable[:1]), casts=casts)
        self.assertEqual(result.counts["dispelled"], 1)
        self.assertGreater(expected.taken["other"], 0)
        self.assertEqual(result.taken["other"], expected.taken["other"])

    def test_stun_delays_recorded_actions_and_keeps_their_gaps(self):
        fixed = ps.Encounter(mobs=mobs(swing_times=(1, 3, 5), other_hits=((2, 50),)), max_seconds=20)
        with mock.patch.object(ps, "JUSTICE_MISS", 0), mock.patch.object(ps, "JUSTICE_HALF", 0):
            r = one(self.sheet, fixed, casts=[(0, ps.JUSTICE, 0)])
            self.assertEqual((r.counts["swings_in"], r.counts["stuns"]), (3, 1))
            self.assertGreater(r.taken["other"], 0)
            # The first swing comes on release at 5 s and the next two 2 s apart after it.
            short = one(self.sheet, replace(fixed, max_seconds=8.5), casts=[(0, ps.JUSTICE, 0)])
            self.assertEqual(short.counts["swings_in"], 2)
            self.assertGreater(short.taken["other"], 0)
            self.assertEqual(one(self.sheet, replace(fixed, max_seconds=5.5), casts=[(0, ps.JUSTICE, 0)])
                             .taken["other"], 0)
            self.assertTrue(one(self.sheet, fixed, policy=ps.Priority([ps.JUSTICE])).casts)
            # A recorded stun is already in the logged times, so a replayed cast on that enemy changes nothing.
            logged = replace(fixed, mobs=mobs(swing_times=(1, 3, 5), stuns=((0, 5),)))
            self.assertEqual(one(self.sheet, replace(logged, max_seconds=5.5), casts=[(0, ps.JUSTICE, 0)])
                             .counts["swings_in"], 3)
            # A heal the stunned enemy casts on another enemy waits for the release too.
            sim = ps.Pull(self.sheet, ps.Encounter(mobs=mobs(2), max_seconds=9), ps.Start(mana=2000))
            sim.state = [1, 1]
            sim.stunned_until[1] = 5.0
            self.assertTrue(sim._held(1, 2.0, ps.EV_HEAL, (0, 100, 1)))
            self.assertIn((5.0, ps.EV_HEAL, (0, 100, 1, 3.0)), [(e[0], e[2], e[3]) for e in sim.heap])
            self.assertFalse(sim._held(0, 2.0, ps.EV_HEAL, (1, 100, 0)))
        slow = ps.Encounter(mobs=mobs(speed=60), max_seconds=6)
        # Seed zero puts the first swing at 14.28 seconds.
        self.assertEqual(one(self.sheet, slow, casts=[(0, ps.JUSTICE, 0)]).counts["swings_in"], 0)

    def test_active_debuff_suppresses_avoidance_but_not_misses(self):
        enc = ps.Encounter(mobs=mobs(stuns=((1, 3),)), max_seconds=5)
        for result in ("mob_parry", "mob_dodge", "own_miss"):
            table = ps.fixed_table(dict(self.sheet.values, **{result.upper(): 100}))
            sim = ps.Pull(replace(self.sheet, table=table), enc, ps.Start(100))
            sim.now = 2
            self.assertEqual(sim._melee_roll(0, False), "miss" if result == "own_miss" else "hit")
            sim.now = 3
            self.assertEqual(sim._melee_roll(0, False), result.split("_")[1])

    def test_no_charge_for_no_cast_and_one_payment_even_on_a_miss(self):
        case = (setup(), ps.Encounter(mobs=mobs(leave=90), max_seconds=80), ps.Start(1000))
        rows = check.compare([case], [], False, self.stun, 2, 0)
        self.assertEqual([r["duration"] for r in rows], [None, 0, 2.5, 5])
        self.assertEqual([r["used"] for r in rows], [0, 1, 1, 1])
        self.assertEqual(rows[0]["swings"], rows[1]["swings"])
        self.assertGreater(rows[0]["swings"], rows[3]["swings"])
        # A long pull can refill both mana pools. Compare payments directly.
        failed = replace(self.sheet, spells={ps.JUSTICE: replace(self.stun, stun_seconds=0)})
        r = one(failed, case[1], case[2], policy=check.OpeningStun([], {}))
        self.assertEqual(r.paid, 68)

    def test_after_shield_waits_for_a_successful_cast_and_the_global_cooldown(self):
        enc = ps.Encounter(mobs=mobs(), max_seconds=8)
        order = check.OpeningStun([ps.SHIELD], {}, after_shield=True)
        r = one(self.sheet, enc, policy=order)
        self.assertEqual([name for _, name in r.casts[:2]], [ps.SHIELD, ps.JUSTICE])
        self.assertGreaterEqual(r.casts[1][0] - r.casts[0][0], 1.5 * ps.gcd_scale(self.sheet.char))
        self.assertEqual(one(self.sheet, enc, policy=check.OpeningStun([], {}, True)).casts, [])

    def test_only_closed_windows_match_the_target(self):
        def event(t, name, target="a", kind="DEBUFF"):
            return dict(name=ps.JUSTICE, event=name, t=t, target=target, kind=kind)
        trace = dict(aura_events=[event(0, "applied"), event(1, "applied", "b"),
                                  event(2, "removed", kind="BUFF"), event(3, "removed"),
                                  event(4, "removed", "c")])
        self.assertEqual(replay.recorded_stuns(trace), {"a": [(0, 3)]})
