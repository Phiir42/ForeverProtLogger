"""Expected-value simulation and bounded search for timed Protection Paladin casts."""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, fields, replace
from math import ceil, inf, isfinite
from operator import attrgetter
from procs import Wisdom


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
    # Threat added when the cast lands while Holy Shield is up, without spending a charge (Shieldsworn's Holy Strike).
    shield_echo_threat: float = 0
    shield_echo_crusader_threat: float = 0

    def gcd_seconds(self, default):
        return default if self.gcd is True else float(self.gcd)


@dataclass(frozen=True, slots=True)
class RotationRules:
    """One search's character and encounter: max mana, the actions, passive threat, damage and mana per second."""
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
    meets_floor: bool = True
    search_pruned: bool = False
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


# Every field is immutable. Read the constructor arguments in declaration order so a
# search branch can copy a state without inspecting dataclass fields on every cast.
_state_args = attrgetter(*(f.name for f in fields(_State) if f.init))


class _Fight:
    """One fight for the rotation search: the rules, length, starting seal, cooldowns and timers, the enemy count over
    time and Holy Shield's block opportunities. Its methods move a _State through the fight and apply casts."""
    payments = None
    spirit_period = None
    # Only a recorded replay has evidence for ordering simultaneous mana events.
    post_payment = None
    next_instant = None
    withheld = 0

    def __init__(self, rules, duration, *, initial_seal=None, initial_seal_remaining=None,
                 initial_cooldowns=None, initial_gcd_remaining=0, initial_shield_remaining=0,
                 initial_shield_charges=None, initial_crusader_remaining=0, initial_consecration_remaining=0,
                 initial_spirit_delay=0, initial_wisdom_remaining=0, target_counts=(), shield_opportunities=None,
                 crusader_refresh_times=(), mana_events=(), blocked_windows=(), shield_refund_events=None,
                 observed_shield_windows=(), spent_shields=(), initial_refund_icd_remaining=0, initial_consecration_action=GROUND,
                 mana_caps=(), crusader_windows=(), crusader_cast_limits=None, initial_crusader_limit=inf):
        if not isfinite(duration) or duration <= 0 or not isfinite(rules.max_mana) or rules.max_mana <= 0:
            raise ValueError("Positive fight duration and maximum mana are required")
        if rules.gcd <= 0 or rules.consecration_tick_interval <= 0:
            raise ValueError("Positive GCD and Consecration tick interval are required")
        self.rules, self.duration = rules, duration
        if rules.wisdom and (rules.wisdom_mana_per_second or rules.judged_mana_per_second
                             or any(event[2] in (WISDOM, "Judgement of Wisdom") for event in mana_events)):
            raise ValueError("Use only one Wisdom income model")
        self.families = {name: action.family or name for name, action in rules.actions.items()}
        timers = dict.fromkeys(self.families.values(), 0)
        for name, remaining in (initial_cooldowns or {}).items():
            family = self.families.get(name, name)
            if family in timers:
                timers[family] = max(timers[family], remaining)
        indices = {family: i for i, family in enumerate(timers)}
        self.index = {name: indices[family] for name, family in self.families.items()}
        self.target_times = [t for t, _ in target_counts]
        self.target_values = [count for _, count in target_counts]
        self.crusader_windows = crusader_windows
        self.crusader_cast_limits = crusader_cast_limits or {}
        self.blocked_windows = tuple((start, end) for start, end in blocked_windows if end > start)
        self.observed_shield_windows = tuple(observed_shield_windows)
        self.spent_shields = tuple(spent_shields)
        self.charges = inf if rules.shield_charges is None else rules.shield_charges
        self.initial_charges = self.charges if initial_shield_charges is None else initial_shield_charges
        self.timed_shield = shield_opportunities is not None
        self.timed_refunds = shield_refund_events is not None
        events = defaultdict(lambda: [0.0, False, [], [], None])
        boundaries = [bound for window in self.blocked_windows for bound in window]
        for t in (*self.target_times, *boundaries):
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
        self.event_times = sorted(events)
        self.event_values = [events[t] for t in self.event_times]
        self.seal_durations = {CRUSADER: rules.crusader_seal_duration, FURY: rules.fury_duration,
                               WISDOM: rules.wisdom_duration}
        if initial_seal_remaining is None:
            initial_seal_remaining = self.seal_durations.get(initial_seal, rules.fury_duration)
        self.initial = _State(
            0.0, 0.0, initial_cap, tuple(timers.values()),
            initial_gcd_remaining, initial_seal, initial_seal_remaining,
            min(initial_crusader_remaining, initial_crusader_limit),
            initial_wisdom_remaining,
            initial_shield_remaining, self.initial_charges if initial_shield_remaining > 0 else 0.0,
            inf, 0, initial_spirit_delay, crusader_limit=initial_crusader_limit)
        if initial_consecration_remaining > 0:
            state = self.initial
            state.ticks = min(rules.consecration_ticks,
                              int((initial_consecration_remaining + EPSILON) / rules.consecration_tick_interval) + 1)
            state.next_tick = max(0, initial_consecration_remaining - (state.ticks - 1) * rules.consecration_tick_interval)
            state.ground_spell = initial_consecration_action
        if initial_refund_icd_remaining > 0:
            self.initial.recent_refunds = ((initial_refund_icd_remaining - rules.shield_refund_icd, 1.0),)

    def start(self, mana):
        if not isfinite(mana) or mana < 0 or mana > max(self.initial.mana_cap, self.rules.max_mana) + EPSILON:
            raise ValueError("Starting mana must be between zero and maximum mana")
        state = replace(self.initial, mana=min(mana, self.initial.mana_cap))
        # Native opportunities at pull start precede the first controllable cast.
        return self.advance(state, 0, include_start=True)

    def targets(self, time):
        i = bisect_right(self.target_times, time) - 1
        return self.target_values[i] if i >= 0 else 1

    def has_crusader(self, state, time):
        return state.crusader_end > time + EPSILON and self.targets(time) > 0

    def crusader_limit(self, time, name):
        """A new Judgement may select a different enemy after an earlier target dies."""
        if (time, name) in self.crusader_cast_limits:
            return self.crusader_cast_limits[time, name]
        if not self.crusader_windows:
            return inf
        # With no target ID the bonus is supported only while all possible
        # recipients remain in contact. Later arrivals cannot inherit it.
        return min((end for start, end in self.crusader_windows if start <= time < end), default=time)

    def active_seal(self, state, time):
        return state.seal if state.seal_end > time + EPSILON else None

    def incapacitated(self, time):
        return any(start <= time < end for start, end in self.blocked_windows)

    def add_threat(self, state, amount, time):
        state.threat += amount
        state.early_threat += amount * (1 - time / self.duration)

    def shield_procs(self, state, count, time):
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

    def refund(self, state, time, amount, probability, *, postpone=False):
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

    def consecration_tick(self, state, time):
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

    def accumulate(self, state, start, end):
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
        wisdom_income = 0
        if engaged and can_attack:
            if state.seal == WISDOM:
                wisdom_income += r.wisdom_mana_per_second * max(0, min(end, state.seal_end) - start)
            wisdom_income += r.judged_mana_per_second * max(0, min(end, state.wisdom_end) - start)
        shield_seconds = 0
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
            def swings(until):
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

    def advance(self, state, to, *, include_start=False):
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
                procs, refresh, mana, refunds, cap = self.event_values[index]
                if cap is not None:
                    result.mana_cap = cap
                    result.mana = min(result.mana, cap)
                shield_active = end < result.shield_end and result.charges > EPSILON and not self.incapacitated(end)
                used = self.shield_procs(result, procs, end) if procs and shield_active else 0.0
                if refresh and self.has_crusader(result, end):
                    result.crusader_end = min(result.crusader_limit, end + self.rules.crusader_debuff_duration)
                if refresh and end < result.wisdom_end:
                    result.wisdom_end = end + self.rules.wisdom_debuff_duration
                # Eligibility and refund cooldowns still use the original event time.
                # Defer the credit only if this replay will pay at that same time.
                late_gains, late_refunds = (), ()
                if self.post_payment:
                    payment = self.next_instant
                    if result.pending is not None and result.completes_at <= end + EPSILON:
                        payment = (end, result.pending)
                    if payment and payment[0] == end:
                        late_gains, late_refunds = self.post_payment.get(payment, ((), ()))
                for i, (amount, requires) in enumerate(mana):
                    eligible = (not requires or requires == self.active_seal(result, end)
                                or requires == "Judgement of Wisdom" and end < result.wisdom_end)
                    if eligible:
                        if i in late_gains:
                            self.withheld += amount
                        else:
                            result.mana = min(result.mana_cap, max(0, result.mana + amount))
                for i, (amount, observed_shield, base_fraction) in enumerate(refunds):
                    recent_shield = end - result.shield_spent_at <= 0.025
                    # A matched cast retains its observed block even if expected charges ran out earlier.
                    same_cast = observed_shield and any(
                        abs(start - (result.shield_end - self.rules.shield_duration)) <= .025
                        and start - .025 <= end <= stop + .025 for start, stop in self.observed_shield_windows)
                    fraction = base_fraction if observed_shield and not (shield_active or recent_shield or same_cast) else 1
                    self.refund(result, end, amount, fraction, postpone=i in late_refunds)
                if self.timed_refunds and used and self.rules.shield_refund_mana:
                    # Expected charges can outlast a recorded shield. A moved cast gets its own opportunities.
                    cast_at = result.shield_end - self.rules.shield_duration
                    exhausted = any(abs(a - cast_at) <= .025 and end >= b for a, b in self.spent_shields)
                    if not exhausted and not any(a <= end < b for a, b in self.observed_shield_windows):
                        ref_mana = self.rules.shield_refund_mana * result.mana_cap / self.rules.max_mana
                        self.refund(result, end, ref_mana,
                                    used * self.rules.shield_refund_extra_per_proc)
                index += 1
            # Match _fits when floating-point addition puts completion just past a deadline.
            if result.pending is not None and result.completes_at <= end + EPSILON:
                self.finish_cast(result, result.pending, end)
                result.completes_at, result.pending = inf, None
            if end >= to:
                result.time = to
                return result
            start = end

    def can_cast(self, state, name, tolerance=EPSILON):
        """Search stops at the first failed check. Replay collects every reason in rule order."""
        return next(self._issues(state, name, tolerance), None) is None

    def problems(self, state, name, tolerance=EPSILON):
        return list(self._issues(state, name, tolerance))

    def _issues(self, state, name, tolerance):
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

    def cast(self, state, name, problems=()):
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

    def finish_cast(self, result, name, time):
        """Apply a completed cast of name at time to result: pay its mana, start the five-second spirit rule, credit
        Wisdom returns, apply its threat, prevented damage, seal, Judgement debuff, Holy Shield charges or ground
        ticks."""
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
                if a.shield_echo_threat and result.shield_end > time and result.charges > EPSILON:
                    self.add_threat(result, a.shield_echo_threat + a.shield_echo_crusader_threat * has_crusader, time)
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

    def result(self, state, floor=0, pruned=False):
        # absorbs and Holy Shield's blocks can't prevent more than came in (low-level enemies); rules with no
        # incoming damage (base_damage_per_second 0) leave the damage unmodeled, not zero
        prevented = min(state.prevented, state.damage) if state.damage > 0 else state.prevented
        return Result(state.casts, state.threat, prevented, max(0, state.damage - state.prevented),
                      state.mana, state.issues, state.early_threat, prevented + EPSILON >= floor, pruned,
                      state.wisdom_mana, max(0, state.spirit_start - state.time), state.wisdom_kept)


