"""Talents, the spellbook and items, read from a snapshot."""
import collections
from collections.abc import MutableMapping
from typing import cast
import re

from model import item_effects
from model import item_judgements
from pipeline import item_texts
from pipeline.fpl_common import rnd
from pipeline.fpl_sv import as_list, level_of, lines_of, saved_num


# ---------------------------------------------------------------------------
# Snapshot: talents, spellbook
# ---------------------------------------------------------------------------
def talents(snap):
    """name -> (rank, rank text) for ranked talents."""
    out = {}
    for n in as_list((snap.get("talents") or {}).get("nodes")):
        if isinstance(n, dict) and n.get("rank"):
            out[n.get("name")] = (n.get("rank"), n.get("desc_rank") or n.get("desc") or "")
    return out


def rank_no(rank):
    """The number in a spell rank text such as "Rank 3", or 0."""
    m = re.search(r"(\d+)", rank or "")
    return int(m.group(1)) if m else 0


def spellbook(snap):
    """name -> the highest-rank spellbook record."""
    out: dict[str, dict] = {}
    for sp in as_list((snap.get("spellbook") or {}).get("spells")):
        if not isinstance(sp, dict) or not sp.get("name"):
            continue
        cur = out.get(sp["name"])
        if cur is None or rank_no(sp.get("rank")) > rank_no(cur.get("rank")):
            out[sp["name"]] = sp
    return out


def spell_text(sp):
    """Tooltip text of a spellbook record, or its description."""
    return " ".join(lines_of(sp)) or (sp.get("desc") or "")


def mana_cost(sp):
    """Mana cost of a spellbook record, or 0 when it has none."""
    for c in as_list(sp.get("cost")):
        if isinstance(c, dict) and c.get("name") == "MANA":
            return c.get("cost")
    return 0


def ratings_table(snap, consts):
    """Rating points per 1%: the snapshot's own (rating / bonus) where it has them, else constants.yaml."""
    rp = dict(consts.get("ratings_per_pct") or {})
    src = {k: "constants.yaml" for k in rp}
    for r in as_list((snap.get("stats") or {}).get("ratings")):
        rating, bonus = (saved_num(r.get("rating")), saved_num(r.get("bonus"))) if isinstance(r, dict) else (None, None)
        if rating and bonus:                 # "<secret>" and zero values are left to constants.yaml
            rp[r["name"]] = rating / bonus
            src[r["name"]] = "snapshot"
    return rp, src


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------
# Equip lines -> model stats. Forever prints hit, parry, dodge and block as % lines; where an item has such a
# line it wins over the GetItemStats rating for that stat (no rating conversion needed).
EQUIP_LINES = [
    (re.compile(r"Improves your chance to hit by (\d+(?:\.\d+)?)%"), "Hit (1%)"),
    (re.compile(r"chance to [Pp]arry an attack by (\d+(?:\.\d+)?)%"), "Parry (1%)"),
    (re.compile(r"chance to [Dd]odge an attack by (\d+(?:\.\d+)?)%"), "Dodge (1%)"),
    (re.compile(r"chance to block attacks with a shield by (\d+(?:\.\d+)?)%"), "Block (1%)"),
    (re.compile(r"chance to get a critical strike(?: with all spells and attacks)? by (\d+(?:\.\d+)?)%"), "Crit (1%)"),
    (re.compile(r"(?:attacks|chance) to be dodged or parried by (\d+(?:\.\d+)?)%"), "Expertise (1%)"),
    (re.compile(r"Increased Defense \+(\d+)"), "Defense"),
    (re.compile(r"[Bb]lock [Vv]alue of your shield by (\d+)"), "Block value"),
    (re.compile(r"damage and healing done by magical spells and effects by up to (\d+)"), "Spell power"),
    (re.compile(r"damage done by up to (\d+) for all magical spells"), "Spell power"),
    (re.compile(r"damage done by Holy spells and effects by up to (\d+)"), "Spell power"),
    (re.compile(r"^(?:(?:Equip|Set): )?Restores (\d+) [Mm]ana per 5 sec\.?$"), "MP5"),
    # "against Demons" and the like is left to item_effects, which counts it by the share of such enemies.
    (re.compile(r"^(?:Equip|Set): \+(\d+) Attack Power(?! against)"), "Attack power"),
    (re.compile(r"^Set: \+(\d+) Armor"), "Armor"),
]
ENCHANT_NAMES = {"Stamina": ["Stamina"], "Strength": ["Strength"], "Agility": ["Agility"], "Intellect": ["Intellect"],
                 "Spirit": ["Spirit"], "Armor": ["Armor"], "Defense": ["Defense"], "Block Value": ["Block value"],
                 "Spell Power": ["Spell power"], "Attack Power": ["Attack power"],
                 "All Stats": ["Stamina", "Strength", "Agility", "Intellect", "Spirit"]}
