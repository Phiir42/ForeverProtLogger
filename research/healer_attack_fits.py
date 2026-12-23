"""Score rules for when an enemy turns to the healer, and write the report of research/healer_attacks.py.

Every rule is a logistic regression on a few columns, so the rules differ only in what they know. Each swing is
predicted by the rule fitted without that swing's run. Intervals draw whole runs, because the swings of one pull share
its causes.
"""
import math
import statistics
from collections import Counter, defaultdict

import numpy as np

from model import pull_rules
from pipeline import healer_observations
from research import healer_attacks

# Threat added to both sides of the ratio. The client showed 3 to 19 threat for you where the log had none yet
# (19 December 2026), and 20 to 40 fitted the five development logs best.
OFFSET = 20.0
SIZES = (2, 5, healer_observations.LARGE_PULL)      # the smallest pack of each group after single enemies
SIZE_NAMES = ("1", "2-4", f"5-{healer_observations.LARGE_PULL - 1}", f"{healer_observations.LARGE_PULL}+")
JOINED_S = (1, 2, 5, 10, 20, 40)
# The client's own thresholds: its raw threat percentage over the scaled one was 1.1 in 151 readings and 1.3 in 36
# (Sunken Temple, 19 December 2026).
MELEE_SWITCH, RANGED_SWITCH = 1.1, 1.3
RATIOS = (0.5, 1.0, MELEE_SWITCH, RANGED_SWITCH, 2.0, 4.0)
RATIO_NAMES = ("below 0.5", "0.5 to 1", "1 to 1.1", "1.1 to 1.3", "1.3 to 2", "2 to 4", "4 or more")
HEAL_GRID = (0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.75, 1.0, 1.5)
DAMAGE_GRID = (0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0)
RIDGE = 1.0             # pull of each weight toward 0, so that a band without events keeps a finite one (a judgement)
MISSING = 0.2           # moments with less of your health missing say little about a withheld heal (a judgement)
CALM = 0.3              # the healer missing less than this heals you as often as at full health (five development logs)
OWN_RATE = 10           # expected heals after which a run's own calm rate counts as much as every run's (a judgement)
DRAWS, SEED = 2000, 0
THREAT, PACK, JOINED = "Threat ratio", "Pack size", "Seconds since it joined"
HEALS_ONLY = "Threat ratio, healer's heals only"
ON_YOU = "Threat ratio, heals on you only"       # what the simulator's healer does
ABOVE = "Healer above 110% of its target"


class Table:
    """Swings as arrays by field name, with numbers for the run, pull and enemy of each. A run is known when a known
    log holds a part of it."""

    def __init__(self, scans, keep):
        rows, run, pull, enemy = [], [], [], []
        numbers = healer_attacks.run_numbers(scans)
        for s, scanned in enumerate(scans):
            for row in scanned.swings:
                if keep(row):
                    rows.append(row)
                    run.append(numbers[s, scanned.fights[row.pull].run])
                    pull.append((s, row.pull))
                    enemy.append((s, row.pull, row.enemy))
        known = {n for (s, _), n in numbers.items() if scans[s].known}
        self.column = {name: np.array([getattr(row, name) for row in rows])
                       for name in healer_attacks.Swing._fields}
        self.runs, self.run = _numbers(run)
        self.pulls, self.pull = _numbers(pull)
        self.enemies, self.enemy = _numbers(enemy)
        self.known = np.array([n in known for n in run], bool)
        self.at_healer = self.column["target"] == "healer"
        self.first = np.array([row.last is None for row in rows], bool)

    def __getitem__(self, name):
        return self.column[name]

    def __len__(self):
        return len(self.first)


def _numbers(keys):
    order = {key: n for n, key in enumerate(dict.fromkeys(keys))}
    return list(order), np.array([order[key] for key in keys], int)


def bands(values, edges):
    """A yes or no column for each band after the first."""
    band = np.digitize(values, edges)
    return [band == k for k in range(1, len(edges) + 1)]


def healer_threat(t, heal=pull_rules.HEAL_THREAT, damage=1.0, heals=("heals", "early")):
    return heal * sum(t[name] for name in heals) + damage * t["damage"]


def log_ratio(healer, target):
    return np.log((healer + OFFSET) / (target + OFFSET))


def ratio(t, **coefficients):
    """The logarithm of the healer's threat over that of the enemy's current target."""
    return log_ratio(healer_threat(t, **coefficients), t["current"])


