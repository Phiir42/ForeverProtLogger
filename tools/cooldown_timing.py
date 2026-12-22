r"""Compare spending a long cooldown now with saving it for later in a dungeon visit.

Run from the checkout root on the PC. Read combat logs and print Markdown or write it to --out.

    python -m tools.cooldown_timing "C:\Program Files (x86)\World of Warcraft\_forever_\Logs\WoWCombatLog-*.txt"
    python -m tools.cooldown_timing "Logs\*.txt" --shape defensive --out inputs\local-comparisons\defensive.md

Uses the effects, two-second steps and full survival score of pipeline.cooldown_runs. Unlike its leave-one-out
estimate, this test fits only on visits that ended before each visit began. No gear scores or advice are written.
"""

import argparse
import bisect
import glob
import math
import statistics
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from pipeline import combatlog_lines as log, cooldown_runs as cr, survival_cost
from pipeline.pull_bands import ABOVE, LEVEL_SCALE
from pipeline.rotation_cumulative import LEVEL_GAP


class Point(NamedTuple):
    """cooldown_runs.steps fields with time in seconds from visit start and boss known only from first contact."""

    t: float
    pull: int
    boss: bool
    estimate: float
    damage: float
    survival: float
    full: float
    rate: float
    parts: tuple[float, float, float]

    def slot(self):
        """The fields play and fit use for decisions, keeping outcomes separate for scoring."""
        return _us(self.t), self.pull, self.boss, self.estimate, self


def _us(seconds):
    # Log timestamps have datetime precision. The forward and backward plans must agree at exact recharge.
    return round(seconds * 1_000_000)


@dataclass
class Visit:
    start: datetime
    end: datetime
    level: float | None
    pulls: int
    points: list[Point]


def _target(run, pull, t):
    """Lock the choice to the last enemy hit in this pull without a death seen by t."""
    selected, when = [], -math.inf
    for g in pull.enemies:
        u = run.units[g]
        if u.died is not None and u.died <= t:
            continue
        last = bisect.bisect_right(u.target_of_me, t) - 1
        if last >= 0 and u.target_of_me[last] >= pull.start and u.target_of_me[last] > when:
            selected, when = [g], u.target_of_me[last]
    return replace(pull, enemies=selected)


def _outcome_run(run, pull, shape, t):
    """Keep observed hits out of the avoided damage and the lowest-health gain."""
    if shape.kind == "defensive":
        after = [s for s in run.me.to_me if t < s[0] <= t + shape.lasts]
        return replace(run, me=replace(run.me, to_me=after))
    me = run.me
    if shape.kind == "area":
        # Future movement can change which enemies stay in the cloud but cannot move its centre.
        spot = cr.before(me.pos, t)
        me = replace(me, pos=[spot] if spot else [])

    def at_risk(hits):
        # Keep the timestamps used by end_of even for a mob with no later hits. The first tick is the
        # earliest that killing it sooner could prevent a hit.
        return [(s, amount if s >= t + shape.every else 0) for s, amount in hits]

    units = {}
    for g in pull.enemies:
        u = run.units[g]
        units[g] = replace(u, to_me=at_risk(u.to_me), to_group=at_risk(u.to_group))
    return replace(run, me=me, units=units)


def _points(run, shape, joined, bosses):
    # Use the same recorded windows as cooldown_runs.steps. Only the outcome can see later events.
    for index, pull in enumerate(run.pulls):
        for moment in range(_us(pull.start), _us(pull.end) + 1, _us(cr.STEP_S)):
            t = moment / 1_000_000
            seen = [g for g in pull.enemies if joined[pull.start, g] <= t]
            boss = any(log.npc_id(g) in bosses for g in seen)
            visible = replace(pull, enemies=seen)
            if shape.kind == "target":
                visible = _target(run, visible, t)
            estimate = cr.estimate(shape, run, visible, t)
            actual = visible if shape.kind == "target" else pull
            outcome = _outcome_run(run, actual, shape, t)
            damage, avoided = cr.realized(shape, outcome, actual, t)
            cost = cr.full(shape, outcome, actual, t, avoided)
            rate = survival_cost.TAKEN_RATE / cr.max_health(run, t)
            yield Point(t - run.pulls[0].start, index, boss, estimate, damage, avoided, cost[0], rate, cost[1:])


