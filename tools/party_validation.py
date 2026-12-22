"""Compare party outcomes across the configured Forever logs and account for missing dungeon history.

    python -m tools.party_validation --root C:\\CharacterExport --out inputs/local-comparisons/party/validation.json
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
import json
import multiprocessing
from pathlib import Path

from pipeline import enemy_observations, game_paths, sim_pool, upcoming_dungeons
from pipeline.generated import write_atomic
from tools import party_sim


CASES = ("observed", "model", "alternative")
ROLES = {"You": "tank", "Likely healer": "healer"}
# (Recorded death, modeled death) for one player in one pull.
DEATH_OUTCOME = {(True, True): "matched", (False, True): "false", (True, False): "missed", (False, False): "neither"}
TOTALS = ("kills", "deaths", "group_damage", "off_tank_swings", "healer_spent", "healer_left",
          "healer_attacks", "healer_offense_spent", "healer_utility_spent", "healer_recovered")
DIAGNOSTICS = ("redirects", "extra_swings", "healer_spent", "healer_left", "healer_attacks",
               "healer_cast_conflicts", "healer_cast_short", "healer_cost_unknown",
               "healer_swings_blocked", "healer_unlinked", "healer_offense_spent", "healer_utility_spent")


def _measurements(case):
    """Key each member by the simulator's label within this pull and each enemy by its roster position."""
    measures = {name: case.get(name) for name in TOTALS}
    measures["seconds"] = case["seconds"] if case["status"] == "clear" else None
    measures["kill_seconds"] = dict(enumerate(case["kill_times"]))
    lows = {m["label"]: None if m["low"] is None else 100 * m["low"] for m in case["members"]}
    measures["member_low_pct"] = lows
    group = [v for k, v in lows.items() if k != "You"]
    measures["group_low_pct"] = min(group) if group and None not in group else None
    for label, role in ROLES.items():
        member = next((m for m in case["members"] if m["label"] == label), {})
        measures[role + "_low_pct"] = lows.get(label)
        for key in ("taken", "healed", "dealt", "died"):
            measures[f"{role}_{key}"] = member.get(key)
    return measures


def _statistics(samples, keys):
    """Sum matched values. Only the model keeping the logged targets has an observed outcome to score."""
    n = len(samples)
    totals = {key: sum(values[i] for values in samples) if n else None for i, key in enumerate(keys)}
    model, alternative = totals["model"], totals.get("alternative")
    result = dict(n=n, **totals, delta=alternative - model if alternative is not None else None)
    if "observed" in totals:
        errors = [v[1] - v[0] for v in samples]
        result.update(bias=sum(errors) / n if n else None, mae=sum(map(abs, errors)) / n if n else None)
        result.setdefault("alternative", None)
    return result


def _metrics(rows, keys=CASES):
    samples = defaultdict(list)
    for row in rows:
        cases = [_measurements(row[k]) for k in keys]
        for name, value in cases[0].items():
            values = [c[name] for c in cases]
            matched = samples[name]
            if isinstance(value, dict):
                for unit in value:
                    pair = tuple(v.get(unit) for v in values)
                    if None not in pair:
                        matched.append(pair)
            elif None not in values:
                matched.append(values)
    return {name: _statistics(group, keys) for name, group in samples.items()}


def _diagnostics(pairs):
    keys = CASES[1:]
    return {field: _statistics([tuple(r[k][field] for k in keys) for r in pairs
                               if all(r[k].get(field) is not None for k in keys)], keys) for field in DIAGNOSTICS}


def _death_outcomes(paired):
    """A player label identifies the same person only within a pull. Missing readings have no outcome."""
    counts = {role: dict(n=0, matched=0, false=0, missed=0, neither=0) for role in ("all", "tank", "healer", "other")}
    for row in paired:
        model = {m["label"]: m.get("died") for m in row["model"]["members"]}
        for member in row["observed"]["members"]:
            label = member["label"]
            outcome = DEATH_OUTCOME.get((member.get("died"), model.get(label)))
            if outcome:
                for role in ("all", ROLES.get(label, "other")):
                    counts[role]["n"] += 1
                    counts[role][outcome] += 1
    return counts


