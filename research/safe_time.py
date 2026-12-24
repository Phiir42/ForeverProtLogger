"""Would the fastest of the safe choices be another one than the advice picks?

    python -m research.safe_time --work FOLDER --out OUT.json [--trials 8] [--harder 1 2] [--only TEXT ...] [--merge]
    python -m research.safe_time --report OUT.json [OUT.json ...]

Decision: whether the live objective (least survival cost, then threat, then damage) should become the vision's goal, the
least expected time of a run among the choices that are safe enough. Each arm plays the recorded near-level visits on the same
dice, with mana, cooldowns and Forbearance carried from pull to pull and enemies that die from damage. It is played as it
was and again with every enemy hitting harder, because an ordinary simulated death is too rare to compare two choices.

What the time of a run counts:
  fight    seconds of fighting. "fixed" keeps the group's damage on each enemy at its recorded second. "moves on" lets the
           group's rate go to the next enemy at once, which is the most that extra damage from you can save.
  healer   HEALER_S seconds of pause for each whole pool of healer mana, and OWN_S for each of yours (best-play question 2,
           49 logs: 10 to 14 and 4 to 8). An association in the logs, not a proven cause.

--merge asks what spare safety could buy: two pulls that followed each other are also played as one (merged()).
The files are only read. The output holds no names of players.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
import json
import math
import multiprocessing
from pathlib import Path
import statistics
import time

from model.stat_changes import stat_steps
from pipeline import aura_comparison as auras
from pipeline import carried_runs, enemy_lifetimes, gear_trials, item_events, live_encounters, run_orders, run_trials
from pipeline import score_tables, sim_pool
from research import cooldown_planner, cooldown_spends as cs, cooldown_visits as cv
from research import flip_assumptions

ps = cs.ps
HEALER_S, OWN_S = 12., 5.
RUN_PULLS = 45                  # pulls of a typical run (35 group visits to 18 December 2026)
HOLDOUT = "2026-12-22T12:00"    # recordings from here on belong to the frozen threat experiment
FIELDS = ("cost", "threat", "dealt", "seconds", "healer", "spend", "died", "low20", "low35", "lowest", "taken", "open")
IX = {n: i for i, n in enumerate(FIELDS)}
# About one item's worth of each stat, the steps of overnight/gear on 24 December 2026.
STATS = {"Stamina": 20, "Armor": 400, "Block value": 20, "Defense": 20, "Agility": 30, "Strength": 30, "Attack power": 60,
         "Spell power": 30, "Intellect": 30, "MP5": 15, "Crit (1%)": 4, "Expertise (1%)": 3}
# Trades of a survival stat for a damage stat of about the same place on an item.
TRADES = {"20 Stamina for 20 Strength": {"Stamina": -20, "Strength": 20},
          "20 Stamina for 30 spell power": {"Stamina": -20, "Spell power": 30},
          "20 Defense for 30 spell power": {"Defense": -20, "Spell power": 30},
          "60 Stamina for 90 spell power": {"Stamina": -60, "Spell power": 90}}


@dataclass(frozen=True)
class Arm:
    """One choice: the aura, the order of one pull size and item points on the sheet."""
    name: str
    aura: str = auras.DEVOTION
    order: tuple | None = None          # (band, (order, reserve))
    points: tuple = ()
    unknown: str | None = None          # a spell taken out of the spellbook


def arms(orders, spells, blessings):
    """The installed way first, then every choice."""
    out = [Arm("installed"), Arm("aura: Retribution", auras.RETRIBUTION)]
    seen = set()
    for band, key in run_orders.candidates(orders, spells):
        if key != orders[band]["threat"]:
            seen.add((band, key))
            out.append(Arm(f"order, {band}: {told(orders[band]['threat'], key)}", order=(band, key)))
    for band, plans in orders.items():
        order, reserve = plans["threat"]
        bare = tuple(n for n in order if n != ps.SHIELD)
        if bare != tuple(order) and (band, (bare, reserve)) not in seen:
            out.append(Arm(f"order, {band}: {told((order, reserve), (bare, reserve))}", order=(band, (bare, reserve))))
    if ps.HAMMER in spells:             # switch_trials.priority puts it last in every order that leaves it out
        out.append(Arm("never Hammer of Wrath", unknown=ps.HAMMER))
    out += [Arm(f"blessing: {name}", points=tuple(p.items())) for name, p in blessings.items()]
    out += [Arm(f"+{v} {n}", points=((n, float(v)),)) for n, v in STATS.items()]
    out += [Arm(f"trade: {name}", points=tuple((n, float(v)) for n, v in p.items())) for name, p in TRADES.items()]
    return out


def told(old, new):
    (order, reserve), (other, keeps) = old, new
    parts = [f"without {n}" for n in order if n not in other]
    parts += [f"with {n} {'last' if other[-1] == n else 'before ' + other[other.index(n) + 1]}" for n in other if n not in order]
    if not parts and order != other:
        parts.append("other sequence: " + " > ".join(other))
    if reserve != keeps:
        parts.append("mana kept for Holy Shield" if keeps else "no mana kept for Holy Shield")
    return ", ".join(parts) or "same"


# Visits


def usable(visit, level):
    return bool(visit.pulls) and cv.grouped(visit) and cv.near(visit, level) and visit.pulls[-1].stamp < HOLDOUT


def prepared(visit, spends):
    """The visit with enemies that die from damage, without the potions and long item uses of the log. The armor of the log
    at each swing is dropped (it would hide a change of the sheet's armor), and so are recorded changes of maximum
    health."""
    visit = cv.with_fights(cs.without_drinks(cs.with_cooldowns(visit, spends), spends))
    pulls = []
    for p, seen in zip(visit.pulls, visit.logged, strict=True):
        enc = replace(p.encounter, mobs=tuple(replace(m, defender_armor=()) for m in p.encounter.mobs))
        pull = replace(p, encounter=enc, setup=replace(p.setup, hp_changes=(), hp_base=None))
        pull.fight = seen["fight"] is not None
        pulls.append(pull)
    return replace(visit, pulls=pulls)


def dressed(pull, arm, armor, factor):
    """(sheet, encounter, share of the maximum mana kept) of the pull under this arm. Opening health and mana keep their
    share of the maximum."""
    ret = arm.aura == auras.RETRIBUTION
    # The recorded sheet holds a worn Devotion Aura's armor in 38 of 1,344 pulls (18 December 2026). They keep it.
    (_, (sheet, enc, start)), = auras.arm([(1., (pull.setup, pull.encounter, pull.start))], 0, 0 if ret else armor, ret)
    if arm.points:
        steps = _steps(sheet)
        sheet = gear_trials.changed(sheet, item_events.sheet_delta(steps, dict(arm.points)), 1)
    if arm.unknown:
        sheet = replace(sheet, spells={n: s for n, s in sheet.spells.items() if n != arm.unknown})
    if factor != 1:
        enc = flip_assumptions.enemy_damage(enc, factor)
    if start.health is not None:
        start = replace(start, health=min(1., start.health / pull.setup.char["HP"]) * sheet.char["HP"])
    return replace(pull, setup=sheet, encounter=enc, start=replace(
        start, mana=start.mana * sheet.char["MANA"] / pull.setup.char["MANA"]))


def _steps(sheet):
    return stat_steps(sheet.char, {}, sheet.talents, sheet.values)


def measured(result, pull, start):
    hp = pull.setup.char["HP"]
    low = 0. if result.died_at is not None else live_encounters.lowest_share(result, hp)
    return (run_trials.pull_cost(result, pull), result.threat, sum(result.damage_by_source.values()),
            enemy_lifetimes.death_duration(result, pull.encounter), result.healing.get("healer_mana", 0.),
            (start.mana - result.mana_end) / pull.setup.char["MANA"], result.died_at is not None, low < .2, low < .35, low,
            (result.taken["melee"] + result.taken["other"]) / hp, start.mana / pull.setup.char["MANA"])


def play(visit, orders, arm, armor, factor, trials, seed=0):
    """[trial][pull] = FIELDS, the mana, cooldowns and Forbearance carried."""
    if arm.order:
        orders = run_orders.with_order(orders, arm.order[0], *arm.order[1])
    pulls = [dressed(p, arm, armor, factor) for p in visit.pulls]
    out = []
    for k in range(trials):
        carry, rows = None, []
        for i, pull in enumerate(pulls):
            start = pull.start if carry is None else carried_runs.opening(pull, pull.start, carry, visit.outside)
            sim = ps.Pull(pull.setup, pull.encounter, start, run_trials.policy(pull, pull.setup, orders), pull.casts,
                          cs.seed_of(visit, k, i, seed))
            result = sim.run()
            carry = carried_runs.after(pull, sim, result)
            rows.append(measured(result, pull, start))
        out.append(rows)
    return out


# Two pulls as one


def _later(pairs, by):
    return tuple((t + by, *rest) for t, *rest in pairs)


def _waiting(mob, begins, at):
    """An enemy of the second pull that comes `at` seconds into the first and that the group turns to when the first pull is
    over (`begins`). It swings at its usual pace all that time. Its other hits keep their rate."""
    party, life = mob.party, max(1., (mob.party.end if mob.party else mob.leave) - mob.arrive)
    other = math.fsum(h[1] for h in (*mob.magic_hits, *mob.other_hits)) / life
    return replace(mob, arrive=at + mob.arrive, focus_at=None, retarget=(), stuns=(), swing_times=None, swing_bases=(),
                   behind=(), swing_outcomes=(), magic_hits=(), other_hits=(), contacts=(), guid=None,
                   other_dps=mob.other_dps + other, heals=_later(mob.heals, begins),
                   party=replace(party, times=tuple(t + begins for t in party.times), end=party.end + begins),
                   rival=mob.rival and replace(mob.rival, times=tuple(t + begins for t in mob.rival.times),
                                               end=mob.rival.end + begins))


def merged(one, two, at=3.):
    """Both pulls at once: the second one's enemies arrive `at` seconds in. The group deals its recorded damage to the first
    enemies and then to the second, because its damage a second didn't rise with the number of enemies in the logs (1.27
    to 1.34 s for 1,000 damage in every size, December 2026). Whether enemies reach the healer is drawn from the number
    of enemies."""
    ends = max(m.party.end for m in one.encounter.mobs)
    mobs = (*one.encounter.mobs, *(_waiting(m, ends, at) for m in two.encounter.mobs))
    enc = replace(one.encounter, mobs=mobs, healer_attacked=None, max_seconds=enemy_lifetimes.limit_for(mobs))
    out = replace(one, encounter=enc)
    out.fight = True
    return out


def pairs(visit, most):
    """[(i, seconds between the pulls)] of neighbours without a boss that both hold enemies that die, not overlapping."""
    out, i = [], 0
    while i + 1 < len(visit.pulls):
        a, b = visit.pulls[i], visit.pulls[i + 1]
        gap = b.at - a.at - a.seconds
        good = all(p.fight and not p.boss and all(m.party for m in p.encounter.mobs) for p in (a, b))
        if good and 0 <= gap <= 60 and len(a.encounter.mobs) + len(b.encounter.mobs) <= most:
            out.append((i, gap))
            i += 1
        i += 1
    return out


def play_pairs(visit, orders, armor, factor, trials, most):
    """For each pair: its sizes, the gap, and FIELDS of the two pulls apart and of both as one. Each opens at its recorded
    mana, the pair at the first one's."""
    arm, out = Arm("installed"), []
    for i, gap in pairs(visit, most):
        a, b = visit.pulls[i], visit.pulls[i + 1]
        rows = []
        for pull in (a, b, merged(a, b)):
            pull = dressed(pull, arm, armor, factor)
            runs = []
            for k in range(trials):
                r = ps.Pull(pull.setup, pull.encounter, pull.start, run_trials.policy(pull, pull.setup, orders), pull.casts,
                            cs.seed_of(visit, k, i, 0)).run()
                runs.append(measured(r, pull, pull.start))
            rows.append([statistics.fmean(c) for c in zip(*runs)])
        out.append(dict(sizes=[len(a.encounter.mobs), len(b.encounter.mobs)], gap=gap, apart=rows[:2], one=rows[2]))
    return out


