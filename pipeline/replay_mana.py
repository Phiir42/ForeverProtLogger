"""Mana return events and comparisons at the end of recorded combat."""
from dataclasses import replace
from statistics import mean

from pipeline import forecast_accuracy
from model import pull_sim as ps

WISDOM_JUDGED = "Judgement of Wisdom"
SANCTIFIED = "Sanctified Judgement"
LAY_ON_HANDS = "Lay on Hands"


def own_wisdom_windows(trace):
    """(start, end) seconds of the pull while your Judgement of Wisdom is on some enemy, from the pull's carried and
    logged aura events (the debuff lasts its tooltip's 40 s from its last application or refresh)."""
    ends, windows = {}, []
    for a in trace["carry_in"]["auras"]:
        if a["name"] == WISDOM_JUDGED and a.get("remaining"):
            ends[a["target"]] = (0.0, a["remaining"])
    for e in sorted(trace["aura_events"], key=lambda e: e["t"]):
        if e["name"] != WISDOM_JUDGED:
            continue
        begin = ends.pop(e["target"], None)
        if e["event"] == "removed":
            if begin:
                windows.append((begin[0], e["t"]))
            continue
        if begin and begin[1] < e["t"]:
            windows.append(begin)
            begin = None
        ends[e["target"]] = (begin[0] if begin else e["t"], e["t"] + (e.get("duration") or ps.WISDOM_JUDGED_SECONDS))
    windows.extend(ends.values())
    return tuple(windows)


def fixed_setup(setup):
    """The setup of the fixed-return replay: no Shield Specialization refund, Wisdom return or Sanctified Judgement
    roll, because its encounter copies every return the log shows (recorded_mana_events with fixed)."""
    return replace(setup, values=dict(setup.values, SS_REFUND=0), wisdom_seal_mana=0, wisdom_judged_mana=0,
                   judgement_return=(0.0, 0.0))


def _modeled_gains(trace, setup, fixed):
    # Shield Specialization's refunds are modeled, and so are Wisdom's returns where the setup has their mana and
    # Sanctified Judgement's where the setup rolls it (with_saved_talents). A Judgement of Wisdom return while none
    # of yours is on an enemy came from another paladin's and stays recorded.
    modeled_gains = set() if fixed else {"Shield Specialization"}
    if not fixed and setup.judgement_return[0]:
        modeled_gains.add(SANCTIFIED)
    own_judged: tuple[tuple[float, float], ...] = ()
    if not fixed and setup.wisdom_seal_mana:
        modeled_gains.add(ps.WISDOM)
    if not fixed and setup.wisdom_judged_mana:
        own_judged = own_wisdom_windows(trace)
    return modeled_gains, own_judged


# Sanctified Judgement by rank (Wowhead /forever spell 1311074): chance 33%, 66%, 100%; 20% of the judged seal's
# cost per rank. The same values as talent_effects and pull_replay.with_saved_talents use.
SANCTIFIED_CHANCE = (0.0, 0.33, 0.66, 1.0)
SANCTIFIED_SHARE = 0.2


def sanctified_rank(trace, setup):
    """The highest Sanctified Judgement rank the pull's logged returns show: each return over 20% of a seal's cost
    in the setup, where one seal gives a whole rank within 0.1 (a return of 61 with Seal of Fury at 153 is rank 2).
    0 without a return. A talent point taken between two COMBATANT_INFO records shows here before the next record:
    the 18 December Sunken Temple log returned rank-2 amounts from its 16th pull, 26 pulls before its record."""
    costs = [setup.spells[name].cost for name in ps.SEALS if name in setup.spells and setup.spells[name].cost > 0]
    best = 0
    for e in trace["mana_changes"]:
        if e["name"] != SANCTIFIED or e["amount"] <= 0:
            continue
        for cost in costs:
            r = e["amount"] / (SANCTIFIED_SHARE * cost)
            if abs(r - round(r)) <= 0.1 and 1 <= round(r) < len(SANCTIFIED_CHANCE):
                best = max(best, round(r))
                break
    return best


