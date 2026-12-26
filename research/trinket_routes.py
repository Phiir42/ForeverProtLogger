r"""Which trinkets to wear outdoors, alone or with a priest: whole routes with uses, procs and exchanges between fights.

    python -m research.trinket_routes --export EXPORT --sv SAVE --enemies solo-enemies.json --out FILE.json
        [--scenes TEXT ...] [--only TEXT ...] [--chains 120] [--rolls 0] [--workers 3]
    python -m research.trinket_routes --report FILE.json

Plays the routes of solo_play.py with the trinkets of trinket_kits.py. You start rested and fight FIGHTS times. Mana, health,
cooldowns, buffs and the seconds a trinket still needs carry over. You exchange trinkets while you walk or sit. Every plan
meets the same enemies on the same dice, so two plans are compared fight by fight.

A Scene is one kind of outdoor play. A plan says which trinkets you carry (trinket_kits.Plan) and when you use the two that
have a use. Assumptions are those of the two modules above. The character wears no trinket at first: what the snapshot's
trinkets give is taken off the sheet.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
import json
import math
import multiprocessing
from pathlib import Path
import random
from statistics import fmean, stdev
import sys

from model import biomes, enchants, model_modes
from model import pull_sim as ps
from pipeline import fpl_common, fpl_sv, priority_comparison, pull_replay
from pipeline.generated import write_atomic
from research import solo_play as solo, trinket_kits as tk

EPS = 1e-9
FOREST = biomes.biomes_of("Feralas")
PLAIN = biomes.biomes_of("Blasted Lands")
# The order for playing alone that the panel shows (RotationSolo.lua).
ONE = ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND, ps.HAMMER
PACK = ONE[:-1]
SOLO = solo.Plan(solo.Play(ONE, solo.RETRIBUTION, spare=.4), solo.Play(PACK, solo.RETRIBUTION, spare=.4))


@dataclass(frozen=True)
class Partner:
    """A priest who goes with you: damage a second on your target and on each other enemy from `delay` seconds on, and the
    healer model. pool: seconds of drinking that a whole pool of the priest's mana costs you both."""
    dps: float = 0.
    cleave: float = 0.
    delay: float = 2.
    healer: ps.Healer | None = None
    pool: float = 0.


@dataclass(frozen=True)
class Scene:
    """sizes: the enemies of a fight, one of them drawn each time. below: how many levels under yours an enemy is, from and
    to. health, hits: multiples of the ordinary outdoor enemy's. demons: the share of enemies that are Demons."""
    name: str
    sizes: tuple = (1, 1, 1, 2, 3)
    below: tuple = (0, 3)
    health: float = 1.
    hits: float = 1.
    demons: float = 0.
    zone: tuple = PLAIN
    pause: float = 20.
    gather: float = 0.
    plan: solo.Plan = SOLO
    partner: Partner | None = None


def scenes():
    base = (Scene("mixed"), Scene("single", (1,)), Scene("packs of 3", (3,), gather=solo.GATHER),
            Scene("elite", (1,), health=2.5, hits=1.8, pause=60.),
            Scene("area farming, 6 enemies 10 levels lower", (6,), (9, 11), gather=2., pause=60.))
    out = []
    for s in base:
        for forest in (False, True):
            for demons in (0., 1.):
                out.append(replace(s, name=s.name + (", forest" if forest else "") + (", Demons" if demons else ""),
                                   zone=FOREST if forest else PLAIN, demons=demons))
    return out


def meet(scene, enemies, level, rng, count, first=0.):
    """count enemies that arrive within two seconds of each other, as solo_play.meet."""
    times = [first] + sorted(first + rng.uniform(0, 2) for _ in range(count - 1))
    out = []
    for t in times:
        enemy = solo.at_level(rng.choice(enemies), level - rng.randint(*scene.below))
        m = solo.mob(dict(enemy, hp=enemy["hp"] * scene.health, raw=enemy["raw"] * scene.hits,
                          other=enemy["other"] * scene.hits), t)
        out.append(replace(m, creature_type="Demon" if rng.random() < scene.demons else "Beast"))
    return tuple(out)


