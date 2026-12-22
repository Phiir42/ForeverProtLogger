"""How far the stored stat errors (run_predictions.weight_errors) could move with other dungeon runs. Diagnostics only:
no score reads the result.

The runs are what is independent: the pull-size groups of one run share its enemies, level, sheet and healer. So whole
runs are drawn with replacement and each keeps all its groups (a cluster bootstrap), and each run is left out once."""
import math
import random

# Draws of whole runs. A judgement: the 2.5% and 97.5% points then rest on 10 draws each.
DRAWS = 400
SEED = 0


def _pooled(by_run):
    pairs: dict[tuple, list] = {}
    for run in by_run:
        for key, values in run.items():
            pairs.setdefault(key, []).extend(values)
    return pairs


def _at(values, share):
    return values[min(len(values) - 1, max(0, round(share * (len(values) - 1))))]


def ranges(by_run, estimate, draws=DRAWS, seed=SEED):
    """{runs, draws, stats}: by_run holds each run's own pairs and estimate turns pooled pairs into {stat: {error,
    samples, measure}}. Per stat: `error` and `measure` as stored; `low` and `high`, the 95% range over the drawn
    tables that have the stat; `absent`, the share of them without it (its error inside the seed noise by both
    measures); `other_measure`, the share that used the other measure of survival; `without_one`, the smallest and
    largest error with one run left out; and `top_group`, the largest share of the squared error from one group."""
    full = estimate(_pooled(by_run))
    rng = random.Random(seed)
    drawn = [estimate(_pooled([rng.choice(by_run) for _ in by_run])) for _ in range(draws)]
    left = [estimate(_pooled(by_run[:i] + by_run[i + 1:])) for i in range(len(by_run))] if len(by_run) > 1 else []
    pairs = _pooled(by_run)
    stats = {}
    for name, row in full.items():
        found = [d[name] for d in drawn if name in d]
        errors = sorted(d["error"] for d in found)
        measure = 0 if row["measure"] == "lowest health" else 1
        squares = [a * a for a, _ in pairs[measure, name, "level"]]
        others = [t[name]["error"] for t in left if name in t]
        stats[name] = dict(
            error=row["error"], measure=row["measure"], samples=row["samples"],
            low=_at(errors, .025) if errors else None, high=_at(errors, .975) if errors else None,
            absent=round(1 - len(found) / draws, 3) if draws else None,
            other_measure=round(sum(d["measure"] != row["measure"] for d in found) / draws, 3) if draws else None,
            without_one=[min(others), max(others)] if others else None,
            top_group=round(max(squares) / math.fsum(squares), 3) if math.fsum(squares) else None)
    return dict(runs=len(by_run), draws=draws, stats=stats)
