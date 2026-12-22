"""Gear comparisons when a worn slot's item can't be read (ItemEstimate.lua wornSlot, ItemCompare.lua and their readers): a slot counts as
empty only when the client says so, and doubt never becomes an upgrade or a Sell."""
import itertools
import os
import unittest

import checkout_paths  # noqa: F401
import test_item_scores as scores
from harness import ADDON_DIR, ITEM_SCORE_FILES, Game, to_py
from pipeline import client_checks
from test_item_scores import HEADER, variant

GREEN = (0.25, 1.0, 0.40)
SWORD = "Sacrificial Sword"
# Ways the client can fail to name the item in a slot. Each replaces a read for one slot; restore() puts them back.
# Which of these Forever produces is unknown: the self-check counts them.
UNREADABLE = {
    "link not loaded, item ID known": "TestReads.link = function() end",
    "link and ID not loaded, icon known": "TestReads.link = function() end; TestReads.id = function() end",
    "link hidden": "TestReads.link = function() return Mock.secret('string') end",
    "link and ID hidden": """TestReads.link = function() return Mock.secret('string') end
                             TestReads.id = function() return Mock.secret('number') end""",
    "no link and ID hidden": """TestReads.link = function() end
                                TestReads.id = function() return Mock.secret('number') end""",
    "link call fails": "TestReads.link = function() error('blocked') end",
    "no link and ID call fails": "TestReads.link = function() end; TestReads.id = function() error('blocked') end",
    "link without an item key": "TestReads.link = function() return '|Hitem:|h[]|h' end",
    "no link, no ID and icon hidden": """TestReads.link = function() end; TestReads.id = function() end
                                         TestReads.icon = function() return Mock.secret('number') end""",
    "only the slot's tooltip names the item": "for _, f in ipairs({ 'link', 'id', 'icon' }) do TestReads[f] = function() end end",
    "only a hidden tooltip": """for _, f in ipairs({ 'link', 'id', 'icon' }) do TestReads[f] = function() end end
                                TestReads.tip = function() return { hyperlink = Mock.secret('string') } end""",
}
READS = """
TestReads, TestSlots = {}, {}
local realTip = C_TooltipInfo.GetInventoryItem
C_TooltipInfo.GetInventoryItem = function(unit, slot)
    if TestSlots[slot] and TestReads.tip then return TestReads.tip(unit, slot) end
    return realTip(unit, slot)
end
for field, name in pairs({ link = "GetInventoryItemLink", id = "GetInventoryItemID", icon = "GetInventoryItemTexture" }) do
    local real = _G[name]
    _G[name] = function(unit, slot)
        if TestSlots[slot] and TestReads[field] then return TestReads[field](unit, slot) end
        return real(unit, slot)
    end
end
"""


class Base(unittest.TestCase):
    render = scores.ItemScoresTest.render
    shift = scores.ItemScoresTest.shift
    worn = scores.ItemScoresTest.worn

    def setUp(self):
        original = scores.ITEM_SCORE_FILES
        scores.ITEM_SCORE_FILES = [*ITEM_SCORE_FILES, os.path.join(ADDON_DIR, "ItemVerdicts.lua")]
        try:
            scores.ItemScoresTest.setUp(self)
        finally:
            scores.ITEM_SCORE_FILES = original
        self.game.lua.execute(READS)
        # The audit's case: a downgrade of 1.2 against the sword, whose own value is 4.7.
        self.cache["items"][variant(self.link)] = self.game.to_lua(dict(name="Candidate", scores=[
            dict(delta=-1.2, slot=16, survival=-1.0), dict(delta=-1.2, slot=16, survival=-1.0)]))
        self.cache["equipped"][16]["scores"] = self.game.to_lua([dict(value=4.7, survival=4.0)] * 2)
        self.addCleanup(lambda: self.assertEqual(self.game.errors, []))

    def unreadable(self, how, *slots):
        self.game.lua.execute("TestReads, TestSlots = {}, {}")
        self.game.lua.execute(UNREADABLE[how])
        for slot in slots:
            self.game.lua.execute(f"TestSlots[{slot}] = true")

    def restore(self):
        self.game.lua.execute("TestReads, TestSlots = {}, {}")

    def upgrades(self):
        """The tooltip's lines drawn in the upgrade color."""
        tip = self.game.G.GameTooltip
        out = []
        for i in range(1, tip.NumLines(tip) + 1):
            label = self.game.G[f"GameTooltipTextRight{i}"]
            color = tuple(round(v, 2) for v in label.GetTextColor(label)[:3])
            if label.GetText(label) and color == GREEN:
                out.append(label.GetText(label))
        return out

    def equip(self, slot, item_id, name, stamina, loc="INVTYPE_WEAPON"):
        self.game.lua.execute(f"""Mock.equip({slot}, {{ id = {item_id}, name = "{name}", q = 2, ilvl = 40, req = 35,
            loc = "{loc}", classID = 4, subID = 4, sell = 100, s = {{ STA = {stamina} }} }})""")
        return variant(self.game.G.GetInventoryItemLink("player", slot))

    def verdict(self, link=None):
        entry = self.game.ns.itemVerdicts.verdictFor(link or self.link)
        return entry and (entry.verdict, entry.why)

    def sell(self, verdict="Sell", why="69s 76c"):
        self.cache["verdicts"] = self.game.to_lua({variant(self.link): dict(
            name="Candidate", verdict=verdict, why=why, sell=6976, where="bags")})


