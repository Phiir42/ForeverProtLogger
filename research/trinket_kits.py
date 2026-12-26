r"""Which trinkets to carry through a dungeon, which to exchange between pulls, and when to use them.

    python -m research.trinket_kits --work FOLDER --sv SAVE --json OUT.json [--trials 24] [--workers 2]
        [--only TEXT ...] [--pairs NAME ... | --owned] [--raised [HITS]] [--zone ZONE] [--demons]
    python -m research.trinket_kits --report OUT.json

Plays recorded dungeon visits on the event simulator with mana, cooldowns and Forbearance carried from pull to pull
(cooldown_spends.py), once for each Plan, on the same dice. A plan names the trinkets you carry, in the order in which you
want them on. Two are worn. One in Plan.swap makes room while its use cools down and is put on again Plan.lead seconds
before it is ready. Trinkets change only while the log shows you out of combat.

What a trinket does here: its stats go on the sheet as in the gear scores, opening health and mana keep their share of the
maximum, "when struck" procs roll on swings that do damage, and a use follows one of the cues of the addon's ItemCues.lua
(WAYS_TO_USE) after Plan.answer seconds. Every pull of five or more enemies or a boss is also played from the same start with
something going wrong (TROUBLES), to count deaths.

ASSUMED, not seen in Forever: a trinket put on can't be used for 30 s, one trinket's use doesn't lock another's
(Plan.shared changes that), a trinket's shield is used up after Light's Fury, the priest's shield and Templar's Bulwark, and
a buff ends when its trinket comes off. SEEN in the game: cooldowns go on while a trinket is in the bags.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, replace
import functools
import itertools
import json
import math
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import fmean
import sys
import time

from model import biomes
from model.pull_events import EPS, EV_MANA, EV_SELF_HEAL
from model.pull_init import random_stream
from pipeline import carried_runs, creature_targets, fpl_build, fpl_common, fpl_logs, fpl_sv, gear_trials, item_events, recorded_encounters
from pipeline import run_predictions, run_trials
from pipeline.generated import write_atomic
from research import adversity as ad, cooldown_planner as cp, cooldown_spends as cs, cooldown_visits as cv
from research import emergency_visits as ev, safe_time

ps = cs.ps
# Logs from noon on 22 December 2026 on are kept for the threat experiment (yymmddhhmm).
HOLDOUT = "2612221200"
JEWEL_ID = 270225
FOREST, CITY = "Forest and Grassland", "Stronghold or City"
ALL_STATS = ("Strength", "Agility", "Stamina", "Intellect", "Spirit")
# The most enemies one tick of an area effect reaches. Four enemies stand in the cloud on average in recorded pulls of 5 or
# more (cloud_hits.py: 39.1 hits in 10 ticks), so a cap of four would leave out the larger packs.
REACH = 8
CROWD, HOLD, BOSS_WAIT, LOW_MANA = 5, 2.0, 5.0, 0.5      # ItemCues.lua
WAYS_TO_USE = ("crowd", "few", "fight", "boss", "ready", "mana", "hurt", "never")
HURT = 0.6      # "hurt": under this share of health, which Emergency.lua could show as a cue. A judgement
LONGEST = 900.0      # seconds of a pull in which health every 5 seconds is played
TROUBLES = tuple(t for t in ev.TROUBLES if t.key in ("hard", "together", "swarm"))


@dataclass(frozen=True)
class Trinket:
    """stats: worn. local: (biome, stats) worn there as well. lines: tooltip lines that the simulator plays as procs.
    kind: what a use (chance 0) or a proc on a swing that hurts you (chance > 0) does: "ward" absorbs `amount` for
    `seconds` (physical: swings only), "buff" gives the stats `buff`, "heal" and "mana" restore `amount` (missing: times 1 plus
    your missing share of health), "blast" deals `amount` to `targets` enemies, "cloud" is cooldown_spends.CLOUD. doubled: the
    biome in which amount and buff count twice, or the chance of a proc. longer: the buff also lasts twice as long there.
    versus: (creature type, attack power against it). hp5: health every 5 seconds."""
    name: str
    stats: tuple = ()
    local: tuple = ()
    lines: tuple = ()
    item: int | None = None
    kind: str | None = None
    amount: float = 0.0
    seconds: float = 0.0
    cooldown: float = 0.0
    use: str = "crowd"
    chance: float = 0.0
    buff: tuple = ()
    physical: bool = False
    missing: bool = False
    targets: int = 1
    doubled: str | None = None
    longer: bool = False
    versus: tuple = ()
    hp5: float = 0.0


def _named(*trinkets):
    return {t.name: t for t in trinkets}


MARK, JEWEL, ESSENCE = "Mark of the Chosen", "Jewel of the Guard Captain", cs.CLOUD
BANANA, SHARD, GUARDIAN = "Golden Banana", "Shard of the Splithooves", "Guardian Talisman"
# Tooltips of config/items/forever_items.json.gz and config/candidates/levels_48_60.yaml.
TRINKETS = _named(
    Trinket(MARK, item=17774, kind="buff", chance=.02, cooldown=120., seconds=60., buff=tuple((s, 21.) for s in ALL_STATS)),
    Trinket(JEWEL, (("Crit (1%)", .5), ("Spell power", 8.)), local=((FOREST, (("Spell power", 16.),)),)),
    Trinket(ESSENCE, item=10455, kind="cloud", cooldown=600.),
    Trinket(BANANA, item=270226, kind="buff", seconds=15., cooldown=300., use="few", buff=tuple((s, 16.) for s in ALL_STATS),
            doubled=FOREST, longer=True),
    Trinket(SHARD, (("MP5", 6.),), versus=("Demon", 21.), hp5=6.),
    Trinket(GUARDIAN, (("Stamina", 9.),)),      # its use hides you from enemies at a distance and is left out
    Trinket("Defiler's Talisman (48)", (("Stamina", 10.),), kind="ward", amount=630., seconds=15., cooldown=180., physical=True),
    Trinket("Defiler's Talisman (58)", (("Stamina", 12.),), kind="ward", amount=770., seconds=15., cooldown=180., physical=True),
    Trinket("Mark of Resolution", kind="ward", amount=780., seconds=10., cooldown=300., physical=True),
    Trinket("Arena Grand Master", (("Dodge (1%)", 1.),), kind="ward", amount=1350.5, seconds=20., cooldown=540.),
    Trinket("Adaptive Combat Assistant", kind="ward", amount=450., seconds=15., cooldown=300.),
    Trinket("Uther's Strength", (("Spell power", 6.),), kind="ward", chance=.02, amount=216., seconds=15., doubled="Haunted"),
    Trinket("Defender's Grip Stabilizer", (("Defense", 13.),), kind="buff", seconds=15., cooldown=360.,
            buff=(("Block (1%)", 8.),), doubled=CITY),
    Trinket("Mark of Tyranny", (("Dodge (1%)", 1.),), kind="buff", seconds=15., cooldown=300., buff=(("Health", 620.),),
            doubled=CITY),
    Trinket("Smoking Heart of the Mountain", kind="buff", seconds=20., cooldown=360., buff=(("Armor", 520.),)),
    Trinket("Vigilance Charm", (("Strength", 10.),), kind="buff", seconds=8., cooldown=360., buff=(("Dodge (1%)", 20.),)),
    Trinket("Lucky Shovelnose Tuft", (("Strength", 11.), ("Spirit", 11.)), kind="buff", seconds=15., cooldown=300.,
            buff=(("Dodge (1%)", 5.),)),
    Trinket("The Lion Horn of Stormwind", (("Defense", 8.),), kind="buff", chance=.05, seconds=30., cooldown=60.,
            buff=(("Armor", 725.),), doubled=CITY),
    Trinket("Force of Will", (("Defense", 4.),), item=11810, lines=("Equip: When struck in combat has a chance to reduce all "
            "damage taken by 51 for 10 sec. (30s cooldown)",)),
    Trinket("Darkspear Voodoo Seal (48)", (("Stamina", 10.), ("MP5", 5.)), local=((FOREST, (("MP5", 10.),)),)),
    Trinket("Frostwolf Insignia Rank 6", (("Dodge (1%)", 2.),)),
    Trinket("Seed of Eternity", (("Stamina", 10.), ("Defense", 10.))),      # its use is left out: more healing received
    Trinket("Lifestone", kind="heal", amount=800., cooldown=480., use="hurt", missing=True),
    Trinket("Ankh of Life", (("Spirit", 12.),), kind="heal", amount=900., cooldown=300., use="hurt"),
    Trinket("Behemoth Bones", (("Attack power", 34.),), kind="heal", amount=505., cooldown=300., use="hurt"),
    Trinket("Smokey's Lighter", kind="blast", amount=210., cooldown=90., use="few", targets=5),
    Trinket("Everlook Pathcarver", kind="blast", amount=607 / 4, cooldown=300., targets=4),
    Trinket("Mindtap Talisman", (("MP5", 6.),), kind="mana", amount=1250., cooldown=420., use="mana"),
    Trinket("Second Wind", (("Spell power", 5.),), kind="mana", amount=630., cooldown=900., use="mana"),
)


@dataclass(frozen=True)
class Plan:
    """carry: trinkets in the order you want them on, the first two are on at the start. swap: those that make room while
    their use cools down. use: ((trinket, another of WAYS_TO_USE), ...). forget: the chance to miss a moment to exchange.
    miss: the share of pulls in which you miss a cue. extra: further stats, for scale."""
    carry: tuple
    swap: tuple = ()
    use: tuple = ()
    lead: float = 60.0
    lock: float = 30.0
    react: float = 2.0
    answer: float = 1.5
    forget: float = 0.0
    miss: float = 0.0
    shared: float = 0.0
    extra: tuple = ()


M, J, E, T, T58 = MARK, JEWEL, ESSENCE, "Defiler's Talisman (48)", "Defiler's Talisman (58)"
TODAY = Plan((E, M, J), (E,))
TOOLTIP_CHANCE = TRINKETS[M].chance


def plans():
    """{title: Plan}, the base first."""
    out = {"today: Essence and Mark, Jewel while it cools": TODAY,
           "Mark + Jewel": Plan((M, J)), "Mark + Essence": Plan((M, E)),
           "today, +10 Stamina": replace(TODAY, extra=(("Stamina", 10.),))}
    for name in TRINKETS:
        if name not in (M, J, E):
            out[f"Mark + {name}"] = Plan((M, name))
            out[f"Essence and Mark, {name} while it cools"] = Plan((E, M, name), (E,))
            out[f"Essence and {name}, Mark while it cools"] = Plan((E, name, M), (E,))
    for way in ("few", "fight", "boss", "ready", "never"):
        out[f"today, Essence used {way}"] = replace(TODAY, use=((E, way),))
    for t in (T, T58):
        out[f"carousel: Essence, {t}, Mark, Jewel"] = Plan((E, t, M, J), (E, t))
        for way in ("few", "hurt", "ready"):
            out[f"Mark + {t}, used {way}"] = Plan((M, t), use=((t, way),))
        out[f"Mark + {t}, half of its cues missed"] = Plan((M, t), miss=.5)
        out[f"Mark + {t}, never used"] = Plan((M, t), use=((t, "never"),))
    out["carousel of four uses"] = Plan((E, "Arena Grand Master", T, "Mark of Resolution", M, J),
                                        (E, "Arena Grand Master", T, "Mark of Resolution"))
    out["carousel of four uses, half forgotten"] = replace(out["carousel of four uses"], forget=.5)
    out["carousel of four uses, 20 s shared"] = replace(out["carousel of four uses"], shared=20.)
    return out


def scale_mark(factor):
    """Let Mark of the Chosen start `factor` times as often as its tooltip says, in this process."""
    TRINKETS[M] = replace(TRINKETS[M], chance=TOOLTIP_CHANCE * factor)


def pairs(names):
    """Every pair of these trinkets, worn all run and with the Essence in place of the second until it cools."""
    out = {"today: Essence and Mark, Jewel while it cools": TODAY}
    for a, b in itertools.combinations(names, 2):
        out[f"{a} + {b}"] = Plan((a, b))
        if E not in (a, b):
            out[f"Essence and {a}, {b} while it cools"] = Plan((E, a, b), (E,))
            out[f"Essence and {b}, {a} while it cools"] = Plan((E, b, a), (E,))
    return out


def owned_plans():
    """Every pair of the six trinkets he owns, and every exchange for the Essence, the Banana or both while they cool."""
    names, passive = (M, J, E, BANANA, SHARD, GUARDIAN), (M, J, SHARD, GUARDIAN)
    out = {"today: Essence and Mark, Jewel while it cools": TODAY}
    out.update({f"{a} + {b}": Plan((a, b)) for a, b in itertools.combinations(names, 2)})
    for use in (E, BANANA):
        for stays in (n for n in names if n != use):
            for fill in (n for n in passive if n != stays):
                plan = Plan((use, stays, fill), (use,))
                if plan != TODAY:
                    out[f"{use} and {stays}, {fill} while it cools"] = plan
    for first, second in itertools.permutations(passive, 2):
        out[f"{E} and {BANANA}, {first} then {second} while they cool"] = Plan((E, BANANA, first, second), (E, BANANA))
    return out


# ----- one pull with trinkets -----

# What a sheet with other stats changes in a new pull, apart from health and mana (tests compare).
FIELDS = ("w_min", "w_max", "crusader_hit", "strike_ap", "crit", "spell_crit", "block_value", "max_mana", "spirit_mps",
          "refund", "tables", "incoming", "c", "a", "setup")


class Worn:
    """Mixed into ps.Pull: the buffs, shields and procs of worn trinkets. wear() comes before run()."""
    trinkets: tuple = ()
    physical_now = False

    def wear(self, trinkets, other, zone, seed, buffs, procs):
        """other(names): an unplayed pull on the sheet with these buffs up. buffs, procs: seconds from now that a buff lasts
        and that a proc's cooldown has left, by trinket."""
        self.trinkets, self.other = tuple(trinkets), other
        self.factor = {t.name: 2.0 if biomes.in_biome(t.doubled, zone) else 1.0 for t in trinkets if t.doubled}
        self.rng_trinket = {t.name: random_stream(seed, f"trinket {t.name}") for t in trinkets if t.chance}
        self.proc_ready = {t.name: procs.get(t.name, 0.0) for t in trinkets}
        self.fields = {frozenset(): {k: getattr(self, k) for k in FIELDS if hasattr(self, k)}}
        self.extra_hp = {frozenset(): 0.0}
        self.buffs, self.up, self.wards = {}, frozenset(), {}
        self.trinket_uses = Counter()
        self.warded = self.buffed = 0.0
        kinds = creature_targets.creature_types()
        self.versus = [sum(t.versus[1] for t in trinkets if t.versus and t.versus[0] == (
            m.creature_type or kinds.get(m.creature_id))) for m in self.mobs]
        if heal := sum(t.hp5 for t in trinkets):
            for key in ("self", "self_over"):
                self.healing.setdefault(key, 0.0)
            for k in range(1, int(min(self.enc.max_seconds, LONGEST) / 5) + 1):
                self.schedule(5.0 * k, EV_SELF_HEAL, heal)
        if self.health is not None:
            self.lowest_share = self.health / self.max_hp
        for t in trinkets:
            if buffs.get(t.name, 0.0) > 0:
                self._buff(t, buffs[t.name])

    def _sheet(self, up):
        if up not in self.fields:
            pull = self.other(up)
            self.fields[up] = {k: getattr(pull, k) for k in FIELDS if hasattr(pull, k)}
            self.extra_hp[up] = pull.setup.char["HP"] - self.fields[frozenset()]["setup"].char["HP"]
        return self.fields[up]

    def _turn(self, up):
        if up == self.up:
            return
        for k, value in self._sheet(up).items():
            setattr(self, k, value)
        change = self.extra_hp[up] - self.extra_hp[self.up]
        self.up = up
        if change:
            self._set_max_health(self.max_hp + change)
        self.mana = min(self.mana, self.max_mana)

    def _buff(self, t, seconds):
        self.buffs[t.name] = self.now + seconds
        self.wake_at(self.now + seconds)
        self._turn(frozenset(self.buffs))

    def expire(self):
        if self.buffs and min(self.buffs.values()) <= self.now + EPS:
            self.buffs = {n: end for n, end in self.buffs.items() if end > self.now + EPS}
            self._turn(frozenset(self.buffs))

    def effect(self, t):
        """What a use or a proc does now."""
        amount = t.amount * self.factor.get(t.name, 1.0)
        self.trinket_uses[t.name] += 1
        if t.kind == "buff":
            self._buff(t, t.seconds * (self.factor.get(t.name, 1.0) if t.longer else 1.0))
        elif t.kind == "ward":
            self.wards[t.name] = [amount, self.now + t.seconds, t.physical]
        elif t.kind == "heal":
            for key in ("self", "self_over"):
                self.healing.setdefault(key, 0.0)
            share = 1 - self.health / self.max_hp if t.missing and self.health is not None else 0.0
            self.schedule(self.now, EV_SELF_HEAL, amount * (1 + share))
        elif t.kind == "mana":
            self.schedule(self.now, EV_MANA, amount)
        elif t.kind == "blast":
            near = [i for i in range(self.n) if self.state[i] == 1 and self.mobs[i].in_ground][:t.targets]
            for i in near:
                self._deal(i, amount, "item")

    @contextmanager
    def _against(self, i):
        """Your weapon with the attack power that counts against enemy i only."""
        power, own = self.versus[i] / 14, (self.w_min, self.w_max, self.strike_ap)
        if power:
            speed = self.c.get("W_SPEED") or self.speed
            self.w_min, self.w_max = own[0] + power * speed, own[1] + power * speed
            self.strike_ap += power * (self.a["HSTRIKE_NORM_SPEED"] - speed)
        try:
            yield
        finally:
            if power:
                self.w_min, self.w_max, self.strike_ap = own

    def _white(self, i):
        self.expire()
        with self._against(i):
            return super()._white(i)

    def _strike(self, i):
        self.expire()
        with self._against(i):
            return super()._strike(i)

    def _mob_swing(self, i):
        self.expire()
        self.physical_now = self.mobs[i].physical_swing
        try:
            super()._mob_swing(i)
        finally:
            self.physical_now = False

    def _absorb(self, amount, when, **kw):
        amount = super()._absorb(amount, when, **kw)
        for ward in self.wards.values():
            if amount > 0 and ward[0] > 0 and ward[1] > when and (self.physical_now or not ward[2]):
                used = min(amount, ward[0])
                ward[0] -= used
                amount -= used
                self.warded += used
        return amount

    def _items(self, i, trigger):
        if trigger == "hurt" and self.died_at is None:
            for t in self.trinkets:
                if t.chance:
                    roll = self.rng_trinket[t.name].random()
                    if self.now + EPS >= self.proc_ready[t.name] and roll < t.chance * self.factor.get(t.name, 1.0):
                        self.proc_ready[t.name] = self.now + t.cooldown
                        self.effect(replace(t, doubled=None))
        super()._items(i, trigger)


