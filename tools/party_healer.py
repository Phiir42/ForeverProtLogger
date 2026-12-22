"""Reconstruct one party healer's casts and share its time and mana with generated heals."""
from collections import defaultdict, deque
from dataclasses import dataclass
from math import isfinite
from statistics import median

from model.pull_healer import HEALER_GCD
from pipeline import combatlog_lines as log
from pipeline import healer_observations, mana_order
from pipeline.rotation_observations import mana_reading


def cast_cost(e):
    """Native mana on a successful cast. A zero must be present in the caster's own mana block."""
    block = e.adv
    if (e.ev != "SPELL_CAST_SUCCESS" or not block or len(block) <= log.A_COST
            or block[log.A_GUID] != e.src or log.int_or_none(block[log.A_PTYPE]) != 0):
        return None
    try:
        value = float(block[log.A_COST])
    except (TypeError, ValueError, OverflowError):
        return None
    return value if isfinite(value) and value >= 0 else None


def recovery(events, healer, start, pool):
    """Visible increases in the healer's mana, in pull seconds and mana points."""
    if not healer or not pool or pool < 0 or not isfinite(pool):
        return ()
    previous = paid_at = None
    gains: dict[float, float] = {}
    for e, _ in events:
        success = e.ev == "SPELL_CAST_SUCCESS" and e.src == healer
        reading = e.adv and e.adv[log.A_GUID] == healer
        if not success and not reading:
            continue
        t = round(e.t - start, 6)
        if reading:
            value, cap = mana_reading(e, healer) if len(e.adv) > log.A_POWMAX else (None, None)
            if cap != pool:
                value = None
            # Judgement. Credit only a visible rise, without adding back a cost or
            # assuming how much regeneration a spend concealed. A changed cap or
            # unreadable balance leaves no basis for measuring the next increase.
            if value is not None and previous is not None and value > previous:
                # Success readings precede payment (parser validation). A later
                # gain on that timestamp waits one tick of party_battle's clock.
                when = round(t + .000001, 6) if paid_at == t else t
                gains[when] = gains.get(when, 0) + (value - previous)
            previous = value
        if success:
            paid_at = t
    return tuple(gains.items())


def payments(events, healer):
    """Debit estimates for every success by this healer, keyed by native event identity."""
    costs, casts, readings, gains = {}, [], [], []
    for order, (e, _) in enumerate(events):
        cast = e.src == healer and e.ev == "SPELL_CAST_SUCCESS"
        if cast:
            costs[id(e)] = cast_cost(e)
            casts.append(dict(t=e.t, order=order))
        if e.ev in mana_order.POWER_EVENTS and healer in (e.src, e.dst):
            gains.append(dict(t=e.t, order=order))
        if e.adv and len(e.adv) > log.A_POWMAX and e.adv[log.A_GUID] == healer:
            value, pool = mana_reading(e, healer)
            readings.append(dict(t=e.t, order=order, player_cast=cast, mana=value, mana_max=pool,
                                 event=e.ev, spell_id=e.spell_id, native_cost=costs.get(id(e))))

    # As in mana_error.Payments, use the median of at least two isolated drops within 0.1 s
    # for the same spell ID and native cost. Restrict evidence to this healer in this pull.
    # Discounting an unrelated spell by the same fraction would be unmeasured.
    evidence = mana_order.untied_costs([dict(casts=casts, mana_readings=readings, mana_changes=gains)])
    estimates = {key: median(samples.elements()) for key, samples in evidence.items() if samples.total() >= 2}
    for success in casts:
        e = events[success["order"]][0]
        native = costs[id(e)]
        costs[id(e)] = estimates.get((e.spell_id, native), native)
    return costs


def passive_heals(events, healer, enemies):
    """Keep only self-heals paired with the same passive damage in this window (facts grave.heal)."""
    effects = [e for e, _ in events if e.src == healer and e.spell_name == "Touch of the Grave"]
    damage = {(e.t, e.spell_id): e.dst for e in effects if e.ev == "SPELL_DAMAGE" and e.dst in enemies}
    return {id(e): damage[e.t, e.spell_id] for e in effects
            if e.ev == "SPELL_HEAL" and e.dst == healer and (e.t, e.spell_id) in damage}


@dataclass(frozen=True)
class Cast:
    """Pull seconds of a recorded attempt, the target if known and mana payable once on success."""
    start: float
    success: float
    target: str | None
    cost: float | None
    offensive: bool = True

    @property
    def release(self):
        # Judgement. Honor a measured cast interval. In the Maraudon fixture Shoot can start
        # again within the 1.5 s Renew GCD. Estimate only unpaired successes as instant spells
        # taking that GCD. Match party_battle's microsecond clock.
        return self.success if self.start < self.success else round(self.start + HEALER_GCD, 6)


def _successes(rows, start):
    # A start need not name the target. Another start or a failure invalidates an
    # unfinished attempt. Borrow the healer fit's upper bound on a start-to-success match.
    pending = None
    for e in rows:
        if e.ev == "SPELL_CAST_START":
            pending = e
        elif e.ev == "SPELL_CAST_FAILED":
            pending = None
        elif e.ev == "SPELL_CAST_SUCCESS":
            began = e.t
            if (pending and e.spell_id and pending.spell_id == e.spell_id
                    and 0 <= e.t - pending.t <= healer_observations.CAST_MATCH_S):
                began = pending.t
            yield e, round(began - start, 6), round(e.t - start, 6)
            pending = None


