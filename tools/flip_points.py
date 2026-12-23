"""Where a choice of tools/flip_maps.py changes between the tested settings of one assumption, and how sure that is.

Every setting plays the same pulls on the same random rolls. Between two settings the measured rows are taken to change
in a straight line, and the rule that makes the installed choice is asked again on the rows in between. The interval
around a change comes from redrawing the trials' error DRAWS times. A draw gives each run of each pull a random weight,
the same one for every option and every setting, so errors that the options or settings share cancel as they do in
the paired differences.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import lru_cache
import math
import random
from typing import Any

from pipeline import aura_comparison as auras
from pipeline import live_encounters as le

# Redraws of the trials' error, a judgement. The ends of a 95% interval from 200 draws are themselves uncertain by a
# fifth of a standard error: sqrt(.025 * .975 / 200) over the normal density at 1.96.
DRAWS = 200
# The share of the draws left outside the interval at each end, for a 95% interval.
OUTSIDE = .025
# A new setting stays this far inside the two it lies between, as shares of their distance. A judgement: closer to an
# end it would repeat that end's trials.
INSIDE = (.1, .9)
# Halvings of the way between two settings in the search for the change. 1/2^14 of the way is far below any error.
HALVINGS = 14

# What decides between the picked option and another one, in the order the rules compare.
SURVIVAL, THREAT, DAMAGE, TIE = "survival", "threat", "damage", "tie"
# The installed order stays although another is ahead on survival alone, by less than the measured replay error
# (live_encounters.survival_only_reversal).
HELD = "replay error"


def blend(a, b, t):
    """The value a share t of the way from a to b, field by field. Names, flags and missing values stay as in a."""
    if isinstance(a, dict):
        return {k: blend(v, b[k], t) for k, v in a.items()}
    if isinstance(a, (list, tuple)):
        return type(a)(blend(x, y, t) for x, y in zip(a, b, strict=True))
    if a is None or isinstance(a, (str, bool)):
        return a
    return a + t * (b - a)


def deviations(options: Sequence[Sequence[Sequence[float]]], group: str = "") -> list[list[float]]:
    """Each option's error in every draw. options holds, per option and pull, the runs' shares of a measured value
    (sampling_errors.Sample.influence). A draw's error is the sum of the runs' distances from their pull's mean, each
    times a normal weight that depends on the draw, the pull and the run alone. Over the draws the difference between
    two options has their paired standard error. Pulls of different groups are other pulls, with weights of their
    own."""
    out = [[0.] * DRAWS for _ in options]
    n = len(options[0][0])
    if n < 2:
        return out
    size = math.sqrt(n / (n - 1))
    centred = [[(sum(runs) / n, runs) for runs in pulls] for pulls in options]
    for k in range(n):
        rng = random.Random(f"run {k}{group and f' of {group}'}")
        for i in range(len(options[0])):
            weights = [rng.gauss(0, 1) for _ in range(DRAWS)]
            for total, pulls in zip(out, centred, strict=True):
                mean, runs = pulls[i]
                share = size * (runs[k] - mean)
                if share:
                    total[:] = [t + share * w for t, w in zip(total, weights)]
    return out


@lru_cache(maxsize=None)
def _normal(what: str) -> tuple[float, ...]:
    rng = random.Random(what)
    return tuple(rng.gauss(0, 1) for _ in range(DRAWS))


def share_of(difference, whole):
    return difference / abs(whole) if whole else 0.


def interval(values):
    """The two values between which 95% of the draws' values lie."""
    ordered = sorted(values)
    outside = round(OUTSIDE * len(ordered))
    return ordered[outside], ordered[-1 - outside]


def confirmed(result):
    """The share of the draws in which a setting's pick stays."""
    picked = result.pick()
    return sum(result.drawn(draw).pick(picked) == picked for draw in range(DRAWS)) / DRAWS


