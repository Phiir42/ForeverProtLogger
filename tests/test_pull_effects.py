"""Native effect timelines across pull boundaries, targets, casters and stacks."""
import json
from pathlib import Path
import tempfile
import unittest

from test_target_effects import ME, OTHER, MOB_A, MOB_B, MOB_C, SOF, aura, hit, died, kill, stamp
from pipeline import combatlog_lines
from pipeline import combatlog_pulls
from pipeline.performance_report import effect_lines


def parse(lines):
    consts = combatlog_lines.read_constants()
    consts["character"] = {"guid": ME}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "test.txt"
        path.write_text("\n".join(lines), encoding="utf-8")
        return combatlog_pulls.Parser(consts).run(path)


class PullEffects(unittest.TestCase):
    def test_carry_in_stacks_and_two_sources_on_the_same_target(self):
        ally = "Player-1-ABC"
        pull, = parse([
            aura(0, OTHER, MOB_A, 111, "Hex", kind="DEBUFF"),
            aura(0.1, OTHER, MOB_C, 111, "Hex"),
            hit(1, MOB_A, *SOF, 15, 15),
            aura(1.1, ally, MOB_A, 111, "Hex", kind="DEBUFF"),
            aura(1.2, OTHER, MOB_A, 111, "Hex", "SPELL_AURA_APPLIED_DOSE", "DEBUFF") + ",3",
            aura(1.3, OTHER, MOB_A, 111, "Hex", "SPELL_AURA_REFRESH", "DEBUFF"),
            aura(1.4, OTHER, MOB_A, 111, "Hex", "SPELL_AURA_REMOVED_DOSE", "DEBUFF") + ",2",
            aura(1.5, OTHER, MOB_A, 111, "Hex", "SPELL_AURA_REMOVED", "DEBUFF"),
            hit(2, MOB_A, *SOF, 15, 15),
            hit(3, MOB_B, *SOF, 15, 15),
            aura(4, ally, MOB_A, 111, "Hex", "SPELL_AURA_REMOVED", "DEBUFF")])
        a, b = pull["effects"]
        self.assertEqual([a["source"], b["source"]], [OTHER, ally])
        self.assertEqual((a["observed_at"], a["end"], b["end"]), (-1, 0.5, None))
        self.assertEqual([e["stacks"] for e in a["changes"]], [None, 3, 3, 2])
        self.assertEqual(a["hits"], {SOF[1]: 1})
        self.assertEqual(b["hits"], a["hits"])
        self.assertIn("carried", json.dumps(pull["effects"]))
        text = "\n".join(effect_lines([dict(label="Boss", effects=pull["effects"])]))
        self.assertIn("Hex [111]", text)
        self.assertIn("0.50 removed", text)
        self.assertIn("unknown", text)

    def test_player_debuff_counts_incoming_only_and_death_ends_it(self):
        damage = hit(2, MOB_A, *SOF, 15, 15).split("  ")[1].split(",")
        damage[1:5], damage[5:9] = damage[5:9], damage[1:5]
        pull, = parse([aura(0, MOB_A, ME, 22, "Net", kind="DEBUFF"),
                       aura(0.1, OTHER, ME, 23, "Buff"),
                       aura(0.2, ME, MOB_A, 24, "Mine", kind="DEBUFF"),
                       hit(1, MOB_A, *SOF, 15, 15), stamp(2) + "  " + ",".join(damage),
                       died(2.5, ME), hit(3, MOB_A, *SOF, 15, 15)])
        row, = pull["effects"]
        self.assertTrue(row["player"])
        self.assertEqual((row["name"], row["ended_by"], row["end"]), ("Net", "death", 1.5))
        self.assertEqual(row["hits"], {SOF[1]: 1})

    def test_removal_before_killing_hit_and_new_pull(self):
        first, second = parse([hit(0, MOB_A, *SOF, 15, 15), aura(1, OTHER, MOB_A, 22, "Burn"),
                               aura(2, OTHER, MOB_A, 22, "Burn", "SPELL_AURA_REMOVED"),
                               kill(2, MOB_A), hit(2, MOB_A, *SOF, 15, 15), died(2, MOB_A),
                               hit(20, MOB_A, *SOF, 15, 15)])
        self.assertEqual(first["effects"][0]["hits"], {SOF[1]: 1})
        self.assertFalse(second["effects"])

    def test_missing_caster_does_not_pick_one_of_two_copies(self):
        pull, = parse([hit(0, MOB_A, *SOF, 15, 15), aura(1, OTHER, MOB_A, 22, "Burn"),
                       aura(1.2, "Player-1-B", MOB_A, 22, "Burn"),
                       aura(2, "0000000000000000", MOB_A, 22, "Burn", "SPELL_AURA_REMOVED"),
                       hit(3, MOB_A, *SOF, 15, 15)])
        self.assertEqual([r["ended_by"] for r in pull["effects"]], ["ambiguous_removal"] * 2)
        self.assertFalse(any(r["hits"] for r in pull["effects"]))