class CandidateRows(Base):
    def test_no_unreadable_slot_turns_a_downgrade_into_an_upgrade(self):
        before = self.render()
        self.assertIn(("  Boss", "-1.2"), before)
        for shift in (False, True):
            self.shift(shift)
            readable = self.render()
            for how in UNREADABLE:
                with self.subTest(how=how, shift=shift):
                    self.unreadable(how, 16)
                    lines = self.render()
                    note = f"Your main hand item can't be read right now: compared with {SWORD}, worn when the scores were built."
                    self.assertIn((note, None), lines)
                    # the saved comparison stays, unchanged apart from the note
                    self.assertEqual([x for x in lines if x[0] != note], readable)
                    self.restore()
                    self.assertEqual(self.render(), readable)      # the next hover reads the slot again

    def test_a_real_empty_slot_adds_the_old_items_value(self):
        self.game.equip(16, None)
        lines = self.render()
        self.assertIn((HEADER, "vs empty slot"), lines)
        self.assertIn(("  Boss", "+3.5"), lines)
        self.assertIn("+3.5", self.upgrades())
        self.assertFalse(any("can't be read" in left for left, _ in lines))

    def test_an_empty_slot_without_an_icon_call(self):
        self.game.equip(16, None)
        self.game.lua.execute("GetInventoryItemTexture = nil")
        self.assertIn(("  Boss", "+3.5"), self.render())

    def test_an_upgrade_over_an_unread_item_has_no_upgrade_color(self):
        for i in (1, 2):
            self.cache["items"][variant(self.link)]["scores"][i]["delta"] = 2.0
        self.render()
        self.assertIn("+2.0", self.upgrades())
        for how in UNREADABLE:
            for shift in (False, True):
                self.shift(shift)
                self.unreadable(how, 16)
                self.assertIn(("  Boss", "+2.0"), self.render())
                self.assertEqual(self.upgrades(), [], how)

    def test_a_slot_empty_at_the_build_and_filled_since(self):
        # The table saw no belt, so the rows are the belt's whole value; the belt worn now is not priced.
        self.cache["equipped"][6] = None
        belt = "|Hitem:20222|h[Belt]|h"
        self.cache["items"][variant(belt)] = self.game.to_lua(dict(name="Belt", scores=[dict(delta=9.0, slot=6)]))
        self.game.lua.execute("C_TooltipInfo.GetInventoryItem = function() end")
        lines = self.render(belt)
        self.assertIn(("  Boss", "+9.0"), lines)
        self.assertIn(("Compared with an empty slot, as when the scores were built.", None), lines)
        self.assertEqual(self.upgrades(), [])
        self.unreadable("link hidden", 6)
        self.assertIn(("Your waist item can't be read right now: compared with an empty slot, as when the scores were"
                       " built.", None), self.render(belt))
        self.assertEqual(self.upgrades(), [])

    def test_an_unreadable_slot_elsewhere_changes_nothing(self):
        before = self.render()
        for how in UNREADABLE:
            self.unreadable(how, 6)
            self.assertEqual(self.render(), before, how)

    def test_several_unreadable_slots(self):
        self.cache["items"][variant(self.link)]["scores"][2]["slot"] = 17
        self.unreadable("link hidden", 16, 17)
        self.assertIn(("Some worn gear can't be read right now: some rows compare with gear worn when the scores were"
                       " built.", None), self.render())

    def test_a_worn_item_still_loading_is_not_priced_without_its_stats(self):
        belt = "|Hitem:20222|h[Belt]|h"
        self.cache["items"][variant(belt)] = self.game.to_lua(dict(name="Belt", scores=[dict(delta=-1.2, slot=6)]))
        self.cache["equipped"][6]["scores"] = self.game.to_lua([dict(value=4.7)] * 2)
        built = self.cache["equipped"][6]["name"]
        self.equip(6, 30001, "New Belt", 10, "INVTYPE_WAIST")
        self.game.lua.execute("""
            TestStats, TestTip = C_Item.GetItemStats, C_TooltipInfo.GetInventoryItem
            C_Item.GetItemStats = function() return {} end
            C_TooltipInfo.GetInventoryItem = function(...)
                local data = TestTip(...)
                data.lines = { { leftText = "Retrieving item information" } }
                return data
            end""")
        lines = self.render(belt)
        self.assertIn(("  Boss", "-1.2"), lines)
        self.assertIn((f"Compared with {built}, worn when the scores were built.", None), lines)
        self.assertEqual(self.upgrades(), [])
        self.game.lua.execute("C_Item.GetItemStats, C_TooltipInfo.GetInventoryItem = TestStats, TestTip")
        # Loaded: 10 Stamina less the old belt's 4.7 puts the new one 5.3 up, and the candidate 6.5 down.
        lines = self.render(belt)
        self.assertIn((HEADER, "vs New Belt"), lines)
        self.assertIn(("  Boss", "-6.5"), lines)

    def test_a_two_hander_with_an_unreadable_hand(self):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link) return "Maul", link, 2, 45, 40, "Weapon", "Mace", 1, "INVTYPE_2HWEAPON" end
            C_Item.GetItemStats = function() return { ITEM_MOD_STAMINA_SHORT = 90 } end""")
        for slot in (16, 17):
            self.cache["equipped"][slot]["scores"] = None
            self.cache["equipped"][slot]["stats"] = self.game.to_lua({"Stamina": 1})
        maul = "|Hitem:20444|h[Maul]|h"
        lines = self.render(maul)
        self.assertIn(("  Boss", "+88.0"), lines)
        self.assertIn("+88.0", self.upgrades())
        for slot, name in ((16, "main hand"), (17, "off hand")):
            for how in UNREADABLE:
                self.unreadable(how, slot)
                self.assertIn((f"Your {name} item can't be read right now: compared with both hand items, worn when the"
                               " scores were built.", None), self.render(maul))
                self.assertEqual(self.upgrades(), [], how)

    def test_enchants_follow_the_item_the_row_compares_with(self):
        scores.ItemScoresTest.enchant_table(self)
        self.cache["equipped"][16]["enchant"] = "853"
        mine = ("  Your enchant: Lesser Beastslayer", "0.4 to 0.5")
        self.assertIn(mine, self.render())
        self.unreadable("link hidden", 16)
        self.assertIn(mine, self.render())
        self.assertNotIn("As enchanted", " ".join(left for left, _ in self.render() if left in self.upgrades()))
        self.restore()
        self.game.equip(16, None)
        lines = self.render()
        self.assertFalse(any(left.startswith("  Your enchant") for left, _ in lines))
        self.assertIn(("  As enchanted", "+5.5 to +7.5"), lines)


    def test_the_enchant_left_out_is_the_compared_items_own(self):
        """Every baseline a row can have takes its own enchant into "As enchanted", never another item's."""
        scores.ItemScoresTest.enchant_table(self)
        belt = "|Hitem:20222:4:::::::::::::::|h[Belt]|h"
        self.cache["items"][variant(belt)] = self.game.to_lua(dict(name="Belt", scores=[dict(delta=-1.2, slot=6)] * 2))
        self.cache["equipped"][6]["scores"] = self.game.to_lua([dict(value=4.7)] * 2)
        self.cache["equipped"][6]["enchant"] = "853"
        built = self.cache["equipped"][6]["name"]
        enchanted = next(line for line in self.render(belt) if line[0] == "  As enchanted")
        self.equip(6, 30001, "New Belt", 10, "INVTYPE_WAIST")
        self.game.lua.execute("""
            local real = GetInventoryItemLink
            GetInventoryItemLink = function(unit, slot)
                local link = real(unit, slot)
                return slot == 6 and link and link:gsub("item:30001:%d*", "item:30001:4") or link
            end
            TestTip = C_TooltipInfo.GetInventoryItem
            C_TooltipInfo.GetInventoryItem = function() end""")
        # nothing prices the new belt: the saved comparison keeps the saved belt's enchant
        lines = self.render(belt)
        self.assertIn((f"Compared with {built}, worn when the scores were built.", None), lines)
        self.assertIn(("  Your enchant: Lesser Beastslayer", "0.4 to 0.5"), lines)
        self.assertIn(enchanted, lines)
        # its own estimate prices it, then the table does: the new belt's enchant cancels the candidate's
        self.game.lua.execute("C_TooltipInfo.GetInventoryItem = TestTip")
        for boss in ("-6.5", "-4.2"):
            if boss == "-4.2":
                now = variant(self.game.G.GetInventoryItemLink("player", 6))
                self.cache["items"][now] = self.game.to_lua(dict(name="New Belt", scores=[dict(delta=3.0, slot=6)] * 2))
            lines = self.render(belt)
            self.assertIn((HEADER, "vs New Belt"), lines)
            self.assertIn(("  Boss", boss), lines)
            self.assertIn(("  Your enchant: Crusader", "2.0 to 4.0"), lines)
            self.assertIn(("  As enchanted", boss), lines)

    def test_a_worn_candidate_leaves_out_the_enchant_of_the_item_it_replaced(self):
        scores.ItemScoresTest.enchant_table(self)
        self.cache["equipped"][16]["enchant"] = "853"
        enchanted = next(line for line in self.render() if line[0] == "  As enchanted")
        self.game.lua.execute(f"TestReads.link = function() return '{self.link}' end; TestSlots[16] = true")
        lines = self.render()
        self.assertIn(("  Your enchant: Lesser Beastslayer", "0.4 to 0.5"), lines)
        self.assertIn(enchanted, lines)


    def test_two_rings_that_swapped_places_change_no_comparison(self):
        """The same two rings are worn, so the rows, their enchants, the baseline and the verdict stay."""
        g = self.game.G
        scores.ItemScoresTest.enchant_table(self)
        links = {slot: g.GetInventoryItemLink("player", slot) for slot in (11, 12, 13, 14)}
        for first, second in ((11, 12), (13, 14)):
            with self.subTest(slot=first):
                self.sell("Wear", "replaces the first")
                self.cache["equipped"][first]["enchant"] = "853"
                self.cache["items"][variant(self.link)]["scores"] = self.game.to_lua([dict(delta=3.0, slot=first)] * 2)
                # the stronger item of the pair, scored as a copy against the weaker one
                self.cache["items"][variant(links[second])] = self.game.to_lua(
                    dict(name="Copy", scores=[dict(delta=10.0, slot=first)] * 2))
                before = self.render()
                self.assertIn(("  Boss", "+3.0"), before)
                self.game.lua.execute(f"""TestReads.link = function(_, slot)
                        return slot == {first} and [=[{links[second]}]=] or [=[{links[first]}]=] end
                    TestSlots[{first}], TestSlots[{second}] = true, true""")
                self.assertEqual(self.render(), before)
                self.assertEqual(self.verdict(), ("Wear", "replaces the first"))
                self.restore()
                # the same with the second slot unreadable: the swap is possible, so nothing is concluded
                self.game.lua.execute(f"""TestReads.link = function(_, slot)
                        if slot == {first} then return [=[{links[second]}]=] end end
                    TestReads.id = function() end
                    TestSlots[{first}], TestSlots[{second}] = true, true""")
                self.assertIn(("  Boss", "+3.0"), self.render())
                self.assertNotIn("+3.0", self.upgrades())
                self.assertEqual(self.verdict()[0], "Keep")
                self.restore()
                # one of the two replaced as well: the slot's own item counts again
                self.game.lua.execute(f"""TestReads.link = function() return [=[{links[second]}]=] end
                    TestSlots[{first}] = true""")
                self.assertIn(("  Boss", "-7.0"), self.render())
                self.assertEqual(self.verdict()[0], "Keep")
                self.restore()


    def test_a_ring_moved_to_the_empty_slot_changes_no_comparison(self):
        """The review's case: the candidate still fits the empty slot, whichever of the two it is."""
        ring = self.game.G.GetInventoryItemLink("player", 12)
        self.sell("Wear", "fits an empty slot")
        self.cache["equipped"][11] = None
        self.cache["items"][variant(self.link)]["scores"] = self.game.to_lua([dict(delta=3.0, slot=11)] * 2)
        self.cache["items"][variant(ring)] = self.game.to_lua(dict(name="Copy", scores=[dict(delta=10.0, slot=11)] * 2))
        self.game.equip(11, None)
        before = self.render()
        self.assertIn(("  Boss", "+3.0"), before)
        # slot 11 now answers as slot 12 did, and slot 12 as an empty slot
        self.game.lua.execute("""
            for _, name in ipairs({ "GetInventoryItemLink", "GetInventoryItemID", "GetInventoryItemTexture" }) do
                local real = _G[name]
                _G[name] = function(unit, slot)
                    if slot == 12 then return nil end
                    return real(unit, slot == 11 and 12 or slot)
                end
            end
            local real = C_TooltipInfo.GetInventoryItem
            C_TooltipInfo.GetInventoryItem = function(unit, slot)
                if slot == 12 then return nil end
                return real(unit, slot == 11 and 12 or slot)
            end""")
        self.assertEqual(self.render(), before)
        self.assertEqual(self.verdict(), ("Wear", "fits an empty slot"))

    def test_a_pair_slot_never_contradicts_the_worn_gear(self):
        """Every pair of rings the table can have seen against every pair worn now, each readable, late or hidden."""
        items = [None, "item:101:0:0:0:0:0:0", "item:102:0:0:0:0:0:0", "item:103:0:0:0:0:0:0"]
        self.game.lua.execute("""
            TestPair = {}
            for _, name in ipairs({ "GetInventoryItemLink", "GetInventoryItemID", "GetInventoryItemTexture" }) do
                _G[name] = function(_, slot)
                    local worn = TestPair[slot]
                    if not worn then return nil end
                    if worn.how == "hidden" then return Mock.secret("string") end
                    if name == "GetInventoryItemLink" then
                        return worn.how == "readable" and "|H" .. worn.key .. "|h[Ring]|h" or nil
                    end
                    return tonumber(worn.key:match("item:(%d+)"))
                end
            end
            C_TooltipInfo.GetInventoryItem = function() end
            function TestSame(a, b, x, xhow, y, yhow)
                TestPair[11], TestPair[12] = x and { key = x, how = xhow }, y and { key = y, how = yhow }
                return (ForeverTestSame({ equipped = { [11] = a and { key = a }, [12] = b and { key = b } } }, 11))
            end""")
        self.game.G.ForeverTestSame = self.game.ns.itemCompare.sameAsBuilt
        same = self.game.G.TestSame
        for a, b, x, y in itertools.product(items, repeat=4):
            truth = x == a or {x, y} == {a, b} and (x == y) == (a == b)
            for xhow, yhow in itertools.product(("readable", "late", "hidden"), repeat=2):
                answer = same(a, b, x, xhow, y, yhow)
                case = (a, b, x, xhow, y, yhow)
                if answer is None:
                    self.assertTrue((x and xhow != "readable") or (y and yhow != "readable"), case)
                else:
                    self.assertEqual(answer, truth, case)


