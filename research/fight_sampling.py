"""How many simulated fights a stat value needs, and over how many pulls they should be spread.

    python -m research.fight_sampling play INPUTS OUT --runs 40 --workers 2     plays and writes OUT/<band>.npz
    python -m research.fight_sampling read OUT                                  prints the tables

`play` takes the inputs folder of a build (flip_trials.find) and plays every complete recorded pull near your level with
the installed order: once as it is and once for each stat step of gear_trials.stat_weights, on the same random numbers.
`read` draws smaller samples from those fights again and again and compares each with all of them, so trying another
sample needs no new fights. It cannot say what pulls that were never recorded would change.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing
from pathlib import Path
import time

import numpy as np

from model import pull_sim as ps
from pipeline import gear_trials, live_encounters, pull_replay

# Stat, points in one step. The larger steps are those of gear_trials.stat_weights.
STEPS = {"Stamina": 10, "Armor": 100, "Defense": 5, "Dodge (1%)": 4, "Parry (1%)": 4, "Block value": 10, "Strength": 10,
         "Agility": 10, "Spell power": 10, "Intellect": 10, "MP5": 5, "Crit (1%)": 4, "Hit (1%)": 1}
FIELDS = ("cost", "threat", "spend", "seconds", "taken", "died")
_cases: list = []


def _start(cases, order, reserve, deltas, runs):
    _cases[:] = [cases, order, reserve, deltas, runs]


def _pull(i):
    """(i, processor seconds, [step][run][FIELDS]) of one pull, the first step being the sheet as it is."""
    cases, order, reserve, deltas, runs = _cases
    _, (sheet, enc, start) = cases[i]
    policy = pull_replay.policy_for(order, reserve, sheet.spells)
    policy.below = {}
    began = time.process_time()
    out = []
    for delta, step in deltas:
        now = gear_trials.changed(sheet, delta, step) if step else sheet
        results = ps.simulate(now, enc, start, policy, runs=runs, seed=1_000_000 + i * runs)
        try:
            rows = live_encounters._outcomes(results, now, enc, start)
        except ValueError:            # an enemy outlives the time limit: `read` leaves the pull out
            return i, 0., np.nan
        out.append([(r[5], r[2], r[3], r[1], r[0], x.died_at is not None) for r, x in zip(rows, results, strict=True)])
    return i, time.process_time() - began, out


def play(world, model, folder, runs, workers, only=None):
    folder.mkdir(parents=True, exist_ok=True)
    for name, band in world.bands.items():
        if only and name not in only:
            continue
        sheet = band.cases[0][1][0]
        steps = model.stat_steps(sheet.char, {}, sheet.talents, sheet.values)
        deltas = [(None, 0), *((steps[n][0], k) for n, k in STEPS.items())]
        data = np.zeros((len(deltas), len(band.cases), runs, len(FIELDS)))
        cpu = np.zeros(len(band.cases))
        with ProcessPoolExecutor(workers, multiprocessing.get_context("spawn"), _start,
                                 (band.cases, *band.key, deltas, runs)) as pool:
            for job in as_completed([pool.submit(_pull, i) for i in range(len(band.cases))]):
                i, cpu[i], rows = job.result()
                data[:, i] = rows
        np.savez_compressed(folder / f"{name.replace(' ', '_')}.npz", data=data, cpu=cpu,
                            weight=[w for w, _ in band.cases], mana_value=world.mana_value)
        print(f"{name}: {len(band.cases)} pulls, {runs} runs, {cpu.sum():.0f} processor seconds", flush=True)


def values(data, weight, mana_value):
    """({stat: survival value}, {stat: threat change}) of one sample, both per step. data is [step][pull][FIELDS], the
    means over the runs. Survival is the logarithm of the cost in Stamina steps, as in gear_trials.stat_weights."""
    w = weight / weight.sum()
    mean = np.einsum("p,spf->sf", w, data)
    gain = 100 * np.log(mean[0, 0] / mean[1:, 0])
    net = (mean[:, 1] - mana_value * mean[:, 2]) / mean[:, 3]
    return gain / gain[0], 100 * (net[1:] / net[0] - 1), gain[0]


def systematic(weight, count, rng):
    """`count` pulls spread evenly over the list (sorted by length) by weight, as rotation_cumulative._sample_shapes takes
    them, from a random start."""
    edges = np.cumsum(weight) / weight.sum()
    return np.minimum(np.searchsorted(edges, (np.arange(count) + rng.random()) / count), len(weight) - 1)


def errors(data, weight, mana_value, pulls, runs, rng, repeats):
    """What 68% of samples of `pulls` pulls (None: every pull at its weight) with `runs` runs each stay within of all the
    fights: for a typical survival value and for Stamina's effect as shares, for a typical threat change in percent. A
    root mean square would follow the few samples in which Stamina's effect, the divisor, comes out near zero."""
    whole = values(data.mean(2), weight, mana_value)
    n, played = data.shape[1:3]
    out = []
    for _ in range(repeats):
        chosen = np.arange(n) if pulls is None else systematic(weight, pulls, rng)
        rolls = rng.integers(0, played, (len(chosen), runs))
        out.append(values(data[:, chosen[:, None], rolls].mean(2), weight if pulls is None else np.ones(pulls),
                          mana_value))
    survival, threat, stamina = (np.quantile(np.abs([np.asarray(x[k]) - whole[k] for x in out]), .68, axis=0)
                                 for k in range(3))
    known = np.abs(whole[0]) > .001           # mana stats save nothing where mana never runs out
    return np.median((survival[known] / np.abs(whole[0][known]))[1:]), stamina / whole[2], np.median(threat)


