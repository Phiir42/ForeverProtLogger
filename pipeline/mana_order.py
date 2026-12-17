"""Identify logged mana gains that followed payment at the same native timestamp."""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite


ENERGIZES = {"SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE"}
POWER_EVENTS = ENERGIZES | {"SPELL_DRAIN", "SPELL_PERIODIC_DRAIN", "SPELL_LEECH", "SPELL_PERIODIC_LEECH"}


@dataclass(frozen=True, slots=True)
class Payment:
    """A single observed debit in mana, with log line orders local to this trace."""

    t: float
    cast_order: int
    spell_id: int
    paid: float
    gain_orders: tuple[int, ...]


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _ordered(row):
    return type(row.get("order")) is int and row["order"] >= 0 and _number(row.get("t"))


def _untied(cast, sample, tied, orders, max_gap):
    """The next mana reading follows a cast with no intervening spend or gain."""
    if not cast.get("player_cast") or not _ordered(cast) or not _ordered(sample) or not cast.get("spell_id"):
        return False
    if cast["t"] in tied or sample.get("player_cast") or sample.get("event") in POWER_EVENTS:
        return False
    if not cast["t"] <= sample["t"] <= cast["t"] + max_gap + 1e-8 or sample["order"] <= cast["order"]:
        return False
    if bisect_right(orders, cast["order"]) != bisect_right(orders, sample["order"]):
        return False
    return True


def untied_costs(traces, max_gap=0.1):
    """Count independent mana drops by (spell ID, native cost) for archive checks.

    The same ID can have different costs at different levels. Exclude successes
    sharing a timestamp with a gain, even if the next reading preceded the gain.
    """
    counts: defaultdict[tuple[int, float], Counter[float]] = defaultdict(Counter)
    for trace in traces:
        gains = trace.get("mana_changes", ())
        casts = trace.get("casts", ())
        if not all(map(_ordered, gains)) or not all(map(_ordered, casts)):
            continue
        tied = {g["t"] for g in gains}
        orders = sorted([c["order"] for c in casts] + [g["order"] for g in gains])
        readings = trace.get("mana_readings", ())
        for cast, sample in zip(readings, readings[1:]):
            if not _untied(cast, sample, tied, orders, max_gap):
                continue
            native, cap = cast.get("native_cost"), cast.get("mana_max")
            before, after = cast.get("mana"), sample.get("mana")
            if not all(_number(x) for x in (native, cap, before, after)) or cap != sample.get("mana_max"):
                continue
            if 0 <= after < before <= cap and before - after <= native:
                counts[cast["spell_id"], native][before - after] += 1
    return dict(counts)


def _consistent_debit(samples, after, order, before, cap, native):
    # CAST_SUCCESS precedes payment. An energize reading includes its net gain.
    # Every intervening reading must imply the same debit, even when the first
    # gain is larger than the cost or the player started at full mana.
    paid = None
    total = 0
    last = max(after)
    for i in sorted(samples):
        if i <= order or i > last:
            continue
        sample = samples[i]
        mana = sample.get("mana")
        if (sample.get("player_cast") or sample.get("mana_max") != cap
                or not _number(mana) or not 0 <= mana < cap):
            return None
        amount = _reading_gain(sample, after.get(i))
        if amount is None:
            return None
        total += amount
        debit = before + total - mana
        # The native cost may precede talent discounts. Never infer a discount
        # for replay from these readings alone.
        if not 0 < debit <= min(before, native) or (paid is not None and paid != debit):
            return None
        paid = debit
    return paid


def _payment(cast, gains, readings):
    """The Payment a cast made, measured from the mana readings between its success and the next logged gain, or None
    when the readings are incomplete, inconsistent or cannot separate the cost from a gain."""
    order = cast["order"]
    before, cap, native = cast.get("mana"), cast.get("mana_max"), cast.get("native_cost")
    if (not all(_number(x) for x in (before, cap, native)) or not 0 < before <= cap
            or native <= 0 or cast.get("spell_id") is None):
        return None
    # The success reading already includes any earlier gains at this timestamp.
    after = {g["order"]: g for g in gains if g["order"] > order}
    if not after or any(g["order"] == order for g in gains):
        return None
    samples = {r["order"]: r for r in readings}
    if len(samples) != len(readings) or not after.keys() <= samples.keys():
        return None
    first = samples.get(order)
    if first and (first.get("mana") != before or first.get("mana_max") != cap):
        return None

    paid = _consistent_debit(samples, after, order, before, cap, native)
    if paid is None:
        return None
    return Payment(cast["t"], order, cast["spell_id"], paid, tuple(sorted(after)))


def _reading_gain(sample, gain):
    """The logged mana gain a reading includes (0 when it matches no gain), or None when the reading's event or
    spell disagrees with the gain, the gain has overflow or no positive amount, or an unmatched reading is a power
    event."""
    if gain is None:
        return None if sample.get("event") in POWER_EVENTS else 0
    amount = gain.get("amount")
    if sample.get("event") and sample["event"] not in ENERGIZES:
        return None
    if "spell_id" in gain and sample.get("spell_id", gain["spell_id"]) != gain["spell_id"]:
        return None
    if not _number(amount) or amount <= 0 or gain.get("overflow", 0) != 0:
        return None
    return amount


def measured_payments(trace):
    """Return same-time debits supported by native power readings, in log order.

    Accept only a single cast per timestamp. Missing readings, ambiguous orders,
    overflow and inconsistent balances leave the group unclassified.
    """
    casts, gains, readings = defaultdict(list), defaultdict(list), defaultdict(list)
    for gain in trace.get("mana_changes", ()):
        if _number(gain.get("t")):
            gains[gain["t"]].append(gain)
    for cast in trace.get("casts", ()):
        if cast.get("t") in gains:
            casts[cast["t"]].append(cast)
    for reading in trace.get("mana_readings", ()):
        if reading.get("t") in casts:
            readings[reading["t"]].append(reading)
    result = []
    for t, group in casts.items():
        if len(group) != 1:
            continue
        rows = group + gains[t] + readings[t]
        if not all(map(_ordered, rows)):
            continue
        if len({g["order"] for g in gains[t]}) != len(gains[t]):
            continue
        payment = _payment(group[0], gains[t], readings[t])
        if payment:
            result.append(payment)
    return sorted(result, key=lambda p: p.cast_order)


def post_payment_orders(trace, costs_by_order):
    """Map gain order to cast order only when the independent effective cost agrees.

    costs_by_order maps native CAST_SUCCESS order to the cost for that rank.
    Apply only to a replay of those casts. Preserve every original timestamp.
    """
    return {order: p.cast_order for p in measured_payments(trace)
            if costs_by_order.get(p.cast_order) == p.paid for order in p.gain_orders}
