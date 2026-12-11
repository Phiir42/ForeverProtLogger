"""Names every part of the export shares: paths, the schema version, Stop, V and rnd."""
import math
import os

import parse_combatlog as pc


HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# 2: TALENTS HS_BLOCK and REDOUBT hold against enemies in front of you, and FIGHT BEHIND is the share of the swings
# from behind. A schema 1 export fitted both bonuses over every swing.
EXPORT_SCHEMA = 2
MODEL_PATH = os.path.join(REPO, "model", "forever_prot_weights_model.py")
STAT_NAMES = ("str", "agi", "sta", "int", "spi")          # UnitStat order
SECTIONS = ("CHAR", "FIGHT", "TALENTS", "ASSUMPTIONS")


class Stop(Exception):
    """Ends the export with a message (exit status 2)."""


class NoPulls(Stop):
    """No recorded pull matches the requested selection."""


def V(value, source, n=None, se=None, note=None):
    """One exported value: the number, where it came from, its sample size and standard error."""
    d = {"value": value, "source": source}
    if n is not None:
        d["n"] = n
    if se is not None:
        d["se"] = se
    if note:
        d["note"] = note
    return d


def rnd(x, nd=4):
    """x rounded to nd places when it is a float, None for NaN or infinity; other values unchanged."""
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return None
        return round(x, nd)
    return x


load_constants = pc.load_constants
