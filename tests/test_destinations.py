"""pipeline/destinations.py and its use: a trial installation can't write into the PC's real game, and every process of an
installation resolves the same game folder. The processes are real, run from a copy of the code laid out as an installed
version; no test touches a real game folder, because a watcher here is always meant to refuse or gets one in the
temporary folder."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import destinations, locations, paired_build, service_health, table_install, version_marks, version_setup, versions

ROOT = Path(__file__).resolve().parents[1]
SHELL = shutil.which("powershell") or shutil.which("pwsh")
ADDON = Path("Interface", "AddOns", "ForeverProtLogger")
RESOLVE = """import json, sys
sys.path.insert(0, sys.argv[1])
from pipeline import combatlog_lines, fpl_common, pc_service, ready_check, table_install
from pipeline.paired_build import paths_for_player
print(json.dumps([str(table_install.addon_dir(sv)) for sv in (
    pc_service.saved_variables(), fpl_common.load_constants()["paths"]["saved_variables"],
    combatlog_lines.read_constants()["paths"]["saved_variables"], paths_for_player()["saved_variables"])]
    + [str(ready_check.watched_addon(None))]))
"""


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.trial, self.profile = self.tmp / "trial", self.tmp / "profile"
        self.home, self.base, self.game = self.trial / "home", self.trial / "service", self.trial / "game"
        self.code = self.base / "versions" / "0001-aaaaaaaaaaaa" / "code"
        (self.home / "inputs" / "auto").mkdir(parents=True)
        self.code.mkdir(parents=True)
        (self.code / locations.HOME_FILE).write_text(str(self.home), encoding="utf-8")
        (self.profile / "AppData" / "Local").mkdir(parents=True)     # else Windows PowerShell writes a cache into the checkout
        for patch in (mock.patch.object(locations, "HOME", self.home), mock.patch.object(locations, "CODE", self.code),
                      mock.patch.object(locations, "WORK", self.home / "inputs" / "auto"),
                      mock.patch.object(locations, "INPUTS", self.home / "inputs"),
                      mock.patch.object(os, "environ", {**os.environ, "USERPROFILE": str(self.profile)})):
            self.enterContext(patch)

    def record(self, addon=None, within=True, home=None):
        path = destinations.record_path(home or self.home)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"paths": {}, "addon": str(addon) if addon else None, "service": str(self.base),
                                    "within": [str(self.trial)] if within else None}), encoding="utf-8")

    def live(self, addon=True):
        """A real installation of this PC, beside the trial."""
        home, game = self.tmp / "live", self.tmp / "real game"
        (home / "inputs" / "paired").mkdir(parents=True)
        (home / "inputs" / "paired" / "settings.json").write_text(json.dumps({"folder": str(self.tmp / "shared")}))
        destinations.live_service().mkdir(parents=True)
        (destinations.live_service() / "settings.json").write_text(json.dumps({"home": str(home)}))
        if addon:
            self.record(game / ADDON, within=False, home=home)
        return game / ADDON


class Links(Folder):
    """Run the junction check separately on Windows when the sandbox cannot create one."""

    def test_a_link_that_leads_out_of_the_trial(self):
        self.record(self.game / ADDON)
        (self.tmp / "real game").mkdir()
        if os.name == "nt":                 # a junction needs no privilege
            subprocess.run(["cmd", "/c", "mklink", "/J", str(self.game), str(self.tmp / "real game")], check=True,
                           stdout=subprocess.DEVNULL)
        else:
            self.game.symlink_to(self.tmp / "real game")
        self.assertIn("outside this trial", destinations.problem(self.game / ADDON) or "allowed")


class Rules(Folder):
    def refused(self, text, **where):
        self.assertIn(text, destinations.problem(**where) or "allowed")

    def test_a_version_without_a_record_writes_nowhere(self):
        self.refused("no readable record", addon=self.game / ADDON)
        destinations.record_path(self.home).write_text("{", encoding="utf-8")
        self.refused("no readable record", addon=self.game / ADDON)

    def test_a_trial_writes_only_in_its_folder(self):
        self.record(self.game / ADDON)
        self.assertIsNone(destinations.problem(self.game / ADDON, self.trial / "shared"))
        self.refused("was set up for", addon=self.tmp / "real game" / ADDON)
        self.refused("outside this trial", shared=self.tmp / "shared")
        self.record()
        self.refused("outside this trial", addon=self.tmp / "real game" / ADDON)
        self.refused("outside this trial", addon=self.trial / ".." / "real game" / ADDON)
        self.refused("outside this trial", addon=Path(f"{self.trial}-2") / ADDON)

    def test_other_code_stays_out_of_the_real_installation(self):
        real = self.live()
        (self.code / locations.HOME_FILE).unlink()          # a plain checkout, which has no record
        self.refused("real installation", addon=real)
        self.refused("real installation", shared=self.tmp / "shared")
        self.assertIsNone(destinations.problem(self.game / ADDON, self.trial / "shared"))
        with mock.patch.object(locations, "HOME", self.tmp / "live"):
            self.assertIsNone(destinations.problem(real, self.tmp / "shared"))
        self.record(real, within=False)                     # nor does a record of its own open it
        self.refused("real installation", addon=real)

    def test_a_real_installation_without_a_record_is_not_guessed(self):
        self.live(addon=False)
        self.record(self.game / ADDON)
        self.refused("no readable record", addon=self.game / ADDON)

    def test_a_file_that_can_not_be_read_refuses(self):
        """Taken for a missing one, the real installation's settings would open its folders."""
        self.live()
        self.record(self.game / ADDON)
        mine = {"addon": self.game / ADDON, "shared": self.trial / "shared"}
        self.assertIsNone(destinations.problem(**mine))
        live = self.tmp / "live"
        paired = live / "inputs" / "paired" / "settings.json"
        for path in (destinations.record_path(self.home), destinations.live_service() / "settings.json",
                     destinations.record_path(live), paired):
            with self.subTest(path=path.relative_to(self.tmp)):
                text = path.read_bytes()
                path.unlink()
                path.mkdir()                                # refused like a file that another program holds
                self.refused("can't be read", **mine)
                path.rmdir()
                path.write_bytes(text)
        paired.write_text("{}", encoding="utf-8")
        self.refused("is damaged", **mine)

    def test_who_may_serve_a_folder(self):
        self.assertIn("no readable record", destinations.service_problem(self.base))
        self.record(self.game / ADDON, within=False)
        self.assertIn("must name the folder", destinations.service_problem(self.base))
        self.record(self.game / ADDON)
        self.assertIsNone(destinations.service_problem(self.base))
        self.assertIn("belongs to the service", destinations.service_problem(self.trial / "service2"))

    def test_damaged_trial_roots_never_allow_a_write(self):
        for bad in ("", [], {}, [""], ["."], [False], str(self.trial), [self.tmp.anchor]):
            with self.subTest(bad=bad):
                path = destinations.record_path(self.home)
                path.write_text(json.dumps(dict(addon=str(self.game / ADDON), within=bad)))
                self.assertIsNotNone(destinations.problem(self.game / ADDON))
                self.assertIsNotNone(destinations.problem(shared=self.tmp / "outside"))

    def test_a_missing_or_damaged_live_path_is_not_an_authorization(self):
        self.live()
        self.record()
        for addon in ("x", 1, True, "../elsewhere"):
            with self.subTest(addon=addon):
                destinations.record_path(self.tmp / "live").write_text(json.dumps(dict(addon=addon)))
                self.assertIsNotNone(destinations.problem(self.game / ADDON))

    def test_missing_trial_key_does_not_remove_the_boundary(self):
        path = destinations.record_path(self.home)
        path.write_text(json.dumps(dict(addon=str(self.game / ADDON), service=str(self.base))))
        self.refused("no readable record", shared=self.tmp / "outside")

    def test_checkout_and_version_never_both_own_the_results(self):
        work = self.home / "inputs" / "auto"
        for owner in (None, self.code.parent.name, "other"):
            publisher = work / locations.PUBLISHER
            if owner:
                publisher.write_text(owner)
            self.assertEqual(locations.publisher(self.home), owner is None)
            self.assertEqual(locations.publisher(self.code), owner == self.code.parent.name)
            stopped = work / locations.STOPPED
            stopped.touch()
            self.assertTrue(locations.publisher(self.home))
            self.assertFalse(locations.publisher(self.code))
            stopped.unlink()

    def test_invalid_home_must_not_start_an_empty_history(self):
        self.assertEqual(locations.home(self.code), self.home)
        for invalid in ("", ".", str(self.tmp / "missing")):
            (self.code / locations.HOME_FILE).write_text(invalid, encoding="utf-8")
            with self.assertRaises(OSError):
                locations.home(self.code)

    def test_every_writer_asks(self):
        self.record(self.trial / "other game" / ADDON)
        save = self.game / "WTF" / "Account" / "a" / "SavedVariables" / "ForeverProtLogger.lua"
        addon = self.game / ADDON
        addon.mkdir(parents=True)
        (addon / "ForeverProtLogger.toc").write_text(f"T.lua\n{service_health.FILE}\n", encoding="utf-8")
        table = self.home / "T.lua"
        table.write_text("new", encoding="utf-8")
        with mock.patch.object(locations, "publisher", return_value=True):
            ok, said = table_install.install_tables(save, [table])
        self.assertFalse(ok)
        self.assertIn("was set up for", said)
        with mock.patch.object(locations, "publisher", return_value=True), mock.patch("sys.stderr"):
            service_health.render(self.home / "inputs" / "auto", save)
        self.assertEqual([p.name for p in addon.iterdir()], ["ForeverProtLogger.toc"])
        config = self.home / "inputs" / "paired" / "settings.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"folder": str(self.tmp / "shared"), "key": "00" * 32, "role": "player",
                                      "player": "A", "builder": "B"}), encoding="utf-8")
        with mock.patch.object(os, "environ", {**os.environ, "COMPUTERNAME": "a"}), self.assertRaisesRegex(OSError, "outside this trial"):
            paired_build.watch(config, 0, lambda: "x")
        self.assertFalse((self.tmp / "shared").exists())