def at_sanctified_rank(trace, setup, encounter, rank):
    """The setup and encounter with Sanctified Judgement at `rank` where that is above the setup's own, the logged
    returns then rolled instead of copied (recorded_mana_events). Unchanged otherwise."""
    current = round(setup.judgement_return[1] / SANCTIFIED_SHARE) if setup.judgement_return[0] else 0
    if rank <= current:
        return setup, encounter
    setup = replace(setup, judgement_return=(SANCTIFIED_CHANCE[rank], SANCTIFIED_SHARE * rank))
    return setup, replace(encounter, mana_events=recorded_mana_events(trace, setup))


def recorded_mana_events(trace, setup, *, fixed=False):
    """Logged mana changes the replay must supply. The fixed diagnostic uses every net return."""
    # Lay on Hands drains the caster before restoring mana to the recipient.
    # On a self-heal, the log can put the grant before the cast success (SV pull 60).
    drains = {c["t"] for c in trace["casts"] if c["name"] == LAY_ON_HANDS}
    modeled_gains, own_judged = _modeled_gains(trace, setup, fixed)
    mana_events = [(e["t"], e["amount"]) for e in trace["mana_changes"]
                   if e["name"] not in modeled_gains and e["amount"] > 0
                   and not (e["name"] == WISDOM_JUDGED and any(a <= e["t"] <= b for a, b in own_judged))
                   and not (e["name"] == LAY_ON_HANDS and e["t"] in drains)]
    for when in sorted(drains):
        mana_events.append((when, -setup.char["MANA"]))
        mana_events.extend((when, e["amount"]) for e in trace["mana_changes"]
                           if e["name"] == LAY_ON_HANDS and e["t"] == when and e["amount"] > 0)
    return tuple(mana_events)


def at_exit(trace, last, epoch, cap):
    """Require a native balance from the final second of the last addon combat window."""
    if not last or last.get("clock") != "anchored" or not last.get("stop"):
        return None
    # Both clocks store milliseconds. Round after subtracting epoch-sized
    # floats so a reading exactly on the boundary stays in the window.
    end = round(last["stop"] - epoch, 3)
    # Shorter tails overlap ending_mana's own one-second freshness window.
    if end <= 0 or trace["length"] - end <= 1:
        return None
    result = dict(pull=last["id"], exit_seconds=end, tail=trace["length"] - end)
    window = {key: [e for e in trace[key] if e["t"] <= end]
              for key in ("mana_readings", "casts", "mana_changes")}
    mana, reason = forecast_accuracy.ending_mana(dict(window, length=end), cap)
    if reason:
        return dict(result, excluded=reason)
    at = window["mana_readings"][-1]["t"]
    if at < max(0, round(last["start"] - epoch, 3)):
        return dict(result, excluded="before final combat window")
    return dict(result, at=at, mana=mana)


def compare_exit(sample, setup, encounter, fixed_setup, fixed_encounter, start, casts, runs, seed):
    """Preserve the full replay. End these two diagnostic runs at the actual reading."""
    if not sample or sample.get("excluded"):
        return sample
    end = sample["at"]
    shorter = replace(encounter, max_seconds=end, replay_to_end=True)
    results = ps.simulate(setup, shorter, start, casts=casts, runs=runs, seed=seed)
    fixed = ps.Pull(fixed_setup, replace(fixed_encounter, max_seconds=end, replay_to_end=True),
                    start, casts=casts, seed=seed).run()
    return dict(sample, predicted=mean(r.mana_end for r in results), fixed=fixed.mana_end)


def exit_lines(pulls):
    tails = [(p, p["combat_exit"]) for p in pulls if p.get("combat_exit")]
    if not tails:
        return []
    lines = ["", "### Mana before post-combat recovery", "",
             "These native traces continued more than one second after the final anchored addon combat window. "
             "Exit predictions stop at the last usable mana reading in that window's final second. "
             "Fixed returns use logged Shield Specialization and Wisdom. Full traces stay in the totals.", "",
             "| Log pull | Addon pull | Tail (s) | Exit mana | Predicted | Fixed returns | Full log "
             "mana | Full prediction |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for p, sample in tails:
        full = p["rows"]["Mana at the end"]
        logged = full["log"] if full["log"] is not None else "unavailable"
        if sample.get("excluded"):
            cells = f"{sample['excluded']} | — | —"
        else:
            cells = f"{sample['mana']:.0f} | {sample['predicted']:.0f} | {sample['fixed']:.0f}"
        lines.append(f"| {p['index']} | {sample['pull']} | {sample['tail']:.1f} | {cells} | "
                     f"{logged} | {full['mean']:.0f} |")
    return lines
