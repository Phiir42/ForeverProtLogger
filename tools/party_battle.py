"""Offline party encounters. A recorded attack is an opportunity, conditional on who is still alive."""
from collections import Counter, deque
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import count

from model.pull_healer import Healer, HEALER_GCD, HOT_EVERY, HOT_TICKS
from model.pull_rules import HEAL_THREAT


# Match the microsecond resolution of combatlog_lines.parse_time. A duration must advance at least
# one tick. Adding floats directly can move a completion ahead of an attack at the same instant.
_PRECISION = 6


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
    """
    t: float
    kind: str
    src: str | None
    dst: str
    amount: float
    rates: tuple[float, float] | None = None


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


@dataclass(frozen=True)
class Policy:
    rescue: bool = False
    fury: bool = True
    # Judgement for the central trial and the two sensitivity trials, using the fitted threshold distribution.
    timing: float = .5
    replay_healer_attacks: bool = True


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


class _Battle:
    def __init__(self, fight, policy):
        self.fight, self.policy = fight, policy
        self.tank = fight.members[0].key
        self.party = [p.key for p in fight.members]
        self.hp = {u.key: u.hp for u in (*fight.members, *fight.enemies)}
        self.cap = {u.key: u.cap for u in (*fight.members, *fight.enemies)}
        self.low = self.hp.copy()
        self.threat: dict[str, Counter[str]] = {u.key: Counter() for u in fight.enemies}
        self.active: dict[str, None] = {}  # First exchange order, including misses.
        self.target: dict[str, str] = {}
        self.taken: Counter[str] = Counter()
        self.healed: Counter[str] = Counter()
        self.dealt: Counter[str] = Counter()
        self.off_tank = self.redirects = 0
        self.steps = count()
        self.queue: list[tuple[float, int, Action]] = []
        self.recent = {key: deque() for key in self.party}
        self.hot_until: dict[str, float] = {}
        self.busy = 0.0
        self.spent = 0
        self.healer = fight.healer if fight.profile and fight.pool and fight.mana is not None else None
        self.mana = fight.mana
        for event in fight.events:
            # Replace recorded healing once. Attack opportunities keep their recorded times even
            # during a generated heal. Only generated heals use the modeled mana budget.
            if self.healer is not None and event.src == self.healer:
                if event.kind == "heal" or not policy.replay_healer_attacks:
                    continue
            self.schedule(event)

    def schedule(self, event):
        when = round(event.t, _PRECISION)
        if 0 <= when <= round(self.fight.seconds, _PRECISION):
            heappush(self.queue, (when, next(self.steps), event))

    def live_enemies(self):
        return [key for key in self.active if self.hp[key] > 0]

    def victim(self, enemy, opening=None):
        # Unmeasured. Highest threat wins. Keep the last swing target on ties. Seed an unknown target
        # from the observed first swing, and use roster order after a death.
        prior = self.target.get(enemy, opening)
        living = [key for key in self.party if self.hp[key] > 0]
        values = self.threat[enemy]
        return max(living, key=lambda key: (values[key], key == prior), default=None)

    def rescue_target(self):
        # Judgement. Among living enemies still targeting a teammate after swinging at them,
        # try to regain the one with the smallest threat gap. No lookahead to damage or death times.
        gaps = {}
        for enemy in self.live_enemies():
            last = self.target.get(enemy)
            if last and last != self.tank and self.hp[last] and self.victim(enemy) == last:
                values = self.threat[enemy]
                gaps[enemy] = values[last] - values[self.tank]
        return min(gaps, key=gaps.get) if gaps else None

    def attack(self, event, rescue):
        src, dst = event.src, event.dst
        if src is not None and not self.hp[src]:
            return
        if src in self.threat:
            if event.kind == "swing":
                dst = self.victim(src, dst)
                if dst is None:
                    return
                self.target[src] = dst
                self.off_tank += dst != self.tank
        elif src in self.party and event.kind == "swing":
            if src == self.tank and rescue and self.hp[rescue] and dst != rescue:
                self.redirects += 1
                dst = rescue
            elif not self.hp[dst]:
                # Melee can change targets after a kill. Fixed spells and periodic effects cannot.
                # The least remaining HP is a judgement, with earlier engagement breaking ties.
                live = self.live_enemies()
                if not live:
                    return
                dst = min(live, key=self.hp.get)
        if not self.hp[dst]:
            return
        # A miss engages the actual target. A cancelled or redirected attack cannot engage the original one.
        enemy = src if src in self.threat else dst
        if enemy in self.threat:
            self.active[enemy] = None
        damage = min(self.hp[dst], event.amount)
        self.hp[dst] -= damage
        self.low[dst] = min(self.low[dst], self.hp[dst])
        if dst in self.party:
            self.taken[dst] += damage
            if damage:
                self.recent[dst].append((round(event.t, _PRECISION), damage))
        elif src in self.party:
            self.dealt[src] += damage
            # As in party_threat, one threat per damage is an unmeasured party default.
            rate = event.rates[self.policy.fury] if event.rates else 1
            self.threat[dst][src] += damage * rate

    def heal(self, event):
        src, dst = event.src, event.dst
        if not self.hp[dst] or (src is not None and not self.hp[src]):
            return
        if event.kind == "direct":
            # Cast-time spells spend mana on success. Death at the same timestamp cancels first.
            self.pay(self.fight.profile.heal_mana)
        restored = min(self.cap[dst] - self.hp[dst], event.amount)
        self.hp[dst] += restored
        if dst in self.party:
            self.healed[dst] += restored
            if src in self.party:
                active = self.live_enemies()
                rate = event.rates[self.policy.fury] if event.rates else HEAL_THREAT
                for key in active:
                    self.threat[key][src] += rate * restored / len(active)

    def pay(self, share):
        cost = round(share * self.fight.pool)
        self.mana -= cost
        self.spent += cost

    def projected(self, key, t, missing):
        # HealerState.expected's projection over a cast, applied to each player's own incoming damage.
        h = self.fight.profile
        hits = self.recent[key]
        if h.lookback <= 0:
            return missing
        while hits and hits[0][0] < round(t - h.lookback, _PRECISION):
            hits.popleft()
        return missing + sum(amount for _, amount in hits) * h.cast / h.lookback / self.cap[key]

    def triage(self, t):
        h, src = self.fight.profile, self.healer
        if not src or not self.hp[src] or self.busy > t or not self.live_enemies():
            return
        missing = {key: 1 - self.hp[key] / self.cap[key] for key in self.party if 0 < self.hp[key] < self.cap[key]}
        if not missing:
            return
        # One shared caster. Rank by projected missing fraction, then use roster order, tank first.
        # Keep heal sizes at the tank's reference HP even when a different player receives the cast.
        reference = h.reference_hp or self.cap[self.tank]
        risk = {key: self.projected(key, t, value) for key, value in missing.items()}
        patient = max(risk, key=risk.get)
        if risk[patient] >= _quantile(h.start_deficit, self.policy.timing) and (
                round(h.heal_mana * self.fight.pool) <= self.mana):
            self.busy = _later(t, h.cast)
            self.schedule(Action(self.busy, "direct", src, patient, reference * _quantile(h.size, .5)))
            return
        # Deterministic median decision for Renew. Its GCD prevents an overlapping direct cast.
        if not h.hot_deficit or h.hot_chance < .5 or round(h.hot_mana * self.fight.pool) > self.mana:
            return
        due = [key for key in missing if self.hot_until.get(key, 0) <= t and
               missing[key] >= _quantile(h.hot_deficit, self.policy.timing)]
        if due:
            patient = max(due, key=risk.get)
            self.pay(h.hot_mana)
            self.busy = _later(t, HEALER_GCD)
            self.schedule(Action(self.busy, "free", src, patient, 0))
            self.hot_until[patient] = _later(t, HOT_TICKS * HOT_EVERY)
            for i in range(1, HOT_TICKS + 1):
                tick = _later(t, i * HOT_EVERY)
                self.schedule(Action(tick, "tick", src, patient, reference * h.hot / HOT_TICKS))

    def run(self):
        while self.queue:
            t = self.queue[0][0]
            group = []
            while self.queue and self.queue[0][0] == t:
                group.append(heappop(self.queue)[2])
            rescue = self.rescue_target() if self.policy.rescue else None
            # Same-time damage or healing cannot explain an enemy's swing. Resolve incoming attacks
            # before outgoing attacks, then heals, preserving native order within each group.
            for e in group:
                if e.kind in ("swing", "spell") and e.src in self.threat:
                    self.attack(e, rescue)
            for e in group:
                if e.kind in ("swing", "spell") and e.src not in self.threat:
                    self.attack(e, rescue)
            for e in group:
                if e.kind in ("heal", "direct", "tick"):
                    self.heal(e)
            self.triage(t)
        names = labels(self.party, self.tank, self.fight.healer)
        members = [dict(label=names[k], died=self.hp[k] == 0, low=self.low[k] / self.cap[k],
                        taken=self.taken[k], healed=self.healed[k], dealt=self.dealt[k]) for k in self.party]
        result = summary(members, sum(not self.hp[k] for k in self.threat), self.off_tank,
                         self.spent if self.healer else None)
        return dict(result, redirects=self.redirects, healer_left=self.mana if self.healer else None)


def simulate(fight: Fight, policy: Policy = Policy()) -> dict:
    """Return anonymous member and party outcomes inside one recorded window. Never extrapolate a kill."""
    if fight.profile and fight.profile.cast <= 0:
        raise ValueError("Direct heal cast time must be positive.")
    return _Battle(fight, policy).run()
