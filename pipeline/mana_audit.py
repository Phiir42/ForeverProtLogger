"""Compare native spell and energize events with the unchanged rotation replay."""
from collections import Counter, defaultdict, deque
from statistics import median
from typing import NotRequired, TypedDict

from model.cast_replay import EPSILON, GROUND, JUDGEMENTS, replay, spirit_credit

SPIRIT_PERIODS = (.5, 1, 2)


def _uncapped(reading):
    mana, cap = reading.get("mana"), reading.get("mana_max")
    return mana is not None and cap is not None and 0 <= mana < cap


def _mana_events(trace):
    """Join readings, casts and gains by native order, including casts without a power block."""
    readings = {r["order"]: r for r in trace.get("mana_readings", ())}
    gains = {e["order"]: e for e in trace["mana_changes"]}
    casts = {i: r for i, r in readings.items() if r.get("player_cast")}
    casts.update({c["order"]: c for c in trace["casts"] if "order" in c})
    return [(i, readings.get(i), casts.get(i), gains.get(i))
            for i in sorted(readings.keys() | gains.keys() | casts.keys())]


class _Quiet(TypedDict):
    seconds: float
    samples: int
    mana: float
    positive_steps: Counter[float]
    per_second: NotRequired[float | None]


class _Balance(TypedDict):
    pairs: int
    total: int
    change: float
    costs: float
    gains: float
    residual: float | None


def _sample_pair(current, previous, spent, gained, energized, last, balance, quiet):
    """Accumulate a comparable pair, counting passive gains only inside the five-second window."""
    delta = current["mana"] - previous["mana"]
    balance["pairs"] += 1
    balance["change"] += delta
    balance["costs"] += spent
    balance["gains"] += gained
    if (not spent and not energized and delta >= 0 and last is not None
            and last <= previous["t"] < current["t"] <= last + 5 + EPSILON):
        quiet["seconds"] += current["t"] - previous["t"]
        quiet["samples"] += 1
        quiet["mana"] += delta
        if delta:
            quiet["positive_steps"][delta] += 1


def _samples(events, costs, last):
    """Reconcile adjacent native samples, including casts without a power block."""
    quiet: _Quiet = dict(seconds=0.0, samples=0, mana=0, positive_steps=Counter())
    balance: _Balance = dict(pairs=0, total=0, change=0, costs=0, gains=0, residual=None)
    previous = None
    spent = gained = 0
    eligible, energized = True, False
    for order, current, cast, event in events:
        # A power block already includes its energize but precedes payment for its cast.
        if event is not None:
            energized = True
            if event.get("amount") is None or event.get("overflow"):
                eligible = False
            else:
                gained += event["amount"]
        if current is not None:
            if previous is not None:
                balance["total"] += 1
            if (previous and eligible and _uncapped(previous) and _uncapped(current)
                    and previous["mana_max"] == current["mana_max"] and previous["t"] <= current["t"]):
                _sample_pair(current, previous, spent, gained, energized, last, balance, quiet)
            previous = current
            spent = gained = 0
            eligible, energized = True, False
        if cast is not None:
            # The native cost can precede talent discounts. A zero in the model
            # can also mean the spellbook had no matching cost.
            if cast.get("native_cost") == 0:
                continue
            cost = costs.get(order)
            if cost:
                spent += cost
                last = cast["t"]
            else:
                eligible = False
                last = cast["t"] if cast.get("native_cost") else None
    if balance["pairs"]:
        balance["residual"] = balance["change"] + balance["costs"] - balance["gains"]
    quiet["per_second"] = quiet["mana"] / quiet["seconds"] if quiet["seconds"] else None
    return quiet, balance


def regeneration_windows(trace, costs, passive, spirit):
    """Reconcile uninterrupted intervals between native payments without replayed refunds."""
    return _regeneration_windows(_mana_events(trace), costs, passive, spirit)


def _regeneration_windows(events, costs, passive, spirit):
    """Yield the intervals between two uncapped mana readings after a paid cast: the mana gained net of the payment and
    logged gains (residual), the passive and spirit regen expected, and their difference. An interval ends at a change
    in maximum mana, an overflowing gain or an out-of-order reading."""
    anchor = previous = payment = None
    logged = 0
    for order, reading, cast, gain in events:
        if anchor and gain:
            if gain.get("amount") is None or gain.get("overflow"):
                anchor = None
            else:
                logged += gain["amount"]
        if anchor and reading:
            if (not _uncapped(reading) or reading["mana_max"] != anchor["mana_max"]
                    or reading["t"] < previous):
                anchor = None
            else:
                previous = reading["t"]
        if not cast or cast.get("native_cost") == 0:
            continue
        if cast.get("native_cost") is None or not reading or not _uncapped(reading):
            anchor = None
            continue
        if anchor:
            elapsed = reading["t"] - anchor["t"]
            if elapsed > EPSILON:
                residual = reading["mana"] - anchor["mana"] + payment - logged
                outside = max(0, elapsed - 5)
                expected = passive * elapsed + spirit * outside
                yield dict(start=anchor["t"], stop=reading["t"], outside=outside, logged=logged,
                           residual=residual, expected=expected, difference=residual - expected)
        payment = costs.get(order)
        anchor = reading if payment and 0 < payment <= reading["mana"] else None
        logged, previous = 0, reading["t"]


