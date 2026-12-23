"""Rules that spend long cooldowns in a carried visit (tools/cooldown_spends.py)."""
import math
import unittest
from dataclasses import replace
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model.pull_healer import Healer
from pipeline import carried_runs, run_trials, seal_planner
from test_pull_sim import SPELLS, mobs, setup
from tools import cooldown_spends as cs

ps = cs.ps
ORDERS = {band: dict.fromkeys(("threat", "speed", "sustain", "survival"), (tuple(seal_planner.ORDER), False))
          for band in cs.PACKS}
# The spells' own costs and cooldowns, so that a visit without with_cooldowns plays too.
DEFENSIVE = {ps.BULWARK: ps.Spell(cost=99, cooldown=240.0, gcd=0.0),
             ps.LAY_ON_HANDS: ps.Spell(cost=0, cooldown=1200.0, lay_on_hands=True, mana_to_target=550.0),
             ps.DIVINE_SHIELD: ps.Spell(cost=99, cooldown=240.0), ps.DIVINE_PROTECTION: ps.Spell(cost=32, cooldown=240.0),
             ps.PROTECTION: ps.Spell(cost=78, cooldown=240.0)}
SNAPSHOT = dict(
    spellbook=dict(spells=[dict(name=n, tooltip=[dict(l=n), dict(l="Instant", r=f"{s.cooldown / 60:g} min cooldown")])
                           for n, s in DEFENSIVE.items()]),
    bags=dict(consumables=[dict(name=cs.HEALING_POTION, count=3), dict(name=cs.HEALING_POTION, count=2),
                           dict(name=cs.MANA_POTION, count=5)]),
    equipped=[dict(item_id=cs.CLOUD_ITEM)])
SPENDS = cs.available(SNAPSHOT)
HEALER = Healer(start_deficit=(0.2, 0.5), size=(0.2, 0.3), heal_mana=0.1)


def pull(at, swing=600.0, n=3, seconds=30.0, boss=None, healer=HEALER, mana=2000.0, health=None, **enemy):
    """A recorded pull at epoch second `at` whose enemies hit for `swing` before armor every 2 s until they leave."""
    s = setup()
    s = replace(s, spells={**SPELLS, **DEFENSIVE})
    enc = ps.Encounter(mobs=mobs(n, swing=swing, leave=seconds, **enemy), max_seconds=seconds, healer=healer,
                       heal_per_second=0.0, top_threat_share=0.6)
    start = ps.Start(mana=mana, seal=ps.FURY, health=health or s.char["HP"])
    return carried_runs.RunPull(at=at, stamp="", index=0, zone="Test", boss=boss, setup=s, encounter=enc, start=start,
                                casts=[], recorded=[], recorded_encounter=enc, recorded_start=start, seconds=seconds,
                                mana_start=mana, mana_end=None)


def visit(*pulls):
    return cs.Visit("Test", list(pulls))


def always(name, **kw):
    return cs.Rule(name, (SPENDS[name].levels[0],) * 3, **kw)


def uses(played, start):
    """[(epoch second, name)] of every use in a played visit."""
    return [(p.at + t, name) for p, outcome in zip(start.pulls, played) for t, name, _ in outcome.uses]


