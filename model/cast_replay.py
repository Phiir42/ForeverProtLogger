"""Replay supplied cast times against spell rules, mana payments and timed combat observations."""
from bisect import bisect_right
from collections.abc import Iterable, Iterator
from collections import defaultdict
from dataclasses import dataclass, fields, replace
from math import ceil, inf, isfinite
from operator import attrgetter
from typing import Any
from model.procs import Wisdom


FURY = "Seal of Fury"
CRUSADER = "Seal of the Crusader"
WISDOM = "Seal of Wisdom"
GROUND = "Consecration"
JUDGEMENTS = ("Judgement", "Swift Judgement")
TARGETED = (*JUDGEMENTS, "Holy Strike")
EPSILON = 1e-8
DEFAULT_GCD = 1.5


@dataclass(frozen=True, slots=True)
class Action:
    """One ability: mana cost, cooldown, GCD, expected threat and prevented damage per cast, legal windows."""
    cost: float
    cooldown: float = 0
    gcd: bool | float = True
    threat: float = 0
    crusader_threat: float = 0
    prevention: float = 0
    legal_windows: tuple = ()
    searchable: bool = True
    mana_gain: float = 0
    seal: str | None = None
    requires_target: bool = False
    cast_time: float = 0
    family: str | None = None
    ground_primary_threat_per_tick: float | None = None
    ground_extra_threat_per_tick: float | None = None
    ground_crusader_threat_per_tick: float | None = None

    def gcd_seconds(self, default: float) -> float:
        return default if self.gcd is True else float(self.gcd)


@dataclass(frozen=True, slots=True)
class RotationRules:
    """One replay's character and encounter: max mana, the actions, passive threat, damage and mana per second."""
    max_mana: float
    actions: dict[str, Action]
    base_threat_per_second: float = 0
    locked_melee_threat_per_second: float = 0
    base_mana_per_second: float = 0
    base_damage_per_second: float = 0
    spirit_mana_per_second: float = 0
    gcd: float = DEFAULT_GCD
    fury_duration: float = 30
    crusader_seal_duration: float = 30
    crusader_debuff_duration: float = 40
    wisdom_duration: float = 30
    wisdom_debuff_duration: float = 40
    fury_threat_per_second: float = 0
    fury_prevention_per_second: float = 0
    crusader_fury_threat_per_second: float = 0
    crusader_fury_prevention_per_second: float = 0
    shield_duration: float = 10
    shield_charges: int | None = None
    shield_procs_per_second: float = 0
    shield_threat_per_proc: float = 0
    shield_prevention_per_proc: float = 0
    shield_mana_per_second: float = 0
    shield_mana_per_proc: float = 0
    shield_crusader_threat_per_proc: float = 0
    shield_fury_threat_per_proc: float = 0      # Seal of Fury on the Reckoning swings a Holy Shield block brings
    shield_fury_prevention_per_proc: float = 0  # and its absorb on them
    shield_crusader_fury_threat_per_proc: float = 0       # Crusader's bonus on those seal hits
    shield_crusader_fury_prevention_per_proc: float = 0
    melee_swing_seconds: float = 0   # for a described fight (rotation_theory): your swings refresh Crusader's debuff
    shield_refund_icd: float = 3
    shield_refund_mana: float = 0
    shield_refund_extra_per_proc: float = 0
    consecration_ticks: int = 8
    consecration_tick_interval: float = 1
    consecration_threat_per_tick: float = 0
    consecration_primary_threat_per_tick: float | None = None
    consecration_extra_threat_per_tick: float = 0
    consecration_crusader_threat_per_tick: float = 0
    wisdom_mana_per_second: float = 0
    judged_mana_per_second: float = 0
    wisdom: Wisdom | None = None


@dataclass(frozen=True, slots=True)
class Result:
    """A simulated cast sequence: total threat, prevented and taken damage, ending mana, and the
    problems found with each cast (no target, no active seal, an unsupported action)."""
    casts: tuple
    threat: float
    prevented: float
    damage_taken: float
    mana_remaining: float
    issues: tuple
    early_threat: float
    wisdom_mana: float = 0
    spirit_delay: float = 0
    wisdom_kept: float = 0