ENCHANT_PAIR = re.compile(r"(" + "|".join(ENCHANT_NAMES) + r") \+(\d+)|\+(\d+) (" + "|".join(ENCHANT_NAMES) + r")")


def enchant_fully_read(text):
    """True when every part of an "Enchanted:" line is a stat ENCHANT_PAIR reads: nothing but "and", commas and
    slashes is left (a movement speed or proc part is not)."""
    rest = ENCHANT_PAIR.sub("", text[len("Enchanted:"):] if text.startswith("Enchanted:") else text)
    return not re.sub(r"\band\b|[,/&\s]", "", rest)


def equip_stats(texts):
    """Model stats from Equip:/Set: lines, and the lines that aren't scored. A line with a biome bonus ("This effect
    is tripled in Forest and Grassland areas") is left to item_effects, which counts the bonus by zone."""
    # Counter supplies zero for a missing stat. Rating conversions can add fractional points.
    got = cast(MutableMapping[str, float], collections.Counter())
    unscored = []
    for t in texts:
        # The full stat amount on a timed proc applies only while the buff is active.
        if re.search(r"\bfor \d+(?:\.\d+)? sec\b", t, re.I):
            unscored.append(t)
            continue
        if item_effects.ZONE_BONUS.search(t):
            unscored.append(t)      # a biome bonus: model/item_effects.py reads the whole line (zone_bonus)
            continue
        hit = False
        for rx, stat in EQUIP_LINES:
            for m in rx.finditer(t):
                got[stat] += float(m.group(1))
                hit = True
        if not hit or item_judgements.EXTRA.search(t):
            unscored.append(t)
    return got, unscored


# Lines other code reads: the Cursed Murloc Eye (item_lines.has_eye), lasting movement and swim speed
# (item_lines.movement_line) and Krol'dok Battlegear's stacking Stamina and block heal (model_modes.set_line_stats).
OTHER_READERS = (
    re.compile(r"^Equip: Spells and attacks deal 2 Shadow damage\. Deals 4 times as much damage to Murlocs\.$"),
    re.compile(r"^Equip: (?:Movement|Run|Swim) speed (?:increased|reduced) by \d+%\.?$", re.I),
    re.compile(r"increase your Stamina by \d+ for \d+ sec, stacking up to 20 times", re.I),
)


def read_effects(texts, cooldowns=None, item_id=None, name=None):
    """(effect records, lines left unread) for tooltip lines that aren't plain stats, through model/item_effects.py.
    cooldowns: an internal cooldown in seconds for an effect whose tooltip leaves it out, by line."""
    effects, unread = [], []
    for t in texts:
        if any(rx.search(t) for rx in OTHER_READERS):
            unread.append(t)
            continue
        got = item_effects.parse(t)
        if not got or all(e["kind"] == "none" for e in got):
            unread.append(t)        # tooltips still name a line with no fight value ("Not counted: ...")
        if not got:
            continue
        for e in got:
            if cooldowns and not e["cooldown_s"]:
                e["cooldown_s"] = cooldowns
        effects.extend(item_effects.with_known_rate(got, item_id, name=name))
    return effects, unread


def assumed_rate(effect):
    """True for a proc whose rate neither the tooltip, Wowhead, the known table nor your logs give, so it is
    item_effects.DEFAULTS'."""
    return (effect["kind"] != "none" and effect["trigger"] in item_effects.PROC_TRIGGERS and not effect.get("every")
            and effect.get("rate_source") in (None, "default"))


RESIST_LINE = re.compile(r"[+-]\d+ (?:to )?Holy Resistance")   # the other schools are scored (RESISTANCE<n>_NAME)


