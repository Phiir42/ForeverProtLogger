"""Ability orders over whole recorded dungeon runs in which damage can end a fight sooner.

    python -m research.whole_kills --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json LOG... [--runs 12] [--arms TEXT ...]
    python -m research.whole_kills --report OUT.json [MORE.json ...]

The build's comparison of orders over whole runs (pipeline/run_orders.py) and research/whole_openers.py replay pulls whose
enemies leave at the second they died in the log. A cast that deals more damage ends nothing sooner there, so it pays its
mana and earns threat alone, and Hammer of Wrath is never cast because no enemy has health. The one-pull comparison
(live_encounters) lets enemies die from damage, but opens every pull at the recorded mana and prices mana at a flat rate.
Here mana and cooldowns are carried from pull to pull and enemies die from damage.

--kills says which enemies die from damage: "log" the ones that die in no replay (the build's way), "whole" every enemy of a
pull whose log shows each death (dynamic_fights), "each" also every other enemy with a recorded killing blow
(pull_replay.finite_encounter). The others' damage stays at its recorded seconds, then goes on at their mean rate. Nobody
turns to the next enemy sooner, so the value of a faster kill is understated.

--pace says when the next pull starts after a fight of another length: "kept" after the recorded pause, so a run gets
shorter, or "clock" at the recorded second, so you regenerate for longer.

The installed way is what the addon shows: the order of the number of enemies on you now, the boss order in a boss pull
until five are on you, and Exorcism where its profile places it, on Undead and Demons. Hammer of Wrath and Hammer of
Justice are in no order (live_encounters.LEFT_OUT), also when RotationData.lua is older and still lists them.
"""
from __future__ import annotations

import argparse
import functools
import io
import json
import multiprocessing
from dataclasses import dataclass, field, replace
from pathlib import Path

from pipeline import carried_runs as wr
from pipeline import combatlog_lines, creature_targets, enemy_observations, recorded_encounters
from pipeline import live_encounters as le
from pipeline import pull_replay as replay
from pipeline import run_orders
from pipeline import run_trials as rt
from pipeline import switch_trials as st
from pipeline.advice_trials import LOW_HEALTH, SAVE_SHARE
from research import dynamic_fights, openers, whole_openers

ps = wr.ps
ONE, FEW, MANY, BOSS = whole_openers.ONE, whole_openers.FEW, whole_openers.MANY, whole_openers.BOSS
KINDS = whole_openers.KINDS
BASE = "installed"
FIELDS = ("survival", "threat", "dealt", "taken", "deaths", "seconds", "healer", "opening", "low")
COUNTED = (ps.GROUND, ps.HAMMER, ps.SHIELD, ps.STRIKE, ps.JUSTICE, ps.EXORCISM, ps.FURY, ps.WISDOM)
KILLS = ("log", "whole", "each")


@dataclass(frozen=True)
class Arm:
    """What an arm changes. orders: {band: {objective: (order, reserve)}} in place of the installed ones. floor: {band:
    {spell: share of maximum mana that must be left after it}}. least: {band: {spell: enemies it needs on you}}. seal:
    {kind of pull: the seal up before it}, where Fury or Crusader was. below: {spell: share of health it waits for}."""
    orders: dict = field(default_factory=dict)
    floor: dict = field(default_factory=dict)
    least: dict = field(default_factory=dict)
    seal: dict = field(default_factory=dict)
    below: dict = field(default_factory=dict)

    def begins(self, which, start, most):
        """The Start of a pull of the kind `which`. most: maximum mana."""
        if which in self.seal and start.seal in (ps.FURY, ps.CRUSADER):
            return replace(start, seal=self.seal[which])
        return start

    def part(self, bands):
        """What this arm changes in a pull that is played with the orders of `bands`."""
        return repr(([(b, self.orders.get(b), self.floor.get(b), self.least.get(b)) for b in bands], self.below))


def installed(rotation):
    """run_trials.installed with Exorcism at its installed place in every order of its band and without LEFT_OUT."""
    orders = {band: {name: (tuple(n for n in order if n not in le.LEFT_OUT), reserve)
                     for name, (order, reserve) in plans.items()} for band, plans in rt.installed(rotation).items()}
    for band, place in whole_openers.exorcism_places(rotation).items():
        orders[band] = {name: (le.with_exorcism(order, place), reserve) for name, (order, reserve) in orders[band].items()}
    return orders


