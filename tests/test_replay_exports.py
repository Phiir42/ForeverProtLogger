import unittest

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import replay_exports as rx


class RunSheet(unittest.TestCase):
    def snaps(self):
        return [dict(id=1, time=100, complete=True, stats={"s": 1}), dict(id=2, time=200,
            complete=True, stats={"s": 2}),
                dict(id=3, time=250, complete=False), dict(id=4, time=400, complete=True, stats={"s": 4})]

    def test_the_newest_complete_snapshot_at_or_before_the_first_pull(self):
        self.assertEqual(rx.run_sheet(self.snaps(), dict(since=300, until=500))["id"], 2)
        self.assertEqual(rx.run_sheet(self.snaps(), dict(since=200, until=500))["id"], 2)

    def test_else_the_first_taken_during_the_run(self):
        self.assertEqual(rx.run_sheet(self.snaps(), dict(since=50, until=150))["id"], 1)
        self.assertIsNone(rx.run_sheet(self.snaps(), dict(since=10, until=50)))


if __name__ == "__main__":
    unittest.main()
