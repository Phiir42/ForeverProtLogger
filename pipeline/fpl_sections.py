"""The export's sections: coefficients, assumptions, talents and the checks against the pulls."""
import bisect
import collections
import math
import re
import statistics
from dataclasses import dataclass
from typing import Any

from pipeline.fpl_buffs import stat_mult
from pipeline.fpl_common import V, rnd
from pipeline.fpl_fits import tooltip_level_shift
from pipeline.fpl_items import mana_cost, spell_text, weapon_lost
from pipeline.fpl_logvalues import combined_se, pull_buff_ids
from pipeline.fpl_sv import as_list, saved_num, snapshot_at
from model.ability_formulas import weapon_share


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------
def _tooltip_note(t):
    by_lvl: collections.defaultdict[int, dict[float, str]] = collections.defaultdict(dict)
    for p in t["points"]:
        by_lvl[p["level"]][p["sp"]] = "/".join(f"{v:g}" for v in p["values"])
    pts = "; ".join(f"level {lvl}: " + ", ".join(f"{v} at {sp:g}" for sp, v in sorted(d.items()))
                    for lvl, d in sorted(by_lvl.items(), key=lambda kv: kv[0] or 0))
    tip_note = f"the tooltips' slope {t['coef']:.4f} +/- {t['coef_se']:.4f} within {t['scope']} ({pts})"
    return by_lvl, tip_note


def _flat_by_level(t, by_lvl):
    return all(len({v for p in t["points"] if p["level"] == lvl for v in p["values"]}) == 1 for lvl in by_lvl)


def choose_coefs(tips, probe, consts, model, bootstrap_errors=None):
    """Spell power coefficient per ability, from the logs' fit of damage dealt on spell power (when its spread and
    t-value pass constants.yaml's fit_min_sp_range and fit_min_t) and the tooltips' slope within a level and talent
    set. When both exist and agree within export.coef_agree_se combined standard errors they are combined by inverse
    variance; when they disagree the log fit is used: it measures the damage the model needs, and a tooltip that
    stays the same across spell powers shows the damage without spell power. With one of them, that one; with
    neither, the model's. Use the larger of the fit's and the pull bootstrap's standard errors."""
    ex, out = consts["export"], {}
    for name, keys in (consts.get("abilities") or {}).items():
        t = tips.get(name) or {}
        c, s, rng = probe.get(f"{name}|fit_coef"), probe.get(f"{name}|fit_se"), probe.get(f"{name}|sp_range", 0)
        if s is not None:
            s = max(s, (bootstrap_errors or {}).get(f"{name}|fit_coef") or 0)
        log_ok = c is not None and bool(s) and rng >= ex["fit_min_sp_range"] and c > ex["fit_min_t"] * s
        why_log = ("" if log_ok else f"the logs' spell power spread is {rng:.0f}" if rng < ex["fit_min_sp_range"]
                   else f"the log fit {c:.3f} +/- {s:.3f} isn't resolved" if c is not None and s else "no log fit")
        n_log = probe.get(f"{name}|hits")
        if t.get("coef") is None:
            if log_ok:
                out[name] = dict(value=c, source="log", se=s, n=n_log,
                                 note=f"fitted to damage dealt over spell power {rng:.0f} apart")
            else:
                out[name] = dict(value=model.ASSUMPTIONS[keys["coef"]], source="model", se=None, n=None,
                                 note=f"kept from the model: {why_log}, and no level of the tooltips "
                                 f"shows two spell powers")
            continue
        by_lvl, tip_note = _tooltip_note(t)
        if not log_ok:
            out[name] = dict(value=t["coef"], source="tooltip", se=t["coef_se"], n=t["n_sp"],
                             note=f"{tip_note}; no log fit to compare: {why_log}")
            continue
        z = abs(c - t["coef"]) / math.sqrt(s ** 2 + t["coef_se"] ** 2)
        if z <= ex["coef_agree_se"]:
            w_log, w_tip = 1 / s ** 2, 1 / t["coef_se"] ** 2
            out[name] = dict(value=(w_log * c + w_tip * t["coef"]) / (w_log + w_tip), source="log+tooltip",
                             se=math.sqrt(1 / (w_log + w_tip)), n=n_log,
                             note=f"the log fit {c:.4f} +/- {s:.4f} (spell power {rng:.0f} apart) and {tip_note}, "
                                  f"{z:.1f} standard errors apart, combined by inverse variance")
        else:
            flat = _flat_by_level(t, by_lvl)
            out[name] = dict(value=c, source="log", se=s, n=n_log,
                             note=f"fitted to damage dealt over spell power {rng:.0f} apart; {tip_note} is {z:.1f} "
                                  f"standard errors away, so the log fit is used"
                                  + ("; the tooltip doesn't move with spell power: it shows the damage without it"
                                     if flat else ""))
    return out