class Plain(unittest.TestCase):
    def same(self, a, b):
        """Two plays of a visit agree. Mana and health add up in other steps when the clock stops elsewhere, so their
        last digits may differ."""
        for one, two in zip(a, b, strict=True):
            self.assertEqual((one.died, [u[1:] for u in one.uses]), (two.died, [u[1:] for u in two.uses]))
            numbers = [(*o._replace(uses=()), *(u[0] for u in o.uses)) for o in (one, two)]
            for x, y in zip(*([n for n in row if n != ()] for row in numbers), strict=True):
                self.assertAlmostEqual(x, y, delta=1e-9 * (1 + abs(x)))

    def setUp(self):
        self.visit = visit(*(pull(60.0 * i, swing=300.0 + 250 * i, boss="Boss" if i == 2 else None) for i in range(5)))

    def compare(self, rules):
        expected = run_trials.play(self.visit.pulls, ORDERS, 3, 11, self.visit.outside)
        for k, total in enumerate(expected):
            got = cs.play(self.visit, ORDERS, rules, SPENDS, k, seed=11)
            self.assertEqual(sum(o.cost for o in got), total["survival"])
            self.assertEqual(sum(o.threat for o in got), total["threat"])
            self.assertEqual(sum(o.taken for o in got), total["taken"])
            self.assertEqual(sum(o.died for o in got), total["deaths"])
            self.assertAlmostEqual(sum(o.opening for o in got) / 5, total["opening"])
        return expected

    def test_without_rules_a_visit_is_the_plain_carried_replay(self):
        with mock.patch.object(carried_runs, "LADDER", ()):
            plain = self.compare(())
        # The same visit with the ladder differs, so the comparison above is not empty.
        ladder = run_trials.play(self.visit.pulls, ORDERS, 3, 11, self.visit.outside)
        self.assertNotEqual([t["survival"] for t in plain], [t["survival"] for t in ladder])

    def test_the_ladders_rules_play_as_the_installed_ladder(self):
        self.compare(cs.ladder().values())

    def test_an_unrelated_wake_changes_nothing(self):
        rules = [cs.ladder()[ps.BULWARK], always(cs.CLOUD), always(cs.HEALING_POTION)]
        expected = [cs.play(self.visit, ORDERS, rules, SPENDS, k) for k in range(2)]

        class Restless(cs.Planner):
            due = 0.0

            def __call__(self, sim):
                if sim.now >= self.due:
                    self.due = sim.now + 0.0917
                    sim.wake_at(self.due)
                super().__call__(sim)
        with mock.patch.object(cs, "Planner", Restless):
            for k in range(2):
                self.same(cs.play(self.visit, ORDERS, rules, SPENDS, k), expected[k])

    def test_watching_a_signal_changes_nothing(self):
        for name in (ps.BULWARK, cs.MANA_POTION, cs.CLOUD):
            for i, p in enumerate(self.visit.pulls):
                played = [cs.play_pull(p, p.start, cs.policy(p, i, ORDERS, cs.ladder().values(), SPENDS, watch=watch), 5)
                          for watch in (None, SPENDS[name])]
                self.same(*([outcome] for outcome, _ in played))
                self.assertAlmostEqual(played[0][1].mana, played[1][1].mana)


class Pairs(unittest.TestCase):
    def test_two_rules_meet_the_same_dice_until_one_of_them_spends(self):
        # Only the fourth pull is dangerous enough for either rule.
        v = visit(*(pull(60.0 * i, swing=900.0 if i == 3 else 80.0) for i in range(5)))
        for k in range(3):
            never = cs.play(v, ORDERS, (), SPENDS, k)
            spent = cs.play(v, ORDERS, [cs.Rule(ps.BULWARK, (0.7,) * 3)], SPENDS, k)
            self.assertEqual([len(o.uses) for o in spent], [0, 0, 0, 1, 0])
            self.assertEqual(never[:3], spent[:3])
            self.assertLess(spent[3].taken, never[3].taken)
            again = cs.play(v, ORDERS, [cs.Rule(ps.BULWARK, (0.7,) * 3)], SPENDS, k)
            self.assertEqual(spent, again)
        self.assertNotEqual(cs.play(v, ORDERS, (), SPENDS, 0), cs.play(v, ORDERS, (), SPENDS, 1))

    def test_later_pulls_change_nothing_before_them(self):
        rules = [cs.Rule(n, (0.8, 0.8, 0.8)) for n in (ps.BULWARK, ps.LAY_ON_HANDS, cs.HEALING_POTION)]
        first = [pull(60.0 * i) for i in range(3)]
        calm = visit(*first, *(pull(60.0 * i, swing=1.0) for i in (3, 4)))
        deadly = visit(*first, *(pull(60.0 * i, swing=5000.0, boss="Boss") for i in (3, 4)))
        a, b = (cs.play(v, ORDERS, rules, SPENDS, 1) for v in (calm, deadly))
        self.assertTrue(any(o.uses for o in a[:3]))
        self.assertEqual(a[:3], b[:3])
        self.assertNotEqual(a[3:], b[3:])


