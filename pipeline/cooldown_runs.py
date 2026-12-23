"""When to spend a long cooldown over a whole dungeon run, measured on recorded runs.

Chris's habit is to save long cooldowns for bosses. This script tests that habit against other ways of choosing the
moment, on the dungeon runs in the combat logs; the estimate policy's uses per pull by band (--table) are
model/item_effects.USE_POLICY, which the gear scores use.

Each run is read from the log as a timeline: every pull's enemies with their positions, health and death, your
position, the damage each enemy dealt you and the damage the group dealt each enemy. A use effect has a shape
(SHAPES) that says what one use at a given second would have done in that recorded fight:

  area      damage ticks to every enemy standing within `radius` yards of the spot you stood on when you used it,
            for `lasts` seconds (Chained Essence of Eranikus' cloud)
  target    damage ticks to the enemy you were hitting, for `lasts` seconds
  defensive a share of the damage you took in the next `lasts` seconds (an armor or damage reduction use)

A use's value comes in the objective's three measures. Damage is what the ticks dealt before each enemy died or left
the area. Threat equals that damage (a Nature effect: Righteous Fury raises Holy threat only). Survival is the damage
you would not have taken: the use kills each enemy sooner by its damage divided by the group's damage rate on that
enemy over its last 10 s, and that enemy's damage rate on you over the same 10 s stops that much sooner (an
estimate; it ignores the group switching to the next enemy sooner). A defensive use's survival is the damage it
would have prevented.

The policies spend one use whenever it is ready and their rule says so, at one of the 2-second steps of a pull:

  boss        the habit: at the first step of each boss pull with an enemy in reach, never on trash
  cooldown    at the first step of any pull with an enemy in reach
  estimate    when the value estimated from what you can see at that second (enemies within reach now, each
              enemy's health and how fast it is falling over the last 6 s, boss or not) reaches a threshold;
              boss pulls and trash have their own threshold, each fitted on the other runs (leave one run out)
  hindsight   the best plan for the run knowing every pull to come (dynamic programming over the steps). Nobody
              can play it; it bounds what any policy could get.

The policies choose on `score` (survival as damage you would not have taken). The report also values every plan on
the owner's survival cost (`full`, in healer pools: you, the rest of the group, your lowest health) and fits the
policies on that cost (`agreement`), to show where the two scores disagree.

Usage (on the PC, logs stay there; a wildcard is expanded):
  python pipeline/cooldown_runs.py LOG [LOG ...] [--player NAME] [--shapes cloud,...] [--out FILE]
"""
import argparse
import bisect
import collections
import glob
import itertools
import json
import math
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline.combatlog_lines import (
    A_GUID, A_HP, A_HPMAX, A_X, A_Y, DAMAGE_EVENTS, MISS_EVENTS, damage_fields, is_hostile_npc, iter_events, npc_id,
)
from pipeline import survival_cost

REPO = Path(__file__).resolve().parent.parent
NPCS = REPO / "config" / "dungeon_npcs.txt"
BOSS_SPELLS = REPO / "config" / "boss_spells.json"
# The cloud's use and its periodic damage (research/cloud_check.py).
CLOUD_USE, CLOUD_TICK = 12766, 1300240
# Map IDs of the two continents; any other map in a ZONE_CHANGE line is an instance.
CONTINENTS = {0, 1}
# A pull ends after this long with no damage or miss between the group and a hostile creature (a judgement: longer
# than a boss's pause between phases in the recorded runs, shorter than the walk to the next pack).
PULL_GAP_S = 6.0
# A gap this long between two pulls of one dungeon starts a new run (carried_runs.RUN_BREAK_S).
RUN_BREAK_S = 1800.0
STEP_S = 2.0
# A position older than this is not used to place a unit (combatlog_pulls uses the same order of age).
POSITION_AGE_S = 3.0
# Seconds of recent damage the in-the-moment estimate and the survival estimate read rates from.
RECENT_S = 6.0
TAIL_S = 10.0
# Group flags: the unit is yours, in your party or in your raid.
GROUP = 0x7


@dataclass
class Shape:
    """What one use does. kind: area, target or defensive; amount: damage a tick (area, target) or the share of
    damage taken prevented (defensive); every: seconds between ticks; lasts: seconds; radius: yards (area)."""
    name: str
    kind: str
    cooldown: float
    lasts: float
    amount: float = 0.0
    every: float = 2.0
    radius: float = 0.0


# Chained Essence of Eranikus (facts item.chained_essence_cloud): 140 Nature every 2 s for 20 s, 10 min cooldown.
# Radius 6 yd between unit centres: LOG, the group member's 3 uses in the Sunken Temple run of 19 December 2026
# (19 ticks): 6 yd predicts 20 ticks, 19 of them logged, and misses none; 5 yd predicts 13 and 7 yd 22
# (reach_check; docs/parser-validation.md, "Long cooldowns over whole runs").
CLOUD = Shape("Chained Essence of Eranikus", "area", 600.0, 20.0, 140.0, 2.0, 6.0)
SHAPES = {
    "cloud": CLOUD,
    # The same cloud on other cooldowns, to show how the best policy moves with the cooldown.
    "cloud-5m": Shape("cloud, 5 min cooldown", "area", 300.0, 20.0, 140.0, 2.0, 6.0),
    "cloud-30m": Shape("cloud, 30 min cooldown", "area", 1800.0, 20.0, 140.0, 2.0, 6.0),
    # A single-target damage use and a defensive use, both on a 10 min cooldown, for comparison of shapes.
    "target": Shape("single-target damage, 10 min", "target", 600.0, 20.0, 140.0, 2.0),
    "defensive": Shape("20% less damage taken for 20 s, 10 min", "defensive", 600.0, 20.0, 0.20),
    "target-5m": Shape("single-target damage, 5 min", "target", 300.0, 20.0, 140.0, 2.0),
    "target-30m": Shape("single-target damage, 30 min", "target", 1800.0, 20.0, 140.0, 2.0),
    "defensive-5m": Shape("20% less damage taken for 20 s, 5 min", "defensive", 300.0, 20.0, 0.20),
    "defensive-30m": Shape("20% less damage taken for 20 s, 30 min", "defensive", 1800.0, 20.0, 0.20),
}


