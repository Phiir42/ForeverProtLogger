"""Replays of dungeon pulls that have no addon record or snapshot, with the character sheet read from the log.

The addon started recording on 9 December; the combat logs go back to 7 November. Those older logs give, at each
boss start, a COMBATANT_INFO line with your Strength, Agility, Stamina, Intellect, Spirit, armor, talents and
equipped item IDs, and on every event of yours the health, maximum health, attack power, spell power, armor and
mana. They do not give dodge, parry or block chance, crit, hit, defense, block value or the weapon. Those come from
the other pulls of the same session at the same level (leave one out), so no pull is replayed with values measured
on itself:

  dodge, parry   share of the swings from the front, less the model's 0.2 points per level of the attackers
  block          the same over swings with no Holy Shield or Redoubt up
  defense        5 x level + g (g >= 0), the g whose predicted enemy misses (all swings, plus the dual wield extra)
                 and crits (from level ENEMY_CRIT_LEVEL on) come closest to the counted ones
  hit            the smallest value whose predicted white misses come closest to the counted ones
  crit           share of white swings that crit, less the model's level term
  block value    the commonest amount a partial block took off
  weapon         white swing range before armor, with intervals grouped by main hand and level
  costs          price the recorded rank first, then use other pulls for missing or ambiguous costs
  passive mana   small gains inside the five-second rule in nearby pulls, separate from Mana Well
  Retribution    mean damage per hit less the model's spell power term

Ability damage comes from ability_formulas with the ranks a character of that level has learned (or the highest
rank cast in the log), from the tooltips of a whole snapshot (the template export's). Talents come from
COMBATANT_INFO at one value per rank. Pulls before the class tuning of 4 December get the stated pre-tuning
values (config patches). Spirit regeneration comes from the Spirit in COMBATANT_INFO.

The rows have sim_errors' layout; run sim_errors.py --rows over them for the report. See docs/tools/calibration.md.
"""
import argparse
import copy
import datetime as dt
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401  (model/ on the import path)
import model_modes
import enemy_profiles
import fpl_common
import fpl_items
import fpl_logs
import fpl_logvalues
import fpl_sv
import incoming_healing
import pull_sim_report as replay
import rotation_conditions
import rotation_cumulative
import rotation_observations as observations
import rotation_character as theory
import sim_errors

import ability_formulas as af
import pull_sim as ps
from pull_rules import GRAVE_DAMAGE, LEVEL_CRIT_PER_POINT
from ability_formulas import ENEMY_CRIT_LEVEL, enemy_crit

# The 13 exports from 8 to 13 December measured 209 with Sacrificial Sword.
# Applying that difference to unidentified and earlier weapons is an assumption.
AP_OFFSET = 209
# Native main-hand slot 16. Each comment gives adjacent gaps within 30 ms
# of base speed and of base speed / 1.15 across 1,216 historical pulls.
WEAPON_SECONDS = {
    15445: 2.9,   # 567 and 2
    271216: 2.6,  # 2,709 and 592
    15213: 2.4,   # 570 and 619
    17039: 2.4,   # 5 and 721, inferred from the hasted interval
    10823: 2.2,   # 1,528 and 1,575
    279886: 1.9,  # 2,488 and 848, confirmed by snapshot 188
    17719: 2.2,   # 27 and 0, confirmed by snapshot 192
}
# Class tuning of 4 December (config/constants.yaml patches): Seal of Fury, Judgement of Fury and Holy Shield did
# about 18% more ("about 18% lower" after it), Righteous Fury added 33% to all threat (80% after), Improved
# Righteous Fury took 3% a rank (4% after). Light's Fury held 0.435 of each seal hit (median of 1,039 grants in
# the 1 December log; 0.857 on 5 December). Stated values except the Light's Fury share.
PRE_TUNING = "2026-12-04"
PRE_TUNING_DAMAGE = 1 / 0.82
PRE_TUNING_KEYS = ("SOF_BASE", "C_SOF", "JOF_BASE", "C_JOF", "HSHIELD_DMG", "C_HSHIELD")
PRE_TUNING_RF_ALL = 0.33
PRE_TUNING_IMP_RF = 0.03
PRE_TUNING_LF_SHARE = 0.435
# Touch of the Grave hit for 5% of your maximum health in the 19 logs before 8 December (pull_rules GRAVE_DAMAGE).
GRAVE_BEFORE = "2026-12-08"
GRAVE_DAMAGE_BEFORE = 0.05
DEFENSE_RANGE = range(0, 151)      # defense above 5 x level tried by the fit
HIT_STEPS = [h / 2 for h in range(0, 21)]
# Benediction 5/5 ("Reduces the Mana cost of all instant cast spells and abilities by 10%") in every
# COMBATANT_INFO from 7 November on; the log's cost field is before it (Zul'Farrak: 320 listed, 288 paid).
BENEDICTION = 0.9
# Benediction applies to instant casts. These spells' isolated debits agree
# with rounding to even at half mana. See the archive cost comparison.
DISCOUNTED = frozenset({ps.FURY, ps.CRUSADER, ps.WISDOM, ps.STRIKE, ps.SHIELD, ps.GROUND, ps.JUDGE,
                        ps.JUSTICE, ps.BULWARK, "Exorcism", "Seal of Righteousness", "Purify", "Righteous Fury"})
