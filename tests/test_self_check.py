"""The addon's self-checks (addon/ForeverProtLogger/SelfCheck.lua) in the mock client: the session row, each pull's
refresh timing and the action bar highlight check."""
import os
import re
import tempfile

import test_rotation_display as display
from harness import ADDON_DIR, CORE_FILES, ROTATION_FILES, Game
from test_addon import VERSION

SELF_CHECK = os.path.join(ADDON_DIR, "SelfCheck.lua")


class SelfCheck(display.Base):
    def start(self, prelude="", data=True, level=None, unverified=True, toc=None):
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION_FILES, SELF_CHECK], prelude=prelude, unverified=unverified,
                      toc=toc)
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

    def stamped_toc(self, build="0123456789ab"):
        """The addon's .toc with the ## X-Build line tools/deploy.ps1 writes into the installed copy."""
        with open(os.path.join(ADDON_DIR, "ForeverProtLogger.toc"), encoding="utf-8") as f:
            text = re.sub(r"^(## Version:.*)$", rf"\1\n## X-Build: {build}", f.read(), count=1, flags=re.M)
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        path = os.path.join(folder, "ForeverProtLogger.toc")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def test_session_and_pull_rows_name_the_installed_build(self):
        g = self.start(toc=self.stamped_toc())
        g.advance(11)
        (row,) = self.sessions()
        self.assertEqual((row.version, row.build), (VERSION, "0123456789ab"))
        g.setTarget({})
        g.enter_combat()
        g.advance(2.0)
        g.leave_combat()
        (pull,) = self.saved_pulls()
        self.assertEqual((pull.check.version, pull.check.build), (VERSION, "0123456789ab"))

    def test_status_names_the_build(self):
        g = self.start(toc=self.stamped_toc())
        self.assertIn(f"v{VERSION} build 0123456789ab (schema", "\n".join(g.slash("/fpl status")))

    def test_an_unstamped_copy_records_no_build(self):
        g = self.start()
        g.advance(11)
        (row,) = self.sessions()
        self.assertIsNone(row.build)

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