class WornItem(Base):
    def test_a_ring_moved_to_the_other_slot_keeps_its_own_enchant(self):
        g = self.game.G
        scores.ItemScoresTest.enchant_table(self)
        link = g.GetInventoryItemLink("player", 11)
        self.cache["equipped"][11]["enchant"] = "853"
        self.cache["equipped"][11]["scores"] = self.game.to_lua([dict(value=4.0)] * 2)
        self.game.lua.execute("""
            local a, b = GetInventoryItemLink("player", 11), GetInventoryItemLink("player", 12)
            b = b:gsub("(item:%d+):%d*", "%1:4")
            TestReads.link = function(_, slot) return slot == 11 and b or a end
            TestSlots[11], TestSlots[12] = true, true""")
        lines = self.render(link)
        self.assertIn(("  Enchant: Lesser Beastslayer", "0.4 to 0.5"), lines)

    def test_a_link_of_the_built_item_while_its_slot_is_unreadable(self):
        link = self.game.G.GetInventoryItemLink("player", 16)
        self.cache["items"][variant(self.link)]["scores"][1]["delta"] = 2.0
        self.cache["items"][variant(link)] = None
        self.assertIn(("FPL item value", "equipped"), self.render(link))
        for how in UNREADABLE:
            with self.subTest(how=how):
                self.unreadable(how, 16)
                lines = self.render(link)
                self.assertIn(("FPL item value", "not confirmed"), lines)
                self.assertIn(("  Boss", "4.7"), lines)            # its own value stays
                self.assertFalse(any(left == HEADER for left, _ in lines))
                self.assertEqual(self.upgrades(), [])
        # another item's ID in the slot says this one is off, even without a link
        self.game.lua.execute("TestReads = { link = function() end, id = function() return 30009 end }")
        self.assertIn((HEADER, f"vs {SWORD}"), self.render(link))
        self.assertEqual(self.upgrades(), [])

    def test_an_unrelated_unreadable_slot_does_not_hide_that_the_item_is_off(self):
        link = self.game.G.GetInventoryItemLink("player", 16)
        self.game.equip(16, None)
        self.unreadable("link hidden", 6)
        self.assertIn((HEADER, "vs empty slot"), self.render(link))

    def test_a_trinket_that_may_have_moved_to_the_other_slot(self):
        link = self.game.G.GetInventoryItemLink("player", 13)
        self.cache["equipped"][13]["scores"] = self.game.to_lua([dict(value=4.0), dict(value=4.0)])
        self.equip(13, 30013, "Other Trinket", 1, "INVTYPE_TRINKET")
        self.unreadable("link and ID hidden", 14)
        self.assertIn(("FPL item value", "not confirmed"), self.render(link))

    def test_the_character_pane_names_its_own_item(self):
        g = self.game.G
        link = g.GetInventoryItemLink("player", 16)
        self.game.lua.execute("""GameTooltip.GetPrimaryTooltipInfo = function()
            return { getterName = "GetInventoryItem", getterArgs = { "player", 16 } } end""")
        self.unreadable("link hidden", 16)
        self.assertIn(("FPL item value", "equipped"), self.render(link))


