"""The redesigned interface as a whole, with every addon file loaded in the mock client: the commands and links that open
the pages, and the combat panel together with the cues of the other files. Each page has tests of its own.
"""
import unittest

from harness import Game
from test_options import MINIMAP_STUB, SETTINGS_STUB

PAGES = {"/fpl prep": "prep", "/fpl consumables": "consumables", "/fpl reference": "rotation", "/fpl gear": "gear",
         "/fpl options": "settings"}
# A step curve that answers for the share of health the test sets, as in test_emergency.py.
HEALTH = """
    C_CurveUtil = { CreateColorCurve = function()
        local c = { points = {} }
        function c:SetType() end
        function c:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
        return c
    end }
    Enum = Enum or {}
    Enum.LuaCurveType = { Step = 1 }
    testHealth = 1
    function UnitHealthPercent(unit, predicted, curve)
        local pick = curve.points[1][2]
        for _, p in ipairs(curve.points) do if testHealth >= p[1] then pick = p[2] end end
        return pick
    end
"""


class Interface(unittest.TestCase):
    def start(self, prelude=""):
        self.g = Game(prelude=SETTINGS_STUB + MINIMAP_STUB + prelude).login()
        self.g.lua.globals().NS = self.g.ns
        return self.g

    def tearDown(self):
        self.assertEqual(self.g.errors, [])
        self.assertFalse(self.g.db().get("errors"))

    def shown(self, page):
        return self.g.lua.eval("(function() local w = _G['FPLWindow%s'] return w ~= nil and w:IsShown() end)()" % page)

    def test_all_pages_follow_the_border_setting_including_preparation(self):
        from test_rotation_frame import StyledDisplay

        g = self.start(StyledDisplay.BRONZE)
        g.lua.execute('EllesmereUI.EXPRESSWAY = "Highway.ttf"; EllesmereUI.MEDIA_PATH = "media/"')
        g.slash("/fpl rotation eui")
        for command, page in PAGES.items():
            g.slash(command)
            w = g.G["FPLWindow" + page]
            self.assertIsNotNone(w.skin.bronze, page)
            self.assertEqual(w.title.GetFont(w.title)[0], "Highway.ttf")
            self.assertFalse(w.skin.bg.IsShown(w.skin.bg))
            self.assertTrue(w.grain.IsShown(w.grain))
            self.assertEqual(w.grain.GetPoint(w.grain)[3:], (4, -4))
        box = g.ns.settingsPage.frame.checks[11]
        self.assertTrue(box.on)
        for expected in (False, True):
            box.GetScript(box, "OnClick")(box)
            for page in PAGES.values():
                w = g.G["FPLWindow" + page]
                self.assertEqual(w.skin.bronze is not None, expected)
                self.assertEqual(w.grain.IsShown(w.grain), expected)
                self.assertEqual(w.skin.bg.IsShown(w.skin.bg), not expected)

    def test_login_builds_no_window(self):
        self.start()
        self.g.advance(30)
        built = [p for p in ("review", "gearItem", *PAGES.values()) if self.g.G["FPLWindow" + p] is not None]
        self.assertEqual(built, [])

    def test_each_command_opens_its_page_and_prints_nothing(self):
        self.start()
        for command, page in PAGES.items():
            with self.subTest(command):
                self.assertEqual(self.g.slash(command), [])
                self.assertTrue(self.shown(page))

    def test_the_pages_open_in_combat(self):
        self.start()
        self.g.setTarget({})
        self.g.enter_combat()
        for command, page in PAGES.items():
            with self.subTest(command):
                self.g.slash(command)
                self.g.advance(1)
                self.assertTrue(self.shown(page))
        self.g.leave_combat()
        self.g.advance(2)

    def test_the_gear_commands_with_a_word_stay_in_chat(self):
        self.start()
        self.assertTrue(self.g.slash("/fpl gear balanced"))
        self.assertTrue(self.g.slash("/fpl gear list"))
        self.assertFalse(self.shown("gear"))

    def test_a_page_that_cannot_open_says_so(self):
        self.start()
        self.g.lua.execute("NS.ui.views.prep = nil; NS.ui.views.gear = nil")
        self.assertIn("can't open", " ".join(self.g.slash("/fpl prep")))
        self.assertTrue(self.g.slash("/fpl gear"))           # the sets in chat instead

    def test_the_help_names_every_page(self):
        self.start()
        text = "\n".join(self.g.slash("/fpl help"))
        for command in PAGES:
            self.assertIn("  %s " % command, text)

    def test_every_link_between_the_pages_opens_one(self):
        self.start()
        # Clicks each link of each page. A link opens a page by its name, so a wrong name would answer false.
        found = self.g.lua.execute("""
            local opened, seen, open, link = {}, {}, NS.ui.open, NS.ui.link
            NS.ui.open = function(name, arg)
                local ok = open(name, arg)
                opened[#opened + 1] = name .. (ok and "" or " failed")
                return ok
            end
            local links = {}
            NS.ui.link = function(parent, text, fn)
                local b = link(parent, text, fn)
                links[#links + 1] = b
                return b
            end
            for _, page in ipairs({ "prep", "consumables", "rotation", "gear", "settings" }) do open(page) end
            for _, b in ipairs(links) do
                local label, click = b.text:GetText(), b:GetScript("OnClick")
                if click and (label:find("[Pp]repar") or label:find("eference") or label:find("eminders")) then click(b) end
            end
            NS.prepView.openGear(); NS.prepView.openRotation(); NS.prepView.openConsumables()
            return table.concat(opened, ", ")
        """)
        self.assertNotIn("failed", found)
        self.assertLessEqual({"prep", "consumables", "gear", "rotation"}, set(found.split(", ")))

    def test_the_emergency_cues_reach_the_panel_and_end_with_the_fight(self):
        g = self.start(HEALTH)
        g.setTarget({})
        g.enter_combat()
        g.advance(1)
        g.lua.execute("""
            testHealth = 0.10
            NS.rotation.R.emergency.color()
            -- The titles of the panel's rows that the client draws, with the alpha that it gave them.
            function drawn()
                local out = {}
                for _, row in ipairs(NS.rotationView.ui.armed) do
                    local color = Mock.F.state[row.title].color
                    if row:IsShown() and color[4] > 0 then out[#out + 1] = row.title:GetText() end
                end
                return table.concat(out, ", ")
            end
        """)
        self.assertEqual(g.lua.eval("drawn()"), "Lay on Hands, Templar's Bulwark")      # the most urgent on top
        g.lua.execute("testHealth = 1; NS.rotation.R.emergency.color()")
        self.assertEqual(g.lua.eval("drawn()"), "")
        g.lua.execute("testHealth = 0.10; NS.rotation.R.emergency.color()")
        g.leave_combat()
        g.advance(2)
        self.assertEqual(g.lua.eval("drawn()"), "")


if __name__ == "__main__":
    unittest.main()
