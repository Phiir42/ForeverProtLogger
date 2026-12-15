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
import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import accumulate
from pathlib import Path

import _paths  # noqa: F401  (model/ on the import path)
from generated import lua, write_atomic
import build_item_scores as gear
import enemy_profiles
import incoming_healing
from replay_defense import (
    NO_ROLL, hidden_blocks as hidden_blocks, swing_check, validation_encounter,
    unblocked_absorbs as unblocked_absorbs, with_priest_shields as with_priest_shields,
    with_recorded_swings as with_recorded_swings,
)
from replay_validation import (
    SAME_SESSION, compare, observed, recorded_heals, summarize, validation_lines,
    MEASURES as MEASURES, observed_ogre as observed_ogre, observed_threat as observed_threat,
)
from priority_comparison import (
    advice_lines, description_lines, group_advice, pick, rank,
    MODELED as MODELED, _score as _score, candidates as candidates, fixed_casts as fixed_casts,
    order_text as order_text, policy_for as policy_for, profile_lines as profile_lines,
)
import replay_mana
from replay_mana import WISDOM_JUDGED, own_wisdom_windows as own_wisdom_windows, recorded_mana_events
import rotation_conditions
import rotation_observations as observations
import rotation_data
import rotation_theory as theory
from shieldsworn_respec import IRON_CREED_DR

import ability_formulas as af
import pull_sim as ps
from pull_sim import CRUSADER, FURY, GROUND, SHIELD

RET_AURA = "Retribution Aura"
# Melee attacks a group buff makes for you. The log shows each as spell damage; it brings its own seal hit.
EXTRA_ATTACKS = ("Windfury Totem", "Windfury Attack")
LEAVE_MARGIN = 0.05     # s after an enemy's last logged event that it is still there (its last swing counts)
GAP_SLACK = 0.2         # s: a gap between your swings longer than the swing time plus this is time without melee
MOVE_SECONDS = 3.0      # s: mean length of a stretch of movement in a described pull
WHITE_SAMPLE = 8        # landed white swings in a pull that give its weapon damage
GCD = 1.5               # s: the global cooldown without haste
HAMMER_CD = 6.0         # s: Hammer of Wrath's tooltip cooldown, for a spellbook entry saved without one
IRON_CREED = "Iron Creed"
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


def crusader_ranks(snapshot):
    """Read the seal's attack power separately from its Judgement's Holy bonus."""
    for spell in gear.fe.as_list((snapshot.get("spellbook") or {}).get("spells")):
        if isinstance(spell, dict) and spell.get("name") == CRUSADER and spell.get("spell_id"):
            match = re.search(r"granting (\d+) melee attack power", gear.fe.spell_text(spell) or "")
            if match:
                yield spell["spell_id"], int(match[1])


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
        # from the front, a few hundred at most. The model's bonuses are the tooltips' 30 points. A bonus the export
        # read from the tooltip is kept: below 5/5 Redoubt's tooltip gives less than 30.
        exported = data.get("TALENTS") or {}
        talents = dict(talents, **{k: ch.model.TALENTS[k] for k in ("HS_BLOCK", "REDOUBT")
                                   if talents[k] and (exported.get(k) or {}).get("source") != "tooltip"})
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
    ranks = tuple(crusader_ranks(getattr(ch, "snap", {})))
    creed_ranks = round((talents["HSTRIKE_THREAT"] - 1) / IRON_CREED_THREAT)
    setup = ps.Setup(char=char, talents=talents, values=values, spells=spells, table=table,
                     crusader_power=evidence["crusader_power"], iron_creed=IRON_CREED_DR * max(0, creed_ranks),
                     forbearance_seconds=(bulwark or {}).get("forbearance") or ps.FORBEARANCE_SECONDS,
                     shield_charges=int(shield.get("charges") or 4),
                     shield_seconds=shield.get("duration") or 10.0,
                     crusader_seconds=crusader.get("judgement_duration") or 40.0,
                     crusader_ranks=ranks, crusader_ap=dict(ranks).get(crusader.get("spell_id"), 0),
                     seal_seconds=values["SEAL_DUR"],
                     grave_chance=ps.GRAVE_CHANCE if getattr(ch, "grave", False) else 0.0,
                     wisdom_seal_mana=wisdom.get("melee_mana") or 0.0,
                     wisdom_judged_mana=wisdom.get("judgement_mana") or 0.0,
                     item_procs=worn_item_procs(getattr(ch, "snap", None), char.get("W_SPEED") or char["SPEED"]))
    return with_saved_talents(setup, saved_ranks(getattr(ch, "snap", None))), evidence


