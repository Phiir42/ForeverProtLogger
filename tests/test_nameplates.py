"""The mark on the nameplate of an enemy worth switching to (Nameplates.lua), in the mock.

The mock has no nameplate frames, so the tests make them. Whether Forever hands out a nameplate that our frame can be
anchored to, and what the mark looks like there, is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import math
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


class Plates(frame.StyledBase):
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


class NameplateMark(Plates):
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

    def test_the_mark_lies_above_the_plate_beside_the_health_bar(self):
        """EllesmereUI draws its plates in the MEDIUM strata, up to level 950, so a mark in LOW was hidden behind them."""
        g = self.fight("""
            Bars = {}
            EllesmereNameplates_NS = { plates = {} }
            for i = 1, 3 do
                Bars[i] = CreateFrame("Frame", nil, Plates["nameplate" .. i])
                EllesmereNameplates_NS.plates["nameplate" .. i] = { nameplate = Plates["nameplate" .. i], health = Bars[i] }
            end
        """)
        self.loose(2)
        place = g.lua.eval("""function()
            local f = Mock.addon.rotation.R.targetMark.frame
            local point, bar, to = f:GetPoint(1)
            return f:GetFrameStrata(), f:GetFrameLevel() > 950, f:GetScale(), point, to,
                bar == Bars[2] and "bar" or bar == Plates.nameplate2 and "plate"
        end""")
        self.assertEqual(place(), ("MEDIUM", True, 1, "BOTTOMRIGHT", "BOTTOMLEFT", "bar"))
        # EllesmereUI's record is of the plate that the enemy had before.
        g.lua.execute("EllesmereNameplates_NS.plates.nameplate2.nameplate = Plates.nameplate3")
        self.loose(2)
        self.assertEqual(place()[-1], "plate")

    def arrow(self):
        """The arrow's textures in the order they are made: (layer, the four corners clockwise from the upper left)."""
        found = self.g.lua.eval("""(function()
            local out, arrow = {}, Mock.addon.rotation.R.targetMark.frame.arrow
            local half = arrow:GetWidth() / 2
            for i, t in ipairs({ arrow:GetRegions() }) do
                local moved, corners = Mock.F.state[t].corners, {}
                for k, v in ipairs({ { 1, -1, 1 }, { 3, 1, 1 }, { 4, 1, -1 }, { 2, -1, -1 } }) do
                    corners[k] = { v[2] * half + moved[v[1]][1], v[3] * half + moved[v[1]][2] }
                end
                out[i] = { Mock.F.state[t].layer, corners }
            end
            return out
        end)()""")
        return [(t[1], [(c[1], c[2]) for c in t[2].values()]) for t in found.values()]

    def test_the_arrow_is_one_pointed_shape_in_a_closed_outline(self):
        """Lines with square ends left a notch at the point and an outline that was open there and at the arms' ends."""
        self.fight()
        self.loose(2)
        parts = self.arrow()
        self.assertEqual([layer for layer, _ in parts], ["BORDER", "BORDER", "ARTWORK", "ARTWORK"] * 3)
        widest = {}
        for (layer, upper), (_, lower) in zip(parts[::2], parts[1::2], strict=True):
            self.assertEqual(upper[2:], [lower[1], lower[0]])       # the halves share the point and the inner corner
            self.assertEqual([y for _, y in upper[2:]], [0, 0])
            self.assertEqual([(x, -y) for x, y in upper[:2]], [lower[3], lower[2]])
            self.assertTrue(all(abs(v) <= 11 for corner in upper + lower for v in corner), "outside the arrow's box")
            widest.setdefault(layer, upper)
        # Each corner of the outline lies the same distance outside the colour's corner.
        for dark, bright in zip(widest["BORDER"], widest["ARTWORK"], strict=True):
            self.assertAlmostEqual(math.dist(dark, bright), 1.6 * math.sqrt(2))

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


