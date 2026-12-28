"""Values measured from the combat logs on the selected pulls and on bootstrap resamples."""
import collections
import math
import random
import statistics

from pipeline.fpl_char import RES_SCHOOLS
from pipeline.fpl_items import main_hand, spellbook, weapon_lost
from pipeline.fpl_sv import as_list, saved_num, snapshot_at, snapshot_strike_talent
from pipeline import combat_summary
# ---------------------------------------------------------------------------
# Values from the combat logs (computed on the selected pulls and on bootstrap resamples)
# ---------------------------------------------------------------------------
def spell_ranks(snaps):
    """Spell ID -> rank, for every rank the snapshots' spellbooks have shown."""
    out = {}
    for s in snaps:
        for rec in as_list((s.get("spellbook") or {}).get("spells")):
            if isinstance(rec, dict) and rec.get("spell_id") is not None and rec.get("rank"):
                out[rec["spell_id"]] = rec.get("rank")
    return out


def _spell_rank(lp, spell, rank_of, book, snap):
    ids = ((lp.get("casts") or {}).get(spell) or {}).get("ids") or []
    seen = {rank_of[i] for i in ids if i in rank_of}
    unknown = sorted({i for i in ids if i not in rank_of})
    if unknown:
        return ("unverified", f"spell IDs not in recorded spellbooks: {', '.join(map(str, unknown))}")
    elif len(seen) == 1:
        return (seen.pop(), "cast in the pull")
    elif len(seen) > 1:
        return ("mixed: " + ", ".join(sorted(seen)), "cast in the pull")
    elif spell in book and book[spell].get("rank"):
        return (book[spell].get("rank"), f"snapshot #{snap['id']}")
    elif snap and snap.get("slim"):                 # its spellbook is gone
        return ("unverified", f"snapshot #{snap['id']}, in effect for the pull, was slimmed by the addon, "
                              "and the text archive doesn't give back this spell")
    else:
        return ("unverified", "no recorded rank at the start of the pull")


def pull_ranks(lp, snap, consts, rank_of):
    """{spell: (rank, where it was read)} for the spells whose tooltips the abilities use: from the spell IDs cast in
    the pull when they name one rank, else from the snapshot in effect."""
    book = spellbook(snap) if snap else {}
    out = {}
    for keys in (consts.get("abilities") or {}).values():
        spell = (keys.get("tooltip") or {}).get("spell")
        if not spell or spell in out:
            continue
        out[spell] = _spell_rank(lp, spell, rank_of, book, snap)
    return out


def _pull_haste(lp, addon_pulls, haste_by_id, w):
    # A missing buff list leaves the hasted swing interval unknown.
    haste = set()
    for pull in addon_pulls:
        buffs = pull_buff_ids(pull)
        multiplier = (math.prod(1 + pct / 100 for sid, pct in haste_by_id.items() if sid in buffs)
                      if buffs is not None else None)
        haste.add(multiplier)
    if len(haste) == 1 and None not in haste:
        lp["_haste"] = h = haste.pop()
        if w and w.get("speed"):
            lp["_speed"] = w["speed"] / h


def prepare_pulls(pairs, snaps, consts, rp):
    """Per log pull: the snapshot in effect, its main-hand weapon, the swing interval (weapon speed with haste) and the
    rank of each ability."""
    haste_by_id = {sid: e["effects"].get("haste_pct", 0) for sid, e in (consts.get("buffs") or {}).items()
                   if isinstance(e.get("effects"), dict) and e["effects"].get("haste_pct")}
    by_log: dict[int, tuple[dict, list[dict]]] = {}
    for a, lp in pairs:
        if lp is not None:
            by_log.setdefault(id(lp), (lp, []))[1].append(a)
    weapons, rank_of = {}, spell_ranks(snaps)
    for lp, addon_pulls in by_log.values():
        sheets = [snapshot_at(snaps, a["start"]) for a in addon_pulls]
        s = sheets[0] if all(other is sheets[0] for other in sheets) else None
        lp["_ranks"] = pull_ranks(lp, s, consts, rank_of)
        if s is None:
            lp["_no_weapon_why"] = ("no snapshot for their pull" if all(x is None for x in sheets) else
                                    "different snapshots in effect for the addon pulls matched to their log pull")
            continue
        lp["_snapshot"] = s["id"]
        lp["_strike_talent"] = snapshot_strike_talent(s)
        if weapon_lost(s, consts):            # its tooltips are gone, so its weapon can't be read
            lp["_no_weapon_why"] = (f"snapshot #{s['id']}, in effect for the pull, was slimmed by the addon, and its "
                                    "weapon's tooltip isn't in the text archive")
            w = None
        else:
            if s["id"] not in weapons:
                weapons[s["id"]] = main_hand(s, consts, rp)
            w = lp["_weapon"] = weapons[s["id"]]
        _pull_haste(lp, addon_pulls, haste_by_id, w)


