"""What more mana does for you: damage, casts you could not pay for, fight time and sitting, outdoors and in dungeons.

    python -m research.mana_worth routes --setups SETUPS.json --inputs EXPORT.json --sv SAVE.lua --rotation RotationData.lua
        --json OUT.json [--only "duo quest" ...] [--chains 120]
    python -m research.mana_worth runs --inputs C:\\CharacterExport\\inputs\\auto --json OUT.json [--runs 24] LOG...
    python -m research.mana_worth gaps --inputs C:\\CharacterExport\\inputs\\auto --json OUT.json LOG...
    python -m research.mana_worth report OUT.json [MORE.json ...]

Decision: whether the gear scores and the orders price mana right. They play one pull and count each mana left at its end as
a fixed threat (rotation_cumulative's mana_value) and as no survival at all.

routes plays the outdoor routes of solo_play and duo_play with more mana per 5 s, Intellect or Spirit, with a bar that never
runs out (the most that any mana could give), and with every mix of a mana floor for Consecration and a line for drinking. It
follows each mana gained: spent, left over or lost at a full bar.

runs plays recorded dungeon runs with mana carried from pull to pull and enemies that die from damage (whole_kills), the panel's
way (mana_rules). A gift adds mana to every opening of one kind of pull. What the whole run gains for each mana given is what a
mana left at the end of the pull before is worth.

gaps simulates nothing. For every pause between two logged pulls it compares what more regeneration adds to the next opening in
three ways: as the scores had it to 26 December (the added rate times the pause, up to a full bar), as they have it since
(gear_trials.rested: each sheet fills its bar from the last pull's ending mana and stops when it is full), and through the pause
itself with your logged spending and drinks too (carried_runs.gap_mana).
Nothing in the game changes.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
import json
import math
import multiprocessing
from pathlib import Path
from statistics import fmean, median, stdev

from model import pull_sim as ps
from pipeline import gear_trials, sim_pool
from pipeline.generated import write_atomic
from research import duo_play as duo
from research import mana_income, mana_rules, solo_play as solo, whole_kills, whole_openers

STATS = (("MP5", 20), ("Intellect", 40), ("Spirit", 40))
FULL = "a bar that never runs out"
SPARES = 0., .2, .4, .6
DRINKS = 0., .1, .2, .3
GIFT = 200.           # mana. The step the gear scores price (gear_trials.MANA_STEP)


WAITS = ps.HAMMER, ps.EXORCISM      # need a certain target, so their cooldown alone doesn't say whether you could cast


# Outdoors


class Watched(ps.Pull):
    """A pull that also counts, for each spell of `order`, the seconds it was off cooldown with an enemy on you and your
    mana short of its cost (short), or of its cost and the floor the plan keeps (kept)."""
    order: tuple = ()
    floor: dict = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.short, self.kept, self.fighting = dict.fromkeys(self.order, 0.), dict.fromkeys(self.order, 0.), 0.

    def _advance(self, to):
        now, mana, on = self.now, self.mana, self.engaged > 0
        super()._advance(to)
        spent = self.now - now
        if not on or spent <= 0:
            return
        self.fighting += spent
        for name in self.order:
            spell = self.spells.get(name)
            if spell is None or name in WAITS or name.startswith("Seal of") and self.seal_up(name):
                continue
            ready = max(0., min(spent, self.now - max(now, self.ready.get(spell.family or name, 0.))))
            if mana < spell.cost:
                self.short[name] += ready
            elif mana < spell.cost + self.floor.get(name, 0.):
                self.kept[name] += ready


def watched(play, top):
    order = tuple(ps.FURY if n == solo.RIGHTEOUS else n for n in play.order)
    return type("Watched", (Watched,), dict(order=order, floor={n: play.spare * top for n in solo.COSTLY}))


def followed(kit, plan, seed):
    """solo_play.route with where the mana went, as sums over the route."""
    seen = dict(fights=0, opening=0., ending=0., lowest=0., paid=0., gained=0., seconds=0., dealt=0.,
                short={}, kept={}, casts={}, by={}, openings=[], endings=[])
    top = kit.blessed(plan.blessing).setup.char["MANA"]

    def watch(mana, pull, result):
        play = plan.one if len(pull.mobs) == 1 else plan.pack
        seal = pull.spells[ps.FURY if play.opener == solo.RIGHTEOUS else play.opener].cost      # cast before the fight
        seen["fights"] += 1
        seen["opening"] += mana / top
        seen["ending"] += result.mana_end / top
        seen["lowest"] += result.mana_min / top
        seen["paid"] += result.paid + seal * (mana >= seal)
        seen["gained"] += math.fsum(result.mana_gained.values())
        seen["seconds"] += result.seconds
        seen["dealt"] += math.fsum(result.damage_by_source.values())
        seen["openings"].append(round(mana / top, 3))
        seen["endings"].append(round(result.mana_end / top, 3))
        for part, found in (("short", pull.short), ("kept", pull.kept), ("by", result.damage_by_source)):
            for name, value in found.items():
                seen[part][name] = seen[part].get(name, 0.) + value
        for _, name in result.casts:
            seen["casts"][name] = seen["casts"].get(name, 0) + 1
    original = ps.Pull
    ps.Pull = watched(plan.pack, top)
    try:
        found = solo.route(kit, plan, seed, watch)
    finally:
        ps.Pull = original
    # Seconds a fight won takes with its share of the pauses, deaths and sitting.
    won = max(1, seen["fights"] - found["died"])
    return dict(seen, each=found["each"], sitting=found["sitting"], died=found["died"],
                whole=found["each"] + found["paused"] * seen["fights"] / won, lows=found["lows"])


def _routes(job):
    kit, plan, seeds = job
    return [followed(kit, plan, seed) for seed in seeds]


def fed(kit, ch, stat, amount):
    return replace(kit, setup=solo.with_stats(ch, kit, {stat: amount}))


def endless(kit):
    """The same bar, refilled faster than anything can empty it."""
    return replace(kit, setup=replace(kit.setup, char=dict(kit.setup.char, MP5=5e4)))


def route_arms(kit, ch, starts):
    """{name: (kit, plan, the arm it is compared with)}."""
    base = starts["alone"]
    out = {"panel": (kit, base, None), "played": (kit, starts["played"], "panel"), "group order": (kit, starts["group"], "panel")}
    for stat, amount in STATS:
        out[f"panel, {amount} {stat}"] = (fed(kit, ch, stat, amount), base, "panel")
        out[f"played, {amount} {stat}"] = (fed(kit, ch, stat, amount), starts["played"], "played")
    out[f"panel, {FULL}"] = (endless(kit), base, "panel")
    out[f"played, {FULL}"] = (endless(kit), starts["played"], "played")
    out["panel, Wisdom on you"] = (kit, replace(base, blessing=solo.WISDOM), "panel")
    for spare in SPARES:
        for drink in DRINKS:
            plan = replace(base, one=replace(base.one, spare=spare), pack=replace(base.pack, spare=spare), drink=drink)
            name = f"floor {spare:.0%}, drink under {drink:.0%}"
            out[name] = kit, plan, "panel"
            # What regeneration is worth to someone who never sits down, and to someone who does.
            if spare in (0., .4) and drink in (0., .3):
                out[f"{name}, 20 MP5"] = fed(kit, ch, "MP5", 20), plan, name
    return out


def scenes(kits, only=None):
    """{name: Kit}: the measured activities, and questing with every pause short and with three enemies in every fight."""
    out = {}
    for name in ("solo quest", "duo quest"):
        kit = kits[name]
        out[name] = kit
        for pause in (10., 20.):
            out[f"{name}, {pause:g} s pauses"] = replace(kit, pauses=(), pause=pause)
        out[f"{name}, 3 enemies"] = replace(kit, size=3, gather=solo.GATHER)
    return {k: v for k, v in out.items() if not only or k in only}


def play_routes(args):
    from pipeline import fpl_common, fpl_sv
    from pipeline.replay_experiment import load_orders
    from model import model_modes
    setups = json.loads(args.setups.read_text(encoding="utf-8"))
    kits, ch = duo.situations(model_modes.load_inputs(args.inputs), fpl_sv.load_sv(args.sv), fpl_common.load_constants(), setups)
    orders, out = load_orders(args.rotation), {}
    seeds = [args.rolls * 1_000_003 + c for c in range(args.chains)]
    parts = [seeds[i:i + 20] for i in range(0, len(seeds), 20)]
    with ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn")) as pool:
        for scene, kit in scenes(kits, args.only).items():
            arms = route_arms(kit, ch, duo.plans(orders, kit.setup))
            jobs = [(k, plan, part) for k, plan, _ in arms.values() for part in parts]
            played = list(pool.map(_routes, jobs))
            out[scene] = {name: dict(against=against, rows=[r for i in range(len(parts)) for r in played[n * len(parts) + i]])
                          for n, (name, (_, _, against)) in enumerate(arms.items())}
            write_atomic(args.json, json.dumps(dict(kind="routes", mana=kit.setup.char["MANA"], scenes=out)) + "\n")
    print(report([args.json]))


def change(old, new, key):
    """(share saved, two standard errors) of a route measure on paired routes."""
    gaps, mean = [a[key] - b[key] for a, b in zip(old, new, strict=True)], fmean(r[key] for r in old)
    return fmean(gaps) / mean, 2 * stdev(gaps) / math.sqrt(len(gaps)) / mean


def route_lines(doc):
    for scene, arms in doc["scenes"].items():
        yield from ("", f"## {scene}", "", "| Arm | Against | Fight, s | Sit, s | Fight and sit saved | All time saved | Opening mana | "
                    "Ending | Paid a fight | Damage a mana paid | Short of mana for the spell most often short, s a fight | Held back by the floor, s | Consecrations | "
                    "Deaths in 100 | Health, worst of 20 |", "|---|---|" + "---:|" * 13)
        for name, arm in arms.items():
            rows, old = arm["rows"], arms[arm["against"]]["rows"] if arm["against"] else None
            fights = sum(r["fights"] for r in rows)
            per = {k: sum(r[k] for r in rows) / fights for k in ("seconds", "opening", "ending", "paid", "dealt")}
            saved = ["{:+.1%} ± {:.1%}".format(*change(old, rows, k)) if old else "" for k in ("each", "whole")]
            short, kept = (max((sum(r[k].get(n, 0.) for r in rows) for n in rows[0][k]), default=0.) / fights for k in ("short", "kept"))
            lows = sorted(x for r in rows for x in r["lows"])
            ground = sum(r["casts"].get(ps.GROUND, 0) for r in rows) / fights
            yield (f"| {name} | {arm['against'] or ''} | {per['seconds']:.1f} | {fmean(r['sitting'] for r in rows):.1f} | {saved[0]} | "
                   f"{saved[1]} | {per['opening']:.0%} | {per['ending']:.0%} | {per['paid']:.0f} | {per['dealt'] / per['paid']:.2f} | "
                   f"{short:.1f} | {kept:.1f} | {ground:.2f} | {100 * sum(r['died'] for r in rows) / fights:.1f} | "
                   f"{lows[len(lows) // 20]:.0%} |")


# Dungeons


@dataclass(frozen=True)
class Gift(mana_rules.Rule):
    """The panel's way with `mana` more at the start of every pull of the kinds in `to`, as far as the bar holds it."""
    mana: float = 0.
    to: tuple = whole_openers.KINDS

    def begins(self, which, start, most):
        start = super().begins(which, start, most)
        return replace(start, mana=min(most, start.mana + self.mana)) if which in self.to else start


