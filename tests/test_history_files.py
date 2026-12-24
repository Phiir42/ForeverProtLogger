"""No recorded session is lost: the rules for replacing a history file (pipeline/history_files.py), the scripts that read
these files, and the recovery of kept entries, which only a person starts (pipeline/history_recover.py)."""
import ast
import contextlib
import hashlib
import io
import json
import lzma
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
import replay_fixture
from pipeline import defense_observations, enemy_observations, fpl_sv, history_files as hf, history_readers, history_recover
from pipeline import boss_spell_logs, fpl_common, history_store, locations, recovery, recovery_archive, snapshot_archive
from pipeline import checkout_lock, child_process, enemy_lifetimes, rotation_cumulative, wisdom_observations

NAME = "dungeon-history.json"
SNAPSHOTS = "save-copy/snapshot-archive.json.xz"
TEXTS = "save-copy/text-archive.json.xz"
# Every history file that a version of the code has written, with its format. A new format gets a new file name and a new
# line here, and the old line stays: an earlier version that the PC returns to then finds its own file as it left it.
WRITTEN = {"dungeon-history.json": 3, "wisdom.json": 1, "defense.json": 7, "enemy-scan.json": 4, "boss-spell-scan.json": 2,
           "recovery-history.json": 5, "save-copy/recovery-archive.json.xz": 1, SNAPSHOTS: 2, TEXTS: 2}


def dump(path, data):
    text = json.dumps(data).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(lzma.compress(text) if path.suffix == ".xz" else text)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name) / "inputs" / "auto"
        self.work.mkdir(parents=True)
        self.path = self.work / NAME

    def write(self, version, sessions, guid="me"):
        dump(self.path, dict(version=version, guid=guid, sessions={k: {"rows": [k]} for k in sessions}))

    def replace(self, sessions, guid="me"):
        data = dict(version=3, guid=guid, sessions={k: {"rows": [k, "new"]} for k in sessions})
        hf.write_json(self.path, data, json.dumps(data))

    def sessions(self):
        return sorted(json.loads(self.path.read_text(encoding="utf-8"))["sessions"])

    def kept(self):
        """The contents of the kept copies, by the kind of copy and the file's name."""
        return {p.name.split(".", 1)[1]: p.read_bytes() for p in (self.work / hf.KEPT).rglob("*") if p.is_file()}