CAST_TIME = frozenset({ps.HAMMER, ps.HOLY_LIGHT, ps.FLASH, "Turn Undead"})
# Cleanse and Blessing of Wisdom have different discounts. Use only observed
# (spell ID, native cost) pairs from the level 49 and 50 spellbooks and logs.
BOOK_COSTS = {(4987, 98): 79, (4987, 101): 82, (19850, 45): 33, (19853, 90): 66}
MIN_GROUP = 6                       # pulls a level needs in one log to be measured
MIN_RET_HITS = 30
# Talents whose effect the simulator takes from TALENTS, one value per rank: Redoubt's 6% block a rank (30% at
# 5/5), Reckoning's 20% after a crit a rank (100% at 5/5) and the template's block chance per rank, Shield
# Specialization's 15% block value a rank (30% at 2/2), Improved Righteous Fury's 4% a rank (12% at 3/3) and
# Iron Creed's 10% Holy Strike threat a rank (20% at 2/3). From the talent tooltips at the ranks in the snapshots;
# the lower ranks are assumed to scale linearly.
REDOUBT_PER_RANK = 0.06
RECKONING_CRIT_PER_RANK = 0.2
SHIELD_SPEC_PER_RANK = 0.15
IMP_RF_PER_RANK = 0.04
IRON_CREED_THREAT = 0.1


def _epoch(stamp):
    """A combat log time stamp ('12/9/2026 20:32:02.171-5') as local epoch seconds, like the parser's t0."""
    day, clock = stamp.split(" ")[:2]
    clock = re.split(r"[-+]", clock)[0]
    return dt.datetime.strptime(f"{day} {clock}", "%m/%d/%Y %H:%M:%S.%f").timestamp()


def _top_level(text):
    """Split a COMBATANT_INFO payload at the commas outside brackets."""
    out, depth, cur = [], 0, []
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def combatant_info(line):
    """One COMBATANT_INFO line as dict(time, guid, stats [Str, Agi, Sta, Int, Spi], ratings, armor, talents
    [(node, entry, rank)], items [item id per slot]). Stats and armor are the sheet's, buffs included: they equal
    the snapshot's UnitStat and UnitArmor at the same time on 9, 11 and 12 December (10 of 10 checked)."""
    stamp, payload = line.split("  ", 1)
    fields = _top_level(payload.strip())
    if fields[0] != "COMBATANT_INFO":
        raise ValueError("not a COMBATANT_INFO line")
    return dict(time=_epoch(stamp), guid=fields[1], stats=[int(x) for x in fields[3:8]],
                ratings=[int(x) for x in fields[8:24]], armor=int(fields[24]),
                talents=[tuple(int(x) for x in m) for m in re.findall(r"\((\d+),(\d+),(\d+)\)", fields[26])],
                items=[int(m) for m in re.findall(r"\((\d+),\d+,\(", fields[28])])


def combatant_records(path, guid):
    """Every COMBATANT_INFO of this character in a combat log, in time order."""
    out = []
    marker = "COMBATANT_INFO," + guid + ","
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if marker in line:
                out.append(combatant_info(line))
    return out


def character_level(record):
    """Talent points spent + 9: one point a level from 10 (39 points at level 48 in the 9-12 December records, 38
    at 47 on 8 December). The log's own level field on your events is your item level."""
    return sum(rank for _, _, rank in record["talents"]) + 9


def record_at(records, when):
    """The latest record at or before `when` (epoch), else the first one after it, else None."""
    before = [r for r in records if r["time"] <= when + 1]
    return before[-1] if before else (records[0] if records else None)


def talent_ranks(record, names):
    """{talent name: rank} for a record; names maps talent node IDs to names (snapshot talent trees)."""
    return Counter({names.get(node, str(node)): rank for node, _, rank in record["talents"]})


