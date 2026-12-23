"""Replay a party on one clock through its final kill or the end of a recorded window."""
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, replace
from heapq import heappop, heappush
from itertools import count, pairwise
from math import isclose, isfinite
from statistics import fmean, median

from model.pull_healer import Healer, HEALER_GCD, HOT_EVERY, HOT_TICKS
from model.pull_rules import Encounter, HEAL_THREAT
from pipeline.enemy_observations import GAP_RANGE
from research import party_ranks, party_targets
from research.party_healer import Cast, Schedule


# Match the microsecond resolution of combatlog_lines.parse_time. A duration must advance at least
# one tick. Adding floats directly can move a completion ahead of an attack at the same instant.
_PRECISION = 6

# Damage per melee attempt, misses included, against the same enemy kind's attempts at the tank. Over
# resampled development logs the ranges are 2.1 to 3.5 at the healer (465 attempts, 101 kinds) and 1.5
# to 2.4 at others (4,253 attempts, 272 kinds).
HEALER_SWING, TEAMMATE_SWING = 2.8, 1.9


def _later(t, seconds):
    return round(t + max(10 ** -_PRECISION, seconds), _PRECISION)


@dataclass(frozen=True)
class Unit:
    key: str
    hp: float
    cap: float


@dataclass(frozen=True)
class Action:
    """Pull seconds, kind, actors and HP before overkill or overheal. Rates are threat per effective HP
    with unknown Righteous Fury off and on. Omit for party defaults. A missing source is outside the roster.
    A max_hp action carries the player's new maximum in HP, without a current health reading. An unlogged
    action carries a signed change in HP that the log shows without a hit or heal. Aimed is a cast by the tank
    at one enemy and proc an effect of the tank's last swing. A taunt is a landed Judgement of Fury.
    """
    t: float
    kind: str
    src: str | None
    dst: str
    amount: float
    rates: tuple[float, float] | None = None
    cast: int | None = None  # Index in Fight.casts for an effect of a recorded healer cast.
    overkill: float = 0
    trigger: int | None = None  # Unique hit index shared with one passive heal, possibly on a later timestamp.
    taunt: bool = False
    reach: frozenset[str] | None = None  # Enemies this attack by the tank could hit. None sets no limit.


@dataclass(frozen=True)
class Fight:
    members: tuple[Unit, ...]  # Tank first. Everyone in the group is assumed present from the opening.
    enemies: tuple[Unit, ...]
    events: tuple[Action, ...]
    seconds: float
    healer: str | None = None
    mana: float | None = None
    pool: float | None = None
    profile: Healer | None = None
    mana_high: float | None = None  # Sensitivity when the first balance is on a paid cast.
    kills: tuple[float, ...] = ()  # Verified killing hits in enemy order. Empty keeps a fixed window.
    casts: tuple[Cast, ...] = ()
    recovery: tuple[tuple[float, float], ...] = ()  # Estimated healer mana gains, in pull seconds.
    ranks: tuple[party_ranks.Direct, ...] = ()

    def __post_init__(self):
        # Trials tell the recorded events apart by identity, so an event listed twice needs copies.
        if len(set(map(id, self.events))) < len(self.events):
            object.__setattr__(self, "events", tuple(map(replace, self.events)))


@dataclass(frozen=True)
class Policy:
    rescue: bool = False  # Attack an enemy in reach that is on a teammate.
    casts: bool = True  # Use judgements and Holy Strikes for that too, besides melee.
    fury: bool = True
    # Judgement for the central trial and the two sensitivity trials, using the fitted threshold distribution.
    timing: float = .5
    replay_healer_attacks: bool = True
    seed: int = 0  # Chooses the rolls for enemy targets. Trials with the same seed share them.
    # Follow the log while the trial allows it. Without these the rules choose every target and heal.
    targets: bool = False
    heals: bool = False


def labels(keys, tank, healer):
    result = {tank: "You"}
    n = 0
    for key in keys:
        if key == healer:
            result[key] = "Likely healer"
        elif key != tank:
            n += 1
            result[key] = f"Member {n}"
    return result


def summary(members, kills, off_tank_swings, healer_spent):
    return dict(members=members, deaths=sum(m["died"] for m in members), kills=kills, healer_spent=healer_spent,
                group_damage=sum(m["taken"] for m in members[1:]), off_tank_swings=off_tank_swings)


