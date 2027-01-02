"""Build the local tooltip score table from a model export, SavedVariables and its native logs."""
import collections
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
from typing import TypedDict

from model import encounter_scores
from model import enchants
from pipeline import locations
from pipeline import creature_races
from pipeline import creature_targets
from pipeline import fpl_build
from pipeline import fpl_common
from pipeline import fpl_items
from pipeline import fpl_sv
from pipeline import weight_error_file
from pipeline.fpl_logs import boss_names, boss_sample_exclusion
from model import biomes
from model import gear_limits
from model import item_effects
from model import line_values
from pipeline import mana_order
from pipeline.generated import write_atomic
from pipeline.recordings import (encounter_groups, encounter_inputs, item_key, match_recordings, pooled_zone,
                                 saved_character, use_band)
from pipeline.rotation_cumulative import PACKS
from model import model_modes
from model import item_lines
from model import run_trinkets
from pipeline import rotation_observations
from model.run_rejected import RunRejected

ROOT = Path(fpl_common.REPO)


# Ring and trinket slots, each with the other slot that takes the same items.
PAIRED = {11: 12, 12: 11, 13: 14, 14: 13}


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


def _aura_window(native, encounters, encounter, bosses, stop):
    """Count the whole pack, or just the time the one identified boss was active."""
    first, last = 0, 0 if encounters else stop
    if len(bosses) == 1 and encounter is not None and encounter.get("t_end") is not None:
        first, last = bosses[0]
        if encounter.get("t_start") is not None:
            first = max(first, encounter["t_start"] - native["t_start"])
        last = min(last, encounter["t_end"] - native["t_start"])
    return first, last


class _Overlap:
    """Total time with multiple attackers, and the portion usable for aura comparisons."""

    def __init__(self):
        self.peak = 0
        self.multi = 0
        self.windows: collections.defaultdict[int, list[tuple[float, float, int]]] = collections.defaultdict(list)

    def add(self, changes, bounds, trace, saved, costs):
        first, last = bounds
        count = 0
        edges = sorted(changes)
        for a, b in zip(edges, edges[1:]):
            count += changes[a]
            self.peak = max(self.peak, count)
            if count > 1:
                self.multi += b - a
            a, b = max(a, first), min(b, last)
            if count > 1 and b > a:
                swings = sum(a <= event["t"] < b for event in trace["incoming"])
                mana = interval_mana(trace, a, saved["start_mana"], costs)
                self.windows[count].append((mana, b - a, swings))


def attacker_activity(group, traces, costs_by_log=None):
    """Measure overlap and restrict boss aura samples to the boss encounter."""
    exposure = duration = 0
    overlap = _Overlap()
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
        bounds = _aura_window(native, encounters, encounter, bosses, stop)
        overlap.add(changes, bounds, trace, saved, costs)
    if not duration:
        return None, {}
    activity = dict(mean=exposure / duration, peak=overlap.peak, multi_seconds=overlap.multi, seconds=duration)
    return activity, overlap.windows


def apply_overlap(fight, activity):
    """Keep the combined swing rate constant when changing the attacker count."""
    count = max(1, round(activity["mean"]))
    if fight.get("MOB_SPEED"):
        fight["MOB_SPEED"] *= count / fight["N_MOBS"]
    fight["N_MOBS"] = count


def count_band(n):
    """The pack band of n attackers (pull_bands.PACKS)."""
    return PACKS[0] if n <= 1 else PACKS[1] if n <= 4 else PACKS[2]


def add_aura_scores(model, scored, fight, windows, learned, measured=None):
    """Use each pack band's measured outcomes. The count's swing rate and damage mix price missing outcomes
    and resistance changes."""
    result = {}
    profile = scored
    for count, spans in windows.items():
        band = (measured or {}).get(count_band(count))
        scored = dict(profile, _event_weights=band) if band else profile
        seconds = sum(t for _, t, _ in spans)
        swings = sum(n for _, _, n in spans)
        # One isolated swing cannot establish a useful incoming attack rate.
        if seconds < 2 or swings < 2:
            continue
        scenario = dict(fight, N_MOBS=count, MOB_SPEED=count * seconds / swings)
        inputs = encounter_scores.encounter_inputs(model, scored, scenario)
        # Equal weight per pull is appropriate for whole fights. Within a count,
        # one short transition should contribute only its share of elapsed time.
        effects: dict[str, dict] = {}
        values = None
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
    char = model_modes.planned_char(data)
    if not any(k.startswith("RES_") for k in char):
        raise ValueError("This export has no resistances (it is from an older fpl_export): export it again")


