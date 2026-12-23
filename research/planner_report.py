"""The Markdown report of research/run_planner.py, from its data: what choosing a plan can gain without drinking, where a
change in survival cost comes from, what mana is worth, what plans learned from earlier runs do in runs they have not
seen, and what waiting to drink buys.

Every way of playing is compared with one, the panel's advice (mana_plans.PANEL), and gets two kinds of verdict. The
first asks whether a difference is real, by the rule the build uses on recorded pulls (run_trials.verdict): a survival
cost lower by more than two standard errors, or one not higher by more than two with more threat by more than two. The
second asks whether it is large enough for the build to change the installed advice (live_encounters.select). Nothing
here weighs waiting against safety, since the owner has set no such weight.
"""
import math
import statistics
from collections import Counter

from model.gear_limits import TAKEN_TOLERANCE
from pipeline import live_encounters as le
from pipeline import mana_strategies as ms
from pipeline import run_mana as rm
from pipeline.aura_comparison import MOVED
from research import mana_plans as mp
from research import mana_value as mv
from research import planner_arms as pa

FIXED = tuple(pa.drinking(line) for line in pa.LINES)
# (heading, measure, decimals). Threat and damage are in percent of the base's, lowest health in points a run.
COLUMNS = (("Survival cost (pools)", "survival", 2), ("Threat (%)", "threat", 1),
           ("Lowest health (points)", "lowest", 2), ("Deaths", "deaths", 1), ("Damage (%)", "dealt", 1),
           ("Openings under 30%", "low", 1), ("Seconds waited", "wait", 0))
HINDSIGHT_RULE, SAFEST = "hindsight: the owner's rule", "hindsight: least survival cost"
# The ways to play that make nobody wait, and those that make the group wait.
AT_ONCE = (*mp.PLANS[1:], pa.LEARNED, pa.recast(pa.LEARNED), *pa.BLIND, pa.FREE, pa.learned(0.0),
           *(pa.way(name, 0.0) for name in pa.BLIND))
WAITING = (*FIXED[1:], *(pa.learned(line) for line in pa.LINES[1:]), pa.recast(pa.learned(pa.EXAMPLE)),
           *(pa.way(name, pa.EXAMPLE) for name in pa.BLIND), *(pa.priced(price) for price in pa.PRICES))
# The ways whose change in survival cost is split into its parts, and those shown run by run.
SPLIT = (*mp.PLANS[1:], HINDSIGHT_RULE, pa.LEARNED, *pa.BLIND, pa.FREE, pa.learned(0.0), pa.drinking(pa.EXAMPLE),
         pa.learned(pa.EXAMPLE))
DETAIL = (pa.LEARNED, pa.KIND, pa.learned(0.0), pa.learned(pa.EXAMPLE))
LEVEL_WAIT = "a fixed line with the same seconds of waiting"
PASSES = "passes"
# The outcomes of Against.margins, in a sentence.
SAID = {PASSES: "clears the build's margins", "tie": "a tie by the build's margins",
        "less safe": "less safe by the build's margins", "less threat": "less threat by the build's margins"}
UNRATED = "survival unknown without a modeled healer"


