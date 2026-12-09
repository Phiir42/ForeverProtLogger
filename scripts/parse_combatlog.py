#!/usr/bin/env python3
"""parse_combatlog.py: per-pull aggregates from WoW: Forever's advanced combat log.

Reads WoWCombatLog-*.txt (COMBAT_LOG_VERSION 22, advanced logging on), splits it into
pulls, and writes one record per pull in the Phase 2 shape (see README, "Pull records").
`--summary` prints the model's LOG inputs aggregated over the selected pulls.

    .venv\\Scripts\\python scripts\\parse_combatlog.py <log> [--from ...] [--to ...] [--zone ...]
        [--summary] [--gap-sensitivity] [--out inputs\\pulls_<log>.json]

Thresholds and names live in scripts/constants.yaml.
"""
import argparse
import collections
import csv
import datetime as dt
import json
import math
import os
import statistics
import sys

import yaml

SCHEMA_VERSION = 1
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# Advanced block field indices (19 fields; see constants.yaml).
A_GUID, A_OWNER, A_HP, A_HPMAX, A_AP, A_SP, A_ARMOR, A_ABSORB = range(8)
A_PTYPE, A_POW, A_POWMAX, A_COST, A_LEVEL = 10, 11, 12, 13, 18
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

F_PLAYER_TYPE, F_NPC_TYPE, F_HOSTILE = 0x400, 0x800, 0x40
PHYSICAL = 1


