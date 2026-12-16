"""Self-tests of the mock and the harness (no addon loaded: Game(addon_files=[]))."""

import os
import re
import unittest

from lupa.lua51 import LuaError
from harness import DEFAULT_STEP, FIXTURES_DIR, REPO_DIR, SECRET, Game, parse_sv_with_slpp, read_text, slpp_view, to_py

SV_FIXTURE = os.path.join(FIXTURES_DIR, "sv_v1_real.lua")


def bare(**kw):
    return Game(addon_files=[], **kw)


class LuaMixin(object):
    def run_lua(self, code):
        return self.g.lua.execute(code)

    def pcall_msg(self, expr):
        """Runs `expr` under the addon's pcall; returns the error message (or None)."""
        res = self.g.lua.execute("local ok, err = pcall(function() local s = UnitPower('player', 0); return %s end)\n"
                                 "if ok then return nil end return tostring(err)" % expr)
        return res


class SandboxTest(LuaMixin, unittest.TestCase):
    def setUp(self):
        self.g = bare()

    def test_removed_libraries(self):
        for name in ("os", "io", "require", "package", "debug", "dofile", "loadfile", "python", "module"):
            self.assertIsNone(self.g.G[name], name)

    def test_clock(self):
        self.assertAlmostEqual(self.g.G.GetTime(), 12345.678, places=3)
        t0 = self.g.G.time()
        self.g.advance(0.95)
        self.assertEqual(self.g.G.time(), t0, "time() must tick only at whole seconds")
        self.g.advance(0.05)
        self.assertEqual(self.g.G.time(), t0 + 1)
        self.assertAlmostEqual(self.g.G.GetTime(), 12346.678, places=3)
        self.assertEqual(self.g.G.date("%Y-%m-%d %H:%M:%S", 1796784041), "2026-12-08 21:40:41")
        self.assertEqual(self.g.G.GetServerTime(), self.g.G.time())

    def test_format_big_integers(self):
        self.assertEqual(self.run_lua("return string.format('%d', 3000000000)"), "3000000000")
        self.assertEqual(self.run_lua("return format('%08x', 4294967295)"), "ffffffff")
        self.assertEqual(self.run_lua("return format('%5.1f|%s', 2.25, 'x')"), "  2.2|x")

    def test_string_helpers(self):
        self.assertEqual(self.run_lua("return select('#', strsplit(':', 'a:b::c'))"), 4)
        self.assertEqual(self.run_lua("local a, b = strsplit(' ', 'probe cleu stop', 2) return b"), "cleu stop")
        self.assertEqual(self.run_lua("return strtrim('  x y \\n')"), "x y")
        self.assertEqual(self.run_lua("return strjoin(',', 'a', 'b')"), "a,b")
        self.assertEqual(self.run_lua("return bit.band(0xF0F0, 0xFF00)"), 0xF000)
        self.assertEqual(self.run_lua("return bit.bxor(5, 3)"), 6)
        self.assertEqual(self.run_lua("return bit.lshift(1, 31)"), 2147483648)
        self.assertEqual(self.run_lua("return bit.rshift(4294967295, 28)"), 15)


class SecretTest(LuaMixin, unittest.TestCase):
    def setUp(self):
        self.g = bare()

    def test_unit_power_is_secret(self):
        self.assertTrue(self.run_lua("return issecretvalue(UnitPower('player', 0))"))
        self.assertTrue(self.run_lua("return issecretvalue(UnitPowerPercent('player', 0))"))
        self.assertEqual(self.run_lua("return type(UnitPower('player', 0))"), "number")
        self.assertTrue(self.run_lua("return C_Secrets.ShouldUnitPowerBeSecret('player')"))
        self.assertEqual(self.run_lua("return UnitPowerMax('player', 0)"), 1949)

    def test_operations_raise(self):
        for expr in ("s + 1", "1 - s", "s * 2", "-s", "s .. 'x'", "'x' .. s", "s < 5", "5 <= s", "#s", "s.x",
                     "s()", "s == UnitPower('player', 0)"):
            msg = self.pcall_msg(expr)
            self.assertIsNotNone(msg, expr)
            self.assertIn("secret", msg, expr)
        for expr in ("tonumber(s)", "math.floor(s)", "string.format('%d', s)", "format('%s', s)"):
            self.assertIn("attempt to perform numeric conversion on a secret number value", self.pcall_msg(expr), expr)

    def test_tostring_gives_secret_string(self):
        self.assertTrue(self.run_lua("return issecretvalue(tostring(UnitPower('player', 0)))"))
        self.assertEqual(self.run_lua("return type(tostring(UnitPower('player', 0)))"), "string")
        self.assertIn("secret", self.pcall_msg("tostring(s) .. ''"))

    def test_is_secret_anywhere(self):
        self.assertEqual(self.run_lua("return Mock.isSecretAnywhere({ a = { 1, { b = UnitPower('player', 0) } } })"),
                         "DB.a[2].b")
        self.assertIsNone(self.run_lua("return Mock.isSecretAnywhere({ a = { 1, 2 }, b = 'x' })"))
        self.assertEqual(self.run_lua("return Mock.isSecretAnywhere({ a = { [UnitPower('player', 0)] = 1 } })"),
                         "DB.a[<secret key>]")
        self.assertEqual(self.run_lua("return Mock.isSecretAnywhere({ a = { [{ UnitPower('player', 0) }] = 1 } })"),
                         "DB.a[<table key>][1]")
        self.assertEqual(self.run_lua("return Mock.isSecretAnywhere(UnitPower('player', 0), 'x')"), "x")
        self.assertIsNone(self.run_lua("local t = { } t.self = t return Mock.isSecretAnywhere(t)"), "cycles end")

    def test_unit_power_is_secret_for_every_unit(self):
        self.g.setTarget({})
        for unit in ("player", "target", "party1", "focus"):
            self.assertTrue(self.run_lua("return issecretvalue(UnitPower('%s', 0)) and issecretvalue(UnitPower('%s'))"
                                         % (unit, unit)), unit)

    def test_equality_limit_of_lua51(self):
        # Lua 5.1 compares a userdata with a number without asking the metatable: the result
        # is false and no error is raised. The real client raises; the mock cannot.
        self.assertIs(self.run_lua("return UnitPower('player', 0) == 5"), False)
        self.assertIn("secret", self.pcall_msg("s == UnitPower('player', 0)"))

    def test_combat_secrets(self):
        self.g.setHealth(3956)                          # SYNTHETIC: readable out of combat; combat hides it
        self.assertEqual(self.run_lua("return UnitHealth('player')"), 3956)
        self.assertEqual(self.run_lua("return select('#', UnitDetailedThreatSituation('player', 'target'))"), 0)
        self.g.setTarget({"name": "Ridge Stalker Patriarch", "level": 41})
        self.assertEqual(self.run_lua("return select('#', UnitDetailedThreatSituation('player', 'target'))"), 0,
                         "out of combat UDTS returns nothing even with a target (probe 0.1.2)")
        self.assertIsNone(self.run_lua("return UnitThreatSituation('player', 'target')"))
        self.g.enter_combat()
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"))
        self.assertEqual(self.run_lua("return UnitDetailedThreatSituation('player', 'target')"),
                         (True, 3, 100, 255, 1099), "plain in combat (Forever 2026-12-09, 18 pulls)")
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('target'))"), "health is secret for every unit")
        self.assertTrue(self.run_lua("return issecretvalue(UnitThreatSituation('player', 'target'))"))
        plain = to_py(self.run_lua("""
            local a = C_UnitAuras.GetAuraDataByIndex('player', 1, 'HELPFUL')
            local out = {}
            for k, v in pairs(a) do if not issecretvalue(v) and k ~= 'points' then out[#out + 1] = k end end
            return out"""))
        self.assertEqual(plain, ["auraInstanceID"], "in combat every aura field but auraInstanceID is secret")
        self.assertEqual(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 1).auraInstanceID"), 5)
        self.assertEqual(self.run_lua("return IsInInstance()"), (False, "none"))
        self.g.mock.secretInstanceInCombat = True
        self.assertTrue(self.run_lua("local a, b = IsInInstance() return issecretvalue(a) and issecretvalue(b)"))
        self.g.mock.secretAurasInCombat = False
        self.assertEqual(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 1).spellId"), 2580)
        self.g.leave_combat()
        self.assertEqual(self.run_lua("return UnitHealth('player')"), 3956)
        self.assertEqual(self.run_lua("return IsInInstance()"), (False, "none"))
        self.assertEqual(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 1).icon"), 136025)


    def test_player_health_is_secret_even_out_of_combat(self):
        # 2026-12-09, out of combat: <secret> in Zul'Farrak (probe 0.2.0, two snapshots) and in
        # Tanaris (a snapshot after leaving)
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"))
        self.g.setInstance({"name": "Zul'Farrak"})
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"))
        self.g.leaveInstance()
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"))
        self.g.setHealth(3956)                          # SYNTHETIC: a health that can be read
        self.assertEqual(self.run_lua("return UnitHealth('player')"), 3956)

    def test_restriction_calls_need_a_type(self):
        # probe 0.2.0: called bare, both raise with the usage text (no position)
        for fn, var in (("IsAddOnRestrictionActive", "active"), ("GetAddOnRestrictionState", "state")):
            msg = self.run_lua("local ok, e = pcall(C_RestrictedActions.%s) return e" % fn)
            self.assertEqual(msg, "bad argument #1 to '?' (Usage: local %s = C_RestrictedActions.%s(type))" % (var, fn))
        self.assertIs(self.run_lua("return C_RestrictedActions.IsAddOnRestrictionActive(0)"), False)