def start_mana(lp, max_age):
    """(share of max mana at the pull's start, where it was read). The parser's start reading is the last one before
    the pull's first event; when a mob's swing opens the pull that reading can be much older, so past max_age seconds
    the first reading in the pull (or the mana at the first cast) is used instead."""
    m = lp["mana"]
    age = m.get("start_age_s")
    if m.get("start") is not None and m.get("max") and age is not None and age <= max_age:
        return m["start"] / m["max"], "the last reading before the pull" + (f" ({age:g} s before)" if age else "")
    old = f"; the last reading before it was {age:g} s old" if age is not None else ""
    f = lp.get("_mana_first")
    if f and f[1]:
        return f[0] / f[1], f"the first reading in the pull, {f[2]:g} s in{old}"
    if m.get("first_cast") is not None and m.get("max"):
        return m["first_cast"] / m["max"], f"the mana at the first cast{old}"
    if m.get("start") is not None and m.get("max"):
        return m["start"] / m["max"], (f"a reading {age:g} s old "
                                       f"(nothing newer)") if age is not None else "the start reading"
    return None, None


def pull_spell_power(addon_pulls, log_pull):
    """Keep the addon's Holy spell power and the log's most recent spell power as separate readings."""
    readings = []
    for pull in addon_pulls:
        value = saved_num(pull.get("holy_sp"))
        if value is None:
            continue
        readings.append(dict(addon_id=pull.get("id"), holy_sp=value, source=pull.get("holy_sp_source"),
                             age_s=saved_num(pull.get("holy_sp_age_s"))))
    state = log_pull.get("me_at_start") or {}
    log_sp = saved_num(state.get("sp"))
    if not readings and log_sp is None:
        return None
    return dict(addon=readings, log_sp=log_sp,
                log_age_s=(log_pull.get("mana") or {}).get("start_age_s") if log_sp is not None else None)


def buckets(points):
    """(sp, n, sum, sumsq) buckets of (sp, value) points."""
    b: collections.defaultdict[float, list[float]] = collections.defaultdict(lambda: [0, 0.0, 0.0])
    for sp, v in points:
        x = b[float(sp)]
        x[0] += 1
        x[1] += v
        x[2] += v * v
    return [(sp, x[0], x[1], x[2]) for sp, x in sorted(b.items())]


def finite(x):
    return x if isinstance(x, (int, float)) and math.isfinite(x) else None


def json_safe(x):
    """x with NaN and infinite numbers as None: strict JSON has no NaN. The parser's rates are NaN when they have no
    denominator, such as the crit rate of an ability that never landed."""
    if isinstance(x, float):
        return finite(x)
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    return x


def pull_interval(pulls, consts):
    """Mean time from one pull's start to the next pull's start in the same log, each gap capped at
    export.pull_gap_cap_s (a longer gap is a break), and the number of gaps. The dungeon's pace: how often a use effect
    with a long cooldown is ready."""
    cap = (consts.get("export") or {}).get("pull_gap_cap_s", 600)
    starts = collections.defaultdict(set)
    for p in pulls:
        if saved_num(p.get("t_start")) is not None:
            starts[p.get("log")].add(p["t_start"])
    gaps = [min(b - a, cap) for ts in starts.values() for a, b in zip(sorted(ts), sorted(ts)[1:])]
    return (statistics.mean(gaps) if gaps else None), len(gaps)