class Baseline(Base):
    def says(self):
        said = []
        self.cache["zone"], self.cache["snapshot_id"] = "Maraudon", 5
        self.cache["profiles"][1]["gear"] = self.game.to_lua(dict(tested=1, objectives=dict(balanced=dict(lines=["x"]))))
        self.cache["profiles"][1]["samples"] = 3
        self.game.ns.showGear(said.append)
        return " ".join(said)

    def test_unreadable_is_neither_current_nor_changed(self):
        self.assertNotIn("Scored before", self.says())
        for how in UNREADABLE:
            self.unreadable(how, 6)
            said = self.says()
            self.assertIn("Your waist item can't be read right now.", said, how)
            self.assertNotIn("Scored before", said, how)

    def test_a_known_change_wins_over_an_unreadable_slot_before_it(self):
        self.unreadable("link hidden", 6)
        self.game.equip(17, None)
        self.assertIn("Scored before you changed your off hand item.", self.says())

    def test_an_item_id_in_a_slot_the_table_saw_empty_is_a_change(self):
        self.cache["equipped"][6] = None
        self.unreadable("link not loaded, item ID known", 6)
        self.assertIn("Scored before you changed your waist item.", self.says())

    def test_recovery_without_an_event(self):
        """An unreadable slot at the inventory event is read again on the next tooltip."""
        self.cache["loadouts"] = self.game.to_lua({variant(self.link): dict(summary="In saved gear sets for threat")})
        summary = ("In saved gear sets for threat", None)
        self.unreadable("link not loaded, item ID known", 6)
        self.game.fire("PLAYER_EQUIPMENT_CHANGED", 6)
        self.game.advance(1)
        self.assertNotIn(summary, self.render())
        self.restore()
        self.assertIn(summary, self.render())