class Against:
    """Every way of playing less one of them. arms: per run {name: per-trial totals}. base: that one's name. A
    measure no run has is None: survival cost needs a modeled healer."""

    def __init__(self, arms, base):
        self.arms, self.base = arms, base

    def total(self, arm, key):
        """The mean total of a measure summed over the runs that have it."""
        means = [m for m in (rm.mean_of(played[arm], key) for played in self.arms) if m is not None]
        return sum(means) if means else None

    def gaps(self, arm, key):
        """[(difference, two standard errors over the trials)] of the runs that have the measure."""
        return [pair for pair in (rm.paired(played[arm], played[self.base], key) for played in self.arms)
                if pair[0] is not None]

    def runs(self, arm, key, sign):
        """The runs whose difference has this sign."""
        return sum(sign * gap > 0 for gap, _ in self.gaps(arm, key))

    def scale(self, key):
        if key in ("threat", "dealt"):
            total = self.total(self.base, key)
            return 100 / total if total else 0.0
        return 100 / len(self.arms) if key == "lowest" else 1.0

    def change(self, arm, key):
        """(difference, two standard errors over the trials) of a measure summed over the runs, in COLUMNS' units. The
        runs' dice are independent, so their errors add in squares (mana_strategies.overall)."""
        gaps = self.gaps(arm, key)
        if not gaps:
            return None, None
        error = math.hypot(*(e for _, e in gaps))
        return self.scale(key) * sum(g for g, _ in gaps), self.scale(key) * error if math.isfinite(error) else None

    def between(self, arm, key):
        """Two standard errors of the summed difference when the runs themselves are the sample, or None for one."""
        gaps = [gap for gap, _ in self.gaps(arm, key)]
        return 2 * math.sqrt(len(gaps)) * statistics.stdev(gaps) * self.scale(key) if len(gaps) > 1 else None

    def verdict(self, arm, between=False):
        """The arm against the base by run_trials.verdict's rule, on the error over the trials or between the runs."""
        (cost, cost_error), (gain, gain_error) = (self.change(arm, key) for key in ("survival", "threat"))
        if cost is None:
            return UNRATED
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

    def _row(self, arm):
        """The arm as live_encounters.select reads an order: its survival cost a run with each run's trials for the
        paired error, its threat and its damage. Mana left at the end of a run is worth nothing."""
        costs = [[t["survival"] for t in played[arm]] for played in self.arms if played[arm][0]["survival"] is not None]
        return dict(survival=statistics.fmean(statistics.fmean(c) for c in costs), paired_costs=[(1.0, c) for c in costs],
                    value=self.total(arm, "threat"), dps=self.total(arm, "dealt"))

    def margins(self, arm):
        """What the build would make of the arm as a challenger of the base, by the margins it chooses the installed
        orders with: PASSES when it would replace the base."""
        if self.total(self.base, "survival") is None:
            return UNRATED
        if len(self.arms[0][arm]) < 2:
            return "one trial has no error"
        rows = [self._row(self.base), self._row(arm)]
        if le.select(rows) is rows[1]:
            return PASSES
        if not any(r is rows[1] for r in le.safe_rows(rows)):
            return "less safe"
        return "less threat" if rows[1]["value"] < rows[0]["value"] * (1 - le.TOLERANCE) else "tie"


def _pm(pair, places):
    mean, error = pair
    if mean is None:
        return "-"
    return f"{mean:+,.{places}f}" + ("" if error is None or math.isinf(error) else f" ± {error:,.{places}f}")


def _table(head, rows):
    """A Markdown table whose columns after the first are right-aligned."""
    return ["| " + " | ".join(head) + " |", "|---|" + "---:|" * (len(head) - 1),
            *("| " + " | ".join(str(x) for x in row) + " |" for row in rows), ""]


def _arm_table(against, arms, waits=False):
    """The base's own totals, then each arm less the base. waits: with a column of the pulls the group waited for."""
    own = []
    for _, key, places in COLUMNS:
        total, places = against.total(against.base, key), 0 if key in ("threat", "dealt") else places
        own.append("-" if total is None else f"{total * (against.scale(key) if key == 'lowest' else 1):,.{places}f}")
    rows = [[f"{against.base} (its totals)", *own, *(["0"] if waits else []), "", "", ""]]
    for arm in arms:
        rows.append([arm, *(_pm(against.change(arm, key), places) for _, key, places in COLUMNS),
                     *([f"{against.total(arm, 'waits'):,.0f}"] if waits else []), against.runs(arm, "survival", -1),
                     against.runs(arm, "threat", 1), against.margins(arm)])
    return _table(["Way of playing", *(c[0] for c in COLUMNS), *(["Pulls waited for"] if waits else []), "Runs safer",
                   "Runs with more threat", "By the build's margins"], rows)


JUDGED = ("Survival cost (pools)", "Error between runs", "Threat (%)", "Error between runs", "Runs safer",
          "Runs with more threat", "Verdict", "Verdict between runs", "By the build's margins")


def _judged(against, arm):
    """An arm's cells under JUDGED."""
    out = []
    for key, places in (("survival", 2), ("threat", 1)):
        error = against.between(arm, key)
        out += [_pm(against.change(arm, key), places), "-" if error is None else f"{error:,.{places}f}"]
    return [*out, against.runs(arm, "survival", -1), against.runs(arm, "threat", 1), against.verdict(arm),
            against.verdict(arm, between=True), against.margins(arm)]


