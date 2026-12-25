"""The emergency cues (addon/ForeverProtLogger/Emergency.lua) in the mock client.

The mock has no color curves and no percent-with-curve call, so each test installs a curve that remembers its share
and a UnitHealthPercent that evaluates it on a health share the test sets. Whether the Forever client draws the cue
under the share is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import unittest

from harness import Game

SETUP = """
    -- The file registered its events at load, before the test allowed them.
    Mock.allowSyntheticEvents()
    -- Login built no curves, as the mock had none then.
    for k in pairs(Mock.addon.rotation.R.emergency.curves) do Mock.addon.rotation.R.emergency.curves[k] = nil end
    local ev = Mock.addon.rotation.R.emergency.events
    ev:RegisterUnitEvent("UNIT_HEALTH", "player")
    for _, e in ipairs({ "SPELL_UPDATE_COOLDOWN", "GROUP_ROSTER_UPDATE" }) do ev:RegisterEvent(e) end
    C_CurveUtil = { CreateColorCurve = function()
        local c = { points = {} }
        function c:SetType(t) self.kind = t end
        function c:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
        return c
    end }
    Enum.LuaCurveType = { Step = 1 }
    testHealth = 1.0
    function UnitHealthPercent(unit, usePredicted, curve)
        -- Step curve: the color of the last point at or below the value.
        local pick = curve.points[1][2]
        for _, p in ipairs(curve.points) do if testHealth >= p[1] then pick = p[2] end end
        return pick
    end
    cooling = {}
    C_Spell.GetSpellCooldown = function(id)
        return { startTime = 0, duration = cooling[id] and 60 or 0, isActive = cooling[id] == true, isOnGCD = false }
    end
    inGroup = false
    function IsInGroup() return inGroup end
    -- What the panel is given (RotationFrame.lua: V.offer and V.recolor).
    offered = {}
    Mock.addon.rotationView.offer = function(key, cue) offered[key] = cue end
    Mock.addon.rotationView.recolor = function(key, color, white) offered[key].color = color end
    testButtons = {}
    local function button(name)
        local b = CreateFrame("Button", nil, UIParent)
        b:SetFrameLevel(5)
        testButtons[name] = b
        return { b }
    end
    local map = { ["Templar's Bulwark"] = button("Templar's Bulwark"), ["Lay on Hands"] = button("Lay on Hands"),
                  ["Holy Light"] = button("Holy Light") }
    Mock.addon.rotation.R.buttonMap = function() return map end
    function alphaOf(name)
        return redOf(testButtons[name])
    end
    -- The alpha of the red highlight over a button, 0 without one.
    function redOf(button)
        local g = Mock.addon.rotation.R.glows[button]
        local red = g and g:IsShown() and g.layers.red
        if not (red and red:IsShown()) then return 0 end
        return Mock.F.state[red.tex].vertex[4]
    end
    -- The alpha of the panel's row for the spell, 0 without one.
    function rowOf(name)
        local cue = offered["emergency " .. name]
        return cue and cue.color.a or 0
    end