class Verdicts(Base):
    def test_sell_needs_the_gear_it_was_compared_with(self):
        self.sell()
        self.assertEqual(self.verdict(), ("Sell", "69s 76c"))
        for how in UNREADABLE:
            for slot, name in ((16, "main hand"), (17, "off hand")):
                self.unreadable(how, slot)
                self.assertEqual(self.verdict(), ("Keep", f"can't read your {name} item now"), how)
            self.restore()
            self.assertEqual(self.verdict(), ("Sell", "69s 76c"))

    def test_wear_needs_the_gear_it_was_compared_with(self):
        self.sell("Wear", f"replaces {SWORD}")
        self.assertEqual(self.verdict()[0], "Wear")
        self.unreadable("link hidden", 16)
        self.assertEqual(self.verdict(), ("Keep", "can't read your main hand item now"))
        self.restore()
        self.game.equip(16, None)
        self.assertEqual(self.verdict(), ("Keep", "scored before you changed your main hand item"))

    def test_sell_after_a_gear_change_stands_only_while_the_item_still_loses(self):
        self.sell()
        self.game.equip(16, None)
        self.assertEqual(self.verdict(), ("Keep", "scored before you changed your main hand item"))
        now = self.equip(16, 30001, "New Sword", 10)
        for worn_delta, expected in ((3.0, "Sell"), (-1.2, "Sell"), (-3.0, "Keep")):
            self.cache["items"][now] = self.game.to_lua(dict(name="New Sword", scores=[
                dict(delta=worn_delta, slot=16)] * 2))
            self.assertEqual(self.verdict()[0], expected, worn_delta)
        self.cache["items"][now] = self.game.to_lua(dict(name="New Sword", scores=[dict(delta=3.0, slot=16)] * 2))
        self.cache["items"][variant(self.link)]["scores"][1]["scenarios"] = self.game.to_lua(
            [dict(label="underwater", value=9.0)])
        self.assertEqual(self.verdict()[0], "Keep")

    def test_an_unpriced_new_item_leaves_no_sell(self):
        self.sell()
        self.equip(16, 30001, "New Sword", 10)
        self.game.lua.execute("C_TooltipInfo.GetInventoryItem = function() end")
        self.assertEqual(self.verdict()[0], "Keep")

    def test_the_item_worn_now_is_not_sold(self):
        self.sell()
        self.game.lua.execute(f"TestReads.link = function() return '{self.link}' end; TestSlots[16] = true")
        self.assertEqual(self.verdict(), ("Keep", "worn now"))

    def test_the_other_ring_counts_and_swapped_rings_do_not(self):
        g = self.game.G
        self.sell()
        for i in (1, 2):
            self.cache["items"][variant(self.link)]["scores"][i]["slot"] = 11
        self.game.lua.execute("""
            local a, b = GetInventoryItemLink("player", 11), GetInventoryItemLink("player", 12)
            TestReads.link = function(_, slot) return slot == 11 and b or a end
            TestSlots[11], TestSlots[12] = true, true""")
        self.assertEqual(self.verdict()[0], "Sell")
        self.restore()
        self.assertIsNotNone(g.GetInventoryItemLink("player", 12))
        self.game.equip(12, None)
        self.assertEqual(self.verdict(), ("Keep", "scored before you changed your ring item"))

    def test_a_copy_of_the_worn_item_keeps_its_verdict(self):
        link = self.game.G.GetInventoryItemLink("player", 16)
        self.sell()
        self.cache["verdicts"][variant(link)] = self.cache["verdicts"][variant(self.link)]
        self.cache["items"][variant(link)] = self.cache["items"][variant(self.link)]
        self.assertEqual(self.verdict(link)[0], "Sell")

    def test_a_sell_that_rests_on_no_comparison_stands(self):
        self.sell()
        self.cache["items"][variant(self.link)] = None      # an item the class can't use has no scores
        self.unreadable("link hidden", 16)
        self.assertEqual(self.verdict()[0], "Sell")

    def test_the_list_counts_only_supported_sells(self):
        self.sell()
        said = []
        self.game.ns.showVerdicts(said.append)
        self.assertIn("  Selling all Sell items: 69s 76c", said)
        self.unreadable("link hidden", 16)
        said.clear()
        self.game.ns.showVerdicts(said.append)
        self.assertIn("  Keep: Candidate (can't read your main hand item now)", said)
        self.assertFalse(any("Selling" in line for line in said))