def saved_ranks(snap):
    """{talent name: (rank, rank text)} for the snapshot's talents with a rank."""
    nodes = ((snap or {}).get("talents") or {}).get("nodes") or ()
    nodes = nodes.values() if isinstance(nodes, dict) else nodes
    return {n["name"]: (n["rank"], n.get("desc_rank") or "") for n in nodes
            if isinstance(n, dict) and n.get("name") and (n.get("rank") or 0) > 0}


def with_saved_talents(setup, ranks):
    """The setup with the saved ranks of the talents the event simulator takes as Setup fields (pull_rules.Setup):
    Sacred Arbiter's Holy Strike damage, Shieldsworn (Holy Strike's cooldown shorter by the text's seconds, since
    the spellbook gives the base one) and Sanctified Judgement's return (33% chance and 20% of the seal's cost per
    rank, Wowhead /forever spell 1311074). Numbers come from the rank text where it has them."""
    def number(text, pattern, default):
        m = re.search(pattern, text)
        return float(m[1]) if m else default

    fields = {}
    if "Sacred Arbiter" in ranks:
        rank, text = ranks["Sacred Arbiter"]
        fields["strike_damage"] = 1 + number(text, r"Holy Strike ability by (\d+)%", 20.0 * rank) / 100
    if "Shieldsworn" in ranks and ps.STRIKE in setup.spells:
        _, text = ranks["Shieldsworn"]
        strike = setup.spells[ps.STRIKE]
        seconds = number(text, r"cooldown of your Holy Strike ability by (\d+) sec", 4.0)
        fields.update(shieldsworn=True, spells=dict(setup.spells, **{ps.STRIKE: replace(
            strike, cooldown=max(strike.gcd, strike.cooldown - seconds))}))
    if "Sanctified Judgement" in ranks:
        rank, text = ranks["Sanctified Judgement"]
        m = re.search(r"(\d+)% chance to return (\d+)%", text)
        chance, share = (float(m[1]) / 100, float(m[2]) / 100) if m else (0.33 * rank, 0.20 * rank)
        fields["judgement_return"] = (min(1.0, chance), min(1.0, share))
    return replace(setup, **fields) if fields else setup


def ground_ids(ch, setup):
    """Consecration's spell ID -> the name of that rank among the setup's spells."""
    ranks = ch.bases.get(GROUND) or {}
    top = af.usable_rank(GROUND, ranks, setup.char["LEVEL"])
    out = {}
    for spell_rank, row in ranks.items():
        name = GROUND if spell_rank == top else f"{GROUND} (Rank {spell_rank})"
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


def weapon_range(char, power, ap_per_dps):
    shift = (power - char["AP"]) / ap_per_dps * (char.get("W_SPEED") or char["SPEED"])
    return dict(W_MIN=char["W_MIN"] + shift, W_MAX=char["W_MAX"] + shift)