def summary(rows):
    paired = [r for r in rows if r["model"] and r["alternative"]]
    dynamic = [r for r in paired if r["observed"]["status"] == "clear"]
    baseline = [r for r in dynamic if r["model"]["status"] == "clear"]
    complete = [r for r in baseline if r["alternative"]["status"] == "clear"]
    return dict(pulls=len(rows), party=sum(len(r["observed"]["members"]) > 1 for r in rows),
                paired=len(paired), dynamic=len(dynamic), complete=len(complete),
                verified=sum(r["observed"]["status"] == "clear" for r in rows),
                changed=sum(bool(r["alternative"]["redirects"]) for r in paired),
                changed_complete=sum(bool(r["alternative"]["redirects"]) for r in complete),
                exclusions=Counter(r["warnings"][-1] for r in rows if not (r["model"] and r["alternative"])),
                dynamic_reasons=Counter(r["dynamic_reason"] for r in paired if r["dynamic_reason"]),
                status={k: Counter(r[k]["status"] for r in paired) for k in CASES},
                death_outcomes=_death_outcomes(paired),
                metrics=_metrics(paired), baseline_metrics=_metrics(baseline, CASES[:2]),
                complete_metrics=_metrics(complete), diagnostics=_diagnostics(paired))


def _inventory(paths):
    """Include both copies. A partial active log and its archived counterpart can cover different pulls."""
    logs, issues = [], []
    for key in ("combat_logs_dir", "combat_log_archive"):
        if not paths.get(key):
            issues.append(dict(source=key, reason="unconfigured"))
            continue
        try:
            candidates = sorted(Path(paths[key]).iterdir())
        except OSError:
            issues.append(dict(source=key, reason="directory unavailable"))
            continue
        for path in candidates:
            if "wowcombatlog-" not in path.name.lower() or path.suffix.lower() != ".txt":
                continue
            try:
                session = enemy_observations.session_key(path.name)
            except ValueError:
                session = None
            if session is None:
                issues.append(dict(source=key, reason="unrecognized name"))
            else:
                logs.append((session, key, path))
    return logs, issues


def _scan(path, consts):
    try:
        before = path.stat()
        rows = list(party_sim.viewer_rows(str(path), consts))
        after = path.stat()
    except SystemExit as exc:
        # combatlog_pulls.Parser refuses a version mismatch or disabled advanced logging.
        if not str(exc).startswith("Unsupported log header"):
            raise
        return "unsupported", []
    except OSError:
        return "unreadable", []
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        return "changed", []
    return (None if rows else "empty"), rows


