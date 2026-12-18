"""The addon's advice table, AdviceData.lua (FPLAdvice): the talent order to level 60 and the consumables to keep up.

Talents: talent_path.py's order from the export's saved build, one {level, name, rank, max} per point. The search
takes minutes, so the order is kept in a plan file (--plan) and reused while the saved build is still on it. A new
search runs when there is no plan, the plan is another character's, the saved build is not the plan's start or the
build after one of its steps, the character is REPLAN_LEVELS levels past the plan's level, or --replan is given.
When a new event search ends on another build than the stored plan that still holds the saved build, both final
builds are played on the newest near whole runs (talent_builds.plan_check) and the stored order stays unless the new
one wins there (checked_plan).

Consumables: consumables.py's table by group (one of a group is up at a time). A group lists the consumables the
addon can tell are up: one with a buff ID the export's buff table has, a food (any Well Fed counts), or a weapon
oil (the addon asks the client whether the main hand has a temporary enchant, and names no oil when that read
fails). Sharpening stones and weightstones are left out: each fits only some weapon types. `buy` is the group's
item in the buying order within --budget gold per hour, the one the addon names when the bags hold none of the
group. Without a price file the groups have no `buy`.

  advice_data.py --inputs inputs.json --out AdviceData.lua [--sv FILE] [--plan FILE] [--kept FILE] [--replan] [--jobs N]
                 [--prices Auctionator.lua] [--realm NAME] [--budget GOLD]
"""
import argparse
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import talent_planning as tp
from pipeline import auction_data
from pipeline import consumable_values as cs
from pipeline import fpl_build
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes
from pipeline.generated import table_file, write_atomic
from pipeline import recordings

SCHEMA = 1
EVENT_RUNS, EVENT_BEAM = 1, 1     # talent_events settings for the refresh, a build time judgement
REPLAN_LEVELS = 3           # a plan this many levels old is searched again: stats and spell ranks have moved
Plan = dict[str, Any]       # talent-plan.json: schema, model, character_guid, level, saved ranks, steps
BUDGET = 0.5                # gold per hour of consumables the addon names when the bags hold none
CHECKED_WITHOUT_BUFF = ("food",)             # the addon counts any Well Fed as the food group's buff


def ranked(snap: dict) -> dict[str, int]:
    """{talent name: rank} for the snapshot's talents with a rank."""
    return {name: node["rank"] for name, node in tp.tree(snap)[0].items() if node["rank"] > 0}


def on_plan(plan: Plan, ranks: dict[str, int]) -> bool:
    """Whether a build is the plan's start or the build after one of its steps."""
    at = {name: rank for name, rank in plan["saved"].items() if rank > 0}
    if at == ranks:
        return True
    for step in plan["steps"]:
        at[step["name"]] = step["rank"]
        if at == ranks:
            return True
    return False


def remaining(plan: Plan, ranks: dict[str, int]) -> list[dict] | None:
    """The plan's steps after the build `ranks`, or None when that build is not on the plan."""
    at = {name: rank for name, rank in plan["saved"].items() if rank > 0}
    if at == ranks:
        return list(plan["steps"])
    for i, step in enumerate(plan["steps"]):
        at[step["name"]] = step["rank"]
        if at == ranks:
            return list(plan["steps"][i + 1:])
    return None


def points_of(steps: list[dict]) -> dict[str, int]:
    """{talent: points} the steps add."""
    out: dict[str, int] = {}
    for step in steps:
        out[step["name"]] = out.get(step["name"], 0) + 1
    return out