def talent_values(tal, book, lv, se, n_pulls):
    """TALENTS values from talent ranks and texts, spellbook cooldowns and the pulls' block and crit counts."""
    t = {}
    S, T = "snapshot", "tooltip"
    P = f"pulls:n={n_pulls}"

    def rank(name):
        return tal.get(name, (0, ""))[0]

    def text(name):
        return tal.get(name, (0, ""))[1]

    def block_bonus(name, key):
        """The talent's "chance to block by N%", which holds against enemies in front of you (the model takes the
        swings from behind out with FIGHT BEHIND). The note carries what the pulls' front swings show. Without a
        readable tooltip the pulls' own value is exported."""
        seen = lv.get(key)
        err = combined_se(lv, se, key) if seen is not None else None
        m = re.search(r"chance to block by (\d+)%", text(name))
        if m and int(m.group(1)):
            pulls = (f"; the pulls' swings from the front give {seen:.3f} +/- {err:.3f} (n {lv.get(key + '|n')})"
                     if seen is not None else "")
            return V(int(m.group(1)) / 100, T, note=f"{name} {rank(name)}, against enemies in front of you{pulls}")
        if seen is not None:
            return V(rnd(seen), P, n=lv.get(key + "|n"), se=rnd(err),
                     note=f"block rate of swings from the front with {name} up, minus the rate with nothing up")
        return None

    t["HOLY_SHIELD"] = V(bool(rank("Holy Shield")), S, note=f"talent rank {rank('Holy Shield')}")
    hs_block = block_bonus("Holy Shield", "HS_BLOCK") if rank("Holy Shield") else None
    if hs_block:
        t["HS_BLOCK"] = hs_block
    hsp = book.get("Holy Shield")
    if hsp and hsp.get("base_cd"):
        t["HS_INTERVAL"] = V(as_list(hsp["base_cd"])[0] / 1000, T,
                             note="cooldown: cast on cooldown (the model's rotation)")
    redoubt = block_bonus("Redoubt", "REDOUBT") if rank("Redoubt") else V(0.0, S, note="not talented")
    if redoubt:
        t["REDOUBT"] = redoubt
    m = re.search(r"(\d+)% chance after Blocking and a (\d+)% chance after receiving a non-periodic critical",
                  text("Reckoning"))
    if m:
        t["RECK_BLOCK"] = V(int(m.group(1)) / 100, T, note=f"Reckoning {rank('Reckoning')}")
        t["RECK_CRIT"] = V(int(m.group(2)) / 100, T, note=f"Reckoning {rank('Reckoning')}")
    elif not rank("Reckoning"):
        t["RECK_BLOCK"], t["RECK_CRIT"] = V(0.0, S, note="not talented"), V(0.0, S, note="not talented")
    m = re.search(r"armor value from items by (\d+)%", text("Toughness"))
    t["TOUGHNESS"] = V(1 + int(m.group(1)) / 100, T) if m else V(1.0, S, note="not talented")
    m = re.search(r"absorbed by your shield by (\d+)%", text("Shield Specialization"))
    t["SHIELD_SPEC"] = V(1 + int(m.group(1)) / 100, T) if m else V(1.0, S, note="not talented")
    m = re.search(r"threat generated by your Holy Strike(?: ability)? by (\d+)%", text("Iron Creed"))
    if m:
        t["HSTRIKE_THREAT"] = V(1 + int(m.group(1)) / 100, T, note=f"Iron Creed {rank('Iron Creed')}")
    elif not rank("Iron Creed"):
        t["HSTRIKE_THREAT"] = V(1.0, S, note="not talented")
    m = re.search(r"damage taken is reduced by (\d+)%", text("Improved Righteous Fury"))
    t["IMP_RF"] = V(int(m.group(1)) / 100, T) if m else V(0.0, S, note="not talented")
    if lv.get("crits_taken"):
        t["TWO_ROLL"] = V(bool(lv.get("crits_blocked")), P, n=lv["crits_taken"],
                          note=f"{lv.get('crits_blocked', 0)} of the {lv['crits_taken']} crits you took were blocked")
    return t


def kings_value(auras, whose):
    """ASSUMPTIONS.KINGS: the product of every stat multiplier in auras (Blessing of Kings, the camp's Fish Bowl)."""
    parts = []
    for b in auras:
        m = b["effects"].get("stat_mult", 1.0)
        if m != 1.0:
            src = ", ".join(p["name"] for p in b.get("parts") or [] if "stat_mult" in p["effects"]) or b["name"]
            parts.append(f"{src} x{m:g}")
    m = stat_mult(auras)
    return V(rnd(m, 4), "snapshot", note=(f"{whose} stat multipliers: " + ", ".join(parts)) if parts
             else f"no stat multiplier in {whose} buffs")


REMOVABLE_KINDS = {"group", "camp", "world", "consumable", "class_buff", "proc"}


class _BuffNames:
    """Names and kinds of buffs by spell ID: buff_info first, then constants.yaml's buffs table."""

    def __init__(self, consts, buff_info):
        self.table, self.buff_info, self.by_name = consts.get("buffs") or {}, buff_info, {}
        for kind, names in (consts.get("buffs_by_name") or {}).items():
            for nm in names:
                self.by_name[nm] = kind

    def name_of(self, sid):
        info = self.buff_info.get(sid) or self.buff_info.get(str(sid)) or {}
        return info.get("name") or (self.table.get(sid) or {}).get("name") or f"spell {sid}"

    def matters(self, sid, name=None):
        # a snapshot aura brings its own name; a pull's spell ID only has buff_info's
        kind = (self.table.get(sid) or {}).get("kind") or self.by_name.get(name or self.name_of(sid))
        return kind is None or kind in REMOVABLE_KINDS


