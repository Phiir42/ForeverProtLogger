"""How much can go wrong before you die, and does the answer change what to wear, cast or press?

The build compares choices on ordinary pulls, where a simulated death is too rare to rank anything. This study plays the
same near-level pulls with something going wrong (SCENARIOS): a healer who is late, away or dead, harder hits, extra
enemies, a silence, a long cooldown already spent, and several of these together. Every option meets the same random
rolls and the same trouble, so a difference is a pull that one option survives and the other doesn't.

    python -m research.adversity --inputs FOLDER --out REPORT.md --json REPORT.json [--sample 60] [--runs 8]
        [--scenarios KEY ...] [--groups play stats cues] [--ladder]

--inputs is a folder as research.flip_maps reads it. Nothing here changes advice.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
import json
import math
import multiprocessing
from pathlib import Path
from random import Random
from statistics import fmean

from model.pull_events import EPS, EV_SELF_HEAL, EV_WAKE
from model.pull_healer import HealerState
from model.pull_init import random_stream
from pipeline import aura_comparison as auras
from pipeline import enemy_lifetimes
from pipeline import live_encounters as le
from pipeline import pull_replay as replay
from pipeline import sim_pool
from pipeline.survival_cost import survival_costs
from research import flip_assumptions as fa
from research import flip_trials as ft

ps = replay.ps

POTION = "Healing potion"
# Health of a Superior Healing Potion, which he carries (config/consumables.yaml: 875 to 1125). --potion sets it.
POTION_HEAL = 1000.
# Shares of health under which a trial counts as a near miss.
NEAR = (.35, .20)


@dataclass(frozen=True)
class Trouble:
    """What goes wrong in a pull. healer_out: (when, seconds) without a new cast of the healer, where `when` is a share of
    the recorded pull drawn between two bounds, or "needed" for the moment your health first falls under NEEDED. you_out:
    the same for your own casts. cooling: spells and items already spent. reaction: seconds until you press a cue. miss:
    the chance that you never see a cue. The rest changes the enemies or the healer: damage, adds, late, attacked."""
    key: str
    title: str
    healer_out: tuple | None = None
    you_out: tuple | None = None
    cooling: tuple = ()
    reaction: float = ps.REACTION
    damage: float = 1.
    adds: float = 0.
    late: float = 1.
    attacked: bool | None = None


NEEDED = .70
ANYWHERE = (0., .7)
FOREVER = 1e6
# Judgements, harsher and commoner than the logs: of 948 healed pulls, the healer died in 4 and 41 had 8 s or more without
# a heal under 60% health. Control over you lasted a median 2 s. Enemies that came later came at a median 18 to 23 s.
SCENARIOS = (
    Trouble("ordinary", "Nothing goes wrong"),
    Trouble("late", "Healer waits for 30% more missing health", late=1.3),
    Trouble("attacked", "Enemies on the healer", attacked=True),
    Trouble("gap", "Healer away for 8 s", healer_out=(ANYWHERE, 8.)),
    Trouble("dead", "Healer dead from a random moment on", healer_out=(ANYWHERE, FOREVER)),
    Trouble("hard", "Enemies hit 35% harder", damage=1.35),
    Trouble("adds", "Half as many enemies again, 8 to 15 s in", adds=.5),
    Trouble("silence", "You can't cast for 6 s", you_out=(ANYWHERE, 6.)),
    Trouble("spent", "Templar's Bulwark and Lay on Hands spent, slow reaction", cooling=(ps.BULWARK, ps.LAY_ON_HANDS),
            reaction=1.5),
    Trouble("together", "Adds, 20% harder hits, healer away for 8 s, Bulwark spent", healer_out=(ANYWHERE, 8.),
            adds=.5, damage=1.2, cooling=(ps.BULWARK,), reaction=1.),
)
BY_KEY = {s.key: s for s in SCENARIOS}
# The reserve ladders: how long the healer can be away from the moment you need it, and how much harder enemies can hit.
AWAY = (0., 4., 6., 8., 10., 12., 16., 20.)
HARDER = (1., 1.25, 1.5, 1.75, 2., 2.5)


# The pull with trouble


class AwayHealer(HealerState):
    """The group's healer with a stretch in which it starts nothing. Heals under way land and a Renew goes on. What it
    draws doesn't change, so its other decisions are those of the untroubled run."""

    away = (math.inf, math.inf)
    woken = False

    def act(self, now, health):
        begins, ends = self.away
        if not begins <= now < ends:
            return super().act(now, health)
        self.mend_due = False
        if self.woken or ends >= FOREVER:
            return []
        self.woken = True
        return [(ends, "free", 0.0)]