def talent_names(db):
    """Talent node ID -> name over every snapshot's talent tree."""
    return {n["node_id"]: n["name"] for s in fpl_sv.snapshots(db)
            for n in fpl_sv.as_list((s.get("talents") or {}).get("nodes")) if isinstance(n, dict) and "node_id" in n}


def talent_values(ranks, reckoning_block_at_max):
    """TALENTS entries for these ranks (see REDOUBT_PER_RANK)."""
    return dict(REDOUBT=REDOUBT_PER_RANK * ranks["Redoubt"],
                RECK_CRIT=RECKONING_CRIT_PER_RANK * ranks["Reckoning"],
                RECK_BLOCK=reckoning_block_at_max * ranks["Reckoning"] / 5,
                SHIELD_SPEC=1 + SHIELD_SPEC_PER_RANK * ranks["Shield Specialization"],
                IMP_RF=IMP_RF_PER_RANK * ranks["Improved Righteous Fury"],
                HSTRIKE_THREAT=1 + IRON_CREED_THREAT * ranks["Iron Creed"])


def spirit_regen(spirit):
    """Mana per second from Spirit outside the five-second rule: GetManaRegen in the December snapshots is
    0.125 x Spirit + 6.25 (21.75 at 124, 17.50 at 90, 33 snapshots at levels 47-49) and 0.25 x Spirit below 50
    (8.25 at 33, 9.25 at 37). Unchecked below level 47."""
    return min(0.25 * spirit, 0.125 * spirit + 6.25)


def _level_weighted(attackers):
    known = [a for a in attackers if a.get("level")]
    swings = sum(a["swings"] for a in known)
    return (sum(a["level"] * a["swings"] for a in known) / swings if swings else None), swings, known


def measure(pulls, level, dual=frozenset()):
    """The sheet values a COMBATANT_INFO lacks, from these native pulls (parse_combatlog) at this level. dual holds
    the creature ids with a weapon in each hand. Returns a dict with DODGE, PARRY, BLOCK, DEF, HIT, CRIT (the
    model's CHAR scale), block_value, ss_refund, behind, ret ((mean per hit, mean spell power, hits) or None) and
    the counts behind them."""
    front, none, every, white = Counter(), Counter(), Counter(), Counter()
    per_attacker, own, crits, weights = [], [], [], []
    blocked, refunds, behind = [], [], Counter()
    ret = [0, 0.0, 0.0]
    for lp in pulls:
        mob, swings, known = _level_weighted(lp["attackers"].values())
        outcomes = [c for c in lp["incoming_melee"].values()]
        n_all = sum(sum(c.values()) for c in outcomes)
        if mob is not None:
            weights.append((mob, swings))
            crits.append((mob, sum(c.get("crit", 0) + c.get("crit_absorbed", 0) for c in outcomes)))
            own.append((mob, sum(lp["outgoing_white"]["outcomes"].values()),
                        lp["outgoing_white"]["outcomes"].get("miss", 0)))
            for a in known:
                per_attacker.append((a["level"], a["swings"] * n_all / swings,
                                     ps.DUAL_WIELD_MISS if a.get("npc_id") in dual else 0.0))
        for state, c in lp["incoming_arc"]["front"].items():
            front.update(c)
            if state == "none":
                none.update(c)
        for side in ("front", "behind"):
            behind[side] += sum(sum(c.values()) for c in lp["incoming_arc"][side].values())
        for c in outcomes:
            every.update(c)
        white.update(lp["outgoing_white"]["outcomes"])
        for amount, _, taken_off, _, _, key in lp["incoming_landed"]:
            if key == "block_partial" and taken_off and amount > 0:
                blocked.append(taken_off)
        for key, (n, total, _) in ((lp["abilities"].get("Retribution Aura") or {}).get("by_sp") or {}).items():
            sp = key.split("|")[0]
            if n and sp not in ("", "-", "None"):
                ret[0] += n
                ret[1] += total
                ret[2] += n * float(sp)
        gain = lp["mana_gains"].get("Shield Specialization")
        if gain and gain["n"] and lp["mana"].get("max"):
            refunds.append(gain["amount"] / gain["n"] / lp["mana"]["max"])
    if not weights:
        raise ValueError("no swings from enemies of known level")
    mob = sum(lv * w for lv, w in weights) / sum(w for _, w in weights)
    shift = 0.2 * (level - mob)          # pull_sim._incoming_table: the sheet's chances are against your level

    def pct(c, keys):
        return 100 * sum(c[k] for k in keys) / max(1, sum(c.values()))

    out = dict(enemy_level=mob, front_swings=sum(front.values()),
               DODGE=pct(front, ["dodge"]) - shift, PARRY=pct(front, ["parry"]) - shift,
               BLOCK=pct(none, ["block_partial", "block_full"]) - shift,
               block_value=Counter(blocked).most_common(1)[0][0] if blocked else None, partial_blocks=len(blocked),
               ss_refund=statistics.median(refunds) if refunds else None,
               behind=behind["behind"] / max(1, behind["front"] + behind["behind"]),
               ret=(ret[1] / ret[0], ret[2] / ret[0], ret[0]) if ret[0] >= MIN_RET_HITS else None)
    # Below ENEMY_CRIT_LEVEL enemies do not crit whatever your defense, so only misses enter the fit there.
    fit_crits = level >= ENEMY_CRIT_LEVEL
    all_crits = sum(n for _, n in crits)

    def defense_fit(g):
        misses = crit = 0.0
        for lv, n, extra in per_attacker:
            gap = 5 * level + g - 5 * lv
            misses += n * (max(0.0, 5 + 0.04 * gap) / 100 + extra)
            crit += n * enemy_crit(5 * level + g, lv, level) / 100
        crit_term = (all_crits - crit) ** 2 / max(crit, 1.0) if fit_crits else 0.0
        return (every["miss"] - misses) ** 2 / max(misses, 1.0) + crit_term

    out["DEF"] = 5 * level + min(DEFENSE_RANGE, key=lambda g: (round(defense_fit(g), 9), g))
    own_misses = sum(k for _, _, k in own)

    def hit_fit(hit):
        expected = sum(n * max(0.0, af.hit_table(level, round(lv), hit)["OWN_MISS"]) / 100 for lv, n, _ in own)
        return round((own_misses - expected) ** 2 / max(expected, 1.0), 9)

    out["HIT"] = min(HIT_STEPS, key=lambda h: (hit_fit(h), h))
    total = sum(white.values())
    level_crit = LEVEL_CRIT_PER_POINT * 5 * (level - mob)
    out["CRIT"] = 100 * white.get("crit", 0) / max(1, total) - level_crit
    return out


