"""Puts this checkout's pipeline/ and model/ folders on the import path for the tests.

`unittest discover -s tests` puts tests/ on the path but imports no package __init__, so each test module that
imports pipeline or model code imports this first. The paths come from this file's location, so every worktree
tests its own code with the shared venv, and no install step is needed.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _folder in ("model", "pipeline"):
    _path = str(_ROOT / _folder)
    if _path not in sys.path:
        sys.path.insert(0, _path)
