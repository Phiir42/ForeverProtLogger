"""Command-line modes of forever_prot_weights_model.py. They run only when the model gets arguments; with none it
prints its usual table from its own CHAR, FIGHT, TALENTS and ASSUMPTIONS.

    python model/forever_prot_weights_model.py --inputs inputs/fpl_inputs_2026-12-09.json
    python model/forever_prot_weights_model.py --inputs <json> --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --char buff-independent --per-pull
    python model/forever_prot_weights_model.py --inputs <json> --gear

--inputs <json>  CHAR, FIGHT, TALENTS and ASSUMPTIONS from fpl_export.py's file. Values the file doesn't fill keep
                 the model's numbers; both lists are printed first.
--char           recorded (default: the snapshot's sheet as it was taken, with the buffs it had then; the header
                 says how they differ from the pulls' buffs) or buff-independent (only your own buffs; also no Mana
                 Spring and no group damage procs).
--per-pull       average weights over pulls with a start mana and length. Exclude log fragments rejected by the
                 exporter. Use fpl_export.py --min-mobs 1 to select pulls with at least one attacker.
--gear           score every item you can use in your bags and bank against what you wear: the model is rerun with
                 each swap's whole stat change (the items without their enchants, and newly completed set bonuses), by the
                 general weighting (buff-independent CHAR, averaged over the pulls, mean of the multi-mob pull and
                 single target). Rings and trinkets are tried against each worn one. Possible set losses are shown
                 separately. With zero modeled miss rates, hit losses also show a score assuming spare hit.
"""
import argparse
import collections
import json
import re
import sys

import enchants
import item_effects
import event_weights

SECTIONS = ("CHAR", "FIGHT", "TALENTS", "ASSUMPTIONS")
SINGLE = dict(N_MOBS=1, CONS_UPTIME=0.0, BEHIND=0.08)    # the model's single-target scenario
WEAPON_LOCS = ("INVTYPE_WEAPON", "INVTYPE_WEAPONMAINHAND")
MAIN_HAND_SLOT = 16      # inventory slot of the main hand
EVEN = 0.05          # a swap within this many Stamina-equivalents of zero is listed as about the same
SLOT_NAMES = {1: "head", 2: "neck", 3: "shoulder", 5: "chest", 6: "waist", 7: "legs", 8: "feet", 9: "wrist",
              10: "hands", 11: "finger", 12: "finger", 13: "trinket", 14: "trinket", 15: "back", 16: "main hand",
              17: "off hand", 18: "relic"}


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------
def load_inputs(path):
    """Read an fpl_export.py file; exit if any of the model's sections is missing."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    missing = [s for s in SECTIONS if s not in data]
    if missing:
        raise SystemExit(f"{path}: not an fpl_export.py file (no {', '.join(missing)})")
    return data


def merged(m, data, which):
    """The model's CHAR, FIGHT, TALENTS and ASSUMPTIONS with the file's values on top.
    Returns (dicts, kept: model values the file doesn't fill, extra: file values the model has no key for)."""
    dicts, kept, extra = {}, [], []
    for sec in SECTIONS:
        base = dict(getattr(m, sec))
        src = data[sec][which] if sec == "CHAR" else data[sec]
        if sec == "ASSUMPTIONS" and which == "buff_independent":
            src = {**src, **(data.get("buff_independent_overrides") or {})}
        got = set()
        for k, ent in src.items():
            v = ent.get("value") if isinstance(ent, dict) else ent
            if v is None or (sec == "TALENTS" and all_swing_fit(data, k, ent)):
                continue
            if k not in base:
                extra.append(f"{sec}.{k}")
                continue
            base[k] = v
            got.add(k)
        kept += [f"{sec}.{k}" for k in getattr(m, sec) if k not in got]
        dicts[sec] = base
    # only the buff-independent sheet leaves the stacks out; a recorded sheet holds whatever stacks were up then
    if "STACKING_STA" in dicts["ASSUMPTIONS"] and which == "buff_independent":
        dicts["ASSUMPTIONS"]["STACKING_STA"] = worn_stacking_stamina(data)
    if "MOVE_PCT" in dicts["ASSUMPTIONS"]:
        dicts["ASSUMPTIONS"]["MOVE_PCT"] = worn_speed(data)[0]
    if "W_SPEED" in dicts["CHAR"]:
        dicts["CHAR"]["W_SPEED"] = worn_weapon_speed(data)
    # set from the export's items, never from the file
    kept = [k for k in kept if k not in ("ASSUMPTIONS.STACKING_STA", "ASSUMPTIONS.MOVE_PCT", "CHAR.W_SPEED")]
    dicts["ASSUMPTIONS"]["CURSED_EYE"] = sum(
        has_eye(r) for r in (data.get("items") or {}).get("equipped") or [])
    return dicts, kept, extra


def all_swing_fit(data, key, entry):
    """True for a Holy Shield or Redoubt block bonus that an export of schema 1 fitted to its pulls. That fit ran
    over every swing, those from behind included. The model takes the swings from behind out with FIGHT BEHIND, so
    it keeps its own bonus in place of such a fit."""
    return (key in ("HS_BLOCK", "REDOUBT") and (data.get("schema_version") or 1) < 2 and isinstance(entry, dict)
            and str(entry.get("source")).startswith("pulls"))


def worn_weapon_speed(data):
    """The worn main-hand weapon's own swing time, or None when the export doesn't have it. A sheet's attack speed
    (CHAR SPEED) is shorter under a haste buff, and attack power adds damage per swing at the weapon's own."""
    for r in (data.get("items") or {}).get("equipped") or []:
        if r.get("slot") == MAIN_HAND_SLOT and complete_weapon(r):
            return r["weapon"]["speed"]
    return None


def worn_stacking_stamina(data):
    """Stamina per stack from the active bonuses of worn sets that stack as you take damage (Krol'dok 5/5). The
    model adds the pull's average stacks to its baseline, so that a swap breaking the bonus loses them."""
    total = 0.0
    for s in (data.get("items") or {}).get("sets") or []:
        for line in s.get("active_lines") or []:
            n = set_pieces_of(line)
            if line.get("active") and (n is None or n <= (s.get("pieces") or 0)):
                total += set_line_stats(line).get("Stacking Stamina", 0.0)
    return total


def pull_list(data):
    """(start mana, length) of every recorded pull that has both and that the export didn't mark to skip."""
    return [(p["start_mana"], p["length"]) for p in data.get("per_pull") or []
            if not p.get("skip") and p.get("start_mana") is not None and p.get("length")]


def skipped_pulls(data):
    """The pulls --per-pull and --gear leave out, as '#id: reason' texts: those the export marked to skip, and any
    without a start mana or a length."""
    out = []
    for p in data.get("per_pull") or []:
        why = p.get("skip") or (None if p.get("start_mana") is not None and p.get("length")
                                else "no start mana or length in the inputs")
        if why:
            ids = (",".join(f"#{i}" for i in p.get("addon_ids") or [])
                   or (f"log pull {p['index']}" if p.get("index") is not None else f"a pull of {p.get('length')} s"))
            out.append(f"{ids}: {why}")
    return out


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------
def run(m, d, pulls=None, **kw):
    """One model run, or one per pull (start mana and length) with the results' weights averaged.
    Returns (weights, w_surv, w_thr, runs)."""
    if not pulls:
        r = m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=d["ASSUMPTIONS"], **kw)
        return r["weights"], r["w_surv"], r["w_thr"], [r]
    runs = []
    for start, length in pulls:
        a = {**d["ASSUMPTIONS"], "START_MANA": start, "T_PULL": length}
        runs.append(m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=a, **kw))
    avg = lambda key: {k: sum(r[key][k] for r in runs) / len(runs) for k in runs[0][key]}
    return avg("weights"), avg("w_surv"), avg("w_thr"), runs


