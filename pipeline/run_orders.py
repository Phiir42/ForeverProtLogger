"""Advice orders compared over whole recorded dungeon runs, with mana, cooldowns and Forbearance carried from pull
to pull (carried_runs), instead of one pull at a time.

The one-pull comparison (live_encounters.refine) opens every pull at its recorded mana, which you reached with
your own casts, and prices the mana an order spends at a fixed threat per mana. The advice spends more mana than
you do, so in a carried run its later pulls open lower and it casts less (docs/validation/2026-12-16.md, "Whole
dungeon runs"). Here an order's mana cost is paid where it falls: in the pulls after it.

Each band's candidates are the installed order and its neighbours (live_encounters.variants: Holy Shield moved,
Consecration or Holy Strike removed or added, the Holy Shield mana reserve switched). A candidate replaces the
band's orders for every objective (threat, speed, sustain; survival keeps the reserve as the addon does) and the
other bands keep the installed ones. Boss pulls play the installed boss order (RotationData's "Single boss"
profile) as a band of their own. Every run is played `--runs` times with the same dice for every candidate, under
the addon's Auto switch and emergency ladder (as whole_runs.make_policy), each run weighted by its level as the
history is (rotation_cumulative.LEVEL_SCALE).

The objective is the owner's: survival first, as one cost in the group healer's mana per pull
(live_encounters.survival_costs: the healer's mana, your lowest health and the rest of the group's damage), then
threat, then damage. A pull without a modeled healer counts its damage taken at TAKEN_RATE of the pool instead of
the healer's mana. A candidate replaces the installed order when, over paired trials, its survival cost is lower by
more than two standard errors, or its survival cost is not higher by more than two and its threat is higher by more
than two (live_encounters.recorded_tiebreak's rule). Mana needs no price: what an order spends shows in the threat
and survival of the pulls after it.

Held out: the runs are split into two halves by date. A change is shown only when the candidate wins on both halves
separately and on all runs together, so each half validates the pick made on the other.

Runs come from the dungeon history's sessions whose character was at most MAX_LEVELS_BELOW levels below the template's
and whose enemies were within rotation_cumulative.LEVEL_GAP levels of it. With --auto the PC refresh plays the logs of
those sessions against the installed RotationData.lua and writes the picks to inputs/auto/run-orders.json, which
carried_runs.whole_run_picks reads: a band whose installed order is the pick's base plays the pick in the next
build (live_encounters.refine), so the in-game order is the whole-run choice. The file keeps a key of everything the
comparison read; an unchanged key skips the comparison.
"""
import argparse
import hashlib
import json
import math
import multiprocessing
import os
import sys
from pathlib import Path

import _paths  # noqa: F401
import live_encounters as le
import replay_experiment as rx
import switch_trials as st
import carried_runs as wr
from advice_trials import LOW_HEALTH, SAVE_SHARE
from pull_bands import ABOVE, LEVEL_SCALE
from rotation_cumulative import LEVEL_GAP

ps = wr.ps
BOSS = "Single boss"
KEYS = (*rx.BANDS, BOSS)
# Runs of a character more than this many levels below the template's are left out: their weight
# exp(-12 / LEVEL_SCALE) = 0.22 at the limit, and each log takes about a minute to read and play (a judgement).
MAX_LEVELS_BELOW = 12
# Trials per run and candidate on the PC. Twenty gave paired standard errors of 0.1 to 0.2 healer pools on nine
# runs (docs/validation/2026-12-16.md, "Advice orders over whole runs").
RUNS = 20
ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "inputs" / "auto"


def installed(path):
    """{band or BOSS: {objective: (order, reserve)}} from a RotationData.lua: rx.load_orders plus the boss profile."""
    from slpp import slpp as lua
    out = rx.load_orders(path)
    text = Path(path).read_text(encoding="utf-8")
    data = lua.decode(text[text.index("{"):])
    plans = (data.get("plans") or {}).get(BOSS)
    profile = next((p for p in data["profiles"] if p.get("label") == BOSS), None)
    if profile and plans:
        out[BOSS] = dict(threat=(tuple(profile["priority"]), bool(profile.get("reserve_shield"))),
                         **{k: (tuple(plans[k]["priority"]), k == "survival")
                            for k in ("speed", "sustain", "survival") if k in plans})
    return out