@dataclass(slots=True)
class _State:
    time: float
    mana: float
    mana_cap: float
    ready: tuple
    gcd_ready: float
    seal: str | None
    seal_end: float
    crusader_end: float
    wisdom_end: float
    shield_end: float
    charges: float
    next_tick: float
    ticks: int
    spirit_start: float
    crusader_limit: float = inf
    completes_at: float = inf
    pending: str | None = None
    ground_spell: str = GROUND
    shield_spent_at: float = -inf
    recent_refunds: tuple = ()
    wisdom_mana: float = 0
    wisdom_kept: float = 0
    threat: float = 0
    prevented: float = 0
    damage: float = 0
    early_threat: float = 0
    casts: tuple = ()
    issues: tuple = ()


# All fields are immutable. Read constructor arguments in field order when copying an intermediate state.
_state_args = attrgetter(*(f.name for f in fields(_State) if f.init))


def _check_fight(rules: "RotationRules", duration: float, mana_events: Iterable[tuple]) -> None:
    """Raise ValueError for a fight _Fight can't replay."""
    if not isfinite(duration) or duration <= 0 or not isfinite(rules.max_mana) or rules.max_mana <= 0:
        raise ValueError("Positive fight duration and maximum mana are required")
    if rules.gcd <= 0 or rules.consecration_tick_interval <= 0:
        raise ValueError("Positive GCD and Consecration tick interval are required")
    if rules.wisdom and (rules.wisdom_mana_per_second or rules.judged_mana_per_second
                         or any(event[2] in (WISDOM, "Judgement of Wisdom") for event in mana_events)):
        raise ValueError("Use only one Wisdom income model")


def _family_timers(families: dict[str, str], initial_cooldowns: dict[str, float] | None) -> dict[str, float]:
    """{cooldown family: seconds left} at the start, each family taking its longest member's remaining cooldown."""
    timers: dict[str, float] = {family: 0 for family in families.values()}
    for name, remaining in (initial_cooldowns or {}).items():
        family = families.get(name, name)
        if family in timers:
            timers[family] = max(timers[family], remaining)
    return timers


def _fight_events(rules: "RotationRules", duration: float, marks: Iterable[float],
                  shield_opportunities: Iterable[tuple] | None, crusader_refresh_times: Iterable[float],
                  mana_events: Iterable[tuple], shield_refund_events: Iterable[tuple] | None,
                  mana_caps: Iterable[tuple[float, float]]) -> tuple[float, list[float], list[list]]:
    """(starting mana cap, event times, event values): at each time inside the fight, [Holy Shield block chance,
    Crusader refresh, mana events, shield refunds, new mana cap]. marks are times that need an event of their own
    (target count changes and blocked window bounds)."""
    events: defaultdict[float, list] = defaultdict(lambda: [0.0, False, [], [], None])
    for t in marks:
        if 0 < t <= duration:
            events[t]
    for t, probability in shield_opportunities or ():
        if 0 <= t <= duration:
            events[t][0] += probability
    for t in crusader_refresh_times:
        if 0 <= t <= duration:
            events[t][1] = True
    for t, amount, requires in mana_events:
        if 0 <= t <= duration:
            events[t][2].append((amount, requires))
    for t, amount, observed_shield, base_fraction in shield_refund_events or ():
        if 0 <= t <= duration:
            events[t][3].append((amount, observed_shield, base_fraction))
    initial_cap = rules.max_mana
    for t, cap in sorted(mana_caps):
        if not isfinite(cap) or cap <= 0:
            raise ValueError("A maximum mana change requires positive capacity")
        if t <= 0:
            initial_cap = cap
        elif t <= duration:
            events[t][4] = cap
    times = sorted(events)
    return initial_cap, times, [events[t] for t in times]


@dataclass(frozen=True)
class Opening:
    """The state a fight starts in, each in seconds left unless named otherwise: the active seal (None: no seal) and
    its time left (None: the seal's full duration), cooldowns by spell, the global cooldown, Holy Shield's time and
    charges (None: the rules' full charges), the Judgement of the Crusader debuff and its cast limit, Consecration's
    time and which rank laid it, the wait before Spirit regeneration resumes, Judgement of Wisdom on the target, and
    the internal cooldown left on Holy Shield's mana refund."""
    seal: str | None = None
    seal_remaining: float | None = None
    cooldowns: dict | None = None
    gcd_remaining: float = 0
    shield_remaining: float = 0
    shield_charges: float | None = None
    crusader_remaining: float = 0
    crusader_limit: float = inf
    consecration_remaining: float = 0
    consecration_action: str = GROUND
    spirit_delay: float = 0
    wisdom_remaining: float = 0
    refund_icd_remaining: float = 0


