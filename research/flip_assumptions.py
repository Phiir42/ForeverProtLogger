"""The assumptions research/flip_maps.py varies one at a time: what each does to a band's recorded pulls, and the range
the recordings cover.

A change takes the cases of live_encounters.qualifying_cases, (weight, (sheet, encounter, start)), and returns them
with one thing different. It keeps the pulls and their order, so run k of pull i draws the same random numbers at every
setting. The input that stands for today returns the same cases, so today's trials are the ones the build makes.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
import math
import operator
import random
from statistics import median

from model import item_effects, pull_healer
from model import pull_sim as ps
from pipeline import enemy_lifetimes, fpl_sv, healer_observations


# Tested multiples of today's value. A judgement: they hold the middle 80% of the recorded pulls' hit sizes (0.51 to
# 2.10 times the band's mean) and lengths (0.43 to 1.75) in every band on the level 54 history of 19 December 2026
# (339 pulls). flip_maps adds settings between two of these where the choice changes.
FACTORS = (.4, .7, 1.5, 2.5)
# Multiples of the missing health at which the healer starts. A judgement: the medians of the healers fitted from the
# logs lie between 0.65 and 1 times the group healer's, and at 1.6 half of the heals wait for 60% missing health.
START_FACTORS = (.4, .7, 1.3, 1.6)
# Enemies added to every pull. A judgement: one more or fewer already gives many pulls another size with an order of its
# own (flip_trials.sizes), and with 7.5 enemies on average the 5+ band reaches 11.5, past the 90th
# percentile of 11.
ENEMY_STEPS = (-4., -2., -1., 1., 2., 4.)
# Multiples of a worn proc's rate. A judgement: from no proc to four times the rate, far past any measured error.
PROC_FACTORS = (0., 2., 4.)
# The recorded range leaves out this share of the pulls' weight at each end.
TAIL = .10
# The share of its swing time by which the j-th copy of an enemy swings after the original is j times this, less whole
# swings: multiples of the golden ratio stay apart for any number of copies.
COPY_PHASE = (math.sqrt(5) - 1) / 2


@dataclass(frozen=True)
class Assumption:
    """One thing the advice takes as given. change(cases, x) makes the cases of setting x, and `today` is the x of the
    recorded pulls. value(cases) is what a reader sees for a setting, in `unit`, and covered(cases) the recorded range
    of it. measured(cases, x) gives the cases an aura's measured effects on the group are read from
    (aura_comparison.arm) where those are not the changed ones. names holds the settings of an assumption that has no
    scale between them, and its covered(cases) the share of the recorded pulls with an attacked healer. suffix is the
    unit after a number."""
    key: str
    title: str
    unit: str
    steps: tuple
    change: Callable
    value: Callable | None = None
    covered: Callable | None = None
    today: float | str = 1.
    measured: Callable | None = None
    names: dict | None = None
    digits: int = 1
    suffix: str = ""

    def apply(self, cases, x):
        return cases if x == self.today else self.change(cases, x)

    def effects(self, cases, x):
        return cases if x == self.today else (self.measured or self.change)(cases, x)


def encounters(change):
    """A change of the encounter alone, as a change of the cases."""
    def changed(cases, x):
        return [(w, (sheet, change(enc, x), start)) for w, (sheet, enc, start) in cases]
    return changed


# Recorded hits


def hit(mob, i):
    """An enemy's recorded swing before armor, or its mean hit where the log leaves the size open."""
    known = mob.swing_bases[i] if i < len(mob.swing_bases) else None
    return mob.swing if known is None else known


def _places(count, recorded):
    """Where `count` hits fall in a list of `recorded` ones, evenly, as positions in it. The first and last can lie half
    a place outside."""
    return [(j + .5) * recorded / count - .5 for j in range(count)]


def _nearest(places, recorded):
    return [min(recorded - 1, max(0, math.floor(p + .5))) for p in places]


