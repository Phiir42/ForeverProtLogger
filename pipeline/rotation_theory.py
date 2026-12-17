"""Compare event priorities for a described fight or check spell formulas against a recorded export."""

import argparse
from collections import Counter
from dataclasses import replace
from pathlib import Path
import re

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import ability_formulas as af
from pipeline import event_objectives
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline.generated import write_atomic
from pipeline import live_encounters as le
from model import model_modes
from model import pull_sim as ps
from model.pull_rules import GROUND, JUDGE, SHIELD, STRIKE
from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history
from pipeline.rotation_character import Character, FIGHT_KEYS, parse_overrides, rules_for, typical_haste
from pipeline.rotation_ranks import trainer_check

TRIALS = 16  # paired trials per described order, a judgement for interactive reports


def event_choices(sheet, fight, mobs, length, start, floor=0., boss=False):
    """Compare legal priority orders on the same encounter, with an optional prevention floor."""
    if mobs < 1 or length <= 0 or not 0 <= start <= 1 or not 0 <= floor <= 1:
        raise ValueError("Use positive enemy counts and duration, with start and floor between zero and one")
    case = le.healed(replay.described_pull(sheet, fight, mobs, length, start))
    if boss:
        if mobs != 1:
            raise ValueError("The described boss encounter needs one enemy")
        case = sheet, replace(case[1], mobs=(replace(case[1].mobs[0], boss=True),)), case[2]
    cases = [(1., case)]
    keys: dict[tuple[tuple[str, ...], bool], None] = {}
    for order, reserve, _ in history.candidates(sheet.spells, boss):
        for names in event_objectives.limits(tuple(order), sheet.spells):
            if names:
                keys[names, reserve] = None
    if not keys:
        raise ValueError("No learned rotation spells for this level")
    rows = [le.measure(cases, key, 0., TRIALS, 0, paired=True) for key in keys]
    eligible = rows
    if floor:
        idle = le.measure(cases, ((), False), 0., TRIALS, 0)
        safest = min(r["taken"] for r in rows)
        limit = safest + (1 - floor) * max(0., idle["taken"] - safest)
        eligible = [r for r in rows if r["taken"] <= limit]
    return case, rows, le.select(eligible)


def order_text(priority):
    ground = [n for n in priority if n.startswith(ps.GROUND)]
    return " > ".join(n for n in priority if n not in ground[1:])


def comparison_lines(case, rows, pick):
    sheet, enc, start = case
    order = pick["priority"]
    policy = replay.policy_for(order, pick["reserve"], sheet.spells)
    example = ps.Pull(sheet, enc, start, policy, seed=0).run()
    counts = Counter(n for _, n in example.casts)
    yield f"Selected priority from {len(rows)} orders. " + order_text(order)
    if pick["reserve"]:
        yield "Keep Holy Shield mana before Consecration."
    if any(n.startswith(ps.GROUND + ' (Rank ') for n in order):
        yield "Use cheaper learned Consecration ranks when necessary."
    yield ""
    yield (f"{pick['threat']:.1f} threat per second, {pick['taken']/pick['seconds']:.1f} damage taken per second, "
           f"{start.mana - pick['spend']:.0f} ending mana and {pick['lowest']:.1%} mean lowest health.")
    yield "First trial in cast order. " + (", ".join(f"{t:.2f}s {n}" for t, n in example.casts) or "No casts.")
    yield "First trial counts. " + (", ".join(f"{n} {v}" for n, v in counts.items()) or "No casts.")
    yield ""
    yield "| Ability omitted | Change in TPS | Change in damage taken | Change in ending mana |"
    yield "|---|---:|---:|---:|"
    for name in dict.fromkeys(sheet.spells[n].family or n for n in order):
        smaller = tuple(n for n in order if (sheet.spells[n].family or n) != name)
        guard = pick["reserve"] and ps.SHIELD in smaller
        row = le.measure([(1., case)], (smaller, guard), 0., TRIALS, 0)
        yield (f"| {name} | {row['threat']-pick['threat']:+.1f} | {row['taken']-pick['taken']:+.1f} "
               f"| {pick['spend']-row['spend']:+.1f} |")
    yield ""


def sworn(sheet):
    """The saved event setup already includes any learned Shieldsworn reduction."""
    if sheet.shieldsworn or ps.STRIKE not in sheet.spells:
        return sheet
    return replay.with_saved_talents(sheet, {"Shieldsworn": (1, "")})


