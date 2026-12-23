"""The plans a run planner chooses between (tools/mana_plans.py), on made-up pulls: the order follows the enemies
fighting you now, each plan changes Consecration as its name says, a plan that can't differ is played once, and the
wrapper that picks a plan adds nothing of its own."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import test_pull_sim as tps
import test_run_mana as trm

from model import pull_sim as ps
from pipeline import mana_strategies as ms
from pipeline.run_trials import BOSS
from tools import mana_plans as mp

FEW = (ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY)
MANY = (*FEW, ps.GROUND)
RANK = "Consecration (Rank {})".format
SPELLS = {RANK(3): ps.Spell(cost=212, cooldown=8.0, family=ps.GROUND),
          RANK(2): ps.Spell(cost=150, cooldown=8.0, family=ps.GROUND),
          RANK(1): ps.Spell(cost=90, cooldown=8.0, family=ps.GROUND)}
KEYS = ("threat", "speed", "sustain", "survival")


def orders():
    return {band: {key: (order, reserve) for key in KEYS} for band, order, reserve in (
        ("1 attacker", FEW, False), ("2-4 attackers", FEW, False), ("5+ attackers", MANY, True), (BOSS, MANY, True))}


def case(arrive, mana=900.0, seconds=30, leave=60.0, **spells):
    """A pull whose enemies reach you at the seconds in `arrive`."""
    base = trm.case("2026-12-18T19:40:00", mana, [], seconds=seconds)
    setup = replace(base.setup, spells={**base.setup.spells, **SPELLS, **spells},
                    char=dict(base.setup.char, MANA=max(mana, base.setup.char["MANA"])))
    mobs = tuple(replace(tps.mobs(1, swing=0.0, leave=leave)[0], arrive=t) for t in arrive)
    return replace(base, setup=setup, encounter=replace(base.encounter, mobs=mobs))


def play(c, policy, seed=3, wake=None):
    sim = ps.Pull(c.setup, c.encounter, c.start, policy, (), seed)
    if wake is not None:
        sim.wake_at(wake)
    return sim.run()


def grounds(result):
    """The times and names of the Consecrations of a play."""
    return [(t, n) for t, n in result.casts if n.startswith(ps.GROUND)]


class Plans(unittest.TestCase):
    def menu(self, c, boss=False, limits=None, plans=mp.PLANS):
        return mp.policies(orders(), c, 0.4, boss, limits, plans)

    def test_the_order_follows_the_enemies_fighting_you_now(self):
        # Two enemies, and three more after 12 s. The replays' advice casts Consecration from the start.
        c = case([0, 0, 12, 12, 12])
        plans = self.menu(c, plans=(mp.INSTALLED, mp.BY_COUNT))
        self.assertLess(grounds(play(c, plans[mp.INSTALLED][0]))[0][0], 12)
        self.assertGreaterEqual(grounds(play(c, plans[mp.BY_COUNT][0]))[0][0], 12)

    def test_a_count_that_never_changes_plays_the_installed_advice(self):
        for arrive in ([0], [0, 0, 0], [0] * 6):
            c = case(arrive)
            plans = self.menu(c, plans=(mp.INSTALLED, mp.BY_COUNT))
            a, b = (play(c, plans[name][0]) for name in (mp.INSTALLED, mp.BY_COUNT))
            self.assertEqual((a.casts, a.threat, a.mana_end), (b.casts, b.threat, b.mana_end))

    def test_the_boss_order_is_for_the_boss_alone(self):
        alone, pair = case([0]), case([0, 0])
        for c, boss, casts in ((alone, True, True), (alone, False, False), (pair, True, False)):
            self.assertEqual(bool(grounds(play(c, self.menu(c, boss)[mp.BY_COUNT][0]))), casts)

    def test_consecration_waits_for_the_number_of_enemies(self):
        for plan, least in mp.FROM.items():
            for count in range(1, 6):
                c = case([0] * count)
                self.assertEqual(bool(grounds(play(c, self.menu(c)[plan][0]))), count >= least, (plan, count))
        c = case([0] * 6)
        self.assertEqual(grounds(play(c, self.menu(c)[mp.HOLD][0])), [])

    def test_rank_plans_pay_what_they_can(self):
        """Holy Shield's 135 mana stays back, so 300 mana pays for rank 2 (150) and 700 for the highest (288)."""
        only = {band: {key: ((ps.GROUND,), True) for key in KEYS} for band in orders()}
        for mana, plan, rank in ((300.0, mp.BY_COUNT, None), (300.0, mp.RANKS, RANK(2)), (300.0, mp.LIMIT, RANK(2)),
                                 (700.0, mp.BY_COUNT, ps.GROUND), (700.0, mp.RANKS, ps.GROUND),
                                 (700.0, mp.LIMIT, RANK(3))):
            c = case([0] * 6, mana=mana, seconds=4)
            policy, _ = mp.policies(only, c, 0.4, limits={"5+ attackers": 3})[plan]
            self.assertEqual([n for _, n in grounds(play(c, policy))], [rank] if rank else [], (mana, plan))

    def test_the_limit_counts_the_ranks_you_know(self):
        """With three ranks known the highest is rank 3, so a limit of 3 changes nothing."""
        spells = {ps.GROUND: ps.Spell(cost=288, cooldown=8.0), RANK(2): SPELLS[RANK(2)], RANK(1): SPELLS[RANK(1)]}
        full = mp.by_count(mp.RANKS, orders(), spells)
        limited = mp.by_count(mp.LIMIT, orders(), spells, limits={"5+ attackers": 3})
        self.assertEqual(mp.play_key(full, 6), mp.play_key(limited, 6))

    def test_the_installed_limits_are_read_from_the_table(self):
        data = dict(plans={"5+ attackers": dict(sustain=dict(ground_rank=3), threat={}), "1 attacker": dict(sustain={}),
                           BOSS: {}})
        self.assertEqual(mp.rank_limits(data), {"5+ attackers": 3})
        self.assertEqual(mp.rank_limits({}), {})

    def test_a_plan_that_cannot_differ_shares_the_earlier_one(self):
        c = case([0, 0, 0])
        plans = self.menu(c)
        shared = {plan: same for plan, (_, same) in plans.items() if same != plan}
        # Consecration from 3 and from 2 differ once one of the three has died.
        self.assertEqual(shared, dict.fromkeys(
            (mp.HOLD, mp.RANKS, mp.LIMIT, "Consecration from 4", mp.WISDOM), mp.BY_COUNT))
        for plan, same in shared.items():
            self.assertIs(plans[plan][0], plans[same][0])
        # Built on its own, a shared plan casts what the other casts.
        for plan in (mp.HOLD, "Consecration from 4"):
            a, b = (play(c, mp.by_count(name, orders(), c.setup.spells)) for name in (plan, mp.BY_COUNT))
            self.assertEqual((a.casts, a.threat), (b.casts, b.threat))

    def test_wisdom_holds_its_seal_until_the_bar_is_full(self):
        c = case([0] * 2, **{ps.WISDOM: ps.Spell(cost=126)})
        names = [n for _, n in play(c, self.menu(c)[mp.WISDOM][0]).casts]
        self.assertIn(ps.WISDOM, names)
        self.assertNotIn(ps.FURY, names)


