"""A recorded dungeon run played pull by pull with your mana, cooldowns and Forbearance carried from one pull to the
next (whole_runs.py, run_orders.py).

Mana: the first pull opens at its recorded mana. Each later pull opens at what the pull before it left, plus
out-of-combat regeneration over the gap (pull_rules.regen: MP5 and Mana Spring always, Spirit once five seconds have
passed since the last spend), plus your logged mana changes between the two pulls (seals, blessings, Righteous
Fury, Cleanse, a pre-pull Consecration, Cannibalize), the drinks its openings show (DRINK_SHARE) and the run's fitted
outside gains (fit_outside). No other drinking is added: Chris pulls on low mana and climbs back with Wisdom. Cooldowns: whatever a pull's casts leave cooling down
(Pull.ready), worn item procs' internal cooldowns (Pull.item_ready) and Forbearance carry over, less the gap.
Health, seal, Holy Shield and Consecration at the start stay as recorded.
"""
import json
import math
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from pipeline import defensive_spells as dt
from pipeline import pull_replay as replay
from model import pull_rules

ps = replay.ps

# Emergency.lua's ladder: (spell, health share, spells that must all be cooling down for it to fire).
LADDER = ((ps.BULWARK, 0.70, ()), (ps.LAY_ON_HANDS, 0.20, ()), (ps.DIVINE_SHIELD, 0.30, (ps.LAY_ON_HANDS,)))
# A recorded gap longer than this between two pulls of one dungeon starts a new run (a judgement: longer than any
# break inside the recorded runs, shorter than the time between two visits on one evening).
RUN_BREAK_S = 1800.0
# Dungeon-history profile labels that are pull-size bands; any other label names the pull's boss.
BAND_PROFILES = frozenset({"Solo", "1", "2–4", "2-4", "5+"})
# The whole-run comparison's picks (run_orders.py), written beside RotationData.lua.
RUN_ORDERS = "run-orders.json"


def rotation_input(work: Path) -> Path:
    """The baseline for both the whole-run comparison and the build that checks its picks.

    A paired build clears its outputs and stages the player's rotation separately.
    """
    local = work / "RotationData.lua"
    return local if local.is_file() else work / "previous-rotation.lua"


class Ladder(ps.Priority):
    """`base`, with the rules' defensive casts first: each fires REACTION seconds after health first fell under its
    share, if health is still under it then, the spells it waits on are cooling down and it is usable. `held` names
    spells not cast in this pull."""

    def __init__(self, base, rules=LADDER, held=(), reaction=ps.REACTION):
        super().__init__(())
        self.base, self.rules, self.held, self.reaction = base, tuple(rules), frozenset(held), reaction
        self.sim, self.below = None, {}

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.below = sim, {}
        if sim.health is not None and sim.died_at is None:
            for name, share, after_spells in self.rules:
                if name not in sim.spells or name in self.held:
                    continue
                if any(n in sim.spells and sim.usable(n, check_mana=False) for n in after_spells):
                    continue
                if sim.health >= share * sim.max_hp:
                    self.below.pop(name, None)
                    continue
                since = self.below.setdefault(name, sim.now)
                if sim.now + ps.EPS < since + self.reaction:
                    sim.wake_at(since + self.reaction)
                    continue
                if sim.usable(name) and sim.cast(name):
                    self.below.pop(name, None)
                    break
        self.base(sim)


@dataclass
class RunPull:
    """One recorded pull of a run, ready to play. at: epoch seconds of its start; boss: the boss's name or None;
    setup, encounter, start, casts: the pull without the recorded defensive casts (defensive_thresholds.strip);
    recorded_*: as recorded; mana_start, mana_end: the log's mana at its start and end (None when unread);
    between: your recorded mana changes since the pull before, spent_before: your last recorded spend before them
    (attach_between)."""
    at: float
    stamp: str
    index: int
    zone: str
    boss: str | None
    setup: object
    encounter: object
    start: object
    casts: list
    recorded: list
    recorded_encounter: object
    recorded_start: object
    seconds: float
    mana_start: float | None
    mana_end: float | None
    between: tuple = ()
    spent_before: float = -math.inf


@dataclass
class Carry:
    """What one pull leaves the next: mana, when each cooldown is ready and when Forbearance ends, when the pull
    ended and when you last spent mana (epoch seconds), and when each worn item proc's internal cooldown ends."""
    mana: float
    ready: dict = field(default_factory=dict)
    item_ready: dict = field(default_factory=dict)
    forbearance: float = -math.inf
    ended: float = -math.inf
    spent: float = -math.inf


def epoch(stamp):
    return datetime.fromisoformat(stamp).timestamp()


