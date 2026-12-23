"""The Markdown report of tools/run_planner.py, from its data: what choosing a plan can gain without drinking, what mana
is worth, what plans learned from earlier runs do in runs they have not seen, and what waiting to drink buys.

It ranks nothing by a weight between waiting and safety, since the owner has set none. A way of playing counts as
better by the rule the build uses on recorded pulls (run_trials.verdict): a survival cost lower by more than two
standard errors, or one not higher by more than two with more threat by more than two.
"""
import math
import statistics

from pipeline import mana_strategies as ms
from pipeline import run_mana as rm
from tools import mana_plans as mp
from tools import mana_value as mv
from tools import planner_arms as pa

FIXED = tuple(pa.drinking(line) for line in pa.LINES)
# (heading, measure, decimals). Threat and damage are in percent of the base's, lowest health in points a run.
COLUMNS = (("Survival cost (pools)", "survival", 2), ("Threat (%)", "threat", 1),
           ("Lowest health (points)", "lowest", 2), ("Deaths", "deaths", 1), ("Damage (%)", "dealt", 1),
           ("Openings under 30%", "low", 1), ("Seconds waited", "wait", 0))
HINDSIGHT_RULE = "hindsight: the owner's rule"
# The arms shown run by run.
DETAIL = (pa.LEARNED, pa.learned(0.0), pa.learned(pa.EXAMPLE))


class Against:
    """Every arm less one of them. arms: per run {arm: per-trial totals}. base: that one's totals over the runs. A
    measure no run has is None: survival cost needs a modeled healer."""

    def __init__(self, arms, base):
        self.rows = [dict(strategies=ms.compare({**played, ms.BASE: played[base]})) for played in arms]
        self.arms = ms.overall(self.rows)
        means = [r["strategies"][ms.BASE]["means"] for r in self.rows]
        self.base = {key: sum(m[key] or 0.0 for m in means) if any(m[key] is not None for m in means) else None
                     for key in ms.MEASURES}

    def scale(self, key):
        if key in ("threat", "dealt"):
            return 100 / self.base[key] if self.base[key] else 0.0
        return 100 / len(self.rows) if key == "lowest" else 1.0

    def change(self, arm, key):
        """(difference, two standard errors over the trials) of a measure summed over the runs, in COLUMNS' units."""
        if self.base[key] is None:
            return None, None
        mean, error = self.arms[arm][key]
        return mean * self.scale(key), None if error is None else error * self.scale(key)

    def between(self, arm, key):
        """Two standard errors of the summed difference when the runs themselves are the sample, or None for one."""
        gaps = [r["strategies"][arm]["vs_advice"][key][0] for r in self.rows]
        gaps = [g for g in gaps if g is not None]
        if len(gaps) < 2:
            return None
        return 2 * math.sqrt(len(gaps)) * statistics.stdev(gaps) * self.scale(key)

    def verdict(self, arm, between=False):
        """The arm against the base by run_trials.verdict's rule, on the error over the trials or between the runs."""
        (cost, cost_error), (gain, gain_error) = (self.change(arm, key) for key in ("survival", "threat"))
        if cost is None:
            return "survival unknown without a modeled healer"
        if between:
            cost_error, gain_error = (self.between(arm, key) for key in ("survival", "threat"))
        if cost_error is None or gain_error is None:
            return f"one {'run' if between else 'trial'} has no error"
        if cost < -cost_error:
            return "safer"
        if cost > cost_error:
            return "less safe"
        return "as safe, more threat" if gain > gain_error else "as safe, less threat" if gain < -gain_error else \
            "no difference beyond the error"


def _pm(pair, places):
    mean, error = pair
    if mean is None:
        return "-"
    return f"{mean:+,.{places}f}" + ("" if error is None or math.isinf(error) else f" ± {error:,.{places}f}")