def mixed(a, b, part):
    """Per trial, totals `part` of the way from arm a's to arm b's."""
    return [{k: None if x[k] is None else (1 - part) * x[k] + part * y[k] for k in x}
            for x, y in zip(a, b, strict=True)]


def same_wait(arms, arm, points=FIXED):
    """(Against the fixed lines at the arm's own seconds of waiting, whether they reach that many). Between two lines
    their totals are mixed trial by trial, as if you drank to the one on some runs and to the other on the rest."""
    waits = {name: sum(rm.mean_of(played[name], "wait") for played in arms) for name in (*points, arm)}
    points = sorted(points, key=lambda name: waits[name])
    goal = min(waits[arm], waits[points[-1]])
    high = next(i for i, name in enumerate(points) if waits[name] >= goal)
    low = max(0, high - 1)
    span = waits[points[high]] - waits[points[low]]
    part = (goal - waits[points[low]]) / span if span else 1.0
    level = [{LEVEL_WAIT: mixed(played[points[low]], played[points[high]], part), arm: played[arm]} for played in arms]
    return Against(level, LEVEL_WAIT), waits[arm] <= waits[points[-1]]


def _change(against, arm):
    """An arm's survival cost and threat in words, with both verdicts."""
    cost, margins = against.change(arm, "survival"), against.margins(arm)
    text = f"threat by {_pm(against.change(arm, 'threat'), 1)}%"
    if cost[0] is not None:
        share = 100 * cost[0] / against.total(against.base, "survival")
        text = f"survival cost by {_pm(cost, 2)} pools ({share:+.1f}%) and {text}"
    return f"{text} ({against.verdict(arm)}" + (f"; {SAID[margins]})" if margins in SAID else ")")


def _cleared(against, arms, waits=False):
    """The arms that pass the build's margins, in words. waits: with the seconds they make each run wait."""
    passed = [arm for arm in arms if against.margins(arm) == PASSES]
    return len(passed), "; ".join(
        arm + (f" ({against.total(arm, 'wait') / len(against.arms):,.0f} s a run)" if waits else "") for arm in passed)


def _margins(against):
    """Which ways of playing would replace the panel's advice, by the margins the build chooses the orders with."""
    total = against.total(against.base, "survival")
    if total is None:
        return "- No pull has a modeled healer, so the build's margins can't be applied."
    count, names = _cleared(against, AT_ONCE)
    text = f"- Of the {len(AT_ONCE)} ways to play that make nobody wait, " + (
        f"{count} clear{'s' if count == 1 else ''} the margins by which the build changes the installed advice: {names}."
        if count else "none clears the margins by which the build changes the installed advice.")
    count, names = _cleared(against, pa.HINDSIGHT)
    text += " With every pull known in advance " + (
        f"{count} do{'es' if count == 1 else ''}: {names}." if count else "none does either.")
    count, names = _cleared(against, WAITING, waits=True)
    text += " Of those that make the group wait " + (
        f"{count} do{'es' if count == 1 else ''}: {names}." if count else "none does.")
    wide = f"{le.TOLERANCE:.0%}"
    return text + (f" The {against.base} gives way only to a challenger that is no less safe, and only if it costs over "
                   f"{wide} more than that one in survival, makes over {wide} less threat or, with both tied, deals "
                   f"over {wide} less damage. Survival costs within two standard errors or {TAKEN_TOLERANCE:.0%}, here "
                   f"{TAKEN_TOLERANCE * total:,.1f} pools, count as tied.")


def _seen(found, name, part):
    """What a hindsight arm gains on the dice that chose it: survival cost of every pull (0) or threat (1)."""
    return sum(r["seen"][name][part] for r in found["runs"])