def read(path, player, bosses, shape, min_pulls):
    """Read the visit dates from events. File names and the order of command-line arguments need not match."""
    reader = cr.Reader(player)
    stats = dict(events=Counter(), bad_lines=0, unexpected_layout=Counter())
    joined = {}
    levels = {}
    contacts = log.DAMAGE_EVENTS | log.MISS_EVENTS
    origin = None
    for event in log.iter_events(path, stats):
        if origin is None:
            origin = event.ts
        reader.feed(event)
        cur = reader.cur
        if cur and event.ev in contacts:
            for g in (event.src, event.dst):
                if g in cur["enemies"]:
                    joined.setdefault((cur["start"], g), event.t)
        if event.adv and event.adv[log.A_GUID] not in levels and log.npc_id(event.adv[log.A_GUID]) is not None:
            level = log.int_or_none(event.adv[log.A_LEVEL])
            if level and level > 0:
                levels.setdefault(event.adv[log.A_GUID], (event.t, level))
    if origin is None:
        return
    runs = reader.finish(Path(path).name, bosses)
    for run in runs:
        if len(run.pulls) < min_pulls:
            continue
        start, end = run.pulls[0].start, run.pulls[-1].end
        # Reader shares the player's tracks across a file. The nearest maximum health could be in another visit,
        # and a defensive use near the end could otherwise count damage in the next instance.
        tops = cr.Track(s for s in run.me.tops if start <= s[0] <= end)
        if not tops:
            continue
        run.me = replace(run.me, tops=tops, to_me=[s for s in run.me.to_me if start <= s[0] <= end],
                         pos=cr.Track(s for s in run.me.pos if start <= s[0] <= end),
                         hp=cr.Track(s for s in run.me.hp if start <= s[0] <= end))
        # The advanced block carries an enemy's level but the player's item level (config/constants.yaml).
        typical = [levels[g][1] for p in run.pulls for g in p.enemies if g in levels and levels[g][0] <= end]
        level = statistics.median(typical) + ABOVE if typical else None
        yield Visit(origin + timedelta(seconds=start), origin + timedelta(seconds=end), level, len(run.pulls),
                    list(_points(run, shape, joined, bosses)))


class Future:
    """Best achievable score after each point of an earlier visit on the same eligible steps as each policy."""

    def __init__(self, visit, cooldown):
        self.duration = _us((visit.end - visit.start).total_seconds())
        self.cooldown = _us(cooldown)
        points = [s for s in visit.points if s.estimate > 0]
        self.times = [_us(s.t) for s in points]
        self.best = [0.0] * (len(points) + 1)
        for i in reversed(range(len(points))):
            ready = bisect.bisect_left(self.times, self.times[i] + self.cooldown, i + 1)
            self.best[i] = max(self.best[i + 1], cr.score_full(points[i]) + self.best[ready])

    def cost(self, elapsed):
        """Value lost after now. A use exactly at recharge is still possible in both plans."""
        elapsed = _us(elapsed)
        if elapsed > self.duration:
            return None
        wait = bisect.bisect_right(self.times, elapsed)
        spend = bisect.bisect_left(self.times, elapsed + self.cooldown)
        return self.best[wait] - self.best[spend]


def _weights(visits):
    """As in rotation_cumulative.weigh, lower dungeons do not lower the level reached so far."""
    reached = 0
    latest = max(v.level for v in visits)
    for visit in visits:
        reached = max(reached, visit.level)
        # Apply the cumulative cutoff to a whole visit so dropping individual pulls cannot create free uses.
        if visit.level + LEVEL_GAP >= reached:
            yield visit, math.exp((reached - latest) / LEVEL_SCALE)


