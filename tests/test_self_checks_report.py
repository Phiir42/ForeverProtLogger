"""pipeline/self_checks.py: the PC's comparison of the addon's self-check rows with the installed addon."""

import tempfile
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import client_checks as sc

INSTALLED = dict(version="0.5.112", rotation_data=216, gear_scores=216, advice=None)


def results(db, recorder=None, installed=INSTALLED):
    return {name: (result, detail) for name, result, detail in sc.checks(db, recorder or {}, installed)}


READS = dict(aura_plain=3, aura_hidden=0, party_plain=2, party_hidden=0, ladder_hidden=0, ladder_checked=1,
             ladder_bad=0, move_events=4)
CLEAN_GAP = dict(pulls=[dict(start=1, recovery=dict(v=1, why="pull", mana="0 3;2 4", reads=READS,
                                                     auras="0 1135 drink 0 30 30 finished 83", ticks="1 2"))])


class RecoveryChecks(unittest.TestCase):
    def test_no_record_is_no_data(self):
        self.assertEqual(sc.recovery_checks({"pulls": [{"start": 1}]}), [("Between-pull records", "no data",
                                                                           "no gap recorded yet (0.5.155 on)")])

    def test_hidden_answers_and_out_of_order_rungs_fail(self):
        reads = dict(READS, aura_plain=0, aura_hidden=2, ladder_bad=1, party_plain=0, party_hidden=3)
        out = {n: r for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": {"why": "left", "mana": "0 1",
                                                                                "reads": reads}}]})}
        self.assertEqual(out, {"Between-pull records": "pass", "Your auras readable between pulls": "fail",
                               "Mana ladder between pulls": "fail", "Moving events between pulls": "pass",
                               "Party auras readable between pulls": "fail", "Power updates while drinking": "no data"})

    def test_a_ladder_never_read_fails_when_hidden_and_waits_when_absent(self):
        hidden = dict(READS, ladder_hidden=5)
        out = {n: r for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": {"mana": "", "reads": hidden}}]})}
        self.assertEqual(out["Mana ladder between pulls"], "fail")
        out = {n: r for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": {"mana": "", "reads": READS}}]})}
        self.assertEqual(out["Mana ladder between pulls"], "no data")


    def test_power_updates_while_drinking(self):
        drink = {"auras": "0 1135 drink 1 30 31 finished 83", "reads": READS}
        out = dict((n, r) for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": dict(drink, ticks="2 4 6")}]}))
        self.assertEqual(out["Power updates while drinking"], "pass")
        out = dict((n, r) for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": dict(drink, ticks="")}]}))
        self.assertEqual(out["Power updates while drinking"], "fail")
        out = dict((n, r) for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": {"auras": "1 1135 drink 1 30 31 "
                                                                                              "finished ?"}}]}))
        self.assertEqual(out["Power updates while drinking"], "no data")

    def test_damaged_records_never_raise(self):
        session = dict(version="0.5.155", view=True, ended=1, blocked=0, errors=0)
        for rec in ({"reads": [123]}, {"reads": "x"}, {"reads": {"aura_plain": [1], "ladder_bad": {}}},
                    {"why": [1], "mana": {}, "reads": None}):
            out = {n: r for n, r, _ in sc.recovery_checks({"pulls": [{"recovery": rec}]})}
            self.assertEqual(out["Between-pull records"], "pass", rec)
            sc.checks(dict(self_checks=dict(sessions=[session])), {"pulls": [{"recovery": rec}]}, INSTALLED)

    def test_the_refresh_path_survives_a_damaged_record(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        session = dict(version="0.5.155", view=True, ended=1, blocked=0, errors=0)
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(sc, "rotation_db", return_value=dict(self_checks=dict(sessions=[session]))), \
                mock.patch.object(sc, "installed_state", return_value=INSTALLED):
            out = Path(d) / "in-game-checks.md"
            results = sc.refresh("sv", Path(d), out, {"pulls": [{"recovery": {"reads": [123]}}]})
            self.assertTrue(out.exists())
            self.assertIn("Between-pull records", [n for n, _, _ in results])


class CueChecks(unittest.TestCase):
    def test_a_status_that_names_everyone_fails_and_a_seal_shown_only_in_the_pull_does_not_count(self):
        rows = [dict(seal="none", cues={"next Seal of Fury": "0.3 5"}, holders=dict(held=9, loose=1, both=8, none=1)),
                dict(seal="Seal of Fury", cues={"next Seal of Fury": "-9 -5"})]
        out = {n: (r, d) for n, r, d in sc.cue_checks(dict(cues=dict(dungeon=rows)))}
        self.assertIn("1 of 2 dungeon pulls began without a seal; a seal icon had been up before 0",
                      out["Seal before dungeon pulls"][1])
        self.assertEqual(out["Enemy's holder readable in dungeons"],
                         ("fail", "9 on you, 1 not on you, 0 on a party member only, 8 on both, 1 unanswered, 0 hidden"))

    def test_damaged_rows_never_raise(self):
        for cues in (5, dict(dungeon=3), dict(dungeon=[7, dict(seal="none", cues=[1], holders="x")]),
                     dict(world=[dict(cues={1: 2})])):
            sc.cue_checks(dict(cues=cues))


class Checks(unittest.TestCase):
    def test_no_session_is_no_data(self):
        self.assertEqual(sc.checks({}, {}, INSTALLED)[0][1], "no data")

    def test_a_clean_session_and_pulls_pass(self):
        session = dict(version="0.5.112", rotation_data=216, gear_scores=216, view=True, ended=1, blocked=0, errors=0,
                       worn_reads=dict(item=17, empty=1, open=0))
        pull = dict(check=dict(refreshes=40, ms=20.0, max_ms=2.5, glow_checked=10, glow_wrong=0), instance="party",
                    opener=dict(advice="Crusader 1-4, Fury 5+", seal="Seal of the Crusader"))
        cues = dict(dungeon=[dict(seal="none", cues={"next Seal of Fury": "-9 0.2"},
                                  holders=dict(held=4, loose=1, party=1))])
        out = results(dict(self_checks=dict(sessions=[session]), pulls=[pull, {"start": 1}], cues=cues),
                      recorder=CLEAN_GAP)
        self.assertTrue(all(r == "pass" for r, _ in out.values()), out)
        self.assertIn("mean 0.50 ms, longest 2.50 ms", out["Panel refresh under one frame"][1])
        self.assertNotIn("AdviceData.lua loaded", out)
        self.assertEqual(out["Crusader advice before dungeon pulls"][1],
                         "shown before 1 of 1 dungeon pulls, 1 opened with it; latest: Crusader 1-4, Fury 5+")

    def test_failures_name_what_differed(self):
        session = dict(version="0.5.111", rotation_data=210, gear_scores=216, view=False, view_error="boom", ended=1,
                       blocked=2, blocked_first=["Rotation -> TargetUnit()"], errors=1)
        pull = dict(error="bad index", check=dict(refreshes=4, ms=80.0, max_ms=40.0, glow_checked=3, glow_wrong=1,
                                                  wrong="Holy Shield in slot 1 highlighted for Consecration"))
        recorder = dict(errors=[dict(where="ADDON_LOADED", msg="attempt to index nil")])
        out = results(dict(self_checks=dict(sessions=[session]), pulls=[pull]), recorder)
        self.assertEqual(out["Installed addon loaded"], ("fail", "loaded 0.5.111, installed 0.5.112"))
        self.assertEqual(out["RotationData.lua loaded"][0], "fail")
        self.assertEqual(out["Styled panel attached"], ("fail", "boom"))
        self.assertIn("TargetUnit()", out["No action blocked by the client"][1])
        self.assertIn("attempt to index nil", out["No Lua error in the addon"][1])
        self.assertEqual(out["Panel ran every pull without an error"][0], "fail")
        self.assertEqual(out["Panel refresh under one frame"][0], "fail")
        self.assertIn("Holy Shield in slot 1", out["Highlight on the right button"][1])


    def test_a_file_installed_after_the_session_began_waits(self):
        session = dict(time=1000, version="0.5.112", rotation_data=210, gear_scores=210, view=True)
        installed = dict(INSTALLED, installed_at=dict(version=900, rotation_data=1500, gear_scores=900))
        out = results(dict(self_checks=dict(sessions=[session])), installed=installed)
        self.assertEqual(out["Installed addon loaded"][0], "pass")
        self.assertEqual(out["RotationData.lua loaded"][0], "waiting")
        self.assertIn("/reload", out["RotationData.lua loaded"][1])
        # Installed before the session began and still not loaded: the client did not load it.
        self.assertEqual(out["ItemScoreData.lua loaded"][0], "fail")

    def test_builds_that_share_a_version_are_told_apart(self):
        # Lua changes join one version until it is loaded in game, so the version alone no longer names the build.
        stamped = dict(INSTALLED, build="bbbbbbbbbbbb", installed_at=dict(version=900))
        older = dict(time=1000, version="0.5.112", build="aaaaaaaaaaaa", rotation_data=216, gear_scores=216, view=True)
        out = results(dict(self_checks=dict(sessions=[older])), installed=stamped)
        self.assertEqual(out["Installed addon loaded"],
                         ("fail", "loaded 0.5.112 build aaaaaaaaaaaa, installed 0.5.112 build bbbbbbbbbbbb"))
        unstamped_row = dict(older, build=None)
        self.assertEqual(results(dict(self_checks=dict(sessions=[unstamped_row])), installed=stamped)
                         ["Installed addon loaded"][0], "fail")
        same = dict(older, build="bbbbbbbbbbbb")
        self.assertEqual(results(dict(self_checks=dict(sessions=[same])), installed=stamped)
                         ["Installed addon loaded"], ("pass", "loaded 0.5.112 build bbbbbbbbbbbb"))
        # an installed copy without a build line compares the version only, as before
        self.assertEqual(results(dict(self_checks=dict(sessions=[older])))["Installed addon loaded"][0], "pass")


class VersionLoaded(unittest.TestCase):
    def test_says_whether_the_version_was_loaded_in_game(self):
        sessions = [dict(time=1000, version="0.5.111"), dict(time=2000, version="0.5.112", build="aaaaaaaaaaaa"),
                    dict(time=3000, version="0.5.112", build="bbbbbbbbbbbb")]
        line = sc.version_loaded(sessions, "0.5.112")
        self.assertIn("Addon 0.5.112 was loaded in game, first recorded on ", line)
        self.assertIn("(build aaaaaaaaaaaa): the next change to the addon's Lua raises the version.", line)
        self.assertIn("has not been loaded in game yet", sc.version_loaded(sessions, "0.5.113"))
        self.assertIn("unknown", sc.version_loaded(sessions, None))


class Files(unittest.TestCase):
    def test_generated_tables_use_quoted_keys(self):
        from pipeline.generated import lua
        with tempfile.TemporaryDirectory() as tmp:
            for key, name in sc.TABLES:
                (Path(tmp) / name).write_text("Table = " + lua(dict(snapshot_id=249)), encoding="utf-8")
                self.assertEqual(sc.installed_state(tmp)[key], 249)

    def test_reads_the_save_and_the_installed_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            addon = tmp / "ForeverProtLogger"
            addon.mkdir()
            (addon / "ForeverProtLogger.toc").write_text("## Title: x\n## Version: 0.5.112\n## X-Build: 0123456789ab\n"
                                                         "A.lua\n", encoding="utf-8")
            (addon / "RotationData.lua").write_text("FPLRotationData = {snapshot_id=216}\n", encoding="utf-8")
            sv = tmp / "ForeverProtLogger.lua"
            sv.write_text('ForeverProtLoggerDB = {["errors"] = {}}\nFPLRotationDB = {["self_checks"] = {["sessions"] = '
                          '{{["time"] = 1000, ["version"] = "0.5.112", ["build"] = "0123456789ab", '
                          '["rotation_data"] = 216, ["view"] = true}}}}\n', encoding="utf-8")
            out = tmp / "in-game-checks.md"
            found = {name: result for name, result, _ in sc.refresh(sv, addon, out)}
            self.assertEqual(found["Installed addon loaded"], "pass")
            self.assertEqual(found["RotationData.lua loaded"], "pass")
            text = out.read_text(encoding="utf-8")
            self.assertIn("| Installed addon loaded | pass | loaded 0.5.112 build 0123456789ab |", text)
            self.assertIn("Addon 0.5.112 was loaded in game, first recorded", text)


if __name__ == "__main__":
    unittest.main()
