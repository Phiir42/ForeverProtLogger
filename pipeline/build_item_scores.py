"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import re
import statistics
import sys
import tempfile

import _paths  # noqa: F401  (model/ on the import path)
import fpl_export as fe

ROOT = Path(fe.REPO)
import encounter_scores
import model_modes


def item_key(link):
    """Match Lua's item variant key. Omit display level, specialization and instance owner."""
    if not isinstance(link, str):
        raise ValueError("Missing item link in equipment scan")
    match = re.search(r"\|H(item:[^|]+)\|h", link)
    payload = match[1] if match else link
    if not payload.startswith("item:"):
        raise ValueError("Expected an item hyperlink or item string")
    fields = payload[5:].split(":")
    if not fields[0].isdigit() or int(fields[0]) <= 0:
        raise ValueError("Invalid item ID")
    head = (fields + [""] * 7)[:7]
    parts = [str(int(value or 0)) for value in head]
    tail = [v or "0" for v in fields[10:] if not v.startswith("Player-")]
    while tail and tail[-1] == "0":
        tail.pop()
    return "item:" + ":".join(parts + tail)


def snapshot_equipment(records):
    """Slot -> item variant key for equipped records, the shirt (slot 4) and tabard (slot 19) left out."""
    return {r["slot"]: item_key(r["link"]) for r in records if r["slot"] not in (4, 19)}


def saved_character(data, db, consts):
    """The export's snapshot, its item records and its ranked talents {config_id, nodes}.
    Raises ValueError when the snapshot, level, character, equipped variants or talent ranks don't match."""
    desc = data["snapshot"]
    snaps = fe.snapshots(db)
    fe.restore_slimmed(db, snaps)          # an export made before the addon slimmed its snapshot still checks
    snap = fe.pick_snapshot(snaps, desc["id"], restored=True)
    if (not snap.get("complete") or not desc.get("hash") or snap.get("hash") != desc["hash"]
            or snap.get("date") != desc["date"] or fe.level_of(snap) != desc["level"]
            or snap["header"].get("guid") != consts["character"]["guid"]):
        raise ValueError("Saved character, level or snapshot does not match the model export")
    records = fe.items_section(db, snap, consts, fe.ratings_table(snap, consts)[0])
    if snapshot_equipment(records["equipped"]) != snapshot_equipment(data["items"]["equipped"]):
        raise ValueError("Equipped item variants differ between the snapshot and model export")
    talents = snap.get("talents") or {}
    nodes = fe.as_list(talents.get("nodes"))
    if not talents.get("config_id") or not nodes or any(fe.saved_num(n.get("rank")) is None for n in nodes):
        raise ValueError("Saved talent ranks unavailable for checking the equipped build")
    ranked = {n["node_id"]: dict(rank=n["rank"], entry_id=n["entry_id"]) for n in nodes if n["rank"] > 0}
    return snap, records, dict(config_id=talents["config_id"], nodes=ranked)


def log_id(name):
    """(month, day, two-digit year, hour, minute, second) strings from a native combat log filename."""
    match = fe.LOG_NAME.fullmatch(Path(name).name)
    if not match:
        raise ValueError(f"Unrecognized native combat log filename: {name}")
    return match.groups()


