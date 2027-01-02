"""The gold highlight on your own macro that exchanges two trinkets (the end of TrinketPlan.lua) in the mock client. The
bar, the bags and the cooldown are the test's own. What the Forever client reports for such a macro's button is an in-game
check (workflow/IN_GAME_CHECKS.md)."""
import unittest

from harness import Game

ESSENCE, SHARD = 10455, 10659
MACRO = """#showtooltip 13
/use 13
/run if not InCombatLockdown() then local s,d=C_Item.GetItemCooldown(%d) C_Item.EquipItemByName(s+d-GetTime()>%d and "%s" or "Chained Essence of Eranikus",13) end"""
PRELUDE = """
    Mock.allowEvents({ "BAG_UPDATE_COOLDOWN", "ACTIONBAR_SLOT_CHANGED", "ACTIONBAR_PAGE_CHANGED", "UPDATE_MACROS" })
    -- Slot 1 holds the trinket macro, whose #showtooltip reports the worn item, and slot 2 another macro.
    macros, names, worn = {}, { "Trinket", "Other" }, { [13] = 0, [14] = 0 }
    GetActionInfo = function(slot)
        if slot == 1 then return "macro", worn[13], "item" elseif slot == 2 then return "macro", 2 end
    end
    GetActionText = function(slot) return names[slot] end
    GetMacroIndexByName = function(name) return name == "Trinket" and 1 or name == "Other" and 2 or 0 end
    GetMacroSpell = function() end
    GetMacroBody = function(index) return macros[index] end
    for i = 1, 3 do CreateFrame("Button", "ActionButton" .. i, UIParent).action = i end
"""
SETUP = """
    bags, ends = {}, {}
    GetInventoryItemID = function(_, slot) return worn[slot] end
    -- The client counts what you wear too, and takes a name.
    ids = { ["Shard of the Splithooves"] = 10659 }
    C_Item.GetItemCount = function(id)
        id = ids[id] or id
        return (bags[id] or 0) + (worn[13] == id and 1 or 0) + (worn[14] == id and 1 or 0)
    end
    GetInventoryItemLink = function(_, slot)
        for name, id in pairs(ids) do if worn[slot] == id then return "|Hitem:" .. id .. "|h[" .. name .. "]|h" end end
    end
    C_Item.GetItemCooldown = function(id)
        if ends[id] == "hidden" then return Mock.P.newSecret("number", "start"), Mock.P.newSecret("number", "s"), true end
        if ends[id] and ends[id] > GetTime() then return ends[id] - 600, 600, true end
        return 0, 0, true
    end
    function lit(name)
        local g = Mock.addon.rotation.R.glows[_G[name]]
        return g and g:IsShown() and g.kind or nil
    end
"""


