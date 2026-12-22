"""CHAR as recorded and buff-independent, resistances, and the block value check."""
import re

from pipeline.fpl_buffs import UnknownBuffs, classify_auras, stat_mult
from pipeline.fpl_common import STAT_NAMES, V, rnd
from pipeline.fpl_sv import as_list, helpful_auras, holy_sp, level_of, lua_array_value, saved_num, unit_stat


# ---------------------------------------------------------------------------
# CHAR
# ---------------------------------------------------------------------------
RES_SCHOOLS = ("FIRE", "NATURE", "FROST", "SHADOW", "ARCANE")   # UnitResistance order, schools 2-6


def snapshot_resistances(snap):
    """{school: total resistance} from a snapshot's UnitResistance rows (schools 2-6), where readable."""
    st = snap.get("stats") or {}
    out = {}
    for i, sch in enumerate(RES_SCHOOLS, start=3):
        r = saved_num(lua_array_value(lua_array_value(st.get("UnitResistance"), i), 2))
        if r is not None:
            out[sch] = r
    return out


def resistances_in_pulls(snaps, in_effect):
    """Pull-weighted mean resistance per school over the snapshots in effect at the pulls: the resistance the
    logged magic damage already passed."""
    by_id = {s.get("id"): s for s in snaps}
    sums: dict[str, float] = {}
    weights: dict[str, float] = {}
    for sid, k in in_effect.items():
        for sch, r in snapshot_resistances(by_id.get(sid) or {}).items():
            sums[sch] = sums.get(sch, 0) + r * k
            weights[sch] = weights.get(sch, 0) + k
    return {sch: sums[sch] / weights[sch] for sch in sums}


def _recorded_hit(st, c, S):
    """Combine the hit modifier with the item rating when both are readable."""
    hit = saved_num(st.get("GetHitModifier")) or 0
    hr = [r.get("bonus") for r in as_list(st.get("ratings")) if isinstance(r, dict) and r.get("name") == "CR_HIT_MELEE"]
    if hr and hr[0] is not None and saved_num(hr[0]) is None:
        c["HIT"] = V(None, S, note=f"GetHitModifier {hit} + hit from items, which the addon recorded as {hr[0]!r}")
    else:
        item_hit = (hr[0] or 0) if hr else 0
        c["HIT"] = V(rnd(hit + item_hit), S, note=f"GetHitModifier {hit} + hit from items {item_hit}%")