# ----- reading the log -----

@dataclass
class Unit:
    """Everything the log says about one unit: positions (t, x, y), health shares (t, share), damage taken
    (t, amount), damage dealt to you (t, amount), the second it died, the seconds you hit it, damage it dealt
    the other players of the group (t, amount) and, for you, maximum health (t, health)."""
    guid: str
    name: str = ""
    pos: list = field(default_factory=list)
    hp: list = field(default_factory=list)
    hurt: list = field(default_factory=list)
    to_me: list = field(default_factory=list)
    died: float | None = None
    target_of_me: list = field(default_factory=list)
    to_group: list = field(default_factory=list)
    tops: list = field(default_factory=list)


@dataclass
class Pull:
    """One pull: seconds from the log's start, zone, the hostile units in it and the boss's name (or None)."""
    start: float
    end: float
    zone: str
    enemies: list
    boss: str | None = None
    instance: str | None = None


@dataclass
class Run:
    """One dungeon visit of one log: its pulls in order, your unit, every unit seen, and the log's cloud uses and
    ticks (Reader.clouds, Reader.ticks)."""
    log: str
    zone: str
    pulls: list
    me: Unit
    units: dict
    clouds: list = field(default_factory=list)
    ticks: list = field(default_factory=list)


def bosses(path=NPCS, spells=BOSS_SPELLS):
    """Creature IDs counted as bosses: Wowhead's boss flag in config/dungeon_npcs.txt, and every creature with a
    boss spell profile in config/boss_spells.json (Wowhead leaves the flag off some, such as Atal'alarion)."""
    out = {int(k) for k in json.loads(Path(spells).read_text(encoding="utf-8"))["bosses"] if str(k).isdigit()}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or "|" not in line:
            continue
        parts = line.split("|")
        if len(parts) > 6 and parts[6].strip() == "1" and parts[1].isdigit():
            out.add(int(parts[1]))
    return out


def _is_group(guid, flags):
    try:
        f = int(flags, 16)
    except (TypeError, ValueError):
        return False
    return guid.startswith(("Player-", "Pet-")) and bool(f & GROUP)