# Trials

_state = None


def _adopt(state):
    global _state
    _state = state


def _job(job):
    v, arm, factor = job
    visits, orders, armor, trials, seed, most = _state
    if arm is None:
        return job, play_pairs(visits[v], orders, armor, factor, trials, most)
    played = play(visits[v], orders, arm, armor, factor, trials, seed)
    half = max(1, trials // 2)
    mean = [[round(statistics.fmean(played[k][i][f] for k in ks), 5) for f in range(len(FIELDS))]
            for ks in (range(half), range(half, trials)) if ks for i in range(len(visits[v].pulls))]
    return job, mean


def study(args):
    began = time.time()

    def say(*text):
        print(f"[{time.time() - began:.0f} s]", *text, flush=True)
    work = args.work
    sv = args.sv or work / "save-copy" / "ForeverProtLogger.lua"
    found, template = cooldown_planner.read(str(work), str(sv), args.workers, args.log)
    level = template.base.char["LEVEL"]
    spends = cs.available(template.base.snap)
    orders = run_trials.installed(carried_runs.rotation_input(work))
    kept = [prepared(v, spends) for v in found if usable(v, level)]
    if args.first:
        kept = kept[-args.first:]
    kings = template.base.char.get("KINGS") or 1.
    kings = kings["value"] if isinstance(kings, dict) else kings
    from model import encounter_scores
    blessings = {n: encounter_scores._as_points(d, kings)
                 for n, (_, d) in score_tables.blessing_swaps(template.base.snap, template.data).items() if n != "Blessing of Kings"}
    spells = {n: None for v in kept for p in v.pulls for n in p.setup.spells}
    chosen = [a for i, a in enumerate(arms(orders, spells, blessings))
              if not i or not args.only or any(t.lower() in a.name.lower() for t in args.only)]
    armor = auras.devotion_armor(template.base) or 0
    say(f"{len(kept)} visits of {len(found)}, {sum(len(v.pulls) for v in kept)} pulls, {len(chosen)} arms, Devotion {armor}")
    jobs = [(v, None, f) for v in range(len(kept)) for f in args.harder] if args.merge else [
        (v, a, f) for v in range(len(kept)) for f in args.harder for a in chosen]
    jobs.sort(key=lambda j: -len(kept[j[0]].pulls))
    state = kept, orders, armor, args.trials, args.seed, args.most
    doc = dict(level=level, snapshot=template.base.snap.get("id"), trials=args.trials, seed=args.seed, fields=FIELDS,
               harder=args.harder, arms=[a.name for a in chosen], installed={k: v["threat"] for k, v in orders.items()},
               visits=[dict(zone=v.pulls[0].zone, date=v.pulls[0].stamp[:10], level=v.level, minutes=(v.end - v.start) / 60,
                            pulls=[pull_facts(p, seen) for p, seen in zip(v.pulls, v.logged, strict=True)]) for v in kept],
               played=[])
    _adopt(state)
    pool = ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn"), initializer=_adopt,
                               initargs=(state,)) if args.workers > 1 else None
    try:
        for n, ((v, arm, factor), rows) in enumerate((pool.map if pool else map)(_job, jobs)):
            doc["played"].append([v, arm and arm.name, factor, rows])
            if n % 50 == 0:
                say(n + 1, "of", len(jobs))
    finally:
        if pool:
            pool.shutdown()
    args.out.write_text(json.dumps(doc), encoding="utf-8")
    say("done")