def char_recorded(snap, auras):
    """CHAR values as recorded in a snapshot's stats, buffs included. MP5 adds the camp's Mana Well."""
    st, h = snap.get("stats") or {}, snap.get("header") or {}
    c = {}
    S = "snapshot"
    c["LEVEL"] = V(h.get("level"), S)
    c["HP"] = V(saved_num(st.get("UnitHealthMax")), S)
    c["ARMOR"] = V(saved_num(lua_array_value(st.get("UnitArmor"), 2)), S)
    ds = as_list(st.get("UnitDefenseSkill"))
    c["DEF"] = V(sum(ds[:2]) if ds else None, S, note="base skill + modifier")
    ap = [x for x in as_list(st.get("UnitAttackPower")) if saved_num(x) is not None]
    c["AP"] = V(sum(ap) if ap else None, S)
    c["SP"] = V(holy_sp(snap), S, note="Holy spell damage bonus")
    c["DODGE"] = V(rnd(saved_num(st.get("GetDodgeChance"))), S)
    c["PARRY"] = V(rnd(saved_num(st.get("GetParryChance"))), S)
    c["BLOCK"] = V(rnd(saved_num(st.get("GetBlockChance"))), S)
    c["STR"] = V(unit_stat(st, 0), S)
    _recorded_hit(st, c, S)
    c["CRIT"] = V(rnd(saved_num(st.get("GetCritChance"))), S)
    c["HOLY_CRIT"] = V(rnd(saved_num(lua_array_value(st.get("GetSpellCritChance"), 2))), S,
                       note="Holy school critical strike chance, including Intellect and active buffs")
    ep = as_list(st.get("GetExpertisePercent"))
    c["EXP"] = V(rnd(saved_num(ep[0])) if ep and saved_num(ep[0]) is not None else 0.0, S)
    dmg = as_list(st.get("UnitDamage"))
    c["W_MIN"] = V(rnd(dmg[0], 2) if dmg else None, S, note="UnitDamage: weapon damage with attack power")
    c["W_MAX"] = V(rnd(dmg[1], 2) if len(dmg) > 1 else None, S)
    spd = st.get("UnitAttackSpeed")
    spd = as_list(spd)[0] if isinstance(spd, (list, dict)) else spd
    c["SPEED"] = V(rnd(saved_num(spd), 3), S, note="UnitAttackSpeed, with any haste")
    c["INT"] = V(unit_stat(st, 3), S)
    for i, sch in enumerate(RES_SCHOOLS, start=3):     # UnitResistance schools 2-6, one-based rows 3-7: total
        c["RES_" + sch] = V(saved_num(lua_array_value(lua_array_value(st.get("UnitResistance"), i), 2)), S,
                            note=f"UnitResistance {sch.lower()} total, buffs included")
    c["SPI"] = V(unit_stat(st, 4), S)
    c["MANA"] = V(saved_num(st.get("UnitPowerMax")), S)
    reg = as_list(st.get("GetManaRegen"))
    stat_mp5 = round(5 * reg[1], 1) if len(reg) > 1 and saved_num(reg[1]) is not None else 0
    periodic = sum(b["effects"].get("mp5", 0) for b in auras if b["kind"] == "camp")
    c["MP5"] = V(stat_mp5 + periodic, S, note=f"{stat_mp5} from items and auras (GetManaRegen while casting x 5)"
                                               + (f" + {periodic} from the camp's Mana Well" if periodic else ""))
    return c


# Buffs the buff-independent CHAR takes off. "proc" is a gear effect whose average the model already adds (a set
# bonus in set_thresholds), so the stacks up when the snapshot was taken would count twice.
REMOVED_KINDS = frozenset(("group", "camp", "world", "consumable", "proc"))


def weapon_buff_names(snap):
    """Oils and stones named on the snapshot's equipped items' tooltips (the lines with a time left)."""
    return {ln["l"] for it in as_list(snap.get("equipped")) if isinstance(it, dict)
            for ln in as_list(it.get("tooltip"))
            if isinstance(ln, dict) and ln.get("v_left") and isinstance(ln.get("l"), str)}


def shows_in_stats(buff):
    """Whether a classified buff changes a stat char_recorded compares: not resistances or periodic mana, and not a
    camp's mana per 5 seconds, which GetManaRegen leaves out."""
    keys = {k for k in buff["effects"] if not k.startswith("resist")} - {"mana_per_s"}
    if buff["kind"] == "camp":
        keys.discard("mp5")
    return bool(keys)


def _changing_buffs(other, consts, buff_info, carried):
    """Stat-changing buffs other than the oils and stones already on the weapon."""
    try:
        listed = classify_auras(other, consts, buff_info)
    except UnknownBuffs as e:
        listed = e.known                 # its known buffs still change its stats
    changing = sorted({b["name"] for b in listed if shows_in_stats(b)
                       and not (b["spell_id"] is None and b["name"] in carried)})
    return changing


