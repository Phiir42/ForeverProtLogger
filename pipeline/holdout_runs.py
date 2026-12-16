"""Predict whole dungeon runs from the evidence recorded before them, and measure the error against the run.

For a run of one dungeon in one combat log, everything the gear scores and ability orders are built from is cut
at the start of that run's session: the dungeon history's earlier sessions, enemy kind profiles fit on earlier
logs only, and the projections of unrecorded dungeons built from those (upcoming_dungeons). Three predictions are
made from that evidence:

  every     the pulls the planner weighs at the run's character level, with each shape's enemies drawn from every
            weighted pull (rotation_cumulative.summarize with every_pull=True): the planner before shapes were
            limited to near levels
  level     the same weighted pulls with shapes drawn from pulls within LEVEL_GAP levels (summarize as the planner
            runs it): what the advice and gear scores assume
  dungeon   the run's own dungeon: its projection from the catalog when it had never been recorded, or its earlier
            recorded pulls when it had

Each prediction's fight shapes (rotation_cumulative.summarize, 24 per band) are played with the sheet of the run's
first pull and the installed advice (switch_thresholds.Auto over RotationData.lua), with the group healer when the
run had one. The run itself is played three ways:

  own pulls   the run's own dungeon-history pulls as fight shapes, played as the predictions are: the error of a
              prediction against this is what not having seen the run costs, with the simulator held fixed
  advice      the log's replayed pulls with the same advice (pull_sim_report replay encounters)
  recorded    the log's replayed pulls with the casts made (the simulator's own error; sim_errors.py)

and the log's values are read from the replayed pulls (replay_validation.observed). The run's own pulls are also
played with other seeds, which gives the noise floor of every comparison. Per attacker band the report
gives pull length, threat, damage dealt and damage taken per second, lowest health and mana spent per pull.

On the same shapes it also ranks candidate orders (live_encounters.variants of each band's Threat order plus its
Sustain and Survival orders) and stat steps (STAT_SCALE times forever_prot_weights_model.stat_steps), so the report shows whether
the predicted run would have picked the same order and ordered the stats the same way as the run's own pulls.

Run once per combat log (--log) to write a row file, then once over the row files (--rows) for the report.
"""
import argparse
import copy
import json
import math
import multiprocessing
import os
import statistics
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401
import fpl_common
import fpl_sv
import model_modes
import enemy_health as eh
import enemy_profiles as ep
import ability_formulas as af
import gear_comparison as gc
import incoming_healing
import live_encounters
import pull_sim_report as replay
import replay_validation
import rotation_cumulative as rc
import switch_thresholds as st
import upcoming_dungeons as up
from advice_vs_play import LOW_HEALTH, SAVE_SHARE, policies_for
from replay_experiment import load_orders

ps = replay.ps
MEASURES = ("seconds", "threat", "dealt", "taken", "lowest", "spent", "healer")
RATES = ("threat", "dealt", "taken")          # reported per second of combat; the rest per pull
LABELS = dict(seconds="Pull length (s)", threat="Threat per second", dealt="Damage dealt per second",
              taken="Damage taken per second", lowest="Lowest health (share of maximum)",
              spent="Mana spent per pull", healer="Healer's pool spent on you per pull")
# The stat steps ranked. The rest of stat_steps either moves too few swings per step to separate from the trial
# noise at these run counts (expertise, parry, block chance) or is a resistance.
STATS = ("Stamina", "Armor", "Defense", "Dodge (1%)", "Block value", "Attack power", "Strength", "Hit (1%)",
         "Intellect")
# Paired differences of orders that are smaller than these do not separate them, as advice_vs_play.TOLERANCE.
TOLERANCE = dict(lowest=0.02, taken=0.02)
# Each stat step is this many times stat_steps' step, so its effect stands out of the trial noise: at 20 runs and
# the plain step the survival values of two seed sets of the same pulls differed as much as a prediction did.
STAT_SCALE = 5
RESEED, RESEED_SEED = "own pulls, other seeds", 10_000_000
MIN_PULLS = 5         # own pulls a band needs in a run before its errors count in the summary
PREDICTIONS = ("every", "level", "dungeon", RESEED)
PER_PULL = ("lowest", "spent", "healer")      # measures reported as a mean per pull, not per second