def checked_plan(old: Plan | None, new: Plan, ranks: dict[str, int],
                 check: Callable[[dict[str, int], dict[str, int]], tuple[bool | None, str]]) -> tuple[Plan, str | None]:
    """(plan, note): the new search's plan, or the old plan's remaining steps at the new plan's levels when the
    old plan still holds the saved build, both end at the same level, their final builds differ and the whole-run
    check does not find the new final build better. check(kept points, searched points) returns (better or None,
    note): talent_builds.plan_check. A search with one trial and a beam of one can reorder points that are tied
    within its noise (Toughness and Deflection at 57 and 58 on 16 December, archive validation/2026-12-16.md), so a
    stored order is replaced only on evidence."""
    try:
        if old is None or old["character_guid"] != new["character_guid"] or old.get("model") != new["model"]:
            return new, None
        rest = remaining(old, ranks)
    except (KeyError, TypeError):
        return new, None
    if not rest or len(rest) != len(new["steps"]):
        return new, None
    kept, searched = points_of(rest), points_of(new["steps"])
    if kept == searched:
        return new, None
    better, note = check(kept, searched)
    if better is None or better:
        return new, note
    steps = [dict(s, level=n["level"]) for s, n in zip(rest, new["steps"])]
    return dict(new, steps=steps, checked="whole runs"), f"kept the earlier talent order ({note})"


def usable(plan: Any, guid: str, level: int, ranks: dict[str, int], model: str = "described") -> bool:
    """Whether a stored plan still holds for this character, level and build, and came from this model ("events":
    recorded pulls, "described": fixed-duration event trials)."""
    try:
        return (plan["schema"] == SCHEMA and plan["character_guid"] == guid and plan.get("model") == model
                and plan["level"] <= level < plan["level"] + REPLAN_LEVELS and on_plan(plan, ranks))
    except (KeyError, TypeError):
        return False


def kept_usable(kept: Any, guid: str, level: int) -> bool:
    """Whether stored consumable groups still hold for this character and level."""
    try:
        return (kept["schema"] == SCHEMA and kept["character_guid"] == guid and bool(kept["consumables"])
                and kept["level"] <= level < kept["level"] + REPLAN_LEVELS and "budget" in kept)
    except (KeyError, TypeError):
        return False


# Groups an earlier config had that are now part of another: the scrolls moved into their stat's elixir group
# (facts consumable.armor_scroll_with_elixir, consumable.stat_scroll_with_elixir). regroup uses this for an item
# the config does not list, so stored groups merge even when the config does not load.
RENAMED_GROUPS = {"scroll armor": "armor", "scroll strength": "strength", "scroll agility": "agility",
                  "scroll intellect": "intellect"}


def regroup(groups: list[dict], entries: list[dict]) -> list[dict[str, Any]]:
    """Stored consumable groups put back into the groups the current config gives their items, so groups kept
    from an earlier config never name two consumables that do not stack. An item the config does not list takes
    its stored group, renamed by RENAMED_GROUPS. A merged group takes the kind of its first stored group (stored
    groups are best first) and the buy of its most valuable item that was a buy."""
    current = {e["item"]: e["group"] for e in entries}
    out: dict[str, dict[str, Any]] = {}
    buys: dict[str, list[dict]] = {}
    for g in groups:
        for item in g["items"]:
            name = current.get(item["item"], RENAMED_GROUPS.get(g["group"], g["group"]))
            out.setdefault(name, dict(group=name, kind=g["kind"], items=[]))["items"].append(item)
            if item["item"] == g.get("buy"):
                buys.setdefault(name, []).append(item)
    for name, g in out.items():
        g["items"].sort(key=lambda i: (-i["value"], i["name"]))
        if name in buys:
            g["buy"] = max(buys[name], key=lambda i: i["value"])["item"]
    return sorted(out.values(), key=lambda g: (-g["items"][0]["value"], g["group"]))


def regrouped(groups: list[dict]) -> list[dict[str, Any]]:
    """regroup on the current config; when the config does not load, only RENAMED_GROUPS moves stored items."""
    try:
        entries = cs.load_config()
    except (ValueError, OSError, KeyError):
        entries = []
    return regroup(groups, entries)


