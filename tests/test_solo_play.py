"""The order for playing alone or beside one priest outdoors (RotationSolo.lua) in the mock: when the panel takes it, what stays as installed, and the
spells that the client shows only above a share of your hidden mana.

The mock has no curves, so SETUP adds them. Whether the Forever client draws the cue above the share is an in-game check
(workflow/IN_GAME_CHECKS.md)."""
import os
import unittest

from harness import ADDON_DIR, Game
from test_rotation_display import CORE_FILES, HIDDEN_COOLDOWNS, ROTATION, Base

EXTRA = [os.path.join(ADDON_DIR, f) for f in ("Workarounds.lua", "UIGlyphs.lua", "Emergency.lua", "RotationFrame.lua")]
CRUSADER, FURY = "Seal of the Crusader", "Seal of Fury"

SETUP = """
    Mock.allowSyntheticEvents()
    R = Mock.addon.rotation.R
    R.soloPlay.events:RegisterEvent("UNIT_POWER_UPDATE")
    C_CurveUtil = { CreateColorCurve = function()
        local c = { points = {} }
        function c:SetType(t) end
        function c:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
        return c
    end }
    Enum.LuaCurveType = { Step = 1 }
    manaShare, healthShare = 1, 1
    local function pick(curve, at)
        local color = curve.points[1][2]
        for _, p in ipairs(curve.points) do if at >= p[1] then color = p[2] end end
        return color
    end
    function UnitPowerPercent(_, _, _, curve) return pick(curve, manaShare) end
    function UnitHealthPercent(_, _, curve) return pick(curve, healthShare) end
    UnitPower = function() return Mock.secret("number", "mana") end
    UnitPowerMax = function() return 1000 end
    UnitHealth = function() return Mock.secret("number", "health") end
    UnitHealthMax = function() return Mock.secret("number", "health max") end
    inGroup, inRaid = false, false
    IsInGroup = function() return inGroup end
    IsInRaid = function() return inRaid end
    low = false                                       -- the target is under 20% health
    local hammer = C_Spell.GetSpellInfo("Hammer of Wrath").spellID
    C_Spell.IsSpellUsable = function(id) return id ~= hammer or low, false end
    R.d.spells.Consecration.cost = 120
    -- The count of enemies is what the test says.
    R.sample = function() if R.pull then R.pull.attackers, R.pull.uncertain = enemies, unsure end end
    enemies = 1
    target = { class = "normal", level = 48 }
    UnitClassification = function() return target.class end
    local level = UnitLevel
    UnitLevel = function(unit) if unit == "target" then return target.level end return 48 end
    button = CreateFrame("Button", nil, UIParent)
    R.buttonMap = function() return {} end
    function coverAlpha()
        local ui = Mock.addon.rotationView.ui
        return ui.cover:IsShown() and Mock.F.state[ui.coverIcon].vertex[4] or 0
    end
"""


# One priest is in the party, in the open world.
PARTY = """
    inGroup, inRaid, members, partner = true, false, 1, "PRIEST"
    R.soloPlay.events:RegisterEvent("GROUP_ROSTER_UPDATE")
    GetNumSubgroupMembers = function() return members end
    ownClass = ownClass or UnitClass
    UnitClass = function(unit) if unit == "party1" then return "", partner end return ownClass(unit) end
"""


class Panel(Base):
    def begin(self, change=""):
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION, *EXTRA])
        self.install()
        self.g.login()
        self.g.lua.execute(SETUP + HIDDEN_COOLDOWNS + change)
        self.g.setTarget({})
        self.R = self.g.ns.rotation.R
        return self.g

    def tearDown(self):
        self.assertEqual(self.g.errors, [])
        self.assertIsNone(self.R.error)
        self.assertIsNone(self.R.view_error)

    def draw(self):
        self.R.dirty = True
        self.g.advance(0.3 if self.R.pull else 1.1)
        return self.g.ns.rotationView.state

    def shown(self):
        """(the action, the action drawn over it when the client says so, the header)"""
        st, ui = self.draw(), self.g.ns.rotationView.ui
        return st.name, st.costly, ui.header.GetText(ui.header)

    def mana(self, share):
        self.g.lua.execute("manaShare = %r" % share)
        self.g.fire("UNIT_POWER_UPDATE", "player", "MANA")
        return self.g.lua.eval("coverAlpha()")

    def spend(self, *names):
        for name in names:
            self.cast(name)

    def idle(self):
        """A pull in which every ability of the order but the costly two has been used."""
        self.g.enter_combat()
        self.spend(CRUSADER, "Judgement", FURY, "Swift Judgement", "Holy Shield", "Holy Strike")


