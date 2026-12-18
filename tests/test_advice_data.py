"""Tests for pipeline/advice_data.py: when a stored talent order is kept, the consumable groups the addon reads, and
the table it writes, on made-up data (no SavedVariables or logs needed)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lupa

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import advice_data as ad
from test_talent_path import NODES, snapshot

GUID = "Player-1-0000ABCD"
SAVED = {n["name"]: n["rank"] for n in NODES if n["rank"] > 0}
STEPS = [dict(level=49, name="Iron Creed", rank=2, max=3, value=5.7),
         dict(level=50, name="Iron Creed", rank=3, max=3, value=11.6),
         dict(level=51, name="Toughness", rank=4, max=5, value=15.8)]


def plan(**changes):
    return dict(dict(model="described", schema=ad.SCHEMA, character_guid=GUID, level=48,
                     snapshot_id=7, points=sum(SAVED.values()),
                     saved=dict(SAVED), steps=[dict(s) for s in STEPS]), **changes)


def row(name, item, group, value, per_hour, kind="elixir", level=1, buff=None):
    r = dict(name=name, item=item, group=group, kind=kind, level=level, value=value, per_hour=per_hour,
             per_gold=value / per_hour if per_hour else None, price=100, effect={"Stamina": 1}, minutes=60)
    if buff:
        r["buff"] = buff
    return r


class PlanTest(unittest.TestCase):
    def test_a_plan_is_kept_while_the_saved_build_is_on_it(self):
        self.assertEqual(ad.ranked(snapshot()), SAVED)
        self.assertTrue(ad.usable(plan(), GUID, 48, SAVED))
        after_two = dict(SAVED, **{"Iron Creed": 3})
        self.assertTrue(ad.usable(plan(), GUID, 50, after_two))
        self.assertTrue(ad.usable(plan(), GUID, 50, dict(after_two, Toughness=4)))

    def test_a_point_elsewhere_another_character_or_three_levels_on_search_again(self):
        self.assertFalse(ad.usable(plan(), GUID, 49, dict(SAVED, Anticipation=1)))    # a point off the order
        self.assertFalse(ad.usable(plan(), GUID, 49, dict(SAVED, Toughness=4)))       # a later step taken first
        self.assertFalse(ad.usable(plan(), "Player-1-00000001", 48, SAVED))
        self.assertTrue(ad.usable(plan(), GUID, 50, SAVED))
        self.assertFalse(ad.usable(plan(), GUID, 48 + ad.REPLAN_LEVELS, SAVED))
        self.assertFalse(ad.usable(plan(), GUID, 47, SAVED))                          # a plan from a later level
        self.assertFalse(ad.usable(plan(schema=0), GUID, 48, SAVED))
        self.assertFalse(ad.usable(None, GUID, 48, SAVED))
        self.assertFalse(ad.usable({"schema": ad.SCHEMA}, GUID, 48, SAVED))           # a cut-off file

    def test_a_plan_from_the_other_search_is_searched_again(self):
        old = plan()
        del old["model"]
        self.assertFalse(ad.usable(old, GUID, 48, SAVED))
        self.assertFalse(ad.usable(plan(model="formula"), GUID, 48, SAVED))
        self.assertFalse(ad.usable(plan(), GUID, 48, SAVED, "events"))
        self.assertTrue(ad.usable(plan(model="events"), GUID, 48, SAVED, "events"))

    def test_kept_consumables_hold_for_the_same_character_within_three_levels(self):
        kept = dict(schema=ad.SCHEMA, character_guid="Player-1", level=48, budget=5.0, consumables=[dict(group="oil")])
        self.assertTrue(ad.kept_usable(kept, "Player-1", 48))
        self.assertTrue(ad.kept_usable(kept, "Player-1", 48 + ad.REPLAN_LEVELS - 1))
        self.assertFalse(ad.kept_usable(kept, "Player-1", 48 + ad.REPLAN_LEVELS))
        self.assertFalse(ad.kept_usable(kept, "Player-2", 48))
        self.assertFalse(ad.kept_usable(dict(kept, consumables=[]), "Player-1", 48))
        self.assertFalse(ad.kept_usable(None, "Player-1", 48))

    def test_a_missing_or_damaged_plan_file_reads_as_none(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "plan.json"
            self.assertIsNone(ad.load_plan(path))
            path.write_text('{"cut off', encoding="utf-8")
            self.assertIsNone(ad.load_plan(path))
            path.write_text(json.dumps(plan()), encoding="utf-8")
            self.assertEqual(ad.load_plan(path), plan())

    def test_the_addon_gets_the_steps_without_their_values(self):
        table = ad.talents_table(plan())
        self.assertEqual((table["level"], table["points"]), (48, sum(SAVED.values())))
        self.assertEqual(table["steps"][0], dict(level=49, name="Iron Creed", rank=2, max=3))


class ConsumablesTest(unittest.TestCase):
    TABLE = [row("Cheap Armor", 1, "armor", 10, 0.1, buff=101), row("Better Armor", 2, "armor", 20, 0.3, buff=102),
             row("Dear Armor", 3, "armor", 30, 5.0, buff=103, level=55),
             row("Fish", 4, "food", 16, 0.05, kind="food"), row("Roast", 5, "food", 12, 0.5, kind="food"),
             dict(row("Stone", 6, "weapon", 40, 0.01, kind="weapon"), effect={"weapon_damage": 8}),   # left out
             row("Oil", 11, "weapon", 7, 0.01, kind="weapon"),               # checked by the main hand's enchant
             row("Unbuffed", 7, "mystery", 9, 0.01),                         # no buff ID: left out
             row("Potion", 8, "potion", 99, 0.01, kind="potion", buff=108),   # not kept up
             row("Dear Power", 9, "power", 25, 2.0, buff=109),
             row("Worthless", 10, "junk", 0, 0.01, buff=110)]

    def test_groups_hold_what_the_addon_can_check_best_first(self):
        groups = ad.consumable_groups(self.TABLE, 48, budget=0.5)
        self.assertEqual([g["group"] for g in groups], ["armor", "power", "food", "weapon"])
        armor, power, food, oil = groups
        self.assertEqual((oil["kind"], [i["name"] for i in oil["items"]]), ("weapon", ["Oil"]))
        self.assertEqual([i["name"] for i in armor["items"]], ["Dear Armor", "Better Armor", "Cheap Armor"])
        self.assertEqual(armor["items"][1], dict(item=2, name="Better Armor", level=1, value=20, buff=102))
        self.assertEqual((armor["kind"], food["kind"]), ("elixir", "food"))
        self.assertNotIn("buff", food["items"][0])
        # a buff the export's table lacks would stop the export when a snapshot has it: the consumable is left out
        groups = ad.consumable_groups(self.TABLE, 48, budget=0.5, exported={101: {}, 103: {}})
        self.assertEqual([[i["name"] for i in g["items"]] for g in groups],
                         [["Dear Armor", "Cheap Armor"], ["Fish", "Roast"], ["Oil"]])
        self.assertEqual(groups[0]["buy"], 1)

    def test_buy_is_the_buying_orders_item_within_the_budget(self):
        by_group = {g["group"]: g for g in ad.consumable_groups(self.TABLE, 48, budget=0.5)}
        # Fish 0.05, Cheap Armor 0.10, then Better Armor in its place for 0.20 more: 0.35 gold per hour in all.
        # Dear Power would take it to 2.35, and Dear Armor needs level 55.
        self.assertEqual(by_group["food"]["buy"], 4)
        self.assertEqual(by_group["armor"]["buy"], 2)
        self.assertNotIn("buy", by_group["power"])
        tight = {g["group"]: g for g in ad.consumable_groups(self.TABLE, 48, budget=0.2)}
        self.assertEqual(tight["armor"]["buy"], 1)
        none = ad.consumable_groups([dict(r, per_hour=None, per_gold=None, price=None) for r in self.TABLE], 48)
        self.assertFalse(any("buy" in g for g in none))                      # no prices: nothing to buy is named


class MainTest(unittest.TestCase):
    """main() with the export, the talent search and the stat model replaced."""

    def run_main(self, d, *extra, orders=None, rows=None, config=()):
        out = Path(d) / "AdviceData.lua"
        snap = snapshot()
        ctx = mock.Mock()
        ctx.base.snap, ctx.saved = snap, {n["name"]: n["rank"] for n in NODES}
        ctx.nodes = {n["name"]: dict(max=n["max_rank"]) for n in NODES}
        result = dict(steps=[dict(level=s["level"], name=s["name"], rank=s["rank"], value=s["value"]) for s in STEPS])
        orders = orders or mock.Mock(return_value=(ctx, 48, [(None, result)]))
        patches = [mock.patch.object(ad.model_modes, "load_inputs",
                                     return_value={"saved_variables": str(Path(d) / "sv.lua")}),
                   mock.patch.object(ad.fpl_common, "load_constants", return_value={}),
                   mock.patch.object(ad.fpl_sv, "load_sv", return_value={}),
                   mock.patch.object(ad.fpl_build, "load_model", return_value=None),
                   mock.patch.object(ad.fpl_sv, "level_of", return_value=48),
                   mock.patch.object(ad.recordings, "saved_character", return_value=(snap, None, None)),
                   mock.patch.object(ad.tp, "orders", orders),
                   mock.patch.object(ad.cs, "load_config", return_value=list(config)),
                   mock.patch.object(ad.cs, "rows", rows or mock.Mock(return_value=ConsumablesTest.TABLE)),
                   mock.patch.object(sys, "argv", ["advice_data.py", "--inputs", "x.json", "--out", str(out), *extra]),
                   mock.patch("builtins.print")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        try:
            ad.main()
        finally:
            for p in patches:
                p.stop()
        lua = lupa.LuaRuntime(unpack_returned_tuples=True)
        lua.execute(out.read_text(encoding="utf-8"))
        return lua.globals().FPLAdvice, orders

    def test_the_table_loads_in_lua_and_the_plan_is_searched_once(self):
        with tempfile.TemporaryDirectory() as d:
            plan_file = Path(d) / "talent-plan.json"
            rows = mock.Mock(return_value=ConsumablesTest.TABLE)
            table, orders = self.run_main(d, "--plan", str(plan_file), rows=rows)
            self.assertEqual((table.schema, table.character_guid, table.level), (ad.SCHEMA, GUID, 48))
            steps = table.talents.steps
            self.assertEqual([(steps[i].level, steps[i].name, steps[i].rank, steps[i].max) for i in (1, 2, 3)],
                             [(49, "Iron Creed", 2, 3), (50, "Iron Creed", 3, 3), (51, "Toughness", 4, 5)])
            self.assertEqual(table.talents.points, sum(SAVED.values()))
            self.assertEqual([table.consumables[i].group for i in (1, 2, 3)], ["armor", "power", "food"])
            self.assertEqual((table.consumables[1].buy, table.budget), (2, ad.BUDGET))
            self.assertEqual(rows.call_args[0][3], {})      # no Auctionator file beside the save: valued unpriced
            self.assertEqual(orders.call_count, 1)
            self.assertEqual(json.loads(plan_file.read_text(encoding="utf-8"))["saved"], SAVED)
            _, again = self.run_main(d, "--plan", str(plan_file), orders=orders)
            self.assertEqual(again.call_count, 1)                           # kept from the plan file
            _, forced = self.run_main(d, "--plan", str(plan_file), "--replan", orders=orders)
            self.assertEqual(forced.call_count, 2)

    def test_a_failed_replan_keeps_the_current_builds_usable_order(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "talents.json")
            self.run_main(d, "--plan", path)
            failing = mock.Mock(side_effect=ValueError("incomplete history"))
            table, _ = self.run_main(d, "--plan", path, "--replan", orders=failing)
            failing.assert_called_once()
            self.assertEqual(table.talents.steps[1].name, STEPS[0]["name"])

    def test_a_failed_search_still_writes_the_consumables_and_two_failures_write_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            failing = mock.Mock(side_effect=ValueError("the saved build has no priority that runs"))
            table, _ = self.run_main(d, orders=failing)
            self.assertIsNone(table.talents)
            self.assertEqual(table.consumables[1].group, "armor")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(SystemExit) as raised, mock.patch("sys.stderr"):
                self.run_main(d, orders=failing, rows=mock.Mock(side_effect=ValueError("no model")))
            self.assertEqual(raised.exception.code, 2)
            self.assertFalse((Path(d) / "AdviceData.lua").exists())


    def test_kept_groups_are_regrouped_by_the_current_config(self):
        # groups kept by a build whose config had the Protection scroll in a group of its own ("scroll armor")
        kept = dict(schema=ad.SCHEMA, character_guid=GUID, level=48, budget=0.5, consumables=[
            dict(group="armor", kind="elixir", buy=13445, items=[dict(item=13445, name="Greater Defense", level=43,
                                                                      value=28.2, buff=11348)]),
            dict(group="scroll armor", kind="scroll", buy=10305, items=[dict(item=10305, name="Protection IV",
                                                                             level=45, value=14.6, buff=12175)]),
            dict(group="food", kind="food", items=[dict(item=6887, name="Yellowtail", level=35, value=9.0)])])
        config = [dict(item=13445, group="armor"), dict(item=10305, group="armor"), dict(item=6887, group="food")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "kept.json"
            path.write_text(json.dumps(kept), encoding="utf-8")
            failing = mock.Mock(side_effect=ValueError("no values from this export"))
            table, _ = self.run_main(d, "--kept", str(path), rows=failing, config=config)
            groups = [table.consumables[i] for i in range(1, len(table.consumables) + 1)]
            self.assertEqual([g.group for g in groups], ["armor", "food"])
            armor = groups[0]
            self.assertEqual([armor["items"][i].item for i in (1, 2)], [13445, 10305])
            self.assertEqual((armor.kind, armor.buy), ("elixir", 13445))
        # without a config (it did not load) the renamed groups still merge
        self.assertEqual([g["group"] for g in ad.regroup(kept["consumables"], [])], ["armor", "food"])
        with mock.patch.object(ad.cs, "load_config", side_effect=OSError("no config")):
            self.assertEqual([g["group"] for g in ad.regrouped(kept["consumables"])], ["armor", "food"])
        # an item the config no longer lists, in a group that was not renamed, keeps its stored group
        self.assertEqual([g["group"] for g in ad.regroup([dict(kept["consumables"][2], group="fish")], [])],
                         ["fish"])


class CheckedPlan(unittest.TestCase):
    """A new talent search replaces the stored order only when its final build wins on whole runs."""

    def plan(self, level, saved, names, first):
        ranks, steps = dict(saved), []
        for k, name in enumerate(names):
            ranks[name] = ranks.get(name, 0) + 1
            steps.append(dict(level=first + k, name=name, rank=ranks[name], max=5, value=float(k)))
        return dict(schema=1, model="events", character_guid="G", level=level, snapshot_id=1, points=0,
                    saved=dict(saved), steps=steps)

    def setUp(self):
        self.old = self.plan(52, {"Redoubt": 5}, ["Arbiter", "Deflection", "Deflection", "Deflection"], 53)
        self.ranks = {"Redoubt": 5, "Arbiter": 1, "Deflection": 1}
        self.new = self.plan(54, self.ranks, ["Toughness", "Deflection"], 55)
        self.calls = []

    def check(self, answer):
        def run(kept, searched):
            self.calls.append((kept, searched))
            return answer, "note"
        return run

    def test_the_stored_order_stays_unless_the_new_build_wins(self):
        plan, note = ad.checked_plan(self.old, self.new, self.ranks, self.check(False))
        self.assertEqual(self.calls, [({"Deflection": 2}, {"Toughness": 1, "Deflection": 1})])
        self.assertEqual([(s["level"], s["name"], s["rank"]) for s in plan["steps"]],
                         [(55, "Deflection", 2), (56, "Deflection", 3)])
        self.assertEqual((plan["level"], plan["saved"], plan["checked"]), (54, self.ranks, "whole runs"))
        self.assertIn("kept the earlier talent order", note)

    def test_the_new_order_is_taken_when_it_wins_or_the_check_cannot_run(self):
        for answer in (True, None):
            plan, note = ad.checked_plan(self.old, self.new, self.ranks, self.check(answer))
            self.assertIs(plan, self.new)
            self.assertEqual(note, "note")

    def test_no_check_when_the_builds_match_or_the_old_plan_no_longer_holds(self):
        same = self.plan(54, self.ranks, ["Deflection", "Deflection"], 55)
        self.assertEqual(ad.checked_plan(self.old, same, self.ranks, self.check(False)), (same, None))
        off = {"Redoubt": 5, "Toughness": 1}
        self.assertEqual(ad.checked_plan(self.old, self.new, off, self.check(False)), (self.new, None))
        self.assertEqual(ad.checked_plan(None, self.new, self.ranks, self.check(False)), (self.new, None))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
