"""The order choice from all recorded pulls, on synthetic history and a hand-built character."""
import math
import unittest

import checkout_paths  # noqa: F401
import rotation_cumulative as rc
from rotation_search import Action, RotationRules


def row(profile, level, seconds=30, mobs=3, t0=0, mana=1500, end=900, cap=2000, raw=200):
    enemies = [dict(life=seconds)] * mobs
    return dict(profile=profile, level=level, seconds=seconds, enemies=enemies, t0=t0, mana=mana, end=end, cap=cap,
                swings=round(seconds * mobs / 3), raw=raw, boss_exclusion=None)


def rules(mobs, enemy):
    """Holy Shield prevents damage and is cheap threat on packs; Consecration scales with enemies."""
    actions = {rc.JUDGE: Action(60, cooldown=8, gcd=False, threat=400, crusader_threat=200, requires_target=True),
               rc.SWIFT: Action(0, cooldown=30, gcd=False, threat=400, crusader_threat=200, requires_target=True),
               rc.STRIKE: Action(15, cooldown=6, threat=300, crusader_threat=250, requires_target=True),
               rc.SHIELD: Action(135, cooldown=10),
               rc.FURY: Action(120, seal=rc.FURY),
               rc.CRUSADER: Action(110, seal=rc.CRUSADER),
               rc.GROUND: Action(290, cooldown=8)}
    return RotationRules(4000, actions, base_threat_per_second=50, base_mana_per_second=5,
                         base_damage_per_second=60 * mobs, fury_threat_per_second=30,
                         crusader_fury_threat_per_second=15,
                         shield_charges=4, shield_procs_per_second=.13 * mobs, shield_threat_per_proc=300,
                         shield_prevention_per_proc=35, consecration_threat_per_tick=45 * mobs,
                         melee_swing_seconds=2)


