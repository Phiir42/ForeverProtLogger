"""The Survival cover on the rotation panel (RotationAdvice.lua R.survivalCover, RotationFrame.lua) in the mock.

Your health is secret in combat on Forever, so Auto cannot switch to Survival by reading it. The panel draws Holy
Shield over the Next line through a health step curve instead. The mock has no curves, so the test installs one
as test_emergency.py does. Whether the client draws the cover under the share is an in-game check
(workflow/IN_GAME_CHECKS.md)."""
import os
import unittest

from harness import ADDON_DIR, Game
from test_rotation_display import CORE_FILES, HIDDEN_COOLDOWNS, ROTATION, Base

EXTRA = [os.path.join(ADDON_DIR, f) for f in ("Workarounds.lua", "UIKit.lua", "UIGlyphs.lua", "UIGlow.lua", "Emergency.lua",
                                                 "RotationFrame.lua")]

SETUP = """
    Mock.allowSyntheticEvents()
    Mock.addon.rotation.R.emergency.events:RegisterUnitEvent("UNIT_HEALTH", "player")
    C_CurveUtil = { CreateColorCurve = function()
        local c = { points = {} }
        function c:SetType(t) self.kind = t end
        function c:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
        return c
    end }
    Enum.LuaCurveType = { Step = 1 }
    testHealth = 0.9
    function UnitHealthPercent(unit, usePredicted, curve)
        local pick = curve.points[1][2]
        for _, p in ipairs(curve.points) do if testHealth >= p[1] then pick = p[2] end end
        return pick
    end
    hiddenHealth = true
    UnitHealth = function() if hiddenHealth then return Mock.secret("number", "health") end return 500 end
    UnitHealthMax = function() if hiddenHealth then return Mock.secret("number", "health max") end return 1000 end
    function coverAlpha()
        local ui = Mock.addon.rotationView.ui
        return ui.cover:IsShown() and Mock.F.state[ui.coverIcon].vertex[4] or 0
    end
"""


class SurvivalCover(Base):
    def start(self, prelude="", data=True, level=None, unverified=True):
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION, *EXTRA], prelude=prelude, unverified=unverified)
        if data:
            self.install(level)
        self.g.login()
        self.g.lua.execute(SETUP)
        return self.g

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def draw(self):
        self.g.ns.rotation.R.dirty = True
        self.g.advance(0.2)
        return self.g.ns.rotationView.state

    def health(self, share):
        self.g.lua.execute("testHealth = %r" % share)
        self.g.fire("UNIT_HEALTH", "player")
        return self.g.lua.eval("coverAlpha()")

    def pull(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.cast("Judgement")
        return g

    def test_holy_shield_covers_the_next_line_only_under_the_share(self):
        self.pull()
        st = self.draw()
        self.assertNotEqual(st.name, "Holy Shield")
        self.assertEqual(st.survival, "Holy Shield")
        self.assertEqual(self.health(0.9), 0)
        self.assertEqual(self.health(0.45), 1)
        ui = self.g.ns.rotationView.ui
        self.assertEqual(ui.coverSub.GetText(ui.coverSub), "Health under 50%")
        self.assertEqual(self.health(0.6), 0)

    def test_hidden_health_cover_stays_available_during_threat_recovery(self):
        g = self.pull()
        g.lua.execute('Mock.addon.rotation.R.pressure = function() return "Recover threat" end')
        self.assertEqual(self.draw().survival, "Holy Shield")
        self.assertEqual(g.ns.rotation.R.mode, "Recover threat")
        self.assertEqual(self.health(0.49), 1)
        self.assertEqual(self.health(0.50), 0)

    def test_no_cover_when_health_is_readable_or_shield_is_up(self):
        g = self.pull()
        g.lua.execute("hiddenHealth = false")
        self.assertIsNone(self.draw().survival)
        g.lua.execute("hiddenHealth = true")
        self.assertEqual(self.draw().survival, "Holy Shield")
        self.cast("Holy Shield")
        self.assertIsNone(self.draw().survival)
        self.assertEqual(self.health(0.3), 0)

    def test_no_cover_with_a_chosen_objective(self):
        g = self.pull()
        g.slash("/fpl rotation objective threat")
        self.assertIsNone(self.draw().survival)


if __name__ == "__main__":
    unittest.main()
