"""Compare priorities on recorded pulls and build the addon's cumulative rotation tables."""
import argparse
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import score_tables as gear
from pipeline.event_replays import comparison, utility_timing
from pipeline import carried_runs, event_report
from pipeline import fpl_common
from pipeline import fpl_sv
from pipeline.fpl_logs import boss_names, boss_sample_exclusion
from pipeline.generated import table_file, write_atomic
from model import model_modes
from pipeline import pull_replay as replay
from pipeline import recorded_casts
from pipeline import recordings
from pipeline import rotation_cumulative
from pipeline import rotation_observations as observations
from pipeline.rotation_ranks import learned_ranks, trainer_check
from pipeline import rotation_character as rt
from pipeline import seal_planner


def analyze(data: dict, db: dict, consts: dict, paths: list[str] | None, reference: dict | None = None,
            refine: bool = False, formulas: bool = False) -> dict[str, Any]:
    """Each order sees the same enemies, opening resources, movement and utility casts."""
    snap = data["snapshot"]
    if reference is not None:
        original = rt.Character(reference, db, consts, "buff_independent")

        def ledger(d: dict) -> set[tuple]:
            return {(p["log"], p["index"], p["start"]) for p in d["per_pull"] if not p.get("skip")}
        if ledger(reference) != ledger(data):
            raise ValueError("The reference export and projected export must use the same pulls")
    if set(data["selection"]["pull_levels"]) != {(reference or data)["snapshot"]["level"]}:
        raise ValueError("Supply --reference-inputs for a sheet at the level of the recorded pulls")
    # These are recorded pulls, some of them solo, so they keep the snapshot's own buffs. The in-game orders come
    # from the cumulative search on the planned character.
    ch = rt.Character(data, db, consts, "buff_independent")
    matched, prepared = replay.prepared_pulls(ch, data, db, consts, paths, formulas=formulas,
                                              regen_by_pull=True, reference=original if reference else None)
    zone, groups = recordings.encounter_groups(matched, recordings.pooled_zone(data))
    by_id = {(r["saved"]["log"], r["saved"]["index"]): r for r in prepared}
    traces = {k: r["trace"] for k, r in by_id.items()}
    skipped = {k: r["skipped"] for k, r in by_id.items() if r.get("skipped")}
    # Eight paired runs per order balance sampling error against PC refresh time, a judgement.
    runs = 16 if refine else 8
    rules = observations.replay_spells(ch.snap)
    profiles, identities = {}, {}
    for name, group in groups:
        if name not in rotation_cumulative.PACKS:
            identity = boss_identity(name, group)
            if identity:
                identities[name] = identity
        keys = [(s["log"], s["index"]) for s, _ in group]
        rows = [utility_timing(by_id[k], rules) for k in keys if k not in skipped]
        if not rows:
            continue
        result = comparison(rows, name not in rotation_cumulative.PACKS, runs)
        if not result:
            for key in keys:
                skipped.setdefault(key, f"{name}: no common order could retain the fixed utility casts")
            continue
        for r, row in zip(rows, result["pulls"]):
            reason = boss_sample_exclusion(r["native"])
            if reason:
                row["boss_exclusion"] = reason
        result.update(identities.get(name, {}))
        result["coverage"] = recorded_casts.ground_coverage([r["trace"] for r in rows])
        profiles[name] = result
    return dict(zone=zone, snapshot=snap["id"], level=snap["level"], runs=runs, formulas=formulas,
                seals=seal_planner.build(data, db, consts, matched, traces),
                combat_levels=data["selection"]["pull_levels"], profiles=profiles, boss_identities=identities,
                reference_snapshot=(reference or data)["snapshot"]["id"],
                skipped_pulls=[dict(log=k[0], index=k[1], reason=v) for k, v in skipped.items()])


