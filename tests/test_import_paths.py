"""The pipeline and model modules this suite imports are this checkout's. pyproject.toml's editable install records
the absolute paths of the checkout it ran from, so a venv installed from another worktree would test that
worktree's code."""
import unittest
from pathlib import Path

import fpl_export
import forever_prot_weights_model

ROOT = Path(__file__).resolve().parents[1]


class ImportPaths(unittest.TestCase):
    def test_modules_come_from_this_checkout(self):
        for module, folder in ((fpl_export, "pipeline"), (forever_prot_weights_model, "model")):
            where = Path(module.__file__).resolve()
            self.assertEqual(where.parent, ROOT / folder,
                             f"{module.__name__} loads from {where}. From {ROOT}, run: "
                             f".venv\Scripts\python.exe -m pip install -e .")


if __name__ == "__main__":
    unittest.main()
