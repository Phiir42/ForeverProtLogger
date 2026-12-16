"""The addon's self-checks (addon/ForeverProtLogger/SelfCheck.lua) in the mock client: the session row, each pull's
refresh timing and the action bar highlight check."""
import os

import test_rotation_display as display
from harness import ADDON_DIR, CORE_FILES, ROTATION_FILES, Game
from test_addon import VERSION

SELF_CHECK = os.path.join(ADDON_DIR, "SelfCheck.lua")


class SelfCheck(display.Base):
    def start(self, prelude="", data=True, level=None, unverified=True):
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION_FILES, SELF_CHECK], prelude=prelude, unverified=unverified)
        if data:
            self.install(level)
        self.g.login()
        self.addCleanup(lambda: self.assertEqual(self.g.errors, []))
        return self.g

    def sessions(self):
        checks = self.g.G.FPLRotationDB.self_checks
        return [checks.sessions[i] for i in range(1, len(checks.sessions) + 1)]

    def test_session_row_names_the_version_and_loaded_tables(self):
        g = self.start()
        g.advance(11)
        (row,) = self.sessions()
        self.assertEqual(row.version, VERSION)
        self.assertEqual(row.rotation_data, 22)
        self.assertIsNone(row.gear_scores)
        g.fire("PLAYER_LOGOUT")
        self.assertEqual(row.blocked, 0)
        self.assertEqual(row.errors, 0)

    def test_blocked_actions_are_counted_at_logout(self):
        g = self.start()
        g.advance(11)
        g.fire("ADDON_ACTION_BLOCKED", "ForeverProtLogger", "TargetUnit()")
        g.fire("PLAYER_LOGOUT")
        (row,) = self.sessions()
        self.assertEqual(row.blocked, 1)
        self.assertIn("TargetUnit()", row.blocked_first[1])

    def test_each_pull_carries_its_refresh_time(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        g.advance(2.0)
        g.leave_combat()
        (pull,) = self.saved_pulls()
        self.assertGreater(pull.check.refreshes, 0)
        self.assertGreaterEqual(pull.check.max_ms, 0)
        self.assertEqual(pull.check.glow_wrong, 0)

    BAR = display.RotationDisplay.BAR + """
        TestSlots[1] = C_Spell.GetSpellInfo("Consecration").spellID
        TestSlots[2] = C_Spell.GetSpellInfo("Holy Shield").spellID
    """

    def test_a_highlight_on_a_slot_that_changed_counts_as_wrong(self):
        g = self.start(self.BAR)
        g.advance(1.1)
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        r.glow("Consecration")
        g.advance(2.1)
        # The bar map is cached between scans; a moved spell leaves the old button highlighted until the next scan.
        g.lua.execute("TestSlots[1] = C_Spell.GetSpellInfo('Holy Shield').spellID")
        g.advance(2.1)
        r.glow("Consecration")
        g.leave_combat()
        (pull,) = self.saved_pulls()
        self.assertEqual(pull.check.glow_checked, 2)
        self.assertEqual(pull.check.glow_wrong, 1)
        self.assertEqual(pull.check.wrong, "Holy Shield in slot 1 highlighted for Consecration")
