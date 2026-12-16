"""Where the pull simulator disagrees with the log, by mechanic and by group of pulls.

Each recorded pull of an export is replayed with the recorded casts, swing times, hit sizes and facing, so
a difference comes from the simulator's rules (avoidance, block, armor, absorbs, procs, damage formulas)
and not from predicting the timeline. For each measure the log's value is one draw. If the rules are
right it comes from the simulated distribution, so over a group of pulls

    z = (sum of simulated means - sum of logged values) / sqrt(sum of simulated variances)

is approximately standard normal for independent pulls with enough observations. Small samples and rare
effects can violate this approximation. A separate table lists discrepancies with no simulated variation.

Run once per export to write that export's rows, then once more over the row files for the report.
"""
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import _paths  # noqa: F401
import fpl_common
import fpl_sv
import model_modes
import enemy_profiles
import pull_sim as ps
import pull_sim_report as replay

FLAG = 3.0            # |z| at which a cell is listed as a disagreement (two-sided chance 0.27% per cell)
MIN_SWINGS = 40       # logged swings an enemy kind needs for its own row
BANDS = ((1, 1, "1 attacker"), (2, 4, "2-4 attackers"), (5, math.inf, "5+ attackers"))
GAPS = ((-math.inf, -1, "higher-level enemy"), (0, 2, "enemy 0-2 levels below"),
        (3, 5, "enemy 3-5 levels below"), (6, math.inf, "enemy 6+ levels below"))
ENEMY_MEASURES = ("Misses", "Dodges", "Parries", "Blocks", "Crits taken", "Melee damage taken")
# The measures shown in each group table. Every measure of pull_sim_report.MEASURES is tested.
SHOWN = ("Melee damage taken", "Blocks", "Dodges", "Parries", "Enemy misses", "Crits taken", "Damage dealt",
         "Modeled threat", "Mana at the end")


def npc_of(guid):
    """The creature id in a unit GUID (Creature-0-server-map-instance-id-spawn)."""
    parts = (guid or "").split("-")
    return int(parts[5]) if len(parts) > 6 and parts[5].isdigit() else None


def named(low, table):
    return next(label for least, most, label in table if least <= low <= most)


def enemy_log(trace):
    """Per enemy GUID, the logged outcomes of its swings at the character, counted as pull_sim_report.observed
    counts them for the pull: a block that Light's Fury finished shows as an absorb with a shield spike or
    Holy Shield hit back within 0.12 s."""
    hidden = replay.hidden_blocks(trace)
    out = defaultdict(Counter)
    for i, e in enumerate(trace["incoming"]):
        if e.get("miss_type") in replay.NO_ROLL:
            continue
        row = out[e["target"]]
        row["swings"] += 1
        if e["event"] == "SWING_DAMAGE":
            row["Melee damage taken"] += e["amount"]
            row["Blocks"] += bool(e["blocked"])
            row["Crits taken"] += bool(e["crit"])
            continue
        kind = e.get("miss_type")
        label = dict(MISS="Misses", DODGE="Dodges", PARRY="Parries", BLOCK="Blocks").get(kind)
        if i in hidden:
            label = "Blocks"
        if label:
            row[label] += 1
    return out


SIM_KEYS = {"Misses": "miss", "Dodges": "dodge", "Parries": "parry", "Blocks": "block", "Crits taken": "crit",
            "Melee damage taken": "taken"}


def moments(samples):
    n = len(samples)
    mean = sum(samples) / n
    return mean, (sum((v - mean) ** 2 for v in samples) / (n - 1) if n > 1 else 0.0)


def pull_rows(data, db, consts, paths=None, runs=200, seed=0, sessions=None, row_for=None):
    """One row per replayed pull: its group keys, {measure: [log, simulated mean, simulated variance]} and the
    same per enemy. With the dungeon history's sessions, dual wielding enemies are named from the sessions
    other than the export's own. row_for replaces replay_row (same arguments) to compute other rows from the same
    replayed pulls."""
    ch = replay.theory.Character(data, db, consts, which="recorded")
    sample = enemy_profiles.replay_sample(sessions, data)
    _, prepared = replay.prepared_pulls(ch, data, db, consts, paths, regen_by_pull=True, historical_build=True,
                                        dual_wield=enemy_profiles.dual_wielders(sample))
    rows = []
    for row in prepared:
        if "skipped" in row:
            continue
        saved, trace = row["saved"], row["trace"]
        setup, start, low, _ = replay.replay_health(row)
        rows.append((row_for or replay_row)(trace, setup, row["encounter"], start, row["casts"], runs, seed, low=low,
                               zone=trace.get("zone") or data["selection"].get("instance"), log=saved["log"],
                               index=saved["index"], when=saved["start"], level=ch.char["LEVEL"],
                               regen=(row["regen"] or {}).get("kind")))
    return rows


