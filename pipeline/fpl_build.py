"""The export behind fpl_export.py: the stat model's inputs from ForeverProtLogger's saved data and the combat
logs (build), written and compared with the model (run). The sections come from the fpl_* modules; fpl_export.py's
docstring says what the file holds."""
import argparse
import collections
import datetime as dt
import importlib.util
from importlib.machinery import ModuleSpec, SourceFileLoader
import json
import os
import re
import statistics
import sys
from typing import cast

from pipeline import locations
from pipeline.fpl_buffs import UnknownBuffs, classify_auras
from pipeline.fpl_char import (
    RES_SCHOOLS, block_value_check, buff_independent, char_recorded, inspiration_reference,
    resistances_in_pulls, unread_aura_evidence,
)
from pipeline.fpl_common import (
    EXPORT_SCHEMA, MODEL_PATH, SECTIONS, STAT_NAMES, NoPulls, RejectedRun, Stop, V, load_constants, rnd,
)
from pipeline.fpl_fits import measure_conversions, tooltip_series
from pipeline.fpl_items import items_section, main_hand, ratings_table, spell_text, spellbook, talents
from pipeline.fpl_logs import (
    ap_offsets, boss_sheet_check, find_logs, match_pulls, parse_logs, resolve_check, scan_logs,
    target_effects_check, weapon_enchant_for_pull, weapon_enchant_history,
)
from pipeline.fpl_logvalues import (
    bootstrap, combined_se, fear_values, json_safe, log_values, prepare_pulls, pull_spell_power, spell_ranks,
    start_mana,
)
from pipeline.fpl_sections import (
    AssumptionInputs, ability_checks, assumption_values, char_vs_pulls, choose_coefs, kings_value, not_filled,
    rf_mitigation, slimmed_snapshots, talent_values,
)
from pipeline.fpl_sv import (
    as_list, earlier_snapshot_hint, holy_sp, level_of, lines_of, list_snapshots, load_sv, model_predates,
    patch_brief, patches_spanned, pick_snapshot, restore_slimmed, fill_for_replay, saved_num, select_pulls,
    shown_strike_talent, snapshots, unit_stat,
)

# Re-exported so fpl_export.<name> keeps working for the other scripts and the tests.
from pipeline import combatlog_lines
from pipeline import combatlog_pulls
from pipeline import planned_sheet
from pipeline import run_windows
from model import run_rejected
from model.ability_formulas import weapon_share
# ---------------------------------------------------------------------------
# Model and diff
# ---------------------------------------------------------------------------
# What each value's "source" field means.
EXPORT_SOURCES = {"snapshot": "the addon's snapshot (game API)", "tooltip": "text of a spell, talent, buff or item",
                  "items": "sum over the equipped items", "snapshots:n=K": "fitted across K snapshots",
                  "pulls:n=K": "K combat-log pulls; se = bootstrap over pulls (binomial floor for rates)",
                  "pulls:n=K+tooltip": "a log fit and the tooltips' slope, combined by inverse variance",
                  "constants.yaml": "the constants file", "model": "kept from the model (see not_filled)",
                  "snapshot-minus-buffs": "the snapshot with group, camp, world and consumable buffs taken off",
                  "buff-independent": "a fixed choice for the buff-independent character"}


def load_model(path=MODEL_PATH):
    """The weights model file at path, loaded as a module."""
    spec = importlib.util.spec_from_file_location("model.forever_prot_weights_model", path)
    # The model is a Python source file. Keep the loader's own errors for invalid paths.
    model_spec = cast(ModuleSpec, spec)
    mod = importlib.util.module_from_spec(model_spec)
    cast(SourceFileLoader, model_spec.loader).exec_module(mod)
    return mod


def _difference(v, old, s, tol):
    numeric = all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (v, old))
    delta = v - old if numeric else None
    if old is None:
        flag = "new"
    elif delta is None:
        flag = "*" if v != old else ""
    elif s:
        flag = "*" if abs(delta) > s else ""
    else:
        flag = "*" if abs(delta) > tol * max(1.0, abs(old)) else ""
    return delta, flag


def diff_rows(export, model, tol):
    """Rows (section, key, model, export, change, se, flag, source). The flag is "*" for a change larger than its
    standard error, "new" for a key the model lacks, plus "P" when the model's value predates
    a patch that changed it."""
    stale = {k for p in ((export.get("checks") or {}).get("patches") or {}).get("model_predates") or []
             for k in p.get("keys") or []}
    rows = []
    for sec in SECTIONS:
        cur = getattr(model, sec)
        new = export[sec]["recorded"] if sec == "CHAR" else export[sec]
        for key in list(cur.keys()) + [k for k in new if k not in cur]:
            old, ent = cur.get(key), new.get(key)
            if ent is None:
                rows.append((sec, key, old, None, None, None, "", "not filled"))
                continue
            v, s = ent["value"], ent.get("se")
            delta, flag = _difference(v, old, s, tol)
            rows.append((sec, key, old, v, delta, s, flag + ("P" if key in stale else ""), ent.get("source")))
    return rows


