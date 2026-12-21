"""Paired PC tests use local temporary folders and synthetic saves."""
import tempfile
import unittest
from pathlib import Path

from pipeline import paired_build as pair


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.box = pair.Exchange(self.root / "shared", b"a" * 32)
        self.save = self.root / "save"
        self.save.write_bytes(b"first")

    def test_changed_or_missing_data_never_replaces_the_previous_copy(self):
        item = self.box.send(self.save)
        dest = self.root / "dest"
        self.box.receive(item, dest)
        self.assertEqual(dest.read_bytes(), b"first")
        self.save.write_bytes(b"second")
        second = self.box.send(self.save)
        obj = self.box.path(second)
        obj.write_bytes(b"incomplete")
        with self.assertRaises((ValueError, OSError)):
            self.box.receive(second, dest)
        obj.unlink()
        with self.assertRaises(OSError):
            self.box.receive(second, dest)
        self.assertEqual(dest.read_bytes(), b"first")

    def test_signed_manifest_cannot_be_swapped_or_edited(self):
        self.box.write("request", {"job": "one"})
        self.assertEqual(self.box.read("request"), {"job": "one"})
        path = self.box.root / "request.json"
        (self.box.root / "reply.json").write_bytes(path.read_bytes())
        with self.assertRaises(ValueError):
            self.box.read("reply")
        path.write_bytes(path.read_bytes().replace(b"one", b"two"))
        with self.assertRaises(ValueError):
            self.box.read("request")

    def test_matching_job_and_revision_required(self):
        req = dict(job="fresh", code="new", player="laptop", builder="desktop")
        self.assertTrue(pair.matches(req, dict(req, files={})))
        for k in req:
            self.assertFalse(pair.matches(req, {**req, k: "other"}))

    def test_only_known_inputs(self):
        for name in ("../config/local.yaml", "logs/../../other", "save/other.lua", "logs/abc.txt",
                     "logs/WoWCombatLog-121226_123456.txt:extra", "auto/service.pid"):
            with self.assertRaises(ValueError):
                pair.input_path(self.root, name)

    def test_two_pcs_preserve_log_time_and_install_only_a_complete_current_build(self):
        from unittest.mock import patch
        import json
        from pipeline import table_install

        game = self.root / "player"
        sv = pair.input_path(game, "save/" + pair.SAVE)
        sv.parent.mkdir(parents=True)
        sv.write_bytes(b"fake")
        source = pair.input_path(game, "logs/WoWCombatLog-121226_123456.txt")
        source.parent.mkdir(parents=True)
        source.write_bytes(b"sample")
        addon = table_install.addon_dir(sv)
        addon.mkdir(parents=True)
        toc = addon / "ForeverProtLogger.toc"
        toc.write_text("\n".join(pair.TABLES))
        work = game / "inputs" / "auto"
        work.mkdir(parents=True)
        paths = dict(saved_variables=str(sv), combat_logs_dir=str(source.parent),
                     combat_log_archive=str(source.parent / "archive"))
        identity = dict(player="laptop", builder="desktop", code="version")
        builder = self.root / "desktop"

        def fake_checkout(root, sandbox):
            (sandbox / "config").mkdir(parents=True)
            (sandbox / "config" / "constants.yaml").write_text("paths: {}")

        def fake_run(sandbox, script, option, workers):
            self.assertEqual(workers, 16)
            cfg = json.loads((sandbox / "config" / "local.yaml").read_text())["paths"]
            self.assertEqual(Path(cfg["saved_variables"]).read_bytes(), b"fake")
            log = Path(cfg["combat_logs_dir"]) / source.name
            self.assertEqual(log.stat().st_mtime_ns, source.stat().st_mtime_ns)
            outputs = sandbox / "inputs" / "auto"
            if script == "fpl_refresh.py":
                self.assertEqual(option, "--no-deploy")
                for name in pair.TABLES:
                    (outputs / name).write_bytes(b"result")
            else:
                self.assertTrue(self.box.read("tables"))
                (outputs / "after-run.md").write_text("report")

        def tick(previous):
            return pair.player_tick(self.box, identity, paths, work, previous, lambda: None)

        job, _ = tick(None)
        with patch("pipeline.snapshot_archive.load", return_value={}), patch("pipeline.client_checks.refresh"):
            tick(job)
        with patch.object(pair, "checkout", fake_checkout), patch.object(pair, "run_step", fake_run):
            pair.builder_tick(self.box, identity, builder, 16, lambda: None)
            pair.builder_tick(self.box, identity, builder, 16, lambda: None)
        toc.write_text(pair.TABLES[0])
        with self.assertRaises(OSError):
            tick(job)
        self.assertFalse((work / pair.TABLES[0]).exists())
        self.assertFalse((work.parent / pair.TABLES[0]).exists())
        toc.write_text("\n".join(pair.TABLES))
        old = sv.stat()
        sv.write_bytes(b"new save")
        self.assertNotEqual(tick(job)[0], job)
        self.assertFalse((addon / pair.TABLES[0]).exists())
        import os
        sv.write_bytes(b"fake")
        os.utime(sv, ns=(old.st_atime_ns, old.st_mtime_ns))
        source.write_bytes(b"active log has grown")
        self.assertEqual(tick(job)[1], "Tables and reports received")
        self.assertEqual((work / "after-run.md").read_text(), "report")
        for name in pair.TABLES:
            self.assertEqual((addon / name).read_bytes(), b"result")
