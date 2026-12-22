"""History survives a change of file format in both directions, including sessions whose combat logs are gone
(pipeline/history_files.py)."""
import json
import lzma
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import defense_observations, enemy_observations, forecast_accuracy, fpl_sv, history_files as hf
from pipeline import boss_spell_logs, fpl_logs, history_store, recovery, recovery_archive, snapshot_archive, wisdom_observations

NAME = "dungeon-history.json"
NEXT = {**hf.STORES, NAME: hf.STORES[NAME]._replace(format=4)}


def newer():
    """The registry a later version would ship: dungeon-history.json in format 4, where rows became pulls."""
    def convert(old):
        return dict(old, version=4, sessions={k: dict(pulls=s["rows"]) for k, s in old["sessions"].items()})
    return mock.patch.multiple(hf, STORES=NEXT, CONVERTERS={**hf.CONVERTERS, NAME: {3: convert}})


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.path = self.work / NAME

    def write(self, version, sessions, guid="me", field="rows"):
        self.path.write_text(json.dumps(dict(version=version, guid=guid,
                                             sessions={k: {field: [k]} for k in sessions})), encoding="utf-8")

    def sessions(self):
        return sorted(json.loads(self.path.read_text(encoding="utf-8"))["sessions"])

    def kept(self):
        return sorted(p.name.split(".", 1)[1] for p in (self.work / hf.KEPT).rglob("*") if p.is_file())


class Formats(Case):
    def test_a_newer_version_an_older_one_and_a_newer_one_again_lose_no_session(self):
        self.write(3, ["log gone", "a"])
        with newer():
            hf.prepare(self.work)
            data = json.loads(self.path.read_text())
            self.assertEqual((data["version"], data["sessions"]["log gone"]), (4, {"pulls": ["log gone"]}))
            # The newer version records a session whose log the game then deletes.
            data["sessions"]["recorded by the newer version"] = {"pulls": [1]}
            hf.write_json(self.path, data, json.dumps(data))
        done = hf.prepare(self.work)                 # back on the older version
        self.assertIn("went back", " ".join(done))
        self.assertEqual(self.sessions(), ["a", "log gone"])
        self.assertEqual(json.loads(self.path.read_text())["version"], 3)
        self.write(3, ["log gone", "a", "recorded by the older version"])
        with newer():
            hf.prepare(self.work)
            self.assertEqual(self.sessions(), ["a", "log gone", "recorded by the newer version",
                                               "recorded by the older version"])
            before = self.path.read_bytes()
            self.assertEqual(hf.prepare(self.work), [])
            self.assertEqual(self.path.read_bytes(), before)

    def test_an_interruption_at_any_write_loses_nothing_and_the_next_run_finishes(self):
        real = hf.replace

        def run(steps, stop):
            count = 0

            def failing(src, dst):
                nonlocal count
                count += 1
                if count == stop:
                    raise KeyboardInterrupt
                real(src, dst)
            with mock.patch.object(hf, "replace", failing):
                try:
                    hf.prepare(self.work)
                except KeyboardInterrupt:
                    return True
            return False
        for stop in range(1, 12):
            with self.subTest(stop=stop):
                self.setUp()
                self.write(3, ["gone", "a"])
                with newer():
                    hit = run(1, stop)
                    hf.prepare(self.work)
                    data = json.loads(self.path.read_text())
                    data["sessions"]["new"] = {"pulls": []}
                    hf.write_json(self.path, data, json.dumps(data))
                hit |= run(1, stop)
                hf.prepare(self.work)
                self.assertEqual(self.sessions(), ["a", "gone"])
                with newer():
                    hit |= run(1, stop)
                    hf.prepare(self.work)
                    self.assertEqual(self.sessions(), ["a", "gone", "new"])
        self.assertFalse(hit, "every write was interrupted once")

    def test_an_older_version_never_replaces_a_newer_file(self):
        self.write(4, ["a"], field="pulls")
        before = self.path.read_bytes()
        with self.assertRaises(hf.HistoryError):
            hf.write_json(self.path, dict(version=3, sessions={}), "{}")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("no copy in format 3", hf.check(self.work)[0])
        with self.assertRaises(hf.HistoryError):
            hf.prepare(self.work)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_format_change_without_a_converter_is_refused(self):
        self.write(3, ["a"])
        with mock.patch.object(hf, "STORES", NEXT):
            self.assertIn("no converter", hf.check(self.work)[0])
            with self.assertRaises(hf.HistoryError):
                hf.prepare(self.work)
        self.assertEqual(self.sessions(), ["a"])

    def test_the_formats_the_readers_know_need_no_converter(self):
        for name, store in hf.STORES.items():
            for found in range(hf.READERS_HANDLE_BELOW[name]):
                path = self.work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                hf.dump(path, [] if name in hf.LISTS else {store.key: found} if store.key == "version" or found else {})
                self.assertEqual(hf.check(self.work), [], (name, found))
                hf.prepare(self.work)
                [_] = hf.copies(self.work, name, found)
                path.unlink()

    def test_json_that_is_no_object_is_kept_and_removed(self):
        for text in ("null", "[]"):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(hf.check(self.work), [])
            self.assertIn("damaged", hf.prepare(self.work)[0])
            self.assertFalse(self.path.exists())
        self.assertEqual(len(list(hf.folder(self.work, self.path.name).iterdir())), 2)

    def test_entries_dropped_in_the_same_format_come_back(self):
        self.write(3, ["gone", "a"])
        hf.write_json(self.path, dict(version=3, guid="me", sessions={"a": {}}),
                      json.dumps(dict(version=3, guid="me", sessions={"a": {"rows": [2]}})))
        self.assertEqual(self.kept(), ["format-3.dungeon-history.json"])
        hf.prepare(self.work)
        self.assertEqual(self.sessions(), ["a", "gone"])
        self.assertEqual(json.loads(self.path.read_text())["sessions"]["a"], {"rows": [2]})

    def test_another_characters_sessions_are_kept_apart(self):
        self.write(3, ["theirs"], guid="other")
        mine = dict(version=3, guid="me", sessions={"mine": {}})
        hf.write_json(self.path, mine, json.dumps(mine))
        hf.prepare(self.work)
        self.assertEqual(self.sessions(), ["mine"])
        self.assertEqual(self.kept(), ["format-3.dungeon-history.json"])

    def test_a_damaged_file_is_kept_and_an_unreadable_one_is_not_replaced(self):
        self.path.write_text('{"version": 3, "sess', encoding="utf-8")
        hf.write_json(self.path, dict(version=3, sessions={}), '{"version": 3, "sessions": {}}')
        self.assertEqual(self.kept(), ["damaged.dungeon-history.json"])
        self.write(3, ["a"])
        with mock.patch.object(hf, "load", side_effect=PermissionError("in use")), self.assertRaises(OSError):
            hf.write_json(self.path, dict(version=3, sessions={}), "{}")
        self.assertEqual(self.sessions(), ["a"])

    def test_a_growing_file_needs_no_copy(self):
        self.write(3, ["a"])
        data = dict(version=3, guid="me", sessions={"a": {}, "b": {}})
        hf.write_json(self.path, data, json.dumps(data))
        self.assertEqual(self.kept(), [])


