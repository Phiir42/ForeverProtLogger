"""Rings and trinkets against both worn items: the PC's rows for each slot, the tooltip that compares the two swaps, and the
item it says to replace. The client is the mock one. The trinket values follow a table of level 54."""
import re
import unittest

import test_item_scores as scores
from harness import ITEM_SCORE_FILES, Game
from test_encounter_scores import item as record, measured_items
from test_model_modes import inputs_file, m
from model.encounter_scores import score_profile
from pipeline import gear_payload, inventory_verdicts, score_tables

HEADER, variant = scores.HEADER, scores.variant
PULLS = ("Boss A", "1 attacker", "2-4 attackers", "5+ attackers")
SHARES = (0.1, 0.2, 0.5, 0.2)


class Base(unittest.TestCase):
    render, shift, worn = (getattr(scores.ItemScoresTest, name) for name in ("render", "shift", "worn"))
    SLOT, LOC = 13, "INVTYPE_TRINKET"
    NAMES = "Essence", "Jewel"
    #            what each worn item is worth, by pull, and the candidate's change in place of each
    VALUES = (60.0, 0.0, 3.0, 60.0), (8.5, 11.0, 7.0, 8.5)
    FIRST, SECOND = (-41.5, 12.9, 13.6, -36.0), (10.0, 1.9, 9.6, 15.5)
    MARGIN = 3.0

    def setUp(self):
        self.game = Game(addon_files=ITEM_SCORE_FILES, prelude=scores.PRELUDE).login()
        self.game.lua.execute("""
            function TestWear(slot, id, name, loc, stamina)
                Mock.equip(slot, { id = id, name = name, q = 2, ilvl = 50, req = 45, loc = loc, classID = 4, subID = 0,
                    sell = 100, s = { STA = stamina } })
                return GetInventoryItemLink("player", slot)
            end""")
        g = self.game.G
        equipped, self.links = {}, []
        self.link = g.TestWear(self.SLOT, 40010, "Mark", self.LOC, 5)
        self.key = variant(self.link)
        for i, name in enumerate(self.NAMES):
            link = g.TestWear(self.SLOT + i, 40001 + i, name, self.LOC, 5)
            self.links.append(link)
            equipped[self.SLOT + i] = dict(key=variant(link), name=name, simple=True, stats={"Stamina": 5}, scores=[
                dict(value=v, survival=v / 2, margin=1.0) for v in self.VALUES[i]])
        for slot in range(1, 19):
            link = g.GetInventoryItemLink("player", slot)
            if link and slot != 4 and slot not in equipped:
                equipped[slot] = dict(key=variant(link), name=g.C_Item.GetItemInfo(link)[0], simple=False)
        self.cache = self.game.to_lua(dict(
            schema=1, character_guid=g.UnitGUID("player"), level=g.UnitLevel("player"), equipped=equipped, items={},
            profiles=[dict(label=label, share=share, weights={"Stamina": 1}, survival_weights={"Stamina": .5})
                      for label, share in zip(PULLS, SHARES)],
            slots={self.LOC: [self.SLOT, self.SLOT + 1]}, item_stats={"ITEM_MOD_STAMINA_SHORT": "Stamina"}))
        g.FPLGearScores = self.cache
        self.put(self.FIRST, self.SECOND)
        self.shift(False)

    def rows(self, slot, deltas, **more):
        return [dict(delta=d, slot=slot, survival=d / 2, margin=self.MARGIN, **more) for d in deltas]

    def put(self, first, second, key=None, name="Mark", **more):
        """Store a candidate as score_tables does: the better slot of each pull under scores, the other under other."""
        pairs = [sorted(pair, key=lambda r: (-r["delta"], r["slot"]))
                 for pair in zip(self.rows(self.SLOT, first), self.rows(self.SLOT + 1, second))]
        self.cache["items"][key or self.key] = self.game.to_lua(
            dict(name=name, scores=[a for a, _ in pairs], other=[b for _, b in pairs], **more))

    def block(self, link=None, **kw):
        lines = self.render(link, **kw)
        return lines[lines.index((HEADER, "FPL")) + 1:]


