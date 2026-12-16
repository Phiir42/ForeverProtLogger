"""Compare saved mana affordability flags with player readings in native Forever logs."""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median

import _paths  # noqa: F401
import combatlog_lines
from fpl_sv import as_list, load_sv, observed_spell_ids, restore_slimmed, snapshot_at, snapshots


def native(paths, player):
    """From the combat logs: the player's (time, mana, maximum) readings, the times of anything that changes mana,
    and {spell ID: cast times}."""
    readings, changes, casts = [], [], defaultdict(list)
    for path in paths:
        stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
        for event in combatlog_lines.iter_events(path, stats):
            t = event.ts.timestamp()
            if event.src == player and event.ev == "SPELL_CAST_SUCCESS":
                casts[event.spell_id].append(t)
                changes.append(t)
            if event.dst == player and event.ev.endswith(("_ENERGIZE", "_DRAIN", "_LEECH")):
                changes.append(t)
            a = event.adv
            if a and a[combatlog_lines.A_GUID] == player and a[combatlog_lines.A_PTYPE] == "0":
                mana, cap = combatlog_lines.int_or_none(a[combatlog_lines.A_POW]), combatlog_lines.int_or_none(a[combatlog_lines.A_POWMAX])
                if mana is not None and cap and 0 <= mana <= cap:
                    readings.append((t, mana, cap))
    return sorted(readings), sorted(changes), {k: sorted(v) for k, v in casts.items()}


def alignment(pull, casts):
    """Seconds to add to the addon's pull clock to match the combat log, from casts that match one log cast of the
    same spell (within 0.4 s, or 1.4 s for a coarse clock). None when there are no matches, when they disagree by
    more than 0.1 s, or when one match alone is coarse or off by more than 0.1 s."""
    # Match unique successes of the same spell close to the addon's epoch.
    # Count paired casts at the same instant as one clock observation.
    coarse = pull.get("clock") != "anchored"
    offsets = {}
    for at, spell in as_list(pull["mana_probe"].get("casts")):
        t = pull["start"] + at
        times = casts.get(spell, [])
        hits = times[bisect_left(times, t - .4):bisect_right(times, t + (1.4 if coarse else .4))]
        if len(hits) == 1:
            offsets[hits[0]] = hits[0] - t
    if not offsets:
        return None
    offset = median(offsets.values())
    if any(abs(x - offset) > .1 for x in offsets.values()):
        return None
    if len(offsets) < 2 and (coarse or abs(offset) > .1):
        return None
    return offset


def balance(t, readings, changes, cap=None):
    """(status, mana) of the log's readings within 0.25 s of t. Mana is given only when the readings are steady and
    no mana change falls in that window: 'bracketed' when readings fall on both sides of t, 'nearby' when one is
    within 0.1 s."""
    # The cast block can still show pre-payment mana. Keep adjacent changes
    # out of both groups, including changes between the two stable readings.
    if bisect_right(changes, t + .25) != bisect_left(changes, t - .25):
        return "near_change", None
    window = readings[bisect_left(readings, (t - .25,)):bisect_right(readings, (t + .25, float("inf")))]
    if not window:
        return "no_reading", None
    if len({r[1:] for r in window}) != 1:
        return "changing", None
    if cap is not None and window[0][2] != cap:
        return "different_cap", None
    if window[0][0] < t < window[-1][0]:
        return "bracketed", window[0][1]
    if min(abs(r[0] - t) for r in window) <= .1:
        return "nearby", window[0][1]
    return "no_reading", None


def recovery_rows(pull, offset, readings, changes):
    """Use the elapsed combat duration so the cast alignment also applies at exit."""
    for phase in ("exit", "drink"):
        sample = pull["mana_probe"].get(phase)
        if not sample:
            continue
        group, native_mana = "unaligned", None
        if offset is not None and pull.get("duration") is not None:
            t = pull["start"] + pull["duration"] + sample["delay"] + offset
            group, native_mana = balance(t, readings, changes, sample.get("cap"))
        row = dict(sample, pull=pull["id"], phase=phase, evidence=group)
        if native_mana is not None:
            row["native_mana"] = native_mana
            if sample.get("mana") is not None:
                row["difference"] = sample["mana"] - native_mana
        yield row


# Exact IDs in Pulls.lua's manaIDs and the saved rank tooltips. Prices come from each observation.
GROUND = (26573, 20116, 20922)
SHIELD = 20927
EXTRA = (1042, 3472, 10328, 25780)


def reserve_check(checks, mana):
    """One full-rank plan with Holy Shield due. Compare direct, bounded and known-mana rank choices."""
    if any(spell not in checks for spell in (*GROUND, SHIELD)):
        return "missing"
    lower = max((cost for cost, short in checks.values() if not short), default=0)
    upper = min((cost for cost, short in checks.values() if short), default=float("inf"))
    if lower >= upper:
        return "contradiction"
    reserve = checks[SHIELD][0]
    # groundChoice uses the cheapest higher-rank shortage to rule out a reserve.
    direct = bounded = ideal = 0
    failed = float("inf")
    for rank in (3, 2, 1):
        cost, short = checks[GROUND[rank - 1]]
        if cost + reserve <= mana and not ideal:
            ideal = rank
        if short:
            failed = min(failed, cost)
            continue
        if not direct and cost + reserve < failed:
            direct = rank
        if not bounded and cost + reserve <= lower:
            bounded = rank

    def result(rank):
        return "over" if rank > ideal else "under" if rank < ideal else "match"

    return f"direct_{result(direct)}_bounded_{result(bounded)}"