RULES = {
    "One rate": lambda t: [],
    PACK: lambda t: bands(t["size"], SIZES),
    JOINED: lambda t: bands(t["since"], JOINED_S),
    "First swing, and whether you had hit it": lambda t: [t.first, t["hit"], t.first & t["hit"]],
    ABOVE: lambda t: [t.first, ratio(t) >= math.log(MELEE_SWITCH)],
    "Healer above 130% of its target": lambda t: [t.first, ratio(t) >= math.log(RANGED_SWITCH)],
    THREAT: lambda t: [t.first, ratio(t)],
    HEALS_ONLY: lambda t: [t.first, ratio(t, damage=0)],
    ON_YOU: lambda t: [t.first, ratio(t, damage=0, heals=("on_you", "early_on_you"))],
    "Threat ratio and pack size": lambda t: [t.first, ratio(t), *bands(t["size"], SIZES)],
    "Threat ratio, and whether it has mana": lambda t: [t.first, ratio(t), t["mana"]],
    "Threat ratio, and whether you had hit it": lambda t: [t.first, ratio(t), t["hit"]],
}


def design(columns, n):
    return np.column_stack([np.ones(n), *columns]).astype(float)


def chance(x, w):
    return 1 / (1 + np.exp(-np.clip(x @ w, -30, 30)))


def fit(x, y, start=None):
    """Weights of a logistic regression, by Newton steps."""
    w = np.zeros(x.shape[1]) if start is None else start.copy()
    ridge = np.full(len(w), RIDGE)
    ridge[0] = 1e-3         # the intercept is free, but finite when nothing happened
    for _ in range(100):
        p = chance(x, w)
        step = np.linalg.solve((x * (p * (1 - p))[:, None]).T @ x + np.diag(ridge), x.T @ (y - p) - ridge * w)
        w = w + np.clip(step, -2, 2)
        if abs(step).max() < 1e-8:
            break
    return w


def held_out(x, y, run):
    """Each row's chance from the fit without its run, the weights on every row and those of each such fit."""
    full = fit(x, y)
    p, left_out = np.empty(len(y)), []
    for r in np.unique(run):
        out = run == r
        left_out.append(fit(x[~out], y[~out], full))
        p[out] = chance(x[out], left_out[-1])
    return p, full, np.array(left_out)


def jackknife(left_out):
    """Standard errors of the weights from the fits that each leave out one run."""
    n = len(left_out)
    return np.sqrt((n - 1) / n * ((left_out - left_out.mean(axis=0)) ** 2).sum(axis=0))


def log_loss(p, y):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -np.where(y, np.log(p), np.log(1 - p))


def auc(p, y):
    """How often a row that turned has a higher chance than one that didn't. Ties count half, also between products of
    the same chances in another order, which differ by rounding."""
    _, inverse, count = np.unique(np.round(p, 12), return_inverse=True, return_counts=True)
    rank = (np.cumsum(count) - (count - 1) / 2)[inverse]
    yes = int(y.sum())
    no = len(y) - yes
    return (rank[y].sum() - yes * (yes + 1) / 2) / (yes * no) if yes and no else math.nan


def any_of(p, group):
    """The chance of at least one in each group."""
    return 1 - np.exp(np.bincount(group, np.log1p(-np.clip(p, 0, 1 - 1e-9))))


def interval(parts, statistic):
    """The middle 95% of a statistic of summed rows when whole runs are drawn again. parts: one row for each run."""
    parts = np.asarray(parts, float)
    rng = np.random.default_rng(SEED)
    values = [statistic(parts[draw].sum(axis=0)) for draw in rng.integers(0, len(parts), (DRAWS, len(parts)))]
    values = [v for v in values if not math.isnan(v)]
    return tuple(np.percentile(values, (2.5, 97.5))) if values else (math.nan, math.nan)


def by_run(values, run, n):
    return np.bincount(run, values, n)


