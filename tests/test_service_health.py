"""pipeline/service_health.py and the addon's view of it: the table the PC writes after code updates, table builds
and heartbeats, the stale-save check, the retried rename on Windows access errors, and the lines the minimap
tooltip and /fpl status show."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from harness import Game
from private_home import setUpModule  # noqa: F401
from pipeline import generated, lua_data, service_health as sh

MINIMAP_STUB = """
local m = CreateFrame("Frame", "Minimap", UIParent)
m:SetSize(140, 140)
"""


class Folders(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.work = root / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.sv = root / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
        self.sv.parent.mkdir(parents=True)
        self.sv.write_text("save")
        self.addon = root / "Interface" / "AddOns" / "ForeverProtLogger"
        self.addon.mkdir(parents=True)
        self.toc = self.addon / "ForeverProtLogger.toc"
        self.toc.write_text("A.lua\nServiceHealthData.lua\n")

    def installed(self):
        return lua_data.read_table(self.addon / sh.FILE, sh.NAME)


class Record(Folders):
    def test_each_part_keeps_its_latest_outcome_in_one_table(self):
        sh.record(self.work, self.sv, "update", True, "Installed abc1234.", now=100, commit="abc1234")
        sh.record(self.work, self.sv, "build", False, "Rotation failed.\nmore detail", now=200)
        table = self.installed()
        self.assertEqual(table["update"], {"ok": True, "at": 100, "note": "Installed abc1234.", "commit": "abc1234"})
        self.assertEqual(table["build"], {"ok": False, "at": 200, "note": "Rotation failed."})
        self.assertEqual((table["written"], table["format"]), (200, 1))
        self.assertEqual((self.work.parent / sh.FILE).read_text(encoding="utf-8"),
                         (self.addon / sh.FILE).read_text(encoding="utf-8"))
        sh.record(self.work, self.sv, "build", True, "Tables built.", now=300)
        self.assertIs(self.installed()["build"]["ok"], True)

    def test_an_addon_whose_toc_lacks_the_table_gets_only_the_inputs_copy(self):
        self.toc.write_text("A.lua\n")
        sh.record(self.work, self.sv, "update", True, "ok", now=1)
        self.assertFalse((self.addon / sh.FILE).exists())
        self.assertTrue((self.work.parent / sh.FILE).exists())

    def test_a_long_note_is_cut_to_one_line(self):
        sh.record(self.work, None, "build", False, "x" * 500, now=1)
        note = json.loads(sh.part_path(self.work, "build").read_text(encoding="utf-8"))["note"]
        self.assertEqual(len(note), sh.NOTE_CHARS)
        self.assertTrue(note.endswith("..."))

    def test_an_owner_that_can_not_be_read_now_writes_nothing_and_ends_nothing(self):
        """The service writes this table on every pass. A question without an answer must not stop it."""
        sh.record(self.work, self.sv, "update", True, "before", now=1)
        with mock.patch.object(sh.locations, "publisher", side_effect=PermissionError("in use")), \
                mock.patch("sys.stderr") as err:
            sh.record(self.work, self.sv, "update", True, "after", now=2)
        self.assertEqual(self.installed()["update"]["note"], "before")
        self.assertIn("in use", "".join(str(c) for c in err.write.call_args_list))

    def test_a_write_failure_is_printed_not_raised(self):
        with mock.patch.object(generated, "write_atomic", side_effect=OSError("disk full")), \
                mock.patch("sys.stderr") as err:
            sh.record(self.work, self.sv, "update", True, "ok", now=1)
        self.assertIn("disk full", "".join(str(c) for c in err.write.call_args_list))


class Stale(Folders):
    def handled(self, mtime_ns):
        (self.work / "state.json").write_text(json.dumps({"mtime": mtime_ns}))

    def test_a_save_not_built_for_an_hour_is_stale(self):
        saved = self.sv.stat().st_mtime_ns
        self.handled(saved - 1)
        self.assertIsNone(sh.stale_save(self.sv, self.work, saved / 1e9 + sh.STALE_S - 1))
        self.assertEqual(sh.stale_save(self.sv, self.work, saved / 1e9 + sh.STALE_S), saved // 1_000_000_000)
        self.handled(saved)
        self.assertIsNone(sh.stale_save(self.sv, self.work, saved / 1e9 + sh.STALE_S))

    def test_heartbeat_writes_every_ten_minutes_or_when_staleness_changes(self):
        saved = self.sv.stat().st_mtime_ns
        self.handled(saved)
        beat = sh.Heartbeat()
        start = saved / 1e9
        beat.beat(self.work, self.sv, start)
        self.assertEqual(self.installed()["service"], {"at": int(start)})
        beat.beat(self.work, self.sv, start + 60)
        self.assertEqual(self.installed()["service"], {"at": int(start)})          # nothing new to say
        self.handled(saved - 1)
        beat.beat(self.work, self.sv, start + sh.STALE_S)
        self.assertEqual(self.installed()["service"]["stale_save"], saved // 1_000_000_000)
        beat.beat(self.work, self.sv, start + sh.STALE_S + sh.HEARTBEAT_S)
        self.assertEqual(self.installed()["service"]["at"], int(start + sh.STALE_S + sh.HEARTBEAT_S))


class Replace(unittest.TestCase):
    def test_a_refused_rename_is_tried_again(self):
        real = os.replace
        refusals = [PermissionError(13, "Access is denied")] * 2

        def flaky(src, dst):
            if refusals:
                raise refusals.pop()
            real(src, dst)

        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder) / "a", Path(folder) / "b"
            src.write_text("new")
            dst.write_text("old")
            with mock.patch.object(generated.os, "replace", side_effect=flaky), \
                    mock.patch.object(generated.time, "sleep") as sleep:
                generated.replace(src, dst)
            self.assertEqual(dst.read_text(), "new")
            self.assertEqual([c.args[0] for c in sleep.call_args_list], list(generated.REPLACE_WAITS_S[:2]))

    def test_a_lasting_refusal_or_another_error_is_raised(self):
        with mock.patch.object(generated.os, "replace", side_effect=PermissionError("busy")) as replace, \
                mock.patch.object(generated.time, "sleep"), self.assertRaises(PermissionError):
            generated.replace("a", "b")
        self.assertEqual(replace.call_count, len(generated.REPLACE_WAITS_S) + 1)
        with mock.patch.object(generated.os, "replace", side_effect=FileNotFoundError("gone")) as replace, \
                self.assertRaises(FileNotFoundError):
            generated.replace("a", "b")
        self.assertEqual(replace.call_count, 1)


class InGame(unittest.TestCase):
    def start(self, health):
        g = Game(prelude=MINIMAP_STUB + "local now = time()\nFPLServiceHealth = " + health).login()
        self.addCleanup(lambda: self.assertEqual(g.errors, []))
        return g

    def tooltip(self, g):
        g.lua.execute("FPLTestLines = {}; FPLLauncher.tooltip({ AddLine = function(_, s) "
                      "FPLTestLines[#FPLTestLines + 1] = s end })")
        lines = g.G.FPLTestLines
        return [lines[i] for i in range(1, len(lines) + 1)]

    def test_a_healthy_service_shows_nothing(self):
        g = self.start("{ format = 1, written = now, update = { ok = true, at = now, note = 'Installed abc.' },"
                       " build = { ok = true, at = now, note = 'Tables built.' }, service = { at = now - 60 } }")
        self.assertEqual(len(g.ns.core.U.serviceHealth()), 0)
        self.assertEqual(len(self.tooltip(g)), 4)                    # name, status and the two click lines
        self.assertIsNone(g.G.FPLLauncher.warned)
        self.assertFalse(any("PC" in line for line in g.slash("/fpl status")))

    def test_failures_stale_tables_and_a_silent_service_are_named_without_chat(self):
        g = self.start("{ format = 1, written = now,"
                       " update = { ok = false, at = now - 120, note = 'Update to abc1234 failed its tests.' },"
                       " build = { ok = false, at = now - 60, note = 'Rotation failed.' },"
                       " service = { at = now - 7200, stale_save = now - 9000 } }")
        self.assertEqual(g.chat, [])                                  # nothing prints on its own
        lines = [line for line in self.tooltip(g) if "PC" in line or "Tables" in line]
        self.assertEqual(len(lines), 4, lines)
        self.assertIn("Code update failed on the PC", lines[0])
        self.assertIn("Update to abc1234 failed its tests.", lines[0])
        self.assertIn("Table build failed on the PC", lines[1])
        self.assertIn("Tables not yet built from the game's save of", lines[2])
        self.assertIn("The PC service last ran", lines[3])
        status = "\n".join(g.slash("/fpl status"))
        self.assertIn("Rotation failed.", status)
        self.assertTrue(g.G.FPLLauncher.warned)                     # the minimap icon is tinted red

    def test_no_table_means_nothing_to_say(self):
        g = Game(prelude=MINIMAP_STUB).login()
        self.assertEqual(len(g.ns.core.U.serviceHealth()), 0)


if __name__ == "__main__":
    unittest.main()
