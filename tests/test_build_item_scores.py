"""Tests of pipeline/build_item_scores.py: which native pulls feed each encounter group, the check that a cached
export comes from the same recording, item variant keys, and scoring with adjusted fight inputs."""

import types
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import build_item_scores as scores


class ScoreProvenance(unittest.TestCase):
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

    def test_cached_export_requires_same_native_recording(self):
        native = self.native(1, 3)
        row = {**native, "log": native["log"].removeprefix("Archive-"), "start_mana": 0.5, "length": 12.01}
        rules = dict(pull_rules=scores.fe.pc.PULL_RULES)
        data = dict(selection=rules, per_pull=[row, dict(skip="short coverage")])
        with patch.object(scores.fe, "find_logs", return_value=[native["log"]]), \
                patch.object(scores.fe, "parse_logs", return_value=([native], [])):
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
        with patch.object(scores.fe, "find_logs", return_value=[native["log"]]), \
                patch.object(scores.fe, "parse_logs", return_value=([native], [])):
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
    def test_an_encounter_is_scored_with_the_adjusted_inputs(self):
        seen = []

        def score_profile(model, data, fight, samples):
            seen.append(fight)
            return dict(weights={}, replacements={}, auras=None, rows=[])

        snap = dict(header=dict(guid="Player-1"), id=3)
        records = dict(equipped=[], bags=[], slots={})
        model = types.SimpleNamespace(SurvivalRateError=ValueError, RES_STAT={})
        group = [(dict(index=1), None)]
        measured = dict(MOB_LVL=45, MOB_RAW_HIT=200.0)
        with patch.object(scores, "check_resistances"), \
                patch.object(scores, "saved_character", return_value=(snap, records, {})), \
                patch.object(scores, "match_recordings", return_value=[]), \
                patch.object(scores, "encounter_groups", return_value=("Dungeon", [("1 attacker", group)])), \
                patch.object(scores, "encounter_inputs", return_value=(measured, [], [(0.5, 12.0)])), \
                patch.object(scores.fe, "load_model", return_value=model), \
                patch.object(scores.fe, "level_of", return_value=48), \
                patch.object(scores.encounter_scores, "score_profile", side_effect=score_profile):
            data = dict(selection=dict(pull_levels=[47]))
            plain = scores.build(data, {}, dict(item_stats={}))
            harder = scores.build(data, {}, dict(item_stats={}),
                                  adjust_fight=lambda fight: {**fight, "MOB_LVL": fight["MOB_LVL"] + 5})
        self.assertEqual(seen, [dict(MOB_LVL=45, MOB_RAW_HIT=200.0), dict(MOB_LVL=50, MOB_RAW_HIT=200.0)])
        self.assertEqual(plain["profiles"][0]["fight"]["MOB_LVL"], 45)
        self.assertEqual(harder["profiles"][0]["fight"]["MOB_LVL"], 50)   # the profile records what was scored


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