class Reader:
    """Collects units and pulls from a log's events (feed, then finish)."""

    def __init__(self, player):
        self.player = player
        self.me = None
        self.units = {}
        self.zone = None
        self.pulls = []
        self.cur = None
        self.clouds = []   # logged cloud uses by anyone: (second, caster, x, y)
        self.ticks = []    # (second, caster, enemy) of the cloud's periodic damage

    def unit(self, guid, name=""):
        u = self.units.get(guid)
        if u is None:
            u = self.units[guid] = Unit(guid, name)
        if name and not u.name:
            u.name = name
        return u

    def feed(self, e):
        if e.ev == "ZONE_CHANGE":
            self._zone(e)
            return
        if self.me is None:
            if e.src_name.split("-")[0] == self.player and e.src.startswith("Player-"):
                self.me = e.src
            elif e.dst_name.split("-")[0] == self.player and e.dst.startswith("Player-"):
                self.me = e.dst
        if e.adv:
            self._advanced(e)
        if e.spell_id == CLOUD_USE and e.ev == "SPELL_CAST_SUCCESS" and e.adv and e.adv[A_GUID] == e.src:
            self.clouds.append((e.t, e.src, float(e.adv[A_X]), float(e.adv[A_Y])))
        if e.spell_id == CLOUD_TICK and e.ev == "SPELL_PERIODIC_DAMAGE":
            self.ticks.append((e.t, e.src, e.dst))
        if e.ev == "UNIT_DIED" and e.dst in self.units:
            self.units[e.dst].died = e.t
        if self.zone is None:
            return
        if e.ev in DAMAGE_EVENTS or e.ev in MISS_EVENTS:
            self._fight(e)

    def _zone(self, e):
        self._close(math.inf)
        try:
            map_id = int(e.row[1])
        except (IndexError, ValueError):
            map_id = 0
        self.zone = e.row[2] if map_id not in CONTINENTS and len(e.row) > 2 else None

    def _advanced(self, e):
        guid = e.adv[A_GUID]
        if not guid.startswith(("Creature-", "Vehicle-")) and guid != self.me:
            return
        info_name = e.src_name if guid == e.src else e.dst_name if guid == e.dst else ""
        u = self.unit(guid, info_name)
        try:
            u.pos.append((e.t, float(e.adv[A_X]), float(e.adv[A_Y])))
            hp, top = float(e.adv[A_HP]), float(e.adv[A_HPMAX])
        except ValueError:
            return
        if top > 0:
            u.hp.append((e.t, hp / top))
            if guid == self.me:
                u.tops.append((e.t, top))

    def _fight(self, e):
        hostile_dst = is_hostile_npc(e.dst, e.dst_flags) and _is_group(e.src, e.src_flags)
        hostile_src = is_hostile_npc(e.src, e.src_flags) and _is_group(e.dst, e.dst_flags)
        if not (hostile_dst or hostile_src):
            return
        if self.cur is not None and e.t - self.cur["last"] > PULL_GAP_S:
            self._close(e.t)
        if self.cur is None:
            self.cur = dict(start=e.t, last=e.t, zone=self.zone, enemies={})
        self.cur["last"] = e.t
        enemy = e.dst if hostile_dst else e.src
        self.cur["enemies"].setdefault(enemy, None)
        u = self.unit(enemy, e.dst_name if hostile_dst else e.src_name)
        if e.ev not in DAMAGE_EVENTS:
            return
        amount = damage_fields(e.sfx)["amount"]
        if hostile_dst:
            u.hurt.append((e.t, amount))
            if e.src == self.me:
                u.target_of_me.append(e.t)
        elif e.dst == self.me:
            u.to_me.append((e.t, amount))
            self.unit(self.me).to_me.append((e.t, amount))
        elif e.dst.startswith("Player-"):
            u.to_group.append((e.t, amount))

    def _close(self, now):
        if self.cur is None:
            return
        self.pulls.append(Pull(self.cur["start"], self.cur["last"], self.cur["zone"], list(self.cur["enemies"])))
        self.cur = None

    def finish(self, log_name, boss_ids):
        """The runs of the log: pulls of one instance with no gap over RUN_BREAK_S."""
        self._close(math.inf)
        for u in self.units.values():
            u.pos, u.hp, u.tops = Track(u.pos), Track(u.hp), Track(u.tops)
        me = self.units.get(self.me) or Unit(self.me or "")
        runs: list[Run] = []
        for p in self.pulls:
            ids = {npc_id(g): self.units[g].name for g in p.enemies if g in self.units}
            p.boss = next((name for i, name in ids.items() if i in boss_ids), None)
            p.instance = _instance(p.enemies)
            last = runs[-1] if runs else None
            if (last and last.zone == p.zone and p.start - last.pulls[-1].end <= RUN_BREAK_S
                    and p.instance == last.pulls[-1].instance):
                last.pulls.append(p)
            else:
                runs.append(Run(log_name, p.zone, [p], me, self.units, self.clouds, self.ticks))
        return runs


def _instance(guids):
    """The instance ID (fifth field of a creature GUID) most of a pull's enemies carry: a new one is a new visit
    (Wailing Caverns was cleared four times in one evening)."""
    ids = collections.Counter(g.split("-")[4] for g in guids if g.count("-") >= 5)
    return ids.most_common(1)[0][0] if ids else None


def read_log(path, player, boss_ids):
    stats = dict(events=collections.Counter(), bad_lines=0, unexpected_layout=collections.Counter())
    reader = Reader(player)
    for e in iter_events(path, stats):
        reader.feed(e)
    return reader.finish(Path(path).name, boss_ids)


# ----- one use at one second -----

class Track(list):
    """A time-sorted list of samples whose first field is the second, with the seconds kept apart for bisect."""

    def __init__(self, samples=()):
        super().__init__(sorted(samples))
        self.times = [s[0] for s in self]


def _times(track):
    return track.times if isinstance(track, Track) else [s[0] for s in track]


def at(track, t, age=POSITION_AGE_S):
    """The sample of a time-sorted track nearest to t within age seconds, or None."""
    if not track:
        return None
    i = bisect.bisect_left(_times(track), t)
    best = None
    for j in (i - 1, i):
        if 0 <= j < len(track) and abs(track[j][0] - t) <= age and (best is None or
                                                                    abs(track[j][0] - t) < abs(best[0] - t)):
            best = track[j]
    return best


def before(track, t, age=POSITION_AGE_S):
    """The latest sample of a time-sorted track at or before t within age seconds (what you could see), or None."""
    i = bisect.bisect_right(_times(track), t) - 1
    return track[i] if i >= 0 and t - track[i][0] <= age else None


def rate(events, a, b):
    """Amount per second of (t, amount) events in [a, b]."""
    if b <= a:
        return 0.0
    return sum(x for t, x in events if a <= t <= b) / (b - a)


def end_of(u, pull):
    """The second an enemy stops mattering: its death, else its last event in the pull."""
    if u.died is not None and pull.start <= u.died <= pull.end + PULL_GAP_S:
        return u.died
    times = [t for t, _ in u.hurt] + [t for t, _ in u.to_me]
    times = [t for t in times if pull.start <= t <= pull.end]
    return max(times) if times else pull.end


def _gained(u, pull, dealt):
    """(seconds sooner u dies with `dealt` more damage, start and end of the window its rates are read over)."""
    end = end_of(u, pull)
    lo = max(pull.start, end - TAIL_S)
    group = rate(u.hurt, lo, end)
    if group <= 0 or dealt <= 0:
        return 0.0, lo, end
    return min(dealt / group, end - pull.start), lo, end


def _sooner(u, pull, dealt):
    """Damage you would not have taken because `dealt` more damage killed u sooner (the survival estimate)."""
    gained, lo, end = _gained(u, pull, dealt)
    return gained * rate(u.to_me, lo, end) if gained else 0.0


