"""The order choice from all recorded pulls, on synthetic history and a hand-built character."""
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import rotation_cumulative as rc
from pipeline import live_encounters as le
from test_pull_sim import SPELLS, setup as sheet


def row(profile, level, seconds=30, mobs=3, t0=0, mana=1500, end=900, cap=2000, raw=200):
    enemies = [dict(life=seconds)] * mobs
    return dict(profile=profile, level=level, seconds=seconds, enemies=enemies, t0=t0, mana=mana, end=end, cap=cap,
                swings=round(seconds * mobs / 3), raw=raw, boss_exclusion=None)


def trial(names, reserve=False, crusader=False, *, threat=100., taken=50., spend=0.):
    return dict(priority=tuple(names), reserve=reserve, crusader=crusader, threat=threat, taken=taken,
                seconds=20., spend=spend, dps=threat / 2, survival=taken / 100, survival_se=0.)


def choose(total):
    rows = [total(*c) for c in rc.candidates(SPELLS, False)]
    return rc.choose(rows, SPELLS, total, le.select, 0.)[0]


def synthetic(weighted, name, summary):
    def measure(names, reserve):
        # On the single enemy Consecration adds little. In packs it supplies half the threat.
        gain = (1 if name == "1 attacker" else 100) if rc.GROUND in names else 0
        return trial(names, reserve, taken=50 if rc.SHIELD in names else 70, spend=300 if gain else 0,
                     threat=100 + gain + (50 if rc.CRUSADER in names else 0))
    return SPELLS, measure, summary