def split_runs(pulls):
    """Lists of RunPulls: by zone, in start order, a new run after a gap of RUN_BREAK_S."""
    out = []
    for zone in sorted({p.zone for p in pulls}):
        last = None
        for p in sorted((p for p in pulls if p.zone == zone), key=lambda p: p.at):
            if last is None or p.at - last > RUN_BREAK_S:
                out.append([])
            out[-1].append(p)
            last = p.at + p.seconds
    return out


def gap_mana(setup, mana, since, spent, changes, until, outside=(0.0, 0.0)):
    """Mana at `until` (epoch seconds) from `mana` at `since`: MP5 and Mana Spring throughout, Spirit outside the
    five-second rule (SPIRIT_LEAD seconds early, as in the pull), plus each (epoch, change) in `changes` (a cost is
    negative and starts the five-second rule). `spent` is the epoch of the last spend before `since`. `outside` is
    (mana once per gap, mana per second) that the log shows only as unexplained gains (fit_outside)."""
    step, extra = outside
    every, spirit = pull_rules.regen(setup)
    every += extra
    cap = setup.char["MANA"]
    mana = min(cap, mana + step)

    def gain(a, b, last):
        rule_end = last + pull_rules.FIVE_SECONDS - pull_rules.SPIRIT_LEAD
        return every * (b - a) + spirit * max(0.0, b - max(a, rule_end))
    t = since
    for at, change in sorted(changes):
        if not since <= at <= until or not change:
            continue
        mana = max(0.0, min(cap, min(cap, mana + gain(t, at, spent)) + change))
        t = at
        if change < 0:
            spent = at
    return min(cap, mana + gain(t, until, spent))


def opening(pull, base, carry, outside=(0.0, 0.0)):
    """`base` (the pull's Start) with the carry: mana after the gap's regeneration, recorded changes and the run's
    outside gains (fit_outside), defensive cooldowns, Forbearance and item proc cooldowns left."""
    mana = gap_mana(pull.setup, carry.mana, min(carry.ended, pull.at), carry.spent, pull.between, pull.at, outside)
    cooldowns = {k: v for k, v in base.cooldowns.items() if k not in dt.DEFENSIVE}
    for name, at in carry.ready.items():
        if at > pull.at:
            cooldowns[name] = max(cooldowns.get(name, 0.0), at - pull.at)
    items = {name: at - pull.at for name, at in carry.item_ready.items() if at > pull.at}
    return replace(base, mana=mana, cooldowns=cooldowns, forbearance_left=max(0.0, carry.forbearance - pull.at),
                   item_cooldowns=items)


def after(pull, sim, result):
    """The Carry a played pull leaves: its ending mana, cooldowns, item proc cooldowns and Forbearance in epoch
    seconds."""
    ready = {name: pull.at + t for name, t in sim.ready.items() if t > 0}
    items = {p.name: pull.at + t for p, t in zip(sim.item_procs, getattr(sim, "item_ready", ())) if t > 0}
    return Carry(mana=result.mana_end, ready=ready, item_ready=items, forbearance=pull.at + sim.forbearance_end,
                 ended=pull.at + result.seconds, spent=pull.at + sim.last_spend)


def gap_check(run, outside=(0.0, 0.0)):
    """Per pull: None for the first and where a reading is missing, else (log opening mana, opening from the log's
    ending mana of the pull before through gap_mana, seconds between the two pulls). Tests the gap model alone."""
    out = [None]
    for before, pull in zip(run, run[1:]):
        if pull.mana_start is None or before.mana_end is None:
            out.append(None)
            continue
        ended = before.at + before.seconds
        out.append((pull.mana_start, gap_mana(pull.setup, before.mana_end, ended, pull.spent_before, pull.between,
                                              pull.at, outside), max(0.0, pull.at - ended)))
    return out


def fit_outside(run, checks):
    """(mana once per gap, mana per second) from outside the model between pulls: the least-squares line of (log
    opening less gap_mana's) against the gap's seconds, on the checks where neither reading is at maximum mana, each
    part at least 0. Camp objects such as the Mana Well show in the log only as unexplained gains over time. The part
    once per gap is the log's opening reading about 25 mana above the model's after any gap (median of each of the
    nine runs of 1 to 16 December: +13 to +33; archive validation/2026-12-16.md); the rate alone through zero left the
    short gaps of every run that low, so a carried run fell 100 to 300 mana behind the log."""
    points = []
    for pull, check in zip(run, checks):
        if check is None:
            continue
        logged, modeled, gap = check
        cap = pull.setup.char["MANA"]
        if logged < cap - 1 and modeled < cap - 1:
            points.append((gap, logged - modeled))
    if not points:
        return 0.0, 0.0
    n = len(points)
    mx, my = sum(g for g, _ in points) / n, sum(y for _, y in points) / n
    sxx = sum((g - mx) ** 2 for g, _ in points)
    rate = sum((g - mx) * (y - my) for g, y in points) / sxx if sxx else 0.0
    step = my - rate * mx
    if rate < 0:
        return max(0.0, my), 0.0
    if step < 0:
        den = sum(g * g for g, _ in points)
        return 0.0, max(0.0, sum(g * y for g, y in points) / den) if den else 0.0
    return step, rate