class _ArmorKit(TypedDict):
    enchant: int
    slots: tuple[int, ...]
    item_level: int
    stats: dict[str, int]


# Mystic Thick Armor Kit (item 252462, enchant 8489): +5 spell power and +32 armor on chest, legs, hands or feet of
# item level 25 or more. The addon's prep list names each slot without it; its value comes from here.
KIT: _ArmorKit = dict(enchant=8489, slots=(5, 7, 10, 8), item_level=25, stats={"Spell power": 5, "Armor": 32})


enchant_id = enchants.enchant_id


def _kit_delta(r, levels, slot, weights):
    """Net stats after replacing the current enchant, if the whole change can be scored."""
    level = fpl_sv.saved_num(levels.get(slot, r.get("item_level")))
    if level is None or not math.isfinite(level) or level < KIT["item_level"]:
        return None
    if any(t.startswith("Enchanted:") for t in r.get("unscored") or []):
        return None
    if enchant_id(r.get("link")) and not r.get("enchant"):     # an enchant whose stats the export didn't read
        return None
    if r.get("enchant_partial"):          # an enchant with a part the export can't value, such as run speed
        return None
    net = dict(KIT["stats"])
    for k, v in (r.get("enchant") or {}).items():
        net[k] = net.get(k, 0) - v
    if any(v and k not in weights for k, v in net.items()):
        return None
    return net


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
        net = _kit_delta(r, levels, slot, weights)
        if net is None:
            continue
        out[slot] = dict(value=sum(v * weights.get(k, 0) for k, v in net.items()), enchant=enchant_id(r.get("link")))
    return out


def equipped_entries(worn):
    """{slot: {key, name, stats, simple, counted, enchant}} for the addon: each worn item's stats without its enchant,
    whether its value is its stats alone (simple: no effects, set, weapon or off-hand frill), and its enchant's key in
    the table's enchants (an enchant ID, else the enchant's name). counted marks a weapon that is only damage and
    stats. The addon's own estimates compare both, so they have nothing to warn about. Shirt and tabard are left out."""
    out = {}
    for raw in worn:
        if raw["slot"] in (4, 19):
            continue
        r = enchants.base_item(raw)
        special = any(r.get(k) for k in ("unscored", "set_id", "set_name", "temp_enchants", "use_effect", "effects"))
        weapon = bool(r.get("weapon"))
        simple = bool(r["stats"]) and not special and not weapon and r["equip_loc"] != "INVTYPE_HOLDABLE"
        out[r["slot"]] = dict(key=item_key(r["link"]), name=r["name"], stats=dict(r["stats"]), simple=simple,
                              **({"counted": True} if weapon and not special else {}),
                              **({"enchant": r["enchant_part"]["key"]} if r.get("enchant_part") else {}))
    return out


def add_enchants(profile, scored, info):
    """Put one profile's enchant values (enchant_values.values) in the profile and each enchant's name, slots and
    worn place in info, keyed like equipped_entries' enchant field."""
    profile["enchants"] = {}
    for key, e in scored.items():
        profile["enchants"][key] = {k: e[k] for k in ("value", "survival", "margin", "scenarios") if k in e}
        info.setdefault(key, {k: e[k] for k in ("name", "slots", "slot", "item") if e.get(k) is not None})


def _learned_blessings(snap, base, off):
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


def _unbuffed_stats(snap, buffs, mult):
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
    return base