def describe(result: dict[str, Any]) -> str:
    """Separate the comparison on the recorded enemies from the cumulative orders used in game."""
    values = "spell formulas" if result["formulas"] else "the export's measured damage"
    lines = ["# Protection Paladin rotation comparison", "",
             f"{result['zone']}, snapshot {result['snapshot']}, level {result['level']}. "
             f"Each pull uses {result['runs']} event trials per priority with {values}. "
             "Utility casts keep their timestamps. The comparison uses the lowest health and healer cost "
             "where available, then threat and damage. The in-game table uses the cumulative search.", "",
             "Recorded means the simulator replayed your casts. Each alternative uses the same random streams. "
             "The held-out order is chosen on the other pulls of the same group. JSON cast times show the first "
             "trial. Discrepancies include every trial.", ""]
    if result.get("trainer_check"):
        lines += ["Check with a trainer for " + ", ".join(result["trainer_check"]) + ".", ""]
    for row in result["skipped_pulls"]:
        lines.append(f"Excluded pull {row['index']} ({row['reason']}).")
    for name, profile in result["profiles"].items():
        lines.extend(group_lines(name, profile))
    lines.extend(seal_planner.describe(result.get("seals")))
    return "\n".join(lines) + "\n"


def group_lines(name: str, profile: dict[str, Any]) -> Iterator[str]:
    rows = profile["pulls"]
    yield ""
    yield f"## {name}"
    yield ""
    priority = profile["priority"]
    ground = [n for n in priority if n.startswith("Consecration")]
    order = [n for n in priority if n not in ground[1:]]
    yield f"{len(rows)} pulls, {profile['policies_tested']} orders tested. " + " > ".join(order)
    if len(ground) > 1:
        yield "When mana is short, try the cheaper learned Consecration ranks in descending order."
    if profile["reserve"]:
        yield "This order reserves Holy Shield mana before Consecration."
    yield ""
    yield "| Comparison | Pulls | TPS | Damage taken per second | Mean ending mana | Worst mean low HP |"
    yield "|---|---:|---:|---:|---:|---:|"
    for field, label in (("actual", "Recorded"), ("policy", "Shared"), ("search", "Per pull"),
                         ("matched", "Mana matched"), ("holdout", "Held out")):
        present = [p for p in rows if p.get(field)]
        if not present:
            continue
        seconds = sum(p["duration"] for p in present)
        values = [p[field] for p in present]
        lows = [r["lowest"] for r in values if r["lowest"] is not None]
        low = f"{min(lows):.1%}" if len(lows) == len(values) else "Unknown"
        yield (f"| {label} | {len(values)} | {sum(r['threat'] for r in values)/seconds:.1f} "
               f"| {sum(r['taken'] for r in values)/seconds:.1f} "
               f"| {sum(r['ending_mana'] for r in values)/len(values):.0f} | {low} |")
    yield ""
    yield "| Pull | Recorded TPS | Shared TPS | Recorded mana left | Shared mana left | Replay discrepancies |"
    yield "|---:|---:|---:|---:|---:|---|"
    for p in rows:
        actual, policy, t = p["actual"], p["policy"], p["duration"]
        issues = ", ".join(f"{s:.2f}s {n} ({reason})" for s, n, reason in actual["issues"])
        yield (f"| {p['index']} | {actual['threat']/t:.1f} | {policy['threat']/t:.1f} "
               f"| {actual['ending_mana']:.0f} | {policy['ending_mana']:.0f} | {issues or 'None'} |")
    yield ""
    for trial in profile["spacing_trials"]:
        held = [entry for entry in trial["held"] if entry]
        if not held:
            yield f"At {trial['ms']} ms between casts there was no eligible held-out comparison."
            continue
        before = sum(p["base"]["threat"] for p in held)
        after = sum(p["fitted"]["threat"] for p in held)
        change = f"{after / before - 1:+.1%}" if before else "unknown"
        yield (f"At {trial['ms']} ms between casts, fitting for that gap changed held-out threat by {change} "
               f"over {len(held)} of {len(rows)} pulls.")
    coverage = profile["coverage"]
    if sum(coverage["possible"]):
        yield (f"Recorded Consecration ticks reached {sum(coverage['seen'])} of "
               f"{sum(coverage['possible'])} estimated target opportunities.")