def _times(times, places, first, last):
    """The seconds at the places of a list of recorded times, between its neighbours. Outside the list the hits go on at
    their mean distance, within the enemy's time in the pull."""
    gap = (last - first) / len(times)
    known = [times[0] - gap, *times, times[-1] + gap]
    out = []
    for p in places:
        i = min(len(known) - 2, max(0, math.floor(p + 1)))
        out.append(min(last, max(first, known[i] + (p + 1 - i) * (known[i + 1] - known[i]))))
    return out


def respaced(mob, count, stretch=1.):
    """The enemy's recorded swings as `count` swings over `stretch` times the seconds at the same damage per second.
    They follow the recorded pattern, each with the size and side of the recorded swing nearest to it. All sizes then
    change by the factor that keeps the damage, and `swing` and `speed` with them for the swings after the recording."""
    n = len(mob.swing_times)
    places = _places(count, n)
    near = _nearest(places, n)
    kept = sum(hit(mob, i) for i in near)       # 0 for an enemy that swings for nothing: only its swings are counted then
    size = stretch * (sum(hit(mob, i) for i in range(n)) / kept if kept else n / count)
    bases = (*mob.swing_bases, *(None,) * n)
    sides = (*mob.behind, *(None,) * n)
    return replace(mob, swing=mob.swing * size, speed=mob.speed * size,
                   swing_times=tuple(t * stretch for t in _times(mob.swing_times, places, mob.arrive, mob.party.end)),
                   swing_bases=tuple(None if bases[i] is None else bases[i] * size for i in near),
                   behind=tuple(sides[i] for i in near))


def _spread(hits, factor, first, last):
    """(second, amount) hits over `factor` times the seconds with as many times the damage."""
    if not hits:
        return ()
    n = len(hits)
    places = _places(max(1, round(n * factor)), n)
    amounts = [hits[i][1] for i in _nearest(places, n)]
    size = factor * sum(a for _, a in hits) / (sum(amounts) or 1.)
    return tuple((t * factor, a * size)
                 for t, a in zip(_times([t for t, _ in hits], places, first, last), amounts, strict=True))


def _longer(hits, factor, first, last):
    """The hits of an enemy that dies at `last`, over `factor` times the seconds. A disease or a poison is recorded past
    the death, where the simulator plays it only when the enemy lives longer. Those hits stay past the death."""
    lived, after = [h for h in hits if h[0] <= last], [h for h in hits if h[0] > last]
    return _spread(lived, factor, first, last) + (_spread(after, factor, after[0][0], after[-1][0]) if after else ())


def _scaled(hits, factor):
    return tuple((t, amount * factor) for t, amount in hits)


# Changes


def swing_timing(enc, k):
    """Every enemy's swings about k times as far apart and as large, at its recorded damage per second. An enemy keeps
    at least one recorded swing, so the change is smaller where the log holds few (value() reads the result)."""
    return replace(enc, mobs=tuple(
        respaced(m, max(1, round(len(m.swing_times) / k))) if m.swing_times
        else replace(m, swing=m.swing * k, speed=m.speed * k) for m in enc.mobs))


def enemy_damage(enc, f):
    """Every hit of every enemy f times as large: swings, spells and other abilities."""
    return replace(enc, other_hits=_scaled(enc.other_hits, f), mobs=tuple(
        replace(m, swing=m.swing * f, swing_bases=tuple(b if b is None else b * f for b in m.swing_bases),
                magic_hits=_scaled(m.magic_hits, f), other_hits=_scaled(m.other_hits, f), other_dps=m.other_dps * f)
        for m in enc.mobs))


def stretched(mob, f):
    """The enemy with f times the health, killed over f times the seconds: the group's damage, the enemy's own hits and
    the heals on it keep their rates, and its arrival and your target changes keep their place in the pull."""
    first, last = mob.arrive, mob.party.end
    party = replace(mob.party, times=tuple(t * f for t in mob.party.times),
                    totals=tuple(x * f for x in mob.party.totals), end=last * f)
    if mob.swing_times:
        mob = respaced(mob, max(1, round(len(mob.swing_times) * f)), f)
    return replace(mob, hp=mob.hp * f, arrive=first * f, party=party,
                   focus_at=None if mob.focus_at is None else mob.focus_at * f,
                   retarget=tuple(t * f for t in mob.retarget),
                   heals=tuple((t * f, amount * f, source) for t, amount, source in mob.heals),
                   magic_hits=_longer(mob.magic_hits, f, first, last),
                   other_hits=_longer(mob.other_hits, f, first, last),
                   contacts=tuple(t for t, _ in _longer([(t, 1.) for t in mob.contacts], f, first, last)))