class Recharge(unittest.TestCase):
    def test_nothing_is_used_twice_within_its_recharge(self):
        v = visit(*(pull(45.0 * i, swing=250.0, mana=600.0) for i in range(60)))
        for name in cs.ORDER:
            with self.subTest(name):
                spend = replace(SPENDS[name], stock=None)
                times = [t for t, _ in uses(cs.play(v, ORDERS, [always(name)], {name: spend}, 0), v)]
                self.assertGreaterEqual(len(times), 3)
                self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), spend.cooldown - 1e-6)
                # The rule spends at the first chance after the recharge: the next pull starts within 45 seconds.
                self.assertLess(max(b - a for a, b in zip(times, times[1:])), spend.cooldown + 46)

    def test_forbearance_blocks_the_four_spells_that_leave_it_and_nothing_else(self):
        v = visit(*(pull(45.0 * i, swing=250.0, mana=2000.0) for i in range(24)))
        played = uses(cs.play(v, ORDERS, [always(n) for n in cs.ORDER], SPENDS, 0), v)
        blocked = [t for t, name in played if name in ps.FORBEARANCE_SPELLS]
        self.assertEqual({name for _, name in played if name in ps.FORBEARANCE_SPELLS}, set(ps.FORBEARANCE_SPELLS))
        self.assertGreaterEqual(min(b - a for a, b in zip(blocked, blocked[1:])), ps.FORBEARANCE_SECONDS - 1e-6)
        free = [t for t, name in played if name in (ps.LAY_ON_HANDS, cs.HEALING_POTION, cs.CLOUD)]
        self.assertTrue(any(0 < t - at < ps.FORBEARANCE_SECONDS for t in free for at in blocked))

    def test_the_potions_share_a_cooldown_and_run_out(self):
        v = visit(*(pull(45.0 * i, swing=250.0, mana=600.0) for i in range(60)))
        played = uses(cs.play(v, ORDERS, [always(cs.HEALING_POTION), always(cs.MANA_POTION)], SPENDS, 0), v)
        times = [t for t, _ in played]
        self.assertGreaterEqual(min(b - a for a, b in zip(times, times[1:])), 120.0 - 1e-6)
        self.assertEqual([name for _, name in played].count(cs.HEALING_POTION), 5)
        self.assertEqual([name for _, name in played].count(cs.MANA_POTION), 5)


