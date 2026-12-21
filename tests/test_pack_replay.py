"""Synthetic pack v1 saves and recorded-cast replays."""
import unittest
from types import SimpleNamespace

import checkout_paths  # noqa: F401
from test_pull_sim import setup, mobs
from model import pull_sim as ps
from pipeline import pack_replay as pr

GUID = "Creature-0-0-0-0-42-abc"
OTHER = GUID.replace("abc", "def")


def saved(rows, **options):
    pack = dict(v=1, ids=f"Player-A Player-B {GUID}", player=1, last=6, scans=7,
                stored=len(rows.split(";")), samples=rows)
    pack.update(options)
    return dict(start=100, duration=7, threat=dict(pack=pack))


def case(*enemies):
    sheet = setup()
    return SimpleNamespace(when="1970-01-01T00:01:40+00:00", setup=sheet, casts=[], runs=2, seed=1,
                           start=ps.Start(mana=sheet.char["MANA"]),
                           encounter=ps.Encounter(mobs=enemies, max_seconds=7))


def enemy(guid=OTHER):
    return mobs(guid=guid, leave=7, rival=ps.PartyDamage((1, 3), (10, 20), 7, 0))[0]


class Pack(unittest.TestCase):
    def compare(self, pull, *enemies):
        return pr.compare([(case(*(enemies or [enemy()])), None)], [pull])

    def test_measured_windows_and_independent_predictions(self):
        rows = "1 3 1 1 3 20 2 0 0 0;2 3 1 1 3 30 2 0 0 10000;3 3;4 3 1 1 3 40 2 0 0 ?"
        a = self.compare(saved(rows))
        self.assertEqual(a["party"], dict(n=2, measured=5000, predicted=10, bias=-4990, mae=5000))
        self.assertEqual(a["player"]["n"], 3)
        self.assertAlmostEqual(a["covered"], 2)
        self.assertAlmostEqual(a["hybrid"] - a["baseline"], 1)
        b = self.compare(saved(rows.replace("10000", "10").replace("3 30", "3 35")))
        for k in ("party", "player"):
            self.assertEqual(a[k]["predicted"], b[k]["predicted"])
        self.assertEqual(a["baseline"], b["baseline"])

    def test_ambiguous_kind_exact_match_and_offset(self):
        p = saved("1 3 1 1 3 1 2 0 0 20")
        p["start"] += 1
        self.assertEqual(self.compare(p, enemy(), enemy(OTHER+"2"))["party"]["n"], 0)
        self.assertEqual(self.compare(p, enemy(), enemy(GUID))["party"]["n"], 1)
        self.assertEqual(pr.compare([(case(enemy()), None)], [p, p])["party"]["n"], 0)

    def test_unknown_reset_and_stop(self):
        rows = "1 3 1 1 3 1 2 0 0 20;2 3 1 1 3 2 2 0 0 0;3 3 1 1 3 3 2 0 0 8"
        a = self.compare(saved(rows, stop="cap"))
        self.assertEqual(a["party"]["n"], 1)
        self.assertAlmostEqual(a["covered"], 1)
        self.assertEqual(self.compare(saved(rows.replace("0 20", "0 ?")))["party"]["n"], 2)

    def test_trace_changes_no_result_and_mixed_coverage_falls_back(self):
        c = case(enemy(), enemy(GUID.replace("42", "43")))
        trace = pr.Trace(c.setup, c.encounter, c.start, seed=1)
        trace.spans = {0: [], 1: []}
        result = trace.run()
        self.assertEqual(result, ps.Pull(c.setup, c.encounter, c.start, seed=1).run())
        p = saved("1 3 1 1 3 10 2 0 0 10000;2 3")
        report = pr.compare([(c, None)], [p])
        self.assertEqual(report["enemies"], 1)
        self.assertAlmostEqual(report["seconds"], 14)
        self.assertAlmostEqual(report["covered"], 1)
        self.assertIn("Top party member", " ".join(pr.lines(report)))

    def test_risk_integrates_steps_and_is_independent_of_event_boundaries(self):
        rival = ps.PartyDamage((1,), (100,), 3, 0)
        for spans in ([(0, 3, 0, 10)], [(0, 1, 0, 10), (1, 3, 10, 10)]):
            sample, delta, covered = pr.risk(spans, 0.5, 3, 22, rival)
            self.assertEqual(sample, 5)
            self.assertAlmostEqual(delta, -0.5)
            self.assertEqual(covered, 2.5)

    def test_mock_save_reaches_report_with_unchanged_point_units(self):
        from test_addon import S21ThreatSamplesTest, parse_saved
        from pipeline import fpl_sv

        g = S21ThreatSamplesTest().pack_game()
        g.lua.execute('ids.player="Player-A"; ids.party1="Player-B"; ids.nameplate1="' + GUID +
                      '"; ids.party1target=nil; ids.nameplate2=nil')
        g.enter_combat()
        g.advance(2.2)
        g.leave_combat()
        pull, = fpl_sv.recorded_pulls(parse_saved(g.save_sv()))
        self.assertEqual(pr.decode(pull)[2][GUID][0][1], {"Player-A": 0, "Player-B": 123})

    def test_invalid_and_legacy(self):
        row = "1 3 1 1 3 1 2 0 0 20"
        for p in [{}, saved(row, v=2), saved(row, stored=0), saved(row, last=9),
                  saved(row, player=0), saved(row+";"+row), saved(row.replace("20", "nan")),
                  saved(row.replace("2 0", "1 0")), saved(row, unknown_ids=1)]:
            self.assertEqual(self.compare(p)["party"]["n"], 0)
        self.assertIn("Pending", " ".join(pr.lines(None)))
