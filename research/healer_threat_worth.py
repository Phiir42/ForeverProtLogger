"""What more or less of your threat is worth through the healer, on the pulls that research/healer_attacks.py reads.

Each recorded swing is decided again with your estimated threat multiplied by a factor, by the threat ratio rule of
research/healer_attack_fits.py fitted on every run. The change in damage to the healer and to you, in heals you lose and in
your deaths is then priced in the healer's mana pools, as pipeline/survival_cost.py prices a simulated pull.
"""
import math
from typing import Callable, NamedTuple

import numpy as np

from pipeline.healer_observations import HEALER_ATTACKED
from pipeline.survival_cost import DEATH_COST, LOWEST_RATE, TAKEN_RATE
from research import healer_attack_fits as fits
from research.healer_attacks import STEP_S, run_numbers

FACTORS = (0.75, 0.9, 1.1, 1.25, 1.5)
MORE = 1.1
# The simulator should link your threat to attacks on the healer only if MORE of it saves this share of the survival
# cost in some pull size, with an interval above zero. A judgement made on 22 December 2026, before the numbers existed.
WORTH = 0.02
LESS_STEP = 0.05        # steps in which the report looks for the least threat that costs under WORTH
REPLAYS = 100           # times each recorded swing is decided again
TURNS, DAMAGE, ELSEWHERE, ONE, TWO, PULLS = range(6)       # the columns of Study.measure
GROUPS = (*fits.SIZE_NAMES, "All")


def unchanged(log_ratio):
    return log_ratio


def step(log_ratio):
    return log_ratio >= math.log(fits.MELEE_SWITCH)


class Rule(NamedTuple):
    """Weights for an enemy that is not on the healer (turn) and one that is (stay), on what the rule sees of the
    logarithm of the healer's threat over the target's."""
    turn: np.ndarray
    stay: np.ndarray
    seen: Callable = unchanged


def fit_rule(t, seen=unchanged):
    """The Rule fitted on every swing."""
    on, view = t["last"] == "healer", seen(fits.ratio(t))
    return Rule(fits.fit(fits.design([t.first[~on], view[~on]], (~on).sum()), t.at_healer[~on]),
                fits.fit(fits.design([view[on]], on.sum()), t.at_healer[on]), seen)


def _divide(a, b, empty=0.0):
    """a / b, and `empty` where b is 0."""
    return np.divide(a, b, out=np.full(np.broadcast(a, b).shape, empty), where=b > 0)