def fear_values(pulls):
    """Fears on you (parse_combatlog, constants fears): FEARED_S, the seconds feared per pull, and FEAR_PULLS, the
    share of pulls with a fear. Pulls parsed before the count existed read as having none."""
    if not pulls:
        return {}
    return dict(FEARED_S=sum(p.get("feared_s") or 0.0 for p in pulls) / len(pulls),
                FEAR_PULLS=sum(1 for p in pulls if p.get("fears") or p.get("feared_s")) / len(pulls))


def log_values(pulls, consts, ctx):
    """Every scalar the export takes from the logs, for one set of pulls."""
    s = combat_summary.summarize(pulls, consts)
    out = {"summary": s, "pulls": len(pulls)}
    _fight_values(out, s, pulls, ctx)
    _white_values(out, s, pulls, consts)
    ab = s.get("abilities") or {}
    for name, keys in (consts.get("abilities") or {}).items():
        if ab.get(name):
            _ability_values(out, name, keys, ab[name], pulls, consts, ctx)
    _cast_values(out, s, ab, pulls, consts, ctx)
    return out


def _front_blocks(out, s, pulls):
    arc = s.get("incoming_arc") or {}
    if arc.get("placed"):
        out["BEHIND"] = arc["behind_share_pct"] / 100
        out["BEHIND|se"] = arc["behind_share_se_pct"] / 100
        out["BEHIND|n"] = arc["placed"]
    # TALENTS: block bonuses against attackers in front of you, the only ones you can block
    br = s.get("block_by_state_front") or {}
    for st, key in (("hs", "HS_BLOCK"), ("redoubt", "REDOUBT")):
        if st in br and "bonus_pct" in br[st]:
            out[key] = br[st]["bonus_pct"] / 100
            out[key + "|se"] = br[st]["bonus_se_pct"] / 100
            out[key + "|n"] = br[st]["n"]
    inc: collections.Counter[str] = collections.Counter()
    for p in pulls:
        for oc in p["incoming_melee"].values():
            inc.update(oc)
    out["crits_taken"] = inc["crit"] + inc["crit_blocked"] + inc["crit_absorbed"]
    out["crits_blocked"] = inc["crit_blocked"]
    out["blocks"] = sum(inc[k] for k in combat_summary.BLOCK_KINDS)


def _fight_values(out, s, pulls, ctx):
    """FIGHT values: enemy level, count, swing speed and size, schools, armor, attacks from behind; block bonuses."""
    att = [a for p in pulls for a in p["attackers"].values()]
    out["MOB_LVL"] = s.get("attacker_level_median")
    out["MOB_LVL|n"] = sum(1 for a in att if a.get("level") and a["level"] > 0)
    out["N_MOBS_mean"] = s.get("attackers_per_pull_mean")
    rate = s.get("swings_per_s_all")
    out["swings_per_s_all"] = rate
    n_mobs = ctx.get("n_mobs", max(1, int(round(out["N_MOBS_mean"] or 1))))
    out["MOB_SPEED"] = (n_mobs / rate) if rate else None
    raw = s.get("swing_base_median_all_landed")
    out["MOB_RAW_HIT"] = raw
    out["MOB_RAW_HIT|n"] = sum(1 for p in pulls for r in p["incoming_landed"] if r[1])
    ns = s.get("nonswing_landed_per_swing")
    out["PHYS_SHARE"] = raw / (raw + ns) if raw and ns is not None else None
    by_school = s.get("nonswing_landed_by_school") or {}
    total = sum(by_school.values())
    for sch in RES_SCHOOLS:
        out["MAG_" + sch] = by_school.get(sch.lower(), 0) / total if total else None
    out["MOB_ARMOR"] = s.get("attacker_armor_median")
    _front_blocks(out, s, pulls)


def _white_values(out, s, pulls, consts):
    """Your white swing outcomes, glancing damage and the share of expected swings that happened."""
    wo: collections.Counter[str] = collections.Counter()
    active_swings = 0
    expected = 0.0
    for p in pulls:
        outcomes = p["outgoing_white"]["outcomes"]
        wo.update(outcomes)
        if p.get("_speed"):
            expected += p["duration_s"] / p["_speed"]
            active_swings += sum(outcomes.values()) - sum(p["extra_attacks"].values())
    nw = sum(wo.values())
    for key, oc, scale in (("OWN_MISS", "miss", 100), ("MOB_DODGE", "dodge", 100), ("MOB_PARRY", "parry", 100),
                           ("GLANCE", "glancing", 1)):
        out[key] = scale * wo[oc] / nw if nw else None
        out[key + "|x"], out[key + "|n"] = wo[oc], nw
    out["GLANCE_DMG"] = s.get("glance_dmg_ratio") if wo["glancing"] >= consts["export"]["min_glances"] else None
    if expected:
        out["MELEE_ACTIVE"] = active_swings / expected


