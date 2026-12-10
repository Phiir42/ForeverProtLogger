"""Tests of pipeline/build_item_scores.py: which native pulls feed each encounter group, the check that a cached
export comes from the same recording, and item variant keys."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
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
        data = dict(per_pull=[row, dict(skip="short coverage")])
        with patch.object(scores.fe, "find_logs", return_value=[native["log"]]), \
                patch.object(scores.fe, "parse_logs", return_value=([native], [])):
            self.assertEqual(scores.match_recordings(data, {}), [(row, native)])
            for key, value in (("start", "2026-12-09T02:04:52.700"), ("length", 6), ("n_attackers", 1)):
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