@dataclass(frozen=True)
class Rows:
    """One setting of a choice that live_encounters.aura_pick or select makes from measured rows, one per option.
    cost_se and value_se hold the paired standard error from the rolls between each two options in survival cost and
    net threat. cost_draws, value_draws and dps_draws hold each option's error in every draw (deviations). pulls_se is
    the error in survival cost with another sample of similar pulls in mind (sampling_errors, se_pulls). decided is the
    pick on the runs themselves; between two settings there are none, and the pick follows from the rows."""
    rule: Callable
    rows: tuple
    cost_se: tuple
    value_se: tuple
    cost_draws: tuple = ()
    value_draws: tuple = ()
    dps_draws: tuple = ()
    pulls_se: tuple = ()
    runs: int = 0
    decided: int | None = None

    def drawn(self, draw):
        """This setting with one draw's errors. An aura's effects on the group have their own error, the same one at
        every setting."""
        moved = []
        for i, r in enumerate(self.rows):
            r = dict(r, value=r["value"] + self.value_draws[i][draw], dps=r["dps"] + self.dps_draws[i][draw])
            if r["survival"] is not None:
                r["survival"] += self.cost_draws[i][draw] + r["effect_se"] * _normal(f"effects {i}")[draw]
            moved.append(r)
        return replace(self, rows=tuple(moved), cost_draws=(), value_draws=(), dps_draws=(), decided=None)

    def pick(self, near=0):
        """The option the rule takes. Without the runs, each row's own error stands for its paired one with option
        `near`: exact for two options and for every comparison with `near`, too large between two others."""
        if self.decided is not None:
            return self.decided
        rows = [dict(r, survival_se=self.cost_se[i][near]) for i, r in enumerate(self.rows)]
        found = self.rule(rows)
        return next(i for i, r in enumerate(rows) if r is found)

    def sure(self):
        """The share of the draws in which this setting's pick stays, or None without a healer or draws."""
        return confirmed(self) if self.cost_draws and self.rows[0]["survival"] is not None else None

    def reasons(self, near=0):
        """What each option loses to pick(near) on, None for the pick itself."""
        picked = self.pick(near)
        rows = [dict(r, survival_se=self.cost_se[i][picked]) for i, r in enumerate(self.rows)]
        safe = [i for i, r in enumerate(rows) if any(r is s for s in le.safe_rows(rows))]
        top = max(rows[i]["value"] for i in safe)
        tied = [i for i in safe if rows[i]["value"] >= top - abs(top) * le.TOLERANCE]
        most = max(rows[i]["dps"] for i in tied)
        out: list[str | None] = []
        for i, r in enumerate(rows):
            out.append(None if i == picked else SURVIVAL if i not in safe else HELD if picked not in safe
                       else THREAT if i not in tied else DAMAGE if r["dps"] < most * (1 - le.TOLERANCE) else TIE)
        return out

    def leads(self, of):
        """How far option `of` is ahead of each other one, as shares of the other's: the survival cost it saves and the
        net threat and damage it adds. Without a healer, the points of lowest health it adds and the damage it
        avoids."""
        ours = self.rows[of]
        out: list[dict | None] = []
        for i, r in enumerate(self.rows):
            if i == of:
                out.append(None)
                continue
            lead = dict(threat=share_of(ours["value"] - r["value"], r["value"]),
                        threat_se=share_of(self.value_se[i][of], r["value"]),
                        damage=share_of(ours["dps"] - r["dps"], r["dps"]))
            if r["survival"] is None:
                lead.update(lowest=ours["lowest"] - r["lowest"],
                            lowest_se=math.hypot(ours["lowest_se"], r["lowest_se"]),
                            taken=share_of(r["taken"] - ours["taken"], r["taken"]))
            else:
                lead.update(survival=share_of(r["survival"] - ours["survival"], r["survival"]),
                            survival_se=share_of(self.cost_se[i][of], r["survival"]),
                            effect_se=share_of(math.hypot(ours["effect_se"], r["effect_se"]), r["survival"]))
                if self.pulls_se:
                    lead["pulls_se"] = share_of(self.pulls_se[i][of], r["survival"])
            out.append(lead)
        return out

    def between(self, other, t):
        """A setting without runs a share t of the way to another one."""
        return replace(self, rows=blend(self.rows, other.rows, t), cost_se=blend(self.cost_se, other.cost_se, t),
                       value_se=blend(self.value_se, other.value_se, t), cost_draws=(), value_draws=(), dps_draws=(),
                       pulls_se=(), decided=None)


