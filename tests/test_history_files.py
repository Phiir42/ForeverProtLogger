"""History survives a change of file format in both directions, including sessions whose combat logs are gone
(pipeline/history_files.py, history_restore.py)."""
from contextlib import ExitStack
import hashlib
import json
import lzma
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
import replay_fixture
from pipeline import defense_observations, enemy_observations, fpl_sv, history_files as hf, history_readers, history_restore as hs
from pipeline import boss_spell_logs, fpl_common, history_store, recovery, recovery_archive, snapshot_archive, wisdom_observations

NAME = "dungeon-history.json"
NEXT = {**hf.STORES, NAME: hf.STORES[NAME]._replace(format=4)}


def saved(work, name, data, at="", stamp="1"):
    """A kept copy with the name that history_files.keep() gives these contents (bytes, or data to write)."""
    path = hf.folder(work, name) / at / "new"
    if not isinstance(data, bytes):
        hs.dump(path.with_suffix(Path(name).suffix), data)
        path = path.with_suffix(Path(name).suffix)
    else:
        hf.write_bytes(path, data)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
    return path.replace(path.with_name(f"{stamp}-{digest}.format-{hf.STORES[name].format}.{Path(name).name}"))


def newer():
    """The registry a later version would ship: dungeon-history.json in format 4, where rows became pulls."""
    def convert(old):
        return dict(old, version=4, sessions={k: dict(pulls=s["rows"]) for k, s in old["sessions"].items()})
    stack = ExitStack()
    stack.enter_context(mock.patch.object(hf, "STORES", NEXT))
    stack.enter_context(mock.patch.object(hs, "CONVERTERS", {**hs.CONVERTERS, NAME: {3: convert}}))
    return stack


