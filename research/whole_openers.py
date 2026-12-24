"""Casts before a pull and the order for each number of enemies, over whole recorded dungeon runs.

    python -m research.whole_openers --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json [--runs 20] LOG...
    python -m research.whole_openers --report OUT.json

research/openers.py plays one pull at a time and prices the mana a cast spends at a fixed threat per mana. Here mana,
cooldowns and Forbearance carry from pull to pull (pipeline/carried_runs.py), so a cast's mana is missed in the pulls
after it. Every arm plays the same runs with the same random rolls. The inputs folder and the logs are only read.

The installed way is what the addon shows (RotationProfile.lua, R.profile): the order of the number of enemies on you
now, and in a boss pull the boss order until five are on you. The build that picks the orders (live_encounters.refine,
run_orders.py) plays one order from the start of a pull to its end, and the boss order in every boss pull. The arms
"one order throughout" are that way. --study orders asks instead whether the picks still win when they are played as shown: it
tries every candidate of run_orders.py for each band, only while that band's order is on screen. --study exorcism asks
where Exorcism belongs in the orders for 1 and for 2-4 enemies, on the runs with Undead or Demon enemies. It is cast only
on such a target, as in the addon. In --study exorcism-any every enemy of a pull with one of them counts as Undead, which is
how the build compares the places (creature_targets.typed_cases, target_only).

A cast before the pull is made only when its cooldown, its mana and the recorded opening allow it: a pull that he
already opened with Holy Shield or Consecration up stays as recorded.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
from dataclasses import replace
from pathlib import Path

from pipeline import carried_runs as wr
from pipeline import combatlog_lines
from pipeline import creature_targets
from pipeline import live_encounters as le
from pipeline import run_orders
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
FIELDS = ("survival", "threat", "dealt", "taken", "deaths", "opening")


def kind(pull):
    """The pull's size, BOSS for a boss alone and ADDS for a boss with other enemies."""
    count = len(pull.encounter.mobs)
    if pull.boss:
        return ADDS if count > 1 else BOSS
    return st.band_of_count(count)


def rank_arms(orders, spells):
    """arms() with a lower rank of Consecration in the places where a band is shown: instead of the full rank, or after
    it for when the mana doesn't reach, and last in the orders that have no Consecration."""
    out = {BASE: ({}, {})}
    ranks = sorted(n for n, spell in spells.items() if spell.family == ps.GROUND and n != ps.GROUND)

    def add(name, bands):
        """Every band in `bands`, {band: (order, reserve)}, played wherever it is shown."""
        out[name] = ({which: (openers.ByCount, tuple((least, bands.get(band, band)) for least, band in shown(which)))
                      for which in KINDS}, {})
    has = {band: orders[band]["threat"] for band in rt.KEYS if ps.GROUND in orders[band]["threat"][0]}
    for rank in ranks:
        instead = {band: (tuple(rank if n == ps.GROUND else n for n in order), reserve)
                   for band, (order, reserve) in has.items()}
        for band in instead:
            add(f"{band}: {rank} instead of the full rank", {band: instead[band]})
        if len(instead) > 1:
            add(f"All of these: {rank} instead of the full rank", instead)
        add(f"{rank} after the full rank", {band: ((*order, rank), reserve) for band, (order, reserve) in has.items()})
        order, reserve = orders[FEW]["threat"]
        if FEW not in has:
            add(f"{FEW}: {rank} last", {FEW: ((*order, rank), reserve)})
    return out


class ByPeak(openers.ByCount):
    """The order of the largest number of enemies that were on you at once so far in the pull."""

    def __init__(self, ways):
        super().__init__(ways)
        self.sim, self.peak = None, 0

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.peak = sim, 0
        self.peak = max(self.peak, sim.engaged)
        next(way for least, way in self.ways if self.peak >= least)(sim)


def shown(which):
    """The order that the addon shows in a kind of pull, as ((least enemies on you, whose order), ...)."""
    return ((5, MANY), (0, BOSS)) if which in (BOSS, ADDS) else ((5, MANY), (2, FEW), (0, ONE))


def order_arms(orders, spells):
    """arms() with each candidate order of each band (run_orders.candidates) in the places where the band is shown."""
    out = {BASE: ({}, {})}
    for band, key in run_orders.candidates(orders, spells):
        out[f"{band}: {' > '.join(key[0])}{' (Holy Shield mana kept)' if key[1] else ''}"] = (
            {which: (openers.ByCount, tuple((least, key if name == band else name) for least, name in shown(which)))
             for which in KINDS if band in dict(shown(which)).values()}, {})
    return out


