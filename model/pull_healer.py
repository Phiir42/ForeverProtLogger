"""The group's healer in pull_sim: when it starts a heal on you, how long its casts take, and its Renew and Prayer
of Mending timing."""
from collections import deque
from dataclasses import dataclass, replace
import math
from random import Random

from model.pull_events import EPS

# The group's healer (docs/parser-validation.md, "Healing received from the group"). Renew's ticks: 2,450 gaps
# between ticks of one cast on the character, median 3.000 s (10th to 90th percentile 2.991 to 3.009); 5 ticks on
# most of 703 casts. Renew is an instant and takes the healer's global cooldown (tooltip).
HOT_TICKS, HOT_EVERY = 5, 3.0
HEALER_GCD = 1.5
# Seconds from the hit that takes a Prayer of Mending charge to its heal: 0.03 (median of 164 heals on you in
# Maraudon, 14 December 2026; 10th to 90th percentile 0.017 to 0.043 s).
MEND_DELAY = 0.03


@dataclass(frozen=True)
class Healer:
    """The group's healer as it treats you. It starts a direct heal when the share of your maximum health that it
    expects to be missing when the heal lands reaches a threshold drawn from `start_deficit`, and the heal lands
    `cast` seconds later for a share of your maximum health drawn from `size`. The expected share is the missing
    share now plus the damage you took in the last `lookback` seconds, at that rate over the cast time (0: the
    missing share now). It puts a heal over time on you (HOT_TICKS ticks HOT_EVERY seconds apart, `hot` of your
    maximum health in all) when the missing share reaches a draw from `hot_deficit` and none is running, with
    chance `hot_chance`; when it passes one over it waits for its next direct heal. A direct heal that is due goes
    first. Each threshold is drawn again after the cast it started. The tuples are quantiles at equal steps of
    probability from 0 to 1 (draw_quantile). heal_mana and hot_mana are one cast's share of the healer's mana pool.
    The thresholds are measured with the healer also healing others, so they include that delay.
    A Prayer of Mending charge (`mend` of your maximum health, 0 for a healer without it) heals you MEND_DELAY
    seconds after the first hit you take once it is on you. The first charge is on you a draw from `mend_first`
    seconds after your first hit, each later one a draw from `mend_gap` seconds after the last one healed. Its mana
    is not counted: one cast heals up to five party members, so the part spent on you cannot be told apart.
    With reference_hp set, `size`, `hot` and `mend` are shares of that health instead of yours, so a heal stays the
    same amount when your maximum health changes; the thresholds stay shares of yours. This is an assumption the logs
    support but don't prove: they leave a weak growth of the heal open (config/facts.yaml, healer.heal_size).
    While enemies attack the healer, each direct heal it decides on goes to you with chance `attacked_share`; the
    rest of those casts go to itself or others and keep it busy for the cast. `attacked_chance` gives, as
    (fewest enemies in the pull, chance) pairs in ascending order, the chance that enemies attack the healer in a
    pull of that size, for pulls where no recording says whether they did.
    pipeline/incoming_healing.py fits these from recorded pulls."""
    start_deficit: tuple
    size: tuple
    cast: float = 2.5
    lookback: float = 0.0
    hot_deficit: tuple = ()
    hot: float = 0.0
    hot_chance: float = 1.0
    heal_mana: float = 0.0
    hot_mana: float = 0.0
    reference_hp: float | None = None
    mend: float = 0.0
    mend_first: tuple = (0.0,)
    mend_gap: tuple = (0.0,)
    attacked_share: float = 1.0
    attacked_chance: tuple = ()


def sized_for(healer: Healer | None, hp: float) -> Healer | None:
    """The healer with its heals sized for `hp`, the worn sheet's maximum health, unless they already have a
    reference. Call it before a comparison changes the sheet's health."""
    if healer is None or healer.reference_hp:
        return healer
    return replace(healer, reference_hp=hp)


def draw_quantile(quantiles: tuple[float, ...], rng: Random) -> float:
    """A value from a distribution given as quantiles at equal steps of probability, interpolated linearly."""
    n = len(quantiles)
    if n == 1:
        return quantiles[0]
    x = rng.random() * (n - 1)
    k = min(int(x), n - 2)
    return quantiles[k] + (quantiles[k + 1] - quantiles[k]) * (x - k)


def attacked_chance(healer: Healer, enemies: int) -> float:
    """The chance that enemies attack the healer in a pull of `enemies` enemies."""
    return next((chance for fewest, chance in reversed(healer.attacked_chance) if enemies >= fewest), 0.0)


