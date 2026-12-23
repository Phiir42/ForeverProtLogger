"""Measure when enemies turn to the group's healer and what that costs you in heals, from Forever combat logs.

    python -m research.healer_attacks                                      # every log in the game's two log folders
    python -m research.healer_attacks --workers 4 --known 010226 --known 010326
    python -m research.healer_attacks run.txt second.txt

Prints Markdown with counts and fits only. It names no player, creature or log file and changes no table or model.
This module reads the logs. research/healer_attack_fits.py scores the rules, and research/healer_threat_worth.py prices more
or less of your threat. The study uses every pull in a dungeon in which the group's healer took part. An enemy's melee
swings show whom it attacks. The log records no target for an enemy that casts from a distance, so its choice is unknown
until it swings.
"""
import argparse
import math
import multiprocessing
import sys
import time
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

from model import pull_rules
from model.forever_prot_weights_model import ASSUMPTIONS, TALENTS
from pipeline import combatlog_lines as log
from pipeline import combatlog_pulls, debuff_lines, fpl_logs, healer_observations, recorded_encounters
from pipeline import replay_validation, sim_pool, survival_cost
from pipeline.cooldown_runs import CONTINENTS, RUN_BREAK_S

GROUP_FLAGS = sum(debuff_lines.GROUP)
TAUNT = "Judgement of Fury"
# An enemy that exchanges nothing with the group for this long and then returns counts as a new one with no threat (a
# judgement: three times the 5 s that end a pull).
QUIET_S = 15.0
# Heals that landed this long before a joining enemy's first exchange, for the rule that counts them on it. Enemies
# in combat run to the group unseen. 0, 2 and 3 s fitted the five development logs equally well, 4 s worse.
LEAD_S = 3.0
# These heals made no threat for the healer. The client gave the threat of an enemy the healer held (19 December 2026,
# five readings of your share of it): 1,843 damage read as 1,854 to 1,872 and 1,998 as 2,003 to 2,020 after 2,800
# healed by Prayer of Mending over five enemies, where half the healing would add 265 to 326. A second enemy read 1,243
# to 1,314 for 1,262 damage after 570 from the other three. Your own heals are left out as well: almost all of them were
# passive effects, and your threat reading rose by 0.0 (Touch of the Grave, median of 29 intervals between two readings
# without a judgement) and 0.18 (Krol'dok Resolve, 77 intervals) for each point healed per enemy.
NO_THREAT = frozenset({"Prayer of Mending", "Vampiric Embrace", "Devouring Plague", "Touch of the Grave"})
# The healer counts as part of a pull after a cast this long before it or during it (a judgement).
PRESENT_S = 60.0
# An enemy is on the healer for this long after a swing at the healer, or until its next swing or its death. Swings of
# one enemy come 2.0 s apart (median of 24,386 gaps in the five development logs).
HOLD_S = 3.0
# Damage to the healer over this long is recent (a judgement: about two casts).
RECENT_S = 6.0
STEP_S = 0.5            # seconds between the moments read for the healer's choice of a heal
START_S = 1.0           # a heal on you that starts this soon after a moment answers it (as fitted for ATTACKED_SHARE)
# A cast is matched to its success this long after its start: healer_observations.CAST_MATCH_S and a second of pushback.
CAST_S = healer_observations.CAST_MATCH_S + 1.0
# One spell that hits two members within this long is area damage: 4,105 such pairs in the five development logs share
# a timestamp and 749 more come within it.
AREA_S = 0.1
DEATH_S = 0.5           # a death this long after the pull's last exchange belongs to it (a judgement)
LOW_HEALTH = 0.4        # you miss at least this share in the moments that ATTACKED_SHARE was fitted on