def spirit_credit(elapsed, period):
    """Hypothetical seconds credited in full periods, starting just after the five-second delay."""
    return max(0, ceil((elapsed - EPSILON) / period)) * period


def replay(rules, duration, start_mana, casts, *, tolerance=0.025, ledger=None, payments=None,
           observed_durations=None, post_payment=None, spirit_period=None, **fight):
    """Replay native timestamps and report casts that disagree with the modeled rules."""
    encounter = _Fight(rules, duration, **fight)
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

        def instant(time, name):
            if (time, name) not in post_payment or encounter.incapacitated(time):
                return None
            action = rules.actions.get(name)
            if action and action.cost and not (observed_durations or {}).get((time, name), action.cast_time):
                return time, name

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


def _fits(encounter, action, time, deadlines, next_family=inf):
    next_fixed, next_gcd = deadlines
    return (time + action.cast_time <= next_fixed + EPSILON
            and time + action.cast_time + action.cooldown <= next_family + EPSILON
            and time + action.gcd_seconds(encounter.rules.gcd) <= next_gcd + EPSILON
            and time + action.cast_time <= encounter.duration + EPSILON)


def _choices(encounter, state, names):
    """Yield all same-time off-GCD combinations and at most one GCD action."""
    yield state
    for name in names:
        if not encounter.can_cast(state, name):
            continue
        next_names = tuple(other for other in names if other != name)
        yield from _choices(encounter, encounter.cast(state, name), next_names)