@dataclass(frozen=True)
class FightEvents:
    """What happens during a fight at recorded times: (time, enemy count) steps, Holy Shield's block opportunities
    and refunds (None: modeled from the rules), Judgement of the Crusader refreshes and windows, mana gains and caps,
    windows when you cannot act, Holy Shield windows seen in the log and the charges spent, and per-window Crusader
    cast limits."""
    target_counts: tuple = ()
    shield_opportunities: tuple | None = None
    crusader_refresh_times: tuple = ()
    mana_events: tuple = ()
    blocked_windows: tuple = ()
    shield_refund_events: tuple | None = None
    observed_shield_windows: tuple = ()
    spent_shields: tuple = ()
    mana_caps: tuple = ()
    crusader_windows: tuple = ()
    crusader_cast_limits: dict | None = None


OPENING_FIELDS = {"initial_" + f.name: f.name for f in fields(Opening)}
EVENT_FIELDS = {f.name for f in fields(FightEvents)}


def make_fight(rules: "RotationRules", duration: float, **settings: Any) -> "_Fight":
    """A _Fight from replay's keyword settings: `initial_<name>` sets Opening.<name>, the rest are FightEvents
    fields. An unknown keyword raises TypeError."""
    unknown = set(settings) - set(OPENING_FIELDS) - EVENT_FIELDS
    if unknown:
        raise TypeError(f"unknown fight settings: {sorted(unknown)}")
    opening = Opening(**{OPENING_FIELDS[k]: v for k, v in settings.items() if k in OPENING_FIELDS})
    events = FightEvents(**{k: v for k, v in settings.items() if k in EVENT_FIELDS})
    return _Fight(rules, duration, opening, events)


