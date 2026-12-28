"""The log audits on the replay fixture's combat log (10 minutes of the 14 December 2026 Maraudon log, players
anonymised): shield_audit, enemy_observations, debuff_lines and reckoning_observations. The expected counts are
the audits' output on the fixture when these tests were written; a change to any of them is a change in what the
audit reads from a real log."""
import tempfile
import unittest
from collections import Counter

import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from pipeline import combatlog_lines
from pipeline import debuff_lines
from pipeline import enemy_observations
from pipeline import reckoning_observations
import replay_fixture
from pipeline import shield_audit

setUpModule = log_clock.read_as_local

ME = replay_fixture.CHARACTER["guid"]


class LogAudits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.log = replay_fixture.unpack(cls.folder.name)[0]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_shield_audit(self):
        stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
        counts, costs, levels = shield_audit.measure(combatlog_lines.iter_events(self.log, stats), ME)
        self.assertEqual(counts["Light's Fury grants"], 163)
        self.assertEqual(counts["Light's Fury removals"], 108)
        self.assertEqual(counts["Templar's Bulwark grants"], 2)
        self.assertEqual(counts["bulwark casts"], 2)
        self.assertEqual(counts["refunds"], 70)
        self.assertEqual(costs["Judgement"], Counter({0.91: 21}))
        self.assertEqual(costs["Consecration"], Counter({0.9: 10, 0.81: 2}))
        self.assertEqual(costs["Holy Strike"], Counter({0.88: 17}))
        self.assertEqual([(row["level"], row["hits"], row["damage"], row["shield"]) for row in levels],
                         [("43", 55, 2188, 2105), ("44", 48, 2148, 1970), ("45", 42, 1660, 1491),
                          ("42", 10, 318, 318)])

    def test_enemy_observations(self):
        found = enemy_observations.scan_log(self.log, ME)
        self.assertEqual({key: len(value) for key, value in found.items()},
                         {"units": 84, "swings": 747, "spells": 289, "gaps": 84, "levels": 0})
        names = Counter(unit[0] for unit in found["units"].values())
        self.assertIn("Putridus Trickster", names)
        self.assertIn("Corruptor", names)

    def test_debuff_lines(self):
        with open(self.log, encoding="utf-8") as fh:
            found = debuff_lines.scan(fh, ME)
        self.assertEqual((len(found["effects"]), len(found["dispels"]), len(found["casts"])), (113, 32, 6))
        self.assertEqual(sum(effect["on_me"] for effect in found["effects"]), 84)
        names = Counter(effect["name"] for effect in found["effects"])
        self.assertEqual(names.most_common(5), [("War Stomp", 20), ("Poison", 18), ("Poison Bolt", 16),
                                                ("Noxious Catalyst", 15), ("Gouge", 14)])

    def test_reckoning_observations(self):
        found = reckoning_observations.measure(self.log, replay_fixture.CHARACTER["name"])
        self.assertTrue(found["found_player"])
        self.assertEqual(found["date"], "2026-12-14")
        self.assertEqual(found["by_rank"]["?"], Counter({"blocks": 125, "full_absorbs": 60, "blocks_in_lockout": 42,
                                                         "block_procs": 42, "crits": 20, "crit_procs": 17,
                                                         "absorb_procs": 12, "unattributed_procs": 1}))


if __name__ == "__main__":
    unittest.main()
