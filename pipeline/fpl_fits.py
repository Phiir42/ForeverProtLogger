"""Conversion factors measured across snapshots, and the spell power in tooltip damage values."""
import collections
import math
import re

from pipeline.fpl_buffs import UnknownBuffs, buff_sum, classify_auras
from pipeline.fpl_char import unread_aura_evidence
from pipeline.fpl_common import STAT_NAMES, V, rnd
from pipeline.fpl_items import main_hand, ratings_table, spell_text, spellbook, weapon_lost
from pipeline.fpl_sv import (
    as_list, helpful_auras, holy_sp, level_of, lua_array_value, saved_num, shown_strike_talent, talent_key, unit_stat,
)


# ---------------------------------------------------------------------------
# Conversion factors measured across snapshots
# ---------------------------------------------------------------------------
def slope_fit(points):
    """Least-squares slope and intercept of (x, y) points; se None unless there are more than two distinct x."""
    xs = sorted({p[0] for p in points})
    if len(xs) < 2:
        return None
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    b = sum((p[0] - mx) * (p[1] - my) for p in points) / sxx
    a = my - b * mx
    se = None
    if len(xs) > 2:
        sse = sum((p[1] - a - b * p[0]) ** 2 for p in points)
        se = math.sqrt(sse / (n - 2) / sxx)
    return b, a, se, len(xs)


CONVERSION_LABELS = {"HP_PER_STA": ("Stamina", "health"), "MANA_PER_INT": ("Intellect", "mana"),
                     "AGI_PER_CRIT": ("Agility", "melee crit"), "AGI_PER_DODGE": ("Agility", "dodge"),
                     "INT_PER_SPELL_CRIT": ("Intellect", "Holy spell crit"), "AP_PER_STR": ("Strength", "attack power")}


def change_fit(points):
    """Slope of y on x from the changes between consecutive points (x, y, snapshot id), oldest first. A change in y
    with x unchanged is a step from something the snapshots don't record (a skill-up, an aura that wasn't read). So is
    a return to an x seen since the last step with a different y: the step is somewhere between the two points. The
    changes from the first point of a step to its last, and the changes on either side of them, are left out. A step
    that comes with a change in x and is never followed by a return to an earlier x can't be seen. Returns slope, se
    (None unless more than two distinct x and two changes), the distinct x and the points used, the number of changes
    in x, and the steps as (point, point)."""
    steps, moves = [], []
    near: set[int] = set()
    last_at: dict[float, int] = {}
    for i, (x, y, _) in enumerate(points):
        k = last_at.get(x)                   # the last point at this x since the last step
        if k is not None and abs(y - points[k][1]) > 1e-6 * max(1.0, abs(points[k][1])):
            steps.append((k, i))
            near.update(range(k, i + 1))
            last_at = {}
        last_at[x] = i
        if i and x != points[i - 1][0]:
            moves.append(i - 1)
    used = [i for i in moves if i not in near and i + 1 not in near]
    out: dict
    out = dict(slope=None, se=None, nx=0, n=0, changes=len(moves), steps=[(points[k], points[j]) for k, j in steps])
    if not used:
        return out
    d = [(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]) for i in used]
    sxx = sum(dx * dx for dx, _ in d)
    b = sum(dx * dy for dx, dy in d) / sxx
    idx = {j for i in used for j in (i, i + 1)}
    xs = {points[j][0] for j in idx}
    if len(xs) > 2 and len(d) > 1:
        out["se"] = math.sqrt(sum((dy - b * dx) ** 2 for dx, dy in d) / (len(d) - 1) / sxx)
    out.update(slope=b, nx=len(xs), n=len(idx))
    return out


def _spirit_point(st, stat, new_state, sid, sink):
    reg = as_list(st.get("GetManaRegen"))
    if (new_state and len(reg) > 1 and saved_num(reg[0]) is not None and saved_num(reg[1]) is not None
            and stat["spi"] is not None):
        sink["SPI_REGEN"].append((stat["spi"], reg[0] - reg[1], sid))     # not-casting minus casting = Spirit regen


