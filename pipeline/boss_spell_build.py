"""Write config/boss_spells.json (a full build from the classic sources) or inputs/auto/boss-spells.json
(--refresh: the committed catalog with the newest logs). The rules are in boss_spell_model.py.
"""
import argparse

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import boss_spells as bs
from pipeline.boss_spell_model import refresh_files, write


def main(argv=None):
    p = argparse.ArgumentParser(description="Write the boss spell catalog.")
    p.add_argument("--scan-file", default=str(bs.SCAN), help="creature spell scan from boss_spell_scan.py")
    p.add_argument("--levels", default=str(locations.WORK / "enemy-scan.json"),
                   help="enemy_profiles scan with each creature's level")
    p.add_argument("--history", default=str(locations.WORK / "dungeon-history.json"),
                   help="dungeon history with the recorded bosses")
    p.add_argument("--refresh", action="store_true",
                   help="apply the scan to the committed catalog without the classic sources (writes "
                        "inputs/auto/boss-spells.json unless --out is given)")
    p.add_argument("--classic-db", help="cmangos classic-db Full_DB SQL dump, uncompressed")
    p.add_argument("--spell-sql", help="mangos-classic sql/base/dbc/original_data/Spell.sql")
    p.add_argument("--scripts", help="mangos-classic src/game/AI/ScriptDevAI/scripts, for bosses with C++ AI")
    p.add_argument("--out", help="catalog to write (config/boss_spells.json for a full build)")
    args = p.parse_args(argv)
    if args.refresh:
        refresh_files(args.scan_file, args.levels, args.history, args.out)
        return
    if not (args.classic_db and args.spell_sql):
        p.error("a full build needs --classic-db and --spell-sql")
    args.out = args.out or str(bs.CONFIG)
    write(args)


if __name__ == "__main__":
    main()