def _prevented(state):
    """Prevention up to the damage that came in so far, as in the final Result (unclamped when no damage is
    modeled)."""
    if isinstance(state, _State) and state.damage > 0:
        return min(state.prevented, state.damage)
    return state.prevented


def _rank(state, floor, *, final=False):
    defense = min(_prevented(state), floor)
    mana = state.mana if isinstance(state, _State) else state.mana_remaining
    if final and defense < floor - EPSILON:
        return defense, state.threat, state.early_threat, mana
    return floor, state.threat, state.early_threat, mana


def best_incumbent(current, candidate, minimum_prevention):
    """Compare legal schedules from the same fight using the timed search objective."""
    if candidate is None or candidate.issues:
        return current
    if current is None or current.issues or (
            _rank(candidate, minimum_prevention, final=True) > _rank(current, minimum_prevention, final=True)):
        return candidate
    return current


def _signature(state):
    time = state.time
    return (tuple(max(0, ready - time) for ready in state.ready), max(0, state.gcd_ready - time),
            state.seal if state.seal_end > time else None, max(0, state.seal_end - time),
            max(0, state.crusader_end - time), state.crusader_limit if state.crusader_end > time else None,
            max(0, state.wisdom_end - time), max(0, state.shield_end - time),
            round(state.charges, 5) if state.shield_end > time else 0, state.next_tick, state.ticks,
            state.ground_spell if state.ticks else None,
            max(0, state.spirit_start - time), state.pending, state.completes_at,
            max(0, state.shield_spent_at - time + 0.025),
            tuple((t, round(p, 6)) for t, p in state.recent_refunds),
            round(state.mana, 5), round(state.prevented, 5))