# ----- evidence cut at the run -----

def kinds_before(scan, key):
    """Enemy kind profiles fit on the logs whose session starts before `key` (enemy_profiles.kind_profiles)."""
    return ep.kind_profiles(ep.unit_rows({k: v["scan"] for k, v in scan["logs"].items() if k < key}))


def earlier(sessions, key, kinds):
    """Copies of the sessions that start before `key`, with dual wielders and kinds marked from them alone."""
    prior = {k: copy.deepcopy(s) for k, s in sessions.items() if k < key}
    ep.mark(prior, kinds=kinds)
    return prior


def unit_weight(rows, level, base, behind):
    """Rows of one session weighted 1 each, with the fields rotation_cumulative.weigh adds."""
    return [(1.0, dict(row, level_offset=row["level"] - level, level_weight=1.0, grave_base=base,
                       behind_prior=behind.get(rc.band_of(row))))
            for row in rows if row.get("level") and row["seconds"] > 0 and rc.band_of(row)]


def predictions(prior, kinds, zone, level, catalog):
    """{source: [(weight, row)]} for the two predictions (see the module docstring)."""
    projected = up.projected_sessions(prior, kinds, catalog)
    weighted = rc.weigh(dict(prior, **projected), level)
    out = {"every": weighted, "level": weighted}
    behind = rc.behind_pools(prior)
    seen = [r for s in prior.values() for r in s["rows"] if r.get("zone") == zone]
    if seen:
        out["dungeon"] = unit_weight(seen, level, rc.zone_bases(prior).get(zone), behind)
    elif zone in catalog:
        session = up.project(zone, catalog[zone], up.templates(prior), kinds,
                             dict(up.hp_fit(catalog, kinds),
                                  classes={c["id"]: c["elite"] for cs in catalog.values() for c in cs}))
        if session:
            out["dungeon"] = unit_weight(session["rows"], level, session["base"], behind)
    return out


def shapes_by_band(weighted, level, every=False, every_pull=None):
    """{band: (fight, [shape])} from the complete pulls whose recorded kills replay exactly (enemy_health), as
    the planner samples them. With `every`, each pull is a shape instead of the 24-shape sample."""
    selected = [(w, dict(r, roster=r["enemies"])) for w, r in weighted if eh.complete(r) and eh.reproducible(r)]
    out = {}
    for band in rc.BANDS:
        rows = [(w, r) for w, r in selected if rc.band_of(r) == band]
        if not rows:
            continue
        summary = rc.summarize([(max(w, rc.MIN_WEIGHT), r) for w, r in rows] if every else rows, level,
                               every_pull).get(band)
        fight = summary["fight"] if summary else None
        if every:
            start = summary["start"] if summary else 1.0
            shapes = [rc.pull_shape(r, start) for _, r in rows]
        else:
            shapes = summary["shapes"] if summary else []
        if shapes and fight and None not in fight.values():
            out[band] = (fight, shapes)
    return out


# ----- playing shapes -----

_JOB = {}


def _case(setup, fight, shape, healer):
    fight = dict(fight, MOB_ARMOR=af.mob_armor(fight["MOB_LVL"]))
    sheet, enc, start = eh.dynamic_case(setup, fight, shape)
    if healer:
        enc = replace(enc, healer=healer)
    return sheet, enc, start


def _measures(results, sheet, start, enc=None):
    """Means over the runs. `healer` is the share of the group healer's mana pool spent on the player (pull_sim's
    healer_mana), None without the healer."""
    out = st.measures(results, sheet.char["HP"])
    out["spent"] = start.mana - out.pop("mana_end")
    out["healer"] = (statistics.fmean(r.healing.get("healer_mana", 0.0) for r in results)
                     if enc is not None and enc.healer is not None else None)
    return {k: out[k] for k in (*MEASURES, "died")}