class TroubledPull(ps.Pull):
    """A pull in which the healer or you are out of action for a while (Trouble)."""

    def __init__(self, setup, encounter, start, policy, seed, trouble, length, casts=()):
        super().__init__(setup, encounter, start, policy, casts, seed)
        rng = random_stream(seed, "trouble")
        self.trouble = trouble
        self.you_out = (math.inf, math.inf)
        healer, you = rng.random(), rng.random()
        if self.healer:
            self.healer.__class__ = AwayHealer
            if trouble.healer_out:
                self.healer.away = self._window(trouble.healer_out, healer, length)
        if trouble.you_out:
            self.you_out = self._window(trouble.you_out, you, length)
            if self.you_out[1] < encounter.max_seconds:
                self.schedule(self.you_out[1], EV_WAKE, "policy")
        self.needed = trouble.healer_out is not None and trouble.healer_out[0] == "needed"
        self.near_seconds = 0.
        self.since = 0.

    @staticmethod
    def _window(out, roll, length):
        when, seconds = out
        if when == "needed":
            return math.inf, math.inf
        begins = (when[0] + (when[1] - when[0]) * roll) * length
        return begins, begins + seconds

    def _advance(self, to):
        if self.health is not None and self.health < NEAR[0] * self.max_hp:
            self.near_seconds += max(0., to - self.now)
        super()._advance(to)

    def _healer_acts(self, when):
        if self.needed and self.healer.away[0] == math.inf and self.health < NEEDED * self.max_hp:
            self.healer.away = when, when + self.trouble.healer_out[1]
        super()._healer_acts(when)


class Player(ps.Priority):
    """The installed order with the emergency cues in front of it, as carried_runs.Ladder plays them, and with a potion.
    rules: (name, share of health, names that must be spent first). A rule named in `opening` goes out at once in a pull
    with at least that many enemies on you. Nothing is cast while you are out of action."""

    def __init__(self, base, rules, reaction, opening=()):
        super().__init__(())
        self.base, self.rules, self.reaction, self.opening = base, tuple(rules), reaction, dict(opening)
        self.sim = None

    def ready(self, sim, name):
        if name == POTION:
            return not self.drunk
        return name in sim.spells and sim.usable(name, check_mana=False)

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.below, self.drunk = sim, {}, POTION in sim.trouble.cooling
        if sim.you_out[0] <= sim.now < sim.you_out[1] - EPS:
            return
        if sim.health is not None and sim.died_at is None:
            for i, (name, share, spent) in enumerate(self.rules):
                if name != POTION and name not in sim.spells or any(self.ready(sim, n) for n in spent):
                    continue
                if sim.engaged >= self.opening.get(name, math.inf):
                    pass
                elif sim.health >= share * sim.max_hp:
                    self.below.pop(i, None)
                    continue
                else:
                    since = self.below.setdefault(i, sim.now)
                    if sim.now + EPS < since + self.reaction:
                        sim.wake_at(since + self.reaction)
                        continue
                if name == POTION:
                    if not self.drunk and sim.casting is None:
                        self.drunk = True
                        for key in ("self", "self_over"):
                            sim.healing.setdefault(key, 0.)
                        sim.casts.append((sim.now, POTION))
                        sim.schedule(sim.now, EV_SELF_HEAL, sim.setup.values["POTION_HEAL"])
                elif sim.usable(name) and sim.cast(name):
                    self.below.pop(i, None)
                    break
        self.base(sim)