def load_plan(path: Path) -> Any:
    """The stored plan, or None when there is none that reads."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def new_plan(inputs: Path, sv: str, guid: str, jobs: int = 1, history: Path | None = None,
             rotation: Path | None = None) -> Plan:
    """A plan from the talent search on the export: the saved ranks it starts from and one step per point. With the
    dungeon history and the rotation table the search plays the builds on the event simulator (talent_events.py,
    EVENT_RUNS runs and a beam of EVENT_BEAM to fit the refresh's step time); otherwise on talent_path's fights."""
    model = None
    if history is not None and rotation is not None:
        from pipeline import talent_history as te
        try:
            ctx, _, _, level, results = te.orders((inputs, sv, history, rotation, EVENT_RUNS, 1.0), beam=EVENT_BEAM,
                                                  jobs=jobs)
            model = "events"
        except ValueError:
            pass        # no band with complete pulls and an order: talent_path's fights stand in
    if model is None:
        args = (inputs, sv, list(tp.MOBS), None, None, tp.STEP, False, None, 1.0)
        ctx, level, results = tp.orders(args, jobs=jobs)
        model = "described"
    steps = [dict(level=s["level"], name=s["name"], rank=s["rank"], max=ctx.nodes[s["name"]]["max"],
                  value=round(s["value"], 1)) for s in results[0][1]["steps"]]
    return dict(schema=SCHEMA, model=model, character_guid=guid, level=level, snapshot_id=ctx.base.snap["id"],
                points=sum(ctx.saved.values()), saved={n: r for n, r in ctx.saved.items() if r > 0}, steps=steps)


def whole_run_check(args: argparse.Namespace, sv: str, level: int, kept: dict[str, int],
                    searched: dict[str, int]) -> tuple[bool | None, str]:
    """talent_builds.plan_check on the refresh's export, history and orders; (None, note) when it cannot run."""
    try:
        from pipeline import talent_builds
        return talent_builds.plan_check(args.inputs, sv, args.history, args.rotation, kept, searched, int(level),
                                        fpl_common.load_constants(), args.jobs)
    except Exception as exc:  # any failure of the check keeps the search's order
        return None, f"no whole-run check of the talent order ({exc!r})"


def talents_table(plan: Plan) -> dict[str, Any]:
    """The plan as the addon reads it: the level and points it starts from, and the steps."""
    return dict(level=plan["level"], points=plan["points"],
                steps=[{k: s[k] for k in ("level", "name", "rank", "max")} for s in plan["steps"]])


def consumable_groups(table: list[dict], level: int, budget: float = BUDGET,
                      exported: dict | None = None) -> list[dict[str, Any]]:
    """[dict(group, kind, items, buy)] from consumables.rows' table, the group with the most valuable item first.
    items: the group's valued consumables the addon can check, best first, each dict(item, name, level, value) and
    buff where the config has one. buy: the item ID the buying order holds for the group within the budget, left
    out when it has none. The budget is gold per hour over the buying order of the groups the addon can check, at
    this level. exported: the export's buff table; a consumable whose buff it lacks is left out, since a snapshot
    taken with that buff up stops the export."""
    checked = [r for r in table if r["kind"] in CHECKED_WITHOUT_BUFF
               or (r["kind"] == "weapon" and "weapon_damage" not in (r.get("effect") or {"weapon_damage": 0}))
               or (r.get("buff") and (exported is None or r["buff"] in exported))]
    bought, spent = {}, 0.0
    for step in cs.ladder(checked, level):
        spent += step["per_hour"]
        if spent > budget + 1e-9:
            break
        bought[step["row"]["group"]] = step["row"]["item"]
    groups: dict[str, dict[str, Any]] = {}
    for r in checked:
        if r["kind"] not in cs.KEPT_UP or (r["value"] or 0) <= 0:
            continue
        item = dict(item=r["item"], name=r["name"], level=r["level"], value=round(r["value"], 1))
        if r.get("buff"):
            item["buff"] = r["buff"]
        groups.setdefault(r["group"], dict(group=r["group"], kind=r["kind"], items=[]))["items"].append(item)
    out = []
    for g in groups.values():
        g["items"].sort(key=lambda i: (-i["value"], i["name"]))
        if g["group"] in bought:
            g["buy"] = bought[g["group"]]
        out.append(g)
    return sorted(out, key=lambda g: (-g["items"][0]["value"], g["group"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="AdviceData.lua")
    parser.add_argument("--plan", type=Path, help="Where the talent order is kept between runs (JSON)")
    parser.add_argument("--kept", type=Path,
                        help="Where the consumable groups are kept for an export the model has no values for (JSON)")
    parser.add_argument("--history", type=Path,
                        help="dungeon-history.json: with --rotation, search the talent order on the event simulator")
    parser.add_argument("--rotation", type=Path, help="RotationData.lua whose band orders the event search plays")
    parser.add_argument("--replan", action="store_true",
                        help="Search the talent order again whatever the plan file holds")
    parser.add_argument("--jobs", type=int, default=2, help="Processes for the talent search")
    parser.add_argument("--prices", type=Path,
                        help="Auctionator.lua (default: beside the SavedVariables file the inputs name)")
    parser.add_argument("--realm", help="Realm name in Auctionator's database (default: the one with most prices)")
    parser.add_argument("--budget", type=float, default=BUDGET, metavar="GOLD",
                        help="Gold per hour of consumables the addon names when the bags hold none")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        sv = args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"]
        snap, _, _ = recordings.saved_character(data, fpl_sv.load_sv(sv), consts)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot build the advice table: {exc!r}\n")
    guid, level = snap["header"]["guid"], fpl_sv.level_of(snap)
    valid = False
    table, notes = dict(schema=SCHEMA, character_guid=guid, snapshot_id=snap["id"], level=level), []
    try:
        plan: Any = load_plan(args.plan) if args.plan else None
        events = args.history is not None and args.rotation is not None
        valid = usable(plan, guid, level, ranked(snap), "events" if events else "described")
        if valid and not args.replan:
            notes.append(f"talent order kept from {args.plan.name} (level {plan['level']})")
        else:
            old = plan
            plan = new_plan(args.inputs, sv, guid, args.jobs, args.history if events else None,
                            args.rotation if events else None)
            if events and plan["model"] == "events" and not args.replan:
                plan, note = checked_plan(old, plan, ranked(snap), lambda kept, searched: whole_run_check(
                    args, sv, level, kept, searched))
                if note:
                    notes.append(note)
            if args.plan:
                write_atomic(args.plan, json.dumps(plan, indent=1, sort_keys=True) + "\n")
            notes.append(f"talent order searched: {len(plan['steps'])} points")
        table["talents"] = talents_table(plan)
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        if valid:
            table["talents"] = talents_table(plan)
            notes.append(f"kept the matching talent order after the search failed ({exc!r})")
        else:
            notes.append(f"no talent order ({exc!r})")
    try:
        try:
            _, prices = auction_data.realm_prices(args.prices or Path(sv).with_name("Auctionator.lua"), args.realm)
        except (ValueError, OSError) as exc:
            prices = {}
            notes.append(f"no prices, so nothing to buy is named ({exc!r})")
        rows = cs.rows(fpl_build.load_model(), data, cs.load_config(), prices)
        table["consumables"] = consumable_groups(rows, level, args.budget, consts.get("buffs"))
        table["budget"] = args.budget
        notes.append(f"{len(table['consumables'])} consumable groups")
        if args.kept and table["consumables"]:
            write_atomic(args.kept, json.dumps(dict(schema=SCHEMA, character_guid=guid, level=level,
                                                         budget=args.budget, consumables=table["consumables"]),
                                                    indent=1, sort_keys=True) + "\n")
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        # The model has no value for a consumable when healing covers all the damage of the export's pulls. The
        # groups of the last export that had values stand in, so the addon's prep list is not emptied.
        kept: Any = load_plan(args.kept) if args.kept else None
        if kept_usable(kept, guid, level):
            table["consumables"], table["budget"] = regrouped(kept["consumables"]), kept["budget"]
            notes.append(f"consumables kept from {args.kept.name} (level {kept['level']}): no values from this export "
                         f"({exc!r})")
        else:
            notes.append(f"no consumables ({exc!r})")
    if "talents" not in table and "consumables" not in table:
        parser.exit(2, "Cannot build the advice table: " + "; ".join(notes) + "\n")
    write_atomic(args.out, table_file("FPLAdvice", "pipeline/advice_data.py", table))
    print("; ".join(notes))
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
