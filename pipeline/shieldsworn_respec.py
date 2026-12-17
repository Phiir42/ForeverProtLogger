"""Price a respec into Shieldsworn against the talent points it costs, with the event simulator.

Shieldsworn sits in the Protection tree's seventh row, so it needs 30 points in Protection (5 per row, as the saved
tree's rows imply). A build with 27 Protection and 12 Retribution points has to move 4 points out of Retribution:
Pursuit of Justice (third row) must go once Retribution drops below 10, and two more points come out of Benediction,
Improved Judgement or Conviction. Shieldsworn takes one of the 4 freed points; the other 3 go to Iron Creed,
Toughness or Anticipation. Each build uses the talent planner's event trials; the report lists threat
and damage taken per second.

Talent values per rank, from the saved talent text at the current rank:
- Benediction: mana cost of instant spells -2% (10% at 5/5).
- Improved Judgement: Judgement cooldown -1 s (2 s at 2/2).
- Conviction: crit +2% (6% at 3/3), melee and Holy.
- Iron Creed: Holy Strike threat +10%, and damage taken -2% for 6 s after each Holy Strike (rank 1). The logs of
  9 Dec confirm the 2%: all 58 whole swings taken under its aura are within rounding of the armor formula x
  0.88 x 0.98. Rank 2 shows 20% threat and 4% reduction in the tooltip. The reduction averaged 4.01% in six
  groups of swings. The saved rank 3 text gives 30% threat and 6% reduction.
- Toughness increases armor from items by 2% per rank. Without item records it uses total armor.
- Anticipation: Defense +4, so dodge, parry and block +0.16% each.
"""
import argparse
import itertools
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import rotation_character as rt
from pipeline import talent_planning as tp
from pipeline.generated import write_atomic
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes

CURRENT = dict(Benediction=5, ImprovedJudgement=2, Conviction=3, IronCreed=1, Toughness=3, Anticipation=0)
RET_DROPS = ("Benediction", "ImprovedJudgement", "Conviction")
PROT_ADDS = ("IronCreed", "Toughness", "Anticipation")
CAPS = dict(IronCreed=3, Toughness=5, Anticipation=5)
NODE_NAMES = dict(Benediction="Benediction", ImprovedJudgement="Improved Judgement", Conviction="Conviction",
                  IronCreed="Iron Creed", Toughness="Toughness", Anticipation="Anticipation")


def check_build(snap):
    """Stop unless the snapshot's talents are the 27/12 build these respecs start from."""
    talents = snap.get("talents") or {}
    nodes = {n.get("name"): n.get("rank") for n in fpl_sv.as_list(talents.get("nodes")) if isinstance(n, dict)}
    found = {k: nodes.get(v) for k, v in NODE_NAMES.items()}
    expected = dict(CURRENT)
    problems = [f"{NODE_NAMES[k]} {found[k]} (expected {v})" for k, v in expected.items() if found[k] != v]
    if nodes.get("Pursuit of Justice") != 2:
        problems.append(f"Pursuit of Justice {nodes.get('Pursuit of Justice')} (expected 2)")
    if nodes.get("Shieldsworn"):
        problems.append("Shieldsworn is already taken")
    if talents.get("summary") != "0/27/12":
        problems.append(f"points {talents.get('summary')} (expected 0/27/12)")
    if problems:
        raise ValueError("this script prices respecs from the 0/27/12 build of 10 December; the snapshot has "
                         + "; ".join(problems))


def path_builds():
    """Keeping Pursuit of Justice: Retribution's first two rows hold exactly the 10 points its third row needs, so
    no point can leave Retribution. The talent points of levels 49-51 go to Protection (30 points), and level 52's
    to Shieldsworn. (name, ranks, shieldsworn) for the current build and each way to spend those points."""
    yield "Current (no Shieldsworn)", dict(CURRENT), False
    adds: tuple[str, ...]
    for step, adds in (("Level 49", ("IronCreed",)), ("Level 50", ("IronCreed", "IronCreed"))):
        ranks = dict(CURRENT)
        for a in adds:
            ranks[a] += 1
        yield f"{step}: +" + ", +".join(adds), ranks, False
    for adds in itertools.combinations_with_replacement(PROT_ADDS, 3):
        ranks = dict(CURRENT)
        for a in adds:
            ranks[a] += 1
        if any(ranks[k] > CAPS[k] for k in CAPS):
            continue
        yield "Level 51: +" + ", +".join(adds), ranks, False
        yield "Level 52: +" + ", +".join(adds) + ", +Shieldsworn", dict(ranks), True