def _ticks(shape, t, until):
    """The tick seconds of a use at t that fall before `until`."""
    n = int(shape.lasts / shape.every + 1e-9)
    return [t + shape.every * k for k in range(1, n + 1) if t + shape.every * k <= until]


def realized(shape, run, pull, t):
    """(damage, survival) one use at second t of the pull would have given in the recorded fight."""
    if shape.kind == "defensive":
        taken = sum(x for s, x in run.me.to_me if t <= s <= t + shape.lasts)
        return 0.0, shape.amount * taken
    damage = survival = 0.0
    for guid, ticks in _hits(shape, run, pull, t).items():
        dealt = ticks * shape.amount
        damage += dealt
        survival += _sooner(run.units[guid], pull, dealt)
    return damage, survival


def _hits(shape, run, pull, t):
    """{enemy: ticks} a damage use at second t lands in the recorded fight."""
    if shape.kind == "area":
        spot = at(run.me.pos, t)
        return {} if spot is None else area_ticks(shape, run, pull, t, spot[1:])
    target = _my_target(run, pull, t)
    return {} if target is None else {target.guid: len(_ticks(shape, t, end_of(target, pull)))}


def max_health(run, t):
    """Your maximum health nearest to second t in the log, or None when the log never shows it."""
    near = at(run.me.tops, t, math.inf)
    return near[1] if near else None


def full(shape, run, pull, t, mine):
    """One use in the owner's survival cost (pipeline/survival_cost.survival_costs), in shares of the healer's mana
    pool: (total, healer, group, lowest) for `mine`, the damage you would not have taken (realized's survival).
      healer  TAKEN_RATE x mine over your maximum health (the healer spends that much less on you)
      group   TAKEN_RATE x the damage the rest of the group would not have taken (each enemy hit dies sooner, as
              for mine, at its recent damage rate on other players), over your maximum health
      lowest  LOWEST_RATE x how much higher your lowest health share in the pull would have been: the hits on you
              that no longer land (the enemy's hits in its last seconds, or the defensive share) raise every later
              health sample, capped at full health. The healer is assumed to heal as recorded, which overstates it
              when the healer would have healed less.
    Deaths (DEATH_COST) are left out: the logs cannot say whether a use would have prevented one. None without a
    logged maximum health."""
    hp = max_health(run, t)
    if not hp:
        return None
    removed, group = [], 0.0
    if shape.kind == "defensive":
        removed = [(s, shape.amount * x) for s, x in run.me.to_me if t <= s <= t + shape.lasts]
    else:
        for guid, ticks in _hits(shape, run, pull, t).items():
            u = run.units[guid]
            gained, lo, end = _gained(u, pull, ticks * shape.amount)
            if gained:
                removed += [(s, x) for s, x in u.to_me if end - gained <= s <= end]
                group += gained * rate(u.to_group, lo, end)
    healer = survival_cost.TAKEN_RATE * mine / hp
    group_cost = survival_cost.TAKEN_RATE * group / hp
    lowest = survival_cost.LOWEST_RATE * _lowest_gain(run, pull, removed, hp)
    return healer + group_cost + lowest, healer, group_cost, lowest


def _lowest_gain(run, pull, removed, hp):
    """How much your lowest health share in the pull rises when the (second, amount) hits in `removed` don't land."""
    samples = [(s, v) for s, v in run.me.hp if pull.start <= s <= pull.end + PULL_GAP_S]
    if not samples or not removed:
        return 0.0
    removed = sorted(removed)
    times = [s for s, _ in removed]
    cum = list(itertools.accumulate(x for _, x in removed))
    after = []
    for s, v in samples:
        i = bisect.bisect_right(times, s)
        after.append(min(1.0, v + (cum[i - 1] / hp if i else 0.0)))
    return max(0.0, min(after) - min(v for _, v in samples))


def area_ticks(shape, run, pull, t, spot):
    """{enemy: ticks} of an area use placed at spot (x, y) at second t: a tick lands on each enemy alive then and
    within the radius of the spot (unit centres)."""
    out = {}
    for g in pull.enemies:
        u = run.units.get(g)
        if u is None:
            continue
        n = 0
        for s in _ticks(shape, t, end_of(u, pull)):
            where = at(u.pos, s)
            if where is not None and math.hypot(where[1] - spot[0], where[2] - spot[1]) <= shape.radius:
                n += 1
        if n:
            out[g] = n
    return out


def _my_target(run, pull, t, seen=False):
    """The enemy you last hit at or before t in this pull, alive at t. seen: alive as far as you can tell at t (not
    yet dead), instead of before its recorded end."""
    best, when = None, -math.inf
    for g in pull.enemies:
        u = run.units.get(g)
        if u is None or (u.died is not None and u.died <= t if seen else end_of(u, pull) <= t):
            continue
        hits = [s for s in u.target_of_me if s <= t]
        if hits and hits[-1] > when:
            best, when = u, hits[-1]
    return best