class KitPull(Worn, ps.Pull):
    """A pull with worn trinkets."""


class TroubledKit(Worn, ad.TroubledPull):
    """The same with something going wrong."""


class Presser(ev.Cues):
    """The planner that also uses worn trinkets at their cue."""

    def __init__(self, *args, trinkets=(), plan, missed=False, **kw):
        super().__init__(*args, **kw)
        self.plan, self.missed = plan, missed
        self.worn = [(t, dict(plan.use).get(t.name, t.use)) for t in trinkets if t.kind and not t.chance]
        self.began = {}
        self.hits = 0

    def __call__(self, sim):
        sim.expire()
        if self.worn and not self.missed and sim.died_at is None and sim.engaged:
            for t, way in self.worn:
                if self.wanted(sim, way) and sim.ready.get(t.name, 0.0) <= sim.now + EPS and sim.casting is None:
                    self.use(sim, t)
        super().__call__(sim)

    def use(self, sim, t):
        if t.kind == "cloud":
            if not self.spend(sim, cs.CLOUD):
                return
            sim.trinket_uses[t.name] += 1
        else:
            sim.effect(t)
            self.used.append((sim.now, t.name, sim.engaged))
        sim.ready[t.name] = sim.now + t.cooldown
        sim.wake_at(sim.now + t.cooldown)
        for other, _ in self.worn:
            if other != t:
                sim.ready[other.name] = max(sim.ready.get(other.name, 0.0), sim.now + self.plan.shared)

    def _since(self, sim, key, holds, wait):
        """Whether `holds` has been true for `wait` seconds and the time it takes you to answer."""
        if not holds:
            self.began.pop(key, None)
            return False
        due = self.began.setdefault(key, sim.now) + wait + self.plan.answer
        if sim.now + EPS >= due:
            return True
        sim.wake_at(due)
        return False

    def wanted(self, sim, way):
        if way == "never":
            return False
        if way == "ready":
            return self._since(sim, "ready", True, 0.0)
        if way == "mana":
            return self._since(sim, "mana", sim.mana < LOW_MANA * sim.max_mana, 0.0)
        if way == "hurt":
            return self._since(sim, "hurt", sim.health is not None and sim.health < HURT * sim.max_hp, 0.0)
        least = dict(crowd=CROWD, few=3, fight=2, boss=math.inf)[way]
        crowd = self._since(sim, least, sim.engaged >= least, HOLD)
        boss = self._since(sim, "boss", bool(self.boss), BOSS_WAIT if way != "fight" else 0.0)
        return crowd or boss

    def _cloud(self, sim):
        while self.ticks and self.ticks[0][0] <= sim.now + EPS:
            when, amount = self.ticks.pop(0)
            if when < sim.now - EPS:
                continue        # no enemy was fighting you at that second
            for i in [i for i in range(sim.n) if sim.state[i] == 1 and sim.mobs[i].in_ground][:REACH]:
                self.hits += 1
                sim._deal(i, amount * (2 if sim.mobs[i].creature_id in cs.trolls() else 1), "item")