class Study:
    """The recorded swings, to be decided again, and the pulls they belong to. An enemy's swings in one pull follow
    each other in the table."""

    def __init__(self, scans):
        self.fights = [fight for scanned in scans for fight in scanned.fights.values()]
        number = {key: k for k, key in enumerate((s, n) for s, scanned in enumerate(scans) for n in scanned.fights)}
        self.t = t = fits.Table(scans, lambda row: not row.cast)
        self.pull = np.array([number[key] for key in t.pulls], int)[t.pull]
        self.on = t["last"] == "healer"
        begins = np.flatnonzero(np.diff(t.enemy, prepend=-1))
        place = np.arange(len(t)) - np.repeat(begins, np.diff(np.append(begins, len(t))))
        self.steps = np.split(np.argsort(place, kind="stable"), np.cumsum(np.bincount(place))[:-1])
        # The half seconds of each pull, and a spare one to end what lasts longer.
        cells = np.array([round(sum(fight.held.values()) / STEP_S) for fight in self.fights], int)
        self.cells = np.concatenate([[0], np.cumsum(cells + 1)])
        self.begin, self.end = (
            self.cells[self.pull] + np.minimum(np.ceil(np.round(at / STEP_S, 6)), cells[self.pull]).astype(int)
            for at in (t["at"], t["at"] + t["holds"]))
        self.harder, self.hit_both = self._harder()
        self.base = self.measure(t.at_healer[:, None], self.on[:, None])
        two = np.array([sum(v for k, v in fight.held.items() if k > 1) for fight in self.fights])
        self.recorded = np.column_stack([
            self.base[:, TURNS], [fight.dealt["swing"] for fight in self.fights], self.base[:, ELSEWHERE],
            [fight.held[1] for fight in self.fights], two, two > 0])
        self._price(scans, number)

    def _harder(self):
        """An enemy's mean swing at the healer over its mean swing at you, and how many enemies swung at both."""
        t, n = self.t, len(self.t.enemies)
        swings, dealt = (np.array([np.bincount(t.enemy, on * weight, n) for on in (t.at_healer, t["target"] == "you")])
                         for weight in (1.0, t["share"]))
        both = swings.all(axis=0)
        healer, you = (dealt[:, both] / swings[:, both]).sum(axis=1)
        return healer / you if you else 1.0, int(both.sum())

    def _price(self, scans, number):
        """What a change costs in each pull size, for the recorded runs and for each draw of whole runs."""
        numbers = run_numbers(scans)
        runs = [numbers[s, fight.run] for s, scanned in enumerate(scans) for fight in scanned.fights.values()]
        place = {run: n for n, run in enumerate(dict.fromkeys(runs))}
        self.group = np.array([place[run] * len(fits.SIZE_NAMES) + np.digitize(fight.size, fits.SIZES)
                               for run, fight in zip(runs, self.fights)], int)
        drawn = np.random.default_rng(fits.SEED).integers(0, len(place), (fits.DRAWS, len(place)))
        self.times = np.vstack([np.ones(len(place)), [np.bincount(draw, minlength=len(place)) for draw in drawn]])
        heals = np.zeros((4, len(self.fights)))     # one enemy on the healer: heals on you, expected. The same for more
        for m, s, _, expected in fits.expected_heals(scans):
            if m.on and not m.dead:
                first = 2 if m.on > 1 else 0
                heals[first:first + 2, number[s, m.pull]] += m.heal == "you", expected
        got = [self.total(v).sum(axis=1, keepdims=True) for v in heals]
        self.kept = [_divide(got[0], got[1], 1.0), _divide(got[2], got[3], 1.0)]
        self.dead_s = np.zeros(len(self.fights))
        for s, scanned in enumerate(scans):
            for m in scanned.moments:
                if m.dead and by_attackers(scanned.fights[m.pull]):
                    self.dead_s[number[s, m.pull]] += STEP_S
        swing, spell, healing, seconds, deaths, cost = (
            self.total([value(fight) for fight in self.fights]) for value in (
                lambda fight: fight.dealt["swing"], lambda fight: fight.dealt["spell"], lambda fight: fight.healing,
                lambda fight: sum(fight.held.values()), died_through_healer, lambda fight: fight.cost.total()))
        self.with_spells, self.healing = _divide(swing + spell, swing, 1.0), _divide(healing, seconds)
        # Seconds without a healer and deaths of yours for each health bar that enemies on the healer dealt.
        self.dead, self.deaths = _divide(self.total(self.dead_s), swing + spell), _divide(deaths, swing + spell)
        self.cost = with_all(cost)

    def total(self, values):
        """A value of every pull summed by pull size, one row for the recorded runs and one for each draw."""
        sizes, runs = len(fits.SIZE_NAMES), self.times.shape[1]
        return self.times @ np.bincount(self.group, np.asarray(values, float), runs * sizes).reshape(runs, sizes)

    def chances(self, factor, rule):
        """The chance that each swing is at the healer for an enemy that was not on the healer, and for one that was."""
        t = self.t
        healer, yours = fits.healer_threat(t), factor * t["yours"]
        most = np.maximum(yours, t["others"])
        target = np.select([t["last"] == "you", t["last"] == "other"], [yours, t["current"]], most)
        turn, stay = (rule.seen(fits.log_ratio(healer, threat)) for threat in (target, most))
        return (fits.chance(fits.design([t.first, turn], len(t)), rule.turn),
                fits.chance(fits.design([stay], len(t)), rule.stay))

    def decide(self, factor, rule):
        """(at the healer, on the healer before) for each swing and draw. The random part of a recorded choice is kept:
        a swing at the healer had a draw below its chance, any other a draw above it. So a factor of 1 changes
        nothing."""
        t, (turn, stay) = self.t, self.chances(1.0, rule)
        recorded, now = np.where(self.on, stay, turn), self.chances(factor, rule)
        at, was = np.empty((2, len(t), REPLAYS), bool)
        rng = np.random.default_rng(fits.SEED)
        for k, rows in enumerate(self.steps):
            draw, p = rng.random((len(rows), REPLAYS)), recorded[rows, None]
            draw = np.where(t.at_healer[rows, None], draw * p, p + draw * (1 - p))
            was[rows] = at[rows - 1] if k else self.on[rows, None]
            at[rows] = draw < np.where(was[rows], now[1][rows, None], now[0][rows, None])
        return at, was

    def measure(self, at, was):
        """For each pull the expected turns, damage of the swings at the healer and of all others, seconds with one
        enemy on the healer, seconds with two or more, and the chance of two or more. A swing that leaves the healer
        lands on you."""
        t, out = self.t, np.zeros((len(self.fights), 6))
        there = at.mean(axis=1)
        out[:, TURNS] = np.bincount(self.pull, (at & ~was).mean(axis=1), len(out))
        out[:, DAMAGE] = np.bincount(
            self.pull, there * t["share"] * np.where(t["target"] == "you", self.harder, 1.0), len(out))
        out[:, ELSEWHERE] = np.bincount(
            self.pull, (1 - there) * t["share"] / np.where(t.at_healer, self.harder, 1.0), len(out))
        row, draw = np.nonzero(at)
        change = np.zeros((self.cells[-1], at.shape[1]), np.int16)
        np.add.at(change, (self.begin[row], draw), 1)
        np.add.at(change, (self.end[row], draw), -1)
        on = np.cumsum(change, axis=0, dtype=np.int16)
        one, two = (np.add.reduceat(among, self.cells[:-1], axis=0, dtype=np.int32) * STEP_S
                    for among in (on == 1, on > 1))
        out[:, ONE], out[:, TWO], out[:, PULLS] = one.mean(axis=1), two.mean(axis=1), (two > 0).mean(axis=1)
        return out

    def change(self, factor, rule):
        """What a factor adds to the recorded effects."""
        return self.measure(*self.decide(factor, rule)) - self.base

    def nobody(self):
        """What it adds when no enemy turns to the healer and each swing there lands on you."""
        change = -self.recorded
        change[:, ELSEWHERE] = self.recorded[:, DAMAGE] / self.harder
        return change

    def pools(self, change):
        """Healer pools for a change in the effects, by draw and pull size with all sizes last: for the damage to the
        healer, for the damage elsewhere, for lost heals and for deaths. An enemy's spells follow its swings. A lost
        heal counts as if your lowest point fell by all of it."""
        damage, elsewhere = (self.total(change[:, column]) * self.with_spells for column in (DAMAGE, ELSEWHERE))
        lost = self.dead * damage + sum(        # seconds without heals
            (1 - kept) * self.total(change[:, on]) for kept, on in zip(self.kept, (ONE, TWO)))
        return with_all(np.stack([TAKEN_RATE * damage, TAKEN_RATE * elsewhere, LOWEST_RATE * self.healing * lost,
                                  DEATH_COST * self.deaths * damage]))

    def share(self, change, gross=False):
        """The share of the survival cost that a change adds, by draw and pull size with all sizes last. gross leaves
        out the damage elsewhere."""
        pools = self.pools(change)
        return _divide(pools.sum(axis=0) - gross * pools[1], self.cost, np.nan)


