"""What selling an owned item could cost: the best complete set that wears it against the best one without it, from the
gear that stays when every worse spare is sold too.

Both sets are priced from the same simulated pulls, so what the two have in common cancels. The error of the difference
comes from the repeats of those simulations that pipeline/sampling_errors.py makes, each a complete set of stat values
with some of the runs or one of the pulls left out. Pricing both sets with each repeat keeps the dependence between the
stats and the Stamina that they are all divided by. The margin beside an item's score can't do that: it adds the error
of each stat's value on a single dungeon run as if the errors were independent and none of them averaged out.
"""
import math

from model import event_weights, gear_sets, item_effects, model_modes

# The goals a set is worn for here. Threat counts in the balanced score, and a mana set is only a choice among sets that
# are equal in the others.
GOALS = ("balanced", "survival", "damage")


def jackknife_se(values):
    """The delete-one standard error around the repeats' own mean (pipeline/sampling_errors.jackknife_se)."""
    mean = math.fsum(values) / len(values)
    return math.sqrt((len(values) - 1) / len(values) * math.fsum((v - mean) ** 2 for v in values))


def _best(rows, goal):
    return max((row for row in rows if goal in row[1]), key=lambda row: (row[1][goal], -len(row[0])), default=None)


def _pairs(results, wanted):
    """{(item index, goal): (best set with the item, best set without it)}, sets as rows of results. wanted is {item
    index: the item's link}. Worn gear, the empty plan, is one of the sets without it. Copies of an item have one verdict,
    so a set without it has none of them. Nor has it a spare whose own best set is worse, except beside the item in its
    best set: that spare may be sold too, and two that replace each other must not both be sold because of the other."""
    rows = [((), dict.fromkeys(GOALS, 0.0)), *results]
    out = {}
    for goal in GOALS:
        copies = {i: {i} | {j for j, other in wanted.items() if link and other == link} for i, link in wanted.items()}
        found = {i: _best([row for row in rows if any(o["i"] in same for o in row[0])], goal)
                 for i, same in copies.items()}
        for i, best in found.items():
            if best is None:
                continue
            stay = {j for j, other in found.items() if other and other[1][goal] > best[1][goal]}
            stay = (stay | {o["i"] for o in best[0]}) - copies[i]
            out[i, goal] = best, _best([row for row in rows if all(o["i"] in stay for o in row[0])], goal)
    return out


def rate_spread(plan, other, inputs, goal):
    """The part of the error that the proc rates of the items in only one of two sets add (item_effects.rate_sd), in the
    goal's unit."""
    rates = inputs["ASSUMPTIONS"].get("ITEM_RATES")
    measured = inputs["event_weights"]
    if not rates:
        return 0.0
    table = measured["outcomes"] if goal == "damage" else measured["survival"]
    lam = inputs["ASSUMPTIONS"]["LAM"] if goal == "balanced" else 0.0

    def worth(name):
        name = name if name in table else event_weights.SAME_AS.get(name)
        value = table.get(name)
        if goal == "damage":
            return 100 * value[1] / measured["reference"]["dps"] if value else 0.0
        return (value or 0.0) + lam * (measured["threat"].get(name) or 0.0)

    kept = {o["i"] for o in plan} & {o["i"] for o in other}
    shared = {o["slot"] for o in plan} & {o["slot"] for o in other}
    items = [o["item"] for o in (*plan, *other) if o["i"] not in kept]
    items += [o["old"] for o in (*plan, *other) if o["slot"] not in shared and o.get("old")]
    total = 0.0
    for item in items:
        for effect in model_modes.item_effects_of(item):
            if sd := item_effects.rate_sd(effect):
                total += (sd * sum(worth(k) * v for k, v in item_effects.equivalents(effect, rates).items())) ** 2
    return math.sqrt(total)


def situations(item):
    """What the item's effects count on: ("area", biome) and ("creature", type or race) pairs."""
    found = []
    for effect in model_modes.item_effects_of(item):
        found += [("area", effect[key]) for key in ("zone_bonus", "zone_only") if effect.get(key)]
        found += [("creature", name) for key in ("vs", "vs_bonus") for name in effect.get(key) or ()]
        if effect.get("only_vs"):
            found.append(("creature", effect["only_vs"]))
    return list(dict.fromkeys(found))


def gaps(model, data, inputs, pulls, inventory, repeats):
    """{item index: {goal: dict(gap, se, rate)}} for every option of inventory, from the best sets with and without the
    item. gap is negative when the item is in no best set. balanced and survival are in Stamina equivalents, damage in
    percent of what you deal now. repeats is {source: [stat values]} of sampling_errors. An item with an effect that has no
    simulated value is left out, and so is every item when the pulls have none."""
    worn = {r["slot"]: r for r in data["items"].get("equipped") or []}

    def ranked(options):
        """The sets of these options, or [] when one of them can't be priced from the simulated values."""
        (results, _), _ = gear_sets.rank_plans(model, data, inputs, pulls, options, worn)
        return results if all(metrics.get("measured") for _, metrics in results) else []

    results = ranked(inventory)
    if not results:
        inventory = [option for option in inventory if ranked([option])]
        results = ranked(inventory)
    if not results:
        return {}
    pairs = _pairs(results, {o["i"]: o["item"].get("link") for o in inventory})
    plans = list({id(row[0]): row[0] for pair in pairs.values() for row in pair if row[0]}.values())
    place = {id(plan): k for k, plan in enumerate(plans)}

    def repeat(weights):
        """Every plan's metrics with one repeat's stat values, or None when the repeat lost a value they need."""
        if not weights:
            return None
        scorer = gear_sets.MeasuredPlans(model, data, {**inputs, "event_weights": weights}, worn, {},
                                          {None: inputs["CHAR"]}, pulls, gear_sets.GOALS)
        try:
            return [metrics for _, metrics in scorer(plans)]
        except (gear_sets.IncompleteTrials, model.SurvivalRateError):
            return None

    # Leaving out a failed repeat would hide that the values are unstable, so then no difference is certain.
    played = {source: [repeat(weights) for weights in made] for source, made in repeats.items()}
    unstable = any(metrics is None for made in played.values() for metrics in made)

    def value(metrics, plan, goal):
        return metrics[place[id(plan)]][goal] if plan else 0.0

    out: dict = {}
    for (i, goal), (best, other) in pairs.items():
        variance = math.inf if unstable else 0.0
        for made in () if unstable else played.values():
            if len(made) > 1:
                variance += jackknife_se([value(m, best[0], goal) - value(m, other[0], goal) for m in made]) ** 2
        out.setdefault(i, {})[goal] = dict(gap=best[1][goal] - other[1][goal], se=math.sqrt(variance),
                                           rate=rate_spread(best[0], other[0], inputs, goal),
                                           wear=[(o["slot"], o["item"]["name"]) for o in best[0]],
                                           instead=[(o["slot"], o["item"]["name"]) for o in other[0]])
    return out