def _ability_values(out, name, keys, a, pulls, consts, ctx):
    """Miss, crit and damage fit for one ability from its hits at the snapshot's rank."""
    use = _same_rank_pulls(out, name, keys, pulls, ctx)
    _ability_rates(out, name, keys, a)
    pts = [h for p in use for h in ((p.get("_hits") or {}).get(name) or [])]
    out[f"{name}|hits"] = 0
    if not pts:
        return
    sb, sa = sum(h[1] for h in pts), sum(h[2] for h in pts)
    # damage dealt runs a flat ~1 per hit above the log's base figure, whatever the hit's size; the base and
    # coefficient below are in damage dealt, so the extra lands in the base
    out[f"{name}|extra"], out[f"{name}|extra_n"] = (sa - sb) / len(pts), len(pts)
    out[f"{name}|raw_mean"] = sa / len(pts)
    vals = [(h[0], h[2], h[1]) for h in pts]          # (spell power, amount, base)
    if name == consts["names"]["consecration"] and ctx.get("cons_split") is not None:
        # ticks on the first four targets carry the extra damage; ticks below the split are the base part alone
        lo = [v for v in vals if v[2] < ctx["cons_split"]]
        vals = [v for v in vals if v[2] >= ctx["cons_split"]]
        out[f"{name}|other_frac"] = len(lo) / len(pts)
        out[f"{name}|other_n"] = len(lo)
        out[f"{name}|other_mean"] = statistics.mean(v[1] for v in lo) if lo else None
    elif name == "Holy Strike" and ctx.get("hstrike_wpn") is not None:
        vals = _holy_strike_values(out, name, use, consts, ctx)
    if vals:
        _damage_fit(out, name, vals)


def _same_rank_pulls(out, name, keys, pulls, ctx):
    """The pulls whose hits of the ability are at the snapshot's rank; counts the hits left out and why."""
    ranks_now = ctx.get("ranks_now") or {}
    # hits at another rank than the snapshot's are left out of the damage values
    spell = (keys.get("tooltip") or {}).get("spell")
    want, use, other = ranks_now.get(spell), [], 0
    unverified: collections.Counter[str] = collections.Counter()
    for p in pulls:
        r = (p.get("_ranks") or {}).get(spell)
        if want and r and r[0] != want:
            k = len((p.get("_hits") or {}).get(name) or [])
            other += k
            if k:                          # why each hit is left out, so the reasons add up to the total
                unverified[r[1] if r[0] == "unverified" else f"cast at {r[0]}"] += k
        else:
            use.append(p)
    out[f"{name}|other_rank_hits"] = other
    out[f"{name}|unverified_rank_why"] = dict(unverified)
    return use


def _ability_rates(out, name, keys, a):
    """Attempts, miss and crit rates with their counts, and the crit multiplier."""
    misses = sum(a["misses"].values())
    out[f"{name}|attempts"] = a["hits"] + a["crits"] + misses
    if "miss" in keys:
        out[keys["miss"]] = finite(a.get("miss_pct"))
        out[keys["miss"] + "|x"], out[keys["miss"] + "|n"] = misses, a["hits"] + a["crits"] + misses
    if "crit" in keys:
        out[keys["crit"]] = finite(a.get("crit_pct"))         # the parser's rate is NaN when nothing landed
        out[keys["crit"] + "|x"], out[keys["crit"] + "|n"] = a["crits"], a["hits"] + a["crits"]
    if "crit_mult" in keys and a.get("crit_mult"):
        out[keys["crit_mult"]] = a["crit_mult"]
        out[keys["crit_mult"] + "|n"] = a["crits"]


