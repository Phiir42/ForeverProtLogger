"""Whole-pull simulation (model/pull_sim.py) from an fpl_export.py file.

  pull_sim_report.py --inputs EXPORT --validate [--report FILE] [--json FILE]
      Replay every recorded pull of the export and compare with the combat log. Each replay takes from the log
      what the dice do not decide: which enemies were there, their levels, armor, arrival and death, the times of
      their swings and the size of their hits before armor, your casts and their times, the stretches without
      your melee, which enemies stood in Consecration, and mana from outside (totems, potions). It simulates what
      the dice decide: your hits and crits, the enemies' misses, your dodges, parries and blocks, Holy Shield,
      Redoubt, Reckoning, Light's Fury absorbs and Shield Specialization's mana.

  pull_sim_report.py --inputs EXPORT --advise [--addon-data FILE] [--report FILE] [--json FILE]
      Play the same recorded pulls with every priority order instead of your casts, per encounter group (each
      boss, packs of 1, 2-4 and 5+ attackers), and pick the order with the most threat that takes no more damage
      than your recorded casts do in the same simulation. --addon-data writes the picks as the addon's
      RotationData.lua.

  pull_sim_report.py --inputs EXPORT [--mob-level 45] [--mobs 1 3 5] [--length 40] [--level 40] [--report FILE]
      Play a described pull with every priority order and rank them. --level plays it as a character of another
      level: the ranks, their costs and the abilities learned follow the level.

The character, talents and spellbook come from the export and SavedVariables. Ability damage comes from
ability_formulas.py (--values formula, the default) or from the export's log values (--values log).
"""
import argparse
from bisect import bisect_left
import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import permutations
from pathlib import Path

import _paths  # noqa: F401  (model/ on the import path)
import build_item_scores as gear
import enemy_profiles
import forecast_accuracy
import incoming_healing
import replay_mana
from replay_mana import WISDOM_JUDGED, own_wisdom_windows as own_wisdom_windows, recorded_mana_events
import rotation_conditions
import rotation_observations as observations
import rotation_report
import rotation_theory as theory
from shieldsworn_respec import IRON_CREED_DR

import ability_formulas as af
import pull_sim as ps
import priority_trials
from pull_sim import CRUSADER, FURY, GROUND, JUDGE, SHIELD, STRIKE, SWIFT

# The combat log's name for the damage of each modeled source. Anything else you deal is "other".
SOURCE_OF = {"Melee": "white", "Seal of Fury": "seal", "Judgement of Fury": "judgement", "Holy Strike": "holy_strike",
             "Consecration": "consecration", "Holy Shield": "holy_shield", "Retribution Aura": "ret_aura",
             "Mithril Shield Spike": "shield_spike", ps.HAMMER: "hammer", ps.GRAVE: "grave"}
SOURCE_NAMES = dict(white="White swings", seal="Seal of Fury", judgement="Judgement", holy_strike="Holy Strike",
                    consecration="Consecration", holy_shield="Holy Shield", ret_aura="Retribution Aura",
                    shield_spike="Shield spike", hammer=ps.HAMMER, grave=ps.GRAVE, other="Other")
RET_AURA = "Retribution Aura"
# Melee attacks a group buff makes for you. The log shows each as spell damage; it brings its own seal hit.
EXTRA_ATTACKS = ("Windfury Totem", "Windfury Attack")
# Absorbs on you that are not Seal of Fury's: a pull with one of them is left out of the absorb comparison.
OTHER_ABSORBS = ("Power Word: Shield", "Templar's Bulwark", "Sacred Shield", "Mana Shield", "Ice Barrier")
LEAVE_MARGIN = 0.05     # s after an enemy's last logged event that it is still there (its last swing counts)
GAP_SLACK = 0.2         # s: a gap between your swings longer than the swing time plus this is time without melee
MOVE_SECONDS = 3.0      # s: mean length of a stretch of movement in a described pull
WHITE_SAMPLE = 8        # landed white swings in a pull that give its weapon damage
GCD = 1.5               # s: the global cooldown without haste
HAMMER_CD = 6.0         # s: Hammer of Wrath's tooltip cooldown, for a spellbook entry saved without one
IRON_CREED = "Iron Creed"
NO_ROLL = ("IMMUNE", "EVADE")   # logged miss types of a swing that never reached the hit table
IRON_CREED_THREAT = 0.10    # Holy Strike threat per rank of Iron Creed (tooltip), which gives the rank here


def _tooltip_number(text, pattern):
    match = re.search(pattern, text or "")
    return float(match[1].replace(",", "")) if match else None


def defensive_spells(book):
    """Lay on Hands, Holy Light, Flash of Light, Divine Protection, Divine Shield and Blessing of Protection as
    simulator spells, from the spellbook's records (rotation_observations.spell_rules). A heal's range is its
    tooltip's, which holds the sheet's spell power. A spell whose record lacks what the simulator needs is left
    out."""
    out = {}
    for name in (ps.HOLY_LIGHT, ps.FLASH):
        rule = book.get(name) or {}
        low = _tooltip_number(rule.get("tooltip"), r"Heals a friendly target for ([\d,]+) to")
        high = _tooltip_number(rule.get("tooltip"), r"Heals a friendly target for [\d,]+ to ([\d,]+)")
        if low and high and rule.get("mana_cost") and rule.get("cast_time"):
            out[name] = ps.Spell(cost=rule["mana_cost"], cooldown=rule.get("cooldown") or 0.0, gcd=GCD,
                                 cast_time=rule["cast_time"], heal=(low, high))
    rule = book.get(ps.LAY_ON_HANDS) or {}
    if rule.get("cooldown"):
        mana = _tooltip_number(rule.get("tooltip"), r"restores (\d+) of their mana")
        out[ps.LAY_ON_HANDS] = ps.Spell(cost=0.0, cooldown=rule["cooldown"], gcd=GCD, lay_on_hands=True,
                                        mana_to_target=mana if mana is not None else 0.0)
    for name in (ps.DIVINE_PROTECTION, ps.DIVINE_SHIELD, ps.PROTECTION):
        rule = book.get(name) or {}
        if rule.get("mana_cost") and rule.get("cooldown"):
            out[name] = ps.Spell(cost=rule["mana_cost"], cooldown=rule["cooldown"], gcd=GCD)
    return out


def event_setup(ch, fight, formulas=True):
    """Build the event simulator's character without calculating average damage a second time."""
    return setup_for(ch, fight, formulas, timing_only=True)[0]


def setup_for(ch, fight, formulas=True, *, timing_only=False):
    """(Setup, RotationRules evidence) for a rotation_theory.Character against `fight` (the model's FIGHT keys).

    formulas True takes each ability's damage and the hit table from ability_formulas; False takes the export's
    log values, which were measured on the same pulls a validation replays.
    With timing_only, omit rate calibration and return only the Crusader bonus as evidence."""
    data = ch.formula_data(fight) if formulas else ch.log_data()
    state = gear.model_modes.merged(ch.model, data, "buff_independent")[0]
    char, values, talents = state["CHAR"], state["ASSUMPTIONS"], state["TALENTS"]
    if formulas:
        # An export without the talent text fits Holy Shield's and Redoubt's block bonus to its own pulls' swings
        # from the front, a few hundred at most. The model's bonuses are the tooltips' 30 points.
        talents = dict(talents, **{k: ch.model.TALENTS[k] for k in ("HS_BLOCK", "REDOUBT") if talents[k]})
    if timing_only:
        actions, power = theory.event_actions(ch, data, fight)
        evidence = dict(crusader_power=power)
    else:
        rules, evidence = theory.rules_for(ch, data, fight)
        actions = dict(rules.actions)
    if CRUSADER not in actions and CRUSADER in ch.spells and char["LEVEL"] >= af.learned_level(CRUSADER):
        rule = ch.spells[CRUSADER]
        cost = rule.get("mana_cost") or theory.fallback(CRUSADER, data, 0)
        actions[CRUSADER] = theory.Action(cost=cost, cooldown=0, gcd=rule.get("gcd") or True)
    ranks = ch.bases.get(GROUND) or {}
    top = af.usable_rank(GROUND, ranks, char["LEVEL"])
    spells = {}
    for name, a in actions.items():
        tick = extra = None
        lower = re.fullmatch(re.escape(GROUND) + r" \(Rank (\d+)\)", name)
        if lower and top:
            row = ranks[int(lower[1])]
            tick = values["CONS_TICK"] * row["tick"] / ranks[top]["tick"]
            extra = row["extra_tick"]
        spells[name] = ps.Spell(cost=a.cost or 0.0, cooldown=a.cooldown or 0.0,
                                gcd=GCD if a.gcd is True else float(a.gcd or 0.0), family=a.family, tick=tick,
                                extra_tick=extra)
    bulwark = ch.spells.get(ps.BULWARK)
    if bulwark and bulwark.get("mana_cost"):
        spells[ps.BULWARK] = ps.Spell(cost=bulwark["mana_cost"], cooldown=bulwark.get("cooldown") or ps.BULWARK_CD,
                                      gcd=GCD if bulwark.get("gcd") is True else float(bulwark.get("gcd") or 0))
    spells.update(defensive_spells(ch.spells))
    hammer = ch.spells.get(ps.HAMMER)
    if hammer and hammer.get("mana_cost") and hammer.get("cast_time"):
        spells[ps.HAMMER] = ps.Spell(cost=hammer["mana_cost"], cooldown=hammer.get("cooldown") or HAMMER_CD,
                                     gcd=GCD, cast_time=hammer["cast_time"])
    wisdom = ch.spells.get(ps.WISDOM) or {}
    if ps.WISDOM not in spells and wisdom.get("mana_cost"):
        spells[ps.WISDOM] = ps.Spell(cost=wisdom["mana_cost"], gcd=GCD)
    if formulas:
        table = ps.formula_table(char["LEVEL"], char["HIT"], char["CRIT"], char.get("EXP") or 0.0)
    else:
        table = ps.fixed_table(values)
    shield, crusader = ch.spells.get(SHIELD) or {}, ch.spells.get(CRUSADER) or {}
    creed_ranks = round((talents["HSTRIKE_THREAT"] - 1) / IRON_CREED_THREAT)
    setup = ps.Setup(char=char, talents=talents, values=values, spells=spells, table=table,
                     crusader_power=evidence["crusader_power"], iron_creed=IRON_CREED_DR * max(0, creed_ranks),
                     forbearance_seconds=(bulwark or {}).get("forbearance") or ps.FORBEARANCE_SECONDS,
                     shield_charges=int(shield.get("charges") or 4),
                     shield_seconds=shield.get("duration") or 10.0,
                     crusader_seconds=crusader.get("judgement_duration") or 40.0,
                     seal_seconds=values["SEAL_DUR"],
                     grave_chance=ps.GRAVE_CHANCE if getattr(ch, "grave", False) else 0.0,
                     wisdom_seal_mana=wisdom.get("melee_mana") or 0.0,
                     wisdom_judged_mana=wisdom.get("judgement_mana") or 0.0)
    return setup, evidence


def ground_ids(ch, setup):
    """Consecration's spell ID -> the name of that rank among the setup's spells."""
    ranks = ch.bases.get(GROUND) or {}
    top = af.usable_rank(GROUND, ranks, setup.char["LEVEL"])
    out = {}
    for rank, row in ranks.items():
        name = GROUND if rank == top else f"{GROUND} (Rank {rank})"
        if name in setup.spells and row.get("spell_id") is not None:
            out[row["spell_id"]] = name
    return out


def _no_melee(times, length, speed):
    """(start, end) stretches of a recorded pull without your melee, from the times of your white swings: a gap
    longer than the swing time plus GAP_SLACK. A stretch starts half a swing time after the swing before it, so
    the simulated swing that stands for that one lands outside it whether it runs a little early or late."""
    if not times:
        return ((0.0, length),)
    windows = []
    if times[0] > 0:
        windows.append((0.0, times[0]))
    for a, b in zip(times, times[1:]):
        if b - a > speed + GAP_SLACK:
            windows.append((a + speed / 2, b))
    if length - times[-1] > speed + GAP_SLACK:
        windows.append((times[-1] + speed / 2, length))
    return tuple(windows)