def scenarios(d):
    """The four weightings: the file's pull size, single target, survival only and threat counted double."""
    n = d["FIGHT"]["N_MOBS"]
    return [(f"{n:g}-mob pull", {}), ("single target", dict(SINGLE)),
            ("survival only", dict(LAM=0.0)), ("threat double", dict(LAM=2.0))]


def print_weights(m, d, pulls, out):
    """Print the weights for each scenario and the model's built-in item list scored with them."""
    for label, kw in scenarios(d):
        w, _, _, runs = run(m, d, pulls, **kw)
        if pulls:
            label += f" (averaged over {len(runs)} pulls)"
        print(label, {k: round(float(v), 2) for k, v in w.items()}, file=out)
        print('   ', {k: round(float(v), 1) for k, v in m.score(w).items()}, file=out)


# ---------------------------------------------------------------------------
# Gear
# ---------------------------------------------------------------------------
def general_weights(m, d, pulls):
    """The doc's general-purpose weights: mean of the multi-mob pull and single target, each averaged over the pulls."""
    w_pull, *_ = run(m, d, pulls)
    w_one, *_ = run(m, d, pulls, **SINGLE)
    return {k: (w_pull[k] + w_one[k]) / 2 for k in w_pull}, w_pull, w_one


def swap_values(m, d, pulls, swaps, chars=None, *, general=True, survival=None):
    """Rerun full swaps and report mean Stamina-equivalents. General scores also average in a single target.

    swaps maps each comparison to its net stats. chars optionally replaces the sheet for weapon speed and damage.
    Without recorded pulls, use the model inputs' starting mana and duration. A survival dict receives each swap's
    survival part alone (the value with no threat term), in the same units.
    """
    if not general and d.get("event_weights"):
        return event_weights.swaps(m, d, pulls, swaps, chars or {}, survival, _unmeasured_swaps)
    return _unmeasured_swaps(m, d, pulls, swaps, chars or {}, general=general, survival=survival)


def _unmeasured_swaps(m, d, pulls, swaps, chars, *, general, survival):
    plain = {k: v for k, v in swaps.items() if k not in chars}
    tot, n = collections.defaultdict(float), 0
    surv = collections.defaultdict(float)
    for kw in ({}, SINGLE) if general else ({},):
        for start, length in (pulls or [(None, None)]):
            a = dict(d["ASSUMPTIONS"])
            if start is not None:
                a.update(START_MANA=start, T_PULL=length)
            r0 = m.model(c=d["CHAR"], f=d["FIGHT"], t=d["TALENTS"], a=a, swaps=plain, only_stamina_weight=True, **kw)
            for k, v in (r0.get("swaps") or {}).items():
                tot[k] += v["value"]
                surv[k] += v["survival"]
            lam, sv = kw.get("LAM", a["LAM"]), r0["eff"]["Stamina"][0]
            for k, c1 in chars.items():
                r1 = m.model(c=c1, f=d["FIGHT"], t=d["TALENTS"], a=a, swaps={k: swaps[k]}, swaps_only=True, **kw)
                s1 = r1["swaps"][k]
                part = r0.get("survival_scale", 1.0) * (s1["ln_ttd"] - r0["ln_ttd"]) / sv
                surv[k] += part
                tot[k] += part + lam * 100 * (s1["threat"] / r0["threat"] - 1) / sv
            n += 1
    if survival is not None:
        survival.update({k: surv[k] / n for k in swaps})
    return {k: tot[k] / n for k in swaps}


def weapon_char(c0, cur, new):
    """CHAR with the main hand's damage and speed swapped; the attack power part of the damage scales with speed."""
    f = new["speed"] / cur["speed"]
    return dict(c0, W_MIN=new["min"] + (c0["W_MIN"] - cur["min"]) * f, W_MAX=new["max"] + (c0["W_MAX"] - cur["max"]) * f,
                SPEED=c0["SPEED"] * f, W_SPEED=new["speed"], UNARMED=new is UNARMED)


def weapon_swap(m, d, pulls, cur, new):
    """Stamina-equivalent value of swapping only the main hand's damage and speed (its other stats are scored apart)."""
    return swap_values(m, d, pulls, {"w": {}}, {"w": weapon_char(d["CHAR"], cur, new)})["w"]


# whole lines only, so that a condition ("Mounted movement speed", "while stealthed") leaves the line unscored
MOVEMENT = (
    (re.compile(r"Equip: (?:Movement|Run) speed (increased|reduced) by (\d+)%\.?", re.I), "Movement speed (%)"),
    (re.compile(r"Equip: Swim speed (increased|reduced) by (\d+)%\.?", re.I), "Swim speed (%)"),
    # the boot enchant Minor Speed, alone or after a stat: 4% on Forever (Wowhead Forever spell 13890, read
    # 2026-12-16; Classic gave 8%)
    (re.compile(r"Enchanted: (?:\+\d+ \w+ and )?(Minor) Speed(?: Increase)?", re.I), "Movement speed (%)"),
)


def movement_line(text):
    """{stat: points of %} for a lasting movement or swim speed line (an "Equip:" line or an enchant), or None. A
    use or proc that lasts some seconds isn't one."""
    for rx, stat in MOVEMENT:
        m = rx.fullmatch(text.strip())
        if m:
            if m.group(1).lower() == "minor":
                return {stat: 4.0}
            return {stat: float(m.group(2)) * (-1 if m.group(1).lower() == "reduced" else 1)}
    return None