def pull_facts(pull, seen):
    """What the report needs of a recorded pull."""
    mobs = pull.encounter.mobs
    return dict(n=len(mobs), boss=bool(pull.boss), fight=pull.fight, hp=math.fsum(m.hp or 0 for m in mobs), at=pull.at,
                logged=pull.seconds, low=seen["low"], died=seen["died"], healer=pull.encounter.healer is not None)


# Report


def kind(p):
    return "boss" if p["boss"] else "1" if p["n"] == 1 else "2-4" if p["n"] <= 4 else "5+"


def moves_on(p, base, row):
    """Seconds of the fight when the group's rate stays what it is in the installed way and never waits."""
    if not p["fight"] or not p["hp"]:
        return row[IX["seconds"]]
    seconds = base[IX["seconds"]]
    rate = max(0., p["hp"] - base[IX["dealt"]]) / seconds
    return p["hp"] / max(1e-9, rate + row[IX["dealt"]] / row[IX["seconds"]])


def _pooled(docs):
    """{(arm, factor): {(visit, pull): [FIELDS of each half of each file]}}"""
    out = defaultdict(lambda: defaultdict(list))
    for doc in docs:
        for v, arm, factor, rows in doc["played"]:
            n = len(doc["visits"][v]["pulls"])
            for j, row in enumerate(rows):
                out[arm, factor][v, j % n].append(row)
    return out


