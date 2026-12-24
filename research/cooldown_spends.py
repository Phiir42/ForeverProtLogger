"""The long cooldowns that cooldown_planner.py can spend, the rules that spend them, and one recorded visit played with
those rules on the event simulator.

A visit is one recorded dungeon run (carried_runs.split_runs). Its pulls are played in order with mana, cooldowns and
Forbearance carried from each to the next, as run_trials.play does. The enemies, their swing times and the time each
leaves are the recorded ones. Your casts, the damage that reaches you and the group healer's casts are simulated.
Health, seal, Holy Shield and Consecration at the start of a pull stay as recorded. After a death the visit goes on
with the next pull.
"""
import functools
import itertools
import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, NamedTuple

from model.pull_events import EPS, EV_MANA, EV_SELF_HEAL, EV_WAKE
from pipeline import carried_runs, consumable_values, creature_races, run_trials, survival_cost
from pipeline.aura_comparison import PER_SWING
from pipeline.pull_bands import PACKS
from pipeline.whole_runs import PROTECTION_RULE

ps = carried_runs.ps

HEALING_POTION, MANA_POTION, CLOUD = "Superior Healing Potion", "Superior Mana Potion", "Chained Essence of Eranikus"
# Rules are tried in this order: the installed ladder's (carried_runs.LADDER), then the uses it lacks.
ORDER = (ps.BULWARK, ps.LAY_ON_HANDS, ps.DIVINE_SHIELD, ps.DIVINE_PROTECTION, ps.PROTECTION, HEALING_POTION,
         MANA_POTION, CLOUD)
CLOUD_ITEM = 10455      # Chained Essence of Eranikus, the item that places the cloud
# A planned use goes out within this many seconds of its time or not at all: one global cooldown, which is what can
# hold it (a judgement).
GRACE = 1.5
# The shares of maximum health or mana, and the numbers of attackers, that a rule can use as its limit. No share
# reaches 2, so that limit spends at once. The steps of a tenth are a judgement. They hold the installed ladder's three.
SHARES = (2.0, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1)
COUNTS = (1, 2, 3, 4, 5, 6)
# What reaches the group of each point of enemy damage other than swings that an immunity keeps off you. Only an attack
# on one target can turn. Those were 49% of the 751,000 such damage you took in 68 dungeon runs of 7 November to 22
# December 2026. The rest hit several members at once or ticked. The same attack dealt another member 1.33 times what it
# dealt you (209 kinds, 4,204 hits on you, 1,813 on others). 95% of draws of whole runs give 0.56 to 0.76.
TURNED_OTHER = 0.65
# The casts that the log shows for the potions you drank, and the potion that stands for each here. The Satchel of
# Potions logs its own name for each use and shares no cooldown with them (uses 4 and 17 seconds apart in the logs).
DRINKS = {"Healing Potion": HEALING_POTION, "Restore Mana": MANA_POTION}
SATCHEL = "Satchel of Potions"


@dataclass(frozen=True)
class Spend:
    """One long cooldown. signal: what its rules read, "health" or "mana" (yours, as a share of the maximum) or
    "attackers" (the enemies fighting you now). cooldown: seconds from use to use. An item also has the cooldown it
    shares (key) and gives `heal` health or `mana` mana at once, or `tick` Nature damage to the enemies near you
    `ticks` times, `every` seconds apart. stock: the uses you carry for one visit, None for any number. seconds: how
    long an immunity lasts, None for the length in pull_rules.IMMUNITY."""
    name: str
    signal: str = "health"
    cooldown: float = 0.0
    stock: int | None = None
    key: str = ""
    heal: float = 0.0
    mana: float = 0.0
    tick: float = 0.0
    ticks: int = 0
    every: float = 0.0
    seconds: float | None = None

    @property
    def levels(self):
        return COUNTS if self.signal == "attackers" else SHARES


@dataclass(frozen=True)
class Rule:
    """Spend `name` once its signal has been past the limit of the current band for ps.REACTION seconds. limits has
    one entry for each of bands(signal, banding), None where the rule never spends. where: "boss" or "trash" for a
    rule on those pulls alone. after: spells that must be cooling down first, where a rule of this pull can spend
    them on the enemies fighting you."""
    name: str
    limits: tuple
    where: str | None = None
    banding: str = "attackers"
    after: tuple = ()