class Swing(NamedTuple):
    """An enemy's melee swing at the group, hit or miss, with what the log showed before it. For an enemy that never
    swings, a direct spell that hit one member."""
    pull: int               # index in the log
    enemy: int              # index in the log
    size: int               # enemies that attacked you in the pull
    since: float            # seconds since the enemy's first exchange with the group
    last: str | None        # "you", "healer" or "other": its previous swing's target. None before its first swing
    target: str
    hit: bool               # you had damaged it
    judged: bool            # your Judgement of Fury reached it since its previous swing
    mana: bool              # it has mana
    cast: bool              # a spell of an enemy that never swings
    heals: float            # the healer's effective healing, each heal split over the enemies then engaged
    early: float            # the same for heals up to LEAD_S before its first exchange
    on_you: float           # the part of `heals` that healed you
    early_on_you: float
    damage: float           # the healer's damage to it
    yours: float            # your estimated threat
    current: float          # the previous target's estimated threat; the highest but the healer's when that is unknown
    share: float            # damage of this swing, of your maximum health
    at: float               # seconds into the pull
    holds: float            # seconds to the enemy's next swing or its death, at most HOLD_S
    others: float           # the highest threat of a member other than you and the healer


class Moment(NamedTuple):
    """A half second in which the healer was free to start a heal."""
    pull: int
    missing: float          # your missing health, a share
    healer_missing: float   # the healer's
    dead: bool              # the healer was dead
    on: int                 # enemies on the healer
    recent: float           # damage to the healer in the last RECENT_S, of your maximum health
    heal: str | None        # whom the direct heal starting within START_S reached: "you", "self" or "other"


class Visit(NamedTuple):
    """One run as one log shows it."""
    zone: str
    place: int              # the instance map
    begin: float            # epoch seconds of its first pull's start
    end: float              # and of its last pull's end


@dataclass
class Fight:
    """One pull in a dungeon with the group's healer."""
    run: int                # index in the log
    size: int
    dealt: Counter          # damage to the healer by source, of your maximum health (damage_sources)
    died: bool              # you died
    healer_died: bool
    healer_first: bool      # the healer died before you did
    casts: list = field(default_factory=list)       # (hits taken during a direct heal's cast, its seconds)
    held: Counter = field(default_factory=Counter)  # seconds of the pull by the number of enemies on the healer
    low: Counter = field(default_factory=Counter)   # half seconds at LOW_HEALTH: "all", and "answered" by a heal on you
    healed: bool = False    # a member healed you
    healing: float = 0.0    # the healer's direct heals on you, of your maximum health
    cost: Counter = field(default_factory=Counter)  # the pull's survival cost by part, in the healer's mana pools


@dataclass
class Scan:
    """What one log adds to the report."""
    known: bool
    runs: list              # a Visit for each run
    pulls: int = 0          # pulls in the log
    outside: int = 0        # pulls outside a dungeon
    alone: int = 0          # dungeon pulls without a healer who took part
    fights: dict = field(default_factory=dict)      # pull index to Fight
    swings: list = field(default_factory=list)
    moments: list = field(default_factory=list)


class Track:
    """A running total, read as it stood before a moment: an event cannot explain another with the same time."""
    __slots__ = ("times", "totals")

    def __init__(self):
        self.times, self.totals = [], [0.0]

    def add(self, t, amount):
        self.times.append(t)
        self.totals.append(self.totals[-1] + amount)

    def clear(self, t):
        self.add(t, -self.totals[-1])

    def before(self, t):
        return self.totals[bisect_left(self.times, t)]