def _sized(enc, mobs):
    return replace(enc, mobs=tuple(mobs), max_seconds=max(enc.max_seconds, enemy_lifetimes.limit_for(mobs)))


def kill_time(enc, f):
    """The pull f times as long, because every enemy has f times the health at the same damage per second."""
    last = max(m.party.end for m in enc.mobs)
    return replace(_sized(enc, [stretched(m, f) for m in enc.mobs]),
                   other_hits=_longer(enc.other_hits, f, 0., last))


def _hits_on_the_group(enc, f):
    """aura_comparison counts the hits on the others per pull (ON_OTHERS), in hits of the pull's mean enemy. A pull f
    times as long holds f times as many, which reads the same as hits f times the size."""
    return replace(enc, mobs=tuple(replace(m, swing=m.swing * f) for m in enc.mobs))


def _shuffled(what, pull, n):
    """0 to n - 1 in an order that depends on the pull's place alone, so a larger change contains a smaller one."""
    order = list(range(n))
    random.Random(f"{what} {pull}").shuffle(order)
    return order


def _copy(mob, j):
    """The j-th copy of an enemy. The group kills it when it killed the original: its damage on the original, scaled up
    by the part you did there. You never pick the copy as your target. Its hits come later by a share of its swing time
    (COPY_PHASE), at its death at the latest, except those that the log holds past the original's death (_longer)."""
    end, hp = mob.party.end, float(mob.hp)
    late = mob.speed * ((j + 1) * COPY_PHASE % 1)
    done = mob.party.totals[-1] if mob.party.totals else 0.
    if done > 0:
        up = hp / done
        party = replace(mob.party, totals=(*(x * up for x in mob.party.totals[:-1]), hp),
                        tail_dps=mob.party.tail_dps * up)
    else:
        party = ps.PartyDamage((end,), (hp,), end, hp / max(end - mob.arrive, mob.speed))

    def later(t):
        return max(t, min(end, t + late))
    return replace(mob, guid=None, focus_at=None, retarget=(), heals=(), party=party,
                   swing_times=tuple(later(t) for t in mob.swing_times or ()),
                   magic_hits=tuple((later(t), a) for t, a in mob.magic_hits),
                   other_hits=tuple((later(t), a) for t, a in mob.other_hits),
                   contacts=tuple(later(t) for t in mob.contacts))


def _more(enc, count, pull, others):
    """The pull with copies of its own enemies, or of another pull's where it holds nothing but bosses. A borrowed enemy
    that lived longer than this pull is shortened to it (stretched)."""
    source = [m for m in enc.mobs if not m.boss]
    end = max(m.party.end for m in enc.mobs)
    if not source:
        source = [m if m.party.end <= end else stretched(m, end / m.party.end) for m in others]
    if not source:
        raise ValueError("These pulls hold no enemy other than a boss, so there is none to add")
    order = _shuffled("copy", pull, len(source))
    return _sized(enc, [*enc.mobs, *(_copy(source[order[j % len(source)]], j) for j in range(count))])


def _fewer(enc, count, pull):
    """The pull without `count` of its enemies. The boss stays, and so does the last enemy to die, which holds the
    pull's length. A heal goes with the enemy that cast it."""
    n = len(enc.mobs)
    last = max(range(n), key=lambda i: enc.mobs[i].party.end)
    spare = [i for i in _shuffled("drop", pull, n) if i != last and not enc.mobs[i].boss]
    gone = set(spare[:count])
    place = {old: new for new, old in enumerate(i for i in range(n) if i not in gone)}
    return replace(enc, mobs=tuple(
        replace(enc.mobs[i], heals=tuple((t, amount, None if source is None else place[source])
                                         for t, amount, source in enc.mobs[i].heals
                                         if source is None or source in place)) for i in place))


