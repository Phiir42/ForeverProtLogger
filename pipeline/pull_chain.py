"""Optimize threat per elapsed second over contiguous, independently validated pull schedules."""
from dataclasses import dataclass

from model.cast_replay import GROUND, replay
from pipeline.fpl_sv import epoch_of


@dataclass
class Path:
    mana: float
    threat: float = 0
    wait: float = 0
    steps: tuple = ()
    spirit_delay: float = 0


def _observed_durations(p, label):
    # Edited schedules and search results use the tooltip cast time, even if
    # the search chose the same start time as a recorded cast.
    return getattr(p, "observed_durations", None) if label == "Recorded" else None


def schedules(row):
    """(label, casts) cast lists to try for one pull: the recorded casts, the Threat and Reserve orders, and for each
    of them the last Consecration dropped, all Consecration dropped, or the last one at a lower rank."""
    p = row["pull"]
    seen = set()
    for label, candidate in (("Recorded", p.actual), ("Threat", row["alt"]), ("Reserve", row["reserve"])):
        key = tuple(candidate.casts)
        timing = key, bool(_observed_durations(p, label))
        if timing not in seen:
            seen.add(timing)
            yield label, key
        ground = [i for i, (t, name) in enumerate(key) if name in p.rules.actions
                  and (p.rules.actions[name].family or name) == GROUND]
        if not ground:
            continue
        last = ground[-1]
        t, name = key[last]
        variants = [("skip final Consecration", key[:last]+key[last+1:]),
                    ("no Consecration", tuple(c for i,c in enumerate(key) if i not in ground))]
        for rank, action in p.rules.actions.items():
            if action.family == GROUND and action.cost < p.rules.actions[name].cost:
                variants.append((f"{rank} at {t:.1f}s", key[:last]+((t, rank),)+key[last+1:]))
        for change, casts in variants:
            if (casts, False) not in seen:
                seen.add((casts, False))
                yield f"{label}, {change}", casts


def _drink_time(ledger, payments, delay, rate, spirit):
    """Minimum extra seconds before accounting for any recovery lost at the mana cap."""
    first_payment = next((t for t, _, _, cost in payments if cost), float("inf"))
    wait = unpaid = 0
    for i, (t, _, mana, cost) in enumerate(ledger):
        # A spell requires its cost at cast start. Replay clamps the balance at
        # payment, so later casts also need any amount left unpaid at completion.
        needed = unpaid + cost - mana
        if needed > 0:
            # Waiting also advances spirit recovery inside the pull until the
            # first payment resets the timer.
            without_spirit = min(needed / rate, max(0, delay - min(t, first_payment)))
            wait = max(wait, without_spirit + (needed - without_spirit * rate) / (rate + spirit))
        if i < len(payments):
            unpaid += max(0, cost - payments[i][2])
    return wait


def transition(path, p, gap, label, casts, first, drink):
    """The path after playing casts on pull p, starting from path after gap seconds out of combat with regeneration,
    and drinking at drink of maximum mana per second when the casts would run short. None when the casts cannot be
    played even after drinking."""
    fight = dict(p.fight)
    durations = _observed_durations(p, label)
    if durations:
        fight["observed_durations"] = durations
    cap = max(((t, value) for t, value in fight.get("mana_caps", ()) if t <= 0),
              default=(0, p.rules.max_mana))[1]
    passive, spirit = p.rules.base_mana_per_second, p.rules.spirit_mana_per_second
    available = min(cap, path.mana + gap * passive + max(0, gap - path.spirit_delay) * spirit)
    delay = max(0, path.spirit_delay - gap)
    rate = drink * cap + passive

    def attempt(wait, ledger=None, payments=None):
        start = min(cap, available + wait * rate + max(0, wait - delay) * spirit)
        if not first:
            fight["initial_spirit_delay"] = max(0, delay - wait)
        return start, replay(p.rules, p.duration, start, casts, ledger=ledger, payments=payments, **fight)

    wait = 0
    can_drink = not first and drink > 0
    ledger, payments = ([], []) if can_drink else (None, None)
    start, result = attempt(wait, ledger, payments)
    if result.issues:
        if not can_drink or any(not reason.endswith(" mana short") for _, _, reason in result.issues):
            return
        wait = _drink_time(ledger, payments, delay, rate, spirit)
        start, result = attempt(wait)
        if result.issues:
            # A cap can discard early recovery. Once full with no remaining
            # delay, further drinking cannot improve the same schedule.
            low, wait = wait, max(delay, (cap - available) / rate)
            start, result = attempt(wait)
            if result.issues:
                return
            while wait - low > 1e-7:
                middle = (low + wait) / 2
                balance, candidate = attempt(middle)
                if candidate.issues:
                    low = middle
                else:
                    wait, start, result = middle, balance, candidate
    if result.prevented + 1e-6 < p.actual.prevented:
        return
    step = (label, gap, start, result.mana_remaining, wait, result.threat)
    return Path(result.mana_remaining, path.threat + result.threat, path.wait + wait, path.steps + (step,),
                result.spirit_delay)