class FramesEventsTimersTest(LuaMixin, unittest.TestCase):
    def setUp(self):
        self.g = bare()
        self.run_lua("""
            LOG = {}
            local f = CreateFrame("Frame", "TestFrameA")
            f:SetScript("OnEvent", function(self, event, ...) LOG[#LOG + 1] = "A:" .. event end)
            f:RegisterEvent("PLAYER_LOGIN")
            local g = CreateFrame("Frame")
            g:SetScript("OnEvent", function(self, event, ...) LOG[#LOG + 1] = "B:" .. event; error("boom") end)
            g:RegisterEvent("PLAYER_LOGIN")
            local h = CreateFrame("Frame")
            h:SetScript("OnEvent", function(self, event, unit)
                LOG[#LOG + 1] = "C:" .. event .. ":" .. tostring(unit)
            end)
            h:RegisterUnitEvent("UNIT_AURA", "player")
        """)

    def log(self):
        return to_py(self.g.G.LOG) or []

    def test_dispatch_order_and_errors(self):
        self.assertEqual(self.g.fire("PLAYER_LOGIN"), 2)
        self.assertEqual(self.log(), ["A:PLAYER_LOGIN", "B:PLAYER_LOGIN"])
        errs = self.g.errors
        self.assertEqual(len(errs), 1)
        self.assertEqual(errs[0]["where"], "event PLAYER_LOGIN")
        self.assertIn("boom", errs[0]["msg"])
        self.assertIsNotNone(self.g.G.TestFrameA)

    def test_unit_event_filter(self):
        self.g.fire("UNIT_AURA", "target")
        self.g.fire("UNIT_AURA", "player")
        self.assertEqual(self.log(), ["C:UNIT_AURA:player"])

    def test_unknown_event_raises_literal_message(self):
        msg = self.run_lua("local ok, err = pcall(function() TestFrameA:RegisterEvent('LEARNED_SPELL_IN_TAB') end) "
                           "return err")
        self.assertEqual(msg, 'TestFrameA:RegisterEvent(): TestFrameA:RegisterEvent(): Attempt to register unknown '
                              'event "LEARNED_SPELL_IN_TAB"')

    def test_cleu_is_forbidden(self):
        self.run_lua("""
            FORB = {}
            local w = CreateFrame("Frame")
            w:RegisterEvent("ADDON_ACTION_FORBIDDEN")
            w:SetScript("OnEvent", function(_, event, addon, func) FORB[#FORB + 1] = addon .. "|" .. func end)
            OK_CLEU = pcall(function() TestFrameA:RegisterEvent("COMBAT_LOG_EVENT_UNFILTERED") end)
        """)
        self.assertTrue(self.g.G.OK_CLEU, "registering CLEU must not raise")
        self.assertEqual(to_py(self.g.G.FORB), ["ForeverProtLogger|UNKNOWN()"])
        self.assertEqual(len(self.g.forbidden), 1)
        self.assertFalse(self.run_lua("return TestFrameA:IsEventRegistered('COMBAT_LOG_EVENT_UNFILTERED')"))

    def test_timers(self):
        self.run_lua("""
            T = {}
            C_Timer.After(2, function() T[#T + 1] = "after2" end)
            C_Timer.After(1, function() T[#T + 1] = "after1" end)
            local h = C_Timer.NewTimer(1.5, function() T[#T + 1] = "timer" end)
            local h2 = C_Timer.NewTimer(1.2, function() T[#T + 1] = "cancelled" end)
            h2:Cancel()
            CANCELLED = h2:IsCancelled()
            C_Timer.NewTicker(0.5, function() T[#T + 1] = "tick" end, 3)
            C_Timer.After(0.3, function() error("timer boom") end)
        """)
        self.g.advance(3)
        # equal due times run in creation order: the timer (created first) before the third tick
        self.assertEqual(to_py(self.g.G.T), ["tick", "after1", "tick", "timer", "tick", "after2"])
        self.assertTrue(self.g.G.CANCELLED)
        self.assertEqual(len(self.g.errors), 1)
        self.assertIn("timer boom", self.g.errors[0]["msg"])

    def test_onupdate_only_when_shown(self):
        self.run_lua("""
            N = 0
            U = CreateFrame("Frame")
            U:SetScript("OnUpdate", function(self, elapsed) N = N + 1; LASTE = elapsed end)
        """)
        self.g.advance(1)
        self.assertEqual(self.g.G.N, round(1 / DEFAULT_STEP))
        self.assertAlmostEqual(self.g.G.LASTE, DEFAULT_STEP)
        self.assertEqual(self.g.mock.DEFAULT_STEP, DEFAULT_STEP)
        self.run_lua("U:Hide()")
        self.g.advance(1)
        self.assertEqual(self.g.G.N, round(1 / DEFAULT_STEP))

    def test_ui_objects(self):
        self.run_lua("""
            local f = CreateFrame("Frame", "TestPopup", UIParent, "BasicFrameTemplateWithInset")
            f.TitleText:SetText("Title")
            local sf = CreateFrame("ScrollFrame", "TestPopupScroll", f, "UIPanelScrollFrameTemplate")
            local eb = CreateFrame("EditBox", nil, sf)
            eb:SetMultiLine(true)
            sf:SetScrollChild(eb)
            eb:SetText("hello")
            NO_BACKDROP = f.SetBackdrop == nil          -- only BackdropTemplate frames have it
            local b = CreateFrame("Frame", nil, UIParent, "BackdropTemplate")
            b:SetBackdrop({ bgFile = "x" })
            BACKDROP = b:GetBackdrop().bgFile
            OK_UNKNOWN = pcall(function() f:NoSuchMethod() end)
            f:SetToplevel(true)                         -- real, not modelled: a no-op
            f.CloseButton:Click()
            SHOWN = f:IsShown()
            TITLE = f.TitleText:GetText()
            CHILD = sf:GetScrollChild() == eb
            tinsert(UISpecialFrames, "TestPopup")
        """)
        self.assertFalse(self.g.G.SHOWN)
        self.assertTrue(self.g.G.NO_BACKDROP)
        self.assertEqual(self.g.G.BACKDROP, "x")
        self.assertFalse(self.g.G.OK_UNKNOWN, "an unknown method is nil, calling it fails")
        self.assertTrue(any("NoSuchMethod" in w for w in self.g.warnings))
        self.assertTrue(any("SetToplevel" in w and "does not model" in w for w in self.g.warnings))
        self.assertEqual(self.g.errors, [])
        self.assertEqual(self.g.G.TITLE, "Title")
        self.assertTrue(self.g.G.CHILD)
        self.assertEqual(self.g.popup_text(), "hello")
        self.assertIsNotNone(self.g.G.TestPopupScrollScrollBar)

    def test_static_popup(self):
        self.run_lua("""
            ACC = nil
            StaticPopupDialogs["T_CONFIRM"] = { text = "Delete %s?", button1 = "Yes", button2 = "No",
              OnAccept = function(self, data) ACC = data end, timeout = 0 }
            StaticPopup_Show("T_CONFIRM", "pulls", nil, "pulls-data")
        """)
        self.assertEqual(self.g.static_popup(), ("T_CONFIRM", "Delete pulls?"))
        self.g.accept_popup()
        self.assertEqual(self.g.G.ACC, "pulls-data")
        self.assertIsNone(self.g.static_popup())
        self.run_lua('StaticPopup_Show("T_CONFIRM", "all")')
        self.g.cancel_popup()
        self.assertIsNone(self.g.static_popup())

    def test_combat_lockdown_timing(self):
        self.run_lua("""
            local f = CreateFrame("Frame")
            f:RegisterEvent("PLAYER_REGEN_DISABLED")
            f:SetScript("OnEvent", function()
                LOCK_IN_HANDLER = InCombatLockdown(); AFFECT = UnitAffectingCombat("player")
            end)
        """)
        self.g.enter_combat()
        self.assertFalse(self.g.G.LOCK_IN_HANDLER)
        self.assertTrue(self.g.G.AFFECT)
        self.assertTrue(self.g.G.InCombatLockdown())
        self.g.leave_combat()
        self.assertFalse(self.g.G.InCombatLockdown())

    def test_timer_created_in_a_frame_runs_in_a_later_frame(self):
        self.run_lua("""
            SEEN = {}
            local f = CreateFrame("Frame")
            local n = 0
            f:SetScript("OnUpdate", function()
              n = n + 1
              if n == 1 then
                local t0 = GetTime()
                C_Timer.After(0, function() SEEN[#SEEN + 1] = GetTime() - t0 end)
              end
            end)
            C_Timer.After(0.33, function() AT = GetTime() end)
        """)
        self.g.advance(0.5)
        seen = to_py(self.g.G.SEEN)
        self.assertEqual(len(seen), 1)
        self.assertAlmostEqual(seen[0], DEFAULT_STEP, places=6, msg="After(0) inside a frame runs in the next frame")
        self.assertAlmostEqual(self.g.G.AT, 12345.678 + 0.35, places=6,
                               msg="GetTime() in a timer is the time of the frame it runs in")

    def test_errors_are_recorded_never_swallowed(self):
        self.run_lua("""
            local f = CreateFrame("Frame")
            f:SetScript("OnUpdate", function(self) self:SetScript("OnUpdate", nil); error("update boom") end)
            C_Timer.NewTicker(0.1, function() error("tick boom") end, 1)
            seterrorhandler(function(msg) error("handler boom") end)
            StaticPopupDialogs.T_FMT = { text = "Delete %s?" }
            OK_FMT, ERR_FMT = pcall(StaticPopup_Show, "T_FMT", UnitPower("player", 0))
        """)
        self.g.advance(0.2)
        msgs = [e["msg"] for e in self.g.errors]
        for what in ("update boom", "tick boom", "handler boom"):
            self.assertTrue(any(what in m for m in msgs), (what, msgs))
        self.assertFalse(self.g.G.OK_FMT, "StaticPopup_Show formats like SetFormattedText: a secret raises")
        self.assertIn("secret", self.g.G.ERR_FMT)

    def test_unknown_and_synthetic_events(self):
        with self.assertRaises(LuaError):
            self.g.fire("GET_ITEM_INFO_RECEIVED", 1, True)
        msg = self.run_lua("local ok, e = pcall(function() TestFrameA:RegisterEvent('BAG_UPDATE') end) return e")
        self.assertEqual(msg, 'TestFrameA:RegisterEvent(): TestFrameA:RegisterEvent(): Attempt to register unknown '
                              'event "BAG_UPDATE"')
        self.assertTrue(any("BAG_UPDATE" in w and "retail event" in w for w in self.g.warnings))
        self.g.mock.allowEvents(self.g.to_lua(["BAG_UPDATE"]))
        self.assertTrue(self.run_lua("return TestFrameA:RegisterEvent('BAG_UPDATE')"))
        for event in ("PLAYER_LOGIN", "ADDON_LOADED", "PLAYER_LOGOUT", "ADDON_ACTION_FORBIDDEN", "ADDON_ACTION_BLOCKED",
                      "BANKFRAME_CLOSED", "PLAYER_ENTERING_WORLD", "UNIT_AURA", "TRAIT_CONFIG_UPDATED"):
            self.assertTrue(self.g.mock.isKnownEvent(event), event)
        for event in ("GET_ITEM_INFO_RECEIVED", "PLAYER_ALIVE", "UPDATE_INVENTORY_DURABILITY", "LEARNED_SPELL_IN_TAB"):
            self.assertFalse(self.g.mock.isKnownEvent(event), event)