def _conversion_points(st, auras, sid, new_state, lvl, consts, sink):
    """measure_conversions' (stat, buff-free value, snapshot id) point for each conversion one snapshot states.
    Spirit regeneration takes one point per state (new_state)."""
    dpp = consts["conversions"]["DEFENSE_PER_PCT"]
    stat = {n: unit_stat(st, i) for i, n in enumerate(STAT_NAMES)}
    hp, mana = saved_num(st.get("UnitHealthMax")), saved_num(st.get("UnitPowerMax"))
    ds = as_list(st.get("UnitDefenseSkill"))
    defense = sum(ds[:2]) if ds else None
    crit_buff = buff_sum(auras, "crit_pct")
    if hp is not None and stat["sta"] is not None:
        sink["HP_PER_STA"].append((stat["sta"], hp - buff_sum(auras, "hp"), sid))
    if mana is not None and stat["int"] is not None:
        sink["MANA_PER_INT"].append((stat["int"], mana - buff_sum(auras, "mana"), sid))
    crit = saved_num(st.get("GetCritChance"))
    if crit is not None and stat["agi"] is not None:
        sink["AGI_PER_CRIT"].append((stat["agi"], crit - crit_buff, sid))
    dodge = saved_num(st.get("GetDodgeChance"))
    if dodge is not None and defense is not None and stat["agi"] is not None:
        base_def = consts["conversions"]["DEFENSE_PER_LEVEL"] * lvl
        from_agi = dodge - buff_sum(auras, "dodge_pct") - (defense - base_def) / dpp
        sink["AGI_PER_DODGE"].append((stat["agi"], from_agi, sid))
    sc = saved_num(lua_array_value(st.get("GetSpellCritChance"), 2))
    if sc is not None and stat["int"] is not None:
        sink["INT_PER_SPELL_CRIT"].append((stat["int"], sc - crit_buff, sid))
    _spirit_point(st, stat, new_state, sid, sink)
    ap = [x for x in as_list(st.get("UnitAttackPower")) if saved_num(x) is not None]
    if ap and stat["str"] is not None:
        sink["AP_PER_STR"].append((stat["str"], sum(ap) - buff_sum(auras, "ap"), sid))


def measure_conversions(snaps, snap, consts, buff_info):
    """Conversion factors from snapshots at the snapshot's level with the same talents. Each slope comes from the
    changes between consecutive snapshots (change_fit), so a step in something the snapshots don't record, such as a
    skill-up, doesn't enter it. The Spirit regeneration fit, which needs its intercept, takes one point per state.
    A conversion whose changes are all in or next to steps gets the constants.yaml value, with a note naming them.
    A snapshot with an unknown buff can't be cleared of it and is left out; so is one that lists no aura while its
    stats show buffs (unread_aura_evidence). The notes name both. Agility and Intellect per 1% crit are checked against
    the level's own value (_level_crit)."""
    lvl, pts, unread, unknown = _conversion_series(snaps, snap, consts, buff_info)
    out: dict[str, dict] = {}
    for key in list(pts) + [k for k in unread if k not in pts]:
        p, lo = pts.get(key, []), _left_out(key, unread, unknown)
        if key == "SPI_REGEN":
            _spirit_fit(out, p, lvl, lo, consts)
        else:
            _change_conversion(out, key, p, lvl, lo, consts)
    _level_crit(out, lvl, consts)
    return out