# A dungeon: the detailed threat answer is hidden on nameplates. TestHolder says whom each enemy attacks, and a member's
# hidden answer carries "yes" or "no" as its label, which the mock keeps in the alpha that comes out.
HEALER = """
    Mock.setInstance("Maraudon")
    TestHolder, TestStatus, TestRoles = {}, nil, { party2 = "HEALER", party1 = "DAMAGER" }
    UnitGroupRolesAssigned = function(unit) return TestRoles[unit] or "NONE" end
    UnitClass = function(unit) return "Class", unit == "party1" and "PRIEST" or "MAGE" end
    local detailed, simple = UnitDetailedThreatSituation, UnitThreatSituation
    UnitDetailedThreatSituation = function(who, unit)
        if not TestHolder[unit] then return detailed(who, unit) end
        return Mock.secret("boolean", TestHolder[unit] == who and "yes" or "no"), Mock.secret("number", "status")
    end
    UnitThreatSituation = function(who, unit)
        if not TestHolder[unit] then return simple(who, unit) end
        if TestStatus then return TestStatus end
        return TestHolder[unit] == who and 3 or 0
    end
    local same = UnitIsUnit
    UnitIsUnit = function(a, b)
        if TestHolder[a] and b == "target" then return false end
        if a:find("^nameplate%dtarget$") then return Mock.secret("boolean", "same") end
        return same(a, b)
    end
    -- As the client: a hidden answer gives a hidden value, and so does a hidden value for "no".
    C_CurveUtil = { EvaluateColorValueFromBoolean = function(v, yes, no)
        if Mock.secretLabel(v) == "yes" then return Mock.secret("number", "yes") end
        if Mock.secretLabel(v) == "no" then return Mock.secret("number", Mock.secretLabel(no) or "no") end
        return v and yes or no
    end }
    Ready = { ["Judgement"] = true, ["Swift Judgement"] = true }
    Mock.addon.rotation.R.emergency.ready = function(name) return Ready[name] == true end
    C_Spell.GetSpellTexture = function(id)
        for name, entry in pairs(Mock.addon.rotation.R.book) do if entry.spell_id == id then return name end end
    end
"""