def by_attackers(fight):
    """Enemies on the healer dealt half or more of the damage to the healer."""
    return fight.dealt["swing"] + fight.dealt["spell"] >= fight.dealt.total() / 2 > 0


def died_through_healer(fight):
    """You died while enemies on the healer did most of the damage to the healer, and the pull counts as attacked or the
    healer died first."""
    return fight.died and by_attackers(fight) and (fight.dealt.total() >= HEALER_ATTACKED or fight.healer_first)


def attackers(name):
    return f"{name} attacker" + ("" if name == "1" else "s")


def with_all(by_size):
    """A last column for every pull size together."""
    return np.concatenate([by_size, by_size.sum(axis=-1, keepdims=True)], axis=-1)


def spread(values):
    """The recorded runs' value and the middle 95% of the draws."""
    return values[0], *np.nanpercentile(values[1:], (2.5, 97.5))


def _spread(values, form):
    value, low, high = spread(values)
    return f"{value:{form}} ({low:{form}} to {high:{form}})"


def by_group(shares):
    """(name, value, low, high) for each pull size that has pulls."""
    return [(name, *spread(share)) for name, share in zip(fits.SIZE_NAMES, shares.T) if not np.isnan(share[0])]


def meets(saved):
    """Whether what MORE saves meets the condition for a link in the simulator in some pull size."""
    return any(value >= WORTH and low > 0 for _, value, low, _ in by_group(saved))