def _quantile(values, fraction):
    # Healer quantiles have equal probability spacing. Our median and quartiles are points of the fitted arrays.
    return values[round(fraction * (len(values) - 1))]


def _share(values, limit):
    """Share of the fitted thresholds at or below this need."""
    return bisect_right(values, limit) / len(values) if values else 0


def _continuation(events, ends, size):
    """One melee clock per source. Estimates come from the same attempts in both trials."""
    swings = defaultdict(list)
    for event in events:
        if event.kind == "swing" and event.src in ends and 0 <= event.t <= ends[event.src]:
            swings[event.src].append(event)
    # Use enemy_observations' gap filter on both sides. A single valid gap is weak evidence,
    # but preferable here to giving every weapon the same speed. Both choices are judgements.
    low, high = GAP_RANGE
    for src, attempts in swings.items():
        attempts.sort(key=lambda e: e.t)
        gaps = [round(b.t - a.t, _PRECISION) for a, b in pairwise(attempts)]
        valid = [gap for gap in gaps if low <= gap <= high]
        if valid:
            # As in enemy_lifetimes.party_curve, excess damage can land on the original swing
            # but contributes nothing to the sustained rate. Include misses in the denominator.
            interval = median(valid)
            last = attempts[-1]
            amount = fmean(max(0, e.amount - max(0, e.overkill)) * size(src, last.dst, e.dst) for e in attempts)
            yield interval, Action(_later(ends[src], interval), "extra", src, last.dst, amount, last.rates)