@dataclass(frozen=True)
class Route:
    """A Rule with one limit for each pull, by the pull's index. A pull left out has none."""
    name: str
    limits: dict[int, float]

    def rule(self, index, signal):
        return Rule(self.name, (self.limits.get(index),) * len(bands(signal, "attackers")))


@dataclass(frozen=True)
class Planned:
    """Spend `name` at these (index of the pull, second in it): a plan fixed in advance."""
    name: str
    uses: tuple[tuple[int, float], ...]


def bands(signal, banding):
    """The bands a rule has limits for. "attackers" bands follow the enemies fighting you now, "boss" bands also
    whether the pull has a boss. A rule on the number of attackers has one band, or boss and trash."""
    if signal == "attackers":
        return ("any pull",) if banding == "attackers" else ("boss", "trash")
    return PACKS if banding == "attackers" else ("boss", "trash, up to 4 attackers", "trash, 5+ attackers")


def band_index(signal, banding, engaged, boss):
    pack = 0 if engaged <= 1 else 1 if engaged <= 4 else 2      # PACKS
    if banding == "attackers":
        return 0 if signal == "attackers" else pack
    if boss:
        return 0
    return 1 if signal == "attackers" or pack < 2 else 2


def turned_on_group(swings, other):
    """The damage that the group takes when an immunity turns enemies on it. swings: the damage before armor of the
    swings kept off you, avoided ones included. other: the other damage kept off you. The same function prices the
    immunities in the logs (cooldown_windows.py)."""
    return PER_SWING * swings + TURNED_OTHER * other


def past(signal, level, sim):
    """Whether the signal is past the level now. The client keeps your health and mana from the addon in combat, but
    it lights a cue while either is under a share the addon chose (Emergency.lua). That comparison is all this
    makes. False while the simulator tracks no health."""
    if signal == "attackers":
        return sim.engaged >= level
    if signal == "mana":
        return sim.mana < level * sim.max_mana
    return sim.health is not None and sim.health < level * sim.max_hp


class Window(NamedTuple):
    """An immunity on you: its first and last second, and what each enemy's swings and Result.at_risk had come to when
    it began."""
    began: float
    ends: float
    swings: tuple
    at_risk: float