def movement_stats(r):
    """An item's movement and swim speed changes, from its unscored lines and a partly read enchant."""
    tot = collections.Counter()
    for t in ((r or {}).get("unscored") or []) + ((r or {}).get("enchant_partial") or []):
        for k, v in (movement_line(t) or {}).items():
            tot[k] += v
    return tot


def worn_speed(data):
    """(land, swim): your speed in % of normal run speed from worn items, on land and in water."""
    land = swim = 0.0
    for r in (data.get("items") or {}).get("equipped") or []:
        ms = movement_stats(r)
        land += ms.get("Movement speed (%)", 0.0)
        swim += ms.get("Swim speed (%)", 0.0)
    return 100 + land, 100 + land + swim


def in_water(d, data):
    """The inputs for a fight in water: worn swim speed adds to the speed a swap's change is measured against."""
    return {**d, "ASSUMPTIONS": {**d["ASSUMPTIONS"], "MOVE_PCT": worn_speed(data)[1]}}


def land_and_swim(r):
    """(movement stats scored everywhere, swim stats scored only in water)."""
    ms = movement_stats(r)
    return {k: v for k, v in ms.items() if k != "Swim speed (%)"}, {k: v for k, v in ms.items() if k == "Swim speed (%)"}


def swim_label(swim):
    s = (swim or {}).get("Swim speed (%)")
    return "underwater" + (" (swim speed {:+g}%)".format(s) if s else "")


def water_values(m, d, data, pulls, swaps, chars, *, general=True):
    """Each swap's value in a fight in water, evaluated one at a time so that one whose absorbs cover the damage
    there leaves the others; that one is missing from the result."""
    dw, out = in_water(d, data), {}
    for k, change in swaps.items():
        try:
            out[k] = swap_values(m, dw, pulls, {k: change}, {k: chars[k]} if k in chars else None,
                                 general=general)[k]
        except m.SurvivalRateError:
            pass
    return out


def stack_values(m, d, pulls, swaps, chars, score_swaps, *, general=False):
    """Score the complete swap at both ends of the five-piece tooltip's Stamina range."""
    affected = {k: change for k, change in swaps.items() if change.get("Stacking Stamina")}
    if not affected:
        return
    sheets = {k: chars[k] for k in affected if k in chars}
    for count in (0, m.STACK_CAP):
        assumptions = dict(d["ASSUMPTIONS"], FIXED_STACKS=count)
        values = score_swaps(m, dict(d, ASSUMPTIONS=assumptions), pulls, affected, sheets, general=general)
        yield f"at {count} Stamina stacks", values


def differs_in_water(change, data):
    """Whether a swap's value can differ in water: it changes swim speed, or it changes movement speed while worn
    swim speed makes your speed in water differ from your speed on land."""
    land, water = worn_speed(data)
    return bool(change.get("Swim speed (%)")) or (bool(change.get("Movement speed (%)")) and land != water)


def with_enchant(r):
    """An item record's stats plus its enchant's."""
    tot = collections.Counter()
    for part in (r.get("stats") or {}, r.get("enchant") or {}):
        for k, v in part.items():
            tot[k] += v
    return tot


def plus(*parts, sign=None):
    """Sum of stat dicts; sign: one +1/-1 per part (default all +1). Zero entries dropped."""
    tot = collections.Counter()
    for i, part in enumerate(parts):
        f = sign[i] if sign else 1
        for k, v in (part or {}).items():
            tot[k] += f * v
    return {k: v for k, v in tot.items() if abs(v) > 1e-9}


def set_pieces_of(line):
    """The piece count a set bonus line needs, from its '(n) Set:' prefix or its pieces field."""
    m = re.match(r"^\((\d+)\) Set:", line.get("text") or "")
    return int(m.group(1)) if m else line.get("pieces")


STACKING_STAMINA = re.compile(r"increase your Stamina by (\d+) for \d+ sec, stacking up to 20 times", re.I)
SLAYING = enchants.SLAYING
# bare hands: 1-2 damage every 2.0 s, the base unarmed attack of the Classic server code, plus the attack power
# part. An assumption the logs roughly agree with: your swings while Disarmed landed 58-68 raw at level 46.
UNARMED = dict(min=1, max=2, speed=2.0)


def set_line_stats(line, resolve=None, assumptions=None):
    """The scored stats of one set bonus line: its own stats, Krol'dok Resolve's healing per block when the zone
    has it, Stamina per stack for Krol'dok Battlegear's stacking Stamina (the model averages the stacks), or its
    effects (item_effects) at the encounter's rates in assumptions["ITEM_RATES"]."""
    if line.get("effect") == "Krol'dok Resolve healing" and resolve:
        return {"Krol'dok Resolve healing": resolve}
    m = STACKING_STAMINA.search(line.get("text") or "")
    if m and not line.get("stats"):
        return {"Stacking Stamina": float(m.group(1))}
    if not line.get("stats") and line.get("effects") and (assumptions or {}).get("ITEM_RATES"):
        return item_effects.stats_for(line["effects"], assumptions["ITEM_RATES"])
    return line.get("stats") or {}


def short_effect(text):
    """An unscored tooltip line as a short caveat: without its "Equip:" or "Enchanted:" label, at most 40 characters."""
    t = re.sub(r"^(?:(?:Equip|Enchanted|Use|Chance on hit|Set): |Chance on hit to )", "", text).rstrip(".")
    return t if len(t) <= 40 else t[:39].rstrip() + "…"


# Effects the model has no combat for, by the situation they matter in. The caveat names the situation so the
# tooltip says when the effect would count; a profession or other non-combat effect says so.
SITUATIONS = (
    (re.compile(r"\b(?:Herbalism|Mining|Skinning|Fishing|Enchanting|Engineering|Alchemy|Blacksmithing|"
                r"Leatherworking|Tailoring|First Aid|Cooking|Lockpicking)\b", re.I), "Non-combat"),
    (re.compile(r"\bmount(?:ed)?\b[^.]*\bspeed\b", re.I), "Mounted, not in combat"),
    (re.compile(r"\bswim(?:ming)? speed\b|\bunderwater\b|\bwater breathing\b", re.I), "Underwater"),
    (re.compile(r"\b(?:movement|run) speed\b|\bMinor Speed\b", re.I), "Land movement"),
)


def omission_reason(text, effects=()):
    """Prefer the parser's reason, including for candidate lines that lack the Equip prefix."""
    for effect in effects:
        if (effect.get("kind") == "none" and effect.get("reason")
                and effect["text"] in (text, "Equip: " + text)):
            return effect["reason"]
    if re.match(r"^\(\d+\) Set: ", text):
        bonus = item_effects.parse(text.split(") ", 1)[1]) or []
        return next((e["reason"] for e in bonus if e.get("reason")),
                    "No applicable set effect" if bonus else "Unrecognized set bonus")
    if text.startswith("Set bonuses of "):
        return "Set thresholds unavailable"
    if text.startswith("ITEM_MOD_"):
        return "No stat conversion"
    return next((name for rx, name in SITUATIONS if rx.search(text)), "Unrecognized effect")


