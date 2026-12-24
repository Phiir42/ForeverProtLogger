"""The record of which recommendations were on screen in each pull (RotationCues.lua), in the mock."""
import tempfile
import unittest
from pathlib import Path

import test_rotation_display as display
from pipeline import client_checks
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase

CRUSADER = "Seal of the Crusader"


def spans(text):
    return [tuple(float(x) for x in part.split(" ")) for part in text.split(";")]


class RotationCues(StyledBase):
    # Two enemies on nameplates; TestStatus is the simple threat status of a member against one of them.
    PARTY = display.RotationDisplay.PLATES + """
        IsInRaid = function() return false end
        IsInGroup = function() return true end
        GetNumSubgroupMembers = function() return 2 end
        TestStatus = function(who, unit) return who == "player" and 3 or 0 end
        local status = UnitThreatSituation
        UnitThreatSituation = function(who, unit)
            if unit and unit:find("^nameplate") then return TestStatus(who, unit) end
            return status(who, unit)
        end
    """

    def rows(self, kind):
        cues = self.g.G.FPLRotationDB.cues
        rows = cues and cues[kind]
        return [rows[i] for i in range(1, len(rows) + 1)] if rows else []

    def pull(self, seconds=5.0):
        self.g.enter_combat()
        self.g.advance(seconds)
        self.g.leave_combat()

    def test_a_row_holds_the_missing_seal_before_the_pull_and_the_casts_named_in_it(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            FPLRotationData.prepull_seal = "Seal of the Crusader"
            Mock.addon.rotation.R.rebuild()
            Mock.setInstance("Maraudon")
        """)
        g.advance(100)
        g.setTarget({})
        self.pull()
        (row,) = self.rows("dungeon")
        self.assertEqual(row.seal, "none")
        (first, last), = spans(row.cues["next " + CRUSADER])
        self.assertEqual(first, -60)                        # only the last minute before the pull is kept
        self.assertGreaterEqual(last, 0)
        self.assertEqual(row.seconds, 5.0)
        self.assertEqual(row.version, g.ns.core.VERSION)
        self.assertEqual(self.rows("world"), [])
        self.assertEqual(g.errors, [])

    def test_a_cue_that_stays_on_starts_again_in_the_next_row(self):
        g = self.start(HIDDEN_COOLDOWNS)
        R = g.ns.rotation.R
        R.cue("armed Test", True)
        self.pull()
        g.advance(10)
        self.pull()
        R.cue("armed Test", False)
        g.advance(100)
        self.pull()
        rows = self.rows("world")
        self.assertEqual(spans(rows[0].cues["armed Test"])[0][1], 5.0)
        self.assertEqual(spans(rows[1].cues["armed Test"]), [(-10.0, 5.0)])
        self.assertIsNone(rows[2].cues["armed Test"])       # it went off more than a minute before
        self.assertEqual(g.errors, [])

    def test_a_flickering_cue_is_bounded_and_keeps_its_newest_times(self):
        g = self.start(HIDDEN_COOLDOWNS)
        R = g.ns.rotation.R
        g.enter_combat()
        for _ in range(R.cues.SPANS + 10):
            R.cue("button Test", True)
            g.advance(0.2)
            R.cue("button Test", False)
            g.advance(0.2)
        g.leave_combat()
        times = spans(self.rows("world")[0].cues["button Test"])
        self.assertEqual(len(times), R.cues.SPANS)
        self.assertAlmostEqual(times[-1][1], (R.cues.SPANS + 10) * 0.4 - 0.2, places=1)

    def test_a_hidden_panel_records_nothing(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.slash("/fpl rotation hide")
        g.advance(100)
        g.setTarget({})
        self.pull()
        self.assertEqual(list(self.rows("world")[0].cues.keys()), [])
        self.assertEqual(g.errors, [])

    def test_outdoor_pulls_do_not_push_dungeon_pulls_out(self):
        g = self.start(HIDDEN_COOLDOWNS)
        keep = g.ns.rotation.R.cues.KEEP
        keep.dungeon, keep.world = 3, 2
        g.lua.execute('Mock.setInstance("Maraudon")')
        for _ in range(4):
            self.pull(1.0)
        g.lua.execute("Mock.leaveInstance()")
        for _ in range(5):
            self.pull(1.0)
        self.assertEqual((len(self.rows("dungeon")), len(self.rows("world"))), (3, 2))

    def test_the_threat_status_is_counted_in_dungeons(self):
        for answer, want in (("who == 'player' and 3 or 0", {"held": 2}),
                             ("who == 'player' and 1 or who == 'party2' and 3 or 0", {"loose": 2, "party": 2}),
                             ("3", {"held": 2, "both": 2}), ("nil", {"none": 2}),
                             ('Mock.secret("number", "status")', {"hidden": 2})):
            with self.subTest(answer=answer):
                g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
                g.lua.execute('Mock.setInstance("Maraudon"); TestStatus = function(who, unit) return %s end' % answer)
                g.enter_combat()
                for i in (1, 2):
                    g.lua.execute(f'TestPlates["nameplate{i}"] = true')
                    g.fire("NAME_PLATE_UNIT_ADDED", f"nameplate{i}")
                g.advance(10.0)
                g.leave_combat()
                seen = dict(self.rows("dungeon")[0].holders.items())
                looks = max(seen.values()) // 2
                self.assertGreaterEqual(looks, 4)           # every 2 s, not on every count
                self.assertLessEqual(looks, 6)
                self.assertEqual({k: n for k, n in seen.items() if n}, {k: n * looks for k, n in want.items()})
                self.assertEqual(g.errors, [])

    def test_the_question_is_not_asked_outdoors_or_alone(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
        self.pull()
        self.assertIsNone(self.rows("world")[0].holders)
        g.lua.execute('Mock.setInstance("Maraudon"); GetNumSubgroupMembers = function() return 0 end')
        self.pull()
        self.assertIsNone(self.rows("dungeon")[0].holders)

    def test_the_pc_report_reads_the_saved_rows(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
        g.lua.execute("""
            FPLRotationData.prepull_seal = "Seal of the Crusader"
            Mock.addon.rotation.R.rebuild()
            Mock.setInstance("Maraudon")
            TestPlates.nameplate1 = true
            TestStatus = function(who) return who == "player" and 0 or 3 end
        """)
        g.advance(30)
        g.setTarget({})
        self.pull()
        g.advance(1)
        self.cast(CRUSADER)
        self.pull()
        g.logout()
        with tempfile.TemporaryDirectory() as folder:
            save = Path(folder) / "ForeverProtLogger.lua"
            save.write_text(g.save_sv(), encoding="utf-8")
            db = client_checks.rotation_db(save)
        out = {name: (result, detail) for name, result, detail in client_checks.cue_checks(db)}
        self.assertEqual(out["Shown recommendations recorded"], ("pass", "2 dungeon and 0 outdoor pulls"))
        self.assertEqual(out["Seal before dungeon pulls"],
                         ("pass", "1 of 2 dungeon pulls began without a seal; a seal icon had been up before 1 of them"))
        self.assertEqual(out["Enemy's holder readable in dungeons"][0], "pass")


if __name__ == "__main__":
    unittest.main()
