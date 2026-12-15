"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import argparse
import collections
import hashlib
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
PACKS = ("1 attacker", "2-4 attackers", "5+ attackers")
import encounter_scores
import item_effects
import gear_payload
import inventory_review
import mana_order
import model_modes
from fpl_logs import boss_names, boss_sample_exclusion
import rotation_observations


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
    if desc.get("filled_for_replay") is not None:       # fpl_export --restored: a replay of the pulls of its day
        fe.fill_for_replay(db, snaps, next((s for s in snaps if s.get("id") == desc["id"]), {}))
    snap = fe.pick_snapshot(snaps, desc["id"], restored=True)
    if (not snap.get("complete") or not desc.get("hash") or snap.get("hash") != desc["hash"]
            or snap.get("date") != desc["date"] or fe.level_of(snap) != desc["level"]
            or snap["header"].get("guid") != consts["character"]["guid"]):
        raise ValueError("Saved character, level or snapshot does not match the model export")
    records = fe.items_section(db, snap, consts, fe.ratings_table(snap, consts)[0])
    import defense_calibration
    defense_calibration.satchel(records, data.get("defense_calibration", {}))
    defense_calibration.item_procs(records, data.get("defense_calibration", {}))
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


def pooled_zone(data):
    """The zone of the export's own run when fpl_refresh.pool added pulls of other runs to it, else None."""
    return (data.get("selection") or {}).get("pooled_zone")


def encounter_groups(observations, zone=None):
    """(zone, [(label, pairs)]): one group per named boss, then packs of 1, 2-4 and 5+ attackers.
    Pulls with two boss names or no attackers are left out. All pairs must share one zone, unless zone names the
    one that the per-zone calibrations and the tables' heading use for pulls pooled from several."""
    zones = {p["zone"] for _, p in observations} if zone is None else {zone}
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


def boss_label(name, reason):
    suffix = " with adds" if reason == "Boss with adds" else " (other pulls)" if reason else ""
    return name + suffix


def gear_groups(observations, zone=None):
    """Keep the plain boss label for samples suitable for single-boss buff advice."""
    zone, groups = encounter_groups(observations, zone)
    result = []
    for label, group in groups:
        buckets = collections.defaultdict(list)
        for saved, native in group:
            reason = boss_sample_exclusion(native)
            buckets[boss_label(label, reason)].append((saved, native))
        for suffix in ("", " with adds", " (other pulls)"):
            if label + suffix in buckets:
                result.append((label + suffix, buckets[label + suffix]))
    return zone, result


def confirmed_costs(traces, book):
    """Require a repeated majority debit and the same effective spellbook cost."""
    learned = {spell["spell_id"]: fe.saved_num(fe.mana_cost(spell))
               for spell in book.values() if spell.get("spell_id")}
    sessions = collections.defaultdict(list)
    for (log, _), trace in traces.items():
        sessions[log].append(trace)
    result = {}
    for log, pulls in sessions.items():
        costs = {}
        for key, counts in mana_order.untied_costs(pulls).items():
            paid = learned.get(key[0])
            if paid and counts[paid] >= 2 and 2 * counts[paid] > sum(counts.values()):
                costs[key] = paid
        result[log] = costs
    return result


def interval_mana(trace, start, fallback, costs=None):
    """Estimate mana at the boundary from the last second of player readings."""
    for sample in reversed(trace.get("mana_readings", ())):
        if sample["t"] > start:
            continue
        if start - sample["t"] > 1 or not sample.get("mana_max"):
            break
        mana = sample["mana"]
        # Cast success records mana before payment. Native cost may precede talent discounts.
        if sample.get("player_cast") and sample["t"] < start:
            if sample.get("native_cost") is None:
                break
            native = sample["native_cost"]
            if native:
                mana -= (costs or {}).get((sample.get("spell_id"), native), native)
        return max(0, min(1, mana / sample["mana_max"]))
    return fallback


def attacker_activity(group, traces, costs_by_log=None):
    """Measure overlap and restrict boss aura samples to the boss encounter."""
    exposure = duration = peak = multi = 0
    windows = collections.defaultdict(list)
    for saved, native in group:
        trace = traces.get((saved.get("log"), saved.get("index")))
        costs = (costs_by_log or {}).get(saved.get("log"))
        attackers = native.get("attackers")
        if not trace or not attackers or native.get("n_attackers", len(attackers)) != len(attackers):
            return None, {}
        encounters = native.get("_boss_encounters") or []
        encounter = encounters[0] if len(encounters) == 1 else None
        stop = trace["length"]
        changes = collections.Counter({0: 0, stop: 0})
        bosses = []
        for guid in attackers:
            target = trace["targets"].get(guid)
            if not target or target["first"] is None or target["last"] is None:
                return None, {}
            start = max(0, target["first"])
            end = min(stop, target["death"] if target["death"] is not None else target["last"])
            if end <= start:
                return None, {}
            changes[start] += 1
            changes[end] -= 1
            exposure += end - start
            if encounter and target["name"] in boss_names(encounter["name"]):
                bosses.append((start, end))
        duration += stop
        first, last = 0, 0 if encounters else stop
        if len(bosses) == 1 and encounter.get("t_end") is not None:
            first, last = bosses[0]
            if encounter.get("t_start") is not None:
                first = max(first, encounter["t_start"] - native["t_start"])
            last = min(last, encounter["t_end"] - native["t_start"])
        count = 0
        edges = sorted(changes)
        for a, b in zip(edges, edges[1:]):
            count += changes[a]
            peak = max(peak, count)
            if count > 1:
                multi += b - a
            a, b = max(a, first), min(b, last)
            if count > 1 and b > a:
                swings = sum(a <= event["t"] < b for event in trace["incoming"])
                mana = interval_mana(trace, a, saved["start_mana"], costs)
                windows[count].append((mana, b - a, swings))
    if not duration:
        return None, {}
    return dict(mean=exposure / duration, peak=peak, multi_seconds=multi, seconds=duration), windows