def _damage_fit(out, name, vals):
    """Mean damage, spell power and the damage-on-spell-power fit of (spell power, amount, base) points."""
    n = len(vals)
    bk = buckets([(v[0], v[1]) for v in vals])
    msp = sum(v[0] for v in vals) / n
    mean = sum(v[1] for v in vals) / n
    out[f"{name}|hits"] = n
    out[f"{name}|mean_sp"], out[f"{name}|mean"] = msp, mean
    out[f"{name}|base_mean"] = sum(v[2] for v in vals) / n
    out[f"{name}|sp_range"] = max(v[0] for v in vals) - min(v[0] for v in vals)
    fit = combat_summary.linfit(bk)
    if fit:
        out[f"{name}|fit_base"], out[f"{name}|fit_coef"], out[f"{name}|fit_se"] = fit


def _holy_strike_values(out, name, use, consts, ctx):
    """Holy Strike points with the weapon part taken off: (spell power, amount, base) per hit."""
    # take off the weapon part: the weapon's own damage plus the hit's attack power (the log's, less its
    # offset) over the strike's fixed swing time, as the model adds it back
    per_dps, v2, ws = consts["conversions"]["AP_PER_DPS"], [], []
    no_weapon: collections.Counter[str] = collections.Counter()
    norm = consts["conversions"]["HSTRIKE_NORM_SPEED"]
    for p in use:
        w, off = p.get("_weapon"), p.get("_ap_offset")
        hits = (p.get("_hits") or {}).get(name) or []
        why = (p.get("_no_weapon_why") or (None if w and w.get("speed") else "no main-hand weapon in the snapshot")
               or (None if off is not None else "no attack power calibration for their log"))
        if why:
            if hits:
                no_weapon[why] += len(hits)
            continue
        # Sacred Arbiter: a hit from before the talent counts at the size it would have with the tooltip's talents
        talent = ctx.get("strike_talent", 1.0) / p.get("_strike_talent", 1.0)
        for sp, b, amount, ap in hits:
            if ap is None:
                no_weapon["no attack power reading"] += 1
                continue
            wd = (w["min"] + w["max"]) / 2 + (ap - off) / per_dps * norm
            b, amount = b * talent, amount * talent
            v2.append((sp, amount - ctx["hstrike_wpn"] * wd, b - ctx["hstrike_wpn"] * wd))
            ws.append(wd)
    out[f"{name}|w_mean"] = statistics.mean(ws) if ws else None
    out[f"{name}|no_weapon_hits"] = sum(no_weapon.values())
    out[f"{name}|no_weapon_why"] = dict(no_weapon)
    return v2


def _cast_values(out, s, ab, pulls, consts, ctx):
    """Cast rates, costs, mana income, constant damage from others, absorbs and pull timing."""
    T = s.get("combat_s") or 0
    _cast_rates(out, s, ab, consts, T)
    _other_damage(out, s, ab, pulls, consts, ctx, T)
    _mana_and_timing(out, s, pulls, consts, T)


def _cast_rates(out, s, ab, consts, T):
    """Judgement and Holy Strike cooldowns in use, Consecration uptime and logged mana costs over T combat seconds."""
    cs = s.get("casts") or {}
    jof = ab.get(consts["names"]["judgement_damage"])
    j_att = (jof["hits"] + jof["crits"] + sum(jof["misses"].values())) if jof else 0
    if j_att and T:
        out["JUDGE_CD"], out["JUDGE_CD|n"] = T / j_att, j_att
    if (cs.get("Holy Strike") or {}).get("n") and T:
        out["HSTRIKE_CD"], out["HSTRIKE_CD|n"] = T / cs["Holy Strike"]["n"], cs["Holy Strike"]["n"]
    if T:
        n_cons = (cs.get("Consecration") or {}).get("n", 0)
        out["CONS_UPTIME"] = min(1.0, n_cons * consts["conversions"]["TICKS_PER_CONSECRATION"] / T)
        out["CONS_UPTIME|n"] = n_cons
    for name in ("Judgement", "Holy Strike", "Consecration", "Holy Shield", "Seal of Fury"):
        if name in cs:
            out[f"cast|{name}|log_cost"] = cs[name].get("mean_cost")


