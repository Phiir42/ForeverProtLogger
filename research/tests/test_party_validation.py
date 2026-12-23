"""Synthetic pull summaries and log inventories. No local game data is needed."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from research import party_validation as pv


SESSION = "2026-11-07T11:00:00"
SECOND = "2026-11-07T12:00:00"
MISSING = "2026-11-07T13:00:00"
LOG = "WoWCombatLog-110726_110000.txt"
OTHER = "WoWCombatLog-110726_120000.txt"


def result(damage=10, seconds=5, spent=70):
    members = [dict(label="You", low=.8, taken=20, healed=5, dealt=100, died=False),
               dict(label="Likely healer", low=.9, taken=damage, healed=2, dealt=12, died=False)]
    return dict(status="clear", seconds=seconds, kill_times=[2, seconds], kills=2, group_damage=damage,
                deaths=0, off_tank_swings=1, healer_spent=spent, healer_offense_spent=10, healer_attacks=2,
                members=members, redirects=0, extra_swings=0, healer_cast_conflicts=1, healer_cost_unknown=0)


def pull(index=1, zone="Maraudon"):
    return dict(index=index, start=f"2026-11-07T11:01:{index:02}.000", zone=zone, seconds=4, enemies=2,
                observed=result(), model=result(14, 7, 75), replay=result(11, 5.5, 72), alternative=result(8, 6, 80),
                warnings=[], dynamic_reason=None, group_delta_range=None)


def history_row(row):
    return {k: row[k] for k in ("index", "start", "zone")}


def deaths(case, *labels):
    for member in case["members"]:
        if member["label"] in labels:
            member.update(low=0, died=True)
    case["deaths"] = len(labels)


class PartySummary(unittest.TestCase):
    def test_equal_death_totals_can_hide_a_different_player_dying(self):
        row = pull()
        for key in pv.CASES:
            row[key].update(status="window", seconds=None, kill_times=[])
            row[key]["members"].extend(dict(label=name, low=.5, died=False) for name in ("Member 1", "Member 2"))
        deaths(row["observed"], "You", "Member 1")
        deaths(row["model"], "You", "Member 2")
        row["model"]["members"].reverse()
        stats = pv.summary([row])
        self.assertEqual(stats["metrics"]["deaths"]["mae"], 0)
        self.assertEqual(stats["death_outcomes"], {
            "all": dict(n=4, matched=1, false=1, missed=1, neither=1),
            "tank": dict(n=1, matched=1, false=0, missed=0, neither=0),
            "healer": dict(n=1, matched=0, false=0, missed=0, neither=1),
            "other": dict(n=2, matched=0, false=1, missed=1, neither=0),
        })

    def test_deaths_match_only_in_the_same_pull_and_include_wipes(self):
        wipe, other, excluded = pull(), pull(2), pull(3)
        wipe["model"].update(status="wipe", kills=0, kill_times=[None, None])
        deaths(wipe["model"], "You", "Likely healer")
        deaths(wipe["observed"], "Likely healer")
        deaths(other["observed"], "You", "Likely healer")
        excluded.update(model=None, replay=None, alternative=None, warnings=["Unpaired."])
        outcomes = pv.summary([wipe, other, excluded])["death_outcomes"]
        self.assertEqual(outcomes["tank"], dict(n=2, matched=0, false=1, missed=1, neither=0))
        self.assertEqual(outcomes["healer"], dict(n=2, matched=1, false=0, missed=1, neither=0))
        self.assertEqual(outcomes["all"], dict(n=4, matched=1, false=1, missed=2, neither=0))
        self.assertEqual(outcomes["other"]["n"], 0)

    def test_absent_player_or_missing_death_flag_does_not_count_as_survival(self):
        row = pull()
        row["observed"]["members"][0]["died"] = None
        row["model"]["members"][1].pop("died")
        row["observed"]["members"].append(dict(label="Member 1", low=0, died=True))
        self.assertEqual(pv.summary([row])["death_outcomes"]["all"]["n"], 0)

    def test_recovery_on_same_clears_and_baseline_errors(self):
        clear, timeout, wipe = pull(), pull(2), pull(3)
        clear["replay"]["members"][0]["low"] = .6
        clear["alternative"].update(redirects=1, healer_cast_conflicts=0)
        timeout["alternative"].update(status="unfinished", seconds=None, kills=1, kill_times=[3, None])
        timeout["model"].update(group_damage=6)
        wipe["model"].update(status="wipe", deaths=2, kills=0, kill_times=[None, None])
        stats = pv.summary([clear, timeout, wipe])
        self.assertEqual((stats["paired"], stats["dynamic"], stats["complete"]), (3, 3, 2))
        self.assertEqual(stats["status"]["model"], {"clear": 2, "wipe": 1})
        self.assertEqual(stats["status"]["replay"], {"clear": 3})
        self.assertEqual(stats["status"]["alternative"], {"clear": 2, "unfinished": 1})
        metrics = stats["metrics"]
        self.assertEqual(metrics["seconds"]["n"], 2)
        self.assertEqual(metrics["kill_seconds"]["n"], 4)
        self.assertEqual(metrics["deaths"]["model"], 2)
        self.assertEqual(stats["switch_metrics"]["kills"]["alternative"], 5)
        self.assertEqual(stats["switch_metrics"]["kill_seconds"]["n"], 5)
        self.assertEqual(metrics["group_damage"]["mae"], 4)
        self.assertAlmostEqual(metrics["group_damage"]["bias"], 4 / 3)
        self.assertEqual(stats["baseline_metrics"]["seconds"]["n"], 2)
        self.assertEqual(stats["baseline_metrics"]["seconds"]["mae"], 2)
        # The switch is compared with the replay on pulls both cleared, whatever the forecast did.
        complete = stats["complete_metrics"]
        self.assertNotIn("model", complete["seconds"])
        self.assertEqual(complete["group_damage"]["delta"], -6)
        self.assertEqual(complete["group_damage"]["mae"], 1)
        self.assertEqual(complete["tank_low_pct"]["mae"], 10)
        self.assertEqual(complete["healer_spent"]["delta"], 16)
        self.assertEqual(complete["healer_attacks"]["n"], 2)
        self.assertEqual(stats["diagnostics"]["healer_cast_conflicts"]["model"], 3)
        self.assertEqual(stats["diagnostics"]["redirects"]["alternative"], 1)

    def test_missing_measurements_have_their_own_denominator(self):
        row, other = pull(), pull(2)
        row["observed"]["healer_spent"] = None
        row["observed"]["members"][1]["low"] = None
        row["model"]["members"].reverse()
        other["observed"]["healer_spent"] = 0
        metrics = pv.summary([row, other])["metrics"]
        self.assertEqual(metrics["healer_spent"]["n"], 1)
        self.assertEqual(metrics["healer_spent"]["observed"], 0)
        self.assertEqual(metrics["healer_spent"]["mae"], 75)
        self.assertEqual(metrics["member_low_pct"]["n"], 3)
        self.assertEqual(metrics["healer_low_pct"]["n"], 1)
        self.assertEqual(metrics["group_low_pct"]["n"], 1)
        self.assertEqual(metrics["tank_low_pct"]["mae"], 0)
        self.assertEqual(metrics["healer_left"]["n"], 0)
        self.assertIsNone(metrics["healer_left"]["mae"])

    def test_solo_and_exclusions_stay_in_coverage(self):
        solo, excluded, fallback = pull(), pull(2), pull(3)
        solo["observed"]["members"].pop()
        for row, warnings in ((solo, ["No party."]), (excluded, ["Capped.", "Missing health."])):
            row.update(model=None, replay=None, alternative=None, warnings=warnings)
        fallback.update(dynamic_reason="No killing hit.")
        for case in pv.CASES:
            fallback[case].update(status="window", seconds=None, kill_times=[])
        stats = pv.summary([solo, excluded, fallback])
        self.assertEqual((stats["pulls"], stats["party"], stats["paired"]), (3, 2, 1))
        self.assertEqual(stats["exclusions"], {"No party.": 1, "Missing health.": 1})
        self.assertEqual(stats["dynamic_reasons"], {"No killing hit.": 1})
        self.assertEqual(stats["dynamic"], 0)
        self.assertEqual(stats["complete"], 0)
        self.assertEqual(stats["metrics"]["seconds"]["n"], 0)
        self.assertEqual(stats["metrics"]["group_damage"]["n"], 1)


class Corpus(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.logs = self.root / "Logs"
        self.archive = self.logs / "warcraftlogsarchive"
        self.archive.mkdir(parents=True)
        config = self.root / "config"
        config.mkdir()
        (config / "local.yaml").write_text(json.dumps(dict(paths=dict(forever_root=self.root.as_posix()),
                                                         character=dict(guid="Unpublished"))), encoding="utf-8")
        self.history = self.root / "inputs/auto/dungeon-history.json"
        self.history.parent.mkdir(parents=True)
        self.out = self.root / "inputs/local-comparisons/study/validation.json"

    def run_cli(self, logs):
        def rows(path, consts):
            self.assertEqual(consts["character"]["guid"], "Unpublished")
            values = logs[Path(path).name]
            if isinstance(values, BaseException):
                raise values
            return iter(values)

        output = StringIO()
        with patch.object(pv.party_sim, "viewer_rows", side_effect=rows), redirect_stdout(output):
            pv.main(["--root", str(self.root), "--out", str(self.out), "--workers", "1"])
        public = json.loads(output.getvalue())
        report = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertNotIn("Unpublished", json.dumps(report))
        for private in (SESSION, "Maraudon", "runs", "secret"):
            self.assertNotIn(f'"{private}"', output.getvalue())
        for key in ("coverage", "overall", "dungeon"):
            self.assertEqual(public[key], report[key])
        return report

    def test_overlap_partial_archives_and_history_only_sessions(self):
        (self.logs / LOG).write_text("current")
        (self.archive / ("Archive-" + LOG)).write_text("archive copy with another pull")
        (self.archive / OTHER).write_text("outside")
        history = {SESSION: dict(rows=[history_row(pull()), history_row(pull(2)), history_row(pull(6))]),
                   SECOND: dict(rows=[]), MISSING: dict(rows=[history_row(pull(7))])}
        self.history.write_text(json.dumps(dict(version=3, guid="Unpublished", sessions=history)))
        data = self.run_cli({LOG: [pull()], "Archive-" + LOG: [pull(), pull(2), pull(3, None)],
                             OTHER: [pull(), pull(4, "Forest")]})
        coverage = data["coverage"]
        self.assertEqual((coverage["files"], coverage["sessions"], coverage["duplicate_pulls"]), (3, 2, 2))
        self.assertEqual((coverage["history_sessions"], coverage["history_missing_sessions"]), (3, 1))
        self.assertEqual((coverage["history_rows"], coverage["history_matched"], coverage["history_paired"]), (4, 2, 2))
        self.assertEqual(data["overall"]["pulls"], 4)
        self.assertEqual(data["dungeon"]["pulls"], 2)
        self.assertEqual(coverage["unknown_zone"], 1)
        self.assertEqual((coverage["history_unmatched"], coverage["history_unpaired"]), (2, 0))
        self.assertEqual((coverage["outside_dungeon"], coverage["native_only_runs"]), (1, 2))
        self.assertEqual((coverage["history_runs"], coverage["history_missing_runs"]), (2, 1))
        self.assertEqual((coverage["paired_runs"], coverage["dungeon_paired_runs"]), (3, 1))
        self.assertEqual((coverage["complete_runs"], coverage["dungeon_complete_runs"]), (3, 1))
        runs = {(r["session"], r["zone"]): r for r in data["runs"]}
        self.assertEqual(len(runs), 4)
        self.assertEqual(runs[SESSION, "Maraudon"]["missing_indices"], [6])
        self.assertEqual(runs[SESSION, "Maraudon"]["paired"], 2)
        self.assertEqual(runs[MISSING, "Maraudon"]["paired"], 0)
        self.assertEqual(runs[MISSING, "Maraudon"]["missing_indices"], [7])
        self.assertEqual(data["overall"]["death_outcomes"]["all"]["neither"], 8)
        self.assertEqual(data["dungeon"]["death_outcomes"]["all"]["neither"], 4)
        self.assertEqual(runs[SESSION, "Maraudon"]["death_outcomes"]["all"]["neither"], 4)
        self.assertEqual(runs[MISSING, "Maraudon"]["death_outcomes"]["all"]["n"], 0)

    def test_bad_header_or_missing_history_does_not_hide_other_logs(self):
        (self.logs / LOG).touch()
        (self.archive / OTHER).touch()
        data = self.run_cli({LOG: SystemExit("Unsupported log header secret"), OTHER: [pull()]})
        self.assertEqual(data["coverage"]["history"], "missing")
        self.assertEqual(data["coverage"]["unsupported"], 1)
        self.assertEqual(data["overall"]["paired"], 1)
        self.assertNotIn("secret", json.dumps(data))

    def test_log_changed_while_reading_and_history_only_empty_session(self):
        path = self.logs / LOG
        path.touch()
        history = {SESSION: dict(rows=[history_row(pull())]), MISSING: dict(rows=[])}
        self.history.write_text(json.dumps(dict(version=3, guid="Unpublished", sessions=history)))

        def changing():
            yield pull()
            path.write_text("more combat")

        data = self.run_cli({LOG: changing()})
        self.assertEqual(data["coverage"]["issues"], {"changed": 1, "missing log": 1})
        self.assertEqual(data["coverage"]["history_rows"], 1)
        self.assertEqual(data["coverage"]["history_matched"], 0)
        self.assertEqual(data["overall"]["pulls"], 0)

    def test_duplicate_with_longer_window_replaces_partial_copy(self):
        (self.logs / LOG).touch()
        (self.archive / ("Archive-" + LOG)).touch()
        longer = dict(pull(), seconds=10, model=result(75))
        data = self.run_cli({LOG: [pull()], "Archive-" + LOG: [longer]})
        self.assertEqual(data["coverage"]["duplicate_pulls"], 1)
        self.assertEqual(data["overall"]["metrics"]["group_damage"]["model"], 75)

    def test_wrong_history_ignored_empty_session_reported(self):
        self.history.write_text(json.dumps(dict(version=3, guid="Other", sessions={MISSING: dict(rows=[])})))
        (self.logs / LOG).touch()
        data = self.run_cli({LOG: []})
        self.assertEqual(data["coverage"]["history"], "different character")
        self.assertEqual(data["coverage"]["history_sessions"], 0)
        self.assertEqual(data["coverage"]["empty"], 1)
        self.assertEqual(data["overall"]["pulls"], 0)

    def test_every_other_log_file_is_held_out_even_when_a_file_adds_no_pull(self):
        first, second, third = pull(), pull(2), pull(3)
        second["model"].update(group_damage=30)
        deaths(third["model"], "You")
        logs = {LOG: [first], "WoWCombatLog-110726_113000.txt": [pull()], OTHER: [second],
                "WoWCombatLog-110726_120500.txt": [], "WoWCombatLog-110726_121000.txt": [],
                "WoWCombatLog-110726_130000.txt": [third]}
        for name in logs:
            (self.logs / name).touch()
        history = {"2026-11-07T09:00:00": dict(rows=[history_row(pull(7))])}
        self.history.write_text(json.dumps(dict(version=3, guid="Unpublished", sessions=history)))
        report = self.run_cli(logs)
        # A report from before the replay had its own trial scores the same pulls the same way.
        for run in report["runs"]:
            run.pop("switch_metrics")
            for value in run["metrics"].values():
                value.update(alternative=5, delta=0)
        self.out.write_text(json.dumps(report), encoding="utf-8")
        output = StringIO()
        with redirect_stdout(output):
            pv.main(["--root", str(self.root), "--halves", str(self.out)])
        development, held = (json.loads(output.getvalue())[name] for name in pv.HALVES)
        self.assertEqual((development["pulls"], held["pulls"]), (2, 1))
        damage = development["metrics"]["group_damage"]
        self.assertEqual((damage["n"], damage["observed"], damage["model"], damage["bias"], damage["mae"]),
                         (2, 20, 44, 12, 12))
        self.assertEqual(development["death_outcomes"]["all"], dict(n=4, matched=0, false=0, missed=0, neither=4))
        self.assertEqual(held["death_outcomes"]["tank"]["false"], 1)
        self.assertEqual(held["metrics"]["deaths"]["mae"], 1)
        self.assertEqual(held["diagnostics"]["healer_cast_conflicts"]["model"], 1)