@dataclass
class Enemy:
    """A hostile creature from its first exchange with the group to its death or its last exchange."""
    first: float
    last: float
    died: float | None = None
    mana: bool = False
    hit: float = math.inf                           # your first damage to it
    swings: list = field(default_factory=list)      # (seconds, target, damage)
    spells: list = field(default_factory=list)      # (seconds, target, damage, spell, periodic)
    judged: list = field(default_factory=list)
    dealt: defaultdict = field(default_factory=lambda: defaultdict(Track))      # threat from damage, by attacker
    healed: defaultdict = field(default_factory=lambda: defaultdict(Track))     # shares of heals, by healer
    healed_you: defaultdict = field(default_factory=lambda: defaultdict(Track))
    early: defaultdict = field(default_factory=lambda: defaultdict(Track))      # shares of heals before `first`
    early_you: defaultdict = field(default_factory=lambda: defaultdict(Track))

    @property
    def end(self):
        return self.last if self.died is None else self.died

    def area(self, t, target, spell):
        """True when the spell hit another member at the same time."""
        return any(name == spell and who != target and abs(at - t) <= AREA_S for at, who, _, name, _ in self.spells)

    def choices(self):
        """What shows whom it attacks: its swings, or for an enemy that never swings its direct spells at one member.
        (seconds, target, damage)"""
        return self.swings or [(t, who, amount) for t, who, amount, spell, periodic in self.spells
                               if not periodic and not self.area(t, who, spell)]

    def until(self, choices, n):
        """When a choice stops showing whom the enemy attacks."""
        following = choices[n + 1][0] if n + 1 < len(choices) else math.inf
        return min(choices[n][0] + HOLD_S, following, self.end)

    def threat(self, who, t):
        return self.dealt[who].before(t) + pull_rules.HEAL_THREAT * (self.healed[who].before(t)
                                                                     + self.early[who].before(t))

    def highest(self, t, *but):
        return max((self.threat(who, t) for who in {*self.dealt, *self.healed, *self.early} if who not in but),
                   default=0.0)


