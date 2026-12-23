"""Build a local interactive review from a saved disagreement report.

python -m research.dungeon_replay [RUN.json] [--trace] [--party] [--dynamic] [--adaptive STUDY.json]
"""
import argparse
from bisect import bisect_right
from collections import Counter
from datetime import datetime
import json
import math
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "inputs" / "auto"
ASSETS = Path(__file__).with_name("replay")


def select(row, keys):
    return {key: row[key] for key in keys.split() if key in row}


def identity(row):
    return tuple(row[key] for key in ("band", "kind", "yours", "advice"))


def noise(trials, key):
    """Twice the standard error of paired differences, as in play_disagreements._noise."""
    values = [t[key] for t in trials if t.get(key) is not None]
    return 2 * statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None


def pull(source, index):
    result = select(source, "index start seconds mobs band mana_start mana_max log_values replay advice casts")
    result.update(moments=[], choices=[], health=[], mana=[], events=[])
    for key, group in source["patterns"].items():
        kind, yours, advice = (None if x == "None" else x for x in key.split("|"))
        summary = index.get((source["band"], kind, yours, advice))
        for inst in group["instances"]:
            fields = select(inst, "t mana alive attacking swinging enemy_left utility")
            result["moments"].append(dict(fields, choice=len(result["choices"])))
        spread = {k: noise(group["trials"], k) for k in ("lowest", "taken", "threat", "mana_end")}
        result["choices"].append(dict(yours=yours, advice=advice, summary=summary, count=group["n"],
                                     effect=group["effect"], noise=spread))
    result["moments"].sort(key=lambda m: m["t"])
    return result


def prepare(doc, study=None):
    if doc.get("format") != 3 or not doc.get("pulls"):
        raise ValueError("Choose a nonempty format 3 disagreement file.")
    data = select(doc, "zone session level reaction")
    data["patterns"] = []
    overlay = {}
    if study is not None:
        if (study["session"] != doc["session"] or study["zone"] != doc["zone"]
                or study["starts"] != [p["start"] for p in doc["pulls"]]):
            raise ValueError("The adaptive study and report must cover the same run and pulls.")
        overlay = {identity(r): r for r in study["patterns"]}
        data["trials"] = study["trials"]
    for row in doc["patterns"]:
        item = select(row, "band kind yours advice pulls instances verdict why effect noise")
        if row.get("run"):
            item["run"] = select(row["run"], "effect noise pulls later")
        alt = overlay.get(identity(row))
        if alt and (alt["instances"], alt["pulls"]) == (row["instances"], row["pulls"]):
            item["study"] = select(alt, "fixed adaptive difference replacements control_replacements choices")
        data["patterns"].append(item)
    index = {identity(r): i for i, r in enumerate(data["patterns"])}
    data["pulls"] = [pull(p, index) for p in doc["pulls"]]
    if study and study["patterns"] and not any("study" in p for p in data["patterns"]):
        raise ValueError("No adaptive pattern matches the saved report. Check the advice and pull counts.")
    return data


def sample(series, t, value, cap):
    if cap and cap > 0 and value is not None and 0 <= value <= cap:
        share = round(value / cap, 5)
        if not series or series[-1][1] != share:
            series.append([t, share])


def add_trace(pulls, events, me):
    """Use native timestamps inside the saved pull windows. Never export actor or target identifiers."""
    from pipeline import combatlog_lines as cl
    from pipeline.rotation_observations import mana_reading
    ordered = sorted(pulls, key=lambda p: p["start"])
    starts = [datetime.fromisoformat(p["start"]) for p in ordered]
    for e in events:
        i = bisect_right(starts, e.ts) - 1
        if i < 0:
            continue
        p = ordered[i]
        t = (e.ts - starts[i]).total_seconds()
        if t > p["seconds"]:
            continue
        if e.adv and e.adv[cl.A_GUID] == me:
            sample(p["health"], t, cl.int_or_none(e.adv[cl.A_HP]), cl.int_or_none(e.adv[cl.A_HPMAX]))
            sample(p["mana"], t, *mana_reading(e, me))
        if e.src == me and e.ev == "SPELL_CAST_SUCCESS" and e.spell_name:
            p["events"].append([t, "Cast", e.spell_name])
        elif e.dst == me and e.ev in cl.DAMAGE_EVENTS and e.sfx:
            p["events"].append([t, "Hit", cl.damage_fields(e.sfx)["amount"]])
        elif e.dst == me and e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and len(e.sfx) >= 3:
            # The fourth field is absorbed healing, as in fpl_logs' Resolve totals.
            absorbed = cl.log_num(e.sfx[3]) if len(e.sfx) >= 4 else 0
            amount = cl.log_num(e.sfx[0]) - cl.log_num(e.sfx[2]) - absorbed
            if amount > 0:
                p["events"].append([t, "Heal", amount])
        elif e.ev == "UNIT_DIED" and cl.is_hostile_npc(e.dst, e.dst_flags):
            p["events"].append([t, "Enemy death", ""])