def effect_caveat(text, lost=False, part=False, effects=()):
    """Name the reason for excluding a line or part of an enchant."""
    label = omission_reason(text, effects)
    return f"{label}{', lost' if lost else ''}: {'part of ' if part else ''}{short_effect(text)}"


EYE_LINE = "Equip: Spells and attacks deal 2 Shadow damage. Deals 4 times as much damage to Murlocs."


def has_eye(item):
    return bool(item and item.get("item_id") == 273840 and EYE_LINE in (item.get("unscored") or []))


def eye_note(share):
    return f"Assumes 2 Shadow per hit or tick, 8 vs Murlocs ({share:.0%} of hits)"


def unscored_caveats(item, other=None, lost=False):
    """Caveats for item's effects outside the score that other doesn't share: unscored lines (Mithril Spike is
    scored), the unvalued part of a partly read enchant, and chance-on-hit effects scored at an assumed rate."""
    other = other or {}
    out = [effect_caveat(t, lost, effects=item_effects_of(item)) for t in item.get("unscored") or []
           if not (t == EYE_LINE and has_eye(item))
           if t not in (other.get("unscored") or []) and not MITHRIL_SPIKE.match(t) and not movement_line(t)]
    out += [effect_caveat(t, lost, part=True) for t in item.get("enchant_partial") or []
            if t not in (other.get("enchant_partial") or []) and not movement_line(t)]
    out += [f"Assumed proc rate{', lost' if lost else ''}: {short_effect(t)}" for t in item.get("procs") or []
            if t not in (other.get("procs") or [])]
    return out


def set_completion(r, old, worn_sets, equipped=(), resolve=None, assumptions=None):
    """The bag item's inactive set bonuses that wearing it would turn on, when it adds a piece to a set you wear:
    dict(name, stats, texts, unscored), or None."""
    sid = r.get("set_id")
    s = worn_sets.get(sid) if sid else None
    if not s or (old and old.get("set_id") == sid):
        return None
    next_piece = (s.get("pieces") or 0) + 1
    stats, texts, uns = collections.Counter(), [], []
    # A bank tooltip can predate the snapshot. The worn pieces have current set lines.
    lines = {}
    records = [r] + [worn for worn in equipped if worn.get("set_id") == sid]
    for record in records:
        for ln in record.get("set_lines") or []:
            text = re.sub(r"^\(\d+\) ", "", ln["text"])
            if text not in lines or set_pieces_of(ln) is not None:
                lines[text] = ln
    for ln in lines.values():
        n = set_pieces_of(ln)
        if n != next_piece:
            continue
        texts.append(ln["text"])
        values = set_line_stats(ln, resolve, assumptions)
        stats.update(values)
        if not values:
            uns.append(ln["text"])
    return dict(name=s.get("name") or r.get("set_name"), stats=dict(stats), texts=texts, unscored=uns) if texts else None


def set_loss(old, new, worn_sets, resolve, assumptions=None):
    """A dropped piece disables threshold-matched bonuses. Older tooltips may leave the threshold unknown."""
    sid = old.get("set_id") if old else None
    s = worn_sets.get(sid) if sid and sid != new.get("set_id") else None
    if not s or not s.get("active"):
        return None, None
    if not s.get("active_lines"):
        return None, s
    lost = dict(name=s["name"], stats=collections.Counter(), texts=[], unscored=[])
    unknown = dict(name=s["name"], pieces=s["pieces"], stats=collections.Counter(), active=[], unscored=[])
    for line in s["active_lines"]:
        threshold = set_pieces_of(line)
        if threshold is not None and threshold < s["pieces"]:
            continue
        stats = set_line_stats(line, resolve, assumptions)
        target = lost if threshold is not None else unknown
        target["texts" if threshold is not None else "active"].append(line["text"])
        target["stats"].update(stats)
        if not stats:
            target["unscored"].append(line["text"])
    return lost if lost["texts"] else None, unknown if unknown["active"] else None


MITHRIL_SPIKE = enchants.MITHRIL_SPIKE


def mithril_spike(item):
    """Use the recorded enchant when available. Older exports retain tooltip text and the item link."""
    if isinstance(item.get("mithril_spike"), bool):
        return item["mithril_spike"]
    enchants = [line for line in item.get("unscored") or [] if line.startswith("Enchanted:")]
    if enchants:
        return any(MITHRIL_SPIKE.match(line) for line in enchants)
    if item.get("enchant") or re.search(r"item:\d+:(?:0)?:", item.get("link") or ""):
        return False
    return None


def complete_weapon(item):
    """True when the item has numeric min and max damage and a positive speed."""
    weapon = (item or {}).get("weapon") or {}
    return all(isinstance(weapon.get(k), (int, float)) for k in ("min", "max", "speed")) and weapon["speed"] > 0


def can_equip_copy(candidate, equipped, slot):
    """Check restrictions against pieces the proposed swap keeps equipped."""
    remaining = [item for worn_slot, item in equipped.items() if worn_slot != slot]
    item_id, limit = candidate.get("item_id"), candidate.get("equip_limit")
    copies = [item for item in remaining if item_id and item.get("item_id") == item_id]
    if limit is None and copies:
        # Legacy exports have no restriction field. The same item on a current equipped tooltip
        # supplies its restriction when available. Unknown duplicate eligibility stays unscored.
        limit = next((item["equip_limit"] for item in copies if item.get("equip_limit") is not None), None)
        if limit is None:
            return False
    if not limit:
        return True
    group = limit["group"]
    if group is None:
        return len(copies) < limit["count"]
    group_members = [item for item in remaining
                     if (item.get("equip_limit") or {}).get("group") == group or item in copies]
    group_caps = [(item.get("equip_limit") or {}).get("count", limit["count"]) for item in group_members]
    return len(group_members) < min([limit["count"], *group_caps])


def effect_stats(item, assumptions):
    """An item's effects (item_effects records) as model stats at the encounter's rates (assumptions["ITEM_RATES"],
    set by encounter_scores.encounter_inputs and evaluate_gear; without them the effects count as nothing)."""
    rates = assumptions.get("ITEM_RATES")
    effects = item_effects_of(item)
    if not rates or not effects:
        return {}
    return item_effects.stats_for(effects, rates)