class PartyMarks(Plates):
    """The red and gold marks on enemies that attack the party, with every answer hidden as in a dungeon."""

    def fight(self, prelude=""):
        g = super().fight()
        g.lua.execute(HEALER + prelude)
        g.leave_combat()                                            # the healer is read once a pull
        g.advance(2)
        g.enter_combat()
        self.show_plates(3)
        g.lua.execute('Mock.addon.rotation.R.casts.seal_name = "Seal of Fury"')
        g.lua.execute('Mock.addon.rotation.R.casts.seal = GetTime() + 60')
        self.hold("player", "player", "player")
        return g

    def hold(self, *who):
        for i, unit in enumerate(who, 1):
            self.g.lua.execute(f"TestHolder.nameplate{i} = " + (f'"{unit}"' if unit else "nil"))
        self.g.advance(0.6)

    def drawn(self, kind="healer"):
        """What the client draws: plate -> the spell on its mark, for the marks whose hidden answer is yes."""
        found = self.g.lua.eval("""(function()
            local out = {}
            for unit, f in pairs(Mock.addon.rotation.R.partyMark.%s) do
                local alpha = f:GetAlpha()
                if f:IsShown() and (Mock.secretLabel(alpha) == "yes" or alpha == 1) then
                    local _, plate = f:GetPoint(1)
                    out[unit] = plate == Plates[unit] and (f.icon:IsShown() and f.icon.art:GetTexture() or "none") or "wrong plate"
                end
            end
            return out
        end)()""" % kind)
        return dict(found.items())

    def test_the_client_draws_the_mark_from_the_hidden_answer(self):
        g = self.fight()
        self.assertEqual(self.drawn(), {})
        self.hold("player", "party2", "party1")                     # party1 is not the healer
        self.assertEqual(self.drawn(), {"nameplate2": "Judgement"})
        self.assertEqual(self.drawn("others"), {"nameplate3": "Judgement"})
        self.hold("party2", "party2", "player")
        self.assertEqual(self.drawn(), {"nameplate1": "Judgement", "nameplate2": "Judgement"})
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate1")
        self.assertEqual(self.drawn(), {"nameplate2": "Judgement"})
        g.leave_combat()
        g.advance(1.1)
        self.assertEqual(self.drawn(), {})
        self.assertIsNone(g.secret_path(g.G.FPLRotationDB, "FPLRotationDB"))

    def test_the_icon_is_the_next_cast_that_brings_it_back(self):
        g = self.fight()
        g.lua.execute("Ready.Judgement = false")
        self.hold("player", "party2", "player")
        self.assertEqual(self.drawn(), {"nameplate2": "Swift Judgement"})
        g.lua.execute("Mock.addon.rotation.R.casts.seal = nil")
        g.advance(0.6)
        self.assertEqual(self.drawn(), {"nameplate2": "Seal of Fury"})
        g.lua.execute('Ready["Swift Judgement"] = false')
        self.hold("player", "party2", "party1")
        self.assertEqual(self.drawn(), {"nameplate2": "none"})
        self.assertEqual(self.drawn("others"), {})                  # gold only while a Judgement is ready

    def test_a_first_mark_without_a_ready_judgement_has_no_empty_icon(self):
        self.fight("Ready = {}")
        self.hold("player", "party2", "player")
        self.assertEqual(self.drawn(), {"nameplate2": "none"})
        self.assertFalse(self.g.lua.eval("Mock.addon.rotation.R.partyMark.healer.nameplate2.icon:IsShown()"))

    def test_the_only_priest_heals_when_nobody_has_the_role(self):
        self.fight("TestRoles = {}")
        self.hold("party1", "party2", "player")
        self.assertEqual(self.drawn(), {"nameplate1": "Judgement"})

    def test_without_a_known_healer_every_mark_is_gold(self):
        self.fight('TestRoles = {}; UnitClass = function() return "Class", "MAGE" end')
        self.hold("party1", "party2", "player")
        self.assertEqual(self.drawn(), {})
        self.assertEqual(self.drawn("others"), {"nameplate1": "Judgement", "nameplate2": "Judgement"})
        self.assertIsNone(self.g.ns.rotation.R.pull.loose)

    def test_a_client_without_the_drawing_calls_shows_no_mark(self):
        self.fight("""
            C_CurveUtil = nil
            local create = CreateFrame
            CreateFrame = function(...)
                local f = create(...)
                f.SetAlphaFromBoolean = function() error("no such method") end
                return f
            end
        """)
        self.hold("party1", "party2", "player")
        self.assertEqual((self.drawn(), self.drawn("others")), ({}, {}))

    def test_the_switch_and_the_hidden_panel_take_the_marks_away(self):
        g = self.fight()
        self.hold("player", "party2", "player")
        g.lua.execute("FPLRotationDB.settings.target_mark = false")
        self.hold("player", "party2", "player")
        self.assertEqual(self.drawn(), {})
        g.lua.execute("FPLRotationDB.settings.target_mark = true")
        self.hold("player", "party2", "player")
        self.assertEqual(self.drawn(), {"nameplate2": "Judgement"})
        g.slash("/fpl rotation hide")
        self.assertEqual(self.drawn(), {})

    def test_the_note_counts_the_healers_enemies_when_the_status_is_readable(self):
        g = self.fight()
        R = g.ns.rotation.R
        self.hold("player", "party1", "player")                     # another member's enemy is no note in a dungeon
        self.assertIsNone(R.pull.loose)
        self.hold("player", "party2", "party2")
        self.assertEqual((R.pull.loose, R.pull.looseHealer), (2, True))
        self.assertIsNone(self.marked())                            # no gold mark beside the red ones

    def test_a_status_that_says_on_you_for_every_enemy_gives_no_note(self):
        self.fight("TestStatus = 3")
        self.hold("player", "party2", "party2")
        self.assertIsNone(self.g.ns.rotation.R.pull.loose)
        self.assertEqual(self.drawn(), {"nameplate2": "Judgement", "nameplate3": "Judgement"})


if __name__ == "__main__":
    unittest.main()
