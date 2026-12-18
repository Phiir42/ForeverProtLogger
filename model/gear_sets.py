"""Compare complete inventory loadouts on the same recorded pulls."""
from collections import Counter, defaultdict
from itertools import product
import math
import re

from model import event_weights
from model import model_modes as mm

from model import item_lines


# Search sizes, a judgement on run time rather than a measurement: up to EXACT_LIMIT loadouts (and 65,536 loadout
# samples in all) are scored exhaustively; above that the search keeps BEAM_PER_GOAL plans per goal after each
# group of slots, and joins slots that share items or unique limits into groups of at most JOINT_LIMIT loadouts.
# Unmeasured: how often the beam misses the exhaustive best.
EXACT_LIMIT = 16384
BEAM_PER_GOAL = 10
JOINT_LIMIT = 256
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
    # A ratio of 0.95 gives -5.000000000000004 percent in floating point.
    return goal != "mana" or round(metrics.get("threat", -100.0), 9) >= -5


def rank(goal, pair):
    plan, metrics = pair
    covered = metrics.get("covered_pulls", 0) if goal == "survival" else 0
    return (goal in metrics, meets_floor(goal, metrics), covered, round(metrics.get(goal, 0.0), 9), -len(plan),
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


def leaders(results):
    """The results kept for the next step of the search: the BEAM_PER_GOAL best distinct plans for each goal. Two
    plans that swap the same items between paired slots count once."""
    keep = set()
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


def compare_copies(goal, plan, metrics, candidates):
    """Remove one physical copy from every possible slot. Worn gear scores zero."""
    for option in plan:
        remaining = (pair for pair in candidates if all(o["i"] != option["i"] for o in pair[0]))
        empty: dict[str, float] = {}
        other, fallback = max(remaining, key=lambda pair: rank(goal, pair), default=((), empty))
        item = option["item"]
        covered = metrics.get("covered_pulls", 0) if goal == "survival" else 0
        without = fallback.get("covered_pulls", 0) if goal == "survival" else 0
        yield dict(name=item["name"], link=item.get("link"), source=option["where"],
                   bag=item.get("bag"), slot=item.get("bag_slot"),
                   goal=goal, best=metrics[goal], fallback=fallback.get(goal, 0), covered=covered,
                   without=without, swaps=len(other))


class _PlanScorer:
    """Scores plans (lists of swaps) with the encounter's simulator measurements (event_weights): each plan's whole
    change, its set bonuses and weapon included, priced as the item rows are. Calling it returns
    [(plan, {goal: score})]: balanced and survival in Stamina equivalents, threat and damage in percent of the
    reference pulls' threat and damage per second, and mana as the change in mana left at the end of a pull. Missing
    outcomes use the same pulls with the rate model. A covered plan ranks by covered pulls, then time to
    death on the rest, since its survival cannot be expressed in Stamina equivalents."""

    def __init__(self, model, data, inputs, worn, chars, pulls):
        self.model, self.data, self.inputs, self.worn = model, data, inputs, worn
        self.chars, self.pulls = chars, pulls
        self.reference = (inputs.get("event_weights") or {}).get("reference") or {}

    def __call__(self, plans):
        changes, sheets, keys = {}, {}, {}
        for k, plan in enumerate(plans):
            bonus, _ = set_delta(self.worn, plan, self.data, self.inputs["ASSUMPTIONS"])
            weapon = next((o for o in plan if o["item"].get("equip_loc") in mm.WEAPON_LOCS), None)
            changes[k] = mm.plus(bonus, *(o["net"] for o in plan))
            keys[k] = weapon["i"] if weapon else None
            if weapon is not None:
                if keys[k] not in self.chars:
                    self.chars[keys[k]] = mm.weapon_char(self.chars[None], weapon["old"]["weapon"],
                                                         weapon["item"]["weapon"])
                sheets[k] = self.chars[keys[k]]
        survival: dict[object, float] = {}
        values = mm.item_values(self.model, self.inputs, self.pulls, changes, sheets, general=False,
                               survival=survival) if changes else {}
        moved = event_weights.outcomes(self.model, self.inputs, changes, sheets) if changes else {}
        scores = {k: _metrics(values.get(k), survival.get(k), moved.get(k), self.reference) for k in changes}
        missing = [k for k, row in scores.items() if not {"threat", "damage", "mana", "survival"} <= row.keys()]
        if missing:
            self._complete_goals(scores, changes, keys, missing)
        return [(plan, scores[k]) for k, plan in enumerate(plans)]

    def _complete_goals(self, scores, changes, keys, missing):
        """Compare each weapon group with the worn sheet on the same starting mana and pull lengths."""
        uses = mm.plus(*(mm.use_effect_stats(item, self.inputs["ASSUMPTIONS"]) for item in self.worn.values()))
        groups: defaultdict[int | None, dict] = defaultdict(dict)
        for k in missing:
            groups[keys[k]][k] = mm.plus(uses, changes[k])
        pulls = self.pulls or [(None, None)]
        totals = {k: dict(threat=0., damage=0., mana=0.) for k in missing}
        coverage: dict[int, list[tuple[dict, dict]]] = {k: [] for k in missing if "survival" not in scores[k]}
        for start, length in pulls:
            a = dict(self.inputs["ASSUMPTIONS"])
            if start is not None:
                a.update(START_MANA=start, T_PULL=length)
            args = dict(f=self.inputs["FIGHT"], t=self.inputs["TALENTS"], a=a, swaps_only=True, threat_only=True)
            base = self.model.model(c=self.chars[None], **args, swaps={0: uses})["swaps"][0]
            for key, swaps in groups.items():
                rows = self.model.model(c=self.chars[key], **args, swaps=swaps)["swaps"]
                for k, row in rows.items():
                    _add_outcomes(totals[k], row, base)
                    if k in coverage:
                        coverage[k].append((row, base))
        for k, samples in coverage.items():
            _rank_covered(scores[k], samples)
        for k, goals in totals.items():
            for goal, total in goals.items():
                scores[k].setdefault(goal, total / len(pulls))


def _rank_covered(scores, samples):
    """When time to death is infinite, rank by pulls covered, then percent gain on the other pulls."""
    floor = 1e-9  # forever_prot_weights_model clamps net damage per second here for log time to death.
    if any(base["net_dtps"] <= floor for _, base in samples):
        return
    finite = [100 * math.expm1((row["ln_ttd"] - base["ln_ttd"]) / 100)
              for row, base in samples if row["net_dtps"] > floor]
    covered = len(samples) - len(finite)
    if covered:
        scores.update(covered_pulls=covered, samples=len(samples), survival=sum(finite) / max(1, len(finite)))


def _add_outcomes(total, row, base):
    for goal, field in (("threat", "threat"), ("damage", "dps")):
        if not base[field]:
            total.pop(goal, None)
        elif goal in total:
            total[goal] += 100 * (row[field] / base[field] - 1)
    if row["mana_left"] is None or base["mana_left"] is None:
        total.pop("mana", None)
    elif "mana" in total:
        total["mana"] += row["mana_left"] - base["mana_left"]


def _metrics(value, survival, moved, reference):
    """A plan's goal scores (see _PlanScorer) from its priced value, survival part and outcome changes."""
    scores: dict[str, float] = {}
    if value is not None:
        scores.update(balanced=value, survival=survival)
    if moved is not None:
        threat, dps, _, spend = moved
        if reference.get("threat"):
            scores["threat"] = 100 * threat / reference["threat"]
        if reference.get("dps"):
            scores["damage"] = 100 * dps / reference["dps"]
        scores["mana"] = -spend
    return scores


def best_plan(model, data, inputs, pulls, inventory):
    """{the balanced (or damage) goal's plan, tested and excluded counts, objectives: each goal's plan, selected item
    links}: the best swaps from the inventory for each goal in GOALS, priced on the encounter's simulator
    measurements. A goal no tested plan can be scored on is left out."""
    worn = {r["slot"]: r for r in data["items"].get("equipped") or []}
    chars = {None: inputs["CHAR"]}
    evaluate = _PlanScorer(model, data, inputs, worn, chars, pulls)

    results, exact = search(inventory, worn, evaluate, max(1, len(pulls or ())))
    goals, selected = {}, {}
    review: dict[str, list[dict]] = {"copies": []} if data.get("_compare_copies") else {}
    for goal in GOALS:
        if results and not any(goal in m for _, m in results):
            continue
        candidates = [(p, m) for p, m in results if goal in m and meets_floor(goal, m)
                      and (m[goal] > 1e-9 or (goal == "survival" and m.get("covered_pulls")))]
        plan, metrics = max(candidates, key=lambda pair: rank(goal, pair), default=((), {}))
        goals[goal] = describe(plan, metrics, worn, data, inputs["ASSUMPTIONS"], bool(results))
        if plan:
            selected[goal] = [(o["item"]["link"], o["item"]["name"]) for o in plan if o["item"].get("link")]
            if review:
                review["copies"].extend(compare_copies(goal, plan, metrics, candidates))
    excluded = sum("balanced" not in m for _, m in results)
    main = goals.get("balanced") or goals.get("damage") or describe((), {}, worn, data, inputs["ASSUMPTIONS"], False)
    return dict(**main, tested=len(results), excluded=excluded, exact=exact, objectives=goals,
                selected=selected, **review)


def mana_change(value):
    """Preserve the direction of small mean changes across pulls."""
    if value == 0:
        return "unchanged"
    if abs(value) < .05:
        return "up by less than 0.1" if value > 0 else "down by less than 0.1"
    return f"{value:+.1f}" if abs(value) < 10 else f"{value:+.0f}"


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


def describe(plan, metrics, worn, data, a, has_candidates):
    """Summary of a plan's metrics for the report and the addon: the balanced score and its survival part in Stamina
    equivalents, the percent changes in threat and damage, the change in mana left, the slots swapped and the lines
    to show."""
    values = {k: metrics[k] for k in ("balanced", "survival", "threat", "damage") if k in metrics}
    values = dict({"delta": values.pop("balanced")} if "balanced" in values else {}, **values)
    lines = []
    if plan:
        parts = []
        if covered := metrics.get("covered_pulls"):
            samples = metrics["samples"]
            values.update(covered_pulls=covered, samples=samples)
            values.pop("survival")
            pulls = "the modeled pull" if samples == 1 else f"{covered} of {samples} modeled pulls"
            parts.append(f"No net damage on {pulls}")
            if covered < samples:
                values["remaining_survival_pct"] = metrics["survival"]
                parts.append(f"time to death on remaining pulls {metrics['survival']:+.1f}%")
        if "delta" in values:
            parts.append(f"{values['delta']:+.2f} Stamina equivalents, survival {values['survival']:+.2f}")
        if "threat" in values:
            parts.append(f"threat {values['threat']:+.1f}%")
        lines.append(", ".join(parts) if parts else "Not priced on the simulator measurements")
        if "damage" in metrics or "mana" in metrics:
            lines.append(", ".join(([f"Damage {metrics['damage']:+.1f}%"] if "damage" in metrics else [])
                                   + ([f"ending mana {mana_change(metrics['mana'])}"] if "mana" in metrics else [])))
        if "mana" in metrics:
            values["ending_mana_change"] = metrics["mana"]
        lines.extend(_swap_lines(plan, worn, data, a))
    else:
        lines.append("Keep equipped gear." if has_candidates else "No eligible swaps.")
    return dict(**values, slots=[o["slot"] for o in plan], lines=lines)