class Rules(unittest.TestCase):
    def first(self, rules, pulls, trial=0):
        return [[(name, t) for t, name, _ in o.uses] for o in cs.play(visit(*pulls), ORDERS, rules, SPENDS, trial)]

    def test_a_rule_can_be_kept_for_bosses(self):
        pulls = [pull(0.0), pull(300.0, boss="Boss"), pull(600.0)]
        names = [[n for n, _ in o] for o in self.first([always(ps.BULWARK, where="boss")], pulls)]
        self.assertEqual(names, [[], [ps.BULWARK], []])

    def test_each_band_has_its_own_limit(self):
        pulls = [pull(0.0, n=1), pull(300.0, n=3), pull(600.0, n=5)]
        for limits, expected in (((2.0, None, None), [1, 0, 0]), ((None, 2.0, None), [0, 1, 0]),
                                 ((None, None, 2.0), [0, 0, 1])):
            self.assertEqual([len(o) for o in self.first([cs.Rule(ps.BULWARK, limits)], pulls)], expected)

    def test_boss_bands_and_the_number_of_attackers(self):
        for signal, banding, cases in (
                ("health", "attackers", {(1, True): 0, (2, False): 1, (4, True): 1, (5, False): 2, (9, True): 2}),
                ("mana", "boss", {(1, True): 0, (9, True): 0, (1, False): 1, (4, False): 1, (5, False): 2}),
                ("attackers", "attackers", {(1, True): 0, (9, False): 0}),
                ("attackers", "boss", {(9, True): 0, (9, False): 1})):
            for (engaged, boss), band in cases.items():
                self.assertEqual(cs.band_index(signal, banding, engaged, boss), band)
                self.assertLess(band, len(cs.bands(signal, banding)))
        pulls = [pull(0.0, n=2), pull(700.0, n=4)]
        self.assertEqual([len(o) for o in self.first([cs.Rule(cs.CLOUD, (3,))], pulls)], [0, 1])

    def test_a_spell_waits_for_another_only_while_that_one_has_a_rule_here(self):
        waits = replace(always(ps.DIVINE_SHIELD), after=(ps.LAY_ON_HANDS,))
        hands = cs.Rule(ps.LAY_ON_HANDS, (0.5,) * 3)
        calm = [pull(0.0, swing=1.0)]
        self.assertEqual(self.first([hands, waits], calm), [[]])
        self.assertEqual([n for n, _ in self.first([waits], calm)[0]], [ps.DIVINE_SHIELD])
        self.assertEqual([n for n, _ in self.first([replace(hands, where="boss"), waits], calm)[0]], [ps.DIVINE_SHIELD])

    def test_a_plan_spends_at_its_seconds(self):
        plan = cs.Planned(ps.BULWARK, {0: (7.25,), 2: (3.5,)})
        got = self.first([plan], [pull(0.0), pull(300.0), pull(600.0)])
        self.assertEqual([[round(t, 6) for _, t in o] for o in got], [[7.25], [], [3.5]])
        # The recharge refuses a use that comes too soon, and the plan drops it.
        got = self.first([cs.Planned(ps.BULWARK, {0: (7.25,), 1: (3.5,)})], [pull(0.0), pull(60.0)])
        self.assertEqual([len(o) for o in got], [1, 0])

    def test_a_reaction_time_passes_first(self):
        (name, t), = self.first([always(ps.BULWARK)], [pull(0.0, arrive=2.0)])[0]
        self.assertAlmostEqual(t, 2.0 + ps.REACTION)


