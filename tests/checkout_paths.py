"""Puts this checkout's tests/, pipeline/ and model/ folders first on the import path for the tests.

`unittest discover -s tests` puts tests/ on the path but imports no package __init__, so each test module that
imports pipeline or model code imports this first. `python -m unittest tests.test_x` imports tests/__init__.py,
which imports this. The paths come from this file's location and go to the front, so every worktree tests its own
code with the shared venv, even with another checkout on PYTHONPATH, and no install step is needed.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _folder in ("model", "pipeline", "tests"):
    _path = str(_ROOT / _folder)
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)