class Replacing(Case):
    def test_notice_survives_a_failed_status_write(self):
        from pipeline import fpl_refresh as refresh

        self.path.write_bytes(b"{")
        self.replace(["a"])
        with mock.patch.object(refresh, "WORK", self.work):
            with mock.patch.object(refresh, "write_atomic", side_effect=PermissionError("busy")):
                refresh.write_status(["first"])
            refresh.write_status(["next"])
        self.assertIn("was damaged", (self.work / "last-refresh.md").read_text())

    def test_both_active_and_idle_refreshes_name_the_copy(self):
        from pipeline import fpl_refresh as refresh

        with (mock.patch.object(refresh, "WORK", self.work), mock.patch.object(refresh.fpl_logs, "find_logs", return_value=[]),
              mock.patch.object(wisdom_observations, "refresh")):
            for idle in (False, True):
                (self.work / NAME).write_bytes(b"{")
                hf.guard(self.work / NAME, {})
                if idle:
                    refresh.check_wisdom({}, [], None)
                else:
                    refresh.write_status(["done"])
                report = (self.work / "last-refresh.md").read_text(encoding="utf-8")
                self.assertEqual(report.count("was damaged"), 1)
                self.assertIn("done", report)

    def test_a_file_of_a_newer_version_is_never_replaced(self):
        self.write(4, ["a"])
        before = self.path.read_bytes()
        with self.assertRaisesRegex(hf.HistoryError, "newer version"):
            self.replace(["a"])
        self.assertEqual((self.path.read_bytes(), self.kept()), (before, {}))

    def test_other_character_with_the_same_session_key_does_not_erase_history(self):
        self.write(3, ["a"])
        before = self.path.read_bytes()
        self.replace(["a"], guid="other")
        self.assertIn(before, self.kept().values())

    def test_a_growing_file_needs_no_copy(self):
        self.write(3, ["a"])
        self.replace(["a", "b"])
        self.assertEqual((self.sessions(), self.kept(), hf.notices(self.work)), (["a", "b"], {}, []))

    def test_no_other_writer_comes_between_the_check_and_the_replacement(self):
        def guard(path, _data, check=hf.guard):
            check(path, _data)
            with self.assertRaises(BlockingIOError), child_process.only_one(path.parent / hf.WRITER):
                pass
        self.write(3, ["a"])
        with mock.patch.object(hf, "guard", guard):
            self.replace(["a", "b"])
        self.assertEqual(self.sessions(), ["a", "b"])

    def test_a_file_that_would_lose_entries_is_kept_once(self):
        self.write(3, ["gone", "a"])
        before = self.path.read_bytes()
        for _ in range(2):
            self.replace(["a"])
            self.assertEqual(self.kept(), {"format-3.dungeon-history.json": before})
            self.assertIn("1 recorded entries are not in the new file", "".join(hf.notices(self.work)))
            self.path.write_bytes(before)
        self.replace(["mine"], guid="other")                    # another character's file
        self.assertEqual(self.kept(), {"format-3.dungeon-history.json": before})

    def test_a_file_of_an_older_format_is_kept(self):
        """Its entries can look complete and still have held more. Format 1 of the boss scan had one table for all logs, so
        its measurements can't be scanned again once the logs are gone."""
        self.write(2, ["a"])
        path = self.work / "boss-spell-scan.json"
        old = {"version": 1, "logs": ["gone"], "npcs": {"5": {"name": "B", "spells": {}}}}
        dump(path, old)
        before = {"format-2.dungeon-history.json": self.path.read_bytes(), "format-1.boss-spell-scan.json": path.read_bytes()}
        self.replace(["a"])
        log = self.work / "WoWCombatLog-120126_100000.txt"
        log.write_text("", encoding="utf-8")
        boss_spell_logs.scan([str(log)], "me", path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 2)
        self.assertEqual(self.kept(), before)

    def test_a_damaged_file_is_kept_and_one_that_can_not_be_read_stays(self):
        self.path.write_text('{"version": 3, "sess', encoding="utf-8")
        self.replace(["a"])
        self.assertEqual(self.kept(), {"damaged.dungeon-history.json": b'{"version": 3, "sess'})
        self.assertIn("was damaged", "".join(hf.notices(self.work)))
        self.path.unlink()
        self.path.mkdir()                                       # refused like a file that another program holds
        with self.assertRaises(OSError):
            self.replace(["b"])
        self.assertTrue(self.path.is_dir())

    def test_an_interruption_at_any_step_leaves_the_old_entries_somewhere(self):
        real, reached = hf.replace, 0
        for stop in range(1, 5):
            self.setUp()
            (self.work / hf.NOTICES).mkdir()
            self.write(3, ["gone", "a"])
            before, count = self.path.read_bytes(), 0

            def failing(src, dst):
                nonlocal count, reached
                count += 1
                if count == stop:
                    reached = stop
                    raise KeyboardInterrupt
                real(src, dst)
            with self.subTest(stop=stop), mock.patch.object(hf, "replace", failing), mock.patch.object(hf, "write_atomic",
                                                                          lambda p, text: failing(self.part(text), p)):
                try:
                    self.replace(["a"])
                except KeyboardInterrupt:
                    pass
                self.assertIn(before, [self.path.read_bytes(), *self.kept().values()])
                self.assertIn(self.sessions(), (["a"], ["a", "gone"]))
                if self.sessions() == ["a"]:
                    self.assertIn(NAME, "".join(hf.notices(self.work)))
        self.assertEqual(reached, 3, "copy, notice, then history")

    def part(self, text):
        part = self.work / "new.part"
        part.write_text(text, encoding="utf-8")
        return part

    def test_a_new_format_gets_a_new_name(self):
        self.assertEqual({name: store.format for name, store in hf.STORES.items()},
                         {name: number for name, number in WRITTEN.items() if name in hf.STORES},
                         "give the new format a new file name (history_files.py) and add it to WRITTEN")

    def test_formats_match_the_modules(self):
        self.assertEqual(
            {name: store.format for name, store in hf.STORES.items() if name != NAME},
            {"wisdom.json": wisdom_observations.VERSION, "defense.json": defense_observations.CACHE_VERSION,
             "enemy-scan.json": enemy_observations.SCAN_VERSION, "boss-spell-scan.json": boss_spell_logs.VERSION,
             "recovery-history.json": recovery.SCAN_VERSION,
             "save-copy/recovery-archive.json.xz": recovery_archive.FORMAT,
             SNAPSHOTS: fpl_sv.ARCHIVE_FORMAT, TEXTS: fpl_sv.ARCHIVE_FORMAT})