class Case(unittest.TestCase):
    any_entry = True

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.path = self.work / NAME
        # The entries here stand for sessions without their contents; Entries checks what the readers accept.
        if self.any_entry:
            patch = mock.patch.multiple(history_readers, usable=lambda *_: True, fit=lambda *_: True)
            patch.start()
            self.addCleanup(patch.stop)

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
            hs.prepare(self.work)
            data = json.loads(self.path.read_text())
            self.assertEqual((data["version"], data["sessions"]["log gone"]), (4, {"pulls": ["log gone"]}))
            # The newer version records a session whose log the game then deletes.
            data["sessions"]["recorded by the newer version"] = {"pulls": [1]}
            hf.write_json(self.path, data, json.dumps(data))
        done = hs.prepare(self.work)                 # back on the older version
        self.assertIn("went back", " ".join(done))
        self.assertEqual(self.sessions(), ["a", "log gone"])
        self.assertEqual(json.loads(self.path.read_text())["version"], 3)
        self.write(3, ["log gone", "a", "recorded by the older version"])
        with newer():
            hs.prepare(self.work)
            self.assertEqual(self.sessions(), ["a", "log gone", "recorded by the newer version",
                                               "recorded by the older version"])
            before = self.path.read_bytes()
            self.assertEqual(hs.prepare(self.work), [])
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
                    hs.prepare(self.work)
                except KeyboardInterrupt:
                    return True
            return False
        for stop in range(1, 12):
            with self.subTest(stop=stop):
                self.setUp()
                self.write(3, ["gone", "a"])
                with newer():
                    hit = run(1, stop)
                    hs.prepare(self.work)
                    data = json.loads(self.path.read_text())
                    data["sessions"]["new"] = {"pulls": []}
                    hf.write_json(self.path, data, json.dumps(data))
                hit |= run(1, stop)
                hs.prepare(self.work)
                self.assertEqual(self.sessions(), ["a", "gone"])
                with newer():
                    hit |= run(1, stop)
                    hs.prepare(self.work)
                    self.assertEqual(self.sessions(), ["a", "gone", "new"])
        self.assertFalse(hit, "every write was interrupted once")

    def test_an_older_version_never_replaces_a_newer_file(self):
        self.write(4, ["a"], field="pulls")
        before = self.path.read_bytes()
        with self.assertRaises(hf.HistoryError):
            hf.write_json(self.path, dict(version=3, sessions={}), "{}")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("no copy in format 3", hs.check(self.work)[0])
        with self.assertRaises(hf.HistoryError):
            hs.prepare(self.work)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_last_service_begins_a_new_file_rather_than_not_start(self):
        """The checkout's service has no version before it that could run instead."""
        self.write(4, ["a"], field="pulls")
        newer_file = self.path.read_bytes()
        self.assertEqual(hs.check(self.work, last_resort=True), [])
        self.assertIn("a new file begins", hs.prepare(self.work, last_resort=True)[0])
        self.assertFalse(self.path.exists())
        [copy] = hs.copies(self.work, NAME, 4)
        self.assertEqual(copy.read_bytes(), newer_file)
        self.write(3, ["b"])
        with newer():
            hs.prepare(self.work)
            self.assertEqual(self.sessions(), ["a", "b"])

    def test_a_format_change_without_a_converter_is_refused(self):
        self.write(3, ["a"])
        with mock.patch.object(hf, "STORES", NEXT):
            self.assertIn("no converter", hs.check(self.work)[0])
            with self.assertRaises(hf.HistoryError):
                hs.prepare(self.work)
        self.assertEqual(self.sessions(), ["a"])

    def test_the_formats_the_readers_know_need_no_converter(self):
        for name, store in hf.STORES.items():
            for found in range(hs.READERS_HANDLE_BELOW[name]):
                path = self.work / name
                path.parent.mkdir(parents=True, exist_ok=True)
                hs.dump(path, {store.key: found})
                self.assertEqual(hs.check(self.work), [], (name, found))
                hs.prepare(self.work)
                [_] = hs.copies(self.work, name, found)
                path.unlink()

    def test_entries_dropped_in_the_same_format_come_back(self):
        self.write(3, ["gone", "a"])
        hf.write_json(self.path, dict(version=3, guid="me", sessions={"a": {}}),
                      json.dumps(dict(version=3, guid="me", sessions={"a": {"rows": [2]}})))
        self.assertEqual(self.kept(), ["format-3.dungeon-history.json"])
        hs.prepare(self.work)
        self.assertEqual(self.sessions(), ["a", "gone"])
        self.assertEqual(json.loads(self.path.read_text())["sessions"]["a"], {"rows": [2]})

    def test_another_characters_sessions_are_kept_apart(self):
        self.write(3, ["theirs"], guid="other")
        mine = dict(version=3, guid="me", sessions={"mine": {}})
        hf.write_json(self.path, mine, json.dumps(mine))
        hs.prepare(self.work)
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
    """The registry names the formats the modules really write."""

    def test_old_and_damaged_files_are_left_to_their_readers(self):
        """Whatever is in a file, prepare() changes only the formats it converts or goes back from, and does not fail."""
        (self.work / "save-copy").mkdir()
        for name, store in hf.STORES.items():
            group, path = store.groups[0], self.work / name
            contents = [None, [], {}, 0, "x", [None], [{"id": 1}], {"item": {"a": {}}}, {group: None}]
            for number in range(store.format + 1):
                contents += [{store.key: number, "guid": "me", group: held}
                             for held in (None, [], {}, [None], ["gone"], {"a": None}, {"a": []}, [{"id": 2}])]
            kept = hf.folder(self.work, name)
            for data in (*(json.dumps(c).encode() for c in contents), b"{", b"\xff\xfe"):
                raw = lzma.compress(data) if path.suffix == ".xz" else data
                with self.subTest(name=name, data=data):
                    shutil.rmtree(self.work / hf.KEPT, ignore_errors=True)
                    path.write_bytes(raw)
                    if hs.check(self.work):
                        self.assertIn(b'"format": 1', data)         # the archives never had it; their reader refuses it
                        continue
                    hs.prepare(self.work)
                    if data in (b"{", b"\xff\xfe"):                 # it can't be parsed and there is no copy to go back to
                        self.assertFalse(path.exists())
                        [copy] = kept.iterdir()
                        self.assertEqual(copy.read_bytes(), raw)
                    else:
                        self.assertEqual(path.read_bytes(), raw)
                    # The same contents as a kept copy beside a good file.
                    good = {store.key: store.format, "guid": "me", group: [{"id": 1}] if group == "value" else {"b": {}}}
                    hs.dump(path, good)
                    saved(self.work, name, raw)
                    hs.prepare(self.work)
                    self.assertIn(raw, [p.read_bytes() for p in kept.rglob("*") if p.is_file()])
                    self.assertLessEqual(hf.entries(good, store), hf.entries(hf.load(path), store))
            path.unlink()

    def test_an_old_boss_scan_keeps_its_measurements(self):
        """Format 1 held one table for all logs, so it can't be scanned again once the logs are gone."""
        path = self.work / "boss-spell-scan.json"
        old = {"version": 1, "logs": ["gone"], "npcs": {"5": {"name": "B", "spells": {}}}}
        path.write_text(json.dumps(old), encoding="utf-8")
        hs.prepare(self.work)
        self.assertEqual(boss_spell_logs.merged(json.loads(path.read_text(encoding="utf-8"))), old)

    def test_a_kept_copy_that_can_not_be_joined_stays_and_the_file_goes_on(self):
        path = self.work / "save-copy" / "snapshot-archive.json.xz"
        hs.dump(path, dict(format=2, value=[{"id": 2}]))
        copy = saved(self.work, hf.SNAPSHOTS, dict(format=2, value=[{"id": "1"}]))
        self.assertIn("was not joined", hs.prepare(self.work)[0])
        self.assertEqual([s["id"] for s in hf.load(path)["value"]], [2])
        self.assertTrue(copy.exists())

    def test_a_file_that_can_not_be_parsed_is_replaced_from_the_kept_copies(self):
        """Also when the PC goes off before any of the replacements and starts again."""
        name = "save-copy/snapshot-archive.json.xz"
        real = hf.replace
        for stop in range(12):
            with self.subTest(stop=stop):
                self.setUp()
                path, kept = self.work / name, hf.folder(self.work, name)
                saved(self.work, name, dict(format=2, value=[{"id": 1}, {"id": 2}]), hs.JOINED)
                saved(self.work, name, dict(format=2, value=[{"id": 2}, {"id": 3}]), stamp="2")
                saved(self.work, name, b"damaged too", stamp="3")
                path.parent.mkdir()
                path.write_bytes(lzma.compress(b'{"format": 2, "value": []}')[:20])
                moves = [real] * stop + [KeyboardInterrupt] + [real] * 20

                def replace(src, dst):
                    move = moves.pop(0)
                    if move is KeyboardInterrupt:
                        raise move
                    move(src, dst)
                with mock.patch.object(hf, "replace", replace):
                    try:
                        hs.prepare(self.work)
                    except KeyboardInterrupt:
                        pass
                hs.prepare(self.work)
                self.assertEqual([s["id"] for s in hf.load(path)["value"]], [1, 2, 3])
                self.assertNotIn("went back", " ".join(hs.prepare(self.work)))
                self.assertEqual(len([p for p in kept.rglob("*") if p.is_file() and "damaged" in p.name]), 1)
        self.assertIn(KeyboardInterrupt, moves, "every replacement was interrupted once")

    def test_a_copy_of_another_character_does_not_displace_this_ones_sessions(self):
        kept = hf.folder(self.work, NAME)
        for at, stamp, guid in ((hs.JOINED, "1", "me"), ("", "2", "other")):
            saved(self.work, NAME, dict(version=3, guid=guid, sessions={guid: {}}), at, stamp)
        self.path.write_text("{", encoding="utf-8")
        hs.prepare(self.work)
        # The reader finds the other character's file and starts one for this character.
        mine = dict(version=3, guid="me", sessions={"new": {}})
        hf.write_json(self.path, mine, json.dumps(mine))
        hs.prepare(self.work)
        self.assertEqual(self.sessions(), ["me", "new"])
        self.assertIn({"other": {}}, [hf.load(p)["sessions"] for p in kept.rglob("*") if p.is_file() and "format-3" in p.name])

    def test_snapshots_from_before_the_format_number_stay_in_use(self):
        path = self.work / "save-copy" / "snapshot-archive.json.xz"
        hs.dump(path, [{"id": 1, "complete": True}])
        hs.prepare(self.work)
        sv = str(path.with_name("ForeverProtLogger.lua"))
        snapshot_archive.update(sv, {})
        self.assertEqual([s["id"] for s in fpl_sv.with_archive({}, sv)["snapshots"]], [1])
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
        hs.dump(path, dict(format=2, value=[{"id": 1}, {"id": 2}]))
        hf.guard(path, dict(format=2, value=[{"id": 2}]))
        hs.dump(path, dict(format=2, value=[{"id": 2}, {"id": 3}]))
        hs.prepare(self.work)
        self.assertEqual([s["id"] for s in hf.load(path)["value"]], [1, 2, 3])


