"""Build finite-health encounters from native enemy HP and damage, and audit recorded kill times."""
from collections import Counter
from dataclasses import replace
from itertools import accumulate
from pathlib import Path
from statistics import mean, median

import _paths  # noqa: F401
import ability_formulas as af
import pull_sim as ps
import rotation_cumulative as history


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
    return dict(summary, available=len(rows), observed=observed, sessions=len(sessions))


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
                   swing_times=tuple(t for t in unit["swing_times"] if t <= party.end),
                   other_hits=() if melee_only else tuple(map(tuple, unit["other"])))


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
        mob = ps.Mob(level=level, armor=armor, name=unit["name"], arrive=unit["first"],
                     swing=unit["raw"] or fight["MOB_RAW_HIT"], speed=fight["MOB_SPEED"])
        mobs.append(finite(mob, unit, index, melee_only))
    return replace(template, mobs=tuple(mobs), max_seconds=limit_for(mobs), rival_tps=rival)


def require_kill(result, enc):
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


def audit(rows):
    skipped = Counter()
    errors, saved, relative = [], [], []
    later = swings = kills = 0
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
            if predicted != replay_death(e):
                raise ValueError("Scheduled death disagrees with direct damage sum")
            if predicted is None:
                continue
            errors.append(when - predicted)
            # Diagnostic perturbation only. It does not change the recorded attack order.
            earlier = crossing(e, 1.1)
            saved.append(predicted - earlier)
            swings += sum(earlier < t < predicted for t in e["swing_times"])
    return dict(pulls=len(rows), complete=sum(map(complete, rows)),
                reproduced=sum(complete(r) and reproducible(r) for r in rows), kills=kills, skipped=skipped,
                after_end=later, exact_hp=sum(x == 0 for x in relative),
                within_five_percent=sum(x <= .05 for x in relative), reached=len(errors),
                exact_time=errors.count(0), mean_error=mean(errors) if errors else None,
                median_error=median(errors) if errors else None, faster=sum(x > 0 for x in saved),
                seconds_saved=sum(saved), swings_saved=swings)


def validate_casts(data, db, cfg, runs):
    """Generate the player's damage from recorded casts. Include HP shortfalls to measure their error."""
    from dungeon_history import health_record
    import pull_sim_report as replay
    ch = replay.theory.Character(data, db, cfg, which="recorded")
    _, prepared = replay.prepared_pulls(ch, data, db, cfg, None, damage_tail=cfg["pulls"]["gap_s"])
    errors, duration, taken = [], [], []
    exact = 0
    for row in prepared:
        if "skipped" in row:
            continue
        trace, template = row["trace"], row["encounter"]
        units = [health_record(trace, m.guid, trace["targets"][m.guid]) for m in template.mobs]
        if not units or any(map(exclusion, units)):
            continue
        exact += reproducible(dict(enemies=units))
        # Preserve recorded target indices, movement, hit sizes, auras and cast times. Use the
        # export's enemy swing interval only if an attacker survives beyond its recorded kill.
        index = {unit["unit"]: i for i, unit in enumerate(units)}
        mobs = tuple(finite(replace(m, speed=ch.fight["MOB_SPEED"]), u, index) for m, u in zip(template.mobs, units))
        enc = replace(template, mobs=mobs, other_hits=(), max_seconds=limit_for(mobs))
        results = ps.simulate(row["setup"], enc, row["start"], casts=row["casts"], runs=runs)
        times = [[] for _ in mobs]
        for result in results:
            require_kill(result, enc)
            for t, i, _ in result.deaths:
                times[i].append(t)
        errors.extend(mean(sample) - m.party.end for sample, m in zip(times, mobs))
        duration.append(mean(r.seconds for r in results) - max(m.party.end for m in mobs))
        actual = sum(h["amount"] for h in trace["incoming_damage"] if not h.get("miss_type"))
        taken.append((actual, mean(r.taken["melee"] + r.taken["other"] for r in results)))
    if not errors:
        raise ValueError("No complete kill records in the matched export")
    return dict(matched=len(prepared), complete=len(duration), reproduced=exact, enemies=len(errors), runs=runs,
                kill_bias_s=mean(errors), kill_mae_s=mean(map(abs, errors)), last_kill_mae_s=mean(map(abs, duration)),
                taken_observed=sum(x for x, y in taken), taken_predicted=sum(y for x, y in taken),
                taken_mae=mean(abs(x - y) for x, y in taken))


if __name__ == "__main__":
    import argparse
    import json
    import fpl_export as fe
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=Path(fe.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--inputs", type=Path, help="Also validate simulated deaths on a recorded export")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=200)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("Positive run count required")
    cfg = fe.load_constants()
    sessions = history.history_sessions(args.history, cfg["character"]["guid"])
    rows = [r for session in (sessions or {}).values() for r in session["rows"]]
    if not rows or any("heals" not in e for r in rows for e in r["enemies"]):
        raise SystemExit("Refresh dungeon_history.py before the health audit")
    report = dict(sessions=len(sessions), **audit(rows))
    if args.inputs:
        import pull_sim_report
        data = pull_sim_report.gear.model_modes.load_inputs(args.inputs)
        db = fe.load_sv(args.sv or data.get("saved_variables") or cfg["paths"]["saved_variables"])
        report["recorded_casts"] = validate_casts(data, db, cfg, args.runs)
    print(json.dumps(report, indent=2))
