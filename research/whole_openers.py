"""Casts before a pull and orders for a boss with adds over whole recorded dungeon runs.

    python -m research.whole_openers --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json [--runs 20] LOG...
    python -m research.whole_openers --report OUT.json

research/openers.py plays one pull at a time and prices the mana a cast spends at a fixed threat per mana. Here mana,
cooldowns and Forbearance carry from pull to pull (pipeline/carried_runs.py), so a cast's mana is missed in the pulls
after it. Every arm plays the same runs with the same random rolls. The inputs folder and the logs are only read.

The installed way plays the installed order of each pull size, and for a boss with adds the order of the current number
of attackers, as the addon does (RotationProfile.lua, R.profile). pipeline/run_orders.py plays the boss order there.

A cast before the pull is made only when its cooldown, its mana and the recorded opening allow it: a pull that he
already opened with Holy Shield or Consecration up stays as recorded.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
from pathlib import Path

from pipeline import carried_runs as wr
from pipeline import run_trials as rt
from pipeline import switch_trials as st
from pipeline.advice_trials import LOW_HEALTH, SAVE_SHARE
from research import openers

ps = wr.ps
ONE, FEW, MANY = rt.KEYS[:3]
BOSS = rt.BOSS
ADDS = "Boss with adds"
KINDS = (ONE, FEW, MANY, BOSS, ADDS)
BASE = "installed"
SHIELD_FIRST = (1.5, None)
GROUND_FIRST = (None, 1.5)
BOTH = (3.0, 1.5)
FIELDS = ("survival", "threat", "dealt", "taken", "deaths", "opening")


def kind(pull):
    """The pull's size, BOSS for a boss alone and ADDS for a boss with other enemies."""
    count = len(pull.encounter.mobs)
    if pull.boss:
        return ADDS if count > 1 else BOSS
    return st.band_of_count(count)


def arms(orders):
    """{arm: (orders by kind of pull that replace the installed ones, {kind: (Holy Shield's, Consecration's seconds
    before the pull)})}. An order is (order, reserve)."""
    out = {BASE: ({}, {})}
    for name, before in (("Holy Shield 1.5 s before", SHIELD_FIRST), ("Consecration 1.5 s before", GROUND_FIRST),
                         ("Holy Shield 3 s, Consecration 1.5 s before", BOTH)):
        for which in KINDS:
            out[f"{name}: {which}"] = ({}, {which: before})
        out[f"{name}: every pull"] = ({}, {which: before for which in KINDS})
    out["Holy Shield 0.5 s before: every pull"] = ({}, {which: (0.5, None) for which in KINDS})
    out["Holy Shield before every pull, Consecration before 5+"] = (
        {}, {which: BOTH if which == MANY else SHIELD_FIRST for which in KINDS})
    for name, key in (("boss order", BOSS), ("1 attacker order", ONE), ("2-4 order", FEW), ("5+ order", MANY)):
        out[f"Boss with adds: {name} throughout"] = ({ADDS: orders[key]["threat"]}, {})
    order, reserve = orders[FEW]["threat"]
    if ps.GROUND not in order:
        out["2-4 attackers: Consecration last"] = ({FEW: ((*order, ps.GROUND), reserve)}, {})
    return out


def policy(pull, orders, replaced):
    """run_trials.policy, except that a boss with adds plays the order of the number of attackers."""
    which, spells = kind(pull), pull.setup.spells

    def plans(key):
        if key in replaced:
            order, reserve = replaced[key]
            keep = reserve or (ps.GROUND in order and ps.SHIELD in order)
            found = {name: (order, reserve) for name in ("threat", "speed", "sustain")} | {"survival": (order, keep)}
        else:
            found = orders[key]
        out = {name: st.priority(order, reserve, spells) for name, (order, reserve) in found.items()}
        order, reserve = found["sustain"]
        ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
        out["sustain_single"] = st.priority([n for n in order if n not in ground], reserve, spells)
        return out
    if which == ADDS and ADDS not in replaced:
        ways = [(5, plans(MANY)), (2, plans(FEW)), (0, plans(BOSS))]
        chosen = {name: openers.ByCount([(least, way[name]) for least, way in ways]) for name in ways[0][1]}
    else:
        chosen = plans(which)
    return wr.Ladder(st.Auto(chosen, LOW_HEALTH, SAVE_SHARE), wr.LADDER)


def opened(pull, start, before, carry=None):
    """The start with the casts of `before` that he could make: the pull before was over and the spell ready by then,
    the mana is there and the spell is not already up."""
    left = {ps.SHIELD: start.shield_left, ps.GROUND: start.ground_left}

    def possible(name, ago):
        if ago is None or left[name] > 0 or start.cooldowns.get(name, 0.0) > 0:
            return None
        if carry and max(carry.ended, carry.ready.get(name, carry.ended)) > pull.at - ago:
            return None
        return ago
    shield, ground = before
    return openers.opened(start, pull.setup, None, possible(ps.SHIELD, shield), possible(ps.GROUND, ground))


