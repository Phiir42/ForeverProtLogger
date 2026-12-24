"""Hammer of Justice in blue while an enemy in reach casts (StunCue.lua), in the mock.

The mock has no nameplates, enemy casts or spell ranges, so SETUP adds them. Whether Forever gives a plain range and power
type for a nameplate in a dungeon is recorded with each pull (reads: stun_range, stun_power), and what the cue looks like
there is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import unittest

from harness import Game

SETUP = """
    Mock.allowSyntheticEvents()
    R = Mock.addon.rotation.R
    R.sample = function() end
    offered = nil
    Mock.addon.rotationView.offer = function(key, cue) if key == "stun caster" then offered = cue end end
    R.book["Hammer of Justice"] = { spell_id = 5589, rank = 3 }
    ready, range, power, most, units = true, {}, {}, {}, {}
    R.emergency.ready = function() return ready end
    C_Spell.IsSpellInRange = function(id, unit) if range[unit] == nil then return true end return range[unit] end
    C_Spell.IsSpellUsable = function() return usable ~= false, usable == false end
    UnitCanAttack = function(_, unit) return unit ~= "nameplate9" end
    UnitPowerType = function(unit) return power[unit] or 0 end
    UnitPowerMax = function(unit) return most[unit] or 900 end
    UnitClassification = function() return "elite" end
    UnitExists = function(unit) return units[unit] ~= nil end
    UnitIsUnit = function() return Mock.secret("boolean", "same") end        -- as a dungeon may answer
    plates = {}
    for i = 1, 4 do plates["nameplate" .. i] = CreateFrame("Frame", nil, UIParent) end
    C_NamePlate = { GetNamePlateForUnit = function(unit) return plates[units[unit] or unit] end }
    lit = {}
    button = CreateFrame("Button", nil, UIParent)
    R.buttonMap = function() return { ["Hammer of Justice"] = { button } } end
    R.light = function(b, owner, kind) if owner == "stun" then lit[b] = kind end end
"""


class StunCue(unittest.TestCase):
    def setUp(self):
        self.g = g = Game(unverified=True).login()
        g.lua.execute(SETUP)
        g.enter_combat()

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def cast(self, unit, event="START"):
        self.g.fire("UNIT_SPELLCAST_" + event, unit, "cast", 1)

    def says(self):
        cue = self.g.G.offered
        return cue.sub if cue else None

    def marked(self):
        return self.g.lua.eval("""(function()
            local f = R.stunCue.frame
            if not f or not f:IsShown() then return nil end
            local _, plate = f:GetPoint(1)
            for unit, p in pairs(plates) do if p == plate then return unit end end
        end)()""")

    def test_a_cast_shows_the_stun_until_it_ends(self):
        self.assertIsNone(self.says())
        self.cast("nameplate2")
        self.assertEqual(self.says(), "Marked enemy is casting")
        self.assertEqual((self.g.G.offered.kind, self.g.G.offered.title), ("blue", "Hammer of Justice"))
        self.assertEqual(self.marked(), "nameplate2")
        self.assertEqual(self.g.lua.eval("lit[button]"), "blue")
        self.cast("nameplate2", "STOP")
        self.assertIsNone(self.says())
        self.assertIsNone(self.marked())
        self.assertIsNone(self.g.lua.eval("lit[button]"))

    def test_your_target_goes_first_then_the_newest_cast(self):
        self.g.lua.execute('units.target = "nameplate1"')
        self.cast("nameplate2")
        self.g.advance(0.5)
        self.cast("nameplate3")
        self.assertEqual(self.marked(), "nameplate3")
        self.cast("nameplate1")
        self.assertEqual((self.says(), self.marked()), ("Your target is casting", "nameplate1"))
        self.cast("nameplate1", "INTERRUPTED")
        self.assertEqual(self.marked(), "nameplate3")

    def test_changing_to_the_marked_enemy_makes_it_your_target(self):
        self.cast("nameplate2")
        self.g.lua.execute('units.target = "nameplate2"')
        self.g.fire("PLAYER_TARGET_CHANGED")
        self.assertEqual((self.says(), self.marked()), ("Your target is casting", "nameplate2"))

    def test_nothing_shows_when_the_stun_cannot_land(self):
        for name, state in (("cooling down", "ready = false"), ("too little mana", "usable = false"),
                            ("out of range", "range.nameplate2 = false"), ("rage", "power.nameplate2 = 1"),
                            ("no mana bar", "most.nameplate2 = 0"), ("not learned", 'R.book["Hammer of Justice"] = nil'),
                            ("turned off", "FPLRotationDB.settings.stun_cue = false")):
            with self.subTest(state=name):
                self.setUp()
                self.g.lua.execute(state)
                self.cast("nameplate2")
                self.assertIsNone(self.says())
        self.cast("nameplate9")                                     # a party member
        self.assertIsNone(self.says())

    def test_a_hidden_range_and_power_type_still_show_it(self):
        self.g.lua.execute("""
            range.nameplate2 = Mock.secret("boolean", "range")
            UnitPowerType = function() return Mock.secret("number", "power"), "x" end
        """)
        self.cast("nameplate2")
        self.assertEqual(self.marked(), "nameplate2")

    def test_a_boss_gets_no_cue_and_the_enemies_beside_it_do(self):
        self.g.lua.execute('R.pull.boss = true')
        self.cast("nameplate2")
        self.assertIsNone(self.says())                              # nothing says which enemy is the boss
        self.g.lua.execute('units.boss1 = "nameplate1"')
        self.cast("nameplate1")
        self.assertEqual(self.marked(), "nameplate2")
        self.cast("nameplate2", "STOP")
        self.assertIsNone(self.says())

    def test_it_leaves_with_the_cooldown_the_nameplate_the_reach_and_the_pull(self):
        for name, act in (("cooldown", lambda: (self.g.lua.execute("ready = false"), self.g.fire("SPELL_UPDATE_COOLDOWN"))),
                          ("nameplate", lambda: self.g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate2")),
                          ("reach", lambda: self.g.lua.execute("range.nameplate2 = false; R.stunCue.tick(GetTime())")),
                          ("no end seen", lambda: (self.g.advance(5.1), self.g.lua.execute("R.stunCue.tick(GetTime())"))),
                          ("pull", lambda: self.g.leave_combat())):
            with self.subTest(left=name):
                self.setUp()
                self.cast("nameplate2")
                self.assertEqual(self.marked(), "nameplate2")
                act()
                self.assertIsNone(self.says())
                self.assertIsNone(self.marked())

    def test_casts_outside_a_pull_and_hidden_units_are_ignored(self):
        self.g.lua.execute('hiddenUnit = Mock.secret("string", "unit")')
        self.cast(self.g.G.hiddenUnit)
        self.cast("party1")
        self.assertIsNone(self.says())
        self.g.leave_combat()
        self.cast("nameplate2")
        self.assertIsNone(self.says())

    def test_the_pulls_row_holds_the_time_the_cue_was_up(self):
        self.cast("nameplate2")
        self.g.advance(1)
        self.cast("nameplate2", "STOP")
        self.g.advance(3)
        self.g.leave_combat()
        rows = self.g.G.FPLRotationDB.cues
        row = (rows.world or rows.dungeon)[1]
        self.assertIsNotNone(row.cues["stun caster"])


if __name__ == "__main__":
    unittest.main()