def blessing_swaps(snap, data):
    """Stat changes from the planned character's own buffs to each learned blessing and to none."""
    buffs = data.get("buffs") or {}
    mult = (buffs.get("summary") or {}).get("stat_mult_now")
    if not mult or mult <= 0:
        return {}
    base = _unbuffed_stats(snap, buffs, mult)
    if not base:
        return {}
    off = {}
    planned = buffs.get("planned") or {}
    if planned.get("fortitude"):
        base["Stamina"] += planned["fortitude"]["effects"]["sta"]      # Kings multiplies it too
    for buff in planned.get("kept", buffs.get("kept", [])):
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
    return _learned_blessings(snap, base, off)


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
    from pipeline import enemy_observations
    from pipeline import rotation_cumulative
    groups = collections.defaultdict(list)
    for weight, row in rotation_cumulative.weigh(sessions or {}, level):
        if rotation_cumulative.band_of(row) == "Single boss" and not row.get("projected"):
            label = boss_label(row["profile"], row.get("boss_exclusion"))
            groups[row.get("zone"), label].append((weight, row))
    return {key: enemy_observations.swing_mix(rows) for key, rows in groups.items()}


def history_enemies(sessions, level):
    """Per pack size, the enemy and attacker count that all dungeon pulls in the history give for this level
    (pipeline/rotation_cumulative.py), with the sample behind it. The export's own pulls can be two outdoor fights
    or enemies far from the level, and the scores would follow them."""
    from model import ability_formulas
    from pipeline import rotation_cumulative
    out = {}
    weighted = rotation_cumulative.weigh(sessions or {}, level)
    for band, summary in rotation_cumulative.summarize(weighted, level).items():
        enemy = summary["fight"]
        if band in PACKS and summary["shapes"] and None not in enemy.values():
            # The race and type shares follow the same near-level pulls as the enemy (summarize's fight).
            in_band = [(w, r) for w, r in weighted if rotation_cumulative.band_of(r) == band]
            near = rotation_cumulative.near_levels(in_band)
            races = creature_races.history_shares(near)
            out[band] = dict(fight=dict(enemy, N_MOBS=summary["mobs"],
                                        MOB_ARMOR=ability_formulas.mob_armor(enemy["MOB_LVL"]),
                                        TYPE_SHARES=creature_targets.history_shares(near),
                                        **({"RACE_SHARES": races} if races else {})),
                             samples=[(shape["start"], shape["seconds"]) for shape in summary["shapes"]],
                             pulls=summary["pulls"], weight=round(summary["weight"], 1))
    return out


def band_weights(sessions, level):
    """{band: the level weight of its pulls in the dungeon history}, the mix of pulls that one run is scored for."""
    from pipeline import rotation_cumulative
    out: collections.Counter[str] = collections.Counter()
    for weight, row in rotation_cumulative.weigh(sessions or {}, level):
        out[rotation_cumulative.band_of(row)] += weight
    return out


def _profile_band(label):
    return label if label in PACKS else "Single boss"


def _pull_weights(profiles, weights):
    """How often a run meets each profile: its band's level weight (band_weights), which the bosses share equally.
    Without a history, each profile counts by its recorded pulls."""
    bands = [_profile_band(p["label"]) for p in profiles]
    in_band = collections.Counter(bands)
    return [weights[band] / in_band[band] if weights else p["samples"] for band, p in zip(bands, profiles)]


def settle_trinkets(profiles, weights):
    """Give every set of a goal the run's one pair of trinkets (model/run_trinkets.py) and return {goal: {wear, use,
    fill, seconds, gain}} for the addon. weights is band_weights."""
    from model import gear_sets
    found = [(p, run) for p in profiles if (run := (p.get("gear") or {}).pop("run", None))]
    if not found:
        return {}
    runs = list(zip(_pull_weights([p for p, _ in found], weights), (run for _, run in found)))
    chosen = run_trinkets.choose(runs, gear_sets.GOALS, gear_sets.meets_floor)
    if not chosen:
        return {}
    owned = found[0][1]["owned"]
    for profile, run in found:
        pins = {goal: run["pairs"][pick["pair"]][0] for goal, pick in chosen.items()}
        profile["gear"] = run["refit"](pins=pins)
    return {goal: _trinket_entry(pick, owned, found) for goal, pick in chosen.items()}


