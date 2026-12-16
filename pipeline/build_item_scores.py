"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import sys

import yaml

import _paths  # noqa: F401  (model/ on the import path)
import encounter_scores
import enchants
import fpl_build
import fpl_common
import fpl_items
import fpl_sv
import weight_error_file
from fpl_logs import boss_names, boss_sample_exclusion
import gear_payload
import inventory_review
import biomes
import candidate_items
import item_effects
import line_values
import mana_order
from generated import lua, write_atomic
from recordings import encounter_groups, encounter_inputs, item_key, match_recordings, pooled_zone, saved_character
from rotation_cumulative import PACKS
import model_modes
import rotation_observations

ROOT = Path(fpl_common.REPO)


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
    learned = {spell["spell_id"]: fpl_sv.saved_num(fpl_items.mana_cost(spell))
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


def check_resistances(data):
    """An export from before resistances were read has no CHAR RES_<S>: scores would take its resistance as 0."""
    char = (data.get("CHAR") or {}).get("buff_independent") or {}
    if not any(k.startswith("RES_") for k in char):
        raise ValueError("This export has no resistances (it is from an older fpl_export): export it again")


# Mystic Thick Armor Kit (item 252462, enchant 8489): +5 spell power and +32 armor on chest, legs, hands or feet of
# item level 25 or more. The addon's prep list names each slot without it; its value comes from here.
KIT = dict(enchant=8489, slots=(5, 7, 10, 8), item_level=25, stats={"Spell power": 5, "Armor": 32})


enchant_id = enchants.enchant_id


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
        level = fpl_sv.saved_num(levels.get(slot, r.get("item_level")))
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


def equipped_entries(worn):
    """{slot: {key, name, stats, simple, enchant}} for the addon: each worn item's stats without its enchant, whether
    its value is its stats alone (simple: no effects, set, weapon or off-hand frill), and its enchant's key in the
    table's enchants (an enchant ID, else the enchant's name). Shirt and tabard are left out."""
    out = {}
    for raw in worn:
        if raw["slot"] in (4, 19):
            continue
        r = enchants.base_item(raw)
        keys = ("unscored", "set_id", "set_name", "weapon", "temp_enchants", "use_effect", "effects")
        simple = bool(r["stats"]) and not any(r.get(k) for k in keys) and r["equip_loc"] != "INVTYPE_HOLDABLE"
        out[r["slot"]] = dict(key=item_key(r["link"]), name=r["name"], stats=dict(r["stats"]), simple=simple,
                              **({"enchant": r["enchant_part"]["key"]} if r.get("enchant_part") else {}))
    return out


def add_enchants(profile, scored, info):
    """Put one profile's enchant values (enchant_values.values) in the profile and each enchant's name, slots and
    worn place in info, keyed like equipped_entries' enchant field."""
    profile["enchants"] = {}
    for key, e in scored.items():
        profile["enchants"][key] = {k: e[k] for k in ("value", "survival", "margin", "scenarios") if k in e}
        info.setdefault(key, {k: e[k] for k in ("name", "slots", "slot", "item") if e.get(k) is not None})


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
        now = fpl_sv.unit_stat(snap.get("stats") or {}, i)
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
    book = fpl_items.spellbook(snap)
    for name, pattern in (("Blessing of Kings", r"stats by (\d+)%"),
                          ("Blessing of Might", r"attack power by (\d+)"),
                          ("Blessing of Wisdom", r"(\d+) mana every 5")):
        spell = book.get(name)
        if not spell or not spell.get("spell_id"):
            continue
        match = re.search(pattern, fpl_items.spell_text(spell), re.I)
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
    for name, spell in fpl_items.spellbook(snap).items():
        if not spell.get("spell_id") or not name.endswith(" Aura"):
            continue
        if name == "Retribution Aura":
            stat, points = name, 1
        elif name == "Devotion Aura" or name.endswith(" Resistance Aura"):
            stat = "Armor" if name == "Devotion Aura" else name.split()[0] + " resistance"
            if stat != "Armor" and stat not in encounter_scores.RES_AURA_STATS:
                continue
            match = re.search(r"(\d+) additional|(?:armor|resistance) by (\d+)", fpl_items.spell_text(spell))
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


def trinket_previews(records, consts, data):
    """Hypothetical bag entries for two trinkets whose effect is scored even without base stats: item 273840
    (model_modes.EYE_LINE) and item 280766 when constants.yaml lists its use effect."""
    previews = []
    # Known effects need a full swap even when the linked item has no base stats.
    # Keep these separate from inventory recommendations and exact variant scores.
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
    return previews


def _scored_items(data, records, consts, extra_bags, inventory):
    """(records, data) with the hypothetical extra_bags and trinket previews in the bags and the enchant
    catalogue added. inventory, when given, gets the real bags and bank first."""
    if inventory is not None:
        # Keep hypothetical items out of copy counts and the inventory report.
        inventory.update({k: records.get(k) for k in ("bags", "bank", "bank_date", "bags_scanned")})
    if extra_bags:
        hypothetical = [dict(r, _hypothetical=True) for r in extra_bags]
        records = {**records, "bags": [*records["bags"], *hypothetical]}
    previews = trinket_previews(records, consts, data)
    data = {**data, "items": {**records, "bags": [*records["bags"], *previews]},
            "enchant_catalog": enchants.catalog_records()}
    return records, data


def _kit_levels(snap):
    # The prep list checks GetDetailedItemLevelInfo. Only the snapshot retains
    # that reading. Use the base level only when the detailed field is absent.
    return {r["slot"]: r["detailed_ilvl"] for r in fpl_sv.as_list(snap.get("equipped"))
            if isinstance(r, dict) and r.get("slot") in KIT["slots"] and "detailed_ilvl" in r}


def _complete_groups(groups, enemies):
    """Keep cumulative pack profiles even when the latest export had no pulls of that size."""
    seen = {label for label, _ in groups}
    return [*groups, *((band, []) for band in PACKS if band in enemies and band not in seen)]


def _profile_fight(label, group, consts, boss_mixes, activity, history, adjust_fight, zone=""):
    """(fight, fallback, samples) for one profile: the group's measured inputs with the boss swing mix, the
    attackers' overlap, the dungeon history's enemy and adjust_fight applied."""
    if not group:
        # No casts or damage school sample for this zone and size. It is a trash profile even in a boss run.
        fight = dict(history["fight"], ZONE=zone, BOSS_PROFILE=0.0)
        return (adjust_fight(fight) if adjust_fight else fight), [], history["samples"]
    fight, fallback, samples = encounter_inputs(group, consts, label)
    mix = boss_mixes.get((group[0][1].get("zone"), label))
    if mix:
        fight["swing_mix"] = mix
    if activity:
        apply_overlap(fight, activity)
    if history:
        fight = {**fight, **history["fight"]}
        samples = history["samples"]
    if adjust_fight:
        fight = adjust_fight(fight)
    return fight, fallback, samples


def _scored_data(data, model, snap, fight, formulas, response, fix):
    """The export as one profile scores it: ability values from game formulas at the encounter's enemy level when
    formulas is set (not the logs' averages), the event simulation's block response and fix when given."""
    scored = data
    if formulas:
        from rotation_theory import with_formulas
        state = model_modes.merged(model, data, "buff_independent")[0]
        scored = with_formulas(data, snap, state["CHAR"], fight.get("MOB_LVL") or state["FIGHT"]["MOB_LVL"])
    if response:
        scored = dict(scored, _block_response=response)
    if fix:
        # Measured against the rate model with sampled blocks, so they add to them.
        scored = dict(scored, _event_survival=fix[0], _event_threat=fix[1])
    return scored


def _survival_weights(model, result):
    """{"survival_weights": ...} with every resistance present, or {} when the result has none."""
    survival_weights = result.get("survival_weights")
    if survival_weights is None:
        return {}
    return {"survival_weights": {**{name: 0.0 for name in model.RES_STAT.values()}, **survival_weights}}


def _score_with_floor(model, scored, fight, samples, errors_table):
    """(result, fight, floored) of encounter_scores.score_profile. When absorbs and block healing cover every hit
    it scores again with model.FLOOR_SHARE of the incoming damage getting through, so threat, damage and mana
    stats keep their value and the profile stays in the table. Raises model.SurvivalRateError if that fails too."""
    try:
        return encounter_scores.score_profile(model, scored, fight, samples, errors_table=errors_table), fight, False
    except model.SurvivalRateError:
        fight = {**fight, "NET_FLOOR": model.FLOOR_SHARE}
        return encounter_scores.score_profile(model, scored, fight, samples, errors_table=errors_table), fight, True


def _enemy_history(history, fix, count, dynamic):
    """The profile's enemy_history entry: dungeon pulls and weight, event runs and simulated blocks when used."""
    entry = dict(pulls=history["pulls"], weight=history["weight"])
    if fix:
        entry["event_runs"] = __import__("gear_comparison").EVENT_RUNS
    if count:
        entry["simulated_blocks"] = count
        if dynamic and dynamic[0]:
            entry["finite_pulls"] = dynamic[0]
    return entry


def _result_extras(profile, result):
    """Copy the score result's effect rates, line values, weapon preview and aura scores into the profile."""
    # ItemScores.lua scores effects on items outside the table with these rates, channel and line values
    for key in ("effect_rates", "effect_weights", "line_values"):
        if result.get(key):
            profile[key] = result[key]
    if result.get("weapon_preview"):
        profile["weapon"] = result["weapon_preview"]
    if result["auras"] is not None:         # Missing scores leave the addon to suggest a default for an empty aura slot.
        profile["auras"] = result["auras"]


def _record_scores(result, index, equipped, items, preview_scores):
    """Add profile number index's scores of worn items, bag items and trinket previews from result."""
    for slot, worn in (result.get("worn") or {}).items():
        if slot in equipped:
            equipped[slot].setdefault("scores", {})[index] = dict(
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
        existing = entry["scores"].get(index)
        if not existing or (row["delta"], -row["slot"]) > (existing["delta"], -existing["slot"]):
            entry["scores"][index] = dict(delta=row["delta"], slot=row["slot"], caveats=row["caveats"],
                                          **({"margin": row["margin"]} if row.get("margin") is not None else {}),
                                          **({"survival": row["survival"]} if row.get("survival") is not None else {}),
                                          **({"scenarios": row["scenarios"]} if row.get("scenarios") else {}))


def _extras(db, snap, consts, profiles, sets, inventory, review_samples, previews, enchant_info):
    """The table's fields beside the profiles: bank time, trinket previews, enchants, copies for the inventory
    report, loadouts, ratings, struck cooldowns, proc rates and line reasons."""
    bank = db.get("bank") if isinstance(db.get("bank"), dict) else {}
    extra = dict(bank_time=bank["time"]) if isinstance(bank.get("time"), (int, float)) else {}
    extra.update(previews=previews, enchants=enchant_info)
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
    rates, _ = fpl_items.ratings_table(snap, consts)
    extra["ratings"] = {token: dict(stat=spec["stat"], per=rates[spec["rating"]])
                        for token, spec in consts["item_stats"].items()
                        if isinstance(spec, dict) and (rates.get(spec["rating"]) or 0) > 0}
    if consts.get("struck_cooldowns"):
        extra["struck_cooldowns"] = {int(k): v for k, v in consts["struck_cooldowns"].items()}
    # ItemScores.lua's proc rates and defaults, and why lines of items near your level have no fight value
    extra["effect_defaults"] = dict(item_effects.DEFAULTS, default_rate_sd=item_effects.RATE_SD["default"])
    extra["proc_rates"], extra["line_reasons"] = item_effects.addon_rates(), line_values.line_reasons(fpl_sv.level_of(snap))
    return extra


def _groups(data, consts, paths, recordings):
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
    return zone, groups, mixed_labels, traces


def build(data, db, consts, paths=None, formulas=False, extra_bags=(), adjust_fight=None, *, overlaps=None,
          recordings=None, sessions=None, block_samples=None, event_fixes=None, event_weights=None, inventory=None):
    """Score equipped and bag items, including optional hypothetical extra_bags (pipeline/prescore_items.py).

    adjust_fight is a function that takes an encounter's measured FIGHT inputs and returns the ones to score with
    (pipeline/gear_plan.py scores against stronger enemies this way). recordings holds matched pulls and their
    timelines when the caller also needs a seal report. sessions is the dungeon history: with it, each pack
    profile is scored against the enemy of all recorded dungeon pulls near the level, not the export's own.
    event_weights gives each band's measured Stamina equivalents. Legacy event_fixes are the difference per point
    against the rate model. Never combine those differences with the direct measurements.
    """
    check_resistances(data)
    errors_table = encounter_scores.error_table(weight_error_file.measured_errors())
    snap, records, talents = saved_character(data, db, consts)
    records, data = _scored_items(data, records, consts, extra_bags, inventory)
    preview_scores = {}
    zone, groups, mixed_labels, traces = _groups(data, consts, paths, recordings)
    resolve = (data.get("checks") or {}).get("kroldok_resolve") or {}
    if resolve.get("healing_per_block") and zone not in (resolve.get("by_zone") or {}):
        raise ValueError("Krol'dok healing calibration belongs to a different zone")
    model = fpl_build.load_model()
    equipped = equipped_entries(records["equipped"])
    profiles, items, omitted, sets, enchant_info = [], {}, {}, [], {}
    learned = learned_auras(snap)
    blessings = blessing_swaps(snap, data)
    book = fpl_items.spellbook(snap)
    costs_by_log = confirmed_costs(traces, book) if mixed_labels else {}
    blessing_costs = {name: fpl_sv.saved_num(fpl_items.mana_cost(book[name])) or 0 for name in blessings if name != "off"}
    detailed_levels = _kit_levels(snap)
    enemies = history_enemies(sessions, fpl_sv.level_of(snap))
    boss_mixes = boss_swings(sessions, fpl_sv.level_of(snap))
    review_samples = {}
    for label, group in _complete_groups(groups, enemies):
        activity, windows = attacker_activity(group, traces, costs_by_log) if label in mixed_labels else (None, {})
        if activity and overlaps is not None:
            overlaps[label] = activity
        history = enemies.get(label)
        fight, fallback, samples = _profile_fight(label, group, consts, boss_mixes, activity, history, adjust_fight, zone)
        response, count, *dynamic = (block_samples or {}).get(label, (None, 0))
        band = label if label in PACKS else "Single boss"
        measured = (event_weights or {}).get(band) if not adjust_fight else None
        fix = (event_fixes or {}).get(label) if history and not measured else None
        scored = _scored_data(data, model, snap, fight, formulas, response if history else None, fix)
        if measured:
            scored = dict(scored, _event_weights=measured)
        if label == "5+ attackers":
            windows = {n: spans for n, spans in windows.items() if n >= 5}
        phases = add_aura_scores(model, scored, fight, windows, learned) if windows else {}
        effects = encounter_scores.aura_effects(model, scored, fight, samples, learned)
        choices = encounter_scores.blessing_effects(model, scored, fight, samples, blessings, blessing_costs)
        if inventory is not None:
            scored = dict(scored, _compare_copies=True)
            review_samples[label] = (history["pulls"] if history else len(group), len(samples) or 1)
        try:
            result, fight, floored = _score_with_floor(model, scored, fight, samples, errors_table)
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
        profiles.append(dict(label=label, gear=result["gear"], samples=len(group), weights=weights, replacements=result["replacements"],
                             **_survival_weights(model, result),
                             weight_errors=encounter_scores.weight_errors(result["weights"], errors_table), weapon_error=errors_table["Attack power"],
                             add_auras=phases, aura_effects=effects, blessing_effects=choices, fight=fight, fallback=fallback,
                             median_seconds=statistics.median(lengths), pulls=[p["index"] for p, _ in group]))
        if history:
            profiles[-1]["enemy_history"] = _enemy_history(history, fix, count, dynamic)
        if measured:
            profiles[-1]["stat_sample"] = {k: measured[k] for k in ("pulls", "shapes", "runs")}
        if floored:
            profiles[-1]["survival_floor"] = model.FLOOR_SHARE
        _result_extras(profiles[-1], result)
        profiles[-1]["kits"] = kit_values(records["equipped"], weights, detailed_levels)
        add_enchants(profiles[-1], result.get("enchants") or {}, enchant_info)
        _record_scores(result, len(profiles), equipped, items, preview_scores)
    if not profiles and not sets:
        raise ValueError("No encounter has an inventory comparison")
    extra = _extras(db, snap, consts, profiles, sets, inventory, review_samples, preview_scores, enchant_info)
    return dict(**extra, schema=1, character_guid=snap["header"]["guid"], level=fpl_sv.level_of(snap), snapshot_id=snap["id"],
                zone=zone, biomes=list(biomes.biomes_of(zone)), combat_levels=data["selection"]["pull_levels"],
                equipped=equipped, talents=talents, profiles=profiles, items=items, omitted=omitted, extra_sets=sets,
                slots=records["slots"], item_stats={k: v for k, v in consts["item_stats"].items() if isinstance(v, str)},
                # the second token each resistance comes with (RESISTANCE<n>_NAME is the one scored)
                item_stats_twice=[t for t in consts.get("item_stats_ignored") or []
                                  if re.fullmatch(r"ITEM_MOD_[A-Z]+_RESISTANCE_SHORT", t)])


def history_argument(parser):
    parser.add_argument("--history", type=Path, default=ROOT / "inputs" / "auto" / "dungeon-history.json",
                        help="Dungeon history whose pulls supply each pack profile's enemy")


def measurement_key(data, guid, sessions, corrections=True, installed=None):
    """Fingerprint one export and its level-weighted history, including enemy kind estimates, and the installed
    orders the rotation comparison starts from."""
    digest = hashlib.sha256()
    orders = sorted((band, [list(order), bool(reserve)]) for band, (order, reserve) in (installed or {}).items())
    for part in ("event-weights-1", data, corrections, guid, *sessions.items(), orders):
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
    model = fpl_build.load_model()
    blocks = {}
    for band, row in evidence["blocks"].items():
        measured = row["measured"]
        blocks[band] = model.block_response(**measured), len(measured["samples"]), row["pulls"]
    return dict(sessions=sessions, block_samples=blocks, event_fixes=evidence["fixes"],
                event_weights=evidence.get("weights", {}))


def main():
    import item_score_report
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True, help="Single-zone fpl_export.py model JSON")
    parser.add_argument("--sv", type=Path, help="Override the export's SavedVariables path")
    parser.add_argument("--logs", nargs="+", help="Override native log discovery")
    parser.add_argument("--out", type=Path, default=ROOT / "inputs" / "ItemScoreData.lua")
    parser.add_argument("--report", type=Path, help="Also write a readable swap comparison")
    parser.add_argument("--rate-only", action="store_true",
                        help="Use analytical stat weights instead of event measurements")
    history_argument(parser)
    parser.add_argument("--write-measurements", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--candidates", type=Path,
                        help="Also score this candidate list (config/candidates/*.yaml) into the table's catalog")
    parser.add_argument("--formulas", action="store_true",
                        help="Take each ability's damage and hit chances from game formulas instead of the logs")
    args = parser.parse_args()
    try:
        data = model_modes.load_inputs(args.inputs)
        consts = fpl_common.load_constants()
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        overlaps = {}
        recordings = None
        if args.report:
            pairs = match_recordings(data, consts, args.logs)
            traces = rotation_observations.extract_timelines(pairs, consts, args.logs)
            recordings = pairs, traces
        inputs = gear_inputs(data, db, consts, args.history, corrections=not args.rate_only,
                             write=args.write_measurements)
        inventory = {}
        spec = yaml.safe_load(args.candidates.read_text(encoding="utf-8")) if args.candidates else {}
        cands = candidate_items.records(spec, model_modes.merged(fpl_build.load_model(), data, "buff_independent")[0]
                                        ["ASSUMPTIONS"]["SPIKE_PER_BLOCK"]) if spec.get("items") else []
        cache = build(data, db, consts, args.logs, args.formulas, extra_bags=cands, overlaps=overlaps,
                      recordings=recordings, inventory=inventory, **inputs)
        if cands:
            cache["catalog"] = candidate_items.catalog(cache, cands, spec)
        notes = inventory_review.contribution_text(cache, inventory, item_key)
        payload = lua(gear_payload.for_addon(cache, notes))
        write_atomic(args.out, "-- Generated locally by pipeline/build_item_scores.py\nFPLGearScores = " + payload + "\n")
        if args.report:
            import seal_planner
            plan = seal_planner.build(data, db, consts, pairs, traces)
            extra = seal_planner.gear_lines((plan or {}).get("gear"))
            write_atomic(args.report, item_score_report.report(cache, overlaps, inventory) + "\n".join(extra) + "\n")
    except (ValueError, fpl_common.Stop, OSError) as exc:
        parser.exit(2, f"Cannot build item scores: {exc}\n")
    print(f"{cache['zone']}: {len(cache['profiles'])} encounter profiles, {len(cache['items'])} scored items, "
          f"{len(cache.get('catalog') or {})} listed items -> {args.out}")
    for name, reason in cache["omitted"].items():
        print(f"No survival weights available for {name}. {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