def changed(plans, change):
    """A band's orders with `change` applied to each. Survival keeps Holy Shield's mana before Consecration, as the addon
    does (run_orders.with_order)."""
    out = {}
    for name, (order, reserve) in plans.items():
        new = tuple(change(tuple(order)))
        guarded = name == "survival" and ps.GROUND in new and ps.SHIELD in new
        out[name] = new, reserve or guarded
    return out


def without(name):
    return lambda order: tuple(n for n in order if n != name)


def last(name):
    return lambda order: (*without(name)(order), name)


def before(name, other):
    def change(order):
        rest = without(name)(order)
        at = rest.index(other) if other in rest else len(rest)
        return (*rest[:at], name, *rest[at:])
    return change


def arms(orders):
    """{name: Arm}: each ability that damages, stuns or costs much mana in, out and elsewhere in every band."""
    out = {BASE: Arm()}

    def add(name, band, change, floor=None, least=None):
        new = changed(orders[band], change)
        if new != orders[band] or floor or least:
            out[f"{band}: {name}"] = Arm(orders={band: new}, floor={band: floor} if floor else {},
                                         least={band: least} if least else {})
    for band in orders:
        for name in (ps.HAMMER, ps.GROUND, ps.JUSTICE, ps.EXORCISM):
            if any(name in order for order, _ in orders[band].values()):
                add(f"without {name}", band, without(name))
        add(f"{ps.HAMMER} last", band, last(ps.HAMMER))
        for share in (.4, .6):
            add(f"{ps.HAMMER} last, {share:.0%} mana left", band, last(ps.HAMMER), {ps.HAMMER: share})
        add(f"{ps.JUSTICE} last", band, last(ps.JUSTICE))
        if band != MANY:
            add(f"{ps.JUSTICE} first", band, lambda order: (ps.JUSTICE, *without(ps.JUSTICE)(order)))
        if band in (ONE, FEW):
            add(f"{ps.GROUND} last", band, last(ps.GROUND))
            for share in (.3, .5):
                add(f"{ps.GROUND} last, {share:.0%} mana left", band, last(ps.GROUND), {ps.GROUND: share})
            add(f"{ps.EXORCISM} last", band, last(ps.EXORCISM))
            add(f"{ps.EXORCISM} early", band, lambda order: le.with_exorcism(order, "early"))
    add(f"{ps.GROUND} last on 3 or more", FEW, last(ps.GROUND), None, {ps.GROUND: 3})
    add(f"{ps.GROUND} before {ps.STRIKE}", FEW, before(ps.GROUND, ps.STRIKE))
    for share in (.2, .4):
        add(f"{ps.GROUND} with {share:.0%} mana left", MANY, lambda order: order, {ps.GROUND: share})
    add(f"{ps.GROUND} before {ps.SHIELD}", MANY, before(ps.GROUND, ps.SHIELD))
    out[f"Everywhere: {ps.HAMMER} last"] = Arm(orders={b: changed(p, last(ps.HAMMER)) for b, p in orders.items()})
    out[f"Everywhere: without {ps.HAMMER}"] = Arm(orders={b: changed(p, without(ps.HAMMER)) for b, p in orders.items()})
    out[f"2 or more: {ps.JUSTICE} last"] = Arm(orders={b: changed(orders[b], last(ps.JUSTICE)) for b in (FEW, MANY)})
    for share in (.35, .5, .7):
        ready = {b: changed(p, lambda order: (ps.JUSTICE, *without(ps.JUSTICE)(order))) for b, p in orders.items()}
        out[f"Everywhere: {ps.JUSTICE} under {share:.0%} health"] = Arm(orders=ready, below={ps.JUSTICE: share})
    for which in KINDS:
        for seal in (ps.FURY, ps.CRUSADER):
            out[f"{which}: {seal} before the pull"] = Arm(seal={which: seal})
    return out


