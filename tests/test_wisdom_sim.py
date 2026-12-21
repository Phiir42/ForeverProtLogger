"""Seal of Wisdom and Judgement of Wisdom in model/pull_sim.py: the returns' rates, the debuff's refresh, length and
replacement, Consecration's roll per judged enemy, the priority's Judgement rule under Wisdom, and runs without
Wisdom left as they were."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import pull_sim as ps
from pipeline import pull_replay as report
from pipeline import replay_mana
from test_pull_sim import SPELLS, mobs, one, setup

WISDOM_SPELLS = dict(SPELLS, **{ps.WISDOM: ps.Spell(cost=153)})
SEAL, JUDGED = 71.0, 46.0


def wisdom_setup(**kw):
    return replace(setup(char=dict(MANA=1e7), **kw), spells=WISDOM_SPELLS, wisdom_seal_mana=SEAL,
                   wisdom_judged_mana=JUDGED, seal_seconds=10000.0)


def landed(r):
    return r.counts["out_hit"] + r.counts["out_crit"] + r.counts["out_glance"]


class WisdomReturns(unittest.TestCase):
    def test_seal_returns_per_landed_swing(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=3000.0), max_seconds=3000.0)
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM))
        n = landed(r)
        self.assertGreater(n, 1000)
        expected = n * ps.WISDOM_SEAL_CHANCE * SEAL
        self.assertAlmostEqual(r.mana_gained["wisdom_seal"], expected, delta=4 * SEAL * (n * 0.25) ** 0.5)
        self.assertEqual(r.mana_gained["wisdom_judged"], 0.0)
        self.assertEqual(r.counts["seal_hits"], 0)          # no Seal of Fury hits under Wisdom

    def test_judgement_of_wisdom_returns_and_refreshes_on_hits(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=3000.0), max_seconds=3000.0)
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=[(0.5, ps.JUDGE, None), (1.0, ps.FURY, None)])
        n = landed(r)
        # Fury is up after one second; swings keep the debuff on for the whole pull.
        expected = n * ps.WISDOM_JUDGED_CHANCE * JUDGED
        self.assertAlmostEqual(r.mana_gained["wisdom_judged"], expected, delta=4 * JUDGED * (n * 0.25) ** 0.5)
        self.assertGreater(r.counts["seal_hits"], 0.9 * n)

    def test_debuff_ends_forty_seconds_after_the_last_hit(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=200.0), max_seconds=200.0, no_melee=((10.0, 200.0),))
        casts = [(0.5, ps.JUDGE, None), (1.0, ps.FURY, None), (45.0, ps.GROUND, None), (60.0, ps.GROUND, None)]
        # The cast at 45 s is within 40 s of the last swing before 10 s and rolls; the one at 60 s does not.
        runs = [one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts[:3], seed=k).mana_gained["wisdom_judged"]
                - one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts[:2], seed=k).mana_gained["wisdom_judged"]
                for k in range(40)]
        self.assertGreater(sum(runs), 0)
        late = [one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts, seed=k).mana_gained["wisdom_judged"]
                - one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts[:3], seed=k).mana_gained["wisdom_judged"]
                for k in range(40)]
        self.assertEqual(sum(late), 0)

    def test_crusader_judgement_replaces_wisdom(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=300.0), max_seconds=300.0)
        casts = [(0.5, ps.JUDGE, None), (1.0, ps.CRUSADER, None), (2.0, ps.JUDGE, None), (3.0, ps.FURY, None)]
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts)
        self.assertLessEqual(r.mana_gained["wisdom_judged"], 2 * JUDGED)   # at most the swing before 2 s

    def test_consecration_rolls_once_per_judged_enemy_at_the_cast(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=20.0), max_seconds=20.0, no_melee=((0.0, 20.0),))
        casts = [(0.5, ps.JUDGE, None), (1.0, ps.GROUND, None)]
        gains = [one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts, seed=k).mana_gained["wisdom_judged"]
                 for k in range(400)]
        self.assertTrue(set(gains) <= {0.0, JUDGED})
        self.assertAlmostEqual(gains.count(JUDGED) / 400, ps.WISDOM_JUDGED_CHANCE, delta=0.08)

    def test_judgement_of_fury_on_a_judged_enemy(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=20.0), max_seconds=20.0, no_melee=((0.0, 20.0),))
        casts = [(0.5, ps.JUDGE, None), (1.0, ps.FURY, None), (10.0, ps.JUDGE, None)]
        gains = [one(s, enc, ps.Start(mana=0.0, seal=ps.WISDOM), casts=casts, seed=k).mana_gained["wisdom_judged"]
                 for k in range(600)]
        self.assertTrue(set(gains) <= {0.0, JUDGED, 2 * JUDGED})
        mean = sum(gains) / 600 / JUDGED
        self.assertAlmostEqual(mean, ps.WISDOM_JOF_CHANCE * ps.WISDOM_JOF_RETURNS, delta=0.12)


class PriorityUnderWisdom(unittest.TestCase):
    def test_judges_once_then_holds(self):
        s = wisdom_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=60.0), max_seconds=60.0)
        r = one(s, enc, ps.Start(mana=5000.0, seal=ps.WISDOM), policy=ps.Priority((ps.JUDGE, ps.STRIKE)))
        self.assertEqual(sum(1 for _, n in r.casts if n == ps.JUDGE), 1)

    def test_runs_without_wisdom_are_unchanged(self):
        enc = ps.Encounter(mobs=mobs(3, leave=60.0), max_seconds=60.0)
        policy = ps.Priority((ps.SHIELD, ps.GROUND, ps.JUDGE, ps.STRIKE, ps.FURY))
        plain = one(setup(), enc, policy=policy, seed=3)
        modeled = one(replace(setup(), spells=WISDOM_SPELLS, wisdom_seal_mana=SEAL, wisdom_judged_mana=JUDGED),
                      enc, policy=policy, seed=3)
        self.assertEqual(plain.threat, modeled.threat)
        self.assertEqual(plain.mana_end, modeled.mana_end)
        self.assertEqual(modeled.mana_gained["wisdom_seal"] + modeled.mana_gained["wisdom_judged"], 0.0)



class RecordedWindows(unittest.TestCase):
    def test_replay_only_replaces_returns_with_known_amounts(self):
        judged = "Judgement of Wisdom"
        trace = dict(casts=[], carry_in=dict(auras=[dict(name=judged, target="a", remaining=5)]),
                     aura_events=[], mana_changes=[
                         dict(t=1, name=ps.WISDOM, amount=SEAL),
                         dict(t=2, name=judged, amount=JUDGED),
                         dict(t=3, name="Shield Specialization", amount=85),
                         dict(t=6, name=judged, amount=31)])
        s = wisdom_setup()
        events = report.recorded_mana_events
        self.assertEqual(events(trace, s), ((6, 31),))
        self.assertEqual(events(trace, replace(s, wisdom_judged_mana=0)), ((2, JUDGED), (6, 31)))
        self.assertEqual(events(trace, replace(s, wisdom_seal_mana=0)), ((1, SEAL), (6, 31)))
        self.assertEqual(events(trace, s, fixed=True), ((1, SEAL), (2, JUDGED), (3, 85), (6, 31)))

    def test_rolled_sanctified_judgement_returns_replace_the_logged_ones(self):
        """A setup that rolls Sanctified Judgement's return must not also receive the logged returns, which would
        count each one twice (mana_error.py ledger, 21 December 2026)."""
        trace = dict(casts=[], carry_in=dict(auras=[]), aura_events=[],
                     mana_changes=[dict(t=4, name="Sanctified Judgement", amount=25), dict(t=6, name="Mana Spring",
                                                                                       amount=10)])
        events = report.recorded_mana_events
        self.assertEqual(events(trace, replace(setup(), judgement_return=(0.33, 0.2))), ((6, 10),))
        self.assertEqual(events(trace, setup()), ((4, 25), (6, 10)))
        self.assertEqual(events(trace, replace(setup(), judgement_return=(0.33, 0.2)), fixed=True),
                         ((4, 25), (6, 10)))

    def test_logged_returns_show_a_sanctified_rank_taken_after_the_record(self):
        """A rank-2 return (40% of Seal of Fury's cost) raises a rank-1 setup to rank 2 and rolls the returns
        instead of copying them; a rank-1 return or none leaves it."""
        from pipeline import replay_mana
        s = replace(setup(), judgement_return=(0.33, 0.2))
        fury = s.spells[ps.FURY].cost
        two = dict(casts=[], carry_in=dict(auras=[]), aura_events=[],
                   mana_changes=[dict(t=4, name="Sanctified Judgement", amount=round(0.4 * fury))])
        one_ = dict(two, mana_changes=[dict(t=4, name="Sanctified Judgement", amount=round(0.2 * fury))])
        self.assertEqual(replay_mana.sanctified_rank(two, s), 2)
        self.assertEqual(replay_mana.sanctified_rank(one_, s), 1)
        self.assertEqual(replay_mana.sanctified_rank(dict(two, mana_changes=[]), s), 0)
        enc = ps.Encounter(mobs=mobs(1), max_seconds=10, mana_events=((4, 99.0),))
        raised, enc2 = replay_mana.at_sanctified_rank(two, s, enc, 2)
        self.assertEqual(raised.judgement_return, (0.66, 0.4))
        self.assertEqual(enc2.mana_events, ())
        self.assertEqual(replay_mana.at_sanctified_rank(two, s, enc, 1), (s, enc))
        # A setup without the talent that the log shows at rank 1 starts rolling it.
        plain, _ = replay_mana.at_sanctified_rank(one_, setup(), enc, 1)
        self.assertEqual(plain.judgement_return, (0.33, 0.2))

    def test_own_judgement_windows(self):
        jow = "Judgement of Wisdom"
        trace = dict(carry_in=dict(auras=[dict(name=jow, target="a", remaining=5.0)]),
                     aura_events=[dict(t=3.0, name=jow, event="refresh", target="a", duration=40),
                                  dict(t=10.0, name=jow, event="removed", target="a"),
                                  dict(t=20.0, name=jow, event="applied", target="b", duration=40),
                                  dict(t=70.0, name=jow, event="refresh", target="b", duration=40)])
        windows = sorted(report.own_wisdom_windows(trace))
        self.assertEqual(windows, [(0.0, 10.0), (20.0, 60.0), (70.0, 110.0)])


class FixedReturnsTest(unittest.TestCase):
    """The fixed-return replay (pull_replay.validate) copies every logged return, so it rolls none of its own."""

    def test_the_fixed_setup_rolls_no_return_the_log_already_gives(self):
        s = replace(setup(char=dict(MANA=2000)), judgement_return=(0.66, 0.4), wisdom_seal_mana=71,
                    wisdom_judged_mana=46)
        fixed = replay_mana.fixed_setup(s)
        self.assertEqual(fixed.judgement_return, (0.0, 0.0))
        self.assertEqual((fixed.wisdom_seal_mana, fixed.wisdom_judged_mana), (0, 0))
        self.assertEqual(fixed.values["SS_REFUND"], 0)


if __name__ == "__main__":
    unittest.main()


class BankPlans(unittest.TestCase):
    """pipeline/wisdom_plan.Bank: Seal of Wisdom and its Judgement under a mana share, then Seal of Fury, or the seal
    kept while holding."""

    def run_bank(self, hold=None, hold_most=None, n=1, mana=200.0):
        from pipeline import wisdom_plan
        s = replace(wisdom_setup(), char=dict(wisdom_setup().char, MANA=5000.0), seal_seconds=30.0)
        enc = ps.Encounter(mobs=mobs(n, swing=0.0, leave=60.0), max_seconds=60.0)
        policy = wisdom_plan.Bank(ps.Priority((ps.FURY, ps.JUDGE, ps.STRIKE)), 0.3, hold, hold_most)
        r = one(s, enc, ps.Start(mana=mana, seal=ps.FURY), policy=policy)
        return [c[1] for c in r.casts if c[1] in (ps.WISDOM, ps.FURY, ps.JUDGE)]

    def test_judges_wisdom_then_returns_to_fury(self):
        casts = self.run_bank()
        self.assertEqual(casts[:3], [ps.WISDOM, ps.JUDGE, ps.FURY])

    def test_hold_keeps_the_seal_on_one_enemy(self):
        casts = self.run_bank(hold=1.01, hold_most=1)
        self.assertEqual(casts[:2], [ps.WISDOM, ps.JUDGE])
        self.assertNotIn(ps.FURY, casts)

    def test_no_wisdom_above_the_share(self):
        self.assertNotIn(ps.WISDOM, self.run_bank(mana=4000.0))


class FiniteEncounter(unittest.TestCase):
    """pull_sim_report.finite_encounter: an enemy with a recorded killing blow gets the damage it took as health and
    everyone else's damage as Mob.party; one without keeps its recorded leave."""

    def trace(self):
        killed = dict(death=10.0, first=0.0, heals=[(5.0, 100, None)],
                      health_events=[(2.0, True, 300, -1), (4.0, False, 400, -1), (9.0, True, 500, 200)])
        alive = dict(death=None, first=0.0, heals=[], health_events=[(3.0, True, 100, -1)])
        return dict(length=12.0, targets={"a": killed, "b": alive})

    def test_health_and_party(self):
        enc = ps.Encounter(mobs=(ps.Mob(level=40, guid="a", leave=10.5, killed_by_swing=True),
                                 ps.Mob(level=40, guid="b", leave=12.0)), replay_to_end=True)
        out = report.finite_encounter(self.trace(), enc)
        a, b = out.mobs
        self.assertEqual(a.hp, 300 + 400 + 300 - 100)
        self.assertIsNone(a.leave)
        self.assertFalse(a.killed_by_swing)
        self.assertEqual((a.party.times, a.party.totals, a.party.end), ((4.0,), (400,), 9.0))
        self.assertAlmostEqual(a.party.tail_dps, 400 / 9.0)
        self.assertEqual(b, enc.mobs[1])
        self.assertGreaterEqual(out.max_seconds, 48.0)
        self.assertFalse(out.replay_to_end)

    def test_less_damage_keeps_the_enemy_longer(self):
        s = setup()
        mob = ps.Mob(level=40, hp=3000.0, swing=50.0, party=ps.PartyDamage((), (), 0.0, 0.0))
        enc = ps.Encounter(mobs=(mob,), max_seconds=600.0)
        full = one(s, enc, policy=ps.Priority((ps.STRIKE, ps.SHIELD, ps.GROUND)))
        dry = one(s, enc, ps.Start(mana=0.0), policy=ps.Priority((ps.STRIKE, ps.SHIELD, ps.GROUND)))
        self.assertGreater(dry.seconds, full.seconds)