def _short(found, against):
    """The answers in a few sentences."""
    runs, base = len(against.arms), mp.PANEL
    blind = Against(against.arms, pa.LEARNED)
    waits = [(arm, against.change(arm, "wait")[0]) for arm in (pa.drinking(pa.EXAMPLE), pa.learned(pa.EXAMPLE))]
    level, reached = same_wait(against.arms, pa.learned(pa.EXAMPLE))
    parts = [_pm(against.change(pa.LEARNED, part), 2) for part in pa.PARTS]
    return [_margins(against),
            f"- With every pull known in advance and no drinking, the plans the owner's rule picks change "
            f"{_change(against, HINDSIGHT_RULE)} against the {base}. The plans of least survival cost change that of "
            f"every pull, with or without a modeled healer, by {_pm(against.change(SAFEST, 'cost'), 2)} of "
            f"{against.total(base, 'cost'):,.1f} pools on the dice of the trials and by {_seen(found, SAFEST, 0):+,.2f} "
            "on those that chose them. The most a choice of plan can save lies between the two.",
            f"- Plans learned from earlier runs alone, without drinking, change {_change(against, pa.LEARNED)}. "
            f"{against.runs(pa.LEARNED, 'survival', -1)} of {runs} runs are safer and "
            f"{against.runs(pa.LEARNED, 'threat', 1)} have more threat."
            + ("" if parts[0] == "-" else f" The parts of the survival cost change by {parts[0]} pools for the healer's "
               f"mana, {parts[1]} for your lowest health, {parts[2]} for the melee on other players and {parts[3]} for "
               "deaths."),
            f"- The client hides your mana from the addon. One learned plan per kind of pull, whatever your mana, "
            f"changes {_change(against, pa.KIND)}. One for every pull changes {_change(against, pa.SINGLE)}. Against the "
            f"learned plans that read your mana, one per kind of pull changes {_change(blind, pa.KIND)}.",
            f"- Drinking only while you stand still anyway changes {_change(against, pa.FREE)}, and with the learned "
            f"plans {_change(against, pa.learned(0.0))}.",
            f"- Waiting to drink before pulls that would open under {pa.EXAMPLE:.0%}, with the {base}, changes "
            + ". With the learned plans it changes ".join(
                f"{_change(against, arm)} for {seconds:,.0f} s of waiting, {seconds / runs:,.0f} s a run"
                for arm, seconds in waits)
            + (f". Against the {base} with the same seconds of waiting the learned plans change "
               f"{_change(level, pa.learned(pa.EXAMPLE))}." if reached else
               f". No fixed line with the {base} waits as long as the learned plans.")]


def _ceiling(found, against):
    low = {arm: against.total(arm, "low") for arm in (mp.JOINED, mp.PANEL)}
    seen = [[name, _pm(against.change(name, "cost"), 2), f"{_seen(found, name, 0):+,.2f}",
             _pm(against.change(name, "threat"), 1), f"{_seen(found, name, 1) * against.scale('threat'):+.1f}"]
            for name in pa.HINDSIGHT]
    return ["## What choosing a plan can gain without drinking", "",
            "Each plan on every pull, and plans chosen for each pull with the whole run known. The hindsight plans "
            "were chosen on other dice than they are scored on. The last column is what the build would make of each "
            f"as a challenger of the {mp.PANEL}: it {PASSES}, ties, or is less safe or makes less threat.", "",
            *_arm_table(against, (ms.YOURS, mp.JOINED, mp.SWITCHES, *mp.PLANS[1:], *pa.HINDSIGHT)),
            f"Two rows are no plans of the panel's. The {mp.JOINED} is what the earlier whole-run studies replayed. It "
            "gives a pull the order of all the enemies that ever join it, so it casts Consecration before they are "
            f"there: it opens {low[mp.JOINED]:,.0f} pulls under 30% of maximum mana, and the {mp.PANEL} "
            f"{low[mp.PANEL]:,.0f}. The {mp.SWITCHES} changes to Sustain or Survival by your health and the group's "
            "threat, which the client hides from the panel in a dungeon, and knows the highest rank of Consecration "
            "alone.", "",
            "On the dice that chose them the hindsight plans gain more, since some were picked for their luck. This "
            "survival cost counts every pull, those without a modeled healer by damage taken and lowest health at the "
            "healer's rates:", "",
            *_table(["Chosen by", "Cost of every pull (pools)", "On the dice that chose", "Threat (%)",
                     "On the dice that chose"], seen)]


