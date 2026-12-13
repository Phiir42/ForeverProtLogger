"""Choose legal casts independently for each simulated fight."""
from collections import defaultdict

import numpy as np
from rotation_search import EPSILON, FURY, GROUND, JUDGEMENTS, WISDOM

SHIELD = "Holy Shield"
STRIKE = "Holy Strike"


def _available(r):
    return {name: action for name, action in r.actions.items()
            if action.searchable and action.cost <= r.max_mana}


def _in_window(action, now):
    return not action.legal_windows or any(start <= now < end for start, end in action.legal_windows)


def plans(r, mobs):
    actions = _available(r)
    yield "Retry Fury"
    if GROUND in actions:
        yield "Delay"
    if GROUND in r.actions and any(k != GROUND and a.family == GROUND for k, a in actions.items()):
        yield "Downrank"
    if mobs == 1 and r.wisdom and WISDOM in actions and any(j in actions for j in JUDGEMENTS):
        yield "Judge Wisdom"
        yield "Hold Wisdom"
        if FURY in actions:
            yield "Late Wisdom"


class Policy:
    def __init__(self, rules, plan, n):
        self.r = rules
        self.plan = plan
        self.actions = _available(rules)
        self.open_wisdom = plan in ("Judge Wisdom", "Hold Wisdom") and WISDOM in self.actions
        self.gcd = np.zeros(n)
        self.ready = defaultdict(lambda: np.zeros(n))
        self.used = np.zeros(n, bool)
        self.judged_once = np.zeros(n, bool)
        self.delayed = np.zeros(n, bool)
        self.lower = np.zeros(n, bool)
        self.ranks = [GROUND] if GROUND in self.actions else []
        if plan not in ("Retry Fury", "Delay"):
            self.ranks += sorted((k for k, a in self.actions.items() if k != GROUND and a.family == GROUND),
                                 key=lambda k: rules.actions[k].cost, reverse=True)

    def _shield_reserve(self, now, left):
        action = self.actions.get(SHIELD)
        if self.plan == "Retry Fury" or not action:
            return 0
        due = np.maximum(now, self.ready[SHIELD])
        soon = (due < now + left) & (due <= now + 5 + EPSILON)
        if action.legal_windows:
            # The cooldown and a legal window must overlap before the encounter ends.
            eligible = np.zeros_like(soon)
            for start, end in action.legal_windows:
                if start < now + left and start <= now + 5 + EPSILON:
                    eligible |= due < end
            soon &= eligible
        return soon * action.cost

    def choose(self, now, left, alive, mana, fury, wisdom, judged, shield, shield_end):
        """Yield masks one at a time so payments and procs affect subsequent choices at this time."""
        if left <= 0:
            return
        r = self.r

        def attempt(name, condition, reserve=0):
            action = self.actions.get(name)
            if not action or not _in_window(action, now):
                return False
            family = action.family or name
            # The simulator pays immediately after each yield and requires the full cost.
            mask = alive & condition & (self.ready[family] <= now + EPSILON) & (mana >= action.cost + reserve)
            if action.gcd:
                mask &= self.gcd <= now + EPSILON
            if not mask.any():
                return False
            if action.gcd:
                self.gcd[mask] = now + action.gcd_seconds(r.gcd)
            cooldown = action.cooldown
            if family == GROUND:
                cooldown = max(cooldown, r.actions[GROUND].cooldown,
                               r.consecration_ticks*r.consecration_tick_interval)
                if name != GROUND:
                    self.lower |= mask
            self.ready[family][mask] = now + cooldown
            if name == WISDOM:
                self.used |= mask
            yield name, mask
            return True

        def seals():
            if self.open_wisdom:
                yield from attempt(WISDOM, ~self.used)
            elif self.plan == "Late Wisdom" and left >= 15 - EPSILON:
                yield from attempt(WISDOM, ~self.used & (fury > now) & (mana <= .30*r.max_mana + EPSILON))
            if FURY in self.actions:
                hold = (wisdom > now) & ~self.judged_once
                if self.plan in ("Hold Wisdom", "Late Wisdom") and left > 5 + EPSILON:
                    hold |= (wisdom > now) & (mana < .50*r.max_mana - EPSILON)
                if self.open_wisdom:
                    hold |= ~self.used
                yield from attempt(FURY, (fury <= now) & ~hold)

        if "Wisdom" in self.plan:
            # A missed judgement can be retried. An expired debuff must not restart the opener.
            self.judged_once |= judged > now
            self.used |= (wisdom > now) | self.judged_once
        yield from seals()
        for name in JUDGEMENTS:
            if name in self.actions:
                cast = yield from attempt(name, (fury > now) | ((wisdom > now) & ~self.judged_once))
                if cast and "Wisdom" in self.plan:
                    # Off-GCD judgements can change both the debuff and the mana threshold.
                    self.judged_once |= judged > now
                    yield from seals()
        if SHIELD in self.actions:
            yield from attempt(SHIELD, (shield <= 0) | (shield_end <= now))
        if STRIKE in self.actions:
            yield from attempt(STRIKE, True)
        if GROUND not in r.actions or left < r.consecration_tick_interval:
            return
        opportunity = alive & (self.gcd <= now + EPSILON) & (self.ready[GROUND] <= now + EPSILON)
        if not opportunity.any() or not any(_in_window(self.actions[k], now) for k in self.ranks):
            return
        reserve = self._shield_reserve(now, left)
        for rank in self.ranks:
            yield from attempt(rank, opportunity, reserve)
        self.delayed |= opportunity & (self.ready[GROUND] <= now + EPSILON)


def returns(w, trigger, landed, sealed, judged, rng):
    """Roll once per landed trigger. Fury's extra returns are conditional on a successful roll."""
    gain = np.zeros(len(landed))
    for active, rates, amount in ((sealed, w.seal, w.seal_amount), (judged, w.judged, w.judged_amount)):
        p = rates.get(trigger, 0)
        if not p:
            continue
        success = landed & active & (rng.random(len(gain)) < p)
        if trigger == "Judgement of Fury":
            multiple = int(w.fury_returns) + (rng.random(len(gain)) < w.fury_returns % 1)
            gain += success * multiple * amount
        else:
            gain += success * amount
    return gain*w.scale