def _table(head, rows):
    """A Markdown table whose columns after the first are right-aligned."""
    return ["| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1),
            *("| " + " | ".join(str(x) for x in row) + " |" for row in rows), ""]


def _arm_table(against, base, arms, waits=None):
    """The base's own totals, then each arm less the base. waits: {arm: pulls the group waited for}, a column more."""
    own = []
    for _, key, places in COLUMNS:
        total, places = against.base[key], 0 if key in ("threat", "dealt") else places
        own.append("-" if total is None else f"{total * (against.scale(key) if key == 'lowest' else 1):,.{places}f}")
    extra = [] if waits is None else ["Pulls waited for"]
    rows = [[f"{base} (its totals)", *own, *(["0"] if extra else []), "", ""]]
    for arm in arms:
        entry = against.arms[arm]
        rows.append([arm, *(_pm(against.change(arm, key), places) for _, key, places in COLUMNS),
                     *([f"{waits[arm]:,.0f}"] if extra else []), entry["safer_runs"], entry["threat_runs"]])
    return _table(["Way of playing", *(c[0] for c in COLUMNS), *extra, "Runs safer", "Runs with more threat"], rows)


JUDGED = ("Survival cost (pools)", "Error between runs", "Threat (%)", "Error between runs", "Runs safer",
          "Runs with more threat", "Verdict", "Verdict between runs")


def _judged(against, arm):
    """An arm's cells under JUDGED."""
    out = []
    for key, places in (("survival", 2), ("threat", 1)):
        error = against.between(arm, key)
        out += [_pm(against.change(arm, key), places), "-" if error is None else f"{error:,.{places}f}"]
    return [*out, against.arms[arm]["safer_runs"], against.arms[arm]["threat_runs"], against.verdict(arm),
            against.verdict(arm, between=True)]


def mixed(a, b, part):
    """Per trial, totals `part` of the way from arm a's to arm b's."""
    return [{k: None if x[k] is None else (1 - part) * x[k] + part * y[k] for k in x}
            for x, y in zip(a, b, strict=True)]


def same_wait(runs, arm, points=FIXED):
    """(Against the fixed lines at the arm's own seconds of waiting, whether they reach that many). Between two lines
    their totals are mixed trial by trial, as if you drank to the one on some runs and to the other on the rest."""
    waits = {name: sum(rm.mean_of(r["played"][name], "wait") for r in runs) for name in (*points, arm)}
    points = sorted(points, key=lambda name: waits[name])
    goal = min(waits[arm], waits[points[-1]])
    high = next(i for i, name in enumerate(points) if waits[name] >= goal)
    low = max(0, high - 1)
    span = waits[points[high]] - waits[points[low]]
    part = (goal - waits[points[low]]) / span if span else 1.0
    arms = [{ms.BASE: mixed(r["played"][points[low]], r["played"][points[high]], part), arm: r["played"][arm]}
            for r in runs]
    return Against(arms, ms.BASE), waits[arm] <= waits[points[-1]]


def _change(against, arm):
    """An arm's survival cost and threat in words."""
    cost = against.change(arm, "survival")
    return (("" if cost[0] is None else f"survival cost by {_pm(cost, 2)} pools and ")
            + f"threat by {_pm(against.change(arm, 'threat'), 1)}% ({against.verdict(arm)})")


def _seen(runs, name, base):
    """What a hindsight arm gains on the dice that chose it, as cells: survival cost and threat in percent. The cost
    counts every pull, those without a modeled healer by mana_value.pull_cost's stand-in."""
    cost, threat = (sum(r["seen"][name][part] for r in runs) for part in (0, 1))
    return f"{cost:+,.2f}", f"{100 * threat / base.base['threat']:+.1f}"