def _buff_differences(snap, auras, cnt, n, names):
    """(snapshot-only buffs, pull-only buffs, the snapshot's weapon enchants, text parts)."""
    def snapshot_only(b):
        sid = b.get("spell_id")
        return sid is not None and (b["kind"] in REMOVABLE_KINDS or names.matters(sid, b.get("name"))) \
            and cnt.get(sid, 0) < n / 2
    snap_ids = {b["spell_id"] for b in auras if b.get("spell_id") is not None}
    only_snap = [dict(name=b["name"], pulls=cnt.get(b["spell_id"], 0)) for b in auras if snapshot_only(b)]
    weapon = [b["name"] for b in auras if b.get("spell_id") is None]
    only_pulls = [dict(name=names.name_of(sid), pulls=k) for sid, k in cnt.most_common()
                  if sid not in snap_ids and names.matters(sid) and k >= 1]
    parts = []
    if only_snap:
        parts.append(f"the snapshot (#{snap.get('id')}) has " + ", ".join(f"{x['name']} (in {x['pulls']} of {n} pulls)"
                                                                         for x in only_snap))
    if only_pulls:
        parts.append("the pulls had " + ", ".join(f"{x['name']} ({x['pulls']} of {n})" for x in only_pulls)
                     + ", which the snapshot doesn't")
    return only_snap, only_pulls, weapon, parts


def _weapon_enchant_counts(used, weapon):
    """(count of each main-hand enchant state at log pull start, text parts)."""
    weapon_counts: collections.Counter[str] = collections.Counter()
    for lp in {id(lp): lp for _, lp in used}.values():
        observed = (lp.get("_weapon_enchant") or {}).get("start") or {}
        weapon_counts[observed.get("name") or observed.get("state") or "unknown"] += 1
    labels = {"none": "no tracked temporary enchant", "unknown": "unverified"}
    parts = []
    if weapon:
        parts.append(f"the snapshot's weapon has {', '.join(weapon)}")
    if weapon_counts and (weapon or set(weapon_counts) != {"unknown"}):
        parts.append("main-hand enchant at log pull start: " + ", ".join(
            f"{labels.get(state, state)} in {count}" for state, count in sorted(weapon_counts.items())))
    return weapon_counts, parts


def _snapshots_in_effect_parts(snap, in_effect, by_id, n_used):
    """Text parts naming the snapshots in effect at the pulls when one differs from snap."""
    if not any(sid != snap.get("id") for sid in in_effect):
        return []
    parts = ["the pulls were taken with snapshot " + ", ".join(f"#{sid} ({k} pulls)" for sid, k in
                                                              sorted(in_effect.items())) + " in effect"]
    most, count = in_effect.most_common(1)[0]
    if most != snap.get("id") and count > n_used / 2 and not by_id.get(most, {}).get("slim"):
        parts.append(f"--snapshot {most} exports the sheet used in most pulls")
    return parts


def _slimmed_parts(in_effect, by_id, consts):
    """Text parts for slimmed snapshots in effect: those the text archive restored, then those that lost data."""
    def lost(sid):
        x = by_id.get(sid, {})
        return x.get("slim") and (weapon_lost(x, consts) or not x.get("spellbook"))
    parts = []
    restored = [(sid, k) for sid, k in sorted(in_effect.items()) if by_id.get(sid, {}).get("slim") and not lost(sid)]
    if restored:
        one = len(restored) == 1
        parts.append(("snapshot " if one else "snapshots ") + ", ".join(f"#{sid}" for sid, _ in restored)
                     + f", in effect for {sum(k for _, k in restored)} pulls, "
                     + ("was" if one else "were") + " slimmed by the addon: the weapon and spell ranks come from the "
                     "addon's text archive")
    slimmed = [(sid, k) for sid, k in sorted(in_effect.items()) if lost(sid)]
    if slimmed:
        one = len(slimmed) == 1
        parts.append(("snapshot " if one else "snapshots ") + ", ".join(f"#{sid}" for sid, _ in slimmed)
                     + f", in effect for {sum(k for _, k in slimmed)} pulls, "
                     + ("was slimmed by the addon: its item tooltips (the weapon's damage and speed) and its "
                        "spellbook are" if one else "were slimmed by the addon: their item tooltips (the weapons' "
                        "damage and speed) and their spellbooks are")
                     + " gone, so the values that need them leave those pulls out")
    return parts