def _stat_tokens(item, consts, rp):
    """item_record's stats from the item's stat tokens (constants.yaml item_stats), and the tokens it can't score."""
    stats = cast(MutableMapping[str, float], collections.Counter())
    unscored = []
    mapping, ignored = consts["item_stats"], set(consts.get("item_stats_ignored") or [])
    for k, v in (item.get("stats") or {}).items():
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        m = mapping.get(k)
        if m is None:
            if k not in ignored:
                unscored.append(f"{k} {v}")
            continue
        if isinstance(m, str):
            stats[m] += v
        else:
            per = rp.get(m["rating"])
            if not per:
                unscored.append(f"{m['stat']} rating {v} (rating conversion unknown)")
                continue
            stats[m["stat"]] += v / per
    return stats, unscored


def _enchants(lines):
    """item_record's enchant: its stats, the lines it can't read or reads in part, and a weapon enchant's proc."""
    enchant: collections.Counter[str] = collections.Counter()
    ench_unscored, ench_partial = [], []
    for t in (ln["l"] for ln in lines if ln["l"].startswith("Enchanted:")):
        pairs = ENCHANT_PAIR.findall(t)
        if not pairs:
            ench_unscored.append(t)
        elif not enchant_fully_read(t):
            ench_partial.append(t)
        for a, n1, n2, b in pairs:
            for st in ENCHANT_NAMES[a or b]:
                enchant[st] += int(n1 or n2)
    # a weapon enchant's proc (item_effects.ENCHANT_EFFECTS): an effect of the item it is on
    ench_effects, ench_unscored = read_effects(ench_unscored)
    return enchant, ench_unscored, ench_partial, ench_effects


def set_lines(item, lines, consts=None):
    """Parse set bonuses. Only a worn tooltip has colors that identify active bonuses."""
    consts = consts or {}
    active_set = {c.lower() for c in consts.get("tooltip_colours", {}).get("active_set", [])}
    set_lines = []
    resolve = consts.get("kroldok_resolve") or {}
    for ln in lines:
        m = re.match(r"^(?:\((\d+)\) )?(Set: .*)$", ln["l"])
        if m:
            st_, _ = equip_stats([m.group(2)])
            set_lines.append(dict(text=ln["l"], active=(ln.get("c") or "").lower() in active_set,
                                  pieces=(int(m.group(1)) if m.group(1) else
                                          (consts.get("set_thresholds") or {}).get(item.get("set_id"),
                                              {}).get(m.group(2))),
                                  stats={k: rnd(float(v), 3) for k, v in st_.items()}))
            if item.get("set_id") == resolve.get("set_id") and (
                    m.group(2) == resolve.get("tooltip")
                    or (set_lines[-1]["pieces"] == resolve.get("pieces") and "on block to heal" in m.group(2))):
                set_lines[-1]["effect"] = "Krol'dok Resolve healing"
            elif not st_:
                found, _ = read_effects([m.group(2)])
                if found:
                    set_lines[-1]["effects"] = found
    return set_lines


def _why_not(item, consts, level, red):
    """Why the character can't use the item (proficiency, a red tooltip line, required level), or None."""
    req = item.get("req_level") or 0
    sub = item.get("subclass")
    if item.get("class") == "Weapon":
        prof = sub in consts["gear"]["weapon_subclasses"]
    elif item.get("class") == "Armor":
        prof = sub in consts["gear"]["armor_subclasses"]
    else:
        prof = False
    why = None
    if not prof:
        why = f"can't use {item.get('class')} / {sub}"
    elif red:
        why = "; ".join(red[:2])
    elif level and req > level:
        why = f"requires level {req}"
    return why


def _apply_tooltip_stats(stats, from_lines, effects):
    for stat, v in from_lines.items():
        stats[stat] = v                    # the tooltip's own number wins over the rating conversion
    for e in effects:                      # a biome line's stats are its effect's, not the stat tokens'
        if _biome_stats(e):
            for stat, v in e["stats"].items():
                stats[stat] = max(0.0, stats[stat] - v)


