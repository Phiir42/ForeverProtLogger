"""Check installation records and destination rules in disposable folders."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from pipeline import destinations, locations, paired_build, service_health, table_install

ADDON = Path("Interface", "AddOns", "ForeverProtLogger")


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
        path.write_text(json.dumps({"addon": str(addon) if addon else None, "service": str(self.base),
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
