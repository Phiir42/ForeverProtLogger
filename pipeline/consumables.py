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

import yaml

import _paths  # noqa: F401  (model/ on the import path)
from generated import write_atomic
import auction_prices
import fpl_build
import fpl_common
import model_modes

CONFIG = Path(__file__).resolve().parents[1] / "config" / "consumables.yaml"
KINDS = ("elixir", "flask", "food", "drink", "weapon", "scroll", "potion", "kit")
KEPT_UP = ("elixir", "flask", "food", "drink", "weapon", "scroll")      # kinds kept up for the whole session
CLASS_BUFF_KINDS = ("elixir", "scroll")     # kinds that do not stack with a class buff of the same stat
PER_DPS = 14            # attack power for 1 damage per second


def load_config(path=None):
    """The consumables of config/consumables.yaml (or the file at path), checked for the fields the rest needs."""
    with open(path or CONFIG, encoding="utf-8") as fh:
        config = yaml.safe_load(fh) or {}
    entries = config.get("consumables") or []
    class_buffs = config.get("class_buffs") or {}
    seen = set()
    for e in entries:
        missing = [k for k in ("name", "item", "level", "kind", "group", "effect") if k not in e]
        if missing:
            raise ValueError(f"{e.get('name') or e}: no {', '.join(missing)}")
        if e["kind"] not in KINDS:
            raise ValueError(f"{e['name']}: unknown kind {e['kind']!r}")
        if e["kind"] != "kit" and not (e.get("minutes") or e.get("cooldown")):
            raise ValueError(f"{e['name']}: needs minutes or a cooldown")
        if e["item"] in seen:
            raise ValueError(f"{e['name']}: item {e['item']} is listed twice")
        seen.add(e["item"])
        blocked = {k: class_buffs[k] for k in e["effect"] if k in class_buffs} if e["kind"] in CLASS_BUFF_KINDS else {}
        if blocked:
            e["blocked"] = blocked
            text = "; ".join(f"no {k} counted while {b} is up" for k, b in blocked.items())
            e["note"] = f"{e['note']}; {text}" if e.get("note") else text
    return entries


def uptime(e):
    """Share of the time the effect is up when it is used as often as it can be."""
    if e.get("cooldown") and e.get("minutes"):
        return min(1.0, e["minutes"] * 60 / e["cooldown"])
    return 1.0


def uses_per_hour(e):
    if e.get("cooldown"):
        return 3600 / e["cooldown"]
    return 60 / e["minutes"]


def swap(e, inputs):
    """The consumable's effect as the model's swap stats."""
    c, a, t = inputs["CHAR"], inputs["ASSUMPTIONS"], inputs["TALENTS"]
    per_pull = min(1.0, a["PULL_INTERVAL"] / e["cooldown"]) if e.get("cooldown") else 1.0
    out = {}
    for key, amount in e["effect"].items():
        if key in e.get("blocked", {}):
            continue
        if key == "health":
            stat, amount = "Stamina", amount / (a["HP_PER_STA"] * a["KINGS"])
        elif key == "armor":
            stat, amount = "Armor", amount / t["TOUGHNESS"]
        elif key == "weapon_damage":
            stat, amount = "Attack power", amount / (c.get("W_SPEED") or c["SPEED"]) * PER_DPS
        elif key == "heal":
            stat, amount = "Use healing per pull", amount * per_pull
        elif key == "mana":
            stat, amount = "Use mana per pull", amount * per_pull
        else:
            stat = key
        out[stat] = out.get(stat, 0.0) + amount
    return out