def estimate(shape, run, pull, t):
    """The damage one use at t looks worth from what you can see then: the enemies within reach now, each
    expected to live its health over the rate its health fell in the last RECENT_S seconds (the pull's length so
    far when it has not fallen), and to stay where it is. A defensive use: your recent damage taken a second over
    the use's length."""
    if shape.kind == "defensive":
        return shape.amount * rate(run.me.to_me, t - RECENT_S, t) * shape.lasts
    spot = before(run.me.pos, t)
    if shape.kind == "area" and spot is None:
        return 0.0
    if shape.kind == "area":
        targets = [run.units[g] for g in pull.enemies if g in run.units]
    else:
        targets = [u for u in (_my_target(run, pull, t, seen=True),) if u is not None]
    total = 0.0
    for u in targets:
        if u.died is not None and u.died <= t:
            continue
        if shape.kind == "area":
            where = before(u.pos, t)
            if where is None or math.hypot(where[1] - spot[1], where[2] - spot[2]) > shape.radius:
                continue
        life = _expected_life(u, pull, t)
        total += min(int(shape.lasts / shape.every + 1e-9), int(life / shape.every)) * shape.amount
    return total


def _expected_life(u, pull, t):
    """Seconds an enemy looks to have left at t: health share over its recent fall a second."""
    now = before(u.hp, t, RECENT_S)
    then = before(u.hp, t - RECENT_S, RECENT_S)
    if now is None:
        return 0.0
    if then is None or then[1] <= now[1] or now[0] <= then[0]:
        return max(t - pull.start, STEP_S)
    fall = (then[1] - now[1]) / (now[0] - then[0])
    return now[1] / fall


# ----- policies -----

def steps(run, shape):
    """Every 2-second step of every pull: (second, pull index, boss, estimate, damage, survival, full survival in
    healer pools, healer pools a point of damage, (healer, group, lowest) parts). The last three are None without
    a logged maximum health."""
    out = []
    for i, pull in enumerate(run.pulls):
        t = pull.start
        while t <= pull.end:
            dmg, surv = realized(shape, run, pull, t)
            whole = full(shape, run, pull, t, surv)
            hp = max_health(run, t)
            out.append((t, i, pull.boss is not None, estimate(shape, run, pull, t), dmg, surv,
                        whole[0] if whole else None, survival_cost.TAKEN_RATE / hp if hp else None,
                        whole[1:] if whole else None))
            t += STEP_S
    return out


# Damage's weight against survival in both scores: a point of damage counts as DAMAGE_WEIGHT of a point of damage
# you would not have taken (a judgement: damage only breaks ties between uses of near-equal survival).
DAMAGE_WEIGHT = 1e-3


def score(step):
    """The optimizer's score of one use: the damage you would not have taken, then damage (threat equals damage
    here). It leaves out the healer's work on the rest of the group and your lowest health; score_full has them."""
    return step[5] + DAMAGE_WEIGHT * step[4]


def score_full(step):
    """The use in the owner's survival cost (full, healer pools), with damage weighted as in score, converted to
    pools at the rate a point of damage you take costs the healer. 0 for a step without a logged maximum health."""
    if step[6] is None:
        return 0.0
    return step[6] + DAMAGE_WEIGHT * step[4] * step[7]


def play(points, cooldown, rule):
    """The steps a policy spends uses on: the first step each time the use is ready and rule(step) says yes."""
    used, ready = [], -math.inf
    for s in points:
        if s[0] >= ready and rule(s):
            used.append(s)
            ready = s[0] + cooldown
    return used


def hindsight(points, cooldown, score=score):
    """The set of steps, at least a cooldown apart, with the highest total score."""
    times = [s[0] for s in points]
    best = [0.0] * (len(points) + 1)
    take = [False] * len(points)
    for i, s in enumerate(points):
        j = bisect.bisect_right(times, s[0] - cooldown, 0, i)
        with_it = score(s) + best[j]
        take[i] = with_it > best[i]
        best[i + 1] = with_it if take[i] else best[i]
    used, i = [], len(points)
    while i > 0:
        if take[i - 1]:
            used.append(points[i - 1])
            i = bisect.bisect_right(times, points[i - 1][0] - cooldown, 0, i - 1)
        else:
            i -= 1
    return used[::-1]


def boss_rule(s):
    """The habit: the first ready moment of a boss pull with an enemy in reach."""
    return s[2] and s[3] > 0


def cooldown_rule(s):
    return s[3] > 0


def threshold_rule(trash, boss):
    return lambda s: s[3] > 0 and s[3] >= (boss if s[2] else trash)


THRESHOLDS: tuple[float, ...] = (0, 280, 560, 840, 1120, 1400, 2100, 2800, 4200, 5600, 1e12)


def fit(train, cooldown, score=score):
    """The (trash, boss) thresholds with the highest total score over the training runs' steps."""
    best, pick = -math.inf, (0.0, 0.0)
    for trash in THRESHOLDS:
        for boss in THRESHOLDS[:-1]:
            total = sum(score(s) for points in train for s in play(points, cooldown, threshold_rule(trash, boss)))
            if total > best + 1e-9:
                best, pick = total, (trash, boss)
    return pick


BANDS = ("boss", "1", "2-4", "5+")


def band(pull):
    """The pull's profile band: boss, or by the number of enemies in it (1, 2-4, 5+), as the gear scores' profiles."""
    if pull.boss is not None:
        return "boss"
    n = len(pull.enemies)
    return "1" if n <= 1 else "2-4" if n <= 4 else "5+"