def _arriving(mob, at, life):
    """A copy of an enemy that arrives at `at` and that the group kills `life` seconds later, hitting as often and as
    hard as the original did."""
    first, last = mob.arrive, mob.party.end
    move = lambda pairs: tuple((t - first, a) for t, a in pairs if t >= first)
    still = replace(mob, arrive=0., focus_at=None, retarget=(), heals=(), guid=None,
                    party=replace(mob.party, times=tuple(max(0., t - first) for t in mob.party.times), end=last - first),
                    swing_times=tuple(t - first for t in mob.swing_times or () if t >= first),
                    swing_bases=(), behind=(), magic_hits=move(mob.magic_hits), other_hits=move(mob.other_hits),
                    contacts=tuple(t - first for t in mob.contacts if t >= first))
    grown = fa.stretched(still, life / max(1e-3, last - first))
    late = lambda pairs: tuple((t + at, a) for t, a in pairs)
    return replace(grown, arrive=at, party=replace(grown.party, times=tuple(t + at for t in grown.party.times),
                                                   end=grown.party.end + at),
                   swing_times=tuple(t + at for t in grown.swing_times or ()), magic_hits=late(grown.magic_hits),
                   other_hits=late(grown.other_hits), contacts=tuple(t + at for t in grown.contacts))


def _again(mob, at):
    """A copy of an enemy of a recorded pull that arrives at `at` and stays, hits and leaves as the original did."""
    by = at - mob.arrive
    late = lambda pairs: tuple((t + by, a) for t, a in pairs)
    return replace(mob, arrive=at, leave=mob.leave + by, focus_at=None, retarget=(), heals=(), guid=None, stuns=(),
                   swing_times=None if mob.swing_times is None else tuple(t + by for t in mob.swing_times),
                   magic_hits=late(mob.magic_hits), other_hits=late(mob.other_hits),
                   contacts=tuple(t + by for t in mob.contacts))


def with_adds(enc, share, pull):
    """The pull with `share` as many ordinary enemies again (at least one), which arrive together 8 to 15 s in, but not
    after two thirds of it. The group turns to them after the others and kills one in the pull's own time for one. In a
    recorded pull, whose enemies leave at fixed seconds, each stays as long as the one it copies did."""
    source = [m for m in enc.mobs if not m.boss and m.party and m.party.end > m.arrive]
    rng = Random(f"adds {pull}")
    if recorded := [m for m in enc.mobs if not m.boss and m.leave is not None and m.leave > m.arrive]:
        at = min(8 + 7 * rng.random(), max(m.leave for m in recorded) * 2 / 3)
        mobs = (*enc.mobs, *(_again(recorded[rng.randrange(len(recorded))], at)
                             for _ in range(max(1, round(share * len(enc.mobs))))))
        return replace(enc, mobs=mobs, max_seconds=max(enc.max_seconds, *(m.leave or 0. for m in mobs)))
    if not source:
        return enc
    end = max(m.party.end for m in enc.mobs)
    each = max(4., end / len(enc.mobs)) if len(enc.mobs) > 1 else max(8., end)
    at = min(8 + 7 * rng.random(), end * 2 / 3)
    count = max(1, round(share * len(enc.mobs)))
    more = [_arriving(source[rng.randrange(len(source))], at, end + each * (j + 1) - at) for j in range(count)]
    mobs = (*enc.mobs, *more)
    return replace(enc, mobs=mobs, max_seconds=max(enc.max_seconds, enemy_lifetimes.limit_for(mobs)))


def troubled(cases, trouble):
    """The cases with the parts of the trouble that change the enemies or the healer's habits."""
    out = []
    for i, (w, (sheet, enc, start)) in enumerate(cases):
        if trouble.adds:
            enc = with_adds(enc, trouble.adds, i)
        if trouble.damage != 1:
            enc = fa.enemy_damage(enc, trouble.damage)
        if trouble.late != 1:
            h = enc.healer
            enc = replace(enc, healer=replace(h, start_deficit=fa._waits(h.start_deficit, trouble.late),
                                              hot_deficit=fa._waits(h.hot_deficit, trouble.late)))
        if trouble.attacked is not None:
            enc = replace(enc, healer_attacked=trouble.attacked)
        if trouble.cooling:
            start = replace(start, cooldowns={**start.cooldowns, **{n: FOREVER for n in trouble.cooling if n != POTION}})
        out.append((w, (sheet, enc, start)))
    return out


# Options