def load_constants():
    with open(os.path.join(HERE, "constants.yaml"), encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def parse_time(stamp):
    """'12/6/2026 20:24:02.626-5' -> naive local datetime (the -5 is the UTC offset; ignored)."""
    date_s, time_s = stamp.split(" ")
    if "-" in time_s[1:] or "+" in time_s[1:]:
        for i in range(len(time_s) - 1, 0, -1):
            if time_s[i] in "+-":
                time_s = time_s[:i]
                break
    m, d, y = (int(x) for x in date_s.split("/"))
    hh, mm, ss = time_s.split(":")
    sec = float(ss)
    return dt.datetime(y, m, d, int(hh), int(mm), int(sec), int(round((sec - int(sec)) * 1e6)) % 1000000)


def num(x):
    if x in (None, "", "nil"):
        return 0
    try:
        return int(x)
    except ValueError:
        return float(x)


def flag(x):
    try:
        return int(x, 16)
    except (TypeError, ValueError):
        return 0


def is_hostile_npc(guid, flags):
    return guid.startswith(("Creature-", "Vehicle-")) and bool(flag(flags) & F_HOSTILE)


def npc_id(guid):
    p = guid.split("-")
    return int(p[5]) if len(p) > 5 and p[0] in ("Creature", "Vehicle") and p[5].isdigit() else None


# ---------------------------------------------------------------------------
# Line parsing
# ---------------------------------------------------------------------------
class Ev:
    __slots__ = ("t", "ts", "ev", "row", "src", "src_name", "src_flags", "dst", "dst_name", "dst_flags",
                 "spell_id", "spell_name", "school", "adv", "sfx")


def prefix_len(ev):
    # SPELL_ABSORBED has a variable layout (an extra absorber block on melee hits) and
    # ENCHANT_* lines carry names, not IDs: neither is used for aggregation.
    if ev == "SPELL_ABSORBED" or ev.startswith("ENCHANT_"):
        return 0
    if ev.startswith("SWING_"):
        return 0
    if ev.startswith("ENVIRONMENTAL_"):
        return 1
    if ev.startswith(("SPELL_", "RANGE_", "DAMAGE_SHIELD", "DAMAGE_SPLIT")):
        return 3
    return 0


def looks_like_guid(s):
    return s == "0000000000000000" or s.split("-")[0] in ("Player", "Creature", "Pet", "Vehicle", "GameObject",
                                                          "Item", "Cast", "Vignette")


def iter_events(path, stats):
    t0 = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.rstrip("\r\n")
            if not line:
                continue
            stamp, sep, rest = line.partition("  ")
            if not sep:
                stats["bad_lines"] += 1
                continue
            row = next(csv.reader([rest]))
            e = Ev()
            e.ts = parse_time(stamp)
            if t0 is None:
                t0 = e.ts
            e.t = (e.ts - t0).total_seconds()
            e.ev = row[0]
            e.row = row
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
            elif pl == 1 and len(row) >= 10:
                e.spell_name = row[9]
            i += pl
            if e.ev in ADV_EVENTS:
                if len(row) >= i + ADV_N and looks_like_guid(row[i]):
                    e.adv = row[i:i + ADV_N]
                    i += ADV_N
                else:
                    stats["unexpected_layout"][e.ev] += 1
            e.sfx = row[i:]
            yield e


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------
def new_outcomes():
    return collections.Counter()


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
    return dict(amount=num(g(0)), base=num(g(1)), school=num(g(3)), resisted=num(g(4)), blocked=num(g(5)),
                absorbed=num(g(6)), crit=g(7) == "1", glancing=g(8) == "1", crushing=g(9) == "1")


def miss_fields(sfx):
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    mt = g(0)
    out = dict(miss_type=mt, amount=0, base=0)
    isnum = lambda x: x.replace(".", "", 1).lstrip("-").isdigit()
    # SWING: missType, isOffHand[, amountMissed, baseAmount, critical]
    # SPELL: missType, isOffHand[, amountMissed, baseAmount, critical], ST|AOE  (base may be absent)
    if mt in ("ABSORB", "BLOCK", "RESIST"):
        if isnum(g(2)):
            out["amount"] = num(g(2))
        if isnum(g(3)):
            out["base"] = num(g(3))
    return out


def buff_state(auras, names):
    hs = names["holy_shield_aura"] in auras
    rd = names["redoubt_aura"] in auras
    return "both" if hs and rd else "hs" if hs else "redoubt" if rd else "none"


# ---------------------------------------------------------------------------
# Pull builder
# ---------------------------------------------------------------------------
class Parser:
    def __init__(self, consts, gap_s=None):
        self.c = consts
        self.me = consts["character"]["guid"]
        self.names = consts["names"]
        self.gap = gap_s if gap_s is not None else consts["pulls"]["gap_s"]
        self.r5 = consts["pulls"]["five_second_rule_s"]
        self.low = consts["pulls"]["low_mana_frac"]
        self.stats = {"events": collections.Counter(), "unexpected_layout": collections.Counter(),
                      "bad_lines": 0, "header": None}
        self.pulls = []
        self.cur = None
        self.zone = None
        self.encounter = None
        self.me_state = None          # latest advanced block for me
        self.my_auras = {}            # name -> spell id
        self.unit_info = {}           # guid -> {level, armor, name}
        self.crusader = set()         # dst guids with my Judgement of the Crusader
        self.last_spend_t = None
        self.spend_times = []
        self.drink_t = []             # (start, end) of drinking auras
        self.drink_open = {}
        self.regen_dirty = True
        self.base_dt = None

    # ----- pulls -----
    def open_pull(self, e):
        st = self.me_state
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
            incoming_melee={k: new_outcomes() for k in ("none", "hs", "redoubt", "both")},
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
            p["me_at_start"] = {k: st[k] for k in ("hp", "hp_max", "ap", "sp", "armor", "mana", "mana_max",
                                                    "adv_level")}
            p["mana"]["min"] = st["mana"]
            p["health"]["min"] = st["hp"]
        if self.pulls:
            prev = self.pulls[-1]
            gap_s = e.t - prev["t_end"]
            drink = sum(max(0.0, min(b, e.t) - max(a, prev["t_end"])) for a, b in self.drink_t)
            drink += sum(max(0.0, e.t - max(a, prev["t_end"])) for a in self.drink_open.values())
            p["before"] = dict(gap_s=round(gap_s, 3), drinking_s=round(drink, 3),
                               mana_prev_end=prev["mana"]["end"], mana_start=p["mana"]["start"])
        self.cur = p
        self._last_low_t = e.t

    def close_pull(self):
        p = self.cur
        if not p:
            return
        p["duration_s"] = round(p["t_end"] - p["t_start"], 3)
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
        # json-friendly
        p["incoming_melee"] = {k: dict(v) for k, v in p["incoming_melee"].items()}
        p["outgoing_white"]["outcomes"] = dict(p["outgoing_white"]["outcomes"])
        p["extra_attacks"] = dict(p["extra_attacks"])
        ticks = list(p["consecration_ticks"].values())
        p["consecration_ticks"] = dict(n_ticks=len(ticks), targets=ticks)
        p["n_attackers"] = len(p["attackers"])
        self.pulls.append(p)
        self.cur = None

    # ----- state -----
    def update_me(self, e):
        a = e.adv
        st = dict(t=e.t, hp=num(a[A_HP]), hp_max=num(a[A_HPMAX]), ap=num(a[A_AP]), sp=num(a[A_SP]),
                  armor=num(a[A_ARMOR]), mana=num(a[A_POW]), mana_max=num(a[A_POWMAX]),
                  adv_level=num(a[A_LEVEL]), ptype=num(a[A_PTYPE]))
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

    def note_unit(self, e):
        a = e.adv
        g = a[A_GUID]
        if g.startswith(("Creature-", "Vehicle-")):
            self.unit_info[g] = dict(level=num(a[A_LEVEL]), armor=num(a[A_ARMOR]))

    # ----- main loop -----
    def run(self, path):
        self.between_regen = dict(in5_s=0.0, in5_gain=0, out5_s=0.0, out5_gain=0, n_in5=0, n_out5=0)
        me, names = self.me, self.names
        for e in iter_events(path, self.stats):
            ev = e.ev
            if ev == "COMBAT_LOG_VERSION":
                r = e.row
                hdr = dict(zip(r[2::2], r[3::2]))
                hdr["COMBAT_LOG_VERSION"] = r[1]
                self.stats["header"] = hdr
                if str(hdr.get("COMBAT_LOG_VERSION")) != str(self.c["combat_log"]["version"]) \
                        or hdr.get("ADVANCED_LOG_ENABLED") != "1":
                    sys.exit(f"Unsupported log header {hdr}: need version "
                             f"{self.c['combat_log']['version']} with advanced logging on.")
                continue
            if ev == "ZONE_CHANGE":
                self.zone = e.row[2] if len(e.row) > 2 else None
                continue
            if ev == "ENCOUNTER_START":
                self.encounter = e.row[2] if len(e.row) > 2 else None
                continue
            if ev == "ENCOUNTER_END":
                self.encounter = None
                continue
            if ev in NO_BASE:
                continue

            # close the pull once the gap has passed
            if self.cur and e.t - self.cur["t_end"] > self.gap:
                self.close_pull()

            # advanced state
            if e.adv:
                if e.adv[A_GUID] == me:
                    if ev == "SPELL_ENERGIZE" or ev == "SPELL_PERIODIC_ENERGIZE":
                        self.regen_dirty = True   # this line's mana already includes the gain
                    self.update_me(e)
                else:
                    self.note_unit(e)

            src_me, dst_me = e.src == me, e.dst == me
            hostile_src = is_hostile_npc(e.src, e.src_flags)
            hostile_dst = is_hostile_npc(e.dst, e.dst_flags)

            # pull activity: a hostile exchange involving me
            active = False
            if ev in DAMAGE_EVENTS or ev in MISS_EVENTS:
                active = (dst_me and hostile_src) or (src_me and hostile_dst)
            elif ev == "SPELL_CAST_SUCCESS" and src_me and hostile_dst:
                active = True
            if active:
                if not self.cur:
                    self.open_pull(e)
                self.cur["t_end"] = e.t

            # auras on me (tracked always)
            if ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH") and dst_me:
                self.my_auras[e.spell_name] = e.spell_id
                if e.spell_name in names["drinking_auras"] and e.spell_name not in self.drink_open:
                    self.drink_open[e.spell_name] = e.t
            elif ev == "SPELL_AURA_REMOVED" and dst_me:
                self.my_auras.pop(e.spell_name, None)
                if e.spell_name in self.drink_open:
                    self.drink_t.append((self.drink_open.pop(e.spell_name), e.t))
            # my Judgement of the Crusader on targets
            if e.spell_name == names["crusader_debuff"] and src_me:
                if ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                    self.crusader.add(e.dst)
                elif ev == "SPELL_AURA_REMOVED":
                    self.crusader.discard(e.dst)

            # mana spends (five-second rule)
            if ev == "SPELL_CAST_SUCCESS" and src_me and e.adv and e.adv[A_GUID] == me:
                cost = num(e.adv[A_COST])
                if cost > 0 and num(e.adv[A_PTYPE]) == 0:
                    self.last_spend_t = e.t
                    self.spend_times.append(e.t)
                    self.regen_dirty = True

            p = self.cur
            if not p:
                continue
            self.collect(e, p, src_me, dst_me, hostile_src, hostile_dst)
        self.close_pull()
        return self.pulls

    def collect(self, e, p, src_me, dst_me, hostile_src, hostile_dst):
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
            state = buff_state(self.my_auras, names)
            oc = p["incoming_melee"][state]
            p["incoming_swing_times"].append(round(e.t - p["t_start"], 3))
            if ev == "SWING_MISSED":
                m = miss_fields(e.sfx)
                key = {"MISS": "miss", "DODGE": "dodge", "PARRY": "parry", "BLOCK": "block_full",
                       "ABSORB": "absorb_full", "IMMUNE": "immune", "EVADE": "evade",
                       "DEFLECT": "deflect", "RESIST": "resist"}.get(m["miss_type"], "other")
                oc[key] += 1
                if key in ("block_full", "absorb_full"):
                    p["incoming_landed"].append([0, m["base"], m["amount"] if key == "block_full" else 0,
                                                 0, state, key])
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

        # incoming specials and spells
        if dst_me and hostile_src and ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE",
                                             "SPELL_MISSED", "SPELL_PERIODIC_MISSED", "RANGE_MISSED"):
            key = str(e.spell_id) if e.spell_id is not None else ev
            s = p["incoming_spells"].setdefault(key, dict(name=e.spell_name or "Auto Shot", school=e.school,
                                                          hits=0, crits=0, dmg=0, base=0, blocked=0,
                                                          absorbed=0, resisted=0, partial_blocks=0,
                                                          periodic=0, misses={}))
            if ev.endswith("_MISSED"):
                m = miss_fields(e.sfx)
                s["misses"][m["miss_type"]] = s["misses"].get(m["miss_type"], 0) + 1
            else:
                d = damage_fields(e.sfx)
                s["hits"] += 1
                s["crits"] += int(d["crit"])
                s["dmg"] += d["amount"]
                s["base"] += d["base"]
                s["blocked"] += d["blocked"]
                s["absorbed"] += d["absorbed"]
                s["resisted"] += d["resisted"]
                s["partial_blocks"] += int(d["blocked"] > 0)
                s["periodic"] += int(ev == "SPELL_PERIODIC_DAMAGE")

        # my white swings
        if src_me and hostile_dst and ev in ("SWING_DAMAGE", "SWING_MISSED"):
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

        # my abilities
        if src_me and hostile_dst and ev in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD",
                                             "RANGE_DAMAGE", "SPELL_MISSED", "SPELL_PERIODIC_MISSED",
                                             "DAMAGE_SHIELD_MISSED"):
            a = p["abilities"].setdefault(e.spell_name, dict(ids=[], hits=0, crits=0, dmg=0, crit_dmg=0,
                                                              misses={}, by_sp={}, crit_by_sp={}))
            if e.spell_id not in a["ids"]:
                a["ids"].append(e.spell_id)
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

        # casts and mana costs
        if src_me and ev == "SPELL_CAST_SUCCESS":
            c = p["casts"].setdefault(e.spell_name, dict(ids=[], n=0, cost=0, times=[]))
            if e.spell_id not in c["ids"]:
                c["ids"].append(e.spell_id)
            c["n"] += 1
            c["times"].append(round(e.t - p["t_start"], 3))
            if e.adv and e.adv[A_GUID] == self.me:
                c["cost"] += num(e.adv[A_COST])
                if p["mana"]["first_cast"] is None and num(e.adv[A_PTYPE]) == 0:
                    p["mana"]["first_cast"] = num(e.adv[A_POW])

        if src_me and ev == "SPELL_EXTRA_ATTACKS":
            p["extra_attacks"][e.spell_name] += num(e.sfx[0]) if e.sfx else 1

        # mana gains
        if dst_me and ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE") and len(e.sfx) >= 3 \
                and num(e.sfx[2]) == 0:
            g = p["mana_gains"].setdefault(e.spell_name, dict(n=0, amount=0.0, over=0.0, src=e.src_name))
            g["n"] += 1
            g["amount"] += float(e.sfx[0])
            g["over"] += float(e.sfx[1])

        if ev == "UNIT_DIED" and dst_me:
            p["health"]["died"] = True


