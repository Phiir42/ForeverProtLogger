"""Casts before the pull and orders for a boss with adds (research/openers.py, research/whole_openers.py)."""
import math
import unittest
from dataclasses import replace
from types import SimpleNamespace

import checkout_paths  # noqa: F401
from test_pull_sim import mobs, setup

from pipeline import carried_runs as wr
from pipeline import creature_targets
from pipeline import run_trials as rt
from research import openers, whole_openers

ps = wr.ps
SAME = (ps.JUDGE, ps.STRIKE)
ORDERS = {key: {name: (SAME, False) for name in ("threat", "speed", "sustain", "survival")} for key in rt.KEYS}


def pull(at=0.0, count=1, boss=None, seconds=20.0, **start):
    s = setup()
    enc = ps.Encounter(mobs=mobs(count, swing_times=(), leave=seconds), max_seconds=seconds, no_melee=((0, seconds),))
    first = ps.Start(**{**dict(mana=1000.0, seal=ps.FURY), **start})
    return wr.RunPull(at=at, stamp="", index=0, zone="Test", boss=boss, setup=s, encounter=enc, start=first, casts=[],
                      recorded=[], recorded_encounter=enc, recorded_start=first, seconds=seconds, mana_start=1000.0,
                      mana_end=None, between=(), spent_before=-math.inf)


class CastsBefore(unittest.TestCase):
    def test_a_cast_pays_its_mana_and_the_rest_of_its_times_run_into_the_pull(self):
        p = pull()
        start = openers.opened(p.start, p.setup, shield=1.0)
        spell = p.setup.spells[ps.SHIELD]
        self.assertEqual(start.mana, 1000.0 - spell.cost)
        self.assertEqual(start.cooldowns[ps.SHIELD], spell.cooldown - 1.0)
        self.assertEqual(start.shield_left, p.setup.shield_seconds - 1.0)
        self.assertAlmostEqual(start.gcd_left, openers.GCD - 1.0)
        self.assertEqual(start.since_spend, 1.0)

    def test_no_cast_without_the_mana(self):
        p = pull(mana=100.0)
        self.assertEqual(openers.opened(p.start, p.setup, shield=1.0), p.start)

    def test_no_cast_while_it_is_up_cooling_down_or_the_pull_before_still_runs(self):
        cast = whole_openers.opened(pull(), pull().start, (1.5, None))
        self.assertGreater(cast.shield_left, 0)
        for start in (dict(shield_left=4.0, shield_charges=2), dict(cooldowns={ps.SHIELD: 3.0})):
            p = pull(**start)
            self.assertEqual(whole_openers.opened(p, p.start, (1.5, None)), p.start)
        p = pull(at=100.0)
        for carry in (wr.Carry(mana=0.0, ended=99.0), wr.Carry(mana=0.0, ended=50.0, ready={ps.SHIELD: 99.0})):
            self.assertEqual(whole_openers.opened(p, p.start, (1.5, None), carry), p.start)