class Planner(ps.Priority):
    """`base`, with the uses that the rules and plans choose first, one a call as in carried_runs.Ladder. left: the
    uses that remain of each item with a stock. used lists (second, name, enemies fighting you) for every use. turned:
    the damage that the group took while an immunity was on you. loose: the enemy seconds of those times that at_risk
    holds."""

    def __init__(self, base, rules, spends, index=0, boss=False, left=None, reaction=ps.REACTION):
        super().__init__(())
        self.base, self.spends, self.reaction, self.boss = base, spends, reaction, boss
        self.left = dict(left or {})
        here = (None, "boss" if boss else "trash")
        rules = [r.rule(index, spends[r.name].signal) if isinstance(r, Route) else r for r in rules if r.name in spends]
        self.rules = [r for r in rules if isinstance(r, Rule) and r.where in here]
        self.planned = sorted((t, r.name) for r in rules if isinstance(r, Planned) for pull, t in r.uses if pull == index)
        self.by_name = {r.name: r for r in self.rules}
        self.since = {}         # rule number: the second its signal passed the limit
        self.used = []
        self.ticks = []         # seconds of the cloud's ticks to come
        self.window = None      # the Window of the immunity on you
        self.turned = self.loose = 0.0
        self.woken = False

    def __call__(self, sim):
        if not self.woken:
            self.woken = True
            for t, _ in self.planned:
                sim.wake_at(t)
        self._window(sim)
        self._cloud(sim)
        if sim.over or not sim.engaged:
            return
        if sim.died_at is None and not self._plan(sim):
            for i, rule in enumerate(self.rules):
                if self._due(sim, i, rule) and self.spend(sim, rule.name):
                    self.since.pop(i, None)
                    break
        self.base(sim)

    def _plan(self, sim):
        if not self.planned:
            return False
        self.planned = [(t, name) for t, name in self.planned if t + GRACE >= sim.now]
        for item in self.planned:
            if item[0] <= sim.now + EPS and self.spend(sim, item[1]):
                self.planned.remove(item)
                return True
        return False

    def _limit(self, sim, rule):
        """The rule's limit for the enemies fighting you now, None where it never spends."""
        return rule.limits[band_index(self.spends[rule.name].signal, rule.banding, sim.engaged, self.boss)]

    def _comes_first(self, sim, name):
        """Whether `name` is ready and has a rule that can spend it on the enemies fighting you now."""
        rule = self.by_name.get(name)
        return (rule is not None and self._limit(sim, rule) is not None and name in sim.spells
                and sim.usable(name, check_mana=False))

    def _due(self, sim, i, rule):
        if any(self._comes_first(sim, n) for n in rule.after):
            return False
        level = self._limit(sim, rule)
        if level is None or not past(self.spends[rule.name].signal, level, sim):
            self.since.pop(i, None)
            return False
        since = self.since.setdefault(i, sim.now)
        if sim.now + EPS < since + self.reaction:
            sim.wake_at(since + self.reaction)
            return False
        return True

    def spend(self, sim, name):
        """Use `name` now. False when it is cooling down or something else forbids it."""
        what = self.spends[name]
        if self.left.get(name, 1) < 1:
            return False
        if what.key:
            # An item needs no global cooldown and can't be used during a cast (a judgement, not measured).
            if sim.casting is not None or sim.ready.get(what.key, 0.0) > sim.now + EPS:
                return False
            sim.ready[what.key] = sim.now + what.cooldown
            sim.wake_at(sim.now + what.cooldown)
            self._item(sim, what)
        elif name not in sim.spells or not sim.usable(name) or not sim.cast(name):
            return False
        elif name in ps.IMMUNITY:
            if what.seconds is not None:
                self._lasts(sim, name, sim.now + what.seconds)
            self.window = Window(sim.now, sim.immune_end, tuple(m["swings"] for m in sim.by_mob), sim.at_risk)
            sim.wake_at(sim.immune_end)
        if name in self.left:
            self.left[name] -= 1
        self.used.append((sim.now, name, sim.engaged))
        return True

    @staticmethod
    def _lasts(sim, name, end):
        """Let the immunity just cast end at this second. pull_rules.IMMUNITY has 10 seconds for Divine Shield, the
        length of its first rank. The second lasts 12 (tooltip of 22 December 2026; 11.9 to 12.0 s in three casts)."""
        _, _, blocks_attacks, kept = ps.IMMUNITY[name]
        sim.immune_end = end
        if blocks_attacks:
            sim.no_attack_end = end
            sim.schedule(end, EV_WAKE, "melee")
        if kept < 1:
            sim.kept_end = end

    def _item(self, sim, what):
        if what.heal:
            for key in ("self", "self_over"):
                sim.healing.setdefault(key, 0.0)
            sim.schedule(sim.now, EV_SELF_HEAL, what.heal)
        if what.mana:
            sim.schedule(sim.now, EV_MANA, what.mana)
        for k in range(1, what.ticks + 1):
            self.ticks.append((sim.now + k * what.every, what.tick))
            sim.wake_at(sim.now + k * what.every)

    def _cloud(self, sim):
        # A replay has no positions. The enemies that stood in your Consecration (8 yards) stand for those in the
        # cloud (6 yards), at most four as in the gear scores (config/facts.yaml, item.chained_essence_cloud). The
        # scores leave out the ticks' critical hits, and so does this.
        while self.ticks and self.ticks[0][0] <= sim.now + EPS:
            when, amount = self.ticks.pop(0)
            if when < sim.now - EPS:
                continue        # no enemy was fighting you at that second
            near = [i for i in range(sim.n) if sim.state[i] == 1 and sim.mobs[i].in_ground][:4]
            for i in near:
                sim._deal(i, amount * (2 if sim.mobs[i].creature_id in trolls() else 1), "item")

    def _window(self, sim, over=False):
        """Price an immunity that has ended. Under it the enemies turn on the group, and the simulator leaves that
        damage out (the note above pull_rules.IMMUNITY). Blessing of Protection stops physical swings only."""
        if self.window is None or not (over or sim.now + EPS >= self.window.ends):
            return
        window, self.window = self.window, None
        physical = sim.immune_physical
        swings = sum((mine["swings"] - had) * m.swing for m, mine, had in zip(sim.mobs, sim.by_mob, window.swings)
                     if m.physical_swing or not physical)
        self.turned += turned_on_group(swings, 0.0 if physical else other_damage(sim, window.began, window.ends))
        self.loose += sim.at_risk - window.at_risk

    def finish(self, sim):
        self._window(sim, over=True)


