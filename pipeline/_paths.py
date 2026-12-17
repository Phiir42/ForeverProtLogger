"""Puts this checkout's root first on the import path, so `pipeline` and `model` import as packages.

A script run as a file (`python pipeline/x.py`) has only pipeline/ on the path; its first project import is
guarded by `if not __package__: import _paths`. The root comes from this file's own location and goes to the front,
so two checkouts sharing one venv each import their own code, even with another checkout on PYTHONPATH, and no
install step is needed. `python -m pipeline.x` run from the root needs none of this.
"""
import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
while _ROOT in sys.path:
    sys.path.remove(_ROOT)
sys.path.insert(0, _ROOT)