def play_shape(task):
    """Measures of one shape: the advice, each candidate order, and each stat step under the advice. Every way
    of playing uses the same seeds, so differences between them are paired."""
    band, fight, shape, seed = task
    setup, orders, healer, runs, steps = (_JOB[k] for k in ("setup", "orders", "healer", "runs", "steps"))
    sheet, enc, start = _case(setup, fight, shape, healer)
    out = dict(band=band, mobs=len(enc.mobs))
    try:
        auto = st.Auto(policies_for(orders, sheet, enc), LOW_HEALTH, SAVE_SHARE)
        results = ps.simulate(sheet, enc, start, auto, runs=runs, seed=seed)
        out["advice"] = _measures(results, sheet, start, enc)
        trash = st.band_of_count(len(enc.mobs))
        out["orders"] = {}
        for label, (order, reserve) in candidates(orders[trash], sheet.spells):
            policy = st.priority(order, reserve, sheet.spells)
            out["orders"][label] = _measures(ps.simulate(sheet, enc, start, policy, runs=runs, seed=seed), sheet, start,
                                             enc)
        out["stats"] = {}
        for name, (delta, step) in steps.items():
            changed = gc.changed(sheet, delta, step)
            ch_sheet, ch_enc, ch_start = _case(changed, fight, shape, healer)
            ch_auto = st.Auto(policies_for(orders, ch_sheet, ch_enc), LOW_HEALTH, SAVE_SHARE)
            res = ps.simulate(ch_sheet, ch_enc, ch_start, ch_auto, runs=runs, seed=seed)
            out["stats"][name] = dict(_measures(res, ch_sheet, ch_start, ch_enc), hp=ch_sheet.char["HP"])
        out["hp"] = sheet.char["HP"]
    except ValueError as error:          # an enemy the shape cannot kill within the time limit
        out["error"] = str(error)
    return out


def candidates(band_orders, spells):
    """(label, (order, reserve)) for the band's Threat order, its variants and its other objectives' orders."""
    seen, out = set(), []
    threat, reserve = band_orders["threat"]
    for i, (order, keep) in enumerate(live_encounters.variants(tuple(threat), reserve, spells)):
        key = (tuple(n for n in order if n in spells), keep)
        if key not in seen:
            seen.add(key)
            out.append(("Threat" if i == 0 else " > ".join(order) + (" (reserve)" if keep else ""), (order, keep)))
    for name in ("sustain", "survival"):
        if name in band_orders:
            order, keep = band_orders[name]
            key = (tuple(n for n in order if n in spells), keep)
            if key not in seen:
                seen.add(key)
                out.append((name.capitalize(), (order, keep)))
    return out


def play(setup, orders, healer, runs, by_band, steps, jobs=1, seed=0):
    """Measures of every shape of every band (play_shape). Worker processes need fork: the setup holds closures
    (ability_formulas.formula_table) that a fresh process cannot unpickle, so Windows plays the shapes in turn."""
    _JOB.update(setup=setup, orders=orders, healer=healer, runs=runs, steps=steps)
    tasks = [(band, fight, shape, seed + 1000 * i) for band, (fight, shapes) in by_band.items()
             for i, shape in enumerate(shapes)]
    if jobs > 1 and os.name == "posix":
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            return pool.map(play_shape, tasks, chunksize=1)
    return [play_shape(t) for t in tasks]


# ----- the run as logged -----

def log_row_for(orders, runs, keep):
    """A row_for for log_sheet_replays.log_rows: the log's values, the replay with the casts made and with the
    advice. Appends (start, setup) of each pull to `keep`."""
    def row_for(trace, setup, encounter, start, casts, _runs, seed, *, zone, log, index, when, level, regen,
                low=None):
        keep.append((when, setup))
        obs = replay_validation.observed(trace, setup)
        spells = setup.spells
        fixed = [c for c in casts if c[1] not in replay.MODELED and (spells[c[1]].family or c[1]) != ps.GROUND]
        recorded = ps.simulate(setup, encounter, start, casts=casts, runs=runs, seed=seed)
        auto = st.Auto(policies_for(orders, setup, encounter), LOW_HEALTH, SAVE_SHARE)
        advice = ps.simulate(setup, encounter, start, auto, casts=fixed, runs=runs, seed=seed)
        logged = dict(threat=replay_validation.observed_threat(obs, setup), dealt=sum(obs["damage"].values()),
                      taken=obs["melee"] + obs["other"], lowest=low,
                      spent=start.mana - obs["mana_end"] if obs["mana_end"] is not None else None)
        return dict(zone=zone, log=log, index=index, start=when, level=level, mobs=len(encounter.mobs),
                    grouped=bool(trace.get("party_heals")) or any(m.rival is not None for m in encounter.mobs),
                    log_values=logged, recorded=_measures(recorded, setup, start, encounter),
                    advice=_measures(advice, setup, start, encounter))
    return row_for


