"""Build finite-health encounters from native enemy HP and damage, and audit recorded kill times."""
from collections import Counter
from dataclasses import replace
from itertools import accumulate
from statistics import mean, median

from model import ability_formulas as af
from model import pull_sim as ps
from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history


def exclusion(enemy):
    if not enemy.get("hp") or enemy["hp"] <= 0:
        return "missing or changing maximum HP"
    hits = enemy["health_events"]
    # The log writes -1 for ordinary hits, 0 for a kill with no excess. Never use a pull boundary as death.
    if not hits or hits[-1][3] < 0:
        return "no final killing blow"
    if any(hit[3] >= 0 for hit in hits[:-1]):
        return "multiple killing blows"
    if hits[-1][0] < enemy["first"] or any(hit[2] < 0 for hit in hits):
        return "invalid damage timeline"
    return None


def complete(row):
    return bool(row["enemies"]) and all(not exclusion(e) for e in row["enemies"])


def summary_for(weighted, level, band):
    """The same systematic duration sample as rotation search, restricted to whole observed packs."""
    rows = [(w, r) for w, r in weighted if history.band_of(r) == band]
    selected = [(w, dict(r, roster=r["enemies"])) for w, r in rows if complete(r)]
    observed = len(selected)
    # A missing opening hit, an unobserved heal or a partial HP start can move the predicted kill.
    # Only score rosters where replaying the logged amounts reproduces every killing timestamp.
    selected = [(w, r) for w, r in selected if reproducible(r)]
    sessions = {r["session"] for _, r in selected}
    if len(sessions) < 2:
        return None
    summary = history.summarize(selected, level).get(band)
    if not summary or None in summary["fight"].values():
        return None
    # summarize draws shapes from the nearest levels. Only the exposure audit replays all accepted rows.
    pool = history.near_levels(selected)
    return dict(summary, available=len(rows), observed=observed, complete_pulls=len(selected),
                complete_weight=summary["weight"], complete_sessions=len(sessions),
                pulls=len(pool), sessions=len({r["session"] for _, r in pool}), weight=sum(w for w, _ in pool))


def party_curve(enemy):
    hits = enemy["health_events"]
    party = [(t, amount) for t, mine, amount, _ in hits if not mine]
    # A killing blow could do its full damage against a healthier target. Only its effective
    # portion counts toward sustained DPS if the group must continue after the recording.
    end = hits[-1][0]
    duration = end - enemy["first"]
    effective = sum(max(0, a - max(0, over)) for _, mine, a, over in hits if not mine)
    return ps.PartyDamage(tuple(t for t, _ in party), tuple(accumulate(a for _, a in party)),
                          end, effective / duration if duration > 0 else 0)


def finite(mob, unit, index, melee_only=False):
    party = party_curve(unit)
    heals = tuple((t, amount, index.get(src)) for t, amount, src in unit.get("heals", ()) if t <= party.end)
    return replace(mob, hp=unit["hp"], leave=None, party=party, heals=heals, focus_at=unit["focus"],
                   dual_wield=mob.dual_wield or bool(unit.get("dual_wield")),
                   retarget=tuple(unit.get("switches", ())[1:]),
                   behind=tuple(unit.get("sides", ())), swing_bases=tuple(unit.get("swing_bases", ())),
                   swing_times=tuple(t for t in unit["swing_times"] if t <= party.end),
                   magic_hits=() if melee_only else tuple(map(tuple, unit.get("magic", ()))),
                   other_hits=() if melee_only else tuple(map(tuple, unit["other"])),
                   contacts=() if melee_only else tuple(unit.get("contacts", ())))


def limit_for(mobs):
    # Safety bound only. Four recorded durations is a judgement. Never rank a truncated trial.
    return max(ps.Encounter.max_seconds, 4 * max(m.party.end for m in mobs))