CUES = ((ps.BULWARK, .70, ()), (POTION, .30, ()), (ps.LAY_ON_HANDS, .20, ()), (ps.DIVINE_SHIELD, .30, (ps.LAY_ON_HANDS,)))


def cues(**shares):
    """The installed cues with other shares by name, None to leave one out."""
    names = dict(bulwark=ps.BULWARK, potion=POTION, hands=ps.LAY_ON_HANDS, shield=ps.DIVINE_SHIELD)
    new = {names[k]: v for k, v in shares.items()}
    return tuple((n, new.get(n, s), a) for n, s, a in CUES if new.get(n, s) is not None)


@dataclass(frozen=True)
class Option:
    """One way to play or dress: the aura (None for the installed one), the order's key, the cues and a change of the
    sheet by a stat."""
    title: str
    aura: str | None = None
    key: tuple | None = None
    rules: tuple = CUES
    opening: tuple = ()
    stat: str | None = None


def cue_options():
    out = [Option("no cues at all", rules=())]
    out += [Option(f"Bulwark at {s:.0%}", rules=cues(bulwark=s)) for s in (.3, .5, .6, .85)]
    out += [Option(f"Bulwark at once with {n}+ enemies", opening=((ps.BULWARK, n),)) for n in (6, 10)]
    out += [Option("no Bulwark", rules=cues(bulwark=None))]
    out += [Option(f"Lay on Hands at {s:.0%}", rules=cues(hands=s)) for s in (.1, .3, .4, .5)]
    out += [Option(f"potion at {s:.0%}", rules=cues(potion=s)) for s in (.2, .4, .5, .6)]
    out += [Option("no potion", rules=cues(potion=None)), Option("no Divine Shield", rules=cues(shield=None))]
    out += [Option("Divine Shield at 20%, before Lay on Hands at 15%",
                   rules=((ps.BULWARK, .7, ()), (POTION, .3, ()), (ps.DIVINE_SHIELD, .2, ()),
                          (ps.LAY_ON_HANDS, .15, ())))]
    return out


def play_options(band):
    other = le.RETRIBUTION if band.aura != le.RETRIBUTION else le.DEVOTION
    keys = ft.order_keys(band)
    out = [Option(other, aura=other)] if band.armor and band.worn is not None else []
    out += [Option(ft.order_name(k, band.key), key=k) for k in keys[1:]]
    bare = tuple(n for n in band.key[0] if n != ps.SHIELD)
    return [*out, Option("without Holy Shield (a known bad choice)", key=(bare, False))]


STATS = ("Stamina", "Armor", "Block value", "Defense", "Dodge (1%)", "Strength", "Intellect")


def options(band, groups, steps):
    out = [Option("installed")]
    if "play" in groups:
        out += play_options(band)
    if "stats" in groups:
        out += [Option(f"+{steps[s][1]:g} {s}", stat=s) for s in STATS if s in steps]
    if "cues" in groups:
        out += cue_options()
    return out


def dressed(cases, band, option, steps, potion):
    """The cases on the option's aura and stats, with the defensive spells that the book holds."""
    aura = option.aura or band.aura or le.DEVOTION
    if band.armor and band.worn is not None:
        cases = auras.arm(cases, band.worn, *((0, True) if aura == le.RETRIBUTION else (band.armor, False)))
    out = []
    for w, (sheet, enc, start) in cases:
        if option.stat:
            from pipeline.gear_trials import changed
            sheet = changed(sheet, *steps[option.stat])
        out.append((w, (replace(sheet, spells={**sheet.held_spells, **sheet.spells},
                                values={**sheet.values, "POTION_HEAL": potion}), enc, start)))
    return out


# Trials


def _piece(job):
    setup, enc, start, policy, seeds, trouble, length = job
    out = []
    for seed in seeds:
        sim = TroubledPull(setup, enc, start, policy, seed, trouble, length)
        r = sim.run()
        names = [n for _, n in r.casts]
        out.append(dict(died=r.died_at is not None, lowest=max(0., r.lowest_share), near=sim.near_seconds,
                        cost=survival_costs([r], enc, setup.char["HP"])[0], threat=r.threat, seconds=r.seconds,
                        taken=r.taken["melee"] + r.taken["other"], end=0. if r.died_at else sim.health / sim.max_hp,
                        uses=[names.count(n) for n in (ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, POTION)]))
    return out