def _level_crit(out, lvl, consts):
    """Give Agility and Intellect per 1% crit the level's value (constants.yaml crit_per_stat_by_level) where the
    snapshots don't measure them, or measure something else too. The game sets both by level alone, so a fit further
    from the level's value than the tolerance holds crit from another source, such as a trinket's or a weapon skill
    point's, that came with the change in the stat."""
    rule = consts.get("crit_per_stat_by_level")
    if not rule or lvl is None:
        return
    for key, line in rule["lines"].items():
        expected = line["at_54"] + line["per_level"] * (lvl - 54)
        found = out.get(key)
        measured = found and str(found.get("source")).startswith("snapshots")
        if measured and abs(found["value"] / expected - 1) <= rule["tolerance"]:
            continue
        why = (f"the snapshots gave {found['value']}, too far from it to be the stat alone" if measured
               else (found or {}).get("note") or f"not measured from the snapshots at level {lvl}")
        out[key] = V(rnd(expected, 3), "constants.yaml", note=f"the value for level {lvl}; {why}")


def _conversion_series(snaps, snap, consts, buff_info):
    """(level, points by conversion, points of snapshots whose buffs weren't read, ids of snapshots with an unknown
    buff) from the snapshots at snap's level with its talents."""
    lvl, tk = level_of(snap), talent_key(snap)
    series, seen = [], set()
    for s in snaps:
        if not (s.get("complete") and s.get("stats") and level_of(s) == lvl and talent_key(s) == tk):
            continue
        k = s.get("hash") or s.get("id")
        series.append((s, k not in seen))  # every snapshot in order for the changes; one per state for the pooled fit
        seen.add(k)
    pts: collections.defaultdict[str, list[tuple]] = collections.defaultdict(list)
    unread: collections.defaultdict[str, list[tuple]] = collections.defaultdict(list)
    unknown = []
    for s, new_state in series:
        try:
            auras = classify_auras(s, consts, buff_info)
        except UnknownBuffs:
            unknown.append(s.get("id"))   # a snapshot with an unknown buff can't be corrected for it
            continue
        st = s["stats"]
        sink = pts                    # nor can one whose buffs weren't read: its points only go into the notes
        if not helpful_auras(s):
            weapon = None if weapon_lost(s, consts) else main_hand(s, consts, ratings_table(s, consts)[0])
            if unread_aura_evidence(s, snaps, consts, buff_info, weapon):
                sink = unread
        _conversion_points(st, auras, s.get("id"), new_state, lvl, consts, sink)

    return lvl, pts, unread, unknown


def _left_out(key, unread, unknown):
    """Note text naming the snapshots left out of a conversion's fit."""
    parts, ids = [], sorted({q[2] for q in unread.get(key, [])})
    if ids:
        parts.append(", ".join(f"#{i}" for i in ids)
                     + (" is left out: it lists no aura while its" if len(ids) == 1 else
                        " are left out: they list no aura while their") + " stats show buffs")
    if unknown:
        parts.append(", ".join(f"#{i}" for i in unknown)
                     + (" is left out: it lists a buff" if len(unknown) == 1 else " are left out: they list buffs")
                     + " that constants.yaml doesn't have")
    return "; ".join(parts)


def _spirit_fit(out, p, lvl, lo, consts):
    """SPI_REGEN and REGEN_BASE from one point per state (the fit needs its intercept)."""
    f = slope_fit(p) if p else None
    if f:
        b, a, se, nx = f
        src = f"snapshots:n={len(p)}"
        out["SPI_REGEN"] = V(rnd(b, 4), src, n=nx, se=rnd(se, 4), note=f"level {lvl}: mana per second per "
                             "Spirit outside the five-second rule (GetManaRegen)" + (f"; {lo}" if lo else ""))
        out["REGEN_BASE"] = V(rnd(a, 3), src, n=nx, note=f"level {lvl}: the same fit's intercept, mana per "
                                                          "second" + (f"; {lo}" if lo else ""))
    elif lo:
        why = f"not measured from the snapshots at level {lvl} (it needs two with different values); {lo}"
        for k in ("SPI_REGEN", "REGEN_BASE"):
            out[k] = V(consts["conversions"][k], "constants.yaml", note=why)


