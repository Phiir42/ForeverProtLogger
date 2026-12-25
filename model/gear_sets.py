"""Compare complete inventory loadouts on the same recorded pulls."""
from collections import Counter, defaultdict
from itertools import product
import math
import re

from model import enchants, event_weights, item_effects, item_lines, run_trinkets
from model.gear_limits import TAKEN_TOLERANCE, VALUE_TOLERANCE
from model import model_modes as mm


# Search sizes, a judgement on run time rather than a measurement: up to EXACT_LIMIT loadouts (and 65,536 loadout
# samples in all) are scored exhaustively; above that the search keeps BEAM_PER_GOAL plans per goal after each
# group of slots, and joins slots that share items or unique limits into groups of at most JOINT_LIMIT loadouts.
# Against an exact dynamic program on made-up bags of 20 to 60 spares, that search missed the best plan in none of 600
# bags without a set and in 5 of 2,100 with sets (research/set_search_misses.py).
EXACT_LIMIT = 16384
BEAM_PER_GOAL = 10
JOINT_LIMIT = 256
NET_DTPS_EPSILON = 1e-9  # The model clamps net damage per second to this value before taking its logarithm.
GOALS = ("balanced", "survival", "threat", "damage", "mana")


def legal(plan, worn):
    if len({o["i"] for o in plan}) != len(plan):
        return False
    changes = {o["slot"]: o["item"] for o in plan}
    if len(changes) != len(plan):
        return False
    final = {**worn, **changes}
    # A kept copy can have a unique line missing from the candidate's tooltip.
    return all(mm.can_equip_copy(item, final, slot) for slot, item in final.items()
               if slot in changes or item.get("equip_limit"))


def meets_floor(goal, metrics):
    """Compare the complete set with worn gear. Positive changes never count against either limit."""
    if goal != "mana":
        return True
    if round(metrics.get("threat", -math.inf), 9) < -100 * VALUE_TOLERANCE:
        return False
    if metrics.get("measured"):
        # gear_trials.stat_weights measures 100 * log(worn cost / new cost) per Stamina point.
        step = metrics.get("stamina_log_cost")
        if not step or step <= 0 or "survival" not in metrics:
            return False
        return round(metrics["survival"] * step + 100 * math.log1p(TAKEN_TOLERANCE), 9) >= 0
    return round(metrics.get("mana_survival", metrics.get("survival", -math.inf)), 9) >= -100 * TAKEN_TOLERANCE


def rank(goal, pair):
    plan, metrics = pair
    covered = metrics.get("covered_pulls", 0) if goal == "survival" else 0
    return (meets_floor(goal, metrics), covered, round(metrics[goal], 9), -len(plan),
            tuple(sorted(((-o["i"], -o["slot"]) for o in plan), reverse=True)))


def linked_slots(slots, worn):
    """Consider small groups sharing physical copies or unique limits before pruning."""
    links = defaultdict(set)
    for slot, options in slots.items():
        for o in options:
            links[slot].add(("copy", o["i"]))
        for item in [worn.get(slot, {}), *(o["item"] for o in options)]:
            group = (item.get("equip_limit") or {}).get("group")
            if group is not None:
                links[slot].add(("group", group))
    pending = list(slots)
    while pending:
        first = pending.pop(0)
        block = [first]
        size = len(slots[first]) + 1
        while True:
            other = next((s for s in pending if size * (len(slots[s]) + 1) <= JOINT_LIMIT
                          and any(links[s] & links[t] for t in block)), None)
            if other is None:
                break
            pending.remove(other)
            block.append(other)
            size *= len(slots[other]) + 1
        yield block


def set_pieces_changed(plan):
    """{set ID: pieces gained or lost} for the sets a plan touches."""
    change: Counter[object] = Counter()
    for o in plan:
        change[o["item"].get("set_id")] += 1
        change[(o.get("old") or {}).get("set_id")] -= 1
    return {sid: n for sid, n in change.items() if sid and n}


