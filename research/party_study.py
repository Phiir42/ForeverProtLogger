"""Find what causes the party forecast's false and missed deaths, and what attacking loose enemies would have changed.

    python -m research.party_study --root C:\\CharacterExport --workers 4 > inputs/local-comparisons/party/study.md

The party replay's rules were chosen on every other log session, from the first. The report keeps the rest apart.
Turns to the healer and the forecast's heals are exceptions, fitted on logs of both halves.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from math import log
from pathlib import Path
from random import Random

from pipeline import combatlog_lines, game_paths, sim_pool
from research import party_sim, party_validation, party_windows
from research.party_battle import HEALER_SWING, TEAMMATE_SWING, Policy, _Battle, simulate
from research.party_validation import DEATH_OUTCOME, HALVES, ROLES


ROLLS = 8  # Judgement. Sets of rolls for the enemies' targets, averaged per pull.
RESAMPLES = 2000
# What a trial takes from the log. The replay that takes both has every recorded death.
FOLLOWED = {"Neither": {}, "Enemy targets": dict(targets=True), "Heals": dict(heals=True)}
MIN_TANK, MIN_MATE = 20, 5  # Judgement. Swings one enemy kind needs in a session to compare its damage.


class _Control(_Battle):
    """Move attacks to another enemy already on the tank while a loose one is in reach.

    It moves fewer attacks than the plan. The change alone alters who dies in a close fight.
    """

    def aim(self, event, loose):
        near = [key for key in self.live_enemies() if event.reach is None or key in event.reach]
        held = [key for key in near if key not in loose and key != event.dst]
        if event.dst in loose or event.dst not in self.active or not held or not set(near).intersection(loose):
            return event.dst
        self.redirects += 1
        return held[0]


PLANS = {"All attacks at one enemy": (_Battle, True), "Melee swings only": (_Battle, False),
         "Control": (_Control, True)}


def loose(record):
    """The longest time in seconds one enemy stayed on your teammates, and whether one was on the healer."""
    ends = dict(zip(record.enemies, record.kills or [record.end] * len(record.enemies)))
    since, longest, healer = {}, 0.0, False
    for event in sorted(record.events, key=lambda e: e.t):
        if event.kind == "swing" and event.src in ends:
            if event.dst == record.me:
                longest = max(longest, event.t - since.pop(event.src, event.t))
            else:
                since.setdefault(event.src, event.t)
                healer |= event.dst == record.healer
    return max([longest, *(ends[key] - t for key, t in since.items())]), healer


def _turns(battle):
    """Recorded and expected targets of the swings the rule had to choose for, and the log loss of its chances."""
    def group(key, current):
        role = "you" if key == battle.tank else "healer" if key == battle.fight.healer else "teammate"
        return "stay" if key == current else "you" if role == "you" else role if current == battle.tank else "teammate"

    result = Counter()
    for current, real, parts in battle.choices:
        chance = Counter()
        for key, (low, high) in parts.items():
            chance[group(key, current)] += high - low
        source = "you" if current == battle.tank else "teammate"
        result[source, "swings"] += 1
        result[source, "loss"] -= log(chance[group(real, current)])
        for target, value in chance.items():
            result[source, target, "expected"] += value
        result[source, group(real, current), "logged"] += 1
    return result


def _sizes(record):
    """Attempts and damage of each enemy kind's swings at each role."""
    result = Counter()
    for event in record.events:
        if event.kind == "swing" and event.src in record.enemies and event.dst in record.party:
            role = "tank" if event.dst == record.me else "healer" if event.dst == record.healer else "other"
            kind = combatlog_lines.npc_id(event.src)
            result[kind, role, "swings"] += 1
            result[kind, role, "damage"] += event.amount
    return result


def _change(base, trial):
    """What a plan changed in one trial."""
    result = Counter(moved=trial["redirects"], pulls=trial["redirects"] > 0,
                     others=trial["group_damage"] - base["group_damage"])
    for i, (before, after) in enumerate(zip(base["members"], trial["members"], strict=True)):
        who = "teammate" if i else "tank"
        result[who + " saved"] += before["died"] and not after["died"]
        result[who + " lost"] += after["died"] and not before["died"]
    result["tank"] = trial["members"][0]["taken"] - base["members"][0]["taken"]
    if base["healer_spent"] is not None:
        result["mana"] = trial["healer_spent"] - base["healer_spent"]
    if base["status"] == "clear":
        result["unfinished"] = trial["status"] != "clear"
        if trial["status"] == "clear":
            result["seconds"] = trial["seconds"] - base["seconds"]
    return result


def _cause(died, trials, i):
    """Which choice, taken from the log, repairs the forecast for this player."""
    right = [name for name in ("Enemy targets", "Heals") if trials[name]["members"][i]["died"] == died]
    return "Either" if len(right) == 2 else right[0] if right else "Only both"