class SmallGroups(unittest.TestCase):
    def test_advice_leaves_out_dungeons_visited_by_two(self):
        rows = [dict(row("2-4 attackers", 50), group=size) for size in (1, 2, 3, 5)] + [row("2-4 attackers", 50)]
        sessions = {"a": dict(rows=rows, fingerprint=[1])}
        kept = rc.full_groups(sessions)
        self.assertEqual([r.get("group") for r in kept["a"]["rows"]], [3, 5, None])
        self.assertEqual(len(sessions["a"]["rows"]), 5)
        with mock.patch.object(rc, "history_sessions", return_value=sessions), \
                mock.patch.object(rc.upcoming_dungeons, "projected_sessions", return_value={}):
            self.assertEqual(len(rc.planning_sessions(Path("none.json"), "me")["a"]["rows"]), 3)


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

    def test_an_immune_ghost_counts_as_no_enemy_but_its_swings_stay(self):
        # Atal'ai Deathwalker's Spirit (8317) can't be damaged, so the pull has three enemies to fight. Its swings at
        # you stay in the pull's swing count, which sets how often the three swing in the calculation.
        def pull(*ids):
            enemies = [dict(name=str(i), id=i, life=20.0) for i in ids]
            return dict(profile="5+", seconds=20.0, level=50, level_offset=0, raw=100, mana=1, cap=1, swings=30,
                        enemies=enemies)
        ghosts = pull(5271, 5271, 5271, 8317, 8317)
        self.assertEqual(rc.alive(ghosts), 3.0)
        self.assertNotIn("8317", rc.lifetimes({"a": dict(rows=[ghosts])}, 50))
        fight = rc.summarize([(10.0, ghosts)], 50)["5+ attackers"]
        self.assertEqual(fight["mobs"], 3)
        self.assertEqual(fight["fight"]["MOB_SPEED"], 3 * 20.0 / 30)

    def test_a_later_run_of_a_low_dungeon_is_left_out(self):
        sessions = {"a": dict(rows=[row("5+", 20)] * 3), "b": dict(rows=[row("5+", 45)] * 3),
                    "c": dict(rows=[row("5+", 20)] * 3)}
        weighted = rc.weigh(sessions, 49)
        self.assertEqual([r["level"] for _, r in weighted], [20] * 3 + [45] * 3)
        self.assertLess(weighted[0][0], weighted[-1][0])

    def test_a_pull_you_died_in_is_kept_out_of_the_ordinary_estimates(self):
        sessions = {"a": dict(rows=[dict(row("5+", 45), died=False), dict(row("5+", 45, seconds=9), died=True)])}
        self.assertEqual([r["seconds"] for _, r in rc.weigh(sessions, 49)], [30])
        self.assertEqual([r["seconds"] for _, r in rc.upcoming_dungeons.templates(sessions)], [30])
        self.assertEqual(len(sessions["a"]["rows"]), 2)

    def test_a_shape_knows_the_seconds_since_the_pull_before_it(self):
        def pull(t0, t1, zone="A"):
            return dict(row("2–4", 45, t0=t0), t1=t1, zone=zone)
        rows = [pull(100, 130), pull(0, 60), pull(125, 150), pull(200, 220, "B")]
        rc.mark_rests({"a": dict(rows=rows), "b": dict(rows=[pull(500, 510)])})
        self.assertEqual([r.get("rest") for r in rows], [40, None, 0, None])
        self.assertEqual(rc.pull_shape(rows[0], None)["rest"], 40)
        self.assertNotIn("rest", rc.pull_shape(rows[1], None))

    def test_the_history_file_gives_its_wins_repaired(self):
        hits = [[1.0, True, 40, -1], [5.0, False, 60, -1]]          # the kill took exactly the health left
        enemy = dict(id=1, name="A", hp=100, first=0.0, life=None, died=5.0, level=45, health_events=hits, heals=[],
                     corrections=[])
        rows = [dict(row("Solo", 45), died=False, enemies=[enemy])]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dungeon-history.json"
            path.write_text(json.dumps(dict(guid="me", version=3, sessions={"a": dict(rows=rows)})), encoding="utf-8")
            before = path.read_bytes()
            read = rc.history_sessions(path, "me")["a"]["rows"][0]
            self.assertEqual(path.read_bytes(), before)
        self.assertTrue(le.enemy_lifetimes.complete(read) and le.enemy_lifetimes.reproducible(read))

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

    def test_a_run_exactly_at_the_level_gap_is_kept_whatever_the_rounding(self):
        # At level 54 the 14 December Maraudon run lies five levels below the nearest one and was dropped.
        for level in range(40, 61):
            for nearest in range(level - 12, level + 1):
                rows = [(math.exp(-(level - n) / rc.LEVEL_SCALE), dict(n=n))
                        for n in (nearest, nearest - rc.LEVEL_GAP, nearest - rc.LEVEL_GAP - 1)]
                self.assertEqual([r["n"] for _, r in rc.near_levels(rows)], [nearest, nearest - rc.LEVEL_GAP])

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
        cls.result = rc.build({"a": dict(rows=rows)}, 49, synthetic, le.select)

    def test_every_band_keeps_holy_shield_and_passes_the_consistency_check(self):
        self.assertEqual(set(self.result["bands"]), set(rc.BANDS))
        for name, band in self.result["bands"].items():
            self.assertIn(rc.SHIELD, band["choice"]["priority"], name)
            self.assertEqual(band["faults"], [], name)

    def test_only_the_boss_band_opens_with_crusader_and_fury_follows_the_first_judgement(self):
        for name, band in self.result["bands"].items():
            order = band["choice"]["priority"]
            if name == "Single boss":
                self.assertEqual(band["candidates"], 87)
                self.assertFalse(band["without"][rc.CRUSADER]["crusader"])
                self.assertEqual(band["without"][rc.CRUSADER]["priority"], order[1:])
                self.assertEqual(order[:4], (rc.CRUSADER, rc.JUDGE, rc.FURY, rc.SWIFT))
            else:
                self.assertNotIn(rc.CRUSADER, order)

    def test_consecration_is_dropped_where_it_returns_less_than_unspent_mana(self):
        self.assertGreater(self.result["mana_value"], 0)
        self.assertNotIn(rc.GROUND, self.result["bands"]["1 attacker"]["choice"]["priority"])
        self.assertIn(rc.GROUND, self.result["bands"]["5+ attackers"]["choice"]["priority"])

    def test_a_tie_keeps_the_ability(self):
        def total(names, reserve=False, crusader=False):
            return trial(names, reserve, threat=100.5 if rc.STRIKE in names else 101.)
        self.assertIn(rc.STRIKE, choose(total)["priority"])

    def test_removal_within_replay_error_keeps_the_ability(self):
        def total(names, reserve=False, crusader=False):
            return trial(names, reserve, taken=75.78 if rc.STRIKE in names else 73.99)
        self.assertIn(rc.STRIKE, choose(total)["priority"])

    def test_removal_outside_the_survival_margin_wins(self):
        def total(names, reserve=False, crusader=False):
            return trial(names, reserve, taken=90 if rc.STRIKE in names else 75)
        self.assertNotIn(rc.STRIKE, choose(total)["priority"])

    def test_adding_strike_must_not_make_ground_fail_its_removal_check(self):
        def total(names, reserve=False, crusader=False):
            both = rc.STRIKE in names and rc.GROUND in names
            unsafe = both and rc.SHIELD in names and names.index(rc.GROUND) < names.index(rc.SHIELD)
            return trial(names, reserve, taken=90 if unsafe else 75, threat=600 if unsafe else 531 if both else 440)
        rows = [total(*c) for c in rc.candidates(SPELLS, False)]
        best, without = rc.choose(rows, SPELLS, total, le.select, 0.)
        self.assertEqual(best["threat"], 531)
        self.assertEqual(rc.faults(best, without, SPELLS, le.select), [])
        self.assertEqual(len(rows), 68)

    def test_price_uses_each_orders_own_elapsed_seconds(self):
        rows = [dict(trial([rc.GROUND], threat=120, spend=200), seconds=18), trial([], spend=100)]
        self.assertAlmostEqual(rc.ground_price(rows), 1.6)
        self.assertIsNone(rc.ground_price(rows[1:]))

    def test_sparse_history_runs_with_a_healer_and_only_one_boss(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        shape = dict(mobs=3, seconds=12, start=.5, behind=.2)
        summary = dict(fight={"MOB_LVL": 49, "MOB_SPEED": 2, "MOB_RAW_HIT": 160}, mobs=3, shapes=[shape])
        with patch.object(le.replay, "event_setup", return_value=sheet()):
            cases = le.historical_cases(SimpleNamespace(fight={}), "Single boss", summary)
        _, (base, enc, start) = cases[0]
        self.assertEqual([mob.boss for mob in enc.mobs], [True, False, False])
        self.assertEqual(start.mana, base.char["MANA"] / 2)
        result = le.measure(cases, ((rc.JUDGE, rc.SHIELD), False), 0, 2, 0)
        self.assertIsNotNone(result["survival"])

    def test_dropping_holy_shield_raises_damage_taken(self):
        for band in self.result["bands"].values():
            self.assertGreater(band["without"][rc.SHIELD]["taken"], band["choice"]["taken"])

    def test_a_contradicting_order_is_reported(self):
        best = dict(trial([rc.JUDGE, rc.GROUND]), value=50)
        without = {rc.GROUND: dict(trial([rc.JUDGE]), value=99)}
        found = rc.faults(best, without, {rc.SHIELD: None, rc.GROUND: None}, le.select)
        self.assertEqual(len(found), 2)

    def test_the_report_states_the_data_and_the_check(self):
        text = rc.report(self.result)
        self.assertIn("Consistency check: passed.", text)
        self.assertIn("40 pulls from every log", text)


if __name__ == "__main__":
    unittest.main()
