"""The Cleanse cue (addon/ForeverProtLogger/Dispel.lua) in the mock client.

The cue reads auras out of combat only and draws on its own frames. One test stands in an AuraContainer frame type
to show the addon never makes one.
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

# A client that offers the AuraContainer frame type and lists every one made.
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

    def test_setting_off_hides_the_column(self):
        g = self.start()
        self.d.mode = None
        self.d.build()
        g.slash("/fpl rotation dispel")
        column = self.d.column
        self.assertFalse(column.IsShown(column))
        g.slash("/fpl rotation dispel")
        self.assertTrue(column.IsShown(column))

    def test_no_client_aura_frame_is_made(self):
        # Alcaz Prison, 16 December 2026: the client's aura slot raised "forbidden object" on a tint parented to it,
        # also after IsForbidden returned false, and never showed an effect. The cue uses its own frames only.
        g = self.start(CONTAINER)
        self.d.mode = None
        self.d.build()
        self.assertEqual(self.d.mode, "plain")
        self.assertEqual(len(list(g.G.containers.values())), 0)
        self.assertEqual(g.G.FPLRotationDB.workarounds.dispel.container, "off")
        g.lua.execute("Mock.addAura(%s)" % POISON)
        self.assertTrue(self.shown())
        self.assertTrue(g.lua.eval("FPLRotation.dispel.overlays[1]:GetParent() == FPLRotation.dispel.slots.player.frame"))

if __name__ == "__main__":
    unittest.main()