def arms(orders):
    """{arm: (what replaces shown() by kind of pull, {kind: (Holy Shield's, Consecration's seconds before the pull)})}.
    A replacement is (class that picks, ways) with an order's band, or its own (order, reserve), in each way."""
    count, peak = openers.ByCount, ByPeak
    every = {which: SHIELD_FIRST for which in KINDS}
    held = {which: (peak, shown(which)) for which in KINDS}
    packs = {ADDS: (count, ((2, MANY), (0, BOSS)))}
    out = {BASE: ({}, {}),
           "One order throughout: every pull": ({which: (count, ((0, BOSS if which == ADDS else which),))
                                                 for which in KINDS}, {})}
    for which in (FEW, MANY):
        out[f"One order throughout: {which}"] = ({which: (count, ((0, which),))}, {})
    for least in (4, 3, 2):
        out[f"5+ attackers: the 5+ order while {least} or more are on you"] = (
            {MANY: (count, ((least, MANY), *(w for w in shown(MANY) if w[0] < least)))}, {})
    out["Order of the largest number so far: every pull"] = (held, {})
    out["Order of the largest number so far: 5+ attackers"] = ({MANY: held[MANY]}, {})
    out["Order of the largest number so far: boss with adds"] = ({ADDS: held[ADDS]}, {})
    out["Boss with adds: 5+ order on 2 or more"] = (packs, {})
    out["Boss with adds: 2-4 order on 2 to 4"] = ({ADDS: (count, ((5, MANY), (2, FEW), (0, BOSS)))}, {})
    out["Boss with adds: boss order throughout"] = ({ADDS: (count, ((0, BOSS),))}, {})
    out["Boss with adds: 5+ order throughout"] = ({ADDS: (count, ((0, MANY),))}, {})
    out["Holy Shield 0.5 s before every pull"] = ({}, {which: (0.5, None) for which in KINDS})
    out["Holy Shield 1.5 s before every pull"] = ({}, every)
    out["Consecration 1.5 s before every pull"] = ({}, {which: GROUND_FIRST for which in KINDS})
    out["Boss with adds: 5+ order on 2 or more, and Holy Shield 1.5 s before every pull"] = (packs, every)
    order, reserve = orders[FEW]["threat"]
    if ps.GROUND not in order:
        out["2-4 attackers: Consecration last"] = (
            {FEW: (count, ((2, ((*order, ps.GROUND), reserve)), (0, ONE)))}, {})
    return out


def exorcism_places(path):
    """{band: where its installed order has Exorcism} from a RotationData.lua."""
    from pipeline import lua_data
    profiles = lua_data.read_table(Path(path), "FPLRotationData")["profiles"]
    return {p["label"]: p["exorcism"] for p in profiles if p.get("label") in rt.KEYS and p.get("exorcism")}


def exorcism_arms(orders, installed):
    """(orders, arms) for Exorcism left out, early and last (live_encounters.with_exorcism) with 1 and with 2-4 enemies.
    The orders come back with the installed places in, and with one more name for each other place."""
    def placed(band, place):
        return {name: (le.with_exorcism(order, place) if place else order, reserve)
                for name, (order, reserve) in orders[band].items()}
    out = {**orders, **{band: placed(band, place) for band, place in installed.items()}}
    ways = {BASE: ({}, {})}
    for band in (ONE, FEW):
        for place in (None, *le.EXORCISM_PLACES):
            if place == installed.get(band):
                continue
            name = f"{band}: Exorcism {place or 'left out'}"
            out[name] = placed(band, place)
            ways[name] = ({which: (openers.ByCount, tuple((least, name if key == band else key)
                                                          for least, key in shown(which)))
                           for which in KINDS if band in dict(shown(which)).values()}, {})
    return out, ways


def with_undead(run, spell, every=False):
    """The run with Exorcism learned and each enemy's logged type, or with every enemy of a pull that has an Undead or
    Demon typed Undead. None for a run without any."""
    types, out, found = creature_targets.creature_types(), [], False
    for p in run:
        kinds = [types.get(combatlog_lines.npc_id(m.guid or "")) for m in p.encounter.mobs]
        some = any(k in creature_targets.UNDEAD_OR_DEMON for k in kinds)
        found = found or some
        mobs = tuple(replace(m, creature_type="Undead" if every and some else k)
                     for m, k in zip(p.encounter.mobs, kinds, strict=True))
        out.append(replace(p, encounter=replace(p.encounter, mobs=mobs),
                           setup=replace(p.setup, spells={**p.setup.spells, ps.EXORCISM: spell})))
    return out if found else None


def policy(pull, orders, replaced):
    """run_trials.policy with the orders of an arm."""
    which, spells = kind(pull), pull.setup.spells

    def plans(key):
        if key in orders:
            found = orders[key]
        else:
            order, reserve = key
            keep = reserve or (ps.GROUND in order and ps.SHIELD in order)
            found = {name: (order, reserve) for name in ("threat", "speed", "sustain")} | {"survival": (order, keep)}
        out = {name: st.priority(order, reserve, spells) for name, (order, reserve) in found.items()}
        order, reserve = found["sustain"]
        ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
        out["sustain_single"] = st.priority([n for n in order if n not in ground], reserve, spells)
        return out
    picks, ways = replaced.get(which) or (openers.ByCount, shown(which))
    ways = [(least, plans(key)) for least, key in ways]
    chosen = {name: picks([(least, way[name]) for least, way in ways]) for name in ways[0][1]}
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


