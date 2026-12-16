"""The performance report's simulated sections, played with the pull simulator (model/pull_sim.py).

"Encounter trials" is pull_sim_report's priority-order search on each encounter group's recorded pulls.
"Dungeon alternatives" plays the whole run in order with the groups' picks, carrying mana from pull to pull.
"""
from dataclasses import replace
from math import isfinite

import _paths  # noqa: F401  (model/ on the import path)
import pull_sim as ps
import pull_replay as psr
import rotation_character as theory
from pull_chain import recovery_gap

RUNS = 30
# Scenario assumptions for extra recovery time. These are not measured drink rates or live advice.
RESERVE = 0.40  # share of maximum mana a pull starts with at least; the simulated player drinks up to it
DRINK = 0.05    # share of maximum mana a second of drinking gives
RECORDED, PICKS, MATCHED = "Your recorded casts", "Group picks", "Mana-matched picks"


def ordered(prepared):
    """[(row, carried)] by start time. carried is False where the pull opens at its recorded mana whatever came
    before: the first pull, a skipped or missing pull before it, a recorded death, or a log or zone change."""
    out, previous = [], None
    for row in sorted(prepared, key=lambda r: r["saved"]["start"]):
        if "skipped" in row:
            previous = None
            continue
        carried = previous is not None and recovery_gap(
            previous["saved"], row["saved"],
            died=(previous["native"].get("health") or {}).get("died", False)) is not None
        out.append((row, carried))
        previous = row
    return out


def historical_pulls(data, db, consts, sessions):
    """Prepare the recorded build and starting health for Auto and Wisdom comparisons."""
    import enemy_observations as enemy_profiles
    ch = theory.Character(data, db, consts, which="recorded")
    sample = enemy_profiles.replay_sample(sessions, data)
    _, prepared = psr.prepared_pulls(ch, data, db, consts, None, regen_by_pull=True, historical_build=True,
                                     dual_wield=enemy_profiles.dual_wielders(sample))
    return [(row, carried, *psr.replay_health(row)[:2]) for row, carried in ordered(prepared)]


def chain_trials(pulls, runs, seed, make_policy=None, recorded_ends=None, *, reserve=RESERVE, rate=DRINK, wisdom=False):
    """Carry the mana difference from the matching recorded trial. Each pull has its own random stream."""
    if runs < 1 or not 0 <= reserve <= 1 or not isfinite(rate) or rate <= 0:
        raise ValueError("Use positive trials, a reserve fraction from 0 to 1 and a positive finite drink rate")
    if recorded_ends is not None and (len(recorded_ends) != runs or any(len(v) != len(pulls) for v in recorded_ends)):
        raise ValueError("Expected one baseline ending mana per trial and pull")
    out = []
    for k in range(runs):
        total = dict(threat=0.0, taken=0.0, wait=0.0, deaths=0, lowest=1.0, seconds=0.0)
        if wisdom:
            total["wisdom"] = 0.0
        ends, seconds, dead = [], [], False
        for i, (row, carried, setup, start) in enumerate(pulls):
            if recorded_ends is not None and carried and not dead:
                cap = setup.char["MANA"]
                # Subtract first so identical play leaves the recorded opening exactly unchanged.
                delta = ends[-1] - recorded_ends[k][i - 1]
                opening = min(cap, max(0.0, start.mana + delta))
                missing = max(0.0, min(start.mana, reserve * cap) - opening)
                total["wait"] += missing / (cap * rate)
                start = replace(start, mana=opening + missing)
            policy = make_policy(row, setup) if make_policy else None
            casts = psr.fixed_casts(row) if policy else row["casts"]
            r = ps.Pull(setup, row["encounter"], start, policy, casts, seed + k * len(pulls) + i).run()
            dead = r.died_at is not None
            total["deaths"] += dead
            total["threat"] += r.threat
            total["taken"] += r.taken["melee"] + r.taken["other"]
            total["seconds"] += r.seconds
            if r.lowest_share is not None:
                total["lowest"] = min(total["lowest"], r.lowest_share)
            if wisdom:
                total["wisdom"] += r.mana_gained["wisdom_seal"] + r.mana_gained["wisdom_judged"]
            ends.append(r.mana_end)
            seconds.append(r.seconds)
        total["mana_end"] = ends[-1] if ends else None
        total["ends"] = ends
        total["pull_seconds"] = seconds
        out.append(total)
    return out


def play(sequence, policies=None, recorded_ends=None, runs=RUNS, seed=0):
    """Group priority comparison. A missing policy keeps the recorded casts on that pull."""
    pulls = [(row, carried, row["setup"], row["start"]) for row, carried in sequence]

    def policy(row, setup):
        return policies.get((row["saved"]["log"], row["saved"]["index"]))

    rows = chain_trials(pulls, runs, seed, policy if policies else None, recorded_ends)
    return [dict(threat=r["threat"], taken=r["taken"], wait=r["wait"], died=bool(r["deaths"]),
                 mana=r["mana_end"], ends=r["ends"]) for r in rows]