def _trinket_entry(pick, owned, found):
    def item(key):
        return dict(item=owned[key]["item_id"], name=owned[key]["name"])
    entry = dict(wear=[item(key) for key in sorted(pick["pair"], key=str)])
    if "fill" in pick:
        seconds = next(run["uses"][pick["use"]]["seconds"] for _, run in found if pick["use"] in run["uses"])
        entry.update(use=item(pick["use"]), fill=item(pick["fill"]), seconds=seconds, gain=round(pick["gain"], 2))
    return entry


def selected_loadouts(profiles):
    """Index the exact item variants needed by winning sets, even without a legal single swap."""
    from model import gear_sets
    index: dict[str, dict] = {}
    for profile in profiles:
        gear = profile.get("gear") or {}
        for goal, pieces in gear.pop("selected", {}).items():
            choice = gear["objectives"][goal]
            line = f"{profile['label']}, {goal} set"
            if len(choice["slots"]) > 1:
                line += f" ({len(choice['slots'])} swaps)"
            if goal == "mana" and "ending_mana_change" in choice:
                line += ", ending mana " + gear_sets.mana_change(choice["ending_mana_change"])
            if "survival" in choice:
                line += f", survival {choice['survival']:+.2f} Stamina equivalents"
            elif "survival_pct" in choice:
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
    (item_lines.EYE_LINE) and item 280766 when constants.yaml lists its use effect."""
    previews = []
    # Known effects need a full swap even when the linked item has no base stats.
    # Keep these separate from inventory recommendations and exact variant scores.
    if records["slots"].get("INVTYPE_TRINKET"):
        for item_id, text in ((273840, item_lines.EYE_LINE),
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
        from pipeline import defense_observations
        defense_observations.satchel({"bags": previews}, data.get("defense_calibration", {}))
        defense_observations.item_procs({"bags": previews}, data.get("defense_calibration", {}))
    return previews


def _scored_items(data, records, consts, extra_bags, inventory, level):
    """(records, data) with the hypothetical extra_bags and trinket previews in the bags and the enchant
    catalogue for the character's level added. inventory, when given, gets the real bags and bank first."""
    if inventory is not None:
        # Keep hypothetical items out of copy counts and the inventory report.
        inventory.update({k: records.get(k) for k in ("bags", "bank", "bank_date", "bags_scanned")})
    if extra_bags:
        hypothetical = [dict(r, _hypothetical=True) for r in extra_bags]
        records = {**records, "bags": [*records["bags"], *hypothetical]}
    previews = trinket_previews(records, consts, data)
    data = {**data, "items": {**records, "bags": [*records["bags"], *previews]},
            "enchant_catalog": enchants.catalog_records(level)}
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
        fight = dict(history["fight"], ZONE=zone, BOSS_PROFILE=0.0, USE_BAND=use_band(label))
        return (adjust_fight(fight) if adjust_fight else fight), [], history["samples"]
    fight, fallback, samples = encounter_inputs(group, consts, label)
    races = creature_races.shares([p for _, p in group])
    if races:
        fight["RACE_SHARES"] = races
    types = creature_targets.shares([p for _, p in group])
    if types:
        fight["TYPE_SHARES"] = types
    mix = boss_mixes.get((group[0][1].get("zone"), label))
    if mix:
        fight["swing_mix"] = mix
    if activity:
        apply_overlap(fight, activity)
    if history:
        # A pack profile takes its enemy, race and type shares included, from the cumulative history, never the export alone.
        for key in ("RACE_SHARES", "TYPE_SHARES"):
            fight.pop(key, None)
        fight = {**fight, **history["fight"]}
        samples = history["samples"]
    if adjust_fight:
        fight = adjust_fight(fight)
    return fight, fallback, samples


def _scored_data(data, model, snap, fight, formulas, response):
    """The export as one profile scores it: ability values from game formulas at the encounter's enemy level when
    formulas is set (not the logs' averages), the event simulation's block response and fix when given."""
    scored = data
    if formulas:
        from pipeline.rotation_character import with_formulas
        state = model_modes.merged(model, data, "planned")[0]
        scored = with_formulas(data, snap, state["CHAR"], fight.get("MOB_LVL") or state["FIGHT"]["MOB_LVL"])
    if response:
        scored = dict(scored, _block_response=response)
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


