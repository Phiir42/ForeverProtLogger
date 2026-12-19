"""Dragon's Call's Emerald Dragon Whelp (model/guardians.py, model/pull_guardian.py): the line's rate and cooldown,
one summon against EV-0021's log, the cooldown between summons and across pulls, retargeting, threat, paired rolls,
the gear model's "Guardian damage per s" channel and its sheet key."""
from dataclasses import replace
import random
from statistics import mean
import unittest

import checkout_paths  # noqa: F401
from model import guardians as gd
from model import item_effects
from model import pull_sim as ps
from pipeline import carried_runs as cr
from test_pull_sim import mobs, one, setup
from test_sim_invariants import SEEDS, flat, generated

LINE = "Chance on hit: Calls forth an Emerald Dragon Whelp to protect you in battle for a short period of time."
WHELP = gd.EMERALD_DRAGON_WHELP


def whelp_procs(speed=2.5):
    return ps.item_procs(item_effects.with_known_rate(item_effects.parse(LINE), 10847), speed)


def sure_once():
    """A whelp proc on the first landed hit and no other in the pull: one summon that lasts its full time."""
    return tuple(replace(p, chance=1.0, cooldown=10 ** 4) for p in whelp_procs())


def immortal(n=1, **kw):
    return mobs(n, hp=10 ** 8, leave=None, **kw)


class TheLine(unittest.TestCase):
    def test_dragons_call_rolls_4_5_a_minute_behind_a_45_second_cooldown(self):
        effect, = item_effects.with_known_rate(item_effects.parse(LINE), 10847)
        self.assertEqual((effect["kind"], effect["product"], effect["trigger"]), ("guardian", WHELP.name, "hit"))
        self.assertEqual((effect["ppm"], effect["cooldown_s"], effect["rate_source"]), (4.5, 45.0, "measured"))
        proc, = whelp_procs()
        self.assertAlmostEqual(proc.chance, 4.5 * 2.5 / 60)     # 18.75% a landed hit; EV-0021 logged 18.6%
        self.assertEqual((proc.cooldown, proc.guardian), (45.0, WHELP))

    def test_the_row_carries_its_own_rate_error(self):
        effect, = item_effects.with_known_rate(item_effects.parse(LINE), 10847)
        self.assertEqual(item_effects.rate_sd(effect), 0.15)
        self.assertEqual(item_effects.addon_rates()[10847], {"ppm": 4.5, "sd": 0.15})

    def test_the_line_is_no_longer_an_unvalued_summon(self):
        self.assertNotEqual(item_effects.parse(LINE)[0]["kind"], "none")