class _Fight:
    """One fight for the payment audit: the rules, length, starting seal, cooldowns and timers, the enemy count over
    time and Holy Shield's block opportunities. Its methods move a _State through the fight and apply casts."""
    payments: list | None = None
    spirit_period: float | None = None
    # Only a recorded replay has evidence for ordering simultaneous mana events.
    post_payment: dict | None = None
    next_instant: tuple[float, str] | None = None
    withheld: float = 0

    def __init__(self, rules: "RotationRules", duration: float, opening: Opening, events: FightEvents):
        o, e = opening, events
        _check_fight(rules, duration, e.mana_events)
        self.rules, self.duration = rules, duration
        self.families = {name: action.family or name for name, action in rules.actions.items()}
        timers = _family_timers(self.families, o.cooldowns)
        indices = {family: i for i, family in enumerate(timers)}
        self.index = {name: indices[family] for name, family in self.families.items()}
        self.target_times = [t for t, _ in e.target_counts]
        self.target_values = [count for _, count in e.target_counts]
        self.crusader_windows = e.crusader_windows
        self.crusader_cast_limits = e.crusader_cast_limits or {}
        self.blocked_windows = tuple((start, end) for start, end in e.blocked_windows if end > start)
        self.observed_shield_windows = tuple(e.observed_shield_windows)
        self.spent_shields = tuple(e.spent_shields)
        self.charges = inf if rules.shield_charges is None else rules.shield_charges
        self.initial_charges = self.charges if o.shield_charges is None else o.shield_charges
        self.timed_shield = e.shield_opportunities is not None
        self.timed_refunds = e.shield_refund_events is not None
        initial_cap, self.event_times, self.event_values = _fight_events(
            rules, duration, (*self.target_times, *(bound for window in self.blocked_windows for bound in window)),
            e.shield_opportunities, e.crusader_refresh_times, e.mana_events, e.shield_refund_events, e.mana_caps)
        self.seal_durations: dict[str | None, float] = {
            CRUSADER: rules.crusader_seal_duration, FURY: rules.fury_duration, WISDOM: rules.wisdom_duration}
        seal_remaining = o.seal_remaining
        if seal_remaining is None:
            seal_remaining = self.seal_durations.get(o.seal, rules.fury_duration)
        self.initial = _State(
            0.0, 0.0, initial_cap, tuple(timers.values()),
            o.gcd_remaining, o.seal, seal_remaining,
            min(o.crusader_remaining, o.crusader_limit),
            o.wisdom_remaining,
            o.shield_remaining, self.initial_charges if o.shield_remaining > 0 else 0.0,
            inf, 0, o.spirit_delay, crusader_limit=o.crusader_limit)
        if o.consecration_remaining > 0:
            state = self.initial
            state.ticks = min(rules.consecration_ticks,
                              int((o.consecration_remaining + EPSILON) / rules.consecration_tick_interval) + 1)
            state.next_tick = max(0,
                                  o.consecration_remaining - (state.ticks - 1) * rules.consecration_tick_interval)
            state.ground_spell = o.consecration_action
        if o.refund_icd_remaining > 0:
            self.initial.recent_refunds = ((o.refund_icd_remaining - rules.shield_refund_icd, 1.0),)

    def start(self, mana: float) -> _State:
        if not isfinite(mana) or mana < 0 or mana > max(self.initial.mana_cap, self.rules.max_mana) + EPSILON:
            raise ValueError("Starting mana must be between zero and maximum mana")
        state = replace(self.initial, mana=min(mana, self.initial.mana_cap))
        # Native opportunities at pull start precede the first controllable cast.
        return self.advance(state, 0, include_start=True)

    def targets(self, time: float) -> int:
        i = bisect_right(self.target_times, time) - 1
        return self.target_values[i] if i >= 0 else 1

    def has_crusader(self, state: _State, time: float) -> bool:
        return state.crusader_end > time + EPSILON and self.targets(time) > 0

    def crusader_limit(self, time: float, name: str) -> float:
        """A new Judgement may select a different enemy after an earlier target dies."""
        if (time, name) in self.crusader_cast_limits:
            return self.crusader_cast_limits[time, name]
        if not self.crusader_windows:
            return inf
        # With no target ID the bonus is supported only while all possible
        # recipients remain in contact. Later arrivals cannot inherit it.
        return min((end for start, end in self.crusader_windows if start <= time < end), default=time)

    def active_seal(self, state: _State, time: float) -> str | None:
        return state.seal if state.seal_end > time + EPSILON else None

    def incapacitated(self, time: float) -> bool:
        return any(start <= time < end for start, end in self.blocked_windows)

    def add_threat(self, state: _State, amount: float, time: float) -> None:
        state.threat += amount
        state.early_threat += amount * (1 - time / self.duration)

    def shield_procs(self, state: _State, count: float, time: float) -> float:
        r = self.rules
        procs = min(state.charges, count)
        state.charges -= procs
        if procs > 0:
            state.shield_spent_at = time
        threat = r.shield_threat_per_proc
        crusader = self.has_crusader(state, time)
        if crusader:
            threat += r.shield_crusader_threat_per_proc
        if self.active_seal(state, time) == FURY:
            threat += r.shield_fury_threat_per_proc
            state.prevented += procs * r.shield_fury_prevention_per_proc
            if crusader:
                threat += r.shield_crusader_fury_threat_per_proc
                state.prevented += procs * r.shield_crusader_fury_prevention_per_proc
        self.add_threat(state, procs * threat, time)
        state.prevented += procs * r.shield_prevention_per_proc
        state.mana = min(state.mana_cap, state.mana + procs * r.shield_mana_per_proc)
        return procs

    def refund(self, state: _State, time: float, amount: float, probability: float, *,
               postpone: bool = False) -> None:
        """Apply a fractional return with an expected occupancy of the internal cooldown."""
        r = self.rules
        recent = tuple((t, p) for t, p in state.recent_refunds if time - t < r.shield_refund_icd - 0.025)
        actual = max(0, 1 - sum(p for _, p in recent)) * max(0, min(1, probability))
        if actual > EPSILON:
            recent += ((time, actual),)
            if postpone:
                self.withheld += amount * actual
            else:
                state.mana = min(state.mana_cap, state.mana + amount * actual)
        state.recent_refunds = recent

    def consecration_tick(self, state: _State, time: float) -> None:
        r = self.rules
        targets = self.targets(time)
        ground = r.actions.get(state.ground_spell)
        primary, extra, crusader = (r.consecration_primary_threat_per_tick, r.consecration_extra_threat_per_tick,
                                    r.consecration_crusader_threat_per_tick)
        if ground is not None:
            if ground.ground_primary_threat_per_tick is not None:
                primary = ground.ground_primary_threat_per_tick
            if ground.ground_extra_threat_per_tick is not None:
                extra = ground.ground_extra_threat_per_tick
            if ground.ground_crusader_threat_per_tick is not None:
                crusader = ground.ground_crusader_threat_per_tick
        if primary is not None:
            threat = min(targets, 4) * primary + max(0, targets - 4) * extra
        else:
            threat = r.consecration_threat_per_tick if targets else 0.0
        if self.has_crusader(state, time):
            threat += crusader
        self.add_threat(state, threat, time)
        state.ticks -= 1
        state.next_tick = time + r.consecration_tick_interval if state.ticks else inf

    def accumulate(self, state: _State, start: float, end: float) -> None:
        """Add to state what accrues between start and end without a cast: passive and Seal of Fury threat, Crusader's
        prevented damage, mana from base regen, spirit, Holy Shield refunds and Wisdom, capped at the mana pool."""
        r = self.rules
        seconds = end - start
        engaged = self.targets(start) > 0
        can_attack = not self.incapacitated(start)
        if engaged:
            passive = r.base_threat_per_second - (0 if can_attack else r.locked_melee_threat_per_second)
            self.add_threat(state, seconds * passive, (start + end) / 2)
            state.damage += seconds * r.base_damage_per_second
        if engaged and can_attack and state.seal == FURY:
            seal_end = min(state.seal_end, end)
            if seal_end > start:
                active = seal_end - start
                self.add_threat(state, active * r.fury_threat_per_second, (start + seal_end) / 2)
                state.prevented += active * r.fury_prevention_per_second
                debuff_end = min(seal_end, state.crusader_end)
                if debuff_end > start:
                    overlap = debuff_end - start
                    self.add_threat(state, overlap * r.crusader_fury_threat_per_second, (start + debuff_end) / 2)
                    state.prevented += overlap * r.crusader_fury_prevention_per_second
        recovery = max(0, end - max(start, state.spirit_start))
        if self.spirit_period and state.spirit_start > 0 and recovery:
            # Count boundaries relative to recovery onset so unrelated events cannot add ticks.
            first = max(0, start - state.spirit_start)
            recovery = (spirit_credit(end - state.spirit_start, self.spirit_period)
                        - spirit_credit(first, self.spirit_period))
        income = r.base_mana_per_second * seconds + r.spirit_mana_per_second * recovery
        wisdom_income: float = 0
        if engaged and can_attack:
            if state.seal == WISDOM:
                wisdom_income += r.wisdom_mana_per_second * max(0, min(end, state.seal_end) - start)
            wisdom_income += r.judged_mana_per_second * max(0, min(end, state.wisdom_end) - start)
        shield_seconds: float = 0
        shield_end = min(state.shield_end, end)
        if engaged and can_attack and shield_end > start and state.charges > EPSILON:
            shield_seconds = shield_end - start
            if self.timed_shield:
                income += shield_seconds * r.shield_mana_per_second
            elif r.shield_procs_per_second > 0:
                shield_seconds = min(shield_seconds, state.charges / r.shield_procs_per_second)
                # pieces split where Crusader's debuff or Seal of Fury ends, so each piece is priced at one state
                cuts = sorted({0.0, shield_seconds,
                               *(x for x in (state.crusader_end - start, state.seal_end - start)
                                 if 0 < x < shield_seconds)})
                for a, b in zip(cuts, cuts[1:]):
                    self.shield_procs(state, r.shield_procs_per_second * (b - a), start + (a + b) / 2)
                income += shield_seconds * r.shield_mana_per_second
        if engaged and can_attack and r.wisdom:
            w = r.wisdom
            def swings(until: float) -> float:
                active = max(0, min(end, until) - start)
                block_time = min(active, shield_seconds)
                return max(0, active * w.swings + block_time * w.shield_swings)
            gain = swings(state.wisdom_end) * w.gain("Melee", False, True)
            if state.seal == WISDOM:
                gain += swings(state.seal_end) * w.gain("Melee", True, False)
            wisdom_income += gain
        if wisdom_income:
            # Continuous income has no individual swing timestamps. Credit
            # other simultaneous income first when attributing overflow.
            state.wisdom_mana += wisdom_income
            state.wisdom_kept += min(wisdom_income, max(0, state.mana_cap - state.mana - income))
            income += wisdom_income
        state.mana = min(state.mana_cap, state.mana + income)

    def advance(self, state: _State, to: float, *, include_start: bool = False) -> _State:
        """A copy of state moved forward to time to: accrues income between events (accumulate), Consecration ticks,
        cast completions and recorded fight events in order. Raises ValueError when to is before the state's time."""
        if to < state.time - EPSILON:
            raise ValueError("Fight events must be ordered")
        result = _State(*_state_args(state))
        events = self.event_times
        index = 0 if include_start else bisect_right(events, state.time)
        start = state.time
        while True:
            event_time = events[index] if index < len(events) else inf
            tick_time = result.next_tick
            end = min(event_time, tick_time, result.completes_at, to)
            if end > start:
                self.accumulate(result, start, end)
            if tick_time <= end + EPSILON:
                self.consecration_tick(result, end)
            if event_time <= end:
                self.fight_event(result, self.event_values[index], end)
                index += 1
            # Match _fits when floating-point addition puts completion just past a deadline.
            if result.pending is not None and result.completes_at <= end + EPSILON:
                self.finish_cast(result, result.pending, end)
                result.completes_at, result.pending = inf, None
            if end >= to:
                result.time = to
                return result
            start = end

    def fight_event(self, result: _State, values: list, end: float) -> None:
        """Apply one recorded fight event at time end: mana cap, Holy Shield procs, debuff refreshes, mana gains and
        Shield Specialization refunds."""
        procs, refresh, mana, refunds, cap = values
        if cap is not None:
            result.mana_cap = cap
            result.mana = min(result.mana, cap)
        shield_active = end < result.shield_end and result.charges > EPSILON and not self.incapacitated(end)
        used = self.shield_procs(result, procs, end) if procs and shield_active else 0.0
        if refresh and self.has_crusader(result, end):
            result.crusader_end = min(result.crusader_limit, end + self.rules.crusader_debuff_duration)
        if refresh and end < result.wisdom_end:
            result.wisdom_end = end + self.rules.wisdom_debuff_duration
        late_gains, late_refunds = self.late_credits(result, end)
        for i, (amount, requires) in enumerate(mana):
            eligible = (not requires or requires == self.active_seal(result, end)
                        or requires == "Judgement of Wisdom" and end < result.wisdom_end)
            if eligible:
                if i in late_gains:
                    self.withheld += amount
                else:
                    result.mana = min(result.mana_cap, max(0, result.mana + amount))
        for i, (amount, observed_shield, base_fraction) in enumerate(refunds):
            fraction = (base_fraction if observed_shield and not (shield_active or self.shield_in_play(result, end))
                        else 1)
            self.refund(result, end, amount, fraction, postpone=i in late_refunds)
        if self.timed_refunds and used and self.rules.shield_refund_mana:
            # Expected charges can outlast a recorded shield. A moved cast gets its own opportunities.
            cast_at = result.shield_end - self.rules.shield_duration
            exhausted = any(abs(a - cast_at) <= .025 and end >= b for a, b in self.spent_shields)
            if not exhausted and not any(a <= end < b for a, b in self.observed_shield_windows):
                ref_mana = self.rules.shield_refund_mana * result.mana_cap / self.rules.max_mana
                self.refund(result, end, ref_mana,
                            used * self.rules.shield_refund_extra_per_proc)

    def late_credits(self, result: _State, end: float) -> tuple[tuple, tuple]:
        """(mana gain indices, refund indices) of the event at end whose credit waits for this replay's payment at
        the same time. Eligibility and refund cooldowns still use the original event time."""
        if self.post_payment:
            payment = self.next_instant
            if result.pending is not None and result.completes_at <= end + EPSILON:
                payment = (end, result.pending)
            if payment and payment[0] == end:
                return self.post_payment.get(payment, ((), ()))
        return (), ()

    def shield_in_play(self, result: _State, end: float) -> bool:
        """Whether a Holy Shield block was spent within 25 ms of end, or the recorded cast matched to the current
        shield covers end. A matched cast retains its observed block even if expected charges ran out earlier."""
        if end - result.shield_spent_at <= 0.025:
            return True
        return any(abs(start - (result.shield_end - self.rules.shield_duration)) <= .025
                   and start - .025 <= end <= stop + .025 for start, stop in self.observed_shield_windows)

    def can_cast(self, state: _State, name: str, tolerance: float = EPSILON) -> bool:
        """Search stops at the first failed check. Replay collects every reason in rule order."""
        return next(self._issues(state, name, tolerance), None) is None

    def problems(self, state: _State, name: str, tolerance: float = EPSILON) -> list[str]:
        return list(self._issues(state, name, tolerance))

    def _issues(self, state: _State, name: str, tolerance: float) -> Iterator[str]:
        a = self.rules.actions[name]
        time = state.time
        if state.ready[self.index[name]] > time + tolerance:
            yield "cooldown"
        if a.gcd and state.gcd_ready > time + tolerance:
            yield "global cooldown"
        if state.completes_at != inf:
            yield "still casting"
        if state.mana + EPSILON < a.cost:
            yield f"{a.cost - state.mana:.1f} mana short"
        if a.legal_windows and not any(start <= time < end for start, end in a.legal_windows):
            yield "outside eligibility window"
        if self.blocked_windows and any(
                time < end - tolerance and (start + tolerance <= time + EPSILON
                                            or a.cast_time > 0 and time + a.cast_time > start + tolerance)
                for start, end in self.blocked_windows):
            yield "player incapacitated"
        if (a.requires_target or name in TARGETED) and not self.targets(time):
            yield "no target"
        if name in JUDGEMENTS and self.active_seal(state, time) is None:
            yield "no active seal"

    def cast(self, state: _State, name: str, problems: Iterable[str] = ()) -> _State:
        r = self.rules
        a = r.actions[name]
        time = state.time
        result = _State(*_state_args(state))
        result.casts = (*state.casts, (time, name))
        if problems:
            result.issues += tuple((time, name, reason) for reason in problems)
        i = self.index[name]
        result.ready = (*state.ready[:i], time + a.cast_time + a.cooldown, *state.ready[i + 1:])
        if a.gcd:
            result.gcd_ready = time + a.gcd_seconds(r.gcd)
        if "player incapacitated" in problems:
            return result
        if a.cast_time > 0:
            result.completes_at, result.pending = time + a.cast_time, name
        else:
            self.finish_cast(result, name, time)
        return result

    def finish_cast(self, result: _State, name: str, time: float) -> None:
        """Apply a completed cast of name at time to result: pay its mana, start the five-second spirit rule, credit
        Wisdom returns, apply its threat, prevented damage, seal, Judgement debuff, Holy
        Shield charges or ground ticks."""
        r = self.rules
        a = r.actions[name]
        # Hammer of Wrath can regenerate mana during its cast. Eligibility
        # still requires the full cost at the start, before that income.
        if self.payments is not None:
            self.payments.append((time, name, result.mana, a.cost))
        if a.cost or a.mana_gain:
            result.mana = min(result.mana_cap, max(0, result.mana - a.cost) + a.mana_gain)
        if self.withheld:
            result.mana = min(result.mana_cap, result.mana + self.withheld)
            self.withheld = 0
        if a.cost:
            result.spirit_start = time + 5
        active_seal = self.active_seal(result, time)
        has_crusader = self.has_crusader(result, time)
        if r.wisdom and self.targets(time):
            trigger = "Judgement of Fury" if name in JUDGEMENTS and active_seal == FURY else self.families[name]
            gain, kept = r.wisdom.cast_gain(trigger, active_seal == WISDOM, time < result.wisdom_end,
                                            result.mana_cap - result.mana)
            result.wisdom_mana += gain
            result.wisdom_kept += kept
            result.mana = min(result.mana_cap, result.mana + kept)
        if name in JUDGEMENTS:
            if active_seal == CRUSADER:
                result.crusader_limit = self.crusader_limit(time, name)
                result.crusader_end = min(result.crusader_limit, time + r.crusader_debuff_duration)
                result.wisdom_end = 0
            elif active_seal == WISDOM:
                result.wisdom_end = time + r.wisdom_debuff_duration
                result.crusader_end = 0
            elif active_seal == FURY:
                self.add_threat(result, a.threat + a.crusader_threat * has_crusader, time)
        else:
            if not a.requires_target or self.targets(time):
                self.add_threat(result, a.threat + a.crusader_threat * has_crusader, time)
        result.prevented += a.prevention
        new_seal = a.seal or (name if name in self.seal_durations else None)
        if new_seal:
            result.seal = new_seal
            result.seal_end = time + self.seal_durations.get(new_seal, r.fury_duration)
        if name == "Holy Shield":
            result.shield_end = time + r.shield_duration
            result.charges = self.charges
        elif self.families[name] == GROUND:
            result.next_tick = time + r.consecration_tick_interval
            result.ticks = r.consecration_ticks
            result.ground_spell = name

    def result(self, state: _State) -> Result:
        # absorbs and Holy Shield's blocks can't prevent more than came in (low-level enemies); rules with no
        # incoming damage (base_damage_per_second 0) leave the damage unmodeled, not zero
        prevented = min(state.prevented, state.damage) if state.damage > 0 else state.prevented
        return Result(state.casts, state.threat, prevented, max(0, state.damage - state.prevented),
                      state.mana, state.issues, state.early_threat,
                      state.wisdom_mana, max(0, state.spirit_start - state.time), state.wisdom_kept)