def lowest_health(results, low, healer):
    """The pull's lowest health as a share of maximum: the log's (`low`, from readings, which can miss a dip
    between them) and the trials' mean, 10th and 90th percentile, and the share of trials at or under the log's.
    None when the replay does not track health or the log has no usable reading."""
    sims = sorted(r.lowest_share for r in results if r.lowest_share is not None)
    if low is None or len(sims) < 2:
        return None
    return dict(log=low, mean=sum(sims) / len(sims), low=sims[len(sims) // 10], high=sims[(9 * len(sims)) // 10],
                rank=sum(v <= low for v in sims) / len(sims), healer=healer)


def replay_row(trace, setup, encounter, start, casts, runs, seed, *, zone, log, index, when, level, regen, low=None):
    """One replayed pull as a row: its group keys, {measure: [log, simulated mean, simulated variance]} and the
    same per enemy. `regen` names where its Spirit regeneration came from. With the log's lowest health `low`
    the row has `health` (lowest_health)."""
    encounter = replay.validation_encounter(trace, encounter)
    results = ps.simulate(setup, encounter, start, casts=casts, runs=runs, seed=seed)
    compared = replay.compare(replay.observed(trace, setup), results, setup, encounter, start)
    measures = {label: [v["log"], v["mean"], v["sd"] ** 2] for label, v in compared.items() if v["log"] is not None}
    logged = enemy_log(trace)
    enemies = []
    for i, mob in enumerate(encounter.mobs):
        seen = logged.get(mob.guid, Counter())
        cells = {}
        for label in ENEMY_MEASURES:
            mean, variance = moments([r.by_mob[i][SIM_KEYS[label]] for r in results])
            cells[label] = [seen[label], mean, variance]
        enemies.append(dict(npc=npc_of(mob.guid), name=mob.name, level=mob.level, swings=seen["swings"],
                            measures=cells))
    usual = Counter(m.level for m in encounter.mobs).most_common(1)[0][0]
    return dict(zone=zone, log=log, index=index, start=when, level=level, enemy_level=usual, enemies=enemies,
                special_blocks=len(encounter.block_responses),
                measures=measures, regen=regen, health=lowest_health(results, low, encounter.healer is not None),
                groups={"Run": f"{zone}, {str(when)[:10]}",
                        "Pack size": named(len(encounter.mobs), BANDS),
                        "Enemy level": named(level - usual, GAPS)})


def cell(triples):
    """Totals over [log, mean, variance] triples: the simulation's bias and its z against the log."""
    log, sim, variance = (sum(t[k] for t in triples) for k in range(3))
    # A measure no trial varies (mana with fixed casts and no random refunds) sums to rounding noise, not a spread.
    spread = variance > 1e-9 * max(1.0, abs(sim)) ** 2
    return dict(pulls=len(triples), log=log, sim=sim, bias=(sim / log - 1) if log else None,
                z=(sim - log) / math.sqrt(variance) if spread else None)


def breakdown(rows):
    """{grouping: {group: {measure: cell}}} over the pulls, and enemy kinds with at least MIN_SWINGS swings."""
    groups = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for row in rows:
        for grouping, key in (("All", "All replayed pulls"), *row["groups"].items()):
            for label, triple in row["measures"].items():
                groups[grouping][key][label].append(triple)
    out = {g: {k: {m: cell(t) for m, t in by.items()} for k, by in keys.items()} for g, keys in groups.items()}
    kinds = defaultdict(lambda: dict(swings=0, pulls=set(), cells=defaultdict(list)))
    for row in rows:
        for enemy in row["enemies"]:
            kind = kinds[row["zone"], enemy["npc"], enemy["name"], enemy["level"]]
            kind["swings"] += enemy["swings"]
            kind["pulls"].add((row["log"], row["index"]))
            for label, triple in enemy["measures"].items():
                kind["cells"][label].append(triple)
    enemies = [dict(zone=zone, npc=npc, name=name, level=level, swings=k["swings"], pulls=len(k["pulls"]),
                    measures={m: cell(t) for m, t in k["cells"].items()})
               for (zone, npc, name, level), k in kinds.items() if k["swings"] >= MIN_SWINGS]
    return dict(groups=out, enemies=enemies)


def flagged(result):
    """Every tested cell with |z| >= FLAG, largest first, and the number of cells tested."""
    cells = [(grouping, key, label, c) for grouping, keys in result["groups"].items()
             for key, by in keys.items() for label, c in by.items()]
    cells += [("Enemy", f"{e['name']} ({e['level']:g}, {e['zone']})", label, c)
              for e in result["enemies"] for label, c in e["measures"].items()]
    tested = [c for c in cells if c[3]["z"] is not None]
    hits = sorted((c for c in tested if abs(c[3]["z"]) >= FLAG), key=lambda c: -abs(c[3]["z"]))
    return hits, len(tested)


def _cell_text(c):
    if c is None:
        return ""
    delta = f"{c['bias']:+.1%}" if c["log"] else f"{c['sim']:+.1f} vs 0"
    return f"{delta} ({c['z']:+.1f})" if c["z"] is not None else delta


def constant_mismatches(rows):
    """Inspect individual pulls before aggregation can cancel opposite errors."""
    groups = defaultdict(list)
    for row in rows:
        for name, (logged, simulated, variance) in row["measures"].items():
            # Ignore floating point summation noise in otherwise identical trial results.
            if not math.isclose(math.sqrt(variance), 0, abs_tol=1e-9):
                continue
            if not math.isclose(logged, simulated, abs_tol=1e-9):
                groups[name].append((row, logged, simulated))
    return groups


HEALTH_LEVELS = ((1, 29, "levels 19 to 29"), (30, 39, "levels 30 to 39"), (40, math.inf, "levels 40 and up"))


def health_lines(rows):
    """Lowest health per pull, simulated against logged, by healer and character level."""
    paired = [r for r in rows if r.get("health")]
    if not paired:
        return
    yield ""
    yield "## Lowest health"
    yield ""
    yield (f"{len(paired)} of {len(rows)} pulls have a tracked replay and a logged lowest reading. Shares of maximum "
           "health. The log reads your health only at spell damage and heals, so its lowest can miss a dip "
           "that the simulation sees; a simulated lowest under the log's is expected. Rank is the mean share of "
           "trials at or under the log's lowest (0.5 when the log sits in the middle).")
    yield ""
    yield "| Group | Pulls | Log | Simulated | Mean absolute difference | Log inside 10th-90th | Rank |"
    yield "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"
    groups = defaultdict(list)
    for r in paired:
        h = r["health"]
        healer = "with a healer" if h["healer"] else "no healer"
        groups["All"].append(h)
        groups[healer].append(h)
        groups[f"{healer}, {named(r['level'], HEALTH_LEVELS)}"].append(h)
    for key, hs in sorted(groups.items(), key=lambda kv: (kv[0] != "All", kv[0])):
        n = len(hs)
        yield (f"| {key} | {n} | {sum(h['log'] for h in hs) / n:.1%} | {sum(h['mean'] for h in hs) / n:.1%} | "
               f"{sum(abs(h['mean'] - h['log']) for h in hs) / n:.1%} | "
               f"{sum(h['low'] <= h['log'] <= h['high'] for h in hs) / n:.0%} | {sum(h['rank'] for h in hs) / n:.2f} |")


def lines(result, rows, runs):
    """Lines of the simulator error report: the relative error of each measure by grouping, per enemy with enough
    swings, the health lines, the cells whose difference exceeds FLAG standard deviations and the differences that
    never vary across trials."""
    yield "# Simulator error by mechanic and group"
    yield ""
    yield (f"{len(rows)} recorded pulls replayed with their recorded casts, swing times, hit sizes and facing, "
           f"at least {runs} trials each. Cells show the relative difference or the simulated amount when "
           "the log total is zero. Parentheses show the difference in simulated standard deviations when defined. "
           "The normal approximation can be poor for small groups and rare events.")
    if any(r.get("special_blocks") for r in rows):
        blocks = sum(r.get("special_blocks", 0) for r in rows)
        yield ""
        yield (f"Replays also use {blocks} recorded blocks of special attacks for charge use, refunds and damage "
               "responses. The Blocks column counts ordinary swings only.")
    kinds = Counter(r.get("regen") for r in rows)
    yield ""
    yield (f"Spirit regeneration from the snapshot taken before each pull on {kinds['before']} pulls, from the "
           f"nearest snapshot in time on {kinds['nearest']}, from the export's sheet on {kinds[None]} and from the "
           f"Spirit in the combat log's COMBATANT_INFO (log_sheet_replays) on {kinds['log']}.")
    for grouping, keys in result["groups"].items():
        yield ""
        yield f"## {grouping}"
        yield ""
        yield "| Group | Pulls | " + " | ".join(SHOWN) + " |"
        yield "| --- | ---: | " + " | ".join("---:" for _ in SHOWN) + " |"
        for key, by in sorted(keys.items()):
            pulls = max(c["pulls"] for c in by.values())
            yield f"| {key} | {pulls} | " + " | ".join(_cell_text(by.get(m)) for m in SHOWN) + " |"
    yield ""
    yield f"## Enemies with {MIN_SWINGS} or more logged swings"
    yield ""
    yield "| Enemy | Level | Zone | Pulls | Swings | " + " | ".join(ENEMY_MEASURES) + " |"
    yield "| --- | ---: | --- | ---: | ---: | " + " | ".join("---:" for _ in ENEMY_MEASURES) + " |"
    for e in sorted(result["enemies"], key=lambda e: -e["swings"]):
        yield (f"| {e['name']} | {e['level']:g} | {e['zone']} | {e['pulls']} | {e['swings']} | "
               + " | ".join(_cell_text(e["measures"].get(m)) for m in ENEMY_MEASURES) + " |")
    yield from health_lines(rows)
    hits, tested = flagged(result)
    yield ""
    yield f"## Disagreements (|z| of {FLAG:g} or more)"
    yield ""
    yield (f"{tested} cells tested, {len(hits)} listed. A normal approximation predicts about {tested * 0.0027:.1f}. "
           "Groupings overlap, so one cause can appear in several rows.")
    yield ""
    yield "| Grouping | Group | Measure | Log | Simulated | Difference | z |"
    yield "| --- | --- | --- | ---: | ---: | ---: | ---: |"
    for grouping, key, label, c in hits:
        bias = f"{c['bias']:+.1%}" if c["bias"] is not None else ""
        yield f"| {grouping} | {key} | {label} | {c['log']:,.0f} | {c['sim']:,.1f} | {bias} | {c['z']:+.1f} |"
    constant = constant_mismatches(rows)
    if constant:
        yield ""
        yield "## Differences with no variation across trials"
        yield ""
        yield ("Each row counts individual pull differences and shows the largest absolute difference. "
               "A rare event can be absent from every trial. These cases have no per-pull z score.")
        yield ""
        yield "| Measure | Pulls | Largest difference by start time | Pull | Log | Simulated |"
        yield "|---|---:|---|---:|---:|---:|"
        for name, cases in sorted(constant.items()):
            row, logged, simulated = max(cases, key=lambda c: abs(c[1] - c[2]))
            yield f"| {name} | {len(cases)} | {row['start']} | {row['index']} | {logged:,.3f} | {simulated:,.3f} |"


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay; its rows go to the --rows file")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=200, help="Trials per pull")
    parser.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json",
                        help="Dungeon history that names the dual wielding enemies")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs, the JSON file to write. Without it, the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    args = parser.parse_args()
    if args.inputs:
        if args.runs < 2 or len(args.rows) != 1:
            parser.error("--inputs needs one --rows file and at least 2 runs")
        consts = fpl_common.load_constants()
        data = model_modes.load_inputs(args.inputs)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        import rotation_cumulative
        sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
        rows = pull_rows(data, db, consts, runs=args.runs, sessions=sessions)
        args.rows[0].write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
        print(f"{len(rows)} pulls written to {args.rows[0]}")
        return
    files = [json.loads(path.read_text(encoding="utf-8")) for path in args.rows]
    rows = [row for f in files for row in f["rows"]]
    seen = Counter((r["log"], r["index"]) for r in rows)
    if any(n > 1 for n in seen.values()):
        raise SystemExit("A pull appears in more than one row file")
    text = "\n".join(lines(breakdown(rows), rows, min(f["runs"] for f in files))) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