def least_threat(study, rule):
    """The least factor, in steps of LESS_STEP, whose cost stays under WORTH of the survival cost in every pull size:
    by the estimate, and by the upper end of its interval."""
    least, under = [1.0, 1.0], [True, True]
    for k in range(round(1 / LESS_STEP) - 1, -1, -1):
        costs = by_group(study.share(study.change(k * LESS_STEP, rule)))
        for i, worst in enumerate((max(value for _, value, _, _ in costs), max(high for *_, high in costs))):
            under[i] = under[i] and worst < WORTH
            if under[i]:
                least[i] = k * LESS_STEP
        if not any(under):
            break
    return least


def answer(study, rule, more):
    """What MORE threat buys, whether a link in the simulator is worth adding, and how much threat could go."""
    t = study.t
    turned = t.at_healer & ~study.on
    unhit, other = turned & (t["yours"] == 0), turned & (t["yours"] > 0) & (t["last"] == "other")
    turns, damage, elsewhere = (with_all(study.total(more[:, column]) * scale)[:, -1] for column, scale in (
        (TURNS, -1), (DAMAGE, -study.with_spells), (ELSEWHERE, study.with_spells)))
    dealt = with_all(study.total(study.recorded[:, DAMAGE]) * study.with_spells)[0, -1]
    stay = sum(fight.dealt[source] for fight in study.fights for source in ("other", "unseen"))
    saved, everything = -study.share(more), -study.share(study.nobody())
    best = max(by_group(saved), key=lambda group: group[1])
    stepped = max(by_group(-study.share(study.change(MORE, fit_rule(t, step)))), key=lambda group: group[1])
    estimate, upper = least_threat(study, rule)

    def above(factor):
        """How often another member would hold an enemy that is on you."""
        return (t["others"] > fits.MELEE_SWITCH * factor * t["yours"])[t["last"] == "you"].mean()
    return [
        f"- {MORE - 1:.0%} more threat on every enemy saves {_spread(saved[:, -1], 'z.2%')} of the survival cost. This "
        "is the net saving: a swing that stays off the healer lands on you, and each health bar costs the same there. "
        f"Without that charge it is {_spread(-study.share(more, gross=True)[:, -1], 'z.2%')}, the gross saving. Every "
        "other saving here is net.",
        f"- It avoids {_spread(turns, 'z.1f')} of {turned.sum()} turns to the healer and {_spread(damage, 'z.2f')} of "
        f"the {dealt:.2f} health bars that enemies on the healer dealt in {len(study.fights):,} pulls. You take "
        f"{_spread(elsewhere, 'z.2f')} more yourself.",
        f"- It saves most with {attackers(best[0])}, {best[1]:z.2%} ({best[2]:z.2%} to {best[3]:z.2%}). The condition "
        f"for a link in the simulator, set beforehand, was {WORTH:.0%} in some pull size with an interval above zero. "
        + ("It is met." if meets(saved) else "It isn't met, so the link isn't worth adding.")
        + f" With a rule that only asks whether the healer is above {fits.MELEE_SWITCH:.0%}, the most it saves is "
        f"{stepped[1]:z.2%}, with {attackers(stepped[0])}.",
        f"- Keeping every enemy off the healer would save {_spread(everything[:, -1], 'z.1%')} of the survival cost: "
        + ", ".join(f"{value:z.1%} with {attackers(name)}" for name, value, *_ in by_group(everything))
        + ". This isn't the most that threat could save. The single-target spells of enemies whose last swing was not "
        f"at the healer stay as recorded, and they dealt the healer {stay:.2f} health bars.",
        f"- {unhit.sum()} of the {turned.sum()} turns were by enemies you had not hit yet, and {other.sum()} more by "
        "enemies on another member. A factor on your threat changes neither.",
        f"- With less threat the healer's part stays under {WORTH:.0%} of the survival cost in every pull size down to "
        f"{estimate:.0%} of yours by the estimate, and to {upper:.0%} by the upper end of its interval. Other members "
        f"take enemies from you sooner. One was above {fits.MELEE_SWITCH:.0%} of your threat at {above(1):.1%} of the "
        "swings of enemies on you, and "
        + ", ".join(f"at {above(factor):.1%} with x {factor:g}" for factor in FACTORS[::-1] if factor < 1)
        + ". The simulator charges that already (survival_cost.py).", ""]