class Reader:
    """The group's exchanges, heals, casts and health readings in one log."""

    def __init__(self, me, date):
        self.me = me
        values = ASSUMPTIONS
        if date < recorded_encounters.PRE_TUNING:
            values = dict(values, RF_ALL=recorded_encounters.PRE_TUNING_RF_ALL)
        setup = SimpleNamespace(values=values, talents=TALENTS)
        self.mult = {on: pull_rules.threat_multipliers(setup, on) for on in (False, True)}
        self.fury = True        # until the log shows it removed
        self.live, self.enemies = {}, []
        self.heals = []         # others' heals: (seconds, caster, target, effective amount, spell, direct)
        self.casts = defaultdict(list)      # caster to (seconds, spell, started or landed)
        self.spent = defaultdict(list)      # caster to (seconds, share of the caster's mana pool) of casts on you
        self.health = defaultdict(lambda: ([], []))
        self.deaths = []
        self.zones = [(-math.inf, None, None)]

    def member(self, guid, flags):
        return guid == self.me or (guid.startswith("Player-") and bool(log.flag(flags) & GROUP_FLAGS))

    def ally(self, guid, flags):
        return self.member(guid, flags) or (guid.startswith(("Pet-", "Creature-", "Vehicle-"))
                                            and bool(log.flag(flags) & GROUP_FLAGS))

    def feed(self, e):
        if e.ev == "ZONE_CHANGE":
            self.zones.append((e.t, int(e.row[1]), e.row[2]))
        elif e.ev in healer_observations.HEAL_EVENTS:
            self._heal(e)
        elif e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS:
            self._exchange(e)
        elif e.ev in ("SPELL_CAST_START", "SPELL_CAST_SUCCESS"):
            if self.member(e.src, e.src_flags):
                self.casts[e.src].append((e.t, e.spell_name, e.ev == "SPELL_CAST_START"))
                self._spent(e)
        elif e.ev in ("UNIT_DIED", "PARTY_KILL"):
            self._death(e)
        elif e.dst == self.me and e.spell_name == "Righteous Fury" and e.ev.startswith("SPELL_AURA_"):
            self.fury = e.ev != "SPELL_AURA_REMOVED"
        if e.adv:
            self._reading(e)

    def _reading(self, e):
        guid, most = e.adv[log.A_GUID], log.log_num(e.adv[log.A_HPMAX])
        if guid.startswith("Player-") and most:
            times, shares = self.health[guid]
            times.append(e.t)
            shares.append(log.log_num(e.adv[log.A_HP]) / most)
        elif guid in self.live:
            self.live[guid].mana |= e.adv[log.A_PTYPE] == "0" and log.log_num(e.adv[log.A_POWMAX]) > 0

    def _spent(self, e):
        """The mana of a member's cast on you. The healer model leaves out Prayer of Mending, and so does this."""
        if e.ev == "SPELL_CAST_SUCCESS" and e.dst == self.me != e.src and e.adv and e.adv[log.A_GUID] == e.src \
                and e.adv[log.A_PTYPE] == "0" and e.spell_name not in healer_observations.MENDING:
            most = log.log_num(e.adv[log.A_POWMAX])
            if most:
                self.spent[e.src].append((e.t, log.log_num(e.adv[log.A_COST]) / most))

    def _enemy(self, guid, t):
        enemy = self.live.get(guid)
        if enemy is None or enemy.died is not None or t - enemy.last > QUIET_S:
            enemy = self.live[guid] = Enemy(t, t)
            self.enemies.append(enemy)
        enemy.last = t
        return enemy

    def _exchange(self, e):
        amount = log.damage_fields(e.sfx)["amount"] if e.ev in log.DAMAGE_EVENTS else 0
        if log.is_hostile_npc(e.src, e.src_flags) and self.ally(e.dst, e.dst_flags):
            enemy = self._enemy(e.src, e.t)
            if e.ev.startswith("SWING"):
                enemy.swings.append((e.t, e.dst, amount))
            elif amount:
                enemy.spells.append((e.t, e.dst, amount, e.spell_name, e.ev == "SPELL_PERIODIC_DAMAGE"))
        elif log.is_hostile_npc(e.dst, e.dst_flags) and self.ally(e.src, e.src_flags):
            enemy = self._enemy(e.dst, e.t)
            if not amount:
                return
            if e.src == self.me:
                enemy.hit = min(enemy.hit, e.t)
                source = replay_validation.SOURCE_OF.get(e.spell_name, "item_holy" if e.school == 0x2 else "other")
                amount *= self.mult[self.fury][source]
                if e.spell_name == TAUNT:
                    enemy.judged.append(e.t)
            enemy.dealt[e.src].add(e.t, amount)

    def _heal(self, e):
        if e.src == self.me or len(e.sfx) < 4 or not (self.member(e.src, e.src_flags)
                                                      and self.member(e.dst, e.dst_flags)):
            return
        amount, over, absorbed = (log.log_num(e.sfx[i]) for i in (0, 2, 3))
        self.heals.append((e.t, e.src, e.dst, max(0, amount - over - absorbed), e.spell_name, e.ev == "SPELL_HEAL"))

    def _death(self, e):
        if e.dst.startswith("Player-"):
            self.deaths.append((e.t, e.dst))
            for enemy in self.live.values():        # a dead player has no threat left
                if e.dst in enemy.dealt:
                    enemy.dealt[e.dst].clear(e.t)
        elif e.dst in self.live and self.live[e.dst].died is None:
            self.live[e.dst].died = e.t

    def share_heals(self):
        """Split each heal over the enemies in an exchange with the group at the time. This looks ahead: an enemy that
        the log never shows again drops out at its last exchange. Keeping it for QUIET_S more changes the log loss of
        the threat ratio by 0.2 of 545 and that of any rule by at most 2.6 (five development logs)."""
        waiting = sorted(self.enemies, key=lambda enemy: enemy.first)
        dead = [(t, who, None, 0.0, None, False) for t, who in self.deaths]
        engaged, n = [], 0
        for t, src, dst, amount, spell, _ in sorted(self.heals + dead, key=lambda heal: heal[0]):
            while n < len(waiting) and waiting[n].first <= t:
                engaged.append(waiting[n])
                n += 1
            engaged = [enemy for enemy in engaged if enemy.end >= t]
            joining = waiting[n:bisect_right(waiting, t + LEAD_S, key=lambda enemy: enemy.first)]
            if dst is None:
                for enemy in engaged + joining:
                    for heals in (enemy.healed, enemy.healed_you, enemy.early, enemy.early_you):
                        heals[src].clear(t)
                continue
            if spell in NO_THREAT or not amount:
                continue
            for enemy in engaged:
                enemy.healed[src].add(t, amount / len(engaged))
                if dst == self.me:
                    enemy.healed_you[src].add(t, amount / len(engaged))
            for enemy in joining:
                enemy.early[src].add(t, amount / (len(engaged) + len(joining)))
                if dst == self.me:
                    enemy.early_you[src].add(t, amount / (len(engaged) + len(joining)))

    def missing(self, who, t):
        """The share of health missing at the last reading before t; none without one."""
        times, shares = self.health[who]
        n = bisect_left(times, t)
        return 1 - shares[n - 1] if n else 0.0