class Scripts(Case):
    """The scripts that go on from a history file."""

    def scripts(self):
        """{file: a call that reads the file and writes it again}, with one recorded log and its save."""
        folder = self.work.parent / "logs"
        folder.mkdir()
        log, sv = replay_fixture.unpack(folder)
        me = replay_fixture.CHARACTER["guid"]
        cfg = fpl_common.load_constants()
        cfg.update(character={**cfg["character"], **replay_fixture.CHARACTER},
                   paths={**cfg["paths"], "combat_logs_dir": str(folder), "combat_log_archive": ""})
        saved = self.work / "save-copy" / "ForeverProtLogger.lua"
        saved.parent.mkdir()
        shutil.copyfile(sv, saved)
        db = snapshot_archive.load(str(saved))
        shutil.rmtree(saved.parent)
        saved.parent.mkdir()
        snaps = fpl_sv.snapshots(db)
        texts = {**db, "texts": {"item": {"item:1#a": TEXT}}}
        pulls = {**db, "pulls": [dict(start=1.0, stop=9.0, recovery=dict(ended=12.0))]}
        return {
            NAME: lambda: history_store.refresh(cfg, db, sv, self.work),
            "wisdom.json": lambda: wisdom_observations.refresh(cfg, snaps, self.work),
            "defense.json": lambda: defense_observations.refresh(cfg, self.work),
            "enemy-scan.json": lambda: enemy_observations.scanned([log], me, self.work / "enemy-scan.json"),
            "boss-spell-scan.json": lambda: boss_spell_logs.scan([log], me, self.work / "boss-spell-scan.json"),
            "recovery-history.json": lambda: recovery.scan_logs([log], me, self.work),
            "save-copy/recovery-archive.json.xz": lambda: recovery_archive.update(saved, pulls),
            SNAPSHOTS: lambda: snapshot_archive.update(str(saved), db),
            TEXTS: lambda: snapshot_archive.update(str(saved), texts)}

    def test_each_script_keeps_what_it_can_not_use_and_stops_at_what_it_can_not_read(self):
        """A file can be missing, damaged, unreadable now or from a newer version. A missing one begins, a damaged one is kept
        and begins again, and the other two stay as they are and stop the script."""
        scripts = self.scripts()
        self.assertEqual(scripts.keys(), hf.STORES.keys())
        for name, run in scripts.items():
            path, store = self.work / name, hf.STORES[name]
            with self.subTest(name, file="missing"):
                run()
                self.assertTrue(hf.items(hf.load(path), store))
                self.assertEqual(self.kept(), {})
            newer = {store.key: 99, "guid": "me", **{group: {"gone": {}} for group in store.groups}}
            with self.subTest(name, file="newer"):
                dump(path, newer)
                before = path.read_bytes()
                with self.assertRaises(OSError):
                    run()
                self.assertEqual((path.read_bytes(), self.kept()), (before, {}))
            with self.subTest(name, file="unreadable"):
                path.unlink()
                path.mkdir()
                with self.assertRaises(OSError):
                    run()
                self.assertTrue(path.is_dir())
                path.rmdir()
            with self.subTest(name, file="damaged"):
                path.write_bytes(b"{")
                if name in (SNAPSHOTS, TEXTS):          # a person mends it
                    with self.assertRaises((ValueError, lzma.LZMAError)):
                        run()
                    self.assertEqual(path.read_bytes(), b"{")
                else:
                    run()
                    self.assertTrue(hf.items(hf.load(path), store))
                    self.assertEqual(self.kept(), {f"damaged.{path.name}": b"{"})
            shutil.rmtree(self.work / hf.KEPT, ignore_errors=True)
            path.unlink()

    def test_an_old_wisdom_file_with_impossible_counts_is_kept_and_begun_again(self):
        """Files from before `prior_matched` have their counts checked as they are read. A count that can't be right must not
        stop the rotation build, which reads the file too."""
        path = self.work / "wisdom.json"
        dump(path, dict(version=1, guid="me", checks=[{}], sessions={"gone": dict(fingerprint=[1], rows=[{**TRIAL, "hits": 21}])}))
        before = path.read_bytes()
        self.assertEqual(wisdom_observations.load("me", self.work), {})
        with mock.patch.object(wisdom_observations.fpl_logs, "find_logs", return_value=[]):
            wisdom_observations.refresh(dict(character=dict(guid="me")), [], self.work)
        self.assertEqual((hf.load(path)["sessions"], self.kept()), ({}, {"format-1.wisdom.json": before}))

    def test_snapshots_from_before_the_format_number_stay_in_use(self):
        path = self.work / SNAPSHOTS
        dump(path, [{"id": 1, "complete": True}])
        before = path.read_bytes()
        sv = str(path.with_name("ForeverProtLogger.lua"))
        snapshot_archive.update(sv, {})
        self.assertEqual([s["id"] for s in fpl_sv.with_archive({}, sv)["snapshots"]], [1])
        self.assertEqual(hf.load(path)["format"], 2)
        self.assertIn(before, self.kept().values())