def size_tables(study, changes):
    """One table for each pull size and one for all: what each change does to the recorded pulls."""
    tables = {name: [] for name in GROUPS}
    for label, change in changes:
        pools, share, after = study.pools(change), study.share(change), study.recorded + change
        turns, damage, two = (with_all(study.total(after[:, column]) * scale)[0]
                              for column, scale in ((TURNS, 1), (DAMAGE, study.with_spells), (PULLS, 1)))
        elsewhere = with_all(study.total(change[:, ELSEWHERE]) * study.with_spells)[0]
        for n, name in enumerate(GROUPS):
            more, *cost = [f"{elsewhere[n]:+z.2f}", *(f"{part:+z.2f}" for part in pools[:, 0, n]),
                           _spread(pools.sum(axis=0)[:, n], "+z.2f"), _spread(share[:, n], "+z.2%")] \
                if change.any() else [""] * 7
            if not np.isnan(share[0, n]):
                tables[name].append([label, f"{turns[n]:.1f}", f"{damage[n]:.2f}", more, f"{two[n]:.1f}", *cost])
    lines = []
    for name, table in tables.items():
        lines += ["### Every pull size" if name == "All" else f"### {attackers(name)}", "", *fits.markdown(
            ("Your threat", "Turns", "Damage to the healer", "More damage to you",
             "Pulls with two or more on the healer", "Pools for the healer's damage", "For yours", "For lost heals",
             "For your deaths", "Together", "Of the survival cost"), table)] if table else []
    return lines


def cost_table(study):
    """The recorded survival cost a pull, by part."""
    pulls, *costs = (with_all(study.total(values))[0] for values in (
        np.ones(len(study.fights)),
        *([fight.cost[part] for fight in study.fights] for part in ("mana", "lowest", "group", "death")),
        [fight.cost.total() for fight in study.fights]))
    return fits.markdown(
        ("Attackers", "Pulls", "Healer's mana on you", "Your lowest health", "Melee on other players", "Your deaths",
         "Together"),
        [[name, int(pulls[n]), *(f"{cost[n] / pulls[n]:.3f}" for cost in costs)]
         for n, name in enumerate(GROUPS) if pulls[n]])


def report(scans):
    """The Markdown section, with no player, creature or log name. Empty when the turns are too few to fit a rule."""
    if fits.tables(scans) is None:
        return ""
    study = Study(scans)
    rule = fit_rule(study.t)
    changes = {factor: study.change(factor, rule) for factor in FACTORS}
    one, two = (kept[0, 0] for kept in study.kept)
    return "\n".join([
        "## What is more of your threat worth?", "",
        "Each recorded swing is decided again with your estimated threat multiplied by a factor, by the threat ratio "
        "rule fitted on every run. The random part of each recorded choice is kept: a swing at the healer stays there "
        "unless its chance falls, and another goes there only if its chance rises. So a factor of 1 gives the recorded "
        "swings back. An enemy on you compares the healer's threat with yours, one on another member with that "
        "member's, and one that leaves the healer goes to the member with the most threat.", "",
        "Held as recorded: when each enemy joins, swings and dies, the length of the pull, everyone's damage and "
        "healing, your judgements, the threat of the other members, the enemies on them, and the spells of enemies "
        "that are not on the healer. The intervals draw whole runs and leave out the error of the rule's weights.", "",
        *answer(study, rule, changes[MORE]),
        f"Pools are shares of the healer's mana. Damage to the healer costs {TAKEN_RATE} for each of your health bars. "
        "So does the damage to you when a swing stays off the healer. What that swing does to your lowest health is "
        f"left out. An enemy's mean swing dealt the healer {study.harder:.2f} times what it dealt you "
        f"({study.hit_both} enemies that swung at both). With one enemy on the healer you got {one:.2f} of the "
        f"expected heals and with two or more {two:.2f} (the table above). Where enemies on the healer did half or "
        f"more of the damage to the healer, the healer was dead for {study.dead_s.sum():.0f} s and you died "
        f"{sum(map(died_through_healer, study.fights))} times. Both follow that damage. A health bar of lost healing "
        f"costs {LOWEST_RATE}, as if your lowest point fell by all of it, which overstates most of them, and a death "
        f"{DEATH_COST:g}.", "",
        *size_tables(study, [*((f"x {factor:g}", changes[factor]) for factor in FACTORS if factor < 1),
                             ("as recorded", np.zeros_like(study.recorded)),
                             *((f"x {factor:g}", changes[factor]) for factor in FACTORS if factor > 1),
                             ("no enemy on the healer", study.nobody())]),
        "### The survival cost of the recorded pulls", "",
        "Healer pools a pull, counted as the simulator counts them (pipeline/survival_cost.py).", "",
        *cost_table(study)]).rstrip()
