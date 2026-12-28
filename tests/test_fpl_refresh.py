"""pipeline/fpl_refresh.py: choosing the dungeon run and the rotation's reference export (no game data read)."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from private_home import setUpModule  # noqa: F401
from model import paladin_mods
from pipeline import checkout_lock
from pipeline import fpl_refresh as fr
from pipeline import run_windows


def pull(start, instance=None, logging=True, level=48):
    return dict(start=start, instance={"name": instance} if instance else None, logging=logging, level=level)


class Runs(unittest.TestCase):
    def test_kept_sheet_requires_restore_of_every_equipped_tooltip(self):
        candidates = [(Path(f"kept_snap{i}.json"), dict(snapshot=dict(level=48, id=i),
                                                       selection=dict(instance="Keep", pull_levels=[47])))
                      for i in range(1, 5)]
        snaps = [dict(id=1, stats={"ok": 1}, slim=True, restored=True, equipped=[dict(tooltip=["A"]), {}]),
                 dict(id=2, stats={"ok": 1}, slim=True, restored=True, equipped=[dict(tooltip=["B"])]),
                 dict(id=4, stats={"ok": 1})]
        log = []
        with mock.patch.object(fr, "saved_near_exports", return_value=candidates):
            runs = fr.kept_runs({}, snaps, 49, log)
        self.assertEqual(runs, [dict(saved=candidates[1][0], sheet=48, instance="Keep", level=47)])
        self.assertEqual(len(log), 2)
        self.assertIn("Snapshot #1", log[0])
        self.assertIn("Snapshot #3", log[1])

    def runs(self, pulls):
        with mock.patch.object(fr.fpl_sv, "recorded_pulls", return_value=pulls):
            return fr.runs({})

    def test_runs_are_dungeon_pulls_close_together_newest_first(self):
        zf = [pull(1000, "Zul'Farrak", logging=False, level=47)] + [pull(1000 + 60 * i, "Zul'Farrak", level=47)
                                                                    for i in range(1, 6)]
        outdoors = [pull(5000 + i) for i in range(10)]
        wc = [pull(20000 + 60 * i, "Wailing Caverns") for i in range(5)]
        late = [pull(20000 + 60 * 4 + run_windows.RUN_GAP_S + 1, "Wailing Caverns")]
        got = self.runs(zf + outdoors + wc + late)
        self.assertEqual([(r["instance"], r["since"], r["pulls"], r["level"]) for r in got],
                         [("Wailing Caverns", 20000, 5, 48), ("Zul'Farrak", 1000, 5, 47)])  # the late pull is too few

    def test_outdoor_pulls_in_one_zone_are_a_run(self):
        def outdoor(start, zone):
            return dict(pull(start), zone=zone)
        tanaris = [outdoor(60 * i, "Tanaris") for i in range(6)]
        few = [outdoor(400 + i, "Feralas") for i in range(3)]
        zf = [dict(pull(1000 + 60 * i, "Zul'Farrak"), zone="Zul'Farrak") for i in range(5)]
        unknown = [dict(pull(2000 + i), zone="Zul'Farrak", in_instance=True) for i in range(6)]
        got = self.runs(tanaris + few + zf + unknown)
        self.assertEqual([(r["instance"], r["outdoor"], r["pulls"]) for r in got],
                         [("Zul'Farrak", False, 5), ("Tanaris", True, 6)])
        # a pull outside between two parts of a dungeon run leaves the run whole
        between = [dict(pull(1100 + i), zone="Tanaris") for i in range(2)]
        got = self.runs(zf + between)
        self.assertEqual([(r["instance"], r["pulls"]) for r in got], [("Zul'Farrak", 5)])

    def test_pooling_adds_kept_near_level_pulls_fought_at_the_runs_level(self):
        def export(level, pull_level, mob, pulls, zone):
            return dict(snapshot=dict(level=level, id=level), FIGHT=dict(MOB_LVL=dict(value=mob)),
                        selection=dict(pull_levels=[pull_level], pull_rules=2, group=5, until=f"2026-12-{pull_level}"),
                        per_pull=[dict(log="log", index=i, zone=zone) for i in pulls])
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            files = dict(main=export(49, 48, 46, [1, 2], "Tanaris"), ref=export(48, 48, 46, [1, 2], "Tanaris"),
                         zf=export(48, 48, 45, [2, 3, 4], "Zul'Farrak"), older=export(47, 47, 45, [9], "Zul'Farrak"),
                         low=export(48, 48, 24, [8], "Blackfathom Deeps"))
            paths = {}
            for name, data in files.items():
                paths[name] = work / f"{name}_snap{data['snapshot']['id']}.json"
                paths[name].write_text(json.dumps(data))
            ref = work / "main_reference.json"
            ref.write_text(json.dumps(files["ref"]))
            pooled, note = fr.pool([paths["main"], ref], 48, 49, work)
            self.assertEqual([p.name for p in pooled], ["main_snap49_pooled.json", "main_reference_pooled.json"])
            for path in pooled:
                data = json.loads(path.read_text())
                self.assertEqual([p["index"] for p in data["per_pull"]], [1, 2, 3, 4])
                self.assertEqual(data["selection"]["pooled_zone"], "Tanaris")
            self.assertIn("Pooled 2 more near-level pulls: 2 from zf_snap48.json", note)
            self.assertEqual(json.loads(paths["main"].read_text()), files["main"])
            self.assertEqual(fr.pool([paths["older"]], 47, 49, work), ([paths["older"]], None))
            # the pooled copies are not themselves kept exports
            self.assertNotIn("main_snap49_pooled.json", [p.name for p, _ in fr.saved_near_exports(49, work)])

    def test_kept_exports_and_pooling_keep_dungeon_and_outdoor_runs_apart(self):
        def export(name, outdoor):
            data = dict(snapshot=dict(level=48, id=1), FIGHT=dict(MOB_LVL=dict(value=46)),
                        selection=dict(pull_levels=[48], until=name),
                        per_pull=[dict(log=name, index=1, zone=name)])
            return data
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            for name in ("zf", "brd", "hinterlands", "tanaris"):
                (work / f"{name}_snap1.json").write_text(json.dumps(export(name, False)))
            for name in ("hinterlands", "tanaris"):
                fr.mark_outdoor(work / f"{name}_snap1.json")
            self.assertEqual([p.stem for p, _ in fr.saved_near_exports(48, work)], ["zf_snap1", "brd_snap1"])
            self.assertEqual([p.stem for p, _ in fr.saved_near_exports(48, work, outdoor=True)],
                             ["tanaris_snap1", "hinterlands_snap1"])
            pooled, note = fr.pool([work / "zf_snap1.json"], 48, 48, work)
            self.assertIn("1 from brd_snap1.json", note)
            self.assertNotIn("tanaris", note)
            pooled, note = fr.pool([work / "tanaris_snap1.json"], 48, 48, work, outdoor=True)
            self.assertIn("1 from hinterlands_snap1.json", note)
            self.assertNotIn("zf", note)

    def test_a_runs_group_is_its_middle_pulls_party(self):
        def group(*parties):
            return self.runs([dict(pull(60 * i, "Blackrock Depths"), recovery=dict(party=p) if p is not None else {})
                              for i, p in enumerate(parties)])[0]["group"]
        duo, full = "P DAMAGER PRIEST ?", ";".join(["P DAMAGER HUNTER ?"] * 4)
        self.assertEqual(group(*[duo] * 5), 2)
        self.assertEqual(group(duo, full, full, None, full), 5)
        self.assertIsNone(group(*[None] * 5))

    def test_the_partner_is_named_only_in_a_group_of_two(self):
        def partner(*parties):
            return run_windows.partner_class([dict(recovery=dict(party=p)) for p in parties])
        self.assertEqual(partner("P DAMAGER PRIEST ?", "P DAMAGER PRIEST 0"), "PRIEST")
        self.assertIsNone(partner("P DAMAGER PRIEST ?;Q HEALER MAGE 0"))
        self.assertIsNone(partner(""))

    def test_kept_exports_of_two_players_or_misread_times_are_not_used(self):
        def usable(**selection):
            return fr.usable_group(selection)
        self.assertTrue(usable(group=5, until="2026-12-29"))
        self.assertTrue(usable(group=None, until="2026-12-29"))
        self.assertTrue(usable(group=2, outdoor=True, until="2026-12-29"))
        self.assertFalse(usable(group=2, until="2026-12-29"))
        self.assertTrue(usable(until="2026-12-25T00:12:30"))
        self.assertFalse(usable(until="2026-12-28T00:20:13"))

    def test_a_level_up_starts_a_new_run(self):
        got = self.runs([pull(60 * i, "Zul'Farrak", level=47) for i in range(5)]
                        + [pull(300 + 60 * i, "Zul'Farrak", level=48) for i in range(5)])
        self.assertEqual([r["level"] for r in got], [48, 47])


class LowerDungeon(unittest.TestCase):
    """After a level-up the enemies of the last dungeon can be just past LEVEL_GAP (Sunken Temple at level 55)."""

    def built_from(self, mobs, runs, pulls=20, kept=()):
        """The run and the pooled exports that build_tables builds from. mobs: each zone's median attacker level."""
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            snap, got = dict(id=9), []
            groups = {run["instance"]: run.get("group") for run in runs}

            def export(zone):
                return dict(snapshot=dict(level=55, id=9), FIGHT=dict(MOB_LVL=dict(value=mobs[zone])),
                            selection=dict(pull_levels=[55], until=zone, group=groups.get(zone)),
                            per_pull=[dict(log=zone, index=i, start_mana=1, length=9, zone=zone) for i in range(pulls)])

            def step(log, script, *args, cache=None):
                args = [str(a) for a in args]
                if Path(str(script)).name == "fpl_export.py":
                    zone = args[args.index("--instance") + 1]
                    Path(args[args.index("--out") + 1]).write_text(json.dumps(export(zone)))
                return True

            def build(export, reference, single, stage, target):
                got.append((json.loads(Path(single[0]).read_text())["selection"]["until"], Path(export).name, stage))
                return fr.Built(True, target.log)

            for zone in kept:
                (work / f"{zone}_snap8.json").write_text(json.dumps(export(zone)))
            with mock.patch.multiple(fr, WORK=work, STEP_CACHE=False, step=mock.Mock(side_effect=step),
                                     runs=mock.Mock(return_value=runs), build_and_install=build,
                                     refresh_calibrations=mock.Mock()), \
                    mock.patch.object(fr.snapshot_archive, "load", return_value={}), \
                    mock.patch.object(fr.fpl_common, "load_constants", return_value={}), \
                    mock.patch.object(fr.fpl_sv, "snapshots", return_value=[snap]), \
                    mock.patch.object(fr.fpl_sv, "pick_snapshot", return_value=snap), \
                    mock.patch.object(fr.fpl_sv, "level_of", return_value=55), \
                    mock.patch.object(fr, "kept_runs", return_value=[]):
                ok, log = fr.build_tables("sv", False, False, work, lambda: None)
            self.assertTrue(ok)
            return got[0], log

    def run_of(self, zone, start, outdoor=False):
        return dict(instance=zone, since=start, until=start + 3000, level=55, pulls=20, outdoor=outdoor)

    def test_a_dungeon_a_few_levels_lower_comes_before_outdoor_pulls(self):
        runs = [self.run_of("Swamp", 9000, True), self.run_of("Temple", 5000), self.run_of("Older Temple", 1000)]
        mobs = {"Swamp": 53, "Temple": 49, "Older Temple": 47}
        (zone, _, stage), log = self.built_from(mobs, runs)
        self.assertEqual((zone, stage), ("Temple", "lower"))
        self.assertTrue(any("within 5 levels of you. Using Temple" in x for x in log), log)
        # a dungeon near your level still comes first, and one that is far below comes after the outdoor pulls
        self.assertEqual(self.built_from(dict(mobs, **{"Older Temple": 50}), runs)[0][::2], ("Older Temple", "near"))
        self.assertEqual(self.built_from({"Swamp": 53, "Temple": 44, "Older Temple": 40}, runs)[0][::2],
                         ("Swamp", "outdoor"))

    def test_a_dungeon_visited_by_two_is_passed_over(self):
        duo = dict(self.run_of("Blackrock", 9000), group=2)
        runs = [duo, dict(self.run_of("Temple", 5000), group=5)]
        (zone, export, _), log = self.built_from({"Blackrock": 53, "Temple": 52}, runs)
        self.assertEqual((zone, export.endswith("_pooled.json")), ("Temple", False))
        self.assertTrue(any("Passed over Blackrock" in x and "2 players, not a full group" in x for x in log), log)

    def test_a_lower_dungeon_run_pools_the_other_lower_runs_at_your_level(self):
        runs = [self.run_of("Swamp", 9000, True), self.run_of("Temple", 5000)]
        mobs = {"Swamp": 53, "Temple": 49, "Other Wing": 46, "Deadmines": 20}
        (zone, export, _), log = self.built_from(mobs, runs, pulls=10, kept=("Other Wing", "Deadmines"))
        self.assertEqual(zone, "Temple")
        self.assertTrue(export.endswith("_pooled.json"))
        self.assertTrue(any("Pooled 10 more near-level pulls" in x for x in log), log)


