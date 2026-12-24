"""When does the state of a fight justify another cast than the order's? Over whole recorded dungeon runs.

    python -m research.cast_conditions looks --inputs C:\\CharacterExport\\inputs\\auto --out LOOKS.json LOG... [--runs 8]
    python -m research.cast_conditions arms --inputs C:\\CharacterExport\\inputs\\auto --out ARMS.json LOG... [--runs 24]
    python -m research.cast_conditions report LOOKS.json|ARMS.json [--price COST THREAT]

`looks` finds conditions. The installed orders are played over the runs of research/whole_kills.py (mana carried, enemies die
from damage). At a share of the free global cooldowns every other choice is played to the end of the pull with the same new
dice as the installed one, and the difference in survival cost, threat and mana left is written down with what the addon
could read at that moment. The installed cast is then made, so the moments are the ones that the orders lead to. The mean
difference over all moments that share a condition is what a rule for that condition gains, without knowing the future,
as research/best_casts.py does. The choices are every other spell, waiting a second, and leaving out one of the casts that
the order makes now for SKIP seconds.

`arms` plays rules over the whole runs: while a condition holds, another order takes the installed one's place. It also
plays every pull with some mana less or more at its start, which prices a point of mana in later pulls (--price).

The installed way is the threat order of the number of enemies on you, and the survival order under half health. The switch to
saving mana needs the enemy's identity, which a dungeon hides, so it never shows there. With --panel it is exactly what the
panel shows in a dungeon, played 0.4 s after each global cooldown (research/mana_rules.py): it also asks for Seal of Wisdom at
very low mana, and it can't see your health.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import multiprocessing
import random
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from model import pull_sim as ps
from model.pull_init import random_stream
from pipeline import carried_runs as wr
from pipeline import live_encounters as le
from pipeline import pull_replay as replay
from pipeline import recorded_encounters
from pipeline import run_orders
from pipeline import run_trials as rt
from pipeline.advice_trials import LOW_HEALTH, Delayed
from research import best_casts, mana_plans, mana_rules, whole_kills, whole_openers

ONE, FEW, MANY, BOSS = whole_openers.ONE, whole_openers.FEW, whole_openers.MANY, whole_openers.BOSS
KINDS, BASE = whole_openers.KINDS, "installed"
HOLD, NOTHING = best_casts.HOLD, "nothing"
SKIP = 6.0
IDLE = 1.0           # seconds between looks while the order has nothing to cast
DRAIN = 60.0         # mana taken from or added to every pull's start to price a point of it
FIELDS = ("survival", "threat", "dealt", "taken", "deaths", "seconds", "opening")


# ----- conditions: each reads a running Pull -----

def target_share(sim):
    """The target's health as a share of its maximum, or None. Only "at or below 20%" is readable in a dungeon, through
    Hammer of Wrath's usable flag."""
    i = sim.focus
    if i is None or sim.hp[i] is None or not sim.mobs[i].hp:
        return None
    return max(0.0, sim.hp[i]) / sim.mobs[i].hp


def dying(sim):
    share = target_share(sim)
    return share is not None and share <= 0.2


def swinging(sim):
    """Enemies on you that hit in melee at some time in the pull."""
    return sum(sim.state[i] == 1 and bool(m.swing if m.swing_times is None else m.swing_times) for i, m in enumerate(sim.mobs))


def mana(sim):
    return sim.mana / sim.max_mana


def health(sim):
    return 1.0 if sim.health is None else sim.health / sim.max_hp


@dataclass(frozen=True)
class Rule:
    """While `when` holds, `change` is applied to the order of each band in `bands`."""
    when: Callable[[Any], bool]
    change: Callable[[tuple], Any]
    bands: tuple = (ONE, FEW, MANY, BOSS)


@dataclass(frozen=True)
class Arm:
    rules: tuple = ()
    drain: float = 0.0


class Blocked(ps.Priority):
    """An order whose casts can be held back until a time: `until` is shared by all orders of one policy."""

    def __init__(self, order, until):
        super().__init__(order.order, order.reserve)
        self.until = until

    def wants(self, sim, name, *, check_mana=True):
        return self.until.get(name, 0.0) <= sim.now and super().wants(sim, name, check_mana=check_mana)