class HealerState:
    """What the healer is doing during one run. took() records damage you take; act() is called whenever your health
    drops or a heal lands and returns the events the healer's decision schedules: (second, "heal", "tick" or
    "free", amount). With `attacked` set, enemies attack the healer for the whole pull (Healer.attacked_share)."""

    def __init__(self, healer: Healer, max_hp: float, rng: Random, attacked: bool = False) -> None:
        self.h, self.max_hp = healer, max_hp
        # One stream for each kind of decision. A heal that comes earlier or later under other gear then leaves the
        # sizes and thresholds of the heals after it as they were.
        self.rng, self.rng_hot, self.rng_mend, self.rng_elsewhere = (Random(rng.getrandbits(64)) for _ in range(4))
        self.attacked = attacked
        self.elsewhere = 0          # Direct heals decided on but spent on the attacked healer or others
        self.heal_hp = healer.reference_hp or max_hp
        self.busy = 0.0
        self.hot_end = -math.inf
        self._next_heal()
        self.hot_at = draw_quantile(healer.hot_deficit, self.rng_hot) if healer.hot_deficit and healer.hot > 0 else math.inf
        self.mana = 0.0
        self.casts = dict(heal=0, hot=0)
        self.recent: deque[tuple[float, float]] = deque()
        self.recent_sum = 0.0
        self.mend_ready: float | None = None  # Next Prayer of Mending charge, unset before the first hit.
        self.mend_due = False
        self.mends = 0              # Prayer of Mending heals; not in casts, which count the healer's own casts

    def _next_heal(self) -> None:
        self.size = draw_quantile(self.h.size, self.rng)
        self.heal_at = draw_quantile(self.h.start_deficit, self.rng)

    def took(self, now: float, amount: float) -> None:
        if self.h.mend > 0:
            if self.mend_ready is None:
                self.mend_ready = now + draw_quantile(self.h.mend_first, self.rng_mend)
            if now + EPS >= self.mend_ready:
                self.mend_due = True
        if self.h.lookback > 0:
            self.recent.append((now, amount))
            self.recent_sum += amount

    def expected(self, now: float, missing: float) -> float:
        """The share of maximum health the healer expects to be missing when a heal started now lands."""
        h = self.h
        if h.lookback <= 0:
            return missing
        while self.recent and self.recent[0][0] < now - h.lookback:
            self.recent_sum -= self.recent.popleft()[1]
        return missing + self.recent_sum / h.lookback * h.cast / self.max_hp

    def act(self, now: float, health: float) -> list[tuple[float, str, float]]:
        mended: list[tuple[float, str, float]] = []
        if self.mend_due:
            self.mend_due = False
            self.mend_ready = now + MEND_DELAY + draw_quantile(self.h.mend_gap, self.rng_mend)
            self.mends += 1
            mended = [(now + MEND_DELAY, "heal", self.h.mend * self.heal_hp)]
        return mended + self._decide(now, health)

    def _decide(self, now: float, health: float) -> list[tuple[float, str, float]]:
        if now + EPS < self.busy:
            return []
        h, missing = self.h, 1 - health / self.max_hp
        if self.expected(now, missing) >= self.heal_at:
            self.busy = now + h.cast
            size = self.size
            self._next_heal()
            if self.hot_at == math.inf and h.hot_deficit and h.hot > 0:
                self.hot_at = draw_quantile(h.hot_deficit, self.rng_hot)
            if self.attacked and self.rng_elsewhere.random() >= h.attacked_share:
                # The cast goes elsewhere; a wake when it ends, so a heal that is due then is not left until the
                # next hit. Its mana is not counted as spent on you.
                self.elsewhere += 1
                return [(self.busy, "free", 0.0)]
            self.mana += h.heal_mana
            self.casts["heal"] += 1
            return [(self.busy, "heal", size * self.heal_hp)]
        if missing >= self.hot_at and now + EPS >= self.hot_end:
            if self.rng_hot.random() >= h.hot_chance:
                # Passed over until the healer's next direct heal.
                self.hot_at = math.inf
                return []
            self.busy = now + HEALER_GCD
            self.hot_end = now + HOT_TICKS * HOT_EVERY
            self.hot_at = draw_quantile(h.hot_deficit, self.rng_hot)
            self.mana += h.hot_mana
            self.casts["hot"] += 1
            tick = h.hot * self.heal_hp / HOT_TICKS
            # A wake when the global cooldown ends, so a heal that is due then is not left until the next hit.
            return [(now + HOT_EVERY * (k + 1), "tick", tick) for k in range(HOT_TICKS)] + [(self.busy, "free", 0.0)]
        return []
