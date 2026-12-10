"""Puts this checkout's pipeline/ and model/ folders first on the import path.

A script run as `python pipeline/x.py` already has pipeline/ on the path, but not model/; a run as
`python -m pipeline.x` has neither, and pipeline/__init__.py imports this module for that case. The paths come from
this file's own location and go to the front, so two checkouts sharing one venv each import their own code, even
with another checkout on PYTHONPATH, and no install step is needed.
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _folder in ("model", "pipeline"):
    _path = str(_ROOT / _folder)
    while _path in sys.path:
        sys.path.remove(_path)
    sys.path.insert(0, _path)