def measure(record, fight):
    """Average one pull's trials over the rolls. The result names no player or enemy."""
    members = record.observed()["members"]
    deaths, causes, plans = Counter(), Counter(), defaultdict(Counter)
    for seed in range(ROLLS):
        trials = {name: simulate(fight, Policy(seed=seed, **follow)) for name, follow in FOLLOWED.items()}
        policy = replace(party_sim.FOLLOW, seed=seed)
        battle = _Battle(fight, policy)
        base = trials["Both"] = battle.run()
        for i, member in enumerate(members):
            role = ROLES.get(member["label"], "other")
            for name, trial in trials.items():
                deaths[name, role, DEATH_OUTCOME[member["died"], trial["members"][i]["died"]]] += 1 / ROLLS
            if trials["Neither"]["members"][i]["died"] != member["died"]:
                causes["missed" if member["died"] else "false", role, _cause(member["died"], trials, i)] += 1 / ROLLS
        for name, (kind, casts) in PLANS.items():
            trial = kind(fight, replace(policy, rescue=True, casts=casts), battle).run()
            plans[name].update({key: value / ROLLS for key, value in _change(base, trial).items()})
    seconds, healer = loose(record)
    return dict(enemies=len(fight.enemies), loose=seconds, healer=healer, deaths=deaths, causes=causes, plans=plans,
                turns=_turns(battle), sizes=_sizes(record),
                base=dict(others=base["group_damage"], tank=base["members"][0]["taken"],
                          mana=base["healer_spent"] or 0, seconds=base["seconds"] or 0))


def rows(path, consts):
    me = consts["character"]["guid"]
    for pull, core, tail in party_windows.windows(path, consts):
        record = party_sim.record(pull, core, tail, me)
        fight = record.encounter()
        row = dict(start=pull["start"], zone=pull["zone"], seconds=pull["duration_s"], model=fight is not None)
        yield row if fight is None else dict(row, **measure(record, fight))


def spread(rows, value):
    """The total and its 95% interval over resampled log sessions."""
    runs = defaultdict(float)
    for row in rows:
        runs[row["session"]] += value(row)
    values = list(runs.values())
    rng = Random(0)
    totals = sorted(sum(rng.choices(values, k=len(values))) for _ in range(RESAMPLES)) if values else [0]
    return sum(values), totals[int(.025 * len(totals))], totals[int(.975 * len(totals))]


def _table(head, lines):
    return ["| " + " | ".join(head) + " |", "|---" + "|---:" * (len(head) - 1) + "|",
            *("| " + " | ".join(map(str, line)) + " |" for line in lines), ""]


def _death_tables(rows):
    deaths, causes = Counter(), Counter()
    for row in rows:
        deaths.update(row["deaths"])
        causes.update(row["causes"])
    outcomes = "matched", "false", "missed"
    roles = "tank", "healer", "other"
    logged = sum(deaths["Both", role, kind] for role in roles for kind in ("matched", "missed"))
    lines = []
    for name in (*FOLLOWED, "Both"):
        counts = [sum(deaths[name, role, kind] for role in roles) for kind in outcomes]
        by_role = [" / ".join(f"{deaths[name, role, kind]:.1f}" for kind in outcomes) for role in roles]
        lines.append((name, *(f"{n:.1f}" for n in counts), f"{counts[0] + counts[1]:.1f}", *by_role))
    yield f"The log shows {logged:.0f} deaths. Each line averages {ROLLS} sets of rolls."
    yield ""
    yield from _table(("Taken from the log", "Matched", "False", "Missed", "Modeled deaths", "You", "Healer", "Others"),
                      lines)
    kinds = "Enemy targets", "Heals", "Either", "Only both"
    yield from _table(("Repaired by taking from the log", *kinds),
                      [(f"{kind}, {role}", *(f"{causes[kind, role, cause]:.1f}" for cause in kinds))
                       for kind in ("false", "missed") for role in roles])


def _rule_tables(rows):
    turns, sizes = Counter(), Counter()
    for row in rows:
        turns.update(row["turns"])
        for (kind, role, name), value in row["sizes"].items():
            sizes[row["session"], kind, role, name] += value
    lines = []
    for source, targets in (("you", ("healer", "teammate")), ("teammate", ("you", "teammate"))):
        n = turns[source, "swings"]
        for target in targets:
            lines.append((f"From {source} to {'another ' * (source == target)}{target}", n,
                          turns[source, target, "logged"], f"{turns[source, target, 'expected']:.0f}"))
    yield from _table(("Next swing of an enemy", "Swings", "Turns in the log", "Turns expected"), lines)
    for source, targets in (("you", ("stay", "healer", "teammate")), ("teammate", ("stay", "you", "teammate"))):
        n = turns[source, "swings"]
        counts = [turns[source, target, "logged"] for target in targets]
        constant = -sum(c * log(c / n) for c in counts if c)
        yield (f"Log loss for enemies on {source}: {turns[source, 'loss']:,.0f} with the rule, {constant:,.0f} with "
               "these swings' own average shares.")
    yield ""
    kinds = {(session, kind) for session, kind, _, _ in sizes}
    for role, assumed in (("healer", HEALER_SWING), ("other", TEAMMATE_SWING)):
        expected = damage = swings = used = 0.0
        for key in kinds:
            tank, mate = sizes[(*key, "tank", "swings")], sizes[(*key, role, "swings")]
            if tank >= MIN_TANK and mate >= MIN_MATE:
                expected += mate * sizes[(*key, "tank", "damage")] / tank
                damage += sizes[(*key, role, "damage")]
                swings, used = swings + mate, used + 1
        if expected:
            yield (f"Damage per swing at the {role} role was {damage / expected:.2f} times that of the same enemies' "
                   f"swings at you ({swings:.0f} swings, {used:.0f} enemy kinds by session). The rule uses {assumed}.")
    yield ""


