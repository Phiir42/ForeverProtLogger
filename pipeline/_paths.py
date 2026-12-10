"""Puts this checkout's model/ folder on the import path.

A script run as `python pipeline/x.py` already has pipeline/ on the path, but not model/. The path comes from this
file's own location, so two checkouts sharing one venv each import their own model code, and no install step is
needed. Scripts that import a model module import this first.
"""
import sys
from pathlib import Path

_MODEL = str(Path(__file__).resolve().parents[1] / "model")
if _MODEL not in sys.path:
    sys.path.insert(0, _MODEL)