def policy(pull, orders, arm):
    """What the panel shows in this pull (whole_openers.shown) with the arm's changes, the Auto switch and the emergency
    ladder. Unlike switch_trials.priority, Hammer of Wrath is only cast where an order has it."""
    spells, most = pull.setup.spells, pull.setup.char["MANA"]
    ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}

    def one(band, order, reserve):
        found = replay.policy_for(tuple(n for n in order if n in spells), reserve, spells)
        for name, share in arm.floor.get(band, {}).items():
            found.reserve[name] = max(found.reserve.get(name, 0.0), share * most)
        found.min_targets = dict(arm.least.get(band, {}))
        found.below = dict(arm.below)
        return found
    ways = []
    for least, band in whole_openers.shown(whole_openers.kind(pull)):
        found = arm.orders.get(band, orders[band])
        plans = {name: one(band, order, reserve) for name, (order, reserve) in found.items()}
        order, reserve = found["sustain"]
        plans["sustain_single"] = one(band, [n for n in order if n not in ground], reserve)
        ways.append((least, plans))
    chosen = {name: openers.ByCount([(least, plans[name]) for least, plans in ways]) for name in ways[0][1]}
    return wr.Ladder(st.Auto(chosen, LOW_HEALTH, SAVE_SHARE), wr.LADDER)


def paced(carry, late):
    """The carry of a pull that ended `late` seconds after the recorded one, moved so that the recorded pause follows."""
    return replace(carry, ended=carry.ended - late, spent=carry.spent - late, forbearance=carry.forbearance - late,
                   ready={k: v - late for k, v in carry.ready.items()},
                   item_ready={k: v - late for k, v in carry.item_ready.items()})


def play(run, orders, arm, trials, seed, outside, keep_pace, known=None, make=policy):
    """Per trial, the run's totals and those of each kind of pull. known is shared by the arms of one run: a pull with the
    same dice, opening and orders is not played again. make: the policy of a pull from its orders and the arm."""
    known = {} if known is None else known
    out = []
    for k in range(trials):
        carry, total = None, {which: dict.fromkeys((*FIELDS, *COUNTED), 0.0) for which in (*KINDS, "all")}
        for i, pull in enumerate(run):
            which = whole_openers.kind(pull)
            start = pull.start if carry is None else wr.opening(pull, pull.start, carry, outside)
            start = arm.begins(which, start, pull.setup.char["MANA"])
            bands = [band for _, band in whole_openers.shown(which)]
            dice = seed + k * len(run) + i
            key = i, dice, repr(start), arm.part(bands)
            if key not in known:
                sim = ps.Pull(pull.setup, pull.encounter, start, make(pull, orders, arm), pull.casts, dice)
                result = sim.run()
                left = wr.after(pull, sim, result)
                if keep_pace:
                    left = paced(left, result.seconds - pull.seconds)
                names = [name for _, name in result.casts]
                known[key] = (dict(survival=rt.pull_cost(result, pull), threat=result.threat,
                                   dealt=sum(result.damage_by_source.values()),
                                   taken=result.taken["melee"] + result.taken["other"],
                                   deaths=float(result.died_at is not None), seconds=result.seconds,
                                   healer=result.healing.get("healer_mana", 0.0),
                                   opening=start.mana / pull.setup.char["MANA"],
                                   low=1.0 if result.health_min is None else le.lowest_share(result, pull.setup.char["HP"]),
                                   **{name: names.count(name) for name in COUNTED}), left)
            measures, carry = known[key]
            for part in (total[which], total["all"]):
                for name, value in measures.items():
                    part[name] += value
        out.append(total)
    return out


def read_log(template, path, sessions, work):
    """[(run, outside mana, {id of a pull: (whole fight or None, fight with the known deaths)})] of one log."""
    history = [r for s in sessions.values() for r in s["rows"]]
    keep, cases = [], []
    collect = wr.collector(history, keep)

    def row_for(case):
        collect(case)
        cases.append((replace(case, encounter=keep[-1].encounter), None))
    recorded_encounters.log_rows(template, path, {r["zone"] for r in history if r.get("zone")}, sessions, 1,
                                 out=io.StringIO(), row_for=row_for)
    if not keep:
        return []
    finite = dynamic_fights.with_tails(cases, enemy_observations.session_key(path.name), Path(work))
    fights = {id(pull): (dynamic_fights.encounter(case)[0], replay.finite_encounter(case.trace, case.encounter))
              for pull, (case, _) in zip(keep, finite, strict=True)}
    wr.attach_between(keep, wr.own_mana(path, template.consts["character"]["guid"]))
    return [(run, wr.fit_outside(run, wr.gap_check(run)), fights) for run in wr.split_runs(keep)]