class Solo(Panel):
    def test_the_whole_order_alone(self):
        self.begin()
        self.assertEqual(self.shown(), (CRUSADER, None, "SOLO"))
        self.cast(CRUSADER)
        self.g.enter_combat()
        seen = []
        for _ in range(5):
            seen.append(self.shown()[0])
            self.cast(seen[-1])
        # Judging Crusader again adds nothing, so Swift Judgement waits for Seal of Fury.
        self.assertEqual(seen, ["Judgement", "Holy Shield", "Holy Strike", FURY, "Swift Judgement"])
        self.assertEqual(self.shown(), ("Wait", "Consecration", "SOLO"))
        self.assertEqual(self.g.ns.rotationView.state.goal, "DEAL DAMAGE")

    def test_consecration_shows_only_above_its_share_of_mana(self):
        self.begin()
        self.idle()
        self.assertEqual(self.shown()[1], "Consecration")
        ui = self.g.ns.rotationView.ui
        share = self.R.soloPlay.LEAVE["1 attacker"] + 0.12            # 120 of 1,000 mana
        self.assertEqual(ui.coverSub.GetText(ui.coverSub), f"Mana above {share:.0%}")
        self.assertEqual([self.mana(x) for x in (1, share + .01, share - .01, .1)], [1, 1, 0, 0])
        self.cast("Consecration")
        self.assertEqual(self.shown(), ("Wait", None, "SOLO"))
        self.assertEqual(self.mana(1), 0)

    def test_hammer_of_wrath_is_for_one_enemy_under_20_percent(self):
        self.begin()
        self.idle()
        self.cast("Consecration")
        self.assertIsNone(self.shown()[1])
        self.g.lua.execute("low = true")
        self.assertEqual(self.shown()[1], "Hammer of Wrath")
        self.g.lua.execute("enemies = 3")
        self.assertEqual(self.shown(), ("Wait", None, "SOLO"))

    def test_exorcism_waits_for_mana_like_the_other_costly_spells(self):
        self.begin('''
            UnitCreatureType = function() return "Undead" end
            R.d.spells.Exorcism = { spell_id = 10312, cooldown = 15, gcd = true, cost = 250 }
            for _, p in pairs(R.d.solo) do p.exorcism = "early" end
        ''')
        self.g.enter_combat()
        self.spend(CRUSADER)
        self.assertEqual(self.shown()[0], "Judgement")
        self.spend("Judgement", FURY, "Swift Judgement", "Holy Shield", "Holy Strike")
        self.assertEqual(self.shown(), ("Wait", "Exorcism", "SOLO"))
        self.assertEqual([self.mana(x) for x in (.66, .64)], [1, 0])

    def test_the_button_lights_up_with_the_mana_only(self):
        self.begin("""
            local ground = C_Spell.GetSpellInfo("Consecration").spellID
            EABButton1 = CreateFrame("Button", "EABButton1", UIParent)
            EABButton1:SetAttribute("action", 1)
            GetActionInfo = function(slot) if slot == 1 then return "spell", ground end end
            R.slots_changed, R.bars_changed = true, true
            function lit()
                local g = R.glows[EABButton1]
                local layer = g and g:IsShown() and g.layers.gold
                return layer and layer:IsShown() and Mock.F.state[layer.parts[1]].vertex[4] or 0
            end
        """)
        self.idle()
        self.draw()
        self.mana(1)
        self.assertEqual(self.g.G.lit(), 1)
        self.mana(.2)
        self.assertEqual(self.g.G.lit(), 0)
        self.mana(1)
        self.cast("Consecration")
        self.draw()
        self.assertEqual(self.g.G.lit(), 0)

    def test_no_cue_when_the_client_has_no_curves(self):
        self.begin("C_CurveUtil = nil")
        self.idle()
        self.draw()
        self.assertEqual(self.mana(1), 0)

    def test_a_group_or_an_unreadable_group_keeps_the_installed_orders(self):
        installed = self.begin("inGroup = true").ns.rotation.R.d.profiles
        for state in ("inGroup = true", "IsInGroup = function() return Mock.secret('boolean', 'group') end",
                      "IsInGroup = function() error('no answer') end", "IsInGroup = nil"):
            self.g.lua.execute(state)
            for n, at in ((1, 2), (3, 3), (6, 4)):
                self.g.lua.execute(f"R.pull = {{ attackers = {n}, reads = {{}}, began = GetTime(), casts = 0, picks = 0 }}")
                self.assertTrue(self.g.lua.eval("rawequal")(self.R.profile(self.R.d)[0], installed[at]), (state, n))
                self.assertFalse(self.R.solo)
            self.g.lua.execute("R.pull = nil")

    def follows(self):
        """Whether the solo order is the one for 1 enemy and for 3."""
        out = []
        for n in (1, 3):
            self.g.lua.execute(f"R.pull = {{ attackers = {n}, reads = {{}}, began = GetTime(), casts = 0, picks = 0 }}")
            self.R.profile(self.R.d)
            out.append(self.R.solo)
        self.g.lua.execute("R.pull = nil")
        self.assertEqual(out[0], out[1])
        return out[0]

    def test_beside_one_priest_outdoors_the_solo_order_shows(self):
        g = self.begin(PARTY)
        self.assertEqual(self.shown(), (CRUSADER, None, "DUO"))
        self.idle()
        self.assertEqual(self.shown(), ("Wait", "Consecration", "DUO"))
        self.assertEqual(self.g.ns.rotationView.state.goal, "DEAL DAMAGE")
        g.lua.execute("enemies = 5")
        self.assertEqual(self.shown()[2], "PROTECTION")
        g.lua.execute("enemies, inGroup = 1, false")
        self.assertEqual(self.shown()[2], "SOLO")

    def test_other_company_keeps_the_group_order(self):
        g = self.begin(PARTY)
        self.assertTrue(self.follows())
        for state in ('partner = "ROGUE"', 'partner = "PALADIN"', "members = 2", "members = 4", "inRaid = true",
                      'Mock.setInstance({ name = "Zul\'Farrak", type = "party" })'):
            g.lua.execute(PARTY + state)
            g.fire("GROUP_ROSTER_UPDATE")
            self.assertFalse(self.follows(), state)
            if "setInstance" in state:
                g.lua.execute("Mock.leaveInstance()")
        g.lua.execute(PARTY)
        g.fire("GROUP_ROSTER_UPDATE")
        self.assertTrue(self.follows())

    def test_a_hidden_answer_keeps_the_last_plain_one_until_the_group_or_the_zone_changes(self):
        for hide in ("UnitClass = function() return Mock.secret('string', 'name'), Mock.secret('string', 'class') end",
                     "IsInInstance = function() return Mock.secret('boolean', 'in'), Mock.secret('string', 'kind') end",
                     "GetNumSubgroupMembers = function() return Mock.secret('number', 'size') end"):
            for event in ("GROUP_ROSTER_UPDATE", "PLAYER_ENTERING_WORLD"):
                g = self.begin(PARTY)
                self.assertTrue(self.follows())
                g.lua.execute(hide)
                self.assertTrue(self.follows(), hide)
                g.fire(event)
                self.assertFalse(self.follows(), (hide, event))

    def test_party_threat_beside_a_priest(self):
        """A wide lead doesn't leave Consecration out. A threatened loss still asks for Judgement with Seal of Fury."""
        g = self.begin(PARTY + "mode = 'Save mana'; R.pressure = function() return mode end")
        self.idle()
        self.assertEqual(self.shown(), ("Wait", "Consecration", "DUO"))
        self.assertEqual(self.g.ns.rotationView.state.goal, "DEAL DAMAGE")
        g.lua.execute("mode = 'Recover threat'")
        g.advance(12)
        self.assertEqual((self.shown()[0], self.g.ns.rotationView.state.goal), ("Judgement", "RECOVER THREAT"))

    def test_group_state_is_followed_during_a_fight(self):
        g = self.begin()
        self.idle()
        self.assertEqual(self.shown(), ("Wait", "Consecration", "SOLO"))
        g.lua.execute("inGroup = true")
        name, costly, header = self.shown()
        self.assertEqual((name, costly, header), ("Consecration", None, "PROTECTION"))     # the installed order
        g.lua.execute("inGroup = false")
        self.assertEqual(self.shown()[2], "SOLO")

    def test_five_enemies_bosses_near_elites_and_a_chosen_goal_keep_the_installed_orders(self):
        g = self.begin()
        self.idle()
        self.assertEqual(self.shown()[2], "SOLO")
        g.lua.execute("enemies = 5")
        self.assertNotEqual(self.shown()[2], "SOLO")
        g.lua.execute("enemies = 4")
        self.assertEqual(self.shown()[2], "SOLO")
        g.lua.execute("R.pull.boss = true")
        self.assertNotEqual(self.shown()[2], "SOLO")
        g.lua.execute("R.pull.boss = nil")
        g.slash("/fpl rotation objective threat")
        self.assertNotEqual(self.shown()[2], "SOLO")
        g.slash("/fpl rotation objective auto")
        g.lua.execute("target = { class = 'elite', level = 42 }")          # far below: like the recorded fights
        self.assertEqual(self.shown()[2], "SOLO")
        g.lua.execute("target = { class = 'elite', level = 47 }")
        self.assertNotEqual(self.shown()[2], "SOLO")
        g.lua.execute("target = { class = 'normal', level = 47 }")         # the elite is still in this pull
        self.assertNotEqual(self.shown()[2], "SOLO")

    def test_the_saved_pull_says_when_the_solo_order_was_shown(self):
        g = self.begin()
        self.idle()
        self.draw()
        g.leave_combat()
        self.assertTrue(self.saved_pulls()[-1].solo)
        g.lua.execute("inGroup = true")
        g.advance(5)
        self.idle()
        self.draw()
        g.leave_combat()
        self.assertIsNone(self.saved_pulls()[-1].solo)

    def test_low_mana_does_not_ask_for_seal_of_wisdom_alone(self):
        self.begin("C_Spell.IsSpellUsable = function() return false, true end")
        self.idle()
        self.assertEqual(self.shown(), ("Wait", None, "SOLO"))

    def test_holy_shield_still_covers_the_action_at_low_health(self):
        self.begin()
        self.g.enter_combat()
        self.spend(FURY)
        st = self.draw()
        self.assertEqual((st.name, st.survival), ("Judgement", "Holy Shield"))
        self.g.lua.execute("healthShare = 0.4")
        self.g.ns.rotationView.paintCover()
        self.assertEqual(self.g.lua.eval("coverAlpha()"), 1)

    def test_crusader_goes_on_over_a_running_seal_of_fury_alone(self):
        g = self.begin()
        self.cast(FURY)
        self.assertEqual(self.shown()[0], CRUSADER)
        g.lua.execute("inGroup = true")
        self.assertNotEqual(self.shown()[0], CRUSADER)

    def test_retribution_is_the_aura_between_pulls_alone(self):
        g = self.begin("""
            R.book["Retribution Aura"], R.book["Devotion Aura"] = { spell_id = 10300, rank = 1 }, { spell_id = 1032, rank = 1 }
            for _, p in ipairs(R.d.profiles) do p.aura = "Devotion Aura" end
        """)
        profile = self.R.profile(self.R.d)[0]
        self.assertEqual(self.R.bestAura(profile, g.to_lua([])), "Retribution Aura")
        g.lua.execute("inGroup = true")
        profile = self.R.profile(self.R.d)[0]
        self.assertEqual(self.R.bestAura(profile, g.to_lua([])), "Devotion Aura")