class Effects(unittest.TestCase):
    def outcome(self, rules, p, seed=0):
        return cs.play_pull(p, p.start, cs.policy(p, 0, ORDERS, rules, SPENDS), seed)[0]

    def test_the_cloud_hits_four_enemies_and_trolls_twice(self):
        calm = dict(swing=0.0, healer=None)
        troll = min(cs.trolls())
        never = self.outcome((), pull(0.0, n=6, **calm))
        spent = self.outcome([always(cs.CLOUD)], pull(0.0, n=6, **calm))
        self.assertAlmostEqual(spent.dealt - never.dealt, 4 * 10 * 140.0)
        self.assertAlmostEqual(spent.threat - never.threat, 4 * 10 * 140.0 * run_threat(pull(0.0)))
        spent = self.outcome([always(cs.CLOUD)], pull(0.0, n=2, creature_id=troll, **calm))
        self.assertAlmostEqual(spent.dealt - self.outcome((), pull(0.0, n=2, **calm)).dealt, 2 * 10 * 280.0)
        # Eight seconds of a pull hold three ticks after the half second of reaction.
        short = pull(0.0, n=1, seconds=8.0, **calm)
        self.assertAlmostEqual(self.outcome([always(cs.CLOUD)], short).dealt - self.outcome((), short).dealt, 3 * 140.0)

    def test_the_potions_restore_what_their_tooltips_say(self):
        hurt = pull(0.0, swing=0.0, healer=None, health=500.0, seconds=5.0)
        sim = ps.Pull(hurt.setup, hurt.encounter, hurt.start, cs.policy(hurt, 0, ORDERS, [always(cs.HEALING_POTION)], SPENDS))
        sim.run()
        self.assertAlmostEqual(sim.health, 1500.0)
        dry = pull(0.0, swing=0.0, healer=None, mana=100.0, seconds=5.0)
        sim = ps.Pull(dry.setup, dry.encounter, dry.start, cs.policy(dry, 0, ORDERS, [always(cs.MANA_POTION)], SPENDS))
        self.assertAlmostEqual(sim.run().mana_gained["events"], 1200.0)

    def test_an_immunity_costs_the_group_what_the_enemies_turn_on_it(self):
        p = pull(0.0, swing=200.0, n=3, seconds=30.0)
        for name in ps.IMMUNITY:
            got = self.outcome([always(name)], p)
            seconds = ps.IMMUNITY[name][0]
            rate = cs.survival_cost.group_swing_rate(p.encounter)
            most = cs.survival_cost.TAKEN_RATE * 3 * seconds * rate / p.setup.char["HP"]
            self.assertGreater(got.turned, 0.0)
            self.assertLessEqual(got.turned, most + 1e-9)
        self.assertEqual(self.outcome([always(ps.BULWARK)], p).turned, 0.0)
        # A window that outlasts the pull counts to the end of the pull.
        short = pull(0.0, swing=200.0, n=3, seconds=4.0)
        self.assertGreater(self.outcome([always(ps.DIVINE_SHIELD)], short).turned, 0.0)

    def test_a_death_costs_the_same_without_a_modeled_healer(self):
        dead = self.outcome((), pull(0.0, swing=5000.0, healer=None))
        self.assertTrue(dead.died)
        self.assertEqual(dead.low, 0.0)
        self.assertGreater(dead.cost, cs.survival_cost.DEATH_COST + cs.survival_cost.LOWEST_RATE)


def run_threat(p):
    """Threat per point of Nature damage under Righteous Fury."""
    sim = ps.Pull(p.setup, p.encounter, p.start)
    return sim.mult["item"]


class Kit(unittest.TestCase):
    def test_cooldowns_come_from_the_tooltips_and_potions_from_the_bags(self):
        self.assertEqual({n: s.cooldown for n, s in SPENDS.items()},
                         {**{n: s.cooldown for n, s in DEFENSIVE.items()}, cs.HEALING_POTION: 120, cs.MANA_POTION: 120,
                          cs.CLOUD: 600.0})
        self.assertEqual((SPENDS[cs.HEALING_POTION].stock, SPENDS[cs.MANA_POTION].stock), (5, 5))
        self.assertEqual((SPENDS[cs.HEALING_POTION].heal, SPENDS[cs.MANA_POTION].mana), (1000, 1200))
        self.assertEqual(cs.available({}), {})
        self.assertEqual(list(cs.available(dict(bags=dict(gear=[dict(item_id=cs.CLOUD_ITEM)])))), [cs.CLOUD])

    def test_the_answer_uses_todays_cooldowns(self):
        spends = {ps.DIVINE_SHIELD: cs.Spend(ps.DIVINE_SHIELD, cooldown=33.0)}
        v = cs.with_cooldowns(visit(pull(0.0)), spends)
        self.assertEqual(v.pulls[0].setup.spells[ps.DIVINE_SHIELD].cooldown, 33.0)
        self.assertEqual(v.pulls[0].setup.spells[ps.BULWARK].cooldown, 240.0)

    def test_the_habit_saves_all_but_bulwark_for_bosses(self):
        habit = cs.habit()
        self.assertEqual({n: r.where for n, r in habit.items()},
                         {ps.BULWARK: None, ps.LAY_ON_HANDS: "boss", ps.DIVINE_SHIELD: "boss", cs.CLOUD: "boss"})
        self.assertEqual(habit[ps.BULWARK], cs.ladder()[ps.BULWARK])
        self.assertTrue(all(math.isclose(r.limits[0], share) for (_, share, _), r in
                            zip(carried_runs.LADDER, cs.ladder().values())))


if __name__ == "__main__":
    unittest.main()
