"""Talent builds compared over whole recorded dungeon runs, with mana, cooldowns and Forbearance carried from pull to
pull (carried_runs), as a check on talent_events.py's search, which plays one pull at a time.

Each build is the saved build plus the points a --build names. Every pull of every run takes the build's effects
against the saved ranks (talent_effects.TalentEffects.build_case, the same effects the search uses) and plays the
installed orders under the addon's Auto switch and emergency ladder (run_trials.play), with the same dice for every
build. A run logged before Shieldsworn was taken (its sheets have no Shieldsworn) plays with Shieldsworn added, so
every build starts from the saved build's Protection points.

A build that changes your maximum health starts each pull at the recorded share of it (pull_sim keeps the health
share when maximum health changes). Stats, gear, spell ranks and enemies stay each log's.

The report gives each build against the saved build over all runs, each run weighted by its level as the history is
(run_trials.weights): the change in survival cost (the healer's mana, your lowest health and the group's damage, in
the healer's pool, live_encounters.survival_costs), threat, damage done and taken, in percent of the saved build's
totals with two paired standard errors, and the mana the pulls open with. Builds with the same number of points can
be read against each other: the paired errors hold between any two of them.
"""
import argparse
import multiprocessing
import os
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401
import replay_experiment as rx
import run_trials as rt
import talent_planning as tp
from talent_effects import TalentEffects

SAVED = "saved build"
# Paired trials per run and build, as run_orders.py's: twenty gave paired standard errors of 0.2 to 0.4 percent of the
# survival cost on the two runs of 14 and 16 December (docs/validation/2026-12-16.md, "Talent builds over whole runs").
RUNS = 20
WORK = Path(__file__).resolve().parents[1] / "inputs" / "auto"


def parse_build(text):
    """(label, {talent: points added}) from "label=Talent+3,Other Talent+1"; a negative number takes points off."""
    label, _, spec = text.partition("=")
    if not spec:
        raise ValueError(f"--build {text!r}: expected label=Talent+points,...")
    out = {}
    for part in spec.split(","):
        name, sign, n = part.strip().rpartition("+") if "+" in part else part.strip().rpartition("-")
        if not name or not n.strip().isdigit():
            raise ValueError(f"--build {text!r}: {part!r} is not Talent+points")
        out[name.strip()] = out.get(name.strip(), 0) + int(n) * (1 if sign == "+" else -1)
    return label.strip(), out


def ranks_of(saved, nodes, added):
    """The saved ranks with `added`, checked against the tree's maximum ranks."""
    out = dict(saved)
    for name, n in added.items():
        if name not in nodes:
            raise ValueError(f"the tree has no talent named {name!r}")
        out[name] = out.get(name, 0) + n
        if not 0 <= out[name] <= nodes[name]["max"]:
            raise ValueError(f"{name} at rank {out[name]} of {nodes[name]['max']}")
    return out


def with_build(run, effects, ranks):
    """The run's pulls with the build's effects. A pull's starting health keeps its share of maximum health."""
    out = []
    for p in run:
        setup, encounter = effects.build_case(p.setup, p.encounter, ranks)
        start = p.start
        if start.health is not None and setup.char["HP"] != p.setup.char["HP"]:
            start = replace(start, health=start.health * setup.char["HP"] / p.setup.char["HP"])
        out.append(replace(p, setup=setup, encounter=encounter, start=start))
    return out


def run_reference(effects, run):
    """The saved ranks this run plays against: the saved build, without Shieldsworn where its sheets lack it, so the
    builds add Shieldsworn to a run logged before it was taken."""
    saved = dict(effects.ctx.saved)
    if saved.get("Shieldsworn") and not any(getattr(p.setup, "shieldsworn", False) for p in run):
        saved["Shieldsworn"] = 0
    return saved


def log_job(args):
    """One worker: every near run of one log played with every build. Returns plain rows."""
    template_path, sv, history_path, log, rotation_data, trials, builds, level = args
    import recorded_encounters as lsr
    consts, data, db = rx.load_export(Path(template_path), Path(sv) if sv else None)
    sessions = rx.history(Path(history_path), consts)
    orders = rt.installed(rotation_data)
    template = lsr.Template(data, db, consts)
    ctx = tp.make_context(Path(template_path), Path(sv) if sv else None, tp.MOBS, None, None, tp.STEP, False, None,
                          1.0)
    effects = TalentEffects(ctx)
    level = level or int(ctx.base.char["LEVEL"])
    built = {label: ranks_of(ctx.saved, ctx.nodes, added) for label, added in builds}
    saved = dict(ctx.saved)
    rows = []
    for run, outside in rt.log_runs(template, Path(log), sessions):
        if not rt.near(run, level):
            continue
        ctx.saved = run_reference(effects, run)
        added = ctx.saved.get("Shieldsworn", 0) != saved.get("Shieldsworn", 0)
        played = {}
        for label, ranks in built.items():
            played[label] = rt.play(with_build(run, effects, ranks), orders, trials, 0, outside)
        ctx.saved = saved
        levels = [p.setup.char["LEVEL"] for p in run]
        rows.append(dict(log=Path(log).name, zone=run[0].zone, start=run[0].stamp, pulls=len(run),
                         bosses=sum(1 for p in run if p.boss), level=max(set(levels), key=levels.count),
                         shieldsworn_added=added, played=played))
    return rows


