"""Where the code finds its data: this checkout's inputs/ and config/local.yaml.

The tests put another folder in HOME, INPUTS and WORK (tests/private_home.py). This module uses only the standard library
and imports nothing from the checkout."""
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
HOME = CODE
INPUTS = HOME / "inputs"
WORK = INPUTS / "auto"
LOCAL = HOME / "config" / "local.yaml"
