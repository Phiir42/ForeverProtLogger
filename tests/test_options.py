"""The settings page (addon/ForeverProtLogger/Options.lua) and the minimap launcher (Launcher.lua) in the mock client.

The mock has no Settings API and no minimap: the prelude stands in for both, recording what the addon
registers, so these tests check the wiring (each control's getter and setter go through the /fpl command
path) and not how the game draws the page or where a minimap addon puts the button."""
import unittest

from harness import Game

SETTINGS_STUB = """
FPLTestSettings, FPLTestInitializers = {}, 0
Settings = { VarType = { Boolean = "boolean", String = "string", Number = "number" } }
function Settings.RegisterVerticalLayoutCategory(name)
    return { name = name, GetID = function() return 42 end }, { AddInitializer = function() end }
end
function Settings.RegisterProxySetting(category, variable, kind, name, default, get, set)
    local s = { variable = variable, kind = kind, name = name, default = default, get = get, set = set }
    FPLTestSettings[variable] = s
    return s
end
function Settings.CreateCheckbox() FPLTestInitializers = FPLTestInitializers + 1 end
function Settings.CreateSliderOptions(min, max, step) return { min = min, max = max, step = step } end
function Settings.CreateSlider() FPLTestInitializers = FPLTestInitializers + 1 end
function Settings.CreateControlTextContainer()
    local data = {}
    return { Add = function(_, value, label) data[#data + 1] = { value = value, label = label } end,
             GetData = function() return data end }
end
function Settings.CreateDropdown(category, setting, options)
    FPLTestInitializers = FPLTestInitializers + 1
    setting.options = options()
end
function Settings.RegisterAddOnCategory(category) FPLTestCategory = category end
function Settings.OpenToCategory(id) FPLTestOpened = id end
FPLTestHeaders, FPLTestButtons, FPLTestNotified = {}, {}, {}
function Settings.NotifyUpdate(variable) FPLTestNotified[#FPLTestNotified + 1] = variable end
function CreateSettingsListSectionHeaderInitializer(name, tooltip)
    FPLTestHeaders[#FPLTestHeaders + 1] = { name = name, tooltip = tooltip }
    return {}
end
function CreateSettingsButtonInitializer(name, text, click, tooltip)
    FPLTestButtons[name] = { text = text, click = click, tooltip = tooltip }
    return {}
end
"""
MINIMAP_STUB = """
local m = CreateFrame("Frame", "Minimap", UIParent)
m:SetSize(140, 140)
"""