def apply_overlap(fight, activity):
    """Keep the combined swing rate constant when changing the attacker count."""
    count = max(1, round(activity["mean"]))
    if fight.get("MOB_SPEED"):
        fight["MOB_SPEED"] *= count / fight["N_MOBS"]
    fight["N_MOBS"] = count


def add_aura_scores(model, scored, fight, windows, learned):
    """Use the incoming swing rate for each observed count and the group's damage mix."""
    result = {}
    for count, spans in windows.items():
        seconds = sum(t for _, t, _ in spans)
        swings = sum(n for _, _, n in spans)
        # One isolated swing cannot establish a useful incoming attack rate.
        if seconds < 2 or swings < 2:
            continue
        scenario = dict(fight, N_MOBS=count, MOB_SPEED=count * seconds / swings)
        inputs = encounter_scores.encounter_inputs(model, scored, scenario)
        # Equal weight per pull is appropriate for whole fights. Within a count,
        # one short transition should contribute only its share of elapsed time.
        effects, values = {}, None
        for mana, duration, _ in spans:
            sample = [(mana, duration)]
            weight = duration / seconds
            for name, effect in encounter_scores.aura_effects(model, scored, scenario, sample, learned).items():
                total = effects.setdefault(name, dict(spell_id=effect["spell_id"], threat=0, speed=0, survival=0))
                for key in ("speed", "threat", "survival"):
                    total[key] += weight * effect[key]
            if values is None or values:
                scores = encounter_scores.aura_values(model, scored, inputs, sample) or {}
                # Compare only swaps defined across the entire observed interval.
                if values is None:
                    values = dict.fromkeys(scores, 0)
                values = {k: values[k] + weight * scores[k] for k in values if k in scores}
        row = dict(seconds=seconds, swings=swings, aura_effects=effects)
        if values:
            row["auras"] = values
        result[count] = row
    return result


def encounter_inputs(group, consts):
    """FIGHT inputs measured from a group's native pulls, the keys left unmeasured, and (start mana, length)
    samples. N_MOBS is the rounded mean attacker count, at least 1."""
    native = [p for _, p in group]
    measured = fe.log_values(native, consts, {})
    values = {k: measured.get(k) for k in ("MOB_LVL", "MOB_SPEED", "MOB_RAW_HIT", "PHYS_SHARE", "MOB_ARMOR", "BEHIND",
                                            "CONS_UPTIME", "OUT5_FRAC", "MAG_FIRE", "MAG_NATURE", "MAG_FROST",
                                            "MAG_SHADOW", "MAG_ARCANE")}
    values["CONST_DPS"] = measured["CONST_DPS_self"]
    values["MURLOC_SHARE"] = measured.get("MURLOC_SHARE", 0.)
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


def kit_values(equipped, weights, detailed_levels=None):
    """{slot: {value, enchant}}: the kit's worth on each worn slot that can take it, net of the enchant there, with
    the enchant ID it replaces (the addon uses the value only while that enchant is still on). Slots already with
    the kit, a low or unreadable item level, or an enchant the export couldn't read are left out."""
    out = {}
    worn = {r.get("slot"): r for r in equipped}
    levels = detailed_levels or {}
    for slot in KIT["slots"]:
        r = worn.get(slot)
        if not r or enchant_id(r.get("link")) == KIT["enchant"]:
            continue
        level = fe.saved_num(levels.get(slot, r.get("item_level")))
        if level is None or not math.isfinite(level) or level < KIT["item_level"]:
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


def blessing_swaps(snap, data):
    """Stat changes from the exported self buffs to each learned blessing and to none."""
    buffs = data.get("buffs") or {}
    mult = (buffs.get("summary") or {}).get("stat_mult_now")
    if not mult or mult <= 0:
        return {}
    names = ("Strength", "Agility", "Stamina", "Intellect", "Spirit")
    base = {}
    removed = [b.get("effects") or {} for b in buffs.get("removed", [])]
    for i, (key, name) in enumerate(zip(("str", "agi", "sta", "int", "spi"), names)):
        now = fe.unit_stat(snap.get("stats") or {}, i)
        if now is None:
            return {}
        base[name] = now / mult - sum(e.get(key, 0) + e.get("all_stats", 0) for e in removed)
        if base[name] <= 0:
            return {}
    off = {}
    for buff in buffs.get("kept", []):
        name = buff["name"].removeprefix("Greater ")
        effects = buff.get("effects") or {}
        if name == "Blessing of Kings":
            if not effects.get("stat_mult"):
                return {}
            off.update({k: v * (1 - effects["stat_mult"]) for k, v in base.items()})
        elif name in ("Blessing of Might", "Blessing of Wisdom"):
            key, stat = ("ap", "Attack power") if name.endswith("Might") else ("mp5", "MP5")
            if not effects.get(key):
                return {}
            off[stat] = -effects[key]
        elif effects.get("stat_mult"):
            return {}
    swaps = {"off": (None, off)}
    book = fe.spellbook(snap)
    for name, pattern in (("Blessing of Kings", r"stats by (\d+)%"),
                          ("Blessing of Might", r"attack power by (\d+)"),
                          ("Blessing of Wisdom", r"(\d+) mana every 5")):
        spell = book.get(name)
        if not spell or not spell.get("spell_id"):
            continue
        match = re.search(pattern, fe.spell_text(spell), re.I)
        if not match:
            continue
        points = int(match[1])
        change = dict(off)
        if name == "Blessing of Kings":
            for stat, value in base.items():
                change[stat] = change.get(stat, 0) + value * points / 100
        else:
            stat = "Attack power" if name.endswith("Might") else "MP5"
            change[stat] = change.get(stat, 0) + points
        swaps[name] = spell["spell_id"], change
    return swaps if len(swaps) > 1 else {}


