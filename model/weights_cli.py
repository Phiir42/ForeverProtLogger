"""Command line of the stat-weight model (forever_prot_weights_model.py). It runs only when the model gets
arguments; with none the model prints its usual table from its own CHAR, FIGHT, TALENTS and ASSUMPTIONS.

    python model/forever_prot_weights_model.py --inputs inputs/fpl_inputs_2026-12-09.json
    python model/forever_prot_weights_model.py --inputs <json> --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --char buff-independent --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --gear

--inputs <json>  CHAR, FIGHT, TALENTS and ASSUMPTIONS from fpl_export.py's file. Values the file doesn't fill keep
                 the model's numbers; both lists are printed first.
--char           recorded (default: the snapshot's sheet as it was taken, with the buffs it had then; the header
                 says how they differ from the pulls' buffs) or buff-independent (only your own buffs; also no Mana
                 Spring and no group damage procs).
--per-pull       average weights over pulls with a start mana and length. Exclude log fragments rejected by the
                 exporter. Use fpl_export.py --min-mobs 1 to select pulls with at least one attacker.
--gear           score every item you can use in your bags and bank against what you wear: the model is rerun with
                 each swap's whole stat change (the items without their enchants, and newly completed set bonuses),
                 by the
                 general weighting (buff-independent CHAR, averaged over the pulls, mean of the multi-mob pull and
                 single target). Rings and trinkets are tried against each worn one. Possible set losses are shown
                 separately. With zero modeled miss rates, hit losses also show a score assuming spare hit.
"""
import argparse
import sys

from model.model_modes import (EVEN, SLOT_NAMES, evaluate_gear, load_inputs, merged, print_weights, pull_list,
                               skipped_pulls)


def gear(m, data, d, pulls, out):
    """Print the general-purpose weights and each item comparison (--gear)."""
    items = data.get("items") or {}
    result = evaluate_gear(m, data, d, pulls)
    rows, weights = result["rows"], result["weights"]
    how = f"averaged over {len(pulls)} pulls" if pulls else "one run at the file's START_MANA and T_PULL"
    print(f"General-purpose weights (buff-independent; mean of the {d['FIGHT']['N_MOBS']:g}-mob pull and single "
          f"target, {how}):", file=out)
    print("   ", {k: round(float(v), 2) for k, v in weights.items()}, file=out)
    print(f"    Hit: +1% is worth {result['hit_up']:.2f}; -1% costs {result['hit_down']:.2f} "
          f"({result['hit_note']})", file=out)
    _print_upgrades(rows, items, out)
    _print_close_and_worse(rows, out)
    _print_unscored(result, items, out)
    return rows


def _print_upgrades(rows, items, out):
    """Print the rows that gain at least EVEN, with their notes."""
    up = [x for x in rows if x["delta"] >= EVEN]
    print(f"\nUpgrades ({len(up)} of {len(rows)} usable items in your "
          f"{'bags and bank' if items.get('bank') else 'bags'}):",
          file=out)
    for x in up:
        r, old = x["item"], x["old"]
        tag = f"+{x['delta']:.1f}" + (f" (worst case {x['worst']:+.1f})" if x["worst"] is not None else "")
        over = f"over {old['name']}" if old else "into an empty slot"
        print(f"  {tag:>22}  {r['name']} ({x['where']}) {over} [{SLOT_NAMES.get(x['slot'], x['slot'])}]", file=out)
        for n in x["notes"]:
            print(f"  {'':>22}    {n}", file=out)
    if not up:
        print("  none", file=out)


