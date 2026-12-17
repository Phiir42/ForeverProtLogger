"""Retrospective priorities on logged encounters. Live recommendations use the cumulative search."""

from collections import Counter
from dataclasses import replace
from statistics import fmean

from pipeline import event_objectives
from pipeline import live_encounters as le
from model import pull_sim as ps
from pipeline import pull_replay as replay


class ReplayPriority(ps.Priority):
    """Keep the recorded utility casts, their global cooldowns and their mana."""

    def __init__(self, order, reserve, spells, fixed, floor=0., spacing=0.):
        base = replay.policy_for(order, reserve, spells)
        super().__init__(order, reserve=base.reserve)
        self.guard = dict(base.reserve)
        self.windows = ()
        self.armed = None
        self.blocked = ()
        self.fixed, self.floor, self.spacing = fixed, floor, spacing

    def wants(self, sim, name, *, check_mana=True):
        if not super().wants(sim, name, check_mana=False):
            return False
        now = sim.now
        if name == ps.STRIKE and self.armed is not None and not any(a <= now < b for a, b in self.armed):
            return False
        spell = sim.spells[name]
        lock = now + max(spell.global_cooldown(name, sim.gcd_scale), spell.cast_time * sim.gcd_scale)
        if any(now < end and (now >= begin or lock > begin) for begin, end in self.windows):
            return False
        keep = self.floor
        for when, other, *_ in self.fixed:
            if when < now - ps.EPS or other not in sim.spells:
                continue
            other_spell = sim.spells[other]
            if when < lock - ps.EPS and (other_spell.gcd or spell.cast_time):
                return False
            # At pull start the enemy can arrive before the fixed cast at the same timestamp.
            if when > now + ps.EPS or (when, other) not in sim.casts:
                keep += other_spell.cost
        # The live rank selector protects Holy Shield during its final five seconds even without a full reserve.
        if (spell.family or name) == ps.GROUND and ps.SHIELD in sim.spells and sim.ready.get(ps.SHIELD, 0) - now <= 5:
            keep = max(keep, sim.spells[ps.SHIELD].cost)
        self.reserve[name] = max(keep, self.guard.get(name, 0.))
        return not check_mana or sim.mana + ps.EPS >= self.price(name, spell)

    def __call__(self, sim):
        # Every earlier event calls the policy again. Wake on restored control if no event intervenes.
        for begin, end in self.blocked:
            if begin <= sim.now < end:
                if not sim.heap or end < sim.heap[0][0]:
                    sim.wake_at(end)
                return
        for begin, _ in self.armed or ():
            if begin > sim.now:
                if not sim.heap or begin < sim.heap[0][0]:
                    sim.wake_at(begin)
                break
        # The base loop can cast Judgement alongside another spell. A spacing trial needs one start per wake.
        if not self.spacing:
            return super().__call__(sim)
        last = next((t for t, n in reversed(sim.casts) if n in self.order), None)
        if last is not None and sim.now + ps.EPS < last + self.spacing:
            return
        need = float("inf")
        for name in self.order:
            if name not in sim.spells or not sim.usable(name, check_mana=False):
                continue
            if not self.wants(sim, name, check_mana=False):
                continue
            price = self.price(name, sim.spells[name])
            if sim.mana + ps.EPS < price:
                need = min(need, price)
                continue
            sim.cast(name)
            sim.wake_at(sim.now + self.spacing)
            return
        if need <= sim.max_mana:
            sim.wait_for_mana(need)
        return None


def utility_timing(row, rules):
    """Instant utility uses the saved base GCD. Timed heals pay on success and already appear in self_heals."""
    setup = row["setup"]
    book = dict(setup.spells)
    windows = []
    for when, name, *_ in replay.fixed_casts(row):
        rule = rules.get(name, {})
        if name not in book or book[name].cast_time:
            continue
        if rule.get("cast_time"):
            # The timeline has no measured start for these heals. Approximate it from the saved cast time.
            windows.append((when - rule["cast_time"], when))
        elif rule.get("gcd") and not book[name].gcd:
            book[name] = replace(book[name], gcd=rule["gcd"])
    return dict(row, setup=replace(setup, spells=book), utility_windows=windows)


def play(row, runs, seed, key=None, *, floor=0., spacing=0.):
    """Return mean outcomes and the first trial's timestamps, plus discrepancies across all trials."""
    sheet, enc, start = row["setup"], row["encounter"], row["start"]
    # On Alcaz pull 93 the last enemy left at 48.047 s but three heals followed before exit at 79.225 s.
    enc = replace(enc, replay_to_end=True)
    fixed = replay.fixed_casts(row) if key else row["casts"]
    policy = ReplayPriority(*key, sheet.spells, fixed, floor, spacing) if key else None
    if policy:
        policy.windows = row.get("utility_windows", ())
        policy.armed = row.get("armed")
        policy.blocked = row.get("blocked", ())
    results = ps.simulate(sheet, enc, start, policy, casts=fixed, runs=runs, seed=seed)
    issues = {issue for r in results for issue in r.issues}
    expected = Counter((t, n) for t, n, *_ in fixed)
    for t, name in expected:
        if any(a <= t < b for a, b in row.get("blocked", ())):
            issues.add((t, name, "incapacitated"))
        if name == ps.STRIKE and "armed" in row and not any(a <= t < b for a, b in row["armed"]):
            issues.add((t, name, "outside eligibility window"))
    for result in results:
        for t, name in expected - Counter(result.casts):
            issues.add((t, name, "missing recorded cast"))
    issues = sorted(issues)
    hp = sheet.char["HP"]
    costs = le.survival_costs(results, enc, hp)
    low = [max(0., r.health_min) / hp for r in results if r.health_min is not None]
    life = ps.run_stats(low) if len(low) == runs else None
    cost = ps.run_stats(costs) if costs else None
    return dict(threat=fmean(r.threat for r in results), taken=fmean(r.taken["melee"] + r.taken["other"]
                                                                   for r in results),
                damage=fmean(sum(r.damage_by_source.values()) for r in results),
                ending_mana=fmean(r.mana_end for r in results), issues=issues, casts=results[0].casts,
                lowest=life["mean"] if life else None, lowest_se=life["se"] if life else None,
                costs=costs, survival=cost["mean"] if cost else None, survival_se=cost["se"] if cost else None)