def optimize(segment, drink=.05):
    """The path through a run of consecutive pulls with the most threat per second of combat and drinking, keeping up
    to 64 non-dominated paths after each pull."""
    paths = [Path(segment[0][1]["pull"].mana)]
    elapsed = 0
    for index, (_, row, gap) in enumerate(segment):
        p = row["pull"]
        elapsed += gap+p.duration
        frontier = []
        for label, casts in schedules(row):
            for path in paths:
                new = transition(path, p, gap, label, casts, index == 0, drink)
                if new:
                    frontier.append(new)
        paths = []
        best_threat = {}
        for x in sorted(frontier, key=lambda v: (v.wait, -v.threat, -v.mana, v.spirit_delay)):
            if drink:
                # A lower balance can force an earlier drink, allowing spirit
                # recovery during a cast. Compare equal states in wait order.
                state = (x.mana, x.spirit_delay)
                if state in best_threat and best_threat[state] >= x.threat:
                    continue
                best_threat[state] = x.threat
            elif any(y.mana >= x.mana and y.threat >= x.threat and y.spirit_delay <= x.spirit_delay
                     for y in paths):
                continue
            paths.append(x)
        paths = sorted(paths, key=lambda x: x.threat/(elapsed+x.wait), reverse=True)[:64]
    return max(paths, key=lambda x: (x.threat/(elapsed+x.wait), x.mana), default=None)


def recovery_gap(before, after, *, died=False, last_spend=None, delay=0):
    """Seconds available for recovery, or None when the next pull needs its own opening state."""
    if (not before or died or before["log"] != after["log"] or before.get("zone") != after.get("zone")
            or after["index"] != before["index"] + 1):
        return None
    # Native timestamps and pull lengths have millisecond precision.
    gap = round(epoch_of(after["start"]) - epoch_of(before["start"]) - before["length"], 3)
    # Last spend is relative to the next pull's start. Neither replay pays for
    # casts in the gap, including those whose five-second delay has expired.
    if last_spend is None and delay > 0:
        last_spend = delay - 5
    if gap < 0 or (last_spend is not None and round(gap + last_spend, 3) > 0):
        return None
    return gap


def _gap(previous, row):
    return recovery_gap(previous["saved"], row["saved"], died=previous.get("died"),
                        last_spend=row.get("last_spend"), delay=row["pull"].fight.get("initial_spirit_delay", 0))


def segments(rows):
    current = []
    for i, row in enumerate(rows, 1):
        p = row.get("pull")
        usable = p and row.get("reserve") and row.get("alt") and not p.actual.issues
        gap = _gap(current[-1][1], row) if current and usable else None
        if gap is None:
            if len(current) > 1:
                yield current
            current = []
        if usable:
            current.append((i, row, gap or 0))
    if len(current) > 1:
        yield current


def describe(rows):
    lines = ["", "## Consecutive pulls", "",
             "Compare threat per elapsed second across recorded, threat and reserve schedules. The search also "
             "tries skipping or downranking the last Consecration and omitting all Consecrations. It "
             "keeps up to 64 paths. "
             "Recorded schedules use measured cast durations where available. Alternatives use tooltip durations. "
             "Only mana and its regeneration timer carry forward from the first pull's recorded or projected state. "
             "Fight lengths and other opening conditions stay fixed. Recorded gaps assume no drinking. "
             "Gaps and extra drinking use the next pull's passive and spirit rates. Spirit recovery resumes "
             "five seconds after payment. Extra drinking adds an assumed 5% of maximum mana per second. "
             "Deaths, replay warnings, missing or overlapping pulls and log or zone changes end a chain. "
             "The chain also restarts when the log or opening timer shows a payment during the gap."]
    for segment in segments(rows):
        best = optimize(segment)
        free = optimize(segment, 0)
        lines += ["", f"### Pulls {segment[0][0]} to {segment[-1][0]}", ""]
        if not best:
            lines.append("No feasible sequence among the tested schedules.")
            continue
        elapsed = sum(gap+row["pull"].duration for _, row, gap in segment)
        baseline = f"{free.threat/elapsed:.1f} TPS" if free else "no feasible sequence"
        lines += [f"Best modeled rate {best.threat/(elapsed+best.wait):.1f} TPS with {best.wait:.1f}s "
                  f"extra drinking. Without extra drinking, {baseline}.", "",
                  "| Pull | Schedule | Gap (s) | Extra drink (s) | Start mana | End mana | Threat |",
                  "|---:|---|---:|---:|---:|---:|---:|"]
        for (number, _, _), (label, gap, start, end, wait, threat) in zip(segment, best.steps):
            lines.append(f"| {number} | {label} | {gap:.1f} | {wait:.1f} | {start:.0f} | {end:.0f} | {threat:.0f} |")
    if len(lines) == 4:
        lines += ["", "No consecutive eligible pulls."]
    return lines