def _prune(candidates, floor, width, minimum_end_mana=0):
    """Keep at most width of the candidate schedules, best rank first, after dropping duplicates with the same
    signature. A quarter of the width each is kept for the schedules with the most threat plus mana and the most
    prevented damage (or, with minimum_end_mana, the most mana up to that reserve). Returns (kept, whether any were
    dropped)."""
    if len(candidates) <= width:
        return candidates, False
    distinct = {}
    for state in candidates:
        key = _signature(state)
        old = distinct.get(key)
        if old is None or _rank(state, floor) > _rank(old, floor):
            distinct[key] = state
    unique = list(distinct.values())
    if len(unique) <= width:
        return unique, False
    # Reserve room for mana and mitigation so cheap late casts survive early pruning.
    base = sorted(unique, key=lambda s: _rank(s, floor), reverse=True)
    if width < 4:
        return base[:width], True
    reserve = width // 4
    keep = {id(s): s for s in base[:width - 2 * reserve]}
    mana_value = 2.0
    margins = (
        lambda s: (s.threat + mana_value * s.mana, _prevented(s), s.early_threat),
        lambda s: (min(_prevented(s), floor), s.threat + mana_value * s.mana, s.early_threat),
    )
    if minimum_end_mana:
        # Preserve schedules that can still finish with the requested reserve.
        # A temporary deficit is legal because refunds can arrive later.
        margins = (margins[0], lambda s: (min(s.mana, minimum_end_mana),
                                         min(_prevented(s), floor), s.threat, s.mana))
    for key in margins:
        for state in sorted(unique, key=key, reverse=True)[:reserve]:
            keep[id(state)] = state
    for state in base:
        if len(keep) == width:
            break
        keep[id(state)] = state
    return list(keep.values()), True