def aggregate(rows):
    """Each encounter contributes once. Combine standard errors across independent pull seeds."""
    total = dict(taken=sum(r["taken"] for r in rows), value=sum(r["threat"] for r in rows),
                 dps=sum(r["damage"] for r in rows))
    for key in ("survival", "lowest"):
        if all(r[key] is not None for r in rows):
            total[key] = fmean(r[key] for r in rows)
            total[key + "_se"] = sum(r[key + "_se"] ** 2 for r in rows) ** .5 / len(rows)
    if all(r.get("costs") for r in rows):
        total["paired_costs"] = [(1, r["costs"]) for r in rows]
    return total


def select(trials, indices):
    """Score the training subset alone, keeping an infeasible test case out of the fit."""
    if not indices:
        return None
    options = []
    for key, results in trials.items():
        sample = [results[i] for i in indices]
        if any(r["issues"] for r in sample):
            continue
        options.append(dict(aggregate(sample), key=key))
    return le.select(options)["key"] if options else None


def candidate_keys(spells, boss):
    """The protection kit with a single Crusader setup only in a boss encounter."""
    prefix = (ps.CRUSADER, ps.JUDGE, ps.FURY, ps.SWIFT) if boss else (ps.JUDGE, ps.SWIFT)
    core = (ps.SHIELD, ps.STRIKE, ps.GROUND) if boss else (ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND)
    order = tuple(n for n in prefix + core if n in spells)
    for names, _ in event_objectives.keys_for(order, False, spells):
        yield names, False
        if ps.SHIELD in names and any(n.startswith(ps.GROUND) for n in names):
            yield names, True


def trials_for(rows, keys, runs, *, spacing=0., floors=None):
    return {key: [play(row, runs, i*runs, key, spacing=spacing, floor=floors[i] if floors else 0.)
                  for i, row in enumerate(rows)] for key in keys}


def holdouts(trials, other=None):
    """Compare fitting at zero spacing and fitting at a specified spacing on identical holdout pulls."""
    out = []
    for i in range(len(next(iter(trials.values())))):
        training = [j for j in range(len(next(iter(trials.values())))) if j != i]
        first = select(trials, training)
        test = other or trials
        fitted = select(test, training) if other else first
        if first is None or fitted is None or test[first][i]["issues"] or test[fitted][i]["issues"]:
            out.append(None)
        else:
            out.append(dict(base=test[first][i], fitted=test[fitted][i]))
    return out


def comparison(rows, boss, runs):
    """Compare the group, per-pull, held-out, reserve and spacing choices on one set of event cases."""
    actual = [play(r, runs, i*runs) for i, r in enumerate(rows)]
    keys = list(candidate_keys(rows[0]["setup"].spells, boss))
    if not keys:
        return None
    trials = trials_for(rows, keys, runs)
    indices = list(range(len(rows)))
    best = select(trials, indices)
    if best is None:
        return None
    held = holdouts(trials)
    matched = trials_for(rows, keys, runs, floors=[r["ending_mana"] for r in actual])
    eligible = {k: rs for k, rs in matched.items() if all(r["ending_mana"] + ps.EPS >= a["ending_mana"]
                                                        for r, a in zip(rs, actual))}
    efficient = select(eligible, indices)
    pulls = []
    for i, row in enumerate(rows):
        key = select(trials, [i])
        saved = row["saved"]
        pulls.append(dict(index=saved["index"], log=saved["log"], duration=row["trace"]["length"],
                          start_mana=row["start"].mana, fixed=[c[:2] for c in replay.fixed_casts(row)],
                          actual=actual[i], policy=trials[best][i], search=trials[key][i],
                          matched=matched[efficient][i] if efficient else None,
                          holdout=held[i]["base"] if held[i] else None))
    spacing = []
    for delay in (.25, .5):
        slow = trials_for(rows, keys, runs, spacing=delay)
        tuned = select(slow, indices)
        spacing.append(dict(ms=int(delay * 1000), held=holdouts(trials, slow), fitted=tuned,
                            original=slow[best], results=slow[tuned] if tuned else None))
    return dict(priority=list(best[0]), reserve=best[1], policies_tested=len(keys), pulls=pulls,
                mana_matched=efficient, spacing_trials=spacing)


def cast_counts(rows, variant):
    return Counter(ps.GROUND if name.startswith(ps.GROUND + " (Rank ") else name
                   for row in rows for _, name in row[variant]["casts"])