class BossWithAdds(unittest.TestCase):
    def test_the_order_follows_the_number_of_enemies_on_you(self):
        said = []
        ways = [(least, lambda sim, least=least: said.append(least)) for least in (5, 2, 0)]
        for engaged in (0, 1, 2, 4, 5, 9):
            openers.ByCount(ways)(SimpleNamespace(engaged=engaged))
        self.assertEqual(said, [0, 0, 2, 2, 5, 5])

    def test_the_installed_way_takes_the_order_for_five_and_equals_any_order_when_all_are_the_same(self):
        run = [pull(count=6, boss="Boss")]
        many = {name: ((ps.GROUND,), False) for name in ORDERS[rt.KEYS[2]]}
        for orders, same in ((ORDERS, True), ({**ORDERS, rt.KEYS[2]: many}, False)):
            ways = whole_openers.arms(orders)
            installed, boss = (whole_openers.play(run, orders, ways[name], 1, 0, (0.0, 0.0))[0]
                               for name in (whole_openers.BASE, "Boss with adds: boss order throughout"))
            self.assertEqual(installed == boss, same)
            self.assertEqual(installed[whole_openers.ADDS]["threat"], installed["all"]["threat"])

    def test_a_candidate_order_is_played_only_where_its_band_is_shown(self):
        tried = whole_openers.order_arms(ORDERS, dict.fromkeys([*SAME, ps.GROUND, ps.SHIELD]))
        few = [arm for name, (arm, _) in tried.items() if name.startswith(rt.KEYS[1])]
        self.assertGreater(len(few), 1)
        for replaced in few:
            self.assertEqual(set(replaced), set(rt.KEYS[:3]))
            ways = dict(replaced[rt.KEYS[2]][1])
            self.assertEqual((ways[5], ways[0]), (rt.KEYS[2], rt.KEYS[0]))
            self.assertIsInstance(ways[2], tuple)

    def test_a_lower_rank_takes_the_place_of_the_full_rank(self):
        low = f"{ps.GROUND} (Rank 1)"
        many = {name: ((ps.JUDGE, ps.GROUND, ps.STRIKE), False) for name in ORDERS[rt.KEYS[2]]}
        spells = {**pull().setup.spells, low: ps.Spell(cost=120, cooldown=8.0, family=ps.GROUND)}
        tried = whole_openers.rank_arms({**ORDERS, rt.KEYS[2]: many}, spells)
        ways = dict(tried[f"{rt.KEYS[2]}: {low} instead of the full rank"][0][rt.KEYS[2]][1])
        self.assertEqual(ways, {5: ((ps.JUDGE, low, ps.STRIKE), False), 2: rt.KEYS[1], 0: rt.KEYS[0]})
        ways = dict(tried[f"{rt.KEYS[1]}: {low} last"][0][rt.KEYS[1]][1])
        self.assertEqual(ways[2], ((*SAME, low), False))

    def test_exorcism_is_cast_only_in_its_arm_and_only_on_undead(self):
        spell = ps.Spell(cost=100, cooldown=15.0, holy_range=(100, 100))
        run = [pull(count=2), pull(at=60.0, count=3)]
        undead = next(k for k, v in creature_targets.creature_types().items() if v == "Undead")
        self.assertIsNone(whole_openers.with_undead(run, spell))
        first = run[0].encounter
        run[0].encounter = replace(first, mobs=(replace(first.mobs[0], guid=f"Creature-0-1-1-1-{undead}-0000000001"), *first.mobs[1:]))
        typed = whole_openers.with_undead(run, spell)
        self.assertEqual([m.creature_type for p in typed for m in p.encounter.mobs], ["Undead", *4 * [None]])
        every = whole_openers.with_undead(run, spell, every=True)
        self.assertEqual([m.creature_type for p in every for m in p.encounter.mobs], [*2 * ["Undead"], *3 * [None]])
        orders, ways = whole_openers.exorcism_arms(ORDERS, {rt.KEYS[0]: "early"})
        self.assertEqual(orders[rt.KEYS[0]]["threat"][0], (ps.JUDGE, ps.EXORCISM, ps.STRIKE))
        name = f"{rt.KEYS[1]}: Exorcism last"
        self.assertEqual(orders[name]["threat"][0], (*SAME, ps.EXORCISM))
        self.assertNotIn(f"{rt.KEYS[1]}: Exorcism left out", ways)
        # Enemies that arrive together are counted one after the other, so an early place for one enemy would cast it too.
        orders, ways = whole_openers.exorcism_arms(ORDERS, {})
        known = {}
        base, last = (whole_openers.play(every, orders, ways[arm], 1, 0, (0.0, 0.0), known)[0]["all"]
                      for arm in (whole_openers.BASE, name))
        self.assertGreater(last["dealt"], base["dealt"])

    def test_the_peak_keeps_the_order_of_the_largest_number(self):
        said = []
        way = whole_openers.ByPeak([(least, lambda sim, least=least: said.append(least)) for least in (5, 2, 0)])
        for sim in (SimpleNamespace(), SimpleNamespace()):
            for sim.engaged in (1, 3, 6, 2, 1):
                way(sim)
        self.assertEqual(said, 2 * [0, 2, 5, 5, 5])

    def test_one_order_throughout_is_what_run_orders_plays(self):
        run = [pull(count=1, boss="Boss"), pull(at=60.0, count=3), pull(at=90.0, count=6),
               pull(at=130.0, count=2, boss="Boss")]
        orders = {**ORDERS, rt.KEYS[1]: {name: ((ps.GROUND,), False) for name in ORDERS[rt.KEYS[1]]}}
        known = {}
        ways = whole_openers.arms(orders)
        whole_openers.play(run, orders, ways[whole_openers.BASE], 2, 5, (0.0, 0.0), known)
        mine = whole_openers.play(run, orders, ways["One order throughout: every pull"], 2, 5, (0.0, 0.0), known)
        theirs = rt.play(run, orders, 2, 5, (0.0, 0.0))
        for a, b in zip(mine, theirs, strict=True):
            for field in whole_openers.FIELDS:
                self.assertAlmostEqual(a["all"][field], b[field])


if __name__ == "__main__":
    unittest.main()