def with_kills(run, fights, kills):
    """The run with the enemies that `kills` names dying from damage."""
    out = []
    for pull in run:
        whole, each = fights[id(pull)]
        enc = whole if kills != "log" and whole else each if kills == "each" else pull.encounter
        out.append(replace(pull, encounter=enc))
    return out


def with_kit(run, kit):
    """The run with the kit's stun and Exorcism learned and each enemy's logged type. The stuns, Exorcisms and Hammers of
    Wrath that he cast then are not cast again, so an order without one of them never casts it. His stuns stay in
    the recorded swings of every order, and a new stun works on those enemies too. In a boss pull no stun works: 7 of the 9
    he cast on bosses met immunity."""
    types, out, own = creature_targets.creature_types(), [], {*kit, ps.HAMMER}
    for p in run:
        immune = ((0.0, 0.0),) if whole_openers.kind(p) in (whole_openers.BOSS, whole_openers.ADDS) else ()
        mobs = tuple(replace(m, stuns=immune, creature_type=types.get(combatlog_lines.npc_id(m.guid or "")))
                     for m in p.encounter.mobs)
        out.append(replace(p, encounter=replace(p.encounter, mobs=mobs), casts=[c for c in p.casts if c[1] not in own],
                           setup=replace(p.setup, spells={**p.setup.spells, **kit})))
    return out


def log_job(args, menu=arms, make=policy):
    template_path, sv, history_path, log, rotation, trials, seed, kills, pace, wanted, extra = args
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    template = recorded_encounters.Template(data, db, consts)
    level, orders = template.base.char["LEVEL"], installed(rotation)
    kit = {ps.JUSTICE: le.justice_spell(template.base), ps.EXORCISM: le.exorcism_spell(template.base)}
    kit = {name: spell for name, spell in kit.items() if spell is not None}
    tried = {name: arm for name, arm in menu(orders).items()
             if name == BASE or not wanted or any(text in name for text in wanted)}
    rows = []
    for run, (step, rate), fights in read_log(template, log, rx.history(history_path, consts), Path(history_path).parent):
        if not rt.near(run, level):
            continue
        outside = step + extra, rate
        levels = [p.setup.char["LEVEL"] for p in run]
        shown = [sum(fights[id(p)][0] is not None for p in run),
                 sum(any(m.hp is not None and m.leave is None for m in fights[id(p)][1].mobs) for p in run)]
        for kind in kills:
            played, known = with_kit(with_kills(run, fights, kind), kit), {}
            rows.append(dict(zone=run[0].zone, start=run[0].stamp, pulls=len(run), kills=kind, pace=pace,
                             level=max(set(levels), key=levels.count), template=level, shown=shown,
                             logged=sum(p.seconds for p in run),
                             kinds={which: sum(whole_openers.kind(p) == which for p in run) for which in KINDS},
                             played={name: play(played, orders, arm, trials, seed, outside, pace == "kept", known, make)
                                     for name, arm in tried.items()}))
    return rows


def cell(rows, weights, name, field, part="all"):
    return "{:+.2f} ± {:.2f}".format(*whole_openers.change(rows, weights, name, field, part, part))