def char_vs_pulls(snap, auras, pairs, consts, buff_info, snaps):
    """How the snapshot's buffs compare with the buffs at the start of the selected pulls: {text, ...}."""
    used = [(a, lp) for a, lp in pairs if lp is not None]
    known = [buffs for a, _ in used if (buffs := pull_buff_ids(a)) is not None]
    n = len(known)
    cnt = collections.Counter(sid for buffs in known for sid in buffs)
    in_effect = collections.Counter(s["id"] for a, _ in used if (s := snapshot_at(snaps, a["start"])) is not None)
    by_id = {s.get("id"): s for s in snaps}
    unknown_buffs = len(used) - n
    no_snapshot = len(used) - sum(in_effect.values())
    only_snap, only_pulls, weapon, parts = _buff_differences(snap, auras, cnt, n, _BuffNames(consts, buff_info))
    if unknown_buffs:
        parts.append(f"{unknown_buffs} pull(s) had no available starting buff list")
    weapon_counts, weapon_parts = _weapon_enchant_counts(used, weapon)
    parts += weapon_parts
    parts += _snapshots_in_effect_parts(snap, in_effect, by_id, len(used))
    parts += _slimmed_parts(in_effect, by_id, consts)
    if no_snapshot:
        parts.append(f"{no_snapshot} pull(s) started before any complete snapshot")
    text = ("; ".join(parts) + ".") if parts else "the snapshot's buffs match the pulls'."
    return dict(text=text[0].upper() + text[1:], snapshot_only=only_snap, pulls_only=only_pulls,
                weapon_enchants=weapon, weapon_enchants_at_log_start=dict(weapon_counts),
                snapshots_in_effect=dict(sorted(in_effect.items())), pulls=len(used),
                pulls_with_buff_data=n, pulls_without_snapshot=no_snapshot)


def slimmed_snapshots(snaps):
    """The complete snapshots the addon slimmed, and what their loss changes, or None."""
    ids = [s.get("id") for s in snaps if s.get("slim") and s.get("complete")]
    if not ids:
        return None
    one = len(ids) == 1
    restored = {s["id"]: s["restored"] for s in snaps if s.get("id") in ids and s.get("restored")}
    if restored:
        back = [f"#{sid}: {r['items']} of {r['items_of']} item tooltips, {r['spells']} spells, "
                f"{r['spell_tooltips']} with their tooltip" for sid, r in sorted(restored.items())]
        return dict(ids=ids, restored=restored, note=f"the addon has slimmed snapshot{'' if one else 's'} "
                    + ", ".join(f"#{i}" for i in ids) + "; the export restored from the addon's text archive "
                    + "; ".join(back) + ". Spell costs, cooldowns and aura and talent texts stay gone, and a spell "
                    "tooltip that isn't restored leaves that snapshot out of the tooltip coefficients")
    return dict(ids=ids, note=f"the addon has slimmed snapshot{'' if one else 's'} " + ", ".join(f"#{i}" for i in ids)
                + f": {'its' if one else 'their'} spell tooltips are gone, so the tooltip coefficients, the damage "
                  "bases and their level shifts use only the other snapshots")


def reason_counts(why):
    """' (reason: count; ...)' for a note, or ''."""
    return " (" + "; ".join(f"{k}: {v}" for k, v in sorted(why.items())) + ")" if why else ""


def _ability_base(name, ch, n, tip, rank_note, lv, se, consts, P):
    """An ability's damage per hit at 0 spell power: the logged hits less the coefficient x spell power when there
    are export.fit_min_hits of them, else the tooltip's value, else None (kept from the model)."""
    if n >= consts["export"]["fit_min_hits"] and lv.get(f"{name}|base") is not None:
        msp = lv[f"{name}|mean_sp"]
        base = lv[f"{name}|base"]
        bse = se.get(f"{name}|base")
        if bse is not None and ch.get("se"):
            bse = math.sqrt(bse ** 2 + (msp * ch["se"]) ** 2)
        note = (f"mean damage dealt per non-crit hit {lv[f'{name}|mean']:.1f} at spell power {msp:.0f}, "
                f"less the coefficient x spell power")
        if lv.get(f"{name}|w_mean") is not None:
            note = (f"mean damage dealt per non-crit hit less HSTRIKE_WPN x weapon damage at a "
                    f"{consts['conversions']['HSTRIKE_NORM_SPEED']:g} s swing (mean {lv[f'{name}|w_mean']:.1f}) "
                    f"is {lv[f'{name}|mean']:.1f} at spell power {msp:.0f}; less the coefficient x spell power")
        if lv.get(f"{name}|other_frac") is not None:
            note += (f"; ticks on the first four targets only ({100 * lv[f'{name}|other_frac']:.0f}% of ticks were "
                     f"the base part alone, mean {lv.get(f'{name}|other_mean') or 0:.1f})")
        shift = tooltip_level_shift(tip, lv.get("pull_level"))
        if shift:
            base += shift
            note += (f"; {shift:+.2f} for level {tip['level_now']}: the tooltip's damage at 0 spell power moves that "
                     f"much from level {lv['pull_level']}, where the pulls were")
        return V(rnd(base, 2), P, n=n, se=rnd(bse, 2) if bse is not None else None, note=note + rank_note)
    if tip.get("base0") is not None:
        return V(rnd(tip["base0"], 2), "tooltip", n=tip.get("n_sp"),
                 note=f"only {n} hits in the logs{rank_note}: the tooltip's damage at 0 spell power")
    return None