def _line_stats(item, consts, rp, lines):
    """(stats, unscored, other lines, effects, procs, use effect) read from an item's stat tokens and tooltip."""
    stats, unscored = _stat_tokens(item, consts, rp)
    equip_texts = [ln["l"] for ln in lines if ln["l"].startswith("Equip:")]
    from_lines, other = equip_stats(equip_texts)
    other += [ln["l"] for ln in lines if ln["l"].startswith("Use:")]   # not permanent stats
    other += [ln["l"] for ln in lines if ln["l"].startswith("Chance on hit")]
    item_id = saved_num(item.get("item_id"))
    use = (consts.get("use_effects") or {}).get(item_id)
    if use and (use.get("heal") or use.get("mana")):
        other = [u for u in other if not u.startswith("Use:")]     # counted from constants.yaml use_effects
    effects, other = read_effects(other, (consts.get("struck_cooldowns") or {}).get(item_id), item_id)
    procs = [e["text"] for e in effects if assumed_rate(e)]
    # Holy resistance isn't modelled: its stat token is ignored, so name the tooltip line
    other += [ln["l"] for ln in lines if RESIST_LINE.fullmatch(ln["l"])]
    _apply_tooltip_stats(stats, from_lines, effects)
    return stats, unscored, other, effects, procs, use


def _biome_stats(effect):
    """Whether an effect is an equip stat bonus that applies only in some zones (and is not on the stat tokens)."""
    return (effect["trigger"] == "equip" and effect["kind"] == "stats"
            and bool(effect.get("zone_bonus") or effect.get("zone_only")) and not effect.get("beyond_tokens"))


def _block_and_weapon(lines, stats):
    """Add the tooltip's Block line to stats; return the weapon damage range and speed, if any."""
    weapon = None
    for ln in lines:
        m = re.match(r"^(\d+) Block$", ln["l"])
        if m:
            stats["Block value"] += int(m.group(1))
        m = re.match(r"^(\d+) - (\d+) Damage$", ln["l"])
        if m:
            sp = re.match(r"^Speed (\d+(?:\.\d+)?)$", ln.get("r") or "")
            weapon = dict(min=int(m.group(1)), max=int(m.group(2)), speed=float(sp.group(1)) if sp else None)
    return weapon


def _equip_limit(lines):
    """The tooltip's Unique or Unique-Equipped limit, False when the tooltip has none, None for no tooltip."""
    limit = False if len(lines) > 1 else None
    for line in lines:
        restriction = re.fullmatch(r"Unique(?:-Equipped)?(?:: (.+?))?(?: \((\d+)\))?", line["l"], re.I)
        if restriction:
            group, count = restriction.groups()
            return dict(group=group.casefold() if group else None, count=int(count or 1))
    return limit


def _set_name(lines):
    set_name = next((re.sub(r" \(\d+/\d+\)$", "", ln["l"]) for ln in lines
                     if re.search(r" \(\d+/\d+\)$", ln["l"]) and not ln["l"].startswith("(")), None)
    return set_name


def _item_extras(record, lines, use, item, consts):
    """Optional fields for unique limits, item uses and the shield spike."""
    limit = _equip_limit(lines)
    if limit is not None:
        record["equip_limit"] = limit
    if use and (use.get("heal") or use.get("mana")):
        record["use_effect"] = {k: use[k] for k in ("cooldown_s", "heal", "mana") if use.get(k) is not None}
    spike_id = consts["gear"].get("mithril_spike_enchant_id")
    enchant_id = saved_num(item.get("enchant_id"))
    if item.get("equip_loc") == "INVTYPE_SHIELD" and enchant_id is not None and spike_id is not None:
        record["mithril_spike"] = enchant_id == spike_id


