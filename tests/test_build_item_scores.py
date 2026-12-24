"""Tests of pipeline/build_item_scores.py: which native pulls feed each encounter group, the check that a cached
export comes from the same recording, item variant keys, and scoring with adjusted fight inputs."""

import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from model import ability_formulas
from pipeline import score_tables as scores
from pipeline import item_score_report
from pipeline import fpl_logs
from pipeline import combatlog_pulls
class ScoreProvenance(unittest.TestCase):
    def test_paired_rotation_holds_only_matching_orders_and_invalidates_old_measurements(self):
        from pipeline import paired_build
        data = dict(snapshot=dict(level=54, id=1))
        cfg = dict(character=dict(guid="me"))
        band = "Single boss"
        base = ["Seal of the Crusader", "Judgement", "Seal of Fury", "Holy Shield"]
        pick = base[1:]

        def write_rotation(path, spells):
            priority = ",".join(json.dumps(spell) for spell in spells)
            path.write_text('FPLRotationData = {profiles={{label="Single boss",priority={' + priority + '}}}}')

        with tempfile.TemporaryDirectory() as folder, \
                patch("pipeline.rotation_cumulative.planning_sessions", return_value={"run": {}}), \
                patch.object(scores, "history_enemies", return_value={"pack": {}}), \
                patch("pipeline.gear_trials.rt.Character"), \
                patch("pipeline.gear_trials.pack_measurements", return_value=dict(blocks={})) as compute:
            work = Path(folder)
            history = work / "dungeon-history.json"
            saved = work / "measurements.json"
            (work / "run-orders.json").write_text(json.dumps(
                dict(bands={band: dict(base=[base, False], pick=[pick, False])})))
            scores.gear_inputs(data, {}, cfg, history, write=saved)
            self.assertEqual(scores.saved_installed(saved, "held"), {})
            write_rotation(work / paired_build.PRIOR, base)
            scores.gear_inputs(data, {}, cfg, history, read=saved, write=saved)
            self.assertEqual(compute.call_count, 2)
            self.assertEqual(compute.call_args.args[-1], {band: (tuple(pick), False)})
            self.assertEqual(scores.saved_installed(saved), {band: (tuple(base), False)})
            self.assertEqual(scores.saved_installed(saved, "held"), {band: (tuple(pick), False)})
            scores.gear_inputs(data, {}, cfg, history, read=saved)
            self.assertEqual(compute.call_count, 2)
            write_rotation(work / "RotationData.lua", pick)
            scores.gear_inputs(data, {}, cfg, history, read=saved)
            self.assertEqual(compute.call_count, 3)
            self.assertEqual(compute.call_args.args[-1], {})

    def test_event_choice_does_not_replace_cumulative_ability_evidence(self):
        from pipeline import live_encounters as comparison
        band = "5+ attackers"
        first = dict(priority=["A"], reserve=False)
        simulated = dict(priority=["B"], reserve=True)
        row = dict(choice=first, event=dict(choice=simulated, faults=[]))
        result = dict(bands={band: row})
        ch = types.SimpleNamespace(char={"LEVEL": 49})
        with patch("pipeline.enemy_lifetimes.summary_for", return_value={"pulls": 17}), \
                patch.object(comparison, "rotation_orders", side_effect=AssertionError("repeat search")):
            summaries, bands = comparison.orders(ch, {}, result)
        self.assertEqual(summaries[band]["pulls"], 17)
        self.assertEqual(bands[band]["choice"], dict(simulated, crusader=False))
        self.assertIs(result["bands"][band]["choice"], first)

    def test_refresh_reuses_only_matching_gear_measurements(self):
        data = dict(snapshot=dict(level=49, id=174))
        cfg = dict(character=dict(guid="me"))
        history = {"run": dict(rows=[dict(level=47)])}
        evidence = dict(blocks={"pack": dict(measured=dict(samples=[[200, 10]], reference_hit=100,
                                                            reference_value=40), pulls=7)})
        with tempfile.TemporaryDirectory() as folder, patch("pipeline.rotation_cumulative.history_sessions",
            return_value=history), \
                patch.object(scores, "history_enemies", return_value={"pack": {}}), \
                patch("pipeline.gear_trials.rt.Character"), patch("pipeline.gear_trials.pack_measurements",
                    return_value=evidence) as compute:
            path = Path(folder) / "local.json"
            initial = scores.gear_inputs(data, {}, cfg, None, write=path)
            reused = scores.gear_inputs(data, {}, cfg, None, read=path)
            compute.assert_called_once()
            self.assertEqual(reused["event_weights"], initial["event_weights"])
            block, count, pulls = reused["block_samples"]["pack"]
            self.assertEqual((block(100, 40), count, pulls), ((160, 1), 1, 7))
            scores.gear_inputs(dict(data, snapshot=dict(level=49, id=175)), {}, cfg, None, read=path)
            scores.gear_inputs(data, {}, cfg, None, read=path, corrections=False)
            history["run"]["rows"][0]["level"] = 48
            scores.gear_inputs(data, {}, cfg, None, read=path)
            self.assertEqual(compute.call_count, 4)

    def test_report_shows_conditional_totals_for_the_same_slot(self):
        scenario = [dict(label="underwater", value=4.25)]
        worn = dict(name="Drape", scores={1: dict(value=12.5, caveats=[], scenarios=scenario)})
        bag = dict(name="Cloak", scores={1: dict(delta=-10.5, slot=15, caveats=[], scenarios=scenario)})
        cache = dict(level=49, snapshot_id=1, zone="Coast", combat_levels=[49], omitted={},
                     profiles=[dict(label="Pack", fallback=[])], equipped={15: worn}, items={"cloak": bag})
        text = item_score_report.report(cache)
        self.assertIn("12.50; total underwater +16.75", text)
        self.assertIn("-10.50 (Drape); total underwater -6.25", text)

    def native(self, index, count, boss=None):
        return dict(index=index, log="Archive-WoWCombatLog-120826_223605.txt", zone="Dungeon", n_attackers=count,
                    duration_s=12.01, start="2026-12-09T02:04:52.651",
                    _boss_encounters=[dict(name=boss)] if boss else [])

    def test_boss_group_excludes_overlapping_packs_and_zero_attackers(self):
        pulls = [self.native(1, 4, "Boss"), self.native(2, 0), self.native(3, 1),
                 self.native(4, 2), self.native(5, 4), self.native(6, 5)]
        zone, groups = scores.encounter_groups([(None, p) for p in pulls])
        self.assertEqual(zone, "Dungeon")
        self.assertEqual({k: [p["index"] for _, p in pairs] for k, pairs in groups},
                         {"Boss": [1], "1 attacker": [3], "2-4 attackers": [4, 5], "5+ attackers": [6]})
        pulls[0]["zone"] = "Other"
        with self.assertRaisesRegex(ValueError, "single-instance"):
            scores.encounter_groups([(None, p) for p in pulls])
        # pulls pooled from several zones are grouped under the zone the export names
        zone, groups = scores.encounter_groups([(None, p) for p in pulls], scores.pooled_zone(
            dict(selection=dict(pooled_zone="Tanaris"))))
        self.assertEqual((zone, len(groups)), ("Tanaris", 4))
        self.assertIsNone(scores.pooled_zone({}))

    def test_gear_groups_separate_adds_and_long_cleanup_without_changing_replays(self):
        rows = []
        for index, mobs, end, kill in ((1, 4, 100, True), (2, 1, 20, True), (3, 1, 30, True),
                                       (4, 1, 20, False), (5, 1, 20.1, True)):
            native = self.native(index, mobs, "Boss")
            native["t_end"] = end
            native["_boss_encounters"][0].update(t_end=20, kill=kill)
            rows.append((None, native))
        rows.append((None, self.native(6, 4)))
        _, groups = scores.gear_groups(rows)
        self.assertEqual([(k, [p["index"] for _, p in g]) for k, g in groups],
                         [("Boss", [2, 5]), ("Boss with adds", [1]), ("Boss (other pulls)", [3, 4]),
                          ("2-4 attackers", [6])])
        self.assertEqual(len(scores.encounter_groups(rows)[1][0][1]), 5)
        self.assertEqual(scores.gear_groups(rows[:1])[1][0][0], "Boss with adds")

    def test_active_boss_counts_exclude_cleanup_but_gear_includes_it(self):
        saved = dict(log="test", index=1, start_mana=.75)
        native = dict(attackers={"boss": {}, "first": {}, "second": {}, "late": {}}, t_start=100,
                      _boss_encounters=[dict(name="Geilhast", t_start=101, t_end=110)])
        def target(name, start, stop):
            return dict(name=name, first=start, last=stop, death=stop)
        targets = {"boss":target("Gelihast", 0, 11), "first":target("Add", 0, 14),
                   "second":target("Add", 4, 11), "late":target("Add", 14.1, 20)}
        traces = {("test", 1):dict(length=20, targets=targets,
                                  incoming=[dict(t=t) for t in (0, 1, 2, 4, 7, 9, 10, 15)])}
        activity, windows = scores.attacker_activity([(saved, native)], traces)
        self.assertEqual(round(activity["mean"]), 2)
        self.assertEqual(windows, {2:[(.75, 3, 2)], 3:[(.75, 6, 3)]})
        targets["late"]["first"] = None
        self.assertEqual(scores.attacker_activity([(saved, native)], traces), (None, {}))

    def test_successive_trash_and_swing_rate(self):
        pair = (dict(log="test", index=1, start_mana=.85), dict(attackers={"a": {}, "b": {}}, n_attackers=2))
        targets = dict(a=dict(first=0, last=4, death=5), b=dict(first=5, last=10, death=None))
        traces = {("test", 1):dict(length=10, targets=targets, incoming=[dict(t=t) for t in (1, 2, 4, 5)])}
        activity, windows = scores.attacker_activity([pair], traces)
        self.assertEqual(activity, dict(mean=1, peak=1, multi_seconds=0, seconds=10))
        self.assertEqual(windows, {})
        fight = dict(N_MOBS=2, MOB_SPEED=3)
        scores.apply_overlap(fight, activity)
        self.assertEqual(fight, dict(N_MOBS=1, MOB_SPEED=1.5))
        targets["b"]["first"] = 2
        activity, windows = scores.attacker_activity([pair], traces)
        self.assertEqual(activity, dict(mean=1.3, peak=2, multi_seconds=3, seconds=10))
        self.assertEqual(windows, {2: [(.85, 3, 2)]})
        missing = (dict(log="test", index=2), pair[1])
        self.assertEqual(scores.attacker_activity([pair, missing], traces), (None, {}))
        pair[1]["n_attackers"] = 3
        self.assertEqual(scores.attacker_activity([pair], traces), (None, {}))

    def test_count_specific_auras_skip_sparse_windows_and_use_observed_swing_rate(self):
        spans = {2:[(.5, 4, 1)], 3:[(.5, 1, 2)], 4:[(.5, 5, 10)]}
        with patch.object(scores.encounter_scores, "encounter_inputs", return_value={}), \
                patch.object(scores.encounter_scores, "aura_effects", return_value={}) as effects, \
                patch.object(scores.encounter_scores, "aura_values", return_value=None):
            result = scores.add_aura_scores(None, {}, {}, spans, {})
        self.assertEqual(list(result), [4])
        self.assertEqual(effects.call_args.args[2], dict(N_MOBS=4, MOB_SPEED=2))
        self.assertNotIn("auras", result[4])

    def test_discount_needs_repeated_payments_and_matching_spellbook_in_same_log(self):
        book = {"Judgement": dict(spell_id=20271, cost=[dict(name="MANA", cost=65)])}
        def trace(paid):
            return dict(mana_readings=[
                dict(t=1, order=1, mana=500, mana_max=1000, player_cast=True, native_cost=72, spell_id=20271),
                dict(t=1.02, order=2, mana=500-paid, mana_max=1000)])
        traces = {("a", 1): trace(65), ("b", 1): trace(65)}
        self.assertEqual(scores.confirmed_costs(traces, book), {"a": {}, "b": {}})
        traces["a", 2] = trace(65)
        costs = scores.confirmed_costs(traces, book)["a"]
        self.assertEqual(costs, {(20271, 72): 65})
        partial = trace(65)
        partial["mana_readings"].pop()
        cast = partial["mana_readings"][0]
        self.assertEqual(scores.interval_mana(partial, 1.5, .8, costs), .435)
        for native in (0, 80):
            cast["native_cost"] = native
            self.assertEqual(scores.interval_mana(partial, 1.5, .8, costs), (500-native)/1000)
        cast.update(spell_id=99, native_cost=72)
        self.assertEqual(scores.interval_mana(partial, 1.5, .8, costs), .428)
        traces["a", 3] = trace(64)
        traces["a", 4] = trace(64)
        self.assertEqual(scores.confirmed_costs(traces, book)["a"], {})
        traces["a", 5] = trace(64)
        self.assertEqual(scores.confirmed_costs(traces, book)["a"], {})

    def test_interval_mana_uses_recent_readings_without_looking_ahead(self):
        trace = dict(mana_readings=[dict(t=1, mana=800, mana_max=1000),
                                    dict(t=2, mana=700, mana_max=1000, player_cast=True, native_cost=100),
                                    dict(t=4, mana=0, mana_max=1000)])
        for start, expected in ((0, .9), (1.9, .8), (2, .7), (2.1, .6), (3.1, .9), (4, 0)):
            self.assertEqual(scores.interval_mana(trace, start, .9), expected)

    def test_aura_windows_weight_elapsed_time_and_require_comparable_swaps(self):
        spans = {2: [(.8, 1, 0), (.4, 9, 10)]}
        rows = [dict(ret=dict(spell_id=7, speed=n, threat=n*2, survival=0)) for n in (10, 20)]
        with patch.object(scores.encounter_scores, "encounter_inputs", return_value={}), \
                patch.object(scores.encounter_scores, "aura_effects", side_effect=rows) as effects, \
                patch.object(scores.encounter_scores, "aura_values", side_effect=[dict(ret=20, armor=4), dict(ret=10)]):
            row = scores.add_aura_scores(None, {}, {}, spans, {})[2]
        self.assertEqual(row["aura_effects"]["ret"], dict(spell_id=7, speed=19, threat=38, survival=0))
        self.assertEqual(row["auras"], dict(ret=11))
        self.assertEqual([call.args[3] for call in effects.call_args_list], [[(.8, 1)], [(.4, 9)]])

    def test_cached_export_requires_same_native_recording(self):
        native = self.native(1, 3)
        row = {**native, "log": native["log"].removeprefix("Archive-"), "start_mana": 0.5, "length": 12.01}
        rules = dict(pull_rules=combatlog_pulls.PULL_RULES)
        data = dict(selection=rules, per_pull=[row, dict(skip="short coverage")])
        with patch.object(fpl_logs, "find_logs", return_value=[native["log"]]), \
                patch.object(fpl_logs, "parse_logs", return_value=([native], [])):
            self.assertEqual(scores.match_recordings(data, {}), [(row, native)])
            for key, value in (("start", "2026-12-09T02:04:52.700"), ("length", 6), ("n_attackers", 1)):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "differs"):
                    scores.match_recordings(dict(selection=rules, per_pull=[{**row, key: value}]), {})
            with self.assertRaisesRegex(ValueError, "differs"):
                scores.match_recordings(dict(selection=rules, per_pull=[row, row]), {})

    def test_export_under_older_pull_rules_takes_attackers_and_length_from_the_log(self):
        """An export written when neutral creatures were not attackers has fewer attackers, and a shorter pull when
        such a creature swung last. A pull the changed rule put earlier in the log has another index."""
        native = self.native(4, 5)
        row = {**native, "log": native["log"].removeprefix("Archive-"), "start_mana": 0.5, "index": 3, "length": 10.5,
               "n_attackers": 3, "addon_ids": [7]}
        with patch.object(fpl_logs, "find_logs", return_value=[native["log"]]), \
                patch.object(fpl_logs, "parse_logs", return_value=([native], [])):
            for selection in ({}, dict(pull_rules=1)):
                ((saved, paired),) = scores.match_recordings(dict(selection=selection, per_pull=[row]), {})
                self.assertIs(paired, native)
                self.assertEqual((saved["index"], saved["length"], saved["n_attackers"]), (4, 12.01, 5))
                self.assertEqual((saved["start_mana"], saved["addon_ids"]), (0.5, [7]), "the rest is the export's")
            self.assertEqual(row["n_attackers"], 3, "the export's own row is not changed")
            for key, value in (("start", "2026-12-09T02:04:52.700"), ("zone", "Elsewhere")):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "differs"):
                    scores.match_recordings(dict(per_pull=[{**row, key: value}]), {})
            with self.assertRaisesRegex(ValueError, "differs"):
                scores.match_recordings(dict(per_pull=[row, row]), {})

    def test_variant_keeps_item_modifiers_and_discards_viewer_fields(self):
        key = scores.item_key("item:123:45:6:7:8:9:-1:10:47:11:0:1:2:12719:5255")
        self.assertEqual(key, "item:123:45:6:7:8:9:-1:0:1:2:12719:5255")
        other_viewer = "|Hitem:123:45:6:7:8:9:-1::48:12::1:2:12719:5255::Player-9-9:|h[Variant]|h"
        self.assertEqual(key, scores.item_key(other_viewer))
        self.assertNotEqual(key, scores.item_key(other_viewer.replace(":5255:", ":5256:")))
        with self.assertRaises(ValueError):
            scores.item_key("item:0:")