def _links(rows, enemies, successes):
    # Direct area effects can appear before their success at the same timestamp.
    # A ranged hit or miss instead consumes one shot at that enemy. Arrival in
    # launch order for several shots in flight to one enemy is a judgement.
    shots: dict[tuple, deque[tuple[float, int]]] = defaultdict(deque)
    direct, area = {}, {}
    for index, (e, _, _) in enumerate(successes):
        if e.spell_id:
            shots[e.spell_id, e.dst].append((e.t, index))
            direct[e.t, e.spell_id, e.dst if e.dst in enemies else None] = index
            area[e.t, e.spell_id] = index

    indices = {id(e): i for i, (e, _, _) in enumerate(successes)}
    links, latest = {}, {}
    for e in rows:
        key = e.spell_id, e.dst
        if e.ev == "SPELL_CAST_SUCCESS":
            latest[key if e.dst in enemies else (e.spell_id, None)] = indices[id(e)]
            continue
        if not e.spell_id or e.dst not in enemies:
            continue
        if e.ev in ("RANGE_DAMAGE", "RANGE_MISSED"):
            if shots[key] and shots[key][0][0] <= e.t:
                links[id(e)] = shots[key].popleft()[1]
            continue
        if not e.ev.startswith("SPELL_") or (e.ev not in log.DAMAGE_EVENTS and e.ev not in log.MISS_EVENTS):
            continue
        # A tick preceding a refresh belongs to the prior application even when
        # both share a timestamp. A pre-pull effect may have no visible cast.
        origin = max(latest.get(key, -1), latest.get((e.spell_id, None), -1))
        if not e.ev.startswith("SPELL_PERIODIC_"):
            # Prefer the spell on this enemy over a coincident cast at another one.
            origin = max(origin, direct.get((e.t, *key), -1), direct.get((e.t, e.spell_id, None), -1))
            if origin < 0:
                origin = area.get((e.t, e.spell_id), -1)
        if origin >= 0:
            links[id(e)] = origin
    return links


def recorded(events, healer, enemies, start, costs=None):
    """Return casts and the cast index for each linked attack, keyed by native event identity."""
    if costs is None:
        costs = payments(events, healer)
    rows = [e for e, _ in events if e.src == healer]
    successes = list(_successes(rows, start))
    links = _links(rows, enemies, successes)
    offensive = set(links.values())
    # Include heals whose ticks lie outside this window. Names come from the two
    # fitted priests' direct heals, Renew and Prayer of Mending (healer_observations).
    healing = {"Heal", "Greater Heal", "Lesser Heal", "Flash Heal", "Renew"} | healer_observations.MENDING
    healing.update(e.spell_name for e in rows if e.ev in healer_observations.HEAL_EVENTS and e.spell_name)
    casts: list[Cast] = []
    indices = {}
    for index, (e, began, success) in enumerate(successes):
        attack = index in offensive or e.dst in enemies
        if not attack and e.spell_name in healing:
            continue
        target = e.dst if e.dst and e.dst != "0000000000000000" else None
        indices[index] = len(casts)
        casts.append(Cast(began, success, target, costs[id(e)], attack))
    return tuple(casts), {key: indices[value] for key, value in links.items()}


class Schedule:
    """One caster for recorded attacks, utility and generated heals. All amounts are mana points."""

    def __init__(self, casts, mana, offense=True, end=None):
        self.mana = mana
        self.spent = self.offense = self.utility = 0.0
        self.conflicts = self.short = self.unknown = 0
        self.busy = self.casting_until = self.heal_cost = 0.0
        self.started: tuple[int, Cast] | None = None
        self.completed: set[int] = set()
        self.starts: dict[float, list[tuple[int, Cast]]] = defaultdict(list)
        self.wakes: set[float] = set()
        for index, cast in enumerate(casts):
            if (offense or not cast.offensive) and (end is None or cast.start <= end):
                self.starts[cast.start].append((index, cast))
                self.wakes.update((cast.start, cast.success, cast.release))

    def times(self):
        return self.wakes

    def free(self, t):
        return t >= self.busy

    def casting(self, t):
        return t < self.casting_until

    def allowed(self, index):
        """Unlinked damage can come from passive effects and spells cast before this pull."""
        return index is None or index in self.completed

    def pay(self, amount):
        if not 0 <= amount <= self.mana:
            return False
        self.mana -= amount
        self.spent += amount
        return True

    def reserve(self, until, amount=None, completion=None):
        """A direct heal pays at completion. An instant Renew has already paid."""
        self.busy = until
        if amount is not None:
            self.heal_cost = amount
            self.casting_until = completion if completion is not None else until

    def finish(self, alive):
        """Settle a direct heal before another spell can spend mana on the same timestamp."""
        amount, self.heal_cost = self.heal_cost, 0
        return alive and self.pay(amount)

    def _complete(self, index, cast):
        if cast.cost is None:
            self.unknown += 1
        elif not self.pay(cast.cost):
            self.short += 1
            return
        elif cast.offensive:
            self.offense += cast.cost
        else:
            self.utility += cast.cost
        self.completed.add(index)

    def advance(self, t, healer_alive, hp):
        """After incoming damage, settle casts before granting another attempt or starting triage."""
        if self.started is not None and self.started[1].success == t:
            index, cast = self.started
            self.started = None
            if healer_alive and hp.get(cast.target, 1) > 0:
                self._complete(index, cast)
        if not healer_alive:
            return
        for index, cast in self.starts.pop(t, []):
            if hp.get(cast.target, 1) <= 0:
                continue
            if not self.free(t):
                self.conflicts += 1
            elif cast.cost is not None and cast.cost > self.mana:
                self.short += 1
            else:
                self.busy = cast.release
                self.casting_until = cast.success
                if cast.success == t:
                    self._complete(index, cast)
                else:
                    self.started = (index, cast)

    def metrics(self):
        return dict(healer_offense_spent=self.offense, healer_utility_spent=self.utility,
                    healer_cast_conflicts=self.conflicts, healer_cast_short=self.short,
                    healer_cost_unknown=self.unknown)