def report(rows):
    """Per way of killing, every arm against the installed one."""
    lines = []
    for kills in KILLS:
        mine = [r for r in rows if r["kills"] == kills]
        if not mine:
            continue
        level = mine[0]["template"]
        weights, halves = rt.weights(mine, level), run_orders.halves(mine)
        flat = [dict(played={BASE: [t["all"] for t in r["played"][BASE]]}) for r in mine]
        base = {f: rt.total(flat, weights, BASE, f) for f in (*FIELDS, *COUNTED)}
        pulls = sum(r["pulls"] for r in mine)
        lines += ["", f"## Enemies that die from damage: {kills}; pace: {mine[0]['pace']}", "",
                  f"{len(mine)} runs, {pulls} pulls, {len(mine[0]['played'][BASE])} trials. Every death known in "
                  f"{sum(r['shown'][0] for r in mine)} pulls, one or more in {sum(r['shown'][1] for r in mine)}. Logged "
                  f"{sum(w * r['logged'] for w, r in zip(weights, mine)):.0f} s (weighted), simulated {base['seconds']:.0f} s. "
                  f"Installed: cost {base['survival']:.1f} pools, {base['deaths']:.2f} deaths. Pulls: "
                  + ", ".join(f"{which} {sum(r['kinds'][which] for r in mine)}" for which in KINDS), "",
                  "Casts of the installed way: " + ", ".join(f"{n} {base[n]:.0f}" for n in COUNTED), "",
                  "| Arm | Cost % | Time % | Threat % | Dealt % | Taken % | Healer mana % | Deaths | Opening mana % "
                  "| Earlier half: cost, time | Later half: cost, time |", "|---|" + "---:|" * 8 + "---|---|"]
        names = [n for n in mine[0]["played"] if n != BASE and all(n in r["played"] for r in mine)]
        for name in names:
            both = [dict(played={k: [t["all"] for t in r["played"][k]] for k in (name, BASE)}) for r in mine]
            dead, dead_se = rt.paired(both, weights, name, BASE, "deaths")
            cells = [cell(mine, weights, name, f) for f in ("survival", "seconds", "threat", "dealt", "taken", "healer")]
            cells += [f"{dead:+.2f} ± {2 * dead_se:.2f}", cell(mine, weights, name, "opening")]
            for part in halves:
                w = rt.weights(part, level)
                cells.append(", ".join(cell(part, w, name, f) for f in ("survival", "seconds")) if part else "-")
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
        lines += ["", "Change of each run in percent: cost / time.", "",
                  "| Arm | " + " | ".join(f"{r['zone']} {r['start'][5:10]}" for r in mine) + " |",
                  "|---|" + "---|" * len(mine)]
        for name in names:
            lines.append(f"| {name} | " + " | ".join(
                " / ".join("{:+.1f}".format(whole_openers.change([r], [1.0], name, f)[0]) for f in ("survival", "seconds"))
                for r in mine) + " |")
    return "\n".join(lines)


def main(menu=arms, make=policy, title=__doc__):
    """menu(orders) names the arms to play and make is the policy of a pull."""
    parser = argparse.ArgumentParser(description=title.splitlines()[0])
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--report", type=Path, nargs="+")
    parser.add_argument("--runs", type=int, default=12)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--kills", nargs="+", choices=KILLS, default=list(KILLS))
    parser.add_argument("--pace", choices=("kept", "clock"), default="kept")
    parser.add_argument("--extra", type=float, default=0.0, help="Mana added in every gap between pulls (carried openings are 120 "
                        "to 265 mana off the log)")
    parser.add_argument("--arms", nargs="+", help="Only the arms whose name holds one of these texts")
    parser.add_argument("logs", nargs="*", type=Path)
    args = parser.parse_args()
    if args.report:
        print(report([row for path in args.report for row in json.loads(path.read_text(encoding="utf-8"))]))
        return
    from research import flip_trials
    files = flip_trials.find(args.inputs)
    jobs = [(files.export, files.saved, files.history, log, files.rotation, args.runs, args.seed, args.kills, args.pace,
             args.arms, args.extra) for log in args.logs]
    job_rows = functools.partial(log_job, menu=menu, make=make)
    if args.workers == 1:
        rows = [row for job in jobs for row in job_rows(job)]
    else:
        with multiprocessing.Pool(min(args.workers, len(jobs))) as pool:
            rows = [row for part in pool.imap(job_rows, jobs, chunksize=1) for row in part]
    rows.sort(key=lambda r: r["start"])
    args.out.write_text(json.dumps(rows), encoding="utf-8")
    print(report(rows))


if __name__ == "__main__":
    main()