def jobs(band, option, trouble, steps, runs, potion):
    cases = troubled(dressed(band.cases, band, option, steps, potion), trouble)
    order, reserve = option.key or band.key
    for i, ((w, (sheet, enc, start)), (_, (_, before, _))) in enumerate(zip(cases, band.cases, strict=True)):
        base = replay.policy_for(order, reserve, sheet.spells)
        length = max(m.party.end if m.party else m.leave or 30. for m in before.mobs)
        yield (sheet, enc, start, Player(base, option.rules, trouble.reaction, option.opening),
               range(i * 1000, i * 1000 + runs), trouble, length)


def summary(weights, rows, base):
    """Weighted means per pull of the measures and their paired difference from the installed way, with two standard
    errors over pulls."""
    total = math.fsum(weights)

    def of(measure):
        return [fmean(measure(r) for r in pull) for pull in rows], [fmean(measure(r) for r in pull) for pull in base]
    out = {}
    measures = dict(died=lambda r: r["died"], cost=lambda r: r["cost"], lowest=lambda r: r["lowest"],
                    near35=lambda r: r["lowest"] < NEAR[0], near20=lambda r: r["lowest"] < NEAR[1],
                    near_seconds=lambda r: r["near"], threat=lambda r: r["threat"], taken=lambda r: r["taken"],
                    end=lambda r: r["end"], bulwark=lambda r: r["uses"][0], hands=lambda r: r["uses"][1],
                    shield=lambda r: r["uses"][2], potion=lambda r: r["uses"][3])
    for name, measure in measures.items():
        a, b = of(measure)
        mean = math.fsum(w * x for w, x in zip(weights, a)) / total
        d = [x - y for x, y in zip(a, b)]
        change = math.fsum(w * x for w, x in zip(weights, d)) / total
        spread = math.sqrt(math.fsum((w * (x - change)) ** 2 for w, x in zip(weights, d))) / total
        out[name] = [mean, change, 2 * spread]
    pairs = [(w, r["died"], s["died"]) for w, pull, other in zip(weights, rows, base) for r, s in zip(pull, other)]
    n = math.fsum(w for w, _, _ in pairs)
    out["saved"] = math.fsum(w for w, a, b in pairs if b and not a) / n
    out["lost"] = math.fsum(w for w, a, b in pairs if a and not b) / n
    return out