def spirit_credit(elapsed: float, period: float) -> float:
    """Hypothetical seconds credited in full periods, starting just after the five-second delay."""
    return max(0, ceil((elapsed - EPSILON) / period)) * period


def replay(rules: RotationRules, duration: float, start_mana: float, casts: Iterable[tuple[float, str]], *,
           tolerance: float = 0.025, ledger: list | None = None, payments: list | None = None,
           observed_durations: dict | None = None, post_payment: dict | None = None,
           spirit_period: float | None = None, **fight: object) -> Result:
    """Replay native timestamps and report casts that disagree with the modeled rules."""
    encounter = make_fight(rules, duration, **fight)
    if spirit_period is not None:
        if not isfinite(spirit_period) or spirit_period <= EPSILON:
            raise ValueError("Spirit period must be positive and finite")
        encounter.spirit_period = spirit_period
    encounter.payments = payments
    if post_payment:
        # The two index sets refer to ordinary gains and shield refunds at
        # (success time, action). A skipped cast must not consume a gain.
        encounter.post_payment = post_payment
        casts = tuple(casts)

        def instant(time: float, name: str) -> tuple[float, str] | None:
            if (time, name) not in post_payment or encounter.incapacitated(time):
                return None
            action = rules.actions.get(name)
            if action and action.cost and not (observed_durations or {}).get((time, name), action.cast_time):
                return time, name
            return None

        if casts:
            encounter.next_instant = instant(*casts[0])
    state = encounter.start(start_mana)
    for time, name in casts:
        if not 0 <= time <= duration:
            raise ValueError(f"Cast outside the modeled fight: {time:g}s {name}")
        if post_payment:
            encounter.next_instant = instant(time, name)
        state = encounter.advance(state, time)
        if ledger is not None:
            ledger.append((time, name, state.mana, rules.actions[name].cost if name in rules.actions else None))
        if name in rules.actions:
            # A logged cast can take longer than its tooltip. Keep that delay out of hypothetical casts.
            elapsed = (observed_durations or {}).get((time, name))
            if elapsed is not None:
                if not isfinite(elapsed) or elapsed < 0:
                    raise ValueError("Invalid measured cast duration")
                actual = replace(rules.actions[name], cast_time=elapsed)
                encounter.rules = replace(rules, actions={**rules.actions, name: actual})
            state = encounter.cast(state, name, encounter.problems(state, name, tolerance))
            if encounter.withheld:
                # Incapacitation prevented finish_cast, but the gain still occurred.
                state.mana = min(state.mana_cap, state.mana + encounter.withheld)
                encounter.withheld = 0
            if elapsed is not None:
                encounter.rules = rules
        else:
            state.issues += ((time, name, "unsupported action"),)
    return encounter.result(encounter.advance(state, duration))