class OtherCharacter(Base):
    def test_another_characters_table_gives_no_scores_or_verdicts(self):
        self.sell()
        self.game.lua.execute("UnitGUID = function() return 'Player-1-OTHER' end")
        self.assertIsNone(self.verdict())
        self.assertEqual(self.render(), [("Native item", None)])
        said = []
        self.game.ns.showVerdicts(said.append)
        self.assertEqual(said, ["These gear scores are for another character."])

    def test_an_unreadable_character_supports_no_conclusion(self):
        self.sell()
        for i in (1, 2):
            self.cache["items"][variant(self.link)]["scores"][i]["delta"] = 2.0
        self.game.lua.execute("UnitGUID = function() return Mock.secret('string') end")
        self.assertEqual(self.verdict(), ("Keep", "can't read your character now"))
        lines = self.render()
        self.assertIn(("  Boss", "+2.0"), lines)
        self.assertIn(("Your character can't be read right now: these scores may be for another one.", None), lines)
        self.assertEqual(self.upgrades(), [])

    def test_a_hidden_tooltip_source_shows_no_verdict_and_no_error(self):
        self.sell()
        self.game.lua.execute("""GameTooltip.GetPrimaryTooltipInfo = function()
            return { getterName = Mock.secret('string') } end""")
        self.assertFalse(any(left.startswith("FPL: ") for left, _ in self.render()))