class Shown(ps.Priority):
    """The order on screen: by the number of enemies on you, by your health, and by the first rule that holds."""

    def __init__(self, ways, rules, seen=True):
        super().__init__(())
        self.ways, self.rules, self.seen = ways, rules, seen

    def __call__(self, sim):
        plans = next(plans for least, plans in self.ways if sim.engaged >= least)
        key = "survival" if self.seen and sim.health is not None and sim.health < LOW_HEALTH * sim.max_hp else "threat"
        for i, rule in enumerate(self.rules):
            if (key, i) in plans and rule.when(sim):
                plans[key, i](sim)
                return
        plans[key](sim)


def policy(pull, orders, rules=(), until=None, panel=False):
    spells = pull.setup.spells

    def leaf(order, reserve):
        if panel:
            return mana_plans.Order(order, reserve, spells)
        found = replay.policy_for(tuple(n for n in order if n in spells), reserve, spells)
        return found if until is None else Blocked(found, until)
    ways = []
    for least, band in whole_openers.shown(whole_openers.kind(pull)):
        plans = {}
        for key in ("threat", "survival"):
            order, reserve = orders[band][key]
            plans[key] = leaf(order, reserve)
            for i, rule in enumerate(rules):
                new = tuple(rule.change(tuple(order)))
                if band in rule.bands and new != tuple(order):
                    plans[key, i] = leaf(new, reserve or key == "survival" and ps.GROUND in new)
        ways.append((least, plans))
    shown = Shown(ways, rules, not panel)
    return wr.Ladder(Delayed(mana_plans.Panel(shown, spells), mana_rules.REACTION) if panel else shown, wr.LADDER)


# ----- looks -----

def fresh(sim, seed):
    """best_casts.fresh with the healer's other streams renewed and the summoned creatures copied, so that no copy
    touches the running pull or another copy."""
    new = best_casts.fresh(sim, seed)
    if new.healer is not None:
        for name, value in new.healer.__dict__.items():
            if isinstance(value, random.Random) and name != "rng":
                setattr(new.healer, name, random_stream(seed, f"healer {name}"))
    new.summons = [copy.copy(s) for s in sim.summons]
    return new