def read(folder, repeats):
    rng = np.random.default_rng(1)
    for path in sorted(Path(folder).glob("*.npz")):
        with np.load(path) as z:
            data, weight, mana_value, cpu = (z[k] for k in ("data", "weight", "mana_value", "cpu"))
        order = np.argsort(data[0, :, :, FIELDS.index("seconds")].mean(1))
        order = order[np.isfinite(data[:, order]).all((0, 2, 3))]
        data, weight, n = data[:, order], weight[order], len(order)
        whole = values(data.mean(2), weight, float(mana_value))
        print(f"\n## {path.stem}: {n} pulls, {data.shape[2]} runs, {cpu.sum():.0f} processor seconds\n")
        print("| Stat | Survival, in Stamina steps | Threat |\n|---|---:|---:|")
        for name, survival, threat in zip(STEPS, *whole[:2], strict=True):
            print(f"| {name} | {survival:.3f} | {threat:+.2f}% |")
        print("\n| Pulls x runs | Fights | Typical stat value | Stamina's effect | Threat |\n|---|---:|---:|---:|---:|")
        now = 80 if path.stem.startswith("5+") else 40            # the build's runs on 24 pulls until 24 December 2026
        plans = [(24, now), (24, 4 * now), (48, now // 2), (96, now // 4),
                 *((None, max(1, round(24 * now * share / n))) for share in (.25, .5, 1, 2))]
        for pulls, runs in plans:
            stat, stamina, threat = errors(data, weight, float(mana_value), pulls, runs, rng, repeats)
            print(f"| {pulls or f'all {n}'} x {runs} | {(pulls or n) * runs} | {stat:.0%} | {stamina:.0%} | {threat:.2f} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("play")
    p.add_argument("inputs", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--runs", type=int, default=40)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--band", action="append")
    r = sub.add_parser("read")
    r.add_argument("out", type=Path)
    r.add_argument("--repeats", type=int, default=1000)
    args = parser.parse_args()
    if args.what == "read":
        read(args.out, args.repeats)
        return
    from model import stat_changes
    from research import flip_trials
    world = flip_trials.load(flip_trials.find(args.inputs), gear=False)
    play(world, stat_changes, args.out, args.runs, args.workers, args.band)


if __name__ == "__main__":
    main()