def totals(used, run):
    """Uses, damage, survival, uses by pull kind (boss, trash) and uses by band of a list of spent steps."""
    bands = collections.Counter(band(run.pulls[s[1]]) for s in used)
    return dict(uses=len(used), damage=sum(s[4] for s in used), survival=sum(s[5] for s in used),
                boss=sum(1 for s in used if s[2]), trash=sum(1 for s in used if not s[2]), pulls=len(run.pulls),
                bands=dict(bands))


def compare(runs, shape):
    """Per run, the totals of each policy, with the estimate policy fitted on the other runs."""
    points = [steps(r, shape) for r in runs]
    rows = []
    for k, r in enumerate(runs):
        train = points[:k] + points[k + 1:]
        trash, boss = fit(train, shape.cooldown) if train else (0, 0)
        pulls = len(r.pulls)
        out = dict(run=f"{r.zone} {r.log}", pulls=pulls, boss_pulls=sum(p.boss is not None for p in r.pulls),
                   minutes=(r.pulls[-1].end - r.pulls[0].start) / 60, thresholds=(trash, boss), policies={},
                   bands=dict(collections.Counter(band(p) for p in r.pulls)))
        for name, used in (("boss", play(points[k], shape.cooldown, boss_rule)),
                           ("cooldown", play(points[k], shape.cooldown, cooldown_rule)),
                           ("estimate", play(points[k], shape.cooldown, threshold_rule(trash, boss))),
                           ("hindsight", hindsight(points[k], shape.cooldown))):
            out["policies"][name] = totals(used, r)
        rows.append(out)
    return rows


# ----- checks -----

def estimate_error(runs, shape):
    """How well the in-the-moment estimate predicts a use's damage: (steps with an enemy in reach, mean estimate,
    mean realized damage, correlation)."""
    pairs = [(s[3], s[4]) for r in runs for s in steps(r, shape) if s[3] > 0 or s[4] > 0]
    if len(pairs) < 3:
        return len(pairs), None, None, None
    est, real = zip(*pairs)
    try:
        corr = statistics.correlation(est, real)
    except statistics.StatisticsError:
        corr = None
    return len(pairs), statistics.mean(est), statistics.mean(real), corr


def reach_check(runs, radii=(4.4, 5.0, 5.5, 6.0, 7.0)):
    """The area rule against the logged cloud uses (by anyone): per radius, (uses, logged ticks, predicted ticks,
    ticks predicted that the log has, enemies hit in the log that the rule misses)."""
    out = {}
    seen = set()
    uses = []
    for r in runs:
        for t, caster, x, y in r.clouds:
            pull = next((p for p in r.pulls if p.start - PULL_GAP_S <= t <= p.end), None)
            if pull is None or (r.log, t) in seen:
                continue
            seen.add((r.log, t))
            logged = collections.Counter(d for s, c, d in r.ticks if c == caster and t < s <= t + CLOUD.lasts + 1)
            uses.append((r, pull, t, (x, y), logged))
    for radius in radii:
        shape = Shape("check", "area", CLOUD.cooldown, CLOUD.lasts, CLOUD.amount, CLOUD.every, radius)
        logged_n = predicted = agree = missed = 0
        for r, pull, t, spot, logged in uses:
            got = area_ticks(shape, r, pull, t, spot)
            logged_n += sum(logged.values())
            predicted += sum(got.values())
            agree += sum(min(n, logged.get(g, 0)) for g, n in got.items())
            missed += sum(1 for g in logged if g not in got)
        out[radius] = (len(uses), logged_n, predicted, agree, missed)
    return out


def band_rates(rows, policy):
    """Uses per pull in each band over all runs, and the damage a use dealt in it on average."""
    out = {}
    for b in BANDS:
        pulls = sum(r["bands"].get(b, 0) for r in rows)
        uses = sum(r["policies"][policy]["bands"].get(b, 0) for r in rows)
        out[b] = uses / pulls if pulls else None
    return out


def per_use(rows, policy):
    """Uses per pull on bosses and on trash, and damage and survival per use, over all runs."""
    uses = sum(r["policies"][policy]["uses"] for r in rows)
    boss = sum(r["policies"][policy]["boss"] for r in rows)
    trash = sum(r["policies"][policy]["trash"] for r in rows)
    bp = sum(r["boss_pulls"] for r in rows)
    tp = sum(r["pulls"] - r["boss_pulls"] for r in rows)
    return dict(boss_per_pull=boss / bp if bp else None, trash_per_pull=trash / tp if tp else None,
                damage=sum(r["policies"][policy]["damage"] for r in rows) / uses if uses else 0.0,
                survival=sum(r["policies"][policy]["survival"] for r in rows) / uses if uses else 0.0)


def _ranks(values):
    order = sorted(range(len(values)), key=values.__getitem__)
    out = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2
        i = j + 1
    return out


def _rank_correlation(pairs):
    """Spearman correlation of (a, b) pairs, or None for fewer than three or no spread."""
    if len(pairs) < 3:
        return None
    try:
        return statistics.correlation(_ranks([a for a, _ in pairs]), _ranks([b for _, b in pairs]))
    except statistics.StatisticsError:
        return None


def _plans(mine, train, cooldown):
    """{plan: spent steps} of one run: the habit, and the estimate policy and hindsight chosen on either score."""
    chosen = {"boss": play(mine, cooldown, boss_rule)}
    for name, sc in (("optimizer", score), ("full", score_full)):
        trash, boss = fit(train, cooldown, sc) if train else (0, 0)
        chosen[f"estimate, {name} score"] = play(mine, cooldown, threshold_rule(trash, boss))
        chosen[f"hindsight, {name} score"] = hindsight(mine, cooldown, sc)
    return chosen