def enemy_count(cases, shift, within=(1, math.inf)):
    """Every pull with `shift` more enemies, or fewer. A step between two whole numbers changes that share of the pulls
    by one more. The enemies that stay, the pull's length and each enemy's damage are the recorded ones. `within` holds
    the least and the most enemies a pull may come to. One that was recorded outside them gets no further away."""
    whole = math.floor(shift)
    others = [m for _, (_, enc, _) in cases for m in enc.mobs if not m.boss]
    out = []
    for i, (w, (sheet, enc, start)) in enumerate(cases):
        change, n = whole + (random.Random(f"share {i}").random() < shift - whole), len(enc.mobs)
        change = max(min(within[0] - n, 0), min(max(within[1] - n, 0), change))
        if change:
            enc = _more(enc, change, i, others) if change > 0 else _fewer(enc, -change, i)
        out.append((w, (sheet, enc, start)))
    return out


def _healer(**scaled):
    """A change of the healer's fields by name: each takes (its value, x)."""
    return encounters(lambda enc, x: replace(enc, healer=replace(
        enc.healer, **{name: change(getattr(enc.healer, name), x) for name, change in scaled.items()})))


def _each(values, x):
    return tuple(v * x for v in values)


def _waits(shares, x):
    """Shares of your health missing before a heal, x times as large but never past the longest recorded wait. Past 1 a
    heal would never come, which is the setting without a healer."""
    return tuple(min(s * x, max(shares)) for s in shares)


def healer_state(cases, name):
    """Enemies on the healer for the whole pull or never, or no healer at all. Without one your health is tracked from
    full and the comparison uses your lowest health and damage taken (survival_cost.safe_rows)."""
    if name == "none":
        return [(w, (sheet, replace(enc, healer=None), replace(start, health=float(sheet.char["HP"]))))
                for w, (sheet, enc, start) in cases]
    return encounters(lambda enc, _: replace(enc, healer_attacked=name == "attacked"))(cases, name)


def _attacked(cases):
    """The share of the pulls in which enemies attack the healer: as recorded, or the measured chance by the number of
    enemies that a planned pull draws from."""
    return math.fsum(w * (pull_healer.attacked_chance(enc.healer, len(enc.mobs)) if enc.healer_attacked is None
                          else enc.healer_attacked) for w, (_, enc, _) in cases) / math.fsum(w for w, _ in cases)


def proc_rates(errors, cases, f):
    """The worn procs named in `errors` with f times the chance, at most 1."""
    return [(w, (replace(sheet, item_procs=tuple(
        replace(p, chance=min(1., p.chance * f)) if p.name in errors else p for p in sheet.item_procs)), enc, start))
        for w, (sheet, enc, start) in cases]


def proc_errors(ch):
    """{name: relative standard error of the rate} of the worn procs the simulator plays (item_effects.rate_sd), without
    those whose tooltip gives the chance."""
    speed = ch.char.get("W_SPEED") or ch.char["SPEED"]
    found = {proc.name: item_effects.rate_sd(effect)
             for item in fpl_sv.as_list(ch.data["items"]["equipped"]) for effect in item.get("effects") or ()
             for proc in ps.item_procs([effect], speed)}
    return {name: sd for name, sd in found.items() if sd > 0}


# What a reader sees


def middle(pairs):
    """The values between which the middle of the weight lies, TAIL left out at each end, from (value, weight)."""
    pairs = sorted(pairs)
    total = math.fsum(w for _, w in pairs)

    def at(share):
        reached = 0.
        for value, w in pairs:
            reached += w
            if reached >= share * total * (1 - 1e-9):
                return value
        return pairs[-1][0]
    return at(TAIL), at(1 - TAIL)