def _spellbook_values(a, tal, book, lv, consts):
    """assumption_values' cooldowns, seal duration, mana costs and Shield Specialization from the spellbook and
    talent texts."""
    T, S = "tooltip", "snapshot"
    imp_j = re.search(r"cooldown of your Judgement ability by (\d+) sec", tal.get("Improved Judgement", (0, ""))[1])
    for key, name in consts["spellbook"]["cooldowns"].items():
        sp = book.get(name)
        if sp and sp.get("base_cd"):
            cd = as_list(sp["base_cd"])[0] / 1000
            note = None
            if name == "Judgement" and imp_j:
                note = f"spellbook {cd:g} s minus Improved Judgement {imp_j.group(1)} s"
                cd -= int(imp_j.group(1))
            a[key] = V(cd, T, note=note)
    seal = book.get("Seal of Fury")
    m = re.search(r"for (\d+) sec", spell_text(seal)) if seal else None
    if m:
        a["SEAL_DUR"] = V(float(m.group(1)), T)
    for key, name in consts["spellbook"]["costs"].items():
        sp = book.get(name)
        if sp:
            logc = lv.get(f"cast|{name}|log_cost")
            a[key] = V(mana_cost(sp), S, note=(f"{sp.get('rank') or ''} spellbook cost; the combat log shows {logc}, "
                                                f"its cost before talent discounts").strip()
                                                if logc else sp.get("rank"))
    ss = tal.get("Shield Specialization")
    if ss:
        m = re.search(r"restore (\d+)% of your maximum Mana", ss[1])
        if m:
            chk = lv.get("ss_refund_log")
            a["SS_REFUND"] = V(int(m.group(1)) / 100, T,
                               note=f"the logs show {chk:.4f} of max mana per proc" if chk else None)
        m = re.search(r"once every (\d+(?:\.\d+)?) sec", ss[1])
        if m:
            a["SS_ICD"] = V(float(m.group(1)), T)


def _text_values(a, book, lv, tips, consts, logv):
    """assumption_values' Holy Strike, Consecration, Holy Shield and Righteous Fury values from spell texts and
    constants.yaml, and the fixed-rate cadences from the pulls (logv)."""
    T = "tooltip"
    hstrike = book.get("Holy Strike")
    share = weapon_share(spell_text(hstrike)) if hstrike else None
    if share is not None:
        a["HSTRIKE_WPN"] = V(share, T, note=f"{100 * share:g}% weapon damage")
    a["HSTRIKE_NORM_SPEED"] = V(consts["conversions"]["HSTRIKE_NORM_SPEED"], "constants.yaml",
                                note="swing time at which Holy Strike's weapon damage counts attack power; "
                                     "HSTRIKE_BASE is what the logged hits leave after that weapon damage")
    a["C_HSTRIKE_TARGET"] = V(consts["conversions"]["C_HSTRIKE_TARGET"], "constants.yaml",
                              note="share of Judgement of the Crusader's value that a Holy Strike gains")
    logv("JUDGE_CD", nd=2, note="combat seconds per Judgement of Fury (hits, crits and misses; Swift Judgement's "
                                "included) in the pulls (the model's fixed-rate mode)")
    logv("HSTRIKE_CD", nd=2, note="combat seconds per Holy Strike cast in the pulls (the model's fixed-rate mode)")
    logv("CONS_UPTIME", nd=3, note=f"Consecration casts x {consts['conversions']['TICKS_PER_CONSECRATION']} ticks of "
                                   f"1 s / combat time (the model's fixed-rate mode)")
    cons = consts["names"]["consecration"]
    extra_ticks = lv.get(f"{cons}|other_n", 0)
    if extra_ticks >= consts["export"]["fit_min_hits"]:
        logv("CONS_EXTRA_TARGET_TICK", nd=3, n=extra_ticks, src_key=f"{cons}|other_mean",
             note="mean non-critical damage in the lower Consecration tick group, beyond the first four targets")
    elif (tips.get(cons) or {}).get("other_tick") is not None:
        a["CONS_EXTRA_TARGET_TICK"] = V(tips[cons]["other_tick"], T,
                                        note=f"base tick beyond the first four targets, {extra_ticks} measured ticks")
    hsp = book.get("Holy Shield")
    m = re.search(r"causes (\d+)% additional threat", spell_text(hsp)) if hsp else None
    if m:
        a["HS_THREAT"] = V(1 + int(m.group(1)) / 100, T)
    rf = book.get(consts["names"]["righteous_fury"])
    m = RF_TEXT.search(spell_text(rf)) if rf else None
    if m:
        a["RF_ALL"] = V(int(m.group(1)) / 100, T, note="Righteous Fury: all threat")
        a["RF_HOLY"] = V(int(m.group(2)) / 100, T, note="Righteous Fury: Holy threat, on top of RF_ALL")


@dataclass
class AssumptionInputs:
    """What assumption_values reads: the snapshot's talents, spellbook, items, auras and measured conversions, the
    log measurements (lv, their standard errors se, n_pulls, the ability coefficients and tooltip series), the
    constants and the loaded weights model."""
    talents: dict
    spellbook: dict
    lv: dict
    se: dict
    n_pulls: int
    conversions: dict
    items: dict
    auras: list
    consts: dict
    model: Any
    coefs: dict
    tips: dict