class Reference(unittest.TestCase):
    def test_an_earlier_export_of_the_same_pulls_at_the_runs_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "inputs").mkdir()
            per_pull = [dict(log="a", index=1), dict(log="a", index=2), dict(log=None, index=None, skip="short")]
            export = root / "new.json"
            export.write_text(json.dumps(dict(snapshot=dict(level=48), selection=dict(instance="ZF"),
                                              per_pull=per_pull)))
            (root / "inputs" / "other.json").write_text(json.dumps(dict(
                snapshot=dict(level=47), selection=dict(instance="ZF"), per_pull=per_pull[:1])))
            (root / "inputs" / "ref.json").write_text(json.dumps(dict(
                snapshot=dict(level=47), selection=dict(instance="ZF"), per_pull=per_pull)))
            (root / "inputs" / "notes.json").write_text("[]")
            with mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "inputs" / "auto"):
                got = fr.saved_reference(dict(instance="ZF", level=47), export)
                self.assertEqual(got.name, "ref.json")
                self.assertIsNone(fr.saved_reference(dict(instance="ZF", level=46), export))


class Install(unittest.TestCase):
    def test_only_the_tables_go_in_and_only_when_the_toc_lists_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            sv = game / "WTF" / "Account" / "A" / "SavedVariables" / "ForeverProtLogger.lua"
            sv.parent.mkdir(parents=True)
            sv.write_text("x")
            dest = game / "Interface" / "AddOns" / "ForeverProtLogger"
            dest.mkdir(parents=True)
            table = game / "RotationData.lua"
            table.write_text("FPLRotationData = {}")
            (dest / "ForeverProtLogger.toc").write_text("## Title: x\nRotation.lua\n")
            ok, note = fr.table_install.install_tables(sv, [table])
            self.assertFalse(ok)
            self.assertIn("/reload", note)
            self.assertFalse((dest / "RotationData.lua").exists())
            (dest / "ForeverProtLogger.toc").write_text("## Title: x\nRotation.lua\nRotationData.lua\n")
            ok, note = fr.table_install.install_tables(sv, [table])
            self.assertTrue(ok)
            self.assertEqual((dest / "RotationData.lua").read_text(), "FPLRotationData = {}")
            self.assertEqual(sorted(p.name for p in dest.iterdir()), ["ForeverProtLogger.toc", "RotationData.lua"])