class OneSummon(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        enc = ps.Encounter(mobs=immortal(level=57, armor=3000), max_seconds=40)
        cls.results = [one(setup(char=dict(HP=10 ** 6), item_procs=sure_once()), enc, seed=s) for s in range(600)]

    def test_spits_and_swings_of_a_full_summon_match_the_log(self):
        # EV-0021: 2.31 spits and 2.94 swings over the 16 full summons of the level 57 log.
        self.assertTrue(all(r.counts["guardian_summons"] == 1 for r in self.results))
        self.assertAlmostEqual(mean(r.counts.get("guardian_spits", 0) for r in self.results), 2.31, delta=0.08)
        self.assertAlmostEqual(mean(r.counts.get("guardian_swings", 0) for r in self.results), 2.94, delta=0.4)

    def test_damage_of_a_full_summon_is_near_the_logged_665(self):
        dealt = mean(r.damage_by_source["guardian"] for r in self.results)
        self.assertAlmostEqual(dealt, 665, delta=0.12 * 665)
        self.assertAlmostEqual(dealt, gd.summon_damage(WHELP, 57, 3000), delta=0.05 * dealt)

    def test_no_threat_of_yours(self):
        for r in self.results[:50]:
            self.assertGreater(r.damage_by_source["guardian"], 0)
            self.assertEqual(r.threat_by_source["guardian"], 0)


class Timing(unittest.TestCase):
    def test_summons_come_45_seconds_apart_or_more(self):
        enc = ps.Encounter(mobs=immortal(), max_seconds=600)
        for seed in range(5):
            sim = ps.Pull(setup(char=dict(HP=10 ** 6), item_procs=whelp_procs()), enc,
                          ps.Start(mana=10 ** 4), seed=seed)
            sim.run()
            starts = [s.start for s in sim.summons]
            self.assertGreater(len(starts), 9)
            self.assertTrue(all(b - a >= 45.0 - 1e-9 for a, b in zip(starts, starts[1:])))
            # A paladin lands several eligible hits a swing: the wait after the cooldown is a few seconds.
            self.assertLess(mean(b - a for a, b in zip(starts, starts[1:])), 60.0)

    def test_a_cooldown_left_from_the_pull_before_delays_the_first_summon(self):
        enc = ps.Encounter(mobs=immortal(), max_seconds=60)
        name = whelp_procs()[0].name
        for seed in range(10):
            sim = ps.Pull(setup(char=dict(HP=10 ** 6), item_procs=whelp_procs()), enc,
                          ps.Start(mana=10 ** 4, item_cooldowns={name: 20.0}), seed=seed)
            sim.run()
            self.assertGreaterEqual(sim.summons[0].start, 20.0 - 1e-9)

    def test_whole_runs_carry_the_cooldown_into_the_next_pull(self):
        name = whelp_procs()[0].name
        carry = cr.Carry(mana=400.0, item_ready={name: 1030.0}, ended=990.0, spent=980.0)
        pull = replace(run_pull(), at=1000.0)
        start = cr.opening(pull, pull.start, carry)
        self.assertAlmostEqual(start.item_cooldowns[name], 30.0)
        late = cr.opening(replace(pull, at=1040.0), pull.start, carry)
        self.assertEqual(late.item_cooldowns, {})

    def test_after_records_when_the_cooldown_ends(self):
        enc = ps.Encounter(mobs=immortal(), max_seconds=30)
        sim = ps.Pull(setup(char=dict(HP=10 ** 6), item_procs=whelp_procs()), enc, ps.Start(mana=10 ** 4), seed=1)
        result = sim.run()
        carry = cr.after(replace(run_pull(), at=500.0), sim, result)
        name = whelp_procs()[0].name
        self.assertAlmostEqual(carry.item_ready[name], 500.0 + sim.item_ready[0])


class Targets(unittest.TestCase):
    def test_the_whelp_takes_another_enemy_when_its_target_dies(self):
        first, second = mobs(2, hp=10 ** 8, leave=None)
        enc = ps.Encounter(mobs=(replace(first, leave=4.0), second), max_seconds=20)
        hit = []
        for seed in range(20):
            sim = ps.Pull(setup(char=dict(HP=10 ** 6), item_procs=sure_once()), enc, ps.Start(mana=10 ** 4),
                          seed=seed)
            sim.run()
            hit.append(sim.summons[0].target)
        self.assertTrue(all(t == 1 for t in hit))

    def test_the_whelp_shortens_a_fight_it_cannot_take_threat_in(self):
        enc = ps.Encounter(mobs=mobs(hp=6000.0, leave=None), max_seconds=120)
        plain = [one(setup(char=dict(HP=10 ** 6)), enc, seed=s) for s in range(30)]
        whelp = [one(setup(char=dict(HP=10 ** 6), item_procs=whelp_procs()), enc, seed=s) for s in range(30)]
        self.assertLess(mean(r.seconds for r in whelp), mean(r.seconds for r in plain))


class PairedRolls(unittest.TestCase):
    def test_enemy_swings_and_your_rolls_stay_as_they_were_with_the_whelp(self):
        enc = ps.Encounter(mobs=immortal(2), max_seconds=120)
        for seed in range(10):
            a = one(setup(char=dict(HP=10 ** 6)), enc, seed=seed)
            b = one(setup(char=dict(HP=10 ** 6), item_procs=whelp_procs()), enc, seed=seed)
            for key in ("swings_in", "block", "dodge", "parry", "miss", "swings_out", "out_miss", "out_dodge"):
                self.assertEqual(a.counts[key], b.counts[key], (seed, key))
            self.assertEqual(a.threat, b.threat)

    def test_an_event_that_changes_nothing_changes_no_result(self):
        for seed in list(SEEDS)[:20]:
            sheet, enc = generated(seed, health=10 ** 5)
            sheet = replace(sheet, item_procs=whelp_procs())
            rng = random.Random(seed + 7)
            wakes = tuple(round(rng.uniform(0, 30), 3) for _ in range(15))
            plain = ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=10 ** 5), seed=seed)
            woken = ps.Pull(sheet, enc, ps.Start(mana=0, seal=None, health=10 ** 5), seed=seed)
            for when in wakes:
                woken.schedule(when, ps.EV_WAKE, "invariant")
            a, b = flat(plain.run()), flat(woken.run())
            self.assertEqual(a.keys(), b.keys())
            for name, value in a.items():
                if isinstance(value, float):
                    self.assertAlmostEqual(value, b[name], delta=1e-9 * max(1.0, abs(value)), msg=(seed, name))
                else:
                    self.assertEqual(value, b[name], (seed, name))