def markdown(head, rows):
    """The lines of a Markdown table and an empty one."""
    return ["| " + " | ".join(str(cell) for cell in head) + " |", "| --- |" + " ---: |" * (len(head) - 1),
            *("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows), ""]


def _share(part, whole):
    return f"{part / whole:.1%}" if whole else "n/a"


def _span(low_high, digits=2):
    return " to ".join(f"{v:.{digits}f}" for v in low_high)


def score_rows(t, chances, keep):
    """The rule comparison's rows on the kept swings, and each rule's log loss in every swing."""
    out, losses = [], {}
    y = t.at_healer
    pulls = np.zeros(len(t.pulls), bool)
    pulls[t.pull[keep]] = True
    enemies = np.zeros(len(t.enemies), bool)
    enemies[t.enemy[keep]] = True
    pull_y, enemy_y = np.bincount(t.pull, y) > 0, np.bincount(t.enemy, y) > 0
    for name, p in chances.items():
        losses[name] = np.where(keep, log_loss(p, y), 0)
        cells = [f"{losses[name].sum():.1f}", f"{auc(p[keep], y[keep]):.3f}"]
        for group, among, happened in ((t.enemy, enemies, enemy_y), (t.pull, pulls, pull_y)):
            q = any_of(p, group)[among]
            cells += [f"{log_loss(q, happened[among]).sum():.1f}", f"{auc(q, happened[among]):.3f}"]
        out.append([name, *cells])
    return out, losses


def pull_runs(t):
    run = np.zeros(len(t.pulls), int)
    run[t.pull] = t.run
    return run


def present_rule(t, sizes, known=None):
    """Each pull's chance that any enemy turns in the simulator's present form, one rate for each of two pack sizes,
    fitted without the pull's run or on the known pulls."""
    y = np.bincount(t.pull, t.at_healer) > 0
    x = design(bands(sizes, SIZES[-1:]), len(y))
    return held_out(x, y, pull_runs(t))[0] if known is None else chance(x, fit(x[known], y[known]))


def comparison(t, chances, keep, present):
    """The table of rules on the kept swings and how far the threat ratio beats the rates. present: present_rule."""
    rows, losses = score_rows(t, chances, keep)
    pulls = np.unique(t.pull[keep])
    y = (np.bincount(t.pull, t.at_healer) > 0)[pulls]
    rows.append(["One rate per pull, two pack sizes (present form)", "", "", "", "",
                 f"{log_loss(present[pulls], y).sum():.1f}", f"{auc(present[pulls], y):.3f}"])
    lines = markdown(("Rule", "Swing log loss", "AUC", "Enemy log loss", "AUC", "Pull log loss", "AUC"), rows)
    used = np.unique(t.run[keep])

    def line(name, other, gain):
        return (f"- {name} against {other}: log loss lower by {gain.sum():.1f} ({_span(interval(gain, float), 1)}), "
                f"lower in {(gain > 0).sum()} of {len(gain)} runs.")
    for other in (PACK, JOINED, "First swing, and whether you had hit it"):
        lines.append(line(THREAT, other.lower(), by_run(losses[other] - losses[THREAT], t.run, len(t.runs))[used]))
    for name in (THREAT, ON_YOU):
        gain = log_loss(present[pulls], y) - log_loss(any_of(chances[name], t.pull)[pulls], y)
        lines.append(line(name, "the present form on whether any enemy turned in a pull",
                          by_run(gain, pull_runs(t)[pulls], len(t.runs))[used]))
    return [*lines, ""]


def rules_section(t, sizes):
    """Every rule on the runs it was not fitted on, then fitted on the known logs and scored on the others. Returns the
    lines and the held-out chances."""
    y, chances, weights = t.at_healer, {}, {}
    for name, columns in RULES.items():
        p, full, left_out = held_out(design(columns(t), len(t)), y, t.run)
        chances[name], weights[name] = p, (full, jackknife(left_out))
    everything = np.ones(len(t), bool)
    lines = ["## Which rule predicts an enemy turning to the healer?", "",
             f"{len(t):,} swings by {len(t.enemies):,} enemies whose previous swing was not at the healer. "
             f"{int(y.sum())} were at the healer. Each run is predicted without itself.", "",
             *comparison(t, chances, everything, present_rule(t, sizes))]
    if t.known.any() and not t.known.all():
        new = ~t.known
        fitted = {}
        for name, columns in RULES.items():
            x = design(columns(t), len(t))
            fitted[name] = chance(x, fit(x[t.known], y[t.known]))
        old_pulls = np.zeros(len(t.pulls), bool)
        old_pulls[t.pull[t.known]] = True
        lines += ["### Fitted on the known logs, scored on the others", "",
                  f"{int(new.sum()):,} swings in {len(np.unique(t.run[new]))} runs, {int(y[new].sum())} at the healer.",
                  "", *comparison(t, fitted, new, present_rule(t, sizes, old_pulls))]
    lines += ["### Weights on all logs", "",
              "Logarithm of the odds, with the standard error from leaving out each run in brackets.", ""]
    lines += markdown(("Rule", "Intercept", "First swing", "Log ratio, or above 110%"), [
        [name, *(f"{w:.3f} ({e:.3f})" for w, e in zip(*weights[name]))]
        for name in (THREAT, HEALS_ONLY, ON_YOU, ABOVE)])
    return lines, chances


def ratio_band(t):
    return np.digitize(ratio(t), np.log(RATIOS))


def ratio_section(t, chances):
    """Turns by the healer's threat against the current target's, for first and later swings."""
    band = ratio_band(t)
    lines = ["## Turns by threat ratio", ""]
    simple = (THREAT, HEALS_ONLY, ON_YOU)
    for title, among in (("First swing", t.first), ("Later swing", ~t.first)):
        rows = []
        for k, name in enumerate(RATIO_NAMES):
            m = among & (band == k)
            turned = int(t.at_healer[m].sum())
            rows.append([name, int(m.sum()), turned, _share(turned, m.sum()),
                         *(f"{chances[rule][m].sum():.1f}" for rule in simple)])
        rows.append(["AUC", "", "", "", *(f"{auc(chances[rule][among], t.at_healer[among]):.3f}" for rule in simple)])
        lines += markdown((title, "Swings", "At the healer", "Share", "Predicted", "From heals only",
                         "From heals on you"), rows)
    return lines


def group_section(t, chances, labels, title, names):
    """Turns by a label of each pull, against the held-out predictions."""
    y = t.at_healer
    any_y = np.bincount(t.pull, y) > 0
    rows = []
    for name in names:
        pulls = np.array([label == name for label in labels])
        m = pulls[t.pull]
        rows.append([name, int(pulls.sum()), len(np.unique(t.enemy[m])), int(y[m].sum()),
                     *(f"{chances[rule][m].sum():.1f}" for rule in (THREAT, ON_YOU)), int(any_y[pulls].sum()),
                     *(f"{any_of(chances[rule], t.pull)[pulls].sum():.1f}" for rule in (THREAT, ON_YOU))])
    return markdown((title, "Pulls", "Enemies", "Turns", "Predicted", "From heals on you", "Pulls with a turn",
                   "Predicted", "From heals on you"), rows)


def coefficient_section(t, stays):
    """The log loss of turning to the healer and of staying there for each coefficient of the healer's threat."""
    lines = ["## Threat per point of the healer's healing and damage", "",
             "Log loss of the turns and of the next swing after one at the healer. Lower fits better.", ""]
    runs = {key: n for n, key in enumerate(dict.fromkeys([*t.runs, *stays.runs]))}
    for title, grid, columns in (
            ("Effective healing", HEAL_GRID, lambda s, c: ratio(s, heal=c)),
            ("Damage", DAMAGE_GRID, lambda s, c: ratio(s, damage=c))):
        parts = np.zeros((len(runs), len(grid)))
        for k, c in enumerate(grid):
            for s, more in ((t, [t.first]), (stays, [])):
                x = design([*more, columns(s, c)], len(s))
                place = np.array([runs[key] for key in s.runs], int)[s.run]
                parts[:, k] += by_run(log_loss(chance(x, fit(x, s.at_healer)), s.at_healer), place, len(runs))
        total = parts.sum(axis=0)
        low, high = interval(parts, lambda sums, grid=grid: grid[int(np.argmin(sums))])
        lines += markdown((title, *grid), [["Log loss", *(f"{v:.1f}" for v in total)]])
        lines += [f"Best {grid[int(np.argmin(total))]}. The best value lies from {low:g} to {high:g} in 95% of the "
                  "draws of whole runs.", ""]
    return lines


def return_section(scans, stays):
    """The next swing of an enemy on someone else, by what you did to it, and of one on the healer, by threat."""
    numbers = healer_attacks.run_numbers(scans)
    rows = [(numbers[s, scanned.fights[row.pull].run], row) for s, scanned in enumerate(scans) for row in scanned.swings
            if not row.cast and row.last not in (None, "you")]
    runs, place = _numbers([n for n, _ in rows])
    after = defaultdict(lambda: np.zeros((len(runs), 2)))      # swings at you and all, by run
    for run, (_, row) in zip(place, rows):
        after["Judgement of Fury reached it" if row.judged else "You had hit it, no judgement since" if row.hit
              else "You had not hit it"][run] += row.target == "you", 1
    stay = defaultdict(Counter)
    for band, target in zip(ratio_band(stays).tolist(), stays["target"].tolist()):
        stay[band][target] += 1
    return ["## What brings an enemy back", "",
            *markdown(("Enemy on someone else", "Next swings", "At you", "Share", "95%"), [
                [name, f"{n:.0f}", f"{at_you:.0f}", _share(at_you, n), " to ".join(f"{v:.1%}" for v in interval(
                    parts, lambda sums: sums[0] / sums[1] if sums[1] else math.nan))]
                for name, parts in sorted(after.items()) for at_you, n in [parts.sum(axis=0)]]),
            *markdown(("Enemy on the healer, the healer's threat over the highest other", "Next swings", "Healer",
                       "You", "Others"), [[RATIO_NAMES[k], n.total(), n["healer"], n["you"], n["other"]]
                                          for k, n in sorted(stay.items())])]


def caster_section(scans, t):
    """Whether the rule fitted on swings also predicts the spells of enemies that never swing."""
    spells = Table(scans, lambda row: row.cast and row.last != "healer")
    if not len(spells):
        return ["No enemy fought with direct spells alone.", ""]
    x = design(RULES[THREAT](t), len(t))
    p = chance(design(RULES[THREAT](spells), len(spells)), fit(x, t.at_healer))
    return [f"{len(spells.enemies)} enemies never swung and hit one member with {len(spells)} direct spells while not "
            f"on the healer. {int(spells.at_healer.sum())} hit the healer, {p.sum():.1f} by the rule fitted on swings "
            f"(AUC {auc(p, spells.at_healer):.3f}).", ""]


def _size(n):
    return SIZE_NAMES[int(np.digitize(n, SIZES))]


def damage_section(scans):
    """Enemy damage to the healer by source, and what the pulls that count as attacked consist of."""
    fights = [fight for s in scans for fight in s.fights.values()]
    kinds = ("swing", "spell", "other", "unseen", "area")
    names = ("Swings", "Spells of enemies on the healer", "Spells of enemies on others", "Spells before any swing",
             "Area spells")

    def row(name, among):
        dealt = sum((fight.dealt for fight in among), Counter())
        held = sum((fight.held for fight in among), Counter())
        return [name, len(among), *(f"{dealt[kind]:.2f}" for kind in kinds),
                f"{held[1]:.0f}", f"{sum(v for k, v in held.items() if k >= 2):.0f}",
                sum(any(k >= 2 for k in fight.held) for fight in among),
                sum(fight.healer_died for fight in among), sum(fight.healer_first for fight in among),
                sum(fight.died for fight in among)]
    limit = healer_observations.HEALER_ATTACKED
    head = ("Pulls", "Count", *names, "Seconds with one on the healer", "With two or more", "Pulls with two or more",
            "Healer died", "Before you", "You died")
    attacked = [fight for fight in fights if fight.dealt.total() >= limit]
    onto = [fight for fight in attacked if fight.dealt["swing"] + fight.dealt["spell"] >= fight.dealt.total() / 2]
    rows = [row(name, [fight for fight in fights if _size(fight.size) == name]) for name in SIZE_NAMES]
    rows += [row("All", fights), row("The healer died", [fight for fight in fights if fight.healer_died]),
             row("You died", [fight for fight in fights if fight.died])]
    rows += [row(f"Attacked, {name}", [fight for fight in attacked if _size(fight.size) == name])
             for name in SIZE_NAMES]
    rows += [row("Attacked, half or more from enemies on the healer", onto)]
    return ["## Damage to the healer", "", "In multiples of your maximum health. A pull counts as attacked from "
            f"{limit} on, as in the healer model.", "", *markdown(head, rows)]


def calm(m):
    """No enemy on the healer, who is not hurt."""
    return not (m.dead or m.on or m.recent) and m.healer_missing < CALM


def expected_heals(scans):
    """(moment, scan, run over all scans, heals on you to expect) for each moment with MISSING of your health missing:
    the rate of calm moments at the same missing health, moved toward the run's own healer by OWN_RATE."""
    numbers = healer_attacks.run_numbers(scans)
    rows = [(m, s, numbers[s, scanned.fights[m.pull].run]) for s, scanned in enumerate(scans) for m in scanned.moments
            if m.missing >= MISSING]
    usual = defaultdict(Counter)
    for m, *_ in rows:
        if calm(m):
            usual[min(int(m.missing * 10), 7)][m.heal == "you"] += 1
    rate = {band: n[True] / n.total() for band, n in usual.items()}

    def expected(m):
        return rate.get(min(int(m.missing * 10), 7), 0)
    own = defaultdict(lambda: np.full(2, float(OWN_RATE)))
    for m, _, run in rows:
        if calm(m):
            own[run] += m.heal == "you", expected(m)
    return [(m, s, run, expected(m) * own[run][0] / own[run][1]) for m, s, run in rows]


def heal_section(scans):
    """Heals on you that started within START_S, against those of the run's healer when unhurt and alone at the same
    missing health."""
    rows, keys = [], {}
    for m, s, run, expected in expected_heals(scans):
        attacked = scans[s].fights[m.pull].dealt.total() >= healer_observations.HEALER_ATTACKED
        rows.append((m, s, keys.setdefault(run, len(keys)), attacked, expected))
    groups = [("No enemy on the healer, unhurt", lambda m, a: calm(m)),
              ("Healer dead", lambda m, a: m.dead)]
    groups += [(f"{k}{'+' if k == 3 else ''} on the healer", lambda m, a, k=k: not m.dead and min(m.on, 3) == k)
               for k in range(4)]
    edges = (0, 0.05, 0.1, 0.2, 0.4, math.inf)
    groups += [(f"Damage to the healer in {healer_attacks.RECENT_S:.0f} s, "
                f"{f'{low:g} to {high:g}' if high < math.inf else f'over {low:g}'} of your health",
                lambda m, a, low=low, high=high: not m.dead and low < m.recent <= high)
               for low, high in zip(edges, edges[1:])]
    edges = (0, 0.3, 0.5, 0.7, 1.01)
    groups += [(f"Healer missing {low:.0%} to {min(high, 1):.0%} of the healer's own health",
                lambda m, a, low=low, high=high: not m.dead and low <= m.healer_missing < high)
               for low, high in zip(edges, edges[1:])]
    groups += [("Attacked pulls, enemy on the healer", lambda m, a: a and not m.dead and m.on > 0),
               ("Attacked pulls, no enemy on the healer", lambda m, a: a and not m.dead and not m.on)]
    out = []
    for name, among in groups:
        parts = np.zeros((len(keys), 2))
        pulls, n, healed = set(), 0, Counter()
        for m, s, run, attacked, expected in rows:
            if among(m, attacked):
                parts[run] += m.heal == "you", expected
                pulls.add((s, m.pull))
                n += 1
                healed[m.heal] += 1
        got, usually = parts.sum(axis=0)
        span = interval(parts, lambda sums: sums[0] / sums[1] if sums[1] else math.nan) if n else (math.nan,) * 2
        out.append([name, len(pulls), n, int(got), f"{usually:.1f}", f"{got / usually:.2f}" if usually else "n/a",
                    _span(span) if n else "n/a", healed["self"], healed["other"]])
    lines = ["## Does the healer still heal you?", "",
             f"Half seconds in which the healer could start a cast and you missed {MISSING:.0%} of your health or "
             "more.", "", *markdown(("The healer's state", "Pulls", "Moments", "Heals on you", "Expected", "Ratio",
                                     "95%", "On the healer", "On others"), out)]
    casts = defaultdict(list)
    for s in scans:
        for fight in s.fights.values():
            for hits, seconds in fight.casts:
                casts[min(hits, 3)].append(seconds)
    return [*lines, *markdown(("Hits on the healer during a direct heal's cast", "Heals", "Median seconds"), [
        [f"{hits}{'+' if hits == 3 else ''}", len(v), f"{statistics.median(v):.2f}"]
        for hits, v in sorted(casts.items())])]


def constants_section(scans):
    """The simulator's constants for an attacked healer beside the same counts on these logs (fact healer.attacked)."""
    large, numbers = healer_observations.LARGE_PULL, healer_attacks.run_numbers(scans)
    parts = defaultdict(Counter)
    for s, scanned in enumerate(scans):
        for fight in scanned.fights.values():
            attacked, counts = fight.dealt.total() >= healer_observations.HEALER_ATTACKED, parts[numbers[s, fight.run]]
            if fight.healed:
                counts.update({(fight.size >= large, "pulls"): 1, (fight.size >= large, "attacked"): int(attacked)})
            counts.update({(attacked, kind): n for kind, n in fight.low.items()})

    def over(a, b):
        return a / b if b else math.nan

    def share(v):
        return over(v[0], v[1])

    def ratio_of_shares(v):
        return over(share(v), share(v[2:]))
    rows = []
    for name, columns, statistic, constant, form in (
            (f"Attacked pulls below {large} attackers", ((False, "attacked"), (False, "pulls")), share,
             healer_observations.ATTACKED_CHANCE[0][1], ".2%"),
            (f"Attacked pulls from {large} attackers", ((True, "attacked"), (True, "pulls")), share,
             healer_observations.ATTACKED_CHANCE[1][1], ".2%"),
            ("Half seconds followed by a heal on you, attacked pulls against the others",
             ((True, "answered"), (True, "all"), (False, "answered"), (False, "all")), ratio_of_shares,
             healer_observations.ATTACKED_SHARE, ".2f")):
        counts = np.array([[of[column] for column in columns] for of in parts.values()], float)
        total, (low, high) = counts.sum(axis=0), interval(counts, statistic)
        known = not math.isnan(statistic(total))
        rows.append([name, " against ".join(f"{a:,.0f} of {b:,.0f}" for a, b in zip(total[::2], total[1::2])),
                     f"{statistic(total):{form}}" if known else "n/a",
                     f"{low:{form}} to {high:{form}}" if known else "n/a", f"{constant:{form}}",
                     "n/a" if not known else "yes" if low <= constant <= high else "no"])
    return ["## The simulator's constants for an attacked healer", "",
            "Counted as in the facts register (healer.attacked): pulls in which a member healed you, and half seconds "
            f"in which you missed {healer_attacks.LOW_HEALTH:.0%} of your health or more.", "",
            *markdown(("Measure", "Counts", "These logs", "95%", "Simulator", "Inside"), rows)]


def tables(scans):
    """The swings of enemies that were not on the healer and those of enemies that were, or None when they are too few
    to fit a rule and leave a run out."""
    t = Table(scans, lambda row: not row.cast and row.last != "healer")
    stays = Table(scans, lambda row: not row.cast and row.last == "healer")
    return (t, stays) if len(t.runs) > 1 and t.at_healer.any() and len(stays) else None


def report(scans, refused=0):
    """The Markdown report of the scans, with no player, creature or log name."""
    rows, counted, numbers = [], set(), healer_attacks.run_numbers(scans)
    for name, known in (("Known", True), ("Others", False)):
        among = [s for s in scans if s.known == known]
        used = {numbers[s, fight.run] for s, scanned in enumerate(scans) if scanned.known == known
                for fight in scanned.fights.values()} - counted
        counted |= used
        rows.append([name, len(among), len(used), sum(s.pulls for s in among), sum(s.outside for s in among),
                     sum(s.alone for s in among), sum(len(s.fights) for s in among),
                     sum(len(s.swings) for s in among)])
    lines = ["# Enemies that turn to the healer", "",
             *markdown(("Logs", "Files", "Runs", "Pulls", "Outside a dungeon", "No healer", "Used", "Swings"), rows)]
    if refused:
        lines += [f"{refused} files are not advanced combat logs.", ""]
    found = tables(scans)
    if found is None:
        return "\n".join([*lines, "Too few swings at the healer to compare rules: they need two runs."])
    t, stays = found
    sizes = [scans[s].fights[n].size for s, n in t.pulls]
    section, chances = rules_section(t, sizes)
    places = [scans[s].runs[scans[s].fights[n].run].zone for s, n in t.pulls]
    lines += section + ratio_section(t, chances)
    lines += group_section(t, chances, [_size(n) for n in sizes], "Attackers", SIZE_NAMES)
    lines += group_section(t, chances, places, "Dungeon", sorted(set(places)))
    lines += caster_section(scans, t) + coefficient_section(t, stays) + return_section(scans, stays)
    return "\n".join(lines + damage_section(scans) + heal_section(scans) + constants_section(scans)).rstrip()