MOB = dict(id=5, unit=0, name="Rat", life=9.5, armor=None, hits=2, damage=80, peak=40, spells={"Bite": 2}, resisted={},
           schools={"32": {"damage": 80, "resisted": 0}}, heals=[[1.5, 20, None]], health_events=[[1.0, True, 50, 0]], corrections=[[0, 3]],
           hp=900, sides=[False, None], swing_bases=[40.5, None], offhand=False, rolls=2, misses=1, first=0.5, focus=None, switches=[],
           level=50, swing_times=[1.0, 3.0], raw=40.5, other=[[2.0, 5]], magic=[], contacts=[1.0], died=10.0)
ROW = dict(supplemental={}, arcs={"front": {"hit": 1}}, lf=dict(n=0, damage=0, shield=0), other_hits=[[2.0, 5]],
           start="2026-12-14T23:58:34", index=1, zone="Maraudon", profile="Solo", seconds=10.0, boss_exclusion=None, level=50,
           swings=2, raw=40.5, t0=1.0, t1=11.0, duration_s=10.0, damage=80, threat=300.0, cap=1000, mana=900, end=700, enemies=[MOB],
           ogre_open=[3, 1.5], died=True,
           lost=dict(max_hp=5000, start_hp=4900, hits=[[2.0, 80, 0]], heals=[[1.5, 700, 20, 0]],
                     self_heals=[[5.0, "Lay on Hands", 5000, 9]], casts=[[2.5, "Holy Shield"]],
                     before=[[-90.0, "Holy Shield"]], auras=[[3.0, "Sonic Burst", "applied"]], party_hits=[[0, 300]],
                     deaths=[[8.0, None]]))
# What later scans of the same format added to a pull and to its enemies.
LATER = {"supplemental", "arcs", "lf", "other_hits", "ogre_open", "heals", "corrections", "sides", "swing_bases", "switches",
         "offhand", "rolls", "misses", "magic", "contacts", "died", "lost"}
TRIAL = dict(n=20, hits=5, effect="Seal of Wisdom", trigger="Melee", rank=2, weapon=1)
GAP = dict(log="a", zone="Maraudon", instance=True, end=1.0, start=9.0, pull_before=5.0, healer=None, you=[], healer_readings=[],
           gains={}, gain_times=[], healer_gains=[], casts=[], last_spend=None, healer_costs=[], hostile=0)