def match_recordings(data, consts, paths=None):
    """(saved pull, native pull) pairs for the export's pulls that have starting mana and a length.
    Raises ValueError when a log is missing or a native pull's start, zone, length (within 2 ms) or
    attacker count differs from the export.

    An export written under an older rule for which units a pull contains (selection.pull_rules below
    parse_combatlog.PULL_RULES, or absent) is paired by log and start time, and the saved pull in the pair is a
    copy with the log's index, length and attacker count. The export's values measured over all pulls stay as
    written."""
    selected = [p for p in data["per_pull"] if not p.get("skip") and p.get("start_mana") is not None
                and p.get("length", 0) > 0]
    if not selected:
        raise ValueError("No matched pulls with both starting mana and duration")
    times = [fe.epoch_of(p["start"]) for p in selected]
    wanted = {log_id(p["log"]) for p in selected}
    found = {}
    for path in fe.find_logs(consts, paths, min(times), max(times)):
        session = log_id(path)
        if session in wanted:
            if session in found:
                raise ValueError(f"Two native files supplied for the same session: {path}")
            found[session] = path
    if wanted - found.keys():
        raise ValueError("Missing native log for this export. Supply its file with --logs.")
    raw, _ = fe.parse_logs(found.values(), consts)
    by_id = {(log_id(p["log"]), p["index"]): p for p in raw}
    older = (data.get("selection") or {}).get("pull_rules", 1) < fe.pc.PULL_RULES
    by_start = {(log_id(p["log"]), p["start"]): p for p in raw} if older else {}
    observations = []
    for saved in selected:
        now = by_start.get((log_id(saved["log"]), saved["start"]))
        if now and now["zone"] == saved["zone"] and (log_id(now["log"]), now["index"]) in by_id:
            saved = dict(saved, index=now["index"], length=now["duration_s"], n_attackers=now["n_attackers"])
        native = by_id.pop((log_id(saved["log"]), saved["index"]), None)
        if (not native or native["start"] != saved["start"] or native["zone"] != saved["zone"]
                or abs(native["duration_s"] - saved["length"]) > 0.002
                or native["n_attackers"] != saved["n_attackers"]):
            raise ValueError(f"Native pull differs from export: {saved['log']} #{saved['index']}"
                             + (". The export was written under an older rule for which units a pull contains."
                                " Export the run again." if older else ""))
        if not 0 <= saved["start_mana"] <= 1:
            raise ValueError(f"Invalid starting mana for native pull #{saved['index']}")
        observations.append((saved, native))
    return observations


def encounter_groups(observations):
    """(zone, [(label, pairs)]): one group per named boss, then packs of 1, 2-4 and 5+ attackers.
    Pulls with two boss names or no attackers are left out. All pairs must share one zone."""
    zones = {p["zone"] for _, p in observations}
    if len(zones) != 1:
        raise ValueError("Use a single-instance export to retain its combat calibration")
    bosses, packs = collections.defaultdict(list), collections.defaultdict(list)
    for pair in observations:
        native = pair[1]
        names = {e["name"] for e in native.get("_boss_encounters", [])}
        if len(names) == 1:
            bosses[names.pop()].append(pair)
        elif not names:
            count = native["n_attackers"]
            if count == 1:
                packs["1 attacker"].append(pair)
            elif count >= 2:
                packs["2-4 attackers" if count <= 4 else "5+ attackers"].append(pair)
    groups = sorted(bosses.items())
    groups.extend((k, packs[k]) for k in ("1 attacker", "2-4 attackers", "5+ attackers") if packs[k])
    if not groups:
        raise ValueError("No named boss or incoming attackers in this export")
    return zones.pop(), groups


def encounter_inputs(group, consts):
    """FIGHT inputs measured from a group's native pulls, the keys left unmeasured, and (start mana, length)
    samples. N_MOBS is the rounded mean attacker count, at least 1."""
    native = [p for _, p in group]
    measured = fe.log_values(native, consts, {})
    values = {k: measured.get(k) for k in ("MOB_LVL", "MOB_SPEED", "MOB_RAW_HIT", "PHYS_SHARE", "MOB_ARMOR", "BEHIND",
                                            "CONS_UPTIME", "OUT5_FRAC", "MAG_FIRE", "MAG_NATURE", "MAG_FROST",
                                            "MAG_SHADOW", "MAG_ARCANE")}
    values["CONST_DPS"] = measured["CONST_DPS_self"]
    values["N_MOBS"] = max(1, round(measured["N_MOBS_mean"]))
    fallback = [k for k, v in values.items() if v is None]
    samples = [(p["start_mana"], p["length"]) for p, _ in group]
    return {k: v for k, v in values.items() if v is not None}, fallback, samples


def check_resistances(data):
    """An export from before resistances were read has no CHAR RES_<S>: scores would take its resistance as 0."""
    char = (data.get("CHAR") or {}).get("buff_independent") or {}
    if not any(k.startswith("RES_") for k in char):
        raise ValueError("This export has no resistances (it is from an older fpl_export): export it again")