def encounter(template, shape, fight, rival=0, *, melee_only=False):
    """Project the selected character onto the historical roster, holding other attackers' hits fixed."""
    units = sorted(shape["roster"], key=lambda e: (e["focus"] if e["focus"] is not None else float("inf"), e["first"]))
    mobs = []
    index = {unit["unit"]: i for i, unit in enumerate(units)}
    for unit in units:
        level = unit["level"] if (unit["level"] or 0) > 0 else fight["MOB_LVL"]
        armor = unit["armor"] if unit["armor"] is not None else af.mob_armor(level)
        # Swings past the recorded ones (a slower kill than the log's) come from the enemy's kind when
        # enemy_profiles has one: its seconds between swings and the share of them aimed at you.
        kind = unit.get("kind") or {}
        mob = ps.Mob(level=level, armor=armor, name=unit["name"], arrive=unit["first"], creature_id=unit.get("id"),
                     swing_school=kind.get("swing_school", 1),
                     swing=unit["raw"] or kind.get("hit") or fight["MOB_RAW_HIT"],
                     speed=kind.get("speed") or fight["MOB_SPEED"], swing_uptime=kind.get("uptime") or 1.0,
                     boss=unit["name"] in shape.get("bosses", ()))
        mobs.append(finite(mob, unit, index, melee_only))
    return replace(template, mobs=tuple(mobs), max_seconds=limit_for(mobs), rival_tps=rival,
                   grave_base_level=shape.get("grave_base"), behind_share=shape.get("behind", template.behind_share))


def comparison_seconds(result, enc):
    """Never credit a death as a fast kill. Count the recorded encounter duration at minimum.

    For finite encounters party.end is the recorded kill time. A described encounter instead
    uses the last scheduled departure or its time limit. This is a scoring convention only.
    """
    if result.died_at is None:
        require_kill(result, enc)
        return result.seconds
    return death_duration(result, enc)


def death_duration(result, enc):
    """Use the original horizon when death cut a trial short."""
    if result.died_at is None:
        return result.seconds
    duration = max(m.party.end if m.party else m.leave or enc.max_seconds for m in enc.mobs)
    return max(result.seconds, duration)


def require_kill(result, enc):
    if result.died_at is not None:
        raise ValueError(f"Player died at {result.died_at:g}s. No completed kill.")
    if len(result.deaths) != len(enc.mobs):
        raise ValueError(f"Unfinished encounter at {result.seconds:g}s. Cannot rank partial damage.")


def crossing(enemy, multiplier):
    """First time combined damage reaches starting HP. No post-kill extrapolation for validation."""
    remaining = enemy["hp"]
    heals = iter(enemy.get("heals", ()))
    heal = next(heals, None)
    for t, mine, amount, _ in enemy["health_events"]:
        while heal and heal[0] < t:
            remaining = min(enemy["hp"], remaining + heal[1])
            heal = next(heals, None)
        remaining -= amount * (multiplier if mine else 1)
        if remaining <= 0:
            return t
    return None


def replay_death(enemy):
    """Use the simulator's cumulative party damage and substitute recorded player hits for generated hits."""
    party = party_curve(enemy)
    needed = enemy["hp"]
    death = party.lethal_time(needed)
    changes = [(t, -a) for t, mine, a, _ in enemy["health_events"] if mine]
    changes.extend((t, amount) for t, amount, _ in enemy.get("heals", ()))
    for t, change in sorted(changes):
        if t >= death:
            break
        needed = min(needed + change, enemy["hp"] + party.delivered(t))
        death = max(t, party.lethal_time(needed)) if needed > 0 else t
    return death if death <= party.end else None


def reproducible(row):
    return all(replay_death(e) == e["health_events"][-1][0] for e in row["enemies"])


def _before_corrections(e, hits, batches, points):
    displayed = list(hits)
    for i, gap in e["corrections"]:
        t, mine, amount, over = displayed[i]
        displayed[i] = (t, mine, amount - gap, over)
        batches += 1
        points += gap
    before = crossing(dict(e, health_events=displayed), 1)
    return before, batches, points