def _mean(rows):
    return [statistics.fmean(c) for c in zip(*rows)]


def _se(parts, whole):
    """The standard error over visits of a sum over pulls divided by the pulls: parts = [(sum, pulls)] by visit."""
    n = math.fsum(w for _, w in parts)
    k = len(parts)
    return math.sqrt(k / (k - 1) * math.fsum((x - whole * w) ** 2 for x, w in parts)) / n if k > 1 else math.nan


def versus(docs, pooled, arm, factor, value, only=None, halves=None):
    """Mean over pulls of value(pull, installed row, row) and its standard error over visits. halves: the halves to use."""
    base, mine = pooled["installed", factor], pooled[arm, factor]
    by = defaultdict(lambda: [0., 0])
    for (v, i), rows in mine.items():
        p = docs[0]["visits"][v]["pulls"][i]
        if only and kind(p) != only:
            continue
        pick = halves or range(len(rows))
        by[v][0] += value(p, _mean([base[v, i][h] for h in pick]), _mean([rows[h] for h in pick]))
        by[v][1] += 1
    n = sum(w for _, w in by.values())
    if not n:
        return 0., 0.
    mean = math.fsum(x for x, _ in by.values()) / n
    return mean, _se(list(by.values()), mean)


def _less(name):
    return lambda p, a, b: b[IX[name]] - a[IX[name]]