# Mystic Thick Armor Kit (item 252462, enchant 8489): +5 spell power and +32 armor on chest, legs, hands or feet of
# item level 25 or more. The addon's prep list names each slot without it; its value comes from here.
KIT = dict(enchant=8489, slots=(5, 7, 10, 8), item_level=25, stats={"Spell power": 5, "Armor": 32})


def enchant_id(link):
    m = re.search(r"item:\d+:(\d*)", link or "")
    return int(m.group(1) or 0) if m else 0


def kit_values(equipped, weights):
    """{slot: {value, enchant}}: the kit's worth on each worn slot that can take it, net of the enchant there, with
    the enchant ID it replaces (the addon uses the value only while that enchant is still on). Slots already with
    the kit, too low an item level, or an enchant the export couldn't read are left out."""
    out = {}
    worn = {r.get("slot"): r for r in equipped}
    for slot in KIT["slots"]:
        r = worn.get(slot)
        if not r or (r.get("item_level") or 0) < KIT["item_level"] or enchant_id(r.get("link")) == KIT["enchant"]:
            continue
        if any(t.startswith("Enchanted:") for t in r.get("unscored") or []):
            continue
        if enchant_id(r.get("link")) and not r.get("enchant"):     # an enchant whose stats the export didn't read
            continue
        if r.get("enchant_partial"):          # an enchant with a part the export can't value, such as run speed
            continue
        net = dict(KIT["stats"])
        for k, v in (r.get("enchant") or {}).items():
            net[k] = net.get(k, 0) - v
        if any(v and k not in weights for k, v in net.items()):
            continue
        out[slot] = dict(value=sum(v * weights.get(k, 0) for k, v in net.items()), enchant=enchant_id(r.get("link")))
    return out