def leaders(results):
    """The results kept for the next step of the search: the BEAM_PER_GOAL best distinct plans for each goal, and the
    best plan for each number of pieces of each set, since a set can lose until its last piece brings the bonus. Two
    plans that swap the same items between paired slots count once."""
    keep = set()
    pieces = [set_pieces_changed(plan).items() for plan, _ in results]
    for goal in GOALS:
        ranked = sorted((i for i, (_, m) in enumerate(results) if goal in m),
                        key=lambda i: rank(goal, results[i]), reverse=True)
        seen = set()
        for i in ranked:
            plan = results[i][0]
            # Reversing two rings or trinkets leaves the same items equipped.
            key = (frozenset(o["i"] for o in plan), frozenset(o["slot"] for o in plan))
            if key in seen:
                continue
            seen.add(key)
            keep.add(i)
            if len(seen) == BEAM_PER_GOAL:
                break
        counted: set[tuple[object, int]] = set()
        for i in ranked:
            if not counted.issuperset(pieces[i]):
                counted.update(pieces[i])
                keep.add(i)
    return [results[i] for i in sorted(keep)]


def combinations(groups):
    """None keeps the equipped item. The unchanged loadout is already the baseline."""
    for choice in product(*([None, *group] for group in groups)):
        plan = tuple(o for o in choice if o is not None)
        if plan:
            yield plan