# The smallest recurring Mana Well tick was 15 mana (15 November). Ten
# separates it from small gains during the five-second rule by judgement.
WELL_STEP = 10
PASSIVE_NEIGHBORS = 3  # pulls on either side, within a log and level. See parser validation.


def passive_sample(trace, five_seconds):
    """Continuous mana and eligible seconds inside the five-second rule.

    The last second can include Spirit income (see Spirit regeneration timing).
    Exclude both endpoints of a logged gain because native readings at the
    same time can precede or follow it. Keep intervals with zero income.
    """
    readings = trace["mana_readings"]
    gains = {e["t"] for e in trace["mana_changes"]}
    last = trace["carry_in"]["last_spend"]
    mana = seconds = 0.0
    for a, b in zip(readings, readings[1:]):
        if a["player_cast"]:
            if a.get("native_cost"):
                last = a["t"]
            continue
        if last is None or b["t"] > last + five_seconds - 1 or b["t"] <= a["t"]:
            continue
        if a["mana_max"] != b["mana_max"] or b["mana"] >= b["mana_max"]:
            continue
        delta = b["mana"] - a["mana"]
        if 0 <= delta < WELL_STEP and not any(a["t"] <= t <= b["t"] for t in gains):
            mana += delta
            seconds += b["t"] - a["t"]
    return mana, seconds


def passive_mp5(samples, index):
    """Leave the measured pull out. Adjacent pulls can share gear and buffs."""
    near = samples[max(0, index - PASSIVE_NEIGHBORS):index] + samples[index + 1:index + PASSIVE_NEIGHBORS + 1]
    seconds = sum(t for _, t in near)
    # Require one five-second interval of total exposure before estimating MP5.
    return 5 * sum(amount for amount, _ in near) / seconds if seconds >= 5 else 0.0


def mana_well(conditions):
    """Mana per five seconds of the camp's Mana Well, from rotation_conditions results of other pulls: the
    commonest gain at least WELL_STEP inside the five-second rule, when it and the gains within 1 of it occur 10
    or more times (the tooltip's 29 was read at levels 47-49; the 24 November log shows 20-21 at 36-39). Their
    mean, or None."""
    steps = Counter()
    for c in conditions:
        steps.update({k: v for k, v in c["regen"]["inside"]["positive_steps"].items() if k >= WELL_STEP})
    if not steps:
        return None
    k = steps.most_common(1)[0][0]
    near = {a: steps[a] for a in (k - 1, k, k + 1) if steps.get(a)}
    if sum(near.values()) < 10:
        return None
    return sum(a * n for a, n in near.items()) / sum(near.values())


