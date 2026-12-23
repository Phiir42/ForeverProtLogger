"""Write config/creature_races.txt: the creatures that count as Trolls for item lines such as "Deals 2 times as much
damage to Trolls", from their models.

A creature's race is not in the cmangos world database. The client gives it through the creature's display:
CreatureDisplayInfo names a model (CreatureModelData) and, for player-race models, a CreatureDisplayInfoExtra row
with a DisplayRaceID (ChrRaces 8 is Troll). A creature counts as a Troll here when every model of its
creature_template is a troll model: a model file under Creature\\Troll, Creature\\TrollDire or Character\\Troll. That
rule is a judgement checked on the Sunken Temple log of 19 December 2026 (research/cloud_check.py): Jammal'an the Prophet
(Character\\Troll) and Atal'alarion (Creature\\TrollDire) took the cloud's doubled tick, and Deep Lurker and Murk
Worm took the plain one. No undead troll was in a cloud, so whether Forever doubles damage on undead trolls is
unmeasured; they are listed by their model.

A creature the dungeon catalog (config/dungeon_npcs.txt) lists under a Forever ID of its own takes the race of the
classic creature of the same name.

Run: python pipeline/creature_races_build.py --classic-db ClassicDB_1_12_1_z2815.sql --client-tables DIR
where DIR holds the 1.12.1 client tables CreatureDisplayInfo.csv, CreatureDisplayInfoExtra.csv and
CreatureModelData.csv (github.com/Gamemechanicwow/wow-tables, clients/1.12.1.5875).
"""
import argparse
import csv
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import upcoming_dungeons as up
from pipeline.boss_spell_model import columns, sql_rows

OUT = Path(__file__).resolve().parents[1] / "config" / "creature_races.txt"
TROLL_RACE = 8                       # ChrRaces.dbc ID of Troll
TROLL_MODEL_DIRS = ("creature\\troll\\", "creature\\trolldire\\", "character\\troll\\")
# Creatures seen in a log taking the cloud's tick at twice its 140 base (research/cloud_check.py).
MEASURED = {5710: "Sunken Temple log of 19 December 2026: 1 tick of 279",
            8580: "Sunken Temple log of 19 December 2026: 2 ticks of 280"}


def creature_models(text):
    """{entry: (name, [display ids])} for every creature template in the dump."""
    cols = columns(text, "creature_template")
    entry, name = cols.index("Entry"), cols.index("Name")
    models = [cols.index(f"ModelId{i}") for i in (1, 2, 3, 4)]
    return {int(r[entry]): (r[name], [int(r[i]) for i in models if int(r[i])])
            for r in sql_rows(text, "creature_template")}


def troll_displays(display_rows, extra_rows, model_rows):
    """{display id: model file} of the displays that show a troll, by model file or by display race."""
    model_file = {int(r["ID"]): r["ModelName"] for r in model_rows}
    extra_race = {int(r["ID"]): int(r["DisplayRaceID"]) for r in extra_rows}
    out = {}
    for r in display_rows:
        path = model_file.get(int(r["ModelID"]), "")
        if path.lower().startswith(TROLL_MODEL_DIRS) or extra_race.get(int(r["ExtendedDisplayInfoID"])) == TROLL_RACE:
            out[int(r["ID"])] = path
    return out


def trolls(creatures, displays, catalog):
    """[(id, name, evidence)] of the creatures whose every model shows a troll, and the catalog's Forever namesakes."""
    found = {}
    for entry, (name, models) in creatures.items():
        if models and all(m in displays for m in models):
            files = sorted({displays[m].rsplit("\\", 1)[-1] for m in models})
            found[entry] = (name, "model " + ", ".join(files))
    by_name = {name: evidence for name, evidence in found.values()}
    for creatures_of in catalog.values():
        for c in creatures_of:
            if c["id"] not in found and c["id"] not in creatures and c["name"] in by_name:
                found[c["id"]] = (c["name"], by_name[c["name"]] + " (classic namesake)")
    return [(i, n, MEASURED.get(i, e)) for i, (n, e) in sorted(found.items())]


def lines(rows):
    out = ["# Creatures that count as Trolls for item lines such as \"Deals 2 times as much damage to Trolls\", by",
           "# creature ID, written by pipeline/creature_races_build.py from their models (cmangos classic-db Full_DB",
           "# z2815 and the 1.12.1 client tables). The addon reads no creature types inside instances, and Troll is a",
           "# race, not a creature type, so the item scores take each profile's share of these creatures from its",
           "# attackers (pipeline/creature_races.py). Evidence is the model file, or a log measurement where one",
           "# exists.",
           "id|name|race|evidence"]
    return out + [f"{i}|{n}|Troll|{e}" for i, n, e in rows]


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main(argv=None):
    p = argparse.ArgumentParser(description="Write config/creature_races.txt from creature models.")
    p.add_argument("--classic-db", required=True, help="cmangos classic-db Full_DB SQL dump, uncompressed")
    p.add_argument("--client-tables", required=True, help="folder with the 1.12.1 client table CSVs")
    p.add_argument("--out", default=str(OUT), help="file to write (default config/creature_races.txt)")
    args = p.parse_args(argv)
    text = Path(args.classic_db).read_text(encoding="utf-8", errors="replace")
    tables = Path(args.client_tables)
    displays = troll_displays(read_csv(tables / "CreatureDisplayInfo.csv"),
                              read_csv(tables / "CreatureDisplayInfoExtra.csv"),
                              read_csv(tables / "CreatureModelData.csv"))
    rows = trolls(creature_models(text), displays, up.load_catalog())
    Path(args.out).write_text("\n".join(lines(rows)) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
