"""Scan combat logs for the spell damage creatures dealt to the player (boss_spell_logs.scan()).

boss_spell_build.py reads the scan (inputs/auto/boss-spell-scan.json by default). A log already in the scan is
skipped unless it grew.
"""
import argparse

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import boss_spell_logs
from pipeline import boss_spells as bs


def main(argv=None):
    p = argparse.ArgumentParser(description="Scan combat logs for the spell damage creatures dealt to the player.")
    p.add_argument("logs", nargs="+", help="combat logs to scan")
    p.add_argument("--player", required=True, help="the player's GUID in the logs")
    p.add_argument("--out", default=str(bs.SCAN), help="scan to write; logs already in it are skipped")
    args = p.parse_args(argv)
    boss_spell_logs.scan(args.logs, args.player, args.out)


if __name__ == "__main__":
    main()