def _print_close_and_worse(rows, out):
    """Print the rows within EVEN of the worn item and the rows that lose."""
    even = [x for x in rows if -EVEN < x["delta"] < EVEN]
    if even:
        print(f"\nAbout the same (within {EVEN}): " + "; ".join(
            f"{x['item']['name']} {x['delta']:+.2f}" + (f" over {x['old']['name']}" if x["old"] else "")
            + (f" ({', '.join(x['extras'])})" if x["extras"] else "") for x in even),
            file=out)
    rest = [x for x in rows if x["delta"] <= -EVEN]
    if rest:
        print("\nNot upgrades: " + "; ".join(
            f"{x['item']['name']} {x['delta']:+.1f}" + (f" ({', '.join(x['extras'])})" if x["extras"] else "")
            for x in rest), file=out)


def _print_unscored(result, items, out):
    """Print the items left out and why, and when the bank was last scanned."""
    if result["unusable"]:
        print("Can't use: " + "; ".join(f"{r['name']} ({r.get('why_not')})" for r in result["unusable"]), file=out)
    if result["no_slot"]:
        print("Not scored (no slot this mode handles): " + "; ".join(
            f"{r['name']} ({r.get('equip_loc') or 'no slot'})" for r in result["no_slot"]), file=out)
    if result.get("no_shield"):
        print("Not scored (no shield worn to compare with): " + "; ".join(r["name"] for r in result["no_shield"]),
              file=out)
    bank_date = items.get("bank_date")
    if result["incomplete_weapons"]:
        print("Weapon comparisons missing damage or speed: " + "; ".join(result["incomplete_weapons"]), file=out)
    if not bank_date:
        print("Bank: not scanned yet (open your bank with the addon loaded, then export again).", file=out)
    elif not items.get("bank"):
        print(f"Bank: scanned {bank_date}; no gear in it.", file=out)
    else:
        print(f"Bank: scanned {bank_date}.", file=out)


def main(argv, m, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog="forever_prot_weights_model.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", help="fpl_export.py JSON file")
    ap.add_argument("--char", choices=("recorded", "buff-independent", "planned"), default="recorded")
    ap.add_argument("--per-pull", action="store_true", help="run once per recorded pull and average the weights")
    ap.add_argument("--gear", action="store_true", help="score the items in your bags and bank")
    args = ap.parse_args(argv)
    if not args.inputs:
        ap.error("--char, --per-pull and --gear need --inputs")
    data = load_inputs(args.inputs)
    char = "planned" if args.gear else args.char
    d, kept, extra = merged(m, data, char.replace("-", "_"))
    pulls = pull_list(data) if (args.per_pull or args.gear) else None
    if args.per_pull and not pulls:
        raise SystemExit("--per-pull: the inputs file has no pulls with a start mana and length")
    snap = data.get("snapshot") or {}
    skipped = skipped_pulls(data)
    print(f"inputs: {args.inputs} (snapshot #{snap.get('id')}, {snap.get('date') or 'no date'}, level "
          f"{snap.get('level')}, {len(pull_list(data))} pulls" + (f", {len(skipped)} left out" if skipped else "")
          + f"); CHAR {char}" + (" (--gear always uses it)" if args.gear and args.char != char else ""), file=out)
    pull_levels = (data.get("selection") or {}).get("pull_levels") or []
    if snap.get("level") is not None and any(level != snap["level"] for level in pull_levels):
        levels = ", ".join(str(level) for level in pull_levels)
        print(f"Projection for the level-{snap['level']} sheet using combat recorded at level {levels}.", file=out)
    note = ((data.get("checks") or {}).get("char_vs_pulls") or {}).get("text")
    if note and char == "recorded":
        print("CHAR recorded: " + note, file=out)
    if kept:
        print("kept from the model (not in the inputs): " + ", ".join(kept), file=out)
    if extra:
        print("in the inputs, not used by the model: " + ", ".join(extra), file=out)
    if skipped and pulls is not None:
        print(f"pulls left out ({len(skipped)}): " + "; ".join(skipped), file=out)
    try:
        if args.gear:
            gear(m, data, d, pulls, out)
        else:
            print_weights(m, d, pulls, out)
    except m.SurvivalRateError as e:
        raise SystemExit(str(e)) from e
    return 0