# Pulls by size, by the longest time one enemy stayed on your teammates and by whom it attacked.
STRATA = {
    "1 to 3 enemies": lambda row: row["enemies"] <= 3,
    "4 to 7 enemies": lambda row: 4 <= row["enemies"] <= 7,
    "8 or more enemies": lambda row: row["enemies"] >= 8,
    "Never loose": lambda row: not row["loose"],
    "Loose under 5 s": lambda row: 0 < row["loose"] < 5,
    "Loose 5 to 15 s": lambda row: 5 <= row["loose"] < 15,
    "Loose 15 s or more": lambda row: row["loose"] >= 15,
    "On the healer": lambda row: row["healer"],
    "On others only": lambda row: row["loose"] and not row["healer"],
}


def _plan_line(name, rows, plan):
    def change(key):
        total, low, high = spread(rows, lambda row: row["plans"][plan][key])
        base = sum(row["base"][key] for row in rows)
        share = f" ({100 * total / base:+.1f}%)" if base else ""
        return f"{total:+,.0f}{share}, {low:+,.0f} to {high:+,.0f}"

    counts = Counter()
    for row in rows:
        counts.update(row["plans"][plan])
    saved = [f"{counts[who + ' saved']:.1f} / {counts[who + ' lost']:.1f}" for who in ("teammate", "tank")]
    return (name, len(rows), f"{counts['pulls']:.0f}", f"{counts['moved']:.0f}", *saved,
            change("others"), change("tank"), change("mana"), change("seconds"), f"{counts['unfinished']:.1f}")


def _less_control(row, first):
    """The pull with the first plan's change less the control's. Any change alters a close fight."""
    plan, control = row["plans"][first], row["plans"]["Control"]
    return dict(row, plans={first: Counter({key: plan[key] - control[key] for key in plan.keys() | control.keys()})})


def _plan_tables(rows):
    head = ("Pulls", "Changed", "Attacks moved", "Teammates saved / lost", "You saved / lost", "Damage to others (HP)",
            "Damage to you (HP)", "Healer mana", "Seconds", "Not cleared")
    first = next(iter(PLANS))
    yield from _table(("Plan", *head), [
        *(_plan_line(name, rows, name) for name in PLANS),
        _plan_line("All attacks minus control", [_less_control(row, first) for row in rows], first)])
    groups = ((name, [row for row in rows if belongs(row)]) for name, belongs in STRATA.items())
    yield from _table((first, *head), [_plan_line(name, chosen, first) for name, chosen in groups if chosen])


def report(name, rows):
    sessions = len({row["session"] for row in rows})
    lines = [f"## {name.capitalize()} half", "", f"{len(rows)} pulls in {sessions} log sessions.", ""]
    if rows:
        for title, part in (("Deaths in the forecast", _death_tables), ("Enemy targets and swing sizes", _rule_tables),
                            ("Attacking loose enemies", _plan_tables)):
            lines += [f"### {title}", "", *part(rows)]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=game_paths.CONFIG.parent,
                        help="checkout with the local game paths")
    parser.add_argument("--workers", type=int, default=sim_pool.workers(), help="log readers to run in parallel")
    parser.add_argument("--half", choices=HALVES, help="read the logs of one half only")
    args = parser.parse_args(argv)
    consts = party_validation.settings(args.root)
    logs, issues = party_validation.inventory(consts["paths"])
    half = party_validation.halves(logs)
    chosen = [entry for entry in logs if args.half in (None, half[entry[0]])]
    groups, _ = party_validation.native(chosen, issues, consts, args.workers, rows)
    found = [dict(row, session=session) for (session, _), group in groups.items() for row in group if row["model"]]
    problems = Counter(issue["reason"] for issue in issues)
    print("# Party replay study\n")
    print(f"Read {len(chosen)} log files. Problems: {', '.join(f'{k} ({n})' for k, n in problems.items()) or 'none'}. "
          "An interval is the 95% range over resampled log sessions.\n")
    for name in HALVES if args.half is None else [args.half]:
        print(report(name, [row for row in found if half[row["session"]] == name]))


if __name__ == "__main__":
    main()