class Looking(ps.Priority):
    """Plays `base` and looks at the other choices at a share of its free global cooldowns."""

    def __init__(self, base, ahead, until, pull, share, looks, seed):
        super().__init__(())
        self.base, self.ahead, self.until, self.pull = base, ahead, until, pull
        self.share, self.looks, self.seed = share, looks, seed
        self.rng, self.next_idle, self.rows = random.Random(seed), -math.inf, []
        self.peak = 0
        self.names = tuple(n for n, s in pull.setup.spells.items() if s.gcd and s.heal is None and not s.dispel
                           and not s.lay_on_hands and n not in ps.IMMUNITY and n not in (ps.BULWARK, ps.JUSTICE)
                           and (s.family or n) == n)

    options = best_casts.Looking.options

    def outcomes(self, sim, option):
        out = []
        for k in range(self.looks):
            new = fresh(sim, f"{self.seed}|{sim.now:.6f}|{len(sim.casts)}|{k}")
            new.policy = self.ahead
            self.until.clear()
            if option and option.startswith("skip "):
                self.until[option[5:]] = sim.now + SKIP
                option_cast = None
            else:
                option_cast = option
            best_casts.act(new, option_cast, self.ahead)
            result = new._result(new.enc.max_seconds) if new.over else new.run()
            out.append((rt.pull_cost(result, self.pull), result.threat, result.mana_end, result.seconds))
        self.until.clear()
        return out

    def __call__(self, sim):
        self.peak = max(self.peak, sim.engaged)
        now = sim.now
        if sim.gcd_ready > now + ps.EPS or sim.casting is not None:
            self.base(sim)
            return
        trial = fresh(sim, "first")
        before = len(trial.casts)
        self.until.clear()
        self.ahead(trial)
        made = [n for _, n in trial.casts[before:]]
        if any(n not in self.names and n not in ps.JUDGEMENTS for n in made):      # an emergency cast
            self.base(sim)
            return
        if not made:
            if now < self.next_idle:
                self.base(sim)
                return
            self.next_idle = now + IDLE
        if self.rng.random() < self.share:
            first = next((n for n in made if sim.spells[n].gcd), None)
            choices = [n for n in self.options(sim) if n != first] + ([HOLD] if first else [])
            choices += [f"skip {n}" for n in made]
            if choices:
                installed = self.outcomes(sim, None)
                gains = {}
                for option in choices:
                    other = self.outcomes(sim, option)
                    gains[option] = [round(math.fsum(o[f] - b[f] for o, b in zip(other, installed, strict=True))
                                           / self.looks, 5) for f in range(3)]
                self.rows.append(dict(self.read(sim), first=first or NOTHING, gains=gains,
                                      left=round(math.fsum(b[3] for b in installed) / self.looks - now, 1)))
        self.base(sim)

    def read(self, sim):
        now, i, ready = sim.now, sim.focus, sim.ready
        rival = sim.rival_threat(i) if i is not None else 0.0
        share = target_share(sim)
        return dict(t=round(now, 1), engaged=sim.engaged, peak=self.peak, coming=sum(s == 0 for s in sim.state),
                    swinging=swinging(sim), near=sum(s == 1 and m.in_ground for s, m in zip(sim.state, sim.mobs)),
                    mana=round(mana(sim), 3), health=round(health(sim), 3),
                    target=None if share is None else round(share, 3), moving=bool(sim.moving),
                    lead=round(min(9.0, rival / sim.threat[i]), 2) if i is not None and sim.threat[i] > 0 else 9.0,
                    lost=sum(sim.state[k] == 1 and sim.rival_threat(k) > 1.1 * sim.threat[k] for k in range(sim.n)),
                    seal=sim.seal if sim.seal_end > now else None, seal_left=round(max(0.0, sim.seal_end - now), 1),
                    shield=sim.shield_charges if sim.shield_end > now else 0,
                    shield_left=round(max(0.0, sim.shield_end - now), 1), ground=sim.ground_ticks,
                    **{f"{n} in": round(max(0.0, ready.get(n, 0.0) - now), 1)
                       for n in (ps.SHIELD, ps.GROUND, ps.STRIKE, ps.JUDGE, ps.SWIFT)})


# ----- whole runs -----

def play(run, orders, arm, trials, seed, outside, known, look=None, panel=False, drain=0.0):
    """Per trial, the totals of the run and of each kind of pull (whole_kills.play with rules). look: (share, looks), and
    the rows of the moments looked at go to the second result. drain: mana added to every pull's start in every arm."""
    out, rows = [], []
    for k in range(trials):
        carry, total = None, {which: dict.fromkeys(FIELDS, 0.0) for which in (*KINDS, "all")}
        for i, pull in enumerate(run):
            which = whole_openers.kind(pull)
            start = pull.start if carry is None else wr.opening(pull, pull.start, carry, outside)
            if arm.drain or drain:
                start = replace(start, mana=min(pull.setup.char["MANA"], max(0.0, start.mana + arm.drain + drain)))
            dice = seed + k * len(run) + i
            bands = [band for _, band in whole_openers.shown(which)]
            key = i, dice, repr(start), tuple(id(r) for r in arm.rules if set(r.bands) & set(bands))
            if key not in known or look:
                chosen = policy(pull, orders, arm.rules, panel=panel)
                if look:
                    until: dict[str, float] = {}
                    chosen = Looking(chosen, policy(pull, orders, (), until), until, pull, *look, dice)
                sim = ps.Pull(pull.setup, pull.encounter, start, chosen, pull.casts, dice)
                result = sim.run()
                if look:
                    rows += [dict(row, pull=i, trial=k, kind=which) for row in chosen.rows]
                known[key] = (dict(survival=rt.pull_cost(result, pull), threat=result.threat,
                                   dealt=sum(result.damage_by_source.values()),
                                   taken=result.taken["melee"] + result.taken["other"],
                                   deaths=float(result.died_at is not None), seconds=result.seconds,
                                   opening=start.mana / pull.setup.char["MANA"]),
                              whole_kills.paced(wr.after(pull, sim, result), result.seconds - pull.seconds))
            measures, carry = known[key]
            for part in (total[which], total["all"]):
                for name, value in measures.items():
                    part[name] += value
        out.append(total)
    return out, rows


