"""How many simulated fights a stat value needs: the spread between pulls, between runs, and what other samples of the
same number of fights would give.

    python -m research.fight_sampling play INPUTS OUT --runs 40 --workers 2     plays and writes OUT/<band>.npz
    python -m research.fight_sampling read OUT                                  prints the tables

`play` takes the inputs folder of a build (flip_trials.find) and plays every complete recorded pull near your level with
the installed order: once as it is and once for each stat step of gear_trials.stat_weights, on the same random numbers.
`read` draws smaller samples from those fights again and again and compares each with all of them, so no choice of a
sample needs new fights. --mirror plays every second run on one minus the random numbers of the run before it.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
import math
import multiprocessing
from pathlib import Path
import random
import time

import numpy as np

from model import pull_init
from model import pull_sim as ps
from pipeline import gear_trials, live_encounters, pull_replay, rotation_cumulative

# Stat, points in one step. The larger steps are those of gear_trials.stat_weights.
STEPS = {"Stamina": 10, "Armor": 100, "Defense": 5, "Dodge (1%)": 4, "Parry (1%)": 4, "Block value": 10, "Strength": 10,
         "Agility": 10, "Spell power": 10, "Intellect": 10, "MP5": 5, "Crit (1%)": 4, "Hit (1%)": 1}
FIELDS = ("cost", "threat", "spend", "seconds", "taken", "died")
_cases: list = []


class Mirrored(random.Random):
    """One minus the numbers of the stream with the same seed."""

    def random(self):
        return 1 - 2 ** -53 - super().random()


def _mirror():
    plain = pull_init.random_stream

    def stream(seed, name, i=0):
        rng = plain(seed & ~1, name, i)
        if seed & 1:
            state, rng = rng.getstate(), Mirrored()
            rng.setstate(state)
        return rng
    pull_init.random_stream = stream


def _start(cases, order, reserve, deltas, runs, mirror):
    _cases[:] = [cases, order, reserve, deltas, runs]
    if mirror:
        _mirror()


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


def play(world, model, folder, runs, workers, mirror, only=None):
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
                                 (band.cases, *band.key, deltas, runs, mirror)) as pool:
            for job in as_completed([pool.submit(_pull, i) for i in range(len(band.cases))]):
                i, cpu[i], rows = job.result()
                data[:, i] = rows
        np.savez_compressed(folder / f"{name.replace(' ', '_')}.npz", data=data, cpu=cpu,
                            weight=[w for w, _ in band.cases], mana_value=world.mana_value,
                            mobs=[len(e.mobs) for _, (_, e, _) in band.cases])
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


def error(data, weight, mana_value, pulls, runs, rng, repeats=400, deathless=False):
    """Root mean square error of the survival values, the threat values and Stamina's own effect (as a share) of a sample
    of `pulls` pulls (None: every pull at its weight) with `runs` runs each, against all the fights."""
    if deathless:
        data = data.copy()
        data[..., 0] -= 2.0 * data[..., 5]
    whole = values(data.mean(2), weight, mana_value)
    n, played = data.shape[1:3]
    out = []
    for _ in range(repeats):
        chosen = np.arange(n) if pulls is None else systematic(weight, pulls, rng)
        w = weight if pulls is None else np.ones(pulls)
        rolls = rng.integers(0, played, (len(chosen), runs))
        out.append(values(data[:, chosen[:, None], rolls].mean(2), w, mana_value))
    return (*(np.sqrt(np.mean([(x[k] - whole[k]) ** 2 for x in out], axis=0)) for k in (0, 1)),
            math.sqrt(np.mean([(x[2] / whole[2] - 1) ** 2 for x in out])))


def read(folder, repeats):
    rng = np.random.default_rng(1)
    for path in sorted(Path(folder).glob("*.npz")):
        with np.load(path) as z:
            data, weight, mana_value, cpu, mobs = (z[k] for k in ("data", "weight", "mana_value", "cpu", "mobs"))
            order = np.argsort(data[0, :, :, 3].mean(1))
        order = order[np.isfinite(data[:, order]).all((0, 2, 3))]
        data, weight, cpu, mobs = data[:, order], weight[order], cpu[order], mobs[order]
        n, runs = data.shape[1:3]
        whole = values(data.mean(2), weight, float(mana_value))
        w = weight / weight.sum()
        print(f"\n## {path.stem}: {n} pulls (as many as {1 / (w ** 2).sum():.0f} of equal weight), {runs} runs, deaths "
              f"{(w @ data[0, :, :, 5].mean(1)):.4f}, processor seconds {cpu.sum():.0f}, Stamina step {whole[2]:.2f}%")
        print("stat | value | same as | spread between runs | between pulls | share kept in step")
        base = data[0, :, :, 0]
        for k, name in enumerate(STEPS, 1):
            d = base - data[k, :, :, 0]
            within, between = d.var(1, ddof=1).mean(), max(0., d.mean(1).var(ddof=1) - (d.var(1, ddof=1) / runs).mean())
            alone = base.var(1, ddof=1).mean() + data[k, :, :, 0].var(1, ddof=1).mean()
            print(f"{name} | {whole[0][k - 1]:.3f} | {whole[1][k - 1]:+.3f}% | {within ** .5:.4f} | {between ** .5:.4f} | "
                  f"{1 - within / alone:.2f}")
        now = 80 if path.stem.startswith("5+") else 40
        each = 24 * now
        plans = [(24, now), (24, now * 4), (48, now // 2), (96, now // 4), (None, max(1, round(each / n))),
                 (None, max(1, round(each / n / 2))), (None, max(1, round(each / n / 4))), (None, max(1, round(each / n * 2)))]
        names = [s[:9] for s in STEPS]
        print("pulls x runs | fights | " + " | ".join(names) + " | typical share | Stamina effect | threat rms")
        for pulls, count in plans:
            s, t, sta = error(data, weight, float(mana_value), pulls, count, rng, repeats)
            print(f"{pulls or n} x {count} | {(pulls or n) * count} | " + " | ".join(f"{x:.3f}" for x in s)
                  + f" | {np.median(s[1:] / np.abs(whole[0][1:])):.3f} | {sta:.3f} | {math.sqrt((t ** 2).mean()):.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("play")
    p.add_argument("inputs", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--runs", type=int, default=40)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--mirror", action="store_true")
    p.add_argument("--band", action="append")
    r = sub.add_parser("read")
    r.add_argument("out", type=Path)
    r.add_argument("--repeats", type=int, default=400)
    args = parser.parse_args()
    if args.what == "read":
        read(args.out, args.repeats)
        return
    from model import stat_changes
    from research import flip_trials
    world = flip_trials.load(flip_trials.find(args.inputs), gear=False)
    play(world, stat_changes, args.out, args.runs, args.workers, args.mirror, args.band)


if __name__ == "__main__":
    main()