def print_diff(rows, out=None, patches=None):
    """Print diff_rows as a table, the flagged count, and the patches that changed values after the model's logs."""
    out = out or sys.stdout
    def fmt(x):
        return "-" if x is None else (f"{x:.4g}" if isinstance(x, float) else str(x))

    print("\nDifferences from the values hard-coded in the model (* = a change larger than its standard error, or any"
          "\nchange for a value without one). The model file is not edited.", file=out)
    print(f"  {'':4} {'key':18} {'model':>10} {'export':>10} {'change':>10} {'s.e.':>8}  source", file=out)
    sec = None
    for r in rows:
        if r[0] != sec:
            sec = r[0]
            print(f"  {sec}", file=out)
        print(f"  {r[6]:>4} {r[1]:18} {fmt(r[2]):>10} {fmt(r[3]):>10} {fmt(r[4]):>10} {fmt(r[5]):>8}  {r[7]}", file=out)
    print(f"  {sum(1 for r in rows if r[6].startswith('*'))} flagged.", file=out)
    pre = (patches or {}).get("model_predates") or []
    if pre:
        print(f"  P = the model's value was measured before a patch changed it (the model's numbers come from logs up "
              f"to {patches.get('model_logs_until')}): "
              + "; ".join(f"{p['name']} ({p['date']}): {', '.join(p['keys'])}" for p in pre), file=out)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def sheet_problem(snap, snaps, consts, buff_info):
    """Why this snapshot's stats can't be cleared of buffs, or None when they can."""
    try:
        classify_auras(snap, consts, buff_info)
    except UnknownBuffs as e:
        return str(e).splitlines()[0]
    rp, _ = ratings_table(snap, consts)
    unread = unread_aura_evidence(snap, snaps, consts, buff_info, main_hand(snap, consts, rp))
    if unread:
        return f"it lists no auras, but {' and '.join(unread)}"
    return None


def usable_sheet(snaps, snap, consts, buff_info):
    """The newest snapshot, or when its stats can't be cleared of buffs the newest earlier one that can, with a note.
    Gear and talents change little between snapshots, and tables from an older sheet are better than none."""
    problem = sheet_problem(snap, snaps, consts, buff_info)
    if problem is None:
        return snap, None
    for earlier in reversed([s for s in snaps if s.get("complete") and s.get("stats") and not s.get("slim")
                             and s.get("time", 0) < snap.get("time", 0)]):
        if sheet_problem(earlier, snaps, consts, buff_info) is None:
            return earlier, (f"snapshot #{snap['id']} could not be used ({problem}); the character comes from "
                             f"snapshot #{earlier['id']} ({earlier.get('date')}, level {level_of(earlier)}).")
    return snap, None


def creature_types(addon_pulls, native):
    """Match by complete enemy GUID. Contradictory reads stay unclassified."""
    observations = collections.defaultdict(set)
    enemies = native.get("attackers") or {}
    for pull in addon_pulls:
        types = pull.get("creature_types")
        if not isinstance(types, dict):
            continue
        for guid, kind in types.items():
            if isinstance(guid, str) and guid in enemies and combatlog_lines.npc_id(guid):
                valid = isinstance(kind, str) and kind.strip() and not kind.startswith("<")
                observations[guid].add(kind if valid else None)
    return {guid: next(iter(values))
            for guid, values in observations.items() if len(values) == 1 and None not in values}


def _sheet(args, db, snaps, consts, buff_info):
    """(the snapshot to export, a note on how its sheet was obtained or None). --restored fills a slimmed
    snapshot from the text archive for replays; without --snapshot the newest usable sheet is taken."""
    replay_sheet = getattr(args, "restored", False)
    if replay_sheet:
        if args.snapshot is None:
            raise Stop("--restored needs --snapshot")
        restore_slimmed(db, snaps)
        filled = fill_for_replay(db, snaps, next((s for s in snaps if s.get("id") == args.snapshot), {}))
        snap = pick_snapshot(snaps, args.snapshot, restored=True)
    else:
        snap = pick_snapshot(snaps, args.snapshot)
        restore_slimmed(db, snaps)
    sheet_note = None
    if replay_sheet and snap.get("slim"):
        sheet_note = (f"snapshot #{snap['id']} was slimmed by the addon; its stats are whole and its tooltips and "
                      f"talent texts were filled from the text archive and other snapshots ({filled}). For replays "
                      "only, not for gear scores.")
    if args.snapshot is None:
        snap, sheet_note = usable_sheet(snaps, snap, consts, buff_info)
    return snap, sheet_note


