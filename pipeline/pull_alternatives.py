"""The performance report's simulated sections, played with the pull simulator (model/pull_sim.py).

"Encounter trials" is pull_sim_report's priority-order search on each encounter group's recorded pulls.
"Dungeon alternatives" plays the whole run in order with the groups' picks, carrying mana from pull to pull.
"""
import math
from dataclasses import replace

import _paths  # noqa: F401  (model/ on the import path)
import pull_sim as ps
import pull_sim_report as psr
import rotation_theory as theory
from pull_chain import recovery_gap

RUNS = 30
RESERVE = 0.40  # share of maximum mana a pull starts with at least; the simulated player drinks up to it
DRINK = 0.05    # share of maximum mana a second of drinking gives
RECORDED, PICKS, MATCHED = "Your recorded casts", "Group picks", "Mana-matched picks"


def ordered(prepared):
    """[(row, gap)] by start time. gap is the seconds between the previous pull's end and this pull's start, or
    None where mana can't be carried: the first pull, a skipped or missing pull before it, a recorded death, a
    log or zone change, or a mana payment between the pulls."""
    out, previous = [], None
    for row in sorted(prepared, key=lambda r: r["saved"]["start"]):
        if "skipped" in row:
            previous = None
            continue
        gap = None
        if previous is not None:
            since = row["start"].since_spend
            gap = recovery_gap(previous["saved"], row["saved"],
                               died=(previous["native"].get("health") or {}).get("died", False),
                               last_spend=None if since is None else -since)
        out.append((row, gap))
        previous = row
    return out


def recover(mana, idle, gap, setup):
    """(mana at the next pull's start, seconds of extra drinking, seconds since the last mana spend) after `gap`
    seconds out of combat, entered with `mana` and `idle` seconds since the last spend."""
    cap = setup.char["MANA"]
    base, spirit = ps.regen(setup)
    mana = min(cap, mana + base * gap + spirit * max(0.0, gap - max(0.0, ps.FIVE_SECONDS - idle)))
    missing = max(0.0, RESERVE * cap - mana)
    extra = missing / (cap * DRINK)
    return mana + missing, extra, idle + gap + extra


def play(sequence, policies, runs=RUNS, seed=0):
    """Per run: threat, damage taken, extra drinking, whether any pull killed you and the mana after the last
    pull, for the run's pulls in order. policies maps a row's (log, index) to a Priority; a pull without one is
    played with its recorded casts. With carry False every pull opens at its recorded mana."""
    carry = policies is not None
    out = []
    for k in range(runs):
        threat = taken = wait = mana = idle = 0.0
        died = dead = False
        for row, gap in sequence:
            setup, start = row["setup"], row["start"]
            policy = (policies or {}).get((row["saved"]["log"], row["saved"]["index"]))
            if carry and gap is not None and not dead:
                opening, extra, since = recover(mana, idle, gap, setup)
                wait += extra
                start = replace(start, mana=opening, since_spend=since)
            casts = psr.fixed_casts(row) if policy else row["casts"]
            r = ps.Pull(setup, row["encounter"], start, policy, casts, seed + k).run()
            paid = [t for t, name in r.casts if setup.spells[name].cost > 0]
            before = math.inf if start.since_spend is None else start.since_spend
            idle = r.seconds - max(paid) if paid else before + r.seconds
            mana, dead = r.mana_end, r.died_at is not None
            died = died or dead
            threat += r.threat
            taken += r.taken["melee"] + r.taken["other"]
        out.append(dict(threat=threat, taken=taken, wait=wait, died=died, mana=mana))
    return out


def _paired(values):
    stats = ps._stats(values)
    return f"{stats['mean']:+.1f} ± {1.96 * stats['se']:.1f}"


def alternatives(sequence, profiles, runs=RUNS, seed=0):
    """The run's plans: [(name, per-run results)], with the combat seconds and the recorded seconds between
    pulls of a carried stretch."""
    rows_by_pair = {(row["saved"]["log"], row["saved"]["index"]): row for row, _ in sequence}
    policies = {}
    for p in profiles.values():
        for plan, pick in ((PICKS, p["best"]), (MATCHED, p["mana_matched"])):
            for pair in p["pairs"]:
                if pair in rows_by_pair:
                    spells = rows_by_pair[pair]["setup"].spells
                    policies.setdefault(plan, {})[pair] = psr.policy_for(pick["order"], pick["reserve"], spells)
    results = [(RECORDED, play(sequence, None, runs, seed))]
    results += [(plan, play(sequence, policies.get(plan, {}), runs, seed)) for plan in (PICKS, MATCHED)]
    combat = sum(row["trace"]["length"] for row, _ in sequence)
    gaps = sum(gap for _, gap in sequence if gap is not None)
    return results, combat, gaps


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
    results, combat, gaps = alternatives(sequence, profiles, runs, seed)
    chains = sum(gap is None for _, gap in sequence)
    lines += ["## Dungeon alternatives", "",
              f"{len(sequence)} pulls in {chains} continuous stretch{'es' if chains != 1 else ''}, each plan played "
              f"{runs} times with the same enemy rolls. Your recorded casts open every pull at its recorded mana. "
              "The other two plans play each pull with its group's pick from the tables above and carry mana: a "
              "pull opens with what the one before left, plus MP5 over the recorded gap and Spirit from five "
              "seconds after the last spend. A stretch ends, and the next pull opens at its recorded mana, at a "
              "recorded death, a mana payment between pulls, a log or zone change or a pull without a mana "
              f"reading. Below {RESERVE:.0%} mana the simulated player drinks up to it at {DRINK:.0%} of maximum "
              "mana per second, and that time counts against elapsed threat per second. Seal, cooldowns and Holy "
              "Shield at each pull's start stay as recorded, and health resets each pull. A pull outside every "
              "group keeps your recorded casts in all plans. A simulated death starts the next pull at its "
              "recorded mana. The +/- is the 95% interval of the paired mean over runs; it covers the dice only.",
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