def _other_damage(out, s, ab, pulls, consts, ctx, T):
    """Time out of the five-second rule, Murloc share, shield spike damage, constant damage from others, and the
    share of Seal of Fury damage absorbed."""
    out["OUT5_FRAC"] = s.get("OUT5_FRAC")
    hits = sum(p.get("eye_hits", {}).get("total", 0) for p in pulls)
    out["MURLOC_SHARE"] = sum(p.get("eye_hits", {}).get("murloc", 0) for p in pulls) / hits if hits else 0.
    spike = ab.get(consts.get("shield_spike") or "")
    if spike and (spike.get("hits") or spike.get("crits")):
        out["SPIKE_DMG"], out["SPIKE_DMG|n"] = spike.get("mean_hit"), spike.get("hits")
        out["SPIKE_PER_BLOCK"] = (spike["hits"] + spike.get("crits", 0)) / out["blocks"] if out["blocks"] else None
    tot: collections.Counter[str] = collections.Counter()
    for p in pulls:
        for name, who in (consts.get("const_dps") or {}).items():
            a = p["abilities"].get(name)
            if a:
                tot[who] += a["dmg"] + a["crit_dmg"]
    if T:
        out["CONST_DPS"] = sum(tot.values()) / T
        out["CONST_DPS_self"] = tot["self"] / T
    seal = sum((p["abilities"].get("Seal of Fury") or {}).get("dmg", 0)
               + (p["abilities"].get("Seal of Fury") or {}).get("crit_dmg", 0) for p in pulls)
    absorbed = sum(p.get("_absorbed", 0) for p in pulls)
    out["seal_damage"], out["absorbed"] = seal, absorbed
    out["ABSORB_EFF"] = absorbed / seal if seal and ctx.get("absorbs_read") else None


def _mana_and_timing(out, s, pulls, consts, T):
    """Shield Specialization refund, Mana Spring income, pull length, interval and starting mana."""
    g = s.get("mana_gains") or {}
    ss = g.get(consts["names"]["shield_spec"])
    maxes = [p["mana"]["max"] for p in pulls if p["mana"]["max"]]
    if ss and maxes:
        out["ss_refund_log"] = ss["per_proc"] / statistics.mean(maxes)
    ms = g.get("Mana Spring")
    out["MANA_SPRING"] = (ms["total"] / T) if ms and T else 0.0
    durs = [p["duration_s"] for p in pulls]
    out["T_PULL"] = statistics.mean(durs) if durs else None
    out["PULL_INTERVAL"], out["PULL_INTERVAL|n"] = pull_interval(pulls, consts)
    sm = [x for x in ((p["_start_mana"][0] if "_start_mana" in p else start_mana(p, float("inf"))[0]) for p in pulls)
          if x is not None]
    out["START_MANA"] = statistics.mean(sm) if sm else None
    out["START_MANA|n"] = len(sm)


def bootstrap(pulls, consts, ctx, keys, B, seed):
    """Values of each key over B resamples of the pulls (with replacement)."""
    rng = random.Random(seed)
    vals = collections.defaultdict(list)
    for _ in range(B):
        smp = [pulls[rng.randrange(len(pulls))] for _ in pulls]
        v = log_values(smp, consts, ctx)
        for k in keys:
            x = v.get(k)
            if isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(x):
                vals[k].append(x)
    return vals


def rate_se(x, n, scale):
    """Agresti-Coull standard error of a proportion x/n (not zero when x is 0 or n)."""
    if not n:
        return None
    nt = n + 4
    p = (x + 2) / nt
    return scale * math.sqrt(p * (1 - p) / nt)


def combined_se(lv, se, key, scale=None):
    """Bootstrap error, raised to the binomial error for rates and the parser's error for block bonuses."""
    s = se.get(key)
    if scale is not None and lv.get(key + "|n"):
        b = rate_se(lv[key + "|x"], lv[key + "|n"], scale)
        s = b if s is None else max(s, b)
    if lv.get(key + "|se") is not None:
        s = lv[key + "|se"] if s is None else max(s, lv[key + "|se"])
    return s


def pull_buff_ids(pull):
    """Recorded start buff IDs, or None if the start state is unavailable."""
    buffs = pull.get("buffs")
    source = pull.get("buffs_source")
    if not isinstance(buffs, (list, dict)) or source == "unknown":
        return None
    if source == "cache" and not buffs and saved_num(pull.get("buffs_age_s")) is None:
        return None
    return set(as_list(buffs))