def _enemy_history(history, count, dynamic):
    """The profile's enemy_history entry: dungeon pulls and weight, and simulated blocks when used."""
    entry = dict(pulls=history["pulls"], weight=history["weight"])
    if count:
        entry["simulated_blocks"] = count
        if dynamic and dynamic[0]:
            entry["finite_pulls"] = dynamic[0]
    return entry


def _result_extras(profile, result):
    """Copy the score result's effect rates, line values, weapon preview and aura scores into the profile."""
    # ItemScores.lua scores effects on items outside the table with these rates, channel and line values
    for key in ("effect_rates", "effect_weights", "line_values", "line_errors"):
        if result.get(key):
            profile[key] = result[key]
    if result.get("weapon_preview"):
        profile["weapon"] = result["weapon_preview"]
    if result["auras"] is not None:  # Missing scores leave the addon to suggest a default for an empty aura slot.
        profile["auras"] = result["auras"]


def _keep_row(entry, index, row, item, worn):
    """Put a row in the entry's scores when its slot is the item's best one for profile number index. A ring or trinket
    keeps the other slot's row under other, so that the tooltip can compare it with both worn items, and under barred
    the slot it can't take because it is unique with the item in the other one."""
    new = dict(delta=row["delta"], slot=row["slot"], caveats=row["caveats"],
               **{key: row[key] for key in ("margin", "survival") if row.get(key) is not None},
               **({"scenarios": row["scenarios"]} if row.get("scenarios") else {}))
    best = entry["scores"].get(index)
    if best and (best["delta"], -best["slot"]) >= (new["delta"], -new["slot"]):
        best, new = new, best
    entry["scores"][index] = new
    pair = PAIRED.get(new["slot"])
    if best and best["slot"] == pair:
        entry.setdefault("other", {})[index] = best
    elif pair and item.get("equip_limit") and not model_modes.can_equip_copy(item, worn, pair):
        entry["barred"] = pair


def _record_scores(result, index, equipped, worn, items, preview_scores):
    """Add profile number index's scores of worn items, bag items and trinket previews from result. worn holds the full
    records of the worn items by slot."""
    for slot, own in (result.get("worn") or {}).items():
        if slot in equipped:
            equipped[slot].setdefault("scores", {})[index] = dict(
                value=own["value"], caveats=own["caveats"],
                **({"survival": own["survival"]} if own.get("survival") is not None else {}),
                **({"margin": own["margin"]} if own.get("margin") is not None else {}),
                **({"scenarios": own["scenarios"]} if own.get("scenarios") else {}))
    for row in result["rows"]:
        r = row["item"]
        if r.get("_preview"):
            entry = preview_scores.setdefault(r["item_id"], dict(text=r["_preview"], scores={}))
        else:
            entry = items.setdefault(item_key(r["link"]), dict(name=r["name"], scores={}))
        _keep_row(entry, index, row, r, worn)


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
    extra["struck_cooldowns"] = {**item_effects.struck_cooldowns(),
                                 **{int(k): v for k, v in (consts.get("struck_cooldowns") or {}).items()}}
    # ItemScores.lua's proc rates and defaults, and why lines of items near your level have no fight value
    extra["effect_defaults"] = dict(item_effects.DEFAULTS, default_rate_sd=item_effects.RATE_SD["default"],
                                    use_policy=item_effects.addon_use_policy())
    extra["proc_rates"], extra["line_reasons"] = (item_effects.addon_rates(),
                                                  line_values.line_reasons(fpl_sv.level_of(snap)))
    extra["line_index"] = line_values.line_index(fpl_sv.level_of(snap))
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