def recorded_stuns(trace):
    """Ignore incomplete windows. A boss can resist the cast or shorten a stun."""
    starts, windows = {}, defaultdict(list)
    for aura in trace.get("aura_events", ()):
        if aura["name"] != ps.JUSTICE or aura.get("kind") != "DEBUFF":
            continue
        guid = aura["target"]
        if aura["event"] == "applied":
            starts[guid] = aura["t"]
        elif aura["event"] == "removed":
            begin = starts.pop(guid, None)
            if begin is not None and begin < aura["t"]:
                windows[guid].append((begin, aura["t"]))
    return windows


def recorded_heals(trace):
    """Only include the pull itself, even when the trace extends past its end."""
    return [h for h in trace.get("self_heals", ()) if h["amount"] > 0 and 0 <= h["t"] <= trace["length"]]


def rival_curve(hits, end=None):
    """The highest other player's cumulative threat on one enemy, from its recorded (second, source, damage) hits
    by players and pets (rotation_observations other_damage). Threat is taken as equal to damage: class and stance
    threat modifiers and healing threat are not in the log, and leaving them out overstates rogues (0.71 in
    Classic) and understates a warrior in Defensive Stance, a judgement. None when nobody else hit it."""
    if not hits:
        return None
    totals, top, times, curve = Counter(), 0.0, [], []
    for t, source, amount in sorted(hits):
        totals[source] += amount
        if totals[source] > top:
            top = totals[source]
            times.append(t)
            curve.append(top)
    return ps.PartyDamage(tuple(times), tuple(curve), times[-1] if end is None else end, 0.0)


def recorded_pull(trace, cond, setup, ids, own_mp5=0.0, attack_power=None, ap_per_dps=14, white_bases=(),
                  swing_seconds=None, behind_share=None, dual_wield=()):
    """(Setup, Encounter, Start, casts, notes) that replay one recorded pull (a rotation_observations timeline and
    its rotation_conditions). own_mp5 is the mana per 5 seconds from items and your own auras; the pull's camp
    Mana Well is added to it. attack_power is the pull's reading at its start, on the character sheet's scale:
    the weapon's damage moves with its distance from the sheet's. white_bases are the pull's landed white swings
    before armor and crits; with WHITE_SAMPLE or more of them their mean replaces that (the reading at the start
    misses a proc or a weapon change during the pull). swing_seconds is the pull's time between swings.
    behind_share is the chance that a swing with no recorded position comes from behind you; by default the
    pull's placed swings shrunk toward its band's share (pull_rules.pull_behind).
    dual_wield holds the creature ids with a weapon in each hand (enemy_profiles)."""
    notes = []
    length = trace["length"]
    char = dict(setup.char)
    # The recorded maximum includes temporary buffs. Do not infer it from absorbed damage.
    hp = next((c["max_hp"] for c in trace["casts"] if c["name"] == ps.BULWARK and c.get("max_hp")), None)
    if hp:
        char["HP"] = hp
    if attack_power is not None:
        shift = (attack_power - char["AP"]) / ap_per_dps * (char.get("W_SPEED") or char["SPEED"])
        char.update(AP=attack_power, W_MIN=char["W_MIN"] + shift, W_MAX=char["W_MAX"] + shift)
    if len(white_bases) >= WHITE_SAMPLE:
        shift = statistics.mean(white_bases) - (char["W_MIN"] + char["W_MAX"]) / 2
        char.update(W_MIN=char["W_MIN"] + shift, W_MAX=char["W_MAX"] + shift)
    if swing_seconds:
        char["SPEED"] = swing_seconds
    if cond["spell_power"] is not None:
        char["SP"] = cond["spell_power"]
    if cond["max_mana"]:
        char["MANA"] = cond["max_mana"]
    char["MP5"] = own_mp5 + cond["camp_mp5"] + (cond.get("blessing_mp5") or 0)
    # Mana from outside is replayed at its logged times, and only modeled damage is compared.
    values = dict(setup.values, MANA_SPRING=0.0, CONST_DPS=0.0)
    fury = cond["righteous_fury"]
    if fury["changes"]:
        notes.append("Righteous Fury changed during the pull")
    # A cast outside the model still costs its mana and starts the five-second rule. The log gives a cost before
    # your discounts, so it is scaled by the discount the modeled casts of this pull show.
    paid = [setup.spells[c["name"]].cost / c["native_cost"] for c in trace["casts"]
            if c["name"] in setup.spells and c["native_cost"] and setup.spells[c["name"]].cost]
    discount = statistics.median(paid) if paid else 1.0
    # A recorded heal on yourself lands as recorded (Encounter.self_heals) and Lay on Hands' mana as recorded
    # (mana_events), so their casts replay as unmodeled ones that only pay their mana.
    spells = {n: s for n, s in setup.spells.items() if s.heal is None and not s.lay_on_hands}
    held = {n: s for n, s in setup.spells.items() if n not in spells}
    modeled = set(spells)
    for c in trace["casts"]:
        if c["name"] not in spells and c["name"] != GROUND:
            spells[c["name"]] = ps.Spell(cost=round((c["native_cost"] or 0) * discount), gcd=0.0,
                                         cooldown=ps.BULWARK_CD if c["name"] == ps.BULWARK else 0)
    # Retribution Aura is off in a pull where three or more swings landed on you and it hit nothing.
    landed = sum(1 for e in trace["incoming"] if e["event"] == "SWING_DAMAGE")
    if landed >= 3 or any(e["name"] == RET_AURA for e in trace["damage"]):
        values["RET"] = any(e["name"] == RET_AURA for e in trace["damage"])
    setup = replace(setup, char=char, values=values, spells=spells, held_spells=held,
                    righteous_fury=fury["start"] is not False,
                    fury_changes=tuple((t, on) for t, on in fury["changes"] if 0 <= t <= length),
                    spirit_mps=cond["snapshot_spirit_mana_per_second"])

    swings, ground_hits, first_hit = defaultdict(list), Counter(), {}
    # A swing that met an immunity (Divine Shield, Blessing of Protection) or an evading enemy rolls nothing
    # on the hit table, so the replay leaves it out.
    for e in trace["incoming"]:
        if e.get("miss_type") in NO_ROLL:
            continue
        swings[e["target"]].append(e)
    if behind_share is None:
        behind_share = ps.pull_behind([e.get("behind") for rows in swings.values() for e in rows],
                                      ps.band_behind(max(1, len(trace["targets"]))))
    skipped = sum(1 for e in trace["incoming"] if e.get("miss_type") in NO_ROLL)
    if skipped:
        notes.append(f"{skipped} enemy swings met an immunity and are left out")
    for e in trace["damage"]:
        if e["name"] == GROUND:
            ground_hits[e["target"]] += 1
    for e in trace["melee"]:
        first_hit.setdefault(e["target"], e["t"])
    swing_kills = {e["target"] for e in trace["damage"] if e["name"] == "Melee" and e.get("killing")}
    known = [t["level"] for t in trace["targets"].values() if t["level"] is not None]
    usual = Counter(known).most_common(1)[0][0] if known else setup.char["LEVEL"]
    armor_of = {t["npc_id"]: t["armor"] for t in trace["targets"].values() if t["armor"] is not None}
    bases = [e["base"] for e in trace["incoming"] if e["event"] == "SWING_DAMAGE" and e["base"]]
    # A miss lacks a raw hit size. In mixed packs the other enemies can hit much harder.
    # Three samples is a judgement for estimating spread. See the held-out swings in parser validation.
    by_kind = defaultdict(list)
    schools = defaultdict(set)
    for guid, target in trace["targets"].items():
        # Misses carry no school. Use landed swings of this creature ID in the
        # same pull. Never group unrelated creatures with missing IDs.
        schools[target["npc_id"] or guid].update(e["school"] for e in swings[guid] if e.get("school"))
        if target["npc_id"] and target["level"]:
            by_kind[target["npc_id"], target["level"]].extend(
                e["base"] for e in swings[guid] if e.get("base"))
    stuns = recorded_stuns(trace)
    wisdom_left = {a["target"]: a["remaining"] for a in trace["carry_in"]["auras"]
                   if a["name"] == WISDOM_JUDGED and a.get("remaining")}
    rows = []
    for guid, t in trace["targets"].items():
        if t["first"] is None or t["last"] is None:
            continue
        mine = [e["base"] for e in swings[guid] if e["event"] == "SWING_DAMAGE" and e["base"]]
        known_schools = schools[t["npc_id"] or guid]
        sample = mine if len(mine) >= 3 else by_kind.get((t["npc_id"], t["level"]), ())
        if len(sample) < 3:
            sample = bases
        mean = statistics.mean(sample) if sample else 0.0
        spread = min(0.5, 1.7 * statistics.pstdev(sample) / mean) if len(sample) > 1 and mean else 0.15
        level = t["level"] if t["level"] is not None else usual
        armor = t["armor"] if t["armor"] is not None else armor_of.get(t["npc_id"], af.mob_armor(level))
        end = min(length, t["death"] if t["death"] is not None else t["last"]) + LEAVE_MARGIN
        rows.append((first_hit.get(guid, float("inf")), end, guid, ps.Mob(
            level=level, name=t["name"], guid=guid, armor=armor, swing=mean, spread=spread, arrive=max(0.0, t["first"]),
            leave=end, in_ground=ground_hits[guid] > 0, dual_wield=t["npc_id"] in dual_wield,
            behind=tuple(e.get("behind") for e in swings[guid]),
            stuns=tuple(stuns.get(guid, ())),
            defender_armor=tuple(e.get("defender_armor") for e in swings[guid]),
            swing_bases=tuple(e.get("base") for e in swings[guid]),
            swing_school=next(iter(known_schools)) if len(known_schools) == 1 else 1,
            swing_times=tuple(e["t"] for e in swings[guid]), killed_by_swing=guid in swing_kills,
            rival=rival_curve(t.get("other_damage")), wisdom_left=max(0.0, wisdom_left.get(guid, 0.0)))))
    rows.sort(key=lambda r: r[:2])
    index = {guid: i for i, (_, _, guid, _) in enumerate(rows)}
    mobs = tuple(r[3] for r in rows)
    # Your white swings go where your recorded swings went: each change of target in the log is a switch, so a
    # Judgement of Wisdom or of the Crusader on one enemy meets the swings you made on it.
    switches, previous = defaultdict(list), None
    for e in sorted(trace["melee"], key=lambda e: e["t"]):
        if e["target"] != previous and e["target"] in index:
            switches[index[e["target"]]].append(e["t"])
        previous = e["target"]
    mobs = tuple(replace(m, focus_at=switches[i][0], retarget=tuple(switches[i][1:])) if switches[i] else m
                 for i, m in enumerate(mobs))

    casts, ground_times = [], []
    for c in trace["casts"]:
        name = c["name"]
        if name == GROUND:
            name = ids.get(c["spell_id"], GROUND)
            ground_times.append(c["t"])
        when = c["t"]
        if name == ps.HAMMER and name in modeled:
            # The log's cast is the success. The simulator starts the cast and finishes it itself.
            when = max(0.0, when - (c.get("cast_elapsed") or setup.spells[name].cast_time * ps.gcd_scale(char)))
        casts.append((when, name, index.get(c.get("target"))))
    carry = trace["carry_in"]
    last_ground = carry["last_casts"].get(GROUND)
    if last_ground is not None and last_ground > -setup.ground_ticks * setup.ground_interval:
        ground_times.insert(0, last_ground)
    # Share of the ticks that reached an enemy that stood in Consecration at some point of the pull
    possible = 0
    for k, start in enumerate(ground_times):
        for tick in range(1, setup.ground_ticks + 1):
            when = start + tick * setup.ground_interval
            if when < 0 or when > length or (k + 1 < len(ground_times) and when > ground_times[k + 1] + 0.025):
                continue
            possible += sum(1 for m in mobs if m.in_ground and m.arrive <= when <= m.leave)
    share = min(1.0, sum(ground_hits.values()) / possible) if possible else 1.0

    speed = setup.char["SPEED"]
    encounter = ps.Encounter(mobs=mobs, max_seconds=length,
                             no_melee=_no_melee(sorted(e["t"] for e in trace["melee"]), length, speed),
                             ground_share=share, mana_events=recorded_mana_events(trace, setup),
                             self_heals=tuple((h["t"], h["amount"]) for h in recorded_heals(trace)),
                             extra_hits=tuple(e["t"] for e in trace["damage"] if e["name"] in EXTRA_ATTACKS),
                             behind_share=behind_share, other_hits=observations.other_hits(trace))

    auras = {a["name"]: a for a in carry["auras"]}
    seal = next((name for name in auras if name in ps.SEALS), None)
    shield = auras.get(SHIELD) or {}
    redoubt = auras.get("Redoubt") or {}
    refund = carry["last_mana_gains"].get("Shield Specialization")
    ground_left = max(0.0, setup.ground_ticks * setup.ground_interval + last_ground) if last_ground is not None else 0.0
    prior = next((c for c in reversed(trace["before"]) if c["name"] == GROUND), None)
    light = auras.get("Light's Fury", {})
    bulwark = auras.get(ps.BULWARK, {})
    start = ps.Start(
        lf_pool=light.get("pool") or 0, lf_left=light.get("remaining") or 0,
        bulwark_pool=bulwark.get("pool") or 0, bulwark_left=bulwark.get("remaining") or 0,
        forbearance_left=auras.get("Forbearance", {}).get("remaining") or 0,
        mana=cond["start_mana"], seal=seal, seal_left=(auras.get(seal) or {}).get("remaining"),
        shield_left=shield.get("remaining") or 0.0, shield_charges=shield.get("charges"),
        redoubt_left=redoubt.get("remaining") or 0.0, redoubt_charges=redoubt.get("charges"),
        cooldowns={n: left for n, left in carry["cooldowns"].items() if n in modeled},
        # The timeline counts the global cooldown of a cast before the pull without haste.
        gcd_left=max(0.0, carry["gcd"] - GCD * (1 - ps.gcd_scale(setup.char))), ground_left=ground_left,
        ground_spell=ids.get(prior["spell_id"], GROUND) if prior else GROUND,
        since_spend=-carry["last_spend"] if carry["last_spend"] is not None else None,
        refund_left=max(0.0, setup.values["SS_ICD"] + refund) if refund is not None else 0.0,
        creed_left=(auras.get(IRON_CREED) or {}).get("remaining") or 0.0)
    return setup, encounter, start, casts, notes


