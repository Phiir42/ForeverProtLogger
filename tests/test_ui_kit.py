"""The shared parts of the addon's pages: windows, controls, symbols and the gold, blue and red highlight."""
import unittest

from harness import Game
from test_options import MINIMAP_STUB, SETTINGS_STUB

# The client's colour curves, reduced to what the highlight needs: a curve remembers its points, and reading it at a
# share gives the colour of the last point at or under that share.
CURVES = """
    Enum = Enum or {}
    Enum.LuaCurveType = { Step = 1 }
    CreateColor = function(r, g, b, a)
        return { r = r, g = g, b = b, a = a, GetRGBA = function() return r, g, b, a end }
    end
    C_CurveUtil = { CreateColorCurve = function()
        local points = {}
        return { points = points, SetType = function() end,
                 AddPoint = function(_, x, color) points[#points + 1] = { x, color } end }
    end }
    TestShare = 1
    function TestRead(curve)
        local color
        for _, p in ipairs(curve.points) do if TestShare >= p[1] then color = p[2] end end
        return color
    end
"""


class UiKit(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=SETTINGS_STUB + MINIMAP_STUB + CURVES).login()
        self.g.lua.globals().NS = self.g.ns
        self.g.lua.execute("UI = NS.ui; S = function(o) return Mock.F.state[o] end")

    def lua(self, text):
        return self.g.lua.execute(text)

    def test_the_kit_makes_no_frames_until_a_page_needs_them(self):
        self.assertIsNone(self.lua("return next(UI.windows)"))
        self.assertIsNone(self.lua("return UI.popup"))

    def test_window_opens_closes_and_remembers_its_place(self):
        self.lua("""
            W = UI.window("test", { title = "A page", glyph = "guard", width = 500 })
            W.OnOpen = function(arg) Opened = arg end
            UI.register("test", function(arg) W:Open(arg); return W end)
        """)
        self.assertFalse(self.lua("return W:IsShown()"))
        self.assertTrue(self.lua("return UI.toggle('test', 7)"))
        self.assertEqual(self.lua("return W:IsShown(), Opened, W.title:GetText()"), (True, 7, "A page"))
        self.assertTrue(self.lua("""
            for _, name in ipairs(UISpecialFrames) do if name == "FPLWindowtest" then return true end end"""))
        self.lua("""
            W.GetLeft, W.GetTop = function() return 120.4 end, function() return 700 end
            W.header:GetScript("OnDragStop")(W.header)
        """)
        self.assertEqual(self.g.db()["settings"]["windows"]["test"], {"x": 120, "y": 700})
        self.lua("UI.toggle('test')")
        self.assertFalse(self.lua("return W:IsShown()"))
        self.assertEqual(self.g.errors, [])

    def test_long_page_scrolls_inside_the_screen(self):
        self.lua("""
            UIParent:SetSize(1600, 900)
            W = UI.window("long", { title = "Long", width = 400 })
            W:SetFooter(40)
            W:SetBodyHeight(3000)
        """)
        self.assertLessEqual(self.lua("return W:GetHeight()"), 900 * 0.86 + 0.01)
        self.assertTrue(self.lua("return W.thumb:IsShown()"))
        self.lua("W:ScrollTo(99999)")
        self.assertEqual(self.lua("return W.offset"), self.lua("return 3000 - W.shownBody"))
        self.lua("W:SetBodyHeight(100)")
        self.assertEqual(self.lua("return W.offset, W.thumb:IsShown()"), (0, False))

    def test_a_missing_or_failing_page_answers_false(self):
        self.assertFalse(self.lua("return UI.open('nothing')"))
        self.lua("UI.register('broken', function() error('no data') end)")
        self.assertFalse(self.lua("return UI.open('broken')"))
        self.assertIn("no data", self.g.db()["errors"][-1]["msg"])

    def test_check_menu_tabs_and_list(self):
        self.lua("""
            Value, Choice, Picked = false, "b", nil
            Check = UI.check(UIParent, "Text", nil, function() return Value end, function(v) Value = v end)
            Menu = UI.menu(UIParent, { { value = "a", text = "One" }, { value = "b", text = "Two" } },
                function() return Choice end, function(v) Choice = v end)
            Tabs = UI.tabs(UIParent, { "X", "Y" }, function(i) Picked = i end)
            List = UI.list(UIParent, function(l) return CreateFrame("Frame", nil, l) end)
            Check:Click(); Menu:Click()
        """)
        self.assertEqual(self.lua("return Value, Check.mark:IsShown(), Menu.text:GetText()"), (True, True, "Two"))
        self.assertTrue(self.lua("return Check.selected:IsShown() and Check.box:GetWidth() == Check.box:GetHeight()"))
        self.lua("Check:Click()")
        self.assertEqual(self.lua("return Check.mark:IsShown(), Check.selected:IsShown()"), (False, False))
        self.lua("UI.popup.rows[1]:Click(); Tabs.tabs[2]:Click()")
        self.assertEqual(self.lua("return Choice, Menu.text:GetText(), UI.popup:IsShown(), Picked, Tabs.selected"),
                         ("a", "One", False, 2, 2))
        self.assertEqual(self.lua("return List:Fill({ 1, 2, 3 }, function() return 20 end)"), 60)
        self.lua("List:Fill({ 1 }, function() return 20 end)")
        self.assertEqual(self.lua("return #List.rows, List.rows[1]:IsShown(), List.rows[2]:IsShown()"),
                         (3, True, False))

    def test_forever_loading_screens_and_optional_journal_crops(self):
        self.lua('W = UI.window("art", { title = "Art", width = 700 }); H = UI.hero(W, 100, "guard")')
        zone = self.g.lua.eval("function(name) H:SetZone(name); return H.artShown and H.art:GetTexture() end")
        for name, file_id in (("The Hall of Thanes", 7963781), ("Ruins of Lordaeron", 7963782),
                              ("Excavation Site: Wetlands", 7963777), ("City of Dalaran", 7963775),
                              ("Dalaran", 7963775)):
            self.assertEqual(zone(name), file_id, name)
        self.assertFalse(zone("Alcaz Prison"))
        self.assertTrue(self.lua("return H.sigil:IsShown()"))
        self.lua("""C_AddOns.IsAddOnLoaded = function(name) return name == 'Aegis_Forever_Instance_Journal' end
            H.art.GetTextureFileID = function() return 0 end""")
        for name, image in (("The Drowned City", "TheDrownedCity"), ("Krol'dok Stronghold", "KroldokStronghold"),
                            ("Blackmaw Hold", "BlackmawHold"), ("The Shaper's Terrace", "ShapersTerrace"),
                            ("Alcaz Prison", "AlcazPrison")):
            self.assertEqual(zone(name), "Interface\\AddOns\\Aegis_Forever_Instance_Journal\\Media\\Dungeons\\" + image)
        self.assertFalse(zone("Unknown dungeon"))
        self.assertFalse(zone(None))
        self.lua("H.art.SetTexture = function() return false end")
        self.assertFalse(zone("Alcaz Prison"))
        self.assertTrue(self.lua("return H.sigil:IsShown()"))

    def test_symbols_are_drawn_with_lines(self):
        for name in ("guard", "gear", "party", "cross", "notes", "check", "heal", "flask", "down", "right", "close",
                     "tune", "loot", "chart", "bolt"):
            lines = self.lua("return #UI.glyph(UIParent, '%s', 16).lines" % name)
            self.assertGreater(lines, 1, name)
            self.assertLessEqual(lines, 12, name)

    # The highlight.

    def shown(self):
        """{kind: alpha} of the highlight's visible colours."""
        out = {}
        for kind in ("red", "gold", "blue"):
            alpha = self.lua("""
                local f = G.layers["%s"]
                return G:IsShown() and f and f:IsShown() and S(f.parts[1]).vertex[4] or 0""" % kind)
            if alpha:
                out[kind] = alpha
        return out

    def test_highlight_shows_one_colour_at_a_time(self):
        self.lua("G = UI.glow(CreateFrame('Button', nil, UIParent), nil, 40)")
        self.assertEqual(self.shown(), {})
        for kind in ("gold", "blue", "red"):
            self.lua("G:Set('%s')" % kind)
            self.assertEqual(self.shown(), {kind: 1})
        self.lua("G:Set(nil)")
        self.assertEqual(self.shown(), {})
        self.assertEqual(self.g.errors, [])

    def test_armed_red_replaces_gold_only_under_its_share(self):
        self.lua("G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Set('gold'); G:Arm(UI.armed(0.3))")
        self.assertEqual(self.shown(), {"gold": 1})
        self.lua("TestShare = 0.2; G:Paint(TestRead)")
        self.assertEqual(self.shown(), {"red": 1})
        self.lua("TestShare = 0.8; G:Paint(TestRead)")
        self.assertEqual(self.shown(), {"gold": 1})
        self.lua("TestShare = 0.2; G:Paint(TestRead); G:Arm(nil)")
        self.assertEqual(self.shown(), {"gold": 1})

    def test_a_changed_colour_keeps_a_red_that_is_showing(self):
        # Gold ends while health is still low: the next Paint must find red, and no gold beneath it.
        self.lua("G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Arm(UI.armed(0.3)); TestShare = 0.1")
        for kind in ("'gold'", "nil", "'blue'"):
            self.lua("G:Paint(TestRead); G:Set(%s)" % kind)
            self.assertEqual(self.shown(), {"red": 1}, kind)

    def test_armed_blue_stays_under_gold(self):
        self.lua("G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Arm(UI.armed(0.2, 'blue')); TestShare = 0.1")
        self.lua("G:Paint(TestRead)")
        self.assertEqual(self.shown(), {"blue": 1})
        self.lua("G:Set('gold')")
        self.assertEqual(self.shown(), {"gold": 1})
        self.lua("G:Set(nil); TestShare = 0.5; G:Paint(TestRead)")
        self.assertEqual(self.shown(), {})

    def test_refused_colour_leaves_gold_readable(self):
        self.lua("G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Set('gold'); G:Arm(UI.armed(0.3))")
        self.assertFalse(self.lua("return G:Paint(function() error('refused') end)"))
        self.assertEqual(self.shown(), {"gold": 1})

    def test_every_colour_is_the_gold_border_and_leaves_the_icon_alone(self):
        # A bar button as the client has it: its icon, and a record of every write to either of them.
        self.lua("""
            B, WRITES, PLAYS = CreateFrame('Button', nil, UIParent), {}, 0
            B:SetSize(45, 45)
            B.icon = B:CreateTexture(nil, 'BACKGROUND')
            local function watch(o)
                for _, m in ipairs({ 'SetVertexColor', 'SetDesaturated', 'SetDesaturation', 'SetAlpha', 'SetTexture',
                    'SetColorTexture', 'SetAtlas', 'SetBlendMode', 'Hide', 'SetShown', 'CreateTexture',
                    'CreateMaskTexture' }) do
                    o[m] = function() WRITES[#WRITES + 1] = m end
                end
            end
            watch(B); watch(B.icon)
            C_Texture = { GetAtlasInfo = function(name) return { name = name } end }
            G = UI.glow(B, nil, 40)
            G:SetSize(45, 45)
        """)
        border = {"gold": "UI-HUD-ActionBar-Proc-Loop-Flipbook", "red": "UI-HUD-ActionBar-Proc-Loop-Flipbook",
                  "blue": "RotationHelper-ProcLoopBlue-Flipbook"}
        self.lua("TestShare = 0.1")
        for kind, atlas in border.items():
            for light in ("G:Set('%s')", "G:Arm(UI.armed(0.3, '%s')); G:Paint(TestRead)"):
                self.lua(light % kind)
                self.assertEqual(self.shown(), {kind: 1})
                # One drawing, 1.4 times the button: no fill over the icon and no still frame.
                self.assertEqual(self.lua("local f = G.layers.%s; return f.style, #S(f).regions, S(f.tex).atlas, "
                                          "math.floor(f.tex:GetWidth() + 0.5), f.anim ~= nil" % kind),
                                 ("proc", 1, atlas, 63, True))
                self.assertEqual(self.lua("local t, a = S(G.layers.%s.tex).vertex, UI.GLOW.%s.art; "
                                          "return t[1] == a[1] and t[2] == a[2] and t[3] == a[3]" % (kind, kind)), True)
                self.lua("G:Set(nil); G:Arm(nil)")
        self.assertEqual(self.lua("return #WRITES"), 0)
        self.assertEqual(self.g.errors, [])

    def test_a_client_without_the_blue_animation_tints_a_grey_copy_of_the_gold(self):
        self.lua("""
            C_Texture = { GetAtlasInfo = function(name) return not name:find('Blue') and {} or nil end }
            G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Set('blue')
        """)
        self.assertEqual(self.lua("local t = S(G.layers.blue.tex); return t.atlas, t.vertex[1]"),
                         ("UI-HUD-ActionBar-Proc-Loop-Flipbook", 0.36))

    def test_outline_where_the_client_lacks_the_animation(self):
        self.lua("""
            C_Texture = C_Texture or {}
            C_Texture.GetAtlasInfo = function() end
            G = UI.glow(CreateFrame('Button', nil, UIParent)); G:Set('blue')
        """)
        self.assertEqual(self.lua("return UI.glowStyle, #G.layers.blue.parts"), ("outline", 4))
        self.assertEqual(self.shown(), {"blue": 1})


if __name__ == "__main__":
    unittest.main()
