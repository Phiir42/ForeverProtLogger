"""The styled rotation display (addon/ForeverProtLogger/RotationFrame.lua) in the mock client.

Mock results only: the mock stores what the view sets (text, shown state, size, scale) and draws
nothing, so the look itself still needs a check in the game."""
import test_rotation_display as display
import os
import unittest

from harness import ADDON_DIR, prep_items
from test_rotation_display import CORE_FILES, HIDDEN_COOLDOWNS, ROTATION, Base

VIEW = [os.path.join(ADDON_DIR, name) for name in ("UIKit.lua", "UIGlyphs.lua", "UIGlow.lua", "RotationFrame.lua")]


class StyledBase(Base):
    COMPACT = False

    def start(self, prelude="", data=True, level=None, unverified=True):
        from harness import Game
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION, *VIEW], prelude=prelude, unverified=unverified)
        if data:
            self.install(level)
        self.g.login()
        if not self.COMPACT:
            self.g.slash("/fpl rotation compact")       # the ability list and the detail notes, off by default
        return self.g

    def state(self):
        self.g.ns.rotation.R.dirty = True  # out of combat the display refreshes once a second
        self.g.advance(0.2)
        return self.g.ns.rotationView.state

    def shown(self, region):
        return region.IsShown(region)


class StyledDisplay(StyledBase):
    def test_sustain_uses_reserve_pricing_only_with_matching_readable_budget(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local d = FPLRotationData
            GetInstanceInfo = function() return d.zone end
            UnitPower = function() return power end
            UnitPowerMax = function() return 1000 end
            power = 500
            local function variants(spend)
                return {sustain={priority={"Holy Strike"},seconds=12,spend=300},
                        reserved_sustain={priority={"Holy Shield"},seconds=12,spend=spend,ground_reserve=300}}
            end
            d.profiles[2].seconds, d.profiles[2].spend = 12, 500
            d.plans = {["1 attacker"]=variants(400)}
            d.encounter_plans = {["1 attacker"]=variants(375)}
            d.opening_plans = {["1 attacker"]={[50]=variants(225)}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective sustain")
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        self.assertEqual(self.state().name, "Holy Shield")
        self.assertEqual(r.objective, "sustain")
        self.assertEqual(r.pull.accuracy.duration.planSpend, 225)
        self.assertEqual(r.pull.accuracy.duration.fullSpend, 375)
        r.d.reserve = 500
        self.assertEqual(self.state().name, "Holy Strike")
        r.d.reserve = 300
        g.G.power = g.secret("number", "power")
        self.assertEqual(self.state().name, "Holy Strike")
        self.assertEqual(g.errors, [])

    def test_opening_mana_selects_once_and_never_supplies_a_live_balance(self):
        for source, band in (("live", 25), ("prepull", 50), ("expired", None), ("cast", None)):
            with self.subTest(source=source):
                g = self.start(HIDDEN_COOLDOWNS)
                g.lua.execute("""
                    local d = FPLRotationData
                    GetInstanceInfo = function() return d.zone end
                    d.profiles[2].seconds, d.profiles[2].spend = 12, 700
                    power = 500
                    UnitPower = function() return power end
                    UnitPowerMax = function() return 1000 end
                    local function plan(cost)
                        return {speed={priority={"Holy Strike"}, seconds=12, spend=cost}}
                    end
                    d.plans = {["1 attacker"]=plan(750)}
                    d.encounter_plans = {["1 attacker"]=plan(900)}
                    d.opening_plans = {["1 attacker"]={[25]=plan(200), [50]=plan(400)}}
                    Mock.addon.rotation.R.rebuild()
                """)
                g.slash("/fpl rotation objective speed")
                g.setTarget({})
                self.state()
                r = g.ns.rotation.R
                self.assertEqual(r.beforeMana.band, 50)
                if source == "expired":
                    r.beforeMana.at -= 2
                elif source == "cast":
                    r.onCast("player", None, 20922)
                g.G.power = 240 if source == "live" else g.secret("number", "power")
                g.enter_combat()
                self.state()
                self.assertEqual(r.pull.openingBand, band)
                if source != "live":
                    self.assertIsNone(r.budget)
                g.G.power = 1000
                self.state()
                self.assertEqual(r.active.plan.spend, {25: 200, 50: 400, None: 900}[band])
                g.leave_combat()
                saved = g.G.FPLRotationDB.accuracy[1].duration
                self.assertEqual(saved.planBand, band or 100)
                self.assertEqual(saved.bandSource, source if band else "unknown")
                self.assertEqual(saved.fullSpend, 900)
                self.assertEqual(saved.planSpend, {25: 200, 50: 400, None: 900}[band])
                self.assertEqual(g.errors, [])

    def test_cooldown_label_and_pick_share_the_live_reading(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local v = {speed={priority={"Judgement","Holy Strike","Seal of Fury"},seconds=12,spend=150}}
            FPLRotationData.plans = {["1 attacker"]=v, ["2-4 attackers"]=v}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective speed")
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        g.lua.execute("""
            function remaining(duration)
                local calls = 0
                C_Spell.GetSpellCooldown = function(id)
                    if id == Mock.addon.rotation.R.d.spells.Judgement.spell_id then
                        calls = calls + 1
                        return {startTime=GetTime(), duration=duration}
                    end
                end
                Mock.addon.rotation.R.refresh()
                return calls
            end
        """)
        for duration in (3, 20):
            self.assertEqual(g.G.remaining(duration), 1)
            self.assertEqual(g.ns.rotationView.state.rows[1].cond, str(duration) + "s")
            self.assertNotIn("Judgement", g.ns.rotationView.state.name)
        self.assertEqual(g.G.remaining(1.5), 1)
        self.assertIn("Judgement", g.ns.rotationView.state.name)
        self.assertEqual(g.errors, [])

    def test_active_cast_suspends_rotation_until_finished(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        self.assertTrue(self.state().glow)
        g.lua.execute('UnitCastingInfo = function() return "Hammer of Wrath" end')
        st = self.state()
        self.assertEqual((st.name, st.goal), ("Hammer of Wrath", "CASTING"))
        self.assertFalse(st.glow)
        self.assertFalse(any(st.rows[i].on for i in range(1, len(st.rows) + 1)))
        g.lua.execute('UnitCastingInfo = nil; UnitChannelInfo = function() return "First Aid" end')
        self.assertEqual(self.state().name, "First Aid")
        g.lua.execute('UnitChannelInfo = function() error("hidden") end')
        self.assertTrue(self.state().glow)
        self.assertEqual(g.errors, [])

    def test_panel_replaces_the_plain_text(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        self.assertEqual(self.state().name, "Seal of Fury")                # before the pull with no seal up
        self.assertEqual(self.state().sub, "No Seal active")
        self.assertEqual(self.state().badge, "Count unknown")              # a guess until a pull is seen
        for name in ("Seal of Fury", "Judgement", "Swift Judgement"):
            self.cast(name)
        st = self.state()
        rot = g.ns.rotation.R
        self.assertIsNotNone(rot.view)
        self.assertFalse(self.shown(rot.ui.title))
        self.assertFalse(self.shown(rot.ui.lines[1]))
        self.assertEqual(st.name, "Consecration")
        self.assertEqual(st.sub, "AoE damage")
        self.assertTrue(st.glow)
        rows = [st.rows[i] for i in range(1, len(st.rows) + 1)]
        self.assertEqual([r.name for r in rows][:3], ["Judgement", "Swift Judgement", "Consecration"])
        self.assertEqual([r.on for r in rows].count(True), 1)
        self.assertTrue(rows[2].on)
        # The next row isn't marked by the green bar alone: its name is white, the others grey.
        names = g.lua.eval("(function() local t = {} for i, r in ipairs(Mock.addon.rotationView.ui.rows) do "
                           "t[i] = (r.name:GetTextColor()) end return t end)()")
        self.assertEqual(names[3], 1)
        self.assertTrue(all(names[i] < 0.8 for i in names if i != 3))
        self.assertEqual(st.notes[1][2], "Keep enough mana for Holy Shield.")
        frame = rot.ui.frame
        self.assertTrue(220 <= frame.GetWidth(frame) <= 420)
        self.assertGreater(frame.GetHeight(frame), 100)
        self.cast("Consecration")
        self.assertEqual(self.state().name, "Holy Shield")
        # With the panel up, the plain text lines aren't formatted (they're the fallback).
        self.assertIsNone(self.text("next"))

    def test_badges(self):
        view = self.start().ns.rotationView
        lua = self.g.lua
        cases = {"{ kind = 'boss', label = 'X' }": "Boss", "{ kind = 'pack', min = 1, max = 1 }": "1 enemy",
                 "{ kind = 'pack', min = 2, max = 4 }": "2-4 enemies", "{ kind = 'pack', min = 5, max = 99 }": "5+ enemies"}
        for profile, want in cases.items():
            self.assertEqual(view.badge(lua.eval(profile), "auto"), want)
        self.assertEqual(view.badge(lua.eval("{ kind = 'boss' }"), "default"), "Count unknown")
        # The counted attackers follow only in auto mode.
        pack = lua.eval("{ kind = 'pack', min = 2, max = 4 }")
        self.assertEqual(view.badge(pack, "auto", 3), "3 enemies")
        self.assertEqual(view.badge(pack, "default", 3), "Count unknown")
        self.assertEqual(view.badge(pack, "chosen", 3), "2-4 enemies")
        self.assertEqual(view.badge(pack, "auto", 0), "2-4 enemies")

    TARGET_PLATE = """
        local same = UnitIsUnit
        UnitIsUnit = function(a, b)
            return (a == "nameplate1" and b == "target") or same(a,b)
        end
    """

    def test_distinct_target_and_plate_and_hidden_threat(self):
        g = self.start(display.RotationDisplay.PLATES + self.TARGET_PLATE)
        g.setTarget({})
        g.enter_combat()
        self.show_plates(1)
        self.assertEqual(self.state().badge, "1 enemy")
        g.lua.execute('UnitIsUnit = function() return false end')
        g.advance(0.6)
        self.assertEqual(self.state().badge, "2 enemies")
        g.lua.execute("""
            local threat = UnitDetailedThreatSituation
            UnitDetailedThreatSituation = function(who,unit)
                if unit == "target" then return threat(who,unit) end
                return Mock.secret("boolean","tank"), Mock.secret("number","status")
            end
            UnitCanAttack = function() return true end
            UnitAffectingCombat = function() return true end
            UnitIsUnit = function(a,b) return a == "nameplate1target" and b == "player" end
        """)
        g.advance(0.6)
        self.assertEqual(self.state().badge, "2 enemies")
        g.lua.execute('UnitIsUnit = function() return false end; IsInGroup = function() return true end')
        g.advance(0.6)
        self.assertEqual(self.state().badge, "1 seen, count uncertain")
        self.assertEqual(g.errors, [])

    def show_plates(self, count):
        for i in range(1, count + 1):
            unit = f"nameplate{i}"
            self.g.G.TestPlates[unit] = True
            self.g.fire("NAME_PLATE_UNIT_ADDED", unit)
        self.g.advance(0.6)

    def test_badge_shows_the_count_in_a_pull(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE)
        g.setTarget({})
        g.enter_combat()
        self.show_plates(3)
        g.advance(0.2)
        self.assertEqual(self.state().badge, "3 enemies")
        self.show_plates(4)                # a new count is drawn
        g.advance(0.2)
        self.assertEqual(self.state().badge, "4 enemies")
        g.leave_combat()
        g.advance(1.5)
        self.assertEqual(self.state().badge, "4 enemies")           # the last pull's count stays
        g.slash("/fpl rotation 2-4")
        self.assertEqual(self.state().badge, "2-4 enemies")
        # With a chosen size the count isn't shown, so a new count doesn't redraw.
        g.enter_combat()
        g.advance(0.2)
        drawn = g.ns.rotationView.drawn
        g.lua.execute("Mock.addon.rotation.R.pull.attackers = 2")
        g.advance(0.5)
        self.assertEqual(g.ns.rotationView.drawn, drawn)

    def test_attacker_note_matches_the_badge_on_the_first_refresh(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE)
        g.setTarget({})
        g.enter_combat()
        rotation = g.ns.rotation.R
        for count in (3, 4, 1):
            rotation.engaged_time = g.G.GetTime()
            rotation.pull.attackers = count
            rotation.refresh()
            state = g.ns.rotationView.state
            self.assertEqual(state.badge, "1 enemy" if count == 1 else f"{count} enemies")
            expected = "1 attacker" if count == 1 else f"{count} attackers"
            self.assertIn(expected, [n[2] for n in state.notes.values()])

    def test_a_note_says_what_set_the_list_and_the_objective(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE)
        g.setTarget({})
        self.assertFalse(any("attacker" in n for n in self.notes()))       # out of combat: no such note
        g.enter_combat()
        self.show_plates(3)
        g.advance(0.2)
        self.assertIn("3 attackers", self.notes())                         # a list without objective plans
        g.lua.execute("for _, p in ipairs(Mock.addon.rotation.R.d.profiles) do p.variants = "
                      "{ threat = p, speed = setmetatable({}, { __index = p }) } end")
        self.assertIn("3 attackers   Threat: default", self.notes())
        g.slash("/fpl rotation objective speed")
        self.assertIn("3 attackers   Speed: chosen", self.notes())
        g.slash("/fpl rotation objective sustain")
        self.assertIn("3 attackers   Threat: no sustain plan", self.notes())
        g.slash("/fpl rotation objective auto")
        g.slash("/fpl rotation 2-4")
        self.assertIn("Pull size chosen   Threat: default", self.notes())
        g.slash("/fpl rotation compact")
        self.assertFalse(any("Pull size chosen" in n for n in self.notes()))
        self.assertEqual(g.errors, [])

    LOOSE = """
        IsInRaid = function() return false end
        IsInGroup = function() return true end
        GetNumSubgroupMembers = function() return 2 end
        UnitAffectingCombat = function() return true end
        local threat, isUnit, name = UnitDetailedThreatSituation, UnitIsUnit, UnitName
        UnitDetailedThreatSituation = function(who, unit)
            if who == "player" and TestLoose[unit] then
                if TestLoose.secret then return Mock.secret("boolean", false), 1 end
                return false, 1, 40, 40, 400
            end
            return threat(who, unit)
        end
        UnitIsUnit = function(a, b)
            if TestLoose[a] and b == "target" then return false end
            if type(a) == "string" and TestLoose[a:gsub("target$", "")]
                and a:find("target$") then return b == "party2" end
            return isUnit(a, b)
        end
        UnitName = function(unit)
            if TestLoose[unit] then
                if TestLoose.hidden then return Mock.secret("string", "x") end
                return "Sandfury Witch Doctor"
            end
            return name(unit)
        end
        TestLoose = {}
    """

    PARTY_THREAT = """
        local guid, readThreat = UnitGUID, UnitDetailedThreatSituation
        enemyID = Mock.secret("string", "target")
        UnitGUID = function(unit)
            if unit == "target" then return enemyID end
            if unit == "party1" or unit == "party2" then return unit end
            return guid(unit)
        end
        inRaid, members = false, 2
        IsInRaid = function() return inRaid end
        GetNumSubgroupMembers = function() return members end
        tanking, threatAmount = false, 1000
        UnitDetailedThreatSituation = function(actor, unit)
            if unit ~= "target" then return readThreat(actor, unit) end
            if actor == "player" then return tanking, 1, nil, nil, threatAmount end
            if actor == "party2" then return otherTanking, nil, nil, nil, 200 end
            return false, 0, nil, nil, 100
        end
    """

    def test_recover_on_the_current_target_without_an_id_or_a_threat_projection(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY_THREAT)
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        self.assertEqual(self.state().name, "Seal of Fury")
        self.assertIn("RECOVER THREAT", self.state().goal)
        self.cast("Seal of Fury")
        self.assertEqual(self.state().name, "Judgement")
        self.assertEqual(self.state().sub, "Deals damage and taunts")
        self.cast("Judgement")
        self.assertEqual(self.state().name, "Swift Judgement")
        self.cast("Swift Judgement")
        self.assertNotIn("Judgement", self.state().name)
        self.assertIsNone(r.pull.group)
        self.assertIsNone(r.pull.accuracy.lead)
        g.leave_combat()
        reads = self.saved_pulls()[-1].reads
        self.assertEqual((reads.target_guid, reads.threat_recovery), ("secret", "player"))
        self.assertEqual(reads.recovery_without_id, "player")
        self.assertIsNone(g.secret_path(g.G.FPLRotationDB, "FPLRotationDB"))
        self.assertEqual(g.errors, [])

    def test_no_target_id_and_no_threat_amount_need_both_tanking_flags(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY_THREAT)
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        for amount in ("nil", "0", 'Mock.secret("number", "threat")'):
            g.lua.execute(f"threatAmount, otherTanking = {amount}, true")
            self.assertIn("RECOVER THREAT", self.state().goal)
            self.assertIsNone(r.pull.group)
        for change in ("otherTanking = nil", "otherTanking = false", 'otherTanking = Mock.secret("boolean", true)',
                       "tanking = nil", "tanking = true", 'tanking = Mock.secret("boolean", false)',
                       "members = 0", "inRaid = true", "inRaid = nil", 'members = Mock.secret("number", 2)',
                       'UnitDetailedThreatSituation = function() error("restricted") end',
                       "UnitDetailedThreatSituation = nil"):
            with self.subTest(change=change):
                g.lua.execute("tanking, otherTanking, members, inRaid = false, true, 2, false; " + change)
                self.state()
                self.assertIsNone(r.mode)
                self.assertIsNone(r.pull.group)
        g.leave_combat()
        reads = self.saved_pulls()[-1].reads
        self.assertEqual((reads.threat_recovery, reads.recovery_without_id), ("flags", "flags"))
        self.assertIsNone(g.secret_path(g.G.FPLRotationDB, "FPLRotationDB"))
        self.assertEqual(g.errors, [])

    def test_losing_the_enemy_id_discards_the_trend_and_rechecks_each_selection(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY_THREAT)
        g.G.tanking, g.G.enemyID = True, "Creature-A"
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        g.advance(1.2)
        self.assertEqual(r.mode, "Save mana")
        g.G.tanking, g.G.enemyID = False, None
        g.setTarget({"name": "Second"})
        self.assertIn("RECOVER THREAT", self.state().goal)
        self.assertIsNone(r.pull.group)
        g.clearTarget()
        self.assertNotIn("RECOVER THREAT", self.state().goal)
        g.G.tanking = True
        g.G.enemyID = ""
        g.setTarget({"name": "Third"})
        self.assertNotIn("RECOVER THREAT", self.state().goal)
        g.advance(4)
        self.assertIsNone(r.mode)
        self.assertIsNone(r.pull.group)
        self.assertIsNone(r.pull.accuracy.lead)
        g.G.enemyID = "Creature-A"
        self.state()
        self.assertIsNone(r.mode)
        g.advance(.7)
        self.assertEqual(r.mode, "Save mana")
        self.assertEqual(g.errors, [])

    def test_recovery_keeps_survival_first_and_does_not_suggest_switching_away(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE
                       + self.LOOSE + self.PARTY_THREAT)
        g.lua.execute("""
            TestLoose.nameplate2 = true
            for _, p in ipairs(Mock.addon.rotation.R.d.profiles) do
                p.variants = {threat = p, survival = setmetatable({}, {__index = p})}
            end
        """)
        g.slash("/fpl rotation objective survival")
        g.setTarget({})
        g.enter_combat()
        self.show_plates(2)
        self.assertEqual(self.state().name, "Holy Shield")
        self.assertEqual(g.ns.rotation.R.pull.loose, 1)
        self.assertFalse(any("Target it" in note for note in self.notes()))
        self.cast("Holy Shield")
        self.assertEqual(self.state().name, "Seal of Fury")
        self.assertIn("RECOVER THREAT", self.state().goal)
        self.assertFalse(any("Target it" in note for note in self.notes()))
        g.G.tanking = True
        g.fire("UNIT_THREAT_SITUATION_UPDATE", "player")
        self.assertTrue(any("Target it" in note for note in self.notes()))
        self.assertEqual(g.errors, [])

    def party_with_loose_enemy(self, hidden, tanking):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE
                       + self.LOOSE + self.PARTY_THREAT)
        g.G.TestLoose.nameplate2 = True
        g.G.tanking = tanking
        if not hidden:
            g.G.enemyID = "Creature-A"
        g.setTarget({})
        g.enter_combat()
        self.show_plates(2)
        self.assertEqual(g.ns.rotation.R.pull.loose, 1)
        return g

    def test_switch_warning_during_cast_uses_no_previous_recovery_instruction(self):
        for api, spell in (("UnitCastingInfo", "Flash of Light"), ("UnitChannelInfo", "First Aid")):
            for hidden in (True, False):
                for change in ("regain", "clear", "switch", "lose"):
                    with self.subTest(spell=spell, hidden=hidden, change=change):
                        g = self.party_with_loose_enemy(hidden, tanking=change == "lose")
                        self.assertEqual("RECOVER THREAT" in self.state().goal, change != "lose")
                        g.lua.execute(f'{api} = function() return "{spell}" end')
                        self.assertEqual(self.state().name, spell)
                        g.G.tanking = change != "lose"
                        if change == "clear":
                            g.clearTarget()
                        elif change == "switch":
                            if not hidden:
                                g.G.enemyID = "Creature-B"
                            g.setTarget({"name": "Other"})
                        else:
                            g.fire("UNIT_THREAT_SITUATION_UPDATE", "player")
                        g.advance(6 if spell == "First Aid" else .6)
                        st = self.state()
                        self.assertEqual((st.name, st.goal), (spell, "CASTING"))
                        self.assertTrue(any("Target it" in n[2] for n in st.notes.values()))
                        g.lua.execute(f"{api} = nil")
                        st = self.state()
                        self.assertEqual("RECOVER THREAT" in st.goal, change == "lose")
                        self.assertEqual(any("Target it" in n[2] for n in st.notes.values()), change != "lose")
                        self.assertEqual(g.errors, [])

    def test_melee_recovery_pauses_switch_advice_until_casting_then_resumes(self):
        g = self.party_with_loose_enemy(hidden=True, tanking=False)
        g.lua.execute("C_Spell.IsSpellUsable = function() return false, true end")
        st = self.state()
        self.assertEqual((st.name, st.goal), ("Wait", "RECOVER THREAT"))
        self.assertFalse(any("Target it" in n[2] for n in st.notes.values()))
        g.lua.execute('UnitChannelInfo = function() return "First Aid" end')
        self.assertTrue(any("Target it" in note for note in self.notes()))
        g.lua.execute("UnitChannelInfo = nil")
        self.assertIn("RECOVER THREAT", self.state().goal)
        self.assertFalse(any("Target it" in note for note in self.notes()))
        g.ns.rotation.R.lost = True
        self.assertEqual(self.state().name, "Casts hidden")
        self.assertFalse(any("Target it" in note for note in self.notes()))
        g.leave_combat()
        g.setTarget({"classification": "worldboss"})
        self.assertNotIn("RECOVER THREAT", self.state().goal)
        self.assertFalse(any("Target it" in note for note in self.notes()))
        self.assertEqual(g.errors, [])

    def test_party_warning_and_count_share_one_read_per_plate(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE + self.LOOSE)
        g.enter_combat()
        self.show_plates(3)
        g.lua.execute("""
            local read = UnitDetailedThreatSituation
            TestLoose.nameplate2 = true
            PlateReads = 0
            UnitDetailedThreatSituation = function(who, unit)
                if who == "player" and unit == "nameplate2" then PlateReads = PlateReads + 1 end
                return read(who, unit)
            end
            Mock.addon.rotation.R.engaged_time = GetTime() - 1
            Mock.addon.rotation.R.sample()
        """)
        self.assertEqual(g.G.PlateReads, 1)
        self.assertEqual(g.ns.rotation.R.pull.loose, 1)

    def test_an_enemy_on_a_party_member_gets_a_taunt_note(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE + self.LOOSE)
        g.setTarget({})
        g.enter_combat()
        self.show_plates(3)
        self.assertFalse(any(n.startswith("Not on you") for n in self.notes()))
        g.lua.execute('TestLoose.nameplate2 = true; Mock.addon.rotation.R.casts.seal_name, '
                      'Mock.addon.rotation.R.casts.seal = "Seal of Fury", GetTime() + 20')
        g.advance(0.6)
        self.assertIn("Not on you: Sandfury Witch Doctor   Target it, Judgement", self.notes())
        g.lua.execute("Mock.addon.rotation.R.casts.seal = nil")
        g.advance(0.6)
        self.assertIn("Not on you: Sandfury Witch Doctor   Target it, Seal of Fury, Judgement", self.notes())
        g.lua.execute("TestLoose.hidden = true")                        # names are hidden in a dungeon
        g.advance(0.6)
        self.assertTrue(any(n.startswith("Not on you: 1 enemy ") for n in self.notes()))
        g.lua.execute("TestLoose.nameplate3 = true")
        g.advance(0.6)
        self.assertTrue(any(n.startswith("Not on you: 2 enemies ") for n in self.notes()))
        g.slash("/fpl rotation compact")                                # an action: kept in compact mode
        self.assertTrue(any(n.startswith("Not on you: 2 enemies ") for n in self.notes()))
        g.lua.execute("TestLoose.secret = true")                        # a hidden tanking flag counts nothing
        g.advance(0.6)
        self.assertFalse(any(n.startswith("Not on you") for n in self.notes()))
        self.assertEqual(g.errors, [])

    def test_an_enemy_on_the_healer_is_named_as_such(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE + self.LOOSE
                       + 'UnitGroupRolesAssigned = function(unit) return unit == "party2" and "HEALER" or "DAMAGER" end')
        g.setTarget({})
        g.enter_combat()
        self.show_plates(3)
        g.lua.execute("TestLoose.nameplate2 = true")
        g.advance(0.6)
        self.assertIn("On your healer: Sandfury Witch Doctor   Target it, Seal of Fury, Judgement", self.notes())
        self.assertEqual(g.errors, [])

    def test_badge_count_with_a_boss_and_a_new_pull(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.PLATES + self.TARGET_PLATE)
        g.setTarget({})
        g.enter_combat()
        self.show_plates(3)
        g.advance(0.2)
        self.assertEqual(self.state().badge, "3 enemies")
        g.leave_combat()
        g.advance(1.5)
        g.lua.execute("TestPlates = {}")
        g.enter_combat()
        g.advance(0.2)
        self.assertNotIn("(3)", self.state().badge)
        g.lua.execute("Mock.addon.rotation.R.pull.boss = true")
        self.assertEqual(self.state().badge, "Boss")
        self.show_plates(3)
        g.advance(0.2)
        self.assertEqual(self.state().badge, "3 enemies")

    # The data side fills Mock.addon.rotation.R.prep in each buff check (R.checkBuffs) and clears it in combat. These
    # tests
    # set the field themselves, so the buff check keeps what they set.
    KEEP_PREP = """local check = Mock.addon.rotation.R.checkBuffs
        Mock.addon.rotation.R.checkBuffs = function(...)
            local keep = Mock.addon.rotation.R.prep
            local need = check(...)
            Mock.addon.rotation.R.prep = keep
            return need
        end"""

    PREP = """Mock.addon.rotation.R.prep = {
        { kind = "elixir", name = "Elixir of Holy Power", count = 2, value = 3.5 },
        { kind = "food", name = "Baked Salmon", count = 0 },
        { kind = "kit", name = "Mystic Thick Armor Kit", slot = 7, slot_name = "Legs", count = 0, value = 4.5 },
        { kind = "kit", name = "Mystic Thick Armor Kit", slot = 10, slot_name = "Hands", known = false, value = 2.5 },
        { kind = "elixir", name = "Greater Arcane Elixir", count = 1 },
    }"""

    def notes(self):
        return [n[2] for n in self.state().notes.values()]

    def prep(self):
        self.state()
        return prep_items(self.g.ns.rotationView)

    def test_the_talent_line_out_of_combat_while_a_point_is_unspent(self):
        from test_rotation_display import RotationDisplay
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(RotationDisplay.TALENTS)
        self.assertNotIn("Talent point: Toughness 4/5", self.notes())    # level 46: nothing due
        g.levelUp()
        self.assertEqual(self.notes()[0], "Talent point: Toughness 4/5")
        g.slash("/fpl rotation compact")                                # compact mode keeps it: it's an action
        self.assertIn("Talent point: Toughness 4/5", self.notes())
        g.slash("/fpl rotation compact")
        g.advance(6.0)                                                  # the level-up's snapshot and spellbook read
        self.assertIn("Talent point: Toughness 4/5", self.notes())
        drawn = g.ns.rotationView.drawn
        g.advance(3.0)                                                  # the same hint doesn't redraw
        self.assertEqual(g.ns.rotationView.drawn, drawn)
        g.setTarget({})
        g.enter_combat()
        g.advance(0.5)
        self.assertNotIn("Talent point: Toughness 4/5", self.notes())
        g.leave_combat()
        g.advance(1.5)
        self.assertIn("Talent point: Toughness 4/5", self.notes())
        g.lua.execute(RotationDisplay.SPEND % "Toughness")              # spent: the line goes
        self.assertNotIn("Talent point: Toughness 4/5", self.notes())

    def test_prep_lines_out_of_combat_in_a_dungeon(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.lua.execute(self.PREP)
        g.advance(1.5)
        both = "Use: Elixir of Holy Power (2), Greater Arcane Elixir (1)"
        self.assertIn(both, self.notes())                               # solo outdoors
        g.setInstance()
        g.advance(1.5)
        self.assertIn(both, self.notes())                               # nothing that isn't in the bags
        V = g.ns.rotationView
        # A new list with the same contents doesn't redraw; a changed count does.
        g.advance(3.0)
        drawn = V.drawn
        g.lua.execute(self.PREP)
        g.advance(1.5)
        self.assertEqual(V.drawn, drawn)
        g.lua.execute("Mock.addon.rotation.R.prep[1].count = 5")
        g.advance(1.5)
        self.assertIn("Use: Elixir of Holy Power (5), Greater Arcane Elixir (1)", self.notes())
        g.lua.execute("Mock.addon.rotation.R.prep[5].value = 9")                  # a new value reorders
        g.advance(1.5)
        both = "Use: Greater Arcane Elixir (1), Elixir of Holy Power (5)"
        self.assertIn(both, self.notes())
        # Compact mode keeps it; in combat it goes; the setting turns it off.
        g.slash("/fpl rotation compact")
        self.assertIn(both, self.notes())
        g.slash("/fpl rotation compact")
        g.setTarget({})
        g.enter_combat()
        g.advance(0.5)
        self.assertEqual(self.prep(), [])
        g.leave_combat()
        g.lua.execute(self.PREP)                                        # the data side fills it again out of combat
        g.advance(1.5)
        self.assertEqual(len(self.prep()), 2)
        self.assertIn("off", g.slash("/fpl rotation prep")[-1])
        self.assertEqual(self.prep(), [])
        g.slash("/fpl rotation prep")
        g.lua.execute("Mock.addon.rotation.R.prep = {}")
        g.advance(1.5)
        self.assertEqual(self.prep(), [])

    def test_prep_order_and_carried_unknown_kits(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.setInstance()
        g.lua.execute("""Mock.addon.rotation.R.prep = {
            { kind = "food", name = "Lobster Stew", count = 1 },
            { kind = "kit", slot = 8, slot_name = "Feet", known = false, count = 1 },
            { kind = "elixir", name = "Elixir of Holy Power", count = 1, value = 2 },
        }""")
        g.advance(1.5)
        # The valued entry first, then the unvalued ones in the data's order.
        self.assertEqual(self.prep(), ["Elixir of Holy Power (1)", "Lobster Stew (1)", "Armor kit: feet (check)"])
        # Prep no longer depends on instance type or visibility.
        g.setInstance(g.to_lua({"name": "Warsong Gulch", "type": "pvp", "maxPlayers": 10}))
        g.lua.execute("Mock.addon.rotation.R.prep[1].count = 3")
        g.advance(1.5)
        self.assertIn("Lobster Stew (3)", self.prep())
        g.setInstance()
        g.lua.execute('IsInInstance = function() return Mock.secret("boolean", "IsInInstance") end')
        g.lua.execute("Mock.addon.rotation.R.prep[1].count = 2")
        g.advance(1.5)
        self.assertIn("Lobster Stew (2)", self.prep())
        self.assertEqual(g.errors, [])

    def drag_vertical(self, distance):
        self.g.lua.execute("""
            local grip = Mock.addon.rotationView.ui.grip
            local y = 500
            GetCursorPosition = function() return 500, y end
            grip:GetScript("OnMouseDown")(grip, "LeftButton")
            y = y - %d
            grip:GetScript("OnUpdate")(grip, 0.01)
            grip:GetScript("OnMouseUp")(grip, "LeftButton")
        """ % distance)

    def test_empty_bags_and_a_drag_leave_the_reminders_alone(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.setInstance()
        g.lua.execute(self.PREP + "; for _, e in ipairs(Mock.addon.rotation.R.prep) do e.count = 0 end")
        self.assertEqual(self.prep(), [])
        g.lua.execute("for _, e in ipairs(Mock.addon.rotation.R.prep) do e.count = 1 end")
        self.assertIn("Greater Arcane Elixir (1)", self.prep())
        g.slash("/fpl rotation compact")
        self.state()
        settings = g.G.FPLRotationDB.settings
        settings.prepRows = 2                                           # saved by an older version: no longer read
        frame = g.ns.rotationView.frame
        size, items = frame.GetHeight(frame), self.prep()
        self.drag_vertical(30)
        self.assertEqual((frame.GetHeight(frame), self.prep()), (size + 30, items))
        self.assertEqual((settings.rows, settings.width), (None, None))
        g.slash("/fpl rotation reset")
        self.assertIsNone(settings.prepRows)
        self.assertEqual(g.errors, [])

    def test_a_vertical_drag_changes_the_rows_of_the_ability_list(self):
        g = self.start()
        full = len(self.state().rows)
        view = g.ns.rotationView
        height = view.frame.GetHeight(view.frame)
        self.drag_vertical(-54)                                         # the longest list has 8 abilities, this one 7
        self.assertEqual((len(self.state().rows), g.G.FPLRotationDB.settings.rows), (5, 5))
        self.assertEqual(view.frame.GetHeight(view.frame), height - 54)
        self.drag_vertical(54)
        self.assertEqual(len(self.state().rows), full)
        self.assertEqual((view.frame.GetHeight(view.frame), g.G.FPLRotationDB.settings.rows), (height, 8))

    def test_preview_target_before_pull_and_judge_on_contact(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local boss = FPLRotationData.profiles[1]
            boss.label, boss.npcs = "Ghamoo-ra", {4887}
            FPLRotationData.lifetimes = {["Ghamoo-ra"]={seconds=15}}
            boss.opening = {seal="Seal of the Crusader"}
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget(dict(name="Ghamoo-ra", classification="elite", guid="Creature-0-6827-48-11712-4887-00001"))
        self.assertEqual(self.state().name, "Seal of the Crusader")
        self.assertEqual(g.lua.eval("Mock.addon.rotationView.ui.header:GetText()"), "GHAMOO-RA")
        g.lua.execute('UnitCastingInfo = function() return "Hearthstone" end')
        self.assertEqual(self.state().name, "Hearthstone")
        g.lua.execute('UnitCastingInfo = function() end')
        g.clearTarget()
        self.assertNotEqual(self.state().name, "Seal of the Crusader")
        g.setTarget(dict(name="Ghamoo-ra", classification="elite"))
        self.cast("Seal of the Crusader")
        self.assertEqual(self.state().name, "Judgement")
        self.assertEqual(self.state().sub, "Target takes more Holy damage")
        self.assertIsNone(g.ns.rotation.R.pull)
        g.enter_combat()
        self.assertEqual(self.state().name, "Judgement")
        self.assertIsNone(g.ns.rotation.R.pair)
        self.assertEqual(g.errors, [])

    def test_missing_righteous_fury_comes_before_the_seal_opener(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local boss = FPLRotationData.profiles[1]
            boss.label, boss.npcs = "Ghamoo-ra", {4887}
            FPLRotationData.lifetimes = {["Ghamoo-ra"]={seconds=15}}
            boss.opening = {seal="Seal of the Crusader"}
            Mock.addon.rotation.R.rebuild()
        """)
        g.removeAura(25780)
        g.setTarget(dict(name="Ghamoo-ra", classification="elite", guid="Creature-0-6827-48-11712-4887-00001"))
        st = self.state()
        self.assertEqual(st.name, "Righteous Fury")
        self.assertEqual(st.sub, "Then Seal of the Crusader")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.assertEqual(self.state().name, "Seal of the Crusader")
        g.removeAura(25780)
        self.assertEqual(self.state().name, "Righteous Fury")
        g.enter_combat()
        # a pull that began without it keeps it on the Next line until it is cast
        st = self.state()
        self.assertEqual(st.name, "Righteous Fury")
        self.assertTrue(st.sub.startswith("Then "), st.sub)
        self.assertEqual(st.goal, "BUFF MISSING")
        notes = [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertNotIn("Rebuff: Righteous Fury", notes)
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", 25780)
        self.assertNotEqual(self.state().name, "Righteous Fury")
        g.leave_combat()
        # one with under 5 minutes left: first before the pull, but only a note once the pull starts
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 200})
        self.assertEqual(self.state().name, "Righteous Fury")
        g.enter_combat()
        st = self.state()
        self.assertNotEqual(st.name, "Righteous Fury")
        self.assertIn("Rebuff: Righteous Fury", [st.notes[i][2] for i in range(1, len(st.notes) + 1)])
        self.assertEqual(g.errors, [])

    def test_keep_existing_fury_on_contact_despite_hidden_mana(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local boss = FPLRotationData.profiles[1]
            boss.label = "Ghamoo-ra"
            boss.opening = {seal="Seal of the Crusader", by_mana={[50]="Seal of the Crusader"},
                            with_fury={[50]="Seal of Fury"}}
            UnitPower = function() return 500 end
            UnitPowerMax = function() return 1000 end
            Mock.addon.rotation.R.rebuild()
        """)
        self.cast("Seal of Fury")
        g.setTarget(dict(name="Ghamoo-ra", classification="elite"))
        self.assertEqual(self.state().sub, "Deals damage and taunts")
        g.lua.execute("UnitPower = function() return nil end")
        g.enter_combat()
        self.assertTrue(self.state().name.startswith("Judgement"))
        self.cast("Judgement")
        self.assertIsNone(g.ns.rotation.R.kept)
        self.assertEqual(g.errors, [])

    def test_opener_reserves_mana_for_ready_judgement(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local d = FPLRotationData
            d.profiles[1].label = "Ghamoo-ra"
            d.lifetimes = {["Ghamoo-ra"]={seconds=15}}
            d.profiles[1].opening = {seal="Seal of the Crusader"}
            d.spells["Seal of the Crusader"].cost = 112
            d.spells.Judgement.cost = 65
            d.spells["Swift Judgement"].cost = 0
            UnitPower = function() return 130 end
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget(dict(name="Ghamoo-ra", classification="elite"))
        self.assertEqual(self.state().name, "Seal of the Crusader")
        self.cast("Swift Judgement")
        self.assertIn("Wait for mana", self.state().sub)
        g.lua.execute("UnitPower = function() return 177 end")
        self.assertEqual(self.state().name, "Seal of the Crusader")
        self.cast("Seal of the Crusader")
        g.lua.execute("UnitPower = function() return 65 end")
        self.assertEqual(self.state().name, "Judgement")
        self.assertEqual(g.errors, [])

    def test_paired_rank_is_attached_to_consecration(self):
        g = self.start(HIDDEN_COOLDOWNS + display.RotationDisplay.BAR + """
            Mock.allowEvents({"UPDATE_BINDINGS"})
            GetActionInfo = function(slot) if slot == 1 then return "macro", 71 end end
            GetMacroBody = function() return "/cast [mod:" .. key .. "] Consecration(Rank 1); Consecration" end
            key = "shift"
        """)
        g.lua.execute("""
            local d = FPLRotationData
            d.spells.Consecration.cost = 288
            d.ground_ranks = {{rank=1, cost=122, spell_id=26573}}
            local sustain = {priority={"Judgement","Consecration"}, ground_rank=1, seconds=12, spend=240}
            d.plans = {["1 attacker"]={sustain=sustain},["2-4 attackers"]={sustain=sustain}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective sustain")
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            Mock.addon.rotation.R.d.spells["Swift Judgement"].cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual((self.state().name, self.state().pair), ("Consecration", "Judgement"))
        extra = g.ns.rotationView.ui.extra
        self.assertEqual(extra.GetText(extra), "+ Judgement (Fury)")
        self.assertEqual(g.ns.rotation.R.groundID, 26573)
        self.assertIn("Hold SHIFT for Consecration", self.state().sub)
        self.assertEqual(g.ns.rotation.R.pull.reads.ground_button, "matched")
        g.lua.execute("""
            GetBindingAction = function(combo, active)
                if not active then return "" end
                if combo == "1" then return "ACTIONBUTTON1" end
                if combo == "SHIFT-1" then return redirect end
                if combo == "CTRL-1" then return "BONUSACTIONBUTTON1" end
                return ""
            end
            redirect = "ACTIONPAGE1"
        """)
        g.fire("UPDATE_BINDINGS")
        self.assertIn("SHIFT-click Consecration  SHIFT+1 is bound elsewhere", self.state().sub)
        self.assertEqual(g.ns.rotation.R.pull.groundHint.key, "SHIFT")
        for redirect in ('""', '"CLICK ActionButton1:LeftButton"', 'Mock.secret("string", "hidden")'):
            g.lua.execute("redirect = " + redirect)
            g.fire("UPDATE_BINDINGS")
            self.assertIn("Hold SHIFT for Consecration", self.state().sub)
        g.G.key = "ctrl"
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertIn("CTRL-click Consecration  CTRL+1 is bound elsewhere", self.state().sub)
        g.lua.execute("GetBindingAction = function() error('hidden') end")
        g.fire("UPDATE_BINDINGS")
        self.assertIn("Hold CTRL for Consecration", self.state().sub)
        g.lua.execute("""
            local top = Mock.addon.rotation.R.d.spells.Consecration.spell_id
            GetActionInfo = function(slot) if slot == 1 then return "spell", top end end
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertIn("No button matched Consecration Rank 1", self.state().sub)
        g.lua.execute('GetActionInfo = function(slot) if slot == 2 then return "spell", 26573 end end')
        g.fire("ACTIONBAR_SLOT_CHANGED", 2)
        self.assertNotIn("No button matched", self.state().sub)
        self.assertEqual(g.ns.rotation.R.groundMatch, "matched")
        g.lua.execute("GetActionInfo = function() return nil end")
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertNotIn("Hold CTRL", self.state().sub)
        self.assertIn("unmapped", g.ns.rotation.R.pull.reads.ground_button)
        self.assertEqual(g.errors, [])

    def test_encounter_plan_requires_matching_zone_level_and_count(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local d = FPLRotationData
            zone = d.zone
            GetInstanceInfo = function() return zone end
            d.plans = {["1 attacker"]={speed={priority={"Holy Strike"}, seconds=12, spend=125}}}
            d.encounter_plans = {["1 attacker"]={speed={priority={"Holy Shield"}, seconds=24, spend=200}}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective speed")
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        self.assertEqual(self.state().name, "Holy Shield")
        self.assertEqual(r.active.plan.seconds, 24)
        g.G.zone = "Elsewhere"
        self.assertEqual(self.state().name, "Holy Strike")
        g.G.zone = r.d.zone
        r.d.level += 1
        self.assertEqual(self.state().name, "Holy Strike")
        r.d.level -= 1
        self.assertEqual(self.state().name, "Holy Shield")
        self.assertEqual(g.errors, [])

    def test_objectives_and_enemy_history(self):
        g = self.start(HIDDEN_COOLDOWNS + """
            UnitPower = function() return 1700 end
            IsInGroup = function() return false end
            GetInstanceInfo = function() return "Blackfathom Deeps" end
        """)
        g.lua.execute("""
            FPLRotationData.enemies = { ["Blackfathom Deeps"] = {
                [4887] = { samples = 4, seconds = 35, fraction = 0.3 } } }
            local variants = {
                speed = { priority = {"Holy Strike", "Seal of Fury", "Judgement"}, spend = 300, seconds = 30 },
                sustain = { priority = {"Seal of Fury", "Judgement"}, spend = 200, seconds = 30 },
                survival = { priority = {"Holy Shield", "Seal of Fury"}, spend = 350, seconds = 30 } }
            FPLRotationData.plans = { ["1 attacker"] = variants, ["Single boss"] = variants }
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget(dict(name="Ghamoo-ra", level=25, guid="Creature-0-6827-48-11712-4887-00001",
                         classification="worldboss"))
        g.enter_combat()
        # Auto keeps Threat solo against a much lower enemy (switch_thresholds.py: Speed costs mana for no time).
        self.assertEqual(self.state().goal, "HOLD THREAT")
        self.assertTrue(any("(4 kills)" in n for n in self.notes()), self.notes())
        g.slash("/fpl rotation objective speed")
        self.assertEqual(self.state().goal, "DEAL DAMAGE")
        self.assertEqual(self.state().name, "Holy Strike")
        self.assertEqual(self.state().next1, "Seal of Fury")
        self.assertTrue(any("recommended 200" in n for n in self.notes()))
        speed = int(g.ns.rotation.R.budget.split()[3].rstrip(","))
        g.slash("/fpl rotation objective sustain")
        self.assertEqual(self.state().goal, "SAVE MANA")
        sustain = int(g.ns.rotation.R.budget.split()[3].rstrip(","))
        self.assertGreater(sustain - speed, 100)
        g.slash("/fpl rotation objective auto")
        g.lua.execute("UnitPower = function() return 150 end")
        self.assertEqual(self.state().goal, "SAVE MANA")
        g.slash("/fpl rotation objective survival")
        self.assertEqual(self.state().name, "Holy Shield")
        g.slash("/fpl rotation objective threat")
        self.assertEqual(self.state().goal, "HOLD THREAT")
        self.assertIsNone(g.ns.rotation.R.pull.error)
        g.leave_combat()
        self.assertEqual(g.G.FPLRotationDB.accuracy[1].planMana.observed, 150)
        self.assertEqual(g.errors, [])

    def test_a_long_reminder_is_cut_and_leaves_the_width_alone(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.setInstance()
        g.advance(1.5)
        before = g.ns.rotationView.width
        g.lua.execute('Mock.addon.rotation.R.prep = { { kind = "food", name = "%s", count = 3 } }'
                      % ("Very long food name " * 3))
        g.advance(1.5)
        self.assertEqual(g.ns.rotationView.width, before)
        self.assertEqual(len(self.prep()), 1)

    def test_the_state_table_is_reused(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""FPLTestStates = {}
            local render = Mock.addon.rotationView.render
            Mock.addon.rotationView.render = function(st, ...) FPLTestStates[st] = true; return render(st, ...) end""")
        g.enter_combat()
        for _ in range(5):
            self.cast("Consecration")
            g.advance(0.3)
        n = g.lua.eval("(function() local n = 0 for _ in pairs(FPLTestStates) do n = n + 1 end return n end)()")
        self.assertEqual(n, 1)

    def test_hidden_in_combat_has_no_glow(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.enter_combat()
        g.ns.rotation.R.lost = True
        st = self.state()
        self.assertEqual(st.name, "Casts hidden")
        self.assertFalse(st.glow)
        self.assertFalse(any(st.rows[i].on for i in range(1, len(st.rows) + 1)))

    def test_no_data(self):
        g = self.start(data=False)
        g.lua.execute("Mock.addon.rotation.R.rebuild = function() return nil end; Mock.addon.rotation.R.d = nil")
        self.assertEqual(self.state().name, "No rotation data")

    def test_lock_and_scale(self):
        g = self.start()
        frame = g.ns.rotation.R.ui.frame
        self.assertIn("locked", g.slash("/fpl rotation lock")[-1])
        self.assertTrue(g.G.FPLRotationDB.settings.locked)
        drag = frame.GetScript(frame, "OnDragStart")
        g.lua.execute("FPLTestMoved = false; local f = FPLRotationFrame; f.StartMoving = function() "
                      "FPLTestMoved = true end")
        drag(frame)
        self.assertFalse(g.G.FPLTestMoved)
        self.assertIn("unlocked", g.slash("/fpl rotation lock")[-1])
        drag(frame)
        self.assertTrue(g.G.FPLTestMoved)

        g.slash("/fpl rotation scale 1.5")
        self.assertEqual(frame.GetScale(frame), 1.5)
        self.assertEqual(g.G.FPLRotationDB.settings.scale, 1.5)
        self.assertIn("usage", g.slash("/fpl rotation scale 3")[-1])
        self.assertEqual(frame.GetScale(frame), 1.5)
        help_lines = g.slash("/fpl rotation help")
        self.assertTrue(any("rotation lock" in line for line in help_lines))

    def test_fades_out_of_combat_without_an_enemy_target(self):
        g = self.start()
        frame = g.ns.rotation.R.ui.frame
        alpha = lambda: frame.GetAlpha(frame)
        g.clearTarget()
        self.state()
        self.assertEqual(alpha(), 0.6)
        g.setTarget({})
        self.state()
        self.assertEqual(alpha(), 1)
        g.clearTarget()
        g.enter_combat()
        self.state()
        self.assertEqual(alpha(), 1)
        g.leave_combat()
        self.state()
        self.assertEqual(alpha(), 0.6)
        self.assertIn("off", g.slash("/fpl rotation fade")[-1])
        self.assertIs(g.G.FPLRotationDB.settings.fade, False)
        self.state()
        self.assertEqual(alpha(), 1)
        self.assertTrue(any("rotation fade" in line for line in g.slash("/fpl rotation help")))

    def test_badge_glow_colour_and_condition_width(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        lua = g.lua
        self.state()
        self.assertEqual(self.g.ns.rotationView.state.badge, "Count unknown")
        self.assertTrue(self.state().glow)
        # Conditions take their text's width (the mock's 6 px a letter); the name fills the rest of the row.
        widths = lua.eval("(function() local t = {} for i, r in ipairs(Mock.addon.rotationView.ui.rows) do "
                          "if r.cond:IsShown() then t[i] = r.cond:GetWidth() - #r.cond:GetText() * 6 end end "
                          "return t end)()")
        self.assertTrue(all(w in (0, 1) for w in widths.values()), dict(widths))   # 0: no condition

    def test_position_is_the_top_left_corner_and_survives_scale_changes(self):
        g = self.start()
        frame = g.ns.rotation.R.ui.frame
        # Mock geometry: the corner at (100, 600) in the frame's own scale (1).
        g.lua.execute("local f = FPLRotationFrame; f.GetLeft = function() return 100 end; "
                      "f.GetTop = function() return 600 end")
        frame.GetScript(frame, "OnDragStop")(frame)
        point = g.G.FPLRotationDB.settings.point
        self.assertEqual([point[i] for i in range(1, 5)], ["TOPLEFT", "BOTTOMLEFT", 100, 600])
        g.slash("/fpl rotation scale 2")
        point = g.G.FPLRotationDB.settings.point
        self.assertEqual([point[i] for i in range(1, 5)], ["TOPLEFT", "BOTTOMLEFT", 50, 300])
        self.assertEqual(frame.GetScale(frame), 2)
        self.assertEqual(frame.GetPoint(frame)[2:], ("BOTTOMLEFT", 50, 300))

    def test_help_names_lock_and_scale(self):
        g = self.start()
        help_lines = g.slash("/fpl rotation help")
        self.assertTrue(any("rotation lock" in line for line in help_lines))
        self.assertTrue(any("rotation scale" in line for line in help_lines))

    def test_an_error_in_the_view_brings_back_the_plain_text(self):
        g = self.start()
        g.lua.execute("Mock.addon.rotationView.render = function() error('boom') end")
        g.advance(1.1)
        rot = g.ns.rotation.R
        self.assertIsNone(rot.view)
        self.assertIn("boom", rot.view_error)
        self.assertTrue(self.shown(rot.ui.title))
        self.assertTrue(self.text("title").startswith("FPL rotation: "))

    def test_an_unchanged_state_is_not_drawn_again(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        view = g.ns.rotationView
        g.enter_combat()                                              # 10 refreshes a second in a pull
        self.state()
        drawn = view.drawn
        g.advance(2.0)
        self.assertEqual(view.drawn, drawn)
        self.assertGreater(view.skipped, 10)
        self.cast("Consecration")
        self.assertEqual(self.state().name, "Seal of Fury")           # a new pick is drawn
        self.assertEqual(view.drawn, drawn + 1)
        g.slash("/fpl rotation 5+")
        self.assertEqual(self.state().badge, "5+ enemies")               # so is another profile
        self.assertEqual(view.drawn, drawn + 2)

    def test_icons_are_read_once_until_the_spellbook_changes(self):
        g = self.start(HIDDEN_COOLDOWNS + """
            FPLTestIconReads = 0
            local get = C_Spell.GetSpellTexture
            C_Spell.GetSpellTexture = function(...) FPLTestIconReads = FPLTestIconReads + 1; return get(...) end
        """)
        g.setTarget({})
        self.state()
        reads = g.G.FPLTestIconReads
        self.assertGreater(reads, 0)
        for name in ("Consecration", "Seal of Fury", "Judgement"):
            self.cast(name)
            self.state()
        self.assertEqual(g.G.FPLTestIconReads, reads)                 # redrawn three times from the cache
        g.fire("SPELLS_CHANGED")
        self.state()
        self.assertGreater(g.G.FPLTestIconReads, reads)               # read again after a spellbook change

    def test_a_missing_icon_is_read_again_a_few_times(self):
        g = self.start(HIDDEN_COOLDOWNS + """
            local get = C_Spell.GetSpellTexture
            FPLTestNoIcons = true
            C_Spell.GetSpellTexture = function(...) if FPLTestNoIcons then return nil end return get(...) end
        """)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("Mock.addon.rotationView.last, Mock.addon.rotationView.retries = nil, 0")
        g.ns.rotation.R.dirty = True
        g.advance(0.05)
        self.assertTrue(g.ns.rotationView.missing)
        g.lua.execute("FPLTestNoIcons = false")
        self.state()
        self.assertFalse(g.ns.rotationView.missing)                  # drawn again with the icons
        drawn = g.ns.rotationView.drawn
        self.state()
        self.assertEqual(g.ns.rotationView.drawn, drawn)             # and then left alone
        # An icon that never comes stops the redraws after 10 tries.
        g.lua.execute("FPLTestNoIcons = true; Mock.addon.rotationView.icons = {}; Mock.addon.rotationView.last = nil")
        for _ in range(15):
            self.state()
        drawn = g.ns.rotationView.drawn
        self.state()
        self.assertEqual(g.ns.rotationView.drawn, drawn)

    def test_boss_profile_names_its_boss_in_the_header(self):
        g = self.start()
        g.slash("/fpl rotation gahz'rilla")
        self.state()
        self.assertEqual(g.lua.eval("Mock.addon.rotationView.ui.header:GetText()"), "GAHZ'RILLA")
        g.slash("/fpl rotation 2-4")
        self.state()
        self.assertEqual(g.lua.eval("Mock.addon.rotationView.ui.header:GetText()"), "PROTECTION")

    def test_an_error_in_attach_hides_what_it_made(self):
        g = self.start("""
            FPLTestAttachCalls = 0
            local create = UIParent.CreateFontString
        """)
        # A fresh view, attached to a frame whose CreateFontString raises partway through.
        g.lua.execute("""
            local f = CreateFrame("Frame", nil, UIParent)
            f.CreateFontString = function() error("no fonts") end
            FPLTestOK = pcall(Mock.addon.rotationView.attach, f, {})
            pcall(Mock.addon.rotationView.detach)
            FPLTestBgShown = f:GetRegions() and select(1, f:GetRegions()):IsShown()
        """)
        self.assertFalse(g.G.FPLTestOK)
        self.assertFalse(g.G.FPLTestBgShown)

    def test_compact_mode_and_row_count(self):
        g = self.start()
        g.setTarget({})
        st = self.state()
        full = len(st.rows)
        self.assertGreater(full, 4)
        self.assertTrue(any(st.rows[i].cond != "" for i in range(1, full + 1)))
        g.slash("/fpl rotation compact")
        st = self.state()
        self.assertEqual((len(st.rows), len(st.notes)), (0, 0))         # the next actions only
        g.slash("/fpl rotation compact")
        g.slash("/fpl rotation rows 4")
        st = self.state()
        self.assertEqual(len(st.rows), 4)
        g.slash("/fpl rotation rows 9")                                 # refused
        self.assertEqual(g.G.FPLRotationDB.settings.rows, 4)
        g.slash("/fpl rotation rows 8")
        self.assertEqual(len(self.state().rows), full)

    def test_pixel_snapping(self):
        g = self.start("""
            FPLTestSnapped = 0
            PixelUtil = { SetPoint = function(r, ...) FPLTestSnapped = FPLTestSnapped + 1; r:SetPoint(...) end,
                SetHeight = function(r, h) r:SetHeight(h) end, SetWidth = function(r, w) r:SetWidth(w) end }
        """)
        self.state()
        self.assertGreater(g.G.FPLTestSnapped, 8)

    def room(self, g):
        """Each shown row's name width and the width the row leaves it."""
        return g.lua.eval("""(function()
            local V, t = Mock.addon.rotationView, {}
            for i, r in ipairs(V.ui.rows) do
                if r.name:IsShown() then
                    local cond = r.cond:GetWidth()
                    t[i] = { #r.name:GetText() * 6, V.width - (8 + 14 + 16 + 5 + 8) - cond - (cond > 0 and 6 or 0) }
                end
            end
            return t end)()""")

    def test_a_condition_is_cut_before_a_name(self):
        g = self.start()
        g.setTarget({})
        self.state()
        V = g.ns.rotationView
        frame = g.ns.rotation.R.ui.frame
        self.assertEqual(frame.GetWidth(frame), V.width)
        for name_w, room in self.room(g).values():
            self.assertGreaterEqual(room, name_w)                       # no name is cut
        # A long condition is cut, never the name, and the panel keeps its width.
        self.assertEqual(self.wide_state(g, "x" * 90), 300)
        for name_w, room in self.room(g).values():
            self.assertGreaterEqual(room, name_w)

    def wide_state(self, g, cond):
        g.lua.execute("""
            local V = Mock.addon.rotationView
            local st = {}
            for k, v in pairs(V.last) do st[k] = v end
            local when = {}
            for k, v in pairs(st.when) do when[k] = v end
            when[st.profile.priority[1]] = "%s"
            st.when = when
            V.render(st)
        """ % cond)
        return g.ns.rotationView.width

    def test_no_data_panel_uses_the_saved_width(self):
        g = self.start(data=False)
        g.lua.execute("Mock.addon.rotation.R.rebuild = function() return nil end; Mock.addon.rotation.R.d = nil")
        g.slash("/fpl rotation width 400")
        self.state()
        self.assertEqual(g.ns.rotationView.width, 400)

    def test_width_keeps_the_top_left_corner(self):
        g = self.start()
        frame = g.ns.rotation.R.ui.frame
        self.state()
        g.slash("/fpl rotation width 400")
        self.state()
        self.assertEqual(frame.GetWidth(frame), 400)
        self.assertEqual(frame.GetPoint(frame, 1)[0] if isinstance(frame.GetPoint(frame, 1), tuple) else
                         g.lua.eval("(select(1, Mock.addon.rotation.R.ui.frame:GetPoint(1)))"), "TOPLEFT")
        g.slash("/fpl rotation width 50")                                 # refused
        self.assertEqual(g.G.FPLRotationDB.settings.width, 400)
        g.slash("/fpl rotation reset")
        self.assertIsNone(g.G.FPLRotationDB.settings.width)
        self.state()
        self.assertLess(frame.GetWidth(frame), 400)

    def test_resize_grip(self):
        g = self.start("FPLTestCursor = 500; GetCursorPosition = function() return FPLTestCursor, 0 end")
        self.state()
        V = g.ns.rotationView
        grip = V.ui.grip
        self.assertEqual(grip.GetAlpha(grip), 0)
        start = V.width
        g.lua.execute("""
            local g = Mock.addon.rotationView.ui.grip
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 560
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnMouseUp")(g, "LeftButton")
        """)
        self.assertEqual(g.G.FPLRotationDB.settings.width, start + 60)
        # Dragged further than it goes: the smallest width.
        g.lua.execute("""
            local g = Mock.addon.rotationView.ui.grip
            FPLTestCursor = 500
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 200
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnMouseUp")(g, "LeftButton")
        """)
        self.state()
        self.assertEqual((V.width, g.G.FPLRotationDB.settings.width), (220, 220))
        g.slash("/fpl rotation width auto")
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))              # no OnUpdate once let go
        self.state()
        g.slash("/fpl rotation lock")
        g.lua.execute("""
            local g = Mock.addon.rotationView.ui.grip
            g:GetScript("OnMouseDown")(g, "LeftButton")
        """)
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))              # locked: no resizing
        g.slash("/fpl rotation lock")
        # Hiding the panel mid-drag ends the drag and saves the width it reached.
        g.lua.execute("""
            local g = Mock.addon.rotationView.ui.grip
            FPLTestCursor = 500
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 520
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnHide")(g)
        """)
        self.assertIsNone(grip.dragging)
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))
        self.assertEqual(g.G.FPLRotationDB.settings.width, start + 20)

    def test_the_grip_changes_the_width_and_the_height_together(self):
        g = self.start("FPLTestX, FPLTestY = 500, 500; GetCursorPosition = function() return FPLTestX, FPLTestY end")
        g.G.FPLRotationDB.settings.compact = True
        self.state()
        view, settings = g.ns.rotationView, g.G.FPLRotationDB.settings
        frame, drag = view.frame, g.lua.eval("""function(x, y)
            local g = Mock.addon.rotationView.ui.grip
            FPLTestX, FPLTestY = 500, 500
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestX, FPLTestY = 500 + x, 500 - y           -- y grows upwards on the screen, and here downwards
            g:GetScript("OnUpdate")(g, 0.01)
            local w, h = Mock.addon.rotationView.frame:GetSize()
            g:GetScript("OnMouseUp")(g, "LeftButton")
            return w, h
        end""")

        def size():
            self.state()
            return frame.GetWidth(frame), frame.GetHeight(frame)
        self.assertEqual(size(), (300, 184))
        self.assertEqual(drag(40, 56), (340, 240))                      # follows the cursor while it is held
        self.assertEqual((settings.width, settings.height), (340, 240))
        self.assertEqual(size(), (340, 240))
        drag(0, -20)
        self.assertEqual((settings.width, settings.height), (340, 220))
        drag(-500, -500)
        self.assertEqual(size(), (220, 160))
        drag(500, 500)
        self.assertEqual(size(), (420, 320))
        g.slash("/fpl rotation height 159")                             # refused
        self.assertEqual(settings.height, 320)
        g.slash("/fpl rotation height 200")
        self.assertEqual(size(), (420, 200))
        # The ability list has its own height, and the chosen one is back with Compact.
        g.slash("/fpl rotation compact")
        self.assertGreater(size()[1], 200)
        g.slash("/fpl rotation compact")
        self.assertEqual(size(), (420, 200))
        g.slash("/fpl rotation reset")
        self.assertEqual((settings.width, settings.height), (None, None))
        self.assertEqual(size(), (300, 184))
        self.assertEqual(g.errors, [])

    def test_aura_note(self):
        g = self.start()
        g.setTarget({})
        def notes():
            st = self.state()
            return [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any(n.startswith("Aura") for n in notes()))         # no field: no line
        g.lua.execute('Mock.addon.rotation.R.aura = '
                      '{ name = "Devotion Aura", value = 25.3, running = "Retribution Aura" }')
        self.assertEqual(notes()[0], "Aura: Devotion (now Retribution)")
        drawn = g.ns.rotationView.drawn
        self.state()
        self.assertEqual(g.ns.rotationView.drawn, drawn)                 # unchanged: not drawn again
        g.lua.execute('Mock.addon.rotation.R.aura = { name = "Devotion Aura", value = 25.3 }')
        self.assertEqual(notes()[0], "Aura: Devotion (none up)")
        g.slash("/fpl rotation compact")
        self.assertEqual(notes(), ["Aura: Devotion (none up)"])            # compact keeps it
        g.lua.execute('Mock.addon.rotation.R.aura = '
                      '{ name = "Devotion Aura", value = 25.3, running = "Devotion Aura" }')
        self.assertEqual(notes(), [])                                      # already up: nothing
        g.lua.execute("Mock.addon.rotation.R.aura = nil")
        self.assertEqual(notes(), [])

    def test_aura_by_pull_size_note_before_a_pull(self):
        g = self.start()
        g.setTarget({})
        def notes():
            st = self.state()
            return [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any(n.startswith("Aura by pull size") for n in notes()))
        g.lua.execute("""
            local R = Mock.addon.rotation.R
            for _, p in ipairs(R.d.profiles) do
                if p.kind == "pack" then p.aura = p.min == 1 and "Retribution Aura" or "Devotion Aura" end
            end
            R.d = setmetatable({}, {__index = R.d})          -- a new table, as a rebuild makes
        """)
        self.assertIn("Aura by pull size: Retribution 1;  Devotion 2-4, 5+", notes())
        g.slash("/fpl rotation objective threat")       # Threat picks its aura by its own values
        self.assertFalse(any(n.startswith("Aura by pull size") for n in notes()))
        g.slash("/fpl rotation objective auto")
        g.enter_combat()
        self.assertFalse(any(n.startswith("Aura by pull size") for n in notes()))
        self.assertEqual(g.errors, [])

    BRONZE = """
        local dm, chat = {}, {}
        EllesmereUI = { IS_FOREVER = true, ELLESMERE_GREEN = { r = .1, g = .8, b = .6 },
            _ModuleNS = { EllesmereUIDamageMeters = dm, EllesmereUIChat = chat },
            FOREVER_BORDER = { fill = 2.75, shade = 3 }, FOREVER_HEAVY = { fill = 3, band = 6, k = .9 } }
        local e = EllesmereUI
        Reads, Rings, Kind = 0, 0, "heavy"
        function dm.DMFvKindShared() Reads = Reads + 1; return Kind end
        function chat.ChatFvKind() return "textured" end
        function e.ForeverBorderOK() return true end
        function e.ForeverHeavyOK() return true end
        function e.ForeverBorder(host, _, _, _, kind)
            Rings = Rings + 1
            return { host = host, kind = kind }
        end
        function e.ForeverHeavy(host) return e.ForeverBorder(host, nil, nil, nil, "heavy") end
        function e.ForeverBorderSeat(ring, owner)
            Ring, Owner = ring, owner
        end
        e.ForeverHeavySeat = e.ForeverBorderSeat
        C_Texture = { GetAtlasInfo = function(name)
            if name == "ui-questtracker-primary-objective-header" then
                return { file = 123, leftTexCoord = 0, rightTexCoord = 1, topTexCoord = 0, bottomTexCoord = 1 }
            end
        end }
    """

    def test_forever_border(self):
        g = self.start(self.BRONZE)
        g.setTarget({})
        before = self.state().name
        ui = g.ns.rotationView.ui
        self.assertEqual(g.G.Rings, 0)
        g.slash("/fpl rotation eui")
        self.assertEqual(self.state().name, before)
        self.assertEqual(g.G.Rings, 1)
        self.assertTrue(g.lua.eval("Owner == Mock.addon.rotationView.frame and Ring.host:GetParent() == Owner"))
        self.assertEqual(g.G.Ring.kind, "heavy")
        self.assertEqual(g.lua.eval("Ring.host:GetScale()"), .9)
        self.assertFalse(any(self.shown(t) for t in (ui.bg, ui.edge[1], ui.inner[1], ui.headSep)))
        self.assertEqual(ui.bronze.header.GetTexture(ui.bronze.header), 123)
        self.assertEqual(ui.bronze.body.GetPoint(ui.bronze.body)[3:], (3, -3))
        g.slash("/fpl rotation compact")
        g.slash("/fpl rotation width 370")
        self.assertFalse(len(self.state().notes))
        self.assertGreaterEqual(g.lua.eval("Owner:GetWidth()"), 370)
        self.assertFalse(self.shown(ui.headSep))
        self.assertEqual((g.G.Rings, g.G.Reads), (1, 1))
        heavy = ui.bronze
        g.slash("/fpl rotation eui")
        self.state()
        self.assertTrue(all(self.shown(t) for t in (ui.bg, ui.edge[1], ui.inner[1], ui.headSep)))
        self.assertFalse(any(self.shown(t) for t in (heavy.host, heavy.header, heavy.body)))
        g.slash("/fpl rotation eui")
        self.state()
        self.assertEqual(g.G.Rings, 1)
        self.assertTrue(g.lua.eval("Ring.host:IsShown()"))
        g.lua.execute("Mock.addon.rotationView.detach()")
        self.assertFalse(any(self.shown(t) for t in (heavy.host, heavy.header, heavy.body)))
        self.assertEqual(g.errors, [])

    def test_forever_slim_and_chat(self):
        for kind, expected in (('"slim"', "slim"), ("nil", "textured")):
            with self.subTest(kind=kind):
                g = self.start(self.BRONZE + "Kind = " + kind + "; C_Texture = nil")
                g.slash("/fpl rotation eui")
                self.state()
                self.assertEqual(g.G.Rings, 1)
                self.assertEqual(g.G.Ring.kind, expected)
                ui = g.ns.rotationView.ui
                self.assertEqual(ui.bronze.body.GetPoint(ui.bronze.body)[3:], (2.75, -2.75))
                self.assertTrue(self.shown(ui.headSep))
                self.assertEqual(g.errors, [])

    def test_forever_unavailable(self):
        for change in ("e.ForeverHeavy = nil", "e.ForeverHeavySeat = function() error('missing art') end",
                       "e.ForeverBorderOK = function() return false end", "e._ModuleNS = nil"):
            with self.subTest(change=change):
                g = self.start(self.BRONZE + change)
                g.slash("/fpl rotation eui")
                self.state()
                ui = g.ns.rotationView.ui
                self.assertTrue(all(self.shown(t) for t in (ui.bg, ui.edge[1], ui.inner[1], ui.headSep)))
                self.assertEqual(ui.edge[1].GetTexture(ui.edge[1])[1], 0.671)
                self.assertEqual(g.errors, [])

    def test_panel_theme(self):
        g = self.start("""
            EllesmereUI = { ELLESMERE_GREEN = { r = 0.1, g = 0.8, b = 0.6 },
                DARK_BG = { r = 0.2, g = 0.1, b = 0.1 },
                BORDER_COLOR = { r = 0.3, g = 0.4, b = 0.5, a = 0.7 } }
        """)
        g.setTarget({})
        self.state()
        ui = "Mock.addon.rotationView.ui."

        def colors():
            return [g.lua.eval(ui + part + ":GetTexture()[1]") for part in
                    ("bg", "edge[1]", "headSep", "bar", "rows[1].bar")]

        default = colors()
        g.slash("/fpl rotation eui")
        self.state()
        self.assertEqual(colors(), [0.2, 0.3, 0.1, 0.1, 0.1])
        self.assertEqual(g.lua.eval(ui + "edge[1]:GetTexture()[4]"), 0.7)
        self.assertEqual(g.lua.eval("(" + ui + "name:GetTextColor())"), 0.1)
        g.lua.execute("EllesmereUI.ELLESMERE_GREEN.r = 0.9; Mock.addon.rotationView.last = nil")
        self.state()
        self.assertEqual(colors(), [0.2, 0.3, 0.9, 0.9, 0.9])
        g.slash("/fpl rotation eui")
        self.state()
        self.assertEqual(colors(), default)
        self.assertEqual(g.lua.eval("(" + ui + "name:GetTextColor())"), 1)

    def test_ellesmereui_style(self):
        g = self.start("""
            EllesmereUI = { ELLESMERE_GREEN = { r = 0.1, g = 0.8, b = 0.6 },
                GetFontPath = function() return "Interface\\AddOns\\EllesmereUI\\media\\fonts\\EUI Highway.ttf" end,
                GetFontOutlineFlag = function() return "" end }
        """)
        g.setTarget({})
        self.state()
        header = "Mock.addon.rotationView.ui.header"
        fonts = lambda: dict(g.lua.eval("""(function() local t, ui = {}, Mock.addon.rotationView.ui
            for i, fs in ipairs({ ui.header, ui.name, ui.sub, ui.rows[1].name, ui.rows[1].num }) do
            local path, size = fs:GetFont() t[i] = path .. "@" .. tostring(size) end return t end)()""").items())
        before = fonts()
        self.assertGreater(len(set(f.split("@")[1] for f in before.values())), 1, before)   # several sizes in use
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.863, places=2)   # off by default: gold
        g.slash("/fpl rotation eui")
        self.state()
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.1, places=2)
        self.assertIn("EUI Highway", g.lua.eval("(" + header + ":GetFont())"))
        # Every font string, the rows too, takes EllesmereUI's font at its own size; ones made later as well.
        styled = fonts()
        self.assertTrue(all("EUI Highway" in f for f in styled.values()), styled)
        self.assertEqual({i: f.split("@")[1] for i, f in styled.items()},
                         {i: f.split("@")[1] for i, f in before.items()})
        g.slash("/fpl rotation rows 3")
        self.state()
        g.lua.execute('Mock.addon.rotation.R.aura = { name = "Devotion Aura", value = 5 }')
        g.slash("/fpl rotation rows 8")
        self.state()
        self.assertTrue(g.lua.eval('(Mock.addon.rotationView.ui.notes[1].text:GetFont()):find("EUI Highway") ~= nil'))
        # The next row's number takes the accent.
        self.assertAlmostEqual(g.lua.eval("""(function() for _, r in ipairs(Mock.addon.rotationView.ui.rows) do
            if r.bar:IsShown() then return (r.num:GetTextColor()) end end end)()""") or 0.1, 0.1, places=2)
        # A font changed in EllesmereUI shows at the next change.
        g.lua.execute('EllesmereUI.GetFontPath = function() return "Fonts\\ARIALN.TTF" end')
        g.slash("/fpl rotation compact")
        self.state()
        self.assertIn("ARIALN", g.lua.eval("(" + header + ":GetFont())"))
        g.slash("/fpl rotation compact")
        g.lua.execute("EllesmereUI.ELLESMERE_GREEN.r = 0.9; Mock.addon.rotationView.last = nil")    # the accent changed
        self.state()
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.9, places=2)
        g.slash("/fpl rotation eui")
        self.state()
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.863, places=2)
        # Off again, every font string has the game's font at its size.
        after = fonts()
        self.assertEqual({i: after[i] for i in before}, before)

    def test_ellesmereui_style_without_ellesmereui(self):
        g = self.start()
        g.slash("/fpl rotation eui")
        self.state()
        self.assertAlmostEqual(g.lua.eval("(Mock.addon.rotationView.ui.header:GetTextColor())"), 0.863, places=2)

    def test_no_missing_widget_methods(self):
        g = self.start()
        self.state()
        self.assertEqual([w for w in g.warnings if "has no method or field" in w], [])


class PanelBase(StyledBase):
    """The compact panel in a pull, and cues offered to it."""
    COMPACT = True

    def pull(self, *priority):
        """A pull with every cost known and, when given, this ability order."""
        g = self.start(HIDDEN_COOLDOWNS)
        g.G.FPLTestOrder = g.to_lua(list(priority)) if priority else None
        g.lua.execute("""
            for _, rule in pairs(FPLRotationData.spells) do rule.cost = 10 end
            UnitPower = function() return 1000 end
            C_Spell.IsSpellUsable = function() return true, false end
            Mock.addon.rotation.R.rebuild()
            order = function(list)
                for _, p in ipairs(Mock.addon.rotation.R.d.profiles) do
                    p.priority = list or p.priority
                    p.variants = { threat = p, survival = p, sustain = p, speed = p }
                end
            end
            order(FPLTestOrder)
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        return g

    def offer(self, key, **cue):
        armed = cue.pop("alpha", None)
        table = self.g.to_lua({"icon": "Interface\\Icons\\Test", **cue})
        if armed is not None:
            table["color"] = self.color(armed)
        self.g.ns.rotationView.offer(key, table)

    def color(self, alpha):
        return self.g.lua.eval("CreateColor(1, 0.3, 0.2, %s)" % alpha)

    def titles(self, field):
        return [cue.title for cue in self.state()[field].values()]


class CombatPanel(PanelBase):
    """What the panel shows since the redesign: the action, the Judgement beside it, "Likely next" and the cues."""

    def test_compact_becomes_the_look_once_and_the_players_later_choice_stays(self):
        g = self.start()
        g.setTarget({})
        self.assertEqual(len(self.state().rows), 0)
        g.slash("/fpl rotation compact")
        self.assertGreater(len(self.state().rows), 0)
        saved = g.G.FPLRotationDB.settings
        self.assertEqual((saved.compact, saved.layout), (False, 2))
        from harness import Game
        for settings, compact in (("compact = false", True), ("compact = false, layout = 2", False)):
            with self.subTest(settings=settings):
                again = Game(addon_files=[*CORE_FILES, *ROTATION, *VIEW], prelude=(
                    "FPLRotationDB = { settings = { shown = true, %s } }" % settings), unverified=True)
                self.g = again
                self.install(None)
                again.login()
                self.state()
                self.assertEqual(again.G.FPLRotationDB.settings.compact, compact)

    def test_the_cast_is_big_and_the_judgement_beside_it_in_either_order(self):
        g = self.pull()
        g.lua.execute("""
            glowed = {}
            Mock.addon.rotation.R.glow = function(names, kinds)
                glowed = {}
                for _, name in ipairs(names or {}) do glowed[name] = kinds[name] end
            end
        """)
        for order in (["Holy Strike", "Judgement"], ["Judgement", "Holy Strike"]):
            with self.subTest(order=order):
                g.G.order(g.to_lua(order))
                st = self.state()
                self.assertEqual((st.name, st.pair), ("Holy Strike", "Judgement"))
                self.assertEqual(g.ns.rotationView.ui.extra.GetText(g.ns.rotationView.ui.extra), "+ Judgement (Fury)")
                self.assertEqual((g.G.glowed["Holy Strike"], g.G.glowed["Judgement"]), ("gold", "gold"))
        self.assertEqual(g.errors, [])

    def test_likely_next_names_two_casts_and_no_judgement(self):
        g = self.pull("Consecration", "Judgement", "Holy Shield", "Swift Judgement", "Holy Strike")
        st = self.state()
        self.assertEqual((st.name, st.next1, st.next2), ("Consecration", "Holy Shield", "Holy Strike"))
        ui = g.ns.rotationView.ui
        self.assertTrue(self.shown(ui.strip))
        height = g.ns.rotationView.frame.GetHeight(g.ns.rotationView.frame)
        g.G.FPLRotationDB.settings.upcoming = False
        st = self.state()
        self.assertEqual((st.next1, st.next2, self.shown(ui.strip)), (None, None, False))
        self.assertEqual(g.ns.rotationView.frame.GetHeight(g.ns.rotationView.frame), height)
        self.assertEqual(g.errors, [])

    def test_the_panel_shows_one_red_cue_then_two_blue_ones(self):
        g = self.pull()
        self.offer("a", kind="blue", title="Blue three", order=3)
        self.offer("b", kind="blue", title="Blue one", order=1)
        self.offer("c", kind="red", title="Red two", order=2)
        self.offer("d", kind="blue", title="Blue two", order=2)
        self.offer("e", kind="red", title="Red one", order=1)
        self.assertEqual(self.titles("cues"), ["Red one", "Blue one", "Blue two"])
        g.ns.rotationView.offer("e", None)
        g.ns.rotationView.offer("b", None)
        self.assertEqual(self.titles("cues"), ["Red two", "Blue two", "Blue three"])
        for key in "acd":
            g.ns.rotationView.offer(key, None)
        self.assertEqual(self.titles("cues"), [])
        self.assertFalse(self.shown(g.ns.rotationView.ui.cues[1].title))
        self.assertEqual(g.errors, [])

    def test_an_offer_that_changes_nothing_draws_nothing(self):
        g = self.pull()
        view = g.ns.rotationView
        self.offer("a", kind="blue", title="Test Gem", sub="Ready")
        self.state()
        drawn, revision = view.drawn, view.revision
        self.offer("a", kind="blue", title="Test Gem", sub="Ready")
        view.offer("never offered", None)
        self.state()
        self.assertEqual((view.drawn, view.revision), (drawn, revision))
        self.offer("a", kind="blue", title="Test Gem", sub="4 in bags")
        self.state()
        self.assertEqual(view.drawn, drawn + 1)

    def test_a_gold_cue_stands_beside_the_action_only_without_a_judgement(self):
        g = self.pull("Holy Strike")
        self.offer("gem", kind="gold", title="Test Gem")
        st = self.state()
        self.assertEqual((st.name, st.pair, len(st.cues)), ("Holy Strike", "Test Gem", 0))
        ui = g.ns.rotationView.ui
        g.ns.rotationView.focus("Test Ogre")                    # the enemy belongs to the cast, not to the item
        self.state()
        self.assertEqual(ui.extra.GetText(ui.extra), "On Test Ogre, + Test Gem")
        g.G.order(g.to_lua(["Holy Strike", "Judgement"]))
        self.assertEqual(self.state().pair, "Judgement")
        self.assertEqual(ui.extra.GetText(ui.extra), "+ Judgement (Fury) on Test Ogre")
        self.assertEqual(g.errors, [])

    def test_armed_cues_share_one_place_and_move_nothing(self):
        g = self.pull()
        self.state()
        view = g.ns.rotationView
        height = view.frame.GetHeight(view.frame)
        self.offer("mana", kind="blue", title="Mana potion", order=1, alpha=0)
        self.offer("health", kind="red", title="Healing potion", order=2, alpha=0)
        self.assertEqual(self.titles("armed"), ["Healing potion", "Mana potion"])
        self.assertEqual(self.titles("cues"), [])
        self.assertEqual(view.frame.GetHeight(view.frame), height)
        first, second = view.ui.armed[1], view.ui.armed[2]
        self.assertGreater(first.GetFrameLevel(first), second.GetFrameLevel(second))
        self.assertEqual(first.GetPoint(first, 1)[2:], second.GetPoint(second, 1)[2:])

        def alphas():
            return g.lua.eval("""(function() local r, s = Mock.addon.rotationView.ui.armed[1], Mock.F.state
                local _, _, _, words = r.title:GetTextColor()
                return s[r.icon].vertex[4] .. " " .. words .. " " .. s[r.bg].vertex[4] end)()""")

        self.assertEqual(alphas().replace(".0", ""), "0 0 0")
        drawn = view.drawn
        view.recolor("health", self.color(1))                   # the client's answer changed: no new layout
        self.assertEqual(alphas().replace(".0", ""), "1 1 1")
        self.assertEqual(view.drawn, drawn)
        # A blue cue that is due gives the armed ones its place.
        self.offer("gem", kind="blue", title="Test Gem")
        self.state()
        self.assertEqual(first.GetPoint(first, 1)[2], "TOPLEFT")
        self.assertEqual(g.errors, [])

    def test_the_action_names_the_enemy_it_is_for_only_when_the_name_is_readable(self):
        g = self.pull()
        self.state()
        view = g.ns.rotationView
        text = lambda: view.ui.extra.GetText(view.ui.extra) or ""
        view.focus("Test Ogre")
        self.state()
        self.assertTrue(text().endswith("n Test Ogre"), text())
        view.focus(g.secret("string", "name"))
        self.state()
        self.assertNotIn("Ogre", text())
        self.assertEqual(g.errors, [])

    def test_the_header_opens_preparation_only_out_of_combat_and_the_cross_hides_the_panel(self):
        g = self.start()
        self.state()
        g.lua.execute("opened = {}; Mock.addon.ui.open = function(name) opened[#opened + 1] = name end")
        ui = g.ns.rotationView.ui
        click = lambda b: b.GetScript(b, "OnClick")(b, "LeftButton")
        g.enter_combat()
        click(ui.head)
        self.assertEqual(len(g.G.opened), 0)
        g.leave_combat()
        click(ui.head)
        self.assertEqual(list(g.G.opened.values()), ["prep"])
        click(ui.close)
        self.assertFalse(self.shown(g.ns.rotationView.frame))
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