def item_record(item, consts, rp, level):
    """An item in the model's stat names, with what couldn't be scored."""
    lines = [ln for ln in as_list(item.get("tooltip")) if isinstance(ln, dict) and isinstance(ln.get("l"), str)]
    stats, unscored, other, effects, procs, use = _line_stats(item, consts, rp, lines)
    weapon = _block_and_weapon(lines, stats)
    enchant, ench_unscored, ench_partial, ench_effects = _enchants(lines)
    set_name = _set_name(lines)
    colours = consts["tooltip_colours"]
    red_rx = re.compile(colours["red"], re.I)
    bonuses = set_lines(item, lines, consts)
    temp = [dict(name=ln["l"], left=ln["v_left"]) for ln in lines if ln.get("v_left")]   # oils and stones (the addon
                                                                                        # moves their countdown here)
    red = [ln["l"] for ln in lines if red_rx.match(ln.get("c") or "")]
    req = item.get("req_level") or 0
    why = _why_not(item, consts, level, red)
    # A slimmed snapshot keeps the item string but not the link; the item string identifies the same variant.
    record = dict(name=item.get("name"), item_id=item.get("item_id"), link=item.get("link") or item.get("item_string"),
                  slot=item.get("slot"),
                  bag=item.get("bag"), bag_slot=item.get("bag_slot"), equip_loc=item.get("equip_loc"),
                  cls=item.get("class"), subclass=item.get("subclass"), req_level=req,
                  item_level=item.get("item_level"), sell_price=saved_num(item.get("sell_price")),
                  usable=why is None, why_not=why, stats={k: rnd(float(v), 3) for k, v in stats.items() if v},
                  enchant=dict(enchant), **(dict(enchant_partial=ench_partial) if ench_partial else {}),
                  unscored=unscored + other + ench_unscored, set_id=item.get("set_id"),
                  set_name=set_name, set_lines=bonuses, weapon=weapon, temp_enchants=temp,
                  **(dict(procs=procs) if procs else {}),
                  **(dict(effects=effects + ench_effects) if effects or ench_effects else {}))
    _item_extras(record, lines, use, item, consts)
    if item.get("tooltip_filled"):
        record["tooltip_filled"] = item["tooltip_filled"]
    return record


def set_bonuses(records):
    """Active set bonuses of the equipped items, counted once per set."""
    out: dict[int, dict] = {}
    for r in records:
        if not r.get("set_id"):
            continue
        s = out.setdefault(r["set_id"], dict(set_id=r["set_id"], name=r.get("set_name"), pieces=0,
                                              active=[], inactive=[], active_lines=[]))
        s["pieces"] += 1
        for ln in r.get("set_lines") or []:
            key = "active" if ln["active"] else "inactive"
            # one bonus whether or not a piece's line names its piece count (the client drops it from active lines)
            if re.sub(r"^\(\d+\) ", "", ln["text"]) not in {re.sub(r"^\(\d+\) ", "", t) for t in s[key]}:
                s[key].append(ln["text"])
                if ln["active"]:
                    s["active_lines"].append(ln)
    for s in out.values():
        st, uns = equip_stats([re.sub(r"^\(\d+\) ", "", line) for line in s["active"]])
        s["stats"] = {k: rnd(float(v), 3) for k, v in st.items()}
        s["unscored"] = uns
    return list(out.values())


def items_section(db, snap, consts, rp):
    """Item records for equipped gear, active set bonuses, bags and bank, with level, bag scan and gear slots."""
    lvl = level_of(snap)
    index, k = item_texts.archive_index(db), saved_num(snap.get("id"))

    bank_db = db.get("bank") if isinstance(db.get("bank"), dict) else {}
    lists = [[i for i in as_list(items) if isinstance(i, dict)]
             for items in (snap.get("equipped"), (snap.get("bags") or {}).get("gear"), bank_db.get("gear"))]
    sets = item_texts.set_texts([i for items in lists for i in items], index, k, worn=lists[0])
    # a copy of each tooltip with the text a cold client cache left out (item_texts); the snapshot stays as saved
    eq, bags, bank = ([item_record(item_texts.complete_item(i, index, k, sets), consts, rp, lvl) for i in items]
                      for items in lists)
    return dict(equipped=eq, sets=set_bonuses(eq), bags=bags, bank=bank, bank_date=bank_db.get("date"), level=lvl,
                bags_scanned=(snap.get("bags") or {}).get("scanned"), slots=consts["gear"]["slots"])


def main_hand(snap, consts, rp):
    """Weapon fields of the equipped main-hand item record, or None."""
    for i in as_list(snap.get("equipped")):
        if isinstance(i, dict) and i.get("slot") == consts["inventory_slots"]["main_hand"]:
            return item_record(i, consts, rp, level_of(snap)).get("weapon")
    return None


def weapon_lost(snap, consts):
    """A slimmed snapshot whose main-hand tooltip the text archive didn't give back (restore_slimmed)."""
    if not snap.get("slim"):
        return False
    return not any(isinstance(i, dict) and i.get("slot") == consts["inventory_slots"]["main_hand"] and i.get("tooltip")
                   for i in as_list(snap.get("equipped")))
