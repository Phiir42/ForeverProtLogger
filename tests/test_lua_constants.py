"""Python constants that copy a value from the addon's Lua: each must equal the Lua's."""
from pathlib import Path
import re
import unittest

import checkout_paths  # noqa: F401
from pipeline import advice_trials
from pipeline import live_encounters

ADDON = Path(__file__).resolve().parents[1] / "addon" / "ForeverProtLogger"


def lua_number(file, name):
    """The number a `local NAME = value` or `local A, NAME = x, value` line gives NAME in an addon file."""
    for line in (ADDON / file).read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*local\s+([\w\s,]+?)\s*=\s*([-\d.,\s]+?)\s*(?:--.*)?$", line)
        if m:
            names = [n.strip() for n in m.group(1).split(",")]
            values = [v.strip() for v in m.group(2).split(",")]
            if name in names and len(names) == len(values):
                return float(values[names.index(name)])
    raise AssertionError(f"{name} not found in {file}")


class LuaCopies(unittest.TestCase):
    def test_low_health(self):
        self.assertEqual(live_encounters.LOW_HEALTH, lua_number("RotationAdvice.lua", "LOW_HEALTH"))

    def test_save_share(self):
        self.assertEqual(advice_trials.SAVE_SHARE, lua_number("RotationAdvice.lua", "SAVE_SHARE"))


if __name__ == "__main__":
    unittest.main()
