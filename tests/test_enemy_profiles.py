"""pipeline/enemy_profiles.py and the simulator's dual wielding enemy."""
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import enemy_profiles as ep
import pull_sim as ps
from test_pull_sim import mobs, one, setup


def sessions(**kinds):
    """One session per key with one pull; kinds are name=(id, rolls, misses)."""
    return {key: dict(rows=[dict(enemies=[dict(id=npc, name=name, rolls=rolls, misses=misses)
                                          for name, (npc, rolls, misses) in group.items()])])
            for key, group in kinds.items()}


class DualWield(unittest.TestCase):
    def test_the_misses_decide_or_leave_it_open(self):
        self.assertIs(ep.dual_wield(273, 70, 0.07), True)       # Gelihast: 25.6%
        self.assertIs(ep.dual_wield(757, 57, 0.07), False)      # Krol'dok Brute: 7.5%
        self.assertIsNone(ep.dual_wield(12, 2, 0.07))
        self.assertIsNone(ep.dual_wield(0, 0, 0.07))

    def test_ids_come_from_the_sessions_not_skipped(self):
        history = sessions(a=dict(Gelihast=(6243, 200, 52), Brute=(1, 400, 30)),
                           b=dict(Monk=(4540, 150, 36), Brute=(1, 400, 26)))
        self.assertEqual(ep.dual_wielders(history), {6243, 4540})
        self.assertEqual(ep.dual_wielders(history, skip={"b"}), {6243})
        self.assertEqual(ep.dual_wielders(None), frozenset())

    def test_rows_scanned_before_the_counts_existed_are_ignored(self):
        history = dict(a=dict(rows=[dict(enemies=[dict(id=5, name="Old")])]))
        self.assertEqual(ep.tallies(history), {})
        self.assertEqual(ep.mark(history), frozenset())
        self.assertIs(history["a"]["rows"][0]["enemies"][0]["dual_wield"], False)

    def test_mark_sets_every_row(self):
        history = sessions(a=dict(Gelihast=(6243, 200, 52), Brute=(1, 400, 30)))
        ep.mark(history)
        flags = {e["name"]: e["dual_wield"] for e in history["a"]["rows"][0]["enemies"]}
        self.assertEqual(flags, dict(Gelihast=True, Brute=False))

    def test_session_key(self):
        self.assertEqual(ep.session_key("WoWCombatLog-121226_152209.txt"), "2026-12-12T15:22:09")
        self.assertEqual(ep.session_key("Archive-WoWCombatLog-110726_213548.txt"), "2026-11-07T21:35:48")
        self.assertIsNone(ep.session_key("notes.txt"))
        self.assertIsNone(ep.session_key(None))     # a pull the logs do not hold

    def test_the_simulated_enemy_misses_19_points_more(self):
        s = setup()
        plain = mobs(1, leave=600.0)
        both = tuple(replace(m, dual_wield=True) for m in plain)
        rate = {}
        for name, group in (("one", plain), ("two", both)):
            r = one(s, ps.Encounter(mobs=group, max_seconds=600), ps.Start(mana=0, seal=None), seed=2)
            rate[name] = r.counts["miss"] / r.counts["swings_in"]
        self.assertAlmostEqual(rate["two"] - rate["one"], ps.DUAL_WIELD_MISS, delta=0.05)


if __name__ == "__main__":
    unittest.main()