def _change_conversion(out, key, p, lvl, lo, consts):
    """One conversion from the changes between consecutive snapshots, or the constants.yaml value with a note."""
    f = change_fit(p)
    b, se, nx = f["slope"], f["se"], f["nx"]
    xl, yl = CONVERSION_LABELS[key]
    steps = step_text(f["steps"], p, xl, yl)
    spans = "that span" if len(f["steps"]) == 1 else "those spans"
    if b is None:
        if f["changes"]:               # every change in the stat is in or next to a step
            note = (f"not measured from the snapshots at level {lvl}: {steps}, and every change between "
                    f"consecutive snapshots is in or next to {spans}")
        else:
            note = f"not measured from the snapshots at level {lvl} (it needs two with different values)"
            if steps:
                note += f"; {steps}"
        if lo:
            note += f"; {lo}"
        if f["changes"] or steps or lo:
            out[key] = V(consts["conversions"][key], "constants.yaml", note=note)
        return
    src = f"snapshots:n={f['n']}"
    note = f"level {lvl}: {nx} distinct values, from the changes between consecutive snapshots"
    if steps:
        note += f"; {steps}, so the changes in and next to {spans} are left out"
    if lo:
        note += f"; {lo}"
    if key in ("HP_PER_STA", "MANA_PER_INT", "AP_PER_STR"):
        out[key] = V(rnd(b, 3), src, n=nx, se=rnd(se, 4), note=note)
    elif b > 0:
        out[key] = V(rnd(1.0 / b, 3), src, n=nx, se=rnd(se / b / b, 3) if se else None, note=note)