def item_effects_of(item):
    """An item record's effects. An export written before the effects list carries a struck proc as struck_effect;
    it is read again from its text with its cooldown."""
    item = item or {}
    if "effects" in item or not item.get("struck_effect"):
        return item.get("effects") or []
    old = item["struck_effect"]
    return [dict(e, cooldown_s=e["cooldown_s"] or old.get("cooldown_s") or 0.0)
            for e in item_effects.parse(old["text"])]


def effect_text(item, assumptions):
    """What an item's effects count as in this encounter, for the comparison notes."""
    rates = assumptions.get("ITEM_RATES")
    parts = [f"{short_effect(e['text'])}: {item_effects.describe(e, rates)}" for e in item_effects_of(item)
             if e["kind"] != "none"]
    return f"{item['name']}'s effects: " + "; ".join(parts) if parts else ""


def summon_weapons(item):
    """The item's use effects that summon a weapon (item_effects kind "summon_weapon")."""
    return [e for e in (item or {}).get("effects") or [] if e["kind"] == "summon_weapon"]


def summon_swaps(d, items, main_hand):
    """(swaps, chars) that score each summoned weapon among `items` against the worn main hand: the summoned
    weapon's damage, speed and procs in, the main hand's stats, enchant and effects out. Keyed "summon:<name>"."""
    swaps, chars = {}, {}
    if not main_hand or not complete_weapon(main_hand):
        return swaps, chars
    a = d["ASSUMPTIONS"]
    for item in items:
        for e in summon_weapons(item):
            key = "summon:" + e["product"]
            if key in swaps:
                continue
            gain = item_effects.stats_for(e["effects"], a.get("ITEM_RATES")) if a.get("ITEM_RATES") else {}
            swaps[key] = plus(gain, with_enchant(main_hand), effect_stats(main_hand, a), sign=[1, -1, -1])
            chars[key] = weapon_char(d["CHAR"], main_hand["weapon"], e["weapon"])
    return swaps, chars


def summon_value(item, vals):
    """A summoned weapon's worth: its swap value against your main hand while it beats it (you leave it in the bag
    otherwise), times the share of time it lasts (lasts_s / cooldown_s)."""
    total = 0.0
    for e in summon_weapons(item):
        v = vals.get("summon:" + e["product"])
        if v is not None and e["cooldown_s"]:
            total += min(1.0, e["lasts_s"] / e["cooldown_s"]) * max(0.0, v)
    return total


def use_effect_stats(item, assumptions):
    """A trinket's use effect (fpl_export's use_effect) as model stats: item_effects.uses_per_pull uses a pull (a
    long cooldown is ready on a boss and unused on trash, a shorter one is spread over the pulls). The model divides
    the amount by each pull's own length. The item's other effects (procs, auras, use effects the tooltip describes) are added at their
    rates (effect_stats)."""
    out = effect_stats(item, assumptions)
    use = (item or {}).get("use_effect")
    if not use or not use.get("cooldown_s"):
        return out
    per_pull = item_effects.uses_per_pull(use["cooldown_s"], assumptions["PULL_INTERVAL"],
                                          assumptions.get("BOSS_PROFILE"))
    if use.get("heal"):
        out["Use healing per pull"] = use["heal"] * per_pull
    if use.get("mana"):
        out["Use mana per pull"] = use["mana"] * per_pull
    return out


def use_effect_text(item, assumptions):
    """One line describing a use effect: health and mana per use and the share of pulls it is ready for."""
    use = item["use_effect"]
    per_pull = item_effects.uses_per_pull(use["cooldown_s"], assumptions["PULL_INTERVAL"],
                                          assumptions.get("BOSS_PROFILE"))
    parts = [f"{use[k]:g} {label}" for k, label in (("heal", "health"), ("mana", "mana")) if use.get(k)]
    if use["cooldown_s"] >= item_effects.DEFAULTS["long_use_s"]:
        return (f"{item['name']}'s use effect: {' and '.join(parts)} per use, "
                + ("ready for the boss" if per_pull else "saved for bosses, so none on trash")
                + f" (a {use['cooldown_s'] / 60:g} min cooldown)")
    return (f"{item['name']}'s use effect: {' and '.join(parts)} per use, ready in {per_pull:.0%} of pulls "
            f"(a {use['cooldown_s'] / 60:g} min cooldown, a pull every {assumptions['PULL_INTERVAL']:.0f} s)")