def _history(root, guid):
    try:
        data = json.loads((root / "inputs/auto/dungeon-history.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return "missing", {}
    except (OSError, ValueError):
        return "unreadable", {}
    if data.get("version") != 3:
        return "unsupported", {}
    if data.get("guid") != guid:
        return "different character", {}
    return "loaded", data["sessions"]


def _native(logs, issues, consts, workers):
    """One pull per local start timestamp for this character. Preserve the longer window on overlap."""
    unique = {}
    count = 0
    pool = (ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"))
            if workers > 1 and len(logs) > 1 else nullcontext())
    with pool as executor:
        paths = [path for _, _, path in logs]
        results = (executor.map(_scan, paths, [consts] * len(paths)) if executor
                   else (_scan(path, consts) for path in paths))
        for (session, key, _), (issue, rows) in zip(logs, results, strict=True):
            if issue:
                issues.append(dict(session=session, source=key, reason=issue))
            count += len(rows)
            for row in rows:
                rank = row["seconds"], bool(row["model"]), bool(row["zone"])
                prior = unique.get(row["start"])
                if not prior or rank > prior[0]:
                    unique[row["start"]] = (rank, session, row)
    groups = defaultdict(list)
    for _, session, row in unique.values():
        groups[session, row["zone"]].append(row)
    return groups, count - len(unique)


def _runs(groups, history):
    expected = defaultdict(list)
    for session, entry in history.items():
        for row in entry["rows"]:
            expected[session, row["zone"]].append(row)
    zones = set(upcoming_dungeons.ZONES.values()) | set(upcoming_dungeons.GAME_NAMES)
    zones.update(zone for _, zone in expected if zone)
    runs = []
    dungeon = []
    for session, zone in sorted(groups.keys() | expected.keys(), key=lambda k: (k[0], k[1] or "")):
        rows = groups.get((session, zone), [])
        if zone in zones:
            dungeon.extend(rows)
        present = {(r["start"], r["index"]): r for r in rows}
        matches = [present.get((r["start"], r["index"])) for r in expected[session, zone]]
        missing = [r["index"] for r, m in zip(expected[session, zone], matches, strict=True) if m is None]
        runs.append(dict(session=session, zone=zone, dungeon=zone in zones, history_rows=len(matches),
                         history_matched=len(matches) - len(missing), missing_indices=missing,
                         history_paired=sum(bool(m and m["model"] and m["alternative"]) for m in matches),
                         **summary(rows)))
    return runs, dungeon


def _run_counts(runs):
    counts = dict(native_runs=sum(bool(r["pulls"]) for r in runs),
                  native_only_runs=sum(not r["history_rows"] for r in runs),
                  dungeon_runs=sum(bool(r["dungeon"] and r["pulls"]) for r in runs),
                  history_runs=sum(bool(r["history_rows"]) for r in runs),
                  history_missing_runs=sum(bool(r["history_rows"] and not r["history_matched"]) for r in runs))
    for name in ("party", "paired", "dynamic", "complete"):
        counts[name + "_runs"] = sum(bool(r[name]) for r in runs)
        counts["dungeon_" + name + "_runs"] = sum(bool(r[name]) for r in runs if r["dungeon"])
    return counts


def validate(root, workers):
    cfg = game_paths.local_settings(game_paths.CONFIG / "constants.yaml")
    consts = game_paths.complete(cfg, game_paths.local_settings(root / "config/local.yaml"))
    state, history = _history(root, consts["character"]["guid"])
    logs, issues = _inventory(consts["paths"])
    groups, duplicates = _native(logs, issues, consts, workers)
    rows = [row for group in groups.values() for row in group]
    runs, dungeon = _runs(groups, history)
    sessions = {session for session, _, _ in logs}
    for session in sorted(history.keys() - sessions):
        issues.append(dict(session=session, reason="missing log"))
    counts = Counter(issue["reason"] for issue in issues)
    coverage = dict(files=len(logs), sessions=len(sessions), duplicate_pulls=duplicates,
                    active=sum(key == "combat_logs_dir" for _, key, _ in logs),
                    archived=sum(key == "combat_log_archive" for _, key, _ in logs),
                    empty=counts["empty"], unsupported=counts["unsupported"], issues=counts,
                    unknown_zone=sum(not r["zone"] for r in rows), **_run_counts(runs),
                    history=state, history_sessions=len(history), history_missing_sessions=counts["missing log"],
                    history_rows=sum(r["history_rows"] for r in runs),
                    history_matched=sum(r["history_matched"] for r in runs),
                    history_paired=sum(r["history_paired"] for r in runs))
    coverage["history_unmatched"] = coverage["history_rows"] - coverage["history_matched"]
    coverage["history_unpaired"] = coverage["history_matched"] - coverage["history_paired"]
    coverage["outside_dungeon"] = len(rows) - len(dungeon) - coverage["unknown_zone"]
    return dict(coverage=coverage, overall=summary(rows), dungeon=summary(dungeon), runs=runs, issues=issues)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=game_paths.CONFIG.parent,
                        help="checkout with the local game paths and dungeon history")
    parser.add_argument("--out", type=Path, required=True, help="private JSON report under inputs/local-comparisons")
    parser.add_argument("--workers", type=int, default=sim_pool.workers(), help="log readers to run in parallel")
    args = parser.parse_args(argv)
    if args.workers < 1:
        parser.error("--workers must be positive")
    report = validate(args.root, args.workers)
    write_atomic(args.out, json.dumps(report, allow_nan=False) + "\n")
    print(json.dumps({k: report[k] for k in ("coverage", "overall", "dungeon")}, allow_nan=False))


if __name__ == "__main__":
    main()