def unread_aura_evidence(snap, snaps, consts, buff_info, weapon):
    """Why a snapshot that lists no helpful aura probably had buffs it didn't read, or []. The addon keeps only the
    auras it could read and records no failure, so an empty list can mean either. Evidence: an attack speed faster than
    the main-hand weapon's, or another complete snapshot at the same level that recorded the same stats while listing
    buffs, your own included, that change them. An oil or stone that the snapshot's own weapon carries doesn't count."""
    if helpful_auras(snap):
        return []
    why = []
    mine = {k: v["value"] for k, v in char_recorded(snap, []).items()}
    speed, w_speed = mine.get("SPEED"), (weapon or {}).get("speed")
    if speed and w_speed and w_speed - speed > consts["export"]["speed_check_s"]:
        why.append(f"its attack speed {speed:g} s is faster than the main-hand weapon's {w_speed:g} s")
    carried = weapon_buff_names(snap)
    for other in sorted(snaps, key=lambda o: abs((o.get("time") or 0) - (snap.get("time") or 0))):
        if other is snap or not other.get("complete") or not other.get("stats") or level_of(other) != level_of(snap):
            continue
        changing = _changing_buffs(other, consts, buff_info, carried)
        if changing and {k: v["value"] for k, v in char_recorded(other, []).items()} == mine:
            why.append(f"its recorded stats are the same as snapshot #{other['id']}'s, which listed "
                       f"{', '.join(changing)}")
            break
    return why


# Inspiration, the priest buff that raises armor by 25% (config/constants.yaml buffs).
INSPIRATION = 14893


def _matching_armor(snap, snaps, consts, buff_info, setup, key, flat):
    """Armor at matching snapshots with the same flat bonuses and no percentage increase."""
    matches = []
    for other in snaps:
        if other is snap or not other.get("id") or not other.get("time"):
            continue
        distance = abs(other["time"] - snap["time"])
        if distance > 3600 or setup(other) != key or not helpful_auras(other):
            continue
        try:
            buffs = classify_auras(other, consts, buff_info)
        except UnknownBuffs:
            continue
        if any(b["effects"].get("armor_pct") or b.get("spell_id") == INSPIRATION for b in buffs):
            continue
        if sum(b["effects"].get("armor", 0) for b in buffs) != flat:
            continue
        armor = saved_num(lua_array_value(other["stats"].get("UnitArmor"), 2))
        if armor and armor > 0:
            matches.append((distance, other["id"], armor))
    return matches


def inspiration_reference(snap, snaps, auras, consts, buff_info):
    """Find a consistent sheet reading without Inspiration on the same character setup."""
    if not any(a.get("spell_id") == INSPIRATION for a in auras):
        return None
    if any(a["effects"].get("armor_pct") and a.get("spell_id") != INSPIRATION for a in auras):
        return None

    def setup(s):
        guid = (s.get("header") or {}).get("guid")
        agi = unit_stat(s.get("stats") or {}, 1)
        gear = as_list(s.get("equipped"))
        nodes = as_list((s.get("talents") or {}).get("nodes"))
        if not (s.get("complete") and guid and level_of(s) and agi and gear and nodes and s.get("time")):
            return None
        if any(not isinstance(x, dict) or not x.get("slot") or not x.get("link") for x in gear):
            return None
        if any(not isinstance(n, dict) or not n.get("node_id") or saved_num(n.get("rank")) is None for n in nodes):
            return None
        return (guid, level_of(s), agi, {x["slot"]: x["link"] for x in gear},
                {n["node_id"]: (n.get("entry_id"), n["rank"]) for n in nodes})

    key = setup(snap)
    if key is None:
        return None
    flat = sum(a["effects"].get("armor", 0) for a in auras)
    matches = _matching_armor(snap, snaps, consts, buff_info, setup, key, flat)
    if len({armor for _, _, armor in matches}) == 1:
        _, source, armor = min(matches)
        return source, armor
    return None


def _armor_without(armor, removed, armor_reference):
    """buff_independent's armor before the removed buffs' percent bonus, and the note on how it was found."""
    # Inspiration's displayed percentage can differ from the change in total armor.
    arm_mult = 1.0
    for b in removed:
        arm_mult *= 1 + b["effects"].get("armor_pct", 0) / 100
    base = armor / arm_mult if armor is not None else 0
    reason = f", / {arm_mult:g} without the percent armor buff" if arm_mult != 1.0 else ""
    if armor_reference and armor and arm_mult > 1:
        source, measured = armor_reference
        # Reject unexplained large changes, including unlisted armor debuffs.
        if measured < armor and abs(measured - base) <= base * 0.01:
            base = measured
            reason = f", {measured:g} without Inspiration in snapshot #{source}"
    return base, reason