class GameDataTest(LuaMixin, unittest.TestCase):
    def setUp(self):
        self.g = bare()

    def test_missing_globals(self):
        for name in ("UnitDefense", "GetSpellInfo", "GetItemInfo", "UnitAura", "UnitBuff", "GetContainerNumSlots",
                     "GetNumSpellTabs", "GetSpellBookItemName", "GetTalentInfo", "CombatLogGetCurrentEventInfo",
                     "BANK_CONTAINER", "NUM_BANKBAGSLOTS"):
            self.assertIsNone(self.g.G[name], name)

    def test_stats(self):
        self.assertEqual(to_py(self.run_lua("return {UnitStat('player', 3)}")), [228, 228, 151, 0])
        self.assertEqual(to_py(self.run_lua("return {UnitDamage('player')}")), [80.9143, 102.914, 0, 0, 0, 0, 1])
        self.assertEqual(self.run_lua("return select('#', UnitAttackSpeed('player'))"), 3)
        self.assertEqual(self.run_lua("return GetCombatRating(CR_PARRY), GetCombatRatingBonus(CR_HIT_MELEE)"),
                         (15, 1.5))
        self.assertEqual(to_py(self.run_lua("local t = {} for i = 1, 30 do if GetCombatRating(i) ~= "
                                            "0 then t[#t+1] = i end end return t")),
                         [4, 6, 7, 8])

    def test_spellbook(self):
        self.assertEqual(self.run_lua("return C_SpellBook.GetNumSpellBookSkillLines()"), 4)
        self.assertEqual(self.run_lua("return C_SpellBook.GetSpellBookItemName(1, Enum.SpellBookSpellBank.Player)"),
                         ("Attack", ""))
        total = self.run_lua("local n = 0 for i = 1, 4 do n = n + "
                             "C_SpellBook.GetSpellBookSkillLineInfo(i).numSpellBookItems end return n")
        self.assertEqual(total, 103)
        info = to_py(self.run_lua("return C_SpellBook.GetSpellBookItemInfo(49, 0)"))
        self.assertEqual((info["name"], info["subName"], info["spellID"], info["itemType"]),
                         ("Holy Shield", "Rank 1", 20925, 1))
        self.assertEqual(to_py(self.run_lua("return C_Spell.GetSpellInfo(20925)")),
                         {"castTime": 0, "iconID": 135880, "maxRange": 0, "minRange": 0, "name": "Holy Shield",
                          "originalIconID": 135880, "spellID": 20925})
        self.assertIn("  Damage caused", self.run_lua("return C_Spell.GetSpellDescription(20925)"))

    def test_spell_tooltips(self):
        lines = to_py(self.run_lua("local d = C_TooltipInfo.GetSpellBookItem(49, 0) local t = {} "
                                   "for i, l in ipairs(d.lines) do t[i] = (l.leftText or '') .. '>>' "
                                   ".. (l.rightText or '') end return t"))
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[2], "Instant>>10 sec cooldown")
        n = self.run_lua("""
            local tip = CreateFrame("GameTooltip", "TestScanTip", nil, "GameTooltipTemplate")
            tip:SetSpellByID(20925)
            local without = tip:NumLines()
            tip:SetOwner(WorldFrame, "ANCHOR_NONE")
            tip:SetSpellBookItem(49, "spell")
            local wrongBank = tip:NumLines()
            tip:SetSpellBookItem(49, Enum.SpellBookSpellBank.Player)
            return without, wrongBank, tip:NumLines(), TestScanTipTextLeft5:GetText(), TestScanTipTextRight5:GetText()
        """)
        self.assertEqual(n, (0, 0, 6, "SpellID", "20925"))

    def test_talents(self):
        self.assertEqual(self.run_lua("return C_ClassTalents.GetActiveConfigID()"), 268209)
        self.assertEqual(self.run_lua("return #C_Traits.GetTreeNodes(1100)"), 51)
        first = to_py(self.run_lua("return C_Traits.GetNodeInfo(268209, C_Traits.GetTreeNodes(1100)[1])"))
        self.assertEqual(first["ID"], 105320)
        self.assertEqual(first["nextEntry"], {"entryID": 130014, "rank": 1})
        self.assertEqual(len(first), 25)
        ranked = to_py(self.run_lua("""
            local out = {}
            for _, id in ipairs(C_Traits.GetTreeNodes(1100)) do
              local n = C_Traits.GetNodeInfo(268209, id)
              if n.currentRank > 0 then
                local e = C_Traits.GetEntryInfo(268209, n.activeEntry.entryID)
                local d = C_Traits.GetDefinitionInfo(e.definitionID)
                out[#out + 1] = C_Spell.GetSpellInfo(d.spellID).name .. " " .. n.currentRank .. "/" .. n.maxRanks
              end
            end
            return out
        """))
        self.assertEqual(ranked, ["Templar's Bulwark 1/1", "Redoubt 5/5", "Reckoning 4/5", "Holy Shield 1/1",
                                  "Toughness 3/5", "Sacred Duty 2/2", "Improved Righteous Fury 3/3", "Precision 3/3",
                                  "Pursuit of Justice 2/2", "Conviction 3/3", "Improved Judgement 2/2",
                                  "Benediction 5/5", "Shield Specialization 2/2", "Swift Judgement 1/1"])

    def test_items(self):
        info = to_py(self.run_lua("return {C_Item.GetItemInfo(GetInventoryItemLink('player', 17))}"))
        self.assertEqual(self.run_lua("return select('#', C_Item.GetItemInfo(GetInventoryItemLink('player', 16)))"), 18)
        self.assertIsInstance(info, dict, "18 values with a nil at 16 (setID)")
        self.assertEqual((info[1], info[3], info[9], info[18]), ("Twilight Barrier", 2, "INVTYPE_SHIELD", ""))
        lines = to_py(self.run_lua("local d = C_TooltipInfo.GetInventoryItem('player', 17) local t = {} "
                                   "for i, l in ipairs(d.lines) do t[i] = l.leftText end return t"))
        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[-1], "")
        self.assertIn("21 Block", lines)
        lines16 = to_py(self.run_lua("local d = C_TooltipInfo.GetInventoryItem('player', 16) local t = {} "
                                     "for i, l in ipairs(d.lines) do t[i] = l.leftText end return t"))
        self.assertIn("Equipment Sets: |cFFFFFFFFProtection|r", lines16)
        # the sell price is an empty line in C_TooltipInfo (as slot 17, probe 0.1.3 l.213) and
        # text with atlases in GameTooltip (l.171)
        self.assertEqual(lines16[-1], "")
        game16 = self.run_lua("local tip = CreateFrame('GameTooltip', 'SellTip', nil, 'GameTooltipTemplate') "
                              "tip:SetOwner(WorldFrame, 'ANCHOR_NONE') tip:SetInventoryItem('player', 16) "
                              "return SellTipTextLeft12:GetText(), tip:NumLines()")
        self.assertEqual(game16, ("Sell Price: 1|A:coin-gold:14:14:2:0|a 47|A:coin-silver:14:14:2:0|a "
                                  "43|A:coin-copper:14:14:2:0|a", 14))
        self.assertIsNone(self.run_lua("return GetInventoryItemLink('player', 4)"))
        self.assertEqual(self.run_lua("return C_Container.GetContainerNumSlots(0)"), 20)
        self.assertEqual(self.run_lua("return C_Container.GetContainerItemInfo(0, 1).hyperlink"),
                         "|cnIQ1:|Hitem:6948::::::::46:1486::75:::::::|h[Hearthstone]|h|r")

    def test_cosmetic_and_temporary_item_lines(self):
        tip = lambda slot: to_py(self.run_lua(
            "local d = C_TooltipInfo.GetInventoryItem('player', %d) local t = {} "
            "for i, l in ipairs(d.lines) do t[i] = l.leftText or '' end return t" % slot))
        base16, base17 = tip(16), tip(17)
        self.assertEqual(base17[1:3], ["Transmogrified to:", "Warrior's Shield"])
        self.g.setTransmog(17, "Kite Shield")
        self.assertEqual(tip(17)[1:3], ["Transmogrified to:", "Kite Shield"])
        self.g.setTransmog(17, None)
        self.assertEqual(len(tip(17)), len(base17) - 2)
        self.g.setEquipmentSet(16, "Tank")
        self.assertIn("Equipment Sets: |cFFFFFFFFTank|r", tip(16))
        self.g.setEquipmentSet(16, None)
        self.assertEqual([l for l in tip(16) if l.startswith("Equipment Sets")], [])
        self.g.setTempEnchant(16, "Sharpened (+8 Damage)", 1800)
        lines = tip(16)
        self.assertEqual(lines[lines.index("Enchanted: Beastslaying +6") + 1], "Sharpened (+8 Damage) (30 min)")
        self.g.advance(300)
        self.assertIn("Sharpened (+8 Damage) (25 min)", tip(16))
        self.g.setTempEnchant(16, "Sharpened (+8 Damage)", 7200)
        self.assertIn("Sharpened (+8 Damage) (2 hrs)", tip(16))
        self.g.setTempEnchant(16, "Sharpened (+8 Damage)", 3600)
        self.assertIn("Sharpened (+8 Damage) (1 hour)", tip(16))
        self.g.setTempEnchant(16, "Sharpened (+8 Damage)", 30)
        self.assertIn("Sharpened (+8 Damage) (30 sec)", tip(16))
        self.g.advance(31)
        self.assertEqual(tip(16), [l for l in base16 if not l.startswith("Equipment Sets")], "expired")

    def test_cosmetic_lines_do_not_need_the_assumed_strings(self):
        g = bare(unverified=False)
        g.setTempEnchant(16, "Brilliant Mana Oil", 1800)
        lines = to_py(g.lua.execute("local d = C_TooltipInfo.GetInventoryItem('player', 16) local t = {} "
                                    "for i, l in ipairs(d.lines) do t[i] = l.leftText or '' end return t"))
        self.assertIn("Brilliant Mana Oil (30 min)", lines)
        self.assertIsNone(g.G.ITEM_ENCHANT_TIME_LEFT_MIN)

    def test_auras(self):
        names = to_py(self.run_lua("local t = {} for i = 1, 40 do local a = C_UnitAuras.GetAuraDataByIndex('player', "
                                   "i, 'HELPFUL') "
                                   "if a then t[#t + 1] = a.spellId .. ':' .. tostring(a.sourceUnit) end end return t"))
        self.assertEqual(names, ["2580:player", "10300:player", "25780:player", "20217:player", "1279399:player",
                                 "1283391:nil"])
        self.g.auraHole(2)
        self.assertIsNone(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 2, 'HELPFUL')"))
        self.assertEqual(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 3, 'HELPFUL').spellId"), 10300)

    def test_world(self):
        self.assertEqual(self.run_lua("return select('#', GetInstanceInfo())"), 11)
        self.assertEqual(self.run_lua("return IsInInstance()"), (False, "none"))
        self.g.setInstance()
        self.assertEqual(self.run_lua("return IsInInstance()"), (True, "party"))
        self.assertEqual(self.run_lua("return (GetInstanceInfo())"), "Krol'dok Stronghold")
        self.g.leaveInstance()
        self.assertEqual(self.run_lua("return IsInInstance()"), (False, "none"))