def dungeon_runs(pulls, zones):
    """{pull index: run index} and a Visit for each run. A run is a visit to one instance map without RUN_BREAK_S
    between two pulls."""
    of, visits = {}, []
    last = (None, -math.inf)
    for n, p in enumerate(pulls):
        _, place, zone = zones[bisect_right(zones, p["t_start"], key=lambda z: z[0]) - 1]
        begin = datetime.fromisoformat(p["start"]).timestamp()
        if place is None or place in CONTINENTS:
            place = None
        elif place != last[0] or p["t_start"] - last[1] > RUN_BREAK_S:
            visits.append(Visit(zone, place, begin, begin))
        if place is not None:
            of[n] = len(visits) - 1
            visits[-1] = visits[-1]._replace(end=begin + p["t_end"] - p["t_start"])
        last = (place, p["t_end"])
    return of, visits


def run_numbers(scans):
    """{(scan, run in the scan): run over all scans}. A visit can go on in the next log file: 5 of 49 files begin
    within 5 minutes of the end of the one before."""
    visits = sorted(((visit, s, k) for s, scanned in enumerate(scans) for k, visit in enumerate(scanned.runs)),
                    key=lambda item: item[0].begin)
    numbers, last, n = {}, None, -1
    for visit, s, k in visits:
        if last is None or s == last[1] or visit.place != last[0].place or visit.begin - last[0].end > RUN_BREAK_S:
            n += 1
        numbers[s, k], last = n, (visit, s)
    return numbers


def run_healers(reader, pulls, of):
    """{run index: the member who healed you most in the run}."""
    starts = [p["t_start"] for p in pulls]
    by = defaultdict(Counter)
    for t, src, dst, amount, *_ in reader.heals:
        n = bisect_right(starts, t) - 1
        if dst == reader.me and n in of \
                and t <= pulls[n]["t_end"] + healer_observations.AFTER_S:
            by[of[n]][src] += amount
    return {run: heals.most_common(1)[0][0] for run, heals in by.items() if heals.total() > 0}


def swing_rows(reader, enemies, healer, n, p):
    """A Swing for each swing at the group inside the pull. enemies: (index in the log, Enemy) that overlap it."""
    def label(who):
        return "healer" if who == healer else "you" if who == reader.me else "other"
    for i, enemy in enemies:
        last = when = None
        choices = enemy.choices()
        for k, (t, target, amount) in enumerate(choices):
            if p["t_start"] <= t <= p["t_end"]:
                unknown = last in (None, healer)
                yield Swing(
                    n, i, p["n_attackers"], t - enemy.first, None if last is None else label(last), label(target),
                    enemy.hit < t, any((when or 0) <= j < t for j in enemy.judged), enemy.mana, not enemy.swings,
                    enemy.healed[healer].before(t), enemy.early[healer].before(t),
                    enemy.healed_you[healer].before(t), enemy.early_you[healer].before(t),
                    enemy.dealt[healer].before(t), enemy.threat(reader.me, t),
                    enemy.highest(t, healer) if unknown else enemy.threat(last, t),
                    amount / p["health"]["max"], t - p["t_start"], enemy.until(choices, k) - t,
                    enemy.highest(t, healer, reader.me))
            last, when = target, t


def damage_sources(enemies, healer, p):
    """Enemy damage to the healer in the pull, of your maximum health: "swing" at the healer; a single-target spell of
    an enemy whose last swing was at the healer ("spell"), at someone else ("other") or not made yet ("unseen"); and
    an "area" spell that hit two or more members at once. Periodic damage counts with the spells."""
    out = Counter()
    for _, enemy in enemies:
        for t, target, amount in enemy.swings:
            if target == healer and p["t_start"] <= t <= p["t_end"]:
                out["swing"] += amount
        for t, target, amount, spell, _ in enemy.spells:
            if target != healer or not p["t_start"] <= t <= p["t_end"]:
                continue
            if enemy.area(t, healer, spell):
                out["area"] += amount
                continue
            before = [who for at, who, _ in enemy.swings if at <= t]
            out["unseen" if not before else "spell" if before[-1] == healer else "other"] += amount
    return Counter({source: amount / p["health"]["max"] for source, amount in out.items()})


