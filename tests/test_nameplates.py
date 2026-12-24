"""The mark on the nameplate of an enemy worth switching to (Nameplates.lua), in the mock.

The mock has no nameplate frames, so the tests make them. Whether Forever hands out a nameplate that our frame can be
anchored to, and what the mark looks like there, is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import os
import unittest

import test_rotation_display as display
import test_rotation_frame as frame
from harness import ADDON_DIR, Game

FILES = [*frame.CORE_FILES, *display.ROTATION,
         *(os.path.join(ADDON_DIR, name) for name in ("UIGlyphs.lua", "Emergency.lua", "Nameplates.lua",
                                                         "RotationFrame.lua"))]
PLATES = """
    Plates = {}
    C_NamePlate = { GetNamePlateForUnit = function(unit) return Plates[unit] end }
    for i = 1, 3 do Plates["nameplate" .. i] = CreateFrame("Frame", nil, UIParent) end
    Focused = {}
    PlateNames = {}
"""
# UnitName by plate, so that two enemies can have the same name or different ones.
NAMES = """
    local name = UnitName
    UnitName = function(unit) if PlateNames[unit] then return PlateNames[unit] end return name(unit) end
    Mock.addon.rotationView.focus = function(to) Focused.name = to end
    Mock.addon.rotation.R.casts.seal_name, Mock.addon.rotation.R.casts.seal = "Seal of Fury", GetTime() + 60
"""


class NameplateMark(frame.StyledBase):
    show_plates = frame.StyledDisplay.show_plates

    def fight(self, prelude=""):
        g = self.g = Game(addon_files=FILES, unverified=True, prelude=frame.HIDDEN_COOLDOWNS
                          + display.RotationDisplay.PLATES + frame.StyledDisplay.TARGET_PLATE
                          + frame.StyledDisplay.LOOSE + PLATES + prelude)
        self.install()
        g.login()
        g.setTarget({})
        g.enter_combat()
        self.show_plates(3)
        g.lua.execute(NAMES + 'PlateNames.nameplate1, PlateNames.nameplate2, PlateNames.nameplate3 = "One", "Two", "Three"')
        return g

    def loose(self, *plates):
        for i in (1, 2, 3):
            self.g.lua.execute("TestLoose.nameplate%d = %s" % (i, "true" if i in plates else "nil"))
        self.g.advance(0.6)

    def marked(self):
        """The plate that carries the mark, or None."""
        return self.g.lua.eval("""(function()
            local f = Mock.addon.rotation.R.targetMark.frame
            if not f or not f:IsShown() then return nil end
            local _, plate = f:GetPoint(1)
            for unit, p in pairs(Plates) do if p == plate then return unit end end
        end)()""")

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def test_the_one_enemy_on_a_party_member_is_marked(self):
        g = self.fight()
        self.assertIsNone(self.marked())
        self.assertIsNone(g.ns.rotation.R.targetMark.frame)         # nothing is made before it is needed
        self.loose(2)
        self.assertEqual(self.marked(), "nameplate2")
        self.loose(3)
        self.assertEqual(self.marked(), "nameplate3")
        self.loose()
        self.assertIsNone(self.marked())

    def test_no_mark_when_the_advice_does_not_say_which(self):
        self.fight()
        self.loose(2, 3)
        self.assertIsNone(self.marked())

    def test_no_mark_while_both_judgements_cool_down(self):
        g = self.fight()
        self.loose(2)
        self.assertEqual(self.marked(), "nameplate2")
        g.lua.execute("Mock.addon.rotation.R.emergency.ready = function() return false end")
        self.loose(2)
        self.assertIsNone(self.marked())

    def test_no_mark_when_the_client_hides_your_threat(self):
        g = self.fight()
        g.lua.execute("TestLoose.secret = true")
        self.loose(2)
        self.assertIsNone(self.marked())

    def test_the_mark_leaves_with_its_nameplate_and_the_pull(self):
        g = self.fight()
        self.loose(2)
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate3")
        self.assertEqual(self.marked(), "nameplate2")
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate2")
        self.assertIsNone(self.marked())
        g.fire("NAME_PLATE_UNIT_ADDED", "nameplate2")
        self.loose(2)
        self.assertEqual(self.marked(), "nameplate2")
        g.leave_combat()
        g.advance(1.1)
        self.assertIsNone(self.marked())

    def test_hiding_the_panel_or_the_setting_takes_the_mark_away(self):
        g = self.fight()
        self.loose(2)
        g.slash("/fpl rotation hide")
        self.assertIsNone(self.marked())
        g.slash("/fpl rotation show")
        self.loose(2)
        self.assertEqual(self.marked(), "nameplate2")
        g.lua.execute("FPLRotationDB.settings.target_mark = false")
        self.loose(2)
        self.assertIsNone(self.marked())

    def test_a_forbidden_or_missing_nameplate_gets_no_mark(self):
        for plate in ("{ IsForbidden = function() return true end }", "nil"):
            with self.subTest(plate=plate):
                g = self.fight()
                g.lua.execute("Plates.nameplate2 = " + plate)
                self.loose(2)
                self.assertIsNone(self.marked())

    def test_the_name_goes_under_a_judgement_only(self):
        g = self.fight()
        st = g.lua.eval("function(pick, pair) Mock.addon.rotation.R.targetMark.update({ pick = pick, pair = pair }) end")
        self.loose(2)
        st("Consecration", None)
        self.assertIsNone(g.G.Focused.name)
        st("Consecration", "Judgement")
        self.assertEqual(g.G.Focused.name, "Two")
        g.lua.execute('PlateNames.nameplate3 = "Two"')              # two enemies with one name: the name says nothing
        st("Swift Judgement", None)
        self.assertIsNone(g.G.Focused.name)
        self.assertEqual(self.marked(), "nameplate2")               # the mark goes by the nameplate
        g.lua.execute('PlateNames.nameplate3 = "Three"; PlateNames.nameplate2 = Mock.secret("string", "name")')
        st("Swift Judgement", None)
        self.assertIsNone(g.G.Focused.name)
        self.assertEqual(self.marked(), "nameplate2")

    def test_the_pulls_row_holds_the_time_the_mark_was_up(self):
        g = self.fight()
        self.loose(2)
        g.advance(2)
        g.leave_combat()
        self.assertIsNotNone(g.G.FPLRotationDB.cues.world[1].cues["plate loose enemy"])


if __name__ == "__main__":
    unittest.main()