def _spell_power_check(c, val, items, kept, consts):
    """Compare recorded spell power with items and your own buffs. Spell power that no listed buff explains is a
    party or instance effect with no visible aura; above export.sp_unexplained_min it is left out of c["SP"]."""
    # an enchant's spell power (a Mystic armor kit) is part of the item's
    sp_items = sum(i["stats"].get("Spell power", 0) + (i.get("enchant") or {}).get("Spell power", 0)
                   for i in items["equipped"]) + sum(
        s["stats"].get("Spell power", 0) for s in items["sets"])
    sp_self = sum(b["effects"].get("sp", 0) for b in kept)
    left = (c["SP"]["value"] or 0) - sp_items - sp_self
    sp_check = dict(recorded=val["SP"], items=rnd(sp_items, 1), self_buffs=sp_self, unexplained=rnd(float(left), 1))
    if abs(left) >= consts["export"]["sp_unexplained_min"]:
        c["SP"] = V(rnd(sp_items + sp_self, 1), "items",
                    note=f"{val['SP']} as recorded; {left:+.0f} spell power that no "
                    "listed buff explains (a party or instance effect) is left out")
    return sp_check


def _speed_without(val, removed, weapon, consts, setv):
    """buff_independent's attack speed without the removed haste buffs (set through setv), and a note when it
    differs from the weapon's own speed by more than export.speed_check_s."""
    haste = 1.0
    for b in removed:
        haste *= 1 + b["effects"].get("haste_pct", 0) / 100
    speed_note = None
    if val.get("SPEED"):
        s_bi = val["SPEED"] * haste
        if haste != 1.0:
            setv("SPEED", s_bi, f"x {haste:.3f} without the haste buffs")
        if weapon and weapon.get("speed") and abs(s_bi - weapon["speed"]) > consts["export"]["speed_check_s"]:
            speed_note = (f"the attack speed without the removed buffs, {s_bi:.3f} s, differs from the weapon's own "
                          f"{weapon['speed']} s")
    return speed_note


def buff_independent(rec, auras, consts, conv, items, weapon, *, armor_reference=None):
    """CHAR with group, camp, world and consumable buffs taken off (your own buffs kept)."""
    # Another paladin's Blessing of Kings multiplies stats exactly as the player's own does, and the character the
    # model takes is the one with the player's own Kings, so it is kept as if it were the player's.
    def others_kings(b):
        return b["kind"] in REMOVED_KINDS and "stat_mult" in b["effects"] and b["name"] == "Blessing of Kings"

    kings_note = None
    if any(others_kings(b) for b in auras):
        kings_note = "Blessing of Kings came from another paladin; it is kept as your own (same stat multiplier)."
    removed = [b for b in auras if b["kind"] in REMOVED_KINDS and not others_kings(b)]
    kept = [b for b in auras if b["kind"] not in REMOVED_KINDS or others_kings(b)]
    c, sp_check, speed_note = with_buffs(rec, auras, removed, kept, consts, conv, items, weapon, armor_reference)
    names = ", ".join(sorted({b["name"] for b in removed})) or "none"
    return c, removed, kept, sp_check, dict(removed=names, stat_mult_now=stat_mult(auras),
                                            stat_mult_kept=stat_mult(kept),
                                            speed_check=speed_note, kings=kings_note)