def attach_party(pulls, rows):
    """Party windows can include other zones and pulls that the disagreement report skipped."""
    by_key = {}
    for r in rows:
        key = (r["index"], datetime.fromisoformat(r["start"]))
        if key in by_key:
            raise ValueError("Ambiguous party pull in the native log.")
        result = select(r, "seconds enemies warnings group_delta_range dynamic_reason")
        for name in ("observed", "model", "replay", "alternative"):
            side = r[name]
            if side is None:
                result[name] = None
                continue
            summary = select(side, "deaths kills group_damage healer_spent off_tank_swings redirects healer_left "
                                   "status seconds kill_times extra_swings healer_offense_spent healer_utility_spent "
                                   "healer_cast_conflicts healer_cast_short healer_cost_unknown healer_attacks "
                                   "healer_swings_blocked healer_unlinked healer_recovered")
            summary["members"] = [select(m, "label low taken healed dealt died") for m in side["members"]]
            result[name] = summary
        by_key[key] = result
    for p in pulls:
        p["party"] = by_key.get((p["index"], datetime.fromisoformat(p["start"])))
    if not any(p["party"] for p in pulls):
        raise ValueError("No party pulls matched this report. Check the log and character.")


def native(data, trace, party):
    from pipeline import combatlog_lines, fpl_common, run_predictions
    cfg = fpl_common.load_constants()
    log = run_predictions.log_for(cfg, data["session"])
    if not log:
        raise ValueError("No native log for this session. Omit --trace and --party to skip the native readings.")
    if party:
        from research.party_sim import viewer_rows
        attach_party(data["pulls"], viewer_rows(log, cfg))
    if not trace:
        return
    stats = dict(bad_lines=0, unexpected_layout=Counter(), events=Counter())
    add_trace(data["pulls"], combatlog_lines.iter_events(log, stats), cfg["character"]["guid"])
    if not any(p["health"] or p["mana"] for p in data["pulls"]):
        raise ValueError("No player readings matched the saved pulls. Check the log and character.")


def finite(value):
    if isinstance(value, dict):
        return {k: finite(v) for k, v in value.items()}
    if isinstance(value, list):
        return [finite(v) for v in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def render(data):
    # Raw text in a script element ends at </script> even inside a quoted JSON string.
    payload = json.dumps(finite(data), allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (ASSETS / "viewer.html").read_text(encoding="utf-8")
    for file in ("viewer.css", "viewer.js"):
        html = html.replace("{{" + file + "}}", (ASSETS / file).read_text(encoding="utf-8"))
    return html.replace("{{data}}", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", nargs="?", type=Path, help="disagreement JSON, defaults to the latest session")
    parser.add_argument("--adaptive", type=Path, help="adaptive_disagreements JSON for the same run")
    parser.add_argument("--trace", action="store_true", help="add readings and events from the local combat log")
    parser.add_argument("--branch-pull", type=int, help="simulate each matching decision separately in this log pull")
    parser.add_argument("--party", action="store_true", help="show group damage and threat recovery per party member")
    parser.add_argument("--dynamic", action="store_true", help="let enemy deaths change the simulated fight length")
    parser.add_argument("--runs", type=int, default=20, help="trials for --branch-pull and --dynamic")
    parser.add_argument("--out", type=Path, default=WORK / "replay.html")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive.")
    if args.out.suffix.lower() != ".html":
        parser.error("Choose an .html output file.")
    try:
        path = args.run or max((WORK / "disagreements").glob("20*.json"), default=None)
        if not path:
            parser.error("No saved runs. Give the path to a disagreement JSON file.")
        study = json.loads(args.adaptive.read_text(encoding="utf-8")) if args.adaptive else None
        data = prepare(json.loads(path.read_text(encoding="utf-8")), study)
        if args.branch_pull is not None or args.dynamic or args.trace or args.party:
            from pipeline import fpl_common
            try:
                if args.branch_pull is not None or args.dynamic:
                    from research import replay_branch
                    lengths = None
                    if args.dynamic:
                        from research import dynamic_fights
                        lengths = dynamic_fights
                    replay_branch.branch(data, args.branch_pull, args.runs, lengths=lengths)
                if args.trace or args.party:
                    native(data, args.trace, args.party)
            except fpl_common.Stop as exc:
                parser.error(str(exc))
        page = render(data)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(page, encoding="utf-8")
        print(args.out)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
