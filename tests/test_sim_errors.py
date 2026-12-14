"""pipeline/sim_errors.py: grouping the replay's differences from the log, and the simulator's per-enemy record."""
import unittest

import checkout_paths  # noqa: F401  (pipeline/ and model/ on the import path)
import pull_sim as ps
import sim_errors as se
from test_pull_sim import SPELLS, mobs, one, setup


def pull(zone, band, log, mean, variance, index=0, enemy="Scarab", swings=50):
    cells = {"Blocks": [log, mean, variance]}
    return dict(zone=zone, log="a.txt", index=index, start="2026-12-09 02:04:00", level=47, enemy_level=45,
                measures=dict(cells), groups={"Run": zone, "Pack size": band},
                enemies=[dict(npc=7269, name=enemy, level=45, swings=swings, measures=dict(cells))])


class PerEnemyRecord(unittest.TestCase):
    def test_enemy_rows_add_up_to_the_pull_counts(self):
        r = one(setup(), ps.Encounter(mobs=mobs(3), max_seconds=60), policy=ps.Priority(tuple(SPELLS)), seed=5)
        self.assertEqual(len(r.by_mob), 3)
        for key in ("miss", "dodge", "parry", "block", "crit", "crush"):
            self.assertEqual(sum(m[key] for m in r.by_mob), r.counts[key])
        self.assertEqual(sum(m["swings"] for m in r.by_mob), r.counts["swings_in"])
        self.assertAlmostEqual(sum(m["taken"] for m in r.by_mob), r.taken["melee"])
        self.assertAlmostEqual(sum(m["raw"] for m in r.by_mob), r.taken["raw"])


class Grouping(unittest.TestCase):
    def test_creature_id(self):
        self.assertEqual(se.npc_of("Creature-0-4444-209-1234-7269-00001A2B3C"), 7269)
        self.assertIsNone(se.npc_of("Player-6925-003DB1F8"))
        self.assertIsNone(se.npc_of(None))

    def test_bands(self):
        self.assertEqual([se.named(n, se.BANDS) for n in (1, 2, 4, 5, 9)],
                         ["1 attacker", "2-4 attackers", "2-4 attackers", "5+ attackers", "5+ attackers"])
        self.assertEqual(se.named(-1, se.GAPS), "higher-level enemy")
        self.assertEqual(se.named(0, se.GAPS), "enemy 0-2 levels below")
        self.assertEqual(se.named(100, se.BANDS), "5+ attackers")
        self.assertEqual(se.named(28, se.GAPS), "enemy 6+ levels below")

    def test_cell_z_uses_the_summed_variance(self):
        c = se.cell([[10, 13, 4.0], [20, 21, 12.0]])
        self.assertEqual((c["log"], c["sim"], c["pulls"]), (30, 34, 2))
        self.assertAlmostEqual(c["z"], 4 / 4.0)
        self.assertAlmostEqual(c["bias"], 34 / 30 - 1)
        self.assertIsNone(se.cell([[5, 5, 0.0]])["z"])

    def test_constant_errors_do_not_cancel_and_zero_log_totals_remain_visible(self):
        rows = [pull("Coast", "1 attacker", x, y, 0, index=i)
                for i, (x, y) in enumerate([(0, 2), (2, 0), (3, 3), (0, 1e-12)])]
        self.assertEqual(len(se.constant_mismatches(rows)["Blocks"]), 2)
        self.assertEqual(se._cell_text(se.cell([[0, 2, 0]])), "+2.0 vs 0")
        text = "\n".join(se.lines(se.breakdown(rows), rows, 20))
        self.assertIn("Differences with no variation", text)
        self.assertIn("| Blocks | 2 |", text)

    def test_each_response_requires_a_distinct_earlier_swing_on_the_same_enemy(self):
        absorb = dict(target="a", event="SWING_MISSED", miss_type="ABSORB", t=1, order=3)
        spike = dict(target="a", name="Mithril Shield Spike", t=1.12, order=6)
        trace = dict(incoming=[absorb, dict(absorb, order=4)], damage=[
            dict(spike, t=1, order=2), dict(spike, t=.99, order=1), dict(spike, target="b"),
            dict(spike, t=1.121)])
        self.assertEqual(se.replay.hidden_blocks(trace), set())
        trace["damage"] = [spike, dict(spike, name="Holy Shield")]
        self.assertEqual(se.replay.hidden_blocks(trace), {0})
        self.assertEqual(se.enemy_log(trace)["a"]["Blocks"], 1)
        trace["damage"].append(dict(spike, order=7))
        self.assertEqual(se.replay.hidden_blocks(trace), {0, 1})
        trace["incoming_damage"] = [dict(target="a", event="SPELL_DAMAGE", t=1.01, order=5, blocked=15)]
        self.assertEqual(se.replay.hidden_blocks(trace), {0})
        trace["incoming"].append(dict(absorb, miss_type="BLOCK", order=5))
        self.assertEqual(se.replay.hidden_blocks(trace), set())
        self.assertEqual(se.enemy_log(trace)["a"]["Blocks"], 1)

    def test_enemy_log_counts_a_hidden_block(self):
        trace = dict(
            damage=[dict(name="Mithril Shield Spike", target="g1", t=3.02)],
            incoming=[dict(target="g1", event="SWING_DAMAGE", amount=80, blocked=58, crit=False, t=1.0),
                      dict(target="g1", event="SWING_DAMAGE", amount=300, blocked=0, crit=True, t=2.0),
                      dict(target="g1", event="SWING_MISSED", miss_type="ABSORB", t=3.0),
                      dict(target="g1", event="SWING_MISSED", miss_type="ABSORB", t=9.0),
                      dict(target="g1", event="SWING_MISSED", miss_type="DODGE", t=4.0),
                      dict(target="g2", event="SWING_MISSED", miss_type="PARRY", t=4.0)])
        got = se.enemy_log(trace)
        self.assertEqual(dict(got["g1"]), {"swings": 5, "Melee damage taken": 380, "Blocks": 2, "Crits taken": 1,
                                           "Dodges": 1})
        self.assertEqual(dict(got["g2"]), {"swings": 1, "Parries": 1})

    def test_breakdown_flags_only_the_group_that_disagrees(self):
        rows = [pull("Zul'Farrak", "5+ attackers", 10, 20, 4.0, index=i) for i in range(4)]
        rows += [pull("Zul'Farrak", "1 attacker", 10, 10.5, 4.0, index=10 + i, enemy="Troll", swings=5)
                 for i in range(4)]
        result = se.breakdown(rows)
        self.assertAlmostEqual(result["groups"]["Pack size"]["5+ attackers"]["Blocks"]["z"], 10.0)
        self.assertAlmostEqual(result["groups"]["Pack size"]["1 attacker"]["Blocks"]["z"], 0.5)
        self.assertEqual([e["name"] for e in result["enemies"]], ["Scarab"])       # Troll has 20 swings
        self.assertEqual(result["enemies"][0]["pulls"], 4)
        hits, tested = se.flagged(result)
        self.assertEqual(tested, 5)
        self.assertEqual({(g, k) for g, k, _, _ in hits},
                         {("All", "All replayed pulls"), ("Run", "Zul'Farrak"), ("Pack size", "5+ attackers"),
                          ("Enemy", "Scarab (45, Zul'Farrak)")})
        text = "\n".join(se.lines(result, rows, 200))
        self.assertIn("| Pack size | 5+ attackers | Blocks | 40 | 80.0 | +100.0% | +10.0 |", text)
        self.assertIn("5 cells tested, 4 listed", text)


if __name__ == "__main__":
    unittest.main()