class AdjustFight(unittest.TestCase):
    def test_elemental_boss_history_is_separate_by_zone_and_adds(self):
        def row(name, zone, reason, school):
            enemy = dict(raw=100, rolls=5, kind=dict(swing_school=school))
            return dict(profile=name, zone=zone, level=48, seconds=30, boss_exclusion=reason,
                        enemies=[enemy], t0=0, swings=5, raw=100)
        rows = [row("Guard", "Marsh", "Boss with adds", 8), row("Guard", "Marsh", None, 1),
                row("Guard", "Keep", "Boss with adds", 64), row("Solo", "Marsh", None, 8)]
        mixes = scores.boss_swings({"a": dict(rows=rows)}, 50)
        self.assertEqual(mixes["Marsh", "Guard with adds"]["damage"], {"NATURE": 1})
        self.assertEqual(mixes["Keep", "Guard with adds"]["damage"], {"ARCANE": 1})
        self.assertIsNone(mixes["Marsh", "Guard"])
        self.assertNotIn(("Marsh", "Solo"), mixes)

    def test_an_encounter_is_scored_with_the_adjusted_inputs(self):
        seen = []

        def score_profile(model, data, fight, samples, **kw):
            seen.append(fight)
            return dict(weights={}, replacements={}, auras=None, rows=[], gear={})

        snap = dict(header=dict(guid="Player-1"), id=3)
        records = dict(equipped=[], bags=[], slots={})
        model = types.SimpleNamespace(SurvivalRateError=ValueError, RES_STAT={})
        group = [(dict(index=1), {})]
        measured = dict(MOB_LVL=45, MOB_RAW_HIT=200.0)
        with patch.object(scores, "check_resistances"), \
                patch.object(scores, "saved_character", return_value=(snap, records, {})), \
                patch.object(scores, "match_recordings", return_value=[]), \
                patch.object(scores, "encounter_groups", return_value=("Dungeon", [("1 attacker", group)])), \
                patch.object(scores, "encounter_inputs", return_value=(measured, [], [(0.5, 12.0)])), \
                patch.object(scores.fpl_build, "load_model", return_value=model), \
                patch.object(scores.fpl_sv, "level_of", return_value=48), \
                patch.object(scores.encounter_scores, "aura_effects", return_value={}), \
                patch.object(scores.encounter_scores, "blessing_effects", return_value={}), \
                patch.object(scores.encounter_scores, "score_profile", side_effect=score_profile):
            data = dict(selection=dict(pull_levels=[47]))
            plain = scores.build(data, {}, dict(item_stats={}))
            harder = scores.build(data, {}, dict(item_stats={}),
                                  adjust_fight=lambda fight: {**fight, "MOB_LVL": fight["MOB_LVL"] + 5})
        self.assertEqual(seen, [dict(MOB_LVL=45, MOB_RAW_HIT=200.0), dict(MOB_LVL=50, MOB_RAW_HIT=200.0)])
        self.assertEqual(plain["profiles"][0]["fight"]["MOB_LVL"], 45)
        self.assertEqual(harder["profiles"][0]["fight"]["MOB_LVL"], 50)   # the profile records what was scored

    def test_a_pack_is_scored_against_the_enemy_of_the_dungeon_history(self):
        seen = []

        def score_profile(model, data, fight, samples, **kw):
            seen.append(fight)
            return dict(weights={}, replacements={}, auras=None, rows=[], gear={})

        def pull(t0):
            return dict(profile="Solo", level=45, seconds=20, enemies=[dict(life=20)], t0=t0, mana=1500, end=900,
                        cap=2000, swings=10, raw=250, boss_exclusion=None)

        sessions = {"a": dict(rows=[pull(i) for i in range(12)])}
        snap = dict(header=dict(guid="Player-1"), id=3)
        records = dict(equipped=[], bags=[], slots={})
        model = types.SimpleNamespace(SurvivalRateError=ValueError, RES_STAT={})
        group = [(dict(index=1), {})]
        outdoor = dict(MOB_LVL=54, MOB_RAW_HIT=105.0, MOB_SPEED=3.4, N_MOBS=1, PHYS_SHARE=1.0)
        with patch.object(scores, "check_resistances"), \
                patch.object(scores, "saved_character", return_value=(snap, records, {})), \
                patch.object(scores, "match_recordings", return_value=[]), \
                patch.object(scores, "encounter_groups",
                             return_value=("Outdoors", [("1 attacker", group), ("Boss", group)])), \
                patch.object(scores, "encounter_inputs", return_value=(outdoor, [], [(0.5, 12.0)])), \
                patch.object(scores.fpl_build, "load_model", return_value=model), \
                patch.object(scores.fpl_sv, "level_of", return_value=47), \
                patch.object(scores.encounter_scores, "aura_effects", return_value={}), \
                patch.object(scores.encounter_scores, "blessing_effects", return_value={}), \
                patch.object(scores.encounter_scores, "score_profile", side_effect=score_profile):
            cache = scores.build(dict(selection=dict(pull_levels=[47])), {}, dict(item_stats={}), sessions=sessions)
        history = scores.history_enemies(sessions, 47)["1 attacker"]
        self.assertEqual(set(history["samples"]), {(0.75, 20)})
        pack, boss = seen
        self.assertEqual((pack["MOB_LVL"], pack["MOB_RAW_HIT"], pack["MOB_SPEED"], pack["N_MOBS"]), (45, 250, 2.0, 1))
        self.assertEqual(pack["MOB_ARMOR"], ability_formulas.mob_armor(45))
        self.assertEqual(pack["PHYS_SHARE"], 1.0)                 # what the history does not measure stays
        self.assertEqual(boss, outdoor)                           # a named boss keeps its own pulls
        self.assertEqual(cache["profiles"][0]["enemy_history"], dict(pulls=12, weight=12.0))
        self.assertNotIn("enemy_history", cache["profiles"][1])
        self.assertIn("1 attacker: enemy from 12 dungeon pulls", item_score_report.report(cache))

    def test_a_profile_whose_damage_is_all_absorbed_is_scored_with_the_floor(self):
        calls = []

        def score_profile(model, data, fight, samples, **kw):
            calls.append(dict(fight))
            if "NET_FLOOR" not in fight:
                raise ValueError("covered")
            return dict(weights={"Spell power": 0.5}, replacements={}, auras=None, rows=[], gear={})

        snap = dict(header=dict(guid="Player-1"), id=3)
        records = dict(equipped=[], bags=[], slots={})
        model = types.SimpleNamespace(SurvivalRateError=ValueError, RES_STAT={}, FLOOR_SHARE=0.1)
        group = [(dict(index=1), {})]
        with patch.object(scores, "check_resistances"), \
                patch.object(scores, "saved_character", return_value=(snap, records, {})), \
                patch.object(scores, "match_recordings", return_value=[]), \
                patch.object(scores, "encounter_groups", return_value=("Outdoors", [("1 attacker", group)])), \
                patch.object(scores, "encounter_inputs", return_value=(dict(MOB_LVL=46), [], [(0.5, 12.0)])), \
                patch.object(scores.fpl_build, "load_model", return_value=model), \
                patch.object(scores.fpl_sv, "level_of", return_value=49), \
                patch.object(scores.encounter_scores, "aura_effects", return_value={}), \
                patch.object(scores.encounter_scores, "blessing_effects", return_value={}), \
                patch.object(scores.encounter_scores, "score_profile", side_effect=score_profile):
            cache = scores.build(dict(selection=dict(pull_levels=[49])), {}, dict(item_stats={}))
        self.assertEqual(calls, [dict(MOB_LVL=46), dict(MOB_LVL=46, NET_FLOOR=0.1)])
        self.assertEqual(cache["omitted"], {})
        self.assertEqual((cache["profiles"][0]["label"], cache["profiles"][0]["survival_floor"]), ("1 attacker", 0.1))