def step_text(steps, points, xl, yl):
    """change_fit's steps as note text: a change between consecutive snapshots at the same stat value, or a return to
    a value seen before with a different result."""
    pos = {q[2]: i for i, q in enumerate(points)}
    same = [(a, c) for a, c in steps if pos[c[2]] == pos[a[2]] + 1]
    parts = [f"{yl} changed with {xl} unchanged between "
             + ", ".join(f"#{a[2]} and #{c[2]} ({c[1] - a[1]:+.4g})" for a, c in same)] if same else []
    parts += [f"{yl} at #{c[2]} is {c[1] - a[1]:+.4g} from #{a[2]}'s at the same {xl}"
              for a, c in steps if pos[c[2]] != pos[a[2]] + 1]
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Tooltip damage values (Forever's tooltips include spell power)
# ---------------------------------------------------------------------------
def tooltip_value(rec, tip):
    """(value, rounding sd, other part) from a spell's tooltip, or None."""
    m = re.search(tip["pattern"], spell_text(rec), re.S)
    if not m:
        return None
    nums = [int(x) for x in m.groups()]
    d = tip.get("divisor", 1)
    if tip.get("combine") == "mean":
        v, sd = sum(nums) / len(nums), math.sqrt(len(nums) / 12) / len(nums)
    else:
        v, sd = sum(nums), math.sqrt(len(nums) / 12)
    other = nums[tip["other_part"]] / d if "other_part" in tip else None
    return v / d, sd / d, other


def tooltip_series(snaps, snap, consts):
    """Per ability: the tooltip damage at each level, talent set and spell power seen with the current rank; the spell
    power coefficient as the slope within a level and talent set (the base can rise with level); and the damage at
    0 spell power by level."""
    out = {}
    book_now, lvl_now, tal_now = spellbook(snap), level_of(snap), talent_key(snap)
    for name, keys in (consts.get("abilities") or {}).items():
        tip = keys.get("tooltip")
        cur = book_now.get(tip["spell"]) if tip else None
        # fpl_sv.fill_for_replay marks a tooltip taken from a snapshot at another spell power.
        tv_now = tooltip_value(cur, tip) if cur and not cur.get("tooltip_inferred") else None
        if not tv_now or cur is None:
            continue
        groups = _tooltip_groups(snaps, tip, cur, shown_strike_talent(snap))
        e = dict(spell=tip["spell"], rank=cur.get("rank"), value_now=tv_now[0], sp_now=holy_sp(snap), level_now=lvl_now,
                 other_tick=tv_now[2], rounding_sd=round(tv_now[1], 4),
                 points=[dict(level=g[0], talents_as_now=g[1] == tal_now, sp=sp, values=sorted(v))
                         for g, d in sorted(groups.items(), key=lambda kv: kv[0][0] or 0)
                         for sp, v in sorted(d.items())])
        if any(len(v) > 1 for d in groups.values() for v in d.values()):
            e["note"] = "tooltips disagree at the same level, talents and spell power"
        else:
            e.update(_coefficient_fit(groups, tv_now[1], lvl_now))
        out[name] = e
    return out


def _tooltip_groups(snaps, tip, cur, strike_talent):
    """{(level, talent key): {spell power: tooltip values}} of complete snapshots with the current rank. Holy Strike's
    values are taken to the current tooltip's Sacred Arbiter factor (strike_talent)."""
    groups: collections.defaultdict[tuple, collections.defaultdict[float, set[float]]]
    groups = collections.defaultdict(lambda: collections.defaultdict(set))
    for s in snaps:
        if not (s.get("complete") and s.get("stats")):
            continue
        rec = spellbook(s).get(tip["spell"])
        if not rec or rec.get("rank") != cur.get("rank") or rec.get("tooltip_inferred"):
            continue
        tv, sp = tooltip_value(rec, tip), holy_sp(s)
        if tv is not None and sp is not None:
            scale = strike_talent / shown_strike_talent(s) if tip["spell"] == "Holy Strike" else 1.0
            groups[(level_of(s), talent_key(s))][sp].add(round(tv[0] * scale, 4))
    return groups


def _coefficient_fit(groups, rounding_sd, lvl_now):
    """The spell power coefficient fitted within each level and talent set, its error (at least the tooltips'
    rounding), and the damage at 0 spell power by level; or the scope note when no group has two spell powers."""
    sxx = sxy = 0.0
    used, n_sp = [], 0
    for g, d in groups.items():
        if len(d) < 2:
            continue
        xs = sorted(d)
        ys = [next(iter(d[x])) for x in xs]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        sxx += sum((x - mx) ** 2 for x in xs)
        sxy += sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        used.append((g, xs, ys, mx, my))
        n_sp += len(xs)
    if sxx <= 0:
        return dict(scope="no level and talent set has two spell powers")
    b = sxy / sxx
    se = rounding_sd / math.sqrt(sxx)               # from the tooltips' rounding
    dof = n_sp - len(used) - 1
    if dof > 0:
        rss = sum((y - my - b * (x - mx)) ** 2 for g, xs, ys, mx, my in used for x, y in zip(xs, ys))
        se = max(se, math.sqrt(rss / dof / sxx))
    by_level: collections.defaultdict[int, list[float]] = collections.defaultdict(list)
    for (lvl, _), d in groups.items():
        by_level[lvl] += [next(iter(v)) - b * x for x, v in d.items()]
    b0 = {lvl: sum(v) / len(v) for lvl, v in by_level.items()}
    lv_used = sorted({g[0] for g, *_ in used}, key=lambda x: x or 0)
    return dict(coef=b, coef_se=se, n_sp=n_sp, base0=b0.get(lvl_now), base0_by_level=dict(sorted(b0.items())),
                scope=("level " if len(lv_used) == 1 else "levels ") + ", ".join(str(x) for x in lv_used)
                + (" (each talent set apart)" if len(used) > len(lv_used) else ""))


def tooltip_level_shift(tip, pull_level):
    """How much the tooltip's damage at 0 spell power rises from the pulls' level to the snapshot's, or None."""
    b0 = (tip or {}).get("base0_by_level") or {}
    now = (tip or {}).get("level_now")
    if pull_level is None or now is None or pull_level == now or pull_level not in b0 or now not in b0:
        return None
    return b0[now] - b0[pull_level]