class Picks(unittest.TestCase):
    def test_the_plan_follows_the_opening_mana(self):
        c = case([0] * 6)
        plans = mp.policies(orders(), c, 0.4)
        policy = mp.Planned(plans, lambda share: mp.HOLD if share < 0.5 else mp.BY_COUNT)
        top = c.setup.char["MANA"]
        for mana, casts in ((0.4 * top, False), (0.9 * top, True), (0.4 * top, False)):
            played = play(replace(c, start=replace(c.start, mana=mana)), policy)
            self.assertEqual(bool(grounds(played)), casts)

    def test_one_plan_is_the_installed_advice_and_a_wake_changes_nothing(self):
        for arrive in ([0], [0, 0, 5, 9, 9, 14]):
            c = case(arrive)
            plain = [play(c, ms.strategy_policy("advice", None, orders(), c, 0.4), seed) for seed in range(4)]
            policy = mp.Planned(mp.policies(orders(), c, 0.4, plans=(mp.INSTALLED,)), lambda share: mp.INSTALLED)
            for seed, a in enumerate(plain):
                for wake in (None, 3.001):
                    b = play(c, policy, seed, wake)
                    self.assertEqual((a.casts, a.threat, a.taken, a.mana_end), (b.casts, b.threat, b.taken, b.mana_end))

    def test_a_change_of_plan_adds_nothing_of_its_own(self):
        """With mana to spare, the plan with cheaper ranks casts what the advice casts. Taking the two in turn at every
        decision must cast the same: the reaction time and the threat readings stay with the pull. Another player's
        threat, slow and then fast, moves the advice from Sustain, without Consecration here, to Threat."""
        split = {band: dict(by_key, sustain=(FEW, False)) for band, by_key in orders().items()}
        times = tuple(range(1, 31))
        rival = ps.PartyDamage(times, tuple(20.0 * t + 400.0 * max(0, t - 12) for t in times), 60.0, 0.0)
        for arrive in ([0] * 6, [0, 0, 5, 9, 9, 14]):
            quiet = case(arrive, mana=9000.0)
            c = replace(quiet, encounter=replace(quiet.encounter, mobs=tuple(
                replace(m, rival=rival) for m in quiet.encounter.mobs)))
            plans = mp.policies(split, c, 0.4)
            alone = [play(c, plans[name][0]).casts for name in (mp.BY_COUNT, mp.RANKS)]
            self.assertEqual(alone[0], alone[1])
            self.assertIsNot(plans[mp.BY_COUNT][0], plans[mp.RANKS][0])
            self.assertNotEqual(alone[0], play(quiet, mp.policies(split, quiet, 0.4)[mp.BY_COUNT][0]).casts)
            turn = iter(range(10 ** 6))
            both = mp.Planned(plans, lambda share: (mp.BY_COUNT, mp.RANKS)[next(turn) % 2], again=True)
            self.assertEqual(play(c, both).casts, alone[0])

    def test_choosing_again_follows_the_mana_you_have(self):
        """Consecration only above half a bar: chosen once it goes on below that, chosen again it stops there."""
        c = case([0] * 6, mana=2000.0, seconds=40)
        plans = mp.policies(orders(), c, 0.4)
        spent = {}
        for again in (False, True):
            asked = []

            def choose(share, asked=asked):
                asked.append(share)
                return mp.BY_COUNT if share > 0.5 else mp.HOLD
            played = play(c, mp.Planned(plans, choose, again))
            spent[again] = len(grounds(played))
            self.assertEqual(len(asked) > 1, again)
        self.assertLess(spent[True], spent[False])
        self.assertGreater(spent[True], 0)

    def test_a_trial_does_not_depend_on_the_one_before(self):
        """A trial that never cast leaves the reaction wrapper waiting for the moment the next one starts with."""
        empty, full = case([0], mana=0.0, seconds=0.6), case([0])
        plans = mp.policies(orders(), full, 0.4)
        policy = mp.Planned(plans, lambda share: mp.BY_COUNT)
        fresh = play(full, policy)
        self.assertEqual(play(empty, policy).casts, [])
        self.assertEqual(play(full, policy).casts, fresh.casts)


if __name__ == "__main__":
    unittest.main()