def opening(rows, label):
    """The mean mana the build's pulls open with, over the runs."""
    return sum(sum(t["opening"] for t in r["played"][label]) / len(r["played"][label]) for r in rows) / len(rows)


def report(rows, builds, level):
    """Markdown: the runs, then each build against the saved build."""
    w = rt.weights(rows, level)
    trials = len(rows[0]["played"][SAVED])
    lines = ["# Talent builds over whole runs", "",
             f"{len(rows)} runs, {sum(r['pulls'] for r in rows)} pulls, {trials} paired trials each, weighted to "
             f"level {level} by exp(-levels below / {rt.LEVEL_SCALE}). Mana, cooldowns and Forbearance carry from "
             "pull to pull. Each change is against the saved build, in percent of its weighted total, ± two paired "
             "standard errors. A lower survival cost is safer.", "",
             "| Run | Level | Pulls | Bosses | Weight | Shieldsworn added |", "|---|---:|---:|---:|---:|---|"]
    for r, wt in zip(rows, w):
        lines.append(f"| {r['zone']} {r['start'][:16]} | {r['level']} | {r['pulls']} | {r['bosses']} | {wt:.2f} "
                     f"| {'yes' if r['shieldsworn_added'] else 'no'} |")
    base = {f: rt.total(rows, w, SAVED, f) for f in ("survival", "threat", "dealt", "taken")}
    lines += ["", f"Saved build: survival cost {base['survival']:.1f} pools, threat {base['threat']:,.0f}, "
                  f"damage taken {base['taken']:,.0f}, pulls open with {opening(rows, SAVED):.0f} mana.", "",
              "| Build | Points added | Survival cost | Threat | Damage done | Damage taken | Opening mana |",
              "|---|---|---:|---:|---:|---:|---:|"]
    for label, added in builds:
        if label == SAVED:
            continue
        cells = []
        for field in ("survival", "threat", "dealt", "taken"):
            mean, se = rt.paired(rows, w, label, SAVED, field)
            cells.append(f"{100 * mean / base[field]:+.2f}% ± {200 * se / base[field]:.2f}")
        points = ", ".join(f"{name} {n:+d}" for name, n in added.items())
        mana = opening(rows, label) - opening(rows, SAVED)
        lines.append(f"| {label} | {points} | {' | '.join(cells)} | {mana:+.0f} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", type=Path, required=True,
                        help="An export whose snapshot is whole; its saved talents are the base build")
    parser.add_argument("--sv", type=Path, help="SavedVariables matching the template")
    parser.add_argument("--history", type=Path, default=WORK / "dungeon-history.json")
    parser.add_argument("--rotation-data", type=Path, default=WORK / "RotationData.lua",
                        help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--logs", type=Path, nargs="+", required=True, help="Combat logs holding the runs")
    parser.add_argument("--build", action="append", default=[], metavar="LABEL=TALENT+N,...",
                        help="A build: the saved build plus these points (repeatable)")
    parser.add_argument("--runs", type=int, default=RUNS, help="Paired trials per run and build")
    parser.add_argument("--level", type=int, help="The level the runs are weighted to (default: the template's)")
    parser.add_argument("--workers", type=int, help="Logs played at once (default: one fewer than the processors)")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        builds = [(SAVED, {})] + [parse_build(b) for b in args.build]
    except ValueError as exc:
        parser.error(str(exc))
    jobs = [(str(args.template), str(args.sv) if args.sv else None, str(args.history), str(log),
             str(args.rotation_data), args.runs, builds, args.level) for log in args.logs]
    workers = args.workers or max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
    if workers == 1:
        rows = [r for job in jobs for r in log_job(job)]
    else:
        with multiprocessing.Pool(min(workers, len(jobs))) as pool:
            rows = [r for part in pool.map(log_job, jobs) for r in part]
    if not rows:
        parser.exit(2, "No near dungeon run in these logs.\n")
    rows.sort(key=lambda r: r["start"])
    level = args.level or max(r["level"] for r in rows)
    rx.emit(report(rows, builds, level), args.report)


if __name__ == "__main__":
    main()