def with_buffs(rec, auras, removed, kept, consts, conv, items, weapon, armor_reference, *, deltas=None,
               source="snapshot-minus-buffs"):
    """(CHAR, spell power check, speed note) for the recorded sheet with `removed` taken off and `kept` left on.
    `deltas` replaces the primary stat changes that follow from those two lists (planned_character)."""
    c = {k: dict(v) for k, v in rec.items()}
    val = {k: v["value"] for k, v in rec.items()}

    def g(key):
        x = conv.get(key)
        return x["value"] if isinstance(x, dict) and x.get("value") else consts["conversions"][key]

    def flat(key):
        return sum(b["effects"].get(key, 0) for b in removed)

    if deltas is None:
        deltas = _stat_deltas(val, items, {n: stat_mult(auras, n) for n in STAT_NAMES},
                              {n: stat_mult(kept, n) for n in STAT_NAMES}, flat)

    def setv(key, value, why):
        if value is None or saved_num(val.get(key)) is None:
            return
        c[key] = V(rnd(float(value), 3), source, note=f"{val[key]} as recorded; {why}")

    # A value the addon couldn't read counts as 0 in the sums; setv then leaves it unread.
    read, deltas = {k: saved_num(v) or 0 for k, v in val.items()}, {n: v or 0 for n, v in deltas.items()}
    _primary_changes(read, deltas, flat, g, weapon, consts, setv)
    _defense_changes(read, deltas, flat, g, removed, armor_reference, consts, setv)
    speed_note = _speed_without(val, removed, weapon, consts, setv)
    return c, _spell_power_check(c, val, items, kept, consts), speed_note


def _stat_deltas(val, items, m_now, m_kept, flat):
    """Each primary stat's change when the removed buffs come off. The effective stat now is
    (base + all buff points) x m_now; without the removed buffs it is (base + kept points) x m_kept. m_now and m_kept
    are per stat: Kings-type multipliers times the stat's own percent buffs (spi_pct)."""
    st = {}
    for i, n in enumerate(STAT_NAMES):
        pts = flat(n) + flat("all_stats")
        st[n] = pts
    d = {}
    us = {"str": val["STR"], "int": val["INT"], "spi": val["SPI"]}
    for n in STAT_NAMES:
        if n in us and us[n] is not None:
            d[n] = (us[n] / m_now[n] - st[n]) * m_kept[n] - us[n]
        else:
            d[n] = None
    # stamina and agility aren't CHAR keys; their changes come from the snapshot's UnitStat via items["now"]
    for n in ("sta", "agi"):
        x = items["unit_stat"].get(n)
        d[n] = (x / m_now[n] - st[n]) * m_kept[n] - x if x is not None else -st[n] * m_kept[n]

    return d


def _primary_changes(val, d, flat, g, weapon, consts, setv):
    """Strength, Intellect, Spirit, health, mana, attack power and weapon damage without the removed buffs."""
    if d["str"]:
        setv("STR", val["STR"] + d["str"], f"{d['str']:+.1f} Strength")
    if d["int"]:
        setv("INT", val["INT"] + d["int"], f"{d['int']:+.1f} Intellect")
    if d["spi"]:
        setv("SPI", val["SPI"] + d["spi"], f"{d['spi']:+.1f} Spirit")
    hp_sta, mana_int, ap_str = g("HP_PER_STA"), g("MANA_PER_INT"), g("AP_PER_STR")
    if d["sta"] or flat("hp"):
        setv("HP", val["HP"] + hp_sta * d["sta"] - flat("hp"),
             f"{d['sta']:+.1f} Stamina x {hp_sta}" + (f", {-flat('hp'):+} health" if flat("hp") else ""))
    if d["int"] or flat("mana"):
        setv("MANA", val["MANA"] + mana_int * d["int"] - flat("mana"), f"{d['int']:+.1f} Intellect x {mana_int}")
    dap = ap_str * d["str"] - flat("ap")
    if dap:
        setv("AP", val["AP"] + dap, f"{dap:+.1f} attack power")
        spd = (weapon or {}).get("speed") or val["SPEED"]
        if not spd:
            return
        dw = dap / consts["conversions"]["AP_PER_DPS"] * spd
        setv("W_MIN", val["W_MIN"] + dw, f"{dw:+.2f} weapon damage from attack power")
        setv("W_MAX", val["W_MAX"] + dw, f"{dw:+.2f} weapon damage from attack power")