def build(data, db, consts, paths=None, formulas=False, extra_bags=(), adjust_fight=None):
    """extra_bags: item records scored as if they were in the bags (pipeline/prescore_items.py).
    adjust_fight: a function that takes an encounter's measured FIGHT inputs and returns the ones to score with
    (pipeline/gear_plan.py scores against stronger enemies this way)."""
    check_resistances(data)
    snap, records, talents = saved_character(data, db, consts)
    if extra_bags:
        records = {**records, "bags": [*records["bags"], *extra_bags]}
    data = {**data, "items": records}
    observations = match_recordings(data, consts, paths)
    zone, groups = encounter_groups(observations)
    resolve = (data.get("checks") or {}).get("kroldok_resolve") or {}
    if resolve.get("healing_per_block") and zone not in (resolve.get("by_zone") or {}):
        raise ValueError("Krol'dok healing calibration belongs to a different zone")
    model = fe.load_model()
    equipped = {}
    for r in records["equipped"]:
        if r["slot"] in (4, 19):
            continue
        simple = (bool(r["stats"]) and not any(r.get(k) for k in ("unscored", "set_id", "set_name", "weapon", "temp_enchants", "use_effect"))
                  and r["equip_loc"] not in ("INVTYPE_SHIELD", "INVTYPE_HOLDABLE"))
        equipped[r["slot"]] = dict(key=item_key(r["link"]), name=r["name"], stats=model_modes.with_enchant(r), simple=simple)
    profiles, items, omitted = [], {}, {}
    for label, group in groups:
        fight, fallback, samples = encounter_inputs(group, consts)
        if adjust_fight:
            fight = adjust_fight(fight)
        scored = data
        if formulas:  # ability values from game formulas for this encounter's enemy level, not the logs' averages
            from rotation_theory import with_formulas
            state = model_modes.merged(model, data, "buff_independent")[0]
            scored = with_formulas(data, snap, state["CHAR"], fight.get("MOB_LVL") or state["FIGHT"]["MOB_LVL"])
        try:
            result = encounter_scores.score_profile(model, scored, fight, samples)
        except model.SurvivalRateError as exc:
            omitted[label] = str(exc)
            continue
        lengths = [length for _, length in samples]
        # a resistance whose school didn't hit you in this encounter is worth nothing; the tooltip's estimate needs a
        # weight for every stat it meets, the worn item's included
        weights = {**{name: 0.0 for name in model.RES_STAT.values()}, **result["weights"]}
        profiles.append(dict(label=label, samples=len(group), weights=weights, replacements=result["replacements"],
                             fight=fight, fallback=fallback,
                             median_seconds=statistics.median(lengths), pulls=[p["index"] for p, _ in group]))
        if result["auras"] is not None:         # the Lua table can't hold None; no auras means no aura glow
            profiles[-1]["auras"] = result["auras"]
        profiles[-1]["kits"] = kit_values(records["equipped"], weights)
        for slot, worn in (result.get("worn") or {}).items():
            if slot in equipped:
                equipped[slot].setdefault("scores", {})[len(profiles)] = dict(
                    value=worn["value"], caveats=worn["caveats"],
                    **({"scenarios": worn["scenarios"]} if worn.get("scenarios") else {}))
        for row in result["rows"]:
            r = row["item"]
            entry = items.setdefault(item_key(r["link"]), dict(name=r["name"], scores={}))
            existing = entry["scores"].get(len(profiles))
            if not existing or (row["delta"], -row["slot"]) > (existing["delta"], -existing["slot"]):
                entry["scores"][len(profiles)] = dict(delta=row["delta"], slot=row["slot"], caveats=row["caveats"],
                                                      **({"scenarios": row["scenarios"]} if row.get("scenarios") else {}))
    if not profiles:
        raise ValueError("No encounter has a finite modeled survival score")
    bank = db.get("bank") if isinstance(db.get("bank"), dict) else {}
    extra = dict(bank_time=bank["time"]) if isinstance(bank.get("time"), (int, float)) else {}
    return dict(**extra, schema=1, character_guid=snap["header"]["guid"], level=fe.level_of(snap), snapshot_id=snap["id"],
                zone=zone, combat_levels=data["selection"]["pull_levels"], equipped=equipped, talents=talents,
                profiles=profiles, items=items, omitted=omitted, slots=records["slots"], item_stats={
                    k: v for k, v in consts["item_stats"].items() if isinstance(v, str)},
                # the second token each resistance comes with (RESISTANCE<n>_NAME is the one scored)
                item_stats_twice=[t for t in consts.get("item_stats_ignored") or []
                                  if re.fullmatch(r"ITEM_MOD_[A-Z]+_RESISTANCE_SHORT", t)])


def lua(value):
    """A Lua literal for a string, bool, finite number, dict (keys sorted) or list."""
    if isinstance(value, str):
        return '"' + re.sub(r'[\x00-\x1f"\\]', lambda m: "\\" + ("%03d" % ord(m[0]) if ord(m[0]) < 32 else m[0]), value) + '"'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return "{" + ",\n".join(f"[{lua(k)}]={lua(value[k])}" for k in sorted(value)) + "}"
    if isinstance(value, list):
        return "{" + ",\n".join(map(lua, value)) + "}"
    raise ValueError(f"Cannot encode {type(value).__name__} in a score table")


