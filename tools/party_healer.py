"""Reconstruct one party healer's casts and share its time and mana with generated heals."""
from collections import defaultdict, deque
from dataclasses import dataclass
from math import isfinite
from statistics import median

from model.pull_healer import HEALER_GCD
from pipeline import combatlog_lines as log
from pipeline import healer_observations, mana_order
from pipeline.rotation_observations import mana_reading


_DRAINS = mana_order.POWER_EVENTS - mana_order.ENERGIZES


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


def _balances(events, healer, start, pool):
    """Consecutive balances with the one payment between them if it can be identified."""
    previous = paid_at = payment = None
    for e, _ in events:
        if e.ev in _DRAINS and healer in (e.src, e.dst):
            payment = None
        success = e.ev == "SPELL_CAST_SUCCESS" and e.src == healer
        reading = e.adv and e.adv[log.A_GUID] == healer
        if not success and not reading:
            continue
        t = round(e.t - start, 6)
        value = None
        if reading:
            value, cap = mana_reading(e, healer) if len(e.adv) > log.A_POWMAX else (None, None)
            if cap != pool:
                value = None
            if value is not None and previous is not None and value != previous:
                # A later reading at success may still precede payment. Count only
                # a visible gain then, one tick after the cast on the battle clock.
                when = round(t + .000001, 6) if paid_at == t else t
                debit = payment if paid_at is not None and t > paid_at else None
                yield when, previous, value, debit, e
            payment = None
            previous = value
        if success:
            cost = cast_cost(e)
            # Several successes at one time leave their individual debits uncertain.
            payment = (e.spell_id, cost) if paid_at != t and value is not None and e.spell_id and cost else None
            paid_at = t


def _tick_mana(e):
    # As in rotation_observations, energize suffixes give amount, overflow and power type (0 for mana).
    fields = getattr(e, "sfx", None) or ()
    if len(fields) < 3 or log.int_or_none(fields[2]) != 0:
        return 0
    try:
        amount, overflow = map(float, fields[:2])
    except (TypeError, ValueError, OverflowError):
        return 0
    return amount - overflow if isfinite(amount) and 0 <= overflow < amount else 0


def credits(events, healer, start, pool, links):
    """Yield pull seconds, estimated mana and the required cast index, if any, per reading."""
    if not healer or not pool or pool < 0 or not isfinite(pool):
        return
    balances = list(_balances(events, healer, start, pool))
    # Success readings precede payment (85 isolated casts, parser validation).
    # Without drains or another payment, before - after = cost - gains. Assume
    # a stable cost per spell ID and listed price within this pull. The largest
    # observed drop is a lower bound. The listed cost can exceed the actual debit.
    costs: dict[tuple, float] = {}
    for _, before, after, key, _ in balances:
        if key and 0 < before - after <= key[1]:
            costs[key] = max(costs.get(key, 0), before - after)
    for when, before, after, key, e in balances:
        debit = costs.get(key, 0)
        amount = after - before + (debit if debit <= before else 0)
        # A tick can explain part of this gain. Other recovery on the same reading or at
        # the same time remains available even if the trial skipped the utility cast.
        index = links.get(id(e))
        if index is not None and e.ev == "SPELL_PERIODIC_ENERGIZE":
            linked = min(amount, _tick_mana(e))
            if linked > 0:
                yield when, linked, index
                amount -= linked
        if amount > 0:
            yield when, amount, None


def recovery(events, healer, start, pool):
    """Estimate recovered mana from consecutive readings. Return pull seconds and mana points."""
    gains: dict[float, float] = {}
    for when, amount, _ in credits(events, healer, start, pool, {}):
        gains[when] = gains.get(when, 0) + amount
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
    sacrifices, ticks = {}, {}
    for e in rows:
        key = e.spell_id, e.dst
        if e.ev == "SPELL_CAST_SUCCESS":
            latest[key if e.dst in enemies else (e.spell_id, None)] = indices[id(e)]
            if e.spell_id and e.spell_name == "Dark Sacrifice":
                sacrifices[e.spell_id] = indices[id(e)]
            continue
        # All 219 self ticks followed a success with this caster and spell ID. Keep the
        # utility cast separate from attacks, including a tick just before a refresh.
        if (e.ev == "SPELL_PERIODIC_ENERGIZE" and e.src == e.dst and e.spell_name == "Dark Sacrifice"
                and e.spell_id in sacrifices):
            ticks[id(e)] = sacrifices[e.spell_id]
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
    return links, ticks


def recorded(events, healer, enemies, start, costs=None):
    """Return casts and cast indices for attacks and Dark Sacrifice ticks by native event identity."""
    if costs is None:
        costs = payments(events, healer)
    rows = [e for e, _ in events if e.src == healer]
    successes = list(_successes(rows, start))
    links, ticks = _links(rows, enemies, successes)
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
    links.update((key, value) for key, value in ticks.items() if value in indices)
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
