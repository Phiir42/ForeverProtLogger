"""Check talent budgets, tree gates and rank effects independently of local logs."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
import talent_optimizer as opt
from rotation_search import Action, RotationRules


def saved_tree():
    nodes = []

    def add(name, tab, row, rank):
        nodes.append(dict(name=name, tab=tab, y=2130 + 600 * row, rank=rank,
                          max_rank=opt.CAPS.get(name, rank)))

    for i in range(4):
        add(f"Fixed {i}", 2, i, 5)
    add("Toughness", 2, 2, 3)
    add("Anticipation", 2, 3, 0)
    add("Holy Shield", 2, 4, 1)
    add("Other", 2, 4, 2)
    add("Iron Creed", 2, 5, 1)
    add("Shieldsworn", 2, 6, 0)
    add("Deflection", 3, 0, 0)
    add("Benediction", 3, 0, 5)
    add("Second row", 3, 1, 5)
    add("Pursuit of Justice", 3, 2, 2)
    return dict(nodes=nodes, points=39, unspent=0, summary="0/27/12")


class TalentOptimizer(unittest.TestCase):
    def test_legacy_gate_surplus_and_cap(self):
        self.assertEqual(opt.budgets(48, 39, 5), {39: 0})
        self.assertEqual(opt.budgets(48, 39, 6), {39: 0, 40: 6})
        self.assertEqual(opt.budgets(48, 42, 16), {42: 0, 43: 9, 44: 10})
        self.assertEqual(opt.budgets(59, 50, 16), {50: 0, 51: 6})
        self.assertEqual(opt.budgets(60, 51, 16), {51: 0})

    def test_rows_count_only_earlier_points_in_same_tab(self):
        nodes, old = opt.tree(saved_tree())
        self.assertFalse(opt.legal(nodes, dict(old, Benediction=4, Toughness=4)))
        self.assertFalse(opt.legal(nodes, dict(old, Toughness=1, **{"Iron Creed": 3})))
        rows = list(opt.candidates(nodes, old, range(39, 44), 2))
        self.assertIn(old, rows)
        self.assertEqual({sum(r.values()) for r in rows if r["Shieldsworn"]}, {43})
        self.assertTrue(all(opt.moved(old, r) <= 2 and r["Pursuit of Justice"] == 2 for r in rows))
        self.assertEqual(list(opt.candidates(nodes, old, [39], 0)), [old])

    def test_incomplete_or_staged_tree_fails(self):
        for change in (dict(points=40), dict(staged=True), dict(nodes=[]), dict(unnamed=1)):
            with self.assertRaises(ValueError):
                opt.tree({**saved_tree(), **change})

    def test_objectives_reject_losses_and_prefer_fewer_moves(self):
        _, old = opt.tree(saved_tree())
        alt = dict(old, Toughness=2, Anticipation=1)
        rows = [(alt, (12, 4, 1)), (old, (12, 4, 1)), (alt, (11, 3, 1)),
                (alt, (14, 6, 1)), (alt, (8, 1, 1))]
        self.assertEqual(dict(opt.winners(rows, (10, 5, 1), old)), {"Threat": rows[1], "Defense": rows[2]})

    def test_sheet_deltas_do_not_mutate_snapshot(self):
        _, old = opt.tree(saved_tree())
        base = SimpleNamespace(char=dict(DEF=200, ARMOR=1060, DODGE=1, PARRY=2, BLOCK=3))
        ch = opt.sheet(base, old, dict(old, Toughness=2, Anticipation=1, Deflection=1))
        self.assertEqual(ch.char["DEF"], 204)
        self.assertAlmostEqual(ch.char["PARRY"], 3.16)
        self.assertAlmostEqual(ch.char["ARMOR"], 1040)
        self.assertEqual(base.char["PARRY"], 2)

    def test_iron_creed_and_benediction_reuse_unmodified_rules(self):
        _, old = opt.tree(saved_tree())
        rt = opt.rt
        base = SimpleNamespace(char=dict(DEF=200, ARMOR=1060, DODGE=1, PARRY=2, BLOCK=3),
                               fight=dict.fromkeys(rt.FIGHT_KEYS, 1), formula_data=lambda _: {"TALENTS": {}})
        rules = RotationRules(100, {rt.STRIKE: Action(9, cooldown=10, threat=100),
                                    rt.FURY: Action(200), rt.SHIELD: Action(200)}, base_damage_per_second=10)
        with patch.object(opt.gear, "encounter_inputs", return_value=({}, [], [(1, 10)])), \
                patch.object(rt, "rules_for", return_value=(rules, {})) as calibrate:
            score, _, _ = opt.evaluator(base, old, [({}, {})], {}, False)
            for result, expected in [(score(old), (11, 9.88, 91)),
                                     (score(dict(old, Benediction=0, **{"Iron Creed": 3})), (13, 9.64, 90))]:
                for actual, value in zip(result, expected):
                    self.assertAlmostEqual(actual, value)
            calibrate.assert_called_once()