class Channel(unittest.TestCase):
    def test_the_sheet_key_at_zero_plays_the_same_pull(self):
        for seed in list(SEEDS)[:10]:
            sheet, enc = generated(seed, health=10 ** 5)
            with_key = replace(sheet, values=dict(sheet.values, ITEM_DPS_GUARDIAN=0.0))
            start = ps.Start(mana=0, seal=None, health=10 ** 5)
            self.assertEqual(flat(ps.Pull(sheet, enc, start, seed=seed).run()),
                             flat(ps.Pull(with_key, enc, start, seed=seed).run()))

    def test_steady_guardian_damage_kills_sooner_with_no_threat(self):
        enc = ps.Encounter(mobs=mobs(hp=4000.0, leave=None), max_seconds=120)
        a = one(setup(char=dict(HP=10 ** 6)), enc, seed=2)
        b = one(setup(char=dict(HP=10 ** 6), values=dict(ITEM_DPS_GUARDIAN=20.0)), enc, seed=2)
        self.assertLess(b.seconds, a.seconds)
        self.assertGreater(b.damage_by_source["guardian"], 0)
        self.assertEqual(b.threat_by_source["guardian"], 0)

    def test_the_gear_model_prices_one_summon_a_short_pull(self):
        effect, = item_effects.with_known_rate(item_effects.parse(LINE), 10847)
        inputs = dict(CHAR=dict(SPEED=2.5, W_SPEED=2.5, LEVEL=55), FIGHT=dict(MOB_LVL=55, MOB_ARMOR=2500),
                      ASSUMPTIONS=dict(T_PULL=37.0))
        r = item_effects.rates(inputs)
        out = item_effects.equivalents(effect, r)
        self.assertEqual(set(out), {"Guardian damage per s"})
        # Ready as the pull opens, a proc within a few seconds, one full summon in 37 s.
        per_pull = gd.summons_per_pull(WHELP, r["hits"] * 4.5 * 2.5 / 60, 45.0, 37.0)
        self.assertAlmostEqual(per_pull, 1.0)
        self.assertAlmostEqual(out["Guardian damage per s"], gd.summon_damage(WHELP, 55, 2500) / 37.0)

    def test_summons_per_pull(self):
        self.assertEqual(gd.summons_per_pull(WHELP, 0.0, 45.0, 60.0), 0.0)
        self.assertAlmostEqual(gd.summons_per_pull(WHELP, 0.2, 45.0, 12.5), 0.5)      # 5 s wait, 7.5 of 15 s
        self.assertAlmostEqual(gd.summons_per_pull(WHELP, 0.2, 45.0, 115.0), 2 + 10 / 15)  # at 5, 55 and 105 s


class Glancing(unittest.TestCase):
    def test_glance_chance_follows_ev_0021(self):
        for level, logged in ((50, 0.0), (51, 0.093), (55, 0.512), (57, 0.782), (60, 0.994)):
            self.assertAlmostEqual(WHELP.glance_chance(level), logged, delta=0.085)
        self.assertEqual(WHELP.glance_share(50), (0.60, 0.98))
        self.assertEqual(WHELP.glance_share(65), (0.01, 0.18))


def run_pull():
    s = setup()
    return cr.RunPull(at=0.0, stamp="2026-12-14T21:44:28", index=0, zone="Sunken Temple", boss=None, setup=s,
                      encounter=ps.Encounter(mobs=immortal(), max_seconds=20), start=ps.Start(mana=1000.0),
                      casts=[], recorded=[], recorded_encounter=None, recorded_start=None, seconds=20.0,
                      mana_start=None, mana_end=None)


if __name__ == "__main__":
    unittest.main()