class Setup(Folder):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(locations, "CODE", self.home))      # the installer runs the checkout's scripts

    def settings(self, game):
        (self.home / "config").mkdir(exist_ok=True)
        (self.home / "config" / "local.yaml").write_text(json.dumps({"paths": {"forever_root": str(game)}}), encoding="utf-8")

    def refused(self, text, within):
        with self.assertRaisesRegex(versions.Failed, text):
            version_setup.record(self.home, self.base, within)
        self.assertFalse(destinations.record_path(self.home).exists())

    def test_a_trial_names_its_folder_and_stays_in_it(self):
        self.settings(self.game)
        self.refused("must name the folder", None)
        self.refused("outside this trial", self.base)
        self.settings(self.tmp / "real game")
        self.refused("outside this trial", self.trial)
        (self.home / "config" / "local.yaml").unlink()              # the default is the real game folder
        self.refused("outside this trial", self.trial)
        self.settings(self.game)
        self.assertEqual(json.loads(version_setup.record(self.home, self.base, self.trial)),
                         {"addon": str(self.game / ADDON), "service": str(self.base), "within": [str(self.trial)],
                          "paths": {"forever_root": str(self.game)}})

    def test_a_service_with_damaged_settings_stays_with_its_checkout(self):
        """Its finished versions say whose it is. Before the first service has started, no settings do."""
        self.settings(self.game)
        other = self.trial / "another checkout"
        (other / "inputs" / "auto").mkdir(parents=True)
        shutil.copytree(self.home / "config", other / "config")
        version_marks.put_mark(self.code.parent, "ready")
        unfinished = self.base / "versions" / "0002-bbbbbbbbbbbb" / "code"      # it names the folder of its tests
        unfinished.mkdir(parents=True)
        (unfinished / locations.HOME_FILE).write_text(str(other), encoding="utf-8")
        for text in (None, "", "{", "[]", "{}", '{"home": 5}', "\0" * 40):
            if text is not None:
                (self.base / versions.SETTINGS).write_text(text, encoding="utf-8")
            with self.subTest(text), mock.patch.object(version_setup, "verified"), \
                    mock.patch.object(versions, "git", return_value=versions.Run([], 0, "", "")):
                version_setup.record(self.home, self.base, self.trial)
                version_setup.returnable(self.home, self.base)
                if text is not None:
                    for part in (lambda: version_setup.record(other, self.base, self.trial),
                                 lambda: version_setup.returnable(other, self.base)):
                        with self.assertRaisesRegex(versions.Failed, "serves .*home"):
                            part()

    def test_a_return_needs_settings_that_the_checkout_can_use(self):
        """They also say where the checkout's own service may write. With damaged ones it would run and refresh nothing."""
        base = destinations.live_service()
        base.mkdir(parents=True)
        whole = {base / versions.SETTINGS: {"home": str(self.home)}, destinations.record_path(self.home): {
            "addon": str(self.game / ADDON), "service": str(base), "within": None, "paths": {"forever_root": str(self.game)}}}
        for damaged in (None, *whole):
            for path, data in whole.items():
                path.write_text("{" if path == damaged else json.dumps(data), encoding="utf-8")
            with self.subTest(damaged), mock.patch.object(version_setup, "verified"), \
                    mock.patch.object(versions, "git", return_value=versions.Run([], 0, "", "")):
                if damaged is None:
                    version_setup.returnable(self.home, base)
                else:
                    with self.assertRaisesRegex((versions.Failed, OSError), "Run tools/install-refresh-task.ps1 again|no readable record"):
                        version_setup.returnable(self.home, base)

    def test_a_trial_does_not_take_the_data_of_another_service(self):
        self.settings(self.game)
        destinations.record_path(self.home).write_bytes(version_setup.record(self.home, self.base, self.trial))
        with self.assertRaisesRegex(versions.Failed, "belongs to the service"):
            version_setup.record(self.home, self.trial / "service2", self.trial)