def boss_identity(name: str, group: list[tuple[dict, dict]]) -> dict[str, list]:
    """An encounter may include adds. Only attach NPC IDs for the matching unit."""
    ids, npcs = set(), set()
    names = boss_names(name)
    for _, native in group:
        for e in native.get("_boss_encounters", []):
            if e["name"] in names and e.get("encounter_id"):
                ids.add(e["encounter_id"])
        for enemy in native.get("attackers", {}).values():
            if enemy.get("name") in names and enemy.get("npc_id"):
                npcs.add(enemy["npc_id"])
    return dict(encounters=sorted(ids), npcs=sorted(npcs), aliases=sorted(names)) if ids or npcs else {}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--reference-inputs", type=Path, help="Matching export of the original combat-level character")
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--logs", nargs="+")
    parser.add_argument("--report", type=Path, default=locations.INPUTS / "rotation-comparison.md")
    parser.add_argument("--json", type=Path, help="Write every proposed and recorded cast with its timestamp")
    parser.add_argument("--refine", action="store_true", help="Double the number of paired event trials")
    parser.add_argument("--addon-data", type=Path, help="Also write the in-game display's table (RotationData.lua)")
    parser.add_argument("--installed", type=Path,
                        help="Folder of the tables the game has: a close aura comparison keeps the aura shown there")
    parser.add_argument("--read-measurements", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        c = fpl_common.load_constants()
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or c["paths"]["saved_variables"])
        ref = model_modes.load_inputs(args.reference_inputs) if args.reference_inputs else None
        result = analyze(data, db, c, args.logs, ref, args.refine, args.formulas)
        snap, _, _ = recordings.saved_character(data, db, c)
        result["trainer_check"] = trainer_check(snap, result["level"])
        report = describe(result)
        if args.json:
            write_atomic(args.json, json.dumps(result, indent=2, allow_nan=False) + "\n")
        if args.addon_data:
            from pipeline import rotation_data as rd
            character = rt.Character(data, db, c)
            enemies = rd.enemy_history(args.addon_data.with_name("dungeon-history.json"),
                                    c["character"]["guid"], character.char["MANA"])
            guid = c["character"]["guid"]
            sessions = rotation_cumulative.planning_sessions(args.addon_data.with_name("dungeon-history.json"), guid)
            cumulative = None
            if sessions and args.read_measurements:
                key = gear.measurement_key(data, guid, sessions,
                                           installed=gear.saved_installed(args.read_measurements),
                                           held=gear.saved_installed(args.read_measurements, "held"))
                evidence = gear.read_measurements(args.read_measurements, key)
                if evidence:
                    cumulative = evidence.get("cumulative")
                    if cumulative:
                        print("Using this refresh's gear simulation for cumulative rotation orders.")
            complete = rd.complete_profiles(result, character, enemies, sessions, cumulative=cumulative,
                                            installed=args.installed and carried_runs.rotation_input(args.installed))
            report += seal_planner.history_report(complete["seal_grids"])
            report += rd.ground_plan_report(complete)
            report += rd.event_plan_report(complete)
            if complete["cumulative"]:
                report += rotation_cumulative.report(complete["cumulative"], event_report.band_lines)
            table = rd.addon_data(complete, c, observations.replay_spells(snap))
            rd.apply_timing(table, args.addon_data.with_name("forecast-validation.json"))
            table["enemies"] = enemies
            table["ground_ranks"] = [dict(rank=k, spell_id=v["spell_id"], cost=v["mana"])
                                     for k, v in sorted(learned_ranks(snap).items(), reverse=True) if v["spell_id"]]
            write_atomic(args.addon_data, table_file("FPLRotationData", "pipeline/rotation_report.py", table))
        write_atomic(args.report, report)
    except (ValueError, OSError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot compare rotations: {exc}\n")
    print(f"{result['zone']}, {len(result['profiles'])} profiles -> {args.report}")


if __name__ == "__main__":
    main()
