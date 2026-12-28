"""Whole-pull simulation (model/pull_sim.py) from an fpl_export.py file."""
import json
import re
import statistics
import typing
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import accumulate

from pipeline import fpl_items
from pipeline import fpl_sv
from model import model_modes
from pipeline import recordings
from pipeline import enemy_observations
from pipeline import healer_observations
from pipeline.replay_defense import (
    recorded_retribution, NO_ROLL, hidden_blocks as hidden_blocks, swing_check, validation_encounter,
    unblocked_absorbs as unblocked_absorbs, with_priest_shields as with_priest_shields,
    with_recorded_swings as with_recorded_swings, melee_specials as melee_specials,
)
from pipeline.replay_validation import (
    cast_issues, compare, lowest_stats as lowest_stats, trial_lowest_stats, observed, recorded_heals, summarize,
    MEASURES as MEASURES, observed_ogre as observed_ogre, observed_threat as observed_threat,
)
from pipeline.priority_comparison import (
    group_advice, pick, rank,
    MODELED as MODELED, score_runs as score_runs, candidates as candidates, fixed_casts as fixed_casts,
    order_text as order_text, policy_for as policy_for, profile_lines as profile_lines,
)
from pipeline import replay_mana
from pipeline.replay_mana import WISDOM_JUDGED, own_wisdom_windows as own_wisdom_windows, recorded_mana_events
from pipeline import rotation_conditions
from pipeline.recorded_sheet import (
    IRON_CREED, historical_strike, historical_weapon, recorded_creed, recorded_crit, recorded_ogre, recorded_resolve,
    recorded_block_value, regen_sheet, worn_item_procs,
)
from pipeline import rotation_observations as observations
from pipeline.rotation_cumulative import FURY_TUNING
from pipeline import rotation_character as theory


from model import ability_formulas as af
from model import pull_sim as ps
from model.pull_sim import CRUSADER, FURY, GROUND, SHIELD

RET_AURA = "Retribution Aura"
# Melee attacks a group buff makes for you. The log shows each as spell damage; it brings its own seal hit.
EXTRA_ATTACKS = ("Windfury Totem", "Windfury Attack")
THORNS = "Thorns"         # a druid's damage shield on you; the log shows its hits as your damage
LEAVE_MARGIN = 0.05     # s after an enemy's last logged event that it is still there (its last swing counts)
GAP_SLACK = 0.2         # s: a gap between your swings longer than the swing time plus this is time without melee
MOVE_SECONDS = 3.0      # s: mean length of a stretch of movement in a described pull
WHITE_SAMPLE = 8        # landed white swings in a pull that give its weapon damage
GCD = 1.5               # s: the global cooldown without haste
HAMMER_CD = 6.0         # s: Hammer of Wrath's tooltip cooldown, for a spellbook entry saved without one
HAMMER_TEXT = re.compile(r"strikes an enemy for (\d+) to (\d+) Holy damage")
IRON_CREED_DR = .02  # per rank for six seconds, saved rank 3 tooltip and Alcaz physical hits
IRON_CREED_THREAT = 0.10    # Holy Strike threat per rank of Iron Creed (tooltip), which gives the rank here