without, last, before = whole_kills.without, whole_kills.last, whole_kills.before


def first(name):
    return lambda order: (name, *without(name)(order))


def arms():
    """{name: Arm}: one condition each that the addon can read or stand in for, and the two that price mana."""
    out = {BASE: Arm(), "mana -": Arm(drain=-DRAIN), "mana +": Arm(drain=DRAIN)}

    def add(name, when, change, *bands):
        out[name] = Arm((Rule(when, change, bands or (ONE, FEW, MANY, BOSS)),))
    for least in (6, 7, 8, 10):
        add(f"Consecration only on {least} or more", lambda sim, least=least: 5 <= sim.engaged < least, without(ps.GROUND), MANY)
    for name in (ps.SHIELD, ps.STRIKE, ps.GROUND, ps.JUDGE, ps.SWIFT):
        for share in (.15, .3, .5):
            add(f"no {name} under {share:.0%} mana", lambda sim, share=share: mana(sim) < share, without(name))
    for name in (ps.SHIELD, ps.GROUND, ps.FURY):
        add(f"no {name} on a last enemy under 20% health", lambda sim: sim.engaged == 1 and dying(sim), without(name))
    add("no Holy Shield while nobody hits in melee", lambda sim: not swinging(sim), without(ps.SHIELD))
    add("no Holy Shield while one enemy hits in melee", lambda sim: swinging(sim) <= 1, without(ps.SHIELD))
    for least in (1, 3, 5, 8):
        add(f"Holy Shield first on {least} or more", lambda sim, least=least: sim.engaged >= least, first(ps.SHIELD))
    for share in (.7, .85):
        add(f"Holy Shield first under {share:.0%} health", lambda sim, share=share: health(sim) < share, first(ps.SHIELD))
    for least in (3, 4):
        for share in (0, .5, .7, .85):
            add(f"Consecration last on {least} to 4, over {share:.0%} mana",
                lambda sim, least=least, share=share: sim.engaged >= least and mana(sim) > share, last(ps.GROUND), FEW)
    add("Consecration last on 1 to 4, over 85% mana", lambda sim: mana(sim) > .85, last(ps.GROUND), ONE, FEW)
    add("Consecration after Holy Shield in the first 6 s of 5 or more", lambda sim: sim.now < 6, before(ps.GROUND, ps.FURY), MANY)
    add("no Consecration on a boss alone under 50% mana", lambda sim: sim.engaged <= 1 and mana(sim) < .5, without(ps.GROUND), BOSS)
    add("no Consecration on a boss alone", lambda sim: sim.engaged <= 1, without(ps.GROUND), BOSS)
    # The second round, chosen from the results of the ones above.
    boss = Rule(lambda sim: sim.engaged <= 1, without(ps.GROUND), (BOSS,))
    boss_any = Rule(lambda sim: True, without(ps.GROUND), (BOSS,))
    ending = Rule(lambda sim: sim.engaged == 1 and dying(sim), without(ps.SHIELD), (ONE, FEW))
    pack = Rule(lambda sim: sim.engaged >= 3 and mana(sim) > .7, last(ps.GROUND), (FEW,))
    out |= {"boss: no Consecration at any count": Arm((boss_any,)),
            "boss: no Consecration with 2 to 4": Arm((Rule(lambda sim: sim.engaged >= 2, without(ps.GROUND), (BOSS,)),)),
            "last under 20%, not a boss: no Holy Shield": Arm((ending,)),
            "last under 20%, a boss: no Holy Shield": Arm((replace(ending, bands=(BOSS,)),)),
            "two under 20% target: no Holy Shield": Arm((replace(ending, when=lambda sim: sim.engaged <= 2 and dying(sim)),)),
            "together: boss alone, last enemy": Arm((boss, ending)),
            "together: boss at any count, last enemy": Arm((boss_any, ending)),
            "together: boss alone, last enemy, pack over 70% mana": Arm((boss, ending, pack))}
    # The third round, against the panel: the shares around 70%, and what is left of the rules together.
    for least, share in ((2, .7), (3, .6), (3, .8), (4, .6)):
        out[f"panel: Consecration last on {least} to 4, over {share:.0%} mana"] = Arm(
            (Rule(lambda sim, least=least, share=share: sim.engaged >= least and mana(sim) > share, last(ps.GROUND), (FEW,)),))
    # Bosses with 2 to 4 keep their own order, so the rule for packs is for pulls without a boss.
    out["panel: boss alone, pack over 70% mana"] = Arm((boss, pack))
    out["panel: boss alone, pack over 70% mana, last enemy"] = Arm((boss, pack, ending))
    return out


