"""Count Wisdom returns near pairs of attacks excluded from isolated trials.

The reader supplies timestamps in milliseconds. It does not identify the
attack behind a return or establish whether proc rolls are independent.
"""
from bisect import bisect_left, bisect_right
from itertools import pairwise

import wisdom_calibration as wc


def count_pairs(hits, gains, window_ms=80):
    """Summarize one session from wisdom_calibration.read without changing its observations.

    Require exactly two landed attacks of the same kind, at distinct times,
    with no other candidate within the window on either side. Count each
    effect separately when both attacks have the same active aura ID.
    A pair with both effects contributes to both summaries.

    Group pairs by the number of energize records from the first attack
    through window_ms after the second. The count "two" includes tied times.
    "distinct_doubles" lists pairs with exactly two returns at different
    timestamps. "before_and_after" counts the subset with one strictly
    between attacks and one after the second.
    """
    if type(window_ms) is not int or window_ms <= 0:
        raise ValueError("Expected a positive window in milliseconds")
    if any(a[0] > b[0] for a, b in pairwise(hits)) or any(
            a > b for effect in (wc.S, wc.J) for a, b in pairwise(gains.get(effect, ()))):
        raise ValueError("Expected chronological attacks and returns from one session")

    groups = {}
    for i, ((first, trigger, left), (second, other, right)) in enumerate(pairwise(hits)):
        # Judgement of Fury can give two returns on its own. Limit this check to melee attacks.
        if trigger != other or trigger not in ("Melee", "Holy Strike") or not 0 < second - first <= window_ms:
            continue
        # Misses and attacks without an eligible aura still disqualify a nearby pair.
        if ((i and first - hits[i-1][0] <= window_ms)
                or (i+2 < len(hits) and hits[i+2][0] - second <= window_ms)):
            continue
        for effect, label in ((wc.S, "Seal"), (wc.J, "Judgement")):
            rank, next_rank = left.get(effect), right.get(effect)
            if type(rank) is not int or type(next_rank) is not int or rank <= 0 or rank != next_rank:
                continue
            key = label, rank, trigger
            if key not in groups:
                groups[key] = dict(effect=label, rank=rank, trigger=trigger, pairs=0, zero=0, one=0, two=0,
                                   more=0, distinct_doubles=[], before_and_after=0)
            row = groups[key]
            times = gains.get(effect, ())
            # The two windows overlap. A return in both counts once for the pair.
            lo, hi = bisect_left(times, first), bisect_right(times, second + window_ms)
            n = hi - lo
            row["pairs"] += 1
            row[("zero", "one", "two", "more")[min(n, 3)]] += 1
            if n == 2 and times[lo] < times[lo+1]:
                a, b = times[lo:hi]
                row["distinct_doubles"].append(dict(attacks_ms=[first, second], returns_ms=[a, b]))
                row["before_and_after"] += int(first < a < second < b)
    return [groups[key] for key in sorted(groups)]


def scan(path, guid, window_ms=80):
    """Read one native log. Keep these diagnostic counts separate from calibration rows."""
    hits, gains, weapon = wc.read(path, guid)
    return [dict(row, weapon=weapon) for row in count_pairs(hits, gains, window_ms)]