def audit(rows):
    """Check the recorded enemy health against your damage on every pull: whether replaying the damage kills each
    enemy when the log says it died, the health corrections that changed that, and how many swings a 10% faster kill
    would have saved. Raises ValueError when the scheduled death and the direct damage sum disagree."""
    skipped: Counter[str] = Counter()
    errors, saved, relative = [], [], []
    later = swings = kills = 0
    sides = Counter(s for r in rows for e in r["enemies"] for s in e.get("sides", ()))
    arcs = {side: sum((Counter(row.get("arcs", {}).get(side, {})) for row in rows), Counter())
            for side in ("front", "behind")}
    recovered = lost = batches = points = 0
    for row in rows:
        for e in row["enemies"]:
            reason = exclusion(e)
            if reason:
                skipped[reason] += 1
                continue
            hits = e["health_events"]
            kills += 1
            when = hits[-1][0]
            later += when > row["seconds"]
            effective = sum(x[2] - max(0, x[3]) for x in hits)
            healed = sum(a for t, a, _ in e.get("heals", ()) if t < when)
            relative.append(abs((effective - healed) / e["hp"] - 1))
            predicted = crossing(e, 1)
            if e.get("corrections"):
                before, batches, points = _before_corrections(e, hits, batches, points)
                recovered += before != when and predicted == when
                lost += before == when and predicted != when
            if predicted != replay_death(e):
                raise ValueError("Scheduled death disagrees with direct damage sum")
            if predicted is None:
                continue
            errors.append(when - predicted)
            # Diagnostic perturbation only. It does not change the recorded attack order.
            earlier = crossing(e, 1.1)
            saved.append(predicted - earlier)
            swings += sum(earlier < t < predicted for t in e["swing_times"])
    supplemental = sum((Counter(row.get("supplemental", {})) for row in rows), Counter())
    return dict(supplemental=supplemental, outcomes=arcs, front=sides[False], behind=sides[True], unknown=sides[None],
                corrected_batches=batches, hp_difference=points, recovered=recovered, lost=lost,
                pulls=len(rows), complete=sum(map(complete, rows)),
                reproduced=sum(complete(r) and reproducible(r) for r in rows), kills=kills, skipped=skipped,
                after_end=later, exact_hp=sum(x == 0 for x in relative),
                within_five_percent=sum(x <= .05 for x in relative), reached=len(errors),
                exact_time=errors.count(0), mean_error=mean(errors) if errors else None,
                median_error=median(errors) if errors else None, faster=sum(x > 0 for x in saved),
                seconds_saved=sum(saved), swings_saved=swings)


def with_recorded_hits(mob, hits):
    """Conditional replay only. Hold omitted player hits fixed without extrapolating their rate or threat."""
    amounts = [(h["t"], h["amount"]) for h in hits if h.get("target") == mob.guid and not h.get("miss_type")
               and h.get("name") in ("Touch of the Grave", "Hammer of Wrath") and h["t"] <= mob.party.end]
    if not amounts:
        return mob
    last = 0
    for t, total in zip(mob.party.times, mob.party.totals):
        amounts.append((t, total - last))
        last = total
    amounts.sort()
    party = replace(mob.party, times=tuple(t for t, _ in amounts), totals=tuple(accumulate(v for _, v in amounts)))
    return replace(mob, party=party)


def without_generated(setup):
    """The same sheet with no Touch of the Grave and with Hammer of Wrath as a cost alone, for comparisons
    that leave both out or supply their recorded hits."""
    spells = dict(setup.spells)
    if ps.HAMMER in spells:
        spells[ps.HAMMER] = ps.Spell(cost=spells[ps.HAMMER].cost, gcd=0.0)
    return replace(setup, grave_chance=0.0, spells=spells)