MOB = dict(id=5, unit=0, name="Rat", life=9.5, armor=None, hits=2, damage=80, peak=40, spells={"Bite": 2}, resisted={},
           schools={"32": {"damage": 80, "resisted": 0}}, heals=[[1.5, 20, None]], health_events=[[1.0, True, 50, 0]], corrections=[[0, 3]],
           hp=900, sides=[False, None], swing_bases=[40.5, None], offhand=False, rolls=2, misses=1, first=0.5, focus=None, switches=[],
           level=50, swing_times=[1.0, 3.0], raw=40.5, other=[[2.0, 5]], magic=[], contacts=[1.0])
ROW = dict(supplemental={}, arcs={"front": {"hit": 1}}, lf=dict(n=0, damage=0, shield=0), other_hits=[[2.0, 5]],
           start="2026-12-14T23:58:34", index=1, zone="Maraudon", profile="Solo", seconds=10.0, boss_exclusion=None, level=50,
           swings=2, raw=40.5, t0=1.0, t1=11.0, duration_s=10.0, damage=80, threat=300.0, cap=1000, mana=900, end=700, enemies=[MOB],
           ogre_open=[3, 1.5])
TRIAL = dict(n=20, hits=5, effect="Seal of Wisdom", trigger="Melee", rank=2, weapon=1)
GAP = dict(log="a", zone="Maraudon", instance=True, end=1.0, start=9.0, pull_before=5.0, healer=None, you=[], healer_readings=[],
           gains={}, gain_times=[], healer_gains=[], casts=[], last_spend=None, healer_costs=[], hostile=0)