def _debit_differences(drops, controls):
    """Difference between each debit and the median of its short-interval controls."""
    return {order: (elapsed, len(controls[key]), median(controls[key]) - debit)
            for order, (key, debit, elapsed) in drops.items() if controls[key]}


def _record_debit(reading, pending, key, logged, passive, short, controls, drops):
    """Keep waiting only when the reading shares the original timestamp."""
    elapsed = round(reading["t"] - pending["t"], 3)
    if not _uncapped(reading) or reading["mana_max"] != key[-1] or not 0 <= elapsed <= 5:
        pending = None
    elif elapsed > 0:
        debit = pending["mana"] + logged + passive * elapsed - reading["mana"]
        drops[pending["order"]] = (key, debit, elapsed)
        if short:
            controls[key].append(debit)
        pending = None
    return pending


def _payment_drops(events, passive):
    """Estimate debits from the first later reading before spirit recovery can resume."""
    drops: dict[int, tuple[tuple, float, float]] = {}
    controls: defaultdict[tuple, list[float]] = defaultdict(list)
    pending = previous = key = None
    short = False
    logged = 0
    for order, reading, cast, gain in events:
        if pending and gain:
            if gain.get("amount") is None or gain.get("overflow"):
                pending = None
            else:
                logged += gain["amount"]
        if pending and reading:
            assert key is not None
            pending = _record_debit(reading, pending, key, logged, passive, short, controls, drops)
        if cast and cast.get("native_cost") != 0:
            pending = None
            if (cast.get("native_cost") or 0) <= 0:
                previous = None
                continue
            if reading and _uncapped(reading) and cast.get("spell_id"):
                key = (cast.get("name"), cast["spell_id"], cast["native_cost"], reading["mana_max"])
                short = previous is not None and 0 < round(reading["t"] - previous, 3) <= 5
                pending, logged = reading, 0
            previous = cast["t"]
    return _debit_differences(drops, controls)


def post_payment_windows(trace, passive, spirit):
    """Measure recovery from the first later native balance, without a modeled payment."""
    events = _mana_events(trace)
    scan = _RecoveryScan(passive, spirit, _payment_drops(events, passive))
    for order, reading, cast, gain in events:
        if scan.anchor and gain:
            scan.gain(gain)
        if scan.paid is not None and reading:
            scan.reading(reading)
        if cast and cast.get("native_cost") != 0:
            window = scan.cast(order, reading, cast)
            if window is not None:
                yield window
        elif scan.paid is not None and not scan.anchor and reading and 0 < round(reading["t"] - scan.paid, 3) < 5:
            scan.start(reading)
        elif scan.anchor and reading:
            scan.prior = (scan.age, scan.difference)


class _RecoveryScan:
    """post_payment_windows' state between mana events: the last payment's time (paid), the first reading after it
    under five seconds (anchor), logged returns since the anchor, and the last readings each side of five seconds."""

    def __init__(self, passive, spirit, drops):
        self.passive, self.spirit, self.drops = passive, spirit, drops
        self.paid = self.anchor = self.previous = None
        self.left = self.right = self.prior = None
        self.logged = 0
        self.age = self.recovered = self.prediction = self.difference = None

    def gain(self, gain):
        if gain.get("amount") is None or gain.get("overflow"):
            self.paid = self.anchor = None
        else:
            self.logged += gain["amount"]

    def reading(self, reading):
        anchor = self.anchor
        if (not _uncapped(reading) or reading["t"] < self.previous
                or anchor and reading["mana_max"] != anchor["mana_max"]):
            self.paid = self.anchor = None
            return
        self.previous = reading["t"]
        if not anchor:
            return
        # Native timestamps have millisecond precision at the five-second boundary.
        self.age = round(self.previous - self.paid, 3)
        self.recovered = reading["mana"] - anchor["mana"] - self.logged
        self.prediction = self.passive * (self.previous - anchor["t"]) + self.spirit * max(0, self.age - 5)
        self.difference = self.recovered - self.prediction
        if self.age <= 5:
            self.left = (self.age, self.difference)
        elif self.right is None:
            self.right = (self.age, self.difference)

    def cast(self, order, reading, cast):
        """The window that ends at this paid cast, or None; starts the next payment."""
        known = (cast.get("native_cost") or 0) > 0
        window = None
        anchor = self.anchor
        if known and anchor and reading and reading["t"] > anchor["t"]:
            window = self.window(order, reading, cast)
        # Even a capped prepayment balance can be followed by an uncapped sample.
        self.paid = self.previous = cast["t"] if known else None
        self.anchor = None
        return window

    def window(self, order, reading, cast):
        # Compare two positive spans under the same regeneration rule.
        age, difference, prior = self.age, self.difference, self.prior
        assert self.anchor is not None and age is not None
        start, initial = self.right or (round(self.anchor["t"] - self.paid, 3), 0)
        pair = None
        if prior and start < prior[0] < age:
            pair = (prior[0] - start, prior[1] - initial, age - prior[0], difference - prior[1])
        return dict(paid=self.paid, start=self.anchor["t"], stop=reading["t"], age=age,
                    observed=self.recovered, prediction=self.prediction, difference=difference,
                    spirit_rate=self.spirit, left=self.left, right=self.right, pair=pair,
                    followup=self.drops.get(order) if pair and age > 5 else None, spell=cast.get("name"))

    def start(self, reading):
        self.anchor, self.logged = reading, 0
        self.prior = None
        self.left, self.right = (round(reading["t"] - self.paid, 3), 0), None


