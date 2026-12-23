"""Puts this checkout's root, tests/ and research/tests/ first on the import path.

The study tests use the makers of made-up pulls in tests/. `unittest discover -s research/tests` puts only this folder on
the path, so each module here imports this first, and tests/ modules that import checkout_paths get this one.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
for _path in (str(_ROOT / "tests"), str(_ROOT / "research" / "tests"), str(_ROOT)):
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)
