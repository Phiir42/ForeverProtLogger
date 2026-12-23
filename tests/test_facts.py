"""The facts register (config/facts.yaml) agrees with the code and with docs/facts.md."""
import unittest

import checkout_paths  # noqa: F401
from pipeline import facts


class FactsRegisterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = facts.load()

    def test_entries_are_complete_and_their_paths_exist(self):
        self.assertEqual(facts.problems(self.entries), [])

    def test_every_check_gives_the_registered_value(self):
        # A constant changed without its register entry, or an entry changed without the constant, fails here.
        self.assertEqual(facts.failed_checks(self.entries), [])

    def test_the_page_is_generated_from_the_register(self):
        page = facts.PAGE.read_text(encoding="utf-8")
        self.assertEqual(page, facts.render(self.entries), "run python pipeline/facts.py")

    def test_a_changed_constant_is_caught(self):
        entry = {"id": "x", "checks": [{"at": "model/pull_rules.py", "expr": "DUAL_WIELD_MISS", "equals": 0.2}]}
        self.assertEqual(facts.failed_checks([entry]),
                         [("x", "model/pull_rules.py: DUAL_WIELD_MISS", 0.2, 0.19)])

    def test_a_check_that_cannot_run_fails(self):
        entry = {"id": "x", "checks": [{"at": "config/constants.yaml", "expr": "c['missing']", "equals": 1}]}
        [(_, _, _, got)] = facts.failed_checks([entry])
        self.assertTrue(got.startswith("error: KeyError"))

    def test_tuples_compare_with_lists_and_floats_closely(self):
        self.assertTrue(facts._same((0.1 + 0.2, 5), [0.3, 5]))
        self.assertFalse(facts._same((0.3,), [0.3, 5]))
        self.assertFalse(facts._same(True, 1))
        self.assertFalse(facts._same(0.30001, 0.3))

    def test_structural_faults_are_named(self):
        bad = [{"id": "a", "fact": "f", "value": "v", "source": "a wiki", "confidence": "F", "evidence": "e",
                "feeds": ["model/none.py"], "refit_if": "r", "extra": 1,
                "checks": [{"at": "model/pull_rules.py", "expr": "1", "equals": 1}]},
               {"id": "a"}]
        found = facts.problems(bad)
        for text in ("a: unknown field extra", "a: repeated id", "source 'a wiki'", "confidence 'F'",
                     "model/none.py does not exist", "check at model/pull_rules.py is not in feeds", "a: no fact"):
            self.assertTrue(any(text in f for f in found), text)


    def test_every_permitted_evidence_source_is_accepted(self):
        # docs/advice-rules.md "Sources" names these; Warcraft Logs Forever counts were allowed on 19 December 2026.
        good = {"id": "x", "fact": "f", "value": "v", "confidence": "C", "evidence": "e",
                "feeds": ["model/pull_rules.py"], "refit_if": "r"}
        for source in ("logs", "Forever client", "Wowhead Forever", "wowsims/forever", "Warcraft Logs Forever"):
            self.assertEqual(facts.problems([dict(good, source=source)]), [], source)


if __name__ == "__main__":
    unittest.main()