def _pair(sel, log_pulls, consts, min_mobs):
    """Pair the addon's pulls with the log's: (pairs, rejected pairs, {id(addon pull): why it was turned down},
    distinct matched log pulls, [(addon pull id, why it has no log pull)])."""
    pairs, rejected = match_pulls(sel, log_pulls, consts["export"]["match_tolerance_s"], consts["pulls"]["min_pull_s"],
                                  consts["export"]["min_match_cover"])
    turned_down = {id(a): why for a, lp, why in rejected}
    if min_mobs:
        pairs = [(a, lp) for a, lp in pairs if lp is None or lp["n_attackers"] >= min_mobs]
    matched, seen = [], set()
    for a, lp in pairs:
        if lp is not None and (lp["log"], lp["index"]) not in seen:
            seen.add((lp["log"], lp["index"]))
            matched.append(lp)
    no_log = [(a.get("id"), turned_down.get(id(a)) or ("logging was off" if a.get("logging") is False
                                                       else "not in the logs (too short?)"))
              for a, lp in pairs if lp is None]
    return pairs, rejected, turned_down, matched, no_log


def _print_ap_offsets(apo, consts, out):
    """Notes on each log's attack power against the snapshots' and the white swings' calibration."""
    for log, r in apo.items():
        sn, sw = r.get("snapshots"), r.get("swings")
        if sn and max(sn["readings"]) - min(sn["readings"]) > consts["export"]["ap_offset_tolerance"]:
            print(f"  note: {log}: the log's attack power is above the snapshots' by {sorted(sn['readings'])}",
                  file=out)
        if sn and sw and abs(sw["offset"] - sn["median"]) > consts["export"]["ap_offset_se_mult"] * sw["se"] \
                + consts["export"]["ap_offset_tolerance"]:
            print(f"  note: {log}: white swings put the log's attack power {sw['offset']} +/- {sw['se']} "
                  f"above the game's, "
                  f"the snapshots {sn['median']}", file=out)
        if r["used"] is None:
            print(f"  note: {log}: no snapshot nearby and too few white swings to calibrate its attack power; Holy "
                  f"Strike's weapon part leaves its pulls out", file=out)


def _fight(lv, se, n, n_mobs, log_res):
    """FIGHT: the enemies the selected pulls had, measured from the log, with bootstrap standard errors."""
    P = f"pulls:n={n}"
    summ = lv["summary"]
    fight = {
        "MOB_LVL": V(lv["MOB_LVL"], P, n=lv.get("MOB_LVL|n"), se=rnd(se.get("MOB_LVL"), 2),
                     note="median level of the mobs that attacked you (those whose level the log shows)"),
        "N_MOBS": V(n_mobs, P, n=n, note=f"mean attackers per pull {lv['N_MOBS_mean']} (median "
                                                f"{summ.get('attackers_per_pull_median')}), rounded"),
        "MOB_SPEED": V(rnd(lv["MOB_SPEED"], 3), P, n=summ.get("incoming_swings"), se=rnd(se.get("MOB_SPEED"), 3),
                       note=f"N_MOBS / {lv['swings_per_s_all']} swings per second at you, all outcomes "
                       f"(the model rolls "
                            f"misses, dodges and parries itself; {summ.get('swings_per_s_landed')} landed)"),
        "MOB_RAW_HIT": V(lv["MOB_RAW_HIT"], P, n=lv.get("MOB_RAW_HIT|n"), se=rnd(se.get("MOB_RAW_HIT"), 1),
                         note="median pre-mitigation size of the swings that landed"),
        "PHYS_SHARE": V(rnd(lv["PHYS_SHARE"], 3), P, se=rnd(se.get("PHYS_SHARE"), 3),
                        note=f"swing / (swing + {summ.get('nonswing_landed_per_swing')} other damage "
                        f"landed per swing), "
                             f"the model's definition"),
    }
    if lv.get("MOB_ARMOR") is not None:
        fight["MOB_ARMOR"] = V(lv["MOB_ARMOR"], P, se=rnd(se.get("MOB_ARMOR"), 0), note="median armor of the attackers")
    if lv.get("BEHIND") is not None:
        fight["BEHIND"] = V(rnd(lv["BEHIND"], 3), P, n=lv["BEHIND|n"], se=rnd(combined_se(lv, se, "BEHIND"), 3),
                            note="share of the swings at you from outside your front 180 degrees, which are never "
                                 "dodged, parried or blocked (swings with a logged position of both units)")
    if lv.get("FEARED_S") is not None:
        fight["FEARED_S"] = V(rnd(lv["FEARED_S"], 3), P, n=lv["pulls"],
                              note=f"seconds an enemy kept you feared per pull; {lv['FEAR_PULLS']:.1%} of the pulls "
                                   "had a fear (constants fears)")
        fight["FEAR_PULLS"] = V(rnd(lv["FEAR_PULLS"], 4), P, n=lv["pulls"],
                                note="share of the pulls with a fear on you")
    for sch in RES_SCHOOLS:
        if lv.get("MAG_" + sch) is not None:
            fight["MAG_" + sch] = V(rnd(lv["MAG_" + sch], 3), P,
                                    note=f"{sch.lower()} share of the non-swing damage you took (landed + absorbed)")
            if sch in log_res:
                fight["LOG_RES_" + sch] = V(rnd(log_res[sch], 1), "snapshot",
                                            note=f"{sch.lower()} resistance in the snapshots in effect at the pulls "
                                                 "(buffs at snapshot time included)")
    return fight