# ---------------------------------------------------------------------------
# Summary over pulls (the model's LOG inputs)
# ---------------------------------------------------------------------------
def pct(a, b):
    return 100.0 * a / b if b else float("nan")


def se_pct(p, n):
    return 100.0 * math.sqrt(max(p * (1 - p), 0) / n) if n else float("nan")


def linfit(points):
    """points: list of (x, n, sum, sumsq) buckets -> intercept, slope, slope SE (weighted by n)."""
    n = sum(b[1] for b in points)
    if n < 3 or len({b[0] for b in points}) < 2:
        return None
    sx = sum(b[0] * b[1] for b in points)
    sy = sum(b[2] for b in points)
    sxx = sum(b[0] * b[0] * b[1] for b in points)
    sxy = sum(b[0] * b[2] for b in points)
    syy = sum(b[3] for b in points)
    den = n * sxx - sx * sx
    if den == 0:
        return None
    slope = (n * sxy - sx * sy) / den
    icpt = (sy - slope * sx) / n
    sse = syy - icpt * sy - slope * sxy
    var = max(sse, 0) / (n - 2) if n > 2 else 0
    se = math.sqrt(var * n / den) if den > 0 else float("nan")
    return icpt, slope, se


def summarize(pulls, consts):
    names = consts["names"]
    out = collections.OrderedDict()
    T = sum(p["duration_s"] for p in pulls)
    out["pulls"] = len(pulls)
    out["combat_s"] = round(T, 1)
    durs = [p["duration_s"] for p in pulls]
    if durs:
        out["pull_s_median"] = round(statistics.median(durs), 1)
        out["pull_s_mean"] = round(statistics.mean(durs), 1)
    sm = [p["mana"]["start"] / p["mana"]["max"] for p in pulls if p["mana"]["start"] is not None and p["mana"]["max"]]
    fc = [p["mana"]["first_cast"] / p["mana"]["max"] for p in pulls
          if p["mana"]["first_cast"] is not None and p["mana"]["max"]]
    if sm:
        out["start_mana_median_pct"] = round(100 * statistics.median(sm), 1)
        out["start_mana_mean_pct"] = round(100 * statistics.mean(sm), 1)
    if fc:
        out["first_cast_mana_median_pct"] = round(100 * statistics.median(fc), 1)
        out["first_cast_mana_mean_pct"] = round(100 * statistics.mean(fc), 1)
    out["pulls_below_low"] = sum(1 for p in pulls if p["mana"]["min"] is not None and p["mana"]["max"]
                                 and p["mana"]["min"] < consts["pulls"]["low_mana_frac"] * p["mana"]["max"])

    # attackers
    att = [a for p in pulls for a in p["attackers"].values()]
    lv = [a["level"] for a in att if a["level"] and a["level"] > 0]
    out["attackers_per_pull_mean"] = round(statistics.mean([p["n_attackers"] for p in pulls]), 2) if pulls else None
    out["attackers_per_pull_median"] = statistics.median([p["n_attackers"] for p in pulls]) if pulls else None
    if lv:
        out["attacker_level_median"] = statistics.median(lv)
        lvw = [a["level"] for a in att if a["level"] and a["level"] > 0 for _ in range(a["swings"])]
        out["attacker_level_median_by_swings"] = statistics.median(lvw) if lvw else None
    arm = [a["armor"] for a in att if a["armor"]]
    if arm:
        out["attacker_armor_median"] = statistics.median(arm)

    # incoming melee table
    tot = collections.Counter()
    for p in pulls:
        for st, oc in p["incoming_melee"].items():
            tot.update(oc)
    n_sw = sum(tot.values())
    out["incoming_swings"] = n_sw
    out["incoming_table_pct"] = {k: round(pct(v, n_sw), 2) for k, v in sorted(tot.items())}
    landed_kinds = ("hit", "crit", "crush", "block_partial", "block_full", "absorb_full", "crit_blocked")
    n_landed = sum(tot[k] for k in landed_kinds)
    out["swings_per_s_all"] = round(n_sw / T, 3) if T else None
    out["swings_per_s_landed"] = round(n_landed / T, 3) if T else None
    bases = [r[1] for p in pulls for r in p["incoming_landed"] if r[1]]
    bases_hit = [r[1] for p in pulls for r in p["incoming_landed"] if r[5] == "hit" and r[1]]
    if bases:
        out["swing_base_median_all_landed"] = statistics.median(bases)
        out["swing_base_median_hits_only"] = statistics.median(bases_hit) if bases_hit else None
    blk = [r[2] for p in pulls for r in p["incoming_landed"] if r[5] == "block_partial"]
    if blk:
        out["partial_block_amount_median"] = statistics.median(blk)
        out["partial_blocks"] = len(blk)

    # block rate by Holy Shield / Redoubt state
    br = {}
    base_rate = None
    for st in ("none", "redoubt", "hs", "both"):
        c = collections.Counter()
        for p in pulls:
            c.update(p["incoming_melee"][st])
        n = sum(c.values())
        b = c["block_partial"] + c["block_full"] + c["crit_blocked"]
        if n:
            r = b / n
            br[st] = dict(n=n, blocks=b, rate_pct=round(100 * r, 2), se_pct=round(se_pct(r, n), 2))
            if st == "none":
                base_rate = (r, n)
    for st in ("redoubt", "hs", "both"):
        if st in br and base_rate:
            r, n = br[st]["blocks"] / br[st]["n"], br[st]["n"]
            br[st]["bonus_pct"] = round(100 * (r - base_rate[0]), 1)
            br[st]["bonus_se_pct"] = round(100 * math.sqrt(r * (1 - r) / n + base_rate[0] * (1 - base_rate[0]) / base_rate[1]), 1)
    out["block_by_state"] = br

    # specials and spells
    sp = collections.defaultdict(lambda: collections.Counter())
    for p in pulls:
        for k, s in p["incoming_spells"].items():
            c = sp[(k, s["name"], s["school"])]
            for f in ("hits", "dmg", "base", "blocked", "absorbed", "resisted", "partial_blocks", "periodic"):
                c[f] += s[f]
    phys_hits = sum(c["hits"] for (k, n, sch), c in sp.items() if sch == PHYSICAL and not c["periodic"])
    phys_pb = sum(c["partial_blocks"] for (k, n, sch), c in sp.items() if sch == PHYSICAL)
    nonswing_landed = sum(c["dmg"] + c["absorbed"] for c in sp.values())
    nonswing_base = sum(c["base"] for c in sp.values())
    magic_landed = sum(c["dmg"] + c["absorbed"] for (k, n, sch), c in sp.items() if sch != PHYSICAL)
    swing_landed = sum(r[0] + r[3] for p in pulls for r in p["incoming_landed"])
    out["specials_physical_hits"] = phys_hits
    out["specials_physical_partially_blocked"] = phys_pb
    if n_sw:
        out["nonswing_landed_per_swing"] = round(nonswing_landed / n_sw, 1)
        out["nonswing_base_per_swing"] = round(nonswing_base / n_sw, 1)
    if swing_landed + nonswing_landed:
        out["swing_share_of_landed_damage"] = round(swing_landed / (swing_landed + nonswing_landed), 3)
        out["magic_share_of_landed_damage"] = round(magic_landed / (swing_landed + nonswing_landed), 3)
    if bases and n_sw:
        mb = statistics.median(bases)
        out["PHYS_SHARE_from_base"] = round(mb / (mb + nonswing_base / n_sw), 3)
    out["top_incoming_specials"] = [
        dict(id=k, name=n, school=sch, hits=c["hits"], dmg=c["dmg"])
        for (k, n, sch), c in sorted(sp.items(), key=lambda kv: -kv[1]["dmg"])[:8]]

    # my white swings
    wo = collections.Counter()
    hits, glances = [], []
    for p in pulls:
        wo.update(p["outgoing_white"]["outcomes"])
        hits += p["outgoing_white"]["hit_amounts"]
        glances += p["outgoing_white"]["glance_amounts"]
    nw = sum(wo.values())
    out["white_swings"] = nw
    out["white_table_pct"] = {k: round(pct(v, nw), 2) for k, v in sorted(wo.items())}
    if hits and glances:
        out["glance_dmg_ratio"] = round(statistics.mean(glances) / statistics.mean(hits), 3)
    ea = collections.Counter()
    for p in pulls:
        ea.update(p["extra_attacks"])
    out["extra_attacks"] = dict(ea)

    # abilities
    ab = {}
    for p in pulls:
        for name, a in p["abilities"].items():
            t = ab.setdefault(name, dict(hits=0, crits=0, dmg=0, crit_dmg=0, misses=collections.Counter(),
                                         by_sp=collections.defaultdict(lambda: [0, 0.0, 0.0])))
            t["hits"] += a["hits"]
            t["crits"] += a["crits"]
            t["dmg"] += a["dmg"]
            t["crit_dmg"] += a["crit_dmg"]
            t["misses"].update(a["misses"])
            for k, v in a["by_sp"].items():
                b = t["by_sp"][k]
                b[0] += v[0]; b[1] += v[1]; b[2] += v[2]
    abl = {}
    for name, t in sorted(ab.items(), key=lambda kv: -(kv[1]["dmg"] + kv[1]["crit_dmg"])):
        n_att = t["hits"] + t["crits"] + sum(t["misses"].values())
        row = dict(hits=t["hits"], crits=t["crits"], misses=dict(t["misses"]),
                   crit_pct=round(pct(t["crits"], t["hits"] + t["crits"]), 1),
                   miss_pct=round(pct(sum(t["misses"].values()), n_att), 1),
                   mean_hit=round(t["dmg"] / t["hits"], 1) if t["hits"] else None,
                   crit_mult=round((t["crit_dmg"] / t["crits"]) / (t["dmg"] / t["hits"]), 2)
                   if t["crits"] and t["hits"] else None)
        pts = []
        for k, v in t["by_sp"].items():
            spv, jc = k.split("|")
            if spv != "None" and jc == "-":
                pts.append((float(spv), v[0], v[1], v[2]))
        fit = linfit(pts)
        if fit:
            row["fit_base"], row["fit_coef"], row["fit_coef_se"] = round(fit[0], 1), round(fit[1], 3), round(fit[2], 3)
        row["sp_values"] = sorted({float(k.split("|")[0]) for k in t["by_sp"] if k.split("|")[0] != "None"})
        abl[name] = row
    out["abilities"] = abl

    # casts, costs and cooldown use
    cs = {}
    for p in pulls:
        for name, c in p["casts"].items():
            t = cs.setdefault(name, dict(n=0, cost=0))
            t["n"] += c["n"]
            t["cost"] += c["cost"]
    cds = names.get("cooldowns_s", {})
    out["casts"] = {name: dict(n=c["n"], per_10s=round(10 * c["n"] / T, 2) if T else None,
                               mean_cost=round(c["cost"] / c["n"], 1) if c["n"] else None,
                               share_of_cooldowns=round(c["n"] / (T / cds[name]), 2) if name in cds and T else None)
                    for name, c in sorted(cs.items(), key=lambda kv: -kv[1]["n"])}

    # mana
    g = collections.defaultdict(lambda: [0, 0.0])
    for p in pulls:
        for name, x in p["mana_gains"].items():
            g[name][0] += x["n"]
            g[name][1] += x["amount"]
    out["mana_gains"] = {k: dict(n=v[0], total=round(v[1]), per_proc=round(v[1] / v[0], 1)) for k, v in g.items()}
    out5 = sum(p["out5_s"] for p in pulls)
    out["OUT5_FRAC"] = round(out5 / T, 3) if T else None
    rg = collections.Counter()
    for p in pulls:
        rg.update(p["regen"])
    out["regen_in5_per_s"] = round(rg["in5_gain"] / rg["in5_s"], 2) if rg["in5_s"] else None
    out["regen_out5_per_s"] = round(rg["out5_gain"] / rg["out5_s"], 2) if rg["out5_s"] else None
    out["regen_intervals"] = dict(in5=rg["n_in5"], out5=rg["n_out5"])
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def select(pulls, args):
    sel = []
    for p in pulls:
        st = dt.datetime.fromisoformat(p["start"])
        if args.since and st < args.since:
            continue
        if args.until and st > args.until:
            continue
        if args.zone and (p["zone"] or "").lower() != args.zone.lower():
            continue
        if args.min_mobs and p["n_attackers"] < args.min_mobs:
            continue
        sel.append(p)
    return sel