def run_rows(log, zones, sessions, scan, template, orders, runs, jobs, catalog, sources=None):
    """Rows for each dungeon of one combat log. `sources` limits the predictions played (default: all three)."""
    import log_sheet_replays as lsr
    key = ep.session_key(Path(log).name)
    kinds = kinds_before(scan, key)
    prior = earlier(sessions, key, kinds)
    own = sessions.get(key, {}).get("rows", [])
    out = []
    for zone in sorted(zones):
        rows = [r for r in own if r.get("zone") == zone]
        if not rows:
            continue
        keep = []
        replayed = lsr.log_rows(template, log, {zone}, sessions, runs, row_for=log_row_for(orders, runs, keep))
        if not replayed:
            continue
        by_start = {r["start"]: r for r in rows}
        for r in replayed:
            history_row = by_start.get(r["start"])
            r["band"] = rc.band_of(history_row) if history_row else None
            r["seconds"] = history_row["seconds"] if history_row else r["recorded"]["seconds"]
            r["log_values"]["seconds"] = r["seconds"]
        setup = min(keep, key=lambda k: k[0])[1]
        level = setup.char["LEVEL"]
        # The healer as the evidence before the run knew it: a spell it learned during the run (Prayer of Mending
        # in Maraudon) is left out of the predictions, and is in the log's replays from the pull it appeared.
        grouped = sum(r["grouped"] for r in replayed) * 2 > len(replayed)
        healer = incoming_healing.healer_on(min(r["start"] for r in replayed)) if grouped else None
        steps = stat_steps(setup)
        shapes = {name: shapes_by_band(weighted, level, every_pull=name == "every" or None) for name, weighted in
                  predictions(prior, kinds, zone, level, catalog).items() if sources is None or name in sources}
        shapes["own pulls"] = shapes_by_band(unit_weight(rows, level, rc.zone_bases({key: {"rows": rows}}).get(zone),
                                                         rc.behind_pools(prior)), level, every=True)
        played = {name: play(setup, orders, healer, runs, by_band, steps, jobs) for name, by_band in shapes.items()}
        # The same pulls with other dice: how far apart two simulations of one run fall by chance alone.
        played[RESEED] = play(setup, orders, healer, runs, shapes["own pulls"], steps, jobs, seed=RESEED_SEED)
        out.append(dict(zone=zone, session=key, log=Path(log).name, level=level, healer=grouped,
                        prior_sessions=len(prior), first_visit=not any(r.get("zone") == zone for s in prior.values()
                                                                        for r in s["rows"]),
                        pulls=replayed, history_pulls=len(rows), sources=played))
    return out


def stat_steps(setup):
    import forever_prot_weights_model as model
    return {name: (delta, step * STAT_SCALE)
            for name, (delta, step) in model.stat_steps(setup.char, {}, setup.talents, setup.values).items()
            if name in STATS}


# ----- report -----

def band_totals(shapes, way="advice"):
    """{band: {measure: value}} from played shapes: rates per second of combat, the rest means per pull."""
    out = {}
    for band in rc.BANDS:
        rows = [s[way] for s in shapes if s["band"] == band and way in s]
        if rows:
            out[band] = totals(rows)
    return out


def totals(rows):
    seconds = sum(r["seconds"] for r in rows)
    out = dict(pulls=len(rows), seconds=seconds / len(rows))
    for m in RATES:
        out[m] = sum(r[m] for r in rows) / seconds if seconds else None
    for m in PER_PULL:
        values = [r[m] for r in rows if r.get(m) is not None]
        out[m] = statistics.fmean(values) if values else None
    return out