def _print_imp_rf(imp_rf, out):
    """Notes from the Improved Righteous Fury check: its result and the pulls it could not use."""
    if imp_rf.get("note"):
        print(f"  Improved Righteous Fury: {imp_rf['note']}", file=out)
    if imp_rf["pulls_without_rf"]:
        print(f"  note: Righteous Fury was down at the start of {len(imp_rf['pulls_without_rf'])} of {imp_rf['pulls']} "
              f"pulls ({', '.join(f'#{i}' for i in imp_rf['pulls_without_rf'])}); the model assumes it is always up",
              file=out)
    if imp_rf["pulls_unknown_rf"]:
        print(f"  note: no starting buff data for {len(imp_rf['pulls_unknown_rf'])} pull(s). "
              "The Improved Righteous Fury check uses the log aura events where available.", file=out)
    if imp_rf["mixed_log_pulls"]:
        print(f"  note: {len(imp_rf['mixed_log_pulls'])} log pull(s) matched to addon pulls with different starting "
              "buff states. The check uses the latest unambiguous observation at each swing.", file=out)


def _per_pull(matched, addon_by_log, rejected, pairs, turned_down, no_log, snaps):
    """One record per pull, in start order: the matched pulls, then the rejected and unlogged ones marked with
    skip, so --per-pull and --gear leave them out."""
    rank_by_id = spell_ranks(snaps)
    per_pull = []
    for lp in sorted(matched, key=lambda p: p["t0"]):
        addon_pulls = addon_by_log[id(lp)]
        ids = [a.get("id") for a in addon_pulls]
        sm, sm_src = lp.get("_start_mana") or (None, None)
        record = dict(addon_ids=ids, log=lp["log"], index=lp["index"], start=lp["start"], zone=lp["zone"],
                      length=lp["duration_s"], start_mana=rnd(sm, 4), start_mana_from=sm_src,
                      n_attackers=lp["n_attackers"], snapshot=lp.get("_snapshot"),
                      swing_interval=rnd(lp.get("_speed"), 3), haste=rnd(lp.get("_haste"), 3))
        if "effects" in lp:
            record["effects"] = [dict(effect, rank=rank_by_id.get(effect["spell_id"])) for effect in lp["effects"]]
        if lp.get("_weapon_offset"):
            record["attack_power_calibration"] = lp["_weapon_offset"]
        if lp.get("_weapon_enchant"):
            record["weapon_enchant"] = lp["_weapon_enchant"]
        spell_power = pull_spell_power(addon_pulls, lp)
        types = creature_types(addon_pulls, lp)
        if types:
            record["creature_types"] = types
        if spell_power is not None:
            record["spell_power_at_start"] = spell_power
        per_pull.append(record)
    for a, lp, why in rejected:           # kept in the list, marked so --per-pull and --gear leave them out
        per_pull.append(dict(addon_ids=[a.get("id")], log=lp["log"], index=lp["index"], start=lp["start"],
                             zone=lp["zone"], length=lp["duration_s"], start_mana=None, n_attackers=lp["n_attackers"],
                             skip=why))
    missing_reasons = dict(no_log)
    for a, lp in pairs:
        if lp is None and id(a) not in turned_down:
            per_pull.append(dict(addon_ids=[a.get("id")], log=None, index=None,
                                 start=dt.datetime.fromtimestamp(a["start"]).isoformat(timespec="milliseconds"),
                                 zone=a.get("zone"), length=a.get("duration"), start_mana=None, n_attackers=None,
                                 skip=missing_reasons[a.get("id")]))
    per_pull.sort(key=lambda r: r["start"])
    return per_pull


def _pull_state(matched):
    """Median health, attack power, spell power, armor and mana at the start of the matched pulls."""
    pull_state = {}
    for k in ("hp_max", "ap", "sp", "armor", "mana_max"):
        xs = [lp["me_at_start"][k] for lp in matched if lp.get("me_at_start") and lp["me_at_start"].get(k) is not None]
        if xs:
            pull_state[k] = statistics.median(xs)
    return pull_state


def _base_damage(lv, coefs, samples, se):
    """Remove spell power from the measured hits and each bootstrap sample."""
    for name, ch in coefs.items():
        mean, mean_sp, base = f"{name}|mean", f"{name}|mean_sp", f"{name}|base"
        if mean in lv:
            lv[base] = lv[mean] - ch["value"] * lv[mean_sp]
        if len(samples.get(mean, [])) > 1:
            se[base] = statistics.stdev(damage - ch["value"] * sp
                                       for damage, sp in zip(samples[mean], samples[mean_sp], strict=True))