class ControlsTest(LuaMixin, unittest.TestCase):
    def setUp(self):
        self.g = bare()
        # retail events the probe never showed (unknown by default): allowed here to watch
        # what the controls fire
        self.g.mock.allowEvents(self.g.to_lua(["GET_ITEM_INFO_RECEIVED", "BAG_UPDATE"]))
        self.run_lua("""
            EV = {}
            local f = CreateFrame("Frame")
            for _, e in ipairs({"GET_ITEM_INFO_RECEIVED", "PLAYER_EQUIPMENT_CHANGED", "UNIT_INVENTORY_CHANGED",
                "BAG_UPDATE",
              "BAG_UPDATE_DELAYED", "BANKFRAME_OPENED", "BANKFRAME_CLOSED", "UNIT_AURA", "ADDON_ACTION_FORBIDDEN",
              "PLAYER_ENTERING_WORLD", "ZONE_CHANGED_NEW_AREA"}) do f:RegisterEvent(e) end
            f:SetScript("OnEvent", function(_, e, a, b)
                EV[#EV + 1] = e .. "(" .. tostring(a) .. "," .. tostring(b) .. ")"
            end)
        """)

    def events(self):
        out = to_py(self.g.G.EV) or []
        self.g.lua.execute("EV = {}")
        return out

    def test_uncached_item(self):
        self.g.setUncached(275051)
        self.assertIsNone(self.run_lua("return C_Item.GetItemInfo(GetInventoryItemLink('player', 17))"))
        self.g.advance(1.1)
        self.assertEqual(self.events(), ["GET_ITEM_INFO_RECEIVED(275051,true)"])
        self.assertEqual(self.run_lua("return (C_Item.GetItemInfo(275051))"), "Twilight Barrier")

    def test_equip_and_bags(self):
        self.g.equip(17, 7726)
        self.assertEqual(self.events(), ["PLAYER_EQUIPMENT_CHANGED(17,false)", "UNIT_INVENTORY_CHANGED(player,nil)"])
        self.assertEqual(self.run_lua("return GetInventoryItemID('player', 17)"), 7726)
        self.g.setBagItem(0, 2, 8766, 19)
        self.assertEqual(self.events(), ["BAG_UPDATE(0,nil)", "BAG_UPDATE_DELAYED(nil,nil)"])
        self.assertEqual(self.run_lua("return C_Container.GetContainerItemInfo(0, 2).stackCount"), 19)

    def test_bank(self):
        self.assertEqual(self.run_lua("return C_Container.GetContainerNumSlots(Enum.BagIndex.CharacterBankTab_1)"), 0)
        self.g.openBank()
        self.assertEqual(self.run_lua("return C_Container.GetContainerNumSlots(6)"), 98)
        self.g.closeBank()
        self.assertEqual(self.events(), ["BANKFRAME_OPENED(nil,nil)", "BANKFRAME_CLOSED(nil,nil)"])

    def test_auras_controls(self):
        self.g.addAura({"spellId": 20911, "name": "Blessing of Sanctuary", "duration": 300})
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertTrue(ev[0].startswith("UNIT_AURA(player,table"), ev)
        self.assertEqual(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 7).spellId"), 20911)
        self.assertTrue(self.g.removeAura(20911))
        self.assertEqual(len(self.events()), 1)
        self.assertIsNone(self.run_lua("return C_UnitAuras.GetAuraDataByIndex('player', 7)"))

    def test_logging(self):
        G = self.g.G
        self.assertFalse(G.LoggingCombat())
        self.assertFalse(G.LoggingCombat(False))
        self.assertTrue(G.LoggingCombat(True))
        self.assertTrue(G.LoggingCombat())
        self.g.mock.loggingAllowed = False
        self.assertTrue(G.LoggingCombat(True), "same state is never blocked")
        self.assertIsNone(G.LoggingCombat(False))
        self.assertTrue(G.LoggingCombat())
        self.assertEqual(self.events(), ["ADDON_ACTION_FORBIDDEN(ForeverProtLogger,LoggingCombat())"])
        self.assertEqual(self.g.forbidden[0]["func"], "LoggingCombat()")
        self.assertEqual(len(self.g.logging_calls), 7)

    def test_instance_events(self):
        self.g.setInstance({"name": "Krol'dok Stronghold"})
        self.assertEqual(self.events(), ["PLAYER_ENTERING_WORLD(false,false)", "ZONE_CHANGED_NEW_AREA(nil,nil)"])