def _ratio(parts):
    """(value, covered) of a quantity that parts(encounter) gives as a pair to divide: over all pulls the ratio of the
    weighted sums, and per pull the ratio itself. A pull whose second part is 0 has no value of its own."""
    def value(cases):
        rows = [(w, *parts(enc)) for w, (_, enc, _) in cases]
        return math.fsum(w * a for w, a, _ in rows) / (math.fsum(w * b for w, _, b in rows) or 1.)

    def covered(cases):
        return middle([(a / b, w) for w, a, b in ((w, *parts(enc)) for w, (_, enc, _) in cases) if b]
                      or [(value(cases), 1.)])
    return dict(value=value, covered=covered)


def _swings(enc):
    return sum(len(m.swing_times or ()) for m in enc.mobs)


COUNT = _ratio(lambda enc: (len(enc.mobs), 1))
GAP = _ratio(lambda enc: (sum(m.party.end - m.arrive for m in enc.mobs), _swings(enc)))
HIT = _ratio(lambda enc: (sum(hit(m, i) for m in enc.mobs for i in range(len(m.swing_times or ()))), _swings(enc)))
SECONDS = _ratio(lambda enc: (max(m.party.end for m in enc.mobs), 1))


def _fitted(field):
    """(value, covered) of the median of one of the healer's distributions, in percent. The range holds the medians of
    the healers fitted from the logs (healer_observations)."""
    healers = (healer_observations.GROUP_HEALER, *healer_observations.OTHER_HEALERS.values())
    medians = [100 * median(getattr(h, field)) for h in healers]
    return dict(value=lambda cases: 100 * median(getattr(cases[0][1][1].healer, field)),
                covered=lambda _: (min(medians), max(medians)))


def _proc_values(errors):
    """(value, covered) of the chance per 100 hits of the varied procs together, within two standard errors."""
    def chances(cases):
        return {p.name: 100 * p.chance for p in cases[0][1][0].item_procs if p.name in errors}

    def covered(cases):
        found = chances(cases)
        error = 2 * math.hypot(*(errors[name] * chance for name, chance in found.items()))
        return sum(found.values()) - error, sum(found.values()) + error
    return dict(value=lambda cases: sum(chances(cases).values()), covered=covered)


def assumptions(errors):
    """Every assumption in the order the report shows them. errors: proc_errors(), {} when no worn proc has an uncertain
    rate, which leaves that assumption out."""
    out = [
        Assumption("enemies", "Number of enemies", "enemies in a pull", ENEMY_STEPS, enemy_count, today=0., **COUNT),
        Assumption("swings", "Enemy swing timing at the same damage per second",
                   "seconds between one enemy's recorded swings", FACTORS, encounters(swing_timing),
                   measured=lambda cases, _: cases, digits=2, suffix=" s", **GAP),
        Assumption("damage", "Enemy damage", "damage of a mean swing before armor", FACTORS, encounters(enemy_damage),
                   digits=0, **HIT),
        Assumption("seconds", "Kill time", "seconds to the last recorded kill", FACTORS, encounters(kill_time),
                   measured=encounters(_hits_on_the_group), suffix=" s", **SECONDS),
        Assumption("heal start", "How early the healer starts", "% of your health missing at the median direct heal",
                   START_FACTORS, _healer(start_deficit=_waits, hot_deficit=_waits), digits=0, suffix="%",
                   **_fitted("start_deficit")),
        Assumption("heal size", "Heal size at the same mana", "% of your health in the median direct heal", FACTORS,
                   _healer(size=_each, hot=operator.mul, mend=operator.mul), digits=0, suffix="%",
                   **_fitted("size")),
        Assumption("healer", "The healer's situation", "", ("left alone", "attacked", "none"), healer_state,
                   covered=_attacked, today="recorded", names={"recorded": "attacked as often as recorded",
                                            "left alone": "never attacked", "attacked": "attacked in every pull",
                                            "none": "no healer"})]
    if errors:
        out.append(Assumption("procs", "Rate of worn procs", "procs per 100 chances", PROC_FACTORS,
                              partial(proc_rates, errors), digits=0, **_proc_values(errors)))
    return out