def _short(found, installed, now):
    """The answers in a few sentences."""
    runs = found["runs"]
    safest = "hindsight: least survival cost"
    cost, error = now.change(safest, "survival")
    ceiling = "" if cost is None else (
        f" Under the plans of least survival cost it changes by {_pm((cost, error), 2)} of {now.base['survival']:,.1f} "
        "pools" + ("" if error is None else f", {'inside' if abs(cost) <= error else 'outside'} the error")
        + f", and by {_seen(runs, safest, now)[0]} on the dice that chose them. The most a choice of plan can save "
        "lies between the two.")
    arm = pa.learned(pa.EXAMPLE)
    level, reached = same_wait(runs, arm)
    waited = installed.change(arm, "wait")[0]
    return ["- With every pull known in advance and no drinking, the plans the owner's rule picks change "
            f"{_change(now, HINDSIGHT_RULE)} against the {mp.BY_COUNT}.{ceiling}",
            f"- Plans learned from earlier runs alone, without drinking, change {_change(now, pa.LEARNED)} against the "
            f"{mp.BY_COUNT}. {now.arms[pa.LEARNED]['safer_runs']} of {len(runs)} runs are safer and "
            f"{now.arms[pa.LEARNED]['threat_runs']} have more threat.",
            f"- Drinking only while you stand still anyway changes {_change(now, pa.FREE)}, and with the learned plans "
            f"{_change(now, pa.learned(0.0))}.",
            f"- Waiting to drink before pulls that would open under {pa.EXAMPLE:.0%}, with the learned plans, changes "
            f"{_change(installed, arm)} against the installed advice for {waited:,.0f} s of waiting, "
            f"{waited / len(runs):,.0f} s a run. " + (
                f"Against the {mp.BY_COUNT} with the same seconds of waiting it changes {_change(level, arm)}."
                if reached else "No fixed line with today's advice waits that long.")]


def _ceiling(found, installed, now):
    seen = [[name, *_seen(found["runs"], name, now)] for name in pa.HINDSIGHT]
    return ["## What choosing a plan can gain without drinking", "",
            "Each plan on every pull, and plans chosen for each pull with the whole run known. The hindsight plans "
            "were chosen on other dice than they are scored on.", "",
            *_arm_table(installed, ms.BASE, (ms.YOURS, *mp.PLANS, *pa.HINDSIGHT)),
            f"On the dice that chose them the hindsight plans gain this over the {mp.BY_COUNT}. It overstates what "
            "each was chosen for, since some plans were picked for their luck. This survival cost also counts the "
            "pulls without a modeled healer, by damage taken and lowest health at the healer's rates:", "",
            *_table(["Chosen by", "Survival cost (pools)", "Threat (%)"], seen)]


def _worth(found):
    """The value of mana by kind of the coming pull, with the error of leaving out one run at a time."""
    spans = [f"{low:.0%} to {high:.0%}" for low, high in zip(mv.LEVELS, mv.LEVELS[1:])]
    price = found.get("price")
    lines = ["## What mana is worth to the rest of a run", "",
             "What one more point of mana at a pull's start adds to that pull and the rest of the run, by the kind of "
             "the pull and the share of maximum mana you hold, without drinking and with the plans learned from all "
             "the runs. ± is two standard errors from leaving out one run at a time. "
             + (f"The installed orders count {price:.2f} threat for every point." if price is not None else
                "The installed price of mana is not in the work folder (rotation-comparison.md)."), ""]
    if not found["worth"]:
        return [*lines, f"No run near level {found['now']['level']} says what mana is worth.", ""]
    for part, title, places in ((0, "Threat a point", 1), (1, "Healer pools saved by 1,000 points", 2)):
        rows = []
        for kind, values in found["worth"].items():
            left = [r["worth"][kind] for r in found["runs"] if kind in r["worth"]]
            rows.append([kind, *(_pm((v[part], left_out([row[j][part] for row in left])), places)
                                 for j, v in enumerate(values))])
        lines += _table([title, *spans], rows)
    return lines


