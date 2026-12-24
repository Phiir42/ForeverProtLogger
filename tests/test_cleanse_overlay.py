"""The colour layer over the Cleanse button (addon/ForeverProtLogger/CleanseOverlay.lua) in the mock client.

The mock has no AuraContainer frame type; these tests stand one in that records how the addon set it up. Whether the
Forever client shows the slots over the button, and lets clicks through, is an in-game check
(workflow/IN_GAME_CHECKS.md).
"""
import unittest

from harness import Game

BUTTON = """
    cleanseButton = CreateFrame("Button", nil, UIParent)
    otherButton = CreateFrame("Button", nil, UIParent)
    map = { Cleanse = { cleanseButton } }
    Mock.addon.rotation.R.buttonMap = function() return map end
"""

# A client with AuraContainer: each slot is a plain frame, handed to initializeFrame as the client does.
CONTAINER = """
    local create = CreateFrame
    containers = {}
    function CreateFrame(kind, name, parent, template, ...)
        if kind ~= "AuraContainer" then return create(kind, name, parent, template, ...) end
        local c = create("Frame", name, parent)
        containers[#containers + 1] = c
        c.slots = {}
        function c:SetUnit(unit) self.unit = unit end
        function c:AddAuraSlot(key, filter, options)
            local slot = create("Frame", nil, self)
            c.slots[#c.slots + 1] = { key = key, filter = filter, options = options, frame = slot }
            if options.initializeFrame then options.initializeFrame(slot) end
            return slot
        end
        return c
    end
"""

# After setup the client refuses every write to a slot and its children, as it does while auras are secret.
CLOSE = """
    local function close(o)
        for _, m in ipairs({ "Hide", "Show", "SetShown", "CreateTexture", "SetTexture", "ClearAllPoints", "SetPoint",
            "SetAllPoints", "SetColorTexture", "SetFrameLevel", "SetParent" }) do
            o[m] = function() error("calling '" .. m .. "' on bad self (Attempt to access forbidden object)") end
        end
    end
    for _, c in ipairs(containers) do
        for _, s in ipairs(c.slots) do close(s.frame) end
    end
"""


class CleanseOverlay(unittest.TestCase):
    def start(self):
        self.g = Game(prelude='Mock.allowEvents({"ACTIONBAR_PAGE_CHANGED", "UPDATE_MACROS"})').login()
        self.g.lua.execute(BUTTON + CONTAINER)
        self.c = self.g.ns.rotation.R.cleanseOverlay
        self.c.holder = None
        self.c.build()
        return self.g

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def holder_on(self, button="cleanseButton"):
        return self.g.lua.eval("""(function()
            local h = Mock.addon.rotation.R.cleanseOverlay.holder
            local _, rel = h:GetPoint(1)
            return h:IsShown() and rel == %s
        end)()""" % button)

    def test_slots_per_unit_and_type(self):
        g = self.start()
        containers = g.G.containers
        self.assertEqual([containers[i].unit for i in range(1, 6)],
                         ["player", "party1", "party2", "party3", "party4"])
        slots = containers[1].slots
        self.assertEqual([slots[i].key for i in range(1, 4)], ["magic", "poison", "disease"])
        self.assertEqual(slots[1].filter, "HARMFUL")
        self.assertTrue(g.lua.eval("containers[1].slots[2].options.candidateFilters.includeDispelTypes.Poison"))
        self.assertEqual(g.G.FPLRotationDB.workarounds.cleanse_overlay.container, "built")
        self.assertEqual(g.G.FPLRotationDB.workarounds.cleanse_overlay.dressed, 15)
        self.assertTrue(self.holder_on())

    def test_a_slot_has_the_effects_colour_inside_a_blue_frame(self):
        g = self.start()
        colours = g.lua.eval("""(function()
            local out = {}
            for _, t in ipairs({ Mock.F.state[containers[1].slots[2].frame].regions }) do
                for _, r in ipairs(t) do
                    local c = Mock.F.state[r].texture
                    out[#out + 1] = c[1] .. " " .. c[2] .. " " .. c[3] .. " " .. c[4]
                end
            end
            return table.concat(out, "|")
        end)()""").split("|")
        self.assertEqual(colours[0], "0 0.706 0.286 0.5")           # Poison: the icon stays readable under it
        blue = g.ns.ui.GLOW.blue
        self.assertEqual([[float(x) for x in c.split()] for c in colours[1:]], [[blue[1], blue[2], blue[3], 1]] * 4)

    def test_nothing_touches_a_slot_after_setup(self):
        g = self.start()
        g.lua.execute(CLOSE)
        g.lua.execute("""
            map.Cleanse = { otherButton }
            local f = Mock.addon.rotation.R.cleanseOverlay.events
            for _, e in ipairs({ "ACTIONBAR_SLOT_CHANGED", "SPELLS_CHANGED", "PLAYER_REGEN_ENABLED",
                "PLAYER_ENTERING_WORLD" }) do
                f:GetScript("OnEvent")(f, e)
            end
        """)
        self.assertTrue(self.holder_on("otherButton"))
        g.slash("/fpl rotation cleanse")
        self.assertFalse(g.lua.eval("Mock.addon.rotation.R.cleanseOverlay.holder:IsShown()"))
        g.slash("/fpl rotation cleanse")
        self.assertTrue(self.holder_on("otherButton"))

    def test_holder_tracks_bar_pages_and_macros_out_of_combat(self):
        g = self.start()
        g.lua.execute(CLOSE)
        g.lua.execute("Mock.allowSyntheticEvents(); map.Cleanse = { otherButton }")
        g.fire("ACTIONBAR_PAGE_CHANGED")
        self.assertTrue(self.holder_on("otherButton"))
        g.lua.execute("map.Cleanse = { cleanseButton }")
        g.fire("UPDATE_MACROS")
        self.assertTrue(self.holder_on())

    def test_rebuild_after_learning_cleanse_switches_holders_without_touching_slots(self):
        g = self.start()
        g.lua.execute(CLOSE)
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            r.book = { Purify = {} }
            map.Purify = { otherButton }
            r.cleanseOverlay.refresh()
        """)
        self.assertTrue(self.holder_on("otherButton"))
        self.assertEqual(g.G.FPLRotationDB.workarounds.cleanse_overlay.slots, 10)
        g.lua.execute(CLOSE)
        g.lua.execute("Mock.allowSyntheticEvents()")
        g.fire("SPELLS_CHANGED")
        g.advance(1.2)
        self.assertEqual(self.c.bound, "Cleanse")
        self.assertEqual(g.G.FPLRotationDB.workarounds.cleanse_overlay.slots, 15)
        self.assertTrue(self.holder_on())
        self.assertEqual(len(g.G.containers), 10)

    def test_no_button_hides_the_holder(self):
        g = self.start()
        g.lua.execute("map.Cleanse = nil; Mock.addon.rotation.R.cleanseOverlay.place()")
        self.assertFalse(g.lua.eval("Mock.addon.rotation.R.cleanseOverlay.holder:IsShown()"))

    def test_bar_changes_in_combat_wait(self):
        g = self.start()
        g.enter_combat()
        g.lua.execute("map.Cleanse = { otherButton }")
        g.fire("ACTIONBAR_PAGE_CHANGED")
        self.assertTrue(self.holder_on("cleanseButton"))
        g.leave_combat()
        self.assertTrue(self.holder_on("otherButton"))


if __name__ == "__main__":
    unittest.main()