def run_seconds(p, a, b, healer=HEALER_S, own=OWN_S, moves=True):
    fight = moves_on(p, a, b) - moves_on(p, a, a) if moves else b[IX["seconds"]] - a[IX["seconds"]]
    return fight + healer * (b[IX["healer"]] - a[IX["healer"]]) + own * (b[IX["spend"]] - a[IX["spend"]])


def report(docs):
    pooled = _pooled(docs)
    first, hard = docs[0], [f for f in docs[0]["harder"] if f != 1]
    yield "# The fastest of the safe choices against the advice"
    yield ""
    yield (f"Level {first['level']}, {len(first['visits'])} visits, {sum(len(v['pulls']) for v in first['visits'])} pulls, "
           f"{sum(d['trials'] for d in docs)} trials. Changes against the installed way, ± two standard errors over visits. "
           f"A run is {RUN_PULLS} pulls.")
    yield ""
    counts = Counter(kind(p) for v in first["visits"] for p in v["pulls"])
    yield f"Pulls by size: {dict(counts)}. Installed: {first['installed']}"
    yield ""
    yield "| Hits | Cost a pull | Deaths per 100 | Under 20% | Under 35% | Lowest | Seconds | Healer mana | Own mana | Threat | His share |"
    yield "|---|---|---|---|---|---|---|---|---|---|---|"
    for f in first["harder"]:
        rows = [(first["visits"][v]["pulls"][i], _mean(r)) for (v, i), r in pooled["installed", f].items()]
        m = {n: statistics.fmean(r[IX[n]] for _, r in rows) for n in FIELDS}
        share = math.fsum(r[IX["dealt"]] for p, r in rows if p["fight"]) / math.fsum(p["hp"] for p, _ in rows if p["fight"])
        yield (f"| x{f:g} | {m['cost']:.4f} | {100 * m['died']:.2f} | {100 * m['low20']:.1f} | {100 * m['low35']:.1f} | "
               f"{100 * m['lowest']:.1f}% | {m['seconds']:.1f} | {m['healer']:.4f} | {m['spend']:.3f} | {m['threat']:.0f} | {share:.1%} |")
    yield ""
    heads = " | ".join(f"Deaths per 100 pulls, x{f:g}" for f in hard)
    yield f"| Choice | Survival cost | Threat | Fight s a run, fixed | moves on | With recovery | Under 35%, points | {heads} |"
    yield "|---|---|---|---|---|---|---|" + "---|" * len(hard)
    base_cost = statistics.fmean(_mean(r)[IX["cost"]] for r in pooled["installed", 1].values())
    base_threat = statistics.fmean(_mean(r)[IX["threat"]] for r in pooled["installed", 1].values())

    def cell(arm, factor, value, scale, digits=1):
        m, se = versus(docs, pooled, arm, factor, value)
        return f"{scale * m:+.{digits}f} ± {2 * scale * se:.{digits}f}"
    for arm in first["arms"][1:]:
        yield " | ".join([f"| {arm}", cell(arm, 1, _less("cost"), 100 / base_cost), cell(arm, 1, _less("threat"), 100 / base_threat),
                          cell(arm, 1, _less("seconds"), RUN_PULLS),
                          cell(arm, 1, lambda p, a, b: run_seconds(p, a, b, 0, 0), RUN_PULLS),
                          cell(arm, 1, run_seconds, RUN_PULLS), cell(arm, 1, _less("low35"), 100, 2),
                          *(cell(arm, f, _less("died"), 100, 2) for f in hard)]) + " |"
    yield from sizes(docs, pooled)
    yield from steadiness(docs, pooled, hard)
    yield from danger(docs, pooled)