def _sample_errors(lv, matched, consts, ctx, bootstrap_samples):
    keys = [k for k, v in lv.items() if isinstance(v, (int, float)) and not isinstance(v, bool) and "|x" not in k]
    B = bootstrap_samples if bootstrap_samples is not None else consts["export"]["bootstrap_samples"]
    samples = bootstrap(matched, consts, ctx, keys, B, consts["export"]["bootstrap_seed"]) if B > 1 else {}
    se = {key: statistics.stdev(values) for key, values in samples.items() if len(values) > 1}
    return samples, se


def _measure(matched, pairs, snap, book, tips, consts, model, absorbs_read, bootstrap_samples):
    """(log values, their context, bootstrap standard errors, chosen spell power coefficients) for the matched
    pulls. A coefficient taken from a tooltip moves the ability's log base to match."""
    cons_tip = tips.get(consts["names"]["consecration"]) or {}
    other_tick = cons_tip.get("other_tick")
    if other_tick is None:
        other_tick = consts["conversions"]["CONS_EXTRA_TARGET_TICK"]
    first4 = cons_tip.get("value_now") or (model.ASSUMPTIONS["CONS_TICK"] + model.ASSUMPTIONS["C_CONS"]
                                           * (holy_sp(snap) or 0))
    ctx = dict(absorbs_read=absorbs_read, hstrike_wpn=weapon_share(spell_text(book.get("Holy Strike") or {})),
               strike_talent=shown_strike_talent(snap),
               cons_split=(other_tick + first4) / 2, cons_other_tick=other_tick,
               ranks_now={k["tooltip"]["spell"]: (book.get(k["tooltip"]["spell"]) or {}).get("rank")
                          for k in (consts.get("abilities") or {}).values() if k.get("tooltip")})
    lv = log_values(matched, consts, ctx)
    ctx["n_mobs"] = max(1, int(round(lv["N_MOBS_mean"] or 1)))
    lv["hstrike_wpn"] = ctx["hstrike_wpn"]
    lv["pull_level"] = statistics.mode([a.get("level") for a, lp in pairs if lp is not None])
    samples, se = _sample_errors(lv, matched, consts, ctx, bootstrap_samples)
    coefs = choose_coefs(tips, lv, consts, model, bootstrap_errors=se)
    _base_damage(lv, coefs, samples, se)
    lv.update(fear_values(matched))
    return lv, ctx, se, coefs


def _print_selection(snap, snaps, rule, pairs, matched, no_log, bi_info, sheet_note, spanned, log_meta, out):
    """The snapshot and pulls taken, and the notes on them: buffs, slimmed snapshots, pulls without a log,
    patches inside the range and each log's pull count."""
    print(f"snapshot #{snap['id']} {snap.get('date')} ({snap.get('reason')}), level {level_of(snap)}, "
          f"{(snap.get('header') or {}).get('zone')}", file=out)
    print(f"pulls: {rule}: {len(pairs)} recorded, {len(matched)} found in the combat logs", file=out)
    for key in ("speed_check", "kings"):
        if bi_info.get(key):
            print(f"  note: {bi_info[key]}", file=out)
    if sheet_note:
        print(f"  note: {sheet_note}", file=out)
    slimmed = slimmed_snapshots(snaps)
    if slimmed:
        print(f"  note: {slimmed['note']}", file=out)
    for pid, why in no_log:
        print(f"  pull #{pid}: {why}", file=out)
    for p in spanned:
        print(f"  note: the pulls span the patch {p['name']} ({p['date']}), which changed "
              f"{', '.join(p['keys'])}: those "
              f"values mix pulls from before and after it (--since {p['date']} takes only the later ones)", file=out)
    for m in log_meta:
        print(f"  log {m['log']}: {m['pulls']} pulls"
              + (f"; unexpected layouts {m['unexpected_layout']}" if m['unexpected_layout'] else ""), file=out)


def _add_item_checks(items, snap, consts, tal):
    """The snapshot's tooltip lines, shield block, unit stats and block value check, which build uses and
    _strip_items takes off before writing."""
    st = snap.get("stats") or {}
    for i, raw in zip(items["equipped"], [x for x in as_list(snap.get("equipped")) if isinstance(x, dict)]):
        i["_lines"] = lines_of(raw)
    items["GetShieldBlock"] = saved_num(st.get("GetShieldBlock"))
    items["unit_stat"] = {n: unit_stat(st, k) for k, n in enumerate(STAT_NAMES)}
    ss_m = re.search(r"absorbed by your shield by (\d+)%", tal.get("Shield Specialization", (0, ""))[1])
    items["bv_check"] = block_value_check(items, unit_stat(st, 0), consts,
                                          1 + int(ss_m.group(1)) / 100 if ss_m else 1.0)


def _check_auras_read(snap, snaps, consts, buff_info, weapon):
    """Stop when the snapshot lists no auras while its stats show buffs: they can't be taken off."""
    unread = unread_aura_evidence(snap, snaps, consts, buff_info, weapon)
    if unread:
        raise RejectedRun(f"snapshot #{snap['id']} lists no auras, but {' and '.join(unread)}. Its auras "
                   f"were probably not read "
                   "(the addon keeps only the auras it could read), so its stats can't be cleared of buffs. Export "
                   "another snapshot with --snapshot (see --list-snapshots).")