def logged_totals(pulls, way):
    """{band: totals} of the log's replayed pulls: `way` is log_values, recorded or advice."""
    out = {}
    for band in rc.BANDS:
        rows = [dict(p[way], seconds=p["seconds"]) for p in pulls if p["band"] == band and p[way]]
        rows = [r for r in rows if all(r.get(m) is not None for m in ("threat", "dealt", "taken"))]
        if rows:
            out[band] = totals(rows)
    return out


def relative(a, b):
    return None if a is None or b in (None, 0) else a / b - 1


def pick(orders):
    """The order the owner's objective picks among {label: measures}: highest lowest health, then least damage
    taken, then most threat, each difference counted only past TOLERANCE (taken relative)."""
    best = None
    for label, m in orders.items():
        if best is None:
            best = label
            continue
        b = orders[best]
        if m["lowest"] is not None and b["lowest"] is not None and abs(m["lowest"] - b["lowest"]) > TOLERANCE["lowest"]:
            best = label if m["lowest"] > b["lowest"] else best
        elif abs(m["taken"] - b["taken"]) > TOLERANCE["taken"] * max(b["taken"], 1):
            best = label if m["taken"] < b["taken"] else best
        elif m["threat"] > b["threat"]:
            best = label
    return best


def order_totals(shapes, band):
    rows = [s for s in shapes if s["band"] == band and "orders" in s]
    labels = set.intersection(*(set(s["orders"]) for s in rows)) if rows else set()
    return {label: totals([s["orders"][label] for s in rows]) for label in sorted(labels)}


def stat_effects(shapes, band):
    """{stat: (survival, survival by damage, threat)} for one band. Survival is 100 x ln of the ratio of health
    missing at the lowest point, scaled by maximum health, as gear_comparison.compare with a healer; survival by
    damage the same with all damage taken in place of health missing; threat the % change per second."""
    rows = [s for s in shapes if s["band"] == band and "stats" in s]
    if not rows:
        return {}
    base = totals([s["advice"] for s in rows])
    missing = sum(s["hp"] * (1 - s["advice"]["lowest"]) for s in rows if s["advice"]["lowest"] is not None)
    taken = sum(s["advice"]["taken"] for s in rows)
    out = {}
    for name in rows[0]["stats"]:
        changed = [s["stats"][name] for s in rows]
        t = totals(changed)
        miss = sum(c["hp"] * (1 - c["lowest"]) for c in changed if c["lowest"] is not None)
        hp = statistics.fmean(c["hp"] for c in changed) / statistics.fmean(s["hp"] for s in rows)
        survival = 100 * math.log(hp * missing / miss) if missing > 0 and miss > 0 else None
        hit = sum(c["taken"] for c in changed)
        by_damage = 100 * math.log(hp * taken / hit) if taken > 0 and hit > 0 else None
        out[name] = (survival, by_damage, 100 * (t["threat"] / base["threat"] - 1) if base["threat"] else None)
    return out


def rank_agreement(a, b):
    """Spearman's rank correlation of two {name: value} over their common names, or None."""
    names = [n for n in a if n in b and a[n] is not None and b[n] is not None]
    if len(names) < 3:
        return None

    def ranks(d):
        order = sorted(names, key=lambda n: d[n])
        return {n: i for i, n in enumerate(order)}
    ra, rb = ranks(a), ranks(b)
    n = len(names)
    return 1 - 6 * sum((ra[x] - rb[x]) ** 2 for x in names) / (n * (n * n - 1))


def fmt(value, kind):
    if value is None:
        return "-"
    if kind == "share":
        return f"{value:.1%}"
    if kind == "pct":
        return f"{value:+.1%}"
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.1f}"