def white_range(pulls):
    """(least, most) of the landed white swings before armor and crits, each widened by one gap of the sorted
    values, or None under 10 swings."""
    xs = sorted(b for lp in pulls for b in (lp["outgoing_white"].get("bases") or ()))
    if len(xs) < 10:
        return None
    pad = (xs[-1] - xs[0]) / (len(xs) - 1)
    return xs[0] - pad, xs[-1] + pad


def main_hand(record):
    items = record.get("items") or ()
    return items[15] if len(items) >= 16 else None


def swing_gaps(trace):
    """Exclude simultaneous extra attacks and long breaks in melee."""
    times = sorted(e["t"] for e in trace["melee"] if e.get("event", "").startswith("SWING"))
    return [b - a for a, b in zip(times, times[1:]) if 0.8 < b - a < 5]


def swing_seconds(traces):
    """Median gap between your consecutive white swings of 0.8 to 5 s, or None under 10 gaps."""
    gaps = [gap for trace in traces for gap in swing_gaps(trace)]
    return statistics.median(gaps) if len(gaps) >= 10 else None


def weapon_timing(item, interval, gaps=()):
    """Return base and effective seconds. An unknown weapon supplies no evidence for spell haste."""
    base = WEAPON_SECONDS.get(item)
    if base is None:
        return interval, interval
    # A 30 ms tolerance is a judgement for timestamp noise. Only the
    # 15% haste of Warchief's Blessing has a measured GCD reduction.
    hasted = base / 1.15
    # Two matching gaps is a judgement. A single parry can shorten an
    # interval. Use the group median when the pull is short or ambiguous.
    plain = sum(abs(g - base) <= .030 for g in gaps)
    fast = sum(abs(g - hasted) <= .030 for g in gaps)
    if max(plain, fast) >= 2 and plain != fast:
        return base, hasted if fast > plain else base
    return base, hasted if interval and abs(interval - hasted) <= .030 else base


def native_costs(pulls):
    """{spell name: mana per cast} from the log's cast records: BENEDICTION of the median listed cost, Hammer of
    Wrath (a cast) the whole of it."""
    listed = defaultdict(list)
    for lp in pulls:
        for name, c in lp["casts"].items():
            if c.get("n") and c.get("cost"):
                listed[name].append(c["cost"] / c["n"])
    return {name: round(statistics.median(v) * (1.0 if name == ps.HAMMER else BENEDICTION))
            for name, v in listed.items()}


def recorded_prices(setup, trace, casts):
    """A native cost describes the spell cast, even if the player leveled
    between COMBATANT_INFO records. Separate Consecration ranks already
    have separate simulation names. Leave ambiguous names at the sheet price."""
    prices = defaultdict(set)
    for event, (_, name, _) in zip(trace["casts"], casts, strict=True):
        native = event.get("native_cost")
        if not native or name not in setup.spells:
            continue
        cost = BOOK_COSTS.get((event.get("spell_id"), native))
        if event["name"] in DISCOUNTED:
            cost = round(native * BENEDICTION)
        elif event["name"] in CAST_TIME:
            cost = native
        prices[name].add(cost)
    spells = dict(setup.spells)
    for name, values in prices.items():
        if len(values) == 1 and None not in values:
            spells[name] = replace(spells[name], cost=next(iter(values)))
    return replace(setup, spells=spells)


def sheet_snapshot(template, level, cast_ids, spirit_mps, casting_mps):
    """A copy of a whole snapshot for a character of this level: the spellbook keeps the ranks learned by this
    level (the highest rank cast in the log when one was) and drops spells learned later; GetManaRegen holds this
    Spirit and casting regeneration."""
    snap = copy.deepcopy(template)
    by_name = defaultdict(list)
    for s in fpl_sv.as_list(snap["spellbook"]["spells"]):
        if isinstance(s, dict):
            by_name[s.get("name")].append(s)
    keep = []
    for name, rows in by_name.items():
        if level < af.LEARNED_LEVELS.get(name, 0):
            continue
        if len(rows) == 1 and name not in af.RANK_LEVELS:
            keep.extend(rows)
            continue
        cast = [fpl_items.rank_no(r.get("rank")) or 1 for r in rows if r.get("spell_id") in cast_ids]
        levels = af.RANK_LEVELS.get(name)
        if cast:
            top = max(cast)
        elif levels:
            top = sum(1 for lv in levels if lv <= level)
        else:
            top = max(fpl_items.rank_no(r.get("rank")) or 1 for r in rows)
        keep.extend(r for r in rows if (fpl_items.rank_no(r.get("rank")) or 1) <= top)
    snap["spellbook"]["spells"] = keep
    snap["stats"]["GetManaRegen"] = [spirit_mps + casting_mps, casting_mps]
    return snap