def theory(ch, mob_level, mobs_list, length, start, armor=None, floor=0., shieldsworn=False, boss=False):
    """Show paired trials, the first example and the cost of omitting each ability in cast order."""
    fight = {k: ch.fight[k] for k in FIGHT_KEYS}
    if mob_level is not None and mob_level != fight["MOB_LVL"]:
        fight.update(MOB_LVL=mob_level, MOB_ARMOR=af.mob_armor(mob_level))
    if armor is not None:
        fight["MOB_ARMOR"] = armor
    c = ch.char
    lines = [f"# Theoretical rotation at level {c['LEVEL']:g}", "",
             f"Snapshot {ch.data['snapshot']['id']}, {ch.which} sheet. Spell power {c['SP']:g}, attack power "
             f"{c['AP']:g}, weapon {c['W_MIN']:g} to {c['W_MAX']:g} at {c['SPEED']:g} s, hit {c['HIT']:g}%, "
             f"crit {c['CRIT']:g}%, mana {c['MANA']:g}.",
             f"Level {fight['MOB_LVL']:g} enemies with {fight['MOB_ARMOR']:.0f} armor swing for "
             f"{fight['MOB_RAW_HIT']:g} every {fight['MOB_SPEED']:g} s. Duration {length:g} s, opening "
             f"mana {start:.0%}. Each order uses {TRIALS} paired event trials with the group healer. "
             "The comparison checks survival, then threat, then damage. Enemy lifetimes are fixed.", ""]
    if floor:
        lines += [f"Require {floor:.0%} of the largest damage reduction relative to making no casts.", ""]
    if c["LEVEL"] != ch.export_level:
        lines += ["A projected level changes the spell ranks and learned abilities. Other stats and passive "
                  "talents stay at their exported values unless explicitly changed.", ""]
    missing = trainer_check(ch.snap, c["LEVEL"])
    if missing:
        lines += ["Check with a trainer for " + ", ".join(missing) + ".", ""]
    for mobs in mobs_list:
        args = dict(fight, N_MOBS=mobs)
        sheet = replay.event_setup(ch, args)
        lines.extend([f"## {mobs} {'boss' if boss else 'enemy' if mobs == 1 else 'enemies'}", ""])
        if ps.FURY in sheet.spells:
            scale = ps.gcd_scale(sheet.char)
            lines += [f"Seal of Fury starts a {sheet.spells[ps.FURY].global_cooldown(ps.FURY, scale):.3f} s global "
                      "cooldown. Holy Strike keeps its 1.5 s global cooldown.", ""]
        lines.extend(comparison_lines(*event_choices(sheet, args, mobs, length, start, floor, boss)))
        if shieldsworn:
            lines.extend(["### Shieldsworn", ""])
            if sheet.shieldsworn:
                lines += ["The saved build already includes Shieldsworn.", ""]
            elif c["LEVEL"] < 40 or ps.STRIKE not in sheet.spells:
                lines += ["Shieldsworn needs 30 earlier Protection points and Holy Strike.", ""]
            else:
                lines.extend(comparison_lines(*event_choices(sworn(sheet), args, mobs, length, start, floor, boss)))
    lines += ["## Assumptions", "", "Enemies swing and move according to the described fight. No enemy spell "
              "schedule is supplied. A hypothetical talent change leaves the other points in place.", ""]
    lines += [f"- {k} {v}" for k, v in af.ASSUMED_RULES.items()]
    return "\n".join(lines) + "\n"


FORMULA_KEYS = ("SOF_BASE", "JOF_BASE", "HSTRIKE_BASE", "CONS_TICK", "HSHIELD_DMG", "OWN_MISS", "MOB_DODGE",
                "MOB_PARRY", "GLANCE", "JUDGE_MISS", "JUDGE_CRIT", "CONS_MISS", "HSH_MISS")
PER_HIT = dict(SOF_BASE="C_SOF", JOF_BASE="C_JOF", HSTRIKE_BASE="C_HSTRIKE", CONS_TICK="C_CONS",
               HSHIELD_DMG="C_HSHIELD")
HIT_NAMES = dict(SOF_BASE="Seal of Fury hit", JOF_BASE="Judgement of Fury", HSTRIKE_BASE="Holy Strike's Holy part",
                 CONS_TICK="Consecration tick", HSHIELD_DMG="Holy Shield block")