def _band(boss, estimate):
    # Pool observations between the existing threshold policy's cutoffs so both rules see the same distinctions.
    return boss, bisect.bisect_right(cr.THRESHOLDS, estimate)


class Forecast:
    """Estimate the return now and the opportunity cost of spending from completed visits alone."""

    def __init__(self, prior, cooldown):
        self.totals = Counter()
        self.weights = Counter()
        self.futures = []
        train = []
        for visit, weight in _weights(prior):
            self.futures.append((Future(visit, cooldown), weight))
            train.append([(*s.slot(), weight) for s in visit.points])
            for s in visit.points:
                if s.estimate > 0:
                    band = _band(s.boss, s.estimate)
                    self.totals[band] += weight * cr.score_full(s)
                    self.weights[band] += weight
        self.thresholds = cr.fit(train, _us(cooldown), lambda slot: cr.score_full(slot[4]) * slot[5])

    def values(self, elapsed, boss, estimate):
        band = _band(boss, estimate)
        if not self.weights[band]:
            return None
        costs = [(loss, w) for future, w in self.futures if (loss := future.cost(elapsed)) is not None]
        if not costs:
            return None
        return (self.totals[band] / self.weights[band], sum(loss * w for loss, w in costs) / sum(w for _, w in costs))


@dataclass
class Result:
    visit: Visit
    prior: int
    thresholds: tuple[float, float]
    plans: dict[str, list[Point]]
    forecasts: dict[float, tuple[float, float] | None]
    held: int
    blocked: int

    @property
    def fallback(self):
        return sum(f is None for f in self.forecasts.values())


def evaluate(visits, cooldown):
    """Replay choices and measure them on the same visits. Only hindsight chooses using the visit's outcomes."""
    ordered = sorted(visits, key=lambda v: v.start)
    for visit in ordered:
        # The last recorded death can follow the final hit. A tick can use a nearby position after that death.
        tail = timedelta(seconds=cr.PULL_GAP_S + cr.POSITION_AGE_S)
        prior = [v for v in ordered if v.level is not None and v.end + tail < visit.start]
        if not prior:
            continue
        forecast = Forecast(prior, cooldown)
        threshold = cr.threshold_rule(*forecast.thresholds)
        forecasts = {}

        def timing(slot):
            s = slot[4]
            values = forecasts[s.t] = forecast.values(s.t, s.boss, s.estimate)
            if values is None:
                return threshold(s)
            now, cost = values
            # Spend a positive tie now. Waiting for another such opportunity is uncertain.
            return now > 0 and now >= cost

        slots = [s.slot() for s in visit.points if s.estimate > 0]
        cd = _us(cooldown)
        uses = cr.play(slots, cd, timing)
        best = cr.hindsight(slots, cd, lambda slot: cr.score_full(slot[4]))
        chosen = {"boss": cr.play(slots, cd, cr.boss_rule), "threshold": cr.play(slots, cd, threshold),
                  "timing": uses, "hindsight": best}
        plans = {name: [slot[4] for slot in plan] for name, plan in chosen.items()}
        missed = [s for s in best if s not in uses]
        blocked = sum(any(u[0] < s[0] < u[0] + cd for u in uses) for s in missed)
        yield Result(visit, len(forecast.futures), forecast.thresholds, plans, forecasts,
                     len(missed) - blocked, blocked)


def _change(results, left, right):
    """Paired difference in total score, with twice the standard error of the mean scaled to a total."""
    if left == right:
        return "-"
    differences = [sum(map(cr.score_full, r.plans[left])) - sum(map(cr.score_full, r.plans[right])) for r in results]
    text = f"{sum(differences):+.3f}"
    if len(results) > 1:
        text += f" ± {2 * statistics.stdev(differences) * math.sqrt(len(results)):.3f}"
    return text