def _scan(logs, matched, pairs, consts, snaps, out):
    """fpl_logs.scan_logs over the pulls, and each pull's weapon enchant. Returns whether the logs were read, the
    attack power offsets near snapshots and the addon pulls by log pull."""
    absorbs_read, snap_offs = False, {}
    weapon_events: dict[str, list] = {}
    try:
        snap_offs = scan_logs(logs, matched, consts, snaps, weapon_events)
        absorbs_read = True
    except (OSError, ValueError) as e:
        print(f"  note: couldn't read absorbs and per-hit damage from the logs ({e})", file=out)
    addon_by_log = collections.defaultdict(list)
    for addon, log_pull in pairs:
        if log_pull is not None:
            addon_by_log[id(log_pull)].append(addon)
    if absorbs_read:
        weapon_history = {log: weapon_enchant_history(snaps, events, consts) for log, events in weapon_events.items()}
        for lp in matched:
            timeline = weapon_history.get(lp["log"], ([], []))
            lp["_weapon_enchant"] = weapon_enchant_for_pull(lp, addon_by_log[id(lp)], timeline)
    return absorbs_read, snap_offs, addon_by_log


def _note_vs_pulls(vs_pulls, snap, out):
    """Print char_vs_pulls' text when the pulls' character differs from the snapshot's."""
    if (vs_pulls["snapshot_only"] or vs_pulls["pulls_only"] or vs_pulls["weapon_enchants"]
            or set(vs_pulls["weapon_enchants_at_log_start"]) != {"unknown"}
            or vs_pulls["pulls_without_snapshot"] or vs_pulls["pulls_with_buff_data"] < vs_pulls["pulls"]
            or any(sid != snap["id"] for sid in vs_pulls["snapshots_in_effect"])):
        print(f"  note: {vs_pulls['text']}", file=out)


def _resolve(asm, matched, snaps, items, consts):
    """The Krol'dok Resolve check, and KROLDOK_HEAL_PER_BLOCK in asm when the set is worn and measured."""
    resolve = resolve_check(matched, snaps, items["sets"], consts["kroldok_resolve"]) \
        if consts.get("kroldok_resolve") else {}
    if resolve.get("equipped") and resolve.get("healing_per_block") is not None and not resolve["measured"]:
        asm["KROLDOK_HEAL_PER_BLOCK"] = V(resolve["healing_per_block"], "typical",
                                         note="Too few blocks with the set in this run: typical for the zone")
    elif resolve.get("equipped") and resolve.get("healing_per_block") is not None:
        zone, values = next((z, v) for z, v in resolve["by_zone"].items() if v["blocks"])
        asm["KROLDOK_HEAL_PER_BLOCK"] = V(resolve["healing_per_block"], f"pulls:n={values['pulls']}",
                                         n=values["blocks"], note=f"{zone}, effective melee-linked Resolve healing")
    return resolve


def _bi_overrides(lv, kept, P):
    """The buff-independent character's fixed values: no Mana Spring, your own Kings, and constant damage without
    group and oil procs."""
    bi_over = {"MANA_SPRING": V(0.0, "buff-independent", note="no shaman's Mana Spring"),
               "KINGS": kings_value(kept, "your own")}
    if lv.get("CONST_DPS_self") is not None:
        bi_over["CONST_DPS"] = V(rnd(lv["CONST_DPS_self"], 2), P,
                                 note="without group and weapon oil damage procs (Windfury, Fire Shield, Shadow Oil)")
    return bi_over


def _strip_items(items):
    """Take off what _add_item_checks added; returns the block value check."""
    for i in items["equipped"]:
        i.pop("_lines", None)
    bv_check = items.pop("bv_check")
    for k in ("GetShieldBlock", "unit_stat"):
        items.pop(k, None)
    return bv_check


def _snapshot_brief(snap):
    """The export's snapshot section."""
    return dict(id=snap.get("id"), date=snap.get("date"), reason=snap.get("reason"), level=level_of(snap),
                zone=(snap.get("header") or {}).get("zone"), hash=snap.get("hash"),
                addon_version=snap.get("addon_version"),
                **({"filled_for_replay": snap["filled_for_replay"]} if "filled_for_replay" in snap else {}))


def _pull_levels(pairs, snap, out):
    """The levels of the logged pulls; prints a note when they differ from the snapshot's."""
    pull_levels = sorted({a.get("level") for a, lp in pairs if lp is not None})
    if pull_levels and pull_levels != [level_of(snap)]:
        print(f"  note: the pulls were at level {pull_levels}, the snapshot is at level {level_of(snap)}", file=out)
    return pull_levels


def _talent_values(tal, book, lv, se, n, items, consts):
    """TALENTS from texts and pulls, with the defense calibration's counts applied (defense_calibration.apply)."""
    tal_v = talent_values(tal, book, lv, se, n)
    from pipeline import defense_observations
    defense = defense_observations.load(consts["character"]["guid"]).get("counts", {})
    defense_observations.apply(tal, tal_v, items, defense)
    return tal_v, defense