def main():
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
    ap.add_argument("--out", help="write pull records to this JSON file (default inputs/pulls_<log>.json)")
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    consts = load_constants()

    all_pulls, meta = [], []
    for path in args.log:
        pr = Parser(consts, args.gap)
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

    sel = select(all_pulls, args)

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
            ps = select(ps, args)
            d = [p["duration_s"] for p in ps]
            print(f"{gap:5}  {len(ps):5}  {statistics.median(d) if d else 0:8.1f}  {statistics.mean(d) if d else 0:6.1f}")

    if args.summary:
        print(json.dumps(summarize(sel, consts), indent=1, default=str))

    if not args.no_write:
        out = args.out or os.path.join(REPO, consts["paths"]["inputs_dir"],
                                       "pulls_" + os.path.splitext(os.path.basename(args.log[0]))[0] + ".json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(dict(schema_version=SCHEMA_VERSION, generated=dt.datetime.now().isoformat(timespec="seconds"),
                           source="combatlog", gap_s=args.gap or consts["pulls"]["gap_s"], logs=meta,
                           filters=dict(since=str(args.since), until=str(args.until), zone=args.zone,
                                        min_mobs=args.min_mobs),
                           pulls=sel), fh, default=str)
        print(f"wrote {len(sel)} pulls to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
