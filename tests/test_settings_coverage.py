"""Every setting on the settings page has a /fpl command, a control, a tooltip and a default that a fresh install
reads."""
import unittest

from harness import Game
from test_options import MINIMAP_STUB, SETTINGS_STUB

# Each control's variable -> a /fpl command that changes it. A new control without a command fails here.
COMMANDS = {
    "shown": "/fpl rotation", "locked": "/fpl rotation lock", "fade": "/fpl rotation fade",
    "scale": "/fpl rotation scale 1.5", "eui": "/fpl rotation eui", "compact": "/fpl rotation compact",
    "prep": "/fpl rotation prep", "talents": "/fpl rotation talents",
    "objective": "/fpl rotation objective sustain",
    "rows": "/fpl rotation rows 4", "width": "/fpl rotation width 300", "profile": "/fpl rotation 2-4",
    "buttons": "/fpl rotation buttons", "emergency": "/fpl rotation emergency",
    "health_potion": "/fpl rotation healthpotion", "mana_potion": "/fpl rotation manapotion",
    "use_items": "/fpl rotation useitems", "cleanse_overlay": "/fpl rotation cleanse",
    "autolog": "/fpl autolog off", "threat": "/fpl threat off", "armor_warning": "/fpl armor off",
    "upcoming": "/fpl upcoming off", "item_tooltips": "/fpl tooltips off",
    "target_mark": "/fpl targetmark off", "stun_cue": "/fpl stuncue off", "review_popup": "/fpl review auto off",
    "minimap": "/fpl minimap", "debug": "/fpl debug on",
}


class SettingsCoverage(unittest.TestCase):
    def test_every_setting_has_a_command_a_control_and_a_default(self):
        g = Game(prelude=SETTINGS_STUB + MINIMAP_STUB).login()
        controls = g.G.FPLOptions.CONTROLS
        seen = set()
        for i in range(1, len(controls) + 1):
            c = controls[i]
            # Every control and section header has a label and a hover text.
            if c.header:
                self.assertTrue(c.text, "no description for the %s header" % c.header)
                continue
            self.assertTrue(c[3] and c[4], "no label or tooltip for " + str(c[2]))
            if c[1] == "button":
                continue
            var = c[2]
            seen.add(var)
            with self.subTest(setting=var):
                self.assertIn(var, COMMANDS, "no /fpl command listed for " + var)
                self.assertIn("FPL_" + var, g.G.FPLTestSettings, "no settings control for " + var)
                get = c[6]
                default = c[5]
                self.assertIsNotNone(default)
                self.assertEqual(get(), default, var + ": a fresh install doesn't read the default")
                g.slash(COMMANDS[var])
                self.assertNotEqual(get(), default, var + ": the command didn't change it")
        self.assertEqual(seen, set(COMMANDS))


if __name__ == "__main__":
    unittest.main()