def play(run, orders, arm, trials, seed, outside, known=None):
    """run_trials.play for an arm: per trial the run's totals, and per kind of pull the same totals. known is a dict
    that the arms of one run share: a pull with the same dice, opening and orders is not played again."""
    replaced, casts = arm
    known = {} if known is None else known
    out = []
    for k in range(trials):
        carry, total = None, {which: dict.fromkeys(FIELDS, 0.0) for which in (*KINDS, "all")}
        for i, pull in enumerate(run):
            which = kind(pull)
            start = pull.start if carry is None else wr.opening(pull, pull.start, carry, outside)
            total["all"]["opening"] += start.mana / len(run)
            if which in casts:
                start = opened(pull, start, casts[which], carry)
            dice = seed + k * len(run) + i
            key = i, dice, repr(start), repr(replaced.get(which))
            if key not in known:
                sim = ps.Pull(pull.setup, pull.encounter, start, policy(pull, orders, replaced), pull.casts, dice)
                result = sim.run()
                known[key] = (dict(survival=rt.pull_cost(result, pull), threat=result.threat,
                                   dealt=sum(result.damage_by_source.values()),
                                   taken=result.taken["melee"] + result.taken["other"],
                                   deaths=result.died_at is not None), wr.after(pull, sim, result))
            measures, carry = known[key]
            for part in (total[which], total["all"]):
                for name, value in measures.items():
                    part[name] += value
        out.append(total)
    return out


def log_job(args):
    """The rows of one log's near runs with every arm played."""
    template_path, sv, history_path, log, rotation, trials, study = args
    from pipeline import recorded_encounters as lsr
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    orders = rt.installed(rotation)
    template = lsr.Template(data, db, consts)
    level = template.base.char["LEVEL"]
    rows = []
    known: dict = {}
    for run, outside in rt.log_runs(template, log, rx.history(history_path, consts)):
        if not rt.near(run, level):
            continue
        known.clear()
        if study.startswith("exorcism"):
            run = with_undead(run, le.exorcism_rule(template.base), every=study == "exorcism-any")
            if run is None:
                continue
        spells = {name: spell for p in run for name, spell in p.setup.spells.items()}
        played = orders
        if study.startswith("exorcism"):
            played, tried = exorcism_arms(orders, exorcism_places(rotation))
        else:
            tried = (order_arms(orders, spells) if study == "orders" else rank_arms(orders, spells) if study == "ranks"
                     else arms(orders))
        levels = [p.setup.char["LEVEL"] for p in run]
        rows.append(dict(zone=run[0].zone, start=run[0].stamp, pulls=len(run), level=max(set(levels), key=levels.count),
                         template=level, kinds={which: sum(kind(p) == which for p in run) for which in KINDS},
                         up=[sum(p.start.shield_left > 0 for p in run), sum(p.start.ground_left > 0 for p in run)],
                         played={name: play(run, played, arm, trials, 0, outside, known)
                                 for name, arm in tried.items()}))
    return rows


def change(rows, weights, name, field, part="all", of="all"):
    """(change, two paired standard errors) of a field in the pulls of `part`, in percent of the installed way's total
    in the pulls of `of`."""
    flat = [dict(played={label: [t[part] for t in r["played"][label]] for label in (name, BASE)}) for r in rows]
    whole = [dict(played={BASE: [t[of] for t in r["played"][BASE]]}) for r in rows]
    mean, se = rt.paired(flat, weights, name, BASE, field)
    scale = rt.total(whole, weights, BASE, field) or 1.0
    return 100 * mean / scale, 200 * se / scale


def report(rows):
    """Every arm against the installed way, with each half of the runs by date."""
    level = rows[0]["template"]
    weights = rt.weights(rows, level)
    parts = run_orders.halves(rows)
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
    names = [name for name in rows[0]["played"] if name != BASE and all(name in r["played"] for r in rows)]
    for name in names:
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
    lines += ["", "Change in the pulls of one kind, in percent of the installed way's total there: cost / threat.", "",
              "| Arm | " + " | ".join(KINDS) + " |", "|---|" + "---|" * len(KINDS)]
    for name in names:
        lines.append(f"| {name} | " + " | ".join(
            " / ".join("{:+.1f} ± {:.1f}".format(*change(rows, weights, name, field, which, which))
                       for field in ("survival", "threat")) for which in KINDS) + " |")
    lines += ["", "Change of each run in percent: cost / threat.", "",
              "| Arm | " + " | ".join(f"{r['zone']} {r['start'][5:10]}" for r in rows) + " |",
              "|---|" + "---|" * len(rows)]
    for name in names:
        lines.append(f"| {name} | " + " | ".join(
            " / ".join("{:+.1f}".format(change([r], [1.0], name, field)[0]) for field in ("survival", "threat"))
            for r in rows) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--study", default="openers",
                        choices=("openers", "orders", "ranks", "exorcism", "exorcism-any"),
                        help="orders: run_orders.py's candidates, played as shown. ranks: lower ranks of Consecration. "
                             "exorcism: its places against Undead and Demons")
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    if args.report:
        print(report(json.loads(args.report.read_text(encoding="utf-8"))))
        return
    from research import flip_trials
    files = flip_trials.find(args.inputs)
    jobs = [(files.export, files.saved, files.history, log, files.rotation, args.runs, args.study) for log in args.logs]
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