def _describe_option(o, vals, W, d, zero_misses):
    """Fill a scored option's notes, caveats and extras: the text that explains its score and what it leaves out."""
    r, old, tot = o["item"], o["old"], o["total"]
    notes = []
    if o["weapon"] is not None:
        notes.append(f"weapon damage and speed {o['weapon']:+.1f} of it ({r['weapon']['min']}-{r['weapon']['max']} "
                     f"at {r['weapon']['speed']} vs {old['weapon']['min']}-{old['weapon']['max']} at "
                     f"{old['weapon']['speed']})")
    if o["nohit"] is not None:
        notes.append(f"loses {-tot['Hit (1%)']:g}% hit: {o['delta']:+.1f} if you are right at the hit cap, "
                     f"{o['nohit']:+.1f} if you have that much to spare")
    if o["set_break"]:
        s = o["set_break"]
        extra = f"; also unscored: {'; '.join(s['unscored'])}" if s.get("unscored") else ""
        notes.append(f"may break {s.get('name')} ({s['pieces']} worn): worst case {o['worst']:+.1f} with its scored "
                     f"bonuses lost{extra}")
    g = o["set_gain"]
    if g:
        if o["noset"] is not None:
            notes.append(f"turns on a bonus of {g['name']} (counted; {o['noset']:+.1f} without it): "
                         + "; ".join(g["texts"]) + (f" (not scored: {'; '.join(g['unscored'])})" if g["unscored"] else ""))
        else:
            notes.append(f"turns on a bonus of {g['name']}, not scored: " + "; ".join(g["texts"]))
    if old and old.get("use_effect"):
        notes.append("counted as lost: " + use_effect_text(old, d["ASSUMPTIONS"]))
    if r.get("use_effect"):
        notes.append("counted: " + use_effect_text(r, d["ASSUMPTIONS"]))
    if old and effect_text(old, d["ASSUMPTIONS"]):
        notes.append("counted as lost: " + effect_text(old, d["ASSUMPTIONS"]))
    if effect_text(r, d["ASSUMPTIONS"]):
        notes.append("counted: " + effect_text(r, d["ASSUMPTIONS"]))
    for item, sign in ((r, 1), (old, -1)):
        for e in summon_weapons(item):
            if "summon:" + e["product"] in vals:
                v = sign * summon_value(dict(effects=[e]), vals) + 0.0
                notes.append(f"{e['product']} from {item['name']} counted at {v:+.1f}: "
                             f"{vals['summon:' + e['product']]:+.1f} as your main hand, for "
                             f"{min(1.0, e['lasts_s'] / e['cooldown_s']):.0%} of the time, 0 when worse")
            else:
                notes.append(f"{e['product']} from {item['name']} not counted: no complete main hand to compare")
    left = [f"{x['enchant_part']['name']} on {x['name']}" for x in (old, r) if x and x.get("enchant_part")]
    if left:
        notes.append("not counted, scored on their own: enchants (" + "; ".join(left) + ")")
    effect_notes = []
    if o["set_loss"]:
        loss = o["set_loss"]
        score = " (scored)" if loss["stats"] else " (outside the score)"
        effect_notes.append(f"loses a bonus of {loss['name']}: " + "; ".join(loss["texts"]) + score)
    for item, other, label in ((old, r, "lost effects outside the score"), (r, old, "effects outside the score")):
        effects = [line for line in (item or {}).get("unscored") or []
                   if not (line == EYE_LINE and has_eye(item))
                   if line not in ((other or {}).get("unscored") or []) and not MITHRIL_SPIKE.match(line)
                   and not movement_line(line)]
        effects += [f"part of {line}" for line in (item or {}).get("enchant_partial") or []
                    if line not in ((other or {}).get("enchant_partial") or []) and not movement_line(line)]
        if effects:
            effect_notes.append(label + ": " + "; ".join(effects))
    caveats = []
    if tot.get("Cursed Murloc Eye"):
        note = eye_note(d["ASSUMPTIONS"].get("MURLOC_SHARE", 0.))
        caveats.append(note)
        effect_notes.append(note)
    if o["set_loss"] and o["set_loss"]["unscored"]:
        caveats.append("Lost set effect outside score")
    if g and g["unscored"]:
        caveats.append("Gained set effect outside score")
    if o["set_break"]:
        caveats.append("Set threshold uncertain")
    if r.get("use_effect") or (old and old.get("use_effect")):
        caveats.append("Use effect averaged over pulls")
    if any(e["kind"] != "none" and e["trigger"] not in ("equip", "use") for e in
           [*(r.get("effects") or []), *((old or {}).get("effects") or [])]):
        caveats.append("Procs counted at their rates")
    caveats += unscored_caveats(r, old) + unscored_caveats(old or {}, r, lost=True)
    if tot.get("Hit (1%)", 0.0) < 0:
        if zero_misses:
            caveats.append("Hit loss assumes no spare hit")
        elif d["ASSUMPTIONS"]["OWN_MISS"] == 0:
            caveats.append("Hit loss assumes no spare melee hit")
    o["caveats"] = caveats + o.get("caveats_water", [])
    notes.extend(effect_notes)
    o["notes"] = notes
    extras = list(effect_notes)
    if o["nohit"] is not None:
        extras.append(f"{o['nohit']:+.1f} with no hit cost")
    if o["set_break"]:
        extras.append(f"worst case {o['worst']:+.1f}")
    if g:
        score = f", {o['noset']:+.1f} without it" if o["noset"] is not None else ""
        uns = f", outside the score: {'; '.join(g['unscored'])}" if g["unscored"] else ""
        extras.append(f"turns on a bonus of {g['name']}{score}{uns}")
    totals = [f"total {sc['label']} {o['delta'] + sc['value']:+.1f}" for sc in o["scenarios"]]
    extras.extend(totals)
    notes.extend(totals)
    if o.get("water_note"):
        extras.append(o["water_note"])
        notes.append(o["water_note"])
    o["extras"] = extras


def _off_hand_refusal(r, old, slot, general):
    """Why item r can't be compared in the off hand (slot 17) against old: "no_slot", "no_shield", "skip" or None."""
    if slot != 17:
        return None
    shield, old_shield = r.get("equip_loc") == "INVTYPE_SHIELD", bool(old) and old.get("equip_loc") == "INVTYPE_SHIELD"
    if general and not shield:
        return "no_slot"        # the model keeps a shield's block, Holy Shield and spike in the off hand
    if general and not old_shield:
        return "no_shield"      # the sheet has no shield's block to compare a shield's with
    if not general and not (shield and old_shield):
        return "skip"           # the shield model assumes a shield stays equipped
    return None


def _swap_net(r, old, assumptions):
    """(net stats, swim speed change) of wearing r in place of old: stats, Cursed Murloc Eye, use effects and
    land speed in net; the swim speed change apart."""
    net = plus(r.get("stats"), (old or {}).get("stats"), sign=[1, -1])
    if has_eye(r) != has_eye(old):
        net["Cursed Murloc Eye"] = 1 if has_eye(r) else -1
    net = plus(net, use_effect_stats(r, assumptions), use_effect_stats(old, assumptions), sign=[1, 1, -1])
    (land_new, swim_new), (land_old, swim_old) = land_and_swim(r), land_and_swim(old)
    net = plus(net, land_new, land_old, sign=[1, 1, -1])
    return net, {k: v for k, v in plus(swim_new, swim_old, sign=[1, -1]).items() if v}


def _first_pass_swaps(opts, char):
    """(swaps, chars) of pass 1: every option's whole change under key o<j> (set on the option), a weapon also
    with its damage and speed alone under o<j>:wpn, and one point less hit."""
    swaps, chars = {"hit-1": {"Hit (1%)": -1.0}}, {}
    for j, o in enumerate(opts):
        o["key"] = k = f"o{j}"
        swaps[k] = o["total"]
        r, old = o["item"], o["old"]
        if r.get("equip_loc") in WEAPON_LOCS and r.get("weapon") and old and old.get("weapon"):
            chars[k] = weapon_char(char, old["weapon"], r["weapon"])
            swaps[k + ":wpn"], chars[k + ":wpn"] = {}, chars[k]
    return swaps, chars


def _hit_note(assumptions):
    """(zero_misses, note) on how the hit stat is ranked under the inputs' miss rates."""
    zero_misses = all(assumptions[key] == 0 for key in ("OWN_MISS", "JUDGE_MISS", "CONS_MISS"))
    note = "zero modeled miss rates; spare hit is unknown" if zero_misses else "uses the miss rates in the inputs"
    if not zero_misses and assumptions["OWN_MISS"] == 0:
        note = "zero melee misses; ranking assumes no spare melee hit and retains the spell miss rates"
    return zero_misses, note


