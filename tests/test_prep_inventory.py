"""Prep reminders from the mock client's bags and player buffs."""
import unittest

from harness import Game
from test_options import SETTINGS_STUB


class PrepInventory(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=SETTINGS_STUB).login()
        self.g.setInstance()
        # Reminders are opt-in (ConsumablesView.lua): these tests are about which item a ticked group names.
        self.remind("holy power", "spell power", "armor", "food", "weapon", "kit", "elixir", "scroll")

    def remind(self, *groups, on=True):
        for group in groups:
            self.g.ns.rotation.R.remind(group, on)

    def item(self, bag, slot, item_id, name, count):
        self.g.setBagItem(bag, slot, dict(id=item_id, name=name, classID=0, subID=5, q=1,
                                          ilvl=55, icon=133899, stack=20), count)

    def reminders(self):
        self.g.ns.rotation.R.refresh()
        self.assertEqual(self.g.errors, [])
        return [note[2] for note in self.g.ns.rotationView.state.notes.values() if note[1] == "prep"]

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
        self.assertIsNone(g.ns.rotation.R.bags)
        g.G.C_Container.GetContainerItemInfo = original
        g.fire("UNIT_AURA", "player", {})
        self.assertCountEqual(self.reminders(), ["Elixir of Holy Power (5 in bags)", "Lobster Stew (3 in bags)"])
        self.assertIsNotNone(g.ns.rotation.R.bags)

    def test_outdoors_the_list_shows_in_a_group_and_alone(self):
        self.item(0, 11, 21546, "Elixir of Holy Power", 2)
        inside = self.reminders()
        self.assertTrue(inside)
        self.g.leaveInstance()
        self.g.lua.execute("IsInGroup = function() return false end")
        self.g.fire("UNIT_AURA", "player", {})
        self.assertEqual(self.reminders(), inside)
        self.g.lua.execute("IsInGroup = function() return true end")
        self.g.fire("UNIT_AURA", "player", {})
        self.assertEqual(self.reminders(), inside)

    def missing(self):
        self.g.G.FPLTestButtons["Missing consumables"].click()
        return self.g.popup_text()

    def test_trout_and_oil_while_solo_with_older_advice(self):
        g = self.g
        g.leaveInstance()
        g.lua.execute("""
            IsInGroup = function() return false end
            GetWeaponEnchantInfo = function() return oiled end
            oiled = false
            FPLAdvice = { character_guid = UnitGUID("player"), consumables = {
                { kind = "food", buy = 6887, items = {
                    { item = 6887, name = "Spotted Yellowtail", level = 35, value = 14 } } },
                { kind = "weapon", items = {
                    { item = 20746, name = "Lesser Wizard Oil", level = 30, value = 10 } } },
                { kind = "scroll", items = {
                    { item = 99999, name = "Test Scroll", buff = 99997, level = 10, value = 1 } } }
            } }
        """)
        self.item(0, 11, 8364, "Mithril Head Trout", 7)
        self.item(0, 12, 20746, "Lesser Wizard Oil", 1)
        self.item(0, 13, 99999, "Test Scroll", 2)
        self.assertCountEqual(self.reminders(), ["Mithril Head Trout (7 in bags)", "Lesser Wizard Oil (1 in bags)",
                                                 "Test Scroll (2 in bags)"])
        missing = self.missing()
        for name in ("Trout", "Yellowtail", "Oil", "Test Scroll"):
            self.assertNotIn(name, missing)
        g.G.oiled = True
        g.addAura(dict(spellId=99997, name="Scroll buff", duration=1800))
        g.addAura(dict(spellId=990001, name="Well Fed", duration=900))
        self.assertEqual(self.reminders(), [])
        g.setBagItem(0, 11, None)
        g.setBagItem(0, 12, None)
        g.setBagItem(0, 13, None)
        missing = self.missing()
        for name in ("Yellowtail", "Oil", "Test Scroll"):
            self.assertNotIn(name, missing)
        g.G.oiled = False
        g.removeAura(990001)
        g.removeAura(99997)
        self.assertEqual(self.reminders(), [])
        g.slash("/fpl rotation prep")
        missing = self.missing()
        self.assertIn("Within the PC buying budget\nSpotted Yellowtail", missing)
        self.assertIn("Test Scroll", missing)
        self.assertIn("Lesser Wizard Oil", missing)
        self.assertEqual(g.errors, [])

    def test_builtin_trout_level_and_well_fed(self):
        g = self.g
        g.leaveInstance()
        g.setLevel(24)
        self.item(0, 11, 8364, "Mithril Head Trout", 7)
        self.assertEqual(self.reminders(), [])
        g.setLevel(25)
        g.fire("UNIT_AURA", "player", {})
        self.assertEqual(self.reminders(), ["Mithril Head Trout (7 in bags)"])
        g.addAura(dict(spellId=1249519, name="Well Fed", duration=900))
        self.assertEqual(self.reminders(), [])
        g.removeAura(1249519)
        self.assertEqual(self.reminders(), ["Mithril Head Trout (7 in bags)"])

    def test_unlisted_food_requires_a_well_fed_tooltip(self):
        g = self.g
        g.leaveInstance()
        for slot, text in [(11, "Restores health."), (12, "You will become well fed and gain 10 Stamina.")]:
            g.setBagItem(0, slot, dict(id=990000 + slot, name=f"Food {slot}", classID=0, subID=5,
                                        q=1, ilvl=35, req=25, icon=1, stack=20, tip=[["Use: " + text]]), 4)
        self.assertEqual(self.reminders(), ["Food 12 (4 in bags)"])
        self.assertNotIn("Baked Salmon", self.missing())
        g.setBagItem(0, 12, None)
        self.assertEqual(self.reminders(), [])

    def test_missing_list_refuses_partial_bag_reads(self):
        self.g.lua.execute("C_Container.GetContainerNumSlots = function() return nil end")
        self.assertIn("Could not read", self.missing())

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
        self.assertIsNone(g.ns.rotation.R.prep)
        g.G.FPLTestSettings.FPL_prep.set(True)
        self.assertEqual(self.reminders(), ["Lobster Stew (3 in bags)"])
        self.assertGreater(g.G.BagReads, 0)
        self.assertIsNotNone(g.ns.rotation.R.bags)
        g.slash("/fpl rotation prep")
        self.assertIsNone(g.ns.rotation.R.bags)
        self.assertIsNone(g.ns.rotation.R.prep)

    def test_open_bank_does_not_supply_items_or_change_food_choice(self):
        g = self.g
        g.openBank()
        bank = g.G.Enum.BagIndex.CharacterBankTab_1
        self.item(bank, 7, 21546, "Elixir of Holy Power", 10)
        self.item(bank, 8, 13935, "Baked Salmon", 12)
        self.item(bank, 9, 252462, "Mystic Thick Armor Kit", 4)
        self.assertEqual(g.G.C_Container.GetContainerItemInfo(bank, 7).stackCount, 10)
        self.assertEqual(self.reminders(), [])
        self.assertEqual(g.ns.rotationView.prepCount, 0)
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
        self.assertCountEqual(self.reminders(), ["Elixir of Holy Power (1 in bags)",
                                                 "Greater Arcane Elixir (1 in bags)",
                                                 "Baked Salmon (2 in bags)"])
        g.addAura(dict(spellId=1310077, name="Holy Power", duration=1800))
        g.addAura(dict(spellId=1249519, name="Well Fed", duration=900))
        self.assertEqual(self.reminders(), ["Greater Arcane Elixir (1 in bags)"])
        g.addAura(dict(spellId=17539, name="Greater Arcane Elixir", duration=3600))
        self.assertEqual(self.reminders(), [])
        g.removeAura(1310077)
        self.assertEqual(self.reminders(), ["Elixir of Holy Power (1 in bags)"])