class UnverifiedTest(LuaMixin, unittest.TestCase):
    # What 0.2.0's design assumed (docs/addon-design.md, "API inventory and provenance"): one
    # Mock.UNVERIFIED entry each, in the order of the design's old Assumed list, and nothing
    # else. 0.2.0 confirmed all but STILL_ASSUMED on the client (2026-12-09); the doc lists
    # those under "Confirmed by 0.2.0", the rest under "Assumed".
    DESIGN_ASSUMED = [
        "C_Timer.After callback firing", "UnitDefenseSkill", "GetExpertisePercent", "GetNumUnspentTalents",
        "C_Traits.GetTraitDescription", "C_Traits.GetGroupDisplayInfoByTreeID", "C_Traits.ConfigHasStagedChanges",
        "C_SpecializationInfo.GetSpecializationInfo", "ITEM_ENCHANT_TIME_LEFT_*", "TRANSMOGRIFIED_HEADER",
        "GetSpellBaseCooldown", "C_TooltipInfo.GetUnitBuffByAuraInstanceID", "C_TooltipInfo.GetUnitAura",
        "C_TooltipInfo.GetBagItem", "C_TooltipInfo.GetHyperlink", "GameTooltip:SetUnitAura", "GameTooltip:SetBagItem",
        "C_Item.IsEquippableItem", "C_Item.RequestLoadItemDataByID", "GetInventoryItemDurability", "UnitHealth",
        "IsMounted", "IsResting", "GetRealZoneText", "GetSubZoneText", "C_Map.GetBestMapForUnit", "UnitRace",
        "UnitFactionGroup", "GetRealmName", "LoggingCombat(true/false) changing state", "GetCVar", "InCombatLockdown",
        "UnitAffectingCombat", "StaticPopupDialogs", "StaticPopup_Show", "UnitDetailedThreatSituation in combat",
        "C_RestrictedActions.CheckAllowProtectedFunctions", "C_RestrictedActions.GetAddOnRestrictionState",
        "C_RestrictedActions.IsAddOnRestrictionActive", "event BANKFRAME_CLOSED",
    ]
    # Shown to exist by probe 0.1.3 (l.92, 93, 102, 236, 241, 242) but never called: the
    # name stays after the removal, every call fails.
    EXIST_BUT_FAIL = [
        "UnitDefenseSkill", "GetExpertisePercent", "GetNumUnspentTalents", "C_Traits.GetTraitDescription",
        "C_Traits.GetGroupDisplayInfoByTreeID", "C_Traits.ConfigHasStagedChanges",
        "C_SpecializationInfo.GetSpecializationInfo", "C_RestrictedActions.CheckAllowProtectedFunctions",
        "C_RestrictedActions.GetAddOnRestrictionState", "C_RestrictedActions.IsAddOnRestrictionActive",
    ]

    def design_paragraph(self, start_text):
        text = read_text(os.path.join(REPO_DIR, "docs", "addon-design.md")).replace("\r\n", "\n")
        start = text.index(start_text)
        end = text.index("\n\n", start)
        return text[start:end]

    STILL_ASSUMED = ["ITEM_ENCHANT_TIME_LEFT_*", "TRANSMOGRIFIED_HEADER", "LoggingCombat(true/false) changing state",
                     "C_RestrictedActions.CheckAllowProtectedFunctions"]

    @staticmethod
    def names(entry, text):
        name = re.sub(r"^(event |GameTooltip:)", "", entry).split(" ")[0].split("(")[0]
        ns, _, key = name.rpartition(".")
        return name in text or bool(ns and (ns + ".*" in text or (ns + "." in text and key in text)))

    def test_list_matches_the_design_doc(self):
        g = bare()
        self.assertEqual(to_py(g.mock.UNVERIFIED), self.DESIGN_ASSUMED)
        assumed = self.design_paragraph("**Assumed** (")
        confirmed_020 = self.design_paragraph("**Confirmed by 0.2.0** (")
        confirmed = self.design_paragraph("**Confirmed on Forever** (probe")
        for entry in self.DESIGN_ASSUMED:
            still = entry in self.STILL_ASSUMED
            self.assertTrue(self.names(entry, assumed if still else confirmed_020),
                            "%s is not in the design's %s list" % (entry, "Assumed" if still else "Confirmed by 0.2.0"))
        # nothing the design (from the probe) calls confirmed; C_Timer.After and LoggingCombat
        # are confirmed to exist / to read, the entries are about other behaviour
        tokens = set()
        for tok in re.findall(r"`([^`]+)`", confirmed):
            head = tok.split("/")[0]
            prefix = head.rsplit(".", 1)[0] + "." if "." in head else ""
            tokens.add(head)
            tokens.update(prefix + t for t in tok.split("/")[1:])
        for entry in self.DESIGN_ASSUMED:
            if entry in ("C_Timer.After callback firing", "LoggingCombat(true/false) changing state"):
                continue
            self.assertNotIn(entry.replace("GameTooltip:", ""), tokens, entry)

    def test_remove_unverified(self):
        self.g = bare(unverified=False)
        G = self.g.G
        for name in ("GetSpellBaseCooldown", "GetInventoryItemDurability", "UnitHealth", "IsMounted", "IsResting",
                     "GetRealZoneText", "GetSubZoneText", "UnitRace", "UnitFactionGroup", "GetRealmName", "GetCVar",
                     "InCombatLockdown", "UnitAffectingCombat", "StaticPopupDialogs", "StaticPopup_Show",
                     "TRANSMOGRIFIED_HEADER", "ITEM_ENCHANT_TIME_LEFT_DAYS", "ITEM_ENCHANT_TIME_LEFT_HOURS",
                     "ITEM_ENCHANT_TIME_LEFT_MIN", "ITEM_ENCHANT_TIME_LEFT_SEC"):
            self.assertIsNone(G[name], name)
        self.assertIsNone(G.C_TooltipInfo.GetBagItem)
        self.assertIsNone(G.C_TooltipInfo.GetUnitAura)
        self.assertIsNone(G.C_Item.RequestLoadItemDataByID)
        self.assertIsNone(G.C_Map.GetBestMapForUnit)
        self.assertIsNone(self.run_lua("return GameTooltip.SetUnitAura"))
        self.assertIsNotNone(G.C_Traits.GetNodeInfo)
        for name in self.EXIST_BUT_FAIL:
            self.assertEqual(self.run_lua("return type(%s)" % name), "function", name)
            msg = self.run_lua("local ok, e = pcall(%s, 1) return not ok and e" % name)
            self.assertIn("assumed API made to fail", msg or "", name)
        msg = self.run_lua("local ok, e = pcall(function() CreateFrame('Frame'):RegisterEvent('BANKFRAME_CLOSED') "
                           "end) return e")
        self.assertIn("unknown event", msg)
        self.assertFalse(G.LoggingCombat(True), "changing the logging state is assumed; removed it is a no-op")
        self.run_lua("FIRED = 0 C_Timer.After(0.1, function() FIRED = FIRED + 1 end) "
                     "C_Timer.NewTicker(0.2, function() FIRED = FIRED + 1 end) "
                     "HANDLE = C_Timer.NewTimer(0.3, function() FIRED = FIRED + 1 end)")
        self.g.advance(1)
        self.assertEqual(self.g.G.FIRED, 0, "no C_Timer callback fires")
        self.assertIsNotNone(self.g.G.HANDLE, "the functions still return their handles")
        self.g.enter_combat()
        self.g.setTarget({})
        self.assertEqual(self.run_lua("return select('#', UnitDetailedThreatSituation('player', 'target'))"), 0)
        self.assertEqual(len(to_py(self.g.mock.UNVERIFIED)), 40)
        self.assertEqual(self.g.errors, [])

    def test_remove_all_but_some(self):
        self.g = bare(unverified=False, keep_unverified=["C_Timer.After callback firing", "GetCVar"])
        self.run_lua("FIRED = 0 C_Timer.After(0.1, function() FIRED = FIRED + 1 end)")
        self.g.advance(1)
        self.assertEqual(self.g.G.FIRED, 1)
        self.assertIsNotNone(self.g.G.GetCVar)
        self.assertIsNone(self.g.G.GetRealmName)
        with self.assertRaises(Exception):
            bare(unverified=False, keep_unverified=["NoSuchApi"])

    def test_probe_lines_stay_the_same_without_them(self):
        # the probe's key dumps and name searches see the same names after the removal
        for unverified in (True, False):
            g = bare(unverified=unverified)
            dump = g.lua.execute("""
                local out = {}
                for _, ns in ipairs({ "C_Traits", "C_SpecializationInfo", "C_RestrictedActions", "C_Timer" }) do
                  local keys = {}
                  for k in pairs(_G[ns]) do keys[#keys + 1] = k end
                  table.sort(keys)
                  out[#out + 1] = ns .. ":" .. table.concat(keys, ",")
                end
                for _, pat in ipairs({ "Defense", "Expertise", "Talent", "Threat", "Logging" }) do
                  local hits = {}
                  for k, v in pairs(_G) do
                      if type(k) == "string" and type(v) == "function" and k:find(pat) then hits[#hits + 1] = k end
                  end
                  table.sort(hits)
                  out[#out + 1] = pat .. ":" .. table.concat(hits, ",")
                end
                return table.concat(out, " / ")
            """)
            if unverified:
                full = dump
            else:
                self.assertEqual(dump, full)