def _first_pass_values(o, vals, survival, water, vals_w):
    """Set option o's delta, summon value, survival, weapon value and underwater scenario from pass 1."""
    o["summon"] = summon_value(o["item"], vals) - summon_value(o["old"], vals)
    o["delta"] = vals[o["key"]] + o["summon"]
    o["survival"] = survival.get(o["key"])
    o["weapon"] = vals.get(o["key"] + ":wpn")
    o["scenarios"] = ([dict(label=swim_label(o["swim"]), value=vals_w[o["key"]] - o["delta"])]
                      if o["key"] in vals_w else [])
    if o["key"] in water and o["key"] not in vals_w:
        o["caveats_water"] = ["Underwater value not available"]
        o["water_note"] = "underwater value not available (absorbs and healing cover the damage there)"


def _second_pass_swaps(rows, chars, zero_misses):
    """(swaps, chars) of pass 2: each row's change with no hit cost, with a worn set's scored bonuses lost, and
    without the set bonus it turns on."""
    swaps2, chars2 = {}, {}
    for o in rows:
        tot, k = o["total"], o["key"]
        o.update(nohit=None, worst=None, noset=None)
        if zero_misses and tot.get("Hit (1%)", 0.0) < 0:
            swaps2[k + ":nohit"] = {s: v for s, v in tot.items() if s != "Hit (1%)"}
        if o["set_break"] and o["set_break"]["stats"]:
            swaps2[k + ":worst"] = plus(tot, o["set_break"]["stats"], sign=[1, -1])
        if o["set_gain"] and o["set_gain"]["stats"]:
            swaps2[k + ":noset"] = o["net"]
        if k in chars:
            for kk in [x for x in swaps2 if x.startswith(k + ":")]:
                chars2[kk] = chars[k]
    return swaps2, chars2


def evaluate_gear(m, data, d, pulls, *, general=True, inventory=None, options_only=False, score_swaps=None):
    """Evaluate legal inventory swaps. An encounter scorer can omit individual swaps with no finite score."""
    items = data.get("items") or {}
    slots = items.get("slots") or {}
    if not slots:
        raise SystemExit("the inputs file has no item slot map; rerun fpl_export.py")
    shield = next((r for r in items.get("equipped") or [] if r.get("slot") == 17), None)
    if shield and shield.get("equip_loc") == "INVTYPE_SHIELD" and mithril_spike(shield) is False:
        d = {**d, "ASSUMPTIONS": {**d["ASSUMPTIONS"], "SPIKE_DMG": 0}}
    # Items are compared without their enchants; enchant_values scores each enchant on its own.
    equipped = {r["slot"]: enchants.base_item(r) for r in items.get("equipped") or []}
    if "ITEM_RATES" not in d["ASSUMPTIONS"]:
        d = {**d, "ASSUMPTIONS": {**d["ASSUMPTIONS"], "ITEM_RATES": item_effects.rates(d)}}
    sets = {s["set_id"]: s for s in items.get("sets") or []}
    resolve = ((data.get("checks") or {}).get("kroldok_resolve") or {}).get("healing_per_block")
    cands = [(enchants.base_item(r), where) for where in ("bags", "bank") for r in items.get(where) or []]
    unusable, no_slot, no_shield, incomplete_weapons, opts = [], [], [], [], []
    for i, (r, where) in enumerate(cands):
        replacement_slot = r.get("_replacement_slot")
        ss = [replacement_slot] if replacement_slot is not None else slots.get(r.get("equip_loc") or "")
        if not ss:
            no_slot.append(r)
            continue
        if not r.get("usable"):
            unusable.append(r)
            continue
        cur = [(s, equipped.get(s)) for s in ss]
        empty = [s for s, e in cur if e is None]
        for slot, old in ([(empty[0], None)] if general and empty else cur):
            refused = _off_hand_refusal(r, old, slot, general)
            if refused == "no_slot":
                no_slot.append(r)
            elif refused == "no_shield":
                no_shield.append(r)
            if refused:
                continue
            if r.get("equip_loc") in WEAPON_LOCS and not (complete_weapon(r) and complete_weapon(old)):
                incomplete_weapons.append(r["name"])
                continue
            net, swim = _swap_net(r, old, d["ASSUMPTIONS"])
            # A second swap can remove a unique-equipped conflict.
            if inventory is not None and replacement_slot is None and not r.get("_hypothetical"):
                inventory.append(dict(i=i, item=r, where=where, slot=slot, old=old, net=net))
            if not can_equip_copy(r, equipped, slot):    # a second unique item, in either mode
                continue
            g = set_completion(r, old, sets, equipped.values(), resolve=resolve, assumptions=d["ASSUMPTIONS"])
            loss, possible = set_loss(old, r, sets, d["ASSUMPTIONS"].get("KROLDOK_HEAL_PER_BLOCK"), d["ASSUMPTIONS"])
            if loss:
                net = plus(net, loss["stats"], sign=[1, -1])
            opts.append(dict(i=i, item=r, where=where, slot=slot, old=old, net=net, set_gain=g, set_loss=loss, swim=swim,
                             set_break=possible, total=plus(net, g["stats"]) if g and g["stats"] else net))
    if options_only:
        return opts
    if general:
        W, W_surv = general_weights(m, d, pulls)[0], None
    elif d.get("event_weights"):
        W, W_surv = event_weights.prices(m, d)
    else:
        W, W_surv, *_ = run(m, d, pulls)
    # Pass 1: every option's whole change, a set bonus it turns on included; a weapon also with its damage and speed.
    swaps, chars = _first_pass_swaps(opts, d["CHAR"])
    summoned = summon_swaps(d, [x for o in opts for x in (o["item"], o["old"]) if x], equipped.get(16))
    swaps.update(summoned[0])
    chars.update(summoned[1])
    score_swaps = score_swaps or swap_values
    survival = {}
    vals = score_swaps(m, d, pulls, swaps, chars, general=general, survival=survival)
    opts = [o for o in opts if o["key"] in vals]
    # In water: the whole change again with the swim speed change, against your speed in water.
    water = {o["key"]: plus(o["total"], o["swim"]) for o in opts}
    water = {k: v for k, v in water.items() if differs_in_water(v, data)}
    vals_w = water_values(m, d, data, pulls, water, chars, general=general)
    hit_up, hit_down = W.get("Hit (1%)", 0.0), -vals["hit-1"] if "hit-1" in vals else None
    zero_misses, hit_note = _hit_note(d["ASSUMPTIONS"])
    best = {}
    for o in opts:
        _first_pass_values(o, vals, survival, water, vals_w)
        if o["i"] not in best or o["delta"] > best[o["i"]]["delta"]:
            best[o["i"]] = o
    rows = sorted(best.values() if general else opts, key=lambda x: -x["delta"])
    for label, values in stack_values(m, d, pulls, swaps, chars, score_swaps, general=general):
        for o in rows:
            if o["key"] in values:
                o["scenarios"].append(dict(label=label, value=values[o["key"]] - o["delta"]))
    # Pass 2: the same change with no hit cost, with a worn set's scored bonuses lost, without the bonus it turns on.
    swaps2, chars2 = _second_pass_swaps(rows, chars, zero_misses)
    vals2 = score_swaps(m, d, pulls, swaps2, chars2, general=general) if swaps2 else {}
    for o in rows:
        k = o["key"]
        o["nohit"], o["worst"], o["noset"] = vals2.get(k + ":nohit"), vals2.get(k + ":worst"), vals2.get(k + ":noset")
        if o["set_break"] and o["worst"] is None:
            o["worst"] = o["delta"]                     # nothing scored in the bonus; the note lists it
        _describe_option(o, vals, W, d, zero_misses)
    return dict(weights=W, survival_weights=W_surv, rows=rows, hit_up=hit_up, hit_down=hit_down, hit_note=hit_note,
                unusable=unusable, no_slot=no_slot, no_shield=no_shield, incomplete_weapons=incomplete_weapons)


