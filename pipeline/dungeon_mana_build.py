"""Write config/dungeon_mana.txt: the creatures of config/dungeon_npcs.txt that have a mana bar, from the cmangos
classic world database.

The dungeon tips (pipeline/dungeon_tips.py) list the trash with a mana bar, most of them casters or healers, from the
combat log's power field. A dungeon Chris has not run has no logged enemies, so its list comes from this file instead.
A creature's power type follows its unit class: creature_template.UnitClass 2 (paladin) and 8 (mage) have mana, 1
(warrior) and 4 (rogue) do not. On the dungeons he ran, the log's power field agrees with the class for every catalog
creature with a kind profile (docs/parser-validation.md, "Mana bars from the classic unit class").

A creature the catalog lists under a Forever ID of its own takes the class of the classic creature of the same name in
that dungeon.

Run: python pipeline/dungeon_mana_build.py --classic-db ClassicDB_1_12_1_z2815.sql
"""
import argparse
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import upcoming_dungeons as up
from pipeline.boss_spell_model import columns, sql_rows

OUT = Path(__file__).resolve().parents[1] / "config" / "dungeon_mana.txt"
MANA_CLASSES = {"2", "8"}       # creature_template.UnitClass with a mana bar (UnitClass.dbc: paladin, mage)


def unit_classes(text):
    """{entry: (name, UnitClass)} for every creature template in the dump."""
    cols = columns(text, "creature_template")
    entry, name, cls = cols.index("Entry"), cols.index("Name"), cols.index("UnitClass")
    return {int(r[entry]): (r[name], r[cls]) for r in sql_rows(text, "creature_template")}


def mana_creatures(catalog, classes):
    """[(dungeon, id, name)] of the catalog creatures with a mana bar, by their own entry or a classic namesake."""
    by_name = {name: cls for name, cls in classes.values()}
    out = []
    for dungeon, creatures in sorted(catalog.items()):
        for c in creatures:
            cls = classes[c["id"]][1] if c["id"] in classes else by_name.get(c["name"])
            if cls in MANA_CLASSES:
                out.append((dungeon, c["id"], c["name"]))
    return out


def lines(text, catalog):
    out = ["# Creatures of config/dungeon_npcs.txt with a mana bar (cmangos classic-db Full_DB z2815,",
           "# creature_template UnitClass 2 or 8), written by pipeline/dungeon_mana_build.py.",
           "# dungeon|creature id|name"]
    return out + [f"{d}|{i}|{n}" for d, i, n in mana_creatures(catalog, unit_classes(text))]


def main(argv=None):
    p = argparse.ArgumentParser(description="Write config/dungeon_mana.txt from the cmangos classic world database.")
    p.add_argument("--classic-db", required=True, help="cmangos classic-db Full_DB SQL dump, uncompressed")
    p.add_argument("--out", default=str(OUT), help="file to write (default config/dungeon_mana.txt)")
    args = p.parse_args(argv)
    text = Path(args.classic_db).read_text(encoding="utf-8", errors="replace")
    Path(args.out).write_text("\n".join(lines(text, up.load_catalog())) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
