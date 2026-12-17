"""Consumables ranked by what they add per gold, with prices from Auctionator's last scan.

Every consumable in config/consumables.yaml is valued on the export's character with the stat model, in Stamina
equivalents (the unit of the item scores) while its effect is up: the buff-independent sheet, the recorded pulls,
and the general score (the recorded fight and a single target, averaged). A price is the lowest of Auctionator's
last scan, per application (an oil has 5). Gold per hour is what keeping the effect up costs: 60 / minutes
applications an hour, or one use per cooldown for potions and runes. The ranking is value over gold per hour.

Effects the model has no stat for are turned into ones it has:
- health: maximum health, as Stamina over (health per Stamina x the Stamina multiplier).
- armor: armor that is not on an item, so without Toughness.
- weapon_damage: attack power, 14 for each damage per second at the weapon's own swing time. A white swing gains
  the stone's damage exactly; Holy Strike gains its share of it x 2.4 s over the swing time, a little high.
- heal, mana: one use per pull, or less where pulls come faster than the cooldown, through the model's "Use healing
  per pull" and "Use mana per pull". Anything that heals is valued on the recorded fight's mean pull only:
  spread over a short pull or against a single enemy, a potion heals more than the enemies deal, and the model
  has no time to die for that.
A potion whose buff is shorter than its cooldown counts for the share of the time it is up.
A stat that consumables.yaml's class_buffs names (a group member's class buff, such as Power Word: Fortitude for
Stamina) is left out of elixirs and scrolls: they do not stack with a class buff of the same stat. Food, alcohol and
flasks keep it.

  consumables.py --inputs inputs.json [--prices Auctionator.lua] [--realm NAME] [--level N] [--report FILE]
"""
import argparse
from pathlib import Path
if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.generated import write_atomic
from pipeline import auction_data
from pipeline import fpl_build
from pipeline import fpl_common
from model import model_modes
from pipeline.consumable_values import load_config, report, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--prices", type=Path,
                        help="Auctionator.lua (default: beside the SavedVariables file the inputs name)")
    parser.add_argument("--realm", help="Realm name in Auctionator's database (default: the one with most prices)")
    parser.add_argument("--config", type=Path, help="Another consumables.yaml")
    parser.add_argument("--level", type=int,
                        help="List what is usable at this level (default: the export's); the values stay the "
                             "export's character's")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        saved = data.get("saved_variables") or consts["paths"]["saved_variables"]
        source = args.prices or Path(saved).with_name("Auctionator.lua")
        realm, prices = auction_data.realm_prices(source, args.realm)
        table = rows(fpl_build.load_model(), data, load_config(args.config), prices)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot rank the consumables: {exc!r}\n")
    level = data["CHAR"]["buff_independent"]["LEVEL"]
    level = args.level or (level.get("value") if isinstance(level, dict) else level)
    scan = max((r["scan"] for r in table if r["scan"]), default=None)
    text = report(table, level, realm, scan)
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