class Watch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.sv = self.dir / "ForeverProtLogger.lua"
        self.sv.write_text("x")
        patch = mock.patch.object(fr, "WORK", self.dir / "auto")
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, seen, failures=fr.NO_FAILURES, refresh=None):
        with mock.patch.object(fr, "refresh", refresh or mock.Mock(return_value=(True, ["done"]))) as r:
            out = fr.check(str(self.sv), seen, failures, 0, True, False, sleep=lambda s: None)
        return out, r

    def test_a_new_save_is_refreshed_once(self):
        m = fr.mtime_of(self.sv)
        (seen, failures), r = self.check(None)
        self.assertEqual((seen, failures), (m, fr.NO_FAILURES))
        self.assertEqual(r.call_count, 1)
        (seen, _), r = self.check(seen)
        self.assertEqual(r.call_count, 0)
        self.assertIn("done", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_no_build_starts_while_a_code_update_waits(self):
        checkout_lock.hold_builds(fr.WORK)
        (seen, failures), r = self.check(None)
        self.assertEqual((seen, failures, r.call_count), (None, fr.NO_FAILURES, 0))
        checkout_lock.release_builds(fr.WORK)
        (seen, _), r = self.check(None)
        self.assertEqual(r.call_count, 1)

    def test_a_failed_refresh_is_retried_then_given_up_until_the_next_save(self):
        boom = mock.Mock(side_effect=ValueError("half-written file"))
        seen, failures = None, fr.NO_FAILURES
        for attempt in range(fr.RETRIES):
            (seen, failures), _ = self.check(seen, failures, boom)
            self.assertIsNone(seen)
            self.assertEqual(failures, (fr.mtime_of(self.sv), attempt + 1))
        (seen, failures), _ = self.check(seen, failures, boom)
        self.assertEqual(seen, fr.mtime_of(self.sv))
        self.assertEqual(failures, (seen, fr.RETRIES + 1))
        self.assertIn("half-written file", (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))

    def test_restart_retries_only_failed_saves(self):
        def watch_steps(steps, outcome):
            # code_revision runs git with a timeout; on POSIX the wait for it calls time.sleep, which would use up
            # the mocked loop steps whenever git is slow.
            with mock.patch.object(fr.fpl_common, "load_constants", return_value={"paths": {}}), \
                    mock.patch.object(fr, "code_revision", return_value="code"), \
                    mock.patch.object(fr, "refresh", return_value=(outcome, ["test"])) as refresh, \
                    mock.patch.object(fr, "check_wisdom", return_value=(None, None)), \
                    mock.patch.object(fr.AfterRunJob, "start_if_due", return_value=False), \
                    mock.patch.object(fr.time, "sleep", side_effect=[None] * (steps - 1) + [StopIteration]), \
                    self.assertRaises(StopIteration):
                fr.watch(str(self.sv), 0, True, False)
            return refresh.call_count

        for outcome in (True, None):
            with self.subTest(outcome=outcome):
                self.sv.write_text(self.sv.read_text() + "x")
                self.assertEqual(watch_steps(fr.RETRIES + 3, False), fr.RETRIES + 1)
                self.assertIn("Restart the watcher", (fr.WORK / "last-refresh.md").read_text(encoding="utf-8"))
                self.assertEqual(watch_steps(2, outcome), 1)
                self.assertEqual(watch_steps(2, outcome), 0)

    def test_a_newer_save_gets_its_own_retries(self):
        boom = mock.Mock(side_effect=ValueError("half-written file"))
        (seen, failures), _ = self.check(None, (fr.mtime_of(self.sv) - 60, fr.RETRIES), boom)
        self.assertIsNone(seen)
        self.assertEqual(failures, (fr.mtime_of(self.sv), 1))

    def test_a_timed_out_step_is_retried_with_its_log(self):
        hung = mock.Mock(side_effect=fr.StepTimeout("fpl_export.py", ["- `fpl_export.py` failed: stopped"]))
        (seen, failures), _ = self.check(None, refresh=hung)
        self.assertIsNone(seen)
        self.assertEqual(failures[1], 1)
        status = (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8")
        self.assertIn("failed: stopped", status)
        self.assertIn("Trying again", status)

    def test_a_save_during_the_build_does_not_stop_it_and_is_built_next(self):
        self.sv.write_text("save one")
        read = []

        def build_tables(sv, deploy, refine, build, verify, game_sv=None, archived=None):
            read.append((Path(sv).read_text(), game_sv))
            if len(read) == 1:
                self.sv.write_text("save two, written while the build runs")
            verify()
            return True, ["installed"]

        with mock.patch.object(fr, "build_tables", side_effect=build_tables):
            out = fr.check(str(self.sv), None, fr.NO_FAILURES, 0, True, False, sleep=lambda s: None)
            self.assertEqual(out, (None, fr.NO_FAILURES))        # not marked seen, so the newer save builds
            self.assertEqual(read, [("save one", str(self.sv))])
            self.assertIn("building from the newer save next",
                          (self.dir / "auto" / "last-refresh.md").read_text(encoding="utf-8"))
            seen, _ = fr.check(str(self.sv), None, fr.NO_FAILURES, 0, True, False, sleep=lambda s: None)
        self.assertEqual(read[1][0], "save two, written while the build runs")
        self.assertEqual(seen, fr.mtime_of(self.sv))
        self.assertEqual((self.dir / "auto" / "save-copy" / self.sv.name).read_text(),
                         "save two, written while the build runs")

    def test_a_save_written_while_it_is_copied_waits(self):
        version = fr.file_version(self.sv)
        self.sv.write_text("longer save")
        with self.assertRaises(fr.SaveChanged):
            fr.copy_save(str(self.sv), version)
        self.assertEqual(list((self.dir / "auto" / "save-copy").iterdir()), [])

    def test_a_missing_or_moving_save_waits(self):
        self.sv.unlink()
        (seen, _), r = self.check(None)
        self.assertIsNone(seen)
        self.assertEqual(r.call_count, 0)

    def test_a_damaged_state_file_means_no_save_seen(self):
        state = self.dir / "state.json"
        state.write_text("{not json")
        self.assertIsNone(fr.load_seen(state))
        state.write_text("[]")
        self.assertIsNone(fr.load_seen(state))
        fr.save_seen(state, 12.5)
        self.assertEqual(fr.load_seen(state), 12.5)


class Step(unittest.TestCase):
    def run_step(self, run, existing="{\"good\": 1}"):
        """Run step() with subprocess.run replaced by run(argv); returns (result, log, output text or None)."""
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "ref.json"
            if existing is not None:
                out.write_text(existing)
            log = []
            with mock.patch.object(fr.child_process, "run", side_effect=run):
                try:
                    result = fr.step(log, Path("pipeline/fpl_export.py"), "--out", out)
                except fr.StepTimeout as exc:
                    result = exc
            left = sorted(p.name for p in Path(d).iterdir())
            return result, log, out.read_text() if out.exists() else None, left

    @staticmethod
    def writes_part(code):
        def run(argv, **kw):
            Path(argv[argv.index("--out") + 1]).write_text("{\"cut off")
            return mock.Mock(returncode=code, stdout="", stderr="")
        return run

    def test_a_hung_step_raises_and_keeps_the_last_good_output(self):
        def hang(argv, **kw):
            Path(argv[argv.index("--out") + 1]).write_text("{\"cut off")
            raise fr.subprocess.TimeoutExpired("x", 1)
        result, log, text, left = self.run_step(hang)
        self.assertIsInstance(result, fr.StepTimeout)
        self.assertIn("stopped after", log[0])
        self.assertEqual((text, left), ('{"good": 1}', ["ref.json"]))

    def test_a_failed_step_keeps_the_last_good_output(self):
        result, _, text, left = self.run_step(self.writes_part(1))
        self.assertFalse(result)
        self.assertEqual((text, left), ('{"good": 1}', ["ref.json"]))

    def test_a_failed_step_with_no_earlier_output_leaves_none(self):
        result, _, text, left = self.run_step(self.writes_part(1), existing=None)
        self.assertFalse(result)
        self.assertEqual((text, left), (None, []))

    def test_a_step_that_succeeds_without_writing_fails(self):
        result, _, text, left = self.run_step(lambda argv, **kw: mock.Mock(returncode=0, stdout="", stderr=""))
        self.assertFalse(result)
        self.assertEqual((text, left), ('{"good": 1}', ["ref.json"]))

    def test_a_step_that_succeeds_replaces_the_output(self):
        result, _, text, left = self.run_step(self.writes_part(0))
        self.assertTrue(result)
        self.assertEqual((text, left), ('{"cut off', ["ref.json"]))


class ModifierValues(unittest.TestCase):
    def test_the_step_runs_for_an_export_of_the_level_the_table_is_not_from(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "dungeon-history.json").write_text("{}")
            export, table = root / "export.json", root / "ability-modifiers.json"
            level = {"value": 54, "source": "snapshot"}       # as snapshot_inputs writes it
            export.write_text(json.dumps({"CHAR": {"buff_independent": {"LEVEL": level}}}))
            generate, log = mock.Mock(return_value=True), []
            with mock.patch.object(fr, "MODIFIERS", table):
                fr.value_modifiers(export, "sv", root, root / "RotationData.lua", generate, log)
                self.assertEqual(generate.call_args.args[0], "modifier_events.py")
                table.write_text(json.dumps({"level": 54, "method": paladin_mods.METHOD}))
                fr.value_modifiers(export, "sv", root, root / "RotationData.lua", generate, log)   # a day's table stays
                self.assertEqual((generate.call_count, log), (1, []))
                table.write_text(json.dumps({"level": 53, "method": paladin_mods.METHOD}))
                fr.value_modifiers(export, "sv", root, root / "RotationData.lua", generate, log)
                self.assertEqual((generate.call_count, log), (2, []))
                table.write_text(json.dumps({"level": 54, "errors": {}}))   # an older method
                fr.value_modifiers(export, "sv", root, root / "RotationData.lua", generate, log)
                self.assertEqual((generate.call_count, log), (3, []))


class Refresh(unittest.TestCase):
    def setUp(self):
        # refresh("sv") writes the snapshot archive beside the relative save path, so run in a scratch directory.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cwd = os.getcwd()
        os.chdir(tmp.name)
        self.addCleanup(os.chdir, cwd)

    def test_a_failed_install_is_tried_again_and_inputs_still_updated(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "inputs").mkdir()
            snap = {"id": 21}
            run = dict(instance="Zul'Farrak", since=1_765_000_000, until=1_765_003_000, level=48, pulls=9)

            def step(log, script, *args, cache=None):
                args = [str(a) for a in args]
                for flag in ("--out", "--report", "--addon-data"):
                    if flag in args:
                        Path(args[args.index(flag) + 1]).write_text("built")
                return True

            patches = [mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "inputs" / "auto"),
                       mock.patch.object(fr, "step", side_effect=step), mock.patch.object(fr,
                           "runs", return_value=[run]),
                       mock.patch.object(fr.table_install, "addon_dir", return_value=root / "addon"),
                       mock.patch.object(fr.fpl_common, "load_constants", return_value={}),
                       mock.patch.object(fr.fpl_sv, "load_sv", return_value={}),
                       mock.patch.object(fr.fpl_sv, "snapshots", return_value=[snap]),
                       mock.patch.object(fr.fpl_sv, "pick_snapshot", return_value=snap),
                       mock.patch.object(fr.fpl_sv, "level_of", return_value=48)]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            with mock.patch.object(fr.table_install, "install_tables", return_value=(False, "no addon")):
                self.assertFalse(fr.refresh("sv")[0])
            self.assertEqual((root / "inputs" / "auto" / (fr.slug(run) + "_performance.md")).read_text(), "built")
            self.assertEqual((root / "inputs" / "ItemScoreData.lua").read_text(), "built")   # for deploy.ps1
            with mock.patch.object(fr.table_install, "install_tables", return_value=(True, "installed")) as install:
                self.assertTrue(fr.refresh("sv")[0])
            self.assertEqual(install.call_count, 1)
            (root / "addon").mkdir()
            for name in ("ItemScoreData.lua", "RotationData.lua"):
                (root / "addon" / name).write_text("built")
            (root / "addon" / "ForeverProtLogger.toc").write_text("Rotation.lua\n")   # a deploy cut short
            with mock.patch.object(fr.table_install, "install_tables", return_value=(False,
                "run deploy.ps1")) as install:
                self.assertFalse(fr.refresh("sv")[0])
            install.assert_called_once()
            (root / "addon" / "ForeverProtLogger.toc").write_text("ItemScoreData.lua\nRotationData.lua\n")
            (root / "inputs" / "ItemScoreData.lua").write_text("stale, from before another checkout installed")
            with mock.patch.object(fr.table_install, "install_tables") as install:
                self.assertTrue(fr.refresh("sv")[0])
            install.assert_not_called()
            self.assertEqual((root / "inputs" / "ItemScoreData.lua").read_text(), "built")

    def test_the_advice_table_installs_only_where_the_addon_loads_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "inputs").mkdir()
            (root / "addon").mkdir()
            snap = {"id": 21}
            run = dict(instance="Zul'Farrak", since=1_765_000_000, until=1_765_003_000, level=48, pulls=9)
            failing, hung = set(), set()

            def step(log, script, *args, cache=None):
                if Path(str(script)).name in hung:
                    raise fr.StepTimeout(Path(str(script)).name, log)
                if Path(str(script)).name in failing:
                    return False
                args = [str(a) for a in args]
                for flag in ("--out", "--report", "--addon-data"):
                    if flag in args:
                        Path(args[args.index(flag) + 1]).write_text("built")
                return True

            patches = [mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "inputs" / "auto"),
                       mock.patch.object(fr, "step", side_effect=step), mock.patch.object(fr,
                           "runs", return_value=[run]),
                       mock.patch.object(fr.table_install, "addon_dir", return_value=root / "addon"),
                       mock.patch.object(fr.fpl_common, "load_constants", return_value={}),
                       mock.patch.object(fr.fpl_sv, "load_sv", return_value={}),
                       mock.patch.object(fr.fpl_sv, "snapshots", return_value=[snap]),
                       mock.patch.object(fr.fpl_sv, "pick_snapshot", return_value=snap),
                       mock.patch.object(fr.fpl_sv, "level_of", return_value=48)]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            toc = root / "addon" / "ForeverProtLogger.toc"
            # an addon installed before the table existed: the other two go in, and the log says what to run
            toc.write_text("ItemScoreData.lua\nRotationData.lua\n")
            ok, log = fr.refresh("sv")
            self.assertTrue(ok)
            self.assertEqual(sorted(p.name for p in (root / "addon").iterdir()),
                             ["ForeverProtLogger.toc", "ItemScoreData.lua", "RotationData.lua"])
            self.assertTrue(any("AdviceData.lua is built" in line for line in log))
            self.assertEqual((root / "inputs" / "AdviceData.lua").read_text(), "built")      # for deploy.ps1
            toc.write_text("ItemScoreData.lua\nRotationData.lua\nAdviceData.lua\n")
            self.assertTrue(fr.refresh("sv")[0])
            self.assertEqual((root / "addon" / "AdviceData.lua").read_text(), "built")
            # a failed advice step leaves the installed table and still installs the others
            failing.add("advice_data.py")
            (root / "addon" / "ItemScoreData.lua").write_text("older")
            (root / "addon" / "AdviceData.lua").write_text("the last good one")
            self.assertTrue(fr.refresh("sv")[0])
            self.assertEqual((root / "addon" / "ItemScoreData.lua").read_text(), "built")
            self.assertEqual((root / "addon" / "AdviceData.lua").read_text(), "the last good one")
            # so does one that ran past the step's time limit
            failing.clear()
            hung.add("advice_data.py")
            (root / "addon" / "ItemScoreData.lua").write_text("older")
            self.assertTrue(fr.refresh("sv")[0])
            self.assertEqual((root / "addon" / "ItemScoreData.lua").read_text(), "built")
            self.assertEqual((root / "addon" / "AdviceData.lua").read_text(), "the last good one")

    def test_the_upgrade_plan_is_a_report_whose_failure_holds_back_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "inputs").mkdir()
            (root / "addon").mkdir()
            (root / "addon"
             / "ForeverProtLogger.toc").write_text("ItemScoreData.lua\nRotationData.lua\nAdviceData.lua\n")
            snap = {"id": 21}
            run = dict(instance="Zul'Farrak", since=1_765_000_000, until=1_765_003_000, level=48, pulls=9)
            failing, hung, ran = set(), set(), {}

            def step(log, script, *args, cache=None):
                name = Path(str(script)).name
                args = ran[name] = [str(a) for a in args]
                if name in hung:
                    raise fr.StepTimeout(name, log)
                if name in failing:
                    return False
                for flag in ("--out", "--report", "--addon-data", "--sampling-errors"):
                    if flag in args:
                        Path(args[args.index(flag) + 1]).write_text("built")
                return True

            patches = [mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "inputs" / "auto"),
                       mock.patch.object(fr, "step", side_effect=step), mock.patch.object(fr,
                           "runs", return_value=[run]),
                       mock.patch.object(fr.table_install, "addon_dir", return_value=root / "addon"),
                       mock.patch.object(fr.fpl_common, "load_constants", return_value={}),
                       mock.patch.object(fr.fpl_sv, "load_sv", return_value={}),
                       mock.patch.object(fr.fpl_sv, "snapshots", return_value=[snap]),
                       mock.patch.object(fr.fpl_sv, "pick_snapshot", return_value=snap),
                       mock.patch.object(fr.fpl_sv, "level_of", return_value=48)]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)
            # a checkout without the candidate list skips the step
            self.assertTrue(fr.refresh("sv")[0])
            self.assertNotIn("gear_plan.py", ran)
            # the sampling errors are diagnostics: kept with the build's files, never beside the game's tables
            self.assertEqual((root / "inputs" / "auto" / "sampling-errors.json").read_text(), "built")
            self.assertFalse((root / "inputs" / "sampling-errors.json").exists())
            self.assertFalse((root / "addon" / "sampling-errors.json").exists())
            # and a file that can't be replaced holds nothing back
            (root / "inputs" / "auto" / "sampling-errors.json").unlink()
            (root / "inputs" / "auto" / "sampling-errors.json").mkdir()
            (root / "addon" / "ItemScoreData.lua").write_text("older")
            done, log = fr.refresh("sv")
            self.assertTrue(done)
            self.assertIn("sampling-errors.json keeps its previous version", "\n".join(log))
            self.assertEqual((root / "addon" / "ItemScoreData.lua").read_text(), "built")
            self.assertFalse((root / "inputs" / "gear-plan.md").exists())
            items = root / fr.PLAN_ITEMS
            items.parent.mkdir(parents=True)
            items.write_text("items: []\n")
            self.assertTrue(fr.refresh("sv")[0])
            args = ran["gear_plan.py"]
            scoring = ran["build_item_scores.py"]
            shared = scoring[scoring.index("--write-measurements") + 1]
            for call in (args, ran["rotation_report.py"]):
                self.assertEqual(call[call.index("--read-measurements") + 1], shared)
            self.assertEqual(call[call.index("--installed") + 1], str(fr.WORK))     # whose auras a close comparison keeps
            self.assertFalse(Path(shared).parent.exists())
            self.assertEqual(args[args.index("--items") + 1], str(items))
            self.assertEqual(args[args.index("--harder") + 1:][:2], list(fr.PLAN_HARDER))
            self.assertIn("--quiet", args)
            self.assertEqual((root / "inputs" / "gear-plan.md").read_text(), "built")
            self.assertFalse((root / "addon" / "gear-plan.md").exists())      # the addon loads no such file
            # a plan step that fails or runs past its time limit leaves the last plan, and the tables still install
            for broken in (failing, hung):
                broken.add("gear_plan.py")
                (root / "inputs" / "gear-plan.md").write_text("the last good one")
                (root / "addon" / "ItemScoreData.lua").write_text("older")
                self.assertTrue(fr.refresh("sv")[0])
                self.assertEqual((root / "addon" / "ItemScoreData.lua").read_text(), "built")
                self.assertEqual((root / "inputs" / "gear-plan.md").read_text(), "the last good one")
                broken.clear()

    def test_tables_and_advice_pass_over_a_run_far_below_the_characters_level(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "inputs").mkdir()
            (root / "addon").mkdir()
            (root / "addon"
             / "ForeverProtLogger.toc").write_text("ItemScoreData.lua\nRotationData.lua\nAdviceData.lua\n")
            items = root / fr.PLAN_ITEMS
            items.parent.mkdir(parents=True)
            items.write_text("items: []\n")
            snap = {"id": 21}
            low = dict(instance="Blackfathom Deeps", since=1_765_100_000, until=1_765_103_000, level=48, pulls=9)
            mid = dict(instance="Wailing Caverns", since=1_765_050_000, until=1_765_053_000, level=48, pulls=9)
            near = dict(instance="Zul'Farrak", since=1_765_000_000, until=1_765_003_000, level=48, pulls=9)
            levels = {"Blackfathom Deeps": 24, "Wailing Caverns": 20, "Zul'Farrak": 45}
            ran = {}

            def step(log, script, *args, cache=None):
                name = Path(str(script)).name
                args = [str(a) for a in args]
                ran.setdefault(name, []).append(args)
                if name == "fpl_export.py":
                    mob = levels[args[args.index("--instance") + 1]]
                    Path(args[args.index("--out") + 1]).write_text(json.dumps(
                        dict(snapshot=dict(level=48), selection={}, FIGHT=dict(MOB_LVL=dict(value=mob)))))
                    return True
                for flag in ("--out", "--report", "--addon-data"):
                    if flag in args:
                        Path(args[args.index(flag) + 1]).write_text("built")
                return True

            runs = mock.patch.object(fr, "runs", return_value=[low, mid, near])
            patches = [mock.patch.object(fr, "ROOT", root), mock.patch.object(fr, "WORK", root / "inputs" / "auto"),
                       mock.patch.object(fr, "step", side_effect=step), runs,
                       mock.patch.object(fr.table_install, "addon_dir", return_value=root / "addon"),
                       mock.patch.object(fr.fpl_common, "load_constants", return_value={}),
                       mock.patch.object(fr.fpl_sv, "load_sv", return_value={}),
                       mock.patch.object(fr.fpl_sv, "snapshots", return_value=[snap]),
                       mock.patch.object(fr.fpl_sv, "pick_snapshot", return_value=snap),
                       mock.patch.object(fr.fpl_sv, "level_of", return_value=48)]
            for p in patches:
                p.start()
                self.addCleanup(p.stop)

            def inputs(name):
                args = ran[name][-1]
                return Path(args[args.index("--inputs") + 1]).name

            game_sv = root / "game" / "ForeverProtLogger.lua"   # a real file, so the build reads a copy of it
            game_sv.parent.mkdir()
            game_sv.write_text("ForeverProtLoggerDB = {}")
            ok, log = fr.refresh(str(game_sv))
            self.assertTrue(ok)
            for script in ("build_item_scores.py", "rotation_report.py", "advice_data.py", "gear_plan.py"):
                self.assertEqual(inputs(script), fr.slug(near) + "_snap21.json", script)
            self.assertEqual(inputs("performance_report.py"), fr.slug(low) + "_snap21.json")   # the newest run's own
            # The advice reads the build's copy of the save, and Auctionator's prices beside the game's own save
            advice = ran["advice_data.py"][-1]
            self.assertEqual(Path(advice[advice.index("--sv") + 1]), root / "inputs" / "auto" / "save-copy" / game_sv.name)
            self.assertEqual(Path(advice[advice.index("--prices") + 1]), game_sv.with_name("Auctionator.lua"))
            self.assertTrue(any("Passed over Blackfathom Deeps" in line and "24 levels below" in line for line in log))
            # with no closer run the newest one is used and the log says so
            levels["Zul'Farrak"] = 30
            ok, log = fr.refresh("sv")
            self.assertTrue(ok)
            for script in ("build_item_scores.py", "advice_data.py"):
                self.assertEqual(inputs(script), fr.slug(low) + "_snap21.json", script)
            self.assertTrue(any("No recent dungeon run has enemies within 5 levels" in line for line in log))
            # a near run measured over too few pulls waits for a near run with more, and is used when there is none
            def few(log, script, *args, cache=None):
                done = step(log, script, *args)
                args = [str(x) for x in args]
                if Path(str(script)).name == "fpl_export.py":
                    out = Path(args[args.index("--out") + 1])
                    data = json.loads(out.read_text())
                    zone = args[args.index("--instance") + 1]
                    count = 3 if zone == "Blackfathom Deeps" else 20
                    data.update(per_pull=[dict(log=zone, index=i, start_mana=1, length=9,
                                               zone=zone) for i in range(count)],
                                selection=dict(pull_levels=[48], until=zone))
                    out.write_text(json.dumps(data))
                return done
            levels.update({"Blackfathom Deeps": 44, "Wailing Caverns": 44, "Zul'Farrak": 20})
            with mock.patch.object(fr, "step", side_effect=few):
                ok, log = fr.refresh("sv")
                self.assertTrue(ok)
                self.assertTrue(any("Passed over Blackfathom Deeps" in line and "fewer than 15" in line
                                    for line in log), log)
                self.assertEqual(inputs("advice_data.py"), fr.slug(mid) + "_snap21_pooled.json")   # with the 3 pulls
                levels["Wailing Caverns"] = 20
                for path in (root / "inputs" / "auto").glob("*.json"):
                    path.unlink()
                ok, log = fr.refresh("sv")
                self.assertTrue(ok)
                self.assertEqual(inputs("advice_data.py"), fr.slug(low) + "_snap21.json")
            for path in (root / "inputs" / "auto").glob("*.json"):
                path.unlink()
            levels.update({"Blackfathom Deeps": 24, "Wailing Caverns": 20, "Zul'Farrak": 30})
            # a near run that has left the save file is still used from its kept export
            kept = root / "inputs" / "auto" / "Zul_Farrak_kept_snap20.json"
            kept.write_text(json.dumps(dict(snapshot=dict(level=47, id=20), selection=dict(until="2026-12-09T02:25:41"),
                                            per_pull=[dict(log="a", index=1)], FIGHT=dict(MOB_LVL=dict(value=45)))))
            other_level = root / "inputs" / "auto" / "Zul_Farrak_old_snap2.json"   # enemies too far below a level 48 character
            other_level.write_text(json.dumps(dict(snapshot=dict(level=40, id=2),
                                                   selection=dict(until="2026-12-10T00:00:00"),
                                                   per_pull=[dict(log="b", index=1)],
                                                   FIGHT=dict(MOB_LVL=dict(value=38)))))
            ran.clear()
            ok, log = fr.refresh("sv")
            self.assertTrue(ok)
            for script in ("build_item_scores.py", "rotation_report.py", "advice_data.py", "gear_plan.py"):
                self.assertEqual(inputs(script), kept.name, script)
            self.assertEqual(inputs("performance_report.py"), fr.slug(low) + "_snap21.json")
            self.assertTrue(any("Using the kept export " + kept.name in line for line in log))
            # a near outdoor run in the save file comes after the kept dungeon export
            field = dict(instance="Tanaris", since=1_765_200_000, until=1_765_203_000, level=48, pulls=30, outdoor=True)
            levels["Tanaris"] = 46
            runs.stop()
            with mock.patch.object(fr, "runs", return_value=[field, low, mid, near]):
                ok, log = fr.refresh("sv")
                self.assertTrue(ok)
                self.assertEqual(inputs("advice_data.py"), kept.name)
                kept.rename(kept.with_suffix(".away"))
                ok, log = fr.refresh("sv")
                self.assertTrue(ok)
                self.assertEqual(inputs("advice_data.py"), fr.slug(field) + "_snap21.json")
                self.assertTrue(json.loads((root / "inputs" / "auto"
                                            / (fr.slug(field) + "_snap21.json")).read_text())["selection"]["outdoor"])
                (root / "inputs" / "auto" / (fr.slug(field) + "_snap21.json")).unlink()
                kept.with_suffix(".away").rename(kept)
            runs.start()
            # pulls fought a level below the kept export's sheet need a reference of that level
            data = json.loads(kept.read_text())
            data["selection"].update(pull_levels=[46], instance="Zul'Farrak")
            kept.write_text(json.dumps(data))
            ok, log = fr.refresh("sv")
            self.assertTrue(ok)
            self.assertTrue(any("No matching level 46 reference" in line for line in log), log)
            # without one, the kept export replays its pulls with its own sheet rather than giving way to a far run
            self.assertEqual(inputs("advice_data.py"), kept.name)
            self.assertEqual(Path(ran["rotation_report.py"][-1][ran["rotation_report.py"][-1].index("--reference-inputs")
                                                                + 1]).name, kept.name)
            sheet = root / "inputs" / "auto" / "Zul_Farrak_kept_reference.json"
            sheet.write_text(json.dumps(dict(data, snapshot=dict(level=46, id=3))))
            ok, log = fr.refresh("sv")
            self.assertTrue(ok)
            args = ran["rotation_report.py"][-1]
            self.assertEqual((inputs("rotation_report.py"), Path(args[args.index("--reference-inputs") + 1]).name),
                             (kept.name, sheet.name))
            sheet.unlink()
            data["selection"].pop("pull_levels")
            kept.write_text(json.dumps(data))
            # a kept export that no longer scores falls back to the newest run
            real_step = step

            for outcome in (None, False):       # rejected, or failed outright (an export from an older exporter)
                def failing(log, script, *args, outcome=outcome, cache=None):
                    if Path(str(script)).name == "build_item_scores.py" and kept.name in [Path(str(a)).name
                        for a in args]:
                        return outcome
                    return real_step(log, script, *args)
                with mock.patch.object(fr, "step", side_effect=failing):
                    ok, log = fr.refresh("sv")
                self.assertTrue(ok)
                self.assertTrue(any("The kept export did not score" in line for line in log))
                self.assertEqual(inputs("advice_data.py"), fr.slug(low) + "_snap21.json")
            kept.unlink()
            other_level.unlink()
            # a newest run near the level exports nothing else
            levels["Blackfathom Deeps"] = 44
            ran.clear()
            fr.refresh("sv")
            self.assertEqual(len(ran["fpl_export.py"]), 1)
            self.assertEqual(inputs("gear_plan.py"), fr.slug(low) + "_snap21.json")


if __name__ == "__main__":
    unittest.main()