def log_pulls(path, consts, zones, records):
    """Native pulls of a log in these zones with enemies and your state at the start, each with `_level` from the
    COMBATANT_INFO records. Adds _mana_first (fpl_logs.scan_logs) for the starting mana."""
    raw, _ = fpl_logs.parse_logs([str(path)], consts)
    pulls = []
    for lp in raw:
        if not (lp["attackers"] and lp.get("me_at_start") and lp["zone"] in zones
                and lp["duration_s"] >= consts["pulls"]["min_pull_s"]):
            continue
        record = record_at(records, lp["t0"])
        if record is None:
            continue
        lp["_level"], lp["_record"] = character_level(record), record
        pulls.append(lp)
    if pulls:
        fpl_logs.scan_logs([str(path)], pulls, consts, [])
    return pulls


class Template:
    """What every log sheet starts from: a whole snapshot's spellbook and tooltips and the model's other values,
    from an export whose snapshot is whole (its own sheet values are all replaced)."""

    def __init__(self, data, db, consts):
        self.data, self.db, self.consts = data, db, consts
        self.base = theory.Character(data, db, consts, which="recorded")
        self.snap = self.base.snap
        self.names = talent_names(db)
        self.reckoning_block = model_modes.merged(self.base.model, data, "recorded")[0]["TALENTS"]["RECK_BLOCK"]

    def character(self, level, record, others, cast_ids, dual):
        """(rotation_character.Character, measured values, talent ranks) for a pull at this level, measured on
        `others`, the other pulls of its log at the level."""
        m = measure(others, level, dual)
        ranks = talent_ranks(record, self.names)
        spirit = record["stats"][4]
        sheet = sheet_snapshot(self.snap, level, cast_ids, spirit_regen(spirit), 0.0)

        def median(key):
            return statistics.median(lp["me_at_start"][key] for lp in others if lp["me_at_start"].get(key) is not None)

        over = dict(LEVEL=level, HP=median("hp_max"), MANA=median("mana_max"), AP=median("ap") - AP_OFFSET,
                    SP=median("sp"), ARMOR=median("armor"), DODGE=m["DODGE"], PARRY=m["PARRY"], BLOCK=m["BLOCK"],
                    DEF=m["DEF"], CRIT=m["CRIT"], HIT=max(float(ranks["Precision"]), m["HIT"]),
                    # The sheet's spell crit sits a fixed distance from its melee crit.
                    HOLY_CRIT=m["CRIT"] + self.base.char["HOLY_CRIT"] - self.base.char["CRIT"],
                    STR=record["stats"][0], INT=record["stats"][3], SPI=spirit, MP5=0.0)
        weapon = white_range(others)
        if weapon:
            over.update(W_MIN=weapon[0], W_MAX=weapon[1])
        ch = theory.Character(self.data, self.db, self.consts, which="recorded", overrides=over)
        ch.snap = sheet
        ch.spells = observations.spell_rules(sheet)
        for name, cost in native_costs(others).items():
            if name in ch.spells and ch.spells[name].get("mana_cost"):
                ch.spells[name] = dict(ch.spells[name], mana_cost=cost)
        ch.bases = af.rank_bases(theory.all_ranks(sheet), fpl_sv.holy_sp(sheet), ch.coefficients)
        ch.fight = dict(ch.fight, BEHIND=m["behind"])
        return ch, m, ranks