def run_arms():
    """{name: (stat to add or None, amount, Rule)}."""
    out = {whole_kills.BASE: (None, 0, Gift())}
    out.update({f"{amount} {stat}": (stat, amount, Gift()) for stat, amount in STATS})
    out[f"{GIFT:g} mana at every opening"] = None, 0, Gift(mana=GIFT)
    out.update({f"{GIFT:g} mana at every opening: {kind}": (None, 0, Gift(mana=GIFT, to=(kind,))) for kind in whole_openers.KINDS})
    out["every opening full"] = None, 0, Gift(mana=1e6)
    return out


def _run_job(job):
    template_path, sv, history_path, log, rotation, trials, seed, kills = job
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    template = whole_kills.recorded_encounters.Template(data, db, consts)
    level, orders = template.base.char["LEVEL"], whole_kills.installed(rotation)
    kit = {ps.JUSTICE: whole_kills.le.justice_spell(template.base), ps.EXORCISM: whole_kills.le.exorcism_spell(template.base)}
    kit = {name: spell for name, spell in kit.items() if spell is not None}
    rows = []
    found = whole_kills.read_log(template, log, rx.history(history_path, consts), Path(history_path).parent)
    for run, outside, fights in found:
        if not whole_kills.rt.near(run, level):
            continue
        plain = whole_kills.with_kit(whole_kills.with_kills(run, fights, kills), kit)
        kinds, played, shared = [whole_openers.kind(p) for p in run], {}, {}
        for name, (stat, amount, rule) in run_arms().items():
            mine = [replace(p, setup=mana_income.stepped(p.setup, stat, amount)) for p in plain] if stat else plain
            played[name] = whole_kills.play(mine, orders, rule, trials, seed, outside, True, {} if stat else shared,
                                            mana_rules.policy)
        levels = [p.setup.char["LEVEL"] for p in run]
        rows.append(dict(zone=run[0].zone, start=run[0].stamp, pulls=len(run), kills=kills, pace="kept",
                         level=max(set(levels), key=levels.count), template=level,
                         shown=[sum(fights[id(p)][0] is not None for p in run), 0], logged=sum(p.seconds for p in run),
                         kinds={which: kinds.count(which) for which in whole_openers.KINDS}, played=played))
    return rows