class SavedVariablesTest(unittest.TestCase):
    def test_round_trip_of_real_file(self):
        g = bare(sv_file=SV_FIXTURE)
        db = g.db()
        self.assertEqual(db["schema_version"], 1)
        self.assertFalse(db["debug"])
        self.assertEqual(db["probe"]["addon_version"], "0.1.2")
        original = read_text(SV_FIXTURE)
        text = g.save_sv()
        self.assertTrue(text.startswith("\r\nForeverProtLoggerDB = {\r\n"))
        self.assertTrue(text.endswith("}\r\n"))
        self.assertEqual(sorted(text.split("\r\n")), sorted(original.split("\r\n")),
                         "same lines as the client's file (order of keys may differ)")
        self.assertEqual(parse_sv_with_slpp(text), parse_sv_with_slpp(original))
        self.assertEqual(g.load_sv(text).db(), db)

    def test_writer_matches_the_real_file_style(self):
        # Task item 6: load the client's file in the mock, save it, parse both with slpp and
        # compare; and the text has the client's style line by line. Byte equality cannot
        # hold: the client wrote the keys in its own hash order, the writer uses next() order.
        original = read_text(SV_FIXTURE)
        g = bare(sv_file=SV_FIXTURE)
        text = g.save_sv()
        self.assertEqual(g.sv_skipped, [])
        self.assertEqual(parse_sv_with_slpp(text), parse_sv_with_slpp(original))
        self.assertEqual(len(text.encode("utf-8")), len(original.encode("utf-8")))

        def shapes(t):
            out = {}
            for line in t.split("\r\n"):
                k = re.sub(r'"(?:[^"\\]|\\.)*"', "S", line)
                k = re.sub(r"-?\d+(?:\.\d+)?", "N", k)
                out[k] = out.get(k, 0) + 1
            return out
        self.assertEqual(shapes(text), shapes(original))
        self.assertEqual(sorted(shapes(original)), sorted(["S,", "[S] = N,", "", "[S] = {", "},", "[S] = S,",
                                                           "ForeverProtLoggerDB = {", "[S] = false,", "}"]))
        for t in (text, original):
            self.assertNotIn("\t", t)
            self.assertNotIn("\n", t.replace("\r\n", ""), "CRLF line ends only")
            lines = t.split("\r\n")
            self.assertEqual(lines[:2], ["", "ForeverProtLoggerDB = {"])
            self.assertEqual(lines[-2:], ["}", ""])
        # the same file loaded in another session is written with the same bytes (next() order
        # depends only on the order the keys were read in); scenario 16 relies on this
        self.assertEqual(bare(sv_file=SV_FIXTURE).save_sv(), text)
        self.assertEqual(parse_sv_with_slpp(g.load_sv(text).save_sv()), parse_sv_with_slpp(original))

    def test_writer_formats(self):
        g = bare()
        g.lua.execute(r'''ForeverProtLoggerDB = { s = 'a "q" \\ b\nc|cff|r', i = 3, f = 0.1, big = 1796784041.123,
            t = true, arr = { 1, 2, { x = 1 } }, empty = {}, mixed = { "a", z = 1 } }''')
        text = g.save_sv()
        self.assertIn('["s"] = "a \\"q\\" \\\\ b\\nc|cff|r",', text)
        self.assertIn('["i"] = 3,', text)
        self.assertIn('["f"] = 0.1,', text)
        self.assertIn('["big"] = 1796784041.123,', text)
        data = parse_sv_with_slpp(text)
        self.assertEqual(data, slpp_view(g.db()))
        self.assertEqual(data["s"], 'a "q" \\\\ b\\nc|cff|r', "slpp decodes only \\\" in strings")
        self.assertEqual(data["arr"], [1, 2, {"x": 1}])
        self.assertEqual(data["empty"], {})
        self.assertEqual(data["mixed"], {0: "a", "z": 1}, "slpp: 0-based array part in a mixed table")
        self.assertEqual(g.load_sv(text).db(), g.db())

    def test_to_py_marks_secrets(self):
        g = bare()
        g.lua.execute("ForeverProtLoggerDB = { p = UnitPower('player', 0) }")
        self.assertEqual(g.db(), {"p": SECRET})
        self.assertEqual(g.secret_path(), "DB.p")
        g.save_sv()
        self.assertEqual(g.sv_skipped, ['ForeverProtLoggerDB["p"]'])