def _plan_totals(used):
    parts = [s[8] for s in used]
    return dict(uses=len(used), damage=sum(s[4] for s in used), survival=sum(s[5] for s in used),
                full=sum(score_full(s) for s in used), healer=sum(p[0] for p in parts),
                group=sum(p[1] for p in parts), lowest=sum(p[2] for p in parts))


def agreement(runs, shape):
    """How far the optimizer's score (score: the damage you would not have taken) agrees with the owner's survival
    cost (score_full: healer pools for you and the rest of the group, and your lowest health). Over the runs with a
    logged maximum health: the rank correlation of the two over every step with value, and each policy's plan, with
    the estimate thresholds and hindsight chosen on either score, valued on both."""
    points = [steps(r, shape) for r in runs]
    keep = [k for k, p in enumerate(points) if p and all(s[6] is not None for s in p)]
    pairs = [(score(s), score_full(s)) for k in keep for s in points[k] if score(s) > 0 or score_full(s) > 0]
    plans: dict = collections.defaultdict(collections.Counter)
    bands: dict = collections.defaultdict(collections.Counter)
    pulls: collections.Counter = collections.Counter()
    per_run: dict = collections.defaultdict(list)
    for k in keep:
        pulls.update(band(p) for p in runs[k].pulls)
        for name, used in _plans(points[k], [points[j] for j in keep if j != k], shape.cooldown).items():
            got = _plan_totals(used)
            plans[name].update(got)
            per_run[name].append(got["full"])
            bands[name].update(band(runs[k].pulls[s[1]]) for s in used)
    rates = {name: {b: (bands[name][b] / pulls[b] if pulls[b] else None) for b in BANDS} for name in plans}
    return dict(runs=len(keep), steps=len(pairs), rank=_rank_correlation(pairs),
                plans={n: dict(v) for n, v in plans.items()}, rates=rates, per_run=dict(per_run))


def _full_versus_boss(got, plan):
    """A plan's full cost saved against the boss habit's, with two standard errors of the per-run differences
    scaled to the total."""
    if plan == "boss":
        return "-"
    d = [a - b for a, b in zip(got["per_run"][plan], got["per_run"]["boss"], strict=True)]
    se = statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else 0.0
    return f"{sum(d):+.3f} ± {2 * se * len(d):.3f}"


def agreement_lines(name, shape, runs):
    got = agreement(runs, shape)
    if not got["runs"]:
        return
    yield f"### Optimizer score against the full survival cost, {shape.name}"
    yield ""
    yield (f"{got['runs']} runs with a logged maximum health, {got['steps']} steps with value. Rank correlation "
           "of the two scores over those steps: " + ("-" if got["rank"] is None else f"{got['rank']:.2f}") + ".")
    yield ""
    yield ("| Plan | Uses | Damage | Survival (damage you don't take) | Full cost saved, healer pools | vs boss "
           "| You | Rest of group | Lowest health | Share of full-score hindsight |")
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    best = got["plans"].get("hindsight, full score", {}).get("full") or 1.0
    for plan, v in got["plans"].items():
        yield (f"| {plan} | {v.get('uses', 0)} | {v.get('damage', 0):,.0f} | {v.get('survival', 0):,.0f} "
               f"| {v.get('full', 0):.3f} | {_full_versus_boss(got, plan)} | {v.get('healer', 0):.3f} "
               f"| {v.get('group', 0):.3f} "
               f"| {v.get('lowest', 0):.3f} | {100 * v.get('full', 0) / best:.0f}% |")
    yield ""
    yield "Uses per pull by band, estimate policy fitted on each score:"
    yield ""
    yield "| Fitted on | " + " | ".join(BANDS) + " |"
    yield "|---|" + "---:|" * len(BANDS)
    for plan in ("estimate, optimizer score", "estimate, full score"):
        yield f"| {plan} | " + " | ".join("-" if v is None else f"{v:.3f}" for v in got["rates"][plan].values()) + " |"
    yield ""


# ----- report -----

POLICIES = ("boss", "cooldown", "estimate", "hindsight")


def _paired_se(rows, a, b, key):
    d = [r["policies"][a][key] - r["policies"][b][key] for r in rows]
    if len(d) < 2:
        return 0.0
    return statistics.stdev(d) / math.sqrt(len(d))


def _versus(rows, policy, key):
    """A policy's total against the boss habit's, with two standard errors of the per-run differences scaled to
    the total."""
    if policy == "boss":
        return "-"
    diff = sum(r["policies"][policy][key] - r["policies"]["boss"][key] for r in rows)
    return f"{diff:+,.0f} ± {2 * _paired_se(rows, policy, 'boss', key) * len(rows):,.0f}"