class _Assumptions:
    """assumption_values' result being filled: log values with their sample, tooltip values, or the model's value
    with a reason."""

    def __init__(self, inp: AssumptionInputs):
        self.inp = inp
        self.a: dict = {}
        self.P = f"pulls:n={inp.n_pulls}"

    def logv(self, key, nd=4, n=None, note=None, rate_scale=None, src_key=None):
        lv = self.inp.lv
        x = lv.get(src_key or key)
        if x is None:
            return False
        s = combined_se(lv, self.inp.se, src_key or key, rate_scale)
        self.a[key] = V(rnd(float(x), nd), self.P, n=n if n is not None else lv.get((src_key or key) + "|n"),
                        se=rnd(s, nd) if s is not None else None, note=note)
        return True

    def keep(self, key, why):
        self.a[key] = V(self.inp.model.ASSUMPTIONS[key], "model", note=f"kept from the model: {why}")

    def block_values(self):
        bv, a = self.inp.items["bv_check"], self.a
        a["SHIELD_BV"] = V(bv["shield_block"], "tooltip", note="the shield's 'N Block' line")
        a["BV_FLAT"] = V(bv["item_block_value"], "items", note="block value on your other gear")
        a["BV_OFFSET"] = V(self.inp.consts["conversions"]["BV_OFFSET"], "constants.yaml",
                           note=f"GetShieldBlock {bv['GetShieldBlock']} vs the formula's {bv['predicted']}")

    def _rank_note(self, name, keys):
        """Why some of an ability's hits were left out: unverified rank, unknown weapon damage."""
        lv = self.inp.lv
        other = lv.get(f"{name}|other_rank_hits") or 0
        spell = (keys.get("tooltip") or {}).get("spell")
        rank_now = (self.inp.spellbook.get(spell) or {}).get("rank") if spell else None
        note = (f"; {other} hits without a verified match to your {rank_now} left out"
                + reason_counts(lv.get(f"{name}|unverified_rank_why"))) if other else ""
        no_weapon = lv.get(f"{name}|no_weapon_hits") or 0
        if no_weapon:
            note += (f"; {no_weapon} hits left out because their weapon damage is unknown"
                     + reason_counts(lv.get(f"{name}|no_weapon_why")))
        return note

    def ability(self, name, keys):
        """One ability's damage per hit = BASE + C x spell power, its miss and crit rates and crit multiplier."""
        inp, P = self.inp, self.P
        ch = inp.coefs[name]
        src = {"log": P, "log+tooltip": f"{P}+tooltip"}.get(ch["source"], ch["source"])
        self.a[keys["coef"]] = V(rnd(ch["value"], 4), src, n=ch.get("n"),
                                 se=rnd(ch["se"], 4) if ch.get("se") is not None else None, note=ch.get("note"))
        n = inp.lv.get(f"{name}|hits") or 0
        rank_note = self._rank_note(name, keys)
        base = _ability_base(name, ch, n, inp.tips.get(name) or {}, rank_note, inp.lv, inp.se, inp.consts, P)
        if base is not None:
            self.a[keys["base"]] = base
        else:
            self.keep(keys["base"], f"only {n} hits in the logs{rank_note}")
        for f in ("miss", "crit"):
            if f in keys and not self.logv(keys[f], nd=3, rate_scale=100):
                self.keep(keys[f], "no attempts in the logs" if f == "miss" else "no hits in the logs")
        if "crit_mult" in keys and not self.logv(keys["crit_mult"], nd=3,
                                                 note="mean crit / mean non-crit hit; n = crits"):
            self.keep(keys["crit_mult"], "no crits in the logs")

    def swing_values(self):
        """Retribution Aura, shield spikes, constant damage procs and your white swings' outcomes."""
        lv, logv, ex = self.inp.lv, self.logv, self.inp.consts["export"]
        ret = [b for b in self.inp.auras if b["name"] == "Retribution Aura" and b.get("mine")]
        self.a["RET"] = V(bool(ret), "snapshot",
                          note="your Retribution Aura is active" if ret else "no Retribution Aura of yours is active")
        logv("OUT5_FRAC", nd=3, note="share of pull time 5 s or more after spending mana")
        logv("SPIKE_DMG", nd=1, note="mean shield spike hit (crits left out)")
        logv("SPIKE_PER_BLOCK", nd=3, n=lv.get("blocks"), note="shield spike hits per block")
        logv("CONST_DPS", nd=2, note="Touch of the Grave, group damage procs (Windfury, Fire Shield) and weapon oil "
                                     "procs (Shadow Oil's Shadow Bolt) per combat second")
        for key in ("OWN_MISS", "MOB_DODGE", "MOB_PARRY"):
            logv(key, nd=2, rate_scale=100, note="% of your white swings")
        logv("GLANCE", nd=4, rate_scale=1, note="share of your white swings that glanced")
        if not logv("GLANCE_DMG", nd=3, n=lv.get("GLANCE|x")):
            self.keep("GLANCE_DMG", f"{lv.get('GLANCE|x', 0)} glancing blows, fewer than {ex['min_glances']}")
        if not logv("MELEE_ACTIVE", nd=3,
                    note="regular white swings / (combat time / swing interval at the pull's weapon speed and haste)"):
            self.keep("MELEE_ACTIVE", "no weapon speed for the pulls")
        if lv.get("ABSORB_EFF") is not None:
            logv("ABSORB_EFF", nd=3,
                 note=f"{lv['absorbed']} absorbed by Light's Fury / {lv['seal_damage']} Seal of Fury damage")
        else:
            self.keep("ABSORB_EFF", "no Seal of Fury damage or absorbs read")

    def conversion_values(self):
        """Conversion factors the model uses: measured from the snapshots, else constants.yaml."""
        a, MA = self.a, self.inp.model.ASSUMPTIONS
        for key, v in self.inp.consts["conversions"].items():
            if key not in MA or key in a:
                continue
            a[key] = self.inp.conversions.get(key) or V(v, "constants.yaml", note="not measured from the snapshots "
                                                        "(it needs two at this level with different values)")

    def pull_values(self):
        logv = self.logv
        logv("MANA_SPRING", nd=3, note="mana per second from Mana Spring in the pulls")
        logv("T_PULL", nd=1, note="mean pull length, s")
        logv("PULL_INTERVAL", nd=1, note="mean time from a pull's start to the next one's in the same log, gaps "
             f"capped at {(self.inp.consts.get('export') or {}).get('pull_gap_cap_s', 600)} s")
        logv("START_MANA", nd=3, note="mean mana at the start of a pull, as a share of max")