def report(runs):
    """Markdown report of the held-out runs: for each run, the prediction error of each source against the run's own
    pulls and against the log per band and measure, its rankings, then the summary of errors over all runs."""
    lines = ["# Held-out run predictions", "",
             "Each run predicted from the sessions before it (pipeline/holdout_runs.py). Predicted against the run's "
             "own pulls played the same way (projection error), and against the log.", ""]
    errors = {}            # (source, band, measure) -> [relative error against own pulls]
    log_errors = {}        # (source, band, measure) -> [relative error against the log]
    for run in runs:
        head = (f"## {run['zone']}, {run['session'][:10]} (level {run['level']}, "
                f"{'first visit' if run['first_visit'] else 'seen before'}, {run['prior_sessions']} earlier sessions)")
        lines += [head, ""]
        own = band_totals(run["sources"]["own pulls"])
        logged = logged_totals(run["pulls"], "log_values")
        recorded = logged_totals(run["pulls"], "recorded")
        advice = logged_totals(run["pulls"], "advice")
        n_log = {b: sum(p["band"] == b for p in run["pulls"]) for b in rc.BANDS}
        lines += ["| Band | Measure | Log | Replay, your casts | Replay, advice | Own pulls, advice | "
                  + " | ".join(s.capitalize() if s == RESEED else f"{s.capitalize()} prediction"
                              for s in run["sources"] if s != "own pulls") + " |",
                  "|---|---|---:|---:|---:|---:|" + "---:|" * (len(run["sources"]) - 1)]
        for band in rc.BANDS:
            if band not in own:
                continue
            for m in MEASURES:
                kind = "share" if m == "lowest" else "num"
                cells = [fmt(t.get(band, {}).get(m), kind) for t in (logged, recorded, advice, own)]
                for source, shapes in run["sources"].items():
                    if source == "own pulls":
                        continue
                    pred = band_totals(shapes).get(band, {}).get(m)
                    err = relative(pred, own[band][m]) if m != "lowest" else (
                        None if pred is None or own[band][m] is None else pred - own[band][m])
                    cells.append(f"{fmt(pred, kind)} ({fmt(err, 'pct')})" if pred is not None else "-")
                    if err is not None and own[band]["pulls"] >= MIN_PULLS:
                        errors.setdefault((source, band, m), []).append((err, own[band]["pulls"]))
                    lerr = (relative(pred, logged.get(band, {}).get(m)) if m != "lowest" else
                            None if pred is None or logged.get(band, {}).get(m) is None
                            else pred - logged[band][m])
                    if lerr is not None and own[band]["pulls"] >= MIN_PULLS:
                        log_errors.setdefault((source, band, m), []).append((lerr, own[band]["pulls"]))
                label = f"{band} ({n_log[band]} log, {own[band]['pulls']} own)" if m == MEASURES[0] else ""
                lines.append(f"| {label} | {LABELS[m]} | " + " | ".join(cells) + " |")
        lines += ["", "Lowest health differences are in points of maximum health; the rest relative.", ""]
        lines += rankings(run)
    lines += summary_lines(errors, "Prediction against the run's own pulls (same simulator, same advice)")
    lines += summary_lines(log_errors, "Prediction against the log")
    return "\n".join(lines) + "\n"


def rankings(run):
    """Order picks and stat values per band: the run's own pulls against each prediction."""
    lines = ["| Band | Source | Order picked | Stat rank correlation with own pulls (survival, by damage, threat) |",
             "|---|---|---|---|"]
    own = run["sources"]["own pulls"]
    stat_rows = []
    for band in rc.BANDS:
        own_orders = order_totals(own, band)
        if not own_orders:
            continue
        own_pick = pick(own_orders)
        own_stats = stat_effects(own, band)
        lines.append(f"| {band} | own pulls | {own_pick} | - |")
        for source, shapes in run["sources"].items():
            if source == "own pulls":
                continue
            orders = order_totals(shapes, band)
            if not orders:
                continue
            stats = stat_effects(shapes, band)
            agree = [rank_agreement({k: v[i] for k, v in stats.items()}, {k: v[i] for k, v in own_stats.items()})
                     for i in range(3)]
            chosen = pick(orders)
            lines.append(f"| {band} | {source} | {chosen}{' (same)' if chosen == own_pick else ''} | "
                         + ", ".join(f"{a:.2f}" if a is not None else "-" for a in agree) + " |")
            for name, value in stats.items():
                if name in own_stats:
                    stat_rows.append((band, name, source, own_stats[name], value))
    lines += ["", f"Stat steps ({STAT_SCALE} x forever_prot_weights_model.stat_steps): survival is 100 x ln of the "
              "health missing at the lowest point, scaled by maximum health; by damage the same with all damage "
              "taken; threat the change per second in %.", "",
              "| Band | Stat | Own pulls | " + " | ".join(s for s in run["sources"] if s != "own pulls") + " |",
              "|---|---|---|" + "---|" * (len(run["sources"]) - 1)]
    sources = [s for s in run["sources"] if s != "own pulls"]
    seen = {}
    for band, name, source, own_value, value in stat_rows:
        seen.setdefault((band, name), [own_value, {}])[1][source] = value
    for (band, name), (own_value, values) in seen.items():
        cells = [", ".join(fmt(v, "num") for v in values[s]) if s in values else "-" for s in sources]
        lines.append(f"| {band} | {name} | " + ", ".join(fmt(v, "num") for v in own_value) + " | "
                     + " | ".join(cells) + " |")
    return lines + [""]