def completed_trials(row, enc, trace, stages, runs):
    """Use the same surviving seeds for each kill-time diagnostic. A death has no observed kill time."""
    cases = []
    for step in range(len(stages)):
        changes = dict(retarget=(), swing_bases=(), defender_armor=(), behind=())
        for key in ("behind", "defender_armor", "swing_bases", "retarget")[:step]:
            changes.pop(key)
        cases.append((row["setup"], replace(enc, mobs=tuple(replace(m, **changes) for m in enc.mobs))))
    plain = without_generated(row["setup"])
    fixed = replace(enc, mobs=tuple(with_recorded_hits(m, trace["damage"]) for m in enc.mobs))
    cases.extend(((plain, enc), (plain, fixed)))
    batches = [ps.simulate(sheet, case, row["start"], casts=row["casts"], runs=runs) for sheet, case in cases]
    kept = [group for group in zip(*batches, strict=True) if all(r.died_at is None for r in group)]
    for group in kept:
        for result in group:
            require_kill(result, enc)
    return list(zip(*kept)), runs - len(kept)


def validate_casts(data, db, cfg, runs, sessions=None, paths=None):
    """Generate the player's damage from recorded casts. Include HP shortfalls to measure their error.
    Dual wielding enemies are named from the history's other sessions. paths names the native logs (default: found
    from the constants)."""
    from pipeline import enemy_observations
    ch = replay.theory.Character(data, db, cfg, which="recorded")
    skip = {enemy_observations.session_key(p["log"]) for p in data.get("per_pull", ())}
    _, prepared = replay.prepared_pulls(ch, data, db, cfg, paths, damage_tail=cfg["pulls"]["gap_s"],
                                        dual_wield=enemy_observations.dual_wielders(sessions, skip))
    check = _CastValidation(ch, runs)
    for row in prepared:
        if "skipped" not in row:
            check.pull(row)
    if not check.errors:
        raise ValueError("No complete kill records in the matched export")
    return check.summary(len(prepared))


class _KillVariant:
    """Damage taken and kill time errors of one comparison case over the pulls."""

    def __init__(self):
        self.taken, self.errors, self.last = [], [], []

    def add(self, samples, mobs):
        self.taken.append(mean(r.taken["melee"] + r.taken["other"] for r in samples))
        self.last.append(mean(r.seconds for r in samples) - max(m.party.end for m in mobs))
        deaths = [dict((i, t) for t, i, _ in r.deaths) for r in samples]
        self.errors.extend(mean(d[i] for d in deaths) - m.party.end for i, m in enumerate(mobs))


