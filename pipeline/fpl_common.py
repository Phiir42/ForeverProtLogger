"""Names every part of the export shares: paths, the schema version, Stop, V and rnd."""
import json
import math
import os
from typing import overload

import yaml

from pipeline import locations
from pipeline import combatlog_lines
from model import conditions
from model import paladin_mods
from model.run_rejected import RunRejected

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


class RejectedRun(Stop, RunRejected):
    """The selected run can't be exported (exit status run_rejected.EXIT_STATUS)."""


class NoPulls(RejectedRun):
    """No recorded pull matches the requested selection."""


def V(value: object, source: str, n: int | None = None, se: float | None = None, note: str | None = None) -> dict:
    """One exported value: the number, where it came from, its sample size and standard error."""
    d = {"value": value, "source": source}
    if n is not None:
        d["n"] = n
    if se is not None:
        d["se"] = se
    if note:
        d["note"] = note
    return d


@overload
def rnd(x: float | None, nd: int = 4) -> float | None: ...


@overload
def rnd(x: object, nd: int = 4) -> object: ...


def rnd(x: object, nd: int = 4) -> object:
    """x rounded to nd places when it is a float, None for NaN or infinity; other values unchanged."""
    if isinstance(x, float):
        if math.isnan(x) or math.isinf(x):
            return None
        return round(x, nd)
    return x


# consumables.yaml's effect names -> the buff table's effect keys. "Crit (1%)" has none: the table's crit_pct is
# melee and spell crit together, and the two elixirs with it (Mongoose, Grizzly) give melee crit.
CONSUMABLE_EFFECTS = {"Spell power": "sp", "Stamina": "sta", "Strength": "str", "Agility": "agi", "Intellect": "int",
                      "Spirit": "spi", "Attack power": "ap", "Armor": "armor", "armor": "armor", "health": "hp",
                      "MP5": "mp5"}


def consumable_buffs(path: str) -> dict[int, dict]:
    """{buff spell ID: buff table row} for the entries of a consumables.yaml that name their buff. An entry with an
    effect the buff table has no key for is left out, so the export still stops on its buff. {} without the file."""
    try:
        with open(path, encoding="utf-8") as fh:
            entries = (yaml.safe_load(fh) or {}).get("consumables") or []
    except OSError:
        return {}
    rows = {}
    for e in entries:
        effect = e.get("effect") or {}
        if e.get("buff") and effect and all(k in CONSUMABLE_EFFECTS for k in effect):
            rows[e["buff"]] = dict(name=e["name"], kind="consumable",
                                   effects={CONSUMABLE_EFFECTS[k]: v for k, v in effect.items()})
    return rows


def load_constants(path: str | None = None) -> dict:
    """constants.yaml as plain data, with the buffs of the consumables.yaml beside it added to its buff table: a
    snapshot taken with an elixir, scroll or potion up then exports with the buff taken off, where it would stop
    on an unknown buff. A row constants.yaml has for the same spell ID wins. config/local.yaml applies unless a path is
    given (combatlog_lines.read_constants)."""
    consts = combatlog_lines.read_constants(path)
    folder = os.path.dirname(os.path.abspath(path)) if path else os.path.join(REPO, "config")
    rows = consumable_buffs(os.path.join(folder, "consumables.yaml"))
    if rows:
        consts["buffs"] = {**rows, **(consts.get("buffs") or {})}
    return consts


ABILITY_MODS = str(locations.WORK / "ability-modifiers.json")


def load_ability_mods(path: str = ABILITY_MODS) -> None:
    """Give model/paladin_mods.py the event simulator's values of the item lines that change an ability
    (pipeline/modifier_events.py's file; none when it is missing or unreadable)."""
    try:
        with open(path, encoding="utf-8") as f:
            paladin_mods.load(json.load(f))
    except (OSError, ValueError):
        paladin_mods.load({})


load_ability_mods()


CONDITIONS = str(locations.WORK / "conditions-on-you.json")


def load_conditions(path: str = CONDITIONS) -> None:
    """Give model/conditions.py pipeline/condition_uptime.py's shares of pull time under each condition."""
    try:
        with open(path, encoding="utf-8") as f:
            conditions.load(json.load(f))
    except (OSError, ValueError):
        conditions.load({})


load_conditions()
