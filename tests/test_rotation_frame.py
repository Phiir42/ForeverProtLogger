"""The styled rotation display (addon/ForeverProtLogger/RotationFrame.lua) in the mock client.

Mock results only: the mock stores what the view sets (text, shown state, size, scale) and draws
nothing, so the look itself still needs a check in the game."""
import os
import unittest

from harness import ADDON_DIR
from test_rotation_display import CORE_FILES, HIDDEN_COOLDOWNS, ROTATION, Base

VIEW = os.path.join(ADDON_DIR, "RotationFrame.lua")


class StyledBase(Base):
    def start(self, prelude="", data=True, level=None, unverified=True):
        from harness import Game
        self.g = Game(addon_files=[*CORE_FILES, ROTATION, VIEW], prelude=prelude, unverified=unverified)
        if data:
            self.install(level)
        self.g.login()
        return self.g

    def state(self):
        self.g.G.FPLRotation.dirty = True                             # out of combat the display refreshes once a second
        self.g.advance(0.2)
        return self.g.G.FPLRotationView.state

    def shown(self, region):
        return region.IsShown(region)


class StyledDisplay(StyledBase):
    def test_panel_replaces_the_plain_text(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        st = self.state()
        rot = g.G.FPLRotation
        self.assertIsNotNone(rot.view)
        self.assertFalse(self.shown(rot.ui.title))
        self.assertFalse(self.shown(rot.ui.lines[1]))
        self.assertEqual(st.badge, "2-4 mobs?")                        # a guess until a pull is seen
        self.assertEqual(st.name, "Consecration")
        self.assertEqual(st.sub, "if not burning")
        self.assertTrue(st.glow)
        rows = [st.rows[i] for i in range(1, len(st.rows) + 1)]
        self.assertEqual([r.name for r in rows][:3], ["Judgement", "Swift Judgement", "Consecration"])
        self.assertEqual([r.on for r in rows].count(True), 1)
        self.assertTrue(rows[2].on)
        # The next row isn't marked by the green bar alone: its name is white, the others grey.
        names = g.lua.eval("(function() local t = {} for i, r in ipairs(FPLRotationView.ui.rows) do "
                           "t[i] = (r.name:GetTextColor()) end return t end)()")
        self.assertEqual(names[3], 1)
        self.assertTrue(all(names[i] < 0.8 for i in names if i != 3))
        self.assertEqual(st.notes[1][2], "Keep enough mana for Holy Shield.")
        frame = rot.ui.frame
        self.assertTrue(220 <= frame.GetWidth(frame) <= 420)
        self.assertGreater(frame.GetHeight(frame), 100)
        self.cast("Consecration")
        self.assertEqual(self.state().name, "Seal of Fury")
        # With the panel up, the plain text lines aren't formatted (they're the fallback).
        self.assertIsNone(self.text("next"))

    def test_badges(self):
        view = self.start().G.FPLRotationView
        lua = self.g.lua
        cases = {"{ kind = 'boss', label = 'X' }": "Boss", "{ kind = 'pack', min = 1, max = 1 }": "1 mob",
                 "{ kind = 'pack', min = 2, max = 4 }": "2-4 mobs", "{ kind = 'pack', min = 5, max = 99 }": "5+ mobs"}
        for profile, want in cases.items():
            self.assertEqual(view.badge(lua.eval(profile), "auto"), want)
        self.assertEqual(view.badge(lua.eval("{ kind = 'boss' }"), "default"), "Boss?")
        # The counted attackers follow only in auto mode; a guess keeps its "?".
        pack = lua.eval("{ kind = 'pack', min = 2, max = 4 }")
        self.assertEqual(view.badge(pack, "auto", 3), "2-4 mobs (3)")
        self.assertEqual(view.badge(pack, "default", 3), "2-4 mobs?")
        self.assertEqual(view.badge(pack, "chosen", 3), "2-4 mobs")
        self.assertEqual(view.badge(pack, "auto", 0), "2-4 mobs")

    def test_badge_shows_the_count_in_a_pull(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("FPLRotation.pull.attackers = 3")
        g.advance(0.2)
        self.assertEqual(self.state().badge, "2-4 mobs (3)")
        g.lua.execute("FPLRotation.pull.attackers = 4")                # a new count is drawn
        g.advance(0.2)
        self.assertEqual(self.state().badge, "2-4 mobs (4)")
        g.leave_combat()
        g.advance(1.5)
        self.assertEqual(self.state().badge, "2-4 mobs (4)")           # the last pull's count stays
        g.slash("/fpl rotation 2-4")
        self.assertEqual(self.state().badge, "2-4 mobs")
        # With a chosen size the count isn't shown, so a new count doesn't redraw.
        g.enter_combat()
        g.advance(0.2)
        drawn = g.G.FPLRotationView.drawn
        g.lua.execute("FPLRotation.pull.attackers = 2")
        g.advance(0.5)
        self.assertEqual(g.G.FPLRotationView.drawn, drawn)

    def test_badge_count_with_a_boss_and_a_new_pull(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("FPLRotation.pull.attackers = 3")
        g.advance(0.2)
        self.assertEqual(self.state().badge, "2-4 mobs (3)")
        g.leave_combat()
        g.advance(1.5)
        g.enter_combat()                                               # a new pull counts again
        g.advance(0.2)
        self.assertNotIn("(3)", self.state().badge)
        g.lua.execute("FPLRotation.pull.attackers = 3; FPLRotation.pull.boss = true")
        g.advance(0.2)
        self.assertEqual(self.state().badge, "Boss")                   # a boss shows no count

    # The data side fills FPLRotation.prep in each buff check (R.checkBuffs) and clears it in combat. These tests
    # set the field themselves, so the buff check keeps what they set.
    KEEP_PREP = """local check = FPLRotation.checkBuffs
        FPLRotation.checkBuffs = function(...)
            local keep = FPLRotation.prep
            local need = check(...)
            FPLRotation.prep = keep
            return need
        end"""

    PREP = """FPLRotation.prep = {
        { kind = "elixir", name = "Elixir of Holy Power", count = 2, value = 3.5 },
        { kind = "food", name = "Baked Salmon", count = 0 },
        { kind = "kit", name = "Mystic Thick Armor Kit", slot = 7, slot_name = "Legs", count = 0, value = 4.5 },
        { kind = "kit", name = "Mystic Thick Armor Kit", slot = 10, slot_name = "Hands", known = false, value = 2.5 },
        { kind = "elixir", name = "Greater Arcane Elixir", count = 1 },
    }"""

    def notes(self):
        return [n[2] for n in self.state().notes.values()]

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
        drawn = g.G.FPLRotationView.drawn
        g.advance(3.0)                                                  # the same hint doesn't redraw
        self.assertEqual(g.G.FPLRotationView.drawn, drawn)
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
        self.assertNotIn("Prep", self.notes())                          # open world: nothing
        g.setInstance()
        g.advance(1.5)
        notes = self.notes()
        i = notes.index("Prep")
        # What the bags hold first, then known values, best first; more than 3 folded.
        self.assertEqual(notes[i + 1:i + 5], ["Elixir of Holy Power (2 in bags)", "Greater Arcane Elixir (1 in bags)",
                                              "Armor kit: legs (none in bags)", "+2 more"])
        V = g.G.FPLRotationView
        # A line with none in bags is greyed; the label has no dot.
        self.assertGreater(g.lua.eval("(FPLRotationView.ui.notes[%d].text:GetTextColor())" % (i + 2)), 0.7)
        self.assertLess(g.lua.eval("(FPLRotationView.ui.notes[%d].text:GetTextColor())" % (i + 4)), 0.5)
        self.assertFalse(g.lua.eval("FPLRotationView.ui.notes[%d].dot:IsShown()" % (i + 1)))
        # A new list with the same contents doesn't redraw; a changed count does.
        g.advance(3.0)
        drawn = V.drawn
        g.lua.execute(self.PREP)
        g.advance(1.5)
        self.assertEqual(V.drawn, drawn)
        g.lua.execute("FPLRotation.prep[1].count = 5")
        g.advance(1.5)
        self.assertIn("Elixir of Holy Power (5 in bags)", self.notes())
        g.lua.execute("FPLRotation.prep[5].value = 9")                  # a new value reorders
        g.advance(1.5)
        notes = self.notes()
        self.assertEqual(notes[notes.index("Prep") + 1], "Greater Arcane Elixir (1 in bags)")
        # Compact mode keeps it; in combat it goes; the setting turns it off.
        g.slash("/fpl rotation compact")
        self.assertIn("Prep", self.notes())
        g.slash("/fpl rotation compact")
        g.setTarget({})
        g.enter_combat()
        g.advance(0.5)
        self.assertNotIn("Prep", self.notes())
        g.leave_combat()
        g.lua.execute(self.PREP)                                        # the data side fills it again out of combat
        g.advance(1.5)
        self.assertIn("Prep", self.notes())
        self.assertIn("off", g.slash("/fpl rotation prep")[-1])
        self.assertNotIn("Prep", self.notes())
        g.slash("/fpl rotation prep")
        g.lua.execute("FPLRotation.prep = {}")
        g.advance(1.5)
        self.assertNotIn("Prep", self.notes())

    def test_prep_order_and_grey_for_unknown_kits(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.setInstance()
        g.lua.execute("""FPLRotation.prep = {
            { kind = "food", name = "Lobster Stew", count = 1 },
            { kind = "kit", slot = 8, slot_name = "Feet", known = false, count = 0 },
            { kind = "elixir", name = "Elixir of Holy Power", count = 1, value = 2 },
        }""")
        g.advance(1.5)
        notes = self.notes()
        i = notes.index("Prep")
        # The valued entry first, then the unvalued ones in the data's order.
        self.assertEqual(notes[i + 1:i + 4], ["Elixir of Holy Power (1 in bags)", "Lobster Stew (1 in bags)",
                                              "Armor kit: feet (check)"])
        # An unknown kit with none in bags is grey like the other lines with none.
        self.assertLess(g.lua.eval("(FPLRotationView.ui.notes[%d].text:GetTextColor())" % (i + 4)), 0.5)
        # A battleground is an instance but not a dungeon: no block.
        g.setInstance(g.to_lua({"name": "Warsong Gulch", "type": "pvp", "maxPlayers": 10}))
        g.lua.execute("FPLRotation.prep[1].count = 3")
        g.advance(1.5)
        self.assertNotIn("Prep", self.notes())
        g.setInstance()
        # A secret instance flag hides the block instead of raising.
        g.lua.execute('IsInInstance = function() return Mock.secret("boolean", "IsInInstance") end')
        g.lua.execute("FPLRotation.prep[1].count = 2")
        g.advance(1.5)
        self.assertNotIn("Prep", self.notes())
        self.assertEqual(g.errors, [])

    def test_prep_lines_widen_the_panel(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.KEEP_PREP)
        g.setInstance()
        g.advance(1.5)
        before = g.G.FPLRotationView.width
        g.lua.execute('FPLRotation.prep = { { kind = "food", name = "%s", count = 3 } }' % ("Very long food name " * 3))
        g.advance(1.5)
        self.assertGreater(g.G.FPLRotationView.width, before)

    def test_the_state_table_is_reused(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""FPLTestStates = {}
            local render = FPLRotationView.render
            FPLRotationView.render = function(st, ...) FPLTestStates[st] = true; return render(st, ...) end""")
        g.enter_combat()
        for _ in range(5):
            self.cast("Consecration")
            g.advance(0.3)
        n = g.lua.eval("(function() local n = 0 for _ in pairs(FPLTestStates) do n = n + 1 end return n end)()")
        self.assertEqual(n, 1)

    def test_hidden_in_combat_has_no_glow(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.enter_combat()
        g.G.FPLRotation.lost = True
        st = self.state()
        self.assertEqual(st.name, "Casts hidden in combat")
        self.assertFalse(st.glow)
        self.assertFalse(any(st.rows[i].on for i in range(1, len(st.rows) + 1)))

    def test_no_data(self):
        g = self.start(data=False)
        g.lua.execute("FPLRotation.rebuild = function() return nil end; FPLRotation.d = nil")
        self.assertEqual(self.state().name, "No rotation data installed")

    def test_lock_and_scale(self):
        g = self.start()
        frame = g.G.FPLRotation.ui.frame
        self.assertIn("locked", g.slash("/fpl rotation lock")[-1])
        self.assertTrue(g.G.FPLRotationDB.settings.locked)
        drag = frame.GetScript(frame, "OnDragStart")
        g.lua.execute("FPLTestMoved = false; local f = FPLRotationFrame; f.StartMoving = function() FPLTestMoved = true end")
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
        frame = g.G.FPLRotation.ui.frame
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
        self.assertEqual(self.g.G.FPLRotationView.state.badge, "2-4 mobs?")
        self.assertLess(lua.eval("(FPLRotationView.ui.badgeText:GetTextColor())"), 0.6)   # a guess is dimmer
        self.assertEqual(g.G.FPLRotationView.ui.glowStyle, "proc")                         # gold, like the flipbook
        g.slash("/fpl rotation 2-4")
        self.state()
        self.assertGreater(lua.eval("(FPLRotationView.ui.badgeText:GetTextColor())"), 0.9)
        # The action bars fell back to the green outline: the panel's glow turns green too.
        lua.execute("FPLRotation.glow_style = 'outline'")              # no state change needed
        self.state()
        self.assertEqual(g.G.FPLRotationView.ui.glowStyle, "outline")
        # Conditions take their text's width (the mock's 6 px a letter); the name fills the rest of the row.
        widths = lua.eval("(function() local t = {} for i, r in ipairs(FPLRotationView.ui.rows) do "
                          "if r.cond:IsShown() then t[i] = r.cond:GetWidth() - #r.cond:GetText() * 6 end end "
                          "return t end)()")
        self.assertTrue(all(w in (0, 1) for w in widths.values()), dict(widths))   # 0: no condition

    def test_position_is_the_top_left_corner_and_survives_scale_changes(self):
        g = self.start()
        frame = g.G.FPLRotation.ui.frame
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
        g.lua.execute("FPLRotationView.render = function() error('boom') end")
        g.advance(1.1)
        rot = g.G.FPLRotation
        self.assertIsNone(rot.view)
        self.assertIn("boom", rot.view_error)
        self.assertTrue(self.shown(rot.ui.title))
        self.assertTrue(self.text("title").startswith("FPL rotation: "))

    def test_an_unchanged_state_is_not_drawn_again(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        view = g.G.FPLRotationView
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
        self.assertEqual(self.state().badge, "5+ mobs")               # so is another profile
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
        g.lua.execute("FPLRotationView.last, FPLRotationView.retries = nil, 0")
        g.G.FPLRotation.dirty = True
        g.advance(0.05)
        self.assertTrue(g.G.FPLRotationView.missing)
        g.lua.execute("FPLTestNoIcons = false")
        self.state()
        self.assertFalse(g.G.FPLRotationView.missing)                  # drawn again with the icons
        drawn = g.G.FPLRotationView.drawn
        self.state()
        self.assertEqual(g.G.FPLRotationView.drawn, drawn)             # and then left alone
        # An icon that never comes stops the redraws after 10 tries.
        g.lua.execute("FPLTestNoIcons = true; FPLRotationView.icons = {}; FPLRotationView.last = nil")
        for _ in range(15):
            self.state()
        drawn = g.G.FPLRotationView.drawn
        self.state()
        self.assertEqual(g.G.FPLRotationView.drawn, drawn)

    def test_boss_profile_names_its_boss_in_the_header(self):
        g = self.start()
        g.slash("/fpl rotation boss")
        self.state()
        self.assertEqual(g.lua.eval("FPLRotationView.ui.header:GetText()"), "GAHZ'RILLA")
        g.slash("/fpl rotation 2-4")
        self.state()
        self.assertEqual(g.lua.eval("FPLRotationView.ui.header:GetText()"), "ROTATION")

    def test_an_error_in_attach_hides_what_it_made(self):
        g = self.start("""
            FPLTestAttachCalls = 0
            local create = UIParent.CreateFontString
        """)
        # A fresh view, attached to a frame whose CreateFontString raises partway through.
        g.lua.execute("""
            local f = CreateFrame("Frame", nil, UIParent)
            f.CreateFontString = function() error("no fonts") end
            FPLTestOK = pcall(FPLRotationView.attach, f, {})
            pcall(FPLRotationView.detach)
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
        self.assertEqual(len(st.rows), full)
        self.assertTrue(all(st.rows[i].cond == "" for i in range(1, full + 1)))
        self.assertEqual(len(st.notes), 0)
        g.slash("/fpl rotation rows 4")
        st = self.state()
        self.assertEqual(len(st.rows), 4)
        g.slash("/fpl rotation rows 9")                                 # refused
        self.assertEqual(g.G.FPLRotationDB.settings.rows, 4)
        g.slash("/fpl rotation compact")
        g.slash("/fpl rotation rows 8")
        self.assertEqual(len(self.state().rows), full)

    def test_pixel_snapping_and_shadow_fallback(self):
        g = self.start("""
            FPLTestSnapped = 0
            PixelUtil = { SetPoint = function(r, ...) FPLTestSnapped = FPLTestSnapped + 1; r:SetPoint(...) end,
                SetHeight = function(r, h) r:SetHeight(h) end, SetWidth = function(r, w) r:SetWidth(w) end }
        """)
        self.state()
        self.assertGreater(g.G.FPLTestSnapped, 8)
        # A font string without a shadow (offset 0, 0) gets one; one with a shadow keeps it.
        g.lua.execute("""
            FPLTestShadows = {}
            local function panel(offset)
                local f = CreateFrame("Frame", nil, UIParent)
                local create = f.CreateFontString
                f.CreateFontString = function(self, ...)
                    local fs = create(self, ...)
                    fs.GetShadowOffset = function() return offset, -offset end
                    fs.SetShadowOffset = function(_, x, y) FPLTestShadows[#FPLTestShadows + 1] = x end
                    return fs
                end
                return f
            end
            FPLRotationView.attach(panel(1), {})
            FPLTestWithShadow = #FPLTestShadows
            FPLRotationView.attach(panel(0), {})
        """)
        self.assertEqual(g.G.FPLTestWithShadow, 0)
        self.assertGreater(len(g.G.FPLTestShadows), 0)

    def room(self, g):
        """Each shown row's name width and the width the row leaves it."""
        return g.lua.eval("""(function()
            local V, t = FPLRotationView, {}
            for i, r in ipairs(V.ui.rows) do
                if r.name:IsShown() then
                    local cond = r.cond:GetWidth()
                    t[i] = { #r.name:GetText() * 6, V.width - (8 + 14 + 16 + 5 + 8) - cond - (cond > 0 and 6 or 0) }
                end
            end
            return t end)()""")

    def test_width_fits_the_names_and_conditions(self):
        g = self.start()
        g.setTarget({})
        self.state()
        V = g.G.FPLRotationView
        frame = g.G.FPLRotation.ui.frame
        self.assertEqual(frame.GetWidth(frame), V.width)
        for name_w, room in self.room(g).values():
            self.assertGreaterEqual(room, name_w)                       # no name is cut
        # A long condition widens the panel, up to 420; past that the condition is cut, never the name.
        wide = self.wide_state(g, "x" * 30)
        self.assertGreater(wide, 300)
        self.assertLessEqual(self.wide_state(g, "x" * 90), 420)
        for name_w, room in self.room(g).values():
            self.assertGreaterEqual(room, name_w)

    def wide_state(self, g, cond):
        g.lua.execute("""
            local V = FPLRotationView
            local st = {}
            for k, v in pairs(V.last) do st[k] = v end
            local when = {}
            for k, v in pairs(st.when) do when[k] = v end
            when[st.profile.priority[1]] = "%s"
            st.when = when
            V.render(st)
        """ % cond)
        return g.G.FPLRotationView.width

    def test_no_data_panel_uses_the_saved_width(self):
        g = self.start(data=False)
        g.lua.execute("FPLRotation.rebuild = function() return nil end; FPLRotation.d = nil")
        g.slash("/fpl rotation width 400")
        self.state()
        self.assertEqual(g.G.FPLRotationView.width, 400)

    def test_width_keeps_the_top_left_corner(self):
        g = self.start()
        frame = g.G.FPLRotation.ui.frame
        self.state()
        g.slash("/fpl rotation width 400")
        self.state()
        self.assertEqual(frame.GetWidth(frame), 400)
        self.assertEqual(frame.GetPoint(frame, 1)[0] if isinstance(frame.GetPoint(frame, 1), tuple) else
                         g.lua.eval("(select(1, FPLRotation.ui.frame:GetPoint(1)))"), "TOPLEFT")
        g.slash("/fpl rotation width 50")                                 # refused
        self.assertEqual(g.G.FPLRotationDB.settings.width, 400)
        g.slash("/fpl rotation reset")
        self.assertIsNone(g.G.FPLRotationDB.settings.width)
        self.state()
        self.assertLess(frame.GetWidth(frame), 400)

    def test_resize_grip(self):
        g = self.start("FPLTestCursor = 500; GetCursorPosition = function() return FPLTestCursor, 0 end")
        self.state()
        V = g.G.FPLRotationView
        grip = V.ui.grip
        self.assertEqual(grip.GetAlpha(grip), 0)
        start = V.width
        g.lua.execute("""
            local g = FPLRotationView.ui.grip
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 560
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnMouseUp")(g, "LeftButton")
        """)
        self.assertEqual(g.G.FPLRotationDB.settings.width, start + 60)
        # Dragged down to the saved width again: the panel still lays out to fit its text.
        g.lua.execute("""
            local g = FPLRotationView.ui.grip
            FPLTestCursor = 500
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 200
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnMouseUp")(g, "LeftButton")
        """)
        self.state()
        self.assertGreaterEqual(V.width, start)
        g.slash("/fpl rotation width auto")
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))              # no OnUpdate once let go
        g.slash("/fpl rotation lock")
        g.lua.execute("""
            local g = FPLRotationView.ui.grip
            g:GetScript("OnMouseDown")(g, "LeftButton")
        """)
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))              # locked: no resizing
        g.slash("/fpl rotation lock")
        # Hiding the panel mid-drag ends the drag and saves the width it reached.
        g.lua.execute("""
            local g = FPLRotationView.ui.grip
            FPLTestCursor = 500
            g:GetScript("OnMouseDown")(g, "LeftButton")
            FPLTestCursor = 520
            g:GetScript("OnUpdate")(g, 0.01)
            g:GetScript("OnHide")(g)
        """)
        self.assertIsNone(grip.dragging)
        self.assertIsNone(grip.GetScript(grip, "OnUpdate"))
        self.assertEqual(g.G.FPLRotationDB.settings.width, start + 20)

    def test_aura_note(self):
        g = self.start()
        g.setTarget({})
        def notes():
            st = self.state()
            return [st.notes[i][2] for i in range(1, len(st.notes) + 1)]
        self.assertFalse(any(n.startswith("Aura") for n in notes()))         # no field: no line
        g.lua.execute('FPLRotation.aura = { name = "Devotion Aura", value = 25.3, running = "Retribution Aura" }')
        self.assertEqual(notes()[0], "Aura: Devotion (now Retribution)")
        drawn = g.G.FPLRotationView.drawn
        self.state()
        self.assertEqual(g.G.FPLRotationView.drawn, drawn)                 # unchanged: not drawn again
        g.lua.execute('FPLRotation.aura = { name = "Devotion Aura", value = 25.3 }')
        self.assertEqual(notes()[0], "Aura: Devotion (none up)")
        g.slash("/fpl rotation compact")
        self.assertEqual(notes(), ["Aura: Devotion (none up)"])            # compact keeps it
        g.lua.execute('FPLRotation.aura = { name = "Devotion Aura", value = 25.3, running = "Devotion Aura" }')
        self.assertEqual(notes(), [])                                      # already up: nothing
        g.lua.execute("FPLRotation.aura = nil")
        self.assertEqual(notes(), [])

    def test_ellesmereui_style(self):
        g = self.start("""
            EllesmereUI = { ELLESMERE_GREEN = { r = 0.1, g = 0.8, b = 0.6 },
                GetFontPath = function() return "Interface\\AddOns\\EllesmereUI\\media\\fonts\\EUI Highway.ttf" end,
                GetFontOutlineFlag = function() return "" end }
        """)
        g.setTarget({})
        self.state()
        header = "FPLRotationView.ui.header"
        fonts = lambda: dict(g.lua.eval("""(function() local t = {} for i, e in ipairs(FPLRotationView.fonts) do
            local path, size = e[1]:GetFont() t[i] = path .. "@" .. tostring(size) end return t end)()""").items())
        before = fonts()
        self.assertGreater(len(set(f.split("@")[1] for f in before.values())), 1, before)   # several sizes in use
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.79, places=2)   # off by default: gold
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
        g.lua.execute('FPLRotation.aura = { name = "Devotion Aura", value = 5 }')
        g.slash("/fpl rotation rows 8")
        self.state()
        self.assertTrue(g.lua.eval('(FPLRotationView.ui.notes[1].text:GetFont()):find("EUI Highway") ~= nil'))
        # The next row's number takes the accent.
        self.assertAlmostEqual(g.lua.eval("""(function() for _, r in ipairs(FPLRotationView.ui.rows) do
            if r.bar:IsShown() then return (r.num:GetTextColor()) end end end)()""") or 0.1, 0.1, places=2)
        # A font changed in EllesmereUI shows at the next change.
        g.lua.execute('EllesmereUI.GetFontPath = function() return "Fonts\\ARIALN.TTF" end')
        g.slash("/fpl rotation compact")
        self.state()
        self.assertIn("ARIALN", g.lua.eval("(" + header + ":GetFont())"))
        g.slash("/fpl rotation compact")
        g.lua.execute("EllesmereUI.ELLESMERE_GREEN.r = 0.9; FPLRotationView.last = nil")    # the accent changed
        self.state()
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.9, places=2)
        g.slash("/fpl rotation eui")
        self.state()
        self.assertAlmostEqual(g.lua.eval("(" + header + ":GetTextColor())"), 0.79, places=2)
        self.assertTrue(g.lua.eval(header + ":GetFontObject() == GameFontNormalSmall"))
        # Off again, every font string reports its GameFont object's font and size.
        after = fonts()
        self.assertEqual({i: after[i] for i in before}, before)

    def test_ellesmereui_style_without_ellesmereui(self):
        g = self.start()
        g.slash("/fpl rotation eui")
        self.state()
        self.assertAlmostEqual(g.lua.eval("(FPLRotationView.ui.header:GetTextColor())"), 0.79, places=2)

    def test_no_missing_widget_methods(self):
        g = self.start()
        self.state()
        self.assertEqual([w for w in g.warnings if "has no method or field" in w], [])


if __name__ == "__main__":
    unittest.main()