def _pull_offsets(matched, apo, consts):
    """Each log pull's attack power offset (its weapon's, else its log's) and its starting mana."""
    for lp in matched:
        lp["_ap_offset"] = (lp.get("_weapon_offset") or {}).get("offset", apo[lp["log"]]["used"])
        lp["_start_mana"] = start_mana(lp, consts["export"]["start_mana_max_age_s"])


def _target_effects(matched, absorbs_read, out):
    """target_effects_check over the pulls when the logs were read; prints its note."""
    te_check = target_effects_check(matched) if absorbs_read else None
    if te_check and te_check["note"]:
        print(f"  note: {te_check['note']}", file=out)
    return te_check


def _sheets(snap, auras, fortitude, consts, conv, items, weapon, armor_reference, out):
    """(CHAR, buffs, spell power check): the sheet as recorded, with only your own buffs, and as planned."""
    rec = char_recorded(snap, auras)
    bi, removed, kept, sp_check, info = buff_independent(rec, auras, consts, conv, items, weapon,
                                                         armor_reference=armor_reference)
    planned, planned_buffs = planned_sheet.planned_character(snap, rec, auras, removed, kept, fortitude, consts, conv,
                                                             items, weapon, armor_reference)
    print(f"  {planned_sheet.note(planned_buffs)}", file=out)
    return (dict(recorded=rec, buff_independent=bi, planned=planned),
            dict(removed=removed, kept=kept, summary=info, planned=planned_buffs), sp_check)


def build(args, consts, out=None):
    """The export and the loaded model for the selected snapshot and pulls. Prints the selection and notes to out."""
    out = out or sys.stdout
    sv_path = args.sv or consts["paths"]["saved_variables"]
    db = load_sv(sv_path)
    buff_info = db.get("buff_info") or {}
    snaps = snapshots(db)
    snap, sheet_note = _sheet(args, db, snaps, consts, buff_info)
    try:
        sel, rule = select_pulls(db, snaps, snap, args, consts)
    except NoPulls as e:
        raise NoPulls(f"{e}{earlier_snapshot_hint(db, snaps, snap, args, consts)}") from e
    model = load_model(args.model or MODEL_PATH)
    auras = classify_auras(snap, consts, buff_info)          # stops on unknown buffs
    rp, rp_src = ratings_table(snap, consts)
    items = items_section(db, snap, consts, rp)
    tal, book = talents(snap), spellbook(snap)
    _add_item_checks(items, snap, consts, tal)
    conv = measure_conversions(snaps, snap, consts, buff_info)
    weapon = main_hand(snap, consts, rp)
    _check_auras_read(snap, snaps, consts, buff_info, weapon)
    fortitude = planned_sheet.group_fortitude(db, snaps, consts, snap, planned_sheet.newest(snap, sel))
    chars, buffs, sp_check = _sheets(snap, auras, fortitude, consts, conv, items, weapon,
                                     inspiration_reference(snap, snaps, auras, consts, buff_info), out)
    rec, kept = chars["recorded"], buffs["kept"]
    tips = tooltip_series(snaps, snap, consts)

    t_from, t_to = sel[0]["start"], max(saved_num(p.get("stop")) or p["start"] for p in sel)
    logs = find_logs(consts, args.logs, t_from, t_to)
    log_pulls, log_meta = parse_logs(logs, consts)
    pairs, rejected, turned_down, matched, no_log = _pair(sel, log_pulls, consts, args.min_mobs)
    spanned, predates = patches_spanned(sel, consts), model_predates(sel, consts)
    _print_selection(snap, snaps, rule, pairs, matched, no_log, buffs["summary"], sheet_note, spanned, log_meta, out)
    if not matched:
        raise RejectedRun("none of the selected pulls is in a combat log (logging was off?), so FIGHT and ASSUMPTIONS "
                          f"can't be measured.{earlier_snapshot_hint(db, snaps, snap, args, consts)}")
    pull_levels = _pull_levels(pairs, snap, out)
    prepare_pulls(pairs, snaps, consts, rp)
    absorbs_read, snap_offs, addon_by_log = _scan(logs, matched, pairs, consts, snaps, out)

    vs_pulls = char_vs_pulls(snap, auras, pairs, consts, buff_info, snaps)
    _note_vs_pulls(vs_pulls, snap, out)
    apo = ap_offsets(matched, snap_offs, consts)
    _print_ap_offsets(apo, consts, out)
    _pull_offsets(matched, apo, consts)
    lv, ctx, se, coefs = _measure(matched, pairs, snap, book, tips, consts, model, absorbs_read, args.bootstrap)
    n = len(matched)
    P = f"pulls:n={n}"
    log_res = resistances_in_pulls(snaps, vs_pulls["snapshots_in_effect"])
    fight = _fight(lv, se, n, ctx["n_mobs"], log_res)
    tal_v, defense = _talent_values(tal, book, lv, se, n, items, consts)
    te_check = _target_effects(matched, absorbs_read, out)
    imp_rf = rf_mitigation(pairs, consts, buff_info, (tal_v.get("IMP_RF") or {}).get("value"))
    _print_imp_rf(imp_rf, out)
    asm = assumption_values(AssumptionInputs(tal, book, lv, se, n, conv, items, auras, consts, model, coefs, tips))
    asm["MURLOC_SHARE"] = V(lv.get("MURLOC_SHARE", 0.), P, note="Fraction of eligible hits on recognized Murlocs")
    resolve = _resolve(asm, matched if absorbs_read else [], snaps, items, consts)
    bi_over = _bi_overrides(lv, kept, P)
    per_pull = _per_pull(matched, addon_by_log, rejected, pairs, turned_down, no_log, snaps)
    pull_state = _pull_state(matched)
    bv_check = _strip_items(items)
    export = {
        "defense_calibration": defense,
        "schema_version": EXPORT_SCHEMA,
        "generated": dt.datetime.now().isoformat(timespec="seconds"),
        "exporter": "pipeline/fpl_export.py",
        "sources": EXPORT_SOURCES,
        "saved_variables": sv_path,
        "snapshot": _snapshot_brief(snap),
        "selection": dict(rule=rule, since=args.since, until=args.until, instance=args.instance, min_mobs=args.min_mobs,
                          addon_pulls=[a.get("id") for a, lp in pairs],
                          not_in_logs=[dict(id=i, why=w) for i, w in no_log],
                          group=run_windows.group_size(sel), log_pulls=n, logs=log_meta, pull_rules=combatlog_pulls.PULL_RULES, pull_levels=pull_levels,
                          patches_spanned=[patch_brief(p) for p in spanned], sheet_note=sheet_note),
        "CHAR": chars,
        "buffs": buffs,
        "buff_independent_overrides": bi_over,
        "planned_overrides": {"KINGS": kings_value(buffs["planned"]["kept"], "the planned character's")},
        "FIGHT": fight,
        "TALENTS": tal_v,
        "ASSUMPTIONS": asm,
        "per_pull": per_pull,
        "checks": {"block_value": bv_check, "spell_power": sp_check, "in_pull_state": pull_state,
                   "boss_encounters": boss_sheet_check(matched, snap, rec),
                   "kroldok_resolve": resolve,
                   "char_vs_pulls": vs_pulls,
                   "imp_rf": imp_rf, "target_effects": te_check,
                   "patches": dict(model_logs_until=str(consts.get("model_logs_until")),
                                   model_predates=[patch_brief(p) for p in predates],
                                   spanned=[patch_brief(p) for p in spanned]),
                   "log_attack_power_offset": apo,
                   "slimmed_snapshots": slimmed_snapshots(snaps),
                   "abilities": ability_checks(lv, tips, coefs, consts),
                   "ratings_per_pct": {k: dict(value=rnd(float(v), 3), source=rp_src.get(k))
                                       for k, v in rp.items() if v}},
        "log_summary": lv["summary"],
        "items": items,
        "not_filled": not_filled(asm),
    }
    return export, model