def other_damage(sim, began, ends):
    """The recorded damage other than swings that an immunity between these seconds kept off you. A recorded pull has it
    as single hits, with the enemy that dealt it only where enemies die from damage (dynamic_fights)."""
    left = {i: t for t, i, _ in sim.deaths}
    hits = [(t, amount, math.inf) for t, amount in sim.enc.other_hits]
    hits += [(t, amount, left.get(i, math.inf)) for i, m in enumerate(sim.mobs) for t, amount in (*m.other_hits, *m.magic_hits)]
    return sum(amount for t, amount, gone in hits if began < t < min(ends, gone) and t <= sim.now + EPS)


class Watch(Planner):
    """A Planner that notes in `first` the second at which each level of a signal had held for the reaction time in one
    band of attackers, by (band, number of the level). It changes nothing in the pull."""

    def __init__(self, *args, watch, **kw):
        super().__init__(*args, **kw)
        self.watch, self.band = watch, None
        self.first, self.held = {}, {}      # held: number of the level: the second it was passed in this band

    def __call__(self, sim):
        if sim.died_at is None:
            signal = self.watch.signal
            band = band_index(signal, "attackers", sim.engaged, self.boss)
            if band != self.band:
                self.band, self.held = band, {}
            for j, level in enumerate(self.watch.levels):
                if (band, j) in self.first:
                    continue
                if not past(signal, level, sim):
                    self.held.pop(j, None)
                elif sim.now + EPS < (due := self.held.setdefault(j, sim.now) + self.reaction):
                    sim.wake_at(due)
                else:
                    self.first[band, j] = sim.now
        super().__call__(sim)


class Outcome(NamedTuple):
    """One simulated pull. cost: its survival cost in pools of the healer's mana. turned: the part of it for the damage
    that your immunities turned on the group. low: lowest health as a share of the maximum, 1 without tracked health.
    healer: the share of a pool the healer spent on you. opening: your mana at the start. seconds: how long the pull
    lasted. uses: Planner.used."""
    cost: float
    turned: float
    threat: float
    dealt: float
    taken: float
    died: bool
    low: float
    healer: float
    opening: float
    seconds: float
    uses: tuple