class ScenarioControlsTest(LuaMixin, unittest.TestCase):
    """Every Mock control and value test_addon.py relies on works without an addon, so a
    failure there is the addon's and not the mock's."""

    def setUp(self):
        self.g = bare()
        self.g.mock.allowEvents(self.g.to_lua(["PLAYER_ALIVE", "SPELL_UPDATE_COOLDOWN", "UPDATE_INVENTORY_DURABILITY"]))
        self.run_lua("""
            EV = {}
            local f = CreateFrame("Frame")
            for _, e in ipairs({"PLAYER_DEAD", "PLAYER_ALIVE", "PLAYER_REGEN_ENABLED", "SPELL_UPDATE_COOLDOWN",
              "UPDATE_INVENTORY_DURABILITY", "LEARNED_SPELL_IN_SKILL_LINE", "SPELLS_CHANGED", "PLAYER_LOGOUT",
              "TRAIT_CONFIG_UPDATED", "ZONE_CHANGED_NEW_AREA"}) do f:RegisterEvent(e) end
            f:SetScript("OnEvent", function(_, e) EV[#EV + 1] = e end)
        """)

    def events(self):
        out = to_py(self.g.G.EV) or []
        self.g.lua.execute("EV = {}")
        return out

    def tearDown(self):
        self.assertEqual(self.g.errors, [])
        self.assertEqual([w for w in self.g.warnings if "not a known event" in w], [])

    def tip(self, code):
        return to_py(self.run_lua("local d = " + code + " local t = {} "
                                  "for i, l in ipairs(d.lines) do t[i] = l.leftText or '' end return t"))

    def test_plural_codes_raw_in_tooltip_data_drawn_by_gametooltip(self):
        # probe 0.2.0: C_TooltipInfo.GetBagItem(0,1) ends "(1 |4Hr:Hr; Cooldown)",
        # GameTooltip:SetBagItem(0,1) shows "(1 Hr Cooldown)"
        self.assertTrue(self.tip("C_TooltipInfo.GetBagItem(0, 1)")[-1].endswith("(1 |4Hr:Hr; Cooldown)"))
        drawn = to_py(self.run_lua(
            "local tip = CreateFrame('GameTooltip', 'HsTip', nil, 'GameTooltipTemplate') "
            "tip:SetOwner(WorldFrame, 'ANCHOR_NONE') tip:SetBagItem(0, 1) local t = {} "
            "for i = 1, tip:NumLines() do t[i] = _G['HsTipTextLeft' .. i]:GetText() or '' end return t"))
        self.assertTrue(any(l.endswith("(1 Hr Cooldown)") for l in drawn), drawn)
        self.assertFalse(any("|4" in l for l in drawn), drawn)
        # aura time left (saved by 0.2.0): "56 |4minute:minutes; remaining", "25 |4second:seconds; remaining"
        inst = self.run_lua("local id = Mock.addAura({ spellId = 2791, name = 'Power Word: Fortitude', "
                            "duration = 3600, "
                            "desc = 'Increases Stamina by 42.' }) return id")
        self.assertEqual(self.tip("C_TooltipInfo.GetUnitBuffByAuraInstanceID('player', %d)" % inst)[-1],
                         "60 |4minute:minutes; remaining")
        self.g.advance(3570)
        self.assertEqual(self.tip("C_TooltipInfo.GetUnitBuffByAuraInstanceID('player', %d)" % inst)[-1],
                         "30 |4second:seconds; remaining")

    def test_durability(self):
        self.g.setDurability(16, 45, 90)
        self.g.setDurability(17, 80, 85)
        self.assertEqual(self.events(), ["UPDATE_INVENTORY_DURABILITY"] * 2)
        self.assertEqual(self.run_lua("return GetInventoryItemDurability(16)"), (45, 90))
        self.assertIn("Durability 45 / 90", self.tip("C_TooltipInfo.GetInventoryItem('player', 16)"))
        self.assertIn("Durability 80 / 85", self.tip("C_TooltipInfo.GetInventoryItem('player', 17)"))

    def test_cooldown(self):
        self.g.setCooldown(20925, None, 10)
        self.assertEqual(self.events(), ["SPELL_UPDATE_COOLDOWN"])
        self.assertIn("Cooldown remaining: 10 sec", self.tip("C_TooltipInfo.GetSpellBookItem(49, 0)"))
        self.assertEqual(self.run_lua("return C_Spell.GetSpellCooldown(20925).duration"), 10)
        n = self.run_lua("local tip = CreateFrame('GameTooltip', 'CdTip', nil, 'GameTooltipTemplate') "
                         "tip:SetOwner(WorldFrame, 'ANCHOR_NONE') tip:SetSpellBookItem(49, 0) "
                         "for i = 1, tip:NumLines() do if (_G['CdTipTextLeft' .. i]:GetText() or "
                         "''):find('^Cooldown remaining') "
                         "then return i end end return 0")
        self.assertGreater(n, 0)
        self.g.advance(11)
        self.assertNotIn("Cooldown remaining: 1 sec", self.tip("C_TooltipInfo.GetSpellBookItem(49, 0)"))
        self.assertEqual(self.run_lua("return C_Spell.GetSpellCooldown(20925).duration"), 0)

    def test_learn_spell(self):
        self.g.learnSpell({"id": 20928, "name": "Holy Shield", "rank": "Rank 3", "icon": 135880, "cost": 175,
                           "cd": 10000})
        self.assertEqual(self.events(), ["LEARNED_SPELL_IN_SKILL_LINE", "SPELLS_CHANGED"])
        total = self.run_lua("local n = 0 for i = 1, C_SpellBook.GetNumSpellBookSkillLines() do "
                             "n = n + C_SpellBook.GetSpellBookSkillLineInfo(i).numSpellBookItems end return n")
        self.assertEqual(total, 104)
        info = to_py(self.run_lua("local t = C_SpellBook.GetSpellBookSkillLineInfo(3) "
                                  "return C_SpellBook.GetSpellBookItemInfo(t.itemIndexOffset + "
                                  "t.numSpellBookItems, 0)"))
        self.assertEqual((info["name"], info["subName"], info["spellID"]), ("Holy Shield", "Rank 3", 20928))

    def test_talents_not_ready(self):
        self.g.setTalentsReady(False)
        self.assertIsNone(self.run_lua("return C_ClassTalents.GetActiveConfigID()"))
        self.assertIsNone(self.run_lua("return C_Traits.GetConfigInfo(268209)"))
        self.assertIsNone(self.run_lua("return C_Traits.GetNodeInfo(268209, 105320)"))
        self.g.setTalentsReady(True)
        self.assertEqual(self.run_lua("return C_ClassTalents.GetActiveConfigID()"), 268209)
        self.assertEqual(self.g.fire("TRAIT_CONFIG_UPDATED", 268209), 1)

    def test_secret_health(self):
        self.g.setHealth(3000)
        self.assertEqual(self.run_lua("return UnitHealth('player')"), 3000)
        self.g.setHealth(self.g.mock.secret("number", "UnitHealth"))
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"))
        self.assertEqual(self.run_lua("return UnitHealthMax('player')"), 3956)
        self.g.setHealth(None)
        self.assertTrue(self.run_lua("return issecretvalue(UnitHealth('player'))"), "hidden by default, as on Forever")

    def test_zone_and_instances(self):
        self.g.setZone("Bad|lands")
        self.assertEqual(self.events(), ["ZONE_CHANGED_NEW_AREA"])
        self.assertEqual(self.run_lua("return GetRealZoneText(), GetZoneText()"), ("Bad|lands", "Bad|lands"))
        self.g.setInstance({"name": "Molten Core", "type": "raid", "maxPlayers": 40, "difficultyID": 9,
                            "difficultyName": "40 Player", "instanceID": 409, "mapID": 409})
        self.assertEqual(self.run_lua("return IsInInstance()"), (True, "raid"))
        self.assertEqual(self.run_lua("local n, t, d = GetInstanceInfo() return n, t, d"), ("Molten Core", "raid", 9))
        self.g.setInstance({"name": "Warsong Gulch", "type": "pvp", "maxPlayers": 10, "difficultyID": 0,
                            "difficultyName": "", "instanceID": 489, "mapID": 489})
        self.assertEqual(self.run_lua("return IsInInstance()"), (True, "pvp"))
        self.g.setInstance(None)
        self.assertEqual(self.run_lua("return IsInInstance()"), (True, "party"))
        self.g.leaveInstance()
        self.assertEqual(self.run_lua("return IsInInstance()"), (False, "none"))

    def test_death_auras_bags_cvars_logout(self):
        self.g.enter_combat()
        self.g.die()
        self.assertFalse(self.g.mock.inCombat())
        self.g.revive()
        self.g.logout()
        self.assertEqual(self.events(), ["PLAYER_DEAD", "PLAYER_REGEN_ENABLED", "PLAYER_ALIVE", "PLAYER_LOGOUT"])
        self.assertTrue(self.g.removeAura(25780))
        ids = to_py(self.run_lua("local t = {} for i = 1, 40 do local a = C_UnitAuras.GetAuraDataByIndex('player', i) "
                                 "if a then t[#t + 1] = a.spellId end end return t"))
        self.assertEqual(ids, [2580, 10300, 20217, 1279399, 1283391])
        self.g.setBagItem(0, 6, 275051, 1)
        self.assertEqual(self.run_lua("return C_Container.GetContainerItemInfo(0, 6).itemID"), 275051)
        self.g.mock.cvars.advancedCombatLogging = "0"
        self.assertEqual(self.run_lua("return GetCVar('advancedCombatLogging')"), "0")
        self.assertEqual(self.g.mock.epochNow(), 1796785200)     # lupa gives integral numbers as int
        self.g.advance(0.25)
        self.assertAlmostEqual(self.g.mock.epochNow(), 1796785200.25)

    def test_school_arrays(self):
        for i in range(1, 8):
            self.assertIsInstance(self.run_lua("return GetSpellCritChance(%d)" % i), (int, float))
            self.assertIsInstance(self.run_lua("return GetSpellBonusDamage(%d)" % i), (int, float))
        for i in range(0, 7):
            self.assertEqual(self.run_lua("return select('#', UnitResistance('player', %d))" % i), 4)