def per_cast(rules, mobs=1):
    """Analytical threat and mana per use for comparing the formulas to measured values."""
    r = rules
    ticks = r.consecration_ticks
    def ground(primary, extra):
        return ticks * (min(mobs, 4) * primary + max(0, mobs - 4) * extra)
    rows = {"White swings + Seal of Fury, per second": (r.base_threat_per_second + r.fury_threat_per_second, None)}
    for label, name, threat in (("Judgement of Fury", JUDGE, None), ("Holy Strike", STRIKE, None),
                                ("Holy Shield, all 4 blocks", SHIELD, 4 * r.shield_threat_per_proc)):
        if name in r.actions:
            rows[label] = (r.actions[name].threat if threat is None else threat, r.actions[name].cost)
    for name, a in sorted(r.actions.items()):
        if a.family == GROUND or name == GROUND:
            primary = r.consecration_primary_threat_per_tick if name == GROUND else a.ground_primary_threat_per_tick
            extra = r.consecration_extra_threat_per_tick if name == GROUND else a.ground_extra_threat_per_tick
            rows[f"{name}, all 8 ticks"] = (ground(primary, extra), a.cost)
    return rows


def per_cast_table(rules, mobs, other=None):
    """Markdown rows of threat per use, mana and threat per mana for each ability on a pull of mobs enemies, with
    the log-fitted rules' threat beside them when other is given."""
    head = "| Ability | Threat per use | Mana | Threat per mana |"
    rows = per_cast(rules, mobs)
    lines = [head + (" Log threat |" if other else ""), "|---|---:|---:|---:|" + ("---:|" if other else "")]
    theirs = per_cast(other, mobs) if other else {}
    for k, (threat, cost) in rows.items():
        mana, ratio = (f"{cost:g}", f"{threat / cost:.2f}") if cost else ("", "")
        line = f"| {k} | {threat:.0f} | {mana} | {ratio} |"
        if other:
            line += f" {theirs[k][0]:.0f} |" if k in theirs else " |"
        lines.append(line)
    return lines


def _formula_lines(a, values):
    """Compare fitted and predicted values at the spell power of the logged hits."""
    lines = []
    for key in FORMULA_KEYS:
        log = (a.get(key) or {}).get("value")
        if log is None or key not in values:
            continue
        if key in PER_HIT:
            # Compare whole hits at the spell power the log's hits had, so a different slope shows up.
            coeff = PER_HIT[key]
            match = re.search(r"at spell power (\d+)", (a.get(key) or {}).get("note") or "")
            if not match or (a.get(coeff) or {}).get("value") is None:
                continue
            sp = int(match[1])
            mine, log = values[key] + values[coeff] * sp, log + a[coeff]["value"] * sp
            diff = mine - log
            lines.append(f"| {HIT_NAMES[key]} at {sp} spell power | {mine:.1f} | {log:.1f} | "
                         f"{diff:+.2f} ({diff / log:+.1%}) |")
            continue
        # below 0: spare hit or expertise, or a Judgement crit chance that a gear change would add to
        mine = max(0.0, values[key]) if key.endswith("_MISS") or key in ("JUDGE_CRIT",
            "MOB_DODGE", "MOB_PARRY")                 else values[key]
        diff = mine - log
        lines.append(f"| {key} | {mine:.4g} | {log:.4g} | {diff:+.3g} |")
    return lines


