"""Per-pull event trials for the performance report, with independent checks on each proposed schedule."""
from collections import Counter
from dataclasses import dataclass

from pipeline import event_replays
from pipeline import pull_replay
from pipeline import recorded_casts
from pipeline import rotation_cumulative
from pipeline import rotation_character


# Match the standard rotation comparison's paired trial count, a refresh time judgement.
RUNS = 8


@dataclass(frozen=True)
class Outcome:
    """Trial means and the example casts from the first trial."""
    casts: tuple
    threat: float
    damage_taken: float
    mana_remaining: float
    issues: tuple


def outcome(result):
    return Outcome(tuple(result["casts"]), result["threat"], result["taken"],
                   result["ending_mana"], tuple(result["issues"]))


def cases(data, db, consts, paths, reference):
    """Use the same sheet, recorded conditions and utility costs as the rotation comparison."""
    ch = rotation_character.Character(data, db, consts, "buff_independent")
    original = rotation_character.Character(reference, db, consts, "buff_independent") if reference else None
    _, rows = pull_replay.prepared_pulls(ch, data, db, consts, paths, formulas=False,
                                             regen_by_pull=True, reference=original)
    spells = recorded_casts.observations.replay_spells(ch.snap)
    return {(r["saved"]["log"], r["saved"]["index"]): event_replays.utility_timing(r, spells)
            for r in rows if not r.get("skipped")}


def legal(pull, result, *, keep):
    """The payment audit must also accept the example schedule before it can enter a pull chain."""
    casts = result["casts"]
    if result["issues"] or Counter(pull.fixed) - Counter(casts):
        return False
    if any(name not in pull.rules.actions for _, name in casts):
        return False
    check = recorded_casts.replay(pull.rules, pull.duration, pull.mana, casts, **pull.fight)
    if check.issues or check.prevented + 1e-6 < pull.actual.prevented:
        return False
    return not keep or check.mana_remaining + 1e-6 >= pull.actual.mana_remaining


def alternatives(pull, row, label, seed):
    """Choose among recorded casts and legal event orders. A warning bars recurring advice."""
    if any(reason != "global cooldown" for _, _, reason in pull.actual.issues):
        return None, None, "Recorded replay failed. " + ", ".join(
            f"{t:.1f}s {name} ({reason})" for t, name, reason in pull.actual.issues), None
    actual = event_replays.play(row, RUNS, seed)
    base = outcome(actual)
    if base.issues:
        return base, None, "Event replay failed. " + ", ".join(
            f"{t:.1f}s {name} ({reason})" for t, name, reason in base.issues), None
    keys = list(event_replays.candidate_keys(row["setup"].spells, label not in rotation_cumulative.PACKS))
    ordinary: dict[str | tuple, list] = {} if pull.actual.issues else {"recorded": [actual]}
    reserve = dict(ordinary)
    for key in keys:
        trial = event_replays.play(row, RUNS, seed, key)
        if legal(pull, trial, keep=False):
            ordinary[key] = [trial]
            if trial["ending_mana"] >= base.mana_remaining and legal(pull, trial, keep=True):
                reserve[key] = [trial]
        if key not in reserve and not pull.actual.issues:
            saved = event_replays.play(row, RUNS, seed, key, floor=base.mana_remaining)
            if saved["ending_mana"] >= base.mana_remaining and legal(pull, saved, keep=True):
                reserve[key] = [saved]
                ordinary[("reserve", key)] = [saved]
    if not ordinary:
        return base, None, "No legal event order met the prevention requirement.", None
    alt = outcome(ordinary[event_replays.select(ordinary, [0])][0])
    if pull.actual.issues:
        return base, alt, None, None
    keep = outcome(reserve[event_replays.select(reserve, [0])][0])
    return base, alt, None, keep