def post_payment_report(rows):
    """Report lines comparing the mana recovered after each payment with the modeled regeneration, grouped by time
    since the payment. Empty when no row has such a window."""
    windows = [w for row in rows for w in row.get("post_payment_windows", ())]
    if not windows:
        return []
    lines = ["", "## Recovery after payment", "",
             "This check starts with the first later mana sample before five seconds and ends just before "
             "the next paid cast. It subtracts logged returns and uses the pull snapshot's casting and "
             "out-of-cast regeneration rates. No spell cost estimate enters the balance. Positive differences "
             "mean more recovery than predicted. Changes in buffs or unlogged gains can affect the result.", "",
             "| Time since payment | Intervals | Positive differences | Mean difference | Mean absolute difference |",
             "|---|---:|---:|---:|---:|"]
    for label, low, high in (("Up to 5 s", 0, 5), ("Over 5 to 7 s", 5, 7), ("Over 7 s", 7, float("inf"))):
        errors = [w["difference"] for w in windows if low < w["age"] <= high]
        if errors:
            n = len(errors)
            lines.append(f"| {label} | {n} | {sum(e > 0 for e in errors)} | {sum(errors)/n:+.2f} | "
                         f"{sum(map(abs, errors))/n:.2f} |")
    lines += _late_recovery_lines(windows)
    crossings = [(i, w) for i, row in enumerate(rows, 1)
                 for w in row.get("post_payment_windows", ()) if w.get("right")]
    lines += _five_second_lines(crossings)
    lines += _reading_pair_lines(windows)
    lines += _next_cast_lines(crossings)
    return lines


def _late_recovery_lines(windows):
    """Scenarios that add extra spirit recovery to intervals longer than five seconds."""
    lines = []
    late = [(w["difference"], w["spirit_rate"]) for w in windows
            if w["age"] > 5 and w.get("spirit_rate", 0) > 0]
    if late:
        lines += ["", f"These scenarios add one extra amount of spirit recovery in each of {len(late)} "
                  "intervals longer than five seconds with a positive spirit rate. Each uses the rate "
                  "from that pull. The replay and recommendations stay unchanged.", "",
                  "| Extra recovery per interval | Mean absolute error in mana | Closer | Farther |",
                  "|---|---:|---:|---:|"]
        for seconds in (0, 0.15, 0.35, 0.45):
            errors = [abs(delta - rate * seconds) for delta, rate in late]
            changes = [error - abs(delta) for error, (delta, _) in zip(errors, late)]
            closer = sum(d < -EPSILON for d in changes)
            farther = sum(d > EPSILON for d in changes)
            lines.append(f"| {seconds:.2f} s | {sum(errors)/len(errors):.2f} | {closer} | {farther} |")
        lines += ["", "Periodic scenarios credit a full period immediately after five seconds and again "
                  "after each period expires. Each payment restarts the delay. These are hypothetical "
                  "timings. The comparison uses the same intervals and continuous baseline as above.", "",
                  "| Period | Mean absolute error in mana | Closer | Farther |", "|---|---:|---:|---:|"]
        for period in SPIRIT_PERIODS:
            errors, changes = [], []
            for w in windows:
                if w["age"] <= 5 or w.get("spirit_rate", 0) <= 0:
                    continue
                elapsed = w["age"] - 5
                extra = (spirit_credit(elapsed, period) - elapsed) * w["spirit_rate"]
                errors.append(abs(w["difference"] - extra))
                changes.append(errors[-1] - abs(w["difference"]))
            lines.append(f"| {period:.2f} s | {sum(errors)/len(errors):.2f} | "
                         f"{sum(d < -EPSILON for d in changes)} | {sum(d > EPSILON for d in changes)} |")
    return lines


def _five_second_lines(crossings):
    """Each interval that crosses five seconds after a payment, split into before, middle and after."""
    lines = []
    if crossings:
        lines += ["", "### Recovery around five seconds", "",
                  "Each row splits the difference in mana between observed and predicted recovery. "
                  "The middle interval runs from the last sample at or before five seconds to the first "
                  "sample after it. Times are seconds since payment. A dash means no separate interval "
                  "was measured. The samples do not establish exactly when regeneration resumed.", "",
                  "| Pull | Payment time (s) | Middle interval (s) | Before | Middle | After | Total |",
                  "|---:|---:|---:|---:|---:|---:|---:|"]
        for i, w in crossings:
            a, early = w["left"]
            b, cumulative = w["right"]
            before = f"{early:+.2f}" if early or a > round(w["start"] - w["paid"], 3) else "—"
            tail = w["difference"] - cumulative
            after = f"{tail:+.2f}" if tail or b < w["age"] else "—"
            lines.append(f"| {i} | {w['paid']:.3f} | {a:.3f} to {b:.3f} | {before} | "
                         f"{cumulative - early:+.2f} | {after} | {w['difference']:+.2f} |")
    return lines


