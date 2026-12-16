"""The Cleanse cue (addon/ForeverProtLogger/Dispel.lua) in the mock client.

The mock has no AuraContainer frame type, so the default path is the plain one: out of combat reads only. One test
stands in a container that records how the addon set it up. Whether the Forever client has the frame type, and
whether its slot shows a debuff you can dispel in combat, is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import unittest

from harness import Game

POISON = "{ spellId = 13298, name = 'Poison', harmful = true, dispelName = 'Poison', duration = 15, src = false }"
CURSE = "{ spellId = 18266, name = 'Curse of Agony', harmful = true, dispelName = 'Curse', duration = 15, src = false }"

BUTTON = """
    cleanseButton = CreateFrame("Button", nil, UIParent)
    local map = { Cleanse = { cleanseButton } }
    FPLRotation.buttonMap = function() return map end
"""

# A container that keeps what it was given. Its slot is a plain frame: the client decides when it shows.
CONTAINER = """
    local create = CreateFrame
    containers = {}
    function CreateFrame(kind, name, parent, template, ...)
        if kind ~= "AuraContainer" then return create(kind, name, parent, template, ...) end
        local c = create("Frame", name, parent)
        containers[#containers + 1] = c
        function c:SetUnit(unit) self.unit = unit end
        function c:AddAuraSlot(key, filter, options)
            self.key, self.filter = key, filter
            self.slot = create("Frame", nil, self)
            return self.slot
        end
        return c
    end
"""


class CleanseCue(unittest.TestCase):
    def start(self, prelude=""):
        self.g = Game().login()
        self.g.lua.execute(BUTTON + prelude)
        self.d = self.g.G.FPLRotation.dispel
        return self.g

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def shown(self, unit="player"):
        slot = self.d.slots[unit]
        return bool(slot and slot.frame.IsShown(slot.frame))

    def test_plain_path_shows_a_removable_effect_out_of_combat(self):
        g = self.start()
        self.d.mode = None
        self.d.build()
        self.assertEqual(self.d.mode, "plain")
        self.assertFalse(self.shown())
        g.lua.execute("Mock.addAura(%s)" % POISON)
        self.assertTrue(self.shown())
        self.assertEqual(self.d.slots.player.icon.GetTexture(self.d.slots.player.icon), 135953)
        overlay = self.d.overlays[1]
        self.assertTrue(overlay.IsShown(overlay))
        g.lua.execute("Mock.removeAura(13298)")
        self.assertFalse(self.shown())

    def test_a_curse_gets_no_cue(self):
        g = self.start()
        self.d.mode = None
        self.d.build()
        g.lua.execute("Mock.addAura(%s)" % CURSE)
        self.assertFalse(self.shown())

    def test_plain_path_hides_in_combat(self):
        g = self.start()
        self.d.mode = None
        self.d.build()
        g.lua.execute("Mock.addAura(%s)" % POISON)
        g.enter_combat()
        self.assertFalse(self.shown())
        self.assertEqual(g.G.FPLRotationDB.workarounds.dispel.mode, "plain")
        g.leave_combat()
        self.assertTrue(self.shown())

    def test_the_record_names_the_missing_frame_type(self):
        self.start()
        self.assertIn("AuraContainer", self.g.G.FPLRotationDB.workarounds.dispel.container)

    def test_setting_off_hides_the_column(self):
        g = self.start()
        self.d.mode = None
        self.d.build()
        g.slash("/fpl rotation dispel")
        column = self.d.column
        self.assertFalse(column.IsShown(column))
        g.slash("/fpl rotation dispel")
        self.assertTrue(column.IsShown(column))

    def test_container_path_hands_the_filter_to_the_client(self):
        g = self.start(CONTAINER)
        self.d.mode = None
        for k in list(self.d.slots.keys()):
            self.d.slots[k] = None
        self.d.build()
        self.assertEqual(self.d.mode, "container")
        self.assertEqual(g.G.FPLRotationDB.workarounds.dispel.container, "built")
        containers = g.G.containers
        self.assertEqual([containers[i].unit for i in range(1, 6)],
                         ["player", "party1", "party2", "party3", "party4"])
        self.assertEqual(containers[1].filter, "HARMFUL|RAID")
        # The bar tint belongs to the player's slot and covers the Cleanse button.
        self.assertTrue(g.lua.eval("FPLRotation.dispel.overlays[1]:GetParent() == containers[1].slot"))

    def test_closed_slot_is_left_alone(self):
        # Alcaz Prison, 16 December 2026: once the client put an aura in the slot, Hide on the bar tint under it raised
        # "Attempt to access forbidden object from code tainted by an AddOn" from ACTIONBAR_SLOT_CHANGED.
        g = self.start(CONTAINER)
        self.d.mode = None
        for k in list(self.d.slots.keys()):
            self.d.slots[k] = None
        self.d.build()
        self.assertEqual(self.d.mode, "container")
        g.lua.execute("""
            local function close(o)
                o.IsForbidden = function() return true end
                for _, m in ipairs({ "Hide", "Show", "SetShown", "CreateTexture", "SetTexture", "ClearAllPoints",
                    "SetAllPoints", "SetText", "SetVertexColor" }) do
                    o[m] = function()
                        error("calling '" .. m .. "' on bad self (Attempt to access forbidden object from code "
                            .. "tainted by an AddOn)")
                    end
                end
            end
            local d = FPLRotation.dispel
            for _, slot in pairs(d.slots) do close(slot.frame); close(slot.icon); close(slot.label) end
            for _, t in pairs(d.overlays) do close(t) end
        """)
        # The handler is called directly: the mock client lacks some of these events.
        g.lua.execute("""
            local f = FPLRotation.dispel.events
            for _, e in ipairs({ "ACTIONBAR_SLOT_CHANGED", "SPELLS_CHANGED", "PLAYER_REGEN_ENABLED",
                "PLAYER_ENTERING_WORLD" }) do
                f:GetScript("OnEvent")(f, e)
            end
            FPLRotation.dispel.refresh()
        """)
        self.assertIsNotNone(g.G.FPLRotationDB.workarounds.dispel.closed)


if __name__ == "__main__":
    unittest.main()
