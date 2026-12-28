"""Reading WoW: Forever's advanced combat log line by line: event names, the advanced block's field positions,
number and flag parsing, and the damage and miss suffix fields. combatlog_pulls.Parser builds pulls from these."""
import csv
import datetime as dt
import functools
import os
import re

import yaml

from pipeline import game_paths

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


def read_constants(path=None):
    """config/constants.yaml with config/local.yaml over it and the game paths filled in (game_paths.complete),
    or the file at path with only the game paths filled in; without the consumable buffs that
    fpl_common.load_constants adds."""
    if path is None:
        return game_paths.configured()
    with open(path, encoding="utf-8") as fh:
        return game_paths.complete(yaml.safe_load(fh), {})


@functools.lru_cache(maxsize=8)
def log_date(text):
    """A date from the log's month/day/year text."""
    month, day, year = map(int, text.split("/"))
    return dt.date(year, month, day)


@functools.lru_cache(maxsize=256)
def clock_shift(day, hour, offset):
    """What to add to a log's clock, written `offset` hours from UTC, to get this PC's local time. It is zero for a log
    written in this PC's time zone. The laptop can log in Pacific time while the desktop builds in Eastern time."""
    moment = dt.datetime(day.year, day.month, day.day, hour, tzinfo=dt.timezone(dt.timedelta(hours=float(offset))))
    return moment.astimezone().replace(tzinfo=None) - moment.replace(tzinfo=None)


def parse_time(stamp):
    """'12/6/2026 20:24:02.626-5' -> naive datetime in this PC's local time, as the saves' times are read."""
    date_s, time_s = stamp.split(" ")
    # The log writes offsets such as -5 rather than ISO offsets such as -05:00.
    sign = "+" if "+" in time_s else "-"
    clock, _, offset = time_s.partition(sign)
    time = dt.datetime.combine(log_date(date_s), dt.time.fromisoformat(clock))
    return time + clock_shift(time.date(), time.hour, sign + offset) if offset else time


def log_shift(path):
    """clock_shift at the first line of a combat log, for the times that its file name and older caches give; zero
    when no line can be read."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            stamp = fh.readline().partition("  ")[0]
        written = dt.datetime.combine(log_date(stamp.split(" ")[0]),
                                      dt.time.fromisoformat(re.split("[-+]", stamp.split(" ")[1])[0]))
        return parse_time(stamp) - written
    except (OSError, ValueError, IndexError):
        return dt.timedelta(0)


def shift_mark(path):
    """The part of a cache fingerprint that has a log from another time zone read again: [] for a log written in this
    PC's zone, so that its cached results stay."""
    shift = log_shift(path)
    return [f"clock{shift.total_seconds() / 3600:+g}"] if shift else []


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
    t: float
    ts: dt.datetime
    ev: str
    row: list[str]
    raw: str  # Only COMBATANT_INFO keeps the original line.
    src: str
    src_name: str
    src_flags: str
    dst: str
    dst_name: str
    dst_flags: str
    spell_id: int | None
    spell_name: str | None
    school: int | None
    adv: list[str] | None
    sfx: list[str]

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


def damage_fields(sfx):
    """amount, base, overkill, school, resisted, blocked, absorbed, critical, glancing, crushing."""
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    return dict(amount=log_num(g(0)), base=log_num(g(1)), school=log_num(g(3)), resisted=log_num(g(4)),
                blocked=log_num(g(5)),
                absorbed=log_num(g(6)), crit=g(7) == "1", glancing=g(8) == "1", crushing=g(9) == "1")


def offhand_miss(sfx):
    """SWING_MISSED field two is isOffHand, including dodges and fully absorbed swings."""
    return len(sfx) > 1 and sfx[1] == "1"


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