@dataclass(frozen=True)
class Checks:
    """One setting of the seal before the pull: live_encounters.prepull_check's result for each band, which
    prepull_pick pools."""
    checks: tuple
    options = (le.ps.FURY, le.ps.CRUSADER)

    @property
    def runs(self):
        return self.checks[0]["runs"]

    @property
    def rows(self):
        """Each seal's row over the bands: rates over the seconds they cover, everything else by the pulls' weight."""
        out = []
        for seal in ("fury", "crusader"):
            made = [(c["weight"], c[seal]) for c in self.checks]
            total = sum(w for w, _ in made)
            seconds = sum(w * r["seconds"] for w, r in made)
            row = {k: sum(w * r[k] * r["seconds"] for w, r in made) / seconds for k in ("threat", "value", "dps")}
            row.update({k: None if any(r.get(k) is None for _, r in made) else sum(w * r[k] for w, r in made) / total
                        for k in ("survival", "healer_mana", "lowest", "taken", "group_taken", "seconds", "died")})
            out.append(row)
        return tuple(out)

    def pooled(self):
        """All the checks as one, as prepull_pick adds them up. The rows name no order, since each check can have another
        one."""
        total = sum(c["weight"] for c in self.checks)
        blocks = {k: [sum(c["weight"] / total * x for c, x in zip(self.checks, column, strict=True))
                      for column in zip(*(c[k] for c in self.checks), strict=True)] for k in ("gains", "costs")}
        fury, crusader = self.rows
        return dict(blocks, fury=fury, crusader=crusader, weight=total, runs=self.runs,
                    pulls=sum(c["pulls"] for c in self.checks))

    def drawn(self, draw):
        """This setting with one draw's errors: a band's blocks shift together by the error of their mean. Block k has
        the same weight in every band and at every setting, as prepull_pick adds the bands up block by block."""
        def moved(blocks):
            n = len(blocks)
            mean = sum(blocks) / n
            error = sum((x - mean) * _normal(f"block {k}")[draw] for k, x in enumerate(blocks)) / math.sqrt(n * (n - 1))
            return [x + error for x in blocks]
        return Checks(tuple(dict(c, gains=moved(c["gains"]), costs=moved(c["costs"])) for c in self.checks))

    def pick(self, near=0):
        return self.options.index(le.prepull_pick(self.checks)["pick"])

    def sure(self):
        return confirmed(self)

    def reasons(self, near=0):
        found = le.prepull_pick(self.checks)
        if self.pick() == 1:
            return [THREAT, None]
        clear = auras.CLEAR
        return [None, SURVIVAL if found["cost"] > clear * found["cost_se"]
                else THREAT if found["gain"] < -clear * found["gain_se"] else TIE]

    def leads(self, of):
        """Rows.leads for the two seals, from the gain in threat per pull net of mana and the change in survival cost,
        which is the damage you take where a band has no healer (live_encounters.survival)."""
        found, total = le.prepull_pick(self.checks), sum(c["weight"] for c in self.checks)
        cost = "taken" if any(c["fury"]["survival"] is None for c in self.checks) else "survival"
        sign, other = (1, 0) if of == 1 else (-1, 1)

        def lead(change, error, field):
            theirs = sum(c["weight"] * field(c["fury"]) for c in self.checks) / total + (change if other else 0.)
            return share_of(sign * change, theirs), share_of(error, theirs)
        threat, threat_se = lead(found["gain"], found["gain_se"], lambda r: r["value"] * r["seconds"])
        saved, saved_se = lead(found["cost"], found["cost_se"], lambda r: r[cost])
        dps = [r["dps"] for r in self.rows]
        out = {"threat": threat, "threat_se": threat_se, "damage": share_of(dps[of] - dps[other], dps[other]),
               cost: -saved, f"{cost}_se": saved_se}
        if cost == "survival":
            out["effect_se"] = 0.
        return [out if i == other else None for i in range(2)]

    def between(self, other, t):
        return Checks(blend(self.checks, other.checks, t))


@dataclass(frozen=True)
class Setting:
    """One tested setting: the assumption's input, the value a reader sees for it and what the trials gave, which is
    Rows, Checks or a flip_gear.Value."""
    x: float | str
    value: float | None
    result: Any