def presser(base, trinkets, plan):
    """The policy with the trinkets' uses. It has no emergency buttons, as in solo_play."""
    spends = {tk.E: tk.cs.Spend(tk.E, "attackers", tk.TRINKETS[tk.E].cooldown, key=tk.E, tick=140., ticks=10, every=2.)}
    return tk.Presser(base, (), spends, trinkets=trinkets, plan=plan)


class Dresser:
    """The sheets of one character, made once for each set of trinkets."""

    def __init__(self, kit, steps):
        self.kit, self.steps, self.made = kit, steps, {}

    def sheet(self, aura, worn, zone, up=frozenset(), extra=()):
        key = aura, worn, zone, up, extra
        if key not in self.made:
            chosen = [tk.TRINKETS[n] for n in sorted(worn)]
            if up:
                stats = {}
                for t in chosen:
                    if t.name in up:
                        double = 2. if t.doubled and not t.chance and biomes.in_biome(t.doubled, zone) else 1.
                        stats = model_modes.plus(stats, {s: v * double for s, v in t.buff})
                made = tk.with_stats(self.sheet(aura, worn, zone, extra=extra), stats, self.steps)
            else:
                made = tk.with_stats(self.kit.sheet(aura), tk.worn_stats(chosen, zone, extra), self.steps)
            self.made[key] = made
        return self.made[key]


def encounter(sheet, mobs, partner):
    template = pull_replay.described_pull(sheet, dict(MOB_SPEED=2., MOB_LVL=1, MOB_ARMOR=0, MOB_RAW_HIT=1), 1, 20.)[1]
    enc = replace(template, mobs=mobs, max_seconds=900., behind_share=ps.band_behind(len(mobs)))
    if partner:
        enc = replace(enc, group_dps=partner.dps, group_cleave_dps=partner.cleave, group_delay=partner.delay,
                      healer=partner.healer)
    return enc


def fight(dresser, scene, plan, worn, mobs, state, seed):
    """(sim, Result) of one fight. state: mana, health, and what is left of cooldowns, buffs and procs at its start."""
    play = scene.plan.one if len(mobs) == 1 else scene.plan.pack
    sheet = dresser.sheet(play.aura, worn, scene.zone, extra=plan.extra)
    enc = encounter(sheet, mobs, scene.partner)
    cost = sheet.spells[play.opener].cost
    sealed = state["mana"] >= cost
    start = ps.Start(mana=state["mana"] - cost * sealed, seal=play.opener if sealed else None, health=state["health"],
                     cooldowns={k: v for k, v in state["ready"].items() if v > 0},
                     since_spend=ps.AURA_GCD if sealed else None)
    policy = priority_comparison.policy_for(play.order, play.reserve, sheet.spells)
    if play.spare:
        policy.reserve.update({n: max(policy.reserve.get(n, 0.), play.spare * sheet.char["MANA"]) for n in solo.COSTLY})
    trinkets = tuple(tk.TRINKETS[n] for n in sorted(worn))
    sim = tk.KitPull(sheet, enc, start, presser(policy, trinkets, plan), (), seed)

    def other(up):
        return ps.Pull(dresser.sheet(play.aura, worn, scene.zone, up, plan.extra), enc, start, None, (), seed)
    sim.wear(trinkets, other, scene.zone, seed, state["buffs"], state["procs"])
    result = sim.run()
    if result.died_at is None and len(result.deaths) != len(mobs):
        raise ValueError(f"A fight did not end within {enc.max_seconds:g} s.")
    return sim, result


