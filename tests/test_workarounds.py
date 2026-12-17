"""The workaround checks (addon/ForeverProtLogger/Workarounds.lua) in the mock client.

The mock has none of the curve, percent-with-curve, duration-object or aura-sound calls, so these tests cover how
the file records a missing call, a hidden answer, a plain answer and an error, and what it counts in a pull. What
the Forever client answers is what the saved FPLRotationDB.workarounds shows after a pull in game.
"""
import unittest

from harness import Game, to_py


class Workarounds(unittest.TestCase):
    def setUp(self):
        self.g = Game().login()
        self.r = self.g.ns.rotation.R
        self.w = self.r.workarounds

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def saved(self):
        return to_py(self.g.G.FPLRotationDB.workarounds)

    def test_command_saves_an_idle_read_and_prints_it(self):
        out = self.g.slash("/fpl rotation workarounds")
        saved = self.saved()["idle_world"]
        self.assertFalse(saved["combat"])
        results = saved["results"]
        self.assertIn("cooldowns", results)
        self.assertIn("isActive=boolean false", results["cooldowns"]["Judgement"]["info"])
        self.assertEqual(results["cooldowns"]["Judgement"]["duration_object"], "missing")
        self.assertEqual(results["curve"], "missing")
        self.assertEqual(results["mana_marker"], "missing")
        self.assertTrue(any("Saved as workarounds.idle_world" in line for line in out))
        self.assertTrue(any("cooldowns.gcd.info: " in line for line in out), out)

    def test_other_rotation_commands_still_reach_rotation(self):
        out = self.g.slash("/fpl rotation test")
        self.assertTrue(any("Saved as idle_world" in line for line in out), out)

    def test_answers_are_described_without_reading_hidden_values(self):
        g = self.g
        g.lua.execute("""
            C_Spell.IsSpellUsable = function() return false, Mock.secret("boolean", "short") end
            C_UnitAuras.GetPlayerAuraBySpellID = function(id)
                if id == Mock.addon.rotation.R.book["Seal of Fury"].spell_id then
                    return { name = Mock.secret("string", "name"), spellId = id }
                end
            end
            C_Spell.GetSpellCooldown = function()
                return { startTime = Mock.secret("number", "start"), duration = Mock.secret("number", "length"),
                         isActive = true, isOnGCD = false }
            end
            C_AssistedCombat = { GetNextCastSpell = function() error("blocked") end }
        """)
        results = to_py(self.w.read())["results"]
        self.assertEqual(results["hammer_usable"], "boolean false / secret boolean")
        self.assertEqual(results["seal_auras"]["Seal of Fury"], "table {name=secret string, spellId=number %d}"
                         % self.r.book["Seal of Fury"].spell_id)
        self.assertEqual(results["seal_auras"]["Seal of Light"], "nil")
        self.assertEqual(results["cooldowns"]["gcd"]["info"],
                         "table {duration=secret number, isActive=boolean true, isOnGCD=boolean false, "
                         "startTime=secret number}")
        self.assertTrue(results["assisted_next"].startswith("error: "))

    def test_curve_result_is_applied_to_the_marker(self):
        g = self.g
        g.lua.execute("""
            local curve = { points = {} }
            function curve:SetType(t) self.kind = t end
            function curve:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
            C_CurveUtil = { CreateColorCurve = function() return curve end }
            Enum.LuaCurveType = { Step = 1 }
            testCurve = curve
            local color = { GetRGBA = function() return 1, 0.15, 0.15, Mock.secret("number", "alpha") end }
            function UnitPowerPercent(unit, power, unmodified, c)
                if c then return color end
                return Mock.secret("number", "percent")
            end
            function UnitHealthPercent() error("no target") end
        """)
        results = to_py(self.w.read())["results"]
        self.assertEqual(results["curve"], "built")
        self.assertEqual(results["mana_percent"], "secret number")
        self.assertEqual(results["mana_marker"], "applied")
        self.assertTrue(results["health_marker"].startswith("error: "))
        self.assertEqual(g.lua.eval("testCurve.kind"), 1)
        self.assertEqual(g.lua.eval("testCurve.points[2][1]"), self.w.LOW_MANA)
        self.assertFalse(self.w.marker.IsShown(self.w.marker))
        out = g.slash("/fpl rotation marker")
        self.assertTrue(self.w.marker.IsShown(self.w.marker))
        self.assertIn("Markers shown", out[-1])
        g.slash("/fpl rotation marker")
        self.assertFalse(self.w.marker.IsShown(self.w.marker))

    def test_pull_counts_events_and_saves_a_combat_read(self):
        g = self.g
        g.lua.execute("""
            ERR_OUT_OF_MANA = "Not enough mana"
            hammerLow = false
            C_Spell.IsSpellUsable = function() return hammerLow, false end
            C_Spell.IsSpellInRange = function() return not hammerLow end
        """)
        g.lua.execute('Mock.allowEvents({ "UI_ERROR_MESSAGE", "UNIT_DIED" })')
        g.setTarget({})
        g.enter_combat()
        g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        g.fire("UI_ERROR_MESSAGE", 51, "Not enough mana")
        g.fire("UI_ERROR_MESSAGE", 50, "Out of range")
        g.fire("UNIT_DIED", "Creature-0-1-2-3-4-5")
        g.advance(4)
        g.lua.execute("hammerLow = true")
        g.advance(2)
        g.leave_combat()
        saved = self.saved()
        self.assertIn("combat_world", saved)
        self.assertTrue(saved["combat_world"]["combat"])
        ev = saved["events_world"]
        self.assertEqual(ev["power_events"], 2)
        self.assertEqual(ev["no_mana_errors"], 1)
        self.assertEqual(ev["died_events"], 1)
        self.assertEqual(ev["read"], "combat_world")
        answers = [flip["answer"] for flip in ev["hammer"]]
        self.assertEqual(answers, ["boolean false / boolean false", "boolean true / boolean false"])
        self.assertGreaterEqual(ev["hammer"][1]["at"], 4)
        # The target left melee range as it fell under 20%: the fleeing sign.
        self.assertEqual([flip["answer"] for flip in ev["reach"]], ["boolean true", "boolean false"])
        # Nothing is counted between pulls.
        g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        self.assertEqual(self.saved()["events_world"]["power_events"], 2)

    def test_identity_reads_record_hidden_and_plain_answers(self):
        # Inside a dungeon a mob's name, GUID and kind are hidden (Blizzard 12.0 API notes). Each other read that
        # could tell mobs apart is recorded as plain or hidden; the last 30 targets of each place are kept.
        g = self.g
        g.lua.execute("""
            UnitName = function() return Mock.secret("string", "name") end
            UnitCreatureType = function() return Mock.secret("string", "type") end
            UnitClass = function() return "Warrior", "WARRIOR", 1 end
            UnitPowerType = function() return 1, "RAGE" end
            GetRaidTargetIndex = function() return 8 end
            C_Spell.IsSpellInRange = function() return nil end
            UnitIsBossMob = nil
            Mock.allowEvents({ "UNIT_SPELLCAST_START" })
        """)
        for _ in range(32):
            g.setTarget({})
        saved = self.saved()
        self.assertEqual(len(saved["targets_world"]), 30)
        t = saved["target_world"]
        self.assertEqual(t["name"], "secret string")
        self.assertEqual(t["creature_type"], "secret string")
        self.assertEqual(t["class"], "string Warrior / string WARRIOR")
        self.assertEqual(t["power_type"], "number 1 / string RAGE")
        self.assertEqual(t["raid_marker"], "number 8")
        self.assertEqual(t["boss_mob"], "missing")
        self.assertEqual(t["spells"]["Exorcism"]["range"], "nil")
        self.assertIn("subzone", t["where"])
        g.enter_combat()
        g.fire("UNIT_SPELLCAST_START", "nameplate2", "Cast-1", 9053)
        g.fire("UNIT_SPELLCAST_START", "player", "Cast-2", 20271)
        g.advance(4)
        g.leave_combat()
        ev = self.saved()["events_world"]
        self.assertEqual((ev["plate_casts"], ev["plate_cast_unit"], ev["plate_cast_spell"]),
                         (1, "nameplate2", "number 9053"))
        self.assertIn("where", self.saved()["combat_world"]["results"])

    def test_off_stops_the_checks_in_pulls(self):
        g = self.g
        g.slash("/fpl rotation workarounds off")
        g.setTarget({})
        g.enter_combat()
        g.advance(5)
        g.leave_combat()
        saved = self.saved()
        self.assertNotIn("combat_world", saved)
        self.assertNotIn("events_world", saved)
        g.slash("/fpl rotation workarounds on")
        g.enter_combat()
        g.advance(5)
        g.leave_combat()
        self.assertIn("events_world", self.saved())

    def test_seal_sound_reports_what_the_client_answers(self):
        g = self.g
        out = g.slash("/fpl rotation sealsound")
        self.assertIn("no seal cast seen yet", out[-1])
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-1", self.r.book["Seal of Fury"].spell_id)
        out = g.slash("/fpl rotation sealsound")
        self.assertIn("missing", out[-1])
        g.lua.execute("""
            Enum.UnitAuraSoundTrigger = { Added = 0, ApplicationsIncreased = 1, Removed = 2 }
            C_UnitAuras.AddAuraSound = function(trigger, sound) soundAsked = { trigger, sound.spellID }; return 7 end
        """)
        out = g.slash("/fpl rotation sealsound")
        self.assertIn("number 7", out[-1])
        self.assertEqual(g.lua.eval("soundAsked[1]"), 2)
        self.assertEqual(g.lua.eval("soundAsked[2]"), self.r.book["Seal of Fury"].spell_id)


if __name__ == "__main__":
    unittest.main()