class Readers(Case):
    """The registry names the formats the modules really write, and what it lets through their readers can use."""

    def read(self, name):
        """Read the file as a refresh does, with no log and an empty save."""
        path, sv = self.work / name, str(self.work / "save-copy" / "ForeverProtLogger.lua")
        cfg = {"character": {"guid": "me"}, "export": {"match_tolerance_s": 1, "min_match_cover": 0.5}}
        with mock.patch.object(fpl_logs, "find_logs", return_value=[]), \
                mock.patch.object(forecast_accuracy, "live_data", return_value=([], {})):
            if name.startswith("save-copy/"):
                recovery_archive.update(sv, {})
                snapshot_archive.update(sv, {})
                return fpl_sv.with_archive({}, sv)
            return {NAME: lambda: history_store.refresh(cfg, {}, None, self.work),
                    "wisdom.json": lambda: wisdom_observations.refresh(cfg, [], self.work),
                    "defense.json": lambda: defense_observations.refresh(cfg, self.work),
                    "enemy-scan.json": lambda: enemy_observations.scanned([], "me", path),
                    "boss-spell-scan.json": lambda: boss_spell_logs.scan([], "me", path),
                    "recovery-history.json": lambda: recovery.scan_logs([], "me", self.work)}[name]()

    def test_a_reader_can_use_every_file_that_the_check_lets_through(self):
        """Whatever is in a file, either the check names it or the refresh gets past it and a copy is kept."""
        (self.work / "save-copy").mkdir()
        for name, store in hf.STORES.items():
            group = store.groups[0]
            contents = [None, [], {}, 0, "x", [None], [{"id": 1}], {"item": {"a": {}}}, {"item": None}, {group: None}]
            for number in range(store.format + 2):
                contents += [{store.key: number, "guid": "me", group: held}
                             for held in (None, [], {}, [None], {"a": None}, {"a": []})]
                contents.append({store.key: number})
            path = self.work / name
            for data in (*(json.dumps(c).encode() for c in contents), b"{", b"\xff\xfe"):
                for raw in ((lzma.compress(data), data) if path.suffix == ".xz" else (data,)):
                    with self.subTest(name=name, data=data, packed=raw != data):
                        shutil.rmtree(self.work / hf.KEPT, ignore_errors=True)
                        path.write_bytes(raw)
                        if hf.check(self.work):
                            with self.assertRaises(hf.HistoryError):
                                hf.prepare(self.work)
                            self.assertEqual(path.read_bytes(), raw)
                            continue
                        hf.prepare(self.work)
                        self.read(name)
                        after = path.read_bytes() if path.exists() else b""
                        held = [p.read_bytes() for p in (self.work / hf.KEPT).rglob("*") if p.is_file()]
                        self.assertTrue(raw in held or after and
                                        hf.entries(hf.load(path), store) >= self.entries_in(raw, path, store))
            path.unlink(missing_ok=True)

    def entries_in(self, raw, path, store):
        try:
            return hf.entries(json.loads(lzma.decompress(raw) if path.suffix == ".xz" else raw), store)
        except (ValueError, lzma.LZMAError):
            return {("damaged and not kept",)}

    def test_snapshots_from_before_the_format_number_stay_in_use(self):
        (self.work / "save-copy").mkdir()
        path = self.work / "save-copy" / "snapshot-archive.json.xz"
        hf.dump(path, [{"id": 1, "complete": True}])
        self.assertEqual(hf.check(self.work), [])
        hf.prepare(self.work)
        db = self.read("save-copy/snapshot-archive.json.xz")
        self.assertEqual([s["id"] for s in db["snapshots"]], [1])
        self.assertEqual(hf.load(path)["format"], 2)

    def test_formats_match_the_modules(self):
        self.assertEqual(
            {name: store.format for name, store in hf.STORES.items() if name != NAME},
            {"wisdom.json": wisdom_observations.VERSION, "defense.json": defense_observations.CACHE_VERSION,
             "enemy-scan.json": enemy_observations.SCAN_VERSION, "boss-spell-scan.json": boss_spell_logs.VERSION,
             "recovery-history.json": recovery.SCAN_VERSION,
             "save-copy/recovery-archive.json.xz": recovery_archive.FORMAT,
             "save-copy/snapshot-archive.json.xz": fpl_sv.ARCHIVE_FORMAT,
             "save-copy/text-archive.json.xz": fpl_sv.ARCHIVE_FORMAT})

    def test_the_scans_refuse_a_newer_file(self):
        for name, scan in (("enemy-scan.json", lambda p: enemy_observations.scanned([], "me", p)),
                           ("recovery-history.json", lambda p: recovery.scan_logs([], "me", p.parent))):
            with self.subTest(name):
                path = self.work / name
                path.write_text(json.dumps(dict(version=99, guid="me", logs={"gone": {}})), encoding="utf-8")
                with self.assertRaises(hf.HistoryError):
                    scan(path)
                self.assertIn("99", path.read_text(encoding="utf-8"))
        path = self.work / "boss-spell-scan.json"
        log = self.work / "WoWCombatLog-120126_100000.txt"
        log.write_text("", encoding="utf-8")
        path.write_text(json.dumps(dict(version=99, logs={"gone": {}})), encoding="utf-8")
        with self.assertRaises(hf.HistoryError):
            boss_spell_logs.scan([str(log)], "me", path)

    def test_the_archives_refuse_a_newer_file(self):
        copy = self.work / "save-copy"
        copy.mkdir()
        sv = copy / "ForeverProtLogger.lua"
        for name, update in (("recovery-archive.json.xz", lambda: recovery_archive.update(sv, {})),
                             ("snapshot-archive.json.xz", lambda: snapshot_archive.update(str(sv), {}))):
            with self.subTest(name):
                path = copy / name
                before = lzma.compress(json.dumps(dict(format=99, pulls={"gone": {}}, value=[{"id": 1}])).encode())
                path.write_bytes(before)
                with self.assertRaises(OSError):
                    update()
                self.assertEqual(path.read_bytes(), before)
                path.unlink()

    def test_archived_snapshots_dropped_by_the_save_are_joined(self):
        copy = self.work / "save-copy"
        copy.mkdir()
        path = copy / "snapshot-archive.json.xz"
        hf.dump(path, dict(format=2, value=[{"id": 1}, {"id": 2}]))
        hf.guard(path, dict(format=2, value=[{"id": 2}]))
        hf.dump(path, dict(format=2, value=[{"id": 2}, {"id": 3}]))
        hf.prepare(self.work)
        self.assertEqual([s["id"] for s in hf.load(path)["value"]], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