def _parts(against):
    """Which terms of the survival cost change."""
    if against.total(against.base, "survival") is None:
        return ["## Where the change in survival cost comes from", "",
                "No pull has a modeled healer, so there is no survival cost to split.", ""]
    keys = ("survival", "net", *pa.PARTS, "rest")
    own = [f"{mp.PANEL} (its totals)", *(f"{against.total(mp.PANEL, key):,.2f}" for key in keys), ""]
    rows = [[arm, *(_pm(against.change(arm, key), 2) for key in keys),
             "-" if against.between(arm, "rest") is None else f"{against.between(arm, 'rest'):,.2f}"] for arm in SPLIT]
    return ["## Where the change in survival cost comes from", "",
            "The survival cost adds the healer's mana, your lowest health, the melee on other players and "
            f"{le.DEATH_COST:g} pools for each death (pipeline/survival_cost.py), here in healer pools. A single death "
            "more or less in the trials can outweigh what a plan changes, so the last two columns leave deaths out.", "",
            *_table(["Way of playing", "Survival cost", "With the hits you'd take instead", "Healer's mana",
                     "Lowest health", "Melee on others", "Deaths", "All but deaths", "Its error between runs"],
                    [own, *rows]),
            "A recorded pull keeps its length, its enemies and their swings at you, so more threat spares you no hit. "
            "It shortens the time in which another player's recorded damage passes 110% of your threat on an enemy, "
            "and the model counts that enemy's melee against the other player for just that time. With four enemies "
            "Consecration is threat on all of them at once. The logs can't confirm this effect of a plan: "
            "research/docs/run-planner.md says what they show.", "",
            "An enemy that your threat brings back hits you, and the survival cost doesn't count that, because the "
            f"model lets it hit you all along. In the logs a swing at you takes {MOVED:.0%} of what one at another "
            "player takes (loose.moved in config/facts.yaml). The second column counts it, which leaves "
            f"{1 - MOVED:.0%} of the change in the melee on others. The build's choice of orders doesn't count it "
            "either, so the verdicts keep to the first.", ""]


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


def _policy(found, against):
    pulls = sum(r["pulls"] for r in found["runs"])
    other = sum(count for r in found["runs"] for plan, count in r["chosen"][pa.LEARNED]["pulls"].items()
                if plan != mp.PANEL)
    ahead = found["next_run"]
    shown = (("Without drinking", pa.LEARNED), (f"Waiting to {pa.EXAMPLE:.0%}", pa.learned(pa.EXAMPLE)),
             ("Whatever your mana", pa.KIND), (f"Whatever your mana, waiting to {pa.EXAMPLE:.0%}",
                                                pa.way(pa.KIND, pa.EXAMPLE)))
    return ["## Plans learned from earlier runs", "",
            f"Each run plays plans learned from the runs that ended before it, against the {mp.PANEL}. The error "
            "between runs takes the runs as the sample, so its verdict is about the average run and not about each "
            "one. The other error takes the trials. Without drinking the learned plans change the play in "
            f"{other:,.0f} of {pulls:,} pulls.", "",
            *_table(["Way of playing", *JUDGED],
                    [[arm, *_judged(against, arm)] for arm in (pa.LEARNED, pa.recast(pa.LEARNED), pa.learned(0.0))]),
            "The client hides your mana from the addon, which could only have a cue drawn above or below a share of "
            "it. Such a cue follows the mana you have at each cast, so the second row plays the same plans that way.",
            "", *_blind(found, against),
            f"What each would play in a run that starts now at level {found['now']['level']}, by the mana the pull "
            "opens with:", "",
            *_table(["The coming pull", *(head for head, _ in shown)],
                    [[kind, *(spans(ahead[arm]["plans"][kind]) if kind in ahead[arm]["plans"] else ahead[arm]["default"]
                              for _, arm in shown)] for kind in mv.KINDS]),
            "One plan for every pull would be: " + "; ".join(
                f"{ahead[pa.way(pa.SINGLE, line)]['default']} ({'without drinking' if line is None else pa.drinking(line)})"
                for line in pa.DRINKS) + ".", "",
            "The line the learned plans would wait for when a second of waiting may cost at most so many healer "
            "pools:", "",
            *_table(["Pools a second", *mv.KINDS],
                    [[f"{price:g}", *(f"{ahead[pa.priced(price)]['lines'].get(kind, 0.0):.0%}" for kind in mv.KINDS)]
                     for price in pa.PRICES])]