# ----- sheets -----

def with_stats(setup, stats, steps):
    """The sheet with more stats. "Health" is health itself, not Stamina."""
    stats = Counter(dict(stats)) if not isinstance(stats, Counter) else stats.copy()
    health = stats.pop("Health", 0.0)
    if stats:
        setup = gear_trials.changed(setup, item_events.sheet_delta(steps(setup), stats), 1)
    return replace(setup, char={**setup.char, "HP": setup.char["HP"] + health}) if health else setup


def worn_stats(trinkets, zone, extra=()):
    stats = Counter(dict(extra))
    for t in trinkets:
        stats.update(dict(t.stats))
        for biome, more in t.local:
            if biomes.in_biome(biome, zone):
                stats.update(dict(more))
    return stats


class Wardrobe:
    """The sheets and unplayed pulls of one visit, made once for each pull and set of trinkets."""

    def __init__(self, visit, steps, zone=None):
        self.visit, self.steps, self.zone = visit, steps, zone
        self.sheets, self.pulls = {}, {}

    def biomes(self, i):
        return self.zone if self.zone is not None else biomes.biomes_of(self.visit.pulls[i].zone)

    def sheet(self, i, worn, extra=(), up=frozenset()):
        key = i, worn, extra, up
        if key not in self.sheets:
            zone, chosen = self.biomes(i), [TRINKETS[n] for n in sorted(worn)]
            if up:
                stats = Counter()
                for t in chosen:
                    if t.name in up:
                        double = 2.0 if t.doubled and not t.chance and biomes.in_biome(t.doubled, zone) else 1.0
                        stats.update({s: v * double for s, v in t.buff})
                made = with_stats(self.sheet(i, worn, extra), stats, self.steps)
            else:
                made = with_stats(self.visit.pulls[i].setup, worn_stats(chosen, zone, extra), self.steps)
                speed = made.char.get("W_SPEED") or made.char.get("SPEED") or 2.0
                procs = tuple(p for t in chosen if t.lines for p in item_events.procs_of(t.lines, speed, t.item))
                made = replace(made, item_procs=(*made.item_procs, *procs)) if procs else made
            self.sheets[key] = made
        return self.sheets[key]

    def pull(self, i, worn, extra, up, encounter):
        # The rows of the tables belong to the enemies, and a pull that goes wrong has others. self.pulls keeps the encounter
        # alive, so its id stays its own.
        key = i, worn, extra, up, id(encounter)
        if key not in self.pulls:
            p = self.visit.pulls[i]
            self.pulls[key] = ps.Pull(self.sheet(i, worn, extra, up), encounter, p.start, None, p.casts, 0)
        return self.pulls[key]


