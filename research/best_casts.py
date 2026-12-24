"""How much better than the installed order could you cast, and which casts would differ?

    python -m research.best_casts --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json [--weight 0.5] [--sample 40]
    python -m research.best_casts --report OUT.json

At each free global cooldown the installed order's next cast is compared with every other cast you could make and with
waiting a second. Each option is played to the end of the pull `--looks` times on new random rolls, with the installed
order for everything after it, and another option is taken when it is better by more than Z paired standard errors. A
player can't do this: the trials know when each enemy arrives, whom you target next and how the group's damage falls. So
the result bounds from above what a rule for the same choices can gain.

An option's score is its survival cost as a share of the installed order's mean for that pull size, less `--weight` times
its threat net of mana as a share of the installed order's mean. Weight 0 asks for survival alone.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import multiprocessing
import random
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from model import pull_sim as ps
from model.pull_init import random_stream
from pipeline import live_encounters as le
from pipeline import sim_pool
from research import flip_trials, openers

# Paired standard errors by which an option must beat the installed cast. A judgement: with about five options a look
# at 1 would take noise for a gain in most decisions.
Z = 2.0
WAIT = 1.0
# Seconds between looks while the installed order has nothing to cast.
IDLE = 1.0
HOLD = "wait 1 s"


def fresh(sim, seed):
    """A copy of a running Pull whose later rolls are new ones."""
    new = object.__new__(type(sim))
    for i, (key, value) in enumerate(sim.__dict__.items()):
        if isinstance(value, random.Random):
            value = random_stream(seed, key)
        elif type(value) is list:
            if value and isinstance(value[0], random.Random):
                value = [random_stream(seed, key, k) for k in range(len(value))]
            elif value and type(value[0]) is dict:
                value = [dict(x) for x in value]
            else:
                value = list(value)
        elif type(value) in (dict, set):
            value = value.copy()
        elif type(value) is deque:
            value = deque(value)
        elif key in ("healer", "ogre") and value is not None:
            value = copy.copy(value)
            if key == "healer":
                value.casts, value.recent = dict(value.casts), deque(value.recent)
                value.rng = random_stream(seed, "healer")
                value._next_heal()
        new.__dict__[key] = value
    return new


class Looking(ps.Priority):
    """The installed order `base`, with the options at each free global cooldown looked at (the module's text)."""

    def __init__(self, base, spells, scale, weight, mana_value, looks, setup, enc, start_mana):
        super().__init__(())
        self.base, self.scale, self.weight, self.mana_value = base, scale, weight, mana_value
        self.looks, self.setup, self.enc, self.start_mana = looks, setup, enc, start_mana
        self.names = tuple(n for n, s in spells.items() if s.gcd and s.heal is None and not s.dispel
                           and not s.lay_on_hands and n not in ps.IMMUNITY and n != ps.BULWARK)
        self.next_idle, self.notes = -math.inf, []

    def options(self, sim):
        out = []
        for name in self.names:
            spell = sim.spells[name]
            if not sim.usable(name):
                continue
            if name == ps.SHIELD and sim.shield_charges > 1 and sim.shield_end > sim.now + 2:
                continue
            if (spell.family or name) == ps.GROUND and sim.ground_ticks > 1:
                continue
            if name in ps.SEALS and sim.seal_up(name) and sim.seal_end > sim.now + 5:
                continue
            if name in ps.SEALS and name not in (ps.FURY, ps.CRUSADER, ps.WISDOM):
                continue
            out.append(name)
        return out

    def score(self, results):
        costs = openers.survival_cost.survival_costs(results, self.enc, self.setup.char["HP"])
        cost, net = self.scale
        return [c / cost - self.weight * (r.threat - self.mana_value * (self.start_mana - r.mana_end)) / net
                for c, r in zip(costs, results, strict=True)]

    def ahead(self, sim, option):
        results = []
        for k in range(self.looks):
            new = fresh(sim, f"{sim.now:.6f}|{len(sim.casts)}|{k}")
            new.policy = self.base
            act(new, option, self.base)
            results.append(new.run() if not new.over else new._result(new.enc.max_seconds))
        return self.score(results)

    def __call__(self, sim):
        now = sim.now
        if sim.gcd_ready > now + ps.EPS or sim.casting is not None:
            self.base(sim)
            return
        trial = fresh(sim, "first")
        before = len(trial.casts)
        self.base(trial)
        first = next((n for _, n in trial.casts[before:] if sim.spells[n].gcd), None)
        others = [n for n in self.options(sim) if n != first]
        if first is None:
            if not others or now < self.next_idle:
                self.base(sim)
                return
            self.next_idle = now + IDLE
        else:
            others.append(HOLD)
        installed = self.ahead(sim, None)
        best, gain = None, 0.0
        for option in others:
            deltas = [a - b for a, b in zip(installed, self.ahead(sim, option), strict=True)]
            stats = ps.run_stats(deltas)
            if stats["mean"] > max(gain, Z * stats["se"]):
                best, gain = option, stats["mean"]
        self.notes.append(dict(t=round(now, 2), engaged=sim.engaged, boss=sim.has_boss, mana=round(sim.mana / sim.max_mana, 3),
                               health=round(sim.health / sim.max_hp, 3), first=first, best=best or first,
                               gain=round(gain, 4), seal=sim.seal if sim.seal_end > now else None,
                               shield=sim.shield_charges if sim.shield_end > now else 0, ground=sim.ground_ticks,
                               shield_ready=round(max(0.0, sim.ready.get(ps.SHIELD, 0.0) - now), 1),
                               ground_ready=round(max(0.0, sim.ready.get(ps.GROUND, 0.0) - now), 1),
                               strike_ready=round(max(0.0, sim.ready.get(ps.STRIKE, 0.0) - now), 1),
                               coming=sum(s == 0 for s in sim.state)))
        act(sim, best, self.base)


def act(sim, option, base):
    if option == HOLD:
        sim.gcd_ready = sim.now + WAIT
        sim.schedule(sim.gcd_ready, ps.EV_WAKE, "gcd")
    elif option is not None:
        sim.cast(option)
    base(sim)


def job(args):
    group, i, case, arm, scale, weight, mana_value, looks, seed = args
    _, (sheet, enc, start) = case
    base, seal, shield, ground = arm
    start = openers.opened(start, sheet, seal, shield, ground)
    before = ps.Pull(sheet, enc, start, base, (), seed).run()
    policy = Looking(base, sheet.spells, scale, weight, mana_value, looks, sheet, enc, start.mana)
    after = ps.Pull(sheet, enc, start, policy, (), seed).run()
    rows = []
    for r in (before, after):
        row = list(openers.outcome(r, sheet, enc))
        row[openers.FIELDS.index("spend")] = start.mana - r.mana_end
        rows.append(row)
    return group, i, seed, rows, policy.notes, [Counter(n for _, n in r.casts) for r in (before, after)]


def report(data):
    lines = [f"Weight of threat {data['weight']}, {data['looks']} looks an option, {data['runs']} runs a pull."]
    for group, g in data["groups"].items():
        by_pull = {}
        for i, _, rows, _, _ in g["rows"]:
            by_pull.setdefault(i, []).append(rows)
        pulls = sorted(by_pull)

        def mean(i, k, by_pull=by_pull):
            return [math.fsum(rows[k][f] for rows in by_pull[i]) / len(by_pull[i]) for f in range(len(openers.FIELDS))]
        c = openers.compare([mean(i, 1) for i in pulls], [mean(i, 0) for i in pulls], [g["weights"][i] for i in pulls],
                            data["mana_value"])
        lines += ["", f"## {group}: {len(pulls)} pulls", "",
                  ", ".join(f"{name} {100 * c[name][0]:+.1f} ± {200 * c[name][1]:.1f}%" for name in
                            ("cost", "net threat", "threat", "spend", "dealt", "taken", "lowest", "died", "seconds")), ""]
        total, changed, gains = Counter(), Counter(), Counter()
        for i, _, _, notes, _ in g["rows"]:
            for n in notes:
                total[n["first"]] += g["weights"][i]
                if n["best"] != n["first"]:
                    changed[n["first"], n["best"]] += g["weights"][i]
                    gains[n["first"], n["best"]] += g["weights"][i] * n["gain"]
        weight = math.fsum(g["weights"][i] * len(by_pull[i]) for i in pulls)
        lines += ["| Installed cast | Better | Times a pull | Of the installed cast | Gain each |", "|---|---|---:|---:|---:|"]
        lines += [f"| {a} | {b} | {n / weight:.2f} | {n / total[a]:.0%} | {gains[a, b] / n:.3f} |"
                  for (a, b), n in changed.most_common(14)]
        casts = [Counter(), Counter()]
        for i, _, _, _, made in g["rows"]:
            for k in (0, 1):
                for name, n in made[k].items():
                    casts[k][name] += n * g["weights"][i] / weight
        lines += ["", "Casts a pull, installed and better: " + ", ".join(
            f"{name} {casts[0][name]:.1f} / {casts[1][name]:.1f}" for name in sorted(casts[0] | casts[1]))]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--looks", type=int, default=12)
    parser.add_argument("--sample", type=int)
    parser.add_argument("--groups", nargs="+")
    parser.add_argument("--weight", type=float, default=0.5)
    parser.add_argument("--mana-value", type=float)
    parser.add_argument("--workers", type=int, default=sim_pool.workers())
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(args.report.read_text(encoding="utf-8"))))
        return
    files = flip_trials.find(args.inputs)
    world = flip_trials.load(files, args.mana_value, args.sample, gear=False)
    keys = {name: world.bands[name].key for name in (openers.ONE, openers.FEW, openers.MANY)}
    boss_key, seals = world.bands[le.BOSS_BAND].key, openers.installed_seals(files.rotation, world)
    data = dict(mana_value=world.mana_value, runs=args.runs, looks=args.looks, weight=args.weight, groups={})
    jobs = []
    for group, cases in openers.groups(world).items():
        if args.groups and group not in args.groups:
            continue
        arm = next(iter(openers.arms(group, keys, boss_key, seals, cases[0][1][0].spells).values()))
        weights = [w for w, _ in cases]
        c = openers.compare(*[openers.play(cases, arm, 8)] * 2, weights, world.mana_value)
        scale = c["cost"][2], c["net threat"][2]
        data["groups"][group] = dict(weights=weights, scale=scale, rows=[])
        jobs += [(group, i, case, arm, scale, args.weight, world.mana_value, args.looks, openers.SEED + 1000 * i + k)
                 for i, case in enumerate(cases) for k in range(args.runs)]
    jobs.sort(key=lambda j: -len(j[2][1][1].mobs))
    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as pool:
        for group, i, seed, rows, notes, casts in pool.map(job, jobs):
            data["groups"][group]["rows"].append((i, seed, rows, notes, casts))
    args.out.write_text(json.dumps(data), encoding="utf-8")
    print(report(data))


if __name__ == "__main__":
    main()