def _decision_times(encounter, step, fixed_casts):
    if not isfinite(step) or step <= 0:
        raise ValueError("Positive search step is required")
    fixed = defaultdict(list)
    for time, name in fixed_casts:
        if not 0 <= time <= encounter.duration or name not in encounter.rules.actions:
            raise ValueError(f"Invalid fixed cast at {time:g}s: {name}")
        fixed[time].append(name)
    duration = encounter.duration
    times = {round(i * step, 9) for i in range(int(duration / step) + 1)}
    times = sorted(t for t in (times | fixed.keys()) if t < duration or t in fixed)
    fixed_times = sorted(fixed)
    fixed_gcd = [t for t in fixed_times if any(encounter.rules.actions[name].gcd for name in fixed[t])]
    # Each interval reserves the first future use of every shared cooldown.
    family_deadlines = [{}]
    for t in reversed(fixed_times):
        upcoming = family_deadlines[-1].copy()
        for name in fixed[t]:
            upcoming[encounter.families[name]] = t
        family_deadlines.append(upcoming)
    family_deadlines.reverse()
    for time in times:
        next_fixed = bisect_right(fixed_times, time)
        next_gcd = bisect_right(fixed_gcd, time)
        deadlines = (fixed_times[next_fixed] if next_fixed < len(fixed_times) else inf,
                     fixed_gcd[next_gcd] if next_gcd < len(fixed_gcd) else inf)
        yield time, fixed.get(time, ()), deadlines, family_deadlines[next_fixed]


def _apply_fixed(encounter, state, actions):
    for name in actions:
        if not encounter.can_cast(state, name, tolerance=0.025):
            return None
        state = encounter.cast(state, name)
    return state


def _priority_wakeup(state, timers, events, refresh_window, poll):
    """Skip polls while every action is locked. Advance still processes intervening fight events."""
    if state.pending is not None:
        return state.completes_at
    time = state.time
    wake = inf
    available = False
    for index, gcd in timers:
        ready = state.ready[index]
        if gcd and state.gcd_ready > ready:
            ready = state.gcd_ready
        if ready <= time + EPSILON:
            available = True
        elif ready < wake:
            wake = ready
    if not available:
        return wake
    # A ready action may be waiting for mana, a target or a policy change.
    wake = min(wake, poll)
    i = bisect_right(events, time)
    if i < len(events):
        wake = min(wake, events[i])
    for boundary in (state.seal_end - refresh_window, state.seal_end, state.crusader_end,
                     state.wisdom_end, state.shield_end, state.next_tick):
        if time < boundary < wake:
            wake = boundary
    return wake


def _seal_blocks(encounter, state, name, seal, time, refresh_window):
    """True when the seal state rules out casting name at time: the seal is still up beyond the refresh window, a
    Crusader or Wisdom debuff is missing before Seal of Fury, or it is still up for a reseal or a Judgement."""
    if name in (FURY, CRUSADER, WISDOM) and seal == name and state.seal_end > time + refresh_window + EPSILON:
        return True
    if name == FURY and (seal == CRUSADER and not encounter.has_crusader(state, time)
                         or seal == WISDOM and state.wisdom_end <= time):
        return True
    if name == CRUSADER and encounter.has_crusader(state, time) or name == WISDOM and state.wisdom_end > time:
        return True
    return name in JUDGEMENTS and (seal == CRUSADER and encounter.has_crusader(state, time)
                                   or seal == WISDOM and state.wisdom_end > time
                                   or seal != FURY and seal not in (CRUSADER, WISDOM))


