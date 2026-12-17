"""Compute aggregate model inputs and sampling errors from parsed pulls."""
import collections
from collections.abc import MutableMapping
from typing import cast
import math
import statistics

PHYSICAL = 1
SCHOOL_NAMES = {0: "physical", 1: "holy", 2: "fire", 3: "nature", 4: "frost", 5: "shadow",
                6: "arcane"}   # school bit -> name

# Incoming swing outcomes that are blocks. block_absorbed is a swing the log shows as absorbed in full that the
# shield spike answered (Parser.credit_spike).
BLOCK_KINDS = ("block_partial", "block_full", "crit_blocked", "block_absorbed")
# Where an attacker stands when it swings: within 90 degrees of your facing or not. An enemy behind you is never
# dodged, parried or blocked (docs/parser-validation.md).
ARCS = ("front", "behind")


def pct(a, b):
    return 100.0 * a / b if b else float("nan")


def se_pct(p, n):
    """Standard error of a proportion p over n trials, in percent; NaN when n is 0."""
    return 100.0 * math.sqrt(max(p * (1 - p), 0) / n) if n else float("nan")


def block_by_state(counters):
    """Block rate per buff state over a list of {state: outcome counts}, with each state's rate above "none"."""
    br = {}
    base_rate = None
    for st in ("none", "redoubt", "hs", "both"):
        c: collections.Counter[str] = collections.Counter()
        for by_state in counters:
            c.update(by_state.get(st) or {})
        n = sum(c.values())
        b = sum(c[k] for k in BLOCK_KINDS)
        if n:
            r = b / n
            br[st] = dict(n=n, blocks=b, rate_pct=round(100 * r, 2), se_pct=round(se_pct(r, n), 2))
            if st == "none":
                base_rate = (r, n)
    for st in ("redoubt", "hs", "both"):
        if st in br and base_rate:
            r, n = br[st]["blocks"] / br[st]["n"], br[st]["n"]
            br[st]["bonus_pct"] = round(100 * (r - base_rate[0]), 1)
            br[st]["bonus_se_pct"] = round(100 * math.sqrt(r * (1 - r) / n + base_rate[0]
                * (1 - base_rate[0]) / base_rate[1]), 1)
    return br


def linfit(points):
    """points: list of (x, n, sum, sumsq) buckets -> intercept, slope, slope SE (weighted by n)."""
    n = sum(b[1] for b in points)
    if n < 3 or len({b[0] for b in points}) < 2:
        return None
    sx = sum(b[0] * b[1] for b in points)
    sy = sum(b[2] for b in points)
    sxx = sum(b[0] * b[0] * b[1] for b in points)
    sxy = sum(b[0] * b[2] for b in points)
    syy = sum(b[3] for b in points)
    den = n * sxx - sx * sx
    if den == 0:
        return None
    slope = (n * sxy - sx * sy) / den
    icpt = (sy - slope * sx) / n
    sse = syy - icpt * sy - slope * sxy
    var = max(sse, 0) / (n - 2) if n > 2 else 0
    se = math.sqrt(var * n / den) if den > 0 else float("nan")
    return icpt, slope, se


def _attackers(pulls, out):
    """summarize: attackers per pull, their levels and armor."""
    att = [a for p in pulls for a in p["attackers"].values()]
    lv = [a["level"] for a in att if a["level"] and a["level"] > 0]
    out["attackers_per_pull_mean"] = round(statistics.mean([p["n_attackers"] for p in pulls]), 2) if pulls else None
    out["attackers_per_pull_median"] = statistics.median([p["n_attackers"] for p in pulls]) if pulls else None
    if lv:
        out["attacker_level_median"] = statistics.median(lv)
        lvw = [a["level"] for a in att if a["level"] and a["level"] > 0 for _ in range(a["swings"])]
        out["attacker_level_median_by_swings"] = statistics.median(lvw) if lvw else None
    arm = [a["armor"] for a in att if a["armor"]]
    if arm:
        out["attacker_armor_median"] = statistics.median(arm)


