"""One pair of trinkets for a whole dungeon run, and the one to wear while a long cooldown runs.

You can't change a trinket in combat, and one that you put on has a 30 s wait before its use. So the sets of all
pull sizes and bosses share one pair instead of asking for a change before each pull. The pair is chosen from the
values that the gear search gives each pair on each pull size (model/gear_sets.py), weighted by how often you meet that
pull size. An item that you wear for a use with a long cooldown does little while it cools, so the choice can add a
third trinket for that time. A cooldown keeps running while the item is in your bags (Chris saw it in game on 24
December 2026).
"""
from collections.abc import Hashable
from typing import Any

SLOTS = (13, 14)
# SIMULATED, 24 December 2026: the share of combat time that the third trinket is on, by the cooldown of the item it
# replaces. 8 dungeon visits, 357 pulls; changed after the pull with the use, and back when 60 s are left. Below 10 min
# the exchange gained nothing sure: unclear at 5 min, none at 3 (docs/parser-validation.md, "A trinket for the time
# that another one cools").
COVER = ((600.0, 0.78), (900.0, 0.85), (1800.0, 0.91))
# A judgement: about eight changes a run should be worth at least 1 Stamina.
LEAST_GAIN = 1.0
STAMINA_GOALS = ("balanced", "survival")

Pair = frozenset[Hashable]


def cover(cooldown: float) -> float:
    """The share of combat time a third trinket is on, 0 for a cooldown too short to change for."""
    if cooldown < COVER[0][0]:
        return 0.0
    for (a, x), (b, y) in zip(COVER, COVER[1:]):
        if cooldown <= b:
            return x + (y - x) * (cooldown - a) / (b - a)
    return COVER[-1][1]


def pair_of(plan, worn) -> Pair:
    """What the trinket slots hold after a plan: the index of a bag or bank item, minus the slot for a worn one."""
    held: dict[int, Hashable] = {slot: -slot for slot in SLOTS if slot in worn}
    held.update({o["slot"]: o["i"] for o in plan if o["slot"] in SLOTS})
    return frozenset(held.values())


def _mean(runs, total, pair):
    """A pair's metrics over the run, without those that a pull size has no value for."""
    rows = [(weight, run["pairs"][pair][1]) for weight, run in runs]
    names = [k for k in rows[0][1] if k != "measured" and all(m.get(k) is not None for _, m in rows)]
    out = {k: sum(w * m[k] for w, m in rows) / total for k in names}
    out["measured"] = all(m.get("measured") for _, m in rows)
    return out


def _exchange(goal, pair, means, uses):
    """(gain, the item with the use, the item for its cooldown) of the best third trinket for a pair, or None."""
    best = None
    for item in pair & uses.keys():
        seconds, value = uses[item]
        share = cover(seconds)
        if not share or value[goal] <= 0:
            continue
        for other, metrics in means.items():
            if len(other) != len(pair) or not pair - {item} < other or goal not in metrics:
                continue
            fill, = other - (pair - {item})
            # Each side without its long use: the use itself is spent either way, and the third one's is not counted on.
            without = means[pair][goal] - value[goal]
            passive = metrics[goal] - (uses[fill][1][goal] if fill in uses else 0.0)
            gain = share * (passive - without)
            if fill != item and gain >= LEAST_GAIN and (best is None or gain > best[0]):
                best = gain, item, fill
    return best


def choose(runs, goals, meets_floor) -> dict[str, dict[str, Any]]:
    """{goal: {pair, value, use, fill, gain}} over runs, a list of (pulls, gear_sets.trinket_values of a pull size).
    use, fill and gain are there when a third trinket is worth it. A goal that a pull size has no value for, and pull
    sizes scored in different units, get no choice, and their sets stay as they are."""
    pairs = set.intersection(*(set(run["pairs"]) for _, run in runs)) if runs else set()
    runs = [(weight, run) for weight, run in runs if weight > 0]
    total = sum(weight for weight, _ in runs)
    if not runs or len(pairs) < 2 or len({run["measured"] for _, run in runs}) > 1:
        return {}
    means = {pair: _mean(runs, total, pair) for pair in pairs}
    names = set.union(*(set(run["uses"]) for _, run in runs))
    uses = {}
    for item in names:
        found = [(weight, run["uses"][item]) for weight, run in runs if item in run["uses"]]
        uses[item] = found[0][1]["seconds"], {goal: sum(w * use.get(goal, 0.0) for w, use in found) / total
                                              for goal in STAMINA_GOALS}
    worn = runs[0][1]["worn"]
    out = {}
    for goal in goals:
        if not all(goal in run["goals"] for _, run in runs):
            continue
        in_stamina = goal == "balanced" or goal == "survival" and runs[0][1]["measured"]
        options = []
        for pair, metrics in means.items():
            if goal not in metrics or pair != worn and not meets_floor(goal, metrics):
                continue
            swap = _exchange(goal, pair, means, uses) if in_stamina else None
            value = metrics[goal] + (swap[0] if swap else 0.0)
            options.append(((round(value, 9), pair == worn, -len(pair - worn), sorted(map(str, pair))),
                            dict(pair=pair, value=value, **(dict(zip(("gain", "use", "fill"), swap)) if swap else {}))))
        if options:
            out[goal] = max(options, key=lambda option: option[0])[1]
    return out