def run(world, steps, scenarios, groups, runs, potion, workers, say=print, only=()):
    """{band: {scenario: {option: summary}}}. only: play the options whose titles contain one of these."""
    out = {}
    pool = (ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) if workers > 1 else None)
    try:
        for name, band in world.bands.items():
            weights = [w for w, _ in band.cases]
            todo = [o for k, o in enumerate(options(band, groups, steps[name]))
                    if not k or not only or any(text in o.title for text in only)]
            out[name] = dict(pulls=len(band.cases), aura=band.aura, order=band.key, scenarios={})
            for trouble in scenarios:
                found = {}
                base = None
                for option in todo:
                    made = list(jobs(band, option, trouble, steps[name], runs, potion))
                    rows = list(pool.map(_piece, made, chunksize=max(1, len(made) // (4 * workers)))
                                if pool else map(_piece, made))
                    base = base or rows
                    found[option.title] = summary(weights, rows, base)
                out[name]["scenarios"][trouble.key] = found
                say(f"{name}, {trouble.key}: {100 * found['installed']['died'][0]:.1f} deaths per 100", flush=True)
    finally:
        if pool:
            pool.shutdown()
    return out


def ladder():
    return (*(Trouble(f"away {s:g}", f"Healer away {s:g} s from the moment you fall under {NEEDED:.0%}",
                      healer_out=("needed", s) if s else None) for s in AWAY),
            *(Trouble(f"harder {f:g}", f"Enemies hit {f:g} times as hard", damage=f) for f in HARDER[1:]))


def report(doc):
    yield "# What survives when something goes wrong"
    yield ""
    yield (f"Level {doc['level']}, {doc['runs']} trials a pull. Changes are against the installed way on the same rolls, "
           "± two standard errors over pulls. Deaths and near misses are per 100 pulls, cost in percent of the healer's "
           "mana pool, lowest health in points.")
    for name, band in doc["bands"].items():
        yield ""
        yield f"## {name}: {band['pulls']} pulls, {band['aura']}"
        for key, found in band["scenarios"].items():
            yield ""
            yield f"### {doc['titles'][key]}"
            yield ""
            yield "| Option | Deaths | Change | Saved / lost | Under 20% | Lowest health | Cost | Threat | Uses B/LoH/DS/P |"
            yield "|---|---:|---:|---:|---:|---:|---:|---:|---|"
            for title, r in found.items():
                def cell(k, scale=100., digits=1, r=r):
                    return f"{scale * r[k][1]:+.{digits}f} ± {scale * r[k][2]:.{digits}f}"
                threat = r["threat"][1] / (r["threat"][0] - r["threat"][1] or 1)
                uses = "/".join(f"{100 * r[k][0]:.0f}" for k in ("bulwark", "hands", "shield", "potion"))
                yield (f"| {title} | {100 * r['died'][0]:.1f} | {cell('died')} | {100 * r['saved']:.1f} / "
                       f"{100 * r['lost']:.1f} | {cell('near20')} | {cell('lowest')} | {cell('cost')} | {threat:+.1%} | {uses} |")


def stat_steps(files, world):
    """{band: {stat: (change of the sheet, step)}} of the build's own stat trials."""
    from pipeline import fpl_common, fpl_sv
    from model import model_modes
    ch = le.rt.Character(model_modes.load_inputs(files.export), fpl_sv.load_sv(files.saved), fpl_common.load_constants())
    out = {}
    for name, band in world.bands.items():
        base = band.cases[0][1][0]
        out[name] = {k: v for k, v in ch.model.stat_steps(base.char, ch.fight, base.talents, base.values).items()}
    return out


def scaled(steps, stat_scale):
    """Whole items' worth of each stat: the build's step times stat_scale."""
    return {band: {k: (delta, step * stat_scale) for k, (delta, step) in found.items()} for band, found in steps.items()}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--inputs", type=Path, required=True)
    p.add_argument("--out", type=Path)
    p.add_argument("--json", type=Path)
    p.add_argument("--print-json", action="store_true", help="also print every number on one line that starts with JSON")
    p.add_argument("--bands", nargs="+", help="play only these pull sizes")
    p.add_argument("--sample", type=int)
    p.add_argument("--runs", type=int, default=8)
    p.add_argument("--scenarios", nargs="+", choices=list(BY_KEY))
    p.add_argument("--groups", nargs="*", default=["play", "stats", "cues"], choices=["play", "stats", "cues"])
    p.add_argument("--only", nargs="+", default=(), help="play only the options whose titles contain one of these")
    p.add_argument("--reaction", type=float, help="seconds until you press a cue, in every scenario")
    p.add_argument("--ladder", action="store_true", help="play the reserve ladders in place of the scenarios")
    p.add_argument("--stat-scale", type=float, default=3.)
    p.add_argument("--potion", type=float, default=POTION_HEAL)
    p.add_argument("--workers", type=int)
    a = p.parse_args(argv)
    files = ft.find(a.inputs)
    world = ft.load(files, sample=a.sample, gear=False)
    if a.bands:
        world = replace(world, bands={k: v for k, v in world.bands.items() if k in a.bands})
    scenarios = ladder() if a.ladder else tuple(BY_KEY[k] for k in a.scenarios) if a.scenarios else SCENARIOS
    if a.reaction is not None:
        scenarios = tuple(replace(s, reaction=a.reaction) for s in scenarios)
    steps = scaled(stat_steps(files, world), a.stat_scale)
    found = run(world, steps, scenarios, a.groups, a.runs, a.potion, a.workers or sim_pool.workers(),
                only=a.only)
    doc = dict(level=world.level, runs=a.runs, bands=found, titles={s.key: s.title for s in scenarios}, gaps=world.gaps)
    if a.print_json:
        print("JSON " + json.dumps(doc, default=str))
    if a.json:
        a.json.write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    text = "\n".join(report(doc)) + "\n"
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
