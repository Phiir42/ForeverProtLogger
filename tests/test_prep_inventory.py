"""Dungeon prep reminders from the mock client's bags and player buffs."""
import unittest

from harness import Game
from test_options import SETTINGS_STUB


class PrepInventory(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=SETTINGS_STUB).login()
        self.g.setInstance()

    def item(self, bag, slot, item_id, name, count):
        self.g.setBagItem(bag, slot, dict(id=item_id, name=name, classID=0, subID=5, q=1,
                                          ilvl=55, icon=133899, stack=20), count)

    def reminders(self):
        self.g.G.FPLRotation.refresh()
        self.assertEqual(self.g.errors, [])
        return [note[2] for note in self.g.G.FPLRotationView.state.notes.values() if note[1] == "prep"]

    def test_unreadable_slots_keep_other_items_and_retry_without_a_bag_event(self):
        g = self.g
        self.item(0, 11, 21546, "Elixir of Holy Power", 2)
        self.item(1, 3, 21546, "Elixir of Holy Power", 3)
        self.item(4, 2, 13933, "Lobster Stew", 3)
        original = g.G.C_Container.GetContainerItemInfo
        g.lua.execute("""
            local read = C_Container.GetContainerItemInfo
            C_Container.GetContainerItemInfo = function(bag, slot)
                if bag == 1 and slot == 1 then return Mock.secret("table", "bag item") end
                if bag == 1 and slot == 2 then return {itemID = Mock.secret("number", "itemID")} end
                if bag == 4 and slot == 2 then return {itemID = 13933, stackCount = Mock.secret("number", "count")} end
                return read(bag, slot)
            end
        """)
        self.assertEqual(self.reminders(), ["Elixir of Holy Power (5 in bags)"])
        self.assertIsNone(g.G.FPLRotation.bags)
        g.G.C_Container.GetContainerItemInfo = original
        g.fire("UNIT_AURA", "player", {})
        self.assertCountEqual(self.reminders(), ["Elixir of Holy Power (5 in bags)", "Lobster Stew (3 in bags)"])
        self.assertIsNotNone(g.G.FPLRotation.bags)

    def test_outdoors_the_list_shows_in_a_group_and_not_alone(self):
        self.item(0, 11, 21546, "Elixir of Holy Power", 2)
        inside = self.reminders()
        self.assertTrue(inside)
        self.g.leaveInstance()
        self.g.lua.execute("IsInGroup = function() return false end")
        self.g.fire("UNIT_AURA", "player", {})
        self.assertEqual(self.reminders(), [])
        self.g.lua.execute("IsInGroup = function() return true end")
        self.g.fire("UNIT_AURA", "player", {})
        self.assertEqual(self.reminders(), inside)

    def test_disabled_prep_skips_bags_and_rechecks_immediately_when_enabled(self):
        g = self.g
        g.lua.execute("""
            BagReads = 0
            local slots = C_Container.GetContainerNumSlots
            C_Container.GetContainerNumSlots = function(bag)
                BagReads = BagReads + 1
                return slots(bag)
            end
        """)
        g.slash("/fpl rotation prep")
        self.item(0, 11, 13933, "Lobster Stew", 3)
        self.assertEqual(self.reminders(), [])
        self.assertEqual(g.G.BagReads, 0)
        self.assertIsNone(g.G.FPLRotation.prep)
        g.G.FPLTestSettings.FPL_prep.set(True)
        self.assertEqual(self.reminders(), ["Lobster Stew (3 in bags)"])
        self.assertGreater(g.G.BagReads, 0)
        self.assertIsNotNone(g.G.FPLRotation.bags)
        g.slash("/fpl rotation prep")
        self.assertIsNone(g.G.FPLRotation.bags)
        self.assertIsNone(g.G.FPLRotation.prep)

    def test_open_bank_does_not_supply_items_or_change_food_choice(self):
        g = self.g
        g.openBank()
        bank = g.G.Enum.BagIndex.CharacterBankTab_1
        self.item(bank, 7, 21546, "Elixir of Holy Power", 10)
        self.item(bank, 8, 13935, "Baked Salmon", 12)
        self.item(bank, 9, 252462, "Mystic Thick Armor Kit", 4)
        self.assertEqual(g.G.C_Container.GetContainerItemInfo(bank, 7).stackCount, 10)
        self.assertEqual(self.reminders(), [])
        self.assertEqual(g.G.FPLRotationView.prepCount, 0)
        self.item(0, 11, 21546, "Elixir of Holy Power", 2)
        self.item(4, 1, 21546, "Elixir of Holy Power", 3)
        self.item(1, 3, 13933, "Lobster Stew", 1)
        self.assertCountEqual(self.reminders(), ["Elixir of Holy Power (5 in bags)", "Lobster Stew (1 in bags)"])
        g.setBagItem(0, 11, None)
        g.setBagItem(4, 1, None)
        self.assertEqual(self.reminders(), ["Lobster Stew (1 in bags)"])

    def test_active_effects_hide_only_the_matching_carried_items(self):
        g = self.g
        g.setLevel(47)
        self.item(0, 11, 21546, "Elixir of Holy Power", 1)
        self.item(0, 12, 13454, "Greater Arcane Elixir", 1)
        self.item(0, 13, 13935, "Baked Salmon", 2)
        self.assertCountEqual(self.reminders(), ["Elixir of Holy Power (1 in bags)", "Greater Arcane Elixir (1 in bags)",
                                                 "Baked Salmon (2 in bags)"])
        g.addAura(dict(spellId=1310077, name="Holy Power", duration=1800))
        g.addAura(dict(spellId=1249519, name="Well Fed", duration=900))
        self.assertEqual(self.reminders(), ["Greater Arcane Elixir (1 in bags)"])
        g.addAura(dict(spellId=17539, name="Greater Arcane Elixir", duration=3600))
        self.assertEqual(self.reminders(), [])
        g.removeAura(1310077)
        self.assertEqual(self.reminders(), ["Elixir of Holy Power (1 in bags)"])