# ----- one visit -----

def desired(plan, ready, now):
    """The two trinkets to wear now. ready: {trinket: epoch second of its next use}."""
    on = [n for n in plan.carry if n not in plan.swap or ready.get(n, -math.inf) - now <= plan.lead]
    return frozenset([*on, *(n for n in plan.carry if n not in on)][:2])


def exchange(plan, free, worn, ready, ended, dice):
    """(trinkets worn, exchanges) after the time out of combat before a pull. A trinket put on gets Plan.lock in `ready`."""
    count = 0
    for a, b in free if plan.swap else ():
        now = max(a, ended) + plan.react
        while now <= b:
            want = desired(plan, ready, now)
            if want != worn and random_stream(dice, f"exchange {count} {now:.0f}").random() >= plan.forget:
                for n in want - worn:
                    ready[n] = max(ready.get(n, -math.inf), now + plan.lock)
                count += len(want - worn)
                worn = want
            due = [ready[n] - plan.lead for n in plan.swap if n in ready and ready[n] - plan.lead > now + EPS]
            now = min(due, default=math.inf) + plan.react
    return worn, count


def rules():
    """The emergency cues and the potion cue as the addon shows them."""
    return ev.rules("installed")


def play(visit, orders, plan, spends, wardrobe, trial, seed, troubled=None):
    """(totals of one trial, [(pull, trouble, died, cost)])"""
    spends = {**spends, cs.CLOUD: cs.Spend(cs.CLOUD, "attackers", TRINKETS[E].cooldown, key=cs.CLOUD, tick=140.0, ticks=10,
                                           every=2.0)}
    worn, ready, buffs, procs = frozenset(plan.carry[:2]), {}, {}, {}
    carry, left = None, {n: s.stock for n, s in spends.items() if s.stock is not None}
    total, branches = Counter(), []
    for i, pull in enumerate(visit.pulls):
        dice = cs.seed_of(visit, trial, i, seed)
        if carry is not None:
            before = worn
            worn, count = exchange(plan, visit.free[i], worn, ready, carry.ended, dice)
            total["exchanges"] += count
            buffs = {n: end for n, end in buffs.items() if n in worn & before}
            carry.ready.update({n: at for n, at in ready.items() if at > pull.at})
        chosen = tuple(TRINKETS[n] for n in sorted(worn))
        sheet = wardrobe.sheet(i, worn, plan.extra)
        mine = replace(pull, setup=sheet)
        start = pull.start if carry is None else carried_runs.opening(mine, pull.start, carry, visit.outside)
        if start.health is not None:
            start = replace(start, health=min(1., start.health / pull.setup.char["HP"]) * sheet.char["HP"])
        if carry is None:
            start = replace(start, mana=start.mana * sheet.char["MANA"] / pull.setup.char["MANA"])
        missed = plan.miss > 0 and random_stream(dice, "missed cue").random() < plan.miss

        def played(p, kind, trouble=None, length=0.):
            base = run_trials.policy(p, sheet, orders).base
            planner = Presser(base, rules(), spends, index=i, boss=bool(pull.boss), left=left, reaction=plan.answer,
                              trinkets=chosen, plan=plan, missed=missed)
            sims = []

            def made(setup, enc, start, policy, casts, seed):
                sim = (kind(setup, enc, start, policy, casts, seed) if trouble is None
                       else kind(setup, enc, start, policy, seed, trouble, length, casts))
                sim.wear(chosen, lambda up: wardrobe.pull(i, worn, plan.extra, up, p.encounter), wardrobe.biomes(i), seed,
                         {n: end - pull.at for n, end in buffs.items()}, {n: at - pull.at for n, at in procs.items()})
                sims.append(sim)
                return sim
            got, left_over = cs.play_pull(p, start, planner, dice, made)
            return got, left_over, planner, sims[0]
        if troubled and pull.encounter.healer is not None and (pull.boss or len(pull.encounter.mobs) >= ev.LEAST):
            for t in TROUBLES:
                got, _, _, _ = played(replace(mine, encounter=troubled[t.key][i]), TroubledKit, t, ev._length(pull))
                branches.append((i, t.key, got.died, got.cost))
        got, carry, planner, sim = played(mine, KitPull)
        left = planner.left
        ready.update({n: at for n, at in carry.ready.items() if n in TRINKETS})
        buffs = {**{n: pull.at + end for n, end in sim.buffs.items()}}
        procs.update({n: pull.at + at for n, at in sim.proc_ready.items()})
        total.update(cost=got.cost, threat=got.threat, dealt=got.dealt, seconds=got.seconds, died=got.died, low=got.low,
                     taken=got.taken, healer=got.healer, warded=sim.warded, ticks=planner.hits,
                     jewel=got.seconds if JEWEL in worn else 0., **{f"use {n}": c for n, c in sim.trinket_uses.items()})
    return dict(total), branches