def _score_table(tables, db, consts, talents, weights):
    snap, inventory, zone = tables.snap, tables.inventory, tables.zone
    data, records = tables.data, tables.records
    profiles, sets = tables.profiles, tables.sets
    if not profiles and not sets:
        raise RunRejected("No encounter has an inventory comparison")
    trinkets = settle_trinkets(profiles + sets, weights)
    pulls = _pull_weights(profiles, weights)
    for profile, count in zip(profiles, pulls):
        # The tooltip weighs the pull sizes with it to say which ring or trinket to replace for a whole run.
        profile["share"] = round(count / sum(pulls), 4) if sum(pulls) else 0.0
    extra = _extras(db, snap, consts, profiles, sets, inventory, tables.review_samples, tables.preview_scores,
                    tables.enchant_info)
    if trinkets:
        extra["run_trinkets"] = trinkets
    return dict(**extra, schema=1, character_guid=snap["header"]["guid"], level=fpl_sv.level_of(snap),
                snapshot_id=snap["id"],
                zone=zone, biomes=list(biomes.biomes_of(zone)), combat_levels=data["selection"]["pull_levels"],
                equipped=tables.equipped, talents=talents, profiles=profiles, items=tables.items,
                omitted=tables.omitted, extra_sets=sets,
                slots=records["slots"], item_stats={k: v
                                                    for k, v in consts["item_stats"].items() if isinstance(v, str)},
                item_stats_twice=stats_twice(consts))


def stats_twice(consts):
    """The ignored stat tokens the addon scores elsewhere, so it adds no "Not counted" note for them. Each resistance comes
    twice (RESISTANCE<n>_NAME is the one scored); health regeneration and attack power against one creature type have a
    tooltip line."""
    return [t for t in consts.get("item_stats_ignored") or []
            if re.fullmatch(r"ITEM_MOD_(?:[A-Z]+_RESISTANCE|HEALTH_REGEN|ATTACK_POWER_VS_[A-Z]+)_SHORT", t)]


def build(data, db, consts, paths=None, formulas=False, extra_bags=(), adjust_fight=None, *, overlaps=None,
          recordings=None, sessions=None, block_samples=None, event_weights=None, inventory=None, repeats=None):
    """Score equipped and bag items, including optional hypothetical extra_bags (pipeline/prescore_items.py).

    adjust_fight is a function that takes an encounter's measured FIGHT inputs and returns the ones to score with
    (pipeline/gear_plan.py scores against stronger enemies this way). recordings holds matched pulls and their
    timelines when the caller also needs a seal report. sessions is the dungeon history: with it, each pack
    profile is scored against the enemy of all recorded dungeon pulls near the level, not the export's own.
    event_weights gives each band's measured Stamina equivalents. repeats holds the same measurement with some of its
    runs or pulls left out (sampling_errors.Recorder.repeats): with it, each profile says what selling an owned item
    could cost and how sure that is (model/gear_regret.py).
    """
    check_resistances(data)
    errors_table = encounter_scores.error_table(weight_error_file.measured_errors())
    snap, records, talents = saved_character(data, db, consts)
    records, data = _scored_items(data, records, consts, extra_bags, inventory, fpl_sv.level_of(snap))
    zone, groups, mixed_labels, traces = _groups(data, consts, paths, recordings)
    resolve = (data.get("checks") or {}).get("kroldok_resolve") or {}
    if resolve.get("healing_per_block") and resolve.get("measured", True) and zone not in (resolve.get("by_zone") or {}):
        raise RunRejected("Krol'dok healing calibration belongs to a different zone")
    tables = _ProfileTables(data, snap, records, zone, errors_table, formulas, adjust_fight, inventory, repeats)
    book = fpl_items.spellbook(snap)
    costs_by_log = confirmed_costs(traces, book) if mixed_labels else {}
    tables.blessing_costs = {name: fpl_sv.saved_num(fpl_items.mana_cost(book[name])) or 0
                             for name in tables.blessings if name != "off"}
    enemies = history_enemies(sessions, fpl_sv.level_of(snap))
    boss_mixes = boss_swings(sessions, fpl_sv.level_of(snap))
    for label, group in _complete_groups(groups, enemies):
        activity, windows = attacker_activity(group, traces, costs_by_log) if label in mixed_labels else (None, {})
        if activity and overlaps is not None:
            overlaps[label] = activity
        history = enemies.get(label)
        fight, fallback, samples = _profile_fight(label, group, consts, boss_mixes, activity,
                                                  history, adjust_fight, zone)
        if label == "5+ attackers":
            windows = {n: spans for n, spans in windows.items() if n >= 5}
        tables.score(label, group, (fight, fallback, samples), windows, history,
                     (block_samples or {}).get(label, (None, 0)), event_weights)
    return _score_table(tables, db, consts, talents, band_weights(sessions, fpl_sv.level_of(snap)))