def hidden_blocks(trace):
    """Indices of absorbed melee swings with a subsequent block response from the player."""
    targets = {e["target"] for e in trace["incoming"] if e.get("miss_type") == "ABSORB"}
    if not targets:
        return set()
    # The parser's spike window (pulls.spike_after_block_s) is 120 ms, measured on 343 visible
    # blocks in Zul'Farrak. Using the same limit for Holy Shield is a judgement.
    candidates = defaultdict(list)
    for i, hit in enumerate(trace["incoming"]):
        if hit["target"] in targets and (hit.get("blocked") or hit.get("miss_type") in ("BLOCK", "ABSORB")):
            candidates[hit["target"]].append((hit, i))
    for hit in trace.get("incoming_damage", ()):
        if (hit["event"] not in observations.SWING_EVENTS and hit.get("target") in targets
                and (hit.get("blocked") or hit.get("miss_type") == "BLOCK")):
            candidates[hit["target"]].append((hit, None))
    # A visible block (including a special) takes priority. Each block can cause both kinds
    # of response, but cannot account for two responses of the same kind.
    times = {}
    for target, hits in candidates.items():
        hits.sort(key=lambda pair: (pair[0]["t"], pair[0].get("order", 0)))
        times[target] = [round(hit["t"] * 1000) for hit, _ in hits]
    used, hidden = set(), set()
    for answer in trace["damage"]:
        if answer["name"] not in (SHIELD, "Mithril Shield Spike"):
            continue
        target = answer["target"]
        if target not in times:
            continue
        at = round(answer["t"] * 1000)
        match = None
        for index in range(bisect_left(times[target], at - 120), len(times[target])):
            if times[target][index] > at:
                break
            hit, i = candidates[target][index]
            if "order" in hit and "order" in answer and hit["order"] >= answer["order"]:
                continue
            key = target, index, answer["name"]
            if key in used:
                continue
            if hit.get("miss_type") != "ABSORB":
                match = key, None
                break
            if match is None:
                match = key, i
        if match is not None:
            key, i = match
            used.add(key)
            if i is not None:
                hidden.add(i)
    return hidden


def observed_ogre(trace, effect):
    """Integrate recorded charges over time, including stacks already up at the opening."""
    if effect is None:
        return {}
    last = area = gains = 0
    stacks, expires = effect.stacks, effect.duration - effect.age
    for aura in trace["aura_events"]:
        if aura["name"] != "Ogre Dominance":
            continue
        when = aura["t"]
        area += stacks * max(0, min(when, expires) - last)
        if aura["event"] in ("applied", "applied_dose"):
            gains += 1
        if aura["event"] == "removed":
            stacks = 0
        elif not aura.get("charges"):
            return {}
        else:
            stacks = aura["charges"]
        last, expires = when, when + effect.duration
    return dict(gains=gains, seconds=area + stacks * max(0, min(trace["length"], expires) - last))


def observed(trace, setup):
    """What the log shows for one pull, in the simulator's terms."""
    damage = dict.fromkeys(ps.SOURCES, 0.0)
    by_fury = {True: Counter(), False: Counter()} if setup.fury_changes else None
    for e in trace["damage"]:
        source = SOURCE_OF.get(e["name"], "other")
        damage[source] += e["amount"]
        if by_fury:
            active = setup.righteous_fury
            for when, on in setup.fury_changes:
                if when <= e["t"]:
                    active = on
            by_fury[active][source] += e["amount"]
    swings = [e for e in trace["incoming"] if e.get("miss_type") not in NO_ROLL]
    landed = [e for e in swings if e["event"] == "SWING_DAMAGE"]
    missed = Counter(e.get("miss_type") for e in swings if e["event"] == "SWING_MISSED")
    refunds = [e for e in trace["mana_changes"] if e["name"] == "Shield Specialization"]
    mana_end, mana_exclusion = forecast_accuracy.ending_mana(trace, setup.char["MANA"])
    totals = Counter()
    for row in trace.get("absorbs", ()):
        totals[row["name"]] += row["amount"]
    other_absorb = sorted({a["name"] for a in [*trace["carry_in"]["auras"], *trace["aura_events"]]
                           if a["name"] in OTHER_ABSORBS})
    # A block whose remainder Light's Fury absorbed whole is logged as absorbed. The shield spike and Holy Shield
    # still answer it, which is how it is counted here.
    hidden = len(hidden_blocks(trace))
    full_blocks = missed.get("BLOCK", 0) + hidden
    # Reckoning's extra attacks land in the same instant as the swing that releases them.
    times = sorted(e["t"] for e in trace["melee"])
    extra = sum(1 for a, b in zip(times, times[1:]) if b - a < 0.05)
    # Holy Shield's last charge is logged as the aura's removal: one that comes before its 10 seconds are up.
    shield_ends, applied = 0, None
    for a in trace["aura_events"]:
        if a["name"] == SHIELD and a["event"] in ("applied", "refresh"):
            applied = a["t"]
        elif a["name"] == SHIELD and a["event"] == "removed":
            if applied is not None and a["t"] - applied < setup.shield_seconds - 0.2:
                shield_ends += 1
            applied = None
    heals = recorded_heals(trace)
    return dict(
        damage=damage, damage_by_fury=by_fury,
        self_healing=sum(h["amount"] - h["over"] for h in heals) if heals else None,
        resolve=trace.get("resolve", {}) if setup.resolve else None,
        ogre=observed_ogre(trace, setup.ogre),
        melee=sum(e["amount"] for e in landed),
        other=sum(e["amount"] for e in trace["incoming_damage"]
                  if not e["event"].startswith("SWING") and not e.get("miss_type")),
        absorbed=totals["Light's Fury"] if "absorbs" in trace else None,
        bulwark=totals[ps.BULWARK] if "absorbs" in trace else None,
        blocks=sum(1 for e in landed if e["blocked"]) + full_blocks,
        miss=missed.get("MISS", 0), dodge=missed.get("DODGE", 0), parry=missed.get("PARRY", 0),
        swings_out=len(trace["melee"]), extra_attacks=extra,
        redoubt=sum(1 for a in trace["aura_events"] if a["name"] == "Redoubt" and a["event"] in ("applied", "refresh")),
        shield_blocks=sum(1 for a in trace["aura_events"] if a["name"] == SHIELD and a["event"] == "removed_dose")
        + shield_ends,
        crits=sum(1 for e in landed if e["crit"]), swings=len(swings),
        refunds=len(refunds), refund_mana=sum(e["amount"] for e in refunds),
        mana_end=mana_end, mana_exclusion=mana_exclusion, other_absorb=other_absorb,
        shield_hits=sum(1 for e in trace["damage"] if e["name"] == SHIELD),
        seal_hits=sum(1 for e in trace["damage"] if e["name"] == FURY))


def observed_threat(obs, setup, *, include_other=False):
    """Apply the same aura timeline to recorded damage as to the simulated hits."""
    groups = obs.get("damage_by_fury") or {setup.righteous_fury: obs["damage"]}
    total = 0.0
    for active, amounts in groups.items():
        mult = ps.threat_multipliers(setup, active)
        total += sum(amount * mult[source] for source, amount in amounts.items()
                     if include_other or source != "other")
    return total