class Capture(unittest.TestCase):
    """The snapshot the PC scores from: a slot missing from it reads as empty there."""

    def test_an_unreadable_slot_is_retried_and_completed(self):
        g = Game(prelude=READS)
        g.lua.execute(UNREADABLE["link not loaded, item ID known"] + "; TestSlots[6] = true")
        g.login(advance=9)
        snap = g.db()["snapshots"][-1]
        self.assertFalse(snap["complete"])
        self.assertIn("equipped slot 6: item not readable", snap["missing"])
        g.lua.execute("TestReads, TestSlots = {}, {}")
        g.advance(4)
        snaps = g.db()["snapshots"]
        self.assertEqual(len(snaps), 1)
        self.assertTrue(snaps[0]["complete"])
        self.assertIn(6, [i["slot"] for i in snaps[0]["equipped"]])

    def test_no_slot_goes_missing_from_a_complete_snapshot(self):
        """Whatever the client says about an equipped belt, a complete snapshot lists it."""
        late = """local n = 0
            TestReads.link = function(unit, slot) n = n + 1; if n > %d then return TestLink(unit, slot) end end"""
        cases = {**UNREADABLE, **{f"link after {n} reads": late % n for n in (1, 2, 3)}}
        for how, code in cases.items():
            with self.subTest(how=how):
                g = Game(prelude="TestLink = GetInventoryItemLink" + READS)
                g.lua.execute(code + "; TestSlots[6] = true")
                g.login(advance=9)
                snap = to_py(g.db()["snapshots"][-1])
                listed = 6 in [i["slot"] for i in snap["equipped"]]
                self.assertEqual(snap["complete"], listed)
                self.assertEqual("equipped slot 6: item not readable" in snap.get("missing", []), not listed)

    def test_an_empty_slot_leaves_the_snapshot_complete(self):
        # with no icon, and with the slot's own background as its icon
        for icon in ("", """; TestReads.icon = function() return (select(2, GetInventorySlotInfo("WaistSlot"))) end
                          TestSlots[6] = true"""):
            g = Game(prelude=READS)
            g.equip(6, None)
            g.lua.execute("TestReads, TestSlots = {}, {}" + icon)
            g.login(advance=9)
            self.assertEqual(g.ns.itemEstimate.wornSlot(6), "empty")
            self.assertTrue(g.db()["snapshots"][-1]["complete"], icon)


