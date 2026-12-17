"""Wisdom pair diagnostics in new, archived and growing sessions."""
from collections import defaultdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import wisdom_observations as wc


class ClusterCache(unittest.TestCase):
    date = "2026-12-01T12:00:00"
    cfg = {"character": {"guid": "Player-1-123"}}

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / "WoWCombatLog-120126_120000.txt"
        self.path.write_text('Player-1-123,"Seal of Wisdom"', encoding="utf8")
        self.logs = self.enterContext(patch.object(wc.fpl_logs, "find_logs", return_value=[self.path]))
        self.hits = [(t, "Melee", {wc.S: 20166}) for t in (100, 130, 300)]
        self.gains = defaultdict(list, {wc.S: [115, 160, 330]})
        self.read = self.enterContext(patch.object(wc, "read", return_value=(self.hits, self.gains, 5)))

    def refresh(self):
        return wc.refresh(self.cfg, [], self.root)

    def report(self):
        return (self.root / "wisdom-validation.md").read_text(encoding="utf8")

    def legacy(self):
        stat = self.path.stat()
        row = dict(effect="Seal", trigger="Melee", rank=20166, weapon=5, n=7, hits=2, returns=2)
        session = dict(rows=[row], fingerprint=[stat.st_size, stat.st_mtime_ns])
        state = dict(version=1, guid=self.cfg["character"]["guid"], sessions={self.date: session})
        (self.root / "wisdom.json").write_text(json.dumps(state), encoding="utf8")
        return session

    def test_backfill_keeps_the_original_training_rows_even_when_the_old_log_was_offline(self):
        old = self.legacy()
        self.logs.return_value = []
        before = self.refresh()
        self.assertEqual(before["sessions"][self.date], old)
        self.assertIn("0 of 1 sessions", self.report())
        self.read.assert_not_called()
        self.logs.return_value = [self.path]
        after = self.refresh()
        self.assertEqual(after["history"], before["history"])
        self.assertEqual(after["checks"], before["checks"])
        self.assertEqual(after["sessions"][self.date]["rows"], old["rows"])
        self.assertIn("1 of 1 sessions", self.report())
        self.assertIn("| Seal | Melee | 1 | 0 | 0 | 1 | 0 | 1 | 1 |", self.report())
        self.assertIn(f"| {self.date} | Seal | Melee | 20166 | 100 | 30 | 15, 60 |", self.report())
        self.assertIn("independent rolls", self.report())
        self.assertEqual(self.refresh(), after)
        self.logs.return_value = []
        self.assertEqual(self.refresh(), after)
        self.read.assert_called_once()

    def test_new_session_reads_once_and_log_growth_replaces_pairs_without_retraining_on_them(self):
        state = self.refresh()
        self.read.assert_called_once()
        self.assertEqual(state["history"][0]["n"], 1)
        self.assertEqual(state["history"][0]["returns"], 1)
        pair, = state["sessions"][self.date]["clusters"]
        self.assertEqual((pair["weapon"], pair["pairs"], pair["two"]), (5, 1, 1))
        self.hits.insert(2, (160, "Melee miss", {}))
        self.path.write_text(self.path.read_text(encoding="utf8") + "\nmore", encoding="utf8")
        new = self.refresh()
        self.assertEqual(new["sessions"][self.date]["clusters"], [])
        self.assertEqual(new["history"], state["history"])
        self.assertNotIn("| Seal | Melee | 1 | 0 | 0 | 1 | 0 | 1 | 1 |", self.report())
        self.assertEqual(self.refresh(), new)
        self.assertEqual(self.read.call_count, 2)

    def test_existing_pairs_do_not_prevent_multi_target_backfill(self):
        session = self.legacy()
        session["clusters"] = []
        state = dict(version=1, guid=self.cfg["character"]["guid"], sessions={self.date: session})
        (self.root / "wisdom.json").write_text(json.dumps(state), encoding="utf8")
        after = self.refresh()["sessions"][self.date]
        self.assertEqual(after["multi_ground"], [])
        self.assertEqual(after["ground_ticks"], [])
        self.assertEqual(after["rows"], session["rows"])
        self.refresh()
        self.read.assert_called_once()

    def test_log_growing_during_backfill_leaves_the_previous_session_intact(self):
        old = self.legacy()

        def growing(path, guid, *, ground_casts=None):
            path.write_text('Player-1-123,"Seal of Wisdom"\nmore', encoding="utf8")
            return self.hits, self.gains, 5

        self.read.side_effect = growing
        self.assertEqual(self.refresh()["sessions"][self.date], old)
        self.read.side_effect = None
        session = self.refresh()["sessions"][self.date]
        self.assertEqual(session["rows"][0]["n"], 1)
        self.assertEqual(session["clusters"][0]["two"], 1)

    def test_log_moved_after_discovery_can_be_backfilled_from_archive(self):
        old = self.legacy()
        archive = self.path.with_name("Archive-" + self.path.name)
        self.path.rename(archive)
        self.assertEqual(self.refresh()["sessions"][self.date], old)
        self.assertIn("retain their isolated trials", self.report())
        self.logs.return_value = [archive]
        current = self.refresh()["sessions"][self.date]
        self.assertEqual(current["rows"], old["rows"])
        self.assertEqual(current["clusters"][0]["two"], 1)

    def test_no_wisdom_and_unordered_events_are_distinct(self):
        self.hits.reverse()
        self.assertIsNone(self.refresh()["sessions"][self.date]["clusters"])
        self.assertIn("0 of 1 sessions", self.report())
        self.path.write_text("No spells", encoding="utf8")
        self.assertEqual(self.refresh()["sessions"][self.date]["clusters"], [])
        self.assertIn("1 of 1 sessions", self.report())
        self.assertIn("No qualifying pairs", self.report())
        self.read.assert_called_once()