def learned_auras(snap):
    """{aura name: (spell ID, stat, points)} for the learned auras the gear model values: Devotion Aura as armor, a
    resistance aura the model scores as that resistance, and Retribution Aura as one point. The points come from the
    spell's tooltip."""
    result = {}
    for name, spell in fe.spellbook(snap).items():
        if not spell.get("spell_id") or not name.endswith(" Aura"):
            continue
        if name == "Retribution Aura":
            stat, points = name, 1
        elif name == "Devotion Aura" or name.endswith(" Resistance Aura"):
            stat = "Armor" if name == "Devotion Aura" else name.split()[0] + " resistance"
            if stat != "Armor" and stat not in encounter_scores.RES_AURA_STATS:
                continue
            match = re.search(r"(\d+) additional|(?:armor|resistance) by (\d+)", fe.spell_text(spell))
            if not match:
                continue
            points = int(match[1] or match[2])
        else:
            continue
        result[name] = spell["spell_id"], stat, points
    return result


def boss_swings(sessions, level):
    """Match the named encounter, zone and add classification across runs."""
    import enemy_profiles
    import rotation_cumulative
    groups = collections.defaultdict(list)
    for weight, row in rotation_cumulative.weigh(sessions or {}, level):
        if rotation_cumulative.band_of(row) == "Single boss" and not row.get("projected"):
            label = boss_label(row["profile"], row.get("boss_exclusion"))
            groups[row.get("zone"), label].append((weight, row))
    return {key: enemy_profiles.swing_mix(rows) for key, rows in groups.items()}


def history_enemies(sessions, level):
    """Per pack size, the enemy and attacker count that all dungeon pulls in the history give for this level
    (pipeline/rotation_cumulative.py), with the sample behind it. The export's own pulls can be two outdoor fights
    or enemies far from the level, and the scores would follow them."""
    import ability_formulas
    import rotation_cumulative
    out = {}
    for band, summary in rotation_cumulative.summarize(rotation_cumulative.weigh(sessions or {}, level), level).items():
        enemy = summary["fight"]
        if band in PACKS and summary["shapes"] and None not in enemy.values():
            out[band] = dict(fight=dict(enemy, N_MOBS=summary["mobs"], MOB_ARMOR=ability_formulas.mob_armor(enemy["MOB_LVL"])),
                             samples=[(shape["start"], shape["seconds"]) for shape in summary["shapes"]],
                             pulls=summary["pulls"], weight=round(summary["weight"], 1))
    return out


def selected_loadouts(profiles):
    """Index the exact item variants needed by winning sets, even without a legal single swap."""
    import gear_sets
    index = {}
    for profile in profiles:
        gear = profile.get("gear") or {}
        for goal, pieces in gear.pop("selected", {}).items():
            choice = gear["objectives"][goal]
            line = f"{profile['label']}, {goal} set"
            if len(choice["slots"]) > 1:
                line += f" ({len(choice['slots'])} swaps)"
            if goal == "mana" and "ending_mana_change" in choice:
                line += ", ending mana " + gear_sets.mana_change(choice["ending_mana_change"])
            if "survival_pct" in choice:
                line += f", time to death {choice['survival_pct']:+.1f}%"
            elif choice.get("covered_pulls"):
                line += f", no net damage on {choice['covered_pulls']} pulls"
            else:
                line += ", survival unavailable"
            line += f", threat {choice['threat_pct']:+.1f}%"
            if not gear["exact"]:
                line += " (limited search)"
            for link, name in pieces:
                entry = index.setdefault(item_key(link), dict(name=name, goals=[], details=[]))
                if goal not in entry["goals"]:
                    entry["goals"].append(goal)
                if line not in entry["details"]:
                    entry["details"].append(line)
    for entry in index.values():
        entry["summary"] = "In saved gear sets for " + ", ".join(entry.pop("goals"))
    return index