class ScenarioControlsWithoutAssumedApisTest(unittest.TestCase):
    """The controls test_addon.py uses in scenario 14 work with Mock.removeUnverified()."""

    def test_flow(self):
        g = bare(unverified=False)
        # probe 0.1.3 l.236: the three keys exist; what they do is assumed, so each call fails
        self.assertEqual(g.lua.execute("local n = 0 for k in pairs(C_RestrictedActions) do n = n + 1 end return n"), 3)
        self.assertFalse(g.lua.execute("return (pcall(C_RestrictedActions.IsAddOnRestrictionActive))"))
        g.setUncached(7726)
        g.equip(17, 7726)
        self.assertIsNone(g.lua.execute("return C_Item.GetItemInfo(7726)"))
        g.advance(12)
        self.assertEqual(g.lua.execute("return (C_Item.GetItemInfo(7726))"), "Aegis of the Scarlet Commander")
        g.openBank()
        g.advance(2)
        g.closeBank()
        g.setInstance()
        self.assertFalse(g.G.LoggingCombat(True), "switching is assumed: removed, it is a no-op")
        g.leaveInstance()
        g.enter_combat()
        g.advance(3)
        g.leave_combat()
        self.assertEqual(g.errors, [])
        self.assertEqual(g.forbidden, [])


if __name__ == "__main__":
    unittest.main()