def log_job(args):
    study, template_path, sv, history_path, log, rotation, trials, seed, look, wanted, kills, panel, drain = args
    from pipeline import replay_experiment as rx
    consts, data, db = rx.load_export(template_path, sv)
    template = recorded_encounters.Template(data, db, consts)
    level, orders = template.base.char["LEVEL"], whole_kills.installed(rotation)
    spell = le.exorcism_spell(template.base)
    kit = {ps.EXORCISM: spell} if spell is not None else {}
    rows = []
    for run, outside, fights in whole_kills.read_log(template, log, rx.history(history_path, consts), Path(history_path).parent):
        if not rt.near(run, level):
            continue
        played = whole_kills.with_kit(whole_kills.with_kills(run, fights, kills), kit)
        levels = [p.setup.char["LEVEL"] for p in run]
        row = dict(study=study, zone=run[0].zone, start=run[0].stamp, pulls=len(run), level=max(set(levels), key=levels.count),
                   template=level, kinds={which: sum(whole_openers.kind(p) == which for p in run) for which in KINDS})
        if study == "looks":
            totals, row["looks"] = play(played, orders, Arm(), trials, seed, outside, {}, look)
            row["played"], row["share"] = {BASE: totals}, look[0]
        else:
            known: dict = {}
            row["played"] = {name: play(played, orders, arm, trials, seed, outside, known, None, panel, drain)[0] for name, arm in arms().items()
                             if arm.drain or name == BASE or not wanted or any(text in name for text in wanted)}
        rows.append(row)
    return rows


# ----- reports -----

def price(rows):
    """(survival cost, threat) that a point of mana at the start of a pull saves and earns over a run, with two standard errors:
    half the difference between the arms with more and with less, per point and pull."""
    weights = rt.weights(rows, rows[0]["template"])
    flat = [dict(played={k: [t["all"] for t in r["played"][k]] for k in ("mana -", "mana +")}) for r in rows]
    points = 2 * DRAIN * math.fsum(w * r["pulls"] for w, r in zip(weights, rows))
    out = []
    for name, sign in (("survival", -1), ("threat", 1)):
        mean, se = rt.paired(flat, weights, "mana +", "mana -", name)
        out.append((sign * mean / points, 2 * se / points))
    return out