def route(dresser, scene, plan, seed, fights=solo.FIGHTS):
    """One route. each: the seconds of fighting, sitting and dying for each fight won, without the pauses."""
    rng, kit = random.Random(seed), dresser.kit
    level = kit.setup.char["LEVEL"]
    worn = frozenset(plan.carry[:2])

    def tops():
        c = dresser.sheet(scene.plan.one.aura, worn, scene.zone, extra=plan.extra).char
        return c["MANA"], c["HP"]
    mana, health = tops()
    clock = ended = 0.                       # seconds since the start of the route
    ready, ability, buffs, procs = {}, {}, {}, {}      # the second at which each ends
    seconds = sitting = priest = 0.
    won = exchanges = 0
    uses: dict[str, int] = {}
    lows, starts, free = [], [], None
    for n in range(fights):
        # Drawn before anything the plan decides, so every plan meets the same enemies.
        count = rng.choice(scene.sizes)
        mobs = meet(scene, kit.enemies, level, rng, count)
        if free is not None:
            most, full = tops()
            if mana < scene.plan.drink * most or health < scene.plan.eat * full:
                sat = max((most - mana) / kit.drink, (full - health) / kit.food)
                mana, health = most, full
                clock, seconds, sitting = clock + sat, seconds + sat, sitting + sat
            before = worn
            worn, count_of = tk.exchange(plan, [(free, clock)], worn, ready, ended, seed * 100 + n)
            exchanges += count_of
            if worn != before:
                # A trinket that gave Stamina or Intellect takes its share of your health and mana along.
                now = tops()
                mana, health = min(mana, now[0]), health * now[1] / full
                buffs = {k: v for k, v in buffs.items() if k in worn & before}
        starts.append((mana, health))
        state = dict(mana=mana, health=health, ready={k: v - clock for k, v in (ability | ready).items() if v > clock},
                     buffs={k: v - clock for k, v in buffs.items() if v > clock},
                     procs={k: v - clock for k, v in procs.items() if v > clock})
        sim, result = fight(dresser, scene, plan, worn, mobs, state, seed * 100 + n)
        for name, times in sim.trinket_uses.items():
            uses[name] = uses.get(name, 0) + times
        length = result.seconds + scene.gather * (count - 1)
        priest += result.healing.get("healer_mana", 0.)
        seconds += length
        began, clock = clock, clock + length
        lows.append(0. if result.died_at is not None else sim.lowest_share if sim.lowest_share is not None
                    else result.health_min / sim.max_hp)
        ready.update({k: began + v for k, v in sim.ready.items() if k in tk.TRINKETS})
        procs.update({k: began + v for k, v in sim.proc_ready.items()})
        if result.died_at is not None:
            seconds += solo.DEATH_SECONDS
            clock += solo.DEATH_SECONDS
            mana, health = tops()
            ability, buffs, free, ended = {}, {}, clock, clock
            clock += scene.pause
            continue
        won += 1
        ability = {k: began + v for k, v in sim.ready.items() if k not in tk.TRINKETS}
        buffs = {k: began + v for k, v in sim.buffs.items()}
        most, full = tops()
        # Spirit gives mana again five seconds after the last cast.
        idle = max(0., scene.pause - max(0., 5. - (sim.now - sim.last_spend)))
        regen = kit.health_rate + sum(tk.TRINKETS[k].hp5 for k in worn) / 5
        mana = min(most, result.mana_end + sim.base_mps * scene.pause + sim.spirit_mps * idle)
        health = min(full, sim.health * full / sim.max_hp + regen * scene.pause)
        free, ended = clock, clock
        clock += scene.pause
    if scene.partner:
        seconds += priest * scene.partner.pool
    return dict(each=seconds / max(won, 1), sitting=sitting / fights, died=fights - won, low=fmean(lows),
                least=sorted(lows)[0], exchanges=exchanges, uses=uses, priest=priest, starts=starts)


def stressed(dresser, scene, plan, starts, count, rolls=0):
    """[lowest health share, 0 for a death] of fights that one more enemy joins, two when you fight one. They begin with the
    mana and health of the plan's routes and every trinket ready."""
    out = []
    worn, level = frozenset(plan.carry[:2]), dresser.kit.setup.char["LEVEL"]
    for n in range(count):
        rng = random.Random(rolls * 7_000_003 + n)
        size = rng.choice(scene.sizes)
        mobs = meet(scene, dresser.kit.enemies, level, rng, size)
        mobs += meet(scene, dresser.kit.enemies, level, rng, solo.UNEXPECTED[size > 1], 12.)
        mana, health = starts[n % len(starts)]
        state = dict(mana=mana, health=health, ready={}, buffs={}, procs={})
        sim, result = fight(dresser, scene, plan, worn, mobs, state, rolls * 7_000_003 + n)
        out.append(0. if result.died_at is not None else sim.lowest_share if sim.lowest_share is not None
                   else result.health_min / sim.max_hp)
    return out


