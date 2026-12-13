"""Tests for pipeline/talent_tree.py: point budgets, tree gates, nearby builds and sheet changes on made-up trees."""
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
import talent_tree as tt


def saved_tree():
    nodes = []

    def add(name, tab, row, rank):
        nodes.append(dict(name=name, tab=tab, y=2130 + 600 * row, rank=rank,
                          max_rank=tt.CAPS.get(name, rank)))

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


class TalentBudgets(unittest.TestCase):
    def test_legacy_gate_surplus_and_cap(self):
        self.assertEqual(tt.budgets(48, 39, 5), {39: 0})
        self.assertEqual(tt.budgets(48, 39, 6), {39: 0, 40: 6})
        self.assertEqual(tt.budgets(48, 42, 16), {42: 0, 43: 9, 44: 10})
        self.assertEqual(tt.budgets(59, 50, 16), {50: 0, 51: 6})
        self.assertEqual(tt.budgets(60, 51, 16), {51: 0})

    def test_rows_count_only_earlier_points_in_same_tab(self):
        nodes, old = tt.tree(saved_tree())
        self.assertFalse(tt.legal(nodes, dict(old, Benediction=4, Toughness=4)))
        self.assertFalse(tt.legal(nodes, dict(old, Toughness=1, **{"Iron Creed": 3})))
        rows = list(tt.candidates(nodes, old, range(39, 44), 2))
        self.assertIn(old, rows)
        self.assertEqual({sum(r.values()) for r in rows if r["Shieldsworn"]}, {43})
        self.assertTrue(all(tt.moved(old, r) <= 2 and r["Pursuit of Justice"] == 2 for r in rows))
        self.assertEqual(list(tt.candidates(nodes, old, [39], 0)), [old])

    def test_incomplete_or_staged_tree_fails(self):
        for change in (dict(points=40), dict(staged=True), dict(nodes=[]), dict(unnamed=1)):
            with self.assertRaises(ValueError):
                tt.tree({**saved_tree(), **change})

    def test_objectives_reject_losses_and_prefer_fewer_moves(self):
        _, old = tt.tree(saved_tree())
        alt = dict(old, Toughness=2, Anticipation=1)
        rows = [(alt, (12, 4, 1)), (old, (12, 4, 1)), (alt, (11, 3, 1)),
                (alt, (14, 6, 1)), (alt, (8, 1, 1))]
        self.assertEqual(dict(tt.winners(rows, (10, 5, 1), old)), {"Threat": rows[1], "Defense": rows[2]})

    def test_sheet_deltas_do_not_mutate_snapshot(self):
        _, old = tt.tree(saved_tree())
        base = SimpleNamespace(char=dict(DEF=200, ARMOR=1060, DODGE=1, PARRY=2, BLOCK=3))
        ch = tt.sheet(base, old, dict(old, Toughness=2, Anticipation=1, Deflection=1))
        self.assertEqual(ch.char["DEF"], 204)
        self.assertAlmostEqual(ch.char["PARRY"], 3.16)
        self.assertAlmostEqual(ch.char["ARMOR"], 1040)
        self.assertEqual(base.char["PARRY"], 2)


def node(talents, name):
    return next(n for n in talents["nodes"] if n["name"] == name)


def probed_tree():
    """The probe lists purchased nodes. Supply the four unpurchased choices separately."""
    path = Path(__file__).resolve().parents[1] / "docs/probe/probe-0.1.3.txt"
    line = next(s for s in path.read_text(encoding="utf-8").splitlines() if "nodes with points (14):" in s)
    nodes = []
    for entry in line.split(": ", 1)[1].split("; "):
        name, rank, cap, x, y = re.fullmatch(r"(.+) (\d+)/(\d+) \(pos (\d+),(\d+)\)", entry).groups()
        nodes.append(dict(name=name, tab=2 if int(x) <= 6820 else 3, x=int(x), y=int(y),
                          rank=int(rank), max_rank=int(cap)))
    for name, tab, y, cap in (("Deflection", 3, 2130, 5), ("Anticipation", 2, 3930, 5),
                              ("Iron Creed", 2, 5130, 3), ("Shieldsworn", 2, 5730, 1)):
        nodes.append(dict(name=name, tab=tab, y=y, rank=0, max_rank=cap))
    return dict(nodes=nodes, points=37, unspent=0, summary="0/25/12")