def build(data, db, consts, paths=None, formulas=False, extra_bags=(), adjust_fight=None, *, overlaps=None,
          recordings=None, sessions=None, block_samples=None, event_fixes=None, inventory=None):
    """Score equipped and bag items, including optional hypothetical extra_bags (pipeline/prescore_items.py).

    adjust_fight is a function that takes an encounter's measured FIGHT inputs and returns the ones to score with
    (pipeline/gear_plan.py scores against stronger enemies this way). recordings holds matched pulls and their
    timelines when the caller also needs a seal report. sessions is the dungeon history: with it, each pack
    profile is scored against the enemy of all recorded dungeon pulls near the level, not the export's own.
    event_fixes holds, per pack band, the event simulation's survival and threat less the rate model's per point
    of each stat (gear_comparison.pack_inputs); a band that has them takes them in place of the sampled blocks.
    """
    check_resistances(data)
    snap, records, talents = saved_character(data, db, consts)
    if inventory is not None:
        # Keep hypothetical items out of copy counts and the inventory report.
        inventory.update({k: records.get(k) for k in ("bags", "bank", "bank_date", "bags_scanned")})
    if extra_bags:
        hypothetical = [dict(r, _hypothetical=True) for r in extra_bags]
        records = {**records, "bags": [*records["bags"], *hypothetical]}
    # Known effects need a full swap even when the linked item has no base stats.
    # Keep these separate from inventory recommendations and exact variant scores.
    previews = []
    if records["slots"].get("INVTYPE_TRINKET"):
        for item_id, text in ((273840, model_modes.EYE_LINE),
                              (280766, "Use: Reach into the bag and hope for the best. (10 Min Cooldown)")):
            preview = dict(item_id=item_id, equip_loc="INVTYPE_TRINKET", usable=True, stats={}, enchant={},
                           name=str(item_id), _hypothetical=True, _preview=text,
                           equip_limit=dict(group=None, count=1), unscored=[])
            if item_id == 273840:
                preview["unscored"] = [text]
            elif item_id in consts.get("use_effects", {}):
                preview["use_effect"] = dict(consts["use_effects"][item_id])
            else:
                continue
            previews.append(preview)
        import defense_calibration
        defense_calibration.satchel({"bags": previews}, data.get("defense_calibration", {}))
        defense_calibration.item_procs({"bags": previews}, data.get("defense_calibration", {}))
    data = {**data, "items": {**records, "bags": [*records["bags"], *previews]}}
    preview_scores = {}
    if recordings is None:
        observations, traces = match_recordings(data, consts, paths), {}
    else:
        observations, traces = recordings
    zone, groups = gear_groups(observations, pooled_zone(data))
    mixed_labels = {label for label, _ in groups
                    if label.endswith(" with adds") or label in ("2-4 attackers", "5+ attackers")}
    if recordings is None and any(p.get("attackers") for label, group in groups
                                  if label in mixed_labels for _, p in group):
        traces = rotation_observations.extract_timelines(observations, consts, paths)
    resolve = (data.get("checks") or {}).get("kroldok_resolve") or {}
    if resolve.get("healing_per_block") and zone not in (resolve.get("by_zone") or {}):
        raise ValueError("Krol'dok healing calibration belongs to a different zone")
    model = fe.load_model()
    equipped = {}
    for r in records["equipped"]:
        if r["slot"] in (4, 19):
            continue
        simple = (bool(r["stats"]) and not any(r.get(k) for k in ("unscored", "set_id", "set_name", "weapon", "temp_enchants", "use_effect", "effects"))
                  and r["equip_loc"] not in ("INVTYPE_SHIELD", "INVTYPE_HOLDABLE"))
        equipped[r["slot"]] = dict(key=item_key(r["link"]), name=r["name"], stats=model_modes.with_enchant(r), simple=simple)
    profiles, items, omitted, sets = [], {}, {}, []
    learned = learned_auras(snap)
    blessings = blessing_swaps(snap, data)
    book = fe.spellbook(snap)
    costs_by_log = confirmed_costs(traces, book) if mixed_labels else {}
    blessing_costs = {name: fe.saved_num(fe.mana_cost(book[name])) or 0 for name in blessings if name != "off"}
    # The prep list checks GetDetailedItemLevelInfo. Only the snapshot retains
    # that reading. Use the base level only when the detailed field is absent.
    detailed_levels = {r["slot"]: r["detailed_ilvl"] for r in fe.as_list(snap.get("equipped"))
                       if isinstance(r, dict) and r.get("slot") in KIT["slots"] and "detailed_ilvl" in r}
    enemies = history_enemies(sessions, fe.level_of(snap))
    boss_mixes = boss_swings(sessions, fe.level_of(snap))
    review_samples = {}
    for label, group in groups:
        fight, fallback, samples = encounter_inputs(group, consts)
        mix = boss_mixes.get((group[0][1].get("zone"), label))
        if mix:
            fight["swing_mix"] = mix
        activity, windows = attacker_activity(group, traces, costs_by_log) if label in mixed_labels else (None, {})
        if activity:
            apply_overlap(fight, activity)
            if overlaps is not None:
                overlaps[label] = activity
        history = enemies.get(label)
        if history:
            fight = {**fight, **history["fight"]}
            samples = history["samples"]
        if adjust_fight:
            fight = adjust_fight(fight)
        scored = data
        if formulas:  # ability values from game formulas for this encounter's enemy level, not the logs' averages
            from rotation_theory import with_formulas
            state = model_modes.merged(model, data, "buff_independent")[0]
            scored = with_formulas(data, snap, state["CHAR"], fight.get("MOB_LVL") or state["FIGHT"]["MOB_LVL"])
        response, count, *dynamic = (block_samples or {}).get(label, (None, 0))
        fix = (event_fixes or {}).get(label) if history else None
        if history and response:
            scored = dict(scored, _block_response=response)
        if fix:
            # Measured against the rate model with sampled blocks, so they add to them.
            scored = dict(scored, _event_survival=fix[0], _event_threat=fix[1])
        if label == "5+ attackers":
            windows = {n: spans for n, spans in windows.items() if n >= 5}
        phases = add_aura_scores(model, scored, fight, windows, learned) if windows else {}
        effects = encounter_scores.aura_effects(model, scored, fight, samples, learned)
        choices = encounter_scores.blessing_effects(model, scored, fight, samples, blessings, blessing_costs)
        if inventory is not None:
            scored = dict(scored, _compare_copies=True)
            review_samples[label] = (history["pulls"] if history else len(group), len(samples) or 1)
        floored = False
        try:
            try:
                result = encounter_scores.score_profile(model, scored, fight, samples)
            except model.SurvivalRateError:
                # Absorbs and block healing cover every hit. Score with a tenth of the incoming damage getting
                # through, so threat, damage and mana stats keep their value and the profile stays in the table.
                fight = {**fight, "NET_FLOOR": model.FLOOR_SHARE}
                result = encounter_scores.score_profile(model, scored, fight, samples)
                floored = True
        except model.SurvivalRateError as exc:
            omitted[label] = str(exc)
            plan = encounter_scores.score_profile(model, scored, fight, samples, sets_only=True)
            sets.append(dict(label=label, samples=len(group), gear=plan, aura_effects=effects, blessing_effects=choices,
                             add_auras=phases,
                             fight=fight, median_seconds=statistics.median(length for _, length in samples),
                             pulls=[p["index"] for p, _ in group]))
            continue
        lengths = [length for _, length in samples]
        # a resistance whose school didn't hit you in this encounter is worth nothing; the tooltip's estimate needs a
        # weight for every stat it meets, the worn item's included
        weights = {**{name: 0.0 for name in model.RES_STAT.values()}, **result["weights"]}
        survival_weights = result.get("survival_weights")
        if survival_weights is not None:
            survival_weights = {**{name: 0.0 for name in model.RES_STAT.values()}, **survival_weights}
        profiles.append(dict(label=label, gear=result["gear"], samples=len(group), weights=weights, replacements=result["replacements"],
                             **({"survival_weights": survival_weights} if survival_weights is not None else {}),
                             weight_errors=encounter_scores.weight_errors(result["weights"]), weapon_error=encounter_scores.WEAPON_ERROR,
                             add_auras=phases,
                             aura_effects=effects, blessing_effects=choices,
                             fight=fight, fallback=fallback,
                             median_seconds=statistics.median(lengths), pulls=[p["index"] for p, _ in group]))
        if history:
            profiles[-1]["enemy_history"] = dict(pulls=history["pulls"], weight=history["weight"])
            if fix:
                profiles[-1]["enemy_history"]["event_runs"] = __import__("gear_comparison").EVENT_RUNS
            if count:
                profiles[-1]["enemy_history"]["simulated_blocks"] = count
                if dynamic and dynamic[0]:
                    profiles[-1]["enemy_history"]["finite_pulls"] = dynamic[0]
        if floored:
            profiles[-1]["survival_floor"] = model.FLOOR_SHARE
        # ItemScores.lua scores effects on items outside the table with these rates and channel values
        for key in ("effect_rates", "effect_weights"):
            if result.get(key):
                profiles[-1][key] = result[key]
        if result.get("weapon_preview"):
            profiles[-1]["weapon"] = result["weapon_preview"]
        if result["auras"] is not None:         # Missing scores leave the addon to suggest a default for an empty aura slot.
            profiles[-1]["auras"] = result["auras"]
        profiles[-1]["kits"] = kit_values(records["equipped"], weights, detailed_levels)
        for slot, worn in (result.get("worn") or {}).items():
            if slot in equipped:
                equipped[slot].setdefault("scores", {})[len(profiles)] = dict(
                    value=worn["value"], caveats=worn["caveats"],
                    **({"survival": worn["survival"]} if worn.get("survival") is not None else {}),
                    **({"margin": worn["margin"]} if worn.get("margin") is not None else {}),
                    **({"scenarios": worn["scenarios"]} if worn.get("scenarios") else {}))
        for row in result["rows"]:
            r = row["item"]
            if r.get("_preview"):
                entry = preview_scores.setdefault(r["item_id"], dict(text=r["_preview"], scores={}))
            else:
                entry = items.setdefault(item_key(r["link"]), dict(name=r["name"], scores={}))
            existing = entry["scores"].get(len(profiles))
            if not existing or (row["delta"], -row["slot"]) > (existing["delta"], -existing["slot"]):
                entry["scores"][len(profiles)] = dict(delta=row["delta"], slot=row["slot"], caveats=row["caveats"],
                                                      **({"margin": row["margin"]} if row.get("margin") is not None else {}),
                                                      **({"survival": row["survival"]} if row.get("survival") is not None else {}),
                                                      **({"scenarios": row["scenarios"]} if row.get("scenarios") else {}))
    if not profiles and not sets:
        raise ValueError("No encounter has an inventory comparison")
    bank = db.get("bank") if isinstance(db.get("bank"), dict) else {}
    extra = dict(bank_time=bank["time"]) if isinstance(bank.get("time"), (int, float)) else {}
    extra["previews"] = preview_scores
    if inventory is not None:
        inventory["copies"] = []
        for profile in profiles + sets:
            label, plan = profile["label"], profile["gear"]
            pulls, samples = review_samples[label]
            inventory["copies"].extend(dict(row, label=label, pulls=pulls, samples=samples, exact=plan["exact"])
                                       for row in plan.pop("copies", []))
    selections = selected_loadouts(profiles + sets)
    if selections:
        extra["loadouts"] = selections
    rates, _ = fe.ratings_table(snap, consts)
    extra["ratings"] = {token: dict(stat=spec["stat"], per=rates[spec["rating"]])
                        for token, spec in consts["item_stats"].items()
                        if isinstance(spec, dict) and (rates.get(spec["rating"]) or 0) > 0}
    if consts.get("struck_cooldowns"):
        extra["struck_cooldowns"] = {int(k): v for k, v in consts["struck_cooldowns"].items()}
    # ItemScores.lua's rates for procs without a number: each item's known Forever rate, else the defaults
    extra["effect_defaults"] = dict(item_effects.DEFAULTS, default_rate_sd=item_effects.RATE_SD["default"])
    extra["proc_rates"] = item_effects.addon_rates()
    return dict(**extra, schema=1, character_guid=snap["header"]["guid"], level=fe.level_of(snap), snapshot_id=snap["id"],
                zone=zone, combat_levels=data["selection"]["pull_levels"], equipped=equipped, talents=talents,
                profiles=profiles, items=items, omitted=omitted, extra_sets=sets, slots=records["slots"], item_stats={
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


def scenario_totals(row, base):
    """Each scenario adds one adjustment to the unrounded value for this slot."""
    return "".join(f"; total {x['label']} {base + x['value']:+.2f}" for x in row.get("scenarios") or [])


def report(cache, overlaps=None, inventory=None):
    """Markdown report of a score table: encounter profiles, worn item values and upgrade deltas in Stamina."""
    profiles = cache["profiles"]
    rows = ["# Encounter gear scores", "",
            f"Level {cache['level']}, snapshot #{cache['snapshot_id']}. {cache['zone']} combat at level "
            + ", ".join(map(str, cache["combat_levels"])) + ". Positive values favor the item, in Stamina equivalents.",
            "", "| Encounter | Export pulls | Modeled attackers | Median duration |", "|---|---:|---:|---:|"]
    for p in profiles + cache.get("extra_sets", []):
        if not p.get("fight") or p.get("median_seconds") is None:
            continue
        rows.append(f"| {p['label']} | {p['samples']} | {p['fight']['N_MOBS']} | {p['median_seconds']:.1f} s |")
    if overlaps:
        rows += ["", "Pack labels count distinct attackers per pull. For the groups below, gear scores use the "
                 "average number active over the full pull, rounded to at least one. Activity runs from first "
                 "contact to death or last contact.", ""]
        for label, span in overlaps.items():
            rows.append(f"- {label} averaged {span['mean']:.2f} active attackers and peaked at {span['peak']}. "
                        f"Multiple attackers were active for {span['multi_seconds']:.1f} of {span['seconds']:.1f} seconds.")
    if any(p["label"].endswith((" with adds", " (other pulls)")) for p in profiles + cache.get("extra_sets", [])):
        rows += ["", "A plain boss name covers single-boss kills. With adds means multiple attackers "
                 "in a confirmed boss kill. Other pulls include incomplete encounters and mismatched "
                 "kill and pull times."]
    timed = [p for p in profiles + cache.get("extra_sets", []) if p.get("add_auras")]
    if timed:
        rows += ["", "Aura scores weight each interval by duration. Starting mana uses the latest reading "
                 "within one second of the interval start, or pull-opening mana if unavailable.", ""]
    for p in timed:
        timing = " before the kill" if p["label"].endswith(" with adds") else ""
        for count, window in sorted(p.get("add_auras", {}).items()):
            rows.append(f"- {p['label']}, {count} active{timing}. Aura estimates use "
                        f"{window['seconds']:.1f} seconds and {window['swings']} incoming swings.")
    for p in profiles:
        if p["fallback"]:
            rows.append("")
            rows.append(f"Pooled inputs used for {p['label']}: {', '.join(p['fallback'])}.")
    for p in profiles:
        mix = p.get("fight", {}).get("swing_mix")
        if mix:
            shares = ", ".join(f"{s.title()} {v:.1%}" for s, v in mix["damage"].items())
            unit = "pull" if mix["pulls"] == 1 else "pulls"
            rows.extend(["", f"{p['label']} had {mix['samples']} swing attempts in {mix['pulls']} recorded {unit}. "
                         f"Physical attacks account for {mix['physical']:.1%} of weighted attempts. "
                         f"Elemental shares of raw swing damage were {shares}. "
                         "Resistance uses the Classic estimate."])
        if p.get("enemy_history"):
            f, h = p["fight"], p["enemy_history"]
            rows.extend(["", f"{p['label']}: enemy from {h['pulls']} dungeon pulls in the history (weight {h['weight']:g}), "
                             f"level {f['MOB_LVL']:g}, {f['MOB_RAW_HIT']:g} per swing before "
                             f"armor, {f['N_MOBS']} alive on average, one swing per {f['MOB_SPEED']:.2f} s each."])
            rows.append("Starting mana and duration use the cumulative rotation sample. The table counts export pulls.")
            if h.get("event_runs"):
                rows.append(f"Survival and threat per stat follow the event simulation of these pulls "
                            f"({h['event_runs']} paired runs per shape).")
            if h.get("simulated_blocks"):
                rows.append(f"Block damage and Retribution Aura use {h['simulated_blocks']:,} simulated blocks.")
                if h.get("finite_pulls"):
                    rows.append(f"The simulation sampled {h['finite_pulls']} pulls with verified enemy death times.")
    for p in profiles:
        if p.get("survival_floor"):
            rows.extend(["", f"{p['label']}: absorbs and block healing cover the modeled incoming damage. Scored with "
                             f"{p['survival_floor']:.0%} of it getting through, so its survival weights are a lower "
                             "bound and threat, damage and mana set the order."])
    for name, reason in cache["omitted"].items():
        rows.extend(["", f"No survival weights available for {name}. {reason}"])
    if inventory:
        rows.extend(inventory_review.lines(cache, inventory, item_key))
    loadouts = [p for p in profiles if p.get("gear")] + cache.get("extra_sets", [])
    if any(p.get("blessing_effects") for p in loadouts):
        rows += ["", "## Learned blessing effects", "",
                 "Mean changes from no blessing at the same starting mana percentage. Each pull starts after "
                 "buffing. Ending mana includes changes in the size of the mana pool and spell spending.", "",
                 "| Encounter | Blessing | Threat/s | Damage/s | Ending mana |", "|---|---|---:|---:|---:|"]
        for p in loadouts:
            for name, effect in sorted(p.get("blessing_effects", {}).items()):
                mana = f"{effect['sustain']:+.1f}" if "sustain" in effect else "Unknown"
                rows.append(f"| {p['label']} | {name} | {effect['threat']:+.2f} | {effect['speed']:+.2f} | {mana} |")
    fresh = [(p["label"], name, effect["fresh"]) for p in loadouts
             for name, effect in sorted(p.get("blessing_effects", {}).items()) if "fresh" in effect]
    if fresh:
        rows += ["", "### Casting a missing blessing before combat", "",
                 "Each option starts with the same amount of mana before casting. The model pays the spellbook "
                 "cost without adding mana for extra capacity or waiting for recovery. Changes are relative to "
                 "no blessing. Every option must be affordable on every sampled pull.", "",
                 "| Encounter | Blessing | Cost | Threat/s | Damage/s | Ending mana |", "|---|---|---:|---:|---:|---:|"]
        for label, name, effect in fresh:
            rows.append(f"| {label} | {name} | {effect['cost']:g} | {effect['threat']:+.2f} | "
                        f"{effect['speed']:+.2f} | {effect['sustain']:+.1f} |")
    if any(p.get("aura_effects") for p in loadouts):
        rows += ["", "## Learned aura effects", "",
                 "Mean modeled change from no aura for the player. Prevention counts only remaining damage after healing and absorbs.",
                 "", "| Encounter | Aura | Threat/s | Damage/s | Damage prevented/s |", "|---|---|---:|---:|---:|"]
        for p in loadouts:
            for name, effect in sorted(p.get("aura_effects", {}).items()):
                rows.append(f"| {p['label']} | {name} | {effect['threat']:+.2f} | {effect['speed']:+.2f} | {effect['survival']:.2f} |")
    if loadouts:
        rows += ["", "## Best gear sets", "", "Changes from equipped gear on land. Mana maximizes ending mana "
                 "while retaining at least 95% of equipped threat on average. Bank locations are from the last scan."]
        for p in loadouts:
            plan = p["gear"]
            search = "exhaustive" if plan.get("exact") else "limited search"
            rows.extend(["", f"### {p['label']}", "", f"{plan['tested']} alternatives scored ({search})."])
            for goal, choice in plan.get("objectives", {"balanced": plan}).items():
                rows.extend(["", f"#### {goal.title()}", ""])
                rows.extend("- " + line for line in choice["lines"])
    if cache.get("loadouts"):
        rows += ["", "## Items used in recommended sets", "",
                 "Each comparison covers the entire set. A piece can lose as a single swap and help in combination.",
                 "", "| Item | Set and change from equipped gear |", "|---|---|"]
        for entry in sorted(cache["loadouts"].values(), key=lambda item: item["name"]):
            for line in entry["details"]:
                rows.append(f"| {entry['name']} | {line} |")
    if not profiles:
        return "\n".join(rows) + "\n"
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
        cells = [f"{sc[i]['value']:.2f}" + scenario_totals(sc[i], sc[i]["value"])
                 if i in sc else "Unavailable" for i in range(1, len(profiles) + 1)]
        notes = {}
        for i in sorted(sc):
            for n in sc[i]["caveats"]:
                notes.setdefault(n, []).append(profiles[i - 1]["label"])
        notes = [n if len(at) == len(sc) else f"{n} ({', '.join(at)})" for n, at in notes.items()]
        rows.append("| " + " | ".join([str(slot), e["name"], *cells, ". ".join(notes) or "—"]) + " |")
    rows += ["", "## Gear swaps", "", "Each value compares the item to the worn item in parentheses. "
             "Conditional totals include the base score for that same swap.", "",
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
            within = " ±{:.2f}, within error".format(s["margin"]) if abs(s["delta"]) <= s.get("margin", 0) else ""
            cells.append(f"{s['delta']:+.2f}{within} ({old['name'] if old else 'empty slot'})"
                         + scenario_totals(s, s["delta"]))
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


def history_argument(parser):
    parser.add_argument("--history", type=Path, default=ROOT / "inputs" / "auto" / "dungeon-history.json",
                        help="Dungeon history whose pulls supply each pack profile's enemy")


def measurement_key(data, guid, sessions, corrections=True, installed=None):
    """Fingerprint one export and its level-weighted history, including enemy kind estimates, and the installed
    orders the rotation comparison starts from."""
    digest = hashlib.sha256()
    orders = sorted((band, [list(order), bool(reserve)]) for band, (order, reserve) in (installed or {}).items())
    for part in (data, corrections, guid, *sessions.items(), orders):
        digest.update(json.dumps(part, separators=(",", ":")).encode())
    return digest.hexdigest()


def read_measurements(path, key):
    if path and path.is_file():
        saved = json.loads(path.read_text(encoding="utf8"))
        if key and saved.get("key") == key:
            return saved["measurements"]
    return None


def saved_installed(path):
    """The installed orders the measurements file was made with ({} when none), for measurement_key."""
    try:
        saved = json.loads(path.read_text(encoding="utf8")) if path and path.is_file() else {}
    except (OSError, ValueError):
        return {}
    return {band: (tuple(order), bool(reserve)) for band, (order, reserve) in (saved.get("installed") or {}).items()}


def gear_inputs(data, db, consts, path, *, corrections=True, read=None, write=None):
    """Use the same cumulative enemy and simulation in each gear report.

    The refresh can pass measurements between processes in its private temporary directory.
    Verify the export and the marked history before using them, including on a fallback attempt.
    """
    import rotation_cumulative
    sessions = rotation_cumulative.planning_sessions(path, consts["character"]["guid"])
    if not sessions or not history_enemies(sessions, data["snapshot"]["level"]):
        return dict(sessions=sessions)
    import gear_comparison
    import live_encounters
    # The table the last refresh built, which the game shows: its pack orders stay unless the comparison
    # finds a better one on both trial batches (live_encounters.incumbent).
    installed = live_encounters.installed_orders(path.with_name("RotationData.lua")) if path else {}
    key = measurement_key(data, consts["character"]["guid"], sessions, corrections, installed) if read or write else None
    evidence = read_measurements(read, key)
    if evidence is None:
        ch = gear_comparison.rt.Character(data, db, consts)
        evidence = gear_comparison.pack_measurements(ch, sessions, corrections, installed)
    if write:
        write_atomic(write, json.dumps(dict(key=key, installed={b: [list(o), r] for b, (o, r) in installed.items()},
                                            measurements=evidence), allow_nan=False))
    model = fe.load_model()
    blocks = {}
    for band, row in evidence["blocks"].items():
        measured = row["measured"]
        blocks[band] = model.block_response(**measured), len(measured["samples"]), row["pulls"]
    return dict(sessions=sessions, block_samples=blocks, event_fixes=evidence["fixes"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Single-zone fpl_export.py model JSON")
    parser.add_argument("--sv", type=Path, help="Override the export's SavedVariables path")
    parser.add_argument("--logs", nargs="+", help="Override native log discovery")
    parser.add_argument("--out", type=Path, default=ROOT / "inputs" / "ItemScoreData.lua")
    parser.add_argument("--report", type=Path, help="Also write a readable swap comparison")
    parser.add_argument("--rate-only", action="store_true",
                        help="Score pack bands with the rate model alone, without the event simulation's corrections")
    history_argument(parser)
    parser.add_argument("--write-measurements", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fe.load_constants()
        db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        overlaps = {}
        recordings = None
        if args.report:
            pairs = match_recordings(data, consts, args.logs)
            traces = rotation_observations.extract_timelines(pairs, consts, args.logs)
            recordings = pairs, traces
        inputs = gear_inputs(data, db, consts, args.history, corrections=not args.rate_only,
                             write=args.write_measurements)
        inventory = {}
        cache = build(data, db, consts, args.logs, args.formulas, overlaps=overlaps, recordings=recordings, inventory=inventory,
                      **inputs)
        notes = inventory_review.contribution_text(cache, inventory, item_key)
        payload = lua(gear_payload.for_addon(cache, notes))
        write_atomic(args.out, "-- Generated locally by pipeline/build_item_scores.py\nFPLGearScores = " + payload + "\n")
        if args.report:
            import seal_planner
            plan = seal_planner.build(data, db, consts, pairs, traces)
            extra = seal_planner.gear_lines((plan or {}).get("gear"))
            write_atomic(args.report, report(cache, overlaps, inventory) + "\n".join(extra) + "\n")
    except (ValueError, fe.Stop, OSError) as exc:
        parser.exit(2, f"Cannot build item scores: {exc}\n")
    print(f"{cache['zone']}: {len(cache['profiles'])} encounter profiles, {len(cache['items'])} scored items -> {args.out}")
    for name, reason in cache["omitted"].items():
        print(f"No survival weights available for {name}. {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