def _incoming_melee(pulls, out, T):
    """summarize: the incoming melee table and swing sizes. Returns the swing count and the base
    sizes of the landed swings."""
    tot: collections.Counter[str] = collections.Counter()
    for p in pulls:
        for st, oc in p["incoming_melee"].items():
            tot.update(oc)
    n_sw = sum(tot.values())
    out["incoming_swings"] = n_sw
    out["incoming_table_pct"] = {k: round(pct(v, n_sw), 2) for k, v in sorted(tot.items())}
    landed_kinds = ("hit", "crit", "crush", "absorb_full", "crit_absorbed") + BLOCK_KINDS
    n_landed = sum(tot[k] for k in landed_kinds)
    out["swings_per_s_all"] = round(n_sw / T, 3) if T else None
    out["swings_per_s_landed"] = round(n_landed / T, 3) if T else None
    bases = [r[1] for p in pulls for r in p["incoming_landed"] if r[1]]
    bases_hit = [r[1] for p in pulls for r in p["incoming_landed"] if r[5] == "hit" and r[1]]
    if bases:
        out["swing_base_median_all_landed"] = statistics.median(bases)
        out["swing_base_median_hits_only"] = statistics.median(bases_hit) if bases_hit else None
    blk = [r[2] for p in pulls for r in p["incoming_landed"] if r[5] == "block_partial"]
    if blk:
        out["partial_block_amount_median"] = statistics.median(blk)
        out["partial_blocks"] = len(blk)
    return n_sw, bases


def _incoming_arc(pulls, out):
    """summarize: block rates by Holy Shield and Redoubt state, and where the attackers stood."""
    # block rate by Holy Shield / Redoubt state: over every swing, and over the swings from attackers in front
    out["block_by_state"] = block_by_state([p["incoming_melee"] for p in pulls])
    arcs = [p.get("incoming_arc") or {} for p in pulls]
    out["block_by_state_front"] = block_by_state([a.get("front") or {} for a in arcs])
    # where the attackers stood
    placed: dict = {}
    for side in ARCS:
        c: collections.Counter[str] = collections.Counter()
        for a in arcs:
            for oc in (a.get(side) or {}).values():
                c.update(oc)
        n = sum(c.values())
        if n:
            placed[side] = dict(n=n, blocks=sum(c[k] for k in BLOCK_KINDS),
                                **{k: c[k] for k in ("miss", "dodge", "parry")})
    n_placed = sum(v["n"] for v in placed.values())
    if n_placed:
        share = placed.get("behind", {}).get("n", 0) / n_placed
        placed.update(placed=n_placed, behind_share_pct=round(100 * share, 2),
                      behind_share_se_pct=round(se_pct(share, n_placed), 2))
    out["incoming_arc"] = placed


def _school_totals(sp):
    # Multi-school damage is divided equally among the schools in the mask.
    by_school = cast(MutableMapping[str, float], collections.Counter())
    for (_, _, sch), c in sp.items():
        bits: list[int | None] = [b for b in range(7) if (sch or 0) >> b & 1] or [None]
        for b in bits:
            school = SCHOOL_NAMES.get(b, "other") if b is not None else "other"
            by_school[school] += (c["dmg"] + c["absorbed"]) / len(bits)
    return {k: round(v, 1) for k, v in sorted(by_school.items())}