def run_priority(rules, duration, start_mana, priority, *, fixed_casts=(), step=0.5, mana_reserve=None,
                 minimum_remaining=None, refresh_window=0, reserve_fixed_mana=True, seal_policy=None,
                 shield_window=None, cast_spacing=0, **fight):
    """Execute a priority order using current state at decision times.

    Cooldowns, cast completions and encounter events can trigger decisions
    between polls. The step controls polling for continuous income and policies.
    Per-action mana reserves leave resources in hand after casting. Minimum
    remaining times optionally suppress late effects for a fight of known length.
    Fixed casts reserve their remaining known costs by default. A shield window in seconds
    protects the next Holy Shield payment when selecting any Consecration rank.
    cast_spacing is a minimum number of seconds between priority cast starts.
    Fixed utility casts retain their own times and do not reset this timer.
    """
    if not isfinite(cast_spacing) or cast_spacing < 0:
        raise ValueError("Cast spacing must be finite and nonnegative")
    next_start = 0
    encounter = _Fight(rules, duration, **fight)
    state = encounter.start(start_mana)
    names = tuple(n for n in priority if n in rules.actions and rules.actions[n].searchable)
    shield = rules.actions.get("Holy Shield") if shield_window is not None else None
    shield_index = encounter.index["Holy Shield"] if shield else None
    mana_reserve = mana_reserve or {}
    minimum_remaining = minimum_remaining or {}
    fixed_casts = tuple(fixed_casts)
    remaining_fixed = sum(rules.actions[name].cost for _, name in fixed_casts) if reserve_fixed_mana else 0
    choices = []
    for name in names:
        family = encounter.families[name]
        reserve = mana_reserve.get(name, mana_reserve.get(family, 0))
        last_use = minimum_remaining.get(name, minimum_remaining.get(family, 0))
        choices.append((name, rules.actions[name], encounter.index[name], family, reserve, last_use))
    timers = tuple((encounter.index[n], rules.actions[n].gcd) for n in names)
    events = sorted(encounter.event_times + [start for n in names for start, _ in rules.actions[n].legal_windows])
    decisions = _decision_times(encounter, step, fixed_casts)
    time, actions, deadlines, families = next(decisions)
    end = (duration, (), (inf, inf), {})
    following = next(decisions, end)
    while True:
        if time > state.time:
            state = encounter.advance(state, time)
        if actions:
            state = _apply_fixed(encounter, state, actions)
            if state is None:
                details = ", ".join(actions)
                raise ValueError(f"Priority could not preserve fixed casts at {time:g}s: {details}")
            if reserve_fixed_mana:
                remaining_fixed -= sum(rules.actions[name].cost for name in actions)
        if time >= duration:
            break
        used = set()
        while state.pending is None and time + EPSILON >= next_start:
            wanted = seal_policy(state, duration - time) if seal_policy else None
            seal = encounter.active_seal(state, time)
            for name, action, index, family, reserve, last_use in choices:
                if state.ready[index] > time + EPSILON or action.gcd and state.gcd_ready > time + EPSILON:
                    continue
                if wanted and name in (FURY, WISDOM, CRUSADER) and name != wanted:
                    continue
                if shield and family == GROUND and state.ready[shield_index] <= time + shield_window + EPSILON:
                    reserve = max(reserve, shield.cost)
                if (name in used or action.cost > 0
                        and state.mana - action.cost < remaining_fixed + reserve - EPSILON
                        or duration - time + EPSILON < last_use):
                    continue
                if _seal_blocks(encounter, state, name, seal, time, refresh_window):
                    continue
                if name == "Holy Shield" and state.charges > EPSILON and state.shield_end > time + EPSILON:
                    continue
                if family == GROUND and state.ticks:
                    continue
                if (not _fits(encounter, action, time, deadlines, families.get(family, inf))
                        or not encounter.can_cast(state, name)):
                    continue
                state = encounter.cast(state, name)
                next_start = time + cast_spacing
                used.add(name)
                break
            else:
                break
        wake = _priority_wakeup(state, timers, events, refresh_window, following[0])
        if next_start > time + EPSILON:
            wake = min(wake, next_start)
        # Only a grid or fixed decision advances the fixed-cast deadlines.
        while following[0] < wake - EPSILON and following[0] < duration and not following[1]:
            following = next(decisions, end)
        if wake < following[0] - EPSILON:
            time, actions = wake, ()
        else:
            time, actions, deadlines, families = following
            if time >= duration and not actions:
                break
            following = next(decisions, end)
    return encounter.result(encounter.advance(state, duration))