class TrinketMacro(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=PRELUDE).login()
        self.addCleanup(lambda: self.assertEqual(self.g.errors, []))
        self.addCleanup(lambda: self.assertIsNone(self.g.ns.trinkets.error))
        self.g.lua.execute(SETUP)
        self.G = self.g.G
        self.macro()
        self.wear(SHARD, ESSENCE)
        self.cooling(300)

    def macro(self, text=MACRO % (ESSENCE, 60, "Shard of the Splithooves"), index=1):
        self.G.macros[index] = text
        self.event("UPDATE_MACROS")

    def wear(self, item, bag):
        self.G.worn[13] = item
        self.G.bags[item], self.G.bags[bag] = 0, 1
        self.event("PLAYER_EQUIPMENT_CHANGED", 13, False)

    def cooling(self, seconds, item=ESSENCE):
        self.G.ends[item] = self.G.GetTime() + seconds
        self.event("BAG_UPDATE_COOLDOWN")

    def event(self, name, *args):
        self.g.fire(name, *args)
        self.g.advance(.2)

    def lit(self, button=1):
        return self.g.lua.eval(f"lit('ActionButton{button}')")

    def test_gold_from_the_moment_a_press_puts_it_back_on(self):
        self.assertIsNone(self.lit())
        self.g.advance(235)                                     # about 64 s left, and no event since
        self.assertIsNone(self.lit())
        self.g.advance(6)
        self.assertEqual(self.lit(), "gold")
        self.assertIsNone(self.lit(2))
        self.g.advance(120)                                     # still gold once it is ready
        self.assertEqual(self.lit(), "gold")
        self.wear(ESSENCE, SHARD)                               # pressed
        self.assertIsNone(self.lit())

    def test_gold_after_the_use_until_the_filler_is_on(self):
        self.wear(ESSENCE, SHARD)
        self.cooling(0)
        self.assertIsNone(self.lit())
        self.g.enter_combat()
        self.cooling(600)                                       # used in the fight
        self.assertIsNone(self.lit())
        self.g.leave_combat()
        self.g.advance(.2)
        self.assertEqual(self.lit(), "gold")
        self.wear(SHARD, ESSENCE)                               # pressed
        self.assertIsNone(self.lit())
        self.g.advance(545)
        self.assertEqual(self.lit(), "gold")                    # and back on

    def test_no_filler_for_the_last_three_minutes(self):
        self.wear(ESSENCE, SHARD)
        self.cooling(200)
        self.assertEqual(self.lit(), "gold")
        self.g.advance(25)                                      # no event says so
        self.assertIsNone(self.lit())
        self.cooling(30)                                        # the wait after equipping
        self.assertIsNone(self.lit())

    def test_no_filler_without_one_in_the_bags(self):
        self.wear(ESSENCE, SHARD)
        self.cooling(500)
        self.assertEqual(self.lit(), "gold")
        self.g.lua.execute("bags[10659] = 0")
        self.event("BAG_UPDATE_DELAYED")
        self.assertIsNone(self.lit())
        self.G.worn[14] = SHARD                                 # worn beside it
        self.event("PLAYER_EQUIPMENT_CHANGED", 14, False)
        self.assertIsNone(self.lit())

    def test_never_in_combat(self):
        self.cooling(30)
        self.assertEqual(self.lit(), "gold")
        self.g.enter_combat()
        self.assertIsNone(self.lit())
        self.event("BAG_UPDATE_COOLDOWN")
        self.assertIsNone(self.lit())
        self.g.leave_combat()
        self.g.advance(.2)
        self.assertEqual(self.lit(), "gold")

    def test_ready_during_a_fight_shows_after_it(self):
        self.g.enter_combat()
        self.g.advance(290)
        self.assertIsNone(self.lit())
        self.g.leave_combat()
        self.g.advance(.2)
        self.assertEqual(self.lit(), "gold")

    def test_the_macro_names_the_item_and_the_seconds(self):
        other = 11819                                           # any trinket, not one of a list
        self.macro(MACRO % (other, 120, "Jewel of the Guard Captain"))
        self.G.bags[other] = 1
        self.cooling(150, other)
        self.assertIsNone(self.lit())
        self.g.advance(31)
        self.assertEqual(self.lit(), "gold")

    def test_dark_without_the_item_or_a_readable_cooldown(self):
        self.cooling(0)
        for off, on in (("bags[10455] = 0", "bags[10455] = 1"), ("ends[10455] = 'hidden'", "ends[10455] = 0")):
            self.g.lua.execute(off)
            self.event("BAG_UPDATE_DELAYED")
            self.assertIsNone(self.lit(), off)
            self.g.lua.execute(on)
            self.event("BAG_UPDATE_DELAYED")
            self.assertEqual(self.lit(), "gold", on)

    def test_other_macros_and_a_moved_macro(self):
        self.cooling(0)
        self.macro("/use 13")
        self.assertIsNone(self.lit())
        self.macro(MACRO % (ESSENCE, 60, "Jewel of the Guard Captain"), 2)
        self.assertIsNone(self.lit())
        self.assertEqual(self.lit(2), "gold")
        self.g.lua.execute("GetActionInfo = function() end")
        self.event("ACTIONBAR_SLOT_CHANGED", 2)
        self.assertIsNone(self.lit(2))

    def test_the_settings_turn_it_off(self):
        self.cooling(0)
        for command in ("buttons", "useitems"):
            self.g.slash("/fpl rotation " + command)
            self.assertIsNone(self.lit(), command)
            self.g.slash("/fpl rotation " + command)
            self.assertEqual(self.lit(), "gold", command)

    def test_the_check_command_says_what_it_found(self):
        self.assertIn("Trinket macro 1: item 10455, back on at 60 s, filler Shard of the Splithooves.", " ".join(self.g.slash("/fpl rotation check")))


if __name__ == "__main__":
    unittest.main()
