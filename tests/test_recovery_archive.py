"""pipeline/recovery_archive.py: a between-pull record outlives its pull in the save, repeated refreshes add nothing,
the more complete copy of a record wins, another PC's archive merges in, a damaged archive is kept and rebuilt,
and the report reads archived records (recovery.refresh)."""
import json
import lzma
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import history_files
from pipeline import recovery as rc
from pipeline import recovery_archive as ra

ME, ALT = "Player-1-0000000A", "Player-1-0000000C"


def rec(why="pull", ended=30, auras="0 1135 drink 2 30 25 combat 83"):
    return {"v": 1, "why": why, "ended": ended, "auras": auras, "reads": {"aura_plain": 2, "aura_hidden": 0}}


def pull(i, start, recovery=None, level=55):
    p = {"id": i, "start": start, "stop": start + 20.0, "level": level, "zone": "Zul'Farrak", "in_instance": True,
         "addon_version": "0.5.155", "instance": {"name": "Zul'Farrak"}}
    if recovery is not None:
        p["recovery"] = recovery
    return p


def save(*pulls, guid=ME):
    return {"snapshots": [{"id": 1, "time": 100.0, "header": {"guid": guid}}], "pulls": list(pulls)}


class Archive(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.sv = str(Path(self.dir.name) / "save-copy" / "ForeverProtLogger.lua")
        Path(self.sv).parent.mkdir()

    def tearDown(self):
        self.dir.cleanup()

    def test_a_record_survives_its_pull_leaving_the_save(self):
        ra.update(self.sv, save(pull(1, 1000.0, rec()), pull(2, 1100.0)))
        later = save(pull(3, 2000.0, rec()))               # pulls 1 and 2 dropped by keep_pulls
        ra.update(self.sv, later)
        got = ra.pulls(self.sv, later)
        self.assertEqual([p["id"] for p in got], [1, 3])
        self.assertEqual((got[0]["guid"], got[0]["level"], got[0]["instance_name"]), (ME, 55, "Zul'Farrak"))
        [a, b] = rc.addon_gaps(got, ME)
        self.assertEqual((a.pull_id, a.level, a.episodes[0].spell), (1, 55, 1135))

    def test_repeated_refreshes_add_nothing(self):
        db = save(pull(1, 1000.0, rec()))
        self.assertEqual(ra.update(self.sv, db), 1)
        before = Path(ra.path(self.sv)).read_bytes()
        self.assertEqual(ra.update(self.sv, db), 0)
        self.assertEqual(Path(ra.path(self.sv)).read_bytes(), before)
        self.assertEqual(len(ra.pulls(self.sv, db)), 1)

    def test_the_more_complete_copy_wins(self):
        ra.update(self.sv, save(pull(1, 1000.0, rec(why="open", ended=None))))
        ra.update(self.sv, save(pull(1, 1000.0, rec(why="pull", ended=40))))
        ra.update(self.sv, save(pull(1, 1000.0, rec(why="open", ended=None))))    # an older copy comes back
        [p] = ra.pulls(self.sv, {})
        self.assertEqual((p["recovery"]["why"], p["recovery"]["ended"]), ("pull", 40))

    def test_another_characters_records_stay_apart(self):
        ra.update(self.sv, save(pull(1, 1000.0, rec()), guid=ALT))
        ra.update(self.sv, save(pull(2, 2000.0, rec())))
        got = ra.pulls(self.sv, {})
        self.assertEqual(len(got), 2)
        self.assertEqual([a.pull_id for a in rc.addon_gaps(got, ME)], [2])

    def test_a_damaged_archive_is_kept_and_rebuilt(self):
        path = ra.path(self.sv)
        damaged = [b"not xz", lzma.compress(b'{"format": 1, "pulls": {"a')]
        for bad in damaged:
            path.write_bytes(bad)
            self.assertEqual(ra.pulls(self.sv, {}), [])
            self.assertEqual(path.read_bytes(), bad)                # until there is something to write
            self.assertEqual(ra.update(self.sv, save(pull(1, 1000.0, rec()))), 1)
            self.assertEqual(len(ra.pulls(self.sv, {})), 1)
        kept = (path.parent.parent / history_files.KEPT / path.name).iterdir()
        self.assertEqual(sorted(p.read_bytes() for p in kept), sorted(damaged))

    def test_an_archive_without_records_is_rebuilt(self):
        path = ra.path(self.sv)
        for bad in (lzma.compress(b"[]"), lzma.compress(b'{"format": 1, "pulls": 3}')):
            path.write_bytes(bad)
            self.assertEqual(ra.update(self.sv, save(pull(1, 1000.0, rec()))), 1)
            self.assertEqual(len(ra.pulls(self.sv, {})), 1)

    def test_an_archive_that_cant_be_opened_now_is_kept(self):
        ra.update(self.sv, save(pull(1, 1000.0, rec())))
        path = ra.path(self.sv)
        before = path.read_bytes()
        with mock.patch.object(ra.lzma, "open", side_effect=PermissionError("locked")):
            with self.assertRaises(OSError):
                ra.update(self.sv, save(pull(2, 2000.0, rec())))
            with self.assertRaises(OSError):
                ra.pulls(self.sv, save(pull(2, 2000.0, rec())))
        self.assertEqual(path.read_bytes(), before)

    def test_damaged_entries_and_records_are_left_out(self):
        good = ra.entries(save(pull(1, 1000.0, rec())))
        pulls = dict(good, x={"recovery": "no"}, y={"start": "a", "stop": 1, "recovery": {}})
        with lzma.open(ra.path(self.sv), "wt", encoding="utf-8") as fh:
            json.dump({"format": 1, "pulls": pulls}, fh)
        self.assertEqual(len(ra.read(ra.path(self.sv))), 1)
        broken = pull(2, 2000.0, {"why": "pull", "mana": "garbage", "auras": "0 x drink 1 2 3 4"})
        records, damaged = rc.addon_records([*ra.pulls(self.sv, {}), broken], ME)
        self.assertEqual((len(records), damaged), (1, 1))

    def test_another_pcs_archive_merges_in(self):
        other = Path(self.dir.name) / "other" / "ForeverProtLogger.lua"
        other.parent.mkdir()
        ra.update(str(other), save(pull(1, 1000.0, rec())))
        ra.update(self.sv, save(pull(2, 2000.0, rec())))
        self.assertEqual(ra.absorb(self.sv, ra.path(str(other))), 1)
        self.assertEqual(ra.absorb(self.sv, ra.path(str(other))), 0)
        self.assertEqual([p["id"] for p in ra.pulls(self.sv, {})], [1, 2])
        bad = Path(self.dir.name) / "bad.json.xz"
        bad.write_bytes(b"junk")
        self.assertEqual(ra.absorb(self.sv, bad), 0)

    def test_missing_records_stay_missing(self):
        ra.update(self.sv, save(pull(1, 1000.0), pull(2, 1100.0, rec())))
        self.assertEqual([p["id"] for p in ra.pulls(self.sv, {})], [2])


class Refresh(unittest.TestCase):
    def test_the_report_counts_archived_records_once(self):
        with tempfile.TemporaryDirectory() as d:
            sv = str(Path(d) / "ForeverProtLogger.lua")
            consts = {"character": {"guid": ME}}
            with mock.patch("pipeline.fpl_logs.find_logs", return_value=[]):
                first = rc.refresh(consts, save(pull(1, 1000.0, rec())), d, [], sv)
                again = rc.refresh(consts, save(pull(1, 1000.0, rec())), d, [], sv)
                later = rc.refresh(consts, save(pull(5, 5000.0, rec())), d, [], sv)
            self.assertEqual((first["addon_other"], again["addon_other"], later["addon_other"]), (1, 1, 2))
            self.assertTrue((Path(d) / "recovery.md").is_file())

    def test_a_failing_archive_leaves_a_line_not_an_exception(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("pipeline.recovery_archive.update",
                                                             side_effect=PermissionError("locked")):
            line = rc.refresh_line({"character": {"guid": ME}}, save(), d, [], str(Path(d) / "sv.lua"))
        self.assertTrue(line.startswith("Could not update the recovery report"), line)


if __name__ == "__main__":
    unittest.main()
