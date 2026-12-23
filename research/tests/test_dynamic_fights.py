"""Death times from recorded damage and the comparison of paired kills."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline.simulation_residuals import ReplayCase
from test_pull_sim import setup
from research import dynamic_fights as df


def target(*hits, hp=100, first=0):
    return dict(first=first, npc_id=42, health=[dict(t=first, hp=hp, max_hp=hp)], health_events=list(hits))


def example():
    # At t=0 a white swing deals 10. Without another cast the party's 10 damage per second
    # after t=4 kills at t=9. A Holy Strike at t=1 kills before the hit on the tank.
    sheet = setup(char=dict(W_MIN=10, W_MAX=10, SPEED=20, CRIT=0, AP=0, MP5=0),
                  values=dict(HSTRIKE_BASE=200, RET=False, MANA_SPRING=0), spirit_mps=0)
    enemy = target((0, True, 10, -1), (2, False, 40, -1), (4, True, 55, 5))
    hit = dict(t=3, target="private-guid", event="SPELL_DAMAGE", school=1, amount=30)
    trace = dict(length=5.0, targets={"private-guid": enemy}, incoming_damage=[hit],
                 melee=[dict(t=0, target="private-guid")], incoming=[])
    mob = ps.Mob(level=40, guid="private-guid", armor=0, swing_times=(), leave=4.05)
    enc = ps.Encounter(mobs=(mob,), max_seconds=5, replay_to_end=True, other_hits=((3, 30),), heal_per_second=0)
    return ReplayCase(trace, sheet, enc, ps.Start(mana=500, seal=None), [], 2, 12,
                      "zone", "private-log", 7, "private-time", 40, None)


class Evidence(unittest.TestCase):
    def test_each_enemy_needs_a_unique_reproducible_kill(self):
        bad = [
            (target((4, True, 100, -1)), "no final killing blow"),
            (target((4, True, 0, 0), hp=None), "maximum HP"),
            (target((1, True, 100, 0), (4, True, 1, 0)), "multiple killing blows"),
            (target((4, True, 99, 0)), "reproduce"),
            (target((2, True, 101, -1), (4, True, 10, 0)), "reproduce"),
            (target((2, True, 100, 0), first=3), "invalid damage timeline"),
            (target((2, True, 101, 1), first=None), "missing"),
        ]
        with patch.object(ps.Pull, "__init__", side_effect=AssertionError("unexpected simulation")):
            for enemy, expected in bad:
                with self.subTest(expected=expected):
                    case = example()
                    case.trace["targets"]["second"] = enemy
                    case = replace(case, encounter=replace(case.encounter, mobs=case.encounter.mobs +
                                                          (ps.Mob(level=40, guid="second"),)))
                    row = df.viewer_row(case, "2-4 attackers", {}, 0)
                    self.assertIn(expected, row["reason"])
                    self.assertEqual((row["trials"], row["paired"]), (0, 0))
                    self.assertIsNone(row["logged_s"])
                    self.assertIsNone(row["effect"]["seconds"])
                    self.assertNotIn("private", json.dumps(row, allow_nan=False))

    def test_unmatched_roster_is_not_a_complete_pull(self):
        case = example()
        case.trace["targets"]["missing"] = target((4, False, 100, 0))
        self.assertIsNone(df.encounter(case)[0])
        case = replace(case, encounter=replace(case.encounter, mobs=()))
        self.assertIsNone(df.encounter(case)[0])

    def test_swing_profile_for_an_extension_leaves_the_recorded_swings_in_place(self):
        case = example()
        case.trace["incoming"] = [dict(t=1, target="private-guid", event="SWING_DAMAGE", base=50)]
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            archive = dict(version=3, guid="me", sessions={})
            (work / "dungeon-history.json").write_text(json.dumps(archive), encoding="utf-8")
            kinds = dict(version=1, guid="me", kinds={"42": dict(speed=1.8, uptime=.6)})
            (work / "enemy-kinds.json").write_text(json.dumps(kinds), encoding="utf-8")
            cfg = dict(character=dict(guid="me"), pulls=dict(gap_s=5))
            with patch.object(df.fpl_common, "load_constants", return_value=cfg):
                fitted = df.with_tails([(case, "1 attacker")], "S", work)[0][0]
        enc, _ = df.encounter(fitted)
        mob = enc.mobs[0]
        self.assertEqual((mob.speed, mob.swing_uptime, mob.swing_times), (1.8, .6, (1,)))
        self.assertEqual(case.encounter.mobs[0].speed, 2)

    def test_only_a_matching_history_can_supply_a_kill_after_the_last_exchange(self):
        case = example()
        hits = [(0, True, 10, -1), (2, False, 40, -1)]
        case.trace["targets"]["private-guid"]["health_events"] = hits
        history = dict(unit=0, first=0, hp=100, id=42, heals=[(6, 5, 0)],
                       health_events=hits + [(7, False, 55, 0)])
        pull = dict(start=case.when, index=case.index, zone=case.zone, seconds=5, enemies=[history])

        def load(folder, rows):
            archive = dict(version=3, guid="me", sessions={"S": dict(rows=rows)})
            (folder / "dungeon-history.json").write_text(json.dumps(archive), encoding="utf-8")
            cfg = dict(character=dict(guid="me"), pulls=dict(gap_s=5))
            with patch.object(df.fpl_common, "load_constants", return_value=cfg):
                return df.with_tails([(case, "1 attacker")], "S", folder)[0][0]

        with tempfile.TemporaryDirectory() as tmp:
            supplemented = load(Path(tmp), [pull])
            enc, reason = df.encounter(supplemented)
            self.assertIsNone(reason)
            self.assertEqual((enc.mobs[0].party.end, enc.mobs[0].heals), (7, ((6, 5, 0),)))
            self.assertEqual(supplemented.trace["length"], 5)
            stale = [dict(history, id=11), dict(history, unit=1), dict(history, hp=99),
                     dict(history, health_events=hits + [(11, False, 55, 0)]),
                     dict(history, health_events=[(1, True, 10, -1), *history["health_events"][1:]])]
            for rows in ([pull, pull], [dict(pull, index=99)], [dict(pull, seconds=4)],
                         *([dict(pull, enemies=[bad])] for bad in stale)):
                self.assertIsNone(df.encounter(load(Path(tmp), rows))[0])
        self.assertIsNone(df.encounter(case)[0])

    def test_keep_target_indices_swings_heals_and_overkill_once(self):
        case = example()
        enemy = target((1, True, 60, -1), (4, False, 70, 10))
        enemy["heals"] = [(2, 20, "private-guid")]
        case.trace["targets"]["other"] = enemy
        case.trace["incoming"] = [dict(t=1, event="SWING_MISSED", target="other", miss_type="IMMUNE"),
                                  dict(t=2, event="SWING_DAMAGE", target="other", base=200, behind=True)]
        mob = ps.Mob(level=40, guid="other", swing_times=(2,), defender_armor=(800,), killed_by_swing=True)
        case = replace(case, encounter=replace(case.encounter, mobs=(mob, *case.encounter.mobs)))
        enc, reason = df.encounter(case)
        self.assertIsNone(reason)
        self.assertFalse(enc.replay_to_end)
        self.assertGreater(enc.max_seconds, 5)
        self.assertEqual(enc.other_hits, ())
        first, second = enc.mobs
        self.assertEqual(first.heals, ((2, 20, 1),))
        self.assertEqual((first.swing_times, first.defender_armor, first.behind), ((2,), (800,), (True,)))
        self.assertEqual(first.party.delivered(4), 70)
        self.assertEqual(first.party.tail_dps, 15)
        self.assertFalse(first.killed_by_swing)
        self.assertIsNone(first.leave)
        self.assertEqual(second.other_hits, ((3, 30),))
        self.assertEqual(second.party.delivered(5), 50)
        self.assertEqual((case.encounter.max_seconds, case.encounter.other_hits), (5, ((3, 30),)))


def result(seconds, *, death=None, complete=True, health=.9):
    return SimpleNamespace(seconds=seconds, died_at=death, deaths=[(seconds, 0, True)] if complete else [],
                           enemy_seconds=seconds, taken=dict(melee=5, other=10), threat=2 * seconds,
                           damage_by_source={"white": 10}, mana_end=400, lowest_share=health,
                           counts=dict(swings_in=2), casts=[])


class Estimates(unittest.TestCase):
    def test_compare_only_shared_successes_but_count_all_failures(self):
        base = [result(1, death=1), result(4), result(5), result(6), result(10)]
        alt = [result(10), result(1, death=1), result(300, complete=False), result(1), result(7)]
        enc, _ = df.encounter(example())
        row = df.compare(enc, base, alt)
        self.assertEqual((row["logged_s"], row["trials"], row["paired"]), (4, 5, 2))
        self.assertEqual((row["recorded"]["deaths"], row["alternative"]["deaths"]), (1, 1))
        self.assertEqual((row["recorded"]["unfinished"], row["alternative"]["unfinished"]), (0, 1))
        self.assertEqual((row["recorded"]["seconds"], row["alternative"]["seconds"]), (8, 4))
        self.assertEqual((row["effect"]["seconds"], row["noise"]["seconds"]), (-4, 2))
        self.assertEqual((row["alternative"]["shorter"], row["alternative"]["longer"]), (1, 1))
        self.assertEqual(row["enemies"][0]["alternative_s"], 4)

    def test_avoid_claiming_zero_duration_or_precision(self):
        enc, _ = df.encounter(example())
        row = df.compare(enc, [result(1, death=1)], [result(9)])
        self.assertEqual(row["paired"], 0)
        self.assertTrue(row["reason"])
        self.assertEqual(row["recorded"]["deaths"], 1)
        self.assertIsNone(row["recorded"]["seconds"])
        self.assertIsNone(row["effect"]["seconds"])
        row = df.compare(enc, [result(4)], [result(4, health=None)])
        self.assertEqual(row["effect"]["seconds"], 0)
        self.assertIsNone(row["noise"]["seconds"])
        self.assertIsNone(row["effect"]["lowest"])
        self.assertEqual(row["alternative"]["longer"], 0)

    def test_report_and_json_include_exclusions_without_log_identity(self):
        case = example()
        case.trace["targets"]["private-guid"]["health_events"] = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(df, "load_cases", return_value=(
                [(case, "1 attacker")], {}, [])):
            text, data = Path(tmp) / "study.md", Path(tmp) / "study.json"
            (Path(tmp) / "dungeon-history.json").write_text('{"sessions":{}}', encoding="utf-8")
            df.main(["private-session", "zone", "--work", tmp, "--out", str(text), "--json", str(data)])
            report = text.read_text(encoding="utf-8")
            doc = json.loads(data.read_text(encoding="utf-8"))
            self.assertIn("no final killing blow", report)
            self.assertIn("no final killing blow", doc["pulls"][0]["reason"])
            self.assertNotIn("private", report + json.dumps(doc))

    def test_report_weights_each_pull_once_and_shows_failures_without_a_pair(self):
        enc, _ = df.encounter(example())
        first = df.compare(enc, [result(4), result(6)], [result(3), result(5)])
        second = df.compare(enc, [result(10), result(6, death=6)], [result(13), result(7)])
        failed = df.compare(enc, [result(5), result(5)], [result(3, death=3), result(300, complete=False)])
        with patch.object(df, "viewer_row", side_effect=[dict(r, index=i, window_s=5, band="1 attacker")
                                                        for i, r in enumerate((first, second, failed))]):
            doc = df.document([(example(), "1 attacker")] * 3, {})
        totals = doc["summary"]
        self.assertEqual((totals["compared"], totals["trials"], totals["paired"]), (2, 6, 3))
        self.assertEqual((totals["effect"]["seconds"], totals["last_kill_mae_s"]), (1, 3.5))
        self.assertEqual((totals["alternative"]["deaths"], totals["alternative"]["unfinished"]), (1, 1))
        self.assertIn("No paired kills", df.report(doc))


class Trials(unittest.TestCase):
    def test_only_living_melee_attackers_can_draw_an_aura_response(self):
        for school in (1, 2):
            case = example()
            case.trace["incoming_damage"][0]["school"] = school
            case.trace["targets"]["second"] = target((7, False, 100, 0))
            second = ps.Mob(level=40, guid="second", armor=0, swing_times=(), leave=7.05)
            sheet = replace(case.setup, values=dict(case.setup.values, RET=True, RET_BASE=50, C_RET=0))
            enc = replace(case.encounter, mobs=(*case.encounter.mobs, second), melee_specials=((3, 0),))
            case = replace(case, setup=sheet, encounter=enc)
            row = df.viewer_row(case, "2-4 attackers", {}, 0, casts=[(1, ps.STRIKE, 0)])
            self.assertEqual((row["recorded"]["dealt"], row["recorded"]["taken"]), (60, 30))
            self.assertEqual((row["alternative"]["dealt"], row["alternative"]["taken"]), (100, 0))
            self.assertEqual(row["enemies"][0]["recorded_s"], 3)
            self.assertEqual(row["effect"]["seconds"], 0)
            self.assertEqual(row["effect"]["enemy_seconds"], -2)
            absorbed = replace(case, start=replace(case.start, lf_pool=50, lf_left=5))
            row = df.viewer_row(absorbed, "2-4 attackers", {}, 0, casts=[])
            self.assertEqual((row["recorded"]["dealt"], row["recorded"]["taken"]), (10, 0))

    def test_a_changed_cast_removes_the_later_hit_and_an_unchanged_pair_cancels(self):
        case = example()
        row = df.viewer_row(case, "1 attacker", {}, 0, casts=[(1, ps.STRIKE, 0)])
        self.assertEqual((row["logged_s"], row["recorded"]["seconds"], row["alternative"]["seconds"]), (4, 9, 1))
        self.assertEqual((row["effect"]["seconds"], row["effect"]["taken"]), (-8, -30))
        self.assertEqual((row["recorded"]["longer"], row["alternative"]["shorter"]), (2, 2))
        self.assertEqual(row["alternative"]["dealt"], 100)
        same = df.viewer_row(case, "1 attacker", {}, 0, casts=[])
        self.assertEqual(same["recorded"], same["alternative"])
        self.assertEqual(set(same["effect"].values()), {0})
        self.assertNotIn("private", json.dumps(row, allow_nan=False))

    def test_advice_respects_first_action_and_stops_starting_casts_after_the_window(self):
        case = example()
        case.trace["melee"][0]["t"] = 1
        orders = {"1 attacker": {k: ((ps.STRIKE,), False) for k in ("threat", "survival", "sustain")}}
        row = df.viewer_row(case, "1 attacker", orders, 0)
        self.assertEqual((row["paired"], row["alternative"]["seconds"]), (2, 1))
        start = replace(case.start, cooldowns={ps.STRIKE: 6})
        row = df.viewer_row(replace(case, start=start), "1 attacker", orders, 0)
        self.assertEqual((row["alternative"]["casts"], row["effect"]["seconds"]), (0, 0))

    def test_a_late_mana_gain_cannot_pay_for_a_cast_after_the_recorded_window(self):
        case = example()
        case = replace(case, start=replace(case.start, mana=0),
                       encounter=replace(case.encounter, mana_events=((6, 100),)))
        row = df.viewer_row(case, "1 attacker", {}, 0, casts=[(1, ps.STRIKE, 0)])
        self.assertEqual((row["alternative"]["casts"], row["effect"]["seconds"]), (0, 0))

    def test_edits_cannot_start_after_the_last_exchange(self):
        for t, expected in ((5, 1), (6, 0)):
            row = df.viewer_row(example(), "1 attacker", {}, 0, casts=[(t, ps.STRIKE, 0)])
            self.assertEqual(row["alternative"]["casts"], expected)

    def test_auto_does_not_get_a_second_copy_of_a_recorded_execute(self):
        case = example()
        sheet = replace(case.setup, spells={**case.setup.spells, ps.HAMMER: ps.Spell(cost=15, cast_time=1)})
        case = replace(case, setup=sheet, casts=[(1, ps.HAMMER, 0)])
        orders = {"1 attacker": {k: ((), False) for k in ("threat", "survival", "sustain")}}
        row = df.viewer_row(case, "1 attacker", orders, 0)
        # The target has 90% health at the original press, then 50% until the next scheduled action.
        self.assertEqual(row["alternative"]["casts"], 0)

    def test_zero_mana_event_cannot_change_the_paired_result(self):
        case = example()
        extra = replace(case, encounter=replace(case.encounter, mana_events=((.5, 0),)))
        orders = {"1 attacker": {k: ((ps.STRIKE,), False) for k in ("threat", "survival", "sustain")}}
        self.assertEqual(df.viewer_row(case, "1 attacker", orders, 0),
                         df.viewer_row(extra, "1 attacker", orders, 0))
