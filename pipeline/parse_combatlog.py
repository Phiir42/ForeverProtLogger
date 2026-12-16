#!/usr/bin/env python3
"""parse_combatlog.py: per-pull aggregates from WoW: Forever's advanced combat log.

Reads WoWCombatLog-*.txt (COMBAT_LOG_VERSION 22, advanced logging on), splits it into
pulls, and writes one record per pull in the Phase 2 shape (see README, "Pull records").
`--summary` prints the model's LOG inputs aggregated over the selected pulls.
`--combatant` prints your COMBATANT_INFO (stats, ratings, armor, talents, gear) at each boss
encounter and adds it to the written records (see README, "Boss encounter record").

    .venv\\Scripts\\python pipeline\\parse_combatlog.py <log> [--since ...] [--until ...] [--zone ...]
        [--summary] [--gap-sensitivity] [--combatant] [--out inputs\\pulls_<log>.json]

Thresholds and names live in config/constants.yaml.
"""
import argparse
import bisect
import collections
import csv
import datetime as dt
import functools
import json
import math
import os
import statistics
import sys

import yaml

from combatant_info import (
    CI_GUID as CI_GUID, CI_FACTION as CI_FACTION, CI_STATS as CI_STATS, CI_RATINGS as CI_RATINGS,
    CI_ARMOR as CI_ARMOR, CI_SPEC as CI_SPEC, CI_TALENTS as CI_TALENTS, CI_PVP as CI_PVP,
    CI_ITEMS as CI_ITEMS, CI_AURAS as CI_AURAS, CI_TAIL as CI_TAIL, CI_N as CI_N,
    parse_bracketed as parse_bracketed, parse_combatant_info as parse_combatant_info,
    combatant_changes as combatant_changes, attach_combatants as attach_combatants,
    format_encounters as format_encounters,
)
from combat_summary import (
    ARCS as ARCS, BLOCK_KINDS as BLOCK_KINDS, PHYSICAL as PHYSICAL, SCHOOL_NAMES as SCHOOL_NAMES,
    pct as pct, se_pct as se_pct, block_by_state as block_by_state, linfit as linfit, summarize as summarize,
)
from pull_effects import FearClock, PullEffects

SCHEMA_VERSION = 1
# The rule for which units a pull contains. An export records the number it was written under, and a script that
# pairs an export with the log again reads the attacker count and length from the log when the number is lower
# (build_item_scores.match_recordings). 1: creatures with the hostile reaction bit. 2: also the neutral bit.
PULL_RULES = 2
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# Advanced block field indices (19 fields; see constants.yaml).
A_GUID, A_OWNER, A_HP, A_HPMAX, A_AP, A_SP, A_ARMOR, A_ABSORB = range(8)
A_PTYPE, A_POW, A_POWMAX, A_COST, A_LEVEL = 10, 11, 12, 13, 18
A_X, A_Y, A_FACING = 14, 15, 17     # yards; facing in radians, on the same axes as atan2(dy, dx)
ADV_N = 19

ADV_EVENTS = {
    "SWING_DAMAGE", "SWING_DAMAGE_LANDED", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE",
    "SPELL_BUILDING_DAMAGE", "DAMAGE_SHIELD", "DAMAGE_SPLIT", "SPELL_HEAL", "SPELL_PERIODIC_HEAL",
    "SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE", "SPELL_DRAIN", "SPELL_PERIODIC_DRAIN", "SPELL_LEECH",
    "SPELL_PERIODIC_LEECH", "SPELL_CAST_SUCCESS", "ENVIRONMENTAL_DAMAGE",
}
DAMAGE_EVENTS = {"SWING_DAMAGE", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD",
                 "DAMAGE_SPLIT", "SPELL_BUILDING_DAMAGE"}
MISS_EVENTS = {"SWING_MISSED", "RANGE_MISSED", "SPELL_MISSED", "SPELL_PERIODIC_MISSED", "DAMAGE_SHIELD_MISSED"}
NO_BASE = {"COMBAT_LOG_VERSION", "ZONE_CHANGE", "MAP_CHANGE", "ENCOUNTER_START", "ENCOUNTER_END",
           "COMBATANT_INFO", "CHALLENGE_MODE_START", "CHALLENGE_MODE_END", "EMOTE", "WORLD_MARKER_PLACED",
           "WORLD_MARKER_REMOVED"}

F_PLAYER_TYPE, F_NPC_TYPE, F_HOSTILE, F_NEUTRAL = 0x400, 0x800, 0x40, 0x20

# Your values from the advanced block, as stored in `me_at_start` (pulls and boss encounters).
ME_KEYS = ("hp", "hp_max", "ap", "sp", "armor", "mana", "mana_max", "adv_level")