# One priest is in the party, in a dungeon. The installed order for 2-4 enemies has no Consecration, and neither have its plans.
DUNGEON = PARTY + """
    Mock.setInstance({ name = "Blackrock Depths", type = "party" })
    local pack = FPLRotationData.profiles[3]
    pack.priority = { "Judgement", "Swift Judgement", "Holy Shield", "Holy Strike", "Seal of Fury" }
    pack.reserve_shield = false
    local plan = { priority = pack.priority, seconds = 30, spend = 100 }
    FPLRotationData.plans = { ["2-4 attackers"] = { speed = plan, sustain = plan, survival = plan } }
    R.rebuild()
    enemies = 3
"""


class DuoDungeon(Panel):
    def ground(self, change=""):
        """The action once every other ability of the order has been used."""
        self.g.lua.execute(change)
        self.g.fire("GROUP_ROSTER_UPDATE")
        return self.shown()

    def test_consecration_comes_last_for_2_to_4_enemies_beside_one_priest(self):
        g = self.begin(DUNGEON)
        self.idle()
        self.assertEqual(self.shown(), ("Consecration", None, "PROTECTION"))
        self.assertFalse(self.R.solo)
        order = self.R.profile(self.R.d)[0].priority
        self.assertEqual([order[i] for i in range(1, 7)],
                         ["Judgement", "Swift Judgement", "Holy Shield", "Holy Strike", FURY, "Consecration"])
        for state in ('partner = "ROGUE"', "members = 4", "inRaid = true", "inGroup = false",
                      'Mock.setInstance({ name = "Arena", type = "arena" })'):
            self.assertNotEqual(self.ground(state)[0], "Consecration", state)
            self.assertEqual(self.ground(PARTY + 'Mock.setInstance({ name = "Deadmines", type = "party" })')[0],
                             "Consecration")
        g.slash("/fpl rotation objective speed")
        self.assertNotEqual(self.shown()[0], "Consecration")

    def test_a_wide_threat_lead_keeps_consecration(self):
        """Beside a priest the lead is nearly always wide, which picks the plan that saves mana."""
        self.begin(DUNGEON + "R.pressure = function() return 'Save mana' end")
        self.idle()
        self.assertEqual(self.shown()[0], "Consecration")
        self.assertEqual(self.R.objective, "sustain")

    def test_other_pull_sizes_and_full_groups_keep_the_installed_profiles(self):
        g = self.begin(DUNGEON)
        profiles = self.R.d.profiles
        same = g.lua.eval("rawequal")
        for n, at in ((1, 2), (6, 4)):
            g.lua.execute(f"R.pull = {{ attackers = {n}, reads = {{}}, began = GetTime(), casts = 0, picks = 0 }}")
            self.assertTrue(same(self.R.profile(self.R.d)[0], profiles[at]), n)
        g.lua.execute("members = 4; R.pull.attackers = 3")
        g.fire("GROUP_ROSTER_UPDATE")
        self.assertTrue(same(self.R.profile(self.R.d)[0], profiles[3]))
        g.lua.execute("R.pull = nil")

    def test_a_hidden_answer_in_combat_keeps_the_last_plain_one(self):
        g = self.begin(DUNGEON)
        self.idle()
        self.assertEqual(self.shown()[0], "Consecration")
        g.lua.execute("UnitClass = function() return Mock.secret('string', 'name'), Mock.secret('string', 'class') end")
        self.assertEqual(self.shown()[0], "Consecration")
        g.fire("GROUP_ROSTER_UPDATE")
        self.assertNotEqual(self.shown()[0], "Consecration")


if __name__ == "__main__":
    unittest.main()