def shape_lines(name, shape, runs):
    rows = compare(runs, shape)
    yield f"## {shape.name}"
    yield ""
    yield (f"Cooldown {shape.cooldown / 60:g} min, lasts {shape.lasts:g} s"
           + (f", reach {shape.radius:g} yd" if shape.radius else "") + f" ({name}).")
    yield ""
    yield ("| Policy | Uses | On bosses | On trash | Damage and threat | vs boss | Survival | vs boss "
           "| Survival, share of hindsight |")
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|"
    best = sum(r["policies"]["hindsight"]["survival"] for r in rows) or 1.0
    for policy in POLICIES:
        tot = {k: sum(r["policies"][policy][k] for r in rows) for k in ("uses", "boss", "trash", "damage",
                                                                         "survival")}
        yield (f"| {policy} | {tot['uses']} | {tot['boss']} | {tot['trash']} | {tot['damage']:,.0f} "
               f"| {_versus(rows, policy, 'damage')} | {tot['survival']:,.0f} | {_versus(rows, policy, 'survival')} "
               f"| {100 * tot['survival'] / best:.0f}% |")
    yield ""
    est = per_use(rows, "estimate")
    yield (f"Estimate policy: {est['boss_per_pull'] or 0:.2f} uses per boss pull and {est['trash_per_pull'] or 0:.2f} "
           f"per trash pull, {est['damage']:,.0f} damage and {est['survival']:,.0f} survival per use. Thresholds "
           "fitted on the other runs (trash, boss): "
           + ", ".join(f"{t:g}/{b:g}" if t < 1e11 else f"never/{b:g}" for t, b in
                       (r["thresholds"] for r in rows)) + ".")
    yield ""
    yield "Uses per pull by band (pulls in each band over all runs in brackets):"
    yield ""
    yield "| Policy | " + " | ".join(f"{b} ({sum(r['bands'].get(b, 0) for r in rows)})" for b in BANDS) + " |"
    yield "|---|" + "---:|" * len(BANDS)
    for policy in POLICIES:
        rates = band_rates(rows, policy)
        yield f"| {policy} | " + " | ".join("-" if v is None else f"{v:.3f}" for v in rates.values()) + " |"
    yield ""
    yield "| Run | Pulls | Bosses | Minutes | " + " | ".join(f"{p} survival" for p in POLICIES) + " |"
    yield "|---|---:|---:|---:|" + "---:|" * len(POLICIES)
    for r in rows:
        yield (f"| {r['run']} | {r['pulls']} | {r['boss_pulls']} | {r['minutes']:.0f} | "
               + " | ".join(f"{r['policies'][p]['survival']:,.0f}" for p in POLICIES) + " |")
    yield ""


def table(runs, shapes):
    """{shape: {cooldown, kind, rates: estimate policy's uses per pull by band}} for model/item_effects."""
    out = {}
    for name in shapes:
        shape = SHAPES[name]
        out[name] = dict(kind=shape.kind, cooldown_s=shape.cooldown,
                         rates=band_rates(compare(runs, shape), "estimate"))
    return out


def report(runs, shapes):
    lines = ["# Long cooldowns over whole runs", ""]
    taken = sum(x for r in runs for t, x in r.me.to_me
                if any(p.start <= t <= p.end for p in r.pulls))
    lines.append(f"{len(runs)} dungeon runs, {sum(len(r.pulls) for r in runs)} pulls, "
                 f"{sum(1 for r in runs for p in r.pulls if p.boss)} on bosses, {taken:,.0f} damage taken by you in "
                 "them. Damage and survival are totals "
                 "over the runs; survival is damage you would not have taken (estimated). The change against the "
                 "boss habit has two standard errors over runs.")
    lines.append("")
    reach = reach_check(runs)
    if any(v[0] for v in reach.values()):
        lines.append("The area rule against the logged cloud uses (unit centres within the radius of the cast spot):")
        lines.append("")
        lines.append("| Radius, yd | Uses | Logged ticks | Predicted ticks | Both | Enemies hit but not predicted |")
        lines.append("|---:|---:|---:|---:|---:|---:|")
        for radius, (n, logged, pred, both, missed) in reach.items():
            lines.append(f"| {radius:g} | {n} | {logged} | {pred} | {both} | {missed} |")
        lines.append("")
    n, mean_est, mean_real, corr = estimate_error(runs, CLOUD)
    if mean_est is not None:
        lines.append(f"In-the-moment estimate against the recorded outcome, cloud, {n} steps with an enemy in "
                     f"reach: mean estimate {mean_est:,.0f}, mean realized {mean_real:,.0f}, correlation "
                     + ("-" if corr is None else f"{corr:.2f}") + ".")
        lines.append("")
    for name in shapes:
        lines += list(shape_lines(name, SHAPES[name], runs))
        lines += list(agreement_lines(name, SHAPES[name], runs))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("logs", nargs="+")
    p.add_argument("--player", default="Phiir", help="Your character's name in the log")
    p.add_argument("--shapes", default=",".join(SHAPES), help="Comma-separated SHAPES to compare")
    p.add_argument("--min-pulls", type=int, default=8, help="Leave out runs with fewer pulls")
    p.add_argument("--out", help="Write the report here instead of printing it")
    p.add_argument("--table", help="Also write the estimate policy's uses per pull by band here (JSON)")
    a = p.parse_args(argv)
    ids = bosses()
    # PowerShell passes a wildcard through unexpanded.
    paths = sorted({f for pattern in a.logs for f in (glob.glob(pattern) or [pattern])})
    runs = [r for path in paths for r in read_log(path, a.player, ids) if len(r.pulls) >= a.min_pulls]
    text = report(runs, a.shapes.split(","))
    if a.table:
        Path(a.table).write_text(json.dumps(table(runs, a.shapes.split(",")), indent=1) + "\n", encoding="utf-8")
    if a.out:
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")


if __name__ == "__main__":
    main()