def collector(history_rows, keep):
    """A row_for for recorded_encounters.log_rows that keeps each pull as a RunPull in `keep` and plays nothing."""
    profiles = {r["start"]: r.get("profile") for r in history_rows}

    def row_for(case):
        from pipeline import replay_validation
        spells = {**case.setup.spells, **case.setup.held_spells}
        setup = replace(case.setup, spells=spells)
        enc, clean, fixed = dt.strip(case.trace, case.encounter, case.start, case.unmodeled_casts(spells))
        obs = replay_validation.observed(case.trace, setup)
        profile = profiles.get(case.when)
        boss = profile if profile and profile not in BAND_PROFILES else None
        keep.append(RunPull(at=epoch(case.when), stamp=case.when, index=case.index, zone=case.zone, boss=boss,
                            setup=setup, encounter=enc, start=clean, casts=fixed, recorded=list(case.casts),
                            recorded_encounter=case.encounter, recorded_start=case.start,
                            seconds=case.trace["length"], mana_start=case.start.mana, mana_end=obs["mana_end"]))
        return None
    return row_for


# Mana you gain on a period that pull_rules.regen already counts in MP5 (the sheet includes the blessing).
IN_REGEN = frozenset({"Blessing of Wisdom"})


def own_mana(path, guid):
    """(epoch seconds, mana) changes of yours in a combat log outside regeneration: each cast's cost from its
    advanced block as a negative amount, and each mana gain (Cannibalize, Wisdom, Shield Specialization) as a
    positive one."""
    from pipeline import combatlog_lines as cl
    from collections import Counter
    stats = {"events": Counter(), "unexpected_layout": Counter(), "bad_lines": 0}
    out = []
    for e in cl.iter_events(path, stats):
        if e.ev == "SPELL_CAST_SUCCESS" and e.src == guid and e.adv and e.adv[cl.A_GUID] == guid:
            cost = cl.log_num(e.adv[cl.A_COST])
            if cost:
                out.append((e.ts.timestamp(), -cost))
        elif (e.ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE") and e.dst == guid and e.sfx
              and e.spell_name not in IN_REGEN and len(e.sfx) > 2 and e.sfx[2] == "0"):
            out.append((e.ts.timestamp(), cl.log_num(e.sfx[0])))
    return out


# The log records neither the Drink aura nor its mana, so an opening this share of maximum mana above what the gap
# explains is read as a drink. Of 257 gaps in the dungeon runs of 1 to 18 December 2026, 245 openings lay at most 0.09
# above the gap model and 12 between 0.20 and 0.71. Those 12 followed pulls that ended at 1 to 44% mana.
DRINK_SHARE = 0.15


def attach_between(pulls, changes):
    """Each pull's `between`: your recorded mana changes (own_mana) after the previous pull of its zone ended and
    before it began, and the mana of a drink in that gap (DRINK_SHARE)."""
    last = {}
    for p in sorted(pulls, key=lambda p: p.at):
        since = last.get(p.zone, p.at - RUN_BREAK_S)
        p.between = tuple(c for c in changes if since < c[0] < p.at)
        p.spent_before = max((t for t, c in changes if c < 0 and t <= since), default=-math.inf)
        last[p.zone] = p.at + p.seconds
    for run in split_runs(pulls):
        for p, check in zip(run, gap_check(run)):
            if check and check[0] - check[1] > DRINK_SHARE * p.setup.char["MANA"]:
                p.between += ((p.at, check[0] - check[1]),)


def whole_run_picks(path, installed):
    """{band: (order, reserve)} of the whole-run picks in RUN_ORDERS beside the RotationData.lua at path, for the
    bands whose compared base is still the installed order (live_encounters.installed_orders; {} without the file).
    The pick holds the band's order (live_encounters.refine): the whole runs carry each order's mana into the pulls
    after it, which one pull at a time cannot."""
    try:
        saved = json.loads(path.with_name(RUN_ORDERS).read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError):
        return {}
    out = {}
    for band, entry in (saved.get("bands") or {}).items():
        try:
            base = tuple(entry["base"][0]), bool(entry["base"][1])
            pick = tuple(entry["pick"][0]), bool(entry["pick"][1])
        except (KeyError, TypeError, IndexError):
            continue
        if (installed or {}).get(band) == base:
            out[band] = pick
    return out