def rows(model, data, entries, prices):
    """One dict per consumable: the entry's fields plus value (Stamina equivalents, averaged over the time between
    uses), price (copper per application, None without one), per_hour (gold per hour to keep it up), per_gold (value
    over per_hour; for a kit, value over its price in gold) and scan (the price's date)."""
    inputs, _, _ = model_modes.merged(model, data, "buff_independent")
    pulls = model_modes.pull_list(data)
    swaps = {e["name"]: s for e in entries if e["effect"] for s in [swap(e, inputs)] if s}
    plain = {k: v for k, v in swaps.items() if "Use healing per pull" not in v}
    try:
        values = model_modes.swap_values(model, inputs, pulls, plain, general=True) if plain else {}
    except model.SurvivalRateError:
        # Absorbs and block healing cover every hit of these pulls. Spell power, mana and the rest still have
        # value: count a tenth of the incoming damage as getting through and rank on that.
        inputs = {**inputs, "ASSUMPTIONS": {**inputs["ASSUMPTIONS"], "NET_FLOOR": model.FLOOR_SHARE}}
        values = model_modes.swap_values(model, inputs, pulls, plain, general=True)
    for name in swaps.keys() - plain.keys():
        try:
            values[name] = model_modes.swap_values(model, inputs, None, {name: swaps[name]}, general=False)[name]
        except model.SurvivalRateError:
            pass    # it heals more than the recorded fight deals: no value
    out = []
    for e in entries:
        value = values[e["name"]] * uptime(e) if e["name"] in values else None
        quote = prices.get(e["item"])
        price = quote["price"] / (e.get("charges") or 1) if quote else None
        hourly = price / 10000 * uses_per_hour(e) if price is not None and e["kind"] != "kit" else None
        cost = price / 10000 if e["kind"] == "kit" and price is not None else hourly
        out.append(dict(e, value=value, price=price, per_hour=hourly, scan=quote["date"] if quote else None,
                        per_gold=value / cost if value is not None and cost else None))
    return out


def best_first(group):
    return sorted(group, key=lambda r: (-(r["per_gold"] or 0), -(r["value"] or 0), r["name"]))


def ladder(table, level, kinds=KEPT_UP):
    """What to buy in order, as steps dict(row, replaces, value, per_hour, per_gold): each adds a consumable or
    puts a better one of the same group in its place, the most value per gold per hour first. A group's steps are
    the ones no mix of its other consumables beats (the upper hull of value against gold per hour), so following
    the list down to any row is the most value for that row's total cost."""
    groups = {}
    for r in table:
        if r["kind"] in kinds and r["level"] <= level and r["per_hour"] and (r["value"] or 0) > 0:
            groups.setdefault(r["group"], []).append(r)
    steps = []
    for group in groups.values():
        hull = []       # (cost, value, row), cost and value rising, value per cost falling
        for r in sorted(group, key=lambda r: (r["per_hour"], -r["value"])):
            if hull and r["value"] <= hull[-1][1]:
                continue
            while hull:
                c0, v0 = (hull[-2][0], hull[-2][1]) if len(hull) > 1 else (0.0, 0.0)
                if (hull[-1][1] - v0) * (r["per_hour"] - c0) <= (r["value"] - v0) * (hull[-1][0] - c0):
                    hull.pop()      # the last one costs more per value than going straight to r
                else:
                    break
            hull.append((r["per_hour"], r["value"], r))
        before = (0.0, 0.0, None)
        for cost, value, r in hull:
            steps.append(dict(row=r, replaces=before[2], value=value - before[1], per_hour=cost - before[0],
                              per_gold=(value - before[1]) / (cost - before[0])))
            before = (cost, value, r)
    return sorted(steps, key=lambda s: (-s["per_gold"], s["row"]["name"]))


def lasts(e):
    if e["kind"] == "kit":
        return "permanent"
    if e.get("cooldown") and not e.get("minutes"):
        return f"use, {e['cooldown'] / 60:g} min cooldown"
    m = e["minutes"]
    text = f"{m / 60:g} h" if m >= 60 else f"{m:g} min" if m >= 1 else f"{m * 60:g} s"
    return text + (f" of every {e['cooldown'] / 60:g} min" if e.get("cooldown") else "")


def effect_text(e):
    names = dict(health="health", armor="armor", weapon_damage="weapon damage", heal="health per use",
                 mana="mana per use")
    return ", ".join(f"{v:+g} {names.get(k, k)}" for k, v in e["effect"].items()) or "not valued"