def play_runs(args):
    from research import flip_trials
    files = flip_trials.find(args.inputs)
    jobs = [(files.export, files.saved, files.history, log, files.rotation, args.runs, args.seed, args.kills) for log in args.logs]
    with ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn")) as pool:
        rows = [row for part in pool.map(_run_job, jobs) for row in part]
    rows.sort(key=lambda r: r["start"])
    write_atomic(args.json, json.dumps(dict(kind="runs", rows=rows)) + "\n")
    print(report([args.json]))


def gap_rows(run, outside):
    """Per pause of a run: the kind of the next pull, seconds, the logged and modeled opening share and, for each of STATS, the
    mana it adds to the opening as (the scores' way to 26 December, their way since, through the pause)."""
    checks, out = whole_kills.wr.gap_check(run, outside), []
    for before, pull, check in zip(run, run[1:], checks[1:]):
        if check is None:
            continue
        logged, modeled, rest = check
        top, added = pull.setup.char["MANA"], {}
        start = ps.Start(mana=logged)
        for stat, amount in STATS:
            more = mana_income.stepped(pull.setup, stat, amount)
            most = more.char["MANA"]
            scored, filled = (min(most - logged, gear_trials.rested(start, pull.setup, more, rest, left).item_mana)
                              for left in (None, before.mana_end / top))
            ended = before.at + before.seconds
            through = whole_kills.wr.gap_mana(more, before.mana_end, ended, pull.spent_before, pull.between, pull.at, outside)
            added[stat] = scored, filled, through - modeled
        out.append(dict(kind=whole_openers.kind(pull), rest=rest, logged=logged / top, modeled=modeled / top,
                        ended=before.mana_end / top, added=added))
    return out