@dataclass(frozen=True)
class Change:
    """A change of the pick on the way through the tested values: the value and the input at which it comes, the two
    inputs around it, the picks before and after it, and what the one before loses on."""
    value: float
    x: float
    around: tuple
    before: int
    after: int
    why: str | None


@dataclass(frozen=True)
class Flip:
    """A change of the pick above (up) or below today's value, on the way outward. value is where the measured rows
    change it, to and why name the new pick and what the one before loses on. Where the measured rows keep today's pick
    on that side and the draws don't, value, to and why are None. low and high hold the change in 95% of the draws,
    infinite past the tested range, and share is the part of the draws with such a change within that range."""
    up: bool
    value: float | None
    low: float
    high: float
    to: int | None = None
    why: str | None = None
    share: float = 0.


def _crossing(a, b, held, low=0.):
    """How far from result a to result b the pick stops being `held`, which it still is a share `low` of the way, and
    the result just past it."""
    high, past = 1., b
    for _ in range(HALVINGS):
        t = (low + high) / 2
        made = a.between(b, t)
        if made.pick(held) == held:
            low = t
        else:
            high, past = t, made
    return high, past


def _changes(settings):
    """Every Change of the pick on the way from the first of the settings to the last."""
    out = []
    here = settings[0]
    held = here.result.pick()
    for there in settings[1:]:
        t = 0.
        for _ in here.result.rows:      # no option needs to win twice between two settings
            if there.result.pick(held) == held:
                break
            t, past = _crossing(here.result, there.result, held, t)
            out.append(Change(blend(here.value, there.value, t), blend(here.x, there.x, t), (here.x, there.x), held,
                              past.pick(held), past.reasons(held)[held]))
            held = out[-1].after
        here = there
    return out


def _outward(settings, start):
    """(whether the values rise, the settings from today's outward) for each side that has any."""
    return [(up, side) for up, side in ((False, settings[start::-1]), (True, settings[start:])) if len(side) > 1]


def _place(changes, ends, held, up, value):
    """Where one draw leaves the option `held` on the way up or down: the nearest such place to `value`. A draw that
    keeps the option to that end of the tested values leaves it past them, and one in which it never wins leaves it
    before the first of them. ends are the draw's picks at the lowest and the highest value."""
    found = [c.value for c in changes if (c.before if up else c.after) == held]
    if found:
        return min(found, key=lambda v: abs(v - value))
    return math.inf if (ends[up] == held) == up else -math.inf


def _nearest(changes, up, today):
    """The first change of one draw above or below today's value, infinite without one."""
    found = [c.value for c in changes if (c.value > today) == up]
    return (min(found) if up else max(found)) if found else math.inf if up else -math.inf


def flips(settings, start):
    """The Flips on both sides of settings[start], today's, from today's value outward. settings are in the order of
    their values.

    A draw that changes the pick at today's value already says how sure today's pick is, and nothing about a side on
    which the measured rows keep it."""
    held, today = settings[start].result.pick(), settings[start].value
    draws = []
    for draw in range(DRAWS):
        moved = [replace(s, result=s.result.drawn(draw)) for s in settings]
        ends = moved[0].result.pick(), moved[-1].result.pick()
        draws.append((_changes(moved), ends, moved[start].result.pick() == held))
    out = []
    for up, side in _outward(settings, start):
        measured = _changes(side)
        for c in measured:
            places = [_place(changes, ends, c.before, up, c.value) for changes, ends, _ in draws]
            out.append(Flip(up, c.value, *interval(places), c.after, c.why, sum(map(math.isfinite, places)) / DRAWS))
        if not measured:
            places = [_nearest(changes if kept else (), up, today) for changes, _, kept in draws]
            low, high = interval(places)
            if math.isfinite(low if up else high):
                out.append(Flip(up, None, low, high, share=sum(map(math.isfinite, places)) / DRAWS))
    return out


def next_steps(settings):
    """The inputs to test next: where the measured rows change the pick, kept INSIDE the two settings around it."""
    out = []
    for c in _changes(settings):
        a, b = c.around
        out.append(a + min(INSIDE[1], max(INSIDE[0], (c.x - a) / (b - a))) * (b - a))
    return out
