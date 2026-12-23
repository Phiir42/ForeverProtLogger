"""Reconstruct one party healer's casts and share its time and mana with generated heals."""
from collections import defaultdict, deque
from dataclasses import dataclass
from math import inf, isfinite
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


def _gains(events, healer, start, costs):
    """Yield pull seconds, mana and the reading that shows it.

    A gain is the change since the last balance plus the prices charged for the casts in between. Less
    the prices of the recorded casts these gains add up to the recorded balance at every reading, also
    after a buff changed the healer's maximum mana. A trial caps them at the first recorded maximum.
    """
    previous = paid_at = None
    paid = 0.0
    for e, _ in events:
        t = round(e.t - start, 6)
        if e.adv and e.adv[log.A_GUID] == healer and len(e.adv) > log.A_POWMAX:
            value, _ = mana_reading(e, healer)
            if value is not None:
                if previous is None or paid_at != t:
                    if previous is not None:
                        yield t, value - previous + paid, e
                    previous, paid = value, 0.0
                elif value > previous:
                    # A reading at the time of a success may still precede its payment. Count the
                    # visible gain one tick after the cast. The next reading settles the payment.
                    yield round(t + .000001, 6), value - previous, e
                    previous = value
        if e.src == healer and e.ev == "SPELL_CAST_SUCCESS":
            paid += costs.get(id(e)) or 0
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


def credits(events, healer, start, links, costs=None):
    """Yield pull seconds, estimated mana and the required cast index, if any, per reading.

    Losses are left out. With the prices of all recorded casts the gains give the last recorded balance in
    485 of 491 development pulls. The other six have a loss: a mana drain in two, the healer's death in two
    and at most 7 mana in two (parser validation).
    """
    if not healer:
        return
    if costs is None:
        costs = payments(events, healer)
    for when, amount, e in _gains(events, healer, start, costs):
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


def recovery(events, healer, start):
    """Estimate recovered mana from consecutive readings. Return pull seconds and mana points."""
    gains: dict[float, float] = {}
    for when, amount, _ in credits(events, healer, start, {}):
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


@dataclass(frozen=True)
class Cast:
    """Pull seconds of a recorded attempt, the target if known and mana payable once on success.

    heal is empty for an attack or utility cast, "direct" or "hot" for a heal whose effects were all on the
    target, and "other" for one that passed on, helped several players or had no effect in this pull.
    """
    start: float
    success: float
    target: str | None
    cost: float | None
    offensive: bool = True
    next: float = inf  # Start of the same healer's next recorded cast of any kind.
    heal: str = ""

    @property
    def release(self):
        # Judgement. Honor a measured cast interval. Estimate only unpaired successes as instant
        # spells taking the 1.5 s Renew GCD. The log overrules that estimate: the next cast began
        # sooner after 783 of 1,933 instants (25 development logs, parser validation). Match
        # party_battle's microsecond clock.
        if self.start < self.success:
            return self.success
        return max(self.success, min(self.next, round(self.start + HEALER_GCD, 6)))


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


def _heal_links(rows, successes):
    """Return the index of the success that each recorded heal needs, by native event identity.

    A direct heal needs the cast of its spell at the same time, else the latest earlier one on the same player.
    A tick needs the latest earlier one. Prayer of Mending passes on, so it needs its latest cast on anyone.
    The rest was cast before the pull or is passive.
    """
    indices = {id(e): i for i, (e, _, _) in enumerate(successes)}
    same_time = {(e.t, e.spell_name): i for i, (e, _, _) in enumerate(successes)}
    latest: dict[tuple, int] = {}
    links = {}
    for e in rows:
        if e.ev == "SPELL_CAST_SUCCESS":
            latest[e.spell_name, e.dst] = latest[e.spell_name, None] = indices[id(e)]
        elif e.ev in healer_observations.HEAL_EVENTS:
            index = same_time.get((e.t, e.spell_name)) if e.ev == "SPELL_HEAL" else None
            if index is None:
                passed = e.spell_name in healer_observations.MENDING
                index = latest.get((e.spell_name, None if passed else e.dst))
            if index is not None:
                links[id(e)] = index
    return links