def play(run, orders, arm, trials, seed, outside):
    """run_trials.play for an arm: per trial the run's totals, and per kind of pull the same totals."""
    replaced, casts = arm
    out = []
    for k in range(trials):
        carry, total = None, {which: dict.fromkeys(FIELDS, 0.0) for which in (*KINDS, "all")}
        for i, pull in enumerate(run):
            which = kind(pull)
            start = pull.start if carry is None else wr.opening(pull, pull.start, carry, outside)
            total["all"]["opening"] += start.mana / len(run)
            if which in casts:
                start = opened(pull, start, casts[which], carry)
            sim = ps.Pull(pull.setup, pull.encounter, start, policy(pull, orders, replaced), pull.casts,
                          seed + k * len(run) + i)
            result = sim.run()
            carry = wr.after(pull, sim, result)
            for part in (total[which], total["all"]):
                part["survival"] += rt.pull_cost(result, pull)
                part["threat"] += result.threat
                part["dealt"] += sum(result.damage_by_source.values())
                part["taken"] += result.taken["melee"] + result.taken["other"]
                part["deaths"] += result.died_at is not None
        out.append(total)
    return out


def log_job(args):
    """The rows of one log's near runs with every arm played."""
    template_path, sv, history_path, log, rotation, trials = args
    from pipeline import recorded_encounters as lsr
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    orders = rt.installed(rotation)
    template = lsr.Template(data, db, consts)
    level = template.base.char["LEVEL"]
    rows = []
    for run, outside in rt.log_runs(template, log, rx.history(history_path, consts)):
        if not rt.near(run, level):
            continue
        levels = [p.setup.char["LEVEL"] for p in run]
        rows.append(dict(zone=run[0].zone, start=run[0].stamp, pulls=len(run), level=max(set(levels), key=levels.count),
                         template=level, kinds={which: sum(kind(p) == which for p in run) for which in KINDS},
                         up=[sum(p.start.shield_left > 0 for p in run), sum(p.start.ground_left > 0 for p in run)],
                         played={name: play(run, orders, arm, trials, 0, outside)
                                 for name, arm in arms(orders).items()}))
    return rows


def change(rows, weights, name, field, part="all"):
    """(change, two paired standard errors) of a field in percent of the installed way's whole-run total."""
    flat = [dict(played={label: [t[part] for t in r["played"][label]] for label in (name, BASE)}) for r in rows]
    whole = [dict(played={BASE: [t["all"] for t in r["played"][BASE]]}) for r in rows]
    mean, se = rt.paired(flat, weights, name, BASE, field)
    scale = rt.total(whole, weights, BASE, field) or 1.0
    return 100 * mean / scale, 200 * se / scale


def report(rows):
    """Every arm against the installed way, with each half of the runs by date."""
    from pipeline.run_orders import halves
    level = rows[0]["template"]
    weights = rt.weights(rows, level)
    parts = halves(rows)
    whole = [dict(played={BASE: [t["all"] for t in r["played"][BASE]]}) for r in rows]
    lines = [f"{len(rows)} runs, {sum(r['pulls'] for r in rows)} pulls, {len(rows[0]['played'][BASE])} trials, weighted "
             f"to level {level}. Pulls by kind: "
             + ", ".join(f"{which} {sum(r['kinds'][which] for r in rows)}" for which in KINDS)
             + f". Recorded with Holy Shield already up {sum(r['up'][0] for r in rows)}, Consecration "
             f"{sum(r['up'][1] for r in rows)}.",
             f"Installed way: survival cost {rt.total(whole, weights, BASE, 'survival'):.1f} pools, "
             f"{rt.total(whole, weights, BASE, 'deaths'):.2f} deaths. Changes in percent of the whole runs' total ± two "
             "paired standard errors over trials (deaths in number); halves are the earlier and later runs.", "",
             "| Arm | Survival cost | Threat | Damage | Taken | Deaths | Opening mana | Earlier half, cost / threat "
             "| Later half, cost / threat |", "|---|---:|---:|---:|---:|---:|---:|---|---|"]
    for name in rows[0]["played"]:
        if name == BASE:
            continue
        cells = ["{:+.2f} ± {:.2f}".format(*change(rows, weights, name, field))
                 for field in ("survival", "threat", "dealt", "taken")]
        flat = [dict(played={label: [t["all"] for t in r["played"][label]] for label in (name, BASE)}) for r in rows]
        mean, se = rt.paired(flat, weights, name, BASE, "deaths")
        cells.append(f"{mean:+.2f} ± {2 * se:.2f}")
        cells.append("{:+.1f} ± {:.1f}".format(*change(rows, weights, name, "opening")))
        for part in parts:
            w = rt.weights(part, level)
            cells.append(" / ".join("{:+.2f} ± {:.2f}".format(*change(part, w, name, field))
                                    for field in ("survival", "threat")) if part else "-")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(args.report.read_text(encoding="utf-8"))))
        return
    from research import flip_trials
    files = flip_trials.find(args.inputs)
    jobs = [(files.export, files.saved, files.history, log, files.rotation, args.runs) for log in args.logs]
    if args.workers == 1:
        rows = [row for job in jobs for row in log_job(job)]
    else:
        with multiprocessing.Pool(min(args.workers, len(jobs))) as pool:
            rows = [row for part in pool.imap(log_job, jobs, chunksize=1) for row in part]
    rows.sort(key=lambda r: r["start"])
    args.out.write_text(json.dumps(rows), encoding="utf-8")
    print(report(rows))


if __name__ == "__main__":
    main()