def optimize(rules, duration, start_mana, *, minimum_prevention=0, incumbent=None, beam_width=64, step=0.5,
             fixed_casts=(), minimum_end_mana=0, **fight):
    """Search timed actions on a finite grid, maximizing threat subject to modeled prevention.

    Fixed casts keep their native timestamps. If no legal result reaches the floor,
    return the highest prevention found and mark it as below the floor. Ending
    mana is a hard constraint, including for a supplied incumbent.
    """
    if beam_width < 1:
        raise ValueError("Positive beam width is required")
    if not isfinite(minimum_end_mana) or minimum_end_mana < 0:
        raise ValueError("Ending mana must be finite and nonnegative")
    encounter = _Fight(rules, duration, **fight)
    initial = encounter.start(start_mana)
    fixed_casts = tuple(fixed_casts)
    names = tuple(name for name, action in rules.actions.items() if action.searchable)
    states = [initial]
    pruned = False
    for time, actions, deadlines, families in _decision_times(encounter, step, fixed_casts):
        # Fixed deadlines are identical across all states at this decision time.
        eligible = tuple(n for n in names if _fits(encounter, rules.actions[n], time, deadlines,
                                                   families.get(encounter.families[n], inf)))
        candidates = []
        for state in states:
            state = _apply_fixed(encounter, encounter.advance(state, time), actions)
            if state is not None:
                if time < duration:
                    candidates.extend(_choices(encounter, state, eligible))
                else:
                    candidates.append(state)
        if not candidates:
            states = []
            break
        states, cut = _prune(candidates, minimum_prevention, beam_width, minimum_end_mana)
        pruned |= cut
    ends = [encounter.advance(s, duration) for s in states]
    if incumbent is not None and not incumbent.issues:
        # Recheck the incumbent under these inputs since a caller can supply a cached replay.
        actual = replay(rules, duration, start_mana, incumbent.casts, **fight)
        if not actual.issues and all((time, name) in actual.casts for time, name in fixed_casts):
            reconsidered = replace(actual, meets_floor=actual.prevented + EPSILON >= minimum_prevention,
                                   search_pruned=pruned)
        else:
            reconsidered = None
    else:
        reconsidered = None
    if not ends and reconsidered is None:
        # Every state the beam kept had spent the mana a later fixed cast needs. The fixed casts with nothing
        # added are the one schedule left to try.
        bare = replay(rules, duration, start_mana, fixed_casts, **fight)
        if bare.issues:
            raise ValueError("No legal schedule found that preserves the fixed casts")
        if bare.mana_remaining + EPSILON < minimum_end_mana:
            raise ValueError("No schedule found with the requested ending mana")
        return replace(bare, meets_floor=bare.prevented + EPSILON >= minimum_prevention, search_pruned=True)
    if minimum_end_mana:
        ends = [s for s in ends if s.mana + EPSILON >= minimum_end_mana]
        if reconsidered is not None and reconsidered.mana_remaining + EPSILON < minimum_end_mana:
            reconsidered = None
        if not ends and reconsidered is None:
            raise ValueError("No schedule found with the requested ending mana")
    if not ends:
        return reconsidered
    best = max(ends, key=lambda s: _rank(s, minimum_prevention, final=True))
    result = encounter.result(best, minimum_prevention, pruned)
    if (reconsidered is not None
            and _rank(reconsidered, minimum_prevention, final=True) > _rank(result, minimum_prevention, final=True)):
        return reconsidered
    return result