def _heal_kind(e, effects):
    """How the healer chose this cast, from the heals it caused."""
    if not effects or e.spell_name in healer_observations.MENDING or any(effect.dst != e.dst for effect in effects):
        return "other"
    return "direct" if any(effect.ev == "SPELL_HEAL" for effect in effects) else "hot"


def recorded(events, healer, enemies, start, costs=None):
    """Return every cast of the healer, and the cast index of each attack, heal and Dark Sacrifice tick that
    needs one by native event identity.
    """
    if costs is None:
        costs = payments(events, healer)
    rows = [e for e, _ in events if e.src == healer]
    successes = list(_successes(rows, start))
    links, ticks = _links(rows, enemies, successes)
    offensive = set(links.values())
    heals = _heal_links(rows, successes)
    effects = defaultdict(list)
    for e in rows:
        if id(e) in heals:
            effects[heals[id(e)]].append(e)
    # Include heals whose ticks lie outside this window. Names come from the two
    # fitted priests' direct heals, Renew and Prayer of Mending (healer_observations).
    healing = {"Heal", "Greater Heal", "Lesser Heal", "Flash Heal", "Renew"} | healer_observations.MENDING
    healing.update(e.spell_name for e in rows if e.ev in healer_observations.HEAL_EVENTS and e.spell_name)
    casts = []
    for index, (e, began, success) in enumerate(successes):
        attack = index in offensive or e.dst in enemies
        heal = _heal_kind(e, effects[index]) if e.spell_name in healing and not attack else ""
        target = e.dst if e.dst and e.dst != "0000000000000000" else None
        later = successes[index + 1][1] if index + 1 < len(successes) else inf
        casts.append(Cast(began, success, target, costs[id(e)], attack, later, heal))
    return tuple(casts), links | ticks | heals


class Schedule:
    """One caster for recorded casts and generated heals. All amounts are mana points.

    offense and heals choose which recorded casts to attempt besides utility.
    """

    def __init__(self, casts, mana, offense=True, end=None, heals=False):
        self.mana = mana
        self.spent = self.offense = self.utility = 0.0
        self.conflicts = self.short = self.unknown = self.unneeded = 0
        self.busy = self.casting_until = self.heal_cost = 0.0
        self.started: tuple[int, Cast] | None = None
        self.completed: set[int] = set()
        self.starts: dict[float, list[tuple[int, Cast]]] = defaultdict(list)
        self.wakes: set[float] = set()
        for index, cast in enumerate(casts):
            if (offense or not cast.offensive) and (heals or not cast.heal) and (end is None or cast.start <= end):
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
        """Pay for a recorded cast that succeeds now. Return whether this trial could."""
        if cast.cost is None:
            self.unknown += 1
        elif not self.pay(cast.cost):
            self.short += 1
            return False
        elif cast.offensive:
            self.offense += cast.cost
        elif not cast.heal:
            self.utility += cast.cost
        self.completed.add(index)
        return True

    def advance(self, t, healer_alive, hp, wanted=None):
        """After incoming damage, settle casts before granting another attempt or starting triage.

        wanted takes the index and cast of a recorded heal and says whether the healer still makes it.
        """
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
            if cast.heal and wanted and not wanted(index, cast):
                self.unneeded += 1
            elif not self.free(t):
                self.conflicts += 1
            elif cast.success > t:
                # The log shows a gain only at the next reading, often the success itself. Payment
                # then decides whether this trial could afford the cast.
                self.busy, self.casting_until = cast.release, cast.success
                self.started = index, cast
            elif self._complete(index, cast):
                self.busy = cast.release

    def metrics(self):
        return dict(healer_offense_spent=self.offense, healer_utility_spent=self.utility,
                    healer_cast_conflicts=self.conflicts, healer_cast_short=self.short,
                    healer_cost_unknown=self.unknown)