def check(paths, db_path=None):
    """Formula values against each export's log values, and the simulator's best order with each."""
    consts = fpl_common.load_constants()
    lines = ["# Formula values against the logs", ""]
    for path in paths:
        data = model_modes.load_inputs(path)
        db = fpl_sv.load_sv(db_path or data.get("saved_variables") or consts["paths"]["saved_variables"])
        level = data["selection"]["pull_levels"][0]
        recorded = {k: v["value"] for k, v in data["CHAR"]["recorded"].items()}
        ch = Character(data, db, consts, overrides=dict(LEVEL=level))
        fight = {k: ch.fight[k] for k in FIGHT_KEYS}
        values, picked = af.assumptions(ch.bases, level, fight["MOB_LVL"], recorded["HIT"], ch.coefficients,
                                        pull_crit(data), recorded.get("EXP") or 0.0)
        a = data["ASSUMPTIONS"]
        lines += [f"## {data['selection'].get('instance') or path.name}: level {level} against level "
                  f"{fight['MOB_LVL']:g}, {data['log_summary']['pulls']} pulls", "",
                  "| Value | Formula | Log | Difference |", "|---|---:|---:|---:|"]
        lines += _formula_lines(a, values)
        lines.append("")
        mobs = round(ch.fight["N_MOBS"])
        length = data["log_summary"]["pull_s_median"]
        start = data["log_summary"]["start_mana_median_pct"] / 100
        haste = typical_haste(data)
        out = {}
        for label, calibrated in (("formula", ch.formula_data(fight)), ("log", ch.log_data())):
            out[label], _ = rules_for(ch, calibrated, fight, haste=haste)
        lines += [f"Expected values per use for {mobs} enemies at {haste:g} attack speed. These formula checks "
                  "are independent of the priority comparison.", ""]
        lines += per_cast_table(out["formula"], mobs, out["log"])
        for label, formula in (("formula", True), ("log", False)):
            sheet = replay.event_setup(ch, fight, formulas=formula)
            if haste != 1:
                char = sheet.char
                speed = char.get("W_SPEED") or char["SPEED"]
                sheet = replace(sheet, char=dict(char, W_SPEED=speed, SPEED=speed / haste))
            _, _, pick = event_choices(sheet, fight, mobs, length, start)
            lines += ["", f"Event priority with {label} values. {order_text(pick['priority'])}, "
                      f"{pick['threat']:.1f} threat per second."]
        lines.append("")
    return "\n".join(lines)


def pull_crit(data):
    """The sheet's crit as the pulls had it: the recorded sheet less Rallying Cry's 10% when no pull had it."""
    crit = data["CHAR"]["recorded"]["CRIT"]["value"]
    missing = {b["name"] for b in (data["checks"].get("char_vs_pulls") or {}).get("snapshot_only")
               or [] if not b["pulls"]}
    return crit - 10 if "Rallying Cry of the Dragonslayer" in missing else crit


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, help="fpl_export.py file that supplies the character")
    parser.add_argument("--check", type=Path, nargs="+", help="Compare formula and log values for these exports")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--mob-level", type=float, help="Enemy level (default: the export's)")
    parser.add_argument("--mob-armor", type=float, help="Enemy armor (default: the export's, or a level estimate)")
    parser.add_argument("--mobs", type=int, nargs="+", default=[1, 2, 3, 5])
    parser.add_argument("--length", type=float, help="Pull length in seconds (default: the export's median)")
    parser.add_argument("--start-mana", type=float, help="Starting mana fraction (default: the export's median)")
    parser.add_argument("--recorded", action="store_true", help="Use the sheet as recorded, buffs included")
    parser.add_argument("--set", nargs="*", metavar="KEY=VALUE",
                        help="Change character or enemy values, such as LEVEL=48 SP=120 MOB_RAW_HIT=500")
    parser.add_argument("--min-prevention", type=float, default=0.0, metavar="SHARE",
                        help="Require at least this share (0-1) of the most "
                             "damage any order prevents")
    parser.add_argument("--shieldsworn", action="store_true",
                        help="Also run each fight with the Shieldsworn talent (Forever), everything else equal")
    parser.add_argument("--boss", action="store_true", help="Describe one boss, including Crusader opener trials")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not 0 <= args.min_prevention <= 1:
        parser.error("--min-prevention takes a share from 0 to 1")
    try:
        if args.check:
            text = check(args.check, args.sv)
        elif args.inputs:
            data = model_modes.load_inputs(args.inputs)
            consts = fpl_common.load_constants()
            db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
            ch = Character(data, db, consts, "recorded" if args.recorded else "buff_independent",
                           parse_overrides(args.set))
            summary = data["log_summary"]
            mobs = [round(ch.fight["N_MOBS"])] if "N_MOBS" in parse_overrides(args.set) else args.mobs
            if args.boss:
                mobs = [1]
            text = theory(ch, args.mob_level, mobs, args.length or summary["pull_s_median"],
                          args.start_mana if args.start_mana is not None else summary["start_mana_median_pct"] / 100,
                          args.mob_armor, args.min_prevention, args.shieldsworn, args.boss)
        else:
            parser.error("give --inputs or --check")
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot build the theoretical rotation: {exc!r}\n")
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