def _blind(found, against):
    """The learned ways that ignore your mana, against the panel's advice and the learned plans that drink alike."""
    ways = [(name, line) for line in pa.DRINKS for name in pa.BLIND]
    alike = [[pa.way(name, line), pa.way(pa.LEARNED, line),
              *_judged(Against(against.arms, pa.way(pa.LEARNED, line)), pa.way(name, line))] for name, line in ways]
    picked = Counter(r["chosen"][pa.SINGLE]["default"] for r in found["runs"] if r["prior"])
    return ["### Plans that ignore your mana", "",
            "One plan per kind of pull or one for every pull, the same at every level of mana, is what the panel can "
            "show without reading it. Both are learned from the earlier runs alone, each candidate by what playing it "
            f"through them costs in all. Against the {mp.PANEL}:", "",
            *_table(["Way of playing", *JUDGED], [[pa.way(*way), *_judged(against, pa.way(*way))] for way in ways]),
            "Against the learned plans that read your mana and drink alike:", "",
            *_table(["Way of playing", "Against", *JUDGED], alike),
            *([f"The plan for every pull, without drinking, was {_listed(picked)}.", ""] if picked else [])]


def _listed(counts):
    return ", ".join(f"{name} in {n} run{'s' if n > 1 else ''}" for name, n in counts.most_common())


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


def _drinking(found, against):
    others = (*(pa.learned(line) for line in pa.LINES), pa.recast(pa.learned(pa.EXAMPLE)),
              *(pa.way(name, line) for name in pa.BLIND for line in pa.DRINKS if line is not None),
              *(pa.priced(p) for p in pa.PRICES), *(pa.foreseen(p) for p in pa.PRICES))
    level = []
    for arm in others:
        same, reached = same_wait(against.arms, arm)
        level.append([arm, f"{against.change(arm, 'wait')[0]:,.0f}" + ("" if reached else " (more than any line)"),
                      *_judged(same, arm)])
    return ["## Drinking", "", _standing(found) + " Every way below drinks through those seconds first and then makes "
            "the group wait. A line is the share of maximum mana the pull then opens with at least. Lines at a price "
            "differ by kind of pull and wait while a second saves that many healer pools. The hindsight ones know the "
            "whole run.", "", *_arm_table(against, (*FIXED, *others), waits=True),
            f"The same ways against the {mp.PANEL} with {LEVEL_WAIT}, which asks what the plans add to the drinking:",
            "", *_table(["Way of playing", "Seconds waited", *JUDGED], level)]


def _by_run(found, against):
    lines = ["## Run by run", "", f"Each run against the {mp.PANEL}.", ""]
    for arm in DETAIL:
        rows = []
        for r in found["runs"]:
            alone = Against([r["played"]], mp.PANEL)
            rows.append([f"{r['zone']} {r['session']}", r["pulls"], r["prior"],
                         *(_pm(alone.change(arm, key), places) for _, key, places in COLUMNS)])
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
    against = Against([r["played"] for r in runs], mp.PANEL)
    healed = sum(r["healer"] for r in runs)
    first = sum(not r["prior"] for r in runs)
    lines = ["# Mana over whole runs", "",
             f"{len(runs)} runs with {sum(r['pulls'] for r in runs):,} pulls, trials of each: {found['trials']}. Every "
             "way of playing meets the same dice, and mana carries from pull to pull. Differences are summed over the "
             "runs, ± two standard errors over the trials. Survival cost is in healer pools, lower is better, and "
             f"covers the {healed:,} pulls with a modeled healer. The plans' tables use {found['dice']} dice a pull of "
             "their own. "
             f"Runs with no earlier run to learn from: {first}. They play the {mp.PANEL}. "
             "Spells and tooltips are those of snapshot #{snapshot} of {date}, taken at level {level}."
             .format(**found["now"]), "",
             f"Everything is compared with the {mp.PANEL}: what the rotation panel shows in a dungeon, where the client "
             "hides your health, your mana and the enemies' IDs. It keeps to the Threat order of the enemies fighting "
             "you at the moment, shows the rank of Consecration that it can tell you can pay for, and calls for Seal of "
             "Wisdom when you can't pay for Holy Shield, or against one enemy for Consecration.", *left, "",
             "## In short", "", *_short(found, against), "", *_ceiling(found, against), *_parts(against),
             *_worth(found), *_policy(found, against), *_drinking(found, against), *_by_run(found, against)]
    return "\n".join(lines).rstrip() + "\n"