def with_order(orders, key, order, reserve):
    """The orders with band `key` playing (order, reserve) for threat, speed and sustain, and the order with the
    Holy Shield reserve for survival (Rotation.lua sets reserve_shield on the Survival variant)."""
    keep = reserve or (ps.GROUND in order and ps.SHIELD in order)
    return dict(orders, **{key: dict(threat=(order, reserve), speed=(order, reserve), sustain=(order, reserve),
                                     survival=(order, keep))})


def candidates(orders, spells):
    """[(label, band, (order, reserve))]: the installed order of each band first, then its variants."""
    out = []
    for key in KEYS:
        if key not in orders:
            continue
        order, reserve = orders[key]["threat"]
        seen = set()
        for variant in le.variants(tuple(order), reserve, spells):
            if variant in seen:
                continue
            seen.add(variant)
            out.append((key, variant))
    return out


def policy(pull, setup, orders):
    """whole_runs.make_policy's Auto switch and emergency ladder, with boss pulls on the boss order."""
    key = BOSS if pull.boss and BOSS in orders else st.band_of_count(len(pull.encounter.mobs))
    spells = setup.spells
    plans = {k: st.priority(order, reserve, spells) for k, (order, reserve) in orders[key].items()}
    order, reserve = orders[key]["sustain"]
    ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
    plans["sustain_single"] = st.priority([n for n in order if n not in ground], reserve, spells)
    return wr.Ladder(st.Auto(plans, LOW_HEALTH, SAVE_SHARE), wr.LADDER)


def pull_cost(result, pull):
    """The pull's survival cost in shares of the healer's pool (live_encounters.survival_costs), or for a pull
    without a modeled healer TAKEN_RATE per maximum health of damage taken plus the lowest-health term."""
    hp = pull.setup.char["HP"]
    costs = le.survival_costs([result], pull.encounter, hp)
    if costs is not None:
        return costs[0]
    taken = result.taken["melee"] + result.taken["other"]
    low = 1.0 if result.health_min is None else max(0.0, result.health_min) / hp
    return le.TAKEN_RATE * taken / hp + le.LOWEST_RATE * (1 - low)


def play(run, orders, trials, seed, outside, carried=True):
    """Per trial, the run's totals with mana, cooldowns and Forbearance carried: survival cost, threat, damage dealt
    and taken, deaths, the lowest health share, seconds and the mana the last pull left. carried=False opens every
    pull at its recorded mana with every cooldown ready, as the one-pull comparison does."""
    out = []
    for k in range(trials):
        carry, total = None, dict(survival=0.0, threat=0.0, dealt=0.0, taken=0.0, deaths=0, lowest=1.0,
                                  seconds=0.0, opening=0.0)
        for i, pull in enumerate(run):
            start = pull.start if carry is None or not carried else wr.opening(pull, pull.start, carry, outside)
            sim = ps.Pull(pull.setup, pull.encounter, start, policy(pull, pull.setup, orders), pull.casts,
                          seed + k * len(run) + i)
            result = sim.run()
            carry = wr.after(pull, sim, result)
            hp = pull.setup.char["HP"]
            total["survival"] += pull_cost(result, pull)
            total["threat"] += result.threat
            total["dealt"] += sum(result.damage_by_source.values())
            total["taken"] += result.taken["melee"] + result.taken["other"]
            total["deaths"] += result.died_at is not None
            if result.health_min is not None:
                total["lowest"] = min(total["lowest"], max(0.0, result.health_min) / hp)
            total["seconds"] += result.seconds
            total["opening"] += start.mana / len(run)
        total["mana_left"] = carry.mana if carried else None
        out.append(total)
    return out