def builds():
    """(name, ranks, shieldsworn) for the current build and every respec into Shieldsworn."""
    yield "Current (no Shieldsworn)", dict(CURRENT), False
    seen = set()
    for drops in itertools.combinations_with_replacement(RET_DROPS, 2):
        for adds in itertools.combinations_with_replacement(PROT_ADDS, 3):
            ranks = dict(CURRENT)
            for d in drops:
                ranks[d] -= 1
            for a in adds:
                ranks[a] += 1
            if any(ranks[k] > CAPS[k] for k in CAPS) or any(v < 0 for v in ranks.values()):
                continue
            key = tuple(sorted(ranks.items()))
            if key in seen:
                continue
            seen.add(key)
            name = "Shieldsworn; -" + ", -".join(drops) + "; +" + ", +".join(adds)
            yield name, ranks, True


def report(base, mobs_list, length, start, step, shared_cooldown=False, keep_pursuit=False):
    """Markdown table of threat and damage taken per second for each build and pull size, against the current
    talents."""
    fight0 = {k: base.fight[k] for k in rt.FIGHT_KEYS}
    lines = ["# Shieldsworn " + ("by level 52, keeping Pursuit of Justice" if keep_pursuit else "respec"), "",
             *(["Stats, spell ranks and enemies stay level 48's; only the talents change.",
                ""] if keep_pursuit else []),
             f"Level {base.char['LEVEL']:g} against level {fight0['MOB_LVL']:g} enemies, pull {length:g} s, starting "
             f"mana {start:.0%}. Threat and damage taken per second for each build's best priority.",
             "Shield Specialization: " + ("each strike's proc waits on and starts the blocks' 3 s cooldown (low case)."
                                          if shared_cooldown else "4% of maximum mana per landed strike, as the "
                                          "talent text reads (\"without ... triggering their cooldowns\")."), ""]
    ctx = tp.Context(base, mobs_list, length, start, step, shared_cooldown)
    rows = {}
    for name, ranks, sworn in (path_builds() if keep_pursuit else builds()):
        proposed = dict(ctx.saved)
        proposed.update({NODE_NAMES[k]: v for k, v in ranks.items()})
        proposed["Shieldsworn"] = int(sworn)
        if sworn and not keep_pursuit:
            proposed["Pursuit of Justice"] = 0
        result = tp.evaluate(ctx, proposed, full=True)
        if result:
            rows[name] = result
    current = rows["Current (no Shieldsworn)"]
    ordered = sorted(rows, key=lambda name: tp.value(ctx, rows[name], current), reverse=True)
    lines += [f"Each priority uses {tp.TRIALS} paired trials with a healer. Builds are sorted by the talent "
              "planner's combined value in Stamina equivalents.", ""]
    head = "| Build | " + " | ".join(f"{m} {'enemy' if m == 1 else 'enemies'}: threat / taken"
                                     for m in mobs_list) + " |"
    lines += [head, "|---|" + "---:|" * len(mobs_list)]
    for name in ordered:
        cells = []
        for m in mobs_list:
            r, c = rows[name][m], current[m]
            change = f" ({r['threat'] / c['threat'] - 1:+.1%})" if name != "Current (no Shieldsworn)" else ""
            taken = f" ({r['taken'] / c['taken'] - 1:+.1%})" if c["taken"] and change else ""
            cells.append(f"{r['threat']:.0f}{change} / {r['taken']:.1f}{taken}")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "Best priority of the top build:", ""]
    top = ordered[0]
    lines += [f"- {m} {'enemy' if m == 1 else 'enemies'}: {rows[top][m]['order']}" for m in mobs_list]
    lines += ["", "These enemies have no direct spell casts. These fights assume fixed movement, so Pursuit of "
              "Justice has no movement benefit. Each talent row requires five points in earlier rows.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--mobs", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--length", type=float)
    parser.add_argument("--start-mana", type=float)
    parser.add_argument("--step", type=float, default=0.5, help=argparse.SUPPRESS)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--keep-pursuit", action="store_true",
                        help="Keep Pursuit of Justice: price the level 49-52 talent points instead of a respec")
    parser.add_argument("--shared-cooldown", action="store_true",
                        help="Low case: the strike's Shield Specialization proc shares the blocks' 3 s cooldown")
    args = parser.parse_args()
    data = model_modes.load_inputs(args.inputs)
    consts = fpl_common.load_constants()
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    base = rt.Character(data, db, consts)
    try:
        check_build(base.snap)
    except ValueError as exc:
        parser.exit(2, f"Cannot price the respec: {exc}\n")
    summary = data["log_summary"]
    text = report(base, args.mobs, args.length or summary["pull_s_median"],
                  args.start_mana if args.start_mana is not None else summary["start_mana_median_pct"] / 100,
                  args.step, args.shared_cooldown, args.keep_pursuit)
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