def gear(m, data, d, pulls, out):
    """Print the general-purpose weights and each item comparison (--gear)."""
    items = data.get("items") or {}
    result = evaluate_gear(m, data, d, pulls)
    rows, weights = result["rows"], result["weights"]
    how = f"averaged over {len(pulls)} pulls" if pulls else "one run at the file's START_MANA and T_PULL"
    print(f"General-purpose weights (buff-independent; mean of the {d['FIGHT']['N_MOBS']:g}-mob pull and single "
          f"target, {how}):", file=out)
    print("   ", {k: round(float(v), 2) for k, v in weights.items()}, file=out)
    print(f"    Hit: +1% is worth {result['hit_up']:.2f}; -1% costs {result['hit_down']:.2f} "
          f"({result['hit_note']})", file=out)
    up = [x for x in rows if x["delta"] >= EVEN]
    print(f"\nUpgrades ({len(up)} of {len(rows)} usable items in your {'bags and bank' if items.get('bank') else 'bags'}):",
          file=out)
    for x in up:
        r, old = x["item"], x["old"]
        tag = f"+{x['delta']:.1f}" + (f" (worst case {x['worst']:+.1f})" if x["worst"] is not None else "")
        over = f"over {old['name']}" if old else "into an empty slot"
        print(f"  {tag:>22}  {r['name']} ({x['where']}) {over} [{SLOT_NAMES.get(x['slot'], x['slot'])}]", file=out)
        for n in x["notes"]:
            print(f"  {'':>22}    {n}", file=out)
    if not up:
        print("  none", file=out)
    even = [x for x in rows if -EVEN < x["delta"] < EVEN]
    if even:
        print(f"\nAbout the same (within {EVEN}): " + "; ".join(
            f"{x['item']['name']} {x['delta']:+.2f}" + (f" over {x['old']['name']}" if x["old"] else "")
            + (f" ({', '.join(x['extras'])})" if x["extras"] else "") for x in even),
            file=out)
    rest = [x for x in rows if x["delta"] <= -EVEN]
    if rest:
        print("\nNot upgrades: " + "; ".join(
            f"{x['item']['name']} {x['delta']:+.1f}" + (f" ({', '.join(x['extras'])})" if x["extras"] else "")
            for x in rest), file=out)
    if result["unusable"]:
        print("Can't use: " + "; ".join(f"{r['name']} ({r.get('why_not')})" for r in result["unusable"]), file=out)
    if result["no_slot"]:
        print("Not scored (no slot this mode handles): " + "; ".join(
            f"{r['name']} ({r.get('equip_loc') or 'no slot'})" for r in result["no_slot"]), file=out)
    if result.get("no_shield"):
        print("Not scored (no shield worn to compare with): " + "; ".join(r["name"] for r in result["no_shield"]),
              file=out)
    bank_date = items.get("bank_date")
    if result["incomplete_weapons"]:
        print("Weapon comparisons missing damage or speed: " + "; ".join(result["incomplete_weapons"]), file=out)
    if not bank_date:
        print("Bank: not scanned yet (open your bank with the addon loaded, then export again).", file=out)
    elif not items.get("bank"):
        print(f"Bank: scanned {bank_date}; no gear in it.", file=out)
    else:
        print(f"Bank: scanned {bank_date}.", file=out)
    return rows


# ---------------------------------------------------------------------------
def main(argv, m, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(prog="forever_prot_weights_model.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", help="fpl_export.py JSON file")
    ap.add_argument("--char", choices=("recorded", "buff-independent"), default="recorded")
    ap.add_argument("--per-pull", action="store_true", help="run once per recorded pull and average the weights")
    ap.add_argument("--gear", action="store_true", help="score the items in your bags and bank")
    args = ap.parse_args(argv)
    if not args.inputs:
        ap.error("--char, --per-pull and --gear need --inputs")
    data = load_inputs(args.inputs)
    char = "buff-independent" if args.gear else args.char
    d, kept, extra = merged(m, data, char.replace("-", "_"))
    pulls = pull_list(data) if (args.per_pull or args.gear) else None
    if args.per_pull and not pulls:
        raise SystemExit("--per-pull: the inputs file has no pulls with a start mana and length")
    snap = data.get("snapshot") or {}
    skipped = skipped_pulls(data)
    print(f"inputs: {args.inputs} (snapshot #{snap.get('id')}, {snap.get('date') or 'no date'}, level "
          f"{snap.get('level')}, {len(pull_list(data))} pulls" + (f", {len(skipped)} left out" if skipped else "")
          + f"); CHAR {char}" + (" (--gear always uses it)" if args.gear and args.char != char else ""), file=out)
    pull_levels = (data.get("selection") or {}).get("pull_levels") or []
    if snap.get("level") is not None and any(level != snap["level"] for level in pull_levels):
        levels = ", ".join(str(level) for level in pull_levels)
        print(f"Projection for the level-{snap['level']} sheet using combat recorded at level {levels}.", file=out)
    note = ((data.get("checks") or {}).get("char_vs_pulls") or {}).get("text")
    if note and char == "recorded":
        print("CHAR recorded: " + note, file=out)
    if kept:
        print("kept from the model (not in the inputs): " + ", ".join(kept), file=out)
    if extra:
        print("in the inputs, not used by the model: " + ", ".join(extra), file=out)
    if skipped and pulls is not None:
        print(f"pulls left out ({len(skipped)}): " + "; ".join(skipped), file=out)
    try:
        if args.gear:
            gear(m, data, d, pulls, out)
        else:
            print_weights(m, d, pulls, out)
    except m.SurvivalRateError as e:
        raise SystemExit(str(e)) from e
    return 0