def summary_lines(errors, title):
    """Per source and band over the runs with MIN_PULLS or more own pulls in the band, weighted by those pulls:
    the mean error (bias) and the mean absolute error, then the runs counted."""
    lines = [f"## {title}", "",
             f"Mean error / mean absolute error over the runs with {MIN_PULLS} or more own pulls in the band, "
             "weighted by those pulls, and the runs counted. Lowest health in points of maximum health, the rest "
             "relative.", "",
             "| Source | Band | " + " | ".join(LABELS[m] for m in MEASURES) + " |",
             "|---|---|" + "---:|" * len(MEASURES)]
    for source in PREDICTIONS:
        for band in rc.BANDS:
            cells = []
            for m in MEASURES:
                values = errors.get((source, band, m))
                if not values:
                    cells.append("-")
                    continue
                weight = sum(w for _, w in values)
                bias = sum(v * w for v, w in values) / weight
                mae = sum(abs(v) * w for v, w in values) / weight
                unit = " pts" if m == "lowest" else "%"
                cells.append(f"{bias * 100:+.1f} / {mae * 100:.1f}{unit} ({len(values)})")
            if any(c != "-" for c in cells):
                lines.append(f"| {source} | {band} | " + " | ".join(cells) + " |")
    return lines + [""]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", type=Path, help="A combat log whose dungeon runs are predicted")
    parser.add_argument("--zones", help="Comma-separated dungeons of the log (default: every one in the history)")
    parser.add_argument("--template", type=Path, help="An export whose snapshot is whole (log_sheet_replays)")
    parser.add_argument("--sv", type=Path, help="SavedVariables holding the template's snapshot")
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json")
    parser.add_argument("--scan", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/enemy-scan.json")
    parser.add_argument("--runs", type=int, default=20, help="Trials per pull and way of playing")
    parser.add_argument("--jobs", type=int, default=1, help="Worker processes (POSIX only)")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --log, the JSON file to write. Otherwise the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    args = parser.parse_args()
    if args.log:
        if not (args.template and args.rotation_data) or len(args.rows) != 1:
            parser.error("--log needs --template, --rotation-data and one --rows file")
        import log_sheet_replays as lsr
        consts = fpl_common.load_constants()
        guid = consts["character"]["guid"]
        archive = json.loads(args.history.read_text(encoding="utf-8"))
        if archive.get("guid") != guid:
            parser.error("the dungeon history belongs to another character")
        sessions = archive["sessions"]
        scan = json.loads(args.scan.read_text(encoding="utf-8"))
        data = model_modes.load_inputs(args.template)
        db = fpl_sv.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        key = ep.session_key(args.log.name)
        zones = set(args.zones.split(",")) if args.zones else {r["zone"] for r in sessions.get(key, {}).get("rows", [])
                                                                if r.get("zone")}
        rows = run_rows(args.log, zones, sessions, scan, lsr.Template(data, db, consts), load_orders(args.rotation_data),
                        args.runs, args.jobs, up.load_catalog(before=key))
        args.rows[0].write_text(json.dumps(dict(runs=args.runs, rows=rows)), encoding="utf-8")
        print(f"{len(rows)} runs written to {args.rows[0]}")
        return
    runs = sorted((r for path in args.rows for r in json.loads(path.read_text(encoding="utf-8"))["rows"]),
                  key=lambda r: (r["session"], r["zone"]))
    text = report(runs)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