class Weights(unittest.TestCase):
    def test_named_lifetimes_exclude_missing_deaths_and_weight_by_level(self):
        old = dict(row("Solo", 20), enemies=[dict(name="A", life=3)] * 2)
        new = dict(row("2–4", 47), enemies=[dict(name="A", life=15), dict(name="B", life=None),
                                          dict(name="C", life=0), dict(name="D", life=32)])
        self.assertEqual(rc.lifetimes({"a": dict(rows=[old]), "b": dict(rows=[new])}, 49),
                         {"A": dict(seconds=15 * rc.ALONE_RATIO, kills=3, alone=0),
                          "C": dict(seconds=0, kills=1, alone=0)})

    def test_a_kill_alone_sets_the_lifetime_and_a_killing_blow_stands_for_a_missing_death(self):
        # health_events rows: seconds, critical, amount, overkill (-1 on a hit that does not kill)
        blow = dict(name="A", life=None, first=1.0, health_events=[[4.0, False, 50, -1], [10.5, False, 80, 3]])
        alone = dict(row("Solo", 49, seconds=10, mobs=1), enemies=[blow])
        pack = dict(row("2–4", 49), enemies=[dict(name="A", life=25), dict(name="B", life=20)])
        self.assertEqual(rc.death_time(blow), 9.5)
        self.assertIsNone(rc.death_time(dict(blow, health_events=[[4.0, False, 50, -1]])))
        self.assertIsNone(rc.death_time(dict(blow, health_events=[[4.0, False, 50, 0], [10.5, False, 80, 3]])))
        self.assertEqual(rc.lifetimes({"a": dict(rows=[alone, pack])}, 49),
                         {"A": dict(seconds=9.5, kills=2, alone=1), "B": dict(seconds=20 * rc.ALONE_RATIO, kills=1,
                                                                           alone=0)})

    def test_a_later_run_of_a_low_dungeon_is_left_out(self):
        sessions = {"a": dict(rows=[row("5+", 20)] * 3), "b": dict(rows=[row("5+", 45)] * 3),
                    "c": dict(rows=[row("5+", 20)] * 3)}
        weighted = rc.weigh(sessions, 49)
        self.assertEqual([r["level"] for _, r in weighted], [20] * 3 + [45] * 3)
        self.assertLess(weighted[0][0], weighted[-1][0])

    def test_rows_without_an_enemy_level_are_not_used(self):
        self.assertEqual(rc.weigh({"a": dict(rows=[row("Solo", None)])}, 49), [])

    def test_the_enemy_comes_from_the_nearest_levels_and_shapes_from_every_pull(self):
        old = [row("2–4", 20, seconds=10, raw=50)] * 40
        new = [row("2–4", 45, seconds=40, raw=250)] * 10
        summary = rc.summarize(rc.weigh({"a": dict(rows=old), "b": dict(rows=new)}, 47), 47)["2-4 attackers"]
        self.assertEqual(summary["fight"]["MOB_RAW_HIT"], 250)
        self.assertEqual(summary["fight"]["MOB_LVL"], 45)
        self.assertEqual({s["seconds"] for s in summary["shapes"]}, {10, 40})

    def test_pulls_that_carry_their_enemies_come_from_the_nearest_levels(self):
        old = [dict(row("2–4", 20, seconds=10, raw=50), roster=[])] * 40
        new = [dict(row("2–4", 45, seconds=40, raw=250), roster=[])] * 10
        weighted = rc.weigh({"a": dict(rows=old), "b": dict(rows=new)}, 47)
        self.assertEqual({s["seconds"] for s in rc.summarize(weighted, 47)["2-4 attackers"]["shapes"]}, {40})
        every = rc.summarize(weighted, 47, every_pull=True)["2-4 attackers"]
        self.assertEqual({s["seconds"] for s in every["shapes"]}, {10, 40})
        self.assertEqual(rc.near_levels([]), [])

    def test_a_pull_recorded_at_a_lower_level_has_its_enemies_lifted_to_the_current_level(self):
        enemy = dict(level=44, raw=200, swing_bases=[None, 180], other=[[3.0, 100]], damage=380, peak=200, hp=5000,
                     kind=dict(hit=210, speed=2.0))
        rows = [dict(row("2–4", 44, seconds=30, raw=200), roster=[enemy])] * 10
        weighted = rc.weigh({"a": dict(rows=rows)}, 50)
        self.assertEqual({r["level_shift"] for _, r in weighted}, {4})
        summary = rc.summarize(weighted, 50)["2-4 attackers"]
        grow = math.exp(4 * rc.HIT_PER_LEVEL)
        self.assertAlmostEqual(summary["fight"]["MOB_RAW_HIT"], 200 * grow)
        lifted = summary["shapes"][0]["roster"][0]
        self.assertEqual((lifted["level"], lifted["hp"]), (48, 5000))
        self.assertAlmostEqual(lifted["raw"], 200 * grow)
        self.assertEqual(lifted["swing_bases"][0], None)
        self.assertAlmostEqual(lifted["swing_bases"][1], 180 * grow)
        self.assertAlmostEqual(lifted["other"][0][1], 100 * grow)
        self.assertAlmostEqual(lifted["kind"]["hit"], 210 * grow)
        self.assertEqual(enemy["raw"], 200)                 # the recorded enemy is left as it was
        at_level = rc.weigh({"a": dict(rows=rows)}, 46)
        self.assertEqual(rc.summarize(at_level, 46)["2-4 attackers"]["shapes"][0]["roster"][0], enemy)

    def test_a_band_with_too_few_pulls_is_absent(self):
        self.assertEqual(rc.summarize(rc.weigh({"a": dict(rows=[row("Solo", 47)] * 2)}, 49), 49), {})

    def test_carry_is_the_slope_between_consecutive_pulls(self):
        rows = [row("Solo", 47, t0=i, end=200 * (i % 5), mana=1000 + 100 * ((i - 1) % 5)) for i in range(40)]
        self.assertAlmostEqual(rc.carry({"a": dict(rows=rows)}), .5, places=2)