class KitValues(unittest.TestCase):
    def test_net_of_the_enchant_and_only_where_the_kit_can_go(self):
        weights = {"Spell power": 0.5, "Armor": 0.05, "Strength": 0.2}
        link = "|Hitem:{}:{}:::::::48:1486::::::::|h[x]|h"
        worn = [dict(slot=5, item_level=46, link=link.format(1, 866), enchant={"Strength": 7}),
                dict(slot=7, item_level=46, link=link.format(2, ""), enchant={}),
                dict(slot=8, item_level=20, link=link.format(3, ""), enchant={}),
                dict(slot=10, item_level=46, link=link.format(4, 8489), enchant={})]
        kits = scores.kit_values(worn, weights)
        self.assertEqual(set(kits), {5, 7})
        self.assertAlmostEqual(kits[7]["value"], 2.5 + 1.6)
        self.assertEqual(kits[7]["enchant"], 0)
        self.assertAlmostEqual(kits[5]["value"], 2.5 + 1.6 - 1.4)
        self.assertEqual(kits[5]["enchant"], 866)
        unread = [dict(slot=5, item_level=46, link=link.format(1, 9), enchant={}, unscored=["Enchanted: +100 Health"])]
        self.assertEqual(scores.kit_values(unread, weights), {})
        unread = [dict(slot=5, item_level=46, link=link.format(1, 1843), enchant={})]
        self.assertEqual(scores.kit_values(unread, weights), {})
        partial = [dict(slot=8, item_level=46, link=link.format(1, 911), enchant={"Stamina": 5},
                        enchant_partial=["Enchanted: +5 Stamina and Minor Speed Increase"])]
        self.assertEqual(scores.kit_values(partial, weights), {})