def healer_casts(reader, healer, p):
    """The healer's casts with a cast time around the pull: (start, end, whom a direct heal reached or None). A cast
    ends at its success. Without one it ends at the next start, the healer's death or CAST_S."""
    casts = [c for c in reader.casts[healer] if p["t_start"] - CAST_S <= c[0] <= p["t_end"] + CAST_S]
    landed = defaultdict(list)
    for t, src, dst, _, spell, direct in reader.heals:
        if src == healer and direct and p["t_start"] - CAST_S <= t <= p["t_end"] + CAST_S:
            landed[spell].append((t, dst))
    begun = [c for c in casts if c[2]]
    deaths = [t for t, who in reader.deaths if who == healer]
    out = []
    for i, (t, spell, _) in enumerate(begun):
        limit = min(t + CAST_S, begun[i + 1][0] if i + 1 < len(begun) else math.inf, *(at for at in deaths if at >= t))
        done = next((at for at, name, start in casts if not start and name == spell and t < at <= limit), None)
        reached = {dst for at, dst in landed[spell] if done is not None and abs(at - done) <= AREA_S}
        who = None if not reached else "self" if reached == {healer} else "you" if reached == {reader.me} else "other"
        out.append((t, limit if done is None else done, who))
    return out


def moments(reader, enemies, healer, n, p):
    """A Moment for each STEP_S of the pull in which the healer was not casting, the hits and seconds of each direct
    heal's cast, the seconds of the pull by the number of enemies on the healer, and Fight.low."""
    casts = healer_casts(reader, healer, p)
    hits = sorted((t, amount) for _, enemy in enemies for t, who, amount, *_ in enemy.swings + enemy.spells
                  if who == healer and amount)
    held = [(t, enemy.until(enemy.swings, k)) for _, enemy in enemies for k, (t, target, _) in enumerate(enemy.swings)
            if target == healer]
    dead = []
    for t, who in reader.deaths:
        if who == healer and t <= p["t_end"]:
            own = reader.casts[healer]
            again = bisect_right(own, t, key=lambda c: c[0])
            dead.append((t, own[again][0] if again < len(own) else math.inf))
    rows, seconds, low = [], Counter(), Counter()
    for k in range(int((p["t_end"] - p["t_start"]) / STEP_S)):
        t = p["t_start"] + k * STEP_S
        on = sum(a <= t < b for a, b in held)
        seconds[on] += STEP_S
        missing = reader.missing(reader.me, t)
        heal = next((who for start, _, who in casts if who and t <= start < t + START_S), None)
        if missing >= LOW_HEALTH:
            low["all"] += 1
            low["answered"] += heal == "you"
        if any(start < t < end for start, end, _ in casts):
            continue
        rows.append(Moment(
            n, missing, reader.missing(healer, t), any(a <= t < b for a, b in dead), on,
            sum(amount for at, amount in hits if t - RECENT_S <= at <= t) / p["health"]["max"], heal))
    heals = [(sum(a < at <= b for at, _ in hits), b - a) for a, b, who in casts if who]
    return rows, heals, seconds, low


def pull_cost(reader, enemies, healer, p, died, until):
    """The pull's survival cost in the healer's mana pools, by part, as pipeline/survival_cost.py charges a simulated
    pull: the healer's mana on you up to `until`, your lowest health, enemy melee on other players and your death."""
    times, shares = reader.health[reader.me]
    before = max(0, bisect_right(times, p["t_start"]) - 1)
    lowest = 0.0 if died else min(shares[before:bisect_right(times, p["t_end"])], default=1.0)
    melee = sum(amount for _, enemy in enemies for t, who, amount in enemy.swings
                if who != reader.me and who.startswith("Player-") and p["t_start"] <= t <= p["t_end"])
    return Counter(mana=sum(share for t, share in reader.spent[healer] if p["t_start"] <= t < until),
                   lowest=survival_cost.LOWEST_RATE * (1 - lowest),
                   group=survival_cost.TAKEN_RATE * melee / p["health"]["max"], death=survival_cost.DEATH_COST * died)


