"""Combat log fixtures are written 5 hours behind UTC, and their tests compare them with local times. A module that sets
`setUpModule = log_clock.read_as_local` reads those times as this machine's own, so it also passes on GitHub's machines,
which run in UTC. tests/test_log_time_zones.py tests the conversion itself."""
import datetime as dt
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import combatlog_lines


def read_as_local():
    patched = patch.object(combatlog_lines, "clock_shift", lambda *_: dt.timedelta(0))
    patched.start()
    unittest.addModuleCleanup(patched.stop)