class Processes(Folder):
    """The real scripts in processes of their own."""

    def setUp(self):
        super().setUp()
        for name in ("pipeline", "model", "config", "addon", "tools"):
            shutil.copytree(ROOT / name, self.code / name, ignore=shutil.ignore_patterns("__pycache__", "local.yaml"))
        (self.home / "config").mkdir()
        (self.home / "config" / "local.yaml").write_text(json.dumps({"paths": {"forever_root": str(self.game)}}),
                                                         encoding="utf-8")

    def python(self, *args):
        return subprocess.run([sys.executable, *map(str, args)], cwd=self.code, env=dict(os.environ),
                              capture_output=True, text=True, timeout=60)

    def test_every_process_resolves_the_configured_game_folder(self):
        """With a game folder in local.yaml, load_constants() used the default one: the service copied the addon to the
        first and its watcher installed tables in the second."""
        missing = self.python("-c", RESOLVE, self.code)
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("installation.json", missing.stderr)
        destinations.record_path(self.home).write_bytes(version_setup.record(self.home, self.base, self.trial))
        done = self.python("-c", RESOLVE, self.code)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(set(json.loads(done.stdout)), {str(self.game / ADDON)})

    def test_an_edit_of_the_settings_waits_for_the_installer(self):
        """A new game folder whose setup fails leaves the installation able to work in the old one, also after a restart."""
        destinations.record_path(self.home).write_bytes(version_setup.record(self.home, self.base, self.trial))
        new = self.trial / "new game"
        (self.home / "config" / "local.yaml").write_text(json.dumps({"paths": {"forever_root": str(new)}, "compute": {"workers": 3}}))
        planned = self.trial / "next.json"
        planned.write_bytes(version_setup.record(self.home, self.base, self.trial))
        for env, game in (({}, self.game), ({locations.TRY_RECORD: str(planned)}, new)):
            with self.subTest(game=game), mock.patch.object(os, "environ", {**os.environ, **env}):
                done = self.python("-c", RESOLVE, self.code)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(set(json.loads(done.stdout)), {str(game / ADDON)})
                checked = self.python(self.code / "pipeline" / "fpl_refresh.py", "--check")
                self.assertNotIn("was set up for", checked.stdout)
        done = self.python("-c", "import sys; sys.path.insert(0, sys.argv[1]); from pipeline import game_paths; print(game_paths.workers())", self.code)
        self.assertEqual(done.stdout.strip(), "3", done.stderr)

    def test_a_watcher_led_elsewhere_ends_before_it_does_anything(self):
        self.record(self.trial / "other game" / ADDON)
        done = self.python(self.code / "pipeline" / "fpl_refresh.py", "--watch", "--interval", "0")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("was set up for", done.stderr)
        checked = self.python(self.code / "pipeline" / "fpl_refresh.py", "--check")
        self.assertEqual(checked.returncode, 1)
        self.assertIn("was set up for", checked.stdout)
        self.assertFalse(self.game.exists())

    @unittest.skipUnless(SHELL, "needs PowerShell")
    def test_deploy_keeps_to_the_same_rules(self):
        real = self.live()
        plain = self.code.parent / "plain"
        shutil.copytree(self.code, plain, ignore=shutil.ignore_patterns(locations.HOME_FILE))

        def deploy(code, *args):
            done = subprocess.run([SHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                   str(code / "tools" / "deploy.ps1"), *map(str, args)], capture_output=True, text=True,
                                  env=dict(os.environ), timeout=60)
            return done.returncode
        good = self.game / ADDON
        self.assertNotEqual(deploy(self.code, "-Destination", good), 0)         # no record
        for damaged in ("", "null", "{}"):
            destinations.record_path(self.home).write_text(damaged, encoding="utf-8")
            self.assertNotEqual(deploy(self.code, "-Destination", good), 0, damaged)
        self.record(good)
        (self.home / "inputs" / "auto" / locations.PUBLISHER).write_text(self.code.parent.name, encoding="utf-8")
        self.assertNotEqual(deploy(self.code), 0)
        for wrong in (real, self.trial / "other game" / ADDON):
            self.assertNotEqual(deploy(self.code, "-Destination", wrong), 0)
        self.assertNotEqual(deploy(plain, "-Destination", real), 0)
        self.assertFalse(good.exists() or real.exists())
        self.assertEqual(deploy(self.code, "-Destination", good), 0)
        self.assertTrue((good / "ForeverProtLogger.toc").exists())


if __name__ == "__main__":
    unittest.main()