def scan(path, consts, known=False):
    """A Scan of one advanced combat log."""
    pulls = combatlog_pulls.Parser(consts).run(path)
    pulls = [p for p in pulls if p["health"]["max"]]
    if not pulls:
        return Scan(known, [])
    reader = Reader(consts["character"]["guid"], pulls[0]["start"])
    for e in log.iter_events(path, dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)):
        reader.feed(e)
    reader.share_heals()
    of, names = dungeon_runs(pulls, reader.zones)
    healers = run_healers(reader, pulls, of)
    out = Scan(known, names, len(pulls), len(pulls) - len(of))
    for n, run in of.items():
        p, healer = pulls[n], healers.get(run)
        if healer is None or not any(p["t_start"] - PRESENT_S <= t <= p["t_end"] for t, *_ in reader.casts[healer]):
            out.alone += 1
            continue
        # An enemy that is gone when the pull starts can still have hit the healer within RECENT_S.
        enemies = [(i, enemy) for i, enemy in enumerate(reader.enemies)
                   if enemy.first <= p["t_end"] and enemy.end >= p["t_start"] - RECENT_S]
        died = {who: t for t, who in reversed(reader.deaths) if p["t_start"] <= t <= p["t_end"] + DEATH_S}
        fight = Fight(run, p["n_attackers"], damage_sources(enemies, healer, p), reader.me in died, healer in died,
                      healer in died and died[healer] <= died.get(reader.me, math.inf))
        until = min(p["t_end"] + healer_observations.AFTER_S,
                    pulls[n + 1]["t_start"] if n + 1 < len(pulls) else math.inf)
        fight.cost = pull_cost(reader, enemies, healer, p, fight.died, until)
        on_you = [heal for heal in reader.heals if heal[2] == reader.me and p["t_start"] <= heal[0] < until]
        fight.healed = bool(on_you)
        fight.healing = sum(amount for t, src, _, amount, spell, direct in on_you
                            if src == healer and direct and t <= p["t_end"] and spell not in NO_THREAT) \
            / p["health"]["max"]
        out.swings.extend(swing_rows(reader, enemies, healer, n, p))
        rows, fight.casts, fight.held, fight.low = moments(reader, enemies, healer, n, p)
        out.moments.extend(rows)
        out.fights[n] = fight
    return out


def _job(job):
    path, known = job
    try:
        return scan(path, log.read_constants(), known)
    except SystemExit as exc:       # combatlog_pulls.Parser refuses a log without advanced lines
        return str(exc)


def scan_all(paths, known, workers):
    """Scans in the order of paths, and how many logs could not be read."""
    jobs = [(str(path), any(name in Path(path).name for name in known)) for path in paths]
    if workers > 1 and len(jobs) > 1:
        with ProcessPoolExecutor(min(workers, len(jobs)), mp_context=multiprocessing.get_context("spawn")) as pool:
            done = list(pool.map(_job, jobs))
    else:
        done = [_job(job) for job in jobs]
    return [s for s in done if isinstance(s, Scan)], sum(isinstance(s, str) for s in done)


def main(argv=None):
    from research import healer_attack_fits, healer_threat_worth
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="*", help="advanced combat logs (default: every one in the two log folders)")
    parser.add_argument("--known", action="append", default=[], metavar="TEXT",
                        help="a log whose name contains TEXT was used to choose the rules: fit on these logs and "
                             "score the others. Repeat for each log")
    parser.add_argument("--workers", type=int, default=sim_pool.workers(), help="logs to read at once")
    args = parser.parse_args(argv)
    paths = args.logs or fpl_logs.find_logs(log.read_constants(), None, 0, time.time())
    began = time.perf_counter()
    scans, refused = scan_all(paths, args.known, args.workers)
    print(healer_attack_fits.report(scans, refused))
    print("\n" + healer_threat_worth.report(scans))
    print(f"{len(paths)} logs in {time.perf_counter() - began:.0f} s", file=sys.stderr)


if __name__ == "__main__":
    main()