READING = dict(t=2.0, mana=500, mana_max=1000, hp=900, hp_max=900, x=1.5, y=2.5, cost=0)
UNIT = "Creature-0-1-349-1-5-0001"
TEXT = dict(item_string="item:1", name="Sword", lines=[dict(l="Sword", c="ffffff"), dict(l="Damage", r="Speed")], first=1, last=2,
            first_time=5, last_time=6)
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
    SNAPSHOTS: (dict(id=1, time=5, complete=True, header=dict(guid="me", level=50), stats=dict(GetManaRegen=[5.0, 1.0]),
                        spellbook=dict(spells=[dict(spell_id=3, rank="Rank 1")]), talents=dict(nodes=[dict(node_id=1, name="A")])),
                   [None, dict(id="1"), dict(id=None), dict(id=1, header="me"), dict(id=1, talents=[5]),
                    dict(id=1, time="5", header=dict(guid="me"), stats=dict(GetManaRegen=[5.0, 1.0]))]),
    TEXTS: (TEXT, [None, "Sword", 5, {**TEXT, "item_string": []}, {**TEXT, "first": "1"}, {**TEXT, "lines": "Sword"},
                   {**TEXT, "lines": [{**TEXT["lines"][0], "l": 5}]}, {k: v for k, v in TEXT.items() if k != "last"}]),
}


def holding(name, *held):
    """The data of the file with these entries, each under its own key."""
    store = hf.STORES[name]
    items = {f"2026-12-0{i}": entry for i, entry in enumerate(held, 1)}
    if name == SNAPSHOTS:
        value = [{**entry, "id": i} if isinstance(entry, dict) and entry.get("id") == 1 else entry for i, entry in enumerate(held, 1)]
    else:
        value = {"item": items} if name == TEXTS else items
    return {store.key: store.format, "guid": "me", "clock": recovery._clock(), store.groups[0]: value}


