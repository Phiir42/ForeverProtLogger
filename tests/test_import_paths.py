"""The pipeline and model modules the tests import are this checkout's. Every worktree runs the same venv, so a path
that pointed elsewhere would test another worktree's code."""
import unittest
from pathlib import Path

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import score_tables
from model import encounter_scores
from pipeline import fpl_export
from model import forever_prot_weights_model

ROOT = Path(__file__).resolve().parents[1]


class ImportPaths(unittest.TestCase):
    def test_modules_come_from_this_checkout(self):
        for module, folder in ((fpl_export, "pipeline"), (score_tables, "pipeline"),
                               (forever_prot_weights_model, "model"), (encounter_scores, "model")):
            self.assertEqual(Path(module.__file__).resolve().parent, ROOT / folder, module.__name__)


if __name__ == "__main__":
    unittest.main()