def assumption_values(inp: AssumptionInputs) -> dict:
    """ASSUMPTIONS values from tooltips, the snapshot and the pulls, or kept from the model with a reason."""
    b = _Assumptions(inp)
    b.block_values()
    for name, keys in (inp.consts.get("abilities") or {}).items():
        b.ability(name, keys)
    _text_values(b.a, inp.spellbook, inp.lv, inp.tips, inp.consts, b.logv)
    b.swing_values()
    b.a["KINGS"] = kings_value(inp.auras, "the snapshot's")
    b.conversion_values()
    _spellbook_values(b.a, inp.talents, inp.spellbook, inp.lv, inp.consts)
    b.pull_values()
    return b.a


def ability_checks(lv, tips, coefs, consts):
    """Per ability: what the logs show next to what the tooltip says, at the pulls' level."""
    out, pl = {}, lv.get("pull_level")
    for name, keys in (consts.get("abilities") or {}).items():
        t = tips.get(name) or {}
        n = lv.get(f"{name}|hits")
        r = dict(hits=n, attempts=lv.get(f"{name}|attempts"), coefficient=dict(coefs[name]))
        if n:
            r.update(mean_sp=rnd(lv[f"{name}|mean_sp"], 1), mean_dealt=rnd(lv[f"{name}|mean"], 2),
                     mean_base=rnd(lv[f"{name}|base_mean"], 2), dealt_minus_base=rnd(lv.get(f"{name}|extra"), 3),
                     sp_range=lv.get(f"{name}|sp_range"), other_frac=rnd(lv.get(f"{name}|other_frac"), 3),
                     weapon_mean=rnd(lv.get(f"{name}|w_mean"), 1))
            if lv.get(f"{name}|fit_coef") is not None:
                r["log_fit"] = dict(base=rnd(lv[f"{name}|fit_base"], 2), coef=rnd(lv[f"{name}|fit_coef"], 4),
                                    se=rnd(lv[f"{name}|fit_se"], 4))
        if t:
            r["tooltip"] = {k: (rnd(v, 4) if isinstance(v, float) else v) for k, v in t.items()}
            b0 = (t.get("base0_by_level") or {}).get(pl)
            if t.get("coef") is not None and n and b0 is not None:
                pred = b0 + t["coef"] * lv[f"{name}|mean_sp"]
                r["tooltip_at_log_sp"] = rnd(pred, 2)
                r["log_base_over_tooltip"] = rnd(lv[f"{name}|base_mean"] / pred, 3) if pred else None
        out[name] = r
    return out


RF_TEXT = re.compile(r"all threat generated by (\d+)%.*?Holy attacks by an additional (\d+)%")


def pull_buff_names(pull, buff_info, consts):
    """Names of the recorded start buffs, or None if the start state is unavailable."""
    buffs = pull_buff_ids(pull)
    if buffs is None:
        return None
    known_rf = consts["names"].get("righteous_fury_spell_id")
    return {consts["names"]["righteous_fury"] if known_rf is not None and str(sid) == str(known_rf)
            else (buff_info.get(sid) or buff_info.get(str(sid)) or {}).get("name") for sid in buffs}


def rf_mitigation(pairs, consts, buff_info, tooltip):
    """Compare armor-adjusted whole swings by the Righteous Fury state at each swing.

    Use the most recent observation at or before each swing, from native aura events or addon buff reads.
    A cached addon read is dated when it was recorded. Conflicting addon reads at the same time are ambiguous,
    and evidence before the last combat log header cannot establish the current state. Swings taken with Iron
    Creed's aura up carry its reduction as well, so they are compared apart (with_iron_creed) and left out of
    the Righteous Fury groups.
    """
    name = consts["names"]["righteous_fury"]
    pulls, down, unknown = 0, [], []
    windows: dict[int, tuple[dict, set[bool | None], collections.defaultdict[float, set[bool]]]] = {}
    for a, lp in pairs:
        if lp is None:
            continue
        pulls += 1
        names = pull_buff_names(a, buff_info, consts)
        up = name in names if names is not None else None
        if up is None:
            unknown.append(a.get("id"))
        elif not up:
            down.append(a.get("id"))
        _, states, readings = windows.setdefault(id(lp), (lp, set(), collections.defaultdict(set)))
        states.add(up)
        stamp = _reading_time(a)
        if up is not None and stamp is not None:
            readings[stamp].add(up)
    groups, mixed, native_swings, unresolved_swings = _rf_swing_groups(windows, consts)
    out = dict(tooltip=tooltip, pulls=pulls, pulls_without_rf=down, pulls_unknown_rf=unknown,
               mixed_log_pulls=mixed, native_state_swings=native_swings, unresolved_state_swings=unresolved_swings)
    for up, qs in groups.items():
        if len(qs) >= 2:
            m, s = statistics.mean(qs), statistics.stdev(qs) / math.sqrt(len(qs))
            key = {True: "with_rf", False: "without_rf", "creed": "with_iron_creed"}[up]
            out[key] = dict(ratio=rnd(m, 4), se=rnd(s, 4), n=len(qs), reduction=rnd(1 - m, 4))
    w, creed = out.get("with_rf"), out.get("with_iron_creed")
    if w and creed:
        # the aura's own reduction: its swings against those with Righteous Fury alone
        creed["own_reduction"] = rnd(1 - creed["ratio"] / w["ratio"], 4)
        creed["own_se"] = rnd(math.hypot(creed["se"], creed["ratio"] / w["ratio"] * w["se"]) / w["ratio"], 4)
    if w:
        out["note"] = _rf_note(out, w, creed, tooltip)
    return out