def left_out(values):
    """Two jackknife standard errors from the estimates that each leave out one run."""
    n = len(values)
    if n < 2:
        return None
    mean = statistics.fmean(values)
    return 2 * math.sqrt((n - 1) / n * sum((v - mean) ** 2 for v in values))


def spans(plans):
    """The plans of mana_value.LEVELS in words, by the share of maximum mana the pull opens with."""
    edges = [(low + high) / 2 for low, high in zip(mv.LEVELS, mv.LEVELS[1:])]
    groups = [[plans[0], 0.0, 1.0]]
    for plan, edge in zip(plans[1:], edges, strict=True):
        if plan != groups[-1][0]:
            groups[-1][2] = edge
            groups.append([plan, edge, 1.0])
    if len(groups) == 1:
        return plans[0]
    return "; ".join(f"{plan} {'up to ' + format(high, '.0%') if not low else 'above ' + format(low, '.0%')}"
                     for plan, low, high in groups)


def _policy(found, now):
    pulls = sum(r["pulls"] for r in found["runs"])
    other = sum(count for r in found["runs"] for plan, count in r["chosen"][pa.LEARNED]["pulls"].items()
                if plan != mp.BY_COUNT)
    ahead = found["next_run"]
    return ["## Plans learned from earlier runs", "",
            f"Each run plays plans learned from the runs that ended before it, against the {mp.BY_COUNT}. The error "
            "between runs takes the runs as the sample, the other the trials, and each has its verdict. Without "
            "drinking the learned plans "
            f"differ from that advice in {other:,.0f} of {pulls:,} pulls.", "",
            *_table(["Way of playing", *JUDGED],
                    [[arm, *_judged(now, arm)] for arm in (pa.LEARNED, pa.recast(pa.LEARNED), pa.learned(0.0))]),
            "The client hides your mana from the addon, which could only have a cue drawn above or below a share of "
            "it. Such a cue follows the mana you have at each cast, so the second row plays the same plans that way.",
            "",
            f"What they would play in a run that starts now at level {found['now']['level']}, by the mana the pull opens "
            "with:", "",
            *_table(["The coming pull", "Without drinking", f"Waiting to {pa.EXAMPLE:.0%}"],
                    [[kind, *(spans(ahead[arm]["plans"][kind]) if kind in ahead[arm]["plans"] else mp.BY_COUNT
                              for arm in (pa.LEARNED, pa.learned(pa.EXAMPLE)))] for kind in mv.KINDS]),
            "The line they would wait for when a second of waiting may cost at most so many healer pools:", "",
            *_table(["Pools a second", *mv.KINDS],
                    [[f"{price:g}", *(f"{ahead[pa.priced(price)]['lines'].get(kind, 0.0):.0%}" for kind in mv.KINDS)]
                     for price in pa.PRICES])]


def _standing(found):
    read = [(s, d) for r in found["runs"] for s, d in zip(r["still"], r["drunk"], strict=True) if s is not None]
    gaps = [g for r in found["runs"] for g in r["gaps"]]
    if not read:
        return "No gap between pulls shows where you stood, so no drinking is free here."
    free, drunk = (sum(part) for part in zip(*read, strict=True))
    return (f"The logs show you standing still without casting, while nobody in your group fought, for "
            f"{free + drunk:,.0f} of the {sum(gaps):,.0f} seconds between pulls, in {sum(s + d > 0 for s, d in read)} "
            f"of {len(gaps)} gaps. In {sum(d > 0 for _, d in read)} of those your mana rose as only a drink raises it, "
            f"for {drunk:,.0f} s at the rate of your best drink. The recorded openings hold that mana already, so the "
            f"{free:,.0f} s left are the ones to drink in at no cost in time. Gaps that can't be read count as none: "
            f"{len(gaps) - len(read)}.")