# ----- reading the visits -----

def early(path):
    """Whether a combat log began before HOLDOUT."""
    name = Path(path).stem.rsplit("-", 1)[-1]           # MMDDYY_HHMMSS
    return name[4:6] + name[:4] + name[7:11] < HOLDOUT


def _worn_then(worn):
    """Keep the trinkets that the log's COMBATANT_INFO shows for each pull, by the pull's start."""
    real = recorded_encounters.pull_setup

    @functools.wraps(real)
    def noted(template, ch, m, ranks, trace, cond, lp, speed, dual):
        items = lp["_record"].get("items") or ()
        worn[lp["start"]] = tuple(items[k] for k in (12, 13) if k < len(items))
        return real(template, ch, m, ranks, trace, cond, lp, speed, dual)
    return real, noted


def read_log(job):
    """cooldown_visits.read_log with the trinkets worn in each pull and every fight of the log (busy)."""
    worn = {}
    real, noted = _worn_then(worn)
    recorded_encounters.pull_setup = noted
    try:
        out = cv.read_log(job)
    finally:
        recorded_encounters.pull_setup = real
    if out:
        fights, _ = fpl_logs.parse_logs([job[2]], fpl_common.load_constants())
        for v in out:
            v.trinkets = [worn.get(p.stamp, ()) for p in v.pulls]
            v.busy = [(p["t0"], p["t1"]) for p in fights]
    return out