def pull_setup(template, ch, m, ranks, trace, cond, lp, speed, dual):
    """(Setup, Encounter, Start, casts) that replay one native pull with this character."""
    levels = [t["level"] for t in trace["targets"].values() if t["level"] is not None]
    fight = dict(ch.fight, N_MOBS=max(1, len(trace["targets"])))
    if levels:
        fight["MOB_LVL"] = Counter(levels).most_common(1)[0][0]
    base = replay.event_setup(ch, fight)
    raw_speed, speed = weapon_timing(main_hand(lp["_record"]), speed, swing_gaps(trace))
    if raw_speed:
        base = replace(base, char=dict(base.char, W_SPEED=raw_speed))
    values = dict(base.values)
    talents = talent_values(ranks, template.reckoning_block)
    if m["block_value"]:
        # The partial blocks' amount is (SHIELD_BV + BV_FLAT) x Shield Specialization + Str / STR_PER_BV + BV_OFFSET.
        values.update(BV_FLAT=0.0, SHIELD_BV=(m["block_value"] - ch.char["STR"] / values["STR_PER_BV"]
                                             - values["BV_OFFSET"]) / talents["SHIELD_SPEC"])
    if m["ss_refund"]:
        values["SS_REFUND"] = m["ss_refund"]
    elif not ranks["Shield Specialization"]:
        values["SS_REFUND"] = 0.0
    if m["ret"]:
        values["RET_BASE"] = m["ret"][0] - values["C_RET"] * m["ret"][1]
    spikes = [e["amount"] for e in trace["damage"] if e["name"] == template.consts["shield_spike"]]
    values["SPIKE_DMG"] = statistics.mean(spikes) if spikes else 0.0
    lf_share = base.lf_share
    if lp["start"] < PRE_TUNING:
        for key in PRE_TUNING_KEYS:
            values[key] *= PRE_TUNING_DAMAGE
        values["RF_ALL"] = PRE_TUNING_RF_ALL
        talents["IMP_RF"] = PRE_TUNING_IMP_RF * ranks["Improved Righteous Fury"]
        lf_share = PRE_TUNING_LF_SHARE
    base = replace(base, values=values, talents=dict(base.talents, **talents), lf_share=lf_share,
                   iron_creed=replay.IRON_CREED_DR * ranks["Iron Creed"],
                   grave_damage=GRAVE_DAMAGE_BEFORE if lp["start"] < GRAVE_BEFORE else GRAVE_DAMAGE)
    consts = template.consts
    setup, encounter, start, casts, _ = replay.recorded_pull(
        trace, cond, base, replay.ground_ids(ch, base), cond.get("passive_mp5", 0.0),
        attack_power=lp["me_at_start"]["ap"] - AP_OFFSET, ap_per_dps=consts["conversions"]["AP_PER_DPS"],
        white_bases=lp["outgoing_white"].get("bases") or (), swing_seconds=speed,
        behind_share=fight.get("BEHIND") or 0.0, dual_wield=dual)
    return recorded_prices(setup, trace, casts), encounter, start, casts