class _CastValidation:
    """validate_casts' sums over the pulls: kill time and damage errors per stage, generated Touch of the Grave
    and Hammer of Wrath damage, threat, and the cases without and with the recorded Grave and Hammer hits."""

    def __init__(self, ch, runs):
        self.ch, self.runs = ch, runs
        self.errors, self.duration, self.taken, self.threat = [], [], [], []
        self.exact = self.excluded = self.skipped = 0
        self.conditional, self.omitted = _KillVariant(), _KillVariant()
        self.generated = {name: [0.0, 0.0, 0, 0.0] for name in (ps.GRAVE, ps.HAMMER)}
        self.stages: dict[str, list[float]] = {k: [] for k in ("average", "side", "armor", "base", "switches")}

    def pull(self, row):
        from pipeline.history_store import health_record
        trace, template = row["trace"], row["encounter"]
        units = [health_record(trace, m.guid, trace["targets"][m.guid]) for m in template.mobs]
        if not units or any(map(exclusion, units)):
            return
        # Preserve recorded target indices, movement, hit sizes, auras and cast times. Use the
        # export's enemy swing interval only if an attacker survives beyond its recorded kill.
        index = {unit["unit"]: i for i, unit in enumerate(units)}
        mobs = tuple(finite(replace(m, speed=self.ch.fight["MOB_SPEED"]), u, index)
                     for m, u in zip(template.mobs, units))
        enc = replace(template, mobs=mobs, other_hits=(), max_seconds=limit_for(mobs))
        actual = sum(h["amount"] for h in trace["incoming_damage"] if not h.get("miss_type"))
        batches, failed = completed_trials(row, enc, trace, self.stages, self.runs)
        self.excluded += failed
        if not batches:
            self.skipped += 1
            return
        self.exact += reproducible(dict(enemies=units))
        for results, measures in zip(batches[:-2], self.stages.values(), strict=True):
            measures.append(mean(r.taken["melee"] + r.taken["other"] for r in results) - actual)
        obs = replay.observed(trace, row["setup"])
        self.threat.append((replay.observed_threat(obs, row["setup"], include_other=True),
                            mean(r.threat for r in results)))
        times: list[list[float]] = [[] for _ in mobs]
        for result in results:
            for t, i, _ in result.deaths:
                times[i].append(t)
        self.errors.extend(mean(sample) - m.party.end for sample, m in zip(times, mobs))
        self.duration.append(mean(r.seconds for r in results) - max(m.party.end for m in mobs))
        self.taken.append((actual, mean(r.taken["melee"] + r.taken["other"] for r in results)))
        self.add_generated(trace, results)
        self.omitted.add(batches[-2], mobs)
        self.conditional.add(batches[-1], mobs)

    def add_generated(self, trace, results):
        for name, key, count in ((ps.GRAVE, "grave", "grave"), (ps.HAMMER, "hammer", "hammers")):
            hits = [h for h in trace["damage"] if h.get("name") == name and not h.get("miss_type")]
            totals = self.generated[name]
            totals[0] += sum(h["amount"] for h in hits)
            totals[1] += mean(r.damage_by_source[key] for r in results)
            totals[2] += len(hits)
            totals[3] += mean(r.counts[count] for r in results)

    def summary(self, matched):
        errors, threat, taken = self.errors, self.threat, self.taken
        omitted, conditional = self.omitted, self.conditional
        return dict(matched=matched, complete=len(self.duration), reproduced=self.exact, enemies=len(errors),
                    runs=self.runs, seed_groups_with_deaths=self.excluded, pulls_without_survivors=self.skipped,
                    generated={name: dict(damage_observed=v[0], damage_simulated=v[1], hits_observed=v[2],
                                          hits_simulated=v[3]) for name, v in self.generated.items()},
                    without_grave_and_hammer=dict(taken=sum(omitted.taken), kill_bias_s=mean(omitted.errors),
                                                  kill_mae_s=mean(map(abs, omitted.errors)),
                                                  last_kill_mae_s=mean(map(abs, omitted.last))),
                    with_recorded_grave_and_hammer=dict(taken=sum(conditional.taken),
                                                        kill_mae_s=mean(map(abs, conditional.errors)),
                                                        last_kill_mae_s=mean(map(abs, conditional.last))),
                    damage_stages={k: dict(error=sum(v), mae=mean(map(abs, v))) for k, v in self.stages.items()},
                    threat_error=(sum(abs(x-y) for x, y in threat) / sum(x for x, y in threat)
                                  if any(x for x, y in threat) else None),
                    kill_bias_s=mean(errors), kill_mae_s=mean(map(abs, errors)),
                    last_kill_mae_s=mean(map(abs, self.duration)),
                    taken_observed=sum(x for x, y in taken), taken_predicted=sum(y for x, y in taken),
                    taken_mae=mean(abs(x - y) for x, y in taken))


def calibrated(setup, summary):
    light = summary.get("light") or {}
    return replace(setup, lf_share=light["share"]) if light.get("share") is not None else setup


def dynamic_case(setup, fight, shape, rival=0, *, melee_only=False):
    """Use identical initial resources and movement assumptions for joint and marginal comparisons."""
    _, template, start = replay.described_pull(setup, fight, shape["mobs"], shape["seconds"],
                                                shape["start"], first_death=1)
    enc = encounter(template, shape, fight, rival, melee_only=melee_only)
    # Unattributed DPS is an export average. It cannot identify the target or killing blow.
    return replace(setup, values=dict(setup.values, CONST_DPS=0)), enc, start