def _uses(row):
    for s in row.plans["timing"]:
        pair = row.forecasts[s.t]
        why = "threshold" if pair is None else f"{pair[0]:.3f} vs {pair[1]:.3f}"
        yield f"{s.pull + 1} at {s.t:.9g}s ({why})"


def report(visits, shape):
    rows = list(evaluate(visits, shape.cooldown))
    pulls = sum(r.visit.pulls for r in rows)
    lines = [f"# When to spend {shape.name}", "", f"{len(visits)} visit{'s' if len(visits) != 1 else ''} "
             f"with maximum health, {len(rows)} evaluated visit{'s' if len(rows) != 1 else ''} "
             f"with {pulls} pull{'s' if pulls != 1 else ''}. "
             "Training uses earlier completed visits with enemy levels, weighted toward the highest level "
             f"reached by then. The {LEVEL_GAP}-level cutoff applies to whole visits by median enemy level.",
             "",
             "Opportunities run from the first through the last recorded exchange of each pull. "
             "Estimates count only enemies seen fighting by then. Later events score the chosen target or cast "
             "position. Damage already taken cannot be avoided.", ""]
    if not rows:
        return "\n".join(lines + ["No visit has eligible earlier history."])
    lines += [
        "The timing rule spends when the expected gain now covers the expected loss of later uses. "
        "It compares the best later schedule with and without the cooldown at the same elapsed time in earlier "
        "visits. It uses the fitted threshold when no earlier visit reached that time or matched the current "
        "estimate range and boss status.",
        "",
        "All plans require a positive estimate. The boss habit spends on first opportunity after boss contact. "
        "Threshold fits separate boss and trash cutoffs on earlier visits. Only hindsight sees future outcomes. "
        "Score is the full survival cost saved in healer mana pools plus the damage tie-break from cooldown_runs. "
        "Damage also estimates threat. Differences show two paired standard errors over visits when at least two "
        "are available.",
        "",
        "| Policy | Uses | On bosses | Damage | Damage avoided | Score | vs boss | vs threshold | Gap to hindsight |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in rows[0].plans:
        uses = [p for r in rows for p in r.plans[name]]
        lines.append(f"| {name} | {len(uses)} | {sum(p.boss for p in uses)} | {sum(p.damage for p in uses):,.0f} "
                     f"| {sum(p.survival for p in uses):,.0f} | {sum(map(cr.score_full, uses)):.3f} "
                     f"| {_change(rows, name, 'boss')} | {_change(rows, name, 'threshold')} "
                     f"| {_change(rows, 'hindsight', name)} |")
    lines += ["", "For each hindsight use the timing rule missed, held means it was ready and blocked means "
              "it was recharging. Fallback counts ready decisions made by threshold. Times start at the first pull. "
              "Each use shows the predicted gain now against the predicted loss later, in healer mana pools.",
              "", "| Visit | Earlier visits | Timing uses by pull and time | Held | Blocked | Fallback |",
              "|---:|---:|---|---:|---:|---:|"]
    for i, row in enumerate(rows, 1):
        uses_text = ", ".join(_uses(row))
        lines.append(f"| {i} | {row.prior} | {uses_text or '-'} | {row.held} | {row.blocked} | {row.fallback} |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+")
    parser.add_argument("--player", default="Phiir")
    parser.add_argument("--shape", choices=cr.SHAPES, default="cloud")
    parser.add_argument("--min-pulls", type=int, default=8, help="Use the same minimum as cooldown_runs by default")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    shape, bosses = cr.SHAPES[args.shape], cr.bosses()
    paths = sorted({Path(f).resolve() for pattern in args.logs for f in (glob.glob(pattern) or [pattern])})
    visits = [visit for path in paths for visit in read(path, args.player, bosses, shape, args.min_pulls)]
    text = report(visits, shape)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