def search(inventory, worn, evaluate, samples):
    """Each slot can retain its worn item. Keep contenders for every goal when enumeration is too large."""
    slots = defaultdict(list)
    for o in inventory:
        slots[o["slot"]].append(o)
    if math.prod(len(group) + 1 for group in slots.values()) <= min(EXACT_LIMIT, 65536 // samples):
        return evaluate([p for p in combinations(slots.values()) if legal(p, worn)]), True

    retained: list[tuple[tuple[dict, ...], dict[str, float]]] = []
    results = []
    blocks = list(linked_slots(slots, worn))
    for index, block in enumerate(blocks):
        choices = list(combinations(slots[s] for s in block))
        prefixes = [()] + [plan for plan, _ in retained]
        plans = [p + choice for p in prefixes for choice in choices if legal(p + choice, worn)]
        rows = evaluate(plans)
        results.extend(rows)
        if index + 1 < len(blocks):
            retained = leaders(retained + rows)
    return results, False


def set_effects(lines):
    """Group copies of a bonus by text and threshold, even if its active tooltip omits the count."""
    effects: defaultdict[str, defaultdict[int | None, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for line in lines:
        text = re.sub(r"^\(\d+\) ", "", line["text"])
        effects[text][mm.set_pieces_of(line)].append(line)
    for thresholds in effects.values():
        if None in thresholds and len(thresholds) > 1:
            active = thresholds.pop(None)
            if len(thresholds) == 1:
                next(iter(thresholds.values())).extend(active)
        yield from thresholds.items()


def set_delta(worn, changes, data, assumptions):
    """Apply every threshold crossed by the final piece count exactly once."""
    before = Counter(r.get("set_id") for r in worn.values())
    sets = {s["set_id"]: s for s in data["items"].get("sets") or []}
    for sid, summary in sets.items():
        before[sid] = summary["pieces"]
    after = before.copy()
    for o in changes:
        after[(o["old"] or {}).get("set_id")] -= 1
        after[o["item"].get("set_id")] += 1
    stats: Counter[str] = Counter()
    notes: list[str] = []
    records = [*(o["item"] for o in changes), *worn.values()]
    for sid in after:
        if sid and after[sid] != before[sid]:
            _set_change(sid, (before[sid], after[sid]), sets.get(sid, {}), records, (data, assumptions),
                        (stats, notes))
    return stats, notes


def _set_lines(sid, summary, records):
    name = summary.get("name")
    effects: list[dict] = []
    for item in records:
        if item.get("set_id") == sid:
            name = item.get("set_name") or name
            effects.extend(item.get("set_lines") or [])
    effects.extend(summary.get("active_lines") or [])
    return name, effects


def _set_change(sid, counts, summary, records, inputs, totals):
    """Add to totals (stats, notes) the bonuses of set sid gained or lost between counts (before, after) pieces."""
    data, assumptions = inputs
    stats, notes = totals
    gain = counts[1] > counts[0]
    low, high = sorted(counts)
    resolve = (((data.get("checks") or {}).get("kroldok_resolve") or {}).get("healing_per_block")
               if gain else assumptions.get("KROLDOK_HEAL_PER_BLOCK"))
    name, effects = _set_lines(sid, summary, records)
    if not effects or (not gain and summary.get("active") and not summary.get("active_lines")):
        notes.append(f"{name or sid} has an unknown set threshold outside the score.")
    for n, copies in set_effects(effects):
        if n is None:
            notes.append(f"{name or sid} has an unknown set threshold outside the score.")
        elif low < n <= high:
            # A partial record can supply the piece count while another supplies the stats.
            values = max((mm.set_line_stats(line, resolve, assumptions) for line in copies), key=len)
            text = max((line["text"] for line in copies), key=len)
            if gain:
                stats.update(values)
            else:
                stats.subtract(values)
            notes.append(f"{'Gain' if gain else 'Lose'} {name or sid} {text}"
                         + ("" if values else " (outside score)"))


def compare_copies(goal, plan, metrics, candidates, skip=()):
    """Remove one physical copy from every possible slot. Worn gear scores zero."""
    for option in plan:
        if any(option is o for o in skip):
            continue
        remaining = (pair for pair in candidates if all(o["i"] != option["i"] for o in pair[0]))
        empty: dict[str, float] = {}
        other, fallback = max(remaining, key=lambda pair: rank(goal, pair), default=((), empty))
        item = option["item"]
        covered = metrics.get("covered_pulls", 0) if goal == "survival" else 0
        without = fallback.get("covered_pulls", 0) if goal == "survival" else 0
        yield dict(name=item["name"], link=item.get("link"), source=option["where"],
                   bag=item.get("bag"), slot=item.get("bag_slot"),
                   goal=goal, best=metrics[goal], fallback=fallback.get(goal, 0), covered=covered,
                   without=without, swaps=len(other),
                   **({"measured": True} if goal == "survival" and metrics.get("measured") else {}))


class _PlanScorer:
    """Scores plans (lists of swaps) on every sample pull, grouped by the weapon each wields. Calling it returns
    [(plan, {goal: weighted percent change})] and counts the pulls where healing and absorbs cover all incoming
    damage under covered_pulls."""

    def __init__(self, model, data, inputs, worn, uses, chars, samples, available):
        self.model, self.data, self.inputs, self.worn, self.uses = model, data, inputs, worn, uses
        self.chars, self.samples, self.available = chars, samples, available

    def __call__(self, plans):
        groups = self._weapon_groups(plans)
        scores = [dict.fromkeys(self.available, 0.) for _ in plans]
        covered = [0] * len(plans)
        # A covered baseline has no finite time to death. Preserve coverage on those pulls.
        safety = [0.] * len(plans)
        for args, base, weight, scale in self.samples:
            for key, swaps in groups.items():
                rows = self.model.model(c=self.chars[key], **args, swaps_only=True, threat_only=True,
                                        swaps=swaps)["swaps"]
                for k, result in rows.items():
                    safety[k] += _mana_survival(result, base)
                    covered[k] += _add_score(scores[k], result, base, args, weight, scale)
        for k, score in enumerate(scores):
            for goal in score:
                count = len(self.samples) - covered[k] if goal == "survival" else len(self.samples)
                if count:
                    score[goal] /= count
            score["mana_survival"] = safety[k] / len(self.samples)
            if covered[k]:
                score["covered_pulls"] = covered[k]
        return list(zip(plans, scores))

    def _weapon_groups(self, plans):
        """{weapon key: {plan index: summed stat change}}, with each new weapon's character added to chars."""
        groups: defaultdict[int | None, dict[int, dict[str, float]]] = defaultdict(dict)
        for k, plan in enumerate(plans):
            bonus, _ = set_delta(self.worn, plan, self.data, self.inputs["ASSUMPTIONS"])
            weapon = next((o for o in plan if o["item"].get("equip_loc") in mm.WEAPON_LOCS), None)
            key = weapon["i"] if weapon else None
            if key not in self.chars:
                assert weapon is not None  # The worn weapon already has the None key.
                self.chars[key] = mm.weapon_char(self.chars[None], weapon["old"]["weapon"], weapon["item"]["weapon"])
            groups[key][k] = mm.plus(self.uses, bonus, *(o["net"] for o in plan))
        return groups


class _IncompleteTrials(Exception):
    """One missing measurement invalidates comparisons across the entire search."""


# Healing for each block (Krol'dok Battlegear's four-piece bonus) has no trial. In the rate model it changes only the
# damage left after healing, never threat, damage or mana.
RESOLVE = "Krol'dok Resolve healing"


def _resolve_values(model, inputs, pulls, changes, sheets, *, general, survival):
    """Price a gained or lost Krol'dok block heal with the rate model, as the item tooltips do, once per amount. Any
    other part without a trial still sends the whole search to the rate model."""
    if sheets or any(set(change) != {RESOLVE} for change in changes.values()):
        raise _IncompleteTrials
    amounts = {change[RESOLVE]: change for change in changes.values()}
    cost: dict[float, float] = {}
    values = mm.swap_values(model, {**inputs, "event_weights": None}, pulls, amounts, general=general, survival=cost)
    survival.update({k: cost[change[RESOLVE]] for k, change in changes.items()})
    return {k: values[change[RESOLVE]] for k, change in changes.items()}


class _MeasuredPlans(_PlanScorer):
    """Use net changes from worn gear. Trials already include the effects of the worn items."""

    def __call__(self, plans):
        if not plans:
            return []
        changes, sheets = {}, {}
        for key, group in self._weapon_groups(plans).items():
            changes.update(group)
            if key is not None:
                sheets.update(dict.fromkeys(group, self.chars[key]))
        survival: dict[int, float] = {}
        values = event_weights.swaps(self.model, self.inputs, self.samples, changes, sheets, survival, _resolve_values)
        rest = {k: {name: v for name, v in change.items() if name != RESOLVE} for k, change in changes.items()}
        outcomes = event_weights.outcomes(self.model, self.inputs, rest, sheets)
        if outcomes.keys() != changes.keys():
            raise _IncompleteTrials
        reference = self.inputs["event_weights"]["reference"]
        scores = []
        for k, plan in enumerate(plans):
            threat, damage, _, spent = outcomes[k]
            scores.append((plan, dict(balanced=values[k], survival=survival[k], measured=True,
                                      stamina_log_cost=self.inputs["event_weights"].get("stamina_log_cost"),
                                      threat=100 * threat / reference["threat"],
                                      damage=100 * damage / reference["dps"], mana=-spent)))
        return scores


def _search_with(pin, inventory, worn, evaluate, samples):
    """search over the plans that hold the trinkets of pin (its options, none for the worn pair). Without a pin, every
    plan."""
    if pin is None:
        return search(inventory, worn, evaluate, samples)

    def pinned(plans):
        return [(plan, metrics) for plan, (_, metrics) in zip(plans, evaluate([pin + plan for plan in plans]))]
    rest = [o for o in inventory if o["slot"] not in run_trinkets.SLOTS]
    results, exact = search(rest, {**worn, **{o["slot"]: o["item"] for o in pin}}, pinned, samples)
    return evaluate([pin] if pin else []) + [(pin + plan, metrics) for plan, metrics in results], exact


def _rank_plans(model, data, inputs, pulls, inventory, worn, pin=None):
    """Restart from all candidates if a later group needs the fallback, including any pruned earlier sets."""
    trials = inputs.get("event_weights") or {}
    ref = trials.get("reference") or {}
    chars = {None: inputs["CHAR"]}
    count = max(1, len(pulls or ()))
    defense = trials.get("survival") or {}
    if (ref.get("threat") and ref.get("dps") and trials.get("outcomes")
            and {"Stamina", "spells", "swings"} <= defense.keys() <= (trials.get("threat") or {}).keys()):
        measured = _MeasuredPlans(model, data, inputs, worn, {}, chars, pulls, GOALS)
        try:
            return _search_with(pin, inventory, worn, measured, count), GOALS
        except (_IncompleteTrials, model.SurvivalRateError):
            pass
    # The rate model starts from a sheet without use effects. Include them on both sides of each comparison.
    uses = mm.plus(*(mm.use_effect_stats(item, inputs["ASSUMPTIONS"]) for item in worn.values()))
    samples, available = _plan_samples(model, inputs, pulls, chars, uses)
    evaluate = _PlanScorer(model, data, inputs, worn, uses, chars, samples, available)
    return _search_with(pin, inventory, worn, evaluate, len(samples)), available


def _mana_survival(result, base):
    """Percent change in time to death. A fully covered pull cannot offset losses on other pulls."""
    if result["net_dtps"] <= NET_DTPS_EPSILON:
        return 0.
    if base["net_dtps"] <= NET_DTPS_EPSILON:
        return -math.inf
    return 100 * math.expm1((result["ln_ttd"] - base["ln_ttd"]) / 100)


def _add_score(score, result, base, args, weight, scale):
    """Add one pull's result to a plan's goal scores; returns 1 when healing and absorbs cover all incoming damage
    (time to death has no finite value then), else 0."""
    pct = 100 * (result["threat"] / base["threat"] - 1)
    score["threat"] += pct
    score["damage"] += 100 * (result["dps"] / base["dps"] - 1)
    if result["mana_left"] is None:
        score.pop("mana", None)
    elif "mana" in score:
        score["mana"] += result["mana_left"] - base["mana_left"]
    if "survival" not in score:
        return 0
    if result["net_dtps"] <= NET_DTPS_EPSILON:
        score.pop("balanced", None)
        return 1
    diff = result["ln_ttd"] - base["ln_ttd"]
    score["survival"] += 100 * math.expm1(diff / 100)
    if "balanced" in score:
        # the Stamina weight carries the model's survival scale, so the difference takes it too
        score["balanced"] += (scale * diff + args["a"]["LAM"] * pct) / weight
    return 0


def _plan_samples(model, inputs, pulls, chars, uses):
    """Baseline and Stamina normalization for each pull and the goals supported on all of them."""
    samples = []
    for start, length in pulls or [(None, None)]:
        a = dict(inputs["ASSUMPTIONS"])
        if start is not None:
            a.update(START_MANA=start, T_PULL=length)
        args = dict(f=inputs["FIGHT"], t=inputs["TALENTS"], a=a)
        base = model.model(c=chars[None], **args, swaps_only=True, threat_only=True, swaps={0: uses})["swaps"][0]
        weight, scale = None, 1.0
        if base["net_dtps"] > NET_DTPS_EPSILON:
            try:
                # Stamina changes only health, so the same net damage cancels in the log difference.
                stamina = model.model(c=chars[None], **args, only_stamina_weight=True)
                weight, scale = stamina["eff"]["Stamina"][0], stamina.get("survival_scale", 1.0)
            except model.SurvivalRateError:
                pass
        samples.append((args, base, weight, scale))

    available = list(GOALS)
    if not all(weight for _, _, weight, _ in samples):
        available.remove("balanced")
    if any(base["net_dtps"] <= NET_DTPS_EPSILON for _, base, _, _ in samples):
        available.remove("survival")
    if any(base["mana_left"] is None for _, base, _, _ in samples):
        available.remove("mana")

    return samples, available


def trinket_values(model, data, inputs, pulls, inventory):
    """What run_trinkets.choose needs of one pull size: each pair of owned trinkets as (plan, metrics) against the worn
    pair, and the value of each long use."""
    worn = {r["slot"]: r for r in data["items"].get("equipped") or []}
    options = [o for o in inventory if o["slot"] in run_trinkets.SLOTS]
    (results, _), goals = _rank_plans(model, data, inputs, pulls, options, worn)
    at_worn = run_trinkets.pair_of((), worn)
    pairs = {at_worn: ((), dict.fromkeys(goals, 0.0))}
    # The same two trinkets can come from more than one plan: the one with the fewest changes stands for them.
    for plan, metrics in sorted(results, key=lambda row: (len(row[0]), [o["slot"] for o in row[0]])):
        pairs.setdefault(run_trinkets.pair_of(plan, worn), (plan, metrics))
    measured = bool(results) and all(metrics.get("measured") for _, metrics in results)
    if measured:
        pairs[at_worn][1].update(measured=True, stamina_log_cost=inputs["event_weights"].get("stamina_log_cost"))
    owned = {-slot: worn[slot] for slot in run_trinkets.SLOTS if slot in worn}
    owned.update({o["i"]: o["item"] for o in options})
    return dict(worn=at_worn, goals=goals, measured=measured, pairs=pairs, owned=owned,
                uses=_trinket_uses(model, inputs, pulls, owned))


def _trinket_uses(model, inputs, pulls, owned):
    """{trinket, as run_trinkets.pair_of names it: its long use's cooldown in seconds and value for each goal in
    Stamina equivalents}."""
    rates = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    found = {name: use for name, item in owned.items() if (use := item_effects.long_use(item, rates))}
    survival: dict[object, float] = {}
    values = mm.item_values(model, inputs, pulls, {name: _use_stats(owned[name], inputs) for name in found},
                            survival=survival) if found else {}
    return {name: dict(seconds=found[name][1]["cooldown_s"], balanced=values[name], survival=survival[name])
            for name in values}


def _use_stats(item, inputs):
    """The part of an item's stats that its use effects give."""
    return mm.use_effect_stats(dict(effects=[e for e in item.get("effects") or () if e["trigger"] == "use"],
                                    use_effect=item.get("use_effect")), inputs["ASSUMPTIONS"])


def best_plan(model, data, inputs, pulls, inventory, pins=None):
    """{the balanced (or damage) goal's plan, tested and excluded counts, objectives: each goal's plan, selected item
    links}: the best swaps from the inventory for each goal in GOALS over the given pulls. A goal is left out when
    the pulls cannot score it. pins gives a goal the plan of its trinkets for the whole run (run_trinkets.choose): its
    set always holds those, also on a pull size where another pair scores better."""
    worn = {r["slot"]: r for r in data["items"].get("equipped") or []}
    pins = pins or {}
    searches: dict[tuple | None, tuple] = {}

    def ranked(goal):
        pin = pins.get(goal)
        key = None if pin is None else tuple((o["i"], o["slot"]) for o in pin)
        if key not in searches:
            searches[key] = _rank_plans(model, data, inputs, pulls, inventory, worn, pin)
        return searches[key]
    available = ranked("balanced")[1]
    uses = _use_lines(model, inputs, pulls, [*worn.values(), *(o["item"] for o in inventory)])
    goals, selected = {}, {}
    review: dict[str, list[dict]] = {"copies": []} if data.get("_compare_copies") else {}
    count = max(1, len(pulls or ()))
    for goal in available:
        results, pin = ranked(goal)[0][0], pins.get(goal)
        candidates = [(p, m) for p, m in results if meets_floor(goal, m)
                      and (m.get(goal, 0) > 1e-9 or (goal == "survival" and m.get("covered_pulls")))]
        if pin:
            candidates = [(p, m) for p, m in results if goal in m]
        plan, metrics = max(candidates, key=lambda pair: rank(goal, pair), default=((), {}))
        goals[goal] = describe(plan, metrics, worn, data, inputs["ASSUMPTIONS"], bool(results), count)
        final = {**worn, **{o["slot"]: o["item"] for o in plan}}
        goals[goal]["lines"].extend(dict.fromkeys(uses[r["name"]] for r in final.values() if r["name"] in uses))
        if plan:
            selected[goal] = [(o["item"]["link"], o["item"]["name"]) for o in plan if o["item"].get("link")]
            if review:
                # Every set of the goal holds the run's trinkets, so there is none without them to compare with.
                review["copies"].extend(compare_copies(goal, plan, metrics, candidates, skip=pin or ()))
    (results, exact), _ = ranked("balanced")
    excluded = sum("balanced" not in m for _, m in results)
    main = goals.get("balanced") or goals["damage"]
    return dict(**main, tested=len(results), excluded=excluded, exact=exact, objectives=goals,
                selected=selected, **review)


def mana_change(value):
    """Preserve the direction of small mean changes across pulls."""
    if value == 0:
        return "unchanged"
    if abs(value) < .05:
        return "up by less than 0.1" if value > 0 else "down by less than 0.1"
    return f"{value:+.1f}" if abs(value) < 10 else f"{value:+.0f}"


def _use_lines(model, inputs, pulls, items):
    """{item name: line} for each item whose score counts on a use effect with a long cooldown: in how many pulls,
    on how many enemies, and what the use is worth. Without the use the item loses that much."""
    rates = inputs["ASSUMPTIONS"].get("ITEM_RATES") or item_effects.rates(inputs)
    found = {r["name"]: (r, use) for r in items if (use := item_effects.long_use(r, rates))}
    stats = {name: _use_stats(r, inputs) for name, (r, _) in found.items()}
    values = mm.item_values(model, inputs, pulls, stats) if stats else {}
    lines = {}
    for name, (_, (per_pull, effect)) in found.items():
        line = f"Counts on using {name} in about 1 in {round(1 / per_pull)} of these pulls"
        if (effect.get("targets") or 1) > 1 and effect.get("over_s"):
            reach = max(1, round(min(effect["targets"], rates["n_mobs"])))
            line += f", on {reach} {'enemy' if reach == 1 else 'enemies'} for all {effect['over_s']:g} s"
        if name in values:
            line += f". The use is worth {values[name]:.1f} Stamina equivalents"
        lines[name] = line
    return lines


def _swap_lines(plan, worn, data, a):
    """One line per changed slot followed by the set bonuses and qualifications."""
    lines = []
    _, notes = set_delta(worn, plan, data, a)
    for o in plan:
        slot, old, new = o["slot"], o["old"] or {}, o["item"]
        source = o["where"]
        if new.get("bag") is not None and new.get("bag_slot") is not None:
            source += f" {new['bag']}, slot {new['bag_slot']}"
        lines.append(f"{mm.SLOT_NAMES.get(slot, 'slot')} {slot}: {old.get('name') or 'empty'} -> "
                     f"{new['name']} ({source})")
        if new.get("equip_loc") in mm.WEAPON_LOCS:
            note = enchants.lost_note(old.get("name"), (old.get("enchant_part") or {}).get("name"),
                                      new["name"], (new.get("enchant_part") or {}).get("name"),
                                      o.get("enchants_counted", False))
            if note:
                notes.append(note[0].upper() + note[1:])
        notes.extend(mm.unscored_caveats(new, old) + mm.unscored_caveats(old, new, lost=True))
        if item_lines.has_eye(new) != item_lines.has_eye(old):
            notes.append(item_lines.eye_note(a.get("MURLOC_SHARE", 0.)))
    if any(mm.use_effect_stats(item, a) for item in [*worn.values(), *(o["item"] for o in plan)]
           if item.get("use_effect")):
        notes.append("Use effect averaged over pulls")
    if sum(o["net"].get("Hit (1%)", 0) for o in plan) < 0 and not a["OWN_MISS"]:
        notes.append("Hit loss assumes no spare melee hit")
    lines.extend(dict.fromkeys(notes))
    return lines


def describe(plan, metrics, worn, data, a, has_candidates, samples):
    """Summary of a plan's metrics for the report and the addon: the percent changes in balanced score, time to death
    and threat, the pulls with no net damage when any are, the slots swapped and the lines to show."""
    delta, ttd, tps = (metrics.get(key, 0) for key in ("balanced", "survival", "threat"))
    covered = metrics.get("covered_pulls", 0)
    values = dict(delta=delta, survival_pct=ttd)
    lines = []
    if plan:
        if metrics.get("measured"):
            values = dict(delta=delta, survival=ttd)
            lines.append(f"{delta:+.2f} Stamina equivalents, survival {ttd:+.2f} Stamina equivalents, "
                         f"threat {tps:+.1f}%")
        elif covered:
            values = dict(covered_pulls=covered)
            pulls = "the modeled pull" if samples == 1 else f"{covered} of {samples} modeled pulls"
            lines.append(f"No net damage on {pulls}, threat {tps:+.1f}%")
            if covered < samples:
                values["remaining_survival_pct"] = ttd
                lines.append(f"Time to death on remaining pulls {ttd:+.1f}%")
        elif "balanced" in metrics:
            lines.append(f"{delta:+.2f} Stamina equivalents, time to death {ttd:+.1f}%, threat {tps:+.1f}%")
        elif "survival" in metrics:
            values.pop("delta")
            lines.append(f"Time to death {ttd:+.1f}%, threat {tps:+.1f}%")
        else:
            values = {}
            lines.append(f"Threat {tps:+.1f}%, survival unavailable")
        if "mana" in metrics:
            values["ending_mana_change"] = metrics["mana"]
        lines.append(f"Damage {metrics['damage']:+.1f}%" +
                     (f", ending mana {mana_change(metrics['mana'])}" if "mana" in metrics else ""))
        lines.extend(_swap_lines(plan, worn, data, a))
    else:
        lines.append("Keep equipped gear." if has_candidates else "No eligible swaps.")
    return dict(**values, threat_pct=tps, slots=[o["slot"] for o in plan], lines=lines)
