"""How often model/gear_sets.search misses the best complete set in a large bag.

Bags are made up: each spare item has a random value per goal, and sets pay a bonus at three and five pieces. Values
add up, so a dynamic program over the slots and the pieces of each set gives the exact best plan to compare with. The
decision behind it: whether the search needs more candidates or an exact method.

    python -m research.set_search_misses --bags 300
"""
import argparse
import random
from collections import defaultdict
from multiprocessing import Pool
from unittest.mock import patch

from model import gear_sets

SLOTS = (1, 2, 3, 15, 5, 9, 10, 6, 7, 8, 16, 17)
PAIRS = ((11, 12), (13, 14))
SET_SLOTS = (1, 3, 5, 7, 8, 9, 10, 6)
WORN_SLOTS = (1, 3, 5, 7, 10)       # the slots of a worn five-piece set, as Krol'dok's plate
WORN = "worn"
GOALS = len(gear_sets.GOALS)
# (spare items, sets in the bag, mean bonus at three and at five pieces, whether a five-piece set is worn).
# In Stamina equivalents: Krol'dok's bonuses are worth about 5 to 25.
CASES = ((30, 0, (0, 0), False), (60, 0, (0, 0), False), (30, 0, (0, 25), True), (20, 1, (5, 15), False),
         (20, 1, (0, 25), False), (40, 1, (0, 25), False), (40, 2, (5, 15), False), (40, 2, (0, 25), False),
         (40, 1, (5, 15), True))


def make_bag(rng, spares, sets, bonus, wears_set):
    """(options as gear_sets.search takes them, {set: [(pieces, value per goal)]})."""
    options: list[dict] = []
    ids = iter(range(1, 10_000))

    def values(mean):
        base = rng.gauss(mean, 8)
        return [base, base + rng.gauss(0, 3), rng.gauss(base / 2, 4), rng.gauss(base / 2, 4), rng.gauss(0, 4)]

    def add(slots, value, set_id=None):
        copy = next(ids)
        for slot, change in slots:
            worn = wears_set and slot in WORN_SLOTS
            options.append(dict(i=copy, slot=slot, item=dict(set_id=set_id), old=dict(set_id=WORN if worn else None),
                                value=[v + change for v in value]))

    for _ in range(spares):
        kind = rng.randrange(len(SLOTS) + 4)
        if kind < len(SLOTS):
            add([(SLOTS[kind], 0)], values(-6))
        else:
            first, second = PAIRS[kind % 2]
            add([(first, 0), (second, rng.gauss(0, 4))], values(-6))
    for set_id in range(1, sets + 1):
        for slot in rng.sample(SET_SLOTS, 5):
            add([(slot, 0)], values(-7), set_id)
    bonuses = {s: [(n, rng.uniform(.5, 1.5) * b) for n, b in zip((3, 5), bonus)] for s in range(1, sets + 1)}
    if wears_set:
        bonuses[WORN] = [(5, rng.uniform(.5, 1.5) * bonus[1])]
    return options, bonuses


def plan_values(plan, bonuses):
    pieces: defaultdict[object, int] = defaultdict(int)
    for o in plan:
        pieces[o["item"]["set_id"]] += 1
    gained = sum(b for s, steps in bonuses.items() if s != WORN for n, b in steps if pieces[s] >= n)
    if WORN in bonuses and any(o["old"]["set_id"] == WORN for o in plan):
        gained -= bonuses[WORN][0][1]
    return [sum(o["value"][g] for o in plan) + gained for g in range(GOALS)]


def exact_best(options, bonuses, goal=0):
    """The best plan's value for one goal. A worn set is either kept whole or its bonus is lost once."""
    if WORN in bonuses:
        rest = {s: b for s, b in bonuses.items() if s != WORN}
        kept = [o for o in options if o["old"]["set_id"] != WORN]
        return max(exact_best(kept, rest, goal), exact_best(options, rest, goal) - bonuses[WORN][0][1])
    by_slot = defaultdict(list)
    for o in options:
        by_slot[o["slot"]].append((o["i"], o["item"]["set_id"], o["value"][goal]))
    steps = []
    for slot in SLOTS:
        best = {None: 0.}
        for _, set_id, value in by_slot[slot]:
            best[set_id] = max(best.get(set_id, value), value)
        steps.append(best)
    for first, second in PAIRS:
        a, b = ([(None, None, 0.), *by_slot[s]] for s in (first, second))
        steps.append({None: max(x + y for i, _, x in a for j, _, y in b if i is None or i != j)})
    states: dict[tuple[int, ...], float] = {(0,) * len(bonuses): 0.}
    for best in steps:
        following: dict[tuple[int, ...], float] = {}
        for pieces, total in states.items():
            for set_id, value in best.items():
                new = tuple(n + (set_id == s) for s, n in enumerate(pieces, 1))
                following[new] = max(following.get(new, total + value), total + value)
        states = following
    return max(total + sum(b for s, n in enumerate(pieces, 1) for need, b in bonuses[s] if n >= need)
               for pieces, total in states.items())


def shortfall(seed, *case):
    """How far the search's best plan for the first goal stays below the exact best, or None if it tried them all."""
    options, bonuses = make_bag(random.Random(seed), *case)

    def evaluate(plans):
        return [(p, dict(zip(gear_sets.GOALS, plan_values(p, bonuses)))) for p in plans]

    with patch.object(gear_sets, "meets_floor", lambda goal, metrics: True):    # no limits on the mana goal here
        rows, exact = gear_sets.search(options, {}, evaluate, 1)
    return None if exact else exact_best(options, bonuses) - max(0., *(m[gear_sets.GOALS[0]] for _, m in rows))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bags", type=int, default=100, help="made-up bags per case")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args(argv)
    with Pool(args.workers) as pool:
        for case in CASES:
            found = [x for x in pool.starmap(shortfall, [(seed, *case) for seed in range(args.bags)]) if x is not None]
            missed = [x for x in found if x > 1e-6]
            spares, sets, bonus, wears_set = case
            print(f"{spares} spares, {sets} sets in the bag, bonus {bonus}, {'a' if wears_set else 'no'} set worn: missed "
                  f"{len(missed)} of {len(found)}, by {sum(missed) / max(1, len(missed)):.1f} on average and "
                  f"{max(missed, default=0):.1f} at most", flush=True)


if __name__ == "__main__":
    main()