def _incoming_specials(pulls, out, n_sw, bases):
    """summarize: enemy specials and spells by school, and their share of the damage that landed."""
    sp: collections.defaultdict[tuple, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    for p in pulls:
        for k, s in p["incoming_spells"].items():
            c = sp[(k, s["name"], s["school"])]
            for f in ("hits", "dmg", "base", "blocked", "absorbed", "resisted", "partial_blocks", "periodic"):
                c[f] += s[f]
    phys_hits = sum(c["hits"] for (k, n, sch), c in sp.items() if sch == PHYSICAL and not c["periodic"])
    phys_pb = sum(c["partial_blocks"] for (k, n, sch), c in sp.items() if sch == PHYSICAL)
    nonswing_landed = sum(c["dmg"] + c["absorbed"] for c in sp.values())
    nonswing_base = sum(c["base"] for c in sp.values())
    magic_landed = sum(c["dmg"] + c["absorbed"] for (k, n, sch), c in sp.items() if sch != PHYSICAL)
    out["nonswing_landed_by_school"] = _school_totals(sp)
    swing_landed = sum(r[0] + r[3] for p in pulls for r in p["incoming_landed"])
    out["specials_physical_hits"] = phys_hits
    out["specials_physical_partially_blocked"] = phys_pb
    if n_sw:
        out["nonswing_landed_per_swing"] = round(nonswing_landed / n_sw, 1)
        out["nonswing_base_per_swing"] = round(nonswing_base / n_sw, 1)
    if swing_landed + nonswing_landed:
        out["swing_share_of_landed_damage"] = round(swing_landed / (swing_landed + nonswing_landed), 3)
        out["magic_share_of_landed_damage"] = round(magic_landed / (swing_landed + nonswing_landed), 3)
    if bases and n_sw:
        mb = statistics.median(bases)
        out["PHYS_SHARE_from_base"] = round(mb / (mb + nonswing_base / n_sw), 3)
    out["top_incoming_specials"] = [
        dict(id=k, name=n, school=sch, hits=c["hits"], dmg=c["dmg"])
        for (k, n, sch), c in sorted(sp.items(), key=lambda kv: -kv[1]["dmg"])[:8]]


def _white_swings(pulls, out):
    """summarize: your white swing table, glancing damage and extra attacks."""
    wo: collections.Counter[str] = collections.Counter()
    hits, glances = [], []
    for p in pulls:
        wo.update(p["outgoing_white"]["outcomes"])
        hits += p["outgoing_white"]["hit_amounts"]
        glances += p["outgoing_white"]["glance_amounts"]
    nw = sum(wo.values())
    out["white_swings"] = nw
    out["white_table_pct"] = {k: round(pct(v, nw), 2) for k, v in sorted(wo.items())}
    if hits and glances:
        out["glance_dmg_ratio"] = round(statistics.mean(glances) / statistics.mean(hits), 3)
    ea: collections.Counter[str] = collections.Counter()
    for p in pulls:
        ea.update(p["extra_attacks"])
    out["extra_attacks"] = dict(ea)


def _abilities(pulls, out):
    """summarize: per ability hits, crits, misses and the spell power fit."""
    ab: dict[str, dict] = {}
    for p in pulls:
        for name, a in p["abilities"].items():
            t = ab.setdefault(name, dict(hits=0, crits=0, dmg=0, crit_dmg=0, misses=collections.Counter(),
                                         by_sp=collections.defaultdict(lambda: [0, 0.0, 0.0])))
            t["hits"] += a["hits"]
            t["crits"] += a["crits"]
            t["dmg"] += a["dmg"]
            t["crit_dmg"] += a["crit_dmg"]
            t["misses"].update(a["misses"])
            for k, v in a["by_sp"].items():
                b = t["by_sp"][k]
                b[0] += v[0]; b[1] += v[1]; b[2] += v[2]
    abl = {}
    for name, t in sorted(ab.items(), key=lambda kv: -(kv[1]["dmg"] + kv[1]["crit_dmg"])):
        n_att = t["hits"] + t["crits"] + sum(t["misses"].values())
        row = dict(hits=t["hits"], crits=t["crits"], misses=dict(t["misses"]),
                   crit_pct=round(pct(t["crits"], t["hits"] + t["crits"]), 1),
                   miss_pct=round(pct(sum(t["misses"].values()), n_att), 1),
                   mean_hit=round(t["dmg"] / t["hits"], 1) if t["hits"] else None,
                   crit_mult=round((t["crit_dmg"] / t["crits"]) / (t["dmg"] / t["hits"]), 2)
                   if t["crits"] and t["hits"] else None)
        pts = []
        for k, v in t["by_sp"].items():
            spv, jc = k.split("|")
            if spv != "None" and jc == "-":
                pts.append((float(spv), v[0], v[1], v[2]))
        fit = linfit(pts)
        if fit:
            row["fit_base"], row["fit_coef"], row["fit_coef_se"] = round(fit[0], 1), round(fit[1], 3), round(fit[2], 3)
        row["sp_values"] = sorted({float(k.split("|")[0]) for k in t["by_sp"] if k.split("|")[0] != "None"})
        abl[name] = row
    out["abilities"] = abl


def _casts_and_mana(pulls, consts, out, T):
    """summarize: casts, costs and cooldown use, mana gains and regeneration."""
    cs: dict[str, dict] = {}
    for p in pulls:
        for name, c in p["casts"].items():
            t = cs.setdefault(name, dict(n=0, cost=0))
            t["n"] += c["n"]
            t["cost"] += c["cost"]
    cds = consts["names"].get("cooldowns_s", {})
    out["casts"] = {name: dict(n=c["n"], per_10s=round(10 * c["n"] / T, 2) if T else None,
                               mean_cost=round(c["cost"] / c["n"], 1) if c["n"] else None,
                               share_of_cooldowns=round(c["n"] / (T / cds[name]), 2) if name in cds and T else None)
                    for name, c in sorted(cs.items(), key=lambda kv: -kv[1]["n"])}

    # mana
    g: collections.defaultdict[str, list[float]] = collections.defaultdict(lambda: [0, 0.0])
    for p in pulls:
        for name, x in p["mana_gains"].items():
            g[name][0] += x["n"]
            g[name][1] += x["amount"]
    out["mana_gains"] = {k: dict(n=v[0], total=round(v[1]), per_proc=round(v[1] / v[0], 1)) for k, v in g.items()}
    out5 = sum(p["out5_s"] for p in pulls)
    out["OUT5_FRAC"] = round(out5 / T, 3) if T else None
    rg: collections.Counter[str] = collections.Counter()
    for p in pulls:
        rg.update(p["regen"])
    out["regen_in5_per_s"] = round(rg["in5_gain"] / rg["in5_s"], 2) if rg["in5_s"] else None
    out["regen_out5_per_s"] = round(rg["out5_gain"] / rg["out5_s"], 2) if rg["out5_s"] else None
    out["regen_intervals"] = dict(in5=rg["n_in5"], out5=rg["n_out5"])


def summarize(pulls, consts):
    """The model's LOG inputs over pulls: durations, starting mana, attackers, incoming melee table, block rates
    by Holy Shield and Redoubt state, damage by school, white swings, abilities, casts and mana regeneration."""
    out = collections.OrderedDict()
    T = sum(p["duration_s"] for p in pulls)
    out["pulls"] = len(pulls)
    out["combat_s"] = round(T, 1)
    durs = [p["duration_s"] for p in pulls]
    if durs:
        out["pull_s_median"] = round(statistics.median(durs), 1)
        out["pull_s_mean"] = round(statistics.mean(durs), 1)
    sm = [p["mana"]["start"] / p["mana"]["max"] for p in pulls if p["mana"]["start"] is not None and p["mana"]["max"]]
    fc = [p["mana"]["first_cast"] / p["mana"]["max"] for p in pulls
          if p["mana"]["first_cast"] is not None and p["mana"]["max"]]
    if sm:
        out["start_mana_median_pct"] = round(100 * statistics.median(sm), 1)
        out["start_mana_mean_pct"] = round(100 * statistics.mean(sm), 1)
    if fc:
        out["first_cast_mana_median_pct"] = round(100 * statistics.median(fc), 1)
        out["first_cast_mana_mean_pct"] = round(100 * statistics.mean(fc), 1)
    out["pulls_below_low"] = sum(1 for p in pulls if p["mana"]["min"] is not None and p["mana"]["max"]
                                 and p["mana"]["min"] < consts["pulls"]["low_mana_frac"] * p["mana"]["max"])

    _attackers(pulls, out)
    n_sw, bases = _incoming_melee(pulls, out, T)
    _incoming_arc(pulls, out)
    _incoming_specials(pulls, out, n_sw, bases)
    _white_swings(pulls, out)
    _abilities(pulls, out)
    _casts_and_mana(pulls, consts, out, T)
    return out