def _reading_pair_lines(windows):
    """Mana readings in the two spans before a paid cast, on each side of five seconds."""
    lines = []
    pairs = [w for w in windows if w.get("pair")]
    if pairs:
        lines += ["", "### Mana readings before paid casts", "",
                  "Each comparison uses two consecutive spans on the same side of five seconds. "
                  "The earlier span runs from the first reading on that side to the last reading before "
                  "the cast. The final span ends at the cast's prepayment reading. Both spans must have "
                  "positive duration. Differences are observed minus predicted mana after removing logged "
                  "returns. A larger final difference can reflect when the game updates a reading.", "",
                  "| Time since payment | Pairs | Mean earlier seconds | Mean earlier difference | "
                  "Mean final seconds | Mean final difference | Positive final differences |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label, late in (("Up to 5 s", False), ("Over 5 s", True)):
            group = [w["pair"] for w in pairs if (w["age"] > 5) == late]
            if group:
                seconds, delta, tail_seconds, tail_delta = (sum(col) / len(group) for col in zip(*group))
                lines.append(f"| {label} | {len(group)} | {seconds:.3f} | {delta:+.2f} | "
                             f"{tail_seconds:.3f} | {tail_delta:+.2f} | {sum(p[3] > EPSILON for p in group)} |")
    return lines


def _next_cast_lines(crossings):
    """Mana drop of the next paid cast against the median drop of the same spell within five seconds of a payment."""
    lines = []
    matched = [(i, w) for i, w in crossings if w.get("followup")]
    if matched:
        lines += ["", "### Mana after the next paid cast", "",
                  "For each paired cast after five seconds, compare its mana drop with the median drop "
                  "for the same spell ID, logged cost and mana cap in this pull within five seconds of "
                  "a previous payment. Drops account for passive income and logged returns. The later "
                  "difference assumes the same effective cost. A smaller drop increases that difference. "
                  "The same comparison cast can serve more than once.", "",
                  "| Pull | Cast time (s) | Spell | Comparisons | Delay (s) | Final difference at cast | "
                  "Difference at next reading |", "|---:|---:|---|---:|---:|---:|---:|"]
        for i, w in matched:
            delay, count, adjustment = w["followup"]
            final = w["pair"][3]
            lines.append(f"| {i} | {w['stop']:.3f} | {w['spell']} | {count} | {delay:.3f} | "
                         f"{final:+.2f} | {final + adjustment:+.2f} |")
    return lines


def _comparable_action(actions, name, gap, change, native_cost, t, first, errors):
    if gap is None or not change or change >= 0 or not native_cost:
        return None
    action = actions.get(name)
    if not action or action.cast_time or action.cost <= 0:
        return None
    if abs(t - first) <= EPSILON and not (
            len(errors) == 1 and errors[0][0] == name and "mana short" in errors[0][1]):
        return None
    return action


def affordability(pull, rows):
    """Compare prepayment balances only until the first replay violation."""
    actions = pull.rules.actions
    first = min((t for t, _, _ in pull.actual.issues), default=float("inf"))
    errors = [(name, reason) for t, name, reason in pull.actual.issues if t == first]
    check = _Affordability(actions, (pull.fight.get("initial_cooldowns") or {}).get("Holy Shield", 0))
    for t, _, name, change, actual, before, gap, native_cost in rows:
        if t > first + EPSILON:
            break
        # A shield cast restarts its cooldown even when its mana reading is missing.
        if check.shield and name == "Holy Shield" and change is not None and before is not None:
            check.shield_ready = t + check.shield.cooldown
        action = _comparable_action(actions, name, gap, change, native_cost, t, first, errors)
        if not action:
            continue
        check.paid_cast(t, name, action, actual, before)
    return dict(checked=check.checked, changed=check.changed, ground=check.ground, reserve=check.reserve,
                due=check.due, timed=check.timed, released=check.released)


class _Affordability:
    """affordability's counts: paid casts checked, casts whose affordability the modeled balance changed, and for
    Consecration the rank held back for Holy Shield's cost under the recorded and the modeled balance."""

    def __init__(self, actions, shield_ready):
        self.ranks = sorted((a.cost, name) for name, a in actions.items()
                            if (a.family or name) == GROUND and a.cost > 0 and a.searchable)
        self.shield = actions.get("Holy Shield")
        self.shield_ready = shield_ready
        self.checked = self.ground = self.due = 0
        self.changed, self.reserve, self.timed, self.released = [], [], [], []

    def best(self, balance, keep):
        return next((name for cost, name in reversed(self.ranks)
                     if cost + keep <= balance + EPSILON), "Skip")

    def paid_cast(self, t, name, action, actual, before):
        self.checked += 1
        if (actual + EPSILON >= action.cost) != (before + EPSILON >= action.cost):
            self.changed.append((t, name, action.cost, actual, before))
        shield = self.shield
        if shield and shield.cost > 0 and (action.family or name) == GROUND and self.ranks:
            self.ground_cast(t, actual, before)

    def ground_cast(self, t, actual, before):
        self.ground += 1
        held = self.best(actual, self.shield.cost)
        modeled = self.best(before, self.shield.cost)
        if held != modeled:
            self.reserve.append((t, held, modeled))
        soon = self.shield_ready <= t + 5 + EPSILON
        self.due += int(soon)
        keep = self.shield.cost if soon else 0
        allowed, predicted = self.best(actual, keep), self.best(before, keep)
        if allowed != predicted:
            self.timed.append((t, allowed, predicted))
        if allowed != held:
            self.released.append((t, held, allowed))


def gap_breakdown(row, stop, total):
    """Partition the pre-cast gap by changes between comparable paid casts."""
    gaps = {}
    for t, _, change, _, _, gap in row.get("events", ()):
        if t <= stop and change is not None and change < 0:
            # Simultaneous payments cannot be joined by timestamp alone.
            gaps[t] = gap if t not in gaps else None
    short: list[float] = []
    long: list[float] = []
    for w in row.get("regen_windows", ()):
        start, end = w["start"], w["stop"]
        left, right = gaps.get(start), gaps.get(end)
        if left is None or right is None:
            continue
        bucket = long if w["outside"] > 0 else short
        bucket.append(right - left)
    return len(short), sum(short), len(long), sum(long), total - sum(short) - sum(long)


def _instant_family(actions, row, cast):
    """Only compare an off-global Judgement with a global spell at a known cost."""
    action = actions.get(row[2]) if row else None
    if (not action or action.cast_time or not cast.get("mana_max") or cast.get("native_cost") is None
            or (cast["native_cost"] == 0) != (action.cost == 0)):
        return None
    assert row is not None
    family = action.family or row[2]
    if not ((family in JUDGEMENTS and not action.gcd)
            or (family in (GROUND, "Holy Strike", "Holy Shield") and action.gcd)):
        return None
    return family


def pair_budgets(pull, trace, rows):
    """Compare adjacent instant casts against the balance before either payment."""
    actions = pull.rules.actions
    shield = actions.get("Holy Shield")
    ready = (pull.fight.get("initial_cooldowns") or {}).get("Holy Shield", 0)
    first_issue = min((t for t, _, _ in pull.actual.issues), default=float("inf"))
    matched = {row[1]: row for row in rows if row[6] is not None and row[3] is not None}
    previous = None
    for cast in trace["casts"]:
        t = cast.get("t")
        if t is None or t >= first_issue - EPSILON:
            break
        if shield and cast["name"] == "Holy Shield":
            ready = t + shield.cooldown
        row = matched.get(cast.get("order"))
        family = _instant_family(actions, row, cast)
        if family is None:
            previous = None
            continue
        assert row is not None
        if previous:
            earlier, other, cap = previous
            delay = t - earlier[0]
            if (0 <= delay <= .5 + EPSILON and (family in JUDGEMENTS) != (other in JUDGEMENTS)
                    and cap == cast.get("mana_max")):
                keep = shield.cost if (shield and GROUND in (family, other)
                                       and ready <= earlier[0] + 5 + EPSILON) else 0
                yield dict(start=earlier[0], first=earlier[2], second=row[2], delay=delay,
                           cost=-earlier[3] - row[3], keep=keep, native=earlier[4], replay=earlier[5])
                previous = None
                continue
        previous = row, family, cast.get("mana_max")


def pair_budget_lines(entries):
    pairs = [(i, p) for i, row in entries for p in row.get("pair_budgets", ())]
    if not pairs:
        return []
    def covers(p, key):
        return p[key] + EPSILON >= p["cost"] + p["keep"]

    native = sum(covers(p, "native") for _, p in pairs)
    modeled = sum(covers(p, "replay") for _, p in pairs)
    lines = ["", "### Mana for two casts together", "",
             f"Before the first cast, recorded mana covered {native} of {len(pairs)} pairs and replay mana "
             f"covered {modeled}. Each pair includes Judgement or Swift Judgement off the global cooldown and "
             "an adjacent cast on the global cooldown within 0.5 seconds, before the first replay issue. "
             "Mana left subtracts both modeled costs and the reserve, ignoring intervening returns. "
             "Consecration reserves Holy Shield when due within five seconds. This does not establish which "
             "buttons were highlighted or whether the client could read mana.", "",
             "| Pull | Start (s) | First | Second | Delay (ms) | Cost | Reserve | Native left | Replay left |",
             "|---:|---:|---|---|---:|---:|---:|---:|---:|"]
    for i, p in pairs:
        required = p["cost"] + p["keep"]
        lines.append(f"| {i} | {p['start']:.3f} | {p['first']} | {p['second']} | {p['delay']*1000:.0f} | "
                     f"{p['cost']:g} | {p['keep']:g} | {p['native']-required:.1f} | {p['replay']-required:.1f} |")
    return lines


def _common_errors(results):
    # Every scenario must be scored on the same native events before any clamped follow-up.
    stop = min(issue[0] for _, _, issue, _ in results if issue)
    errors = [{(time, order, spell): abs(gap) for time, order, spell, _, _, _, gap, _ in events
               if time <= stop and gap is not None} for _, _, _, events in results]
    common = sorted(set.intersection(*(set(d) for d in errors)))
    if not common:
        return []
    return [(period, balance, issue, len(common), sum(d[k] for k in common) / len(common))
            for (period, balance, issue, _), d in zip(results, errors)]


def recovery_replays(pull, comparison, trace, rows):
    """Test a recorded instant cast at the first mana failure and keep later failures visible."""
    if not pull.rules.spirit_mana_per_second or not comparison["changed"]:
        return []
    t, name, cost, actual, before = comparison["changed"][-1]
    if actual < cost or before + EPSILON >= cost or not pull.actual.issues:
        return []
    first = min(pull.actual.issues)
    if abs(first[0] - t) > EPSILON or first[1] != name or "mana short" not in first[2]:
        return []
    results: list[tuple[float | None, float | None, tuple | None, list]] = [(None, before, first, rows)]
    for period in SPIRIT_PERIODS:
        alternative, _, _, _, result = _ledger(pull, trace, period)
        issue = min(result.issues, default=None)
        balances = [mana for time, _, spell, _, _, mana, gap, _ in alternative
                    if spell == name and abs(time - t) <= EPSILON and gap is not None]
        # A previous illegal cast can change the balance of every subsequent cast.
        if len(balances) != 1:
            return []
        balance = None if issue and issue[0] < t - EPSILON else balances[0]
        results.append((period, balance, issue, alternative))
    return _common_errors(results)


def _scenario_lines(entries):
    lines = []
    scenarios = [(i, row["recovery_replays"]) for i, row in entries if row.get("recovery_replays")]
    if scenarios:
        lines += ["", "### Would different recovery timing cover the cast?", "",
                  "Each replay keeps the recorded cast order and times. Periodic recovery credits a full "
                  "period immediately after the five-second delay, then repeats at that interval. "
                  "Mean absolute error uses the same recorded balances through the earliest issue across "
                  "all scenarios. A dash means an earlier issue invalidated the balance. These scenarios "
                  "do not change live advice.",
                  "", "| Pull | Original shortfall | Recovery | Mana before cast | Mean error "
                  "(casts) | First replay issue |",
                  "|---:|---|---|---:|---:|---|"]
        for i, cases in scenarios:
            t, name, _ = cases[0][2]
            for period, balance, issue, n, error in cases:
                mode = f"{period:g} s" if period else "Continuous"
                mana = f"{balance:.1f}" if balance is not None else "—"
                reason = f"{issue[0]:.3f}s {issue[1]}, {issue[2]}" if issue else "None"
                lines.append(f"| {i} | {t:.3f}s {name} | {mode} | {mana} | {error:.2f} ({n}) | {reason} |")
    return lines


def _reserve_lines(samples):
    lines = []
    ground = sum(r["ground"] for _, r in samples)
    if ground:
        reserve = [(i, change) for i, r in samples for change in r["reserve"]]
        lines += ["", f"Reserving one Holy Shield on every checked Consecration changed the highest affordable "
                  f"rank between balances on {len(reserve)} of {ground} casts. This scenario ignores cooldowns "
                  "and rank limits. Plain Consecration means full rank."]
        for i, (t, actual, before) in reserve:
            lines.append(f"- Pull {i} at {t:.3f}s. Native balance allows {actual}. Replay balance allows {before}.")
        due = sum(r["due"] for _, r in samples)
        timed = [(i, change) for i, r in samples for change in r["timed"]]
        released = [(i, change) for i, r in samples for change in r["released"]]
        lines += ["", f"Holy Shield was ready or due within five seconds on {due} of {ground} casts. "
                  f"Reserving mana only then allowed a higher rank on {len(released)} casts at native balances. "
                  f"Native and replay balances disagreed on {len(timed)} ranks under this rule. "
                  "This comparison uses the opening cooldown and recorded shield casts. It excludes other "
                  "mana reserves and profile rank limits."]
        for i, (t, held, allowed) in released:
            lines.append(f"- Pull {i} at {t:.3f}s. Always reserving allows {held}. Timing the reserve "
                         f"allows {allowed}.")
        for i, (t, actual, before) in timed:
            lines.append(f"- Pull {i} at {t:.3f}s with the timed reserve. Native balance allows "
                         f"{actual}. Replay balance allows {before}.")
    return lines


def affordability_lines(entries):
    """Report lines on the paid instant casts where the native and replayed mana balances disagree about whether the
    cast was affordable. Empty when nothing was checked."""
    samples = [(i, r["affordability"]) for i, r in entries if r.get("affordability")]
    checked = sum(r["checked"] for _, r in samples)
    if not checked:
        return []
    changes = [(i, change) for i, r in samples for change in r["changed"]]
    lines = ["", "### Mana available for recorded casts", "",
             f"Native and replay balances disagreed about affordability on {len(changes)} of {checked} "
             "paid instant casts. Both balances use the same modeled cost. Comparisons stop at the first "
             "replay issue and include that cast only for a mana shortfall. These checks do not test other "
             "spell restrictions or changes in the player's choices."]
    if changes:
        lines += ["", "| Pull | Seconds | Spell | Cost | Native mana | Replay mana |",
                  "|---:|---:|---|---:|---:|---:|"]
        for i, (t, name, cost, actual, before) in changes:
            lines.append(f"| {i} | {t:.3f} | {name} | {cost:g} | {actual:g} | {before:.1f} |")
        audits = dict(entries)
        lines += ["", "The gap is native mana minus replay mana before the cast. Changes are grouped by "
                  "time between payments. Other includes the opening gap and intervals without comparable "
                  "balances. These changes can include cost errors and unlogged gains.", "",
                  "| Pull | Cast time (s) | Gap | Up to 5s (count) | Over 5s (count) | Other |",
                  "|---:|---:|---:|---:|---:|---:|"]
        for i, (t, _, _, actual, before) in changes:
            total = actual - before
            n, short, m, long, other = gap_breakdown(audits[i], t, total)
            lines.append(f"| {i} | {t:.3f} | {total:+.1f} | {short:+.1f} ({n}) | "
                         f"{long:+.1f} ({m}) | {other:+.1f} |")
        lines += _scenario_lines(entries)
    lines += _reserve_lines(samples)
    return lines


def _ledger(pull, trace, period=None):
    """Match payments by replay completion time and native successes by spell family."""
    ledger: list[tuple] = []
    payments: list[tuple] = []
    durations = getattr(pull, "observed_durations", None) or {}
    result = replay(pull.rules, pull.duration, pull.mana, pull.casts, ledger=ledger, payments=payments,
                    observed_durations=durations, post_payment=getattr(pull, "post_payment", None),
                    spirit_period=period, **pull.fight)
    completed: defaultdict[str, deque[tuple[float, float]]] = defaultdict(deque)
    for t, name, before, _ in payments:
        completed[name].append((t, before))
    queues: defaultdict[str, deque[dict]] = defaultdict(deque)
    for cast in trace["casts"]:
        queues[cast["name"]].append(cast)
    rows: list[tuple] = []
    costs, checks, free_casts = {}, [], []
    for start, name, at_start, cost in ledger:
        action = pull.rules.actions.get(name)
        key = (action.family if action else None) or name
        native = queues[key].popleft() if queues[key] else {}
        if "order" in native:
            costs[native["order"]] = cost
        # A blocked or unfinished cast has no payment. Keep its native sample
        # separate from later successes of the same spell.
        due = start + durations.get((start, name), action.cast_time if action else 0)
        t = native.get("t", due)
        actual = native.get("mana")
        native_cost = native.get("native_cost")
        before = gap = None
        # Replay can charge at a coincident event or pull end within EPSILON of the due time.
        available = completed[name]
        if available and abs(available[0][0] - due) <= EPSILON:
            paid_at, before = available.popleft()
            if native_cost == 0 and cost:
                free_casts.append((t, name, cost))
            # Some fixed utility spells pay at replay start. A later native
            # success may include gains that the replay has not received yet.
            if abs(t - paid_at) > EPSILON:
                rows.append((paid_at, float("inf"), name, -cost, None, before, None, 0))
                before = cost = None
            elif actual is not None:
                gap = actual - before
                if native_cost != 0 and cost > at_start:
                    checks.append((name, actual, cost, at_start, t-start))
        else:
            cost = None
        change = -cost if cost is not None else None
        rows.append((t, native.get("order", 0), name, change, actual, before, gap, native_cost))
    for e in trace["mana_changes"]:
        rows.append((e["t"], e["order"], e["name"], e.get("amount"), None, None, None, 0))
    return sorted(rows, key=lambda r: r[:2]), costs, checks, free_casts, result


def audit(pull, trace):
    """The mana audit of one replayed pull: each cast's payment against the recorded mana, the five-second rule
    transitions, mana-short issues, regeneration windows, affordability, pair budgets and recovery replays."""
    rows, costs, checks, free_casts, _ = _ledger(pull, trace)
    events, transitions = [], []
    gaps: list[tuple[float, str, float]] = []
    last_payment = last_native = trace["carry_in"]["last_spend"]
    for t, _, name, change, actual, before, gap, native_cost in rows:
        events.append((t, name, change, actual, before, gap))
        if gap is not None:
            if (gaps and last_payment is not None and last_payment == last_native
                    and gaps[-1][0] < last_payment + 5 - EPSILON <= t):
                difference = gap - gaps[-1][2]
                if abs(difference) >= 5:
                    transitions.append((last_payment, t, difference))
            gaps.append((t, name, gap))
        if before is not None and change:
            last_payment = t
        if native_cost is None:
            last_native = None
        elif native_cost:
            last_native = t
    issues = [(t, name, reason) for t, name, reason in pull.actual.issues if "mana short" in reason]
    native = _mana_events(trace)
    quiet, balance = _samples(native, costs, trace["carry_in"]["last_spend"])
    windows = list(_regeneration_windows(native, costs, pull.rules.base_mana_per_second,
                                         pull.rules.spirit_mana_per_second))
    comparison = affordability(pull, rows)
    return dict(events=events, issues=issues, quiet=quiet, balance=balance, checks=checks, free_casts=free_casts,
                regen_windows=windows, affordability=comparison,
                pair_budgets=list(pair_budgets(pull, trace, rows)),
                recovery_replays=recovery_replays(pull, comparison, trace, rows),
                passive=pull.rules.base_mana_per_second, transitions=transitions,
                first=next((x for x in gaps if abs(x[2]) >= 5), None),
                peak=max(gaps, key=lambda x: abs(x[2]), default=None))


def _interval_lines(entries):
    lines = []
    windows = [(i, w) for i, row in entries for w in row.get("regen_windows", ())]
    if windows:
        lines += ["", "### Regeneration between payments", "",
                  "Native balances are measured before each payment. The residual adds back the first modeled "
                  "cost and subtracts logged returns. It can include cost errors or unlogged gains. "
                  "The prediction uses passive income throughout and spirit after five seconds. "
                  "Intervals with missing payment evidence, cap changes, capped readings or overflow are excluded.", ""]
        for outside, label in ((False, "Up to five seconds"), (True, "Over five seconds")):
            errors = [abs(w["difference"]) for _, w in windows if (w["outside"] > 0) == outside]
            if errors:
                lines.append(f"- {label} — {len(errors)} intervals, mean absolute difference "
                             f"{sum(errors)/len(errors):.1f} mana.")
        long = [(i, w) for i, w in windows if w["outside"] > 0]
        if long:
            lines += ["", "| Pull | Payment times (s) | Seconds past five | Logged returns | Residual "
                      "| Predicted | Difference |",
                      "|---:|---:|---:|---:|---:|---:|---:|"]
            for i, w in long:
                lines.append(f"| {i} | {w['start']:.3f} to {w['stop']:.3f} | {w['outside']:.3f} | "
                             f"{w['logged']:.0f} | {w['residual']:.1f} | {w['expected']:.1f} | "
                             f"{w['difference']:+.1f} |")
    return lines


def describe(rows):
    """The mana audit section for the rows that have one: per pull, the first balance gap between native readings and
    the replay, the cast ledger around it and the quiet gains. Empty when no row has an audit."""
    entries = [(i, row["audit"]) for i, row in enumerate(rows, 1) if row.get("audit")]
    if not entries:
        return []
    lines = ["", "## Mana audit", "",
             "Cast balances are compared only when native success and replay payment coincide. Otherwise "
             "the ledger shows separate times. Positive gaps mean the "
             "replay has less mana. The first gap is the first difference of at least 5 mana in either direction. "
             "The ledger shows modeled cast costs and net logged gains in native order at equal times. "
             "The replay credits a same-time gain after payment only when native readings confirm the modeled "
             "cost and event order. Other gains come first. Passive regeneration, overflow and event timing "
             "can affect the difference. A gap does not establish a missing refund. Balances after a failed cast "
             "are diagnostic because replay clamps spending at zero. Quiet gains cover uncapped, nondecreasing "
             "readings within five seconds of spending with no intervening cost or logged energize. "
             "The modeled passive rate includes confirmed party buffs. Native balances on cast-time spells "
             "come from cast success and cannot establish the balance at cast start.", "",
             "The sample balance covers adjacent readings below the same mana cap. It excludes logged overflow "
             "and unknown costs. Casts recorded as free count as zero in this balance. The residual is the "
             "observed change plus modeled costs minus net logged gains. It includes passive regeneration "
             "and any cost differences.", "",
             "| Pull | First gap | Largest gap | First unaffordable cast | Quiet gains / sampled time |",
             "|---:|---|---|---|---:|"]
    def fmt(entry):
        return f"{entry[0]:.3f}s {entry[1]} ({entry[2]:+.1f})" if entry else "—"
    for i, row in entries:
        issue = "—"
        if row["issues"]:
            t, name, reason = row["issues"][0]
            issue = f"{t:.3f}s {name}, {reason}"
        q = row["quiet"]
        quiet = f"{q['mana']:.0f} / {q['seconds']:.1f}s" if q["seconds"] else "—"
        lines.append(f"| {i} | {fmt(row['first'])} | {fmt(row['peak'])} | {issue} | {quiet} |")
    lines.extend(affordability_lines(entries))
    lines.extend(pair_budget_lines(entries))
    lines += _interval_lines(entries)
    for i, row in entries:
        lines += ["", f"<details><summary>Pull {i} mana events</summary>", "",
                  f"Modeled passive income {row['passive']:.2f} mana/s inside the five-second rule.", ""]
        b = row.get("balance")
        if b and b["pairs"]:
            lines += [f"Sample balance across {b['pairs']} of {b['total']} intervals. "
                      f"Mana changed by {b['change']:+.0f} with {b['costs']:.0f} in modeled costs and "
                      f"{b['gains']:.0f} in logged gains. Residual {b['residual']:+.1f} mana.", ""]
        elif b:
            lines += ["No comparable mana intervals.", ""]
        for t, name, cost in row.get("free_casts", ()):
            lines += [f"At {t:.3f}s the native cost was zero for {name}. Replay charged {cost:.0f} mana.", ""]
        for name, actual, cost, before, offset in row["checks"]:
            lines += [f"{name} cost {cost:.0f}. Replay had {before:.1f} at cast start. Native cast success "
                      f"showed {actual:.0f} mana {offset:.3f}s later ({actual-cost:+.0f} after cost).", ""]
        for start, stop, difference in row["transitions"]:
            lines += [f"After {stop-start:.2f}s since spending, the gap at {stop:.3f}s changed by "
                      f"{difference:+.1f} mana from the previous comparable reading. This interval crossed "
                      "the five-second regeneration boundary.", ""]
        lines += ["| Seconds | Source or cast | Mana change | Native | Replay | Gap |",
                  "|---:|---|---:|---:|---:|---:|"]
        for t, name, *values in row["events"]:
            cells = ["—" if v is None else f"{v:.1f}" for v in values]
            lines.append(f"| {t:.3f} | {name} | " + " | ".join(cells) + " |")
        lines += ["", "</details>"]
    return lines