# what a validation compares: label, value from observed(), value from a pull_sim.Result
MEASURES = (
    ("Modeled threat", None, lambda r: r.threat),
    ("Damage dealt", lambda o: sum(v for k, v in o["damage"].items() if k != "other"),
     lambda r: sum(v for k, v in r.damage_by_source.items() if k != "other")),
    *((SOURCE_NAMES[s], (lambda o, s=s: o["damage"][s]), (lambda r, s=s: r.damage_by_source[s]))
      # Exorcism is conditional on a supplied type and rank. Historical replays lack both. Healing deals no damage.
      for s in ps.SOURCES if s not in ("other", "exorcism", "heal")),
    ("Melee damage taken", lambda o: o["melee"], lambda r: r.taken["melee"]),
    ("Effective healing from recorded self-heals", lambda o: o["self_healing"],
     lambda r: r.healing.get("self", 0) - r.healing.get("self_over", 0)),
    ("Resolve heals", lambda o: o["resolve"].get("count", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve_procs", 0)),
    ("Resolve gross healing", lambda o: o["resolve"].get("gross", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve", 0)),
    ("Resolve effective healing", lambda o: o["resolve"].get("effective", 0) if o["resolve"] is not None else None,
     lambda r: r.healing.get("resolve", 0) - r.healing.get("resolve_over", 0)),
    ("Ogre Dominance gains", lambda o: o["ogre"].get("gains"), lambda r: r.counts.get("ogre_gains", 0)),
    ("Ogre Dominance stack-seconds", lambda o: o["ogre"].get("seconds"), lambda r: r.counts.get("ogre_seconds", 0)),
    ("Your white swings", lambda o: o["swings_out"], lambda r: r.counts["swings_out"]),
    ("Reckoning attacks", lambda o: o["extra_attacks"], lambda r: r.counts["extra_attacks"]),
    ("Blocks", lambda o: o["blocks"], lambda r: r.counts["block"]),
    ("Enemy misses", lambda o: o["miss"], lambda r: r.counts["miss"]),
    ("Dodges", lambda o: o["dodge"], lambda r: r.counts["dodge"]),
    ("Parries", lambda o: o["parry"], lambda r: r.counts["parry"]),
    ("Crits taken", lambda o: o["crits"], lambda r: r.counts["crit"]),
    ("Redoubt procs", lambda o: o["redoubt"], lambda r: r.counts["redoubt"]),
    ("Holy Shield blocks", lambda o: o["shield_blocks"], lambda r: r.counts["shield_blocks"]),
    ("Absorbed by Light's Fury", lambda o: o["absorbed"], lambda r: r.taken["absorbed"]),
    ("Absorbed by Templar's Bulwark", lambda o: o["bulwark"], lambda r: r.taken["bulwark"]),
    ("Shield Specialization refunds", lambda o: o["refunds"], lambda r: r.counts["refunds"]),
    ("Mana at the end", lambda o: o["mana_end"], lambda r: r.mana_end),
)


def compare(obs, results, setup, encounter, start):
    """Per measure: the log's value and the simulated mean, standard deviation and 5th-95th percentile range."""
    rows = {}
    for label, seen, run in MEASURES:
        if label == "Modeled threat":
            value = observed_threat(obs, setup)
        else:
            value = seen(obs)
        samples = [run(r) for r in results]
        stats = ps._stats(samples)
        # A single observed fight is one draw. Compare each simulated draw to the mean of all the others.
        if len(samples) > 1:
            stats["expected_absolute_error"] = sum(abs(x - stats["mean"]) for x in samples) / (len(samples) - 1)
        rows[label] = dict(log=value, **stats)
    return rows


SAME_SESSION = 6 * 3600   # a snapshot taken up to this long before a pull counts as that pull's sheet (judgement)


def regen_sheet(snaps, start):
    """(snapshot, kind) whose Spirit regeneration a replay of the pull starting at `start` (local ISO time) uses.
    kind "before": the newest snapshot with a readable GetManaRegen taken at most SAME_SESSION seconds before
    the pull. kind "nearest": no such snapshot, so the one closest in time on either side. (None, None) when no
    snapshot has a time and a readable rate. The measured Spirit rate after the five-second rule matched the
    nearest earlier snapshot's GetManaRegen within 1% (docs/parser-validation.md, "Spirit regeneration timing")."""
    usable = [s for s in snaps if s.get("time") and rotation_conditions.spirit_income(s) is not None]
    if not usable:
        return None, None
    t = gear.fe.epoch_of(str(start))
    earlier = [s for s in usable if t - SAME_SESSION <= s["time"] <= t]
    if earlier:
        return max(earlier, key=lambda s: s["time"]), "before"
    return min(usable, key=lambda s: abs(s["time"] - t)), "nearest"


def recorded_crit(setup, snapshot, when, pulls, sheet_buffs=()):
    """The pull's crit chances when a crit buff was up at the pull's start and the sheet doesn't show it, or the sheet
    shows one that was gone. Rallying Cry at combat entry takes the crit of the snapshot of the time, when that
    snapshot has it too. Otherwise a buff of sheet_buffs (the export's removed buffs, with effects) that every
    pull started without takes its crit_pct off CRIT and HOLY_CRIT: a world buff that ended within a run left
    the 15 December Maraudon pulls after midnight 6% high on damage dealt (docs/parser-validation.md)."""
    ids = [gear.fe.pull_buff_ids(p) for p in pulls]
    if not pulls or any(x is None for x in ids):
        return setup
    # Spell 22888 adds ten crit points (Forever tooltip, constants.yaml).
    buffs = gear.fe.as_list((snapshot or {}).get("auras"))
    if (snapshot and 0 <= when - snapshot["time"] <= SAME_SESSION and all(22888 in x for x in ids)
            and any(a.get("spell_id") == 22888 for a in buffs if isinstance(a, dict))):
        stats = snapshot.get("stats") or {}
        crit = gear.fe.saved_num(stats.get("GetCritChance"))
        holy = gear.fe.saved_num(gear.fe.lua_array_value(stats.get("GetSpellCritChance"), 2))
        if any(n is None or not 0 <= n <= 100 for n in (crit, holy)):
            return setup
        return _with_crit(setup, crit, holy)
    gone = sum(b["effects"]["crit_pct"] for b in sheet_buffs
               if b.get("spell_id") is not None and (b.get("effects") or {}).get("crit_pct")
               and all(b["spell_id"] not in x for x in ids))
    if not gone:
        return setup
    holy = setup.char.get("HOLY_CRIT")
    return _with_crit(setup, max(0.0, setup.char["CRIT"] - gone), None if holy is None else max(0.0, holy - gone))


def _with_crit(setup, crit, holy):
    char = dict(setup.char, CRIT=crit, HOLY_CRIT=holy)
    table = ps.formula_table(char["LEVEL"], char["HIT"], crit, char.get("EXP") or 0.0)
    return replace(setup, char=char, table=table)


def recorded_creed(snapshot, when):
    """A rank of zero needs a complete accounting of spent points, including on trimmed saves."""
    if not snapshot or not 0 <= when - snapshot["time"] <= SAME_SESSION:
        return None
    tree = snapshot.get("talents") or {}
    if tree.get("staged") or tree.get("unnamed") or not tree.get("points"):
        return None
    ranks = {}
    for node in gear.fe.as_list(tree.get("nodes")):
        if not isinstance(node, dict):
            return None
        name, rank = node.get("name"), node.get("rank")
        if not isinstance(name, str) or not name or name in ranks or type(rank) is not int or rank < 0:
            return None
        ranks[name] = rank
    if sum(ranks.values()) != tree["points"] or ranks.get(IRON_CREED, 0) > 3:
        return None
    return ranks.get(IRON_CREED, 0)


def set_pieces(snapshot, config):
    if not snapshot or not config:
        return 0
    return sum(it.get("set_id") == config["set_id"] for it in gear.fe.as_list(snapshot.get("equipped"))
               if isinstance(it, dict))


def recorded_ogre(snapshot, trace, config):
    """Five-piece tooltip. An isolated refresh cannot establish the starting dose."""
    from defense_calibration import OGRE_ICD_MS
    if set_pieces(snapshot, config) < 5:
        return None
    for aura in trace["carry_in"]["auras"]:
        if aura["name"] == "Ogre Dominance":
            if not aura.get("charges"):
                return None
            return ps.Ogre(OGRE_ICD_MS / 1000, aura["charges"], -aura["t"])
    return ps.Ogre(OGRE_ICD_MS / 1000)


def recorded_resolve(snapshot, zone, config):
    """Replay the four-piece bonus only on a confirmed set and a measured zone."""
    from defense_calibration import RESOLVE_ICD_MS
    if not config or set_pieces(snapshot, config) < config["pieces"]:
        return None
    # Noncritical heals were all 44 in these two zones (290 of 290). The tooltip's
    # 14-22 range fits the other three (788 heals including crits). Krol'dok itself was mixed.
    if zone in ("Zul'Farrak", "Blackfathom Deeps"):
        return ps.Resolve(44, 44, RESOLVE_ICD_MS / 1000)
    if zone in ("Wailing Caverns", "The Hinterlands", "Stranglethorn Vale"):
        return ps.Resolve(14, 22, RESOLVE_ICD_MS / 1000)
    return None


def prepared_pulls(ch, data, db, consts, paths, formulas=True, *, damage_tail=0, dual_wield=(), regen_by_pull=False,
                   historical_build=False):
    """Every recorded pull of the export, ready to simulate: a list of dicts with the matched pair (saved, native),
    its timeline, and the Setup, Encounter, Start and recorded casts of recorded_pull(). A pull without a mana
    reading or enemies has only `skipped`. With regen_by_pull the Spirit rate comes from the snapshot of the
    day of each pull (regen_sheet(); the row's `regen` holds its id and kind), which checks the simulator against
    what happened. Without it every pull uses the character sheet `ch`, which is what advice for the current
    character needs. historical_build checks the preceding snapshot for Krol'dok bonuses and Iron Creed."""
    matched = gear.match_recordings(data, consts, paths)
    snaps = gear.fe.snapshots(db)
    traces = observations.extract_timelines(matched, consts, paths, spellbook_snapshots=[*snaps, ch.snap],
                                            damage_tail=damage_tail)
    addons = {p["id"]: p for p in gear.fe.recorded_pulls(db)}
    own_mp5 = gear.model_modes.merged(ch.model, data, "buff_independent")[0]["CHAR"]["MP5"]
    offsets = (data.get("checks") or {}).get("log_attack_power_offset") or {}
    out = []
    # Predict each pull from earlier observations in the same zone at the same enemy level.
    # Current-pull grants never enter its forecast.
    from rotation_cumulative import FURY_TUNING
    past = defaultdict(Counter)
    for saved, native in sorted(matched, key=lambda pair: pair[0]["start"]):
        trace = traces[saved["log"], saved["index"]]
        regen, kind = regen_sheet(snaps, saved["start"]) if regen_by_pull else (None, None)
        addon_pulls = [addons[i] for i in saved["addon_ids"] if i in addons]
        cond = rotation_conditions.conditions(
            trace, saved, native, ch.snap, consts, addon_pulls=addon_pulls,
            buff_info=db.get("buff_info", {}), regen_snapshot=regen)
        row = dict(saved=saved, native=native, trace=trace,
                   regen=dict(snapshot=regen.get("id"), kind=kind) if regen is not None else None)
        out.append(row)
        if cond["start_mana"] is None or not trace["targets"]:
            row["skipped"] = "no starting mana or no enemies"
            continue
        levels = [t["level"] for t in trace["targets"].values() if t["level"] is not None]
        fight = dict(ch.fight, N_MOBS=max(1, len(trace["targets"])))
        if levels:
            fight["MOB_LVL"] = Counter(levels).most_common(1)[0][0]
        base = event_setup(ch, fight, formulas)
        # The log's attack power runs a fixed amount above the sheet's (the export's log_attack_power_offset).
        log_ap, offset = (native.get("me_at_start") or {}).get("ap"), (offsets.get(saved["log"]) or {}).get("used")
        setup, encounter, start, casts, notes = recorded_pull(
            trace, cond, base, ground_ids(ch, base), own_mp5,
            attack_power=log_ap - offset if log_ap is not None and offset is not None else None,
            ap_per_dps=consts["conversions"]["AP_PER_DPS"],
            white_bases=(native.get("outgoing_white") or {}).get("bases") or (),
            swing_seconds=saved.get("swing_interval"),
            dual_wield=dual_wield)
        if historical_build:
            encounter = replace(encounter, replay_to_end=True)
            when = gear.fe.epoch_of(saved["start"])
            if addon_pulls and len(addon_pulls) == len(saved["addon_ids"]):
                last = max(addon_pulls, key=lambda p: p["start"])
                row["combat_exit"] = replay_mana.at_exit(trace, last, when, setup.char["MANA"])
            sheet = gear.fe.snapshot_at(snaps, when)
            if formulas and len(addon_pulls) == len(saved["addon_ids"]):
                # the recorded sheet holds the export snapshot's buffs; a buff-independent one has none to take off
                on_sheet = (data.get("buffs") or {}).get("removed") if getattr(ch, "which", None) == "recorded" else None
                buffed = recorded_crit(setup, sheet, when, addon_pulls, on_sheet or ())
                if buffed is not setup:
                    row["crit_snapshot"] = (sheet or {}).get("id")
                    setup = buffed
            rank = recorded_creed(sheet, when)
            if rank is not None:
                row["creed_rank"] = rank
                setup = replace(setup, iron_creed=IRON_CREED_DR * rank,
                                talents=dict(setup.talents, HSTRIKE_THREAT=1 + IRON_CREED_THREAT * rank))
            resolve = recorded_resolve(sheet, trace["zone"], consts.get("kroldok_resolve"))
            ogre = recorded_ogre(sheet, trace, consts.get("kroldok_resolve"))
            if ogre:
                setup = replace(setup, ogre=ogre)
                contacts = tuple(e["t"] for e in trace["incoming_damage"] if e.get("ogre_contact"))
                encounter = replace(encounter, special_contacts=contacts)
            if resolve:
                setup = replace(setup, resolve=resolve)
                specials = tuple(e["t"] for e in trace["incoming_damage"] if not e["event"].startswith("SWING")
                                 and (e.get("blocked") or e.get("miss_type") == "BLOCK"))
                encounter = replace(encounter, special_blocks=specials)
        if trace["start"] >= FURY_TUNING:
            mobs = []
            for mob in encounter.mobs:
                prior = past[trace["zone"], mob.level]
                if prior["damage"]:
                    mob = replace(mob, lf_share=prior["amount"] / prior["damage"])
                mobs.append(mob)
            encounter = replace(encounter, mobs=tuple(mobs))
            for guid, hit, amount in observations.fury_grants(trace):
                level = trace["targets"].get(guid, {}).get("level")
                if level:
                    past[trace["zone"], level].update(damage=hit, amount=amount)
        # Your health is tracked on every pull. A pull in which a party member healed you gets the fitted
        # healer (incoming_healing.GROUP_HEALER); the advice ranks survival by the lowest health (pick).
        encounter = replace(encounter, healer=incoming_healing.GROUP_HEALER if trace.get("party_heals") else None,
                            heal_per_second=encounter.heal_per_second or 0.0)
        health = native.get("health") or {}
        if health.get("max") and health.get("start") is not None:
            start = replace(start, health=setup.char["HP"] * health["start"] / health["max"])
        row.update(setup=setup, encounter=encounter, start=start, casts=casts, notes=notes, levels=sorted(set(levels)))
    return matched, out


def replay_health(row, *, override=None):
    """Use the pull's health for validation only. The opening health and mana share one native reading."""
    native, trace = row["native"], row["trace"]
    health = native.get("health") or {}
    cap, opening = health.get("max"), health.get("start")
    changes = tuple(trace.get("hp_changes", ()))
    previous = cap
    supported = True
    for _, maximum in changes:
        # One or two 15 HP increments between readings, as observed for Ogre Dominance.
        if not previous or maximum - previous not in (15, 30):
            supported = False
            break
        previous = maximum
    age = (native.get("mana") or {}).get("start_age_s")
    setup = row["setup"]
    # The one-second freshness limit is a judgement shared with forecast_accuracy.mana_bounds.
    if override is not None:
        reason = "HP override"
    elif age is None or not 0 <= age <= 1:
        reason = "no recent opening reading"
    elif not cap or cap != trace.get("player_max_hp") or not supported:
        reason = "unconfirmed maximum or unsupported change"
    elif opening is None or not 0 < opening <= cap:
        reason = "invalid opening health"
    else:
        setup = replace(setup, char=dict(setup.char, HP=cap), hp_changes=changes)
        minimum = min(opening / cap, trace["lowest_share"])
        return setup, replace(row["start"], health=opening), minimum, None
    start = row["start"]
    if override is not None:
        setup = replace(setup, char=dict(setup.char, HP=override))
        if cap and opening is not None:
            start = replace(start, health=override * opening / cap)
    return setup, start, None, reason


def with_priest_shields(trace, encounter):
    """Replay the priest's grants. Damage in each trial determines when a shield runs out."""
    name = observations.PRIEST_SHIELD
    grants = [(0., a["pool"], a["remaining"]) for a in trace.get("carry_in", {}).get("auras", ())
              if a["name"] == name and a.get("pool") and a.get("remaining")]
    for event in trace.get("aura_events", ()):
        if event["name"] != name or not event.get("pool"):
            continue
        t = event["t"]
        if event["event"] in ("applied", "refresh"):
            grants.append((t, event["pool"], t + observations.AURA_DURATIONS[name]))
        elif event["event"] == "removed" and grants:
            # Positive remaining capacity means expiration or cancellation. A zero balance
            # instead reflects the recorded hits, which change when the simulator rolls again.
            grants.append((t, 0., t))
    if not grants:
        return encounter
    # Melee uses raw swings. Spell hits arrive after external absorbs, so restore those
    # amounts before spending the simulated pool. A missing opening grant stays unknown.
    hits = Counter()
    for t, amount in encounter.other_hits:
        hits[t] += amount
    for t, amount in trace.get("priest_spell_absorbs", ()):
        latest = next((end for when, _, end in reversed(grants) if when <= t), None)
        if latest is not None and t < latest:
            hits[t] += amount
    return replace(encounter, priest_shields=tuple(grants), other_hits=tuple(sorted(hits.items())))


# Judgement for identifying melee abilities: at least ten isolated direct hits and 95% responses
# in logs before the Maraudon session. See parser validation for the held-out response counts.
PHYSICAL_MELEE_SPECIALS = frozenset({
    "Cleave", "Strike", "Bladestorm", "Mortal Strike", "Arcing Smash", "Shield Bash", "Ravenous Claw",
    "Wide Slash", "Crusader Strike", "Backstab", "Kick", "Trample", "Ravage", "Pummel",
})


# 273 isolated blocks of these melee attacks returned a spike. None of 39
# Shoot, Hooked Net, Throw or Boulder blocks did. Unknown attacks omit the spike.
SPIKE_SPECIALS = frozenset({"Strike", "Cleave", "Mortal Strike", "Trample", "Wide Slash", "Arcing Smash",
                            "Sinister Strike", "Gouge", "Hamstring", "Knock Away", "Uppercut"})


def validation_encounter(trace, encounter):
    """Retain the attacker for isolated melee abilities without reading the player's aura damage."""
    encounter = with_priest_shields(trace, encounter)
    # other_hits combines all spell damage at a timestamp. A second attack can leave
    # positive damage even if the first was fully absorbed, so skip ambiguous instants.
    spells = [e for e in trace.get("incoming_damage", ()) if not e["event"].startswith("SWING")]
    counts = Counter(e["t"] for e in spells)
    targets = {m.guid: i for i, m in enumerate(encounter.mobs) if m.guid}
    specials = []
    blocks = []
    for e in spells:
        # Bladestorm spent no Holy Shield charges in 55 isolated blocks with the shield up.
        if (e["event"] in ("SPELL_DAMAGE", "SPELL_MISSED") and e.get("target") in targets
                and e.get("name") != "Bladestorm" and (e.get("blocked") or e.get("miss_type") == "BLOCK")):
            blocks.append((e["t"], targets[e["target"]], e.get("name") in SPIKE_SPECIALS))
        if e["event"] != "SPELL_DAMAGE" or counts[e["t"]] != 1 or e.get("target") not in targets:
            continue
        if ((e.get("school") == 1 and e.get("name") in PHYSICAL_MELEE_SPECIALS)
                or (e.get("school") == 2 and e.get("name") == "Holy Strike")):
            specials.append((e["t"], targets[e["target"]]))
    if specials or blocks:
        return replace(encounter, melee_specials=tuple(specials), block_responses=tuple(blocks))
    return encounter


def unblocked_absorbs(trace, hidden):
    """Infer a non-block only for isolated absorbs observed through the entire spike response window."""
    # 3,355 of 3,361 visible isolated blocks in pulls with a spike answered within 120 ms.
    # A missing response is evidence only in the conditioned replay.
    spikes = [h for h in trace["damage"] if h["name"] == "Mithril Shield Spike"]
    if not spikes:
        return set()
    hits = defaultdict(list)
    for hit in trace["incoming"]:
        if hit.get("blocked") or hit.get("miss_type") in ("BLOCK", "ABSORB"):
            hits[hit["target"]].append(round(hit["t"] * 1000))
    for hit in trace.get("incoming_damage", ()):
        if hit["event"] not in observations.SWING_EVENTS and (hit.get("blocked") or hit.get("miss_type") in ("BLOCK", "ABSORB")):
            hits[hit["target"]].append(round(hit["t"] * 1000))
    unblocked = set()
    for i, hit in enumerate(trace["incoming"]):
        if i in hidden or hit.get("miss_type") != "ABSORB":
            continue
        at = round(hit["t"] * 1000)
        if at + 120 > round(trace["length"] * 1000):
            continue
        if sum(abs(t - at) <= 120 for t in hits[hit["target"]]) == 1:
            unblocked.add(i)
    return unblocked


def with_recorded_swings(trace, encounter):
    """Keep the enemy hit table results fixed for a second pass over the same pull."""
    hidden = hidden_blocks(trace)
    unblocked = unblocked_absorbs(trace, hidden)
    events = defaultdict(list)
    for i, swing in enumerate(trace["incoming"]):
        miss = swing.get("miss_type")
        if miss in NO_ROLL:
            continue
        result = None
        if miss in ("DODGE", "PARRY", "MISS", "BLOCK"):
            result = miss.lower()
        elif i in hidden:
            result = "block"
        elif miss == "ABSORB":
            result = "unblocked" if i in unblocked else "contact"
        elif swing["event"] == "SWING_DAMAGE":
            flags = [outcome for field, outcome in (("blocked", "block"), ("crit", "crit"), ("crushing", "crush"))
                     if swing.get(field)]
            # A blocked crit cannot be represented on the simulator's one-roll table.
            if len(flags) < 2:
                result = flags[0] if flags else "hit"
        events[swing["target"]].append((swing["t"], result))
    mobs = []
    for mob in encounter.mobs:
        rows = events.pop(mob.guid, [])
        if tuple(t for t, _ in rows) != mob.swing_times:
            raise ValueError("Recorded swing times do not match the replay enemy")
        mobs.append(replace(mob, swing_outcomes=tuple(outcome for _, outcome in rows)))
    if events:
        raise ValueError("Recorded swings have no matching replay enemy")
    return replace(encounter, mobs=tuple(mobs))


def swing_check(trace, setup, encounter, start, casts, runs, seed):
    fixed = with_recorded_swings(trace, encounter)
    outcomes = [value for m in fixed.mobs for value in m.swing_outcomes]
    results = ps.simulate(setup, fixed, start, casts=casts, runs=runs, seed=seed)
    contacts = outcomes.count("contact")
    unblocked = outcomes.count("unblocked")
    unknown = outcomes.count(None) + contacts + unblocked
    return dict(fixed=len(outcomes) - unknown, unknown=unknown, contacts=contacts, unblocked=unblocked,
                melee=statistics.mean(r.taken["melee"] for r in results),
                blocks=statistics.mean(r.counts["block"] for r in results),
                shield_blocks=statistics.mean(r.counts["shield_blocks"] for r in results),
                refunds=statistics.mean(r.counts["refunds"] for r in results),
                spike=statistics.mean(r.damage_by_source.get("shield_spike", 0) for r in results),
                shield=statistics.mean(r.damage_by_source.get("holy_shield", 0) for r in results),
                ogre_seconds=statistics.mean(r.counts["ogre_seconds"] for r in results) if setup.ogre else None,
                self_healing=statistics.mean(r.healing.get("self", 0) - r.healing.get("self_over", 0) for r in results))


def validate(data, db, consts, paths, formulas=True, runs=200, seed=0, which="recorded", overrides=None,
             *, sessions=None, check_swings=False):
    """Replay every recorded pull of the export. Returns dict(pulls=[...], summary={measure: ...})."""
    ch = theory.Character(data, db, consts, which=which, overrides=overrides)
    sample = enemy_profiles.replay_sample(sessions, data)
    dual = enemy_profiles.dual_wielders(sample)
    _, prepared = prepared_pulls(ch, data, db, consts, paths, formulas, regen_by_pull=True, dual_wield=dual,
                                 historical_build=True)
    pulls = []
    for row in prepared:
        saved, trace = row["saved"], row["trace"]
        if "skipped" in row:
            pulls.append(dict(index=saved["index"], log=saved["log"], skipped=row["skipped"]))
            continue
        setup, start, low, reason = replay_health(row, override=(overrides or {}).get("HP"))
        encounter = validation_encounter(trace, row["encounter"])
        results = ps.simulate(setup, encounter, start, casts=row["casts"], runs=runs, seed=seed)
        lowest = ps._stats([r.lowest_share for r in results])
        obs = observed(trace, setup)
        # Isolate costs and passive regeneration. Recorded returns cannot rank gear or rotations.
        fixed_setup = replace(setup, values=dict(setup.values, SS_REFUND=0), wisdom_seal_mana=0,
                              wisdom_judged_mana=0)
        fixed_encounter = replace(encounter, mana_events=recorded_mana_events(trace, setup, fixed=True))
        fixed = ps.Pull(fixed_setup, fixed_encounter, start, casts=row["casts"], seed=seed).run()
        issues = Counter(f"{name}: {re.sub(r'^[0-9]+ mana short$', 'mana short', what)}"
                         for r in results for _, name, what in r.issues)
        pulls.append(dict(
            index=saved["index"], log=saved["log"], start=saved["start"], seconds=trace["length"], regen=row["regen"],
            enemies=len(encounter.mobs), dual_wielders=sum(m.dual_wield for m in encounter.mobs),
            special_blocks=len(encounter.block_responses),
            creature_types=dict(Counter(trace["targets"][m.guid]["creature_type"] for m in encounter.mobs
                                        if trace["targets"].get(m.guid, {}).get("creature_type"))),
            opening_ogre=setup.ogre.stacks if setup.ogre else None, creed_rank=row.get("creed_rank"),
            crit_snapshot=row.get("crit_snapshot"),
            levels=row["levels"], start_mana=start.mana,
            health=dict(maximum=setup.char["HP"], start=start.health, changes=len(setup.hp_changes),
                        exclusion=reason, log_min=low,
                        simulated_min=lowest),
            fixed_refund_mana=fixed.mana_end, mana_exclusion=obs["mana_exclusion"],
            external_absorbs=trace.get("external_absorbs", {}),
            priest_absorbed=statistics.mean(r.taken.get("priest", 0.) for r in results)
                            if encounter.priest_shields else None,
            rows=compare(obs, results, setup, encounter, start),
            notes=row["notes"] + [f"{name} is unmodeled" for name in obs["other_absorb"]
                                  if name != ps.BULWARK and not (name == observations.PRIEST_SHIELD
                                                                 and encounter.priest_shields)],
            other_damage=obs["damage"]["other"], other_taken=obs["other"], other_absorbs=obs["other_absorb"],
            issues={k: v / len(results) for k, v in issues.items()}))
        if row.get("combat_exit"):
            pulls[-1]["combat_exit"] = replay_mana.compare_exit(
                row["combat_exit"], setup, encounter, fixed_setup, fixed_encounter, start, row["casts"], runs, seed)
        if check_swings:
            pulls[-1]["swing_check"] = swing_check(trace, setup, encounter, start, row["casts"], runs, seed)
    return dict(pulls=pulls, summary=summarize(pulls), runs=runs, formulas=formulas, level=ch.char["LEVEL"],
                history_sessions=len(sample), dual_wield_ids=sorted(dual),
                snapshot=data["snapshot"]["id"], zone=data["selection"].get("instance"))


def summarize(pulls):
    """Per measure over the replayed pulls: totals, the simulation's bias, the typical error of one pull and the
    share of pulls whose logged value is inside the simulated 5th-95th percentile range."""
    out = {}
    for label, _, _ in MEASURES:
        rows = [p["rows"][label] for p in pulls if "rows" in p and p["rows"][label]["log"] is not None]
        if not rows:
            continue
        log, sim = sum(r["log"] for r in rows), sum(r["mean"] for r in rows)
        errors = [abs(r["mean"] - r["log"]) for r in rows]
        inside = sum(1 for r in rows if r["p5"] - 1e-9 <= r["log"] <= r["p95"] + 1e-9)
        # how far the log is from the simulated mean, in simulated standard deviations (1 if the spread is right)
        z = [(r["log"] - r["mean"]) / r["sd"] for r in rows if r["sd"] > 0]
        expected = None
        if log and all("expected_absolute_error" in r for r in rows):
            expected = sum(r["expected_absolute_error"] for r in rows) / log
        out[label] = dict(pulls=len(rows), log=log, sim=sim, expected_error=expected, bias=(sim / log - 1) if log else None,
                          error=sum(errors) / log if log else None, inside=inside / len(rows),
                          z_rms=(sum(v * v for v in z) / len(z)) ** 0.5 if z else None)
    return out


def validation_lines(result, name):
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    done = [p for p in result["pulls"] if "rows" in p]
    sessions = result.get("history_sessions", 0)
    dual = sum(p.get("dual_wielders", 0) for p in done)
    weapons = (f"Miss rates from {sessions} other sessions identify {dual} enemies in these pulls as dual wielders."
               if sessions else "No independent history available. All enemies use the one-weapon miss rate.")
    lines = [f"# Pull simulator against the log: {result['zone'] or name}", "",
             f"{len(done)} recorded pulls of snapshot #{result['snapshot']} (level {result['level']:g}), each replayed "
             f"{result['runs']} times. Ability damage from {values}.", "",
             weapons, "",
             "Taken from the log: the enemies, their levels, armor, arrival and death, the times of their swings "
             "and the size of their hits before armor, your casts, the stretches without your melee, who stood in "
             "Consecration, mana from outside and blocks of special attacks. The simulation rolls ordinary swings, "
             "including hits, misses, critical hits and blocks. It models procs, absorbs and mana refunds.", "",
             "| Measure | Log, comparable pulls | Simulated | Bias | Typical error per pull | Simulated variation | Pulls inside the 5-95% range |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for label, s in result["summary"].items():
        variation = f"{s['expected_error']:.1%}" if s.get("expected_error") is not None else "n/a"
        bias = f"{s['bias']:+.1%}" if s["bias"] is not None else "n/a"
        error = f"{s['error']:.1%}" if s["error"] is not None else "n/a"
        lines.append(f"| {label} | {s['log']:,.0f} | {s['sim']:,.0f} | {bias} | {error} | {variation} | "
                     f"{s['inside']:.0%} of {s['pulls']} |")
    lines += ["", "Bias is the simulated total against the log's. The typical error is the sum over pulls of the "
              "distance between the simulated mean and the log, as a share of the log's total. Simulated variation uses the same "
              "denominator and compares each replay with the mean of the remaining replays. A pull's logged "
              "value should be inside the simulated 5-95% range about 90% of the time.", "",
              "## Each pull", "",
              "| Pull | Seconds | Enemies | Threat, log | Threat, simulated (5-95%) | Melee taken, log | "
              "Melee taken, simulated (5-95%) | Mana at the end, log | Mana, simulated (5-95%) |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for p in result["pulls"]:
        if "rows" not in p:
            lines.append(f"| {p['index']} | | | {p['skipped']} | | | | | |")
            continue
        t, m, e = (p["rows"][k] for k in ("Modeled threat", "Melee damage taken", "Mana at the end"))

        def cell(r):
            return f"{r['mean']:,.0f} ({r['p5']:,.0f}-{r['p95']:,.0f})"
        mana = f"{e['log']:,.0f}" if e["log"] is not None else "n/a"
        lines.append(f"| {p['index']} | {p['seconds']:.0f} | {p['enemies']} | {t['log']:,.0f} | {cell(t)} | "
                     f"{m['log']:,.0f} | {cell(m)} | {mana} | {cell(e)} |")
    external = [p for p in done if p.get("external_absorbs")]
    if external:
        lines += ["", "### Shields from other players", "",
                  "The log reports damage after these shields. The replay models Power Word: Shield "
                  "only with a recorded grant or a known opening balance.",
                  "", "| Shield | Pulls | Melee absorbed | Other damage absorbed |", "|---|---:|---:|---:|"]
        for name in sorted({n for p in external for n in p["external_absorbs"]}):
            values = [p["external_absorbs"][name] for p in external if name in p["external_absorbs"]]
            lines.append(f"| {name} | {len(values)} | {sum(v['melee'] for v in values):,.0f} | "
                         f"{sum(v['other'] for v in values):,.0f} |")
    priest = [p for p in done if p.get("priest_absorbed") is not None]
    if priest:
        total = sum(sum(p["external_absorbs"].get(observations.PRIEST_SHIELD, {}).values()) for p in priest)
        predicted = sum(p["priest_absorbed"] for p in priest)
        lines += ["", f"Power Word: Shield on {len(priest)} pulls with known grants absorbed {total:,.0f} "
                  f"damage in the log and {predicted:,.0f} in the replay."]
    if external or any(p.get("other_absorbs") for p in done):
        lines += ["", "### Melee damage by absorb coverage", "",
                  "| Bulwark or other shield observed | Pulls | Log | Simulated | Bias | Typical error | Simulated variation |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label, group in (
            ("Other player", external),
            ("Own or unattributed", [p for p in done if p.get("other_absorbs") and not p.get("external_absorbs")]),
            ("None observed", [p for p in done if not (p.get("other_absorbs") or p.get("external_absorbs"))]),
        ):
            row = summarize(group).get("Melee damage taken")
            if row and row["log"] and row["expected_error"] is not None:
                lines.append(f"| {label} | {len(group)} | {row['log']:,.0f} | {row['sim']:,.0f} | "
                             f"{row['bias']:+.1%} | {row['error']:.1%} | {row['expected_error']:.1%} |")
    kinds = Counter()
    for p in done:
        kinds.update(p.get("creature_types", {}))
    if kinds:
        enemies = sum(p["enemies"] for p in done)
        lines += ["", f"Creature types recorded for {sum(kinds.values())} of {enemies} replay enemies. "
                  f"English labels identified {kinds['Undead']} undead and {kinds['Demon']} demons. "
                  "Missing types remain unknown."]
    specials = sum(p.get("special_blocks", 0) for p in done)
    if specials:
        lines += ["", f"The replay uses {specials} recorded blocks of special attacks for charge use, refunds "
                  "and damage responses. The Blocks row counts ordinary swings. The Holy Shield blocks row includes both."]
    controlled = [p for p in done if "swing_check" in p]
    if controlled:
        fixed = sum(p["swing_check"]["fixed"] for p in controlled)
        unknown = sum(p["swing_check"]["unknown"] for p in controlled)
        contacts = sum(p["swing_check"].get("contacts", 0) for p in controlled)
        unblocked = sum(p["swing_check"].get("unblocked", 0) for p in controlled)
        lines += ["", "### Recorded enemy swing outcomes", "",
                  f"The second replay fixes {fixed} outcomes and rolls {unknown} uncertain ones. "
                  f"Of these, {contacts} full absorbs require contact but leave the block roll open. "
                  f"For {unblocked} isolated absorbs with no spike response in a pull with a spike, "
                  "the diagnostic assumes no block and still rolls for critical and crushing hits. "
                  "It still models mitigation, absorbs and procs. This checks damage after the hit table, "
                  "not whether the predicted hit chances are right.", "",
                  "| Measure | Pulls | Log | Normal replay | Fixed outcomes | Mean absolute error, normal | Mean absolute error, fixed |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label, key in (("Melee damage taken", "melee"), ("Blocks", "blocks"), ("Holy Shield blocks", "shield_blocks"),
                           ("Shield Specialization refunds", "refunds"), ("Shield spike", "spike"), ("Holy Shield", "shield"),
                           ("Effective healing from recorded self-heals", "self_healing"),
                           ("Ogre Dominance stack-seconds", "ogre_seconds")):
            matches = [(p["rows"][label], p["swing_check"][key]) for p in controlled
                       if key in p["swing_check"] and p["rows"][label]["log"] is not None]
            if not matches:
                continue
            normal = statistics.mean(abs(r["mean"] - r["log"]) for r, _ in matches)
            check = statistics.mean(abs(v - r["log"]) for r, v in matches)
            lines.append(f"| {label} | {len(matches)} | {sum(r['log'] for r, _ in matches):,.0f} | "
                         f"{sum(r['mean'] for r, _ in matches):,.1f} | {sum(v for _, v in matches):,.1f} | "
                         f"{normal:.2f} | {check:.2f} |")
    stacking = [p for p in done if p.get("opening_ogre") is not None and p["seconds"] > 0
                and p["rows"]["Ogre Dominance stack-seconds"]["log"] is not None]
    if stacking:
        rows = [(p["rows"]["Ogre Dominance stack-seconds"], p["seconds"]) for p in stacking]
        error = statistics.mean(abs(r["mean"] - r["log"]) / seconds for r, seconds in rows)
        carry = sum(p["opening_ogre"] > 0 for p in stacking)
        lines += ["", f"Ogre Dominance was active at the start of {carry} of {len(stacking)} comparable pulls. "
                  "Stack-seconds count each active stack for each second it lasts. "
                  f"Mean absolute error in average stacks per pull was {error:.2f}. "
                  "The health replay still uses recorded maximum health."]
    health = [p["health"] for p in done if p.get("health")]
    paired = [h for h in health if h["log_min"] is not None]
    if health:
        lines += ["", f"Lowest health compared on {len(paired)} of {len(health)} pulls. The log's lowest reading "
                  "can miss a dip between samples. The simulation checks after every hit."]
        if paired:
            error = statistics.mean(abs(h["simulated_min"]["mean"] - h["log_min"]) for h in paired)
            lines.append(f"Mean absolute difference from the log: {100 * error:.2f} percentage points of maximum health.")
        for reason, n in sorted(Counter(h["exclusion"] for h in health if h["exclusion"]).items()):
            lines.append(f"- {reason} ({n} pulls)")
    excluded = Counter(p["mana_exclusion"] for p in done if p.get("mana_exclusion"))
    if excluded:
        lines += ["", "Ending mana uses direct readings in the last second after costs and gains. "
                  "Excluded from ending mana only: " + ", ".join(f"{k} ({v})" for k, v in sorted(excluded.items())) + "."]
    buffed = sum(p.get("crit_snapshot") is not None for p in done)
    if buffed:
        lines += ["", f"Recorded melee and Holy crit with Rallying Cry on {buffed} pulls."]
    ranks = Counter(p.get("creed_rank") for p in done)
    fallback = ranks.pop(None, 0)
    if ranks:
        counts = ", ".join(f"rank {r} on {n}" for r, n in sorted(ranks.items()))
        lines += ["", f"Iron Creed from the preceding snapshot ({counts}). "
                  f"{fallback} pulls used the export rank without a confirmed prior rank."]
    kinds = Counter((p.get("regen") or {}).get("kind") for p in done)
    lines += ["", f"Spirit regeneration from the snapshot taken before each pull on {kinds['before']} pulls, from the "
              f"nearest snapshot in time on {kinds['nearest']} with none in the {SAME_SESSION // 3600} hours before, "
              f"and from the export's sheet on {kinds[None]}."]
    checks = [(p["fixed_refund_mana"], p["rows"]["Mana at the end"]["log"]) for p in done
              if "fixed_refund_mana" in p and p["rows"]["Mana at the end"]["log"] is not None]
    total = sum(log for _, log in checks)
    if total:
        error = sum(abs(fixed - log) for fixed, log in checks) / total
        lines += ["", f"With recorded net Shield Specialization and Wisdom returns, absolute ending mana error "
                  f"is {error:.1%} across {len(checks)} pulls. This diagnostic holds return amounts and times fixed."]
    lines += replay_mana.exit_lines(done)
    issues = Counter()
    for p in done:
        for k, v in p["issues"].items():
            issues[k] += v
    if issues:
        lines += ["", "Recorded casts the simulated state did not allow, per replay of all pulls: "
                  + "; ".join(f"{k} {v:.1f}" for k, v in issues.most_common()) + "."]
    notes = [f"pull {p['index']}: {n}" for p in done for n in p["notes"]]
    if notes:
        lines += ["", "Notes: " + "; ".join(notes) + "."]
    return lines


# ----- priority orders -----

def candidates(spells, single=False):
    """(order, keep Holy Shield's mana before Consecration) for every order of Seal of Fury, Holy Strike, Holy Shield
    and Consecration. Judgement and Swift Judgement come first: they are off the global cooldown. Lower
    Consecration ranks follow Consecration where the spellbook has them, and Seal of the Crusader opens against a
    single enemy."""
    core = [n for n in (FURY, STRIKE, SHIELD, GROUND) if n in spells]
    lower = sorted((n for n, sp in spells.items() if sp.family == GROUND and n != GROUND), reverse=True)
    judgements = [n for n in (JUDGE, SWIFT) if n in spells]
    for order in permutations(core):
        for crusader in ((False, True) if single and CRUSADER in spells else (False,)):
            names = ([CRUSADER] if crusader else []) + judgements + list(order)
            for reserve in ((False, True) if SHIELD in spells and GROUND in spells else (False,)):
                yield tuple(names), reserve
                if lower and GROUND in names:
                    at = names.index(GROUND) + 1
                    yield tuple(names[:at] + lower + names[at:]), reserve


def policy_for(order, reserve, spells, floor=0.0):
    """The Priority for an order. floor is mana every cast must leave; reserve adds Holy Shield's cost to what
    Consecration and Exorcism must leave."""
    keep = {n: floor for n in spells} if floor else {}
    if reserve and SHIELD in spells:
        keep.update({n: floor + spells[SHIELD].cost for n, sp in spells.items()
                     if (sp.family or n) in (GROUND, ps.EXORCISM)})
    return ps.Priority(order, reserve=keep)


def order_text(order):
    return " > ".join(n for n in order if n not in (JUDGE, SWIFT))


def _score(runs_by_pull, max_health=None):
    """Totals over pulls of the mean threat, damage taken and ending mana, with the threat's and the damage's
    standard errors. With each pull's maximum health (max_health) and tracked health, also the mean over pulls
    of the lowest health as a share of maximum (lowest) and its standard error; otherwise lowest is None."""
    threat = taken = mana = low = 0.0
    var_threat = var_taken = 0.0
    lows, var_low = [], 0.0
    for k, results in enumerate(runs_by_pull):
        t = ps._stats([r.threat for r in results])
        d = ps._stats([r.taken["melee"] + r.taken["other"] for r in results])
        threat, taken = threat + t["mean"], taken + d["mean"]
        var_threat, var_taken = var_threat + t["se"] ** 2, var_taken + d["se"] ** 2
        mana += sum(r.mana_end for r in results) / len(results)
        low += sum(r.low_mana for r in results) / len(results)
        if max_health and results[0].health_min is not None:
            h = ps._stats([max(0.0, r.health_min) / max_health[k] for r in results])
            lows.append(h["mean"])
            var_low += h["se"] ** 2
    lowest = sum(lows) / len(lows) if lows and len(lows) == len(runs_by_pull) else None
    return dict(threat=threat, taken=taken, mana_end=mana, low_mana=low, threat_se=var_threat ** 0.5,
                taken_se=var_taken ** 0.5, lowest=lowest,
                lowest_se=var_low ** 0.5 / len(lows) if lowest is not None else None)


def rank(cases, single=False, runs=30, seed=0, first_runs=6, keep=10, floors=None):
    """Simulate every candidate order on the cases [(Setup, Encounter, Start, fixed casts)] and return the rows
    sorted by threat. All candidates first get first_runs runs per case; the `keep` with the most threat and the
    `keep` that take the least damage then get `runs`. Every candidate meets the same dice (run k uses seed + k).
    floors gives, per case, mana that every cast must leave."""
    spells = cases[0][0].spells
    floors = floors or [0.0] * len(cases)

    health = [setup.char["HP"] for setup, _, _, _ in cases]

    def play(keys, n, offset):
        return [priority_trials.trials(case, {(o, r): policy_for(o, r, case[0].spells, floor) for o, r in keys},
                                       n, seed + offset) for case, floor in zip(cases, floors)]

    keys = list(candidates(spells, single))
    initial = play(keys, first_runs, 0)
    tried = [(o, r, _score([row[o, r] for row in initial], health)) for o, r in keys]
    by_threat = sorted(tried, key=lambda t: -t[2]["threat"])[:keep]
    by_taken = sorted(tried, key=lambda t: t[2]["taken"])[:keep]
    by_low = sorted(tried, key=lambda t: -(t[2]["lowest"] or 0.0))[:keep]
    chosen = {(o, r) for o, r, _ in by_threat + by_taken + by_low}
    extra = play(chosen, runs - first_runs, first_runs) if runs > first_runs else None
    rows = []
    for order, reserve in sorted(chosen):
        key = order, reserve
        samples = [row[key] + extra[i][key] if extra else row[key][:runs] for i, row in enumerate(initial)]
        rows.append(dict(order=order, reserve=reserve, **_score(samples, health)))
    rows.sort(key=lambda r: (-r["threat"], r["order"], r["reserve"]))
    return rows, len(tried)


def pick(rows, ceiling=None, close=0.005, floor=None):
    """The pick among ranked rows. Survival comes first: where the rows carry the lowest health (pulls with
    tracked health), only those whose mean lowest health is within two standard errors of the best row's, and of
    `floor` when given (the recorded casts' lowest health), stay; if none reaches the floor, those within two
    standard errors of the best. Damage taken then decides survival among them: of those that take no more
    damage than `ceiling` (two standard errors of slack), the ones within `close` of the most threat tie, and the
    tie goes to the least damage taken. Without a ceiling the limit is 2% above the least damage any remaining
    row takes. If no row is under the ceiling, the one that takes the least damage. Chris's order, 14 December
    2026: lowest health with the healer modeled first, damage taken (the healer's mana) next, then threat, then
    damage."""
    if rows and all(r.get("lowest") is not None for r in rows):
        best = max(rows, key=lambda r: r["lowest"])

        def near(r, level):
            return r["lowest"] >= level - 2 * (r["lowest_se"] ** 2 + best["lowest_se"] ** 2) ** 0.5
        safe = [r for r in rows if near(r, best["lowest"]) and (floor is None or near(r, floor))]
        rows = safe or [r for r in rows if near(r, best["lowest"])]
    if ceiling is None:
        ceiling = min(r["taken"] for r in rows) * 1.02
    allowed = [r for r in rows if r["taken"] <= ceiling + 2 * r["taken_se"]]
    if not allowed:
        return min(rows, key=lambda r: (r["taken"], r["order"], r["reserve"]))
    top = max(r["threat"] for r in allowed)
    return min((r for r in allowed if r["threat"] >= top * (1 - close)),
               key=lambda r: (r["taken"], -r["threat"], r["order"], r["reserve"]))


def group_advice(matched, prepared, runs=30, seed=0):
    """(zone, {group: profile}) for prepared_pulls()' pulls: each encounter group's recorded pulls played with
    every priority order, and the pick."""
    by_pair = {(row["saved"]["log"], row["saved"]["index"]): row for row in prepared}
    zone, groups = gear.encounter_groups(matched)
    profiles = {}
    for name, group in groups:
        rows = [by_pair[s["log"], s["index"]] for s, _ in group]
        rows = [r for r in rows if "skipped" not in r]
        if not rows:
            continue
        cases, recorded = [], []
        for r in rows:
            cases.append((r["setup"], r["encounter"], r["start"], fixed_casts(r)))
            recorded.append(ps.simulate(r["setup"], r["encounter"], r["start"], casts=r["casts"], runs=runs,
                                        seed=seed))
        actual = _score(recorded, [setup.char["HP"] for setup, _, _, _ in cases])
        single = all(len(enc.mobs) == 1 for _, enc, _, _ in cases)
        ranked, tested = rank(cases, single=single, runs=runs, seed=seed)
        best = pick(ranked, ceiling=actual["taken"], floor=actual["lowest"])
        # The same search where every cast must leave the mana your recorded casts ended the pull with
        floors = [sum(r.mana_end for r in results) / len(results) for results in recorded]
        matched_rows, _ = rank(cases, single=single, runs=runs, seed=seed, floors=floors)
        profiles[name] = dict(priority=list(best["order"]), reserve=best["reserve"], best=best, recorded=actual,
                              ranked=ranked, tested=tested, pulls=[r["saved"]["index"] for r in rows],
                              floors={(r["saved"]["log"], r["saved"]["index"]): f for r, f in zip(rows, floors)},
                              mana_matched=pick(matched_rows, ceiling=actual["taken"], floor=actual["lowest"]),
                              seconds=sum(r["trace"]["length"] for r in rows))
    return zone, profiles


def fixed_casts(row):
    """A prepared pull's casts outside the rotation, which keep their recorded times whatever the order."""
    spells = row["setup"].spells
    return [c for c in row["casts"] if c[1] not in MODELED and (spells[c[1]].family or c[1]) != GROUND]


def advise(data, db, consts, paths, formulas=True, runs=30, seed=0, which="recorded", overrides=None):
    """Per encounter group of the export: the recorded pulls played with every priority order, and the pick."""
    ch = theory.Character(data, db, consts, which=which, overrides=overrides)
    matched, prepared = prepared_pulls(ch, data, db, consts, paths, formulas)
    zone, profiles = group_advice(matched, prepared, runs, seed)
    return dict(zone=zone, snapshot=data["snapshot"]["id"], level=ch.char["LEVEL"],
                combat_levels=data["selection"]["pull_levels"], profiles=profiles, runs=runs, formulas=formulas)


MODELED = (FURY, CRUSADER, ps.WISDOM, STRIKE, SHIELD, GROUND, JUDGE, SWIFT)


def _against(value, base):
    """value against base as a signed percent, or "-" for a base of 0 (a group whose recorded casts took no
    damage in the simulation)."""
    return f"{value / base - 1:+.1%}" if base else "-"


def _taken_text(row, actual):
    if actual["taken"]:
        return f"damage taken {_against(row['taken'], actual['taken'])}"
    return f"damage taken {row['taken']:.0f} against 0 recorded"


def _row_cells(r, base, seconds):
    return (f"{r['threat'] / seconds:.1f} | {_against(r['threat'], base['threat'])} | {r['taken'] / seconds:.1f} | "
            f"{_against(r['taken'], base['taken'])} | {r['mana_end']:.0f} | {r['low_mana'] / seconds:.0%}")


def advice_lines(result):
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    lines = [f"# Priority orders from the pull simulator: {result['zone']}", "",
             f"Snapshot #{result['snapshot']}, level {result['level']:g}. Each recorded pull is played {result['runs']} "
             f"times per order with the enemies, their swings, your movement and your mana as recorded; only your "
             f"casts change. Ability damage from {values}. Judgement and Swift Judgement are cast between global "
             "cooldowns whenever they are ready. The pick keeps your lowest health within two standard errors of the "
             "best order's and of your recorded casts' (survival first), takes no more damage than your recorded "
             "casts do in the same simulation; among such orders, those within 0.5% of the most modeled threat tie "
             "and the tie goes to the least damage taken. A simulated order casts in the instant an ability is ready and spends "
             "mana down to nothing, so read its gain over your casts as an upper limit. The mana-matched line is "
             "the same search where every cast must leave the mana your recorded casts ended that pull with.", ""]
    for name, p in result["profiles"].items():
        lines += profile_lines(name, p)
    return lines


def profile_lines(name, p, heading="##"):
    """One encounter group of group_advice(): the pick, the table of orders and the mana-matched pick."""
    best, actual, seconds = p["best"], p["recorded"], p["seconds"]
    se = (best["threat_se"] ** 2 + actual["threat_se"] ** 2) ** 0.5

    def threat_text(row, uncertainty=False):
        if not actual["threat"]:
            return f"threat {row['threat']:.0f} against 0 recorded"
        error = f" (+/- {se / actual['threat']:.1%})" if uncertainty else ""
        return f"threat {_against(row['threat'], actual['threat'])}{error}"

    count = f"{len(p['pulls'])} pull" + ("" if len(p["pulls"]) == 1 else "s")
    health = actual.get("lowest") is not None

    def cells(r):
        return _row_cells(r, actual, seconds) + (f" | {r['lowest']:.0%}" if health else "")
    lines = [f"{heading} {name} ({count}, {seconds:.0f} s)", "",
             f"Pick: **{order_text(best['order'])}**"
             + (", keeping Holy Shield's mana before Consecration." if best["reserve"] else "."),
             f"Against your recorded casts: {threat_text(best, True)}, {_taken_text(best, actual)}, "
             + (f"lowest health {best['lowest']:.0%} ({actual['lowest']:.0%} recorded), " if health else "")
             + f"{best['mana_end'] / len(p['pulls']):.0f} mana left per pull "
             f"({actual['mana_end'] / len(p['pulls']):.0f} recorded).", "",
             "| Order | Threat per second | vs recorded | Damage taken per second | vs recorded | "
             "Mana left, all pulls | Time below cheapest paid GCD spell cost |" + (" Lowest health |" if health else ""),
             "|---|---:|---:|---:|---:|---:|---:|" + ("---:|" if health else ""),
             f"| Your recorded casts | {cells(actual)} |"]
    for r in p["ranked"][:6]:
        mark = " (pick)" if r is best else ""
        keep = ", Holy Shield mana kept" if r["reserve"] else ""
        lines.append(f"| {order_text(r['order'])}{keep}{mark} | {cells(r)} |")
    if best not in p["ranked"][:6]:
        keep = ", Holy Shield mana kept" if best["reserve"] else ""
        lines.append(f"| {order_text(best['order'])}{keep} (pick) | {cells(best)} |")
    m = p["mana_matched"]
    lines += ["", f"Mana-matched: {order_text(m['order'])}"
              + (", Holy Shield mana kept" if m["reserve"] else "")
              + f": {threat_text(m)}, {_taken_text(m, actual)}, "
              f"{m['mana_end'] / len(p['pulls']):.0f} mana left per pull.",
              f"{p['tested']} orders tested."
              + (" Lowest health is the mean over pulls of each pull's lowest, as a share of maximum, with the "
                 "group's healer modeled on pulls where a party member healed you." if health else ""), ""]
    return lines


# ----- described pulls -----

def described_pull(setup, fight, mobs, length, start_mana=0.8, first_death=0.5, ground_share=1.0):
    """(Setup, Encounter, Start) for `mobs` enemies of the model's FIGHT values: each swings for MOB_RAW_HIT every
    MOB_SPEED seconds on average over the pull, BEHIND of the swings come from behind you, and the enemies die one
    after another, evenly spaced from first_death x length to the end. You move in stretches of about 3 seconds,
    often enough to leave MELEE_ACTIVE of your white swings. The pull opens with Seal of Fury up and start_mana
    of your mana."""
    values = setup.values
    step = (1 - first_death) * length / mobs
    leaves = [first_death * length + step * (k + 1) for k in range(mobs)]
    # MOB_SPEED is the enemy count over the swings per second of a whole pull, so it counts an enemy that has
    # died as still there. Each enemy swings faster by the share of the pull the enemies are alive for.
    speed = fight["MOB_SPEED"] * sum(leaves) / (mobs * length)
    enemies = tuple(ps.Mob(level=fight["MOB_LVL"], armor=fight["MOB_ARMOR"], swing=fight["MOB_RAW_HIT"], speed=speed,
                           leave=leave) for leave in leaves)
    moving = min(0.9, ps.move_share_for(1 - values["MELEE_ACTIVE"], setup.char["SPEED"], MOVE_SECONDS))
    encounter = ps.Encounter(mobs=enemies, max_seconds=length, ground_share=ground_share, move_share=moving,
                             move_seconds=MOVE_SECONDS, behind_share=fight.get("BEHIND") or 0.0)
    return setup, encounter, ps.Start(mana=start_mana * setup.char["MANA"], seal=FURY)


def describe(ch, mob_level=None, mobs_list=(1, 3, 5), length=40.0, start_mana=0.8, armor=None, formulas=True,
             runs=100, seed=0):
    """Rank the priority orders on described pulls of each size in mobs_list."""
    fight0 = {k: ch.fight[k] for k in theory.FIGHT_KEYS}
    if mob_level is not None and mob_level != fight0["MOB_LVL"]:
        fight0.update(MOB_LVL=mob_level, MOB_ARMOR=af.mob_armor(mob_level))
    if armor is not None:
        fight0["MOB_ARMOR"] = armor
    out = dict(level=ch.char["LEVEL"], export_level=ch.export_level, fight=fight0, length=length,
               start_mana=start_mana, runs=runs, formulas=formulas, snapshot=ch.data["snapshot"]["id"], sizes={})
    for mobs in mobs_list:
        fight = dict(fight0, N_MOBS=mobs)
        setup = event_setup(ch, fight, formulas)
        case = described_pull(setup, dict(fight, BEHIND=ch.fight.get("BEHIND")), mobs, length, start_mana)
        ranked, tested = rank([(*case, ())], single=mobs == 1, runs=runs, seed=seed)
        out["sizes"][mobs] = dict(ranked=ranked, tested=tested, best=pick(ranked))
    return out


def description_lines(result):
    f = result["fight"]
    values = "ability_formulas.py" if result["formulas"] else "the export's log values"
    lines = [f"# Simulated pulls, level {result['level']:g} against level {f['MOB_LVL']:g} enemies", "",
             f"Snapshot #{result['snapshot']}. Enemies: armor {f['MOB_ARMOR']:.0f}, swings of {f['MOB_RAW_HIT']:g} "
             f"every {f['MOB_SPEED']:g} s each. Pull length {result['length']:g} s, starting mana "
             f"{result['start_mana']:.0%}, {result['runs']} runs per order. Ability damage from {values}. The "
             "enemies die one after another over the second half of the pull. The pick is the order with the most "
             "threat among those within 2% of the least damage taken.", ""]
    if result["level"] != result["export_level"]:
        lines += [f"The export's character is level {result['export_level']:g}. Ranks, their costs and the abilities "
                  f"learned follow level {result['level']:g}; every other stat is the export's unless set.", ""]
    seconds = result["length"]
    for mobs, size in result["sizes"].items():
        best = size["best"]
        lines += [f"## {mobs} {'enemy' if mobs == 1 else 'enemies'}", "",
                  f"Pick: **{order_text(best['order'])}**"
                  + (", keeping Holy Shield's mana before Consecration." if best["reserve"] else "."), "",
                  "| Order | Threat per second | vs pick | Damage taken per second | vs pick | Mana left | "
                  "Time out of mana |", "|---|---:|---:|---:|---:|---:|---:|"]
        shown = size["ranked"][:6] + ([best] if best not in size["ranked"][:6] else [])
        for r in shown:
            keep = ", Holy Shield mana kept" if r["reserve"] else ""
            lines.append(f"| {order_text(r['order'])}{keep}{' (pick)' if r is best else ''} | "
                         f"{_row_cells(r, best, seconds)} |")
        lines += ["", f"{size['tested']} orders tested. One standard error of the pick's threat: "
                  f"{best['threat_se'] / best['threat']:.1%}.", ""]
    return lines


def report_json(result):
    """Keep the log and pull index separate. Different logs reuse the same pull indices."""
    if "profiles" in result:
        profiles = {}
        for name, profile in result["profiles"].items():
            floors = [dict(log=log, index=index, mana=mana) for (log, index), mana in profile["floors"].items()]
            profiles[name] = dict(profile, floors=floors)
        result = dict(result, profiles=profiles)
    return json.dumps(result, indent=1, default=list) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", required=True, help="an fpl_export.py file")
    ap.add_argument("--sv", help="SavedVariables file (default: config/constants.yaml paths.saved_variables)")
    ap.add_argument("--log", action="append", help="combat log file; repeat for several (default: the logs folder)")
    ap.add_argument("--validate", action="store_true", help="replay the export's recorded pulls against the log")
    ap.add_argument("--swing-check", action="store_true", help="also replay with recorded enemy outcomes in --validate")
    ap.add_argument("--history", type=Path, default=Path(gear.fe.REPO) / "inputs/auto/dungeon-history.json",
                    help="dungeon history for identifying dual wielders in validation")
    ap.add_argument("--advise", action="store_true",
                    help="play the recorded pulls with every priority order and pick one per encounter group")
    ap.add_argument("--addon-data", help="with --advise: also write the picks as the addon's RotationData.lua")
    ap.add_argument("--values", choices=("formula", "log"), default="formula",
                    help="ability damage from ability_formulas.py or from the export's log values")
    ap.add_argument("--sheet", choices=("recorded", "buff_independent"), default="recorded",
                    help="the export's character sheet to use")
    ap.add_argument("--set", nargs="*", default=[], metavar="KEY=VALUE",
                    help="replace a character or fight value of the export, e.g. SP=150 MOB_RAW_HIT=300")
    ap.add_argument("--level", type=float, help="play a described pull as a character of this level")
    ap.add_argument("--mob-level", type=float, help="enemy level of a described pull (default: the export's)")
    ap.add_argument("--mobs", type=int, nargs="+", default=[1, 3, 5], help="enemy counts of the described pulls")
    ap.add_argument("--length", type=float, default=40.0, help="seconds a described pull lasts")
    ap.add_argument("--start-mana", type=float, default=0.8, help="share of your mana a described pull opens with")
    ap.add_argument("--armor", type=float, help="enemy armor of a described pull (default: the level's)")
    ap.add_argument("--runs", type=int, help="simulated runs per pull (default: 200 to validate, 30 to advise, 100 "
                    "for a described pull)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--report", help="write the report to this file instead of printing it")
    ap.add_argument("--json", help="also write the numbers to this file")
    args = ap.parse_args()
    if args.swing_check and not args.validate:
        ap.error("--swing-check requires --validate")
    consts = gear.fe.load_constants()
    data = gear.model_modes.load_inputs(args.inputs)
    db = gear.fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    overrides = theory.parse_overrides(args.set)
    if args.level is not None:
        overrides["LEVEL"] = args.level
    formulas = args.values == "formula"
    try:
        if args.validate:
            from rotation_cumulative import history_sessions
            sessions = history_sessions(args.history, consts["character"]["guid"])
            result = validate(data, db, consts, args.log, formulas, args.runs or 200, args.seed, args.sheet, overrides,
                              sessions=sessions, check_swings=args.swing_check)
            lines = validation_lines(result, Path(args.inputs).name)
        elif args.advise:
            result = advise(data, db, consts, args.log, formulas, args.runs or 30, args.seed, args.sheet, overrides)
            lines = advice_lines(result)
            if args.addon_data:
                snap, _, _ = gear.saved_character(data, db, consts)
                table = rotation_report.addon_data(result, consts, observations.spell_rules(snap))
                gear.write_atomic(Path(args.addon_data), "-- Generated locally by pipeline/pull_sim_report.py\n"
                                  "FPLRotationData = " + gear.lua(table) + "\n")
        else:
            ch = theory.Character(data, db, consts, which=args.sheet, overrides=overrides)
            result = describe(ch, args.mob_level, args.mobs, args.length, args.start_mana, args.armor, formulas,
                              args.runs or 100, args.seed)
            lines = description_lines(result)
    except (ValueError, OSError, gear.fe.Stop) as exc:
        ap.exit(2, f"Cannot simulate: {exc}\n")
    text = "\n".join(lines) + "\n"
    if args.report:
        gear.write_atomic(Path(args.report), text)
    else:
        print(text)
    if args.json:
        gear.write_atomic(Path(args.json), report_json(result))


if __name__ == "__main__":
    main()