# ----- plans, jobs and report -----

def with_uses(plans, ways):
    """Each plan that carries a trinket with a use, once for each way to use it. ways: {title: ((trinket, way), ...)}"""
    out = {}
    for name, plan in plans.items():
        useful = {frozenset((t, w) for t, w in way if t in plan.carry): title for title, way in reversed(ways.items())}
        for chosen, title in reversed(useful.items()):
            out[f"{name} [{title}]" if chosen else name] = replace(plan, use=tuple(sorted(chosen)))
    return out


WAYS = {"at once": ((tk.E, "ready"), (tk.BANANA, "ready")), "from 2 enemies": ((tk.E, "fight"), (tk.BANANA, "fight")),
        "Essence at once, Banana hurt": ((tk.E, "ready"), (tk.BANANA, "hurt"))}

_state: dict = {}


def _steps(model):
    return lambda setup: model.stat_steps(setup.char, {}, setup.talents, setup.values)


def _adopt(kit):
    from pipeline import fpl_build
    _state["dress"] = Dresser(kit, _steps(fpl_build.load_model()))


def _job(job):
    scene, name, plan, chains, stress = job
    dresser = _state["dress"]
    rows = [route(dresser, scene, plan, c) for c in chains]
    starts = [s for r in rows for s in r.pop("starts")]
    lows = stressed(dresser, scene, plan, starts, stress, chains[0]) if stress else []
    return scene.name, name, rows, lows


def bare(data, zone):
    """(the export's data without worn trinkets, what those give on the sheet)."""
    worn = [r for r in data["items"]["equipped"] if r["slot"] in (13, 14)]
    stats: dict = {}
    for r in worn:
        known = tk.TRINKETS.get(r["name"])
        stats = model_modes.plus(stats, tk.worn_stats([known], zone) if known else enchants.base_item(r).get("stats") or {})
    items = dict(data["items"], equipped=[r for r in data["items"]["equipped"] if r["slot"] not in (13, 14)])
    return dict(data, items=items), stats, [r["name"] for r in worn]


def changes(rows, base):
    """(mean, change, 2 standard errors) of a list of paired numbers."""
    d = [a - b for a, b in zip(rows, base, strict=True)]
    return fmean(rows), fmean(d), 2 * stdev(d) / math.sqrt(len(d)) if len(d) > 1 else math.nan


def summary(found, base):
    out = {}
    for scene, plans in found.items():
        old, old_low = plans[base]
        for name, (rows, lows) in plans.items():
            row = {k: changes([r[k] for r in rows], [r[k] for r in old]) for k in ("each", "died", "low", "priest", "exchanges")}
            row["stress"] = changes(lows, old_low) if lows else (math.nan,) * 3
            row["stress died"] = changes([float(x <= 0) for x in lows], [float(x <= 0) for x in old_low]) if lows else (math.nan,) * 3
            row["uses"] = {n: fmean(r["uses"].get(n, 0) for r in rows) for n in tk.TRINKETS if any(n in r["uses"] for r in rows)}
            out.setdefault(scene, {})[name] = row
    return out