def arms_report(rows):
    level = rows[0]["template"]
    weights, halves = rt.weights(rows, level), run_orders.halves(rows)

    def cell(part, name, name_field, which="all", of="all"):
        return "{:+.2f} ± {:.2f}".format(*whole_openers.change(part, rt.weights(part, level), name, name_field, which, of))
    (cost, cost_se), (threat, threat_se) = price(rows)
    whole = [dict(played={BASE: [t["all"] for t in r["played"][BASE]]}) for r in rows]
    lines = [f"{len(rows)} runs, {sum(r['pulls'] for r in rows)} pulls, {len(rows[0]['played'][BASE])} trials. Installed: cost "
             f"{rt.total(whole, weights, BASE, 'survival'):.1f} pools, threat {rt.total(whole, weights, BASE, 'threat'):.0f}. One "
             f"point of mana saves {cost:.6f} ± {cost_se:.6f} pools and earns {threat:.3f} ± {threat_se:.3f} threat.", "",
             "| While | Cost % | Threat % | Taken % | Time % | Deaths | Opening mana % | Earlier: cost, threat | Later: cost, threat |",
             "|---|" + "---:|" * 6 + "---|---|"]
    for name in rows[0]["played"]:
        if name == BASE:
            continue
        both = [dict(played={k: [t["all"] for t in r["played"][k]] for k in (name, BASE)}) for r in rows]
        dead, dead_se = rt.paired(both, weights, name, BASE, "deaths")
        lines.append(f"| {name} | " + " | ".join(cell(rows, name, f) for f in ("survival", "threat", "taken", "seconds"))
                     + f" | {dead:+.2f} ± {2 * dead_se:.2f} | {cell(rows, name, 'opening')} | "
                     + " | ".join(", ".join(cell(part, name, f) for f in ("survival", "threat")) if part else "no run" for part in halves) + " |")
    kinds = [k for k in KINDS if any(r["kinds"][k] for r in rows)]
    lines += ["", "Cost and threat in the pulls of each kind, percent of their own.", "",
              "| While | " + " | ".join(f"{k} ({sum(r['kinds'][k] for r in rows)})" for k in kinds) + " |", "|---|" + "---|" * len(kinds)]
    lines += [f"| {name} | " + " | ".join(", ".join(cell(rows, name, f, k, k) for f in ("survival", "threat")) for k in kinds) + " |"
              for name in rows[0]["played"] if name != BASE]
    return "\n".join(lines)


def bins(row):
    """(condition, value) pairs that a rule in the addon could use, and two marked * that it can't read."""
    def cut(value, *edges):
        return next((f"under {e:g}" for e in edges if value < e), f"{edges[-1]:g} or more")
    engaged = min(row["engaged"], 10)
    return (("all", ""), ("enemies on you", str(engaged) if engaged < 6 else "6-7" if engaged < 8 else "8+"),
            ("enemies in reach", cut(row["near"], 1, 2, 3, 5, 7, 9)), ("enemies in melee", cut(row["swinging"], 1, 2, 3, 5, 7, 9)),
            ("mana", cut(row["mana"], .1, .2, .35, .5, .7, .85)), ("health", cut(row["health"], .35, .5, .7, .9)),
            ("target", "?" if row["target"] is None else cut(row["target"], .2001, .5)), ("second", cut(row["t"], 3, 6, 12, 25)),
            ("last of a pack", str(row["engaged"] == 1 < row["peak"])), ("moving", str(row["moving"])),
            ("others' threat on it", cut(row["lead"], .5, .8, 1.0)), ("enemies lost", str(min(row["lost"], 2))),
            ("seal left", cut(row["seal_left"], .1, 5, 10)), ("Holy Shield charges", str(row["shield"])),
            ("Holy Shield ready in", cut(row[f"{ps.SHIELD} in"], .1, 2, 5)), ("Judgement ready in", cut(row[f"{ps.JUDGE} in"], .1, 2, 5)),
            ("Holy Strike ready in", cut(row[f"{ps.STRIKE} in"], .1, 2, 5)), ("*seconds left", cut(row["left"], 4, 8, 15, 30)),
            ("*enemies to come", str(min(row["coming"], 2))))


