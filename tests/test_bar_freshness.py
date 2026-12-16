"""Action button mappings in the Lua mock when bar contents change during a pull."""
import test_rotation_display as display


class BarFreshness(display.Base):
    BAR = display.RotationDisplay.BAR + """
        Mock.allowEvents({"ACTIONBAR_PAGE_CHANGED", "UPDATE_MACROS", "UPDATE_SHAPESHIFT_FORMS"})
        local read = GetActionInfo
        actionReads = 0
        GetActionInfo = function(slot)
            actionReads = actionReads + 1
            return read(slot)
        end
        TestSlots[1] = C_Spell.GetSpellInfo("Consecration").spellID
        TestSlots[2] = C_Spell.GetSpellInfo("Holy Shield").spellID
    """
    MACROS = """
        local read = GetActionInfo
        GetActionInfo = function(slot)
            read(slot)
            if slot == 1 or slot == 2 then return "macro", 100 + slot end
        end
        GetMacroSpell = function(id)
            if restricted then return Mock.secret("number", "macro") end
            if swapped then return TestSlots[103 - id] end
            return TestSlots[id - 100]
        end
    """

    def pull(self, extra=""):
        g = self.start(self.BAR + extra)
        g.advance(1.1)
        g.setTarget({})
        g.enter_combat()
        self.addCleanup(lambda: self.assertEqual(g.errors, []))
        self.addCleanup(lambda: self.assertIsNone(g.ns.rotation.R.glow_error))
        return g

    def lit(self, name):
        glow = self.g.ns.rotation.R.glows[self.g.G[name]]
        return glow is not None and glow.IsShown(glow)

    def buttons(self):
        self.g.advance(0.25)
        return [i for i in (1, 2, 3) if self.lit(f"ActionButton{i}")]

    def test_idle_bar_keeps_initial_scan_and_refreshes_on_demand(self):
        g = self.start(self.BAR)
        r = g.ns.rotation.R
        r.glow(None)
        reads = g.G.actionReads
        self.assertGreater(reads, 0)
        g.advance(11)
        self.assertEqual(g.G.actionReads, reads)
        g.lua.execute("TestSlots[1] = TestSlots[2]")
        r.glow("Holy Shield")
        self.assertGreater(g.G.actionReads, reads)
        self.assertTrue(self.lit("ActionButton1"))
        r.glow(None)
        self.assertFalse(self.lit("ActionButton1"))
        reads = g.G.actionReads
        g.fire("UPDATE_MACROS")
        r.glow(None)
        self.assertGreater(g.G.actionReads, reads)
        self.assertEqual(g.errors, [])

    RANKS = """
            body = "#showtooltip\\n/cast [mod:shift] Consecration(Rank 1); " ..
                "[mod:ctrl] Consecration(Rank 2); Consecration"
            GetMacroBody = function() return body end
            function highlight(id)
                local r = Mock.addon.rotation.R
                r.d.ground_ranks = {{rank=1, spell_id=26573}, {rank=2, spell_id=20116},
                                    {rank=3, spell_id=r.d.spells.Consecration.spell_id}}
                r.groundID = id
                r.glow("Consecration")
                local glow = r.glows[ActionButton1]
                if not glow or not glow:IsShown() then return "off" end
                if glow.modifier and glow.modifier:IsShown() then return glow.modifier:GetText() end
                return "normal"
            end
        """

    def test_macro_button_has_no_border_of_its_own_and_clears_on_slot_reuse(self):
        g = self.pull(self.RANKS + """
            local read = GetActionInfo
            GetActionInfo = function(slot)
                if slot == 1 and not replaced then return "macro", 71 end
                return read(slot)
            end
        """)
        g.fire("UPDATE_MACROS")
        r = g.ns.rotation.R
        for spell, key in ((None, "normal"), (26573, "SHIFT"), (20116, "CTRL")):
            self.assertEqual(g.G.highlight(spell), key)
            glow = r.glows[g.G.ActionButton1]
            self.assertIsNone(glow.macroBorder)
        r.glow(None)
        self.assertFalse(self.lit("ActionButton1"))
        g.lua.execute("replaced = true; TestSlots[1] = TestSlots[2]")
        g.fire("UPDATE_MACROS")
        r.glow("Holy Shield")
        self.assertTrue(self.lit("ActionButton1"))

    def test_learning_a_new_rank_does_not_upgrade_an_explicit_macro(self):
        g = self.pull(self.RANKS + """
            body = body .. "(Rank 3)"
            GetActionInfo = function(slot) if slot == 1 then return "macro", 71 end end
        """)
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            r.d.ground_ranks = {{rank=1, spell_id=26573}, {rank=2, spell_id=20116},
                                {rank=3, spell_id=20922}, {rank=4, spell_id=20923}}
            r.d.spells.Consecration.spell_id = 20923
            r.slots_changed = true
        """)
        r = g.ns.rotation.R
        for spell, key in ((26573, "SHIFT"), (20116, "CTRL"), (20922, None), (20923, None)):
            r.groundID = spell
            self.assertEqual(r.glow("Consecration"), key)
            self.assertEqual(self.lit("ActionButton1"), spell != 20923)
        self.assertIn("rank 3", r.pull.reads.ground_macro)
        self.assertIn("omit the rank", r.groundHelp)
        output = " ".join(g.slash("/fpl rotation check 1"))
        self.assertIn("normal rank 3", output)
        self.assertIn("SHIFT rank 1", output)
        self.assertIn("CTRL rank 2", output)
        self.assertIn("without a rank number", output)
        g.G.body = g.G.body.removesuffix("(Rank 3)")
        g.fire("UPDATE_MACROS")
        r.glow("Consecration")
        self.assertTrue(self.lit("ActionButton1"))
        self.assertIsNone(r.groundHelp)
        self.assertNotIn("without a rank number", " ".join(g.slash("/fpl rotation check 1")))

    def test_resolved_macro_uses_spell_id_and_reads_ranks_by_macro_name(self):
        g = self.pull(self.RANKS + """
            body = body .. "(Rank 3)"
            GetActionInfo = function(slot)
                if slot == 1 then return "macro", TestSlots[1], "spell" end
                if slot == 2 then return "macro", TestSlots[1], "item" end
            end
            GetActionText = function() return "Consecration" end
            GetMacroIndexByName = function(name) if name == "Consecration" then return 71 end end
            GetMacroBody = nil
            GetMacroInfo = function(index) if index == 71 then return "Consecration", 135926, body end end
        """)
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(None), "normal")
        self.assertFalse(self.lit("ActionButton2"))
        self.assertEqual(g.G.highlight(26573), "SHIFT")
        self.assertEqual(g.G.highlight(20116), "CTRL")
        g.lua.execute("TestSlots[1] = TestSlots[2]")
        self.assertEqual(g.G.highlight(None), "off")

    def test_resolved_spell_glows_even_without_a_readable_macro_name(self):
        g = self.pull(self.RANKS + """
            GetActionInfo = function(slot) if slot == 1 then return "macro", TestSlots[1], "spell" end end
            GetActionText = function() return Mock.secret("string", "name") end
        """)
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(None), "normal")
        self.assertTrue(self.lit("ActionButton1"))
        self.assertEqual(g.G.highlight(26573), "off")
        self.assertIn("rank missing", g.ns.rotation.R.pull.reads.ground_button)

    def test_conflicting_macros_keep_individual_hints_only(self):
        g = self.pull(self.RANKS + """
            GetActionInfo = function(slot) if slot <= 2 then return "macro", 70 + slot end end
            GetMacroBody = function(id)
                local key = id == 71 and "ctrl" or "shift"
                return "/cast [mod:" .. key .. "] Consecration(Rank 1); Consecration"
            end
        """)
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(26573), "CTRL")
        self.assertIsNone(g.ns.rotation.R.glow("Consecration"))
        second = g.ns.rotation.R.glows[g.G.ActionButton2].modifier
        self.assertEqual(second.GetText(second), "SHIFT")

    def test_consecration_macro_tracks_rank_and_clears_modifier_on_edit(self):
        g = self.pull(self.MACROS + self.RANKS)
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(26573), "SHIFT")
        self.assertEqual(g.G.highlight(20116), "CTRL")
        self.assertEqual(g.G.highlight(None), "normal")
        g.G.body += "(Rank 3)"
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(26573), "SHIFT")
        self.assertEqual(g.G.highlight(20116), "CTRL")
        self.assertEqual(g.G.highlight(None), "normal")
        g.G.body = g.G.body.replace("(Rank 3)", "(Rank 2)")
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(26573), "off")
        for body in ("/cast [mod:shift] Consecration(Rank 1); [combat] Consecration",
                     "/cast [mod:shift] Consecration(Rank 1); Consecration\n/cast Holy Shield",
                     g.secret("string", "body")):
            g.G.body = body
            g.fire("UPDATE_MACROS")
            self.assertEqual(g.G.highlight(26573), "off")
        g.G.body = "/cast [mod:shift] Consecration(Rank 1); Consecration"
        g.fire("UPDATE_MACROS")
        self.assertEqual(g.G.highlight(20116), "off")
        self.assertEqual(g.G.highlight(26573), "SHIFT")

    def test_equipment_changes_macro_spell_without_slot_or_macro_event(self):
        g = self.pull(self.MACROS)
        self.assertEqual(self.buttons(), [1])
        before = g.G.actionReads
        g.advance(1)
        self.assertEqual(g.G.actionReads, before)
        g.G.swapped = True
        g.fire("PLAYER_EQUIPMENT_CHANGED", 16, False)
        self.assertEqual(self.buttons(), [2])
        g.G.swapped = False
        g.fire("UPDATE_MACROS")
        self.assertEqual(self.buttons(), [1])

    def test_macro_restriction_clears_and_recovers_without_bar_edit(self):
        g = self.pull(self.MACROS)
        self.assertEqual(self.buttons(), [1])
        g.G.restricted = True
        self.assertEqual(self.buttons(), [])
        g.G.swapped, g.G.restricted = True, False
        self.assertEqual(self.buttons(), [2])

    def test_duplicate_buttons_share_one_macro_read_per_refresh(self):
        g = self.pull(self.MACROS + """
            GetActionInfo = function(slot)
                if slot <= 2 then return "macro", 101 end
            end
        """)
        self.assertEqual(self.buttons(), [1, 2])
        g.lua.execute("""
            macroReads = 0
            GetMacroSpell = function(id)
                macroReads = macroReads + 1
                if macroReads == 1 then return Mock.secret("number", "macro") end
                return TestSlots[1]
            end
        """)
        g.ns.rotation.R.glow("Consecration")
        self.assertEqual(g.G.macroReads, 1)
        self.assertFalse(self.lit("ActionButton1"))
        self.assertFalse(self.lit("ActionButton2"))
        g.ns.rotation.R.glow("Consecration")
        self.assertEqual(g.G.macroReads, 2)
        self.assertTrue(self.lit("ActionButton1"))
        self.assertTrue(self.lit("ActionButton2"))

    def test_failed_visibility_read_only_removes_affected_button(self):
        g = self.pull()
        self.assertEqual(self.buttons(), [1])
        g.lua.execute("""
            ActionButton1.IsVisible = function() error("restricted") end
            TestSlots[2] = TestSlots[1]
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        self.assertEqual(self.buttons(), [2])

    def test_secret_page_attribute_does_not_reuse_previous_slot(self):
        g = self.pull("""
            ActionButton3:SetAttribute("action", 3)
            ActionButton1.GetAttribute = function(_, key)
                if key == "action" then return pageSlot end
            end
        """)
        self.assertEqual(self.buttons(), [1])
        g.lua.execute('pageSlot = Mock.secret("number", "action")')
        g.fire("ACTIONBAR_PAGE_CHANGED")
        self.assertEqual(self.buttons(), [])
        g.lua.execute('pageSlot = 3; TestSlots[3] = TestSlots[1]')
        g.fire("ACTIONBAR_SLOT_CHANGED", 3)
        self.assertEqual(self.buttons(), [1, 3])

    def test_non_action_state_does_not_reuse_cached_button_field(self):
        g = self.pull()
        self.assertEqual(self.buttons(), [1])
        g.lua.execute('ActionButton1._state_type = "item"')
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertEqual(self.buttons(), [])
        g.lua.execute('ActionButton1._state_type, ActionButton1._state_action = "action", 1')
        g.fire("ACTIONBAR_SLOT_CHANGED", 1)
        self.assertEqual(self.buttons(), [1])

    def test_visible_stance_alias_replaces_hidden_button(self):
        g = self.start(self.BAR + """
            StanceButton1 = CreateFrame("CheckButton", "StanceButton1", UIParent)
            ShapeshiftButton1 = CreateFrame("CheckButton", "ShapeshiftButton1", UIParent)
            ShapeshiftButton1:Hide()
            GetNumShapeshiftForms = function() return 1 end
            GetShapeshiftFormInfo = function() return nil, false, true, 1032 end
        """)
        g.ns.rotation.R.glow("Devotion Aura")
        self.assertTrue(self.lit("StanceButton1"))
        g.lua.execute("StanceButton1:Hide(); ShapeshiftButton1:Show()")
        g.fire("UPDATE_SHAPESHIFT_FORMS")
        g.ns.rotation.R.glow("Devotion Aura")
        self.assertFalse(self.lit("StanceButton1"))
        self.assertTrue(self.lit("ShapeshiftButton1"))
        self.assertEqual(g.errors, [])
