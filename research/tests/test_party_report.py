"""Check the local HTML on synthetic validation results."""
import json
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
from research import party_report


def example():
    metric = dict(n=2, observed=12, model=16, mae=2.5, alternative=9999, delta=9983)
    complete = dict(n=1, observed=4, replay=7, alternative=5, delta=-2, mae=3)
    summary = dict(pulls=4, paired=3, dynamic=2, complete=1, changed_complete=1,
                   metrics=dict(group_damage=metric, healer_spent=dict(n=0)),
                   baseline_metrics=dict(seconds=dict(metric, observed=25, model=21, mae=2)),
                   complete_metrics=dict(seconds=complete, group_damage=complete))
    single = dict(summary, zone="Caverns", session="2026-01-01T15:22:33", dungeon=True, history_rows=3,
                  history_matched=2, history_paired=1)
    missing = dict(zone="Old tower", session="2026-01-02T10:03:03", dungeon=True,
                   history_rows=2, history_matched=0, paired=0, pulls=0, complete=0)
    return dict(coverage=dict(history="loaded", history_rows=5, history_matched=2), dungeon=summary,
                runs=[single, missing, dict(missing, dungeon=False, zone=None)], secret="not exported")


class Report(unittest.TestCase):
    def test_death_matches_by_role_and_errors_per_run(self):
        data = example()
        deaths = dict(n=3, observed=2, model=3, mae=1 / 3)
        counts = dict(all=dict(n=8, matched=1, false=2, missed=1, neither=4),
                      tank=dict(n=3, matched=1, false=0, missed=0, neither=2),
                      healer=dict(n=3, matched=0, false=1, missed=0, neither=2),
                      other=dict(n=2, matched=0, false=1, missed=1, neither=0))
        data["overall"] = dict(metrics=dict(deaths=deaths), death_outcomes=counts)
        run = data["runs"][0]
        run["metrics"]["deaths"] = dict(n=2, observed=1, model=1, mae=0)
        run["death_outcomes"] = dict(all=dict(n=4, matched=0, false=1, missed=1, neither=2))
        html = party_report.render(data)
        intro, table = html.split("Run comparison")
        for name in ("Matched deaths", "False deaths", "Missed deaths", "No death in either"):
            self.assertIn(name, intro)
        for role, values in (("All players", [1, 2, 1, 4]), ("You", [1, 0, 0, 2]),
                             ("Likely healer", [0, 1, 0, 2]), ("Other players", [0, 1, 1, 0])):
            cells = "".join(f"<td>{value}</td>" for value in values)
            self.assertIn(f"{role}</th>{cells}", intro)
        self.assertIn("1 / 1<span>1 false · 1 missed", table)
        self.assertIn('querySelectorAll("#runs tbody tr")', html)

    def test_survival_uses_every_paired_pull_before_run_filters(self):
        data = example()
        deaths = dict(n=11, observed=2, model=7, alternative=9999, mae=7 / 11)
        conflicts = dict(n=8, model=21, alternative=9999)
        data["overall"] = dict(metrics=dict(deaths=deaths, tank_low_pct=dict(n=10, mae=8.625)),
                               diagnostics=dict(healer_cast_conflicts=conflicts),
                               status=dict(model=dict(clear=5, unfinished=2, wipe=1, window=3)))
        data["runs"][0]["metrics"]["deaths"] = dict(n=3, observed=0, model=2, mae=2 / 3)
        html = party_report.render(data)
        intro, table = html.split("Run comparison")
        for text in ("11 paired pulls", "2</strong>Recorded deaths", "7</strong>Forecast deaths",
                     "0.636", "8.62", "10 pulls", "2 unfinished", "1 wipe", "3 fixed windows",
                     "21 cast conflicts", "8 pulls"):
            self.assertIn(text, intro)
        self.assertIn("0 / 2", table)
        self.assertNotIn("9999", html)
        self.assertNotIn("9,999", html)

    def test_zero_deaths_are_known_and_missing_diagnostics_are_omitted(self):
        data = example()
        data["overall"] = dict(metrics=dict(deaths=dict(n=4, observed=0, model=0, mae=0)),
                               diagnostics=dict(healer_cast_conflicts=dict(n=0, model=None)))
        html = party_report.render(data)
        self.assertIn("0</strong>Recorded deaths", html)
        self.assertIn("0</strong>Forecast deaths", html)
        self.assertNotIn("Matched deaths", html)
        self.assertNotIn("0 false", html)
        self.assertNotIn("cast conflicts", html)
        self.assertNotIn("None", html)

    def test_show_means_and_switch_only_on_shared_clears(self):
        html = party_report.render(example())
        self.assertIn("Caverns", html)
        self.assertIn("2026-01-01 15:22:33", html)
        self.assertIn("Old tower", html)
        self.assertIn("Unknown zone", html)
        self.assertIn("2 / 3", html)
        self.assertIn("6.0", html)
        self.assertIn("8.0", html)
        self.assertIn("2.5", html)
        self.assertIn("12.50", html)
        self.assertIn("10.50", html)
        self.assertIn("-2.00", html)
        self.assertNotIn("9,999", html)
        self.assertNotIn("4,999", html)
        self.assertNotIn("not exported", html)
        self.assertIn('id="scope"', html)
        self.assertIn('id="sample"', html)
        self.assertIn('id="search"', html)

    def test_a_file_without_a_replay_shows_no_switch(self):
        data = example()
        old = dict(n=1, observed=4, model=7, alternative=5, delta=-2, mae=3)
        data["runs"][0]["complete_metrics"] = dict(seconds=old, group_damage=old)
        html = party_report.render(data)
        self.assertIn("2.5", html)
        self.assertNotIn("-2.00", html)
        self.assertEqual(html.count('<td class="alternative">—</td>'), 9)

    def test_no_results_and_missing_mana(self):
        html = party_report.render(dict(coverage={}, dungeon={}, runs=[]))
        self.assertIn("No runs", html)
        self.assertNotIn("None", html)
        data = example()
        data["runs"][0]["metrics"]["healer_spent"] = dict(n=1, observed=0, model=0, mae=0)
        self.assertIn("0.0", party_report.render(data))

    def test_local_cli_and_escaped_labels(self):
        data = example()
        unsafe = '</script><img src=x onerror="alert(1)">'
        data["runs"][0].update(zone=unsafe, session=unsafe)
        data["dungeon"]["exclusions"] = {unsafe: 1}
        with tempfile.TemporaryDirectory() as d:
            source, output = Path(d) / "validation.json", Path(d) / "report.html"
            source.write_text(json.dumps(data), encoding="utf-8")
            party_report.main([str(source), "--out", str(output)])
            html = output.read_text(encoding="utf-8")
            self.assertEqual(json.loads(source.read_text(encoding="utf-8")), data)
        self.assertIn("&lt;/script&gt;&lt;img", html)
        self.assertNotIn("<img", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("innerHTML", html)