def looks_report(rows, mana_price, least=0.15, show=60):
    """Conditions whose choice gains, by the size of the gain over a run. Found on one half of the runs and shown with the
    other half's: a finding by chance falls back to nothing there."""
    level = rows[0]["template"]
    weights = dict(zip((id(r) for r in rows), rt.weights(rows, level)))
    trials = len(rows[0]["played"][BASE])
    whole = {f: math.fsum(weights[id(r)] * t["all"][f] for r in rows for t in r["played"][BASE]) / trials
             for f in ("survival", "threat")}
    halves = run_orders.halves(rows)
    side = {id(r): k for k, part in enumerate(halves) for r in part}
    sums: dict = defaultdict(lambda: [defaultdict(float), defaultdict(float), 0])
    for r in rows:
        w = weights[id(r)] / (trials * r["share"])
        for row in r["looks"]:
            group = side[id(r)], (r["start"], row["pull"], row["trial"])
            band = next(b for least_, b in whole_openers.shown(row["kind"]) if row["engaged"] >= least_)
            for option, (cost, threat, mana_left) in row["gains"].items():
                gain = -(cost - mana_price[0] * mana_left), threat + mana_price[1] * mana_left
                for condition in bins(row):
                    cell = sums[band, row["first"], option, *condition]
                    cell[0][group] += w * gain[0]
                    cell[1][group] += w * gain[1]
                    cell[2] += 1

    def stats(groups, half, total):
        values = [v for (s, _), v in groups.items() if half is None or s == half]
        n = len(values)
        if n < 8:
            return 0.0, math.inf
        mean = math.fsum(values)
        # The sum over pulls and trials; its error from their spread, pulls taken as independent.
        return 100 * mean / total, 200 * math.sqrt(math.fsum((v - mean / n) ** 2 for v in values)) / total
    lines = [f"{sum(len(r['looks']) for r in rows)} moments, {trials} trials, share {rows[0]['share']:g}. Gains in percent of a run's survival cost "
             f"({whole['survival']:.1f} pools; plus is less cost) and threat, mana priced at {mana_price[0]:.6f} pools and "
             f"{mana_price[1]:.3f} threat a point. ± is two standard errors over pulls.", "",
             "| Order | It casts | Instead | Condition | Moments a run | Cost | Threat | Cost, earlier half | Cost, later half |",
             "|---|---|---|---|---:|---:|---:|---:|---:|"]
    found = []
    for key, (cost, threat, n) in sums.items():
        c, t = stats(cost, None, whole["survival"]), stats(threat, None, whole["threat"])
        if c[0] - c[1] > 0 and c[0] > least or t[0] - t[1] > 0 and t[0] > 2 * least and c[0] + c[1] > 0:
            found.append((c[0] + t[0] / 2, key, n, c, t, *(stats(cost, k, whole["survival"]) for k in (0, 1))))
    for _, key, n, *cells in sorted(found, key=lambda f: -f[0])[:show]:
        band, made, option, name, value = key
        lines.append(f"| {band} | {made} | {option} | {name} {value} | {n / trials / rows[0]['share'] / len(rows):.0f} | "
                     + " | ".join(f"{a:+.2f} ± {b:.2f}" for a, b in cells) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("study", choices=("looks", "arms", "report"))
    parser.add_argument("logs", nargs="*", type=Path)
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--runs", type=int, default=8)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--share", type=float, default=.2, help="Share of the free global cooldowns looked at")
    parser.add_argument("--looks", type=int, default=3, help="Dice for each choice")
    parser.add_argument("--price", type=float, nargs=2, default=(0.0, 0.0), metavar=("COST", "THREAT"),
                        help="What a point of mana left is worth, from an arms report")
    parser.add_argument("--arms", nargs="+", help="Only the arms whose name holds one of these texts")
    parser.add_argument("--kills", choices=("log", "whole", "each"), default="each", help="How enemies die (research/whole_kills.py)")
    parser.add_argument("--panel", action="store_true", help="arms: against exactly what the panel shows in a dungeon")
    parser.add_argument("--drain", type=float, default=0.0, help="arms: mana added to every pull's start, less with a minus")
    args = parser.parse_args()
    if args.study == "report":
        rows = [row for path in args.logs for row in json.loads(path.read_text(encoding="utf-8"))]
    else:
        from research import flip_trials
        files = flip_trials.find(args.inputs)
        jobs = [(args.study, files.export, files.saved, files.history, log, files.rotation, args.runs, args.seed,
                 (args.share, args.looks), args.arms, args.kills, args.panel, args.drain) for log in args.logs]
        with multiprocessing.Pool(min(args.workers, len(jobs))) as pool:
            rows = [row for part in pool.imap(log_job, jobs, chunksize=1) for row in part]
        rows.sort(key=lambda r: r["start"])
        args.out.write_text(json.dumps(rows), encoding="utf-8")
    print(looks_report(rows, args.price) if rows[0]["study"] == "looks" else arms_report(rows))


if __name__ == "__main__":
    main()