class BothSwaps(Base):
    def test_the_tooltip_compares_both_swaps_and_names_the_item_to_replace(self):
        # The Mark's better slot differs by pull: on one enemy the Essence does nothing. Over a whole run the Jewel goes.
        self.assertEqual(self.block(), [
            ("+1.9 to +15.5  Clear upgrade", None),
            ("Replace Jewel: better on every pull size tested.", None),
            ("  Instead of Jewel", "+1.9 to +15.5"), ("    Survival", "+0.9 to +7.8"),
            ("  Instead of Essence", "-36.0 to +13.6"), ("    Survival", "-18.0 to +6.8"), (scores.HINT, None)])

    def test_shift_has_a_column_for_each_swap(self):
        self.shift(True)
        lines = [(left, re.sub(r"\|c\w{8}|\|r", "", right or "")) for left, right in self.block()]
        self.assertEqual(lines[2:11], [
            ("  Instead of", "Jewel / Essence"), ("  Boss A", "+10.0 / -41.5"), ("    Survival", "+5.0 / -20.8"),
            ("  Single target", "+1.9? / +12.9"), ("    Survival", "+0.9 / +6.5"),
            ("  2-4 mobs", "+9.6 / +13.6"), ("    Survival", "+4.8 / +6.8"),
            ("  5+ mobs", "+15.5 / -36.0"), ("    Survival", "+7.8 / -18.0")])
        self.assertIn("Each column is one swap: the other ring or trinket stays on. The first is better over your usual mix of "
                      "pulls", dict(lines))
        colors = dict(self.block())["  Single target"]
        self.assertTrue(colors.startswith("|cff999999+1.9?|r / |cff82db"), colors)     # grey within the margin, then green

    def test_a_situation_shows_the_total_of_each_swap(self):
        self.cache["items"][self.key]["scores"][3]["scenarios"] = self.game.to_lua([dict(label="underwater", value=4.0)])
        self.shift(True)
        lines = [(left, re.sub(r"\|c\w{8}|\|r", "", right or "")) for left, right in self.block()]
        self.assertIn(("    Underwater", "+9.6 / +17.6"), lines)        # the row is the Essence's on 2-4 mobs

    def test_the_run_decides_between_two_good_swaps(self):
        self.put((9, 9, 5, 9), (4, 4, 12, 4))
        self.assertIn("Replace Jewel: better on every pull size tested.", dict(self.block()))
        for i, share in enumerate((0.1, 0.6, 0.1, 0.2), 1):
            self.cache["profiles"][i]["share"] = share
        self.assertIn("Replace Essence: better on every pull size tested.", dict(self.block()))
        for i in range(1, 5):
            self.cache["profiles"][i]["share"] = None                       # a table from before: pull sizes count alike
        self.assertIn("Replace Essence: better on every pull size tested.", dict(self.block()))

    def test_worse_than_both_says_to_keep_both(self):
        self.put((-9, -9, -9, -9), (-5, -5, -5, -5))
        lines = self.block()
        self.assertEqual(lines[:3], [("-5.0  Clear downgrade", None),
                                     ("Keep both trinkets: worse on every pull size tested.", None),
                                     ("  Instead of Jewel", "-5.0")])
        self.put((-9, -9, -9, -9), (-1, 6, -1, -1))
        self.assertEqual(self.block()[1][0], "If you wear it, replace Jewel: leans better on single target.")
        self.put((0, 0, 0, 0), (-1, -1, -1, -1))
        self.assertEqual(self.block()[:2], [("0.0  About the same", None), ("Keep both trinkets: no real difference.", None)])

    def test_a_unique_item_that_fits_one_slot_only(self):
        rows = self.rows(13, (7, 7, 7, 7))
        self.cache["items"][self.key] = self.game.to_lua(dict(name="Mark", barred=14, scores=rows))
        lines = self.block()
        self.assertEqual(lines[1][0], "Replace Essence: better on every pull size tested.")
        self.assertIn(("  Instead of Jewel", "can't be worn with Essence"), lines)
        self.shift(True)
        self.assertIn(("  Single target", "+7.0"), self.block())
        # with the Essence off since, nothing is known to be in the way
        self.game.G.TestWear(13, 40020, "Other", self.LOC, 5)
        self.assertNotIn("  Instead of Jewel", dict(self.block()))

    def test_a_table_without_the_second_rows_keeps_the_older_lines(self):
        self.cache["items"][self.key]["other"] = None
        lines = self.block()
        self.assertIn(("Compared with Jewel or Essence", None), lines)
        self.assertNotIn("  Instead of Jewel", dict(lines))

    def test_a_listed_item_reads_the_packed_rows(self):
        entry = dict(name="Mark", scores={i + 1: r for i, r in enumerate(self.rows(14, self.SECOND))},
                     other={i + 1: r for i, r in enumerate(self.rows(13, self.FIRST))})
        for name, value in gear_payload.pack_catalog({40010: entry, 5: dict(name="Belt", scores={1: dict(delta=1)})}).items():
            self.cache[name] = self.game.to_lua(value)
        want = self.block()
        self.cache["items"][self.key] = None
        self.assertEqual(self.block(), want)

    def test_an_estimate_from_stats_compares_both(self):
        self.cache["items"][self.key] = None
        self.game.lua.execute("""Mock.setBagItem(1, 2, { id = 40011, name = "Loot", q = 2, ilvl = 50, req = 40,
            loc = "INVTYPE_TRINKET", classID = 4, subID = 0, sell = 100, s = { STA = 12 } })""")
        self.cache["equipped"][14]["stats"]["Stamina"] = 2
        link = self.game.G.C_Container.GetContainerItemLink(1, 2)
        lines = self.block(link)
        self.assertIn(("  Instead of Jewel", "+10.0"), lines)
        self.assertIn(("  Instead of Essence", "+7.0"), lines)
        self.assertTrue(any(left.startswith("Replace Jewel") for left, _ in lines), lines)
        # a unique item whose other copy is worn as the second trinket can only take that one's place
        self.cache["equipped"][14]["key"] = "item:40011:9:0:0:0:0:0"
        data = self.game.to_lua(dict(lines=[dict(leftText="Loot"), dict(leftText="Unique")]))
        rows, _, _, _, _, other, barred = self.game.ns.itemEstimate.approximate(link, data, self.cache)
        self.assertEqual((rows[1]["slot"], len(other), barred), (14, 0, 13))