def read_constants(path=None):
    """config/constants.yaml (or the file at path) as read, without the consumable buffs that
    fpl_common.load_constants adds."""
    with open(path or os.path.join(REPO, "config", "constants.yaml"), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@functools.lru_cache(maxsize=8)
def log_date(text):
    """A date from the log's month/day/year text."""
    month, day, year = map(int, text.split("/"))
    return dt.date(year, month, day)


def parse_time(stamp):
    """'12/6/2026 20:24:02.626-5' -> naive local datetime (the -5 is the UTC offset; ignored)."""
    date_s, time_s = stamp.split(" ")
    # The log writes offsets such as -5 rather than ISO offsets such as -05:00.
    local_time = dt.time.fromisoformat(time_s.partition("-")[0].partition("+")[0])
    return dt.datetime.combine(log_date(date_s), local_time)


def log_num(x):
    """A combat log field as a number: int when it parses as one, else float; empty and nil are 0."""
    if x in (None, "", "nil"):
        return 0
    try:
        return int(x)
    except ValueError:
        return float(x)


def int_or_none(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def flag(x):
    """A hexadecimal unit flags field as an int; 0 when it doesn't parse."""
    try:
        return int(x, 16)
    except (TypeError, ValueError):
        return 0


def is_hostile_npc(guid, flags):
    """True for a Creature or Vehicle GUID whose unit flags have the hostile (0x40) or the neutral (0x20) reaction
    bit. A neutral creature keeps the neutral bit while it fights (Zul'Farrak's Scarabs, flags 0xa28; Kresh in
    Wailing Caverns, 0x10a28). Callers test units that exchange damage with you, so a neutral unit here is one in
    the fight. A critter you hit passes too."""
    return guid.startswith(("Creature-", "Vehicle-")) and bool(flag(flags) & (F_HOSTILE | F_NEUTRAL))


def npc_id(guid):
    """The NPC ID (sixth GUID field) of a Creature or Vehicle GUID, or None."""
    p = guid.split("-")
    return int(p[5]) if len(p) > 5 and p[0] in ("Creature", "Vehicle") and p[5].isdigit() else None


# ---------------------------------------------------------------------------
# Line parsing
# ---------------------------------------------------------------------------
class Ev:
    """One combat log line: seconds since the file's first line, event, base fields, spell prefix, advanced block
    and suffix fields."""
    __slots__ = ("t", "ts", "ev", "row", "raw", "src", "src_name", "src_flags", "dst", "dst_name", "dst_flags",
                 "spell_id", "spell_name", "school", "adv", "sfx")


@functools.lru_cache(maxsize=128)
def prefix_len(ev):
    """Number of spell prefix fields (ID, name, school): 3 for SPELL_, RANGE_, DAMAGE_SHIELD and DAMAGE_SPLIT
    events, 0 for swings, SPELL_ABSORBED, ENCHANT_* and the rest."""
    # SPELL_ABSORBED has a variable layout (an extra absorber block on melee hits) and
    # ENCHANT_* lines carry names, not IDs: neither is used for aggregation.
    if ev == "SPELL_ABSORBED" or ev.startswith("ENCHANT_"):
        return 0
    # Swings have no spell prefix. An environmental damage type follows the advanced block.
    if ev.startswith(("SPELL_", "RANGE_", "DAMAGE_SHIELD", "DAMAGE_SPLIT")):
        return 3
    return 0


def looks_like_guid(s):
    """True for the null GUID or a string with a known GUID type prefix."""
    return s == "0000000000000000" or s.startswith((
        "Player-", "Creature-", "Pet-", "Vehicle-", "GameObject-", "Item-", "Cast-", "Vignette-"))


def iter_events(path, stats):
    """Ev records for the lines of a combat log file. Counts events, bad lines and unexpected layouts in stats."""
    t0 = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.rstrip("\r\n")
            if not line:
                continue
            stamp, sep, rest = line.partition("  ")
            if not sep:
                stats["bad_lines"] += 1
                continue
            try:
                timestamp = parse_time(stamp)
                row = next(csv.reader([rest]))
            except (ValueError, csv.Error):
                stats["bad_lines"] += 1
                continue
            if not row:
                stats["bad_lines"] += 1
                continue
            e = Ev()
            e.ts = timestamp
            if t0 is None:
                t0 = e.ts
            e.t = (e.ts - t0).total_seconds()
            e.ev = row[0]
            e.row = row
            if e.ev == "COMBATANT_INFO":
                e.raw = rest
            e.adv = None
            e.sfx = []
            e.spell_id = e.spell_name = e.school = None
            stats["events"][e.ev] += 1
            if e.ev in NO_BASE or len(row) < 9:
                e.src = e.dst = ""
                e.src_name = e.dst_name = e.src_flags = e.dst_flags = ""
                yield e
                continue
            e.src, e.src_name, e.src_flags = row[1], row[2], row[3]
            e.dst, e.dst_name, e.dst_flags = row[5], row[6], row[7]
            i = 9
            pl = prefix_len(e.ev)
            if pl == 3 and len(row) >= 12:
                if not row[9].lstrip("-").isdigit():
                    stats["unexpected_layout"][e.ev + " (spell id)"] += 1
                    yield e
                    continue
                e.spell_id, e.spell_name, e.school = int(row[9]), row[10], flag(row[11])
            i += pl
            if e.ev in ADV_EVENTS:
                if len(row) >= i + ADV_N and looks_like_guid(row[i]):
                    e.adv = row[i:i + ADV_N]
                    i += ADV_N
                else:
                    stats["unexpected_layout"][e.ev] += 1
            if e.ev.startswith("ENVIRONMENTAL_") and len(row) > i:
                # ENVIRONMENTAL_DAMAGE: base, advanced block (the damaged unit), type (Falling, Fire, Drowning,
                # ...), then the damage suffix
                e.spell_name = row[i]
                i += 1
                if not e.spell_name.isalpha():
                    stats["unexpected_layout"][e.ev + " (type)"] += 1
            e.sfx = row[i:]
            yield e


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------
def new_outcomes():
    return collections.Counter()


STATES = ("none", "hs", "redoubt", "both")


class Acc:
    """Running n / sum / sum of squares."""

    @staticmethod
    def add(d, key, x):
        a = d.setdefault(key, [0, 0.0, 0.0])
        a[0] += 1
        a[1] += x
        a[2] += x * x


def damage_fields(sfx):
    """amount, base, overkill, school, resisted, blocked, absorbed, critical, glancing, crushing."""
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    return dict(amount=log_num(g(0)), base=log_num(g(1)), school=log_num(g(3)), resisted=log_num(g(4)), blocked=log_num(g(5)),
                absorbed=log_num(g(6)), crit=g(7) == "1", glancing=g(8) == "1", crushing=g(9) == "1")


def miss_fields(sfx):
    """Miss type, amount and base from a *_MISSED suffix. Amount and base are read for ABSORB, BLOCK and
    RESIST only and are 0 otherwise. Preserve an explicit critical flag on a full absorb."""
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    mt = g(0)
    out = dict(miss_type=mt, amount=0, base=0)
    isnum = lambda x: x.replace(".", "", 1).lstrip("-").isdigit()
    # SWING: missType, isOffHand[, amountMissed, baseAmount, critical]
    # SPELL: missType, isOffHand[, amountMissed, baseAmount, critical], ST|AOE  (base may be absent)
    if mt in ("ABSORB", "BLOCK", "RESIST"):
        if mt == "ABSORB" and len(sfx) > 4 and sfx[4] in ("1", "nil", "0"):
            out["crit"] = sfx[4] == "1"
        if isnum(g(2)):
            out["amount"] = log_num(g(2))
        if isnum(g(3)):
            out["base"] = log_num(g(3))
    return out


def buff_state(auras, names):
    """Which of Holy Shield and Redoubt are in auras: "both", "hs", "redoubt" or "none"."""
    hs = names["holy_shield_aura"] in auras
    rd = names["redoubt_aura"] in auras
    return "both" if hs and rd else "hs" if hs else "redoubt" if rd else "none"


# ---------------------------------------------------------------------------
# Pull builder
# ---------------------------------------------------------------------------
class Parser:
    """Splits one combat log into pull records and, with combatant=True, boss encounters with your COMBATANT_INFO.
    A pull opens on a hostile exchange involving you and closes after gap_s seconds without one."""
    def __init__(self, consts, gap_s=None, *, combatant=False):
        self.c = consts
        self.me = consts["character"]["guid"]
        self.names = consts["names"]
        self.gap = gap_s if gap_s is not None else consts["pulls"]["gap_s"]
        self.r5 = consts["pulls"]["five_second_rule_s"]
        self.low = consts["pulls"]["low_mana_frac"]
        self.stats = {"events": collections.Counter(), "unexpected_layout": collections.Counter(),
                      "bad_lines": 0, "header": None, "combatant_errors": []}
        self.pulls = []
        self.cur = None
        self.zone = None
        self.encounter = None
        self.collect_combatants = combatant
        self.encounters = []          # boss encounters, ENCOUNTER_START..END, with your COMBATANT_INFO
        self.open_enc = None
        self.me_state = None          # latest advanced block for me
        self.effects = PullEffects(self.me)
        self.my_auras = {}            # name -> spell id
        self.unit_info = {}           # guid -> {level, armor, name}
        self.crusader = set()         # dst guids with my Judgement of the Crusader
        self.spike = consts.get("shield_spike")
        # seconds a spike may follow the block it answers; None when no spike is named
        self.spike_s = consts["pulls"].get("spike_after_block_s") if self.spike else None
        self.spike_wait = {}          # attacker guid -> [(time, hidden)] blocks no spike has answered yet
        self.tracks = {}              # guid -> (times, [(x, y, facing)]) of its advanced blocks
        self.track_s = consts["pulls"].get("position_max_age_s")
        self.swings_in = []           # the open pull's swings at you: [time, attacker guid, buff state, outcome]
        self.last_spend_t = None
        self.spend_times = []
        self.drink_t = []             # (start, end) of drinking auras
        self.drink_open = {}
        self.regen_dirty = True
        self.fears = FearClock(consts)

    # ----- pulls -----
    def open_pull(self, e):
        """Start a pull at event e: a new pull record with the zone, encounter, your state and auras at the start and
        empty tallies."""
        st = self.me_state
        self.spike_wait = {}
        self.swings_in = []
        p = dict(
            schema_version=SCHEMA_VERSION, source="combatlog", index=len(self.pulls),
            start=e.ts.isoformat(timespec="milliseconds"), t_start=e.t, t_end=e.t, duration_s=0.0,
            zone=self.zone, encounter=self.encounter,
            mana=dict(max=None, start=None, start_age_s=None, first_cast=None, end=None, min=None,
                      below_low_s=0.0),
            health=dict(max=None, start=None, min=None, died=False),
            me_at_start=None,
            buffs_at_start=sorted(self.my_auras.keys()),
            attackers={},
            incoming_melee={k: new_outcomes() for k in STATES},
            incoming_arc=None,          # the same swings by where the attacker stood (place_swings)
            incoming_landed=[],         # [amount, base, blocked, crit, buff_state]
            incoming_swing_times=[],
            incoming_spells={},
            outgoing_white=dict(outcomes=new_outcomes(), dmg=0, hit_amounts=[], glance_amounts=[],
                                crit_amounts=[], bases=[]),
            abilities={},
            casts={},
            consecration_ticks={},      # rounded time -> targets hit
            extra_attacks=collections.Counter(),
            mana_gains={},
            regen=dict(in5_s=0.0, in5_gain=0, out5_s=0.0, out5_gain=0, n_in5=0, n_out5=0),
            out5_s=0.0,
            spends=[],
        )
        if st:
            p["mana"]["max"] = st["mana_max"]
            p["mana"]["start"] = st["mana"]
            p["mana"]["start_age_s"] = round(e.t - st["t"], 3)
            p["health"]["max"], p["health"]["start"] = st["hp_max"], st["hp"]
            p["me_at_start"] = {k: st[k] for k in ME_KEYS}
            p["mana"]["min"] = st["mana"]
            p["health"]["min"] = st["hp"]
            # The opening spell's player block is post-hit (4,101 of 4,154 adjacent samples,
            # docs/parser-validation.md). Replays apply this damage, so start before it.
            if (e.dst == self.me and e.adv and e.adv[A_GUID] == self.me
                    and e.ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD")):
                amount = damage_fields(e.sfx)["amount"]
                overkill = int_or_none(e.sfx[2]) if len(e.sfx) > 2 else None
                if overkill is not None and 0 <= st["hp"] <= st["hp_max"]:
                    before = st["hp"] + amount - max(0, overkill)
                    if st["hp"] < before <= st["hp_max"]:
                        p["health"]["start"] = before
        if self.pulls:
            prev = self.pulls[-1]
            gap_s = e.t - prev["t_end"]
            drink = sum(max(0.0, min(b, e.t) - max(a, prev["t_end"])) for a, b in self.drink_t)
            drink += sum(max(0.0, e.t - max(a, prev["t_end"])) for a in self.drink_open.values())
            p["before"] = dict(gap_s=round(gap_s, 3), drinking_s=round(drink, 3),
                               mana_prev_end=prev["mana"]["end"], mana_start=p["mana"]["start"])
        self.effects.begin(e.t)
        self.cur = p

    def close_pull(self):
        """Finish the current pull: its length, time outside the five-second rule, mana regen, tallies converted to
        plain dicts and item effects, then add it to the pulls."""
        p = self.cur
        if not p:
            return
        p["duration_s"] = round(p["t_end"] - p["t_start"], 3)
        self.fears.close(p)
        # five-second rule: time in the pull at least r5 s after the last mana spend
        spends = [t for t in self.spend_times if t <= p["t_end"]]
        before = [t for t in spends if t < p["t_start"]]
        inside = [t for t in spends if p["t_start"] <= t <= p["t_end"]]
        last = before[-1] if before else None
        out5, t = 0.0, p["t_start"]
        for i, s in enumerate(inside + [p["t_end"]]):
            lo = t if last is None else max(t, last + self.r5)   # first moment outside the rule
            if s > lo:
                out5 += s - lo
            t = s
            if i < len(inside):
                last = s
        p["out5_s"] = round(out5, 3)
        p["spends"] = [round(s - p["t_start"], 3) for s in inside]
        # Preserve attempt order so the simulator can use observed geometry without copying outcomes.
        p["_swing_sides"] = []
        p["incoming_arc"] = self.place_swings(p["_swing_sides"])
        # json-friendly
        p["incoming_melee"] = {k: dict(v) for k, v in p["incoming_melee"].items()}
        p["outgoing_white"]["outcomes"] = dict(p["outgoing_white"]["outcomes"])
        p["extra_attacks"] = dict(p["extra_attacks"])
        ticks = list(p["consecration_ticks"].values())
        p["consecration_ticks"] = dict(n_ticks=len(ticks), targets=ticks)
        p["effects"] = self.effects.finish(p["t_end"])
        p["n_attackers"] = len(p["attackers"])
        self.pulls.append(p)
        self.cur = None

    # ----- blocks hidden by a full absorb -----
    def await_spike(self, e, hidden=None):
        """Queue a block of e.src's attack for the shield spike that answers it. hidden is None for a block the
        log shows, and (outcome counts, landed row, swings_in entry) for a swing absorbed in full: the log gives
        that one no blocked amount, and the spike is what shows it was blocked."""
        if not self.spike_s:
            return
        q = [w for w in self.spike_wait.get(e.src, ()) if e.t - w[0] <= self.spike_s]
        q.append((e.t, hidden))
        self.spike_wait[e.src] = q

    def credit_spike(self, e):
        """One spike answers one block by its target within spike_after_block_s: the oldest block the log
        shows, else the oldest swing absorbed in full, which then counts as a block."""
        q = [w for w in self.spike_wait.get(e.dst, ()) if e.t - w[0] <= self.spike_s]
        pick = next((w for w in q if w[1] is None), q[0] if q else None)
        if pick:
            q.remove(pick)
            if pick[1]:
                outcomes, row, swing = pick[1]
                outcomes["absorb_full"] -= 1
                if not outcomes["absorb_full"]:
                    del outcomes["absorb_full"]
                outcomes["block_absorbed"] += 1
                row[5] = swing[3] = "block_absorbed"
        self.spike_wait[e.dst] = q

    # ----- state -----
    def update_me(self, e):
        """Record your state from e's advanced log fields (health, mana, attack power, armor, level) and, when nothing
        but regen could have changed the mana since the previous reading, credit the interval to regen inside or
        outside the five-second rule."""
        a = e.adv
        st = dict(t=e.t, hp=log_num(a[A_HP]), hp_max=log_num(a[A_HPMAX]), ap=log_num(a[A_AP]), sp=log_num(a[A_SP]),
                  armor=log_num(a[A_ARMOR]), mana=log_num(a[A_POW]), mana_max=log_num(a[A_POWMAX]),
                  adv_level=log_num(a[A_LEVEL]), ptype=log_num(a[A_PTYPE]))
        prev = self.me_state
        p = self.cur
        # regen interval prev -> st, only when nothing but regen could have changed mana
        if prev and not self.regen_dirty and st["ptype"] == 0 and prev["mana"] < prev["mana_max"] \
                and st["mana"] < st["mana_max"]:
            dt_s = st["t"] - prev["t"]
            gain = st["mana"] - prev["mana"]
            if 0 < dt_s < 30 and gain >= 0:
                ls = self.last_spend_t
                kind = None
                if ls is not None and st["t"] < ls + self.r5:
                    kind = "in5"
                elif ls is None or prev["t"] >= ls + self.r5:
                    kind = "out5"
                if kind:
                    tgt = p["regen"] if p else self.between_regen
                    tgt[kind + "_s"] += dt_s
                    tgt[kind + "_gain"] += gain
                    tgt["n_" + kind] += 1
        self.regen_dirty = False
        self.me_state = st
        if p:
            if p["mana"]["max"] is None:
                p["mana"]["max"], p["health"]["max"] = st["mana_max"], st["hp_max"]
            if p["mana"]["min"] is None or st["mana"] < p["mana"]["min"]:
                p["mana"]["min"] = st["mana"]
            if p["health"]["min"] is None or st["hp"] < p["health"]["min"]:
                p["health"]["min"] = st["hp"]
            p["mana"]["end"] = st["mana"]
            if prev and prev["mana_max"] and prev["mana"] < self.low * prev["mana_max"]:
                p["mana"]["below_low_s"] += max(0.0, st["t"] - max(prev["t"], p["t_start"]))

    def note_position(self, e):
        a = e.adv
        try:
            spot = (float(a[A_X]), float(a[A_Y]), float(a[A_FACING]))
        except (ValueError, IndexError):
            return
        times, spots = self.tracks.setdefault(a[A_GUID], ([], []))
        if not self.cur:                  # between pulls only a unit's latest position can place a swing
            del times[:], spots[:]
        times.append(e.t)
        spots.append(spot)

    def position(self, guid, t):
        """(x, y, facing) from guid's advanced block nearest in time to t, before or after it. None when that
        block is more than position_max_age_s away."""
        times, spots = self.tracks.get(guid, ((), ()))
        i = bisect.bisect_left(times, t)
        near = min((j for j in (i - 1, i) if 0 <= j < len(times)), key=lambda j: abs(times[j] - t), default=None)
        return spots[near] if near is not None and abs(times[near] - t) <= self.track_s else None

    def place_swings(self, sides=None):
        """{arc: {buff state: outcome counts}} of the open pull's swings at you, by whether the attacker stood
        within 90 degrees of your facing. A swing with no position for you or the attacker, or with both on the
        same point, is in neither arc."""
        arcs = {side: {k: new_outcomes() for k in STATES} for side in ARCS}
        for t, attacker, state, key in self.swings_in if self.track_s else ():
            if sides is not None:
                sides.append((attacker, None))
            mine, theirs = self.position(self.me, t), self.position(attacker, t)
            if not mine or not theirs:
                continue
            dx, dy = theirs[0] - mine[0], theirs[1] - mine[1]
            if dx or dy:
                side = "front" if math.cos(math.atan2(dy, dx) - mine[2]) > 0 else "behind"
                arcs[side][state][key] += 1
                if sides is not None:
                    sides[-1] = (attacker, side == "behind")
        self.swings_in = []
        self.tracks = {g: (times[-1:], spots[-1:]) for g, (times, spots) in self.tracks.items()}
        return {side: {k: dict(v) for k, v in by.items()} for side, by in arcs.items()}

    def note_unit(self, e):
        a = e.adv
        g = a[A_GUID]
        if g.startswith(("Creature-", "Vehicle-")):
            self.unit_info[g] = dict(level=log_num(a[A_LEVEL]), armor=log_num(a[A_ARMOR]))

    # ----- boss encounters -----
    def start_encounter(self, e):
        r, st = e.row, self.me_state
        f = lambda i: r[i] if len(r) > i else None
        self.open_enc = dict(
            index=len(self.encounters), encounter_id=int_or_none(f(1)), name=f(2),
            difficulty_id=int_or_none(f(3)), group_size=int_or_none(f(4)), instance_id=int_or_none(f(5)),
            zone=self.zone, start=e.ts.isoformat(timespec="milliseconds"), t_start=e.t, end=None, t_end=None,
            kill=None, fight_time_ms=None, pulls=[],
            me_at_start={k: st[k] for k in ME_KEYS} if st else None,
            me_at_start_age_s=round(e.t - st["t"], 3) if st else None,
            combatant=None)
        self.encounters.append(self.open_enc)

    def end_encounter(self, e):
        enc, r = self.open_enc, e.row
        if enc is None:               # the log started during the fight
            return
        end_id = int_or_none(r[1]) if len(r) > 1 else None
        if end_id is None or end_id != enc["encounter_id"] or e.t < enc["t_start"]:
            when = e.ts.isoformat(timespec="seconds")
            self.stats["combatant_errors"].append(
                f"{when}: encounter end for {end_id} does not match open encounter {enc['encounter_id']} (ignored)")
            return
        enc["end"], enc["t_end"] = e.ts.isoformat(timespec="milliseconds"), e.t
        enc["kill"] = {"1": True, "0": False}.get(r[5]) if len(r) > 5 else None
        enc["fight_time_ms"] = int_or_none(r[6]) if len(r) > 6 else None
        self.open_enc = None

    def note_combatant(self, e):
        """Your COMBATANT_INFO line, parsed into the open encounter."""
        enc, when = self.open_enc, e.ts.isoformat(timespec="seconds")
        if enc is None or enc["combatant"] is not None:
            self.stats["combatant_errors"].append(
                f"{when}: {'a second line for you in one encounter' if enc else 'a line outside an encounter'}"
                f" (ignored)")
            return
        try:
            rec = parse_combatant_info(e.raw)
        except ValueError as exc:
            self.stats["combatant_errors"].append(f"{when}: {exc} (ignored)")
            return
        enc["combatant"] = dict(time=e.ts.isoformat(timespec="milliseconds"), encounter_id=enc["encounter_id"],
                                encounter=enc["name"], **rec)

    def link_encounters(self):
        """Each encounter's `pulls`: the pulls overlapping it in time. (A boss pull often opens a moment
        before ENCOUNTER_START, so the pull's own `encounter` field can miss it.)"""
        for index, enc in enumerate(self.encounters):
            a, b = enc["t_start"], enc["t_end"]
            next_start = self.encounters[index + 1]["t_start"] if index + 1 < len(self.encounters) else math.inf
            for p in self.pulls:
                if p["zone"] != enc["zone"] or p["t_end"] < a:
                    continue
                if b is not None and p["t_start"] <= b:
                    enc["pulls"].append(p["index"])
                elif b is None and p["t_start"] < next_start and (
                        p["t_start"] <= a or p["encounter"] == enc["name"]):
                    # The recorded encounter start still identifies this pull even if the end is missing.
                    enc["pulls"].append(p["index"])
                    break

    # ----- main loop -----
    def run(self, path):
        """Parse the combat log at path and return its pulls. Exits when the log header is not the supported version
        with advanced logging on."""
        self.between_regen = dict(in5_s=0.0, in5_gain=0, out5_s=0.0, out5_gain=0, n_in5=0, n_out5=0)
        me = self.me
        for e in iter_events(path, self.stats):
            ev = e.ev
            if self._marker(e) or ev in NO_BASE:
                continue
            # close the pull once the gap has passed
            if self.cur and e.t - self.cur["t_end"] > self.gap:
                self.close_pull()
            # Environmental damage is left out: its block doesn't update your state or a unit's, and the event
            # neither opens nor extends a pull nor counts as incoming damage (README).
            if ev == "ENVIRONMENTAL_DAMAGE":
                continue
            if e.adv:
                self._advanced_state(e)
            src_me, dst_me = e.src == me, e.dst == me
            hostile_src = dst_me and is_hostile_npc(e.src, e.src_flags)
            hostile_dst = src_me and is_hostile_npc(e.dst, e.dst_flags)
            self._activity(e, src_me, dst_me, hostile_src, hostile_dst)
            if dst_me:
                self.my_aura(e, ev, hostile_src)
            if src_me:
                self._my_cast(e)
            p = self.cur
            if not p or not (src_me or dst_me):
                continue
            self.collect(e, p, src_me, dst_me, hostile_src, hostile_dst)
        self.close_pull()
        if self.collect_combatants:
            self.link_encounters()
        return self.pulls

    def _marker(self, e):
        """Handle a header, zone or encounter marker line; True when the line was one."""
        ev = e.ev
        if ev == "COMBAT_LOG_VERSION":
            self.effects.update(e)
            r = e.row
            hdr = dict(zip(r[2::2], r[3::2]))
            hdr["COMBAT_LOG_VERSION"] = r[1] if len(r) > 1 else None
            self.stats["header"] = hdr
            if str(hdr.get("COMBAT_LOG_VERSION")) != str(self.c["combat_log"]["version"]) \
                    or hdr.get("ADVANCED_LOG_ENABLED") != "1":
                sys.exit(f"Unsupported log header {hdr}: need version "
                         f"{self.c['combat_log']['version']} with advanced logging on.")
        elif ev == "ZONE_CHANGE":
            zone = e.row[2] if len(e.row) > 2 else None
            if zone != self.zone:
                self.effects.update(e)
                self.open_enc = None
            self.zone = zone
        elif ev == "ENCOUNTER_START":
            self.encounter = e.row[2] if len(e.row) > 2 else None
            if self.collect_combatants:
                self.start_encounter(e)
        elif ev == "ENCOUNTER_END":
            self.encounter = None
            if self.collect_combatants:
                self.end_encounter(e)
        elif ev == "COMBATANT_INFO":
            if self.collect_combatants and len(e.row) > 1 and e.row[1] == self.me:
                self.note_combatant(e)
        else:
            return False
        return True

    def _advanced_state(self, e):
        """Record the advanced-logging block: positions, your state, or the unit's."""
        self.note_position(e)
        if e.adv[A_GUID] == self.me:
            if e.ev == "SPELL_ENERGIZE" or e.ev == "SPELL_PERIODIC_ENERGIZE":
                self.regen_dirty = True   # this line's mana already includes the gain
            self.update_me(e)
        else:
            self.note_unit(e)

    def _activity(self, e, src_me, dst_me, hostile_src, hostile_dst):
        """Open or extend the pull on a hostile exchange involving you, and pass the line to the effect tracker."""
        ev = e.ev
        active = False
        if ev in DAMAGE_EVENTS or ev in MISS_EVENTS:
            active = (dst_me and hostile_src) or (src_me and hostile_dst)
        elif ev == "SPELL_CAST_SUCCESS" and src_me and hostile_dst:
            active = True
        if active:
            if not self.cur:
                self.open_pull(e)
            self.cur["t_end"] = e.t
            self.effects.exchange(e, e.dst if src_me else e.src, ev in DAMAGE_EVENTS)
        elif ev.startswith("SPELL_AURA_") or ev in ("UNIT_DIED", "PARTY_KILL"):
            self.effects.update(e)

    def _my_cast(self, e):
        """A line from you: Judgement of the Crusader on targets, and mana spends for the five-second rule."""
        ev = e.ev
        if e.spell_name == self.names["crusader_debuff"]:
            if ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                self.crusader.add(e.dst)
            elif ev == "SPELL_AURA_REMOVED":
                self.crusader.discard(e.dst)
        if ev == "SPELL_CAST_SUCCESS" and e.adv and e.adv[A_GUID] == self.me:
            cost = log_num(e.adv[A_COST])
            if cost > 0 and log_num(e.adv[A_PTYPE]) == 0:
                self.last_spend_t = e.t
                self.spend_times.append(e.t)
                self.regen_dirty = True

    def my_aura(self, e, ev, hostile):
        """An event on you (auras tracked always): your auras by name, drinking times and the fears on you."""
        if ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
            self.my_auras[e.spell_name] = e.spell_id
            if e.spell_name in self.names["drinking_auras"] and e.spell_name not in self.drink_open:
                self.drink_open[e.spell_name] = e.t
        elif ev == "SPELL_AURA_REMOVED":
            self.my_auras.pop(e.spell_name, None)
            if e.spell_name in self.drink_open:
                self.drink_t.append((self.drink_open.pop(e.spell_name), e.t))
        self.fears.aura(e, ev, self.cur, hostile)

    def _incoming_swing(self, e, p):
        """collect for an enemy swing at you: its outcome under your Holy Shield and Redoubt state, its sizes, and a wait for the shield spike it may bring."""
        ev, names = e.ev, self.names
        state = buff_state(self.my_auras, names)
        oc = p["incoming_melee"][state]
        swing = [e.t, e.src, state, None]
        self.swings_in.append(swing)
        p["incoming_swing_times"].append(round(e.t - p["t_start"], 3))
        if ev == "SWING_MISSED":
            m = miss_fields(e.sfx)
            key = {"MISS": "miss", "DODGE": "dodge", "PARRY": "parry", "BLOCK": "block_full",
                   "ABSORB": "absorb_full", "IMMUNE": "immune", "EVADE": "evade",
                   "DEFLECT": "deflect", "RESIST": "resist"}.get(m["miss_type"], "other")
            if m.get("crit"):
                key = "crit_absorbed"
            oc[key] += 1
            if key == "crit_absorbed":
                p["incoming_landed"].append([0, m["base"], 0, m["amount"], state, key])
            elif key in ("block_full", "absorb_full"):
                p["incoming_landed"].append([0, m["base"], m["amount"] if key == "block_full" else 0,
                                             0, state, key])
                self.await_spike(e, (oc, p["incoming_landed"][-1], swing) if key == "absorb_full" else None)
        else:
            d = damage_fields(e.sfx)
            if d["crushing"]:
                key = "crush"
            elif d["crit"]:
                key = "crit_blocked" if d["blocked"] else "crit"
            elif d["blocked"]:
                key = "block_partial"
            else:
                key = "hit"
            oc[key] += 1
            p["incoming_landed"].append([d["amount"], d["base"], d["blocked"], d["absorbed"], state, key])
            if d["blocked"]:
                self.await_spike(e)
        swing[3] = key

    def _incoming_spell(self, e, p):
        """collect for an enemy special or spell at you: hits, crits, sizes and misses by spell."""
        ev = e.ev
        key = str(e.spell_id) if e.spell_id is not None else ev
        s = p["incoming_spells"].setdefault(key, dict(name=e.spell_name or "Auto Shot", school=e.school,
                                                      hits=0, crits=0, dmg=0, base=0, blocked=0,
                                                      absorbed=0, resisted=0, partial_blocks=0,
                                                      periodic=0, misses={}))
        if ev.endswith("_MISSED"):
            m = miss_fields(e.sfx)
            s["misses"][m["miss_type"]] = s["misses"].get(m["miss_type"], 0) + 1
            if m["miss_type"] == "BLOCK":
                self.await_spike(e)
        else:
            d = damage_fields(e.sfx)
            if d["blocked"]:
                self.await_spike(e)
            s["hits"] += 1
            s["crits"] += int(d["crit"])
            s["dmg"] += d["amount"]
            s["base"] += d["base"]
            s["blocked"] += d["blocked"]
            s["absorbed"] += d["absorbed"]
            s["resisted"] += d["resisted"]
            s["partial_blocks"] += int(d["blocked"] > 0)
            s["periodic"] += int(ev == "SPELL_PERIODIC_DAMAGE")

    def _white_swing(self, e, p):
        """collect for your white swing: its outcome and size, or a disarmed swing."""
        ev, names = e.ev, self.names
        w = p["outgoing_white"]
        if any(n in self.my_auras for n in names["disarm_auras"]):
            # unarmed swings while disarmed: fixed tiny base, not weapon swings
            w["disarmed"] = w.get("disarmed", 0) + 1
        elif ev == "SWING_MISSED":
            w["outcomes"][miss_fields(e.sfx)["miss_type"].lower()] += 1
        else:
            d = damage_fields(e.sfx)
            w["dmg"] += d["amount"]
            w["bases"].append(d["base"])
            if d["glancing"]:
                w["outcomes"]["glancing"] += 1
                w["glance_amounts"].append(d["amount"])
            elif d["crit"]:
                w["outcomes"]["crit"] += 1
                w["crit_amounts"].append(d["amount"])
            else:
                w["outcomes"]["hit"] += 1
                w["hit_amounts"].append(d["amount"])

    def _ability(self, e, p):
        """collect for your ability on an enemy: hits and crits by spell power and Judgement of the Crusader, misses, the shield spike credit and Consecration ticks."""
        ev, names = e.ev, self.names
        a = p["abilities"].setdefault(e.spell_name, dict(ids=[], hits=0, crits=0, dmg=0, crit_dmg=0,
                                                          misses={}, by_sp={}, crit_by_sp={}))
        if e.spell_id not in a["ids"]:
            a["ids"].append(e.spell_id)
        if self.spike_s and e.spell_name == self.spike:
            self.credit_spike(e)
        if ev.endswith("_MISSED"):
            mt = miss_fields(e.sfx)["miss_type"]
            a["misses"][mt] = a["misses"].get(mt, 0) + 1
        else:
            d = damage_fields(e.sfx)
            sp = self.me_state["sp"] if self.me_state else None
            jc = e.dst in self.crusader
            key = f"{sp}|{'jc' if jc else '-'}"
            if d["crit"]:
                a["crits"] += 1
                a["crit_dmg"] += d["amount"]
                Acc.add(a["crit_by_sp"], key, d["amount"])
            else:
                a["hits"] += 1
                a["dmg"] += d["amount"]
                # unmitigated (base) value: resist/absorb/block-free size of the hit
                Acc.add(a["by_sp"], key, d["base"] or d["amount"])
            if e.spell_name == names["consecration"] and ev == "SPELL_PERIODIC_DAMAGE":
                k = f"{round(e.t, 1):.1f}"
                p["consecration_ticks"][k] = p["consecration_ticks"].get(k, 0) + 1

    def collect(self, e, p, src_me, dst_me, hostile_src, hostile_dst):
        """Add event e to pull p: the attackers and their swings, incoming melee and spells, your white swings, your
        abilities with their unmitigated sizes, casts with their mana costs and mana gains."""
        ev, names = e.ev, self.names
        # attackers
        if dst_me and hostile_src and (ev in DAMAGE_EVENTS or ev in MISS_EVENTS):
            a = p["attackers"].setdefault(e.src, dict(name=e.src_name, npc_id=npc_id(e.src), level=None,
                                                      armor=None, swings=0, specials=0))
            info = self.unit_info.get(e.src)
            if info:
                a["level"], a["armor"] = info["level"], info["armor"]
            if ev.startswith("SWING_"):
                a["swings"] += 1
            else:
                a["specials"] += 1

        # incoming melee
        if dst_me and hostile_src and ev in ("SWING_DAMAGE", "SWING_MISSED"):
            self._incoming_swing(e, p)

        # incoming specials and spells
        if dst_me and hostile_src and ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE",
                                             "SPELL_MISSED", "SPELL_PERIODIC_MISSED", "RANGE_MISSED"):
            self._incoming_spell(e, p)

        # Count landed hits by target for creature-specific item damage. Exclude
        # secondary damage from seals, retaliation, and the item itself.
        if src_me and hostile_dst and (ev == "SWING_DAMAGE" or (
                ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE") and
                e.spell_name in ("Holy Strike", names["judgement_damage"], names["consecration"]))):
            counts = p.setdefault("eye_hits", {"total": 0, "murloc": 0})
            counts["total"] += 1
            # Blindlight Murloc, Muckdweller, Oracle and Gelihast.
            if npc_id(e.dst) in (4818, 4819, 4820, 6243) or "murloc" in (e.dst_name or "").lower():
                counts["murloc"] += 1

        # my white swings
        if src_me and hostile_dst and ev in ("SWING_DAMAGE", "SWING_MISSED"):
            self._white_swing(e, p)

        # my abilities
        if src_me and hostile_dst and ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD",
                                             "RANGE_DAMAGE", "SPELL_MISSED", "SPELL_PERIODIC_MISSED",
                                             "DAMAGE_SHIELD_MISSED"):
            self._ability(e, p)

        # casts and mana costs
        if src_me and ev == "SPELL_CAST_SUCCESS":
            c = p["casts"].setdefault(e.spell_name, dict(ids=[], n=0, cost=0, times=[]))
            if e.spell_id not in c["ids"]:
                c["ids"].append(e.spell_id)
            c["n"] += 1
            c["times"].append(round(e.t - p["t_start"], 3))
            if e.adv and e.adv[A_GUID] == self.me:
                c["cost"] += log_num(e.adv[A_COST])
                if p["mana"]["first_cast"] is None and log_num(e.adv[A_PTYPE]) == 0:
                    p["mana"]["first_cast"] = log_num(e.adv[A_POW])

        if src_me and ev == "SPELL_EXTRA_ATTACKS":
            p["extra_attacks"][e.spell_name] += log_num(e.sfx[0]) if e.sfx else 1

        # mana gains
        if dst_me and ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE") and len(e.sfx) >= 3 \
                and log_num(e.sfx[2]) == 0:
            g = p["mana_gains"].setdefault(e.spell_name, dict(n=0, amount=0.0, over=0.0, src=e.src_name))
            g["n"] += 1
            g["amount"] += float(e.sfx[0])
            g["over"] += float(e.sfx[1])

        if ev == "UNIT_DIED" and dst_me:
            p["health"]["died"] = True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def in_window(start, zone, args):
    """True when a start time and zone pass --since, --until and --zone."""
    st = dt.datetime.fromisoformat(start)
    if args.since and st < args.since:
        return False
    if args.until and st > args.until:
        return False
    if args.zone and (zone or "").lower() != args.zone.lower():
        return False
    return True


def select_pulls(pulls, args):
    """Pulls that pass --since, --until, --zone and --min-mobs."""
    return [p for p in pulls if in_window(p["start"], p["zone"], args)
            and not (args.min_mobs and p["n_attackers"] < args.min_mobs)]


def select_encounters(encounters, args):
    """--since, --until and --zone apply to an encounter's start; --min-mobs doesn't apply."""
    return [enc for enc in encounters if in_window(enc["start"], enc["zone"], args)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", nargs="+", help="WoWCombatLog-*.txt file(s)")
    ap.add_argument("--since", type=dt.datetime.fromisoformat, help="e.g. 2026-12-06T23:15")
    ap.add_argument("--until", type=dt.datetime.fromisoformat)
    ap.add_argument("--zone", help="zone name as in ZONE_CHANGE, e.g. Uldaman")
    ap.add_argument("--min-mobs", type=int, default=0)
    ap.add_argument("--gap", type=float, help="override pulls.gap_s")
    ap.add_argument("--summary", action="store_true", help="print the LOG inputs over the selected pulls")
    ap.add_argument("--gap-sensitivity", action="store_true", help="pull counts and lengths for several gaps")
    ap.add_argument("--zones", action="store_true", help="list zones and pull counts")
    ap.add_argument("--combatant", action="store_true",
                    help="print your COMBATANT_INFO (stats, ratings, armor, talents, gear) at each boss encounter, "
                         "and add it to the written records (`encounters`, and `combatant` on boss pulls)")
    ap.add_argument("--out", help="write pull records to this JSON file (default inputs/pulls_<log>.json)")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args(argv)
    consts = read_constants()

    all_pulls, meta, all_encs = [], [], []
    for path in args.log:
        pr = Parser(consts, args.gap, combatant=args.combatant)
        pulls = pr.run(path)
        for p in pulls:
            p["log"] = os.path.basename(path)
        all_pulls += pulls
        st = pr.stats
        meta.append(dict(log=os.path.basename(path), header=st["header"], pulls=len(pulls),
                         unexpected_layout=dict(st["unexpected_layout"]), bad_lines=st["bad_lines"]))
        print(f"{os.path.basename(path)}: {len(pulls)} pulls; header {st['header']}", file=sys.stderr)
        if st["unexpected_layout"] or st["bad_lines"]:
            print(f"  WARNING unexpected layouts {dict(st['unexpected_layout'])}, bad lines {st['bad_lines']}",
                  file=sys.stderr)
        if args.combatant:
            for enc in pr.encounters:
                enc["log"] = os.path.basename(path)
            attach_combatants(pulls, pr.encounters)
            all_encs += pr.encounters
            for msg in st["combatant_errors"]:
                print(f"  WARNING COMBATANT_INFO {msg}", file=sys.stderr)

    sel = select_pulls(all_pulls, args)
    sel_encs = select_encounters(all_encs, args)

    if args.zones:
        z = collections.Counter((p["zone"], p["log"]) for p in all_pulls)
        for (zone, log), n in sorted(z.items(), key=lambda kv: kv[0][1]):
            print(f"{log}  {zone}: {n} pulls")

    if args.gap_sensitivity:
        print("gap_s  pulls  median_s  mean_s  (selection filters applied)")
        for gap in consts["pulls"]["gap_sensitivity"]:
            ps = []
            for path in args.log:
                ps += Parser(consts, gap).run(path)
            ps = select_pulls(ps, args)
            d = [p["duration_s"] for p in ps]
            print(f"{gap:5}  {len(ps):5}  {statistics.median(d) if d else 0:8.1f}  {statistics.mean(d) if d else 0:6.1f}")

    if args.combatant:
        print("\n".join(format_encounters(sel_encs, consts["character"]["guid"])))

    if args.summary:
        print(json.dumps(summarize(sel, consts), indent=1, default=str))

    if not args.no_write:
        out = args.out or os.path.join(REPO, consts["paths"]["inputs_dir"],
                                       "pulls_" + os.path.splitext(os.path.basename(args.log[0]))[0] + ".json")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        doc = dict(schema_version=SCHEMA_VERSION, generated=dt.datetime.now().isoformat(timespec="seconds"),
                   source="combatlog", gap_s=args.gap if args.gap is not None else consts["pulls"]["gap_s"], logs=meta,
                   filters=dict(since=str(args.since), until=str(args.until), zone=args.zone,
                                min_mobs=args.min_mobs),
                   pulls=sel)
        if args.combatant:
            doc["encounters"] = sel_encs
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, default=str)
        print(f"wrote {len(sel)} pulls{f' and {len(sel_encs)} boss encounters' if args.combatant else ''} to {out}",
              file=sys.stderr)


if __name__ == "__main__":
    main()
