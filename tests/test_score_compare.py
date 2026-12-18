"""tools/score_compare.py: the values two score tables differ in."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import score_compare as sc


class Changes(unittest.TestCase):
    def test_identical_tables_have_no_changes(self):
        table = {"items": {"a": {"score": 1.5}}, "profiles": [{"name": "x"}]}
        self.assertEqual(sc.changes(table, table), [])

    def test_numbers_come_largest_first_and_added_or_removed_values_lead(self):
        before = {"items": {"a": {"score": 1.0}, "b": {"score": 5.0}, "gone": 1}, "names": ["x"]}
        after = {"items": {"a": {"score": 1.2}, "b": {"score": 9.0}, "new": 2}, "names": ["y"]}
        moved = sc.changes(before, after)
        self.assertEqual({k for k, _, _ in moved[:3]}, {".items.gone", ".items.new", ".names[0]"})
        self.assertEqual([k for k, _, _ in moved[3:]], [".items.b.score", ".items.a.score"])


if __name__ == "__main__":
    unittest.main()