def group_rows(template, path, level, group, sessions, runs, seed=0, row_for=None):
    """sim_errors rows for one level's pulls of one log. Each pull is replayed with values measured on the others.
    row_for replaces sim_errors.replay_row (same arguments)."""
    consts = template.consts
    dual = enemy_profiles.dual_wielders(enemy_profiles.replay_sample(sessions, {"per_pull": [{"log": path.name}]}))
    cast_ids = {i for lp in group for c in lp["casts"].values() for i in c["ids"]}
    pairs = []
    for lp in group:
        saved = dict(addon_ids=[], log=lp["log"], index=lp["index"], start=lp["start"], zone=lp["zone"],
                     length=lp["duration_s"], n_attackers=lp["n_attackers"],
                     start_mana=fpl_logvalues.start_mana(lp, consts["export"]["start_mana_max_age_s"])[0],
                     spell_power_at_start=dict(addon=[], log_sp=lp["me_at_start"].get("sp"), log_age_s=0.0))
        pairs.append((saved, lp))
    record = group[0]["_record"]
    first, _, _ = template.character(level, record, group, cast_ids, dual)
    traces = observations.extract_timelines(pairs, consts, [str(path)], spellbook_snapshots=[first.snap])
    weapon_traces = defaultdict(list)
    for s, lp in pairs:
        weapon_traces[main_hand(lp["_record"])].append(traces[s["log"], s["index"]])
    speeds = {item: swing_seconds(group_traces) for item, group_traces in weapon_traces.items()}
    conds = {lp["index"]: rotation_conditions.conditions(traces[s["log"], s["index"]], s, lp, first.snap, consts,
                                                         addon_pulls=[], buff_info=template.db.get("buff_info", {}))
             for s, lp in pairs}
    samples = [passive_sample(traces[s["log"], s["index"]], consts["pulls"]["five_second_rule_s"])
               for s, _ in pairs]
    rows, past = [], defaultdict(Counter)
    for i, (saved, lp) in enumerate(pairs):
        trace = traces[saved["log"], saved["index"]]
        cond = dict(conds[lp["index"]])
        if cond["start_mana"] is None or not trace["targets"]:
            continue
        others = [o for o in group if o is not lp]
        ch, m, ranks = template.character(level, lp["_record"], others, cast_ids, dual)
        cond["passive_mp5"] = passive_mp5(samples, i)
        well = mana_well([conds[o["index"]] for o in others])
        steps = cond["regen"]["inside"]["positive_steps"]
        if not cond["camp_mp5"] and well and any(steps.get(k) for k in range(round(well) - 1, round(well) + 2)):
            # rotation_conditions credits the Mana Well when its tooltip's amount shows; at other levels the
            # amount is the session's recurring tick.
            cond.update(camp_mana_per_second=well / 5, camp_mp5=well)
        speed = speeds[main_hand(lp["_record"])]
        setup, encounter, start, casts = pull_setup(template, ch, m, ranks, trace, cond, lp, speed, dual)
        if trace["start"] >= rotation_cumulative.FURY_TUNING:
            # As prepared_pulls: an enemy's Light's Fury share comes from earlier pulls in the zone at its level.
            mobs = []
            for mob in encounter.mobs:
                prior = past[trace["zone"], mob.level]
                mobs.append(replace(mob, lf_share=prior["amount"] / prior["damage"]) if prior["damage"] else mob)
            encounter = replace(encounter, mobs=tuple(mobs))
            for guid, hit, amount in observations.fury_grants(trace):
                mob_level = trace["targets"].get(guid, {}).get("level")
                if mob_level:
                    past[trace["zone"], mob_level].update(damage=hit, amount=amount)
        encounter = replace(encounter, healer=incoming_healing.healer_on(trace["start"]) if trace.get("party_heals") else None,
                            heal_per_second=encounter.heal_per_second or 0.0)
        health = lp.get("health") or {}
        if health.get("max") and health.get("start") is not None:
            start = replace(start, health=setup.char["HP"] * health["start"] / health["max"])
        row = dict(native=lp, trace=trace, setup=setup, start=start)
        setup, start, low, _ = replay.replay_health(row)
        rows.append((row_for or sim_errors.replay_row)(trace, setup, encounter, start, casts, runs, seed,
                                                       zone=lp["zone"], low=low, log=lp["log"], index=lp["index"],
                                                       when=lp["start"], level=level, regen="log"))
    return rows


def log_rows(template, path, zones, sessions, runs, min_group=MIN_GROUP, out=sys.stdout, row_for=None):
    """sim_errors rows for every measurable dungeon pull of one combat log. row_for replaces sim_errors.replay_row."""
    path = Path(path)
    records = combatant_records(path, template.consts["character"]["guid"])
    pulls = log_pulls(path, template.consts, zones, records)
    levels = Counter(lp["_level"] for lp in pulls)
    print(f"{path.name}: {len(pulls)} pulls, {len(records)} COMBATANT_INFO, levels {dict(sorted(levels.items()))}",
          file=out)
    rows = []
    for level in sorted(levels):
        group = [lp for lp in pulls if lp["_level"] == level]
        if len(group) < min_group:
            print(f"  level {level}: {len(group)} pulls, fewer than {min_group} to measure from", file=out)
            continue
        rows += group_rows(template, path, level, group, sessions, runs, row_for=row_for)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", type=Path, required=True,
                        help="An export whose snapshot is whole (its spellbook gives the ranks and tooltips)")
    parser.add_argument("--sv", type=Path, help="SavedVariables holding the template's snapshot")
    parser.add_argument("--logs", type=Path, nargs="+", required=True, help="Combat logs to replay")
    parser.add_argument("--zones", help="Comma-separated zones (default: the dungeon history's)")
    parser.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--runs", type=int, default=200, help="Trials per pull")
    parser.add_argument("--min-group", type=int, default=MIN_GROUP)
    parser.add_argument("--rows", type=Path, required=True, help="JSON file for the rows (sim_errors.py --rows)")
    args = parser.parse_args()
    consts = fpl_common.load_constants()
    data = model_modes.load_inputs(args.template)
    db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
    if args.zones:
        zones = set(args.zones.split(","))
    elif sessions:
        zones = {r["zone"] for s in sessions.values() for r in s["rows"]}
    else:
        parser.error("no dungeon history: give --zones")
    template = Template(data, db, consts)
    rows = []
    for path in args.logs:
        rows += log_rows(template, path, zones, sessions, args.runs, args.min_group)
    args.rows.write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
    print(f"{len(rows)} pulls written to {args.rows}")


if __name__ == "__main__":
    main()