class Options(unittest.TestCase):
    def start(self, prelude=SETTINGS_STUB + MINIMAP_STUB):
        self.g = Game(prelude=prelude).login()
        return self.g

    def setting(self, name):
        return self.g.G.FPLTestSettings["FPL_" + name]

    def get(self, name):
        s = self.setting(name)
        return s.get()

    def set(self, name, value):
        self.setting(name).set(value)
        self.g.advance(0.2)

    def test_page_registers_every_control(self):
        g = self.start()
        self.assertEqual(g.G.FPLTestCategory.name, "ForeverProtLogger")
        names = sorted(g.G.FPLTestSettings.keys())
        self.assertEqual(names, sorted("FPL_" + n for n in (
            "shown", "fade", "locked", "scale", "eui", "compact", "prep", "talents", "rows", "width", "objective",
            "profile", "buttons", "emergency", "health_potion", "mana_potion",
            "use_items", "cleanse_overlay", "autolog", "threat", "armor_warning",
            "minimap", "debug", "upcoming", "target_mark", "stun_cue", "item_tooltips", "review_popup")))
        self.assertEqual(g.G.FPLTestInitializers, 28)
        self.assertTrue(self.get("prep"))                              # the Prep checkbox turns it off and on
        self.set("prep", False)
        self.assertIs(g.G.FPLRotationDB.settings.prep, False)
        self.set("prep", True)
        self.assertTrue(self.get("prep"))                  # and one button
        options = self.setting("profile").options
        self.assertEqual([options[i].value for i in range(1, len(options) + 1)], ["auto", "boss", "1", "2-4", "5+"])

    def test_rotation_controls_use_the_rotation_commands(self):
        g = self.start()
        rot = g.ns.rotation.R
        frame = rot.ui.frame
        self.assertTrue(self.get("shown"))
        self.set("shown", False)
        self.assertFalse(frame.IsShown(frame))
        self.assertFalse(self.get("shown"))
        self.set("shown", True)
        self.assertTrue(frame.IsShown(frame))

        self.set("locked", True)
        self.assertTrue(g.G.FPLRotationDB.settings.locked)
        self.set("locked", True)                                     # setting it again doesn't toggle it back
        self.assertTrue(self.get("locked"))

        self.set("scale", 1.25)
        self.assertEqual(frame.GetScale(frame), 1.25)
        self.assertEqual(self.get("scale"), 1.25)

        self.set("compact", True)
        self.assertTrue(g.G.FPLRotationDB.settings.compact)
        self.set("compact", True)
        self.assertTrue(self.get("compact"))
        self.set("rows", 4.6)                                       # the slider's value, rounded
        self.assertEqual(g.G.FPLRotationDB.settings.rows, 5)
        self.assertEqual(self.get("rows"), 5)

        self.set("width", 200)
        self.assertIsNone(g.G.FPLRotationDB.settings.width)
        self.set("width", 333)
        self.assertEqual(g.G.FPLRotationDB.settings.width, 330)
        self.assertEqual(self.get("width"), 330)

        self.set("objective", "sustain")
        self.assertEqual(self.get("objective"), "sustain")
        self.set("profile", "5+")
        self.assertEqual(self.get("profile"), "5+")
        self.assertEqual(g.ns.rotationView.state.badge, "5+ enemies")

        self.set("buttons", False)
        self.assertFalse(g.G.FPLRotationDB.settings.buttons)
        self.set("buttons", False)
        self.assertFalse(self.get("buttons"))

    def text_title(self):
        ui = self.g.ns.rotation.R.ui
        return ui.title.GetText(ui.title)

    def test_no_first_run_line_with_a_pc_table(self):
        g = self.start(SETTINGS_STUB + MINIMAP_STUB + "FPLGearScores = { profiles = {} }")
        names = [h.name for h in g.G.FPLTestHeaders.values()]
        self.assertFalse(any(n.startswith("Nothing from your PC") for n in names))

    def test_first_run_chat_line_is_once_and_only_in_debug_mode(self):
        g = self.start()
        self.assertFalse(any("/fpl options" in line for line in g.chat))     # quiet outside debug mode
        self.assertFalse(g.G.FPLRotationDB.welcomed)
        g.slash("/fpl debug on")
        g.lua.execute("FPLLauncher.welcome()")
        self.assertTrue(any("/fpl options" in line for line in g.chat))
        self.assertTrue(g.G.FPLRotationDB.welcomed)
        n = len(g.chat)
        g.lua.execute("FPLLauncher.welcome()")
        self.assertEqual(len(g.chat), n)

    def test_version_descriptions_reset_and_refresh(self):
        g = self.start()
        headers = g.G.FPLTestHeaders
        version = g.G.C_AddOns.GetAddOnMetadata("ForeverProtLogger", "Version")
        self.assertTrue(version)
        self.assertEqual(headers[1].name, "ForeverProtLogger " + version)
        # The test client has no PC tables, so the first-run line follows the version.
        self.assertTrue(headers[2].name.startswith("Nothing from your PC yet: run pipeline\\fpl_refresh.py"))
        described = [headers[i] for i in range(3, len(headers) + 1)]
        self.assertEqual([h.name for h in described], ["Rotation panel", "Logging", "Gear scores", "Other"])
        self.assertTrue(all(h.tooltip for h in described))
        # Reset position: the button and /fpl rotation reset put the display back at its starting place.
        db = g.G.FPLRotationDB.settings
        db.point = g.to_lua(["TOPLEFT", "BOTTOMLEFT", 10, 20])
        button = g.G.FPLTestButtons["Reset position"]
        self.assertEqual(button.text, "Reset")
        button.click()
        self.assertIsNone(g.G.FPLRotationDB.settings.point)
        frame = g.G.FPLRotationFrame
        self.assertEqual(frame.GetPoint(frame)[0], "CENTER")
        self.assertTrue(any("rotation reset" in line for line in g.slash("/fpl rotation help")))
        # A /fpl command tells the open page to read every setting again.
        g.lua.execute("FPLTestNotified = {}")
        g.slash("/fpl rotation lock")
        notified = list(g.G.FPLTestNotified.values())
        self.assertIn("FPL_locked", notified)
        self.assertIn("FPL_debug", notified)
        self.assertNotIn("FPL_reset", notified)

    def test_fade_follows_the_slash_command(self):
        g = self.start()
        self.assertTrue(self.get("fade"))
        self.set("fade", False)
        self.assertIs(g.G.FPLRotationDB.settings.fade, False)
        g.slash("/fpl rotation fade")
        self.assertTrue(self.get("fade"))

    def test_logging_and_debug_go_through_fpl(self):
        g = self.start()
        self.assertEqual(self.get("autolog"), "on")
        self.set("autolog", "instance")
        self.assertEqual(self.get("autolog"), "instance")
        self.assertEqual(g.G.ForeverProtLoggerDB.settings.autolog, "instance")
        self.set("autolog", "off")
        self.assertEqual(self.get("autolog"), "off")
        self.assertTrue(self.get("threat"))
        self.set("threat", False)
        self.assertFalse(g.G.ForeverProtLoggerDB.settings.threat)
        self.assertFalse(self.get("debug"))
        self.set("debug", True)
        self.assertTrue(g.G.ForeverProtLoggerDB.debug)

    def test_slash_options_opens_the_window_and_it_leads_to_the_page(self):
        g = self.start()
        for command in ("/fpl options", "/fpl config"):
            g.slash(command)
            window = g.G.FPLWindowsettings
            self.assertTrue(window.IsShown(window))
            window.Hide(window)
        self.assertIsNone(g.G.FPLTestOpened)
        g.G.FPLOptions.openPage()
        self.assertEqual(g.G.FPLTestOpened, 42)
        self.assertTrue(any("/fpl options" in line for line in g.slash("/fpl help")))

    def test_minimap_button(self):
        g = self.start()
        button = g.G.ForeverProtLoggerMinimapButton
        self.assertIsNotNone(button)
        # where EllesmereUIMinimap looks for buttons
        self.assertTrue(g.lua.eval("ForeverProtLoggerMinimapButton:GetParent() == Minimap"))
        self.assertGreaterEqual(button.GetWidth(button), 20)
        self.assertTrue(button.IsShown(button))
        self.set("minimap", False)
        self.assertFalse(button.IsShown(button))
        self.assertTrue(g.G.FPLRotationDB.launcher.hide)
        self.set("minimap", True)
        self.assertTrue(button.IsShown(button))

        frame = g.ns.rotation.R.ui.frame
        g.G.FPLLauncher.click("RightButton")
        self.assertFalse(frame.IsShown(frame))
        g.G.FPL_OnAddonCompartmentClick("ForeverProtLogger", "RightButton")
        self.assertTrue(frame.IsShown(frame))
        g.G.FPLLauncher.click("LeftButton")
        window = g.G.FPLWindowsettings
        self.assertTrue(window.IsShown(window))
        g.G.FPLLauncher.click("LeftButton")
        self.assertFalse(window.IsShown(window))
        self.assertEqual(g.toc_meta.get("AddonCompartmentFunc"), "FPL_OnAddonCompartmentClick")

    def test_launcher_status_line(self):
        g = self.start()
        status = g.G.FPLLauncher.status
        self.assertEqual(status(), "Pull size auto, logging on, no gear scores")
        g.slash("/fpl autolog instance")
        g.lua.execute("""
            ForeverProtLoggerDB.snapshots = { { id = 20, time = time() - 9000 },
                { id = 21, time = time() - 3 * 3600 - 60 } }
            FPLGearScores = { snapshot_id = 21 }
        """)
        self.assertEqual(status(), "Pull size auto, logging in dungeons, scores from a snapshot 3 h ago")
        g.lua.execute("FPLGearScores = { snapshot_id = 5 }")
        self.assertEqual(status(), "Pull size auto, logging in dungeons, scores from snapshot #5")
        g.lua.execute("FPLGearScores.snapshot_id = 20; ForeverProtLoggerDB.snapshots[1].time = time() - 600")
        self.assertTrue(status().endswith("scores from a snapshot 10 min ago"))
        g.lua.execute("FPLTestLines = {}; FPLLauncher.tooltip({ AddLine = function(_, s) "
                      "FPLTestLines[#FPLTestLines + 1] = s end })")
        self.assertEqual(g.G.FPLTestLines[2], status())

    def test_libdbicon_draws_the_button_when_loaded(self):
        g = self.start(prelude=SETTINGS_STUB + MINIMAP_STUB + """
            FPLTestIcon = { shown = {} }
            local ldb = { NewDataObject = function(_, name, obj) obj.name = name; FPLTestObject = obj; return obj end }
            local icon = {
                Register = function(_, name, obj, db)
                    FPLTestIcon.name, FPLTestIcon.obj, FPLTestIcon.db = name, obj, db end,
                Show = function(_, name) FPLTestIcon.shown[name] = true end,
                Hide = function(_, name) FPLTestIcon.shown[name] = false end,
            }
            LibStub = setmetatable({}, { __call = function(_, major)
                if major == "LibDataBroker-1.1" then return ldb end
                if major == "LibDBIcon-1.0" then return icon end
            end })
        """)
        self.assertEqual(g.G.FPLTestIcon.name, "ForeverProtLogger")
        self.assertTrue(g.lua.eval("FPLTestIcon.db == FPLRotationDB.launcher"))
        self.assertTrue(g.lua.eval("FPLTestIcon.obj == FPLTestObject"))
        self.assertEqual(g.G.FPLTestObject.type, "launcher")
        self.assertIsNone(g.G.ForeverProtLoggerMinimapButton)        # no own button next to LibDBIcon's
        self.set("minimap", False)
        self.assertFalse(g.G.FPLTestIcon.shown["ForeverProtLogger"])
        self.assertTrue(g.G.FPLRotationDB.launcher.hide)
        self.set("minimap", True)
        self.assertTrue(g.G.FPLTestIcon.shown["ForeverProtLogger"])
        frame = g.ns.rotation.R.ui.frame
        g.G.FPLTestObject.OnClick(None, "RightButton")
        self.assertFalse(frame.IsShown(frame))

    def test_older_interface_options_panel(self):
        g = self.start(prelude="""
            InterfaceOptions_AddCategory = function(panel) FPLTestPanel = panel end
            InterfaceOptionsFrame_OpenToCategory = function(panel) FPLTestOpenedPanel = panel end
        """)
        self.assertEqual(g.G.FPLTestPanel.name, "ForeverProtLogger")
        g.G.FPLOptions.openPage()
        self.assertTrue(g.lua.eval("FPLTestOpenedPanel == FPLTestPanel"))
        self.assertIsNone(g.G.FPLLauncher.button)                    # no minimap in this client

    def test_no_settings_api_at_all(self):
        g = self.start(prelude="")
        self.assertIsNone(g.G.FPLOptions.error)
        g.G.FPLOptions.openPage()
        self.assertIn("no settings page", g.chat[-1])


if __name__ == "__main__":
    unittest.main()