def _paired(values):
    stats = ps._stats(values)
    return f"{stats['mean']:+.1f} ± {1.96 * stats['se']:.1f}"


def alternatives(sequence, profiles, runs=RUNS, seed=0):
    """([(plan, per-run results)], combat seconds) for the run's plans."""
    spells = {(row["saved"]["log"], row["saved"]["index"]): row["setup"].spells for row, _ in sequence}
    policies = {PICKS: {}, MATCHED: {}}
    for p in profiles.values():
        for pair, floor in p["floors"].items():
            if pair in spells:
                best, matched = p["best"], p["mana_matched"]
                policies[PICKS][pair] = psr.policy_for(best["order"], best["reserve"], spells[pair])
                policies[MATCHED][pair] = psr.policy_for(matched["order"], matched["reserve"], spells[pair], floor)
    recorded = play(sequence, runs=runs, seed=seed)
    ends = [r["ends"] for r in recorded]
    results = [(RECORDED, recorded)]
    results += [(plan, play(sequence, policies[plan], recorded_ends=ends, runs=runs, seed=seed))
                for plan in (PICKS, MATCHED)]
    return results, sum(row["trace"]["length"] for row, _ in sequence)


def describe(data, db, consts, paths=None, runs=RUNS, seed=0):
    """The two sections as report text."""
    ch = theory.Character(data, db, consts, which="recorded")
    matched, prepared = psr.prepared_pulls(ch, data, db, consts, paths)
    _, profiles = psr.group_advice(matched, prepared, runs, seed)
    lines = ["", "## Encounter trials", "",
             f"Each recorded pull is played {runs} times per priority order in the pull simulator, with the "
             "enemies, their swings, your movement and your starting mana as recorded; only your casts change. "
             "Judgement and Swift Judgement are cast between global cooldowns whenever they are ready. The pick "
             "takes no more damage than your recorded casts do in the same simulation; among such orders, those "
             "within 0.5% of the most modeled threat tie and the tie goes to the least damage taken. A simulated "
             "order casts in the instant an ability is ready and spends mana down to nothing, so read its gain "
             "over your casts as an upper limit. The mana-matched line is the same search where every cast must "
             "leave the mana your recorded casts ended that pull with. Gear and talent changes are not compared "
             "here: the item scores and `talent_path.py --nearby` do that.", ""]
    for name, p in profiles.items():
        lines += psr.profile_lines(name, p, heading="###")
    sequence = ordered(prepared)
    if not sequence or not profiles:
        return "\n".join(lines) + "\n"
    results, combat = alternatives(sequence, profiles, runs, seed)
    gaps = 0.0
    for (before, _), (after, carried) in zip(sequence, sequence[1:]):
        if carried:
            gaps += recovery_gap(before["saved"], after["saved"])
    chains = sum(not carried for _, carried in sequence)
    lines += ["## Dungeon alternatives", "",
              f"{len(sequence)} pulls in {chains} continuous stretch{'es' if chains != 1 else ''}, each plan played "
              f"{runs} times with the same enemy rolls. Your recorded casts open every pull at its recorded mana. "
              "The other two plans play each pull with its group's pick from the tables above; the mana-matched "
              "picks also leave, on every cast, the mana your casts ended that pull with. Both carry mana within "
              "a stretch: a pull opens at its recorded mana plus what the plan left after the pull before, less "
              "what your casts left on the same rolls in that trial. Each pull uses a separate seed. The recorded "
              "mana change between pulls stays fixed. A stretch ends, and the next pull opens at its "
              "recorded mana, at a recorded or "
              "simulated death, a log or zone change or a pull without a mana reading. A plan that would open a "
              f"pull below both its recorded mana and {RESERVE:.0%} drinks up to the lower of the two at "
              f"{DRINK:.0%} of maximum mana per second, and that time counts against elapsed threat per second. "
              "Seal, cooldowns and Holy Shield at each pull's start stay as recorded, and health resets each "
              "pull. A pull outside every group keeps your recorded casts in all plans. The +/- is the 95% "
              "interval of the paired mean over runs; it covers the dice only.",
              "", "| Plan | Combat threat per second | Elapsed threat per second | vs recorded | "
              "Damage taken per second | Extra drinking (s) | Any death | Mana after the last pull |",
              "|---|---:|---:|---:|---:|---:|---:|---:|"]
    base = results[0][1]

    def rate(r):
        return r["threat"] / (combat + gaps + r["wait"])

    for index, (name, runs_) in enumerate(results):
        n = len(runs_)
        change = _paired([rate(r) - rate(b) for r, b in zip(runs_, base)]) if index else "-"
        lines.append(f"| {name} | {sum(r['threat'] for r in runs_) / n / combat:.1f} "
                     f"| {sum(rate(r) for r in runs_) / n:.1f} | {change} "
                     f"| {sum(r['taken'] for r in runs_) / n / combat:.1f} | {sum(r['wait'] for r in runs_) / n:.1f} "
                     f"| {sum(r['died'] for r in runs_) / n:.0%} | {sum(r['mana'] for r in runs_) / n:.0f} |")
    return "\n".join(lines) + "\n"