def sizes(docs, pooled):
    """The installed way by the number of enemies, beside what the log shows for the same pulls."""
    first = docs[0]["visits"]
    yield ""
    yield "The installed way by number of enemies. Simulated values at each strength of the hits, and the log of the same pulls."
    yield ""
    yield "| Enemies | Pulls | Hits | Deaths per 100 | Under 35% | Lowest | Log: under 35% | Log: lowest | Log: died |"
    yield "|---|---|---|---|---|---|---|---|---|"
    for lo, hi in ((1, 1), (2, 4), (5, 7), (8, 10), (11, 16), (17, 999)):
        for f in docs[0]["harder"]:
            z = [(first[v]["pulls"][i], _mean(r)) for (v, i), r in pooled["installed", f].items()
                 if lo <= first[v]["pulls"][i]["n"] <= hi]
            if z:
                low = [p["low"] for p, _ in z if p["low"] is not None]
                m = {n: 100 * statistics.fmean(r[IX[n]] for _, r in z) for n in ("died", "low35", "lowest")}
                log = f"{sum(x < .35 for x in low)} of {len(low)} | {100 * statistics.fmean(low):.0f}" if low else "- | -"
                yield (f"| {lo}-{hi} | {len(z)} | x{f:g} | {m['died']:.2f} | {m['low35']:.1f} | {m['lowest']:.0f} | {log} | "
                       f"{sum(bool(p['died']) for p, _ in z)} |")


def _ranks(values):
    """Ranks, with equal values at their middle one."""
    ordered = sorted(values)
    return [(bisect_left(ordered, x) + bisect_right(ordered, x) - 1) / 2 for x in values]


def correlation(a, b, ranked=True):
    if ranked:
        a, b = _ranks(a), _ranks(b)
    return statistics.correlation(a, b) if len(a) > 2 and len(set(a)) > 1 and len(set(b)) > 1 else math.nan


def steadiness(docs, pooled, hard):
    """Which measure of safety ranks the choices alike on two halves of the dice, and which agrees with the deaths under
    harder hits on the other half."""
    names = docs[0]["arms"][1:]
    halves = sum(2 if d["trials"] > 1 else 1 for d in docs)
    sets = [h for h in range(halves) if h % 2 == 0], [h for h in range(halves) if h % 2]
    if not all(sets) or len(names) < 4:
        return
    measures = {**{f"{n}, x1": (n, 1) for n in ("cost", "lowest", "low35", "low20", "died", "healer", "taken")},
                **{f"{n}, x{f:g}": (n, f) for f in hard for n in ("cost", "low20", "died")}}
    seen = {m: [[(-1 if n == "lowest" else 1) * versus(docs, pooled, a, f, _less(n), halves=s)[0] for a in names]
                for s in sets] for m, (n, f) in measures.items()}
    yield ""
    yield "Rank agreement over the choices. The last columns set one half of the dice against deaths on the other half."
    yield ""
    yield "| Measure | With itself on other dice | " + " | ".join(f"With deaths at x{f:g}" for f in hard) + " |"
    yield "|---|---|" + "---|" * len(hard)
    for m, (a, b) in seen.items():
        cells = []
        for f in hard:
            deaths = seen[f"died, x{f:g}"]
            cells.append(statistics.fmean((correlation(a, deaths[1]), correlation(b, deaths[0]))))
        yield f"| {m} | {correlation(a, b):.2f} | " + " | ".join(f"{c:.2f}" for c in cells) + " |"


def auc(marked, others):
    """The chance that a marked pull has the higher value, equal ones counted half."""
    ordered = sorted(others)
    wins = math.fsum((bisect_left(ordered, x) + bisect_right(ordered, x)) / 2 for x in marked)
    return wins / (len(marked) * len(others)) if marked and others else math.nan