def report(doc, most=None):
    yield f"# Trinkets on outdoor routes: level {doc['level']:g}, snapshot {doc['snapshot']}"
    yield ""
    yield (f"{doc['chains']} routes of {doc['fights']} fights and {doc['stress']} fights with more enemies, rolls {doc['rolls']}. "
           f"Changes against \"{doc['base']}\", ± two standard errors. Seconds for each fight won: fighting, sitting, dying.")
    for scene, plans in doc["summary"].items():
        b = plans[doc["base"]]
        yield ""
        yield (f"## {scene}: base {b['each'][0]:.2f} s, {b['died'][0]:.3f} deaths a route, lowest health {b['low'][0]:.0%}, "
               f"with more enemies {b['stress'][0]:.0%} and {b['stress died'][0]:.1%} deaths")
        yield ""
        yield "| Plan | Time % | Deaths a route | Lowest health, points | With more: health | With more: deaths, points | Changes | Uses |"
        yield "|---|---|---|---|---|---|---|---|"
        rows = sorted(plans.items(), key=lambda x: x[1]["each"][1])
        for name, r in rows[:most]:
            t = 100 / b["each"][0]
            used = ", ".join(f"{n.split()[0]} {u:.1f}" for n, u in r["uses"].items())
            yield (f"| {name} | {t * r['each'][1]:+.2f} ± {t * r['each'][2]:.2f} | {r['died'][1]:+.3f} ± {r['died'][2]:.3f} | "
                   + " | ".join(f"{100 * r[k][1]:+.1f} ± {100 * r[k][2]:.1f}" for k in ("low", "stress", "stress died"))
                   + f" | {r['exchanges'][0]:.1f} | {used} |")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--export", type=Path)
    p.add_argument("--sv", type=Path)
    p.add_argument("--enemies", type=Path, default=solo.ENEMIES)
    p.add_argument("--worn-in", default="Blasted Lands", help="the zone in which the snapshot was taken")
    p.add_argument("--scenes", nargs="+", help="scenes whose names contain one of these")
    p.add_argument("--only", nargs="+", help="plans whose titles contain one of these, beside the base")
    p.add_argument("--chains", type=int, default=solo.CHAINS)
    p.add_argument("--stress", type=int, default=0, help="fights with unexpected enemies for each plan")
    p.add_argument("--rolls", type=int, default=0, help="another number gives other enemies and dice")
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--out", type=Path)
    p.add_argument("--report", type=Path)
    a = p.parse_args(argv)
    if a.report:
        print("\n".join(report(json.loads(a.report.read_text(encoding="utf-8")))))
        return
    consts = fpl_common.load_constants()
    data, stats, names = bare(model_modes.load_inputs(a.export), biomes.biomes_of(a.worn_in))
    kit, ch = solo.solo_kit(data, fpl_sv.load_sv(a.sv), consts, json.loads(a.enemies.read_text(encoding="utf-8")))
    kit = replace(kit, setup=tk.with_stats(kit.setup, {k: -v for k, v in stats.items()}, _steps(ch.model)))
    print(f"taken off: {names}", file=sys.stderr, flush=True)
    base = f"{tk.M} + {tk.J}"
    chosen = with_uses(tk.owned_plans(), WAYS)
    if a.only:
        chosen = {n: q for n, q in chosen.items() if n == base or any(x in n for x in a.only)}
    todo = [s for s in scenes() if not a.scenes or any(x in s.name for x in a.scenes)]
    size, first = 20, a.rolls * 1_000_003
    parts = [range(first + k, first + min(k + size, a.chains)) for k in range(0, a.chains, size)]
    jobs = [(s, n, q, part, a.stress // len(parts)) for s in todo for n, q in chosen.items() for part in parts]
    found: dict = {s.name: {n: ([], []) for n in chosen} for s in todo}
    slim = replace(kit, blessings={})
    with ProcessPoolExecutor(a.workers, mp_context=multiprocessing.get_context("spawn"), initializer=_adopt,
                             initargs=(slim,)) as pool:
        for k, (scene, name, rows, lows) in enumerate(pool.map(_job, jobs, chunksize=4)):
            found[scene][name][0].extend(rows)
            found[scene][name][1].extend(lows)
            if k % 500 == 0:
                print(f"{k} of {len(jobs)}", file=sys.stderr, flush=True)
    doc = dict(level=ch.char["LEVEL"], snapshot=ch.snap["id"], chains=a.chains, fights=solo.FIGHTS, stress=a.stress, rolls=a.rolls,
               base=base, summary=summary(found, base))
    if a.out:
        write_atomic(a.out, json.dumps(doc))
    print("\n".join(report(doc)))


if __name__ == "__main__":
    main()