class SelfCheck(unittest.TestCase):
    def sessions(self, g):
        rows = g.G.FPLRotationDB.self_checks.sessions
        return [scores_to_dict(rows[i]) for i in range(1, len(rows) + 1)]

    def test_the_session_row_records_reads_and_recovery(self):
        g = Game(prelude=READS).login()
        g.lua.execute(UNREADABLE["link not loaded, item ID known"] + "; TestSlots[6] = true")
        g.ns.itemEstimate.wornSlot(6)
        g.advance(5)
        g.lua.execute("TestReads, TestSlots = {}, {}")
        g.ns.itemEstimate.wornSlot(6)
        g.advance(11)
        g.fire("PLAYER_LOGOUT")
        (row,) = self.sessions(g)
        reads = row["worn_reads"]
        self.assertEqual((reads["late"], reads["recovered"], reads["open"], round(reads["wait"])), (1, 1, 0, 5))
        out = {n: (r, d) for n, r, d in client_checks.worn_checks([row])}
        self.assertEqual(out["Worn items readable"][0], "pass")
        self.assertIn("1 item ID only", out["Worn items readable"][1])

    def test_a_slot_only_its_tooltip_names_is_counted(self):
        g = Game(prelude=READS)
        g.lua.execute(UNREADABLE["only the slot's tooltip names the item"] + "; TestSlots[6] = true")
        g.login()
        g.advance(11)
        g.fire("PLAYER_LOGOUT")
        (row,) = self.sessions(g)
        self.assertEqual((row["worn_reads"]["tooltip"] > 0, row["worn_reads"]["open"]), (True, 1))
        ((_, result, detail),) = client_checks.worn_checks([row])
        self.assertEqual(result, "fail")
        self.assertIn(" tooltip only", detail)

    def test_missing_older_and_damaged_rows(self):
        for rows in ([], [{}], [{"worn_reads": 3}], [{"worn_reads": {}}],
                     [{"worn_reads": {"late": [1], "wait": "nan", "item": None}}]):
            self.assertEqual([r for _, r, _ in client_checks.worn_checks(rows)], ["no data"], rows)
        still = [{"worn_reads": {"item": 3, "hidden": 2, "open": 1, "wait": 0}}]
        self.assertEqual(client_checks.worn_checks(still)[0][1], "fail")


def scores_to_dict(table):
    """A Lua table with string keys as a dict."""
    return {k: scores_to_dict(v) if hasattr(v, "items") else v for k, v in table.items()}


if __name__ == "__main__":
    unittest.main()