def finite_encounter(trace, encounter):
    """The recorded encounter with each enemy that died in the pull dying from damage instead of at its recorded
    time, so a way of playing that deals less damage keeps it alive and swinging longer. Its health is the damage
    it took in the log after overkill, less the healing it received; everyone else's damage stays at its recorded
    times (Mob.party) and continues at their mean rate past the recorded kill. Enemies with no recorded killing blow
    keep their recorded leave. Replaying your recorded casts kills each enemy near its recorded time (parser
    validation, "Banking mana with Seal of Wisdom")."""
    mobs = []
    for m in encounter.mobs:
        t = trace["targets"].get(m.guid) if m.guid else None
        hits = t and t.get("health_events")
        if not t or t.get("death") is None or not hits or hits[-1][3] < 0:
            mobs.append(m)
            continue
        taken = [(when, mine, max(0, amount - max(0, over))) for when, mine, amount, over in hits]
        hp = sum(a for _, _, a in taken) - sum(h[1] for h in t.get("heals") or ())
        others = [(when, a) for when, mine, a in taken if not mine]
        end = hits[-1][0]
        span = end - (t["first"] if t.get("first") is not None else 0.0)
        party = ps.PartyDamage(tuple(w for w, _ in others), tuple(accumulate(a for _, a in others)), end,
                               sum(a for _, a in others) / span if span > 0 else 0.0)
        if hp <= 0:
            mobs.append(m)
            continue
        mobs.append(replace(m, hp=hp, leave=None, party=party, killed_by_swing=False))
    # The pull ends when the last enemy is gone, not at the recorded length (replay_to_end); four recorded lengths
    # is a safety bound only.
    return replace(encounter, mobs=tuple(mobs), replay_to_end=False,
                   max_seconds=max(encounter.max_seconds, 4 * trace["length"]))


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
    opening = next((a for a in trace["carry_in"]["auras"] if a["name"] == CRUSADER), None)
    crusader = opening or next((c for c in trace["casts"] if c["name"] == CRUSADER), None)
    if crusader:
        # The opening reading can include the seal. Its AP contribution belongs only on active swings.
        if opening:
            attack_power = None
        setup = replace(setup, crusader_ap=dict(setup.crusader_ranks).get(crusader.get("spell_id"), setup.crusader_ap))
    # The recorded maximum includes temporary buffs. Do not infer it from absorbed damage.
    hp = next((c["max_hp"] for c in trace["casts"] if c["name"] == ps.BULWARK and c.get("max_hp")), None)
    if hp:
        char["HP"] = hp
    if attack_power is not None:
        char.update(AP=attack_power, **weapon_range(char, attack_power, ap_per_dps))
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


def worn_item_procs(snapshot, weapon_speed):
    """ItemProc records for the procs on the worn items' tooltips (model/item_effects.py). Set bonus lines are left
    to their own rules (Krol'dok Resolve, Ogre Dominance), and lines other code reads (EQUIP_LINES stats) give no
    proc records anyway."""
    import item_effects
    effects = []
    for it in gear.fe.as_list((snapshot or {}).get("equipped")):
        if not isinstance(it, dict):
            continue
        for ln in gear.fe.as_list(it.get("tooltip")):
            text = ln.get("l") if isinstance(ln, dict) else None
            if isinstance(text, str) and "Set:" not in text and text.startswith(("Equip:", "Chance on hit")):
                effects += item_effects.parse(text)
    return ps.item_procs(effects, weapon_speed)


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