@dataclass
class Visit:
    """One recorded run: its carried_runs.RunPulls, the outside mana between them (carried_runs.fit_outside), what the
    log shows for each pull, your immunities in it (cooldown_windows) and the potions you drank (without_drinks)."""
    name: str
    pulls: list
    outside: tuple = (0.0, 0.0)
    logged: list = field(default_factory=list)
    windows: list = field(default_factory=list)
    drinks: tuple = ()

    @property
    def level(self):
        return sorted(p.setup.char["LEVEL"] for p in self.pulls)[len(self.pulls) // 2]

    @property
    def start(self):
        return self.pulls[0].at

    @property
    def end(self):
        return max(p.at + p.seconds for p in self.pulls)


@functools.cache
def trolls():
    return frozenset(i for i, race in creature_races.load().items() if race == "Troll")


def tooltips(snapshot):
    """({spell: seconds from use to use}, {immunity: seconds it lasts}) from the tooltips in a snapshot's spellbook,
    which include your talents. The spellbook lists the highest rank last. The simulator's spells take the cooldown
    before talents for Divine Shield, Divine Protection and Blessing of Protection (5 minutes where the tooltips of 22
    December 2026 say 4)."""
    cooldowns, lasts = {}, {}
    for spell in (snapshot.get("spellbook") or {}).get("spells") or ():
        for line in spell.get("tooltip") or ():
            text = str(line.get("r") or line.get("l") or "")
            if found := re.fullmatch(r"([\d.]+) (sec|min|hour|hr) cooldown", text):
                cooldowns[spell["name"]] = float(found[1]) * dict(sec=1, min=60).get(found[2], 3600)
            elif spell["name"] in ps.IMMUNITY and (found := re.search(r"\bfor ([\d.]+) sec", text)):
                lasts[spell["name"]] = float(found[1])
    return cooldowns, lasts


def carried(snapshot):
    """{consumable: how many} in the snapshot's bags."""
    out = {}
    for item in (snapshot.get("bags") or {}).get("consumables") or ():
        out[item["name"]] = out.get(item["name"], 0) + int(item.get("count") or 0)
    return out


def available(snapshot):
    """{name: Spend} of what the snapshot shows you have: the defensive spells of its spellbook, the two potions of
    config/consumables.yaml, as many as its bags hold, and, with the trinket worn or in the bags, the cloud of
    config/facts.yaml's item.chained_essence_cloud (140 Nature damage every 2 s for 20 s; the tooltip's cooldown is 10
    minutes). The potions share one cooldown."""
    (cooldowns, lasts), bags = tooltips(snapshot), carried(snapshot)
    out = {n: Spend(n, cooldown=cooldowns[n], seconds=lasts.get(n)) for n in ORDER if n in cooldowns}
    rows = {row["name"]: row for row in consumable_values.load_config()}
    for name, signal in ((HEALING_POTION, "health"), (MANA_POTION, "mana")):
        if bags.get(name):
            out[name] = Spend(name, signal, rows[name]["cooldown"], bags[name], rows[name]["group"], **rows[name]["effect"])
    items = [*(snapshot.get("equipped") or ()), *((snapshot.get("bags") or {}).get("gear") or ())]
    if any(item.get("item_id") == CLOUD_ITEM for item in items):
        out[CLOUD] = Spend(CLOUD, "attackers", 600.0, key=CLOUD, tick=140.0, ticks=10, every=2.0)
    return out


def with_cooldowns(visit, spends):
    """The visit with today's spell cooldowns in every pull, so that the answer fits the character as it is now."""
    def now(pull):
        spells = {n: replace(s, cooldown=spends[n].cooldown) if n in spends else s
                  for n, s in pull.setup.spells.items()}
        return replace(pull, setup=replace(pull.setup, spells=spells))
    return replace(visit, pulls=[now(p) for p in visit.pulls])


def without_drinks(visit, spends):
    """The visit without the health and mana of the potions you drank in its pulls, and with those drinks as plans
    (Visit.drinks). The habit then drinks them at the same seconds out of today's bags, and the shared cooldown holds. A
    potion that `spends` lacks stays in the pull as recorded."""
    pulls, logged, uses = [], [], {}
    for i, (pull, seen) in enumerate(itertools.zip_longest(visit.pulls, visit.logged)):
        drunk = [(c[0], DRINKS[c[1]]) for c in pull.recorded if DRINKS.get(c[1]) in spends]
        for t, name in drunk:
            uses.setdefault(name, []).append((i, t))
        times = [t for t, _ in drunk]
        pulls.append(replace(pull, encounter=_undrunk(pull.encounter, times)))
        logged.append(seen and {**seen, "fight": seen["fight"] and _undrunk(seen["fight"], times)})
    return replace(visit, pulls=pulls, logged=[seen for seen in logged if seen],
                   drinks=tuple(Planned(name, tuple(uses[name])) for name in ORDER if name in uses))


def _undrunk(encounter, times):
    # The log writes a potion's effect within two milliseconds of its cast.
    def kept(events):
        return tuple(e for e in events if not any(abs(e[0] - t) < 0.01 for t in times))
    return replace(encounter, self_heals=kept(encounter.self_heals), mana_events=kept(encounter.mana_events))


def policy(pull, index, orders, rules, spends, watch=None, left=None):
    """The installed orders, with these rules in place of the installed ladder."""
    base = run_trials.policy(pull, pull.setup, orders).base
    args: dict[str, Any] = dict(index=index, boss=bool(pull.boss), left=left)
    return Watch(base, rules, spends, watch=watch, **args) if watch else Planner(base, rules, spends, **args)


def play_pull(pull, start, planner, seed, made=ps.Pull):
    """One pull on one seed: its Outcome and the carried_runs.Carry it leaves. made: the class that plays it."""
    sim = made(pull.setup, pull.encounter, start, planner, pull.casts, seed)
    result = sim.run()
    planner.finish(sim)
    hp, enc = pull.setup.char["HP"], pull.encounter
    # pull_cost charges the enemies at risk already, in a pull with a modeled healer.
    charged = planner.loose * survival_cost.group_swing_rate(enc) * enc.loose_net if enc.healer is not None else 0.0
    turned = survival_cost.TAKEN_RATE * max(0.0, planner.turned - charged) / hp
    cost = run_trials.pull_cost(result, pull) + turned
    if result.died_at is not None and enc.healer is None:
        cost += survival_cost.DEATH_COST        # pull_cost adds it only for a pull with a modeled healer
    low = 1.0 if result.health_min is None else survival_cost.lowest_share(result, hp)
    return Outcome(cost, turned, result.threat, sum(result.damage_by_source.values()),
                   result.taken["melee"] + result.taken["other"], result.died_at is not None, low,
                   result.healing.get("healer_mana", 0.0), start.mana, result.seconds, tuple(planner.used)
                   ), carried_runs.after(pull, sim, result)


def opening(visit, index, carry):
    """The Start of a pull: as recorded for the first, else with what the pull before it left."""
    pull = visit.pulls[index]
    return pull.start if carry is None else carried_runs.opening(pull, pull.start, carry, visit.outside)


def seed_of(visit, trial, index, seed=0):
    """The dice of one pull of one trial, numbered as run_trials.play numbers them. Every way of playing a visit uses
    the same, so two ways differ only by what they do."""
    return seed + trial * len(visit.pulls) + index


def play(visit, orders, rules, spends, trial, seed=0):
    """One trial of the visit with these rules: an Outcome per pull."""
    rules, carry, out = tuple(rules), None, []
    left = {name: spend.stock for name, spend in spends.items() if spend.stock is not None}
    for i, pull in enumerate(visit.pulls):
        planner = policy(pull, i, orders, rules, spends, left=left)
        outcome, carry = play_pull(pull, opening(visit, i, carry), planner, seed_of(visit, trial, i, seed))
        left = planner.left
        out.append(outcome)
    return out


def ladder():
    """The installed emergency cues (carried_runs.LADDER) as rules for every pull, by spell."""
    return {name: Rule(name, (share,) * 3, after=after) for name, share, after in carried_runs.LADDER}


def habit(visit=None):
    """What Chris does now, by cooldown; the ones left out are never used.

    Templar's Bulwark goes out at its cue on any pull. In the logs of his eight grouped visits at level 44 to 53 (5 to
    19 December 2026, 357 pulls) he cast it 61 times, at a median 70% of maximum health where the log gives it (51
    casts, middle half 62 to 83%). The other rules are his habit of saving a long cooldown for bosses: the ladder's
    Lay on Hands and Divine Shield on boss pulls alone, and the cloud at the first contact with one. In those logs he
    cast Lay on Hands 3 times, Divine Shield once and neither of the other two immunities. Potions go out where he drank
    one in this visit (without_drinks), 4 in those logs."""
    saved = {n: replace(r, where="boss") for n, r in ladder().items() if n != ps.BULWARK}
    drinks = {plan.name: plan for plan in visit.drinks} if visit else {}
    return {ps.BULWARK: ladder()[ps.BULWARK], **saved, CLOUD: Rule(CLOUD, (1,), where="boss"), **drinks}


def protection_cue():
    """whole_runs' threshold for Blessing of Protection on yourself. It has no cue in game."""
    name, share, after = PROTECTION_RULE
    return Rule(name, (share,) * 3, after=after)