def _gap_job(job):
    template_path, sv, history_path, log = job
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    template = whole_kills.recorded_encounters.Template(data, db, consts)
    found = whole_kills.read_log(template, log, rx.history(history_path, consts), Path(history_path).parent)
    return [dict(zone=run[0].zone, start=run[0].stamp, gaps=gap_rows(run, outside)) for run, outside, _ in found
            if whole_kills.rt.near(run, template.base.char["LEVEL"])]


def play_gaps(args):
    from research import flip_trials
    files = flip_trials.find(args.inputs)
    jobs = [(files.export, files.saved, files.history, log) for log in args.logs]
    with ProcessPoolExecutor(sim_pool.workers(), mp_context=multiprocessing.get_context("spawn")) as pool:
        rows = [row for part in pool.map(_gap_job, jobs) for row in part]
    write_atomic(args.json, json.dumps(dict(kind="gaps", rows=rows)) + "\n")
    print(report([args.json]))


def gap_lines(rows):
    gaps = [g for r in rows for g in r["gaps"]]
    yield from (f"{len(rows)} runs, {len(gaps)} pauses.", "",
                "| Next pull | Pauses | Median pause, s | Opening, logged | Modeled | "
                + " | ".join(f"{amount} {stat}: to 26 December | since | through the pause" for stat, amount in STATS) + " |",
                "|---|" + "---:|" * (4 + 3 * len(STATS)))
    for kind in (*whole_openers.KINDS, "all"):
        mine = [g for g in gaps if kind in (g["kind"], "all")]
        if mine:
            cells = [f"{fmean(g['added'][stat][i] for g in mine):.0f}" for stat, _ in STATS for i in range(3)]
            yield (f"| {kind} | {len(mine)} | {median(g['rest'] for g in mine):.0f} | {fmean(g['logged'] for g in mine):.0%} | "
                   f"{fmean(g['modeled'] for g in mine):.0%} | " + " | ".join(cells) + " |")


