r"""Which trinkets to wear outdoors, alone or with a priest: whole routes with uses, procs and exchanges between fights.

    python -m research.trinket_routes --export EXPORT --sv SAVE --setups SETUPS.json --rotation RotationData.lua --out FILE.json
        [--scenes TEXT ...] [--only TEXT ...] [--ways TEXT ...] [--chains 120] [--rolls 0] [--stress 200] [--workers 3]
        [--fights 12] [--keep SHARE ...] [--mark FACTOR] [--resolve LOW HIGH] [--pause FACTOR] [--wear ITEM]
    python -m research.trinket_routes --report FILE.json

Plays the activities of duo_play.situations() with the trinkets of trinket_kits.py. You start rested and fight
solo_play.FIGHTS times. Mana, health, cooldowns, buffs, the priest's mana and the seconds a trinket still needs carry over. You
exchange trinkets while you walk or sit. Every plan meets the same enemies on the same dice, so two plans are compared fight
by fight.

A Scene is one activity in one kind of area. A plan says which trinkets you carry (trinket_kits.Plan) and when you use the two
that have a use. Assumptions are those of the modules above. The character wears no trinket at first: what the snapshot's
trinkets give is taken off the sheet.

--keep plays each activity once for each share of mana that Consecration and Hammer of Wrath must leave, because more mana
regeneration may allow a lower one. The report then also compares the plans, each with the share that suits it best.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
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
from pipeline.replay_experiment import load_orders
from research import duo_play, solo_play as solo, trinket_kits as tk

FOREST = biomes.biomes_of("Feralas")
PLAIN = biomes.biomes_of("Blasted Lands")
KEEP = ", keeps "
ELITE = 1.6      # times the usual health. Ordinary enemies have up to solo_play.ORDINARY[1], elites two to three


@dataclass(frozen=True)
class Scene:
    """below: how many levels under yours an enemy is, from and to. kit: solo_play.Kit without trinkets."""
    name: str
    kit: solo.Kit
    plan: solo.Plan
    below: tuple = (0, solo.BELOW)
    zone: tuple = PLAIN


def scenes(kits, plan):
    """The activities, each outside and inside Forest and Grassland. kits: duo_play.situations. Packs stand GATHER seconds
    apart. Alone, a pack of 6 is ten levels lower, because five near your level kill you too often (solo-play.md)."""
    out = [Scene(n, k, plan) for n, k in kits.items()]
    for who in (n.removesuffix(" quest") for n in kits if n.endswith(" quest")):
        quest = replace(kits[f"{who} quest"], gather=solo.GATHER)
        out += [Scene(f"{who} packs of 3", replace(quest, size=3), plan)]
        out += [Scene(f"{who} packs of 5", replace(quest, size=5), plan) if quest.partner else
                Scene(f"{who} farming, 6 low enemies", replace(quest, size=6, gather=2.), plan, (9, 11))]
    return [replace(s, name=s.name + (", forest" if zone is FOREST else ""), zone=zone) for s in out for zone in (PLAIN, FOREST)]


def keeping(scene, shares):
    """The scene once for each share of mana that the costly spells must leave."""
    def play(p, share):
        return replace(p, spare=share)
    return [replace(scene, name=f"{scene.name}{KEEP}{share:.0%}", plan=replace(
        scene.plan, one=play(scene.plan.one, share), pack=play(scene.plan.pack, share))) for share in shares]


def elite(mobs):
    """Whether one of the enemies has more health than an ordinary one can have."""
    return any(m.hp > ELITE * solo.usual_health(m.level) for m in mobs)


def meet(scene, rng, enemies, count, first=0.):
    """count enemies that arrive within two seconds of each other, as solo_play.meet."""
    times = [first] + sorted(first + rng.uniform(0, 2) for _ in range(count - 1))
    level = scene.kit.setup.char["LEVEL"]
    return tuple(solo.mob(solo.at_level(rng.choice(enemies), level - rng.randint(*scene.below)), t) for t in times)


def drawn(scene, rng):
    """(the enemies of the next fight, the pause after it), as solo_play.route draws them."""
    kit = scene.kit
    count = kit.size or rng.choice(kit.counts or (1, 1, 1, 2, 3))
    elite = kit.elite_share and count == 1 and rng.random() < kit.elite_share
    return meet(scene, rng, kit.elites if elite else kit.enemies, count), rng.choice(kit.pauses or (kit.pause,))


def presser(base, trinkets, plan, boss=False):
    """The policy with the trinkets' uses. It has no emergency buttons, as in solo_play. boss: an elite, for which the
    panel's cue doesn't wait for a second enemy (addon ItemCues.lua)."""
    spends = {tk.E: tk.cs.Spend(tk.E, "attackers", tk.TRINKETS[tk.E].cooldown, key=tk.E, tick=140., ticks=10, every=2.)}
    return tk.Presser(base, (), spends, trinkets=trinkets, plan=plan, boss=boss)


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


def encounter(sheet, mobs):
    template = pull_replay.described_pull(sheet, dict(MOB_SPEED=2., MOB_LVL=1, MOB_ARMOR=0, MOB_RAW_HIT=1), 1, 20.)[1]
    return replace(template, mobs=mobs, max_seconds=900., behind_share=ps.band_behind(len(mobs)))


def fight(dresser, scene, plan, worn, mobs, state, seed):
    """(sim, Result) of one fight. state: your mana and health, the priest's mana, and what is left of cooldowns, buffs and
    procs at its start."""
    play, partner = scene.plan.one if len(mobs) == 1 else scene.plan.pack, scene.kit.partner
    sheet = dresser.sheet(play.aura, worn, scene.zone, extra=plan.extra)
    cost = sheet.spells[play.opener].cost
    sealed = state["mana"] >= cost
    start = ps.Start(mana=state["mana"] - cost * sealed, seal=play.opener if sealed else None, health=state["health"],
                     cooldowns={k: v for k, v in state["ready"].items() if v > 0},
                     since_spend=ps.AURA_GCD if sealed else None)
    trinkets = tuple(tk.TRINKETS[n] for n in sorted(worn))

    def run(enc):
        policy = priority_comparison.policy_for(play.order, play.reserve, sheet.spells)
        if play.spare:
            policy.reserve.update({n: max(policy.reserve.get(n, 0.), play.spare * sheet.char["MANA"]) for n in solo.COSTLY})
        sim = tk.KitPull(sheet, enc, start, presser(policy, trinkets, plan, elite(mobs)), (), seed)

        def other(up):
            return ps.Pull(dresser.sheet(play.aura, worn, scene.zone, up, plan.extra), enc, start, None, (), seed)
        sim.wear(trinkets, other, scene.zone, seed, state["buffs"], state["procs"])
        return sim, sim.run()
    alone = encounter(sheet, mobs)
    sim, result = run(solo._helped(alone, partner, state["priest"]) if partner else alone)
    if partner and sim.healer and result.died_at is None:
        # A heal takes the time of an attack, as in solo_play.fight.
        busy = solo.helped(partner, sim, result, state["priest"])[1]
        if busy:
            sim, result = run(solo._helped(alone, partner, state["priest"], 1 - min(.9, busy / result.seconds)))
    if result.died_at is None and len(result.deaths) != len(mobs):
        raise ValueError(f"A fight did not end within {alone.max_seconds:g} s.")
    return sim, result


def lowest(sim, result):
    if result.died_at is not None:
        return 0.
    return sim.lowest_share if sim.lowest_share is not None else result.health_min / sim.max_hp


def route(dresser, scene, plan, seed, fights=None):
    """One route. each: the seconds of fighting, sitting and dying for each fight won, without the pauses."""
    fights = fights or solo.FIGHTS
    rng, kit, partner = random.Random(seed), scene.kit, scene.kit.partner
    worn = frozenset(plan.carry[:2])

    def tops():
        c = dresser.sheet(scene.plan.one.aura, worn, scene.zone, extra=plan.extra).char
        return c["MANA"], c["HP"]
    mana, health = tops()
    theirs, gift = (partner.mana, partner.gifts.get(scene.plan.gift, 0.)) if partner else (0., 0.)
    clock = free = 0.                       # seconds since the start of the route, and when the last fight ended
    ready, ability, buffs, procs = {}, {}, {}, {}      # the second at which each ends
    seconds = sitting = paused = 0.
    won = exchanges = killed = grounds = short = 0
    fighting = dealt = opened = 0.
    uses: dict[str, int] = {}
    lows, starts = [], []
    for n in range(fights):
        # Drawn before anything the plan decides, so every plan meets the same enemies.
        mobs, pause = drawn(scene, rng)
        if n:
            most, full = tops()
            if partner and health < scene.plan.eat * full:
                # The priest heals you on the way, down to the mana kept back.
                price = partner.healer.heal_mana * partner.mana / fmean(partner.healer.size)
                share = min(1 - health / full, max(0., theirs - partner.saves * partner.mana) / price)
                health, theirs = health + share * full, theirs - share * price
            if (mana < scene.plan.drink * most or health < scene.plan.eat * full
                    or partner and theirs < partner.sits * partner.mana):
                sat = max((most - mana) / kit.drink, (full - health) / kit.food,
                          (partner.mana - theirs) / partner.drink if partner else 0.)
                mana, health, theirs = most, full, partner.mana if partner else 0.
                clock, seconds, sitting = clock + sat, seconds + sat, sitting + sat
            before = worn
            worn, changed = tk.exchange(plan, [(free, clock)], worn, ready, free, seed * 100 + n)
            exchanges += changed
            if worn != before:
                # A trinket that gave Stamina or Intellect takes its share of your health and mana along.
                now = tops()
                mana, health = min(mana, now[0]), health * now[1] / full
                buffs = {k: v for k, v in buffs.items() if k in worn & before}
        state = dict(mana=mana, health=health, priest=theirs,
                     ready={k: v - clock for k, v in (ability | ready).items() if v > clock},
                     buffs={k: v - clock for k, v in buffs.items() if v > clock},
                     procs={k: v - clock for k, v in procs.items() if v > clock})
        starts.append((worn, state))
        opened += mana / tops()[0]
        sim, result = fight(dresser, scene, plan, worn, mobs, state, seed * 100 + n)
        for name, times in sim.trinket_uses.items():
            uses[name] = uses.get(name, 0) + times
        lows.append(lowest(sim, result))
        length = result.seconds + kit.gather * (len(mobs) - 1)
        began, clock = clock, clock + length
        seconds += length
        fighting += result.seconds
        dealt += math.fsum(result.damage_by_source.values())
        killed += len(result.deaths)
        grounds += sum(name in (ps.GROUND, solo.RANK_1) for _, name, *_ in result.casts)
        ready.update({k: began + v for k, v in sim.ready.items() if k in tk.TRINKETS})
        procs.update({k: began + v for k, v in sim.proc_ready.items()})
        most, full = tops()
        if result.died_at is not None:
            clock, seconds = clock + solo.DEATH_SECONDS, seconds + solo.DEATH_SECONDS
            mana, health, theirs, ability, buffs = most, full, partner.mana if partner else 0., {}, {}
            free = clock
            clock += pause
            continue
        won += 1
        paused += pause
        play = scene.plan.one if len(mobs) == 1 else scene.plan.pack
        short += result.mana_min < play.spare * sim.max_mana
        ability = {k: began + v for k, v in sim.ready.items() if k not in tk.TRINKETS}
        buffs = {k: began + v for k, v in sim.buffs.items()}
        if partner:
            theirs = solo.helped(partner, sim, result, theirs, gift)[0]
            theirs = min(partner.mana, theirs + (partner.regen + gift) * pause)
        # Spirit gives mana again five seconds after the last cast.
        idle = max(0., pause - max(0., 5. - (sim.now - sim.last_spend)))
        regen = kit.health_rate + sum(tk.TRINKETS[k].hp5 for k in worn) / 5
        mana = min(most, result.mana_end + sim.base_mps * pause + sim.spirit_mps * idle)
        health = min(full, sim.health * full / sim.max_hp + regen * pause)
        free = clock
        clock += pause
    # hour: enemies killed an hour of the whole route. short: the share of the fights in which your mana fell under what the
    # costly spells must leave. mana: at the start of a fight.
    return dict(each=seconds / max(won, 1), sitting=sitting / fights, pause=paused / max(won, 1), died=fights - won, low=fmean(lows),
                hour=3600 * killed / clock, short=short / fights, mana=opened / fights, dps=dealt / fighting,
                grounds=grounds / fights, exchanges=exchanges, uses=uses, starts=starts)


def stressed(dresser, scene, plan, starts, count, rolls=0):
    """[lowest health share, 0 for a death] of fights that one more enemy joins, two when you fight one. They begin as a
    fight of the plan's routes did: the trinkets worn, their cooldowns and buffs, your abilities' cooldowns, mana and
    health. starts: (trinkets worn, state) of each."""
    out = []
    for n in range(count):
        rng = random.Random(rolls * 7_000_003 + n)
        mobs, _ = drawn(scene, rng)
        mobs += meet(scene, rng, scene.kit.enemies, solo.UNEXPECTED[len(mobs) > 1], 12.)
        # Steps through the starts, so that a few fights sample every part of the routes. 7919 is a prime.
        worn, state = starts[n * 7919 % len(starts)]
        out.append(lowest(*fight(dresser, scene, plan, worn, mobs, state, rolls * 7_000_003 + n)))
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


# "from 2 enemies" also counts an elite, as the panel's cue does outdoors.
WAYS = {"at once": ((tk.E, "ready"), (tk.BANANA, "ready")), "from 2 enemies": ((tk.E, "fight"), (tk.BANANA, "fight")),
        "Essence at once, Banana hurt": ((tk.E, "ready"), (tk.BANANA, "hurt"))}

_state: dict = {}


def _steps(model):
    return lambda setup: model.stat_steps(setup.char, {}, setup.talents, setup.values)


def _adopt(todo, mark=1.):
    from pipeline import fpl_build
    tk.scale_mark(mark)
    steps = _steps(fpl_build.load_model())
    _state.update({s.name: (s, Dresser(s.kit, steps)) for s in todo})


def _job(job):
    where, name, plan, chains, stress, fights = job
    scene, dresser = _state[where]
    rows = [route(dresser, scene, plan, c, fights) for c in chains]
    starts = [s for r in rows for s in r.pop("starts")]
    lows = stressed(dresser, scene, plan, starts, stress, chains[0]) if stress else []
    return where, name, rows, lows


def bare(data, zone):
    """(the export's data with worn trinkets that do nothing, what those give on the sheet, their names). The records stay,
    because the export must still fit its snapshot. Where the export took the sheet's spell power from the item records
    (fpl_char._spell_power_check), a trinket's bonus for some zones is not on it, so only what the record counts comes off."""
    summed = (data.get("CHAR", {}).get("buff_independent", {}).get("SP") or {}).get("source") == "items"
    worn = [r for r in data["items"]["equipped"] if r["slot"] in (13, 14)]
    stats: dict = {}
    for r in worn:
        known = tk.TRINKETS.get(r["name"])
        listed = enchants.base_item(r).get("stats") or {}
        gives = dict(tk.worn_stats([known], zone)) if known else listed
        if known and summed:
            gives["Spell power"] = listed.get("Spell power", 0.)
        stats = model_modes.plus(stats, {k: v for k, v in gives.items() if v})
    idle = dict(effects=[], unscored=[], use_effect=None, struck_effect=None)
    equipped = [dict(r, **idle) if r in worn else r for r in data["items"]["equipped"]]
    return dict(data, items=dict(data["items"], equipped=equipped)), stats, [r["name"] for r in worn]


def armed(ch, kit, data, name):
    """The kit with another weapon from the bags."""
    items = data["items"]
    old = next(r for r in items["equipped"] if r["slot"] == 16)
    new = next(r for r in (*(items.get("bags") or ()), *(items.get("bank") or ())) if r["name"] == name)
    made, left = solo.wear(ch, kit, new, old)
    if left:
        raise fpl_common.Stop(f"The routes can't play {name}: {'; '.join(left)}")
    return made


MEASURES = "each", "died", "low", "sitting", "pause", "exchanges", "hour", "short", "mana", "dps", "grounds"


def changes(rows, base):
    """(mean, change, 2 standard errors) of a list of paired numbers."""
    d = [a - b for a, b in zip(rows, base, strict=True)]
    return fmean(rows), fmean(d), 2 * stdev(d) / math.sqrt(len(d)) if len(d) > 1 else math.nan


def summary(found, base):
    out = {}
    for scene, plans in found.items():
        old, old_low = plans[base]
        for name, (rows, lows) in plans.items():
            row = {k: changes([r[k] for r in rows], [r[k] for r in old]) for k in MEASURES}
            row["time"] = changes([r["each"] + r["pause"] for r in rows], [r["each"] + r["pause"] for r in old])
            row["stress"] = changes(lows, old_low) if lows else (math.nan,) * 3
            row["stress died"] = changes([float(x <= 0) for x in lows], [float(x <= 0) for x in old_low]) if lows else (math.nan,) * 3
            row["uses"] = {n: fmean(r["uses"].get(n, 0) for r in rows) for n in tk.TRINKETS if any(n in r["uses"] for r in rows)}
            out.setdefault(scene, {})[name] = row
    return out


def suited(found, base):
    """{scene: {plan: (share of mana kept, change of enemies killed an hour in %, 2 standard errors)}} with the share that
    kills most an hour for each plan, against the base with its own best share. Both are picked on the same dice, so the
    pick favors each side a little; confirm it with other rolls."""
    groups: dict = {}
    for scene, plans in found.items():
        name, _, share = scene.partition(KEEP)
        if share:
            for plan, (rows, _) in plans.items():
                groups.setdefault(name, {}).setdefault(plan, {})[share] = [r["hour"] for r in rows]
    out: dict = {}
    for name, plans in groups.items():
        best = {plan: max(shares, key=lambda s: fmean(shares[s])) for plan, shares in plans.items()}
        old = plans[base][best[base]]
        for plan, share in best.items():
            _, change, error = changes(plans[plan][share], old)
            out.setdefault(name, {})[plan] = share, 100 * change / fmean(old), 100 * error / fmean(old)
    return out


def report(doc, most=None):
    yield f"# Trinkets on outdoor routes: level {doc['level']:g}, snapshot {doc['snapshot']}"
    yield ""
    yield (f"{doc['chains']} routes of {doc['fights']} fights and {doc['stress']} fights with more enemies, rolls {doc['rolls']}. "
           f"Changes against \"{doc['base']}\", ± two standard errors. Seconds for each fight won: fighting, sitting, dying.")
    for scene, plans in doc["summary"].items():
        b = plans[doc["base"]]
        yield ""
        yield (f"## {scene}: base {b['each'][0]:.2f} s and {b['pause'][0]:.0f} s of pause, {b['died'][0]:.3f} deaths a route, lowest health {b['low'][0]:.0%}, "
               f"with more enemies {b['stress'][0]:.0%} and {b['stress died'][0]:.1%} deaths")
        yield ""
        yield ("| Plan | Time % | Kills an hour | Deaths a route | Lowest health, points | With more: health | With more: deaths, points | "
               "Damage a second of combat | Consecrations a fight | Mana at the start | Fights short of mana | Sitting, s a fight | "
               "Changes | Uses |")
        yield "|" + "---|" * 14
        rows = sorted(plans.items(), key=lambda x: x[1]["time"][1])
        for name, r in rows[:most]:
            t = 100 / b["time"][0]
            used = ", ".join(f"{n.split()[0]} {u:.1f}" for n, u in r["uses"].items())
            yield (f"| {name} | {t * r['time'][1]:+.2f} ± {t * r['time'][2]:.2f} | {r['hour'][0]:.1f} | {r['died'][1]:+.3f} ± {r['died'][2]:.3f} | "
                   + " | ".join(f"{100 * r[k][1]:+.1f} ± {100 * r[k][2]:.1f}" for k in ("low", "stress", "stress died"))
                   + f" | {r['dps'][0]:.1f} | {r['grounds'][0]:.2f} | {r['mana'][0]:.1%} | {r['short'][0]:.1%} | {r['sitting'][0]:.2f} | "
                   f"{r['exchanges'][0]:.1f} | {used} |")
    if "found" not in doc:
        return
    for scene, plans in suited(doc["found"], doc["base"]).items():
        yield ""
        yield f"## {scene}: each plan with the share of mana kept that suits it best"
        yield ""
        yield "| Plan | Keeps | Kills an hour % |"
        yield "|---|---|---|"
        for name, (share, change, error) in sorted(plans.items(), key=lambda x: -x[1][1])[:most]:
            yield f"| {name} | {share} | {change:+.2f} ± {error:.2f} |"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--export", type=Path)
    p.add_argument("--sv", type=Path)
    p.add_argument("--setups", type=Path)
    p.add_argument("--rotation", type=Path)
    p.add_argument("--play", choices=("alone", "group"), default="alone", help="the order of duo_play.plans")
    p.add_argument("--worn-in", default="Blasted Lands", help="the zone in which the snapshot was taken")
    p.add_argument("--scenes", nargs="+", help="scenes whose names contain one of these")
    p.add_argument("--only", nargs="+", help="plans whose titles contain one of these, beside the base")
    p.add_argument("--ways", nargs="+", default=list(WAYS), help="ways to use the trinkets (WAYS)")
    p.add_argument("--chains", type=int, default=solo.CHAINS)
    p.add_argument("--fights", type=int, default=solo.FIGHTS, help="fights of a route")
    p.add_argument("--keep", type=float, nargs="+", help="shares of mana that Consecration and Hammer of Wrath must leave")
    p.add_argument("--mark", type=float, default=1., help="how often Mark of the Chosen starts, times its tooltip")
    p.add_argument("--pause", type=float, default=1., help="the logged pauses between fights, times this")
    p.add_argument("--wear", help="a one-handed weapon from your bags, with the enchant of the worn one")
    p.add_argument("--resolve", type=int, nargs=2, metavar=("LOW", "HIGH"),
                   help="health that a block heals, at most once a second: 14 22 outdoors with four Krol'dok pieces")
    p.add_argument("--stress", type=int, default=0, help="fights with unexpected enemies for each plan")
    p.add_argument("--rolls", type=int, default=0, help="another number gives other enemies and dice")
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--out", type=Path)
    p.add_argument("--report", type=Path, help="print the tables of an earlier --out")
    p.add_argument("--base", help="with --report: the plan to compare with, by its whole title")
    p.add_argument("--most", type=int, help="rows of each table")
    a = p.parse_args(argv)
    if a.report:
        doc = json.loads(a.report.read_text(encoding="utf-8"))
        if a.base:
            doc.update(base=a.base, summary=summary(doc["found"], a.base))
        print("\n".join(report(doc, a.most)))
        return
    data, stats, names = bare(model_modes.load_inputs(a.export), biomes.biomes_of(a.worn_in))
    kits, ch = duo_play.situations(data, fpl_sv.load_sv(a.sv), fpl_common.load_constants(),
                                   json.loads(a.setups.read_text(encoding="utf-8")))
    off = {k: -v for k, v in stats.items()}
    kits = {n: replace(k, setup=tk.with_stats(k.setup, off, _steps(ch.model)), blessings={}) for n, k in kits.items()}
    if a.wear:
        kits = {n: armed(ch, k, data, a.wear) for n, k in kits.items()}
    kits = {n: replace(k, pause=k.pause * a.pause, pauses=tuple(x * a.pause for x in k.pauses)) for n, k in kits.items()}
    if a.resolve:
        kits = {n: replace(k, setup=replace(k.setup, resolve=ps.Resolve(*a.resolve, 1.))) for n, k in kits.items()}
    print(f"taken off: {names}", file=sys.stderr, flush=True)
    plan = duo_play.plans(load_orders(a.rotation), kits["solo quest"].setup)[a.play]
    base = f"{tk.M} + {tk.J}"
    chosen = with_uses(tk.owned_plans(), {n: WAYS[n] for n in a.ways})
    if a.only:
        chosen = {n: q for n, q in chosen.items() if n == base or any(x in n for x in a.only)}
    todo = [s for s in scenes(kits, plan) if not a.scenes or any(x in s.name for x in a.scenes)]
    if a.keep:
        todo = [q for s in todo for q in keeping(s, a.keep)]
    size, first = 20, a.rolls * 1_000_003
    parts = [range(first + k, first + min(k + size, a.chains)) for k in range(0, a.chains, size)]
    jobs = [(s.name, n, q, part, a.stress // len(parts), a.fights) for s in todo for n, q in chosen.items() for part in parts]
    found: dict = {s.name: {n: ([], []) for n in chosen} for s in todo}
    if a.workers < 2:
        _adopt(todo, a.mark)
    with (ProcessPoolExecutor(a.workers, mp_context=multiprocessing.get_context("spawn"), initializer=_adopt, initargs=(todo, a.mark))
          if a.workers > 1 else nullcontext()) as pool:
        for k, (scene, name, rows, lows) in enumerate(pool.map(_job, jobs, chunksize=4) if pool else map(_job, jobs)):
            found[scene][name][0].extend(rows)
            found[scene][name][1].extend(lows)
            if k % 500 == 0:
                print(f"{k} of {len(jobs)}", file=sys.stderr, flush=True)
    doc = dict(level=ch.char["LEVEL"], snapshot=ch.snap["id"], chains=a.chains, fights=a.fights, stress=a.stress, rolls=a.rolls, mark=a.mark, resolve=a.resolve, pause=a.pause, wear=a.wear,
               base=base, summary=summary(found, base), found=found)
    if a.out:
        write_atomic(a.out, json.dumps(doc))
    print("\n".join(report(doc, a.most)))


if __name__ == "__main__":
    main()