class _ProfileTables:
    """build's scored profiles: per encounter profile the gear comparison, stat weights, aura and blessing values,
    and the item scores; profiles the survival model can't rate keep only their set plans."""

    def __init__(self, data, snap, records, zone, errors_table, formulas, adjust_fight, inventory, repeats=None):
        self.data, self.snap, self.records, self.zone = data, snap, records, zone
        self.errors_table, self.formulas, self.adjust_fight, self.inventory = (errors_table, formulas, adjust_fight,
                                                                               inventory)
        self.model = fpl_build.load_model()
        self.equipped = equipped_entries(records["equipped"])
        self.profiles, self.items, self.omitted, self.sets, self.enchant_info = [], {}, {}, [], {}
        self.review_samples, self.preview_scores = {}, {}
        self.repeats = repeats or {}
        self.learned = learned_auras(snap)
        self.blessings = blessing_swaps(snap, data)
        self.blessing_costs = {}
        self.detailed_levels = _kit_levels(snap)

    def _weight_details(self, profile, measured, result, floored):
        if measured:
            if result.get("curves"):
                profile["stat_curves"] = result["curves"]
            profile["stat_sample"] = {k: measured[k] for k in ("pulls", "shapes", "runs")}
        if floored:
            profile["survival_floor"] = self.model.FLOOR_SHARE

    def score(self, label, group, profile_fight, windows, history, block_sample, event_weights):
        """Score one encounter profile and add its row (or its set plans when the survival model can't rate it)."""
        fight, fallback, samples = profile_fight
        model = self.model
        response, count, *dynamic = block_sample
        band = _profile_band(label)
        measured = (event_weights or {}).get(band) if not self.adjust_fight else None
        scored = _scored_data(self.data, model, self.snap, fight, self.formulas, response if history else None)
        scored = dict(scored, _run_trinkets=True)
        if measured:
            scored = dict(scored, _event_weights=measured, _weight_repeats=self.repeats.get(band))
        phases = (add_aura_scores(model, scored, fight, windows, self.learned,
                                  None if self.adjust_fight else event_weights) if windows else {})
        effects = encounter_scores.aura_effects(model, scored, fight, samples, self.learned)
        choices = encounter_scores.blessing_effects(model, scored, fight, samples, self.blessings,
                                                    self.blessing_costs)
        if self.inventory is not None:
            scored = dict(scored, _compare_copies=True)
            self.review_samples[label] = (history["pulls"] if history else len(group), len(samples) or 1)
        try:
            result, fight, floored = _score_with_floor(model, scored, fight, samples, self.errors_table)
        except model.SurvivalRateError as exc:
            self.omitted[label] = str(exc)
            plan = encounter_scores.score_profile(model, scored, fight, samples, sets_only=True)
            self.sets.append(dict(label=label, samples=len(group), gear=plan, aura_effects=effects,
                                  blessing_effects=choices, add_auras=phases, fight=fight,
                                  median_seconds=statistics.median(length for _, length in samples),
                                  pulls=[p["index"] for p, _ in group]))
            return
        lengths = [length for _, length in samples]
        # Unobserved schools need an explicit zero for the tooltip's worn and candidate stats.
        weights = {**{name: 0.0 for name in model.RES_STAT.values()}, **result["weights"]}
        profile = dict(label=label, gear=result["gear"], samples=len(group), weights=weights,
                       replacements=result["replacements"],
                       **_survival_weights(model, result),
                       weight_errors=encounter_scores.weight_errors(result["weights"], self.errors_table),
                       weapon_error=self.errors_table["Attack power"],
                       add_auras=phases, aura_effects=effects, blessing_effects=choices,
                       fight=fight, fallback=fallback,
                       median_seconds=statistics.median(lengths), pulls=[p["index"] for p, _ in group])
        self.profiles.append(profile)
        if measured and result.get("regret"):
            costs: dict[str, list] = {}
            for owned, situation, goals in result["regret"]:
                costs.setdefault(item_key(owned["link"]), []).append((situation, goals))
            # What the live rules call equal: 2% survival cost, in Stamina equivalents.
            equal = 100 * math.log1p(gear_limits.TAKEN_TOLERANCE) / measured["stamina_log_cost"]
            profile["regret"] = dict(equal=equal, items=costs)
        if history:
            profile["enemy_history"] = _enemy_history(history, count, dynamic)
        self._weight_details(profile, measured, result, floored)
        _result_extras(profile, result)
        profile["kits"] = kit_values(self.records["equipped"], weights, self.detailed_levels)
        add_enchants(profile, result.get("enchants") or {}, self.enchant_info)
        _record_scores(result, len(self.profiles), self.equipped, {r["slot"]: r for r in self.records["equipped"]},
                       self.items, self.preview_scores)