def worth(rows, arm, field):
    """(what a mana given is worth in `field`, two standard errors over the dice), summed over the runs."""
    total = var = given = 0.
    for r in rows:
        pairs = list(zip(r["played"][arm], r["played"][whole_kills.BASE], strict=True))
        gaps = [a["all"][field] - b["all"][field] for a, b in pairs]
        total += fmean(gaps)
        var += stdev(gaps) ** 2 / len(gaps)
        kind = arm.partition(": ")[2]
        given += GIFT * (r["kinds"][kind] if kind else r["pulls"])
    return (total / given, 2 * math.sqrt(var) / given) if given else (0., 0.)


def run_lines(rows):
    yield whole_kills.report(rows)
    yield from ("", "What one mana left at the end of a pull is worth to the rest of the run, by the pull it opens:", "",
                "| Next pull | Threat | Damage dealt | Seconds of fighting | Survival cost, thousandths of a healer pool |", "|---|" + "---:|" * 4)
    for arm in rows[0]["played"]:
        if arm.startswith(f"{GIFT:g} mana"):
            cells = ["{:+.2f} ± {:.2f}".format(*worth(rows, arm, f)) for f in ("threat", "dealt")]
            cells += ["{:+.5f} ± {:.5f}".format(*worth(rows, arm, "seconds")),
                      "{:+.4f} ± {:.4f}".format(*(1000 * x for x in worth(rows, arm, "survival")))]
            yield f"| {arm.partition(': ')[2] or 'any'} | " + " | ".join(cells) + " |"


def report(paths):
    lines = []
    for path in paths:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        lines += route_lines(doc) if doc["kind"] == "routes" else (gap_lines if doc["kind"] == "gaps" else run_lines)(doc["rows"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    routes = sub.add_parser("routes", help="outdoor routes")
    for name in ("setups", "inputs", "sv", "rotation", "json"):
        routes.add_argument(f"--{name}", type=Path, required=True)
    routes.add_argument("--only", nargs="+")
    routes.add_argument("--chains", type=int, default=solo.CHAINS)
    routes.add_argument("--rolls", type=int, default=0, help="another number plays other dice")
    runs = sub.add_parser("runs", help="recorded dungeon runs")
    runs.add_argument("--inputs", type=Path, required=True)
    runs.add_argument("--json", type=Path, required=True)
    runs.add_argument("--runs", type=int, default=24)
    runs.add_argument("--seed", type=int, default=0)
    runs.add_argument("--kills", choices=whole_kills.KILLS, default="each")
    runs.add_argument("logs", type=Path, nargs="+")
    gaps = sub.add_parser("gaps", help="pauses between recorded pulls")
    gaps.add_argument("--inputs", type=Path, required=True)
    gaps.add_argument("--json", type=Path, required=True)
    gaps.add_argument("logs", type=Path, nargs="+")
    show = sub.add_parser("report")
    show.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.command == "report":
        print(report(args.files))
    else:
        dict(routes=play_routes, runs=play_runs, gaps=play_gaps)[args.command](args)


if __name__ == "__main__":
    main()