"""


class EmergencyCues(unittest.TestCase):
    def setUp(self):
        self.g = Game().login()
        self.g.lua.execute(SETUP)
        self.e = self.g.ns.rotation.R.emergency
        self.g.lua.execute("""Mock.addon.rotation.R.emergency.events:RegisterEvent("PLAYER_REGEN_DISABLED")""")
        self.g.enter_combat()

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def health(self, share):
        self.g.lua.execute("testHealth = %r" % share)
        self.g.fire("UNIT_HEALTH", "player")

    def alpha(self, name):
        return self.g.lua.eval('alphaOf("%s")' % name)

    def cool(self, name, on=True):
        sid = self.g.ns.rotation.R.book[name].spell_id
        self.g.lua.execute("cooling[%d] = %s" % (sid, "true" if on else "nil"))
        self.g.fire("SPELL_UPDATE_COOLDOWN")

    def test_cues_show_under_each_share(self):
        self.health(0.8)
        self.assertEqual(self.alpha("Templar's Bulwark"), 0)
        self.health(0.65)
        self.assertEqual(self.alpha("Templar's Bulwark"), 1)       # Bulwark at 70%
        self.health(0.45)
        self.assertEqual(self.alpha("Templar's Bulwark"), 1)
        self.assertEqual(self.alpha("Lay on Hands"), 0)
        self.health(0.15)
        self.assertEqual(self.alpha("Lay on Hands"), 1)

    def test_the_panel_shows_the_same_cues_with_the_most_urgent_first(self):
        self.health(0.65)
        row = self.g.lua.eval
        self.assertEqual(row("""rowOf("Templar's Bulwark")"""), 1)
        self.assertEqual(row("""rowOf("Lay on Hands")"""), 0)
        self.health(0.15)
        self.assertEqual(row("""rowOf("Lay on Hands")"""), 1)
        self.assertEqual(row("""offered["emergency Lay on Hands"].kind"""), "red")
        self.assertEqual(row("""offered["emergency Lay on Hands"].sub"""), "Health under 20%")
        self.assertTrue(row("""offered["emergency Lay on Hands"].order < offered["emergency Templar's Bulwark"].order"""))
        self.cool("Lay on Hands")
        self.assertIsNone(row("""offered["emergency Lay on Hands"]"""))

    def test_nothing_shows_outside_a_pull(self):
        self.health(0.3)
        self.assertEqual(self.alpha("Templar's Bulwark"), 1)
        self.g.leave_combat()
        self.assertEqual(self.alpha("Templar's Bulwark"), 0)
        self.assertEqual(len(dict(self.g.G.offered.items())), 0)

    def test_red_hides_a_gold_highlight_only_while_it_shows(self):
        self.health(0.9)
        self.g.lua.execute("""
            button = testButtons["Templar's Bulwark"]
            Mock.addon.rotation.R.light(button, "advice", "gold")
            function gold() return Mock.F.state[Mock.addon.rotation.R.glows[button].layers.gold.tex].vertex[4] end
        """)
        self.assertEqual((self.alpha("Templar's Bulwark"), self.g.lua.eval("gold()")), (0, 1))
        self.health(0.5)
        self.assertEqual((self.alpha("Templar's Bulwark"), self.g.lua.eval("gold()")), (1, 0))

    def test_holy_light_waits_for_bulwark_and_lay_on_hands(self):
        self.health(0.4)
        self.assertEqual(self.alpha("Holy Light"), 0)
        self.cool("Templar's Bulwark")
        self.cool("Lay on Hands")
        self.health(0.4)
        self.assertEqual(self.alpha("Holy Light"), 1)
        self.assertEqual(self.alpha("Templar's Bulwark"), 0)
        self.g.lua.execute("inGroup = true")
        self.g.fire("GROUP_ROSTER_UPDATE")
        self.assertEqual(self.alpha("Holy Light"), 0)

    def test_forbearance_from_own_cast_clears_bulwark(self):
        self.health(0.3)
        self.assertEqual(self.alpha("Templar's Bulwark"), 1)
        sid = self.g.ns.rotation.R.book["Templar's Bulwark"].spell_id
        self.g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-a", sid)
        self.assertEqual(self.alpha("Templar's Bulwark"), 0)
        self.assertGreater(self.e.forbearanceUntil, 0)

    def test_setting_off_clears_cues(self):
        self.health(0.3)
        self.g.slash("/fpl rotation emergency")
        self.assertEqual(self.alpha("Templar's Bulwark"), 0)
        self.g.slash("/fpl rotation emergency")
        self.assertEqual(self.alpha("Templar's Bulwark"), 1)

    def test_the_recorder_hears_which_cues_a_button_carries(self):
        self.g.lua.execute("""
            armed = {}
            Mock.addon.rotation.R.cue = function(key, on) armed[key] = on end
        """)
        self.e.refresh()
        armed = dict(self.g.G.armed.items())
        # Divine Shield waits for Lay on Hands and Holy Light for both others.
        self.assertEqual(armed, {"armed Templar's Bulwark": True, "armed Lay on Hands": True,
                                 "armed Divine Shield": False, "armed Holy Light": False})
        # Ready but on no button: the panel still shows it, and with the panel hidden the player can't have seen it.
        self.g.lua.execute("""Mock.addon.rotation.R.buttonMap()["Lay on Hands"] = nil""")
        self.e.refresh()
        self.assertTrue(self.g.G.armed["armed Lay on Hands"])
        self.g.slash("/fpl rotation hide")
        self.e.refresh()
        self.assertFalse(self.g.G.armed["armed Lay on Hands"])

    def pull_as_in_a_dungeon(self):
        """Cooldown times hidden, and isOnGCD right only while the client answers SPELL_UPDATE_COOLDOWN, as Blizzard's
        documentation of the field says. ENDS holds the end of each spell's own cooldown, GCD that of the global one."""
        self.g.lua.execute("""
            ENDS, GCD, answering = {}, 0, false
            C_Spell.GetSpellCooldown = function(id)
                local own = (ENDS[id] or 0) > GetTime()
                return { startTime = Mock.secret("number", "start"), duration = Mock.secret("number", "duration"),
                         isActive = own or GCD > GetTime(), isOnGCD = answering and not own and GCD > GetTime() or false }
            end
        """)
        self.cooldown_event()
        self.health(0.15)

    def cooldown_event(self):
        self.g.lua.execute("answering = true")
        self.g.fire("SPELL_UPDATE_COOLDOWN")
        self.g.lua.execute("answering = false")

    def test_your_own_casts_do_not_hide_a_due_cue(self):
        self.pull_as_in_a_dungeon()
        self.assertEqual(self.alpha("Lay on Hands"), 1)
        strike = self.g.ns.rotation.R.book["Holy Strike"].spell_id
        for first in ("event", "cast"):                             # the client may send either first
            with self.subTest(first=first):
                self.g.lua.execute("GCD = GetTime() + 1.5")
                if first == "event":
                    self.cooldown_event()
                self.g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-a", strike)
                self.assertEqual(self.alpha("Lay on Hands"), 1)
                self.assertEqual(self.alpha("Templar's Bulwark"), 1)
                self.g.fire("GROUP_ROSTER_UPDATE")
                self.assertEqual(self.alpha("Lay on Hands"), 1)
                self.g.advance(2)
        self.assertEqual(self.g.ns.rotation.R.pull.reads.gcd_between_events, "false")
        # Your own Lay on Hands does take the cue away, before the client reports its cooldown and after.
        hands = self.g.ns.rotation.R.book["Lay on Hands"].spell_id
        self.g.lua.execute("GCD = GetTime() + 1.5; ENDS[%d] = GetTime() + 1200" % hands)
        self.g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-b", hands)
        self.assertEqual(self.alpha("Lay on Hands"), 0)
        self.cooldown_event()
        self.assertEqual(self.alpha("Lay on Hands"), 0)
        self.g.fire("GROUP_ROSTER_UPDATE")
        self.assertEqual(self.alpha("Lay on Hands"), 0)

    def test_a_cooldown_that_ends_without_an_event_brings_the_cue_back(self):
        self.pull_as_in_a_dungeon()
        hands = self.g.ns.rotation.R.book["Lay on Hands"].spell_id
        self.g.lua.execute("ENDS[%d] = GetTime() + 5" % hands)
        self.cooldown_event()
        self.assertEqual(self.alpha("Lay on Hands"), 0)
        self.g.advance(4)
        self.g.ns.rotation.R.sample()
        self.assertEqual(self.alpha("Lay on Hands"), 0)
        self.g.advance(1.5)
        self.g.ns.rotation.R.sample()
        self.assertEqual(self.alpha("Lay on Hands"), 1)


if __name__ == "__main__":
    unittest.main()
