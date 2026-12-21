"""The service may trust a merge only when its checks ran or matched an earlier PR."""
from copy import deepcopy
import contextlib
import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import ci_gate as gate


class Proof(unittest.TestCase):
    def setUp(self):
        self.base, self.head, self.tree = "a" * 40, "b" * 40, "c" * 40
        self.repo = "owner/project"
        self.token = gate.proof(self.base, self.head, self.tree)
        self.run = dict(id=42, event="pull_request", conclusion="success", path=".github/workflows/tests.yml",
                        head_sha=self.head, head_repository=dict(full_name=self.repo))
        self.jobs = [dict(name=name, conclusion="success") for name in
                     ("changes", "Ubuntu 3.11 " + self.token, "Windows 3.11", "lint", "gate")]

    def matches(self, run=None, jobs=None, token=None, windows=True):
        return gate.matches(run or self.run, jobs or self.jobs, self.repo, self.head, token or self.token, windows)

    def test_match_requires_successful_jobs_for_same_tree_and_parents(self):
        self.assertTrue(self.matches())
        for i in range(3):
            inputs = [self.base, self.head, self.tree]
            inputs[i] = "d" * 40
            self.assertFalse(self.matches(token=gate.proof(*inputs)))
        for change in (dict(path="other"), dict(event="push"), dict(conclusion="failure"),
                       dict(head_sha=self.base), dict(head_repository=None),
                       dict(head_repository=dict(full_name="fork/project"))):
            self.assertFalse(self.matches(run={**self.run, **change}))
        for i in range(len(self.jobs)):
            jobs = deepcopy(self.jobs)
            jobs[i]["conclusion"] = "skipped"
            self.assertFalse(self.matches(jobs=jobs))
            self.assertEqual(self.matches(jobs=jobs, windows=False), i == 2)

    def test_direct_push_changed_base_or_rules_never_reuse(self):
        for parents, names in (([self.base], ["README.md"]), ([self.head, self.base], ["README.md"]),
                               ([self.base, self.head], [".github/workflows/tests.yml"]),
                               ([self.base, self.head], ["tools/ci_gate.py"]),
                               ([self.base, self.head], [".github/windows_tests.py"]),
                               ([self.base, self.head], None)):
            with patch.object(gate, "api", side_effect=AssertionError):
                self.assertFalse(gate.reuse(self.repo, self.base, parents, names, self.token, True))

    def test_api_failure_or_missing_evidence_runs_checks(self):
        args = self.repo, self.base, [self.base, self.head], ["model/x.py"], self.token, True
        for err in (ValueError(), subprocess.TimeoutExpired("gh", 15), OSError()):
            with patch.object(gate, "api", side_effect=err):
                self.assertFalse(gate.reuse(*args))
        with patch.object(gate, "api", side_effect=[{"workflow_runs": [self.run]}, {"jobs": self.jobs}]):
            self.assertTrue(gate.reuse(*args))

    def test_plan_reuses_a_pr_only_on_the_matching_master_merge(self):
        def plan(event, tree):
            output = io.StringIO()
            env = dict(BASE=self.base, GITHUB_EVENT_NAME=event, GITHUB_REPOSITORY=self.repo)
            with patch.object(os, "environ", {**os.environ, **env}), \
                    patch.object(gate.changed_parts, "changed", return_value=["tools/x.py"]), \
                    patch.object(subprocess, "check_output", return_value=f"{tree} {self.base} {self.head}"), \
                    patch.object(gate, "api", side_effect=[{"workflow_runs": [self.run]}, {"jobs": self.jobs}]), \
                    contextlib.redirect_stdout(output):
                gate.plan()
            return dict(line.split("=") for line in output.getvalue().splitlines())

        # Clearing os.environ loses empty Git config values in Windows subprocesses.
        with patch.object(os.environ, "clear", wraps=os.environ.clear) as clear:
            pr = plan("pull_request", self.tree)
            clear.assert_not_called()
        self.assertEqual(pr["proof"], self.token)
        self.assertEqual(pr["reuse"], "false")
        self.assertEqual(plan("push", self.tree)["reuse"], "true")
        self.assertEqual(plan("push", "d" * 40)["reuse"], "false")

    def test_docs_do_not_need_a_lint_result(self):
        jobs = [job for job in self.jobs if job["name"] not in ("lint", "Windows 3.11")]
        self.assertTrue(gate.matches(self.run, jobs, self.repo, self.head, self.token, False, docs=True))
        self.assertFalse(gate.matches(self.run, jobs, self.repo, self.head, self.token, False))

    def test_gate_does_not_accept_unexpected_skips(self):
        results = dict(changes="success", quick="success", windows="skipped", lint="success")
        self.assertTrue(gate.passed(results, False, False))
        self.assertFalse(gate.passed(results, False, True))
        self.assertTrue(gate.passed(dict(results, lint="skipped"), False, False, docs=True))
        self.assertFalse(gate.passed(dict(results, lint="skipped"), False, False))
        self.assertTrue(gate.passed(dict(results, windows="success"), False, True))
        skipped = dict(results, quick="skipped", lint="skipped")
        self.assertTrue(gate.passed(skipped, True, True))
        self.assertFalse(gate.passed(skipped, False, False))
        for name in results:
            for status in ("failure", "cancelled"):
                self.assertFalse(gate.passed({**results, name: status}, False, False))
                self.assertFalse(gate.passed({**skipped, name: status}, True, True))