def _drinking(found, installed):
    runs = found["runs"]
    others = (*(pa.learned(line) for line in pa.LINES), pa.recast(pa.learned(pa.EXAMPLE)),
              *(pa.priced(p) for p in pa.PRICES), *(pa.foreseen(p) for p in pa.PRICES))
    waits = {arm: sum(rm.mean_of(r["played"][arm], "waits") for r in runs) for arm in (*FIXED, *others)}
    level = []
    for arm in others:
        against, reached = same_wait(runs, arm)
        level.append([arm, f"{installed.change(arm, 'wait')[0]:,.0f}" + ("" if reached else " (more than any line)"),
                      *_judged(against, arm)])
    return ["## Drinking", "", _standing(found) + " Every way below drinks through those seconds first and then makes "
            "the group wait. A line is the share of maximum mana the pull then opens with at least. Lines at a price "
            "differ by kind of pull and wait while a second saves that many healer pools. The hindsight ones know the "
            "whole run.", "", *_arm_table(installed, ms.BASE, (*FIXED, *others), waits),
            f"Against the {mp.BY_COUNT} with a fixed line and the same seconds of waiting:", "",
            *_table(["Way of playing", "Seconds waited", *JUDGED], level)]


def _by_run(found, installed):
    lines = ["## Run by run", "", "Each run against the installed advice.", ""]
    for arm in DETAIL:
        rows = []
        for r, compared in zip(found["runs"], installed.rows, strict=True):
            means, gaps = compared["strategies"][ms.BASE]["means"], compared["strategies"][arm]["vs_advice"]
            cells = []
            for _, key, places in COLUMNS:
                scale = (100 / means[key] if means[key] else 0.0) if key in ("threat", "dealt") else \
                    100.0 if key == "lowest" else 1.0
                mean, error = gaps[key]
                cells.append("-" if mean is None else _pm((mean * scale, error * scale), places))
            rows.append([f"{r['zone']} {r['session']}", r["pulls"], r["prior"], *cells])
        lines += [f"### {arm[0].upper()}{arm[1:]}", "",
                  *_table(["Run", "Pulls", "Earlier runs", *(c[0] for c in COLUMNS)], rows)]
    return lines


def report(found):
    """The Markdown report of run_planner.study's data."""
    runs = found["runs"]
    left = [f"- {r['zone']} {r['session']}: {r['reason']}" for r in found["left_out"]]
    left = ["", "Runs left out:", "", *left] if left else []
    if not runs:
        return "\n".join(["# Mana over whole runs", "", "No finished run could be replayed.", *left]) + "\n"
    installed = Against([r["played"] for r in runs], ms.BASE)
    now = Against([r["played"] for r in runs], mp.BY_COUNT)
    healed = sum(r["healer"] for r in runs)
    first = sum(not r["prior"] for r in runs)
    lines = ["# Mana over whole runs", "",
             f"{len(runs)} runs with {sum(r['pulls'] for r in runs):,} pulls, trials of each: {found['trials']}. Every "
             "way of playing meets the same dice, and mana carries from pull to pull. Differences are summed over the "
             "runs, ± two standard errors over the trials. Survival cost is in healer pools, lower is better, and "
             f"covers the {healed:,} pulls with a modeled healer. The plans' tables use {found['dice']} dice a pull of "
             "their own. "
             f"Runs with no earlier run to learn from: {first}. They play the {mp.BY_COUNT}. "
             "Spells and tooltips are those of snapshot #{snapshot} of {date}, taken at level {level}."
             .format(**found["now"]), "",
             f"The installed advice ({ms.BASE} below) is the one the earlier whole-run studies replayed. It follows "
             f"the number of enemies that ever join a pull. The {mp.BY_COUNT} follows those fighting you at the "
             "moment, as the addon does.", *left, "", "## In short", "", *_short(found, installed, now), "",
             *_ceiling(found, installed, now), *_worth(found), *_policy(found, now), *_drinking(found, installed),
             *_by_run(found, installed)]
    return "\n".join(lines).rstrip() + "\n"