def historical_weapon(setup, sheet, consts):
    """Use the matched main hand's base speed and damage range before applying pull buffs."""
    if not sheet:
        return setup
    ratings, _ = gear.fe.ratings_table(sheet, consts)
    weapon = gear.fe.main_hand(sheet, consts, ratings)
    if not weapon or not weapon.get("speed") or any(weapon.get(k) is None for k in ("min", "max")):
        return setup
    # UnitAttackPower's first field excludes buffs. The opening log reading
    # replaces it in recorded_pull unless Crusader would be counted twice.
    ap = gear.fe.as_list((sheet.get("stats") or {}).get("UnitAttackPower"))
    power = gear.fe.saved_num(ap[0]) if ap else None
    if power is None:
        power = setup.char["AP"]
    bonus = power * weapon["speed"] / consts["conversions"]["AP_PER_DPS"]
    return replace(setup, char=dict(setup.char, AP=power, W_SPEED=weapon["speed"],
                                    W_MIN=weapon["min"] + bonus, W_MAX=weapon["max"] + bonus))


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
    by_id = {s["id"]: s for s in snaps} if historical_build else {}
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
        if historical_build and saved.get("swing_interval"):
            # A faster weapon is not haste. Keep the original base speed paired
            # with the interval when computing the GCD and normalized damage.
            original = historical_weapon(base, by_id.get(saved.get("snapshot")), consts)
            if original is not base:
                row["weapon_snapshot"] = saved["snapshot"]
                base = original
        # Older exports and weapons without repeated sheet matches have only a log-wide offset.
        log_ap, offset = (native.get("me_at_start") or {}).get("ap"), (offsets.get(saved["log"]) or {}).get("used")
        offset = (saved.get("attack_power_calibration") or {}).get("offset", offset)
        setup, encounter, start, casts, notes = recorded_pull(
            trace, cond, base, ground_ids(ch, base), own_mp5,
            attack_power=log_ap - offset if log_ap is not None and offset is not None else None,
            ap_per_dps=consts["conversions"]["AP_PER_DPS"],
            white_bases=(native.get("outgoing_white") or {}).get("bases") or (),
            swing_seconds=saved.get("swing_interval"),
            dual_wield=dual_wield)
        if historical_build:
            encounter = replace(encounter, replay_to_end=True)
            if "weapon_snapshot" in row:
                row["weapon_range"] = weapon_range(base.char, setup.char["AP"], consts["conversions"]["AP_PER_DPS"])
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
        encounter = replace(encounter, healer=incoming_healing.healer_on(trace["start"]) if trace.get("party_heals") else None,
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


def weapon_check(setup, bounds, encounter, start, casts, runs, seed):
    """Keep casts and movement while withholding the observed sizes of the player's swings."""
    independent = replace(setup, char=dict(setup.char, **bounds))
    rerun = ps.simulate(independent, encounter, start, casts=casts, runs=runs, seed=seed)
    means = {name: statistics.mean(read(r) for r in rerun) for name, _, read in MEASURES
             if name in ("White swings", "Holy Strike", "Damage dealt", "Modeled threat")}
    return dict(damage_range=bounds, means=means)


def validate(data, db, consts, paths, formulas=True, runs=200, seed=0, which="recorded", overrides=None,
             *, sessions=None, check_swings=False, check_weapon=False):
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
            crit_snapshot=row.get("crit_snapshot"), weapon_snapshot=row.get("weapon_snapshot"),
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
        if check_weapon and "weapon_range" in row:
            pulls[-1]["weapon_check"] = weapon_check(
                setup, row["weapon_range"], encounter, start, row["casts"], runs, seed)
        if check_swings:
            pulls[-1]["swing_check"] = swing_check(trace, setup, encounter, start, row["casts"], runs, seed)
    return dict(pulls=pulls, summary=summarize(pulls), runs=runs, formulas=formulas, level=ch.char["LEVEL"],
                history_sessions=len(sample), dual_wield_ids=sorted(dual), check_weapon=check_weapon,
                snapshot=data["snapshot"]["id"], zone=data["selection"].get("instance"))


# ----- priority orders -----

def advise(data, db, consts, paths, formulas=True, runs=30, seed=0, which="recorded", overrides=None):
    """Per encounter group of the export: the recorded pulls played with every priority order, and the pick."""
    ch = theory.Character(data, db, consts, which=which, overrides=overrides)
    matched, prepared = prepared_pulls(ch, data, db, consts, paths, formulas)
    zone, profiles = group_advice(matched, prepared, runs, seed)
    return dict(zone=zone, snapshot=data["snapshot"]["id"], level=ch.char["LEVEL"],
                combat_levels=data["selection"]["pull_levels"], profiles=profiles, runs=runs, formulas=formulas)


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
    ap.add_argument("--weapon-check", action="store_true", help="also replay without using observed white hit sizes")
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
    if args.weapon_check and not args.validate:
        ap.error("--weapon-check requires --validate")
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
                              sessions=sessions, check_swings=args.swing_check, check_weapon=args.weapon_check)
            lines = validation_lines(result, Path(args.inputs).name)
        elif args.advise:
            result = advise(data, db, consts, args.log, formulas, args.runs or 30, args.seed, args.sheet, overrides)
            lines = advice_lines(result)
            if args.addon_data:
                snap, _, _ = gear.saved_character(data, db, consts)
                table = rotation_data.addon_data(result, consts, observations.spell_rules(snap))
                write_atomic(Path(args.addon_data), "-- Generated locally by pipeline/pull_sim_report.py\n"
                                  "FPLRotationData = " + lua(table) + "\n")
        else:
            ch = theory.Character(data, db, consts, which=args.sheet, overrides=overrides)
            result = describe(ch, args.mob_level, args.mobs, args.length, args.start_mana, args.armor, formulas,
                              args.runs or 100, args.seed)
            lines = description_lines(result)
    except (ValueError, OSError, gear.fe.Stop) as exc:
        ap.exit(2, f"Cannot simulate: {exc}\n")
    text = "\n".join(lines) + "\n"
    if args.report:
        write_atomic(Path(args.report), text)
    else:
        print(text)
    if args.json:
        write_atomic(Path(args.json), report_json(result))


if __name__ == "__main__":
    main()