class _Battle:
    """One trial. A base is the finished trial that followed the log on the same fight."""

    def __init__(self, fight, policy, base=None):
        self.fight, self.policy, self.base = fight, policy, base
        self.tank = fight.members[0].key
        self.party = [p.key for p in fight.members]
        self.hp = {u.key: u.hp for u in (*fight.members, *fight.enemies)}
        self.cap = {u.key: u.cap for u in (*fight.members, *fight.enemies)}
        self.low = {u.key: u.hp / u.cap for u in fight.members}
        self.threat: dict[str, Counter[str]] = {u.key: Counter() for u in fight.enemies}
        self.active: dict[str, None] = {}  # First exchange order, including misses.
        self.target: dict[str, str] = {}
        self.number = {u.key: i for i, u in enumerate(fight.enemies)}
        # The place of each recorded enemy swing among that enemy's swings at the same time, by id.
        self.place: dict[int, int] = {}
        together: Counter[tuple[str, float]] = Counter()
        for event in fight.events:
            if event.kind == "swing" and event.src in self.threat:
                self.place[id(event)] = together[event.src, event.t]
                together[event.src, event.t] += 1
        # Enemies the tank has damaged or judged since their last swing.
        self.struck: set[str] = set()
        self.judged: set[str] = set()
        self.swung: tuple[str | None, str | None] = (None, None)  # Logged and actual target of the tank's last swing.
        # What a following trial records for its alternative. The roll of an enemy swing by enemy, time and place, the
        # patient's need at the start of each recorded heal and the needs left untreated after each time. The
        # choices score the target rule, as the enemy's current target, its recorded one and the parts it chose from.
        self.choices: list[tuple[str, str, dict[str, tuple[float, float]]]] = []
        self.rolls: dict[tuple[str, float, int], float] = {}
        self.needs: dict[int, float] = {}
        self.wasted: set[int] = set()  # Recorded hits on an enemy that was already dead, by id.
        self.ready = False  # Whether the healer could have begun a direct heal at this time.
        self.untreated: dict[str, float] = {}
        self.times: list[float] = []
        self.left: list[dict[str, float]] = []
        self.taken: Counter[str] = Counter()
        self.healed: Counter[str] = Counter()
        self.dealt: Counter[str] = Counter()
        self.off_tank = self.redirects = 0
        self.healer_attacks = self.unlinked = self.blocked = 0
        self.recovered = 0.0
        self.healer_hits: set[int] = set()
        self.kill_times: dict[str, float] = {}
        self.extra_swings = 0
        self.steps = count()
        self.queue: list[tuple[float, int, Action]] = []
        self.recent = {key: deque() for key in self.party}
        self.hot_until: dict[str, float] = {}
        self.healer = fight.healer if fight.profile and fight.pool and fight.mana is not None else None
        self.end = end = max(fight.kills, default=fight.seconds)
        self.clock = (Schedule(fight.casts, fight.mana, offense=policy.replay_healer_attacks, end=end,
                               heals=policy.heals) if self.healer else None)
        self.limit = round(end, _PRECISION)
        self.intervals: dict[str, float] = {}
        self.recorded_end: dict[str, float] = {}
        if fight.kills:
            # Safety limit from enemy_lifetimes.limit_for. Reaching it never implies a kill.
            self.limit = max(Encounter.max_seconds, 4 * end)
            ends = dict.fromkeys(self.party, end)
            self.recorded_end = dict(zip(self.threat, fight.kills, strict=True))
            ends.update(self.recorded_end)
            for interval, event in _continuation(fight.events, ends, self.size):
                if self.keep(event):
                    self.intervals[event.src] = interval
                    self.schedule(event)
        for event in fight.events:
            # Only the healer's own schedule can release its cast or global cooldown.
            if (self.clock and event.kind == "health_cost" and event.cast is not None
                    and event.t == fight.casts[event.cast].success):
                # Like its mana gain, a tick logged after a tied success must wait for payment.
                event = replace(event, t=_later(event.t, 0))
            if event.kind != "free" and self.keep(event) and event.t <= end:
                self.schedule(event)
        if self.clock:
            for when in self.clock.times():
                self.schedule(Action(when, "free", self.healer, self.healer, 0))
            for when, amount in fight.recovery:
                if when <= end and amount > 0:
                    self.schedule(Action(when, "mana", self.healer, self.healer, amount))

    def keep(self, event):
        if self.healer is None or event.src != self.healer or event.kind == "self_return":
            return True
        if event.kind != "heal":
            return self.policy.replay_healer_attacks
        # Generated heals replace the healer's own heal casts of this pull. Healing that needs none of them
        # stays, from a cast before the pull, a potion or an attack such as Holy Nova.
        return self.policy.heals or event.cast is None or not self.fight.casts[event.cast].heal

    def schedule(self, event):
        when = round(event.t, _PRECISION)
        if 0 <= when <= self.limit:
            heappush(self.queue, (when, next(self.steps), event))

    def live_enemies(self):
        return [key for key in self.active if self.hp[key] > 0]

    def size(self, src, dst, recorded):
        """Scale a logged enemy swing at one player to the player who takes it in this trial."""
        if src not in self.threat or dst == recorded:
            return 1
        sizes = {self.tank: 1, self.fight.healer: HEALER_SWING}
        return sizes.get(dst, TEAMMATE_SWING) / sizes.get(recorded, TEAMMATE_SWING)

    def victim(self, event):
        """The player who takes this enemy swing. The log supplies the enemy's first target."""
        enemy, current = event.src, self.target.get(event.src, event.dst)
        living = [key for key in self.party if self.hp[key] > 0]
        follow = self.policy.targets and event.kind == "swing" and event.dst in living
        if current not in living:
            # Judgement. A dead target passes the enemy to the highest threat, with ties in roster order.
            return event.dst if follow else max(living, key=self.threat[enemy].__getitem__, default=None)
        if enemy not in self.target:
            return current
        parts = party_targets.spans(self.threat[enemy], current, living, self.tank, self.fight.healer,
                                    enemy in self.struck, enemy in self.judged)
        place = self.place.get(id(event), 0)
        value = party_targets.roll(self.policy.seed, self.number[enemy], event.t, place)
        if self.base:
            value = self.base.rolls.get((enemy, event.t, place), value)
        elif follow:
            self.choices.append((current, event.dst, parts))
            value = self.rolls[enemy, event.t, place] = party_targets.narrow(parts, event.dst, value)
        return party_targets.pick(parts, value)

    def loose(self):
        # Judgement. Living enemies whose last swing was at a living teammate, the smallest threat gap
        # first. No lookahead to damage or death times.
        gaps = {}
        for enemy in self.live_enemies():
            last = self.target.get(enemy)
            if last and last != self.tank and self.hp[last] and enemy not in self.judged:
                gaps[enemy] = self.threat[enemy][last] - self.threat[enemy][self.tank]
        return sorted(gaps, key=gaps.__getitem__)

    def aim(self, event, loose):
        """The target of an attack by the tank, moved to the first loose enemy in reach.

        The attack that brings an enemy into the fight stays on it. Without it a few enemies were never fought.
        """
        if event.dst not in self.active:
            return event.dst
        choice = next((key for key in loose if self.hp[key] and (event.reach is None or key in event.reach)), event.dst)
        self.redirects += choice != event.dst
        return choice

    def weakest(self):
        # Judgement. The lowest remaining HP, breaking ties by engagement order.
        return min(self.live_enemies(), key=self.hp.get, default=None)

    def onward(self, event, dst):
        """The target of a hit on a dead enemy. It moves to the weakest one unless the log wasted it too.

        A trial without a base finds the wasted hits. Its enemies die when the recorded hits have used up their
        health. That gives all 2,475 verified kill times of the development logs exactly. In the 239 pulls without
        verified kills, losing these hits brings the damage the party takes closer to the log (6,078 to 4,493 HP
        short for your teammates and 14,181 to 12,911 for you).
        """
        if event.kind != "extra":
            if not self.base:
                self.wasted.add(id(event))
            if id(event) in (self.base or self).wasted:
                return dst
        # Judgement. The party's damage continues on another enemy when its target died earlier than in
        # the log. Losing it made the pulls with a changed target 1.8 s longer on the development logs.
        return self.weakest()

    def swing_target(self, event, loose):
        src, dst = event.src, event.dst
        if event.kind == "extra":
            self.schedule(replace(event, t=_later(event.t, self.intervals[src])))
        if src in self.threat:
            dst = self.victim(event)
            self.struck.discard(src)
            self.judged.discard(src)
            if dst is not None:
                self.target[src] = dst
                self.off_tank += dst != self.tank
                self.extra_swings += event.kind == "extra"
        elif src in self.party:
            if src == self.healer and self.clock.casting(event.t):
                self.blocked += 1
                return None
            # A recorded switch assumes the previous kill succeeded. In 19 of 21 delayed kills
            # linked to false deaths the surviving enemy received no more melee. Reuse the
            # lowest-HP rule for those enemies, only after the recorded time has passed.
            if self.recorded_end:
                late = (k for k in self.live_enemies() if self.recorded_end[k] < event.t)
                dst = min(late, key=self.hp.get, default=dst)
            if not self.hp[dst] or (event.kind == "extra" and dst not in self.active):
                # A continued swing cannot open combat on an abandoned target.
                dst = self.onward(event, dst)
            if src == self.tank:
                if dst is not None:
                    dst = self.aim(replace(event, dst=dst), loose)
                self.swung = event.dst, dst
        return dst

    def attack(self, event, loose):
        src = event.src
        if src is not None and not self.hp[src]:
            return
        if self.clock and src == self.healer and not self.clock.allowed(event.cast):
            return
        dst = event.dst
        if event.kind in ("swing", "extra"):
            dst = self.swing_target(event, loose)
        elif event.kind == "aimed" and self.policy.casts:
            dst = self.aim(event, loose)
        elif event.kind == "proc" and dst == self.swung[0]:
            dst = self.swung[1]
        if dst in self.threat and src not in self.threat and not self.hp[dst]:
            dst = self.onward(event, dst)
        if dst is None or not self.hp[dst]:
            return
        # A miss engages the actual target. A cancelled or redirected attack cannot engage the original one.
        enemy = src if src in self.threat else dst
        if enemy in self.threat:
            self.active[enemy] = None
        amount = event.amount
        if event.kind in ("swing", "extra"):
            amount *= self.size(src, dst, event.dst)
        damage = min(self.hp[dst], amount)
        # Repeated fractional means can leave a few floating point units of HP at an exact kill.
        if event.kind == "extra" and isclose(damage, self.hp[dst]):
            damage = self.hp[dst]
        self.hp[dst] -= damage
        if damage and event.trigger is not None:
            self.healer_hits.add(event.trigger)
        if dst in self.threat and not self.hp[dst]:
            self.kill_times[dst] = round(event.t, _PRECISION)
        if dst in self.party:
            self.low[dst] = min(self.low[dst], self.hp[dst] / self.cap[dst])
            self.taken[dst] += damage
            if damage:
                self.recent[dst].append((round(event.t, _PRECISION), damage))
        elif src in self.party:
            self.dealt[src] += damage
            if src == self.fight.healer:
                self.healer_attacks += 1
                if event.kind == "spell":
                    self.unlinked += event.cast is None
            # As in party_threat, one threat per damage is an unmeasured party default.
            rate = event.rates[self.policy.fury] if event.rates else 1
            self.threat[dst][src] += damage * rate
            if src == self.tank and damage:
                self.struck.add(dst)
                if event.taunt:
                    # Matching the highest threat predicts later turns better than the taunt alone (log
                    # loss 2,481 against 2,499 on 70,109 development chances to leave the tank).
                    self.judged.add(dst)
                    self.threat[dst][src] = max(self.threat[dst].values())

    def heal(self, event):
        src, dst = event.src, event.dst
        if not self.hp[dst] or (src is not None and not self.hp[src]):
            return
        if event.kind == "heal" and self.clock and src == self.healer and not self.clock.allowed(event.cast):
            return
        if event.kind in ("passive", "self_return"):
            if event.trigger not in self.healer_hits:
                return
            self.healer_hits.remove(event.trigger)
        restored = min(self.cap[dst] - self.hp[dst], event.amount)
        self.hp[dst] += restored
        if dst in self.party:
            self.healed[dst] += restored
            if src in self.party:
                active = self.live_enemies()
                rate = event.rates[self.policy.fury] if event.rates else HEAL_THREAT
                for key in active:
                    self.threat[key][src] += rate * restored / len(active)

    def projected(self, key, t, missing, cast):
        # HealerState.expected's projection over a cast, applied to each player's own incoming damage.
        h = self.fight.profile
        hits = self.recent[key]
        if h.lookback <= 0:
            return missing
        while hits and hits[0][0] < round(t - h.lookback, _PRECISION):
            hits.popleft()
        return missing + sum(amount for _, amount in hits) * cast / h.lookback / self.cap[key]

    def wanted(self, t, index, cast):
        """Whether the healer still makes a recorded heal.

        Healing at a given need puts the healer's threshold at or below it. A patient who needs less than in the
        base trial still gets the heal at the same point of that remaining part of the thresholds.
        """
        if cast.heal != "hot":
            self.ready = False
            self.untreated = {}
        if cast.heal == "other" or cast.target not in self.low:
            return True
        need = 1 - self.hp[cast.target] / self.cap[cast.target]
        values = self.fight.profile.hot_deficit
        if cast.heal == "direct":
            need = self.projected(cast.target, t, need, cast.success - cast.start)
            values = self.fight.profile.start_deficit
        self.needs[index] = need
        seen = self.base.needs.get(index, 0) if self.base else 0
        share = _share(values, seen)
        # No fitted threshold explains a heal below them all. It does not depend on need, so it stays.
        return not share or need >= min(seen, _quantile(values, self.policy.timing * share))

    def remember(self, t):
        """Keep the largest need of each player that the healer left untreated since the last direct heal.

        The fitted healer draws a new threshold after each one. A need seen while casting or dead says nothing.
        """
        if not self.hp[self.healer]:
            self.untreated = {}
        elif self.ready:
            for key in self.party:
                if self.hp[key] > 0:
                    need = self.projected(key, t, 1 - self.hp[key] / self.cap[key], self.fight.profile.cast)
                    self.untreated[key] = max(need, self.untreated.get(key, 0))
        self.times.append(t)
        self.left.append(dict(self.untreated))

    def before(self, t):
        """The needs this trial's healer had left untreated by a time."""
        index = bisect_right(self.times, t)
        return self.left[index - 1] if index else {}

    def triage(self, t):
        h, src = self.fight.profile, self.healer
        if not src or not self.hp[src] or not self.clock.free(t) or not self.live_enemies():
            return
        follow = self.policy.heals and t <= self.end
        if follow and not self.base:
            return  # The log shows every heal of this trial.
        missing = {key: 1 - self.hp[key] / self.cap[key] for key in self.party if 0 < self.hp[key] < self.cap[key]}
        if not missing:
            return
        # One shared caster. Rank by projected missing fraction, then use roster order, tank first. The
        # recorded healers gave 1,123 of 1,257 direct heals to that player (parser validation).
        # Keep heal sizes at the tank's reference HP even when a different player receives the cast.
        reference = h.reference_hp or self.fight.members[0].cap
        cost = round(h.heal_mana * self.fight.pool)
        cast, amount = h.cast, reference * _quantile(h.size, .5)
        if cost > self.clock.mana and self.fight.ranks:
            # All 24 direct heals below 10% mana in the all-run audit cost less than the fit.
            # Use the size and time of the same earlier cast as the price.
            cheaper = party_ranks.choose(self.fight.ranks, t, self.clock.mana)
            if cheaper:
                cost, cast, amount = cheaper.cost, cheaper.cast, cheaper.amount
        risk = {key: self.projected(key, t, value, cast) for key, value in missing.items()}
        timing = self.policy.timing
        if follow:
            # Leaving a player untreated puts the healer's threshold above that need. Only a player who
            # needs more than that gets an extra heal. Judgement. It is always a direct heal.
            seen = self.base.before(t)
            risk = {key: value for key, value in risk.items() if value > seen.get(key, 0)}
            if not risk:
                return
        patient = max(risk, key=risk.get)
        if follow:
            share = _share(h.start_deficit, seen.get(patient, 0))
            timing = share + timing * (1 - share)
        gcd = _later(t, HEALER_GCD)
        if risk[patient] >= _quantile(h.start_deficit, timing) and cost <= self.clock.mana:
            done = _later(t, cast)
            self.clock.reserve(max(done, gcd), cost, completion=done)
            self.schedule(Action(done, "direct", src, patient, amount))
            if done < gcd:
                self.schedule(Action(gcd, "free", src, patient, 0))
            return
        # Deterministic median decision for Renew. Its GCD prevents an overlapping direct cast.
        if follow or not h.hot_deficit or h.hot_chance < .5:
            return
        due = [key for key in missing if self.hot_until.get(key, 0) <= t and
               missing[key] >= _quantile(h.hot_deficit, self.policy.timing)]
        if due and self.clock.pay(round(h.hot_mana * self.fight.pool)):
            patient = max(due, key=risk.get)
            self.clock.reserve(gcd)
            self.schedule(Action(gcd, "free", src, patient, 0))
            self.hot_until[patient] = _later(t, HOT_TICKS * HOT_EVERY)
            for i in range(1, HOT_TICKS + 1):
                tick = _later(t, i * HOT_EVERY)
                self.schedule(Action(tick, "tick", src, patient, reference * h.hot / HOT_TICKS))

    def resolve(self, t, group):
        if self.clock:
            self.ready = self.clock.free(t)
            group = [e for e in group if e.kind not in ("mana", "health_cost") or self.clock.allowed(e.cast)]
        # Preserving the tank's health fraction fit 321 Ogre Dominance increases and 32 larger
        # changes (pull_replay.replay_health and pull_incoming._set_max_health). Applying it to
        # teammates and applying the new maximum before simultaneous hits are judgements.
        for e in group:
            if e.kind == "max_hp" and self.hp[e.dst] > 0:
                self.hp[e.dst] = self.hp[e.dst] * e.amount / self.cap[e.dst]
                self.cap[e.dst] = e.amount
        # A reading or a cancelled effect gives the healer no new decision.
        decision = any(e.kind not in ("max_hp", "unlogged") and
                       (e.kind not in ("passive", "self_return") or e.trigger in self.healer_hits) for e in group)
        if decision:
            self.exchange(t, group)
        for e in group:
            hp = self.hp[e.dst]
            if e.kind == "unlogged" and hp > 0:
                # Judgement. The log shows a player who survived this change, so it cannot kill in a
                # trial. The reading that measured it followed the hits and heals at this time.
                self.hp[e.dst] = min(self.cap[e.dst], max(min(hp, 1), hp + e.amount))
                self.low[e.dst] = min(self.low[e.dst], self.hp[e.dst] / self.cap[e.dst])
        if decision:
            self.triage(t)
        if self.healer and self.policy.heals and not self.base and t <= self.end:
            self.remember(t)

    def exchange(self, t, group):
        loose = self.loose() if self.policy.rescue else ()
        attacks = [e for e in group if e.kind in ("swing", "spell", "extra", "aimed", "proc")]
        # Same-time threat cannot explain the target of an incoming swing. Death can cancel
        # a cast. Settle its mana before a new cast starts, preserving native order among hits.
        outgoing = []
        for e in attacks:
            # Self-damage and environmental hits have a player target but no hostile source.
            if e.src in self.threat or e.dst in self.party:
                self.attack(e, loose)
            else:
                outgoing.append(e)
        # A health payment lowers the balance without adding damage or projected incoming hits.
        # As with damage, exhausting HP is fatal in the trial. This is an unmeasured judgement.
        for e in group:
            if e.kind == "health_cost":
                self.hp[e.dst] = max(0, self.hp[e.dst] - e.amount)
                self.low[e.dst] = min(self.low[e.dst], self.hp[e.dst] / self.cap[e.dst])
        if self.clock:
            alive = self.hp[self.healer] > 0
            # Native successes show the balance before payment. Cap at the trial's own headroom.
            if alive:
                gain = sum(e.amount for e in group if e.kind == "mana")
                applied = max(0, min(gain, self.fight.pool - self.clock.mana))
                self.clock.mana += applied
                self.recovered += applied
            for e in group:
                if e.kind == "direct":
                    self.clock.finish(alive and self.hp[e.dst] > 0)
            self.clock.advance(t, alive, self.hp, wanted=lambda index, cast: self.wanted(t, index, cast))
        for e in outgoing:
            self.attack(e, loose)
        for e in group:
            if e.kind in ("heal", "passive", "self_return", "direct", "tick"):
                self.heal(e)

    def run(self):
        while self.queue:
            t = self.queue[0][0]
            group = []
            while self.queue and self.queue[0][0] == t:
                group.append(heappop(self.queue)[2])
            self.resolve(t, group)
            if self.fight.kills:
                if not any(self.hp[k] for k in self.party):
                    return self.result("wipe", t)
                if len(self.kill_times) == len(self.threat):
                    return self.result("clear", t)
        return self.result("unfinished" if self.fight.kills else "window", None)

    def result(self, status, seconds):
        names = labels(self.party, self.tank, self.fight.healer)
        members = [dict(label=names[k], died=self.hp[k] == 0, low=self.low[k],
                        taken=self.taken[k], healed=self.healed[k], dealt=self.dealt[k]) for k in self.party]
        result = summary(members, len(self.kill_times), self.off_tank, self.clock.spent if self.clock else None)
        if self.clock:
            result.update(self.clock.metrics())
            result["healer_recovered"] = self.recovered
        return dict(result, status=status, seconds=seconds, kill_times=[self.kill_times.get(k) for k in self.threat],
                    redirects=self.redirects, extra_swings=self.extra_swings,
                    healer_attacks=self.healer_attacks if self.fight.healer else None,
                    healer_left=self.clock.mana if self.clock else None,
                    healer_unlinked=self.unlinked if self.clock else None,
                    healer_swings_blocked=self.blocked if self.clock else None)


def _check(fight):
    if fight.profile and fight.profile.cast <= 0:
        raise ValueError("Direct heal cast time must be positive.")
    if fight.kills and (len(fight.kills) != len(fight.enemies) or any(
            not isfinite(t) or not 0 <= t <= fight.seconds for t in fight.kills)):
        raise ValueError("Require one recorded killing hit per enemy within the observation window.")


def simulate(fight: Fight, policy: Policy = Policy()) -> dict:
    """Return anonymous party outcomes. Only a complete recorded kill list enables continuation."""
    if policy.rescue:
        return plans(fight, policy)[1]
    _check(fight)
    return _Battle(fight, policy).run()


def plans(fight: Fight, policy: Policy) -> tuple[dict, dict]:
    """Run the policy's trial, then the one where the tank attacks loose enemies, on the same rolls."""
    _check(fight)
    base = _Battle(fight, replace(policy, rescue=False))
    return base.run(), _Battle(fight, replace(policy, rescue=True), base).run()