# The export's options with their command-line defaults (fpl_export.py), for callers that run it in the same process.
DEFAULTS = dict(sv=None, snapshot=None, list_snapshots=False, since=None, until=None, instance=None, restored=False,
                min_mobs=0, logs=None, out=None, no_write=False, no_diff=False, bootstrap=None, model=None,
                constants=None)


def options(**given):
    """An options namespace as fpl_export.py's command line gives it, with the named options set."""
    unknown = set(given) - set(DEFAULTS)
    if unknown:
        raise TypeError(f"unknown export options {sorted(unknown)}")
    return argparse.Namespace(**dict(DEFAULTS, **given))


def run(args):
    """List the snapshots, or build the export, write it and print its differences from the model, as args asks.
    Returns the exit status: 0, run_rejected.EXIT_STATUS when the selected run can't be exported, or 2 when the
    export stops for another reason."""
    consts = load_constants(args.constants)
    try:
        if args.list_snapshots:
            list_snapshots(load_sv(args.sv or consts["paths"]["saved_variables"]), sys.stdout)
            return 0
        export, model = build(args, consts)
    except Stop as e:
        print(f"fpl_export: {e}", file=sys.stderr)
        return run_rejected.EXIT_STATUS if isinstance(e, RejectedRun) else 2
    if not args.no_write:
        path = args.out or os.path.join(locations.HOME, consts["paths"]["inputs_dir"],
                                        consts["export"]["output"].format(date=dt.date.today().isoformat()))
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(json_safe(export), fh, indent=1, default=str, allow_nan=False)
        print(f"wrote {path}")
    if not args.no_diff:
        print_diff(diff_rows(export, model, consts["export"]["flag_exact_tolerance"]),
                   patches=(export.get("checks") or {}).get("patches"))
    return 0
