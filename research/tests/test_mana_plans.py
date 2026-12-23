"""The plans a run planner chooses between (research/mana_plans.py), on made-up pulls: the order follows the enemies
fighting you now, each plan changes what its name says, a plan that can't differ is played once, and the wrapper that
picks a plan adds nothing of its own. research/tests/test_panel_rule.py compares the baseline with the addon."""
import itertools
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import test_pull_sim as tps
import test_run_mana as trm

from model import pull_sim as ps
from pipeline import mana_strategies as ms
from pipeline.run_trials import BOSS
from research import mana_plans as mp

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


def play(c, policy, seed=3, wakes=()):
    sim = ps.Pull(c.setup, c.encounter, c.start, policy, (), seed)
    for when in wakes:
        sim.wake_at(when)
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
        plans = self.menu(c, plans=(mp.JOINED, mp.SWITCHES, mp.PANEL))
        self.assertLess(grounds(play(c, plans[mp.JOINED][0]))[0][0], 12)
        for plan in (mp.SWITCHES, mp.PANEL):
            self.assertGreaterEqual(grounds(play(c, plans[plan][0]))[0][0], 12)

    def test_a_count_that_never_changes_plays_the_replays_advice(self):
        for arrive in ([0], [0, 0, 0], [0] * 6):
            c = case(arrive)
            plans = self.menu(c, plans=(mp.JOINED, mp.SWITCHES))
            a, b = (play(c, plans[name][0]) for name in (mp.JOINED, mp.SWITCHES))
            self.assertEqual((a.casts, a.threat, a.mana_end), (b.casts, b.threat, b.mana_end))

    def test_the_panel_makes_no_switch_it_cannot_read(self):
        """Party threat far under yours moves the replays' advice to Sustain, here without Consecration. In a dungeon
        the panel can't tell and stays on Threat."""
        split = {band: dict(by_key, sustain=(FEW, False)) for band, by_key in orders().items()}
        c = case([0] * 6, mana=9000.0)
        rival = ps.PartyDamage(tuple(range(1, 31)), tuple(20.0 * t for t in range(1, 31)), 60.0, 0.0)
        c = replace(c, encounter=replace(c.encounter, mobs=tuple(replace(m, rival=rival) for m in c.encounter.mobs)))
        plans = mp.policies(split, c, 0.4, plans=(mp.PANEL, mp.SWITCHES))
        panel, switches = (len(grounds(play(c, plans[name][0]))) for name in (mp.PANEL, mp.SWITCHES))
        self.assertGreater(panel, switches)

    def test_the_boss_order_is_for_the_boss_alone(self):
        alone, pair = case([0]), case([0, 0])
        for c, boss, casts in ((alone, True, True), (alone, False, False), (pair, True, False)):
            for plan in (mp.PANEL, mp.SWITCHES, "Consecration from 4"):
                policy = self.menu(c, boss, plans=(plan,))[plan][0]
                self.assertEqual(bool(grounds(play(c, policy))), casts, plan)

    def test_consecration_waits_for_the_number_of_enemies(self):
        for plan, least in mp.FROM.items():
            for count in range(1, 6):
                c = case([0] * count)
                self.assertEqual(bool(grounds(play(c, self.menu(c)[plan][0]))), count >= least, (plan, count))
        c = case([0] * 6)
        self.assertEqual(grounds(play(c, self.menu(c)[mp.HOLD][0])), [])

    def test_rank_plans_pay_what_they_can(self):
        """With the highest rank's 288 mana the panel shows it, whatever Holy Shield needs. With less, a rank must
        leave Holy Shield's 135 under those 288, which rank 2 (150) does and rank 3 (212) doesn't. The replays' advice
        knows the highest rank alone and keeps Holy Shield's mana back from it."""
        only = {band: {key: ((ps.GROUND,), True) for key in KEYS} for band in orders()}
        for mana, plan, rank in ((300.0, mp.PANEL, ps.GROUND), (300.0, mp.LIMIT, RANK(3)), (300.0, mp.SWITCHES, None),
                                 (250.0, mp.PANEL, RANK(2)), (250.0, mp.LIMIT, RANK(2)), (140.0, mp.PANEL, None),
                                 (700.0, mp.SWITCHES, ps.GROUND)):
            c = case([0] * 6, mana=mana, seconds=2)
            policy, _ = mp.policies(only, c, 0.4, limits={"5+ attackers": 3}, plans=(plan,))[plan]
            self.assertEqual([n for _, n in grounds(play(c, policy))], [rank] if rank else [], (mana, plan))

    def test_the_limit_counts_the_ranks_you_know(self):
        """With three ranks known the highest is rank 3, so a limit of 3 changes nothing."""
        spells = {ps.GROUND: ps.Spell(cost=288, cooldown=8.0), RANK(2): SPELLS[RANK(2)], RANK(1): SPELLS[RANK(1)]}
        full, same, lower = (mp.play_key(mp.LIMIT, mp.panel(mp.LIMIT, orders(), spells, limits={"5+ attackers": most}), 6)
                             for most in (None, 3, 2))
        self.assertEqual(full, same)
        self.assertNotEqual(full, lower)

    def test_low_mana_calls_for_wisdom_once_per_enemy(self):
        """Under Holy Shield's 135 mana, or against one enemy under Consecration's 288, the panel shows Seal of Wisdom
        and its Judgement, then Seal of Fury again. The plan without the switch never does."""
        wisdom = {ps.WISDOM: ps.Spell(cost=20)}
        for count, mana, seen in ((1, 200.0, True), (1, 900.0, False), (3, 900.0, False), (3, 120.0, True)):
            c = case([0] * count, mana=mana, seconds=20, **wisdom)
            c = replace(c, setup=replace(c.setup, spells={**c.setup.spells, ps.FURY: ps.Spell(cost=20)}))
            names = [n for _, n in play(c, self.menu(c)[mp.PANEL][0]).casts]
            self.assertEqual(names.count(ps.WISDOM), int(seen), (count, mana, names))
            if seen:
                after = names[names.index(ps.WISDOM) + 1:]
                self.assertEqual([n for n in after if n in (ps.JUDGE, ps.SWIFT, ps.FURY)][:2], [ps.JUDGE, ps.FURY])
            self.assertNotIn(ps.WISDOM, [n for _, n in play(c, self.menu(c)[mp.UNSWITCHED][0]).casts])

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
            (mp.HOLD, mp.LIMIT, "Consecration from 4", mp.UNSWITCHED, mp.WISDOM), mp.PANEL))
        for plan, same in shared.items():
            self.assertIs(plans[plan][0], plans[same][0])
        # Built on its own, a shared plan casts what the other casts.
        for plan in shared:
            a, b = (play(c, mp.panel(name, orders(), c.setup.spells)) for name in (plan, mp.PANEL))
            self.assertEqual((a.casts, a.threat), (b.casts, b.threat))

    def test_a_plan_that_can_differ_has_a_play_of_its_own(self):
        c = case([0] * 6, **{ps.WISDOM: ps.Spell(cost=126)})
        plans = mp.policies(orders(), c, 0.4, limits={"5+ attackers": 3}, plans=(*mp.PLANS, mp.SWITCHES, mp.JOINED))
        self.assertEqual({plan: same for plan, (_, same) in plans.items() if same != plan}, {})

    def test_wisdom_holds_its_seal_until_the_bar_is_full(self):
        c = case([0] * 2, **{ps.WISDOM: ps.Spell(cost=126)})
        names = [n for _, n in play(c, self.menu(c)[mp.WISDOM][0]).casts]
        self.assertIn(ps.WISDOM, names)
        self.assertNotIn(ps.FURY, names)


