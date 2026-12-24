"""Expected returns for independent hit rolls and effects with a cooldown."""
from dataclasses import dataclass
from math import isfinite, sqrt

# Seconds after an extra attack from a block in which no other block brings one (Reckoning). It is here because the
# simulator and the averaged gear model both read it.
RECKONING_LOCKOUT = 1.5


@dataclass(frozen=True)
class Proc:
    triggers: frozenset
    chance: float | None = None
    ppm: float | None = None
    cooldown: float = 0

    def __post_init__(self):
        if ((self.chance is None) == (self.ppm is None)
                or self.chance is not None and not 0 <= self.chance <= 1
                or self.ppm is not None and not 0 <= self.ppm < float("inf")
                or not 0 <= self.cooldown < float("inf")):
            raise ValueError("Specify one probability or PPM and a nonnegative cooldown")

    def probability(self, trigger, speed=None):
        if trigger not in self.triggers:
            return 0.
        if self.chance is not None:
            return self.chance
        if not speed or not isfinite(speed) or speed < 0:
            raise ValueError("PPM needs a positive base weapon speed")
        return min(1., self.ppm * speed / 60)

    def expected(self, opportunities, speed=None):
        """Expected procs per attempt, with timestamps and cooldown in seconds."""
        recent: list[tuple[float, float]] = []
        last = -float("inf")
        for time, trigger, lands in opportunities:
            if not isfinite(time) or time < last or not 0 <= lands <= 1:
                raise ValueError("Expected ordered events and valid landing probabilities")
            last = time
            recent = [(t, p) for t, p in recent if time - t < self.cooldown]
            # Two successes within one lockout are mutually exclusive.
            p = max(0, 1 - sum(v for _, v in recent)) * lands * self.probability(trigger, speed)
            if p and self.cooldown:
                recent.append((time, p))
            yield p

    def rate(self, opportunities, speed=None):
        """Expected procs/s given Poisson rates of landed opportunities per second."""
        raw = 0.
        for trigger, rate in opportunities.items():
            if not isfinite(rate) or rate < 0:
                raise ValueError("Expected finite nonnegative opportunities per second")
            if rate:
                raw += rate * self.probability(trigger, speed)
        return raw / (1 + raw * self.cooldown)


SEAL = Proc(frozenset(("Melee", "Holy Strike")), ppm=15)
FLAT = Proc(SEAL.triggers, chance=.5)
JUDGED = Proc(SEAL.triggers | {"Judgement of Fury", "Consecration"}, chance=.5)


def theory(effect, trigger, speed=None, flat=False):
    """Probability per landed attack or eligible cast. Base speed is in seconds."""
    rule = JUDGED if effect == "Judgement" else FLAT if flat or speed is None else SEAL
    return rule.probability(trigger, speed)


def evidence_key(effect, trigger, weapon):
    """Seal's probability depends on weapon speed. Compare both priors on the same data."""
    return effect, trigger, weapon if effect == "Seal" else None


def check_counts(n, hits):
    if type(n) is not int or type(hits) is not int or not 0 <= hits <= n:
        raise ValueError("Expected integer counts with 0 <= successful opportunities <= trials")


def fit(rows, effect, trigger, rank, weapon, speed=None, flat=False):
    """Return probability, matching successes and trials, and posterior standard deviation.

    Each trial is one landed attack or eligible cast, even with multiple mana returns.
    Unidentified ranks or weapons can supply only the capped pooled evidence.
    """
    prior = theory(effect, trigger, speed, flat)
    if not prior:
        return 0., 0, 0, 0.
    key = evidence_key(effect, trigger, weapon)
    identified = all(value not in (None, 0, "", "unknown") for value in (rank, weapon))
    hits = n = other = total = 0
    for row in rows:
        if evidence_key(row["effect"], row["trigger"], row["weapon"]) != key:
            continue
        check_counts(row["n"], row["hits"])
        if identified and row["rank"] == rank and row["weapon"] == weapon:
            n += row["n"]
            hits += row["hits"]
        else:
            other += row["hits"]
            total += row["n"]
    weight = min(total, 20)
    strength = n + weight + 20
    mean = (hits + 20 * prior + weight * other / max(total, 1)) / strength
    return mean, hits, n, sqrt(mean * (1 - mean) / (strength + 1))


def multiplicity(rows, effect, trigger):
    """Returns conditional on success, pooled across ranks with five single-return successes as prior."""
    successes = returns = 5
    for row in rows:
        if (row["effect"], row["trigger"]) == (effect, trigger):
            successes += row["hits"]
            returns += row["returns"]
    return returns / successes


@dataclass(frozen=True)
class Wisdom:
    seal: dict
    judged: dict
    seal_amount: float
    judged_amount: float
    swings: float
    shield_swings: float
    landing: float
    judge_landing: float
    scale: float = 1.
    fury_returns: float = 1.

    def gain(self, trigger, seal, judged):
        lands = (self.judge_landing
            if trigger == "Judgement of Fury" else 1 if trigger == "Consecration" else self.landing)
        multiple = self.fury_returns if trigger == "Judgement of Fury" else 1.
        return multiple * self.scale * lands * ((self.seal.get(trigger, 0) * self.seal_amount if seal else 0)
                                     + (self.judged.get(trigger, 0) * self.judged_amount if judged else 0))

    def cast_gain(self, trigger, seal, judged, room):
        """Expected gross and retained mana at the current modeled balance."""
        gross = self.gain(trigger, seal, judged)
        if not gross or room <= 0:
            return gross, 0.
        if trigger == "Judgement of Fury":
            # The fitted mean does not identify the exact distribution. Mix the
            # adjacent whole return counts to preserve that mean near the cap.
            n = int(self.fury_returns)
            extra = self.fury_returns - n
            amount = self.judged_amount * self.scale
            if room >= (n + bool(extra)) * amount:
                return gross, gross
            kept = (1 - extra) * min(room, n * amount) + extra * min(room, (n + 1) * amount)
            return gross, self.judge_landing * self.judged.get(trigger, 0) * kept
        # Both effects share a landing roll. Conditional on landing, assume
        # independent returns and apply the cap once to the combined outcome.
        a = self.seal.get(trigger, 0) if seal else 0.
        b = self.judged.get(trigger, 0) if judged else 0.
        x, y = self.seal_amount * self.scale, self.judged_amount * self.scale
        if room >= (x if a else 0) + (y if b else 0):
            return gross, gross
        lands = 1 if trigger == "Consecration" else self.landing
        kept = (a * (1 - b) * min(room, x) + b * (1 - a) * min(room, y)
                + a * b * min(room, x + y))
        return gross, lands * kept