def danger(docs, pooled):
    """Which simulated measure of a pull was high in the pulls that went badly in the log."""
    first = docs[0]["visits"]
    rows = {k: _mean(r) for k, r in pooled["installed", 1].items()}
    logged = {(v, i): p for v, visit in enumerate(first) for i, p in enumerate(visit["pulls"]) if p["low"] is not None}
    yield ""
    yield (f"Danger in the log against the simulation of the same pull, {len(logged)} pulls with a logged lowest health. "
           "Each number is the chance that a bad pull ranks above another one (0.5 is no information).")
    yield ""
    bad = {"under 50%": .5, "under 35%": .35}
    counts = {t: sum(p["low"] < s for p in logged.values()) for t, s in bad.items()}
    yield "| Measure | " + " | ".join(f"Logged {t} ({n})" for t, n in counts.items()) + " | Rank agreement with lowest health |"
    yield "|---|" + "---|" * (len(bad) + 1)
    for f in docs[0]["harder"]:
        rows = {k: _mean(r) for k, r in pooled["installed", f].items()}
        for n in ("cost", "lowest", "low35", "died", "healer", "taken", "seconds"):
            sign = -1 if n == "lowest" else 1
            x = {k: sign * rows[k][IX[n]] for k in logged}
            cells = [auc([x[k] for k, p in logged.items() if p["low"] < s], [x[k] for k, p in logged.items() if p["low"] >= s])
                     for s in bad.values()]
            both = correlation([x[k] for k in logged], [-p["low"] for p in logged.values()])
            yield f"| {n}, x{f:g} | " + " | ".join(f"{c:.2f}" for c in cells) + f" | {both:.2f} |"


def merge_report(docs):
    """What two pulls as one cost and save."""
    yield "# Two pulls as one"
    for f in docs[0]["harder"]:
        rows = [r for d in docs for v, arm, factor, found in d["played"] if arm is None and factor == f for r in found]
        yield ""
        yield f"Hits x{f:g}, {len(rows)} pairs. Both apart against both at once."
        yield ""
        yield "| Enemies together | Pairs | Gap s | Seconds apart / one | Healer mana | Under 35% | Under 20% | Deaths per 100 | Lowest | Cost |"
        yield "|---|---|---|---|---|---|---|---|---|---|"
        for lo, hi in ((2, 4), (5, 7), (8, 10), (11, 16), (17, 99), (2, 99)):
            z = [r for r in rows if lo <= sum(r["sizes"]) <= hi]
            if not z:
                continue

            def mean(name, z=z):
                i = IX[name]
                join = min if name == "lowest" else sum
                return (statistics.fmean(join(x[i] for x in r["apart"]) for r in z), statistics.fmean(r["one"][i] for r in z))
            yield (f"| {lo}-{hi} | {len(z)} | {statistics.fmean(r['gap'] for r in z):.0f} | " + " | ".join(
                "{:.{d}f} / {:.{d}f}".format(*(s * x for x in mean(n)), d=d) for n, s, d in (
                    ("seconds", 1, 1), ("healer", 1, 3), ("low35", 100, 1), ("low20", 100, 1), ("died", 100, 2),
                    ("lowest", 100, 0), ("cost", 1, 3))) + " |")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", type=Path, help="export, history, save and rotation table, as the refresh lays them out")
    ap.add_argument("--sv", type=Path)
    ap.add_argument("--log", type=Path, action="append", help="read this combat log alone (repeat for more)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--trials", type=int, default=8)
    ap.add_argument("--harder", type=float, nargs="+", default=[1., 2.], help="1 first, then how many times as hard enemies hit")
    ap.add_argument("--first", type=int, help="play this many of the newest visits")
    ap.add_argument("--only", nargs="+", help="play the arms whose names contain one of these")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--most", type=int, default=16, help="the most enemies of two pulls played as one")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=sim_pool.workers())
    ap.add_argument("--report", type=Path, nargs="+")
    args = ap.parse_args(argv)
    if args.report:
        docs = [json.loads(p.read_text(encoding="utf-8")) for p in args.report]
        print("\n".join((merge_report if docs[0]["played"][0][1] is None else report)(docs)))
        return
    if not args.work or not args.out:
        ap.error("--work and --out are needed")
    study(args)


if __name__ == "__main__":
    main()