class WornNow(Base):
    """The gear changed after the PC built the table."""

    def wear(self, slot, item_id, name):
        return variant(self.game.G.TestWear(slot, item_id, name, self.LOC, 5))

    def test_both_swaps_compare_with_the_items_worn_now(self):
        before = self.block()
        new = self.wear(13, 40020, "Lens")
        self.put((-50, 5, 5, -50), (1, 1, 1, 1), key=new, name="Lens")     # its better slot was the Jewel's at times
        lines = self.block()
        self.assertIn(("  Instead of Lens", "+7.9 to +14.0"), lines)          # against the Lens: -41.5 + 50 and so on
        self.assertIn(("  Instead of Jewel", dict(before)["  Instead of Jewel"]), lines)
        self.assertFalse(any("when the scores were built" in left for left, _ in lines))

    def test_trinkets_that_changed_places_change_nothing(self):
        before = self.block()
        self.wear(13, 40002, "Jewel")
        self.wear(14, 40001, "Essence")
        self.assertEqual(self.block(), before)

    def test_one_moved_and_one_new(self):
        self.wear(14, 40001, "Essence")
        new = self.wear(13, 40020, "Lens")
        self.put((-50, 5, 5, -50), (1, 1, 1, 1), key=new, name="Lens")
        lines = dict(self.block())
        # the Essence in the Jewel's place: the change against the Jewel less what the Essence is worth over it
        self.assertEqual(lines["  Instead of Essence"], "-36.0 to +13.6")
        self.assertEqual(lines["  Instead of Lens"], "+7.9 to +14.0")

    def test_the_item_itself_is_worn_now(self):
        self.wear(14, 40010, "Mark")
        lines = self.block()
        self.assertIn("  Instead of Jewel", dict(lines))
        self.assertNotIn("  Instead of Essence", dict(lines))

    def test_the_item_taken_off_since(self):
        self.wear(14, 40010, "Mark")
        lines = self.block(self.links[1])
        self.assertIn(("  Instead of Mark", "-15.5 to -1.9"), lines)
        self.assertIn(("  Instead of Essence", "-51.5 to +11.0"), lines)     # the two items' own values
        self.assertIn("Keep both trinkets", lines[1][0])

    def test_an_empty_slot(self):
        self.game.equip(14, None)
        lines = self.block()
        self.assertIn(("  Instead of an empty slot", "+12.9 to +24.0"), lines)
        self.assertNotIn("  Instead of Essence", dict(lines))
        self.assertEqual(lines[1][0], "Put it in your empty trinket slot: better on every pull size tested.")

    def test_an_unreadable_slot_gives_no_clear_verdict(self):
        self.game.lua.execute("""local link = GetInventoryItemLink
            GetInventoryItemLink = function(unit, slot)
                if slot == 14 then return Mock.secret("string") end
                return link(unit, slot)
            end""")
        lines = self.block()
        self.assertEqual(lines[0][0], "+1.9 to +15.5  Uncertain")
        self.assertTrue(lines[1][0].startswith("If you wear it, replace Jewel: leans better"), lines)
        self.assertTrue(any("can't be read right now" in left for left, _ in lines))


