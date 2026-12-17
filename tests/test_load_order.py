"""Robustness: the addon's .toc files load in order and every user-facing path runs without a Lua error,
with no PC tables, empty ones, tables in an older format, and values of the wrong type."""
import unittest

from harness import Game
from test_item_scores import PRELUDE as TOOLTIP_PRELUDE
from test_options import MINIMAP_STUB, SETTINGS_STUB

DATA = {
    "missing": "",
    "empty": "FPLGearScores = {}; FPLRotationData = {}; FPLRunReview = {}",
    # Older formats: a score table from before worn values, profile labels and per-pull counts; a rotation
    # table from before the spellbook rules (no spells, known or level).
    "old": """
        FPLGearScores = { snapshot_id = 5, profiles = { { label = "1 attacker", weights = { Stamina = 1 } } },
            items = { ["item:6:0"] = { name = "Old", scores = { { delta = 1.5, slot = 6 } } } },
            equipped = { [6] = { key = "item:7:0", name = "Belt" } } }
        FPLRotationData = { profiles = { { label = "1 attacker", min = 1, max = 1,
            priority = { "Consecration", "Holy Shield" } } } }
    """,
    "wrong types": "FPLGearScores = 'x'; FPLRotationData = 5; FPLRunReview = { id = 'x', lines = { 1, {} }, tips = 3 }",
}

COMMANDS = ["/fpl", "/fpl help", "/fpl options", "/fpl rotation", "/fpl rotation", "/fpl rotation help",
            "/fpl rotation lock", "/fpl rotation lock", "/fpl rotation scale 1.2", "/fpl rotation width 300",
            "/fpl rotation width auto", "/fpl rotation rows 4", "/fpl rotation compact", "/fpl rotation compact",
            "/fpl rotation fade", "/fpl rotation eui", "/fpl rotation buttons", "/fpl rotation reads",
            "/fpl rotation auto", "/fpl rotation reset", "/fpl review"]


class LoadOrder(unittest.TestCase):
    def run_through(self, data):
        g = Game(prelude=TOOLTIP_PRELUDE + SETTINGS_STUB + MINIMAP_STUB + data).login()
        for cmd in COMMANDS:
            g.slash(cmd)
        g.setTarget({})
        g.enter_combat()
        g.advance(2.0)
        g.leave_combat()
        g.advance(2.0)
        # A bag item and a worn item tooltip.
        tip = g.G.GameTooltip
        for link in ("|Hitem:6::::::::48:::::|h[Old]|h", g.G.GetInventoryItemLink("player", 6)):
            if link:
                tip.SetText(tip, "Native item")
                g.G.FPLTestItemPostCall(tip, g.to_lua(dict(hyperlink=link, lines=[dict(leftText="x")])))
        g.lua.execute("FPLLauncher.click('LeftButton'); FPLLauncher.click('RightButton'); "
                      "FPLLauncher.tooltip(GameTooltip)")
        return g

    def test_foreign_globals_are_untouched(self):
        g = self.run_through(" FPLRotation, FPLShowGear, FPLRotationView = 11, 12, 13 ")
        self.assertEqual((g.G.FPLRotation, g.G.FPLShowGear, g.G.FPLRotationView), (11, 12, 13))
        self.assertEqual(g.errors, [])
        self.assertIsNotNone(g.ns.rotation.R.view)
        self.assertIsNotNone(g.ns.showGear)

    def test_panel_files_load_without_rotation_lua(self):
        # RotationFrame.lua and Options.lua take shared helpers from Rotation.lua; without it they still load,
        # and the settings page still shows the saved values.
        import os
        from harness import ADDON_DIR, TOC_PATH, parse_toc
        from harness import ROTATION_FILES
        files = [os.path.join(ADDON_DIR, f) for f in parse_toc(TOC_PATH)[1]
                 if os.path.join(ADDON_DIR, f) not in ROTATION_FILES]
        g = Game(addon_files=files, prelude=SETTINGS_STUB + MINIMAP_STUB,
                 sv_text="FPLRotationDB = { settings = { locked = true, scale = 1.5 } }").login()
        self.assertIsNotNone(g.ns.rotationView)
        self.assertIsNone(g.ns.rotation)
        self.assertIsNone(g.G.FPLOptions.error)
        self.assertIs(g.G.FPLTestSettings["FPL_locked"].get(), True)
        self.assertEqual(g.G.FPLTestSettings["FPL_scale"].get(), 1.5)
        self.assertEqual(g.errors, [])

    def test_every_data_state_loads_and_runs_cleanly(self):
        for name, data in DATA.items():
            with self.subTest(data=name):
                g = self.run_through(data)
                self.assertEqual(g.errors, [], "%s: %s" % (name, g.errors))
                db = g.db() or {}
                errors = db.get("errors")
                self.assertFalse(errors and len(errors), "%s: DB.errors %s" % (name, errors))
                self.assertIsNone(g.ns.rotation.R.view_error, name)
                self.assertIsNotNone(g.ns.rotation.R.view, name)       # the styled panel stayed up
                # Errors the modules catch and keep instead of raising.
                for where in ("Mock.addon.rotation.R.error", "Mock.addon.rotation.R.glow_error",
                              "FPLOptions.error", "FPLLauncher.error", "Mock.addon.runReview.failed"):
                    self.assertIsNone(g.lua.eval(where), "%s: %s" % (name, where))


if __name__ == "__main__":
    unittest.main()