def _reading_time(a):
    """When a pull's buff list was read: its start, or for a cached addon read the start less the cache's age; None
    when a cached read has no usable age."""
    stamp = saved_num(a.get("start"))
    if a.get("buffs_source") != "cache":
        return stamp
    age = saved_num(a.get("buffs_age_s"))
    return stamp - age if stamp is not None and age is not None and age >= 0 else None


def _rf_state_at(stamp, stamps, readings, observed, segment_start):
    """(Righteous Fury up at stamp or None when unresolved, whether a native aura event decided it): the newest
    native observation or addon reading at or before the swing, ignoring readings before the log segment."""
    idx = bisect.bisect_right(stamps, stamp) - 1
    addon_time = stamps[idx] if idx >= 0 else None
    if addon_time is not None and segment_start is not None and addon_time < segment_start:
        addon_time = None
    if observed is not None and observed[0] <= stamp and (addon_time is None or observed[0] >= addon_time):
        return observed[1], True
    candidates = readings.get(addon_time, set())
    return (next(iter(candidates)) if len(candidates) == 1 else None), False


def _rf_swing_groups(windows, consts):
    """Armor-adjusted swing ratios grouped by Righteous Fury state ("creed" with Iron Creed up as well), the log
    pulls with mixed states, and counts of swings decided by native events and of unresolved swings."""
    cv = consts["conversions"]
    k0, k1, min_base = cv["ARMOR_K_BASE"], cv["ARMOR_K_PER_LEVEL"], consts["export"]["imp_rf_min_base"]
    groups: dict[bool | str, list[float]] = {True: [], False: [], "creed": []}
    mixed = []
    native_swings = unresolved_swings = 0
    for lp, states, readings in windows.values():
        if len(states) > 1:
            mixed.append(dict(log=lp.get("log"), index=lp.get("index")))
        stamps = sorted(readings)
        for amount, base, armor, level, stamp, observed, segment_start, creed in lp.get("_taken") or []:
            if base < min_base:
                continue
            up, native = _rf_state_at(stamp, stamps, readings, observed, segment_start)
            native_swings += native
            if up is None:
                unresolved_swings += 1
                continue
            # Iron Creed reduces damage only while Righteous Fury is active
            groups["creed" if creed and up else up].append(amount / base / (1 - armor / (armor + k0 + k1 * level)))
    return groups, mixed, native_swings, unresolved_swings


def _rf_note(out, w, creed, tooltip):
    return (f"swings you took with Righteous Fury up landed at {w['ratio']} +/- {w['se']} "
            f"of the armor formula "
            f"({100 * w['reduction']:.1f}% less; Improved Righteous Fury's tooltip says "
            f"{'nothing' if tooltip is None else f'{100 * tooltip:g}%'}), n = {w['n']}"
            + (f"; without it {out['without_rf']['ratio']} (n = {out['without_rf']['n']})"
               if out.get("without_rf") else "")
            + (f"; with Iron Creed up as well {creed['ratio']} (n = {creed['n']}): Iron Creed takes off "
               f"{100 * creed['own_reduction']:.1f}% +/- {100 * creed['own_se']:.1f}"
               if creed else ""))


def not_filled(asm):
    """Keys the export doesn't measure, with the reason: fixed modelling choices and values kept from the model."""
    out = {
        "RF": "Whether Righteous Fury's extra Holy threat (RF_HOLY) adds to its bonus to all threat (RF_ALL: x2.7 with "
              "the tooltip's 80% and 90%) or multiplies it (x3.42). The first threat samples beside a log (9 Dec, 13 "
              "solo pulls in Durotar, threat_join.py) read white swings x1.80 and Holy damage x3.42, the multiplying "
              "reading, and the 31 Wailing Caverns pulls of 9 Dec confirm it (Holy 1.92 x physical, "
              "'mult' predicts 1.90 and "
              "'add' 1.50), so the model multiplies.",
        "LAM": "How much threat counts against survival: a choice, not a measurement.",
        "MANA_LIMITED": "Casts limited by mana (v3) or fixed rates (v2): a modelling choice.",
    }
    for k, v in asm.items():
        if v.get("source") == "model":
            out[k] = v["note"]
    return out