def log_runs(template, path, sessions, zones=None):
    """[(run, outside mana (carried_runs.fit_outside))] for every dungeon run of one combat log
    (whole_runs.log_runs without playing)."""
    import recorded_encounters as lsr
    history = [r for s in sessions.values() for r in s["rows"]]
    zones = zones or {r["zone"] for r in history if r.get("zone")}
    keep = []
    lsr.log_rows(template, path, zones, sessions, 1, row_for=wr.collector(history, keep))
    if not keep:
        return []
    wr.attach_between(keep, wr.own_mana(path, template.consts["character"]["guid"]))
    return [(run, wr.fit_outside(run, wr.gap_check(run))) for run in wr.split_runs(keep)]


def near(run, level):
    """True for a run whose character was at most MAX_LEVELS_BELOW below `level` and whose median enemy was within
    LEVEL_GAP + ABOVE of the character (rotation_cumulative.weigh's rule for an over-levelled run)."""
    levels = sorted(p.setup.char["LEVEL"] for p in run)
    mobs = sorted(m.level for p in run for m in p.encounter.mobs if m.level)
    own = levels[len(levels) // 2]
    return own >= level - MAX_LEVELS_BELOW and (not mobs or mobs[len(mobs) // 2] + ABOVE + LEVEL_GAP >= own)


def log_job(args):
    """One worker: every run of one log played with every candidate. Returns plain rows."""
    template_path, sv, history_path, log, rotation_data, trials, seed, zones, fresh, level = args
    import recorded_encounters as lsr
    consts, data, db = rx.load_export(Path(template_path), Path(sv) if sv else None)
    sessions = rx.history(Path(history_path), consts)
    orders = installed(rotation_data)
    template = lsr.Template(data, db, consts)
    rows = []
    for run, outside in log_runs(template, Path(log), sessions, zones):
        if level is not None and not near(run, level):
            continue
        spells = {n for p in run for n in p.setup.spells}
        played, single = {}, {}
        for key, (order, reserve) in candidates(orders, {n: None for n in spells}):
            label = json.dumps([key, list(order), reserve])
            if label in played:
                continue
            chosen = with_order(orders, key, order, reserve)
            played[label] = play(run, chosen, trials, seed, outside)
            if fresh:
                single[label] = play(run, chosen, trials, seed, outside, carried=False)
        levels = [p.setup.char["LEVEL"] for p in run]
        rows.append(dict(log=Path(log).name, zone=run[0].zone, start=run[0].stamp, pulls=len(run),
                         bosses=sum(1 for p in run if p.boss), level=max(set(levels), key=levels.count),
                         bands={k: sum(1 for p in run if (BOSS if p.boss and BOSS in orders
                                                          else st.band_of_count(len(p.encounter.mobs))) == k)
                                for k in KEYS},
                         outside=list(outside), played=played, **({"fresh": single} if fresh else {})))
    return rows


# ----- choice -----

def weights(rows, level):
    """Each run's level weight, exp(-(level - run level) / LEVEL_SCALE), as rotation_cumulative.weigh."""
    return [math.exp(-max(0, level - r["level"]) / LEVEL_SCALE) for r in rows]


def paired(rows, w, label, base, field):
    """Mean and standard error of the weighted run total of `field`, candidate `label` less `base`, over trials."""
    n = len(rows[0]["played"][base])
    diffs = []
    for k in range(n):
        diffs.append(sum(wt * (r["played"][label][k][field] - r["played"][base][k][field])
                         for r, wt in zip(rows, w)))
    mean = sum(diffs) / n
    se = (sum((d - mean) ** 2 for d in diffs) / (n - 1) / n) ** 0.5 if n > 1 else 0.0
    return mean, se


def total(rows, w, label, field):
    n = len(rows[0]["played"][label])
    return sum(wt * sum(t[field] for t in r["played"][label]) / n for r, wt in zip(rows, w))


def verdict(rows, w, label, base):
    """(better, survival change, its se, threat change, its se) for `label` against `base` on these rows."""
    cost, cost_se = paired(rows, w, label, base, "survival")
    gain, gain_se = paired(rows, w, label, base, "threat")
    better = cost < -2 * cost_se or (cost <= 2 * cost_se and gain > 2 * gain_se and gain > 0)
    return better, cost, cost_se, gain, gain_se


def halves(rows):
    """The runs split by date into an earlier and a later half."""
    ordered = sorted(rows, key=lambda r: r["start"])
    mid = len(ordered) // 2
    return ordered[:mid], ordered[mid:]


def choose(rows, level):
    """{band: dict(base, pick, rows)}: per band the installed order and the candidate that wins on all runs and on
    both halves (the best on all runs by survival, then threat), else the installed order."""
    labels = sorted({label for r in rows for label in r["played"]})
    out = {}
    for key in KEYS:
        used = [r for r in rows if r["bands"].get(key)]
        # Every run plays the installed order first; a candidate counts only where every run played it.
        mine = [label for label in labels if json.loads(label)[0] == key and all(label in r["played"] for r in used)]
        if not used or not mine:
            continue
        base = next(label for label in used[0]["played"] if json.loads(label)[0] == key)
        parts = [used, *halves(used)]
        table = []
        for label in mine:
            if label == base:
                continue
            results = [verdict(part, weights(part, level), label, base) for part in parts if part]
            table.append(dict(label=label, all=results[0], halves=results[1:],
                              wins=all(r[0] for r in results)))
        winners = [t for t in table if t["wins"]]
        pick = min(winners, key=lambda t: (t["all"][1], -t["all"][3]))["label"] if winners else base
        out[key] = dict(base=base, pick=pick, table=table, runs=len(used),
                        pulls=sum(r["bands"][key] for r in used))
    return out


def describe(label):
    key, order, reserve = json.loads(label)
    return " > ".join(order) + (" (Holy Shield mana kept)" if reserve else "")


def report(rows, level, fresh=False):
    """The comparison, band by band, in the order the abilities are cast. fresh: the rows also hold the candidates
    played one pull at a time ("fresh"), shown as a control."""
    w = weights(rows, level)
    lines = ["# Advice orders over whole runs", "",
             f"{len(rows)} runs, {sum(r['pulls'] for r in rows)} pulls, "
             f"{len(next(iter(rows[0]['played'].values())))} trials each, weighted to level {level} by "
             f"exp(-levels below / {LEVEL_SCALE}). Survival is the runs' cost in the healer's mana, in pools; "
             "threat and damage taken are the runs' totals. Each change is against the installed order, in percent "
             "of its total, ± two paired standard errors; deaths are per run set. Halves are the earlier and later "
             "runs by date.", ""]
    lines += ["| Run | Level | Pulls | Bosses | Weight |", "|---|---:|---:|---:|---:|"]
    for r, wt in zip(rows, w):
        lines.append(f"| {r['zone']} {r['start'][:16]} | {r['level']} | {r['pulls']} | {r['bosses']} | {wt:.2f} |")
    ways = [("carried", rows)] + ([("one pull at a time", [dict(r, played=r["fresh"]) for r in rows])]
                                  if fresh else [])
    chosen = {name: choose(rr, level) for name, rr in ways}
    for key, c in chosen["carried"].items():
        lines += ["", f"## {key}: {c['pulls']} pulls in {c['runs']} runs", "",
                  f"Installed: {describe(c['base'])}.",
                  f"Pick: {describe(c['pick'])}." if c["pick"] != c["base"] else "Pick: the installed order."]
        if fresh:
            other = chosen["one pull at a time"].get(key)
            if other:
                lines.append("One pull at a time the pick would be "
                             + (f"{describe(other['pick'])}." if other["pick"] != other["base"]
                                else "the installed order."))
        for name, rr in ways:
            part = [r for r in rr if r["bands"].get(key)]
            pw = weights(part, level)
            base = {f: total(part, pw, c["base"], f) for f in ("survival", "threat", "taken", "deaths")}
            lines += ["", f"{name.capitalize()}: the installed order's survival cost {base['survival']:.1f} pools, "
                          f"threat {base['threat']:,.0f}, damage taken {base['taken']:,.0f}.", "",
                      "| Candidate | Survival | Threat | Damage taken | Deaths | Earlier half, survival / threat "
                      "| Later half, survival / threat | Wins |", "|---|---:|---:|---:|---:|---|---|---|"]
            for t in choose(rr, level)[key]["table"]:
                label = t["label"]
                _, cost, cost_se, gain, gain_se = t["all"]
                taken, taken_se = paired(part, pw, label, c["base"], "taken")
                deaths = total(part, pw, label, "deaths") - base["deaths"]

                def pct(v, se, tot):
                    return f"{100 * v / tot:+.2f}% ± {200 * se / tot:.2f}" if tot else "-"
                halves_text = [f"{100 * h[1] / base['survival']:+.2f}% / {100 * h[3] / base['threat']:+.2f}%"
                               for h in t["halves"]]
                lines.append(f"| {describe(label)} | {pct(cost, cost_se, base['survival'])} "
                             f"| {pct(gain, gain_se, base['threat'])} | {pct(taken, taken_se, base['taken'])} "
                             f"| {deaths:+.2f} | {' | '.join(halves_text)} | {'yes' if t['wins'] else 'no'} |")
    return "\n".join(lines)


def play_logs(template, sv, history, logs, rotation_data, runs, zones=None, fresh=False, level=None, workers=None):
    """The rows of every run in `logs`, one worker process per log."""
    jobs = [(str(template), str(sv) if sv else None, str(history), str(log), str(rotation_data), runs, 0, zones,
             fresh, level) for log in logs]
    workers = workers or max(1, min(len(jobs), (os.cpu_count() or 2) - 1))
    if workers == 1:
        return [r for job in jobs for r in log_job(job)]
    with multiprocessing.Pool(min(workers, len(jobs))) as pool:
        return [r for part in pool.map(log_job, jobs) for r in part]


def picks(rows, level):
    """The RUN_ORDERS file's bands: {band: dict(base, pick, runs, pulls)} with orders as [order, reserve]."""
    out = {}
    for key, c in choose(rows, level).items():
        _, base, base_reserve = json.loads(c["base"])
        _, pick, pick_reserve = json.loads(c["pick"])
        out[key] = dict(base=[base, base_reserve], pick=[pick, pick_reserve], runs=c["runs"], pulls=c["pulls"])
    return out


def digest(paths, extra):
    """A key of the files' contents (logs by size and modification time) and `extra`."""
    h = hashlib.sha256(json.dumps(extra, sort_keys=True).encode())
    for path in paths:
        path = Path(path)
        if path.suffix == ".txt":
            st = path.stat()
            h.update(f"{path.name}:{st.st_size}:{st.st_mtime_ns}".encode())
        else:
            h.update(path.read_bytes())
    return h.hexdigest()


def code_files():
    """The modules the comparison runs: everything under pipeline/, model/ and config/."""
    return sorted(p for d in ("pipeline", "model", "config") for p in (ROOT / d).rglob("*")
                  if p.is_file() and p.suffix in (".py", ".yaml", ".json", ".txt") and "__pycache__" not in p.parts)


def auto(work=WORK, runs=RUNS, workers=None, sv=None):
    """The PC refresh's step: compare the installed orders' neighbours over the near runs in the history and write
    work/RUN_ORDERS and work/run-orders.md, unless the key of what it would read is unchanged. Returns a status
    line."""
    import fpl_common
    import fpl_sv
    import run_predictions as rp
    consts = fpl_common.load_constants()
    sv = Path(sv or work / "save-copy" / "ForeverProtLogger.lua")
    db = fpl_sv.load_sv(sv)
    tmpl, template = rp.template(consts, db, work)
    level = tmpl.base.char["LEVEL"]
    history, rotation = work / "dungeon-history.json", work / "RotationData.lua"
    sessions = rx.history(history, consts)
    lowest = level - MAX_LEVELS_BELOW - ABOVE - LEVEL_GAP
    logs = [rp.log_for(consts, key) for key, session in sorted(sessions.items())
            if any((r.get("level") or 0) >= lowest for r in session["rows"])]
    logs = [log for log in logs if log is not None]
    if not logs:
        return "No near dungeon run in the history."
    target = work / wr.RUN_ORDERS
    # The key holds the installed orders and the template's level and spells, not the files: each save writes a new
    # export and each build a new RotationData.lua, and neither changes the comparison unless these change.
    orders = {k: {o: [list(v[0]), v[1]] for o, v in plans.items()} for k, plans in installed(rotation).items()}
    key = digest([*code_files(), history, *logs], dict(runs=runs, level=level, orders=orders,
                                                       spells=sorted(tmpl.base.spells)))
    try:
        if json.loads(target.read_text(encoding="utf-8")).get("key") == key:
            return "Whole-run orders unchanged."
    except (OSError, ValueError):
        pass
    rows = play_logs(template, sv, history, logs, rotation, runs, level=level, workers=workers)
    if not rows:
        return "No near dungeon run could be replayed."
    from generated import write_atomic
    write_atomic(work / "run-orders.md", report(rows, level) + "\n")
    write_atomic(target, json.dumps(dict(key=key, level=level, runs=len(rows), trials=runs,
                                         logs=[Path(log).name for log in logs], bands=picks(rows, level)),
                                    indent=1) + "\n")
    changed = [k for k, v in picks(rows, level).items() if v["pick"] != v["base"]]
    return f"Whole-run orders: {len(rows)} runs; " + (f"new picks for {', '.join(changed)}." if changed
                                                      else "the installed orders stay.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--auto", action="store_true",
                        help="The PC refresh's step: inputs/auto's history, logs and RotationData.lua; writes "
                             "inputs/auto/run-orders.json and run-orders.md")
    rx.add_arguments(parser, "Trials per run and candidate")
    parser.add_argument("--zones", help="Comma-separated dungeons to play (default: every one in the history)")
    parser.add_argument("--level", type=int, help="The level the runs are weighted to (default: the template's)")
    parser.add_argument("--workers", type=int, help="Logs played at once (default: one fewer than the processors)")
    parser.add_argument("--fresh", action="store_true",
                        help="Also play every candidate one pull at a time (the one-pull comparison's openings)")
    if "--auto" in sys.argv[1:]:
        quick = argparse.ArgumentParser(description="The PC refresh's step (see --help without --auto)")
        quick.add_argument("--auto", action="store_true")
        quick.add_argument("--runs", type=int, default=RUNS)
        quick.add_argument("--workers", type=int)
        quick.add_argument("--sv", type=Path)
        args = quick.parse_args()
        print(auto(runs=args.runs, workers=args.workers, sv=args.sv))
        return
    args = parser.parse_args()
    if args.inputs:
        parser.error("whole runs come from combat logs: use --template, --sv and --logs")
    if args.logs:
        if not (args.template and args.rotation_data) or len(args.rows) != 1:
            parser.error("--logs needs --template, --rotation-data and one --rows file")
        zones = set(args.zones.split(",")) if args.zones else None
        rows = play_logs(args.template, args.sv, args.history, args.logs, args.rotation_data, args.runs, zones,
                         args.fresh, args.level, args.workers)
        rx.write_rows(args.rows[0], args.runs, rows)
        return
    rows = sorted((r for f in rx.read_files(args.rows) for r in f["rows"]), key=lambda r: r["start"])
    level = args.level or max(r["level"] for r in rows)
    rx.emit(report(rows, level, fresh=all("fresh" in r for r in rows)), args.out)


if __name__ == "__main__":
    main()