class Choice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rows = ([row("Solo", 47, seconds=10, mobs=1)] * 10 + [row("2–4", 47, seconds=30, mobs=3)] * 10
                + [row("5+", 47, seconds=50, mobs=6)] * 10 + [row("Boss", 47, seconds=40, mobs=1)] * 10)
        # Half of what a pull leaves is there at the next pull's start.
        rows = [dict(r, t0=i, end=200 * (i % 5), mana=1000 + 100 * ((i - 1) % 5)) for i, r in enumerate(rows)]
        cls.result = rc.build({"a": dict(rows=rows)}, 49, rules)

    def test_every_band_keeps_holy_shield_and_passes_the_consistency_check(self):
        self.assertEqual(set(self.result["bands"]), set(rc.BANDS))
        for name, band in self.result["bands"].items():
            self.assertIn(rc.SHIELD, band["choice"]["priority"], name)
            self.assertEqual(band["faults"], [], name)

    def test_only_the_boss_band_opens_with_crusader_and_fury_follows_the_first_judgement(self):
        for name, band in self.result["bands"].items():
            order = band["choice"]["priority"]
            if name == "Single boss":
                self.assertFalse(band["without"][rc.CRUSADER]["crusader"])
                self.assertEqual(band["without"][rc.CRUSADER]["priority"], order[1:])
                self.assertEqual(order[:4], [rc.CRUSADER, rc.JUDGE, rc.FURY, rc.SWIFT])
            else:
                self.assertNotIn(rc.CRUSADER, order)

    def test_consecration_is_dropped_where_it_returns_less_than_unspent_mana(self):
        self.assertGreater(self.result["mana_value"], 0)
        self.assertNotIn(rc.GROUND, self.result["bands"]["1 attacker"]["choice"]["priority"])
        self.assertIn(rc.GROUND, self.result["bands"]["5+ attackers"]["choice"]["priority"])

    def test_a_tie_keeps_the_ability(self):
        band = rc.Band("5+ attackers", dict(shapes=[dict(seconds=30, mobs=5, start=1.0)], fight={}), rules)
        rows = {True: dict(threat=100.5, taken=50.0, spend=0), False: dict(threat=101.0, taken=49.9, spend=0)}
        band.total = lambda names, reserve=False, crusader=False: dict(
            rows[rc.STRIKE in names], priority=names, reserve=reserve, crusader=crusader)
        self.assertIn(rc.STRIKE, band.choose(0)[0]["priority"])

    def test_an_ability_just_past_the_limit_is_kept(self):
        # The 5+ band on 13 December: the least-damage order took 73.99 per second, the best order without Holy
        # Strike 75.34 (+1.8%) and the same order with it 75.78 (+2.4%, 0.6% above the one without).
        band = rc.Band("5+ attackers", dict(shapes=[dict(seconds=30, mobs=5, start=1.0)], fight={}), rules)

        def total(names, reserve=False, crusader=False):
            if rc.STRIKE in names:
                row = dict(threat=516.5, taken=75.78, spend=0)
            elif names[2] == rc.SHIELD:
                row = dict(threat=498.8, taken=75.34, spend=0)
            else:
                row = dict(threat=450.0, taken=73.99, spend=0)
            return dict(row, priority=names, reserve=reserve, crusader=crusader)
        band.total = total
        self.assertIn(rc.STRIKE, band.choose(0)[0]["priority"])

    def test_an_ability_that_costs_more_damage_than_the_limit_is_dropped(self):
        band = rc.Band("5+ attackers", dict(shapes=[dict(seconds=30, mobs=5, start=1.0)], fight={}), rules)
        rows = {True: dict(threat=520.0, taken=77.5, spend=0), False: dict(threat=500.0, taken=75.0, spend=0)}
        band.total = lambda names, reserve=False, crusader=False: dict(
            rows[rc.STRIKE in names], priority=names, reserve=reserve, crusader=crusader)
        self.assertNotIn(rc.STRIKE, band.choose(0)[0]["priority"])

    def test_adding_strike_must_not_make_ground_fail_its_removal_check(self):
        band = rc.Band("5+ attackers", dict(shapes=[dict(seconds=30, mobs=5, start=1.0)], fight={}), rules)

        def total(names, reserve=False, crusader=False):
            # The highest threat extension passes the Strike check alone. Moving
            # Consecration after Holy Shield keeps both reductions within 2%.
            if rc.GROUND not in names:
                taken, threat = (73.54, 460) if rc.STRIKE in names else (73.21, 440)
            elif rc.STRIKE not in names:
                taken, threat = 74.45, 515
            elif names.index(rc.GROUND) < names.index(rc.SHIELD):
                taken, threat = 75.25, 532
            else:
                taken, threat = 74.86, 531
            return dict(taken=taken, threat=threat, spend=0, priority=names, reserve=reserve, crusader=crusader)

        band.total = total
        best, rows, _ = band.choose(0)
        self.assertEqual(best["threat"], 531)
        without = {n: band.without(best, n) for n in (rc.GROUND, rc.STRIKE)}
        self.assertEqual(rc.faults(best, without, band.at(1).actions, 0), [])
        self.assertEqual(len(rows), 68)

    def test_dropping_holy_shield_raises_damage_taken(self):
        for band in self.result["bands"].values():
            self.assertGreater(band["without"][rc.SHIELD]["taken"], band["choice"]["taken"])

    def test_a_contradicting_order_is_reported(self):
        best = dict(priority=[rc.JUDGE, rc.GROUND], threat=100, taken=50, spend=500)
        without = {rc.GROUND: dict(threat=99, taken=50, spend=100)}
        found = rc.faults(best, without, {rc.SHIELD: None, rc.GROUND: None}, .01)
        self.assertEqual(len(found), 2)

    def test_the_report_states_the_data_and_the_check(self):
        text = rc.report(self.result)
        self.assertIn("Consistency check: passed.", text)
        self.assertIn("40 pulls from every log", text)


if __name__ == "__main__":
    unittest.main()