def history_argument(parser):
    parser.add_argument("--history", type=Path, default=locations.WORK / "dungeon-history.json",
                        help="Dungeon history whose pulls supply each pack profile's enemy")


def measurement_key(data, guid, sessions, corrections=True, installed=None, held=None):
    """Fingerprint one export and its level-weighted history, including enemy kind estimates, and the installed
    orders the rotation comparison starts from and the whole-run picks it holds."""
    digest = hashlib.sha256()
    orders = sorted((band, [list(order), bool(reserve)]) for band, (order, reserve) in (installed or {}).items())
    picks = sorted((band, [list(order), bool(reserve)]) for band, (order, reserve) in (held or {}).items())
    for part in ("event-orders-12", data, corrections, guid, *sessions.items(), orders, *([picks] if picks else [])):
        digest.update(json.dumps(part, separators=(",", ":")).encode())
    return digest.hexdigest()


def read_measurements(path, key):
    if path and path.is_file():
        saved = json.loads(path.read_text(encoding="utf8"))
        if key and saved.get("key") == key:
            return saved["measurements"]
    return None


def saved_installed(path, field="installed"):
    """The installed orders the measurements file was made with ({} when none), for measurement_key. field "held"
    gives the whole-run picks it held."""
    try:
        saved = json.loads(path.read_text(encoding="utf8")) if path and path.is_file() else {}
    except (OSError, ValueError):
        return {}
    return {band: (tuple(order), bool(reserve)) for band, (order, reserve) in (saved.get(field) or {}).items()}


def gear_inputs(data, db, consts, path, *, corrections=True, read=None, write=None):
    """Use the same cumulative enemy and simulation in each gear report.

    The refresh can pass measurements between processes in its private temporary directory.
    Verify the export and the marked history before using them, including on a fallback attempt.
    """
    from pipeline import rotation_cumulative
    sessions = rotation_cumulative.planning_sessions(path, consts["character"]["guid"])
    if not sessions or not history_enemies(sessions, data["snapshot"]["level"]):
        return dict(sessions=sessions)
    from pipeline import gear_trials
    from pipeline import live_encounters
    # The table the last refresh built, which the game shows: its pack orders stay unless the comparison
    # finds a better one on both trial batches (live_encounters.incumbent).
    from pipeline import carried_runs
    rotation = carried_runs.rotation_input(path.parent) if path else None
    installed = live_encounters.installed_orders(rotation) if rotation else {}
    held = carried_runs.whole_run_picks(rotation, installed) if rotation else {}
    key = measurement_key(data, consts["character"]["guid"], sessions, corrections,
                          installed, held) if read or write else None
    evidence = read_measurements(read, key)
    if evidence is None:
        ch = gear_trials.rt.Character(data, db, consts)
        evidence = gear_trials.pack_measurements(ch, sessions, corrections, installed, held)
    if write:
        write_atomic(write, json.dumps(dict(key=key, installed={b: [list(o), r] for b, (o, r) in installed.items()},
                                            held={b: [list(o), r] for b, (o, r) in held.items()},
                                            measurements=evidence), allow_nan=False))
    model = fpl_build.load_model()
    blocks = {}
    for band, row in evidence["blocks"].items():
        measured = row["measured"]
        blocks[band] = model.block_response(**measured), len(measured["samples"]), row["pulls"]
    return dict(sessions=sessions, block_samples=blocks,
                event_weights=evidence.get("weights", {}))