def compare(db, paths):
    """Compare every mana probe the addon saved with the combat log's mana at the same moments, per spell and in
    total, and collect the cast thresholds, reserves and recovery rows the report shows."""
    snaps = snapshots(db)
    restore_slimmed(db, snaps)
    totals, spells, conflicts = Counter(), defaultdict(Counter), []
    thresholds = {}
    reserves = defaultdict(Counter)
    recovery = []
    logs = {}
    for pull in as_list(db.get("pulls")):
        probe = pull.get("mana_probe", {})
        if probe.get("v") != 1:
            continue
        totals["pulls"] += 1
        for key in ("failed", "capped", "casts_capped"):
            totals[key] += int(bool(probe.get(key)))
        snap = snapshot_at(snaps, pull["start"]) or {}
        player = snap.get("header", {}).get("guid")
        if not player:
            totals["no_player"] += 1
            recovery.extend(recovery_rows(pull, None, (), ()))
            continue
        learned = observed_spell_ids(snap)
        inferred = set()
        if learned is None:
            inferred = {s["spell_id"] for s in as_list((snap.get("spellbook") or {}).get("spells"))
                        if isinstance(s, dict) and s.get("spell_id")}
            learned = set()
        if player not in logs:
            logs[player] = native(paths, player)
        readings, changes, casts = logs[player]
        offset = alignment(pull, casts)
        recovery.extend(recovery_rows(pull, offset, readings, changes))
        if offset is None:
            totals["unaligned"] += 1
            totals["unmatched_casts" if as_list(probe.get("casts")) else "no_casts"] += 1
        for at, reason, state in as_list(probe.get("rows")):
            target, cells = state.split(":", 1)
            group, mana = ("unaligned_rows", None) if offset is None else balance(
                pull["start"] + at + offset, readings, changes)
            totals[group] += 1
            checks = {}
            for spell, cell in zip(probe["ids"], cells.split(","), strict=True):
                counts = spells[spell]
                flags, price = cell[:2], cell[2:]
                counts["flags_" + flags] += 1
                if spell not in learned:
                    counts["unconfirmed_rank"] += 1
                    if spell not in inferred:
                        continue
                if not price.isdigit() or int(price) <= 0:
                    counts["unknown_price"] += 1
                    continue
                if mana is None or flags not in ("10", "01", "s1", "?1"):
                    continue
                short = flags[1] == "1"
                if spell in learned and spell in (*GROUND, SHIELD, *EXTRA):
                    checks[spell] = int(price), short
                evidence = ("inferred_" if spell in inferred else "") + group
                label = evidence + ("_short" if short else "_covered")
                counts[label] += 1
                # A pull can supply many rows. Separate exact prices and count distinct
                # pulls so repeated checks at one balance do not imply independent fights.
                key = spell, int(price), label
                if key not in thresholds:
                    thresholds[key] = dict(pulls=set(), rows=0, conflicts=0, min_mana=mana, max_mana=mana)
                sample = thresholds[key]
                sample["pulls"].add(pull["id"])
                sample["rows"] += 1
                sample["min_mana"] = min(sample["min_mana"], mana)
                sample["max_mana"] = max(sample["max_mana"], mana)
                if short != (mana < int(price)):
                    sample["conflicts"] += 1
                    counts[label + "_conflicts"] += 1
                    conflicts.append(dict(pull=pull["id"], seconds=at, spell=spell, cell=cell, target=target,
                                          mana=mana, reason=reason, group=evidence, offset=round(offset, 3)))
            if mana is not None:
                reserves[group][reserve_check(checks, mana)] += 1
    rows = [dict(sample, spell=spell, price=price, evidence=label, pulls=len(sample["pulls"]))
            for (spell, price, label), sample in sorted(thresholds.items())]
    return dict(totals=totals, spells=dict(spells), conflicts=conflicts, thresholds=rows,
                reserves=dict(reserves), recovery=recovery)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    defaults = combatlog_lines.read_constants()["paths"]
    parser.add_argument("save", nargs="?", type=Path, default=Path(defaults["saved_variables"]))
    parser.add_argument("logs", nargs="*", type=Path, help="Native log files or their directory")
    args = parser.parse_args()
    paths = args.logs or [Path(defaults["combat_logs_dir"])]
    files = {f.resolve() for path in paths
             for f in (path.glob("WoWCombatLog-*.txt") if path.is_dir() else [path])}
    if not files or not all(p.is_file() for p in files):
        parser.error("Supply existing native logs or a directory containing them.")
    result = compare(load_sv(args.save), sorted(files))
    if not result["totals"]["pulls"]:
        parser.error("No mana probes saved. Finish a pull with 0.5.67 or later and reload or log out.")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