class TalentLegality(unittest.TestCase):
    def test_reckoning_cannot_count_toward_holy_shield(self):
        talents = probed_tree()
        nodes, old = tt.tree(talents)
        self.assertFalse(tt.legal(nodes, dict(old, Toughness=2, Deflection=1)))
        node(talents, "Reckoning")["y"] = 2130
        with self.assertRaisesRegex(ValueError, "Reckoning"):
            tt.tree(talents)

    def test_probed_talent_positions_and_rank_limits(self):
        talents = probed_tree()
        for n in talents["nodes"]:
            if not n["rank"]:
                continue
            for key, wrong in [("x", n["x"] + 600), ("y", (2730 if n["y"] == 2130 else 2130)),
                               ("max_rank", 4 if n["max_rank"] == 5 else 5)]:
                with self.subTest(name=n["name"], key=key), patch.dict(n, {key: wrong}):
                    with self.assertRaisesRegex(ValueError, n["name"]):
                        tt.tree(talents)

    def test_invalid_saved_budget_cannot_create_a_legacy_projection(self):
        for level, saved in [(48, 38), (48, 45), (59, 52), (60, 50), (48, 39.5)]:
            with self.subTest(level=level, saved=saved), self.assertRaises(ValueError):
                tt.budgets(level, saved, 16)
        self.assertEqual(tt.budgets(48, 44, 0), {44: 0})

    def test_misplaced_unpurchased_nodes_cannot_bypass_tree_requirements(self):
        for name, change in [("Shieldsworn", dict(y=2130)), ("Shieldsworn", dict(visible=False)),
                             ("Anticipation", dict(tab=3)),
                             ("Holy Shield", dict(max_rank=2)), ("Deflection", dict(y=None))]:
            talents = saved_tree()
            node(talents, name).update(change)
            with self.subTest(name=name), self.assertRaises(ValueError):
                tt.tree(talents)

    def test_stoicism_cannot_supply_points_before_its_row(self):
        talents = probed_tree()
        talents["nodes"].append(dict(name="Stoicism", tab=2, y=2130, rank=0, max_rank=2))
        with self.assertRaisesRegex(ValueError, "Stoicism"):
            tt.tree(talents)

    def test_unreadable_ranks_totals_and_inconsistent_tabs(self):
        for change in [dict(unspent="<secret>"), dict(unspent=-1), dict(unspent=True),
                       dict(points=39.5), dict(summary="0/26/13"), dict(nodes=[None])]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                tt.tree(dict(saved_tree(), **change))
        for value in [None, False, 0.5, "<secret>"]:
            talents = saved_tree()
            node(talents, "Deflection")["rank"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                tt.tree(talents)

    def test_fixed_talents_still_need_their_prerequisites(self):
        talents = saved_tree()
        node(talents, "Other").update(name="Shield Specialization", y=3330)
        with self.assertRaises(ValueError):
            tt.tree(talents)
        node(talents, "Fixed 0")["name"] = "Redoubt"
        nodes, old = tt.tree(talents)
        self.assertFalse(tt.legal(nodes, dict(old, Redoubt=4)))
        self.assertFalse(tt.legal(nodes, dict(old, Deflection=6)))
        self.assertFalse(tt.legal(nodes, dict(old, Deflection=-1)))
        self.assertFalse(tt.legal(nodes, dict(old, Deflection=1.5)))
        node(talents, "Shield Specialization")["max_rank"] = 3
        with self.assertRaises(ValueError):
            tt.tree(talents)

    def test_saved_budget_not_spent_total_limits_unspent_point_choices(self):
        nodes, old = tt.tree(dict(saved_tree(), unspent=3))
        rows = list(tt.candidates(nodes, old, tt.budgets(48, 42, 9), 0))
        self.assertEqual({sum(r.values()) for r in rows}, {42, 43})
        self.assertTrue(all(tt.moved(old, r) == 0 for r in rows))
        self.assertEqual({sum(r.values()) for r in rows if r["Shieldsworn"]}, {43})


class TalentChoices(unittest.TestCase):
    def test_projected_budgets_cannot_select_a_loss_against_the_current_build(self):
        _, old = tt.tree(saved_tree())
        for metrics in [(9, 5, 10), (10, 6, 10), (9, 4, 10), (11, 6, 10)]:
            rows = [(dict(old, Toughness=4), metrics)]
            with self.subTest(metrics=metrics):
                self.assertEqual(list(tt.winners(rows, (10, 5, 10), old)), [])

    def test_toughness_does_not_scale_armor_from_other_sources(self):
        _, old = tt.tree(saved_tree())
        base = SimpleNamespace(char=dict(DEF=200, ARMOR=1565, DODGE=1, PARRY=2, BLOCK=3),
                               records=dict(equipped=[dict(stats={"Armor": 868}, enchant={"Armor": 32})],
                                            sets=[dict(stats={"Armor": 100})]))
        changed = tt.sheet(base, old, dict(old, Toughness=5))
        self.assertEqual(changed.char["ARMOR"], 1605)
        self.assertEqual(base.char["ARMOR"], 1565)