READING = dict(t=2.0, mana=500, mana_max=1000, hp=900, hp_max=900, x=1.5, y=2.5, cost=0)
UNIT = "Creature-0-1-349-1-5-0001"
# For each file an entry with every field that its readers use, and the same entry with one wrong value each.
ENTRIES = {
    NAME: (dict(fingerprint=[1], rows=[ROW]),
           [None, {}, dict(fingerprint=[1], rows=[{**ROW, "seconds": "10"}]), dict(fingerprint=[1], rows=[{**ROW, "threat": "3"}]),
            dict(fingerprint=[1], rows=[{**ROW, "start": 10.0}]), dict(fingerprint=[1], rows=[{**ROW, "enemies": [{**MOB, "life": "9"}]}]), dict(fingerprint=None, rows=[ROW])]),
    "wisdom.json": (dict(fingerprint=[1], rows=[TRIAL]),
                    [None, [], dict(fingerprint=[1], rows=[{**TRIAL, "hits": 21}]), dict(fingerprint=[1], rows=[{**TRIAL, "n": "20"}])]),
    "defense.json": (dict(fingerprint=[1], counts={"block": 3, "block_n": 9}),
                     [None, dict(fingerprint=[1]), dict(fingerprint=[1], counts={"block": "3", "block_n": "9"})]),
    "enemy-scan.json": (dict(fingerprint=[1], scan=dict(levels=[[0.5, 50]], swings=[], spells=[[2.0, UNIT, 9, "Bite", 1, 40]], gaps={},
                                                        units={UNIT: ["Rat", 1.0, 9.0, None, 50, 900]})),
                        [None, dict(fingerprint=[1], scan=dict(levels=[])),
                         dict(fingerprint=[1], scan=dict(levels=[], swings=[], spells=[], gaps={}, units={UNIT: ["Rat", "1", 9.0, None, 50, 9]}))]),
    "boss-spell-scan.json": (dict(size=9, npcs={"5": dict(name="B", units=1, life=9.0, spells={"7": dict(n=2, miss={"DODGE": 1})})}),
                             [None, dict(size=9), dict(size="9", npcs={}),
                              dict(size=9, npcs={"5": dict(name="B", units=1, life="9", spells={})})]),
    "recovery-history.json": (dict(fingerprint=[1], gaps=[{**GAP, "you": [READING, {**READING, "t": 9.5}]}]),
                              [None, dict(fingerprint=[1]), dict(fingerprint=[1], gaps=[{**GAP, "end": "1"}]),
                               dict(fingerprint=[1], gaps=[{**GAP, "you": [READING, {**READING, "t": 9.5, "y": None}]}])]),
    "save-copy/recovery-archive.json.xz": (dict(start=1.0, stop=9.0, guid="me", recovery=dict(ended=12.0)),
                                           [None, dict(start="x", stop=9.0, recovery={}), dict(start=1.0, stop=9.0, recovery=[])]),
    hf.SNAPSHOTS: (dict(id=1, time=5, complete=True, header=dict(guid="me", level=50), stats=dict(GetManaRegen=[5.0, 1.0]),
                        spellbook=dict(spells=[dict(spell_id=3, rank="Rank 1")]), talents=dict(nodes=[dict(node_id=1, name="A")])),
                   [None, dict(id="1"), dict(id=None), dict(id=1, header="me"), dict(id=1, talents=[5]),
                    dict(id=1, time="5", header=dict(guid="me"), stats=dict(GetManaRegen=[5.0, 1.0]))]),
    "save-copy/text-archive.json.xz": (dict(text="Sword", first=1, last=2), [None, "Sword", 5]),
}