def windows(visit, addon, tail):
    """The (start, end) times out of combat before each pull. addon: the pulls that the addon recorded, which end with the
    game's combat flag. Where it recorded fewer than four in five, a fight of the log ends `tail` seconds later."""
    def near(spans):
        return [s for s in spans if visit.start - 60 <= s[0] <= visit.end + 60]
    mine = near(addon)
    covered = sum(any(a - 2 <= p.at <= b for a, b in mine) for p in visit.pulls) >= .8 * len(visit.pulls)
    busy = sorted([*near(visit.busy), *mine] if covered else [(a, b + tail) for a, b in near(visit.busy)])
    out, last = [], None
    for p in visit.pulls:
        free, at = [], last
        if at is not None:
            for a, b in busy:
                if b <= at or a >= p.at:
                    continue
                if a > at:
                    free.append((at, a))
                at = max(at, b)
            if at < p.at:
                free.append((at, p.at))
        out.append([w for w in free if w[1] - w[0] > .5])
        last = p.at + p.seconds
    return out


def tail_seconds(visits, addon):
    """The median seconds from the end of a log's fight to the end of the game's combat flag."""
    ends = sorted(b for v in visits for _, b in v.busy)
    found = sorted(t for t in ((stop - min(ends, key=lambda x: abs(x - stop))) for _, stop in addon) if abs(t) < 15) if ends else []
    return max(0.0, found[len(found) // 2]) if found else 5.0


def prepared(visit, spends, steps):
    """The visit with enemies that die from damage and without what would hide or repeat a trinket: the Jewel on the
    recorded sheet, recorded changes of maximum health, potions, and your armor as the log gives it at each swing."""
    trinkets, busy = visit.trinkets, visit.busy
    out = cv.with_fights(cs.without_drinks(cs.with_cooldowns(visit, spends), spends))
    pulls = []
    for p, worn in zip(out.pulls, trinkets, strict=True):
        setup = replace(p.setup, hp_changes=(), hp_base=None)
        if JEWEL_ID in worn:
            stats = worn_stats([TRINKETS[JEWEL]], biomes.biomes_of(p.zone))
            setup = gear_trials.changed(setup, item_events.sheet_delta(steps(setup), stats), -1)
        enc = replace(p.encounter, mobs=tuple(replace(m, defender_armor=()) for m in p.encounter.mobs))
        pulls.append(replace(p, setup=setup, encounter=enc))
    out = replace(out, pulls=pulls)
    out.trinkets, out.busy = trinkets, busy
    return out


@dataclass
class Study:
    visits: list
    orders: dict
    spends: dict
    trials: int
    seed: int
    zone: object = None
    trouble: bool = True
    mark: float = 1.0


def read(work, sv, workers):
    """(Study parts: visits, orders, spends, template)"""
    _, template, _ = cv.inputs(str(work), str(sv))
    logs = [p for p in cv.logs(str(work), str(sv)) if early(p)]
    jobs = [(str(work), str(sv), str(p)) for p in logs]
    if workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            found = [v for vs in pool.map(read_log, jobs) for v in vs]
    else:
        found = [v for job in jobs for v in read_log(job)]
    spends = cs.available(template.base.snap)
    spends.pop(cs.CLOUD, None)
    steps = _steps(template.base.model)
    addon = [(p["start"], p["stop"]) for p in fpl_sv.recorded_pulls(fpl_sv.load_sv(sv)) if fpl_sv.saved_num(p.get("stop"))]
    kept = sorted((v for v in found if v.pulls and cv.grouped(v) and cv.near(v, template.base.char["LEVEL"])),
                  key=lambda v: v.start)
    tail = tail_seconds(kept, addon)
    visits = []
    for v in kept:
        visit = prepared(v, spends, steps)
        visit.free = windows(visit, addon, tail)
        visits.append(visit)
    return visits, run_trials.installed(carried_runs.rotation_input(Path(work))), spends, template


SIXTY = "Blackrock Depths"      # the biomes of the raised case; every level 60 dungeon counts as Stronghold or City


def _steps(model):
    return lambda setup: model.stat_steps(setup.char, {}, setup.talents, setup.values)


_study: Study | None = None
_ready: dict = {}


def _adopt(study):
    global _study
    _study = study
    scale_mark(study.mark)
    _ready.clear()
    _ready["steps"] = _steps(fpl_build.load_model())    # a module, which Windows can't send to a worker


def _troubled(v):
    pulls = _study.visits[v].pulls
    cases = [(1., (p.setup, p.encounter, p.start)) for p in pulls]
    return {t.key: [enc for _, (_, enc, _) in ad.troubled(cases, t)] for t in TROUBLES}


def _job(job):
    v, name, plan, trials = job
    visit = _study.visits[v]
    if ("dress", v) not in _ready:
        _ready["dress", v] = Wardrobe(visit, _ready["steps"], _study.zone)
        _ready["trouble", v] = _troubled(v) if _study.trouble else None
    return v, name, [play(visit, _study.orders, plan, _study.spends, _ready["dress", v], k, _study.seed + cp.SEEDS * v,
                          _ready["trouble", v]) for k in trials]


def run(study, chosen, workers, say=lambda text: None):
    """{plan: {visit: [(totals, branches) of each trial]}}"""
    parts = [range(k, min(k + 6, study.trials)) for k in range(0, study.trials, 6)]
    jobs = [(v, n, p, part) for v in sorted(range(len(study.visits)), key=lambda v: -len(study.visits[v].pulls))
            for n, p in chosen.items() for part in parts]
    out = {n: {v: [] for v in range(len(study.visits))} for n in chosen}
    began = time.time()
    if workers > 1:
        with ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"), initializer=_adopt,
                                 initargs=(study,)) as pool:
            for k, (v, n, rows) in enumerate(pool.map(_job, jobs)):
                out[n][v] += rows
                if k % 50 == 0:
                    say(f"{k + 1} of {len(jobs)} parts, {time.time() - began:.0f} s")
    else:
        _adopt(study)
        for v, n, rows in map(_job, jobs):
            out[n][v] += rows
    return out


# ----- report -----

def summary(found, base):
    """{plan: {measure: (mean a visit, change in % of the base, 2 SE over visits, 2 SE of the dice)}}. Deaths and the
    troubled pulls' deaths per 100 are changes in points, time in seconds."""
    out = {}
    for name, visits in found.items():
        row = {}
        for m in ("cost", "threat", "dealt", "seconds", "healer", "taken", "low", "died", "time"):
            pairs = [([_total(t[0], m) for t in visits[v]], [_total(t[0], m) for t in found[base][v]]) for v in visits]
            scale = 1.0 if m in ("died", "time") else 100 / fmean(fmean(b) for _, b in pairs)
            row[m] = _change(pairs, scale)
        for t in TROUBLES:
            pairs = []
            for v in visits:
                one, two = ([100 * x for trial in f[v] for _, key, x, _ in trial[1] if key == t.key]
                            for f in (visits, found[base]))
                if one:
                    pairs.append((one, two))
            row[t.key] = _change(pairs, 1.0) if pairs else (math.nan,) * 4
        for m in ("exchanges", "warded", "ticks", *(f"use {n}" for n in TRINKETS)):
            row[m] = fmean(fmean(t[0].get(m, 0) for t in rows) for rows in visits.values())
        out[name] = row
    return out


def _total(row, measure):
    """time: the seconds of fighting and the healer's drinking for the mana spent on you (safe_time.HEALER_S)."""
    return row["seconds"] + safe_time.HEALER_S * row["healer"] if measure == "time" else row.get(measure, 0)


def _change(pairs, scale):
    d = [[x - y for x, y in zip(a, b, strict=True)] for a, b in pairs]
    means = [fmean(x) for x in d]
    mean = fmean(means)
    spread = 2 * math.sqrt(math.fsum((x - mean) ** 2 for x in means) / max(1, len(means) - 1) / len(means))
    dice = 2 * math.sqrt(math.fsum(math.fsum((x - fmean(r)) ** 2 for x in r) / max(1, len(r) - 1) / len(r) for r in d)) / len(d)
    return fmean(fmean(a) for a, _ in pairs), scale * mean, scale * spread, scale * dice


def report(doc):
    rows, base = doc["summary"], doc["base"]
    say = lambda r, p=2: f"{r[1]:+.{p}f} ± {r[2]:.{p}f} ({r[3]:.{p}f})"
    yield f"# Trinkets over whole runs: {doc['title']}"
    yield ""
    yield (f"{len(doc['visits'])} visits, {sum(v[1] for v in doc['visits'])} pulls, {doc['trials']} trials, seed {doc['seed']}, "
           f"snapshot {doc['snapshot']}, {len(rows)} plans. Changes against \"{base}\", ± two standard errors over the visits, "
           "in brackets of the dice alone. Troubled: deaths in 100 pulls of 5 or more or a boss.")
    yield ""
    yield ("| Plan | Survival cost % | Threat % | Healer mana % | Fighting and drinking, s a visit | Deaths a visit | "
           + " | ".join(f"{t.key}: deaths" for t in TROUBLES) + " | Exchanges | Uses |")
    yield "|" + "---|" * (8 + len(TROUBLES))
    for name, r in sorted(rows.items(), key=lambda x: (x[0] != base, x[1]["cost"][1])):
        used = ", ".join(f"{n.split()[0]} {r[f'use {n}']:.1f}" for n in TRINKETS if r[f"use {n}"])
        yield (f"| {name} | {say(r['cost'])} | {say(r['threat'])} | {say(r['healer'])} | {say(r['time'], 1)} | {say(r['died'], 3)} | "
               + " | ".join(say(r[t.key]) for t in TROUBLES) + f" | {r['exchanges']:.1f} | {used} |")
    b = rows[base]
    yield ""
    yield (f"Base a visit: cost {b['cost'][0]:.2f} pools, threat {b['threat'][0]:,.0f}, {b['seconds'][0]:.0f} s of combat, "
           f"{b['died'][0]:.3f} deaths, " + ", ".join(f"{t.key} {b[t.key][0]:.2f}" for t in TROUBLES) + " deaths per 100.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--work", type=Path, default=run_predictions.WORK)
    p.add_argument("--sv", type=Path)
    p.add_argument("--trials", type=int, default=24)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--only", nargs="+", help="play the base and the plans whose titles contain one of these, beside --pairs")
    p.add_argument("--calm", action="store_true", help="leave out the pulls in which something goes wrong")
    p.add_argument("--raised", type=float, nargs="?", const=round(cv.A_LEVEL ** 6, 2),
                   help="you and the enemies six levels higher, with hits this many times as large")
    p.add_argument("--owned", action="store_true", help="play the pairs and exchanges of the six trinkets he owns")
    p.add_argument("--zone", help="give every pull the biomes of this zone, such as \"Dire Maul\"")
    p.add_argument("--demons", action="store_true", help="every enemy counts as a Demon")
    p.add_argument("--mark", type=float, default=1., help="how often Mark of the Chosen starts, times its tooltip")
    p.add_argument("--pairs", nargs="+", help="play every pair of these trinkets, each also with the exchange for Essence")
    p.add_argument("--json", type=Path)
    a = p.parse_args(argv)
    saved = a.work / "save-copy" / "ForeverProtLogger.lua"
    say = lambda text: print(text, file=sys.stderr, flush=True)
    visits, orders, spends, template = read(a.work, a.sv or saved, a.workers)
    say(f"visits: {[(v.name, len(v.pulls)) for v in visits]}")
    zone = None
    if a.raised:
        free = [v.free for v in visits]
        visits, zone = [cv.raised(v, a.raised) for v in visits], biomes.biomes_of(SIXTY)
        for v, windows_of in zip(visits, free, strict=True):
            v.free = windows_of
    if a.zone:
        zone = biomes.biomes_of(a.zone)
        if not zone:
            p.error(f"config/biomes.yaml has no zone {a.zone!r}")
    if a.demons:
        for v in visits:
            v.pulls = [replace(q, encounter=replace(q.encounter, mobs=tuple(replace(m, creature_type="Demon")
                                                                            for m in q.encounter.mobs))) for q in v.pulls]
    chosen = pairs(a.pairs) if a.pairs else owned_plans() if a.owned else plans()
    base = next(iter(chosen))
    if a.only:
        chosen = {**(chosen if a.pairs else {}),
                  **{n: q for n, q in (chosen if a.owned else plans()).items() if n == base or any(x in n for x in a.only)}}
    study = Study(visits, orders, spends, a.trials, a.seed, zone, trouble=not a.calm, mark=a.mark)
    found = run(study, chosen, a.workers, say)
    title = f"raised to level 60, hits times {a.raised:g}" if a.raised else "recorded visits"
    title += (f", biomes of {a.zone}" if a.zone else "") + (", every enemy a Demon" if a.demons else "")
    title += f", Mark of the Chosen starting {a.mark:g} times as often" if a.mark != 1 else ""
    doc = dict(title=title, base=base,
               trials=a.trials, seed=a.seed, snapshot=template.base.snap.get("id"), visits=[(v.name, len(v.pulls)) for v in visits],
               summary=summary(found, base))
    if a.json:
        write_atomic(a.json, json.dumps(dict(doc, rows={n: {str(v): r for v, r in x.items()} for n, x in found.items()})))
    print("\n".join(report(doc)))


if __name__ == "__main__":
    main()
