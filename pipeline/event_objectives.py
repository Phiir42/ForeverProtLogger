"""Event trials for Speed, Sustain and Survival across starting mana and Consecration rank limits."""

from dataclasses import replace
import re

from model import pull_sim as ps
from pipeline import live_encounters as le
from model.pull_rules import CRUSADER, FURY, GROUND, JUDGE, SHIELD, STRIKE, SWIFT
from pipeline import rotation_cumulative as history


class PlanPolicy(ps.Priority):
    """Ground rank, mana and remaining time follow RotationAdvice.groundReserve and groundChoice."""

    def __init__(self, order, keep=0.):
        super().__init__(order)
        self.keep = keep

    def wants(self, sim, name, *, check_mana=True):
        if (sim.spells[name].family or name) == GROUND:
            # Fixed durations are known. The time limit on an HP simulation is only a safety limit.
            if all(m.hp is None for m in sim.enc.mobs):
                minimum = 3 if sim.engaged == 1 else 1
                if sim.enc.max_seconds - sim.now + 1e-9 < minimum:
                    return False
            due = sim.ready.get(SHIELD, 0.) - sim.now <= 5
            cost = sim.spells[SHIELD].cost if SHIELD in sim.spells and due else 0.
            self.reserve[name] = max(self.keep, cost)
        return super().wants(sim, name, check_mana=check_mana)


def limits(order, spells):
    """Try the highest affordable learned rank first, then each successively lower limit."""
    if GROUND not in order:
        yield order
        return
    ranks = sorted(((int(m[1]), n) for n, spell in spells.items()
                    if spell.family == GROUND and 0 < spell.cost < spells[GROUND].cost
                    and (m := re.fullmatch(r"Consecration \(Rank (\d+)\)", n))),
                   reverse=True)
    names = (GROUND, *(name for _, name in ranks))
    index = order.index(GROUND)
    for i in range(len(names)):
        yield order[:index] + names[i:] + order[index+1:]


def keys_for(order, reserve, spells, place=None):
    """Test variants at full rank, then each rank limit on the band's order with Consecration."""
    keys: dict[tuple[tuple[str, ...], bool], None] = {}
    limited = False
    # Unlike Threat, each objective uses the five-second window even when reserve_shield is set.
    for variant, _ in le.variants(order, reserve, spells):
        if not variant:
            continue
        if ps.JUSTICE in variant and place in ("first", "early", "last"):
            variant = le.with_justice(variant, place)
        choices = limits(variant, spells)
        if limited:
            choices = (next(choices),)
        elif GROUND in variant:
            limited = True
        for priority in choices:
            keys[priority, False] = None
    return list(keys)


def at_mana(cases, fraction):
    """The opening mana is a fraction of the sheet's capacity, independent of the recorded balance."""
    if not 0 <= fraction <= 1:
        raise ValueError("Starting mana fraction must be between zero and one")
    return [(w, (sheet, enc, replace(start, mana=sheet.char["MANA"] * fraction)))
            for w, (sheet, enc, start) in cases]


def reserve_choice(rows, fastest, fixed):
    """Protect the next pull while comparing pace to unrestricted Speed."""
    safe = le.safe_rows(rows)
    if fixed:
        eligible = [r for r in safe if r["dps"] >= fastest["dps"] * le.SUSTAIN_PACE]
    else:
        eligible = [r for r in safe if r["seconds"] * le.SUSTAIN_PACE <= fastest["seconds"] + 1e-9]
    if eligible:
        least = min(r["spend"] for r in eligible)
        return next(r for r in eligible if r["spend"] <= least + abs(least) * le.TOLERANCE), True
    return min(safe, key=lambda r: (-r["dps"] if fixed else r["seconds"], r["spend"])), False


def trial_plans(cases, keys, mana_value, reserve, *, fixed=False, single=False, openings=True):
    """Play all candidates on paired streams, at full mana and, with openings, at each of OPENING_MANA.
    Fixed-duration pulls compare DPS because kill time is fixed."""
    seed = (2 * len(cases) * le.TRIALS + le.CONFIRM_RUNS) * 6000

    # Two batches of TRIALS on each qualifying pull, the same trial budget as the priority check.
    runs = 2 * le.TRIALS

    # Single targets supplied 24 trash and 25 boss pulls. Their full-mana rank limits moved
    # between samples of 8 and 32 trials. Use 64 as a build-time judgement (16 December validation).
    full_runs = 64 if single and not fixed else runs

    def plans(pct):
        played = at_mana(cases, pct / 100)
        trials = full_runs if pct == 100 else runs

        def score(key, keep):
            return le.measure(played, key, mana_value, trials, seed, policy=PlanPolicy(key[0], keep), paired=True)

        plain = [score(k, 0.) for k in keys]
        selected = le.objective_choice(plain, fixed=fixed)
        result = {k: le.plan_entry(r) for k, r in selected.items()}
        if reserve > 0:
            held = [score(k, reserve) if any(n.startswith(GROUND) for n in k[0]) else r
                    for k, r in zip(keys, plain)]
            pick, meets = reserve_choice(held, selected["speed"], fixed)
            result["reserved_sustain"] = dict(le.plan_entry(pick), ground_reserve=reserve, meets_floor=meets)
        return result

    return dict(plans=plans(100), openings={pct: plans(pct) for pct in le.OPENING_MANA if openings},
                shapes=len(cases), orders=len(keys), fixed=fixed, runs=full_runs)


def event_band_plans(character, weighted, label, band, mana_value, reserve, mobs, seconds, openings=True):
    """Use measured health when possible. Otherwise play the cumulative lengths and finally the sheet defaults."""
    finite = le.finite_setup(character, weighted, label) if weighted else None
    if finite:
        summary, fight, base = finite
        cases = le.qualifying_cases(weighted, label, summary, fight, base)
    else:
        summary = history.summarize(weighted, character.char["LEVEL"]).get(label)
        if not summary or None in summary["fight"].values():
            shape = dict(mobs=mobs, seconds=seconds, start=1., behind=character.fight.get("BEHIND", 0.))
            summary = dict(fight=character.fight, mobs=mobs, shapes=[shape], pulls=0)
        cases = le.historical_cases(character, label, summary)
    selected = le.choice(band) if band else None
    if selected:
        order = tuple(selected["priority"])
        guard = selected["reserve"]
    else:
        # Without a measured band, test the protection kit with Judgements off the global cooldown.
        order = ((CRUSADER,) if label == le.BOSS_BAND else ()) + (JUDGE, SWIFT, SHIELD, STRIKE, FURY, GROUND)
        guard = True
    checks = (band or {}).get("event") or {}
    place = (checks.get("justice") or {}).get("place")
    if place in ("first", "early", "last") and (spell := le.justice_spell(character)):
        cases = le.stunning_cases(cases, spell)
        order = le.with_justice(order, place)
    spells = cases[0][1][0].spells
    order = tuple(n for n in order if n in spells)
    # A held band (the whole-run pick, live_encounters.refine) plays its own order in every objective, as the whole
    # runs played it; only the Consecration rank limits are compared.
    keys = ([(o, False) for o in limits(order, spells)] if checks.get("held")
            else keys_for(order, guard, spells, place))
    if not keys:
        return None
    result = trial_plans(cases, keys, mana_value, reserve, fixed=finite is None,
                         single=label in ("1 attacker", le.BOSS_BAND), openings=openings)
    return dict(result, pulls=summary["pulls"])
