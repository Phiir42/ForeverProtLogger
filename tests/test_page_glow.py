"""Action page changes and the rotation check command in the Lua mock."""
import unittest

from harness import Game


class PageGlow(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude="""
            Mock.allowEvents({"ACTIONBAR_PAGE_CHANGED", "UPDATE_BONUS_ACTIONBAR", "ACTIONBAR_SLOT_CHANGED"})
            for i = 1, 4 do
                local button = CreateFrame("Button", "ActionButton" .. i, UIParent)
                button.action = i
            end
            ActionButton3:SetAttribute("action", 1)
            ActionButton4._state_type, ActionButton4._state_action = "action", 1
            local ground = C_Spell.GetSpellInfo("Consecration").spellID
            local shield = C_Spell.GetSpellInfo("Holy Shield").spellID
            GetActionInfo = function(slot) return "spell", slot == 1 and ground or shield end
        """).login()
        self.r = self.g.ns.rotation.R

    def tearDown(self):
        self.assertEqual(self.g.errors, [])
        self.assertIsNone(self.r.glow_error)

    def lit(self):
        self.r.glow("Consecration")
        buttons = []
        for i in range(1, 5):
            glow = self.r.glows[self.g.G["ActionButton%d" % i]]
            if glow and glow.IsShown(glow):
                buttons.append(i)
        return buttons

    def test_page_change_forgets_field_slots_until_combat_ends(self):
        g = self.g
        self.assertEqual(self.lit(), [1, 3, 4])
        g.enter_combat()
        g.lua.execute("ActionButton1.action, ActionButton2.action = 2, 1")
        g.fire("ACTIONBAR_PAGE_CHANGED")
        self.assertEqual(self.lit(), [3, 4])
        g.advance(5.2)
        self.assertEqual(self.lit(), [3, 4])
        g.leave_combat()
        self.assertEqual(self.lit(), [2, 3, 4])

    def test_gold_wins_over_blue_and_each_caller_keeps_its_own(self):
        r, button = self.r, self.g.G.ActionButton1
        kind = lambda: r.glows[button].kind
        glow = self.g.lua.eval("function(names, kinds) Mock.addon.rotation.R.glow(names, kinds) end")
        table = self.g.lua.eval("function(t) return t end")
        names = self.g.lua.eval('{ "Consecration", "Holy Shield" }')
        glow(names, self.g.lua.eval('{ ["Consecration"] = "blue" }'))
        self.assertEqual(kind(), "blue")
        self.assertEqual(r.glows[self.g.G.ActionButton2].kind, "gold")          # no kind given: what to press now
        r.light(button, "item", "gold")
        self.assertEqual(kind(), "gold")
        glow(table(None), None)
        self.assertEqual(kind(), "gold")                                        # the rotation clears only its own
        r.light(button, "item", None)
        self.assertIsNone(kind())
        self.assertFalse(r.glows[button].IsShown(r.glows[button]))

    def test_bonus_page_change_keeps_readable_slots(self):
        g = self.g
        g.enter_combat()
        g.lua.execute('ActionButton3:SetAttribute("action", 2)')
        g.fire("UPDATE_BONUS_ACTIONBAR")
        self.assertEqual(self.lit(), [4])
        g.lua.execute('ActionButton1:SetAttribute("action", 1)')
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertEqual(self.lit(), [1, 4])

    def test_check_reports_the_attribute_instead_of_a_stale_field(self):
        g = self.g
        g.enter_combat()
        g.lua.execute('ActionButton1:SetAttribute("action", 2)')
        g.fire("ACTIONBAR_PAGE_CHANGED")
        self.assertEqual(self.lit(), [3, 4])
        g.slash("/fpl rotation check")
        lines = list(g.G.FPLRotationDB.button_check.lines.values())
        self.assertIn("ActionButton1 slot 2 (attribute)", lines[1])
        self.assertIn("-> Holy Shield", lines[1])
        self.assertEqual(self.lit(), [3, 4])

    def test_binding_check_includes_overrides_and_flags_distinct_actions(self):
        g = self.g
        g.lua.execute("""
            GetBindingAction = function(key, overrides)
                if key == "1" then return overrides and "CLICK EABButton1:LeftButton" or "ACTIONBUTTON1" end
                if key == "SHIFT-1" then return "ACTIONPAGE1" end
                if key == "CTRL-1" then return "BONUSACTIONBUTTON1" end
            end
        """)
        g.slash("/fpl rotation check 1")
        lines = list(g.G.FPLRotationDB.button_check.lines.values())
        self.assertIn("1 -> CLICK EABButton1:LeftButton (configured ACTIONBUTTON1)", lines)
        self.assertIn("SHIFT-1 -> Action Page 1 uses a different action", lines)
        self.assertIn("CTRL-1 -> Pet Action Button 1 uses a different action", lines)

    def test_binding_check_reports_hidden_values_and_unbound_keys_separately(self):
        g = self.g
        g.lua.execute("""
            GetBindingAction = function(key, overrides)
                if key == "Q" then return "ACTIONBUTTON6" end
                if key == "SHIFT-Q" then return "" end
                if overrides then return Mock.secret("string", "binding") end
                error("hidden")
            end
        """)
        g.slash("/fpl rotation check q")
        lines = list(g.G.FPLRotationDB.button_check.lines.values())
        self.assertIn("SHIFT-Q -> unbound", lines)
        self.assertIn("CTRL-Q -> unavailable", lines)
        self.assertIsNone(g.secret_path(g.G.FPLRotationDB, "FPLRotationDB"))

    def test_check_uses_button_state_when_the_field_is_stale(self):
        g = self.g
        g.enter_combat()
        g.lua.execute('ActionButton1._state_type, ActionButton1._state_action = "action", 2')
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        g.slash("/fpl rotation check")
        self.assertIn("ActionButton1 slot 2 (state)", g.G.FPLRotationDB.button_check.lines[2])
        self.assertEqual(self.lit(), [3, 4])

    def test_check_skips_restricted_visibility_and_secret_bindings(self):
        g = self.g
        g.enter_combat()
        g.lua.execute("""
            ActionButton1.GetAttribute = function() return Mock.secret("number", "slot") end
            ActionButton2.IsVisible = function() error("unreadable") end
            ActionButton3.IsVisible = function() return Mock.secret("boolean", "visible") end
            ActionButton4.GetName = function() return Mock.secret("string", "button name") end
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        self.assertEqual(self.lit(), [4])
        g.slash("/fpl rotation check")
        check = g.G.FPLRotationDB.button_check
        self.assertIsNotNone(check)
        lines = list(check.lines.values())
        self.assertNotIn("ActionButton1 slot 1", lines[1])
        self.assertIn("Shown buttons with a slot: 1 (unnamed x1)", lines[2])
        self.assertEqual(lines[3], "Spells on buttons: Consecration x1")
        self.assertEqual(self.lit(), [4])
