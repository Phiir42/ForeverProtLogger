"""The PC's snapshot archive: every snapshot the refresh has read stays readable after the addon drops it."""
import os
import tempfile
import unittest

import checkout_paths  # noqa: F401

import fpl_sv
import snapshot_archive


def save_text(snaps):
    rows = ",\n".join(f'{{["id"]={i}, ["time"]={1000 + i}, ["note"]="{note}"'
                       + (', ["slim"]=true' * (note == "slimmed")) + "}" for i, note in snaps)
    return "ForeverProtLoggerDB = {\n[\"snapshots\"]={\n" + rows + "\n},\n[\"pulls\"]={}\n}\n"


class SnapshotArchive(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.sv = os.path.join(self.folder.name, "ForeverProtLogger.lua")

    def tearDown(self):
        self.folder.cleanup()

    def write(self, snaps):
        with open(self.sv, "w", encoding="utf-8") as fh:
            fh.write(save_text(snaps))

    def ids_and_notes(self):
        return [(s["id"], s["note"]) for s in fpl_sv.snapshots(fpl_sv.load_sv(self.sv))]

    def test_without_an_archive_the_save_is_read_as_it_is(self):
        self.write([(1, "whole"), (2, "whole")])
        self.assertEqual(self.ids_and_notes(), [(1, "whole"), (2, "whole")])

    def test_dropped_snapshots_come_back_from_the_archive(self):
        self.write([(1, "whole"), (2, "whole"), (3, "whole")])
        self.assertEqual(snapshot_archive.update(self.sv), 3)
        self.write([(2, "slim"), (3, "whole"), (4, "whole")])     # the addon dropped 1 and slimmed 2
        self.assertEqual(snapshot_archive.update(self.sv), 1)
        self.assertEqual(self.ids_and_notes(), [(1, "whole"), (2, "slim"), (3, "whole"), (4, "whole")])
        self.write([(4, "whole"), (5, "whole")])
        self.assertEqual(self.ids_and_notes(), [(1, "whole"), (2, "whole"), (3, "whole"), (4, "whole"), (5, "whole")])

    def test_a_snapshot_slimmed_after_it_was_archived_is_read_whole(self):
        self.write([(1, "whole"), (2, "whole")])
        snapshot_archive.update(self.sv)
        self.write([(1, "slimmed"), (2, "whole"), (3, "slimmed")])     # 3 was slimmed before the PC read it
        self.assertEqual(self.ids_and_notes(), [(1, "whole"), (2, "whole"), (3, "slimmed")])

    def test_a_retry_under_the_same_id_keeps_the_save_copy(self):
        self.write([(1, "whole")])
        snapshot_archive.update(self.sv)
        with open(self.sv, encoding="utf-8") as fh:
            text = fh.read().replace('["note"]="whole"', '["note"]="slimmed", ["slim"]=true, ["hash"]="retry"')
        with open(self.sv, "w", encoding="utf-8") as fh:
            fh.write(text)
        self.assertEqual(self.ids_and_notes(), [(1, "slimmed")])

    def test_load_archives_what_it_reads(self):
        self.write([(1, "whole"), (2, "whole")])
        snapshot_archive.load(self.sv)
        self.write([(2, "whole")])
        self.assertEqual(self.ids_and_notes(), [(1, "whole"), (2, "whole")])

    def test_an_update_with_nothing_new_writes_nothing(self):
        self.write([(1, "whole")])
        snapshot_archive.update(self.sv)
        before = os.path.getmtime(fpl_sv.archive_path(self.sv))
        self.assertEqual(snapshot_archive.update(self.sv), 0)
        self.assertEqual(os.path.getmtime(fpl_sv.archive_path(self.sv)), before)


if __name__ == "__main__":
    unittest.main()