def recorded_thorns(trace):
    """Damage of a group member's Thorns on you per swing it answers, the median of the pull's Thorns hits (9 at
    level 41, 15 at 46 in the 1 and 8 December logs), or 0 when it dealt none in the pull."""
    hits = sorted(e["amount"] for e in trace["damage"] if e["name"] == THORNS and e.get("amount"))
    return float(hits[len(hits) // 2]) if hits else 0.0


def hammer_range(rule, power):
    """The learned Hammer of Wrath rank's damage at zero spell power, as (low, high), or None to keep rank 1's
    measured range. The tooltip includes the snapshot's Holy power at the measured 3/7: rank 1's 331 to 360 at 105
    spell power (snapshot of 16 December) gives 286 to 315 against 286 to 314 in 68 logged hits, and rank 2
    (spell 24274, learned at 52) reads 414 to 453, 369 to 408 at zero power. Without this the simulator paid rank
    2's 360 mana for rank 1's damage."""
    match = HAMMER_TEXT.search((rule or {}).get("tooltip") or "")
    if not match or power is None:
        return None
    low, high = (int(x) - ps.HAMMER_COEFFICIENT * power for x in match.groups())
    return (low, high) if 0 < low <= high else None

def _tooltip_number(text, pattern):
    match = re.search(pattern, text or "")
    return float(match[1].replace(",", "")) if match else None


def defensive_spells(book):
    """Lay on Hands, Holy Light, Flash of Light, Divine Protection, Divine Shield and Blessing of Protection as
    simulator spells, from the spellbook's records (rotation_observations.spell_rules). A heal's range is its
    tooltip's, which holds the sheet's spell power. A spell whose record lacks what the
    simulator needs is left out."""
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
    for spell in fpl_sv.as_list((snapshot.get("spellbook") or {}).get("spells")):
        if isinstance(spell, dict) and spell.get("name") == CRUSADER and spell.get("spell_id"):
            match = re.search(r"granting (\d+) melee attack power", fpl_items.spell_text(spell) or "")
            if match:
                yield spell["spell_id"], int(match[1])


def event_setup(ch, fight, formulas=True):
    """Build the event simulator's character without calculating average damage a second time."""
    return setup_for(ch, fight, formulas, timing_only=True)[0]


def setup_for(ch, fight, formulas=True, *, timing_only=False):
    """(Setup, RotationRules evidence) for a rotation_character.Character against `fight` (the model's FIGHT keys).

    formulas True takes each ability's damage and the hit table from ability_formulas; False takes the export's
    log values, which were measured on the same pulls a validation replays.
    With timing_only, omit rate calibration and return only the Crusader bonus as evidence."""
    data = ch.formula_data(fight) if formulas else ch.log_data()
    state = model_modes.merged(ch.model, data, "planned")[0]     # formula_data's own sheet, whichever it is
    char, values, talents = state["CHAR"], state["ASSUMPTIONS"], state["TALENTS"]
    if not char.get("W_SPEED") and ch.char.get("W_SPEED"):
        # A partial weapon record can supply its speed even when it cannot price a weapon swap.
        char["W_SPEED"] = ch.char["W_SPEED"]
    if formulas:
        talents = _tooltip_block_bonuses(ch, data, talents)
    actions, power = theory.event_actions(ch, data, fight)
    evidence = dict(crusader_power=power)
    if not timing_only:
        _, evidence = theory.rules_for(ch, data, fight)
    if CRUSADER not in actions and CRUSADER in ch.spells and char["LEVEL"] >= af.learned_level(CRUSADER):
        rule = ch.spells[CRUSADER]
        cost = rule.get("mana_cost") or theory.fallback(CRUSADER, data, 0)
        actions[CRUSADER] = theory.Action(cost=cost, cooldown=0, gcd=rule.get("gcd") or True)
    spells = _sim_spells(ch, actions, values, char["LEVEL"])
    if formulas:
        table = ps.formula_table(char["LEVEL"], char["HIT"], char["CRIT"], char.get("EXP") or 0.0)
    else:
        table = ps.fixed_table(values)
    setup = _setup(ch, char, talents, values, spells, table, evidence["crusader_power"])
    snap = getattr(ch, "snap", None)
    return with_saved_talents(setup, saved_ranks(snap), fpl_sv.shown_strike_talent(snap or {})), evidence


def _tooltip_block_bonuses(ch, data, talents):
    """talents with Holy Shield's and Redoubt's block bonus from the model unless the export read it from the
    tooltip.

    An export without the talent text fits these bonuses to its own pulls' swings from the front, a few hundred at
    most. The model's bonuses are the tooltips' 30 points. A bonus the export read from the tooltip is kept: below
    5/5 Redoubt's tooltip gives less than 30."""
    exported = data.get("TALENTS") or {}
    return dict(talents, **{k: ch.model.TALENTS[k] for k in ("HS_BLOCK", "REDOUBT")
                            if talents[k] and (exported.get(k) or {}).get("source") != "tooltip"})


def _rule_gcd(rule):
    return GCD if rule.get("gcd") is True else float(rule.get("gcd") or 0)


def _sim_spells(ch, actions, values, level):
    """pull_sim Spells for the rotation's actions (lower Consecration ranks scaled from the top rank's tick), Holy
    Bulwark, the defensive spells, Hammer of Wrath and Seal of Wisdom when the character has them."""
    ranks = ch.bases.get(GROUND) or {}
    top = af.usable_rank(GROUND, ranks, level)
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
                                      gcd=_rule_gcd(bulwark))
    spells.update(defensive_spells(ch.spells))
    hammer = ch.spells.get(ps.HAMMER)
    if hammer and hammer.get("mana_cost") and hammer.get("cast_time"):
        spells[ps.HAMMER] = ps.Spell(cost=hammer["mana_cost"], cooldown=hammer.get("cooldown") or HAMMER_CD,
                                     gcd=GCD, cast_time=hammer["cast_time"],
                                     holy_range=hammer_range(hammer, fpl_sv.holy_sp(getattr(ch, "snap", None) or {})))
    wisdom = ch.spells.get(ps.WISDOM) or {}
    if ps.WISDOM not in spells and wisdom.get("mana_cost"):
        spells[ps.WISDOM] = ps.Spell(cost=wisdom["mana_cost"], gcd=GCD)
    return spells


def _setup(ch, char, talents, values, spells, table, crusader_power):
    """The pull_sim Setup with the character's shield, Crusader, Bulwark, Wisdom and item-proc values."""
    shield, crusader = ch.spells.get(SHIELD) or {}, ch.spells.get(CRUSADER) or {}
    bulwark, wisdom = ch.spells.get(ps.BULWARK) or {}, ch.spells.get(ps.WISDOM) or {}
    ranks = tuple(crusader_ranks(getattr(ch, "snap", {})))
    creed_ranks = round((talents["HSTRIKE_THREAT"] - 1) / IRON_CREED_THREAT)
    return ps.Setup(char=char, talents=talents, values=values, spells=spells, table=table,
                    crusader_power=crusader_power, iron_creed=IRON_CREED_DR * max(0, creed_ranks),
                    forbearance_seconds=bulwark.get("forbearance") or ps.FORBEARANCE_SECONDS,
                    shield_charges=int(shield.get("charges") or 4),
                    shield_seconds=shield.get("duration") or 10.0,
                    crusader_seconds=crusader.get("judgement_duration") or 40.0,
                    crusader_ranks=ranks, crusader_ap=dict(ranks).get(crusader.get("spell_id"), 0),
                    seal_seconds=values["SEAL_DUR"],
                    grave_chance=ps.GRAVE_CHANCE if getattr(ch, "grave", False) else 0.0,
                    wisdom_seal_mana=wisdom.get("melee_mana") or 0.0,
                    wisdom_judged_mana=wisdom.get("judgement_mana") or 0.0,
                    item_procs=worn_item_procs(getattr(ch, "snap", None), char.get("W_SPEED") or char["SPEED"]))


def saved_ranks(snap):
    """{talent name: (rank, rank text)} for the snapshot's talents with a rank."""
    nodes = ((snap or {}).get("talents") or {}).get("nodes") or ()
    nodes = nodes.values() if isinstance(nodes, dict) else nodes
    return {n["name"]: (n["rank"], n.get("desc_rank") or "") for n in nodes
            if isinstance(n, dict) and n.get("name") and (n.get("rank") or 0) > 0}


def with_saved_talents(setup, ranks, shown=1.0):
    """The setup with the saved ranks of the talents the event simulator takes as Setup fields (pull_rules.Setup):
    Sacred Arbiter's Holy Strike damage, Shieldsworn (Holy Strike's cooldown shorter by the text's seconds, since
    the spellbook gives the base one) and Sanctified Judgement's return (33% chance and 20% of the seal's cost per
    rank, Wowhead /forever spell 1311074). Numbers come from the rank text where it has them. shown is the Sacred
    Arbiter factor that the setup's Holy Strike values include already (fpl_sv.shown_strike_talent)."""
    def number(text, pattern, default):
        m = re.search(pattern, text)
        return float(m[1]) if m else default

    fields = {}
    strike_talent = fpl_sv.strike_talent(ranks)
    if strike_talent != shown:
        fields["strike_damage"] = strike_talent / shown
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
    totals = typing.cast(dict[str, float], Counter())
    top, times, curve = 0.0, [], []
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


def _replay_setup(trace, cond, setup, own_mp5, attack_power, ap_per_dps, white_bases, swing_seconds, notes):
    """(Setup with the pull's sheet, mana and spells, names of the modeled spells) for recorded_pull."""
    length = trace["length"]
    opening = next((a for a in trace["carry_in"]["auras"] if a["name"] == CRUSADER), None)
    crusader = opening or next((c for c in trace["casts"] if c["name"] == CRUSADER), None)
    if crusader:
        # The opening reading can include the seal. Its AP contribution belongs only on active swings.
        if opening:
            attack_power = None
        setup = replace(setup, crusader_ap=dict(setup.crusader_ranks).get(crusader.get("spell_id"), setup.crusader_ap))
    char = _pull_char(trace, cond, setup, attack_power, ap_per_dps, white_bases, swing_seconds)
    char["MP5"] = own_mp5 + cond["camp_mp5"] + (cond.get("blessing_mp5") or 0)
    # Mana from outside is replayed at its logged times, and only modeled damage is compared.
    values = dict(setup.values, MANA_SPRING=0.0, CONST_DPS=0.0)
    fury = cond["righteous_fury"]
    if fury["changes"]:
        notes.append("Righteous Fury changed during the pull")
    spells, held, modeled = _replay_spells(trace, setup)
    # Retribution Aura is off in a pull where three or more swings landed on you and it hit nothing.
    landed = sum(1 for e in trace["incoming"] if e["event"] == "SWING_DAMAGE")
    if landed >= 3 or any(e["name"] == RET_AURA for e in trace["damage"]):
        values["RET"] = any(e["name"] == RET_AURA for e in trace["damage"])
    setup = replace(setup, char=char, values=values, spells=spells, held_spells=held,
                    righteous_fury=fury["start"] is not False,
                    fury_changes=tuple((t, on) for t, on in fury["changes"] if 0 <= t <= length),
                    spirit_mps=cond["snapshot_spirit_mana_per_second"])
    return setup, modeled


def _pull_char(trace, cond, setup, attack_power, ap_per_dps, white_bases, swing_seconds):
    """setup's CHAR with the pull's readings: health, attack power and weapon range, white swing size, swing time,
    spell power and maximum mana."""
    char = dict(setup.char)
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
    return char


def _replay_spells(trace, setup):
    """(spells the replay casts, spells held back, names of the modeled spells). A cast outside the model still
    costs its mana and starts the five-second rule. The log gives a cost before your discounts, so it is scaled by
    the discount the modeled casts of this pull show."""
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
    return spells, held, modeled


def _replay_mobs(trace, setup, behind_share, dual_wield, notes):
    """(mobs, index of each guid in mobs, Consecration hits per guid, behind_share) for recorded_pull."""
    swings = defaultdict(list)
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
    ground_hits = Counter(e["target"] for e in trace["damage"] if e["name"] == GROUND)
    first_hit: dict[str, float] = {}
    for e in trace["melee"]:
        first_hit.setdefault(e["target"], e["t"])
    pack = _PackSwings(trace, setup, swings)
    rows = []
    for guid, t in trace["targets"].items():
        if t["first"] is None or t["last"] is None:
            continue
        mob = pack.mob(guid, t, in_ground=ground_hits[guid] > 0, dual_wield=t["npc_id"] in dual_wield)
        rows.append((first_hit.get(guid, float("inf")), mob.leave, guid, mob))
    rows.sort(key=lambda r: r[:2])
    index = {guid: i for i, (_, _, guid, _) in enumerate(rows)}
    mobs = _with_focus_switches(tuple(r[3] for r in rows), index, trace["melee"])
    return mobs, index, ground_hits, behind_share


class _PackSwings:
    """What a recorded pull's enemies swung at you, for building each one's pull_sim Mob."""

    def __init__(self, trace, setup, swings):
        self.trace, self.swings = trace, swings
        self.swing_kills = {e["target"] for e in trace["damage"] if e["name"] == "Melee" and e.get("killing")}
        known = [t["level"] for t in trace["targets"].values() if t["level"] is not None]
        self.usual = Counter(known).most_common(1)[0][0] if known else setup.char["LEVEL"]
        self.armor_of = {t["npc_id"]: t["armor"] for t in trace["targets"].values() if t["armor"] is not None}
        self.bases = [e["base"] for e in trace["incoming"] if e["event"] == "SWING_DAMAGE" and e["base"]]
        # A miss lacks a raw hit size. In mixed packs the other enemies can hit much harder.
        # Three samples is a judgement for estimating spread. See the held-out swings in parser validation.
        self.by_kind: defaultdict[tuple[int, int], list[float]] = defaultdict(list)
        self.schools: defaultdict[int | str, set[int]] = defaultdict(set)
        for guid, target in trace["targets"].items():
            # Misses carry no school. Use landed swings of this creature ID in the
            # same pull. Never group unrelated creatures with missing IDs.
            self.schools[target["npc_id"] or guid].update(e["school"] for e in swings[guid] if e.get("school"))
            if target["npc_id"] and target["level"]:
                self.by_kind[target["npc_id"], target["level"]].extend(
                    e["base"] for e in swings[guid] if e.get("base"))
        self.stuns = recorded_stuns(trace)
        self.wisdom_left = {a["target"]: a["remaining"] for a in trace["carry_in"]["auras"]
                            if a["name"] == WISDOM_JUDGED and a.get("remaining")}

    def swing_size(self, guid, t):
        """(mean swing before armor, spread): the enemy's own landed swings, else its kind's at its level, else the
        pack's; 0.15 spread without two samples."""
        mine = [e["base"] for e in self.swings[guid] if e["event"] == "SWING_DAMAGE" and e["base"]]
        sample = mine if len(mine) >= 3 else self.by_kind.get((t["npc_id"], t["level"]), ())
        if len(sample) < 3:
            sample = self.bases
        mean = statistics.mean(sample) if sample else 0.0
        spread = min(0.5, 1.7 * statistics.pstdev(sample) / mean) if len(sample) > 1 and mean else 0.15
        return mean, spread

    def mob(self, guid, t, in_ground, dual_wield):
        swings = self.swings[guid]
        known_schools = self.schools[t["npc_id"] or guid]
        mean, spread = self.swing_size(guid, t)
        level = t["level"] if t["level"] is not None else self.usual
        armor = t["armor"] if t["armor"] is not None else self.armor_of.get(t["npc_id"], af.mob_armor(level))
        end = min(self.trace["length"], t["death"] if t["death"] is not None else t["last"]) + LEAVE_MARGIN
        return ps.Mob(
            level=level, name=t["name"], guid=guid, armor=armor, swing=mean, spread=spread, arrive=max(0.0, t["first"]),
            leave=end, in_ground=in_ground, dual_wield=dual_wield,
            behind=tuple(e.get("behind") for e in swings),
            stuns=tuple(self.stuns.get(guid, ())),
            defender_armor=tuple(e.get("defender_armor") for e in swings),
            swing_bases=tuple(e.get("base") for e in swings),
            swing_school=next(iter(known_schools)) if len(known_schools) == 1 else 1,
            swing_times=tuple(e["t"] for e in swings), killed_by_swing=guid in self.swing_kills,
            rival=rival_curve(t.get("other_damage")), wisdom_left=max(0.0, self.wisdom_left.get(guid, 0.0)))


def _with_focus_switches(mobs, index, melee):
    """Your white swings go where your recorded swings went: each change of target in the log is a switch, so a
    Judgement of Wisdom or of the Crusader on one enemy meets the swings you made on it."""
    switches, previous = defaultdict(list), None
    for e in sorted(melee, key=lambda e: e["t"]):
        if e["target"] != previous and e["target"] in index:
            switches[index[e["target"]]].append(e["t"])
        previous = e["target"]
    return tuple(replace(m, focus_at=switches[i][0], retarget=tuple(switches[i][1:])) if switches[i] else m
                 for i, m in enumerate(mobs))


def _replay_casts(trace, setup, ids, modeled, index, mobs, ground_hits):
    """(casts, Consecration tick share, last Consecration before the pull) for recorded_pull."""
    length = trace["length"]
    char = setup.char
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
    return casts, share, last_ground


def _opening_ground(trace, setup, last_ground):
    ground_left = max(0.0, setup.ground_ticks * setup.ground_interval + last_ground) if last_ground is not None else 0.0
    prior = next((c for c in reversed(trace["before"]) if c["name"] == GROUND), None)
    return ground_left, prior


def _replay_start(trace, cond, setup, ids, modeled, last_ground):
    """ps.Start from the pull's carried-in auras, cooldowns and mana for recorded_pull."""
    carry = trace["carry_in"]
    auras = {a["name"]: a for a in carry["auras"]}
    # A seal the model gives no effect (Seal of Righteousness) still stands as the seal a Judgement judges.
    seal = next((name for name in auras if name in ps.SEALS or name.startswith("Seal of ")), None)
    shield = auras.get(SHIELD) or {}
    redoubt = auras.get("Redoubt") or {}
    refund = carry["last_mana_gains"].get("Shield Specialization")
    ground_left, prior = _opening_ground(trace, setup, last_ground)
    light = auras.get("Light's Fury", {})
    bulwark = auras.get(ps.BULWARK, {})
    return ps.Start(
        lf_pool=light.get("pool") or 0, lf_left=light.get("remaining") or 0,
        bulwark_pool=bulwark.get("pool") or 0, bulwark_left=bulwark.get("remaining") or 0,
        forbearance_left=auras.get("Forbearance", {}).get("remaining") or 0,
        mana=cond["start_mana"], seal=seal, seal_left=(auras.get(seal) or {}).get("remaining"),
        spell_block_left=(auras.get("Shieldsworn") or {}).get("remaining") or 0.,
        shield_left=shield.get("remaining") or 0.0, shield_charges=shield.get("charges"),
        redoubt_left=redoubt.get("remaining") or 0.0, redoubt_charges=redoubt.get("charges"),
        cooldowns={n: left for n, left in carry["cooldowns"].items() if n in modeled},
        # A known pull-start multiplier is already in the timeline. Older traces only have base timing.
        gcd_left=carry["gcd"] if carry.get("gcd_resolved") else max(
            0., carry["gcd"] - GCD * (1 - ps.gcd_scale(setup.char))), ground_left=ground_left,
        ground_spell=ids.get(prior["spell_id"], GROUND) if prior else GROUND,
        since_spend=-carry["last_spend"] if carry["last_spend"] is not None else None,
        refund_left=max(0.0, setup.values["SS_ICD"] + refund) if refund is not None else 0.0,
        creed_left=(auras.get(IRON_CREED) or {}).get("remaining") or 0.0)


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
    notes: list[str] = []
    setup, modeled = _replay_setup(trace, cond, setup, own_mp5, attack_power, ap_per_dps, white_bases,
                                   swing_seconds, notes)
    mobs, index, ground_hits, behind_share = _replay_mobs(trace, setup, behind_share, dual_wield, notes)
    casts, share, last_ground = _replay_casts(trace, setup, ids, modeled, index, mobs, ground_hits)
    length = trace["length"]
    speed = setup.char["SPEED"]
    encounter = ps.Encounter(mobs=mobs, max_seconds=length,
                             no_melee=_no_melee(sorted(e["t"] for e in trace["melee"]), length, speed),
                             ground_share=share, mana_events=recorded_mana_events(trace, setup),
                             self_heals=tuple((h["t"], h["amount"]) for h in recorded_heals(trace)),
                             extra_hits=tuple((e["t"], e.get("amount") or 0.0) for e in trace["damage"]
                                              if e["name"] in EXTRA_ATTACKS),
                             thorns=recorded_thorns(trace),
                             behind_share=behind_share, other_hits=observations.other_hits(trace))
    start = _replay_start(trace, cond, setup, ids, modeled, last_ground)
    return setup, encounter, start, casts, notes


def _historical_build(prep, row, setup, encounter, base, trace, saved, addon_pulls):
    """(Setup, Encounter) of a recorded pull with the build of its day: the weapon range, the exit mana, the
    recorded crit, Iron Creed and the Krol'dok bonuses. Sets weapon_range, combat_exit, crit_snapshot and
    creed_rank on row. prep is the _PullPreparer of the run (snapshots, export, character, constants)."""
    snaps, data, ch, consts, formulas = prep.snaps, prep.data, prep.ch, prep.consts, prep.formulas
    encounter = replace(encounter, replay_to_end=True)
    setup = recorded_retribution(setup, trace, consts["character"]["guid"])
    if "weapon_snapshot" in row:
        row["weapon_range"] = weapon_range(base.char, setup.char["AP"], consts["conversions"]["AP_PER_DPS"])
    when = fpl_sv.epoch_of(saved["start"])
    if addon_pulls and len(addon_pulls) == len(saved["addon_ids"]):
        last = max(addon_pulls, key=lambda p: p["start"])
        row["combat_exit"] = replay_mana.at_exit(trace, last, when, setup.char["MANA"])
    sheet = fpl_sv.snapshot_at(snaps, when)
    block = recorded_block_value(sheet, when)
    if block is not None:
        setup = replace(setup, recorded_block_value=block)
        row["block_snapshot"] = sheet.get("id")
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
        strike = fpl_sv.snapshot_strike_talent(sheet) / fpl_sv.shown_strike_talent(getattr(ch, "snap", None) or {})
        setup = replace(setup, iron_creed=IRON_CREED_DR * rank, strike_damage=strike,
                        talents=dict(setup.talents, HSTRIKE_THREAT=1 + IRON_CREED_THREAT * rank))
    resolve = recorded_resolve(sheet, trace["zone"], consts.get("kroldok_resolve"))
    ogre = recorded_ogre(sheet, trace, consts.get("kroldok_resolve"))
    if ogre:
        setup = replace(setup, ogre=ogre)
        contacts = tuple(e["t"] for e in trace["incoming_damage"] if e.get("ogre_contact"))
        encounter = replace(encounter, special_contacts=contacts)
    if resolve:
        wounds = rotation_conditions.aura_windows(trace, lambda a: a["spell_id"] == 16856,
                                                   consts["character"]["guid"])
        setup = replace(setup, resolve=replace(resolve, mortal_strike=tuple(wounds)))
        specials = tuple(e["t"] for e in trace["incoming_damage"] if not e["event"].startswith("SWING")
                         and (e.get("blocked") or e.get("miss_type") == "BLOCK"))
        encounter = replace(encounter, special_blocks=specials)
    return setup, encounter


def with_spell_blocks(encounter, trace):
    """Keep unattributed damage in the original stream, including hits from absent or unknown sources."""
    targets = {m.guid for m in encounter.mobs if m.guid}
    if not targets:
        return encounter
    own = {k: [e for e in trace.get(k, ()) if e.get("target") in targets] for k in ("incoming_damage", "absorbs")}
    other, magic = observations.split_magic_hits(own)
    amounts = Counter(dict(encounter.other_hits))
    amounts.subtract(dict(observations.other_hits(own)))
    amounts.update(dict(other))
    mobs = tuple(replace(m, magic_hits=tuple(magic.get(m.guid, ()))) for m in encounter.mobs)
    return replace(encounter, mobs=mobs, other_hits=tuple(sorted((t, a) for t, a in amounts.items() if a > 0)))


def projected_resources(cond, current, original):
    """Retain the observed mana deficit and temporary spell power when changing sheets."""
    out = dict(cond)
    if cond["max_mana"]:
        delta = current["MANA"] - original["MANA"]
        out["max_mana"] += delta
        if cond["start_mana"] is not None:
            out["start_mana"] = max(0., min(out["max_mana"], cond["start_mana"] + delta))
    if cond["spell_power"] is not None:
        out["spell_power"] += current["SP"] - original["SP"]
    return out


def prepared_pulls(ch, data, db, consts, paths, formulas=True, *, damage_tail=0, dual_wield=(), regen_by_pull=False,
                   historical_build=False, reference=None):
    """Every recorded pull of the export, ready to simulate: a list of dicts with the matched pair (saved, native),
    its timeline, and the Setup, Encounter, Start and recorded casts of recorded_pull(). A pull without a mana
    reading or enemies has only `skipped`. With regen_by_pull the Spirit rate comes from the snapshot of the
    day of each pull (regen_sheet(); the row's `regen` holds its id and kind), which checks the simulator against
    what happened. Without it every pull uses the character sheet `ch`, which is what advice for the current
    character needs. historical_build checks the preceding snapshot for Krol'dok bonuses and Iron Creed."""
    matched = recordings.match_recordings(data, consts, paths)
    prep = _PullPreparer(ch, data, db, consts, formulas, dual_wield=dual_wield, regen_by_pull=regen_by_pull,
                         historical_build=historical_build, reference=reference)
    traces = observations.extract_timelines(matched, consts, paths, spellbook_snapshots=[*prep.snaps, ch.snap],
                                            damage_tail=damage_tail)
    # Predict each pull from earlier observations in the same zone at the same enemy level.
    # Current-pull grants never enter its forecast.
    return matched, [prep.row(saved, native, traces[saved["log"], saved["index"]])
                     for saved, native in sorted(matched, key=lambda pair: pair[0]["start"])]


class _PullPreparer:
    """prepared_pulls' shared inputs and the Light's Fury absorb shares learned from the pulls before each one."""

    def __init__(self, ch, data, db, consts, formulas, *, dual_wield, regen_by_pull, historical_build, reference):
        self.ch, self.data, self.db, self.consts, self.formulas = ch, data, db, consts, formulas
        self.dual_wield, self.regen_by_pull = dual_wield, regen_by_pull
        self.historical_build, self.reference = historical_build, reference
        self.snaps = fpl_sv.snapshots(db)
        self.by_id = {s["id"]: s for s in self.snaps} if historical_build else {}
        self.addons = {p["id"]: p for p in fpl_sv.recorded_pulls(db)}
        self.own_mp5 = model_modes.merged(ch.model, data, "buff_independent")[0]["CHAR"]["MP5"]
        self.offsets = (data.get("checks") or {}).get("log_attack_power_offset") or {}
        self.past = defaultdict(Counter)

    def row(self, saved, native, trace):
        ch = self.ch
        regen, kind = regen_sheet(self.snaps, saved["start"]) if self.regen_by_pull else (None, None)
        addon_pulls = [self.addons[i] for i in saved["addon_ids"] if i in self.addons]
        cond = rotation_conditions.conditions(
            trace, saved, native, (self.reference or ch).snap, self.consts, addon_pulls=addon_pulls,
            buff_info=self.db.get("buff_info", {}), regen_snapshot=regen)
        if self.reference is not None:
            cond = projected_resources(cond, ch.char, self.reference.char)
        row = dict(saved=saved, native=native, trace=trace,
                   regen=dict(snapshot=regen.get("id"), kind=kind) if regen is not None else None)
        if cond["start_mana"] is None or not trace["targets"]:
            row["skipped"] = "no starting mana or no enemies"
            return row
        levels = [t["level"] for t in trace["targets"].values() if t["level"] is not None]
        base = self.base_setup(row, saved, trace, levels)
        setup, encounter, start, casts, notes = recorded_pull(
            trace, cond, base, ground_ids(ch, base), self.own_mp5,
            attack_power=self.log_attack_power(saved, native),
            ap_per_dps=self.consts["conversions"]["AP_PER_DPS"],
            white_bases=(native.get("outgoing_white") or {}).get("bases") or (),
            swing_seconds=saved.get("swing_interval"),
            dual_wield=self.dual_wield)
        if self.historical_build:
            setup, encounter = _historical_build(self, row, setup, encounter, base, trace, saved, addon_pulls)
        elif setup.shieldsworn:
            # Historical validation uses observed block responses and net spells. Alternatives roll them.
            encounter = with_spell_blocks(encounter, trace)
        if trace["start"] >= FURY_TUNING:
            encounter = self.fury_shares(encounter, trace)
        # Your health is tracked on every pull. A pull in which a party member healed you gets the fitted
        # healer (incoming_healing.healer_on); the advice ranks survival by the lowest health (pick).
        encounter = replace(encounter,
                            **healer_observations.trace_healer(trace, setup.char["HP"]),
                            heal_per_second=encounter.heal_per_second or 0.0)
        health = native.get("health") or {}
        if health.get("max") and health.get("start") is not None:
            start = replace(start, health=setup.char["HP"] * health["start"] / health["max"])
        row.update(setup=setup, encounter=encounter, start=start, casts=casts, notes=notes, levels=sorted(set(levels)),
                   blocked=cond.get("blocked_windows", ()),
                   armed=rotation_conditions.strike_windows(trace, casts, cond) or ())
        return row

    def base_setup(self, row, saved, trace, levels):
        """The character's event Setup against this pull's enemy count and most common level; with
        historical_build the day's Holy Strike and weapon."""
        fight = dict(self.ch.fight, N_MOBS=max(1, len(trace["targets"])))
        if levels:
            fight["MOB_LVL"] = Counter(levels).most_common(1)[0][0]
        base = event_setup(self.ch, fight, self.formulas)
        if self.historical_build and self.formulas:
            base = historical_strike(base, self.ch.bases, trace)
        if self.historical_build and saved.get("swing_interval"):
            # A faster weapon is not haste. Keep the original base speed paired
            # with the interval when computing the GCD and normalized damage.
            original = historical_weapon(base, self.by_id.get(saved.get("snapshot")), self.consts)
            if original is not base:
                row["weapon_snapshot"] = saved["snapshot"]
                base = original
        return base

    def log_attack_power(self, saved, native):
        """The pull's logged attack power at its start less the log's offset from the sheet, or None.
        Older exports and weapons without repeated sheet matches have only a log-wide offset."""
        log_ap = (native.get("me_at_start") or {}).get("ap")
        offset = (self.offsets.get(saved["log"]) or {}).get("used")
        offset = (saved.get("attack_power_calibration") or {}).get("offset", offset)
        return log_ap - offset if log_ap is not None and offset is not None else None

    def fury_shares(self, encounter, trace):
        """encounter with each enemy's Light's Fury absorb share from the earlier pulls in its zone at its level,
        then this pull's grants added for the pulls after it."""
        mobs = []
        for mob in encounter.mobs:
            prior = self.past[trace["zone"], mob.level]
            if prior["damage"]:
                mob = replace(mob, lf_share=prior["amount"] / prior["damage"])
            mobs.append(mob)
        for guid, hit, amount in observations.fury_grants(trace):
            level = trace["targets"].get(guid, {}).get("level")
            if level:
                self.past[trace["zone"], level].update(damage=hit, amount=amount)
        return replace(encounter, mobs=tuple(mobs))


def replay_health(row, *, override=None):
    """Use the pull's health for validation only. The opening health and mana share one native reading."""
    native, trace = row["native"], row["trace"]
    health = native.get("health") or {}
    cap, opening = health.get("max"), health.get("start")
    changes = tuple(trace.get("hp_changes", ()))
    # Every recorded change of the maximum is replayed (pull_sim keeps the share of health, _max_health). Besides
    # Ogre Dominance's 15 HP steps, the Alcaz Prison pulls of 16 December 2026 change it by 300 to 345 HP when Mark
    # of the Chosen or a party buff starts or ends. Across 32 such changes with no damage or heal between the two
    # readings (Alcaz, Maraudon and 15 December logs), health after the change was a median 30 HP from the share kept
    # and 276 HP from the health before it; 14 matched the share within 10 HP against 6 that kept the health.
    supported = all(maximum and maximum > 0 for _, maximum in changes)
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
        setup = replace(setup, char=dict(setup.char, HP=cap), hp_changes=changes, hp_base=cap)
        minimum = min(opening / cap, trace["lowest_share"])
        return setup, replace(row["start"], health=opening), minimum, None
    start = row["start"]
    if override is not None:
        setup = replace(setup, char=dict(setup.char, HP=override))
        if cap and opening is not None:
            start = replace(start, health=override * opening / cap)
    return setup, start, None, reason


def opening_swing_check(row, setup, encounter, start, runs, seed):
    """Separate replay when the first swing implies full health. Keep the main replay and mana unchanged."""
    trace = row["trace"]
    cap = trace.get("player_max_hp")
    changes = tuple(trace.get("hp_changes", ()))
    if not trace.get("full_before_swing") or not cap or not all(v and v > 0 for _, v in changes):
        return None
    sheet = replace(setup, char=dict(setup.char, HP=cap), hp_changes=changes, hp_base=cap)
    trials = ps.simulate(sheet, encounter, replace(start, health=cap), casts=row["casts"], runs=runs, seed=seed)
    # The landed copy can arrive after the last hostile exchange (Maraudon 21, 16 December).
    died = (row["native"].get("health") or {}).get("died") and any(
        hit.get("killing") for hit in trace["incoming_damage"])
    return dict(maximum=cap, log_min=0.0 if died else trace["lowest_share"],
                simulated_min=trial_lowest_stats(trials))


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
    sample = enemy_observations.replay_sample(sessions, data)
    dual = enemy_observations.dual_wielders(sample)
    _, prepared = prepared_pulls(ch, data, db, consts, paths, formulas, regen_by_pull=True, dual_wield=dual,
                                 historical_build=True)
    pulls = []
    for row in prepared:
        saved, trace = row["saved"], row["trace"]
        if "skipped" in row:
            pulls.append(dict(index=saved["index"], log=saved["log"], skipped=row["skipped"]))
            continue
        setup, start, low, reason = replay_health(row, override=(overrides or {}).get("HP"))
        if "STR" in (overrides or {}):
            setup = replace(setup, recorded_block_value=None)
        encounter = validation_encounter(trace, healer_observations.recorded_size(row, overrides))
        results = ps.simulate(setup, encounter, start, casts=row["casts"], runs=runs, seed=seed)
        lowest = trial_lowest_stats(results)
        obs = observed(trace, setup)
        # Isolate costs and passive regeneration. Recorded returns cannot rank gear or rotations.
        fixed_setup = replay_mana.fixed_setup(setup)
        fixed_encounter = replace(encounter, mana_events=recorded_mana_events(trace, setup, fixed=True))
        fixed = ps.Pull(fixed_setup, fixed_encounter, start, casts=row["casts"], seed=seed).run()
        issues = cast_issues(results)
        pulls.append(dict(
            index=saved["index"], log=saved["log"], start=saved["start"], seconds=trace["length"], regen=row["regen"],
            enemies=len(encounter.mobs), dual_wielders=sum(m.dual_wield for m in encounter.mobs),
            special_blocks=len(encounter.block_responses),
            block_value=setup.recorded_block_value,
            block_snapshot=row.get("block_snapshot") if setup.recorded_block_value is not None else None,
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
        if reason == "no recent opening reading" and trace.get("full_before_swing"):
            pulls[-1]["opening_swing"] = opening_swing_check(row, setup, encounter, start, runs, seed)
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