def line(r, level):
    money = auction_prices.money
    cells = [r["name"] + (f" (level {r['level']})" if r["level"] > level else ""),
             effect_text(r), lasts(r), f"{r['value']:+.1f}" if r["value"] is not None else "",
             money(r["price"]) if r["price"] is not None else "no price",
             f"{r['per_hour']:.2f}" if r["per_hour"] is not None else "",
             f"{r['per_gold']:.1f}" if r["per_gold"] is not None else ""]
    return "| " + " | ".join(cells) + " |"


HEAD = ["| Consumable | Effect | Lasts | Value | Price each | Gold per hour | Value per gold per hour |",
        "|---|---|---|---:|---:|---:|---:|"]
SECTIONS = (("Elixirs and flasks", ("elixir", "flask")), ("Food and drink", ("food", "drink")),
            ("Weapon oils and stones", ("weapon",)), ("Scrolls", ("scroll",)), ("Potions and runes", ("potion",)))


def report(table, level, realm, scan):
    """Markdown: what to buy in order at this level, then every group in full, then the kits."""
    lines = ["# Consumables by value per gold", "",
             f"Level {level:g}. Prices: Auctionator, {realm}, scan of {scan or 'unknown date'}, lowest price per "
             "application. Value is in Stamina equivalents while the effect is up, from the stat model on the "
             "export's character (general score). Gold per hour is the cost of keeping the effect up for an hour "
             "of play.", "",
             "## What to buy, in order", "",
             "Each row adds a consumable, or puts a better one of the same group in its place (two of a group are "
             "taken not to stack). The rows are in order of value per gold per hour, so stopping at any row gives "
             "the most value for that row's total cost. Potions are not on this list.", "",
             "| Consumable | Effect | Lasts | Price each | Adds | For gold per hour | Value per gold per hour | "
             "Total value | Total gold per hour |", "|---|---|---|---:|---:|---:|---:|---:|---:|"]
    total = hourly = 0.0
    for s in ladder(table, level):
        r = s["row"]
        total += s["value"]
        hourly += s["per_hour"]
        name = r["name"] + (f" in place of {s['replaces']['name']}" if s["replaces"] else "")
        lines.append(f"| {name} | {effect_text(r)} | {lasts(r)} | {auction_prices.money(r['price'])} | "
                     f"{s['value']:+.1f} | {s['per_hour']:.2f} | {s['per_gold']:.1f} | {total:+.1f} | "
                     f"{hourly:.2f} |")
    lines.append("")
    for title, kinds in SECTIONS:
        part = [r for r in table if r["kind"] in kinds]
        if not part:
            continue
        lines += [f"## {title}", ""]
        if "potion" in kinds:
            lines += ["Gold per hour is with one used on every cooldown; a potion kept for a pull that goes wrong "
                      "costs its price once. Anything that heals is valued on the recorded fight's mean pull, not "
                      "the general score.", ""]
        lines += HEAD
        groups = {}
        for r in part:
            groups.setdefault(r["group"], []).append(r)
        for group in sorted(groups.values(), key=lambda g: -max((r["per_gold"] or 0) for r in g)):
            lines += [line(r, level) for r in best_first(group)]
        notes = [f"{r['name']}: {r['note']}" for r in part if r.get("note")]
        lines += ["", *(["Notes: " + "; ".join(notes) + ".", ""] if notes else [])]
    kits = [r for r in table if r["kind"] == "kit"]
    if kits:
        lines += ["## Armor kits", "",
                  "Permanent, one on each of chest, legs, hands and feet. Value per gold is for one kit on a slot "
                  "with no enchant.", "",
                  "| Kit | Effect | Value | Price each | Value per gold |", "|---|---|---:|---:|---:|"]
        for r in best_first(kits):
            name = r["name"] + (f" (level {r['level']})" if r["level"] > level else "")
            lines.append(f"| {name} | {effect_text(r)} | {r['value']:+.1f} | "
                         f"{auction_prices.money(r['price']) if r['price'] is not None else 'no price'} | "
                         f"{'%.1f' % r['per_gold'] if r['per_gold'] is not None else ''} |")
        lines.append("")
    return "\n".join(lines)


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
        realm, prices = auction_prices.realm_prices(source, args.realm)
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
