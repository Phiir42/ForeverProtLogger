"""How far the random rolls of simulated fights blur a comparison, stat by stat and order by order.

    python -m research.fight_sampling play INPUTS OUT --runs 40 --workers 2     plays and writes OUT/<band>.npz
    python -m research.fight_sampling read OUT [BEFORE]                         prints the tables

`play` takes the inputs folder of a build (flip_trials.find) and plays every complete recorded pull near your level with
the installed order: once as it is, once for each stat step of gear_trials.stat_weights and once for each order the
build tries beside the installed one, on the same random numbers. The spread of the differences between runs of one pull
says how many runs a comparison needs. With BEFORE, the fights of another version, `read` also gives the runs this
version needs as a share of that one's for the same certainty.

A sample of the pulls drawn from these fights can't show what more runs would give: it repeats the rolls of the pulls it
holds, which look like differences between pulls (withdrawn pull request 572).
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
_job: list = []


def _start(*job):
    _job[:] = job


def _pull(i):
    """(i, processor seconds, [change][run][FIELDS]) of one pull, the first change being none."""
    cases, changes, runs = _job
    _, (sheet, enc, start) = cases[i]
    began = time.process_time()
    out = []
    for delta, step, (order, reserve) in changes:
        policy = pull_replay.policy_for(order, reserve, sheet.spells)
        policy.below = {}
        now = gear_trials.changed(sheet, delta, step) if step else sheet
        results = ps.simulate(now, enc, start, policy, runs=runs, seed=1_000_000 + i * runs)
        try:
            rows = live_encounters._outcomes(results, now, enc, start)
        except ValueError:            # an enemy outlives the time limit: `read` leaves the pull out
            return i, 0., np.nan
        out.append([(r[5], r[2], r[3], r[1], r[0], x.died_at is not None) for r, x in zip(rows, results, strict=True)])
    return i, time.process_time() - began, out


def order_name(key, installed):
    """What an order leaves out, adds or moves."""
    (order, reserve), (base, kept) = key, installed
    parts = [f"without {n}" for n in base if n not in order] + [f"with {n}" for n in order if n not in base]
    if not parts and order != base:
        parts = ["moved: " + " > ".join(order)]
    if reserve != kept:
        parts.append("keeps Holy Shield mana" if reserve else "keeps no mana")
    return ", ".join(parts)


def play(world, model, folder, runs, workers, only=None, with_orders=True):
    folder.mkdir(parents=True, exist_ok=True)
    for name, band in world.bands.items():
        if only and name not in only:
            continue
        sheet = band.cases[0][1][0]
        steps = model.stat_steps(sheet.char, {}, sheet.talents, sheet.values)
        orders = [k for k in dict.fromkeys(live_encounters.variants(*band.key, sheet.spells)) if k != band.key]
        orders = orders if with_orders else []
        changes = [(None, 0, band.key), *((steps[n][0], k, band.key) for n, k in STEPS.items()),
                   *((None, 0, key) for key in orders)]
        names = ["", *STEPS, *(order_name(key, band.key) for key in orders)]
        data = np.zeros((len(changes), len(band.cases), runs, len(FIELDS)))
        cpu = np.zeros(len(band.cases))
        with ProcessPoolExecutor(workers, multiprocessing.get_context("spawn"), _start,
                                 (band.cases, changes, runs)) as pool:
            for job in as_completed([pool.submit(_pull, i) for i in range(len(band.cases))]):
                i, cpu[i], rows = job.result()
                data[:, i] = rows
        np.savez_compressed(folder / f"{name.replace(' ', '_')}.npz", data=data, cpu=cpu, names=names,
                            weight=[w for w, _ in band.cases], mana_value=world.mana_value)
        print(f"{name}: {len(band.cases)} pulls, {runs} runs, {cpu.sum():.0f} processor seconds", flush=True)


def spreads(data, weight, mana_value):
    """{field: (change, variance)} of every change against the pulls as they are, for the survival cost and for threat
    net of mana per second, both as shares of the band's own value. The variance is that of one run of every pull at its
    weight: with n runs a pull the squared error of the change is a further n times smaller."""
    w = weight / weight.sum()
    net = data[..., 1] - mana_value * data[..., 2]
    rate = (w @ net[0].mean(1)) / (w @ data[0, :, :, 3].mean(1))
    out = {}
    for field, share, whole in (("survival cost", data[..., 0], w @ data[0, :, :, 0].mean(1)),
                                ("net threat", net - rate * data[..., 3], w @ net[0].mean(1))):
        gap = share[1:] - share[0]
        out[field] = gap.mean(2) @ w / whole, gap.var(2, ddof=1) @ w ** 2 / whole ** 2
    return out


def _load(path):
    with np.load(path) as z:
        data, weight = z["data"], z["weight"]
        fine = np.isfinite(data).all((0, 2, 3))
        return z["names"][1:], data[:, fine], weight[fine], float(z["mana_value"]), z["cpu"].sum()


def read(folder, before=None):
    for path in sorted(Path(folder).glob("*.npz")):
        names, data, weight, value, cpu = _load(path)
        found = spreads(data, weight, value)
        old = None
        if before:
            other = _load(Path(before) / path.name)
            if list(other[0]) != list(names) or other[1].shape != data.shape:
                raise SystemExit(f"{path.name} holds other pulls or changes in {before}")
            old = spreads(*other[1:4])
        runs = data.shape[2]
        print(f"\n## {path.stem}: {data.shape[1]} pulls, {runs} runs, {cpu:.0f} processor seconds"
              + (f" (before: {other[4]:.0f})" if before else "") + "\n")
        print("| Change | " + " | ".join(f"{f}, ± two errors" + (" | Before | Runs needed" if old else "")
                                         for f in found) + " |")
        print("|---|" + "---:|" * (len(found) * (3 if old else 1)))
        for k, name in enumerate(names):
            cells = []
            for field, (change, variance) in found.items():
                cells.append(f"{change[k]:+.2%} ± {2 * (variance[k] / runs) ** .5:.2%}")
                if old:
                    was, spread = old[field]
                    cells.append(f"{was[k]:+.2%} ± {2 * (spread[k] / runs) ** .5:.2%}")
                    cells.append(f"{variance[k] / spread[k]:.0%}" if spread[k] else "-")
            print(f"| {name} | " + " | ".join(cells) + " |")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("play")
    p.add_argument("inputs", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--runs", type=int, default=40)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--band", action="append")
    p.add_argument("--stats-only", action="store_true", help="Leave out the orders")
    r = sub.add_parser("read")
    r.add_argument("out", type=Path)
    r.add_argument("before", type=Path, nargs="?")
    args = parser.parse_args()
    if args.what == "read":
        read(args.out, args.before)
        return
    from model import stat_changes
    from research import flip_trials
    world = flip_trials.load(flip_trials.find(args.inputs), gear=False)
    play(world, stat_changes, args.out, args.runs, args.workers, args.band, not args.stats_only)


if __name__ == "__main__":
    main()