def holding(name, *held):
    """The data of the file with these entries, each under its own key."""
    store = hf.STORES[name]
    items = {f"2026-12-0{i}": entry for i, entry in enumerate(held, 1)}
    if name == hf.SNAPSHOTS:
        value = [{**entry, "id": i} if isinstance(entry, dict) and entry.get("id") == 1 else entry for i, entry in enumerate(held, 1)]
    else:
        value = {"item": items} if store.groups[0] == "value" else items
    return {store.key: store.format, "guid": "me", "clock": recovery._clock(), store.groups[0]: value}


class Entries(Case):
    """What a kept copy may add to the file in use, asked of the files' own readers."""
    any_entry = False

    def held(self, name):
        data = hf.load(self.work / name)
        value = data[hf.STORES[name].groups[0]]
        return value if name == hf.SNAPSHOTS else list((value["item"] if hf.STORES[name].groups[0] == "value" else value).values())

    def test_only_what_the_readers_can_use_is_taken_from_a_copy(self):
        """For every file, every kind of wrong entry, and a file in use that is empty, filled or damaged."""
        for name, (good, wrong) in ENTRIES.items():
            for bad in wrong:
                for active in ("empty", "filled", "damaged"):
                    with self.subTest(name=name, bad=bad, active=active):
                        self.setUp()
                        path = self.work / name
                        copy = saved(self.work, name, holding(name, good, bad, good))
                        raw = copy.read_bytes()
                        hs.dump(path, holding(name, *[good] * 4) if active == "filled" else holding(name))
                        if active == "filled":
                            data = hf.load(path)
                            group = data[hf.STORES[name].groups[0]]
                            if isinstance(group, list):
                                del group[:3]
                            else:
                                group = group.get("item", group)
                                for key in list(group)[:3]:
                                    del group[key]
                            hs.dump(path, data)
                        if active == "damaged":
                            path.write_bytes(b"{")
                        hs.prepare(self.work)
                        self.assertEqual(len(self.held(name)), 3 if active == "filled" else 2)
                        self.assertNotIn(bad, self.held(name))
                        self.assertTrue(history_readers.fit(name, hf.load(path)))
                        # What was left out is still in the copy, and the next start changes nothing.
                        self.assertIn(raw, [p.read_bytes() for p in hf.folder(self.work, name).rglob("*") if p.is_file()])
                        before = path.read_bytes()
                        self.assertEqual(hs.prepare(self.work), [])
                        self.assertEqual(path.read_bytes(), before)

    def test_everything_that_the_writers_write_is_taken_back(self):
        """Files that the modules wrote from recorded logs, once into an empty file and once in place of a damaged one."""
        folder = self.work.parent / "logs"
        folder.mkdir()
        log, sv = replay_fixture.unpack(folder)
        guid = replay_fixture.CHARACTER["guid"]
        cfg = fpl_common.load_constants()
        cfg.update(character={**cfg["character"], **replay_fixture.CHARACTER},
                   paths={**cfg["paths"], "combat_logs_dir": str(folder), "combat_log_archive": ""})
        copy_of_save = self.work / "save-copy" / "ForeverProtLogger.lua"
        copy_of_save.parent.mkdir()
        shutil.copyfile(sv, copy_of_save)
        db = snapshot_archive.load(str(copy_of_save))
        history_store.refresh(cfg, db, sv, self.work)
        wisdom_observations.refresh(cfg, fpl_sv.snapshots(db), self.work)
        defense_observations.refresh(cfg, self.work)
        enemy_observations.scanned([log], guid, self.work / "enemy-scan.json")
        boss_spell_logs.scan([log], guid, self.work / "boss-spell-scan.json")
        recovery.scan_logs([log], guid, self.work)
        written = {name: hf.load(self.work / name) for name in hf.STORES if (self.work / name).is_file()}
        self.assertLessEqual(set(hf.STORES) - set(written), {"save-copy/recovery-archive.json.xz", "save-copy/text-archive.json.xz"})
        self.assertTrue(next(iter(written[NAME]["sessions"].values()))["rows"])
        for name in ("dungeon-history.json", "boss-spell-scan.json"):         # weeks of play
            weeks = hf.load(Path(__file__).parent / "fixtures" / "benchmark" / f"{name}.xz")
            group = hf.STORES[name].groups[0]
            written[f"weeks {name}"] = {**weeks, group: dict(list(weeks[group].items())[::4])}
        for title, data in written.items():
            name, store = title.removeprefix("weeks "), hf.STORES[title.removeprefix("weeks ")]
            for entry in (e for group in store.groups if isinstance(data.get(group), dict) for e in data[group].values()):
                if title != name:
                    entry.setdefault("fingerprint", [])         # the fixture leaves out what names the PC's files
                    entry.setdefault("size", 0)
            for active in ("empty", "damaged"):
                with self.subTest(title, active=active):
                    shutil.rmtree(self.work / hf.KEPT, ignore_errors=True)
                    saved(self.work, name, data)
                    if active == "damaged":
                        (self.work / name).write_bytes(b"{")
                    else:
                        hs.dump(self.work / name, {**data, **{group: type(data[group])() for group in store.groups if group in data}})
                    self.assertNotIn("can't be used", " ".join(hs.prepare(self.work)))
                    self.assertTrue(hf.load(self.work / name) == data)      # a diff of files this size takes minutes

    def test_every_field_of_a_pull_has_the_type_that_is_written(self):
        """Many scripts read these rows. Each value, at any depth, is replaced by one of each other kind or removed."""
        def places(value, path=()):
            yield path
            for key in (value if isinstance(value, dict) else range(len(value)) if isinstance(value, list) else ()):
                yield from places(value[key], (*path, key))
        good = dict(fingerprint=[1], rows=[ROW])
        self.assertTrue(history_store.valid(good))
        older = json.loads(json.dumps(good))
        del older["rows"][0]["enemies"][0]["contacts"], older["rows"][0]["ogre_open"]
        self.assertTrue(history_store.valid(older))
        accepted = []
        for path in places(ROW):
            for new in (None, "x", 1, True, [], {}, ["x"], {"x": "x"}, "gone"):
                entry = json.loads(json.dumps(good))
                holder = entry["rows"]
                for key in (0, *path)[:-1]:
                    holder = holder[key]
                last = (0, *path)[-1]
                old = holder[last]
                if new == "gone":
                    if isinstance(holder, list):
                        continue
                    del holder[last]
                else:
                    holder[last] = new
                if history_store.valid(entry) and new != "gone" and type(new) is not type(old):
                    accepted.append((path, old, new))
        # Left are a number for another number and the values that may be missing.
        self.assertEqual([a for a in accepted if {type(a[1]), type(a[2])} != {int, float}
                          and not (a[1] is None or a[2] is None)], [])
        optional = {str(path[-1]) for path, _, new in accepted if new is None}
        self.assertLessEqual({"level", "threat", "end", "mana", "life"}, optional)
        self.assertFalse(optional & {"start", "zone", "id", "t0", "seconds", "enemies", "damage"})

    def test_an_entry_that_only_fails_beside_others_is_left_out(self):
        """A text where the other entries hold a number passes alone in some readers."""
        name = "defense.json"
        good, _ = ENTRIES[name]
        with mock.patch.object(history_readers, "usable", lambda *_: True):
            copy = saved(self.work, name, holding(name, good, dict(fingerprint=[1], counts={"block": "3", "block_n": 9}), good))
            hs.dump(self.work / name, holding(name))
            self.assertIn("1 entries of the kept copy", " ".join(hs.prepare(self.work)))
        self.assertEqual(self.held(name), [good, good])
        self.assertTrue((copy.parent / hs.JOINED / copy.name).exists())

    def test_a_file_its_readers_can_not_use_takes_nothing(self):
        name = "defense.json"
        good, wrong = ENTRIES[name]
        hs.dump(self.work / name, holding(name, wrong[-1]))
        before = (self.work / name).read_bytes()
        copy = saved(self.work, name, {**holding(name), "sessions": {"other": good}})
        self.assertIn("was not joined", hs.prepare(self.work)[0])
        self.assertEqual((self.work / name).read_bytes(), before)
        self.assertTrue(copy.exists())

    def test_a_copy_with_changed_contents_is_not_read(self):
        name = "defense.json"
        good, _ = ENTRIES[name]
        copy = saved(self.work, name, holding(name, good))
        hs.dump(copy, holding(name, good, good))                    # still valid, but not what was saved
        for active in (json.dumps(holding(name)), "{"):
            (self.work / name).write_text(active, encoding="utf-8")
            hs.prepare(self.work)
            self.assertFalse((self.work / name).exists() and self.held(name))
            self.assertTrue(copy.exists())

    def test_saves_and_refreshes_go_on_after_a_malformed_copy(self):
        """The review's case: an empty archive, a kept snapshot whose id is a text, then a save of the game."""
        path = self.work / hf.SNAPSHOTS
        hs.dump(path, holding(hf.SNAPSHOTS))
        good, _ = ENTRIES[hf.SNAPSHOTS]
        copy = saved(self.work, hf.SNAPSHOTS, dict(format=2, value=[{"id": "3"}, good]))
        sv = str(path.with_name("ForeverProtLogger.lua"))
        for snap in (4, 5, 6):
            hs.prepare(self.work)
            db = dict(snapshots=[{**good, "id": snap}])
            snapshot_archive.update(sv, db)
            self.assertEqual([s["id"] for s in fpl_sv.snapshots(fpl_sv.with_archive(db, sv))], [1, *range(4, snap + 1)])
        self.assertIn({"id": "3"}, hf.load(copy.parent / hs.JOINED / copy.name)["value"])


if __name__ == "__main__":
    unittest.main()