def _defense_changes(val, d, flat, g, removed, armor_reference, consts, setv):
    """Armor, crit, dodge, parry, block, hit, defense, MP5, spell power and resistances without the removed buffs."""
    armor = val.get("ARMOR")
    base, reason = _armor_without(armor, removed, armor_reference)
    darm = base - (armor or 0) + consts["conversions"]["ARMOR_PER_AGI"] * d["agi"] - flat("armor")
    if darm:
        setv("ARMOR", val["ARMOR"] + darm, f"{-flat('armor'):+} armor, {d['agi']:+.1f} Agility"
             + reason)
    dcrit = d["agi"] / g("AGI_PER_CRIT") - flat("crit_pct")
    if abs(dcrit) > 1e-9:
        setv("CRIT", val["CRIT"] + dcrit, f"{d['agi']:+.1f} Agility / {g('AGI_PER_CRIT')}"
             + (f", {-flat('crit_pct'):+}% crit" if flat("crit_pct") else ""))
    if val.get("HOLY_CRIT") is not None and (d["int"] or flat("crit_pct")):
        delta_int = d["int"] or 0
        setv("HOLY_CRIT", val["HOLY_CRIT"] + delta_int / g("INT_PER_SPELL_CRIT") - flat("crit_pct"),
             f"{delta_int:+.1f} Intellect / {g('INT_PER_SPELL_CRIT')}, {-flat('crit_pct'):+}% crit from buffs")
    ddod = d["agi"] / g("AGI_PER_DODGE") - flat("dodge_pct")
    if abs(ddod) > 1e-9:
        setv("DODGE", val["DODGE"] + ddod, f"{d['agi']:+.1f} Agility / {g('AGI_PER_DODGE')}")
    for key, fk in (("PARRY", "parry_pct"), ("BLOCK", "block_pct"), ("HIT", "hit_pct"), ("DEF", "defense")):
        if flat(fk) and val[key] is not None:        # None: the addon couldn't read it
            setv(key, val[key] - flat(fk), f"{-flat(fk):+} from buffs")
    if flat("mp5"):
        setv("MP5", val["MP5"] - flat("mp5"), f"{-flat('mp5'):+} MP5 from buffs")
    if flat("sp"):
        setv("SP", val["SP"] - flat("sp"), f"{-flat('sp'):+} spell power from buffs")
    for sch in RES_SCHOOLS:                     # Shadow Protection, Mark of the Wild and the like
        dres = flat("resist") + flat("resist_" + sch.lower())
        if dres and val.get("RES_" + sch) is not None:
            setv("RES_" + sch, max(0, val["RES_" + sch] - dres), f"{-dres:+} {sch.lower()} resistance from buffs")


# ---------------------------------------------------------------------------
# Block value check
# ---------------------------------------------------------------------------
def block_value_check(items, strength, consts, shield_spec):
    """GetShieldBlock against shield_spec x (shield block + item block value) + Str / STR_PER_BV + BV_OFFSET."""
    shield = [i for i in items["equipped"] if i.get("equip_loc") == "INVTYPE_SHIELD"]
    sh_block = 0
    for i in shield:
        for ln in i.get("_lines", []):
            m = re.match(r"^(\d+) Block$", ln)
            if m:
                sh_block = int(m.group(1))
    total_bv = sum(i["stats"].get("Block value", 0) for i in items["equipped"]) + sum(
        s["stats"].get("Block value", 0) for s in items["sets"])
    other = total_bv - sh_block
    offset = consts["conversions"]["BV_OFFSET"]
    pred = shield_spec * (sh_block + other) + strength / consts["conversions"]["STR_PER_BV"] + offset
    got = items.get("GetShieldBlock")
    return dict(GetShieldBlock=got, predicted=rnd(pred, 2), difference=rnd(got - pred, 2) if got is not None else None,
                formula=f"{shield_spec} x (shield block {sh_block} + item block value {rnd(float(other), 1)}) "
                f"+ Str {strength}/"
                        f"{consts['conversions']['STR_PER_BV']} {offset:+}",
                shield_block=sh_block, item_block_value=rnd(float(other), 1))