class Rings(Base):
    SLOT, LOC, NAMES = 11, "INVTYPE_FINGER", ("Band", "Signet")

    def test_rings_read_the_same_way(self):
        self.assertEqual(self.block()[1:3], [("Replace Signet: better on every pull size tested.", None),
                                             ("  Instead of Signet", "+1.9 to +15.5")])


class Table(unittest.TestCase):
    """The PC's side: both rows in the table, the pull shares, and the bag verdict."""

    def setUp(self):
        self.data = inputs_file()
        measured_items(self.data)
        self.data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
        self.worn = [self.trinket(501, 13, 12), self.trinket(502, 14, 6)]
        self.data["items"].update(equipped=self.worn, bags=[self.trinket(503, None, 9)], bank=[])

    def trinket(self, item_id, slot, stamina, **more):
        return dict(record(f"Trinket {item_id}", "INVTYPE_TRINKET", slot, item_id=item_id, Stamina=stamina),
                    link=f"item:{item_id}", **more)

    def entry(self):
        items = {}
        for index in (1, 2):
            result = score_profile(m, self.data, {}, [(.8, 30)])
            score_tables._record_scores(result, index, {}, {r["slot"]: r for r in self.worn}, items, {})
        self.assertEqual(len(items), 1)
        return next(iter(items.values()))

    def test_the_table_keeps_the_rows_of_both_slots(self):
        entry = self.entry()
        for index in (1, 2):
            best, other = entry["scores"][index], entry["other"][index]
            self.assertEqual((best["slot"], other["slot"]), (14, 13))
            self.assertAlmostEqual(best["delta"], 3)
            self.assertAlmostEqual(other["delta"], -3)
        self.assertNotIn("barred", entry)

    def test_a_row_is_the_value_of_the_whole_pair(self):
        """Each row equals the gear search's score of the worn gear with that one swap: the same pair, priced as a set."""
        entry = self.entry()
        run = score_profile(m, dict(self.data, _run_trinkets=True), {}, [(.8, 30)], sets_only=True)["run"]
        pairs = {pair: metrics["balanced"] for pair, (_, metrics) in run["pairs"].items()}
        for row, kept in ((entry["scores"][1], -13), (entry["other"][1], -14)):
            found, = (value for pair, value in pairs.items() if kept in pair and pair != run["worn"])
            self.assertAlmostEqual(row["delta"], found)

    def test_a_unique_item_is_barred_from_the_other_slot(self):
        limit = dict(group="Eye", count=1)
        self.worn[0]["equip_limit"] = limit
        self.data["items"]["bags"][0]["equip_limit"] = limit
        entry = self.entry()
        self.assertEqual((entry["scores"][1]["slot"], entry["barred"]), (13, 14))
        self.assertNotIn("other", entry)

    def test_shares_follow_the_run(self):
        profiles = [dict(label=label, samples=2) for label in ("1 attacker", "5+ attackers", "Boss A", "Boss B")]
        self.assertEqual(score_tables._pull_weights(profiles, {"1 attacker": 3, "5+ attackers": 5, "Single boss": 2}),
                         [3, 5, 1, 1])
        self.assertEqual(score_tables._pull_weights(profiles, {}), [2] * 4)

    def test_the_bag_verdict_names_the_item_that_one_swap_replaces(self):
        def rows(slot, *deltas):
            return {i: dict(delta=d, slot=slot) for i, d in enumerate(deltas, 1)}
        profiles = [dict(label=label, share=share) for label, share in zip(PULLS[1:], (.2, .5, .3))]
        first, second = rows(13, 12, 13, -36), rows(14, 2, 9, 15)
        entry = dict(scores={1: first[1], 2: first[2], 3: second[3]}, other={1: second[1], 2: second[2], 3: first[3]})
        table = dict(profiles=profiles, equipped={13: dict(name="Essence"), 14: dict(name="Jewel")}, items={"a": entry})
        thing = dict(item_id=1, name="Mark", usable=True)
        self.assertEqual(inventory_verdicts.verdict(thing, table, "a"), ("Wear", "replaces Jewel"))
        entry["other"][1]["delta"] = -1         # neither swap wins every pull size
        self.assertEqual(inventory_verdicts.verdict(thing, table, "a"),
                         ("Wear", "replaces Essence on single target and 2-4 mobs, Jewel on 5+ mobs"))


if __name__ == "__main__":
    unittest.main()