class Recovering(Case):
    """history_recover.py as a person starts it. The installation's folders are the test's own."""

    def setUp(self):
        super().setUp()
        code = self.work.parents[1] / "code"
        code.mkdir()
        patch = mock.patch.multiple(locations, CODE=code, INPUTS=self.work.parent, WORK=self.work)
        patch.start()
        self.addCleanup(patch.stop)

    def run_script(self, *args):
        out = io.StringIO()
        with mock.patch("sys.argv", ["history_recover.py", *args]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return history_recover.main(), out.getvalue()

    def save_copy(self, name, data, stamp="1"):
        """A kept copy with the name that history_files.keep() gives these contents (bytes, or data to write)."""
        folder = hf.folder(self.work, name)
        path = folder / f"new{Path(name).suffix}"
        if isinstance(data, bytes):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        else:
            dump(path, data)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        return path.replace(folder / f"{stamp}-{digest}.format-{hf.STORES[name].format}.{Path(name).name}")

    def held(self, name):
        return [entry for _, entry in hf.items(hf.load(self.work / name), hf.STORES[name]).values()]

    def everything(self):
        """Every file of the installation but the locks, with its contents."""
        return {p: p.read_bytes() for p in self.work.rglob("*") if p.is_file() and p.suffix != ".lock"}

    def refused(self, copy, why):
        before = self.everything()
        code, said = self.run_script("--add", copy.name)
        self.assertEqual((code, self.everything()), (1, before), said)
        self.assertIn("Nothing was changed", said)
        self.assertRegex(said, why)

    def test_the_entries_of_a_copy_come_back_beside_the_files_own(self):
        name, (good, _) = "defense.json", ENTRIES["defense.json"]
        newer = dict(good, counts={"block": 5, "block_n": 9})
        dump(self.work / name, {**holding(name), "sessions": {"both": newer, "mine": good}})
        copy = self.save_copy(name, {**holding(name), "sessions": {"both": good, "gone": good}})
        before = self.everything()
        code, said = self.run_script()
        self.assertEqual((code, self.everything()), (0, before))
        self.assertIn(f"{copy.name}: 1 entries to add, 1 that the file holds with other contents", said)
        code, said = self.run_script("--add", copy.name)
        self.assertEqual(code, 0)
        self.assertIn("added 1 entries", said)
        self.assertTrue((self.work / hf.RECOVERED).read_bytes())
        self.assertEqual(hf.load(self.work / name)["sessions"], {"both": newer, "mine": good, "gone": good})
        self.assertEqual(before.items() - {(self.work / name, before[self.work / name])} - self.everything().items(), set())
        [earlier] = [p for p, data in self.everything().items() if data == before[self.work / name]]
        after = self.everything()
        code, said = self.run_script("--add", copy.name)            # again: nothing is left to add
        self.assertEqual((code, self.everything()), (0, after))
        self.assertIn("added 0 entries", said)
        shutil.copyfile(earlier, self.work / name)                  # the documented way back
        self.assertEqual(self.held(name), [newer, good])

    def test_only_what_the_readers_can_use_is_taken(self):
        """For every file, every kind of wrong entry, and a file in use that is missing, empty, filled or damaged."""
        for name, (good, wrong) in ENTRIES.items():
            for bad in wrong:
                for active in ("missing", "empty", "filled", "damaged"):
                    with self.subTest(name=name, bad=bad, active=active):
                        shutil.rmtree(self.work)
                        path, data = self.work / name, holding(name)
                        copy = self.save_copy(name, holding(name, good, bad, good))
                        if active == "filled":                      # with one entry of its own
                            [(identity, (group, entry))] = [i for i in hf.items(holding(name, *[good] * 4), hf.STORES[name]).items()][3:]
                            history_recover.put(data, group, identity, entry)
                        if active != "missing":
                            dump(path, data)
                        if active == "damaged":
                            path.write_bytes(b"{")
                        raw = copy.read_bytes()
                        code, said = self.run_script("--add", copy.name)
                        self.assertEqual(code, 0, said)
                        self.assertIn("added 2 entries", said)
                        self.assertIn("1 entries can't be used by the file's readers and stay in the copy", said)
                        self.assertEqual(len(self.held(name)), 3 if active == "filled" else 2)
                        self.assertNotIn(bad, self.held(name))
                        self.assertTrue(history_readers.fit(name, hf.load(path)))
                        self.assertEqual(copy.read_bytes(), raw)
                        self.assertEqual(b"{" in self.kept().values(), active == "damaged")

    def test_texts_of_every_kind(self):
        seen = dict(first=1, last=2, name="A")
        good = {"item": dict(seen, item_string="item:1", lines={}), "spell": dict(seen, spell_id=5, rank="Rank 1", lines=TEXT["lines"]),
                "talent": dict(seen, entry_id=5, rank=2, desc="x"), "aura": dict(seen, spell_id=5, desc="x", lines=[], first_time=None)}
        for kind, entry in good.items():
            self.assertTrue(history_readers.usable(TEXTS, "value", (kind, "a"), entry), kind)
            named = {"item": "item_string"}.get(kind, "entry_id" if kind == "talent" else "spell_id")
            for wrong in ({}, [], None):
                self.assertFalse(history_readers.usable(TEXTS, "value", (kind, "a"), {**entry, named: wrong}), (kind, wrong))
        self.assertFalse(history_readers.usable(TEXTS, "value", ("mount", "a"), good["item"]))

    def test_everything_that_the_scripts_write_is_taken_back(self):
        written = {}
        for name, run in Scripts.scripts(self).items():
            run()
            written[name] = hf.load(self.work / name)
        self.assertTrue(next(iter(written[NAME]["sessions"].values()))["rows"])
        for name in (NAME, "boss-spell-scan.json"):                 # weeks of play
            weeks = hf.load(Path(__file__).parent / "fixtures" / "benchmark" / f"{name}.xz")
            group = hf.STORES[name].groups[0]
            written[f"weeks {name}"] = {**weeks, group: dict(list(weeks[group].items())[::4])}
        for title, data in written.items():
            name, store = title.removeprefix("weeks "), hf.STORES[title.removeprefix("weeks ")]
            if title != name:
                for _, entry in hf.items(data, store).values():
                    entry.setdefault("fingerprint", [])             # the fixture leaves out what names the PC's files
                    entry.setdefault("size", 0)
            with self.subTest(title):
                shutil.rmtree(self.work / hf.KEPT, ignore_errors=True)
                (self.work / name).unlink()
                code, said = self.run_script("--add", self.save_copy(name, data).name)
                self.assertEqual(code, 0, said)
                self.assertNotIn("can't be used", said)
                now = hf.load(self.work / name)
                self.assertTrue(hf.items(now, store) == hf.items(data, store))      # a diff of this size takes minutes
                self.assertEqual({k: v for k, v in now.items() if k not in store.groups},
                                 {k: v for k, v in data.items() if k not in store.groups})

    def test_every_field_of_a_pull_has_the_type_that_is_written(self):
        """Many scripts read these rows. Each value, at any depth, is replaced by one of each other kind or removed."""
        def places(value, path=()):
            yield path
            for key in (value if isinstance(value, dict) else range(len(value)) if isinstance(value, list) else ()):
                yield from places(value[key], (*path, key))
        good = dict(fingerprint=[1], rows=[ROW])
        self.assertTrue(history_readers.session(good))
        accepted, missing = [], set()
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
                if not history_readers.session(entry):
                    continue
                if new == "gone":
                    if path[:-1] in ((), ("enemies", 0)):
                        missing.add(path[-1])
                elif type(new) is not type(old):
                    accepted.append((path, old, new))
        # Left are a number for another number and the values that may be missing.
        self.assertEqual([a for a in accepted if {type(a[1]), type(a[2])} != {int, float}
                          and not (a[1] is None or a[2] is None)], [])
        optional = {str(path[-1]) for path, _, new in accepted if new is None}
        self.assertLessEqual({"level", "threat", "end", "mana", "life"}, optional)
        self.assertFalse(optional & {"start", "zone", "id", "t0", "seconds", "enemies", "damage"})
        # enemy_observations.tallies() reads the misses of every enemy that has rolls.
        self.assertEqual(missing, LATER - {"misses"})

    def test_a_session_from_an_earlier_scan_comes_back_and_is_read(self):
        """A session whose log was gone when a later scan added fields has none of them."""
        run = Scripts.scripts(self)[NAME]
        run()
        weeks = hf.load(Path(__file__).parent / "fixtures" / "benchmark" / f"{NAME}.xz")["sessions"]
        earlier = json.loads(json.dumps({key: {"fingerprint": [], **weeks[key]} for key in list(weeks)[::4]}),
                             object_hook=lambda table: {k: v for k, v in table.items() if k not in LATER})
        code, said = self.run_script("--add", self.save_copy(NAME, {**hf.load(self.path), "sessions": earlier}).name)
        self.assertEqual(code, 0, said)
        self.assertNotIn("can't be used", said)
        run()                                                       # the next refresh reads and writes them
        sessions = hf.load(self.path)["sessions"]
        self.assertLess(earlier.keys(), sessions.keys())
        rows = [row for entry in sessions.values() for row in entry["rows"]]
        self.assertTrue(rotation_cumulative.summarize(rotation_cumulative.weigh(sessions, 50), 50))
        self.assertTrue(rotation_cumulative.lifetimes(sessions, 50))
        self.assertEqual(enemy_lifetimes.audit(rows)["pulls"], len(rows))
        enemy_observations.dual_wielders(sessions)

    def test_an_entry_of_the_file_that_its_readers_refuse_keeps_no_other_out(self):
        """Such as a pull recorded before enemies had their health events, with which the refresh goes on."""
        mob = {key: value for key, value in MOB.items() if key not in ("hp", "health_events")}
        ancient = dict(fingerprint=[1], rows=[{**ROW, "enemies": [mob]}])
        for name, own in ((NAME, ancient), ("defense.json", ENTRIES["defense.json"][1][-1])):
            with self.subTest(name=name):
                self.assertFalse(history_readers.fit(name, holding(name, own)))
                dump(self.work / name, holding(name, own))
                gone = ENTRIES[name][0]
                code, said = self.run_script("--add", self.save_copy(name, {**holding(name), "sessions": {"gone": gone}}).name)
                self.assertEqual(code, 0, said)
                self.assertEqual(self.held(name), [own, gone])

    def test_a_copy_that_can_not_be_added_changes_nothing(self):
        name, (good, wrong) = "defense.json", ENTRIES["defense.json"]
        path = self.work / name
        dump(path, holding(name, good))
        copy = self.save_copy(name, {**holding(name), "sessions": {"gone": good}})
        with self.subTest("a build is running"), checkout_lock.checkout_lock(self.work):
            self.refused(copy, "Another refresh is running")
        with self.subTest("no such copy"):
            self.refused(Path("x.json"), "no kept copy has the name x.json")
        with self.subTest("another character"):
            self.refused(self.save_copy(name, {**holding(name), "guid": "other", "sessions": {"gone": good}}, "2"), "differ in guid")
        with self.subTest("another format"):
            self.refused(self.save_copy(name, {**holding(name, good), "version": 6}, "3"), "the copy has format 6")
        with self.subTest("a damaged copy"):
            self.refused(self.save_copy(name, b"{", "4"), "can't be parsed")
        with self.subTest("an entry that only fails beside the others"), \
                mock.patch.object(history_readers, "usable", lambda *_: True):
            self.refused(self.save_copy(name, {**holding(name), "sessions": {"x": wrong[-1]}}, "5"), "together with these entries")
        with self.subTest("a file from another version"):
            dump(path, {**holding(name, good), "version": 8})
            self.refused(copy, "the file has format 8")
        with self.subTest("a file that can't be read now"):
            path.unlink()
            path.mkdir()
            self.refused(copy, "defense.json")
            path.rmdir()
        with self.subTest("the copy changed after it was saved"):
            dump(path, holding(name, good))
            dump(copy, {**holding(name), "sessions": {"gone": good, "more": good}})
            self.refused(copy, "no longer has the contents")
        code, said = self.run_script()
        self.assertEqual(code, 0)
        self.assertEqual(said.count("can't be added"), 4, said)

    def test_an_interruption_at_any_step_loses_nothing_and_can_be_repeated(self):
        name, (good, _) = SNAPSHOTS, ENTRIES[SNAPSHOTS]
        real, reached = hf.replace, 0
        for active in ("filled", "damaged"):
            for stop in range(1, 6):
                with self.subTest(active=active, stop=stop):
                    shutil.rmtree(self.work)
                    path, count = self.work / name, 0
                    dump(path, {"format": 2, "value": [{**good, "id": 2}]})
                    if active == "damaged":
                        path.write_bytes(b"{")
                    before = path.read_bytes()
                    copy = self.save_copy(name, {"format": 2, "value": [{**good, "id": 1}, {**good, "id": 3}]})

                    def failing(src, dst):
                        nonlocal count, reached
                        count += 1
                        if count == stop:
                            reached = max(reached, stop)
                            raise KeyboardInterrupt
                        real(src, dst)
                    with mock.patch.object(hf, "replace", failing), contextlib.suppress(KeyboardInterrupt):
                        self.run_script("--add", copy.name)
                    self.assertIn(before, self.everything().values())
                    self.assertEqual(self.run_script("--add", copy.name)[0], 0)
                    self.assertEqual([s["id"] for s in self.held(name)], [1, 3] if active == "damaged" else [1, 2, 3])
                    self.assertTrue(copy.exists())
        self.assertEqual(reached, 3, "the earlier file's copy, the new contents and the file")

    def test_a_refresh_goes_on_after_an_addition(self):
        """An empty archive, a kept snapshot whose id is a text, then saves of the game."""
        path, (good, _) = self.work / SNAPSHOTS, ENTRIES[SNAPSHOTS]
        dump(path, holding(SNAPSHOTS))
        copy = self.save_copy(SNAPSHOTS, dict(format=2, value=[{"id": "3"}, good]))
        code, said = self.run_script("--add", copy.name)
        self.assertEqual(code, 0)
        self.assertIn('stay in the copy: "3"', said)
        sv = str(path.with_name("ForeverProtLogger.lua"))
        for snap in (4, 5, 6):
            db = dict(snapshots=[{**good, "id": snap}])
            snapshot_archive.update(sv, db)
            self.assertEqual([s["id"] for s in fpl_sv.snapshots(fpl_sv.with_archive(db, sv))], [1, *range(4, snap + 1)])

    def test_only_a_person_starts_a_recovery(self):
        root = Path(history_recover.__file__).parent
        users = set()
        for path in root.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                names = [a.name for a in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else []
                text = node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else ""
                if {"history_recover", "history_readers"} & {n.rpartition(".")[2] for n in names} or text == "history_recover.py":
                    users.add(path.name)
        self.assertEqual(users, {"history_recover.py"})


if __name__ == "__main__":
    unittest.main()