class Picks(unittest.TestCase):
    def test_the_plan_follows_the_opening_mana(self):
        c = case([0] * 6)
        plans = mp.policies(orders(), c, 0.4)
        policy = mp.Planned(plans, lambda share: mp.HOLD if share < 0.5 else mp.PANEL)
        top = c.setup.char["MANA"]
        for mana, casts in ((0.4 * top, False), (0.9 * top, True), (0.4 * top, False)):
            played = play(replace(c, start=replace(c.start, mana=mana)), policy)
            self.assertEqual(bool(grounds(played)), casts)

    def test_one_plan_is_the_installed_advice_and_a_wake_changes_nothing(self):
        for arrive in ([0], [0, 0, 5, 9, 9, 14]):
            c = case(arrive)
            plain = [play(c, ms.strategy_policy("advice", None, orders(), c, 0.4), seed) for seed in range(4)]
            policy = mp.Planned(mp.policies(orders(), c, 0.4, plans=(mp.JOINED,)), lambda share: mp.JOINED)
            for seed, a in enumerate(plain):
                for wakes in ((), (3.001,)):
                    b = play(c, policy, seed, wakes)
                    self.assertEqual((a.casts, a.threat, a.taken, a.mana_end), (b.casts, b.threat, b.taken, b.mana_end))

    def test_low_mana_calls_for_wisdom_as_soon_as_the_opening_is_over(self):
        """Nothing but the end of the opening seconds can prompt it: the Judgement of the seal you opened with is on
        cooldown and nothing else in the order can be cast."""
        only = {band: {key: ((ps.JUDGE, ps.FURY), False) for key in KEYS} for band in orders()}
        c = case([0], mana=2000.0, **{ps.WISDOM: ps.Spell(cost=126)})
        c = replace(c, start=ps.Start(mana=200.0, seal=ps.FURY, cooldowns=dict.fromkeys(ps.JUDGEMENTS, 9.0)))
        policy = mp.policies(only, c, 0.4, plans=(mp.PANEL,))[mp.PANEL][0]
        when, name = play(c, policy).casts[0]
        self.assertEqual(name, ps.WISDOM)
        self.assertAlmostEqual(when, mp.OPENING_S, 6)

    def test_a_wake_changes_nothing_in_the_panels_play(self):
        """The openings run from an empty bar to more than enough, so that ranks and Seal of Wisdom come into reach
        between two events, and the seal you open with can be judged at once or only after the opening seconds."""
        wisdom = {ps.WISDOM: ps.Spell(cost=131)}
        for arrive, mana, ready in itertools.product(([0], [0, 0, 5, 9, 9, 14]),
                                                     (0.0, 60.0, 110.0, 125.0, 133.0, 200.0, 280.0, 600.0), (0.0, 6.0)):
            start = ps.Start(mana=mana, seal=ps.FURY, cooldowns=dict.fromkeys(ps.JUDGEMENTS, ready))
            c = replace(case(arrive, mana=2000.0, **wisdom), start=start)
            menu = mp.policies(orders(), c, 0.4, plans=(mp.PANEL,))
            plain = play(c, mp.Planned(menu, lambda share: mp.PANEL))
            for wakes in ((1.37,), (3.001,), (6.83, 12.41), [k / 10 for k in range(1, 300)]):
                b = play(c, mp.Planned(menu, lambda share: mp.PANEL), wakes=wakes)
                self.assertEqual([n for _, n in plain.casts], [n for _, n in b.casts], (arrive, mana, ready, wakes[:2]))
                # A wake splits the sum of the mana regenerated, which moves a cast by a rounding error.
                for x, y in zip((*(t for t, _ in plain.casts), plain.threat, plain.mana_end),
                                (*(t for t, _ in b.casts), b.threat, b.mana_end), strict=True):
                    self.assertAlmostEqual(x, y, 6)

    def test_a_change_of_plan_adds_nothing_of_its_own(self):
        """With mana to spare, the plan without the switch to Seal of Wisdom casts what the panel shows. Taking the two
        in turn at every decision must cast the same: the reaction time and the opening stay with the pull. Another
        player's threat, slow and then fast, takes your target from you."""
        times = tuple(range(1, 31))
        rival = ps.PartyDamage(times, tuple(20.0 * t + 4000.0 * max(0, t - 12) for t in times), 60.0, 0.0)
        for arrive in ([0] * 6, [0, 0, 5, 9, 9, 14]):
            quiet = case(arrive, mana=9000.0, **{ps.WISDOM: ps.Spell(cost=126)})
            c = replace(quiet, encounter=replace(quiet.encounter, mobs=tuple(
                replace(m, rival=rival) for m in quiet.encounter.mobs)))
            plans = mp.policies(orders(), c, 0.4)
            alone = [play(c, plans[name][0]).casts for name in (mp.PANEL, mp.UNSWITCHED)]
            self.assertEqual(alone[0], alone[1])
            self.assertIsNot(plans[mp.PANEL][0], plans[mp.UNSWITCHED][0])
            turn = iter(range(10 ** 6))
            both = mp.Planned(plans, lambda share: (mp.PANEL, mp.UNSWITCHED)[next(turn) % 2], again=True)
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
                return mp.PANEL if share > 0.5 else mp.HOLD
            played = play(c, mp.Planned(plans, choose, again))
            spent[again] = len(grounds(played))
            self.assertEqual(len(asked) > 1, again)
        self.assertLess(spent[True], spent[False])
        self.assertGreater(spent[True], 0)

    def test_a_trial_does_not_depend_on_the_one_before(self):
        """A trial that never cast leaves the reaction wrapper waiting for the moment the next one starts with."""
        empty, full = case([0], mana=0.0, seconds=0.6), case([0])
        plans = mp.policies(orders(), full, 0.4)
        policy = mp.Planned(plans, lambda share: mp.PANEL)
        fresh = play(full, policy)
        self.assertEqual(play(empty, policy).casts, [])
        self.assertEqual(play(full, policy).casts, fresh.casts)


if __name__ == "__main__":
    unittest.main()