def report(cache):
    """Markdown report of a score table: encounter profiles, worn item values and upgrade deltas in Stamina."""
    profiles = cache["profiles"]
    rows = ["# Encounter gear scores", "",
            f"Level {cache['level']}, snapshot #{cache['snapshot_id']}. {cache['zone']} combat at level "
            + ", ".join(map(str, cache["combat_levels"])) + ". Positive values favor the item, in Stamina equivalents.",
            "", "| Encounter | Pulls | Modeled attackers | Median duration |", "|---|---:|---:|---:|"]
    for p in profiles:
        rows.append(f"| {p['label']} | {p['samples']} | {p['fight']['N_MOBS']} | {p['median_seconds']:.1f} s |")
    for p in profiles:
        if p["fallback"]:
            rows.append("")
            rows.append(f"Pooled inputs used for {p['label']}: {', '.join(p['fallback'])}.")
    for name, reason in cache["omitted"].items():
        rows.extend(["", f"No comparison available for {name}. {reason}"])
    if all(p.get("auras") for p in profiles):
        rows += ["", "## Auras", "", "Against no aura, in Stamina equivalents. Devotion Aura is shown per 100 armor; the addon uses the "
                 "model's whole value for your rank's armor, and this per-armor value only for a rank it has no value for. A resistance aura has a whole value for each number of points, which the "
                 "addon looks up by your rank's points.", "",
                 "| Aura | " + " | ".join(p["label"] for p in profiles) + " |", "|---|" + "---:|" * len(profiles),
                 "| Retribution Aura | " + " | ".join(f"{p['auras']['Retribution Aura']:.1f}" for p in profiles) + " |",
                 "| Devotion Aura, per 100 armor | "
                 + " | ".join(f"{100 * p['auras']['Armor per point']:.1f}" for p in profiles) + " |"]
    rows += ["", "## Worn items", "", "What each worn item is worth: the loss from taking it off and leaving the slot empty.", "",
             "| Slot | Item | " + " | ".join(p["label"] for p in profiles) + " | Not counted |",
             "|---:|---|" + "---:|" * len(profiles) + "---|"]
    for slot in sorted(cache["equipped"]):
        e = cache["equipped"][slot]
        sc = e.get("scores") or {}
        cells = [f"{sc[i]['value']:.2f}" + "".join(f"; {x['label']} {x['value']:+.2f}" for x in sc[i].get("scenarios") or [])
                 if i in sc else "Unavailable" for i in range(1, len(profiles) + 1)]
        notes = {}
        for i in sorted(sc):
            for n in sc[i]["caveats"]:
                notes.setdefault(n, []).append(profiles[i - 1]["label"])
        notes = [n if len(at) == len(sc) else f"{n} ({', '.join(at)})" for n, at in notes.items()]
        rows.append("| " + " | ".join([str(slot), e["name"], *cells, ". ".join(notes) or "—"]) + " |")
    rows += ["", "## Upgrades", "", "Each value compares the item to the worn item in parentheses.", "",
             "| Item | " + " | ".join(p["label"] for p in profiles) + " | Effects and assumptions |",
             "|---|" + "---|" * (len(profiles) + 1)]
    for entry in sorted(cache["items"].values(), key=lambda e: e["name"]):
        cells, notes = [], []
        for i in range(1, len(profiles) + 1):
            s = entry["scores"].get(i)
            if s is None:
                cells.append("Unavailable")
                continue
            old = cache["equipped"].get(s["slot"])
            cells.append(f"{s['delta']:+.2f} ({old['name'] if old else 'empty slot'})"
                         + "".join(f"; {x['label']} {x['value']:+.2f}" for x in s.get("scenarios") or []))
            notes.extend(s["caveats"])
        rows.append("| " + " | ".join([entry["name"], *cells, ". ".join(dict.fromkeys(notes)) or "—"]) + " |")
    return "\n".join(rows) + "\n"


def write_atomic(path, content):
    """Write content to path with LF line endings through a temporary file in the same folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(content)
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Single-zone fpl_export.py model JSON")
    parser.add_argument("--sv", type=Path, help="Override the export's SavedVariables path")
    parser.add_argument("--logs", nargs="+", help="Override native log discovery")
    parser.add_argument("--out", type=Path, default=ROOT / "inputs" / "ItemScoreData.lua")
    parser.add_argument("--report", type=Path, help="Also write a readable swap comparison")
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fe.load_constants()
        db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        cache = build(data, db, consts, args.logs, args.formulas)
        write_atomic(args.out, "-- Generated locally by pipeline/build_item_scores.py\nFPLGearScores = " + lua(cache) + "\n")
        if args.report:
            write_atomic(args.report, report(cache))
    except (ValueError, fe.Stop, OSError) as exc:
        parser.exit(2, f"Cannot build item scores: {exc}\n")
    print(f"{cache['zone']}: {len(cache['profiles'])} encounter profiles, {len(cache['items'])} scored items -> {args.out}")
    for name, reason in cache["omitted"].items():
        print(f"No comparison available for {name}. {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
