"""Each encounter profile's share of attackers of a race that an item line names ("Deals 2 times as much damage to
Trolls"), from the creature IDs in config/creature_races.txt.

Races are not creature types, and the addon reads no creature types inside instances, so the item scores would
count such a multiplier as never applying. The shares go into the profile's fight as RACE_SHARES;
model/encounter_scores.py passes them into the assumptions, and item_effects._type_factor reads them beside the type
shares. pipeline/creature_races_build.py writes the table from creature models.
"""
from pathlib import Path

RACES_FILE = Path(__file__).resolve().parents[1] / "config" / "creature_races.txt"


def load(path=RACES_FILE):
    """{creature ID: race} from config/creature_races.txt."""
    table = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#") or line.startswith("id|"):
            continue
        ident, _name, race, *_ = line.split("|")
        table[int(ident)] = race
    return table


def shares(native_pulls, table=None):
    """{race: share of the pulls' attackers of that race} over every attacker of the given log pulls, each attacker
    counted once however long it lived (a judgement, as in history_shares); empty when none of them is listed."""
    table = load() if table is None else table
    counts: dict[str, int] = {}
    total = 0
    for pull in native_pulls:
        for attacker in (pull.get("attackers") or {}).values():
            total += 1
            race = table.get(attacker.get("npc_id"))
            if race:
                counts[race] = counts.get(race, 0) + 1
    return {race: n / total for race, n in sorted(counts.items())} if total else {}


def history_shares(weighted_rows, table=None):
    """{race: weighted share of enemies of that race} over dungeon history rows [(weight, row)], each row's share
    being its listed enemies over all its enemies (row["enemies"][i]["id"]). A row counts its enemies equally,
    however long each lived, a judgement: the cloud ticks every enemy standing in it, and lifetimes inside a pull
    are not split by race. Empty when no row lists a creature of the table."""
    table = load() if table is None else table
    sums: dict[str, float] = {}
    total = 0.0
    for weight, row in weighted_rows:
        enemies = row.get("enemies") or []
        if not enemies:
            continue
        total += weight
        for enemy in enemies:
            race = table.get(enemy.get("id"))
            if race:
                sums[race] = sums.get(race, 0.0) + weight / len(enemies)
    return {race: round(v / total, 4) for race, v in sorted(sums.items())} if total else {}
