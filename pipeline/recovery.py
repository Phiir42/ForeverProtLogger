"""Recovery between pulls: drinking, eating, regeneration, logged mana gains, moving and standing time, and the
healer's mana, from the combat logs and the addon's gap records (Recovery.lua), with a cumulative report.

What each source can show (docs/parser-validation.md, "Recovery between pulls"):

  combat log   the advanced block of any event whose described unit is you or the healer gives that unit's mana,
               health and position at that moment; Cannibalize, Blessing of Wisdom, Mana Spring and Wisdom returns are
               logged mana gains. Forever writes no Drink or Food aura and no drink or food gain for anyone, so a
               drink shows only as mana that rose faster than regeneration between two readings.
  addon        out of combat (Recovery.lua): when your and your party's Drink and Food auras began and ended and why,
               moving and standing time, power update times while you drink, and the highest mana cost you could pay
               each time it changed (the ladder: a lower bound on mana, with measured crossing times).
  neither      your current mana or health between readings (secret to addons even out of combat), the healer's
               regeneration rate, why a party member's drink ended, and whether a still moment could have been spent
               drinking.

The scan of a log keeps, per gap between two of its combat windows: your and the healer's readings around and inside
the gap, your logged mana gains by spell, your casts, and whether a hostile exchange fell inside it. Results per log
are cached in inputs/auto/recovery-history.json by file size and time, so the refresh reads each log once.

Mana in a gap splits into parts that add up to the change between the two readings (gap_parts): logged gains,
regeneration (the snapshot's GetManaRegen, outside the five-second rule after your last spend), measured drinking (the
addon's drink seconds) and what is left. A simulation that replaces your drinking with its own takes the measured
drink part out of the recorded opening first (without_drinks), so no drink is counted twice.

    python pipeline/recovery_report.py [--sv <ForeverProtLogger.lua>] [--out-dir inputs/auto]
"""
import json
import math
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import locations
from pipeline import history_files
from pipeline import combatlog_lines as cl
from pipeline import fpl_sv
from pipeline.generated import write_atomic

ROOT = locations.WORK
CACHE = "recovery-history.json"
# Bump when the scan's rows change; cached logs are read again.
SCAN_VERSION = 5
# Seconds between two hostile exchanges involving you that end a combat window (constants.yaml pulls.gap_s, the
# parser's rule), and the shortest window counted as a pull (pulls.min_pull_s). Shorter windows still mark combat.
GAP_S, MIN_PULL_S = 5.0, 3.0
# A gap longer than this is a break, not a gap between pulls (carried_runs.RUN_BREAK_S).
BREAK_S = 1800.0
# Seconds after a reading that it still counts as the mana at a gap's edge. A judgement: the last reading of a pull
# usually comes from its last swing or cast, within a second or two of the window's end.
EDGE_S = 5.0
# Mana a second above regeneration that marks a gap as drinking when no addon record shows the drink. A judgement:
# half the slowest drink at your levels since November (Sweet Nectar, 1,679 over 27 s = 62 a second; facts
# mana.drink_rates), well above Mana Well's 6 a second and the healer's spirit regeneration.
DRINK_EXCESS = 30.0
# The five-second rule (pull_rules.FIVE_SECONDS) and the measured early credit (pull_rules.SPIRIT_LEAD).
FIVE_S, SPIRIT_LEAD = 5.0, 0.4
# Mana a second over a gap above which the healer is taken to have drunk, from readings alone. A judgement between a
# healer's spirit regeneration out of combat (the healer's gap rates had a median of 14 and a 90th percentile of 41
# over 671 gaps of 7 November to 19 December; a priest's Spirit Tap can raise it) and the slowest drink at those levels
# (62 a second). A drink through part of a gap gives a lower average, so this counts too few drinks, not too many.
HEALER_DRINK = 50.0
PARTY = 0x2


@dataclass
class Reading:
    t: float              # epoch seconds
    mana: int | None
    mana_max: int | None
    hp: int | None
    hp_max: int | None
    x: float | None
    y: float | None
    cost: int = 0         # the cost of this unit's own cast whose advanced block this is (its mana is after it)

    @property
    def before_cast(self):
        """Mana before the cast this reading comes from (the log's cost is before talent discounts, so this can read
        high by a discount)."""
        return None if self.mana is None else self.mana + self.cost


@dataclass
class Window:
    """A combat window of a log: its first and last hostile exchange involving you (epoch), zone and zone visit."""
    t0: float
    t1: float
    zone: str
    instance: bool
    visit: int


@dataclass
class Gap:
    """One gap between two combat windows of a log. Times are epoch seconds."""
    log: str
    zone: str
    instance: bool
    end: float                     # the earlier window's last hostile exchange
    start: float                   # the next window's first hostile exchange
    pull_before: float             # the earlier window's length (s)
    healer: str | None = None
    you: list = field(default_factory=list)       # Readings from EDGE_S before end to EDGE_S after start
    healer_readings: list = field(default_factory=list)
    gains: dict = field(default_factory=dict)     # your logged mana gains in the gap by spell name
    gain_times: list = field(default_factory=list)  # (epoch, amount) of the same gains
    healer_gains: list = field(default_factory=list)  # (epoch, amount) of the healer's logged gains in the gap
    casts: list = field(default_factory=list)     # (epoch, spell name, mana cost) of your casts in the gap
    last_spend: float | None = None               # your last cast with a mana cost at or before the gap's end
    healer_costs: list = field(default_factory=list)  # (epoch, mana cost) of the healer's casts in the gap
    hostile: int = 0                              # hostile exchanges inside the gap (a short fight)

    @property
    def seconds(self):
        return self.start - self.end


def _reading(e, cost=0):
    a = e.adv
    num = cl.int_or_none
    ptype = num(a[cl.A_PTYPE])
    mana = num(a[cl.A_POW]) if ptype == 0 else None
    cap = num(a[cl.A_POWMAX]) if ptype == 0 else None
    x: float | None
    y: float | None
    try:
        x, y = float(a[cl.A_X]), float(a[cl.A_Y])
    except (TypeError, ValueError):
        x = y = None
    return Reading(e.ts.timestamp(), mana, cap, num(a[cl.A_HP]), num(a[cl.A_HPMAX]), x, y, cost)


def _hostile_exchange(e, guid):
    if e.ev not in cl.DAMAGE_EVENTS and e.ev not in cl.MISS_EVENTS:
        return False
    return ((e.src == guid and cl.is_hostile_npc(e.dst, e.dst_flags))
            or (e.dst == guid and cl.is_hostile_npc(e.src, e.src_flags)))


def scan(path, guid):
    """[Gap] of one combat log for the character `guid`."""
    stats: dict = {"events": Counter(), "bad_lines": 0, "unexpected_layout": Counter()}
    windows: list[Window] = []
    readings: dict[str, list[Reading]] = defaultdict(list)
    gains: list[tuple[float, str, str, float]] = []
    casts: dict[str, list[tuple[float, str, int]]] = defaultdict(list)
    heals: dict[int, Counter] = defaultdict(Counter)          # zone visit -> healer GUID -> heals on you
    zone, instance, visit = "", False, 0
    cur: Window | None = None
    for e in cl.iter_events(path, stats):
        t = e.ts.timestamp()
        if e.ev == "ZONE_CHANGE" and len(e.row) >= 4:
            zone, instance, visit = e.row[2], (cl.int_or_none(e.row[3]) or 0) > 0, visit + 1
            continue
        cost = 0
        if e.ev == "SPELL_CAST_SUCCESS" and e.src.startswith("Player-") and e.adv is not None \
                and e.adv[cl.A_GUID] == e.src:
            cost = max(0, cl.int_or_none(e.adv[cl.A_COST]) or 0)
            casts[e.src].append((t, e.spell_name or "?", cost))
        if e.adv is not None and e.adv[cl.A_GUID].startswith("Player-"):
            readings[e.adv[cl.A_GUID]].append(_reading(e, cost))
        if _hostile_exchange(e, guid):
            if cur and t - cur.t1 <= GAP_S:
                cur.t1 = t
            else:
                cur = Window(t, t, zone, instance, visit)
                windows.append(cur)
        if e.dst == guid and e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL") and e.src != guid \
                and e.src.startswith("Player-") and cl.flag(e.src_flags) & PARTY:
            heals[visit][e.src] += 1
        if e.ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE") and e.sfx:
            amount = cl.log_num(e.sfx[0])
            gains.append((t, e.dst, e.spell_name or "?", amount))
    healer_of = {v: c.most_common(1)[0][0] for v, c in heals.items() if c}
    out = []
    pulls = [w for w in windows if w.t1 - w.t0 >= MIN_PULL_S]
    for before, after in zip(pulls, pulls[1:]):
        if after.visit != before.visit or after.t0 - before.t1 > BREAK_S:
            continue
        gap = Gap(log=Path(path).name, zone=before.zone, instance=before.instance, end=before.t1, start=after.t0,
                  pull_before=before.t1 - before.t0, healer=healer_of.get(before.visit))
        lo, hi = gap.end - EDGE_S, gap.start + EDGE_S
        gap.you = [r for r in readings[guid] if lo <= r.t <= hi]
        if gap.healer:
            gap.healer_readings = [r for r in readings[gap.healer] if lo <= r.t <= hi]
        for t, dst, name, amount in gains:
            if dst == guid and gap.end < t < gap.start:
                gap.gains[name] = gap.gains.get(name, 0) + amount
                gap.gain_times.append((t, amount))
            elif dst == gap.healer and lo < t < hi:     # healer_rate keeps those between its two readings
                gap.healer_gains.append((t, amount))
        gap.casts = [c for c in casts[guid] if gap.end < c[0] < gap.start]
        spends = [t for t, _, cost in casts[guid] if cost > 0 and t <= gap.end]
        gap.last_spend = spends[-1] if spends else None
        if gap.healer:
            gap.healer_costs = [(t, c) for t, _, c in casts[gap.healer] if lo < t < hi]
        out.append(gap)
    # Short fights between two pulls: counted; analyse() leaves such gaps out.
    for gap in out:
        gap.hostile = sum(1 for w in windows if gap.end < w.t0 < gap.start)
    return out


# ----- reading the gaps -----

def edges(readings, end, start, late=0.0):
    """(reading at the gap's end, reading at the next pull's start) with mana: the last at or before `end` + `late`
    (and before `start`), and the first at or after `start` and at most EDGE_S after it (its mana is after that cast's
    cost, so it reads low by at most one cost), each None when missing."""
    with_mana = [r for r in readings if r.mana is not None and r.mana_max]
    before = [r for r in with_mana if r.t <= min(end + late, start)]
    after = [r for r in with_mana if start <= r.t <= start + EDGE_S]
    return (before[-1] if before else None), (after[0] if after else None)


def regeneration(rate_total, rate_casting, since, until, last_spend, spends=()):
    """Mana from regeneration between `since` and `until` (epoch): rate_casting throughout, rate_total outside the
    five-second rule after the latest of `last_spend` and `spends` at or before `since`, and after each of `spends`
    inside the interval (epochs of costed casts), SPIRIT_LEAD early as in the pull simulator."""
    if until <= since:
        return 0.0
    # A spend shortly before the interval still holds the five-second rule inside it.
    last = max([x for x in spends if x <= since] + ([last_spend] if last_spend is not None else []), default=None)
    total, t = 0.0, since
    for at in sorted(x for x in spends if since < x < until) + [until]:
        rule_end = (last + FIVE_S - SPIRIT_LEAD) if last is not None else -math.inf
        total += rate_casting * (at - t) + (rate_total - rate_casting) * max(0.0, at - max(t, rule_end))
        t, last = at, (at if at < until else last)
    return total


@dataclass
class Episode:
    member: int
    spell: int
    kind: str
    start: float          # epoch
    length: float | None
    stop: float           # epoch
    how: str

    @property
    def seconds(self):
        return max(0.0, self.stop - self.start)


@dataclass
class AddonGap:
    """The addon's record of the gap after one pull (Recovery.lua), in epoch seconds."""
    pull_id: int
    stop: float           # the pull's end (epoch)
    why: str
    ended: float | None   # epoch
    moving_s: float | None
    still_s: float | None
    moves: list
    episodes: list
    ticks: list
    ladder: list
    steps: list           # (epoch, rung)
    party: list           # (guid, role, class, max mana)
    reads: dict
    level: int | None = None
    guid: str | None = None


def _floats(text, sep=" "):
    return [float(x) for x in (text or "").split(sep) if x not in ("", "?")]


def _addon_gap(p):
    """One saved pull's record as an AddonGap; raises ValueError, TypeError or IndexError on a damaged record."""
    rec, stop = p["recovery"], fpl_sv.saved_num(p.get("stop"))
    if not isinstance(rec, dict) or not isinstance(stop, (int, float)):
        raise ValueError("no record")
    text: dict[str, str] = {}
    for k in ("auras", "mana", "moves", "party", "ticks", "ladder"):
        v = rec.get(k)
        text[k] = v if isinstance(v, str) else ""
    episodes = []
    for part in filter(None, text["auras"].split(";")):
        f = part.split(" ")
        if len(f) < 7:
            continue
        start, length, stop_t = (None if v == "?" else float(v) for v in (f[3], f[4], f[5]))
        if start is None or stop_t is None:
            continue
        episodes.append(Episode(int(f[0]), int(f[1]), f[2], stop + start, length, stop + stop_t, f[6]))
    steps = []
    for part in filter(None, text["mana"].split(";")):
        t, rung = part.split(" ")
        steps.append((stop + float(t), int(rung)))
    moves = []
    for part in filter(None, text["moves"].split(";")):
        t, on = part.split(" ")
        moves.append((stop + float(t), on == "1"))
    party = [tuple(m.split(" ")) for m in text["party"].split(";") if m]
    ended = fpl_sv.saved_num(rec.get("ended"))
    number = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    level = number(fpl_sv.saved_num(p.get("level")))
    return AddonGap(int(number(fpl_sv.saved_num(p.get("id"))) or 0), stop,
                    str(rec["why"]) if isinstance(rec.get("why"), str) else "?",
                    None if number(ended) is None else stop + ended, number(fpl_sv.saved_num(rec.get("moving_s"))),
                    number(fpl_sv.saved_num(rec.get("still_s"))), moves, episodes,
                    [stop + t for t in _floats(text["ticks"])], _floats(text["ladder"]), steps, party,
                    dict(rec["reads"]) if isinstance(rec.get("reads"), dict) else {},
                    int(level) if level is not None else None, p.get("guid") if isinstance(p.get("guid"), str) else None)


def addon_gaps(pulls, guid=None):
    """[AddonGap] for the pulls with a recovery record (addon_records without the count)."""
    return addon_records(pulls, guid)[0]


def addon_records(pulls, guid=None):
    """([AddonGap], damaged records left out) for the pulls (a save's DB, or recovery_archive.pulls) with a recovery
    record. Pulls without a record have none (missing, not zero). With guid, records of another known character are
    left out."""
    if isinstance(pulls, dict):     # a save's DB
        pulls = fpl_sv.recorded_pulls(pulls)
    out, damaged = [], 0
    for p in pulls:
        if not isinstance(p, dict) or not isinstance(p.get("recovery"), dict):
            continue
        if guid and isinstance(p.get("guid"), str) and p["guid"] != guid:
            continue
        try:
            out.append(_addon_gap(p))
        except (ValueError, TypeError, IndexError, KeyError):
            damaged += 1
    return out, damaged


def healer_member(gap, healer):
    """The party position (1 to 4) of the log's healer in an addon record, matched by GUID, or None."""
    for i, m in enumerate(gap.party, 1):
        if m and m[0] == healer:
            return i
    return None


def _spans(episodes, member, since, until):
    return sorted((max(e.start, since), min(e.stop, until)) for e in episodes
                  if e.member == member and e.kind in ("drink", "both") and min(e.stop, until) > max(e.start, since))


def _merged(spans):
    out: list[tuple[float, float]] = []
    for s, e in spans:
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def overlap(episodes, a, b, since=-math.inf, until=math.inf):
    """Seconds within [since, until] in which members a and b both had a drink on (each member's overlapping drinks
    merged first, so no second counts twice)."""
    total = 0.0
    for s1, e1 in _merged(_spans(episodes, a, since, until)):
        for s2, e2 in _merged(_spans(episodes, b, since, until)):
            total += max(0.0, min(e1, e2) - max(s1, s2))
    return total


def drink_to_pull(episodes, member, start):
    """Seconds from the end of `member`'s last drink before the pull to the pull's start (negative: the pull cut the
    drink short), or None without a drink."""
    ends = [e.stop for e in episodes if e.member == member and e.kind in ("drink", "both") and e.start < start]
    return start - max(ends) if ends else None


def drink_seconds(episodes, member=0, since=-math.inf, until=math.inf):
    """Seconds within [since, until] in which `member` had a drink on (overlapping drinks counted once)."""
    spans = sorted((max(e.start, since), min(e.stop, until)) for e in episodes
                   if e.member == member and e.kind in ("drink", "both"))
    total, edge = 0.0, -math.inf
    for a, b in spans:
        a = max(a, edge)
        if b > a:
            total += b - a
            edge = b
    return total


def gap_parts(gap, rates, addon=None, pool=None):
    """The change of your mana across a gap split into parts, or None without readings at both edges.

    net = logged - costs + regeneration + (drinking or 0) + other. Directly observed: net (log readings), logged gains,
    cast costs. Estimated: regeneration (rates = (total, casting) mana a second from GetManaRegen, after the five-second
    rule) and drinking (recovery_drinks.attribute: the drinks' own rates from the mana ladder, None when they can't be
    measured). `other` is what neither explains, model error included. drink_evidence says what the addon could see:
    "no record" (no addon record: drinking None, and a drink, if any, is in other), "hidden", "incomplete", "none" (readable, no
    drink: drinking 0), "measured", "pooled" or "unmeasured" (a drink with no rate: drinking None, its mana in other).
    `capped`: the later reading is at maximum, so drinking, regeneration and other may hold mana that overflowed."""
    from pipeline import recovery_drinks
    a, b = edges(gap.you, gap.end, gap.start)
    if a is None or b is None:
        return None
    net = b.before_cast - a.mana
    logged = sum(gap.gains.values())
    paid = [c for c in gap.casts if a.t < c[0] < b.t]
    costs = sum(c[2] for c in paid)
    spends = [c[0] for c in paid if c[2] > 0]
    regen = regeneration(rates[0], rates[1], a.t, b.t, gap.last_spend, spends) if rates else 0.0
    rest = net - logged + costs - regen
    if addon is None:
        drink = dict(evidence="no record", seconds=None, mana=None, low=None, high=None)
    else:
        # Without the snapshot's rates regeneration is unknown, so no drink gets a rate of its own (None).
        def between(t0, t1):
            return regeneration(rates[0], rates[1], t0, t1, gap.last_spend, spends)
        drink = recovery_drinks.attribute(addon, a.t, b.t, between if rates else None, gap.gain_times, pool,
                                          room=net - logged + costs, ends=gap.start)
    other = rest - (drink["mana"] or 0.0)
    return dict(net=net, logged=logged, costs=costs, regeneration=regen, drinking=drink["mana"],
                drinking_low=drink["low"], drinking_high=drink["high"], drink_seconds=drink["seconds"],
                drink_evidence=drink["evidence"], other=other,
                capped=b.before_cast >= (b.mana_max or math.inf), seconds=b.t - a.t,
                open_share=b.before_cast / b.mana_max, end_share=a.mana / a.mana_max)


def without_drinks(opening, parts):
    """The opening mana a replay should start from when it models drinking itself, or None when that can't be known.

    The recorded opening less the drinking estimated in the gap before it, so a simulated drink never adds to a
    recorded one; unchanged when the addon saw no drink. None when the addon saw a drink it couldn't measure or the
    auras were hidden: the replay should leave such a gap out or carry the drinking bounds. Without an addon record
    (older pulls) the opening is returned unchanged, and any drink in it is unseen (parts["drink_evidence"])."""
    if not parts:
        return opening
    evidence = parts.get("drink_evidence")
    if evidence in ("hidden", "incomplete", "unmeasured"):
        return None
    return max(0.0, opening - (parts.get("drinking") or 0.0))


def healer_rate(gap):
    """(mana a second between the healer's readings at the gap's edges, after their logged gains and with their
    casts' costs added back, the net change so counted, seconds, capped), or None."""
    # The healer's last reading is often a top-off heal just after the fight; its mana is after that heal's cost.
    a, b = edges(gap.healer_readings, gap.end, gap.start, late=EDGE_S)
    if a is None or b is None or b.t <= a.t:
        return None
    # Only what falls strictly between the two readings: a reading's mana already includes its own cast's cost.
    gains = sum(n for t, n in gap.healer_gains if a.t < t < b.t)
    costs = sum(c for t, c in gap.healer_costs if a.t < t < b.t)
    net = b.before_cast - a.mana - gains + costs
    return net / (b.t - a.t), net, b.t - a.t, b.before_cast >= (b.mana_max or math.inf)


def still_share(readings):
    """Share of the time between your readings in the gap with no change of position (sparse; None with fewer than
    two positioned readings). Two readings at the same place may hide movement between them."""
    pos = [r for r in readings if r.x is not None]
    if len(pos) < 2:
        return None
    total = pos[-1].t - pos[0].t
    if total <= 0:
        return None
    still = sum(b.t - a.t for a, b in zip(pos, pos[1:]) if abs(a.x - b.x) < 0.5 and abs(a.y - b.y) < 0.5)
    return still / total


# ----- cache and report -----

def _gap_json(g):
    d = asdict(g)
    d["you"] = [asdict(r) for r in g.you]
    d["healer_readings"] = [asdict(r) for r in g.healer_readings]
    return d


def _number(v, optional=False):
    if (v is None and optional) or (isinstance(v, (int, float)) and not isinstance(v, bool)):
        return v
    raise ValueError(f"not a number: {v!r}")


def _cached_reading(d):
    r = Reading(**d)
    _number(r.t)
    for v in (r.mana, r.mana_max, r.hp, r.hp_max, r.x, r.y):
        _number(v, optional=True)
    if (r.x is None) != (r.y is None):
        raise ValueError("half a position")
    _number(r.cost)
    return r


def _gap_from(d):
    """A cached Gap, or ValueError/TypeError when a field has the wrong type."""
    d = dict(d)
    for k in ("end", "start", "pull_before"):
        _number(d.get(k))
    _number(d.get("last_spend"), optional=True)
    _number(d.get("hostile"))
    if not (isinstance(d.get("log"), str) and isinstance(d.get("zone"), str) and isinstance(d.get("instance"), bool)
            and (d.get("healer") is None or isinstance(d.get("healer"), str))):
        raise ValueError("gap labels")
    gains = d.get("gains")
    if not isinstance(gains, dict) or not all(isinstance(k, str) for k in gains):
        raise ValueError("gains")
    for v in gains.values():
        _number(v)
    # n number, s text
    for key, kinds in (("casts", "nsn"), ("healer_gains", "nn"), ("healer_costs", "nn"), ("gain_times", "nn")):
        rows = d.get(key)
        if not isinstance(rows, list):
            raise ValueError(key)
        for row in rows:
            if not isinstance(row, list) or len(row) != len(kinds):
                raise ValueError(key)
            for v, kind in zip(row, kinds):
                if kind == "s" and not isinstance(v, str):
                    raise ValueError(key)
                if kind == "n":
                    _number(v)
    for key in ("you", "healer_readings"):
        if not isinstance(d.get(key), list) or not all(isinstance(r, dict) for r in d[key]):
            raise ValueError(key)
    d["you"] = [_cached_reading(r) for r in d.get("you", [])]
    d["healer_readings"] = [_cached_reading(r) for r in d.get("healer_readings", [])]
    d["casts"] = [tuple(c) for c in d.get("casts", [])]
    d["healer_gains"] = [tuple(c) for c in d.get("healer_gains", [])]
    d["gain_times"] = [tuple(c) for c in d.get("gain_times", [])]
    d["healer_costs"] = [tuple(c) for c in d.get("healer_costs", [])]
    return Gap(**d)


def _clock():
    """The local time settings the log's times were converted with (the log writes local time): a cache built under
    another time zone, such as TZ set on Windows, holds times shifted by hours."""
    return [time.timezone, time.altzone, list(time.tzname)]


def log_key(path):
    """A log's cache key: its file name without the Archive- prefix fpl_logs gives a log it archives, so a moved log
    stays one log."""
    name = Path(path).name
    return name[len("Archive-"):] if name.lower().startswith("archive-") else name


def entry_gaps(entry):
    """The Gaps a cache entry holds, or None when it is damaged."""
    try:
        return [_gap_from(d) for d in entry["gaps"]]
    except (TypeError, KeyError, ValueError, AttributeError):
        return None


def load_cache(root, guid):
    """{log key: (entry, [Gap])} from the cache, keeping only entries that read back whole for this character;
    any damage leaves the log to be scanned again."""
    path = Path(root) / CACHE
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, ValueError):
        return {}
    if (not isinstance(data, dict) or data.get("version") != SCAN_VERSION or data.get("guid") != guid
            or data.get("clock") != _clock()):
        return {}
    logs = data.get("logs")
    out = {}
    for key, entry in (logs.items() if isinstance(logs, dict) else ()):
        gaps = entry_gaps(entry) if isinstance(entry, dict) and isinstance(entry.get("fingerprint"), list) else None
        if gaps is not None:
            out[key] = (entry, gaps)
    return out


def scan_logs(logs, guid, root):
    """{log name: [Gap]} for `logs` (paths), reading only logs that changed since the cache."""
    loaded = load_cache(root, guid)
    cache = {key: entry for key, (entry, _) in loaded.items()}
    out = {}
    for path in logs:
        p = Path(path)
        try:
            st = p.stat()
        except OSError:
            continue
        key, fingerprint = log_key(p), [st.st_size, st.st_mtime_ns, guid]
        entry = cache.get(key)
        if entry and entry.get("fingerprint") == fingerprint:
            out[key] = loaded[key][1]
            continue
        gaps = scan(p, guid)
        after = p.stat()
        if [after.st_size, after.st_mtime_ns] == fingerprint[:2]:
            cache[key] = dict(fingerprint=fingerprint, gaps=[_gap_json(g) for g in gaps])
        out[key] = gaps
    for key, (_, gaps) in loaded.items():     # a log no longer on disk keeps its rows
        out.setdefault(key, gaps)
    state = dict(version=SCAN_VERSION, guid=guid, clock=_clock(), logs=cache)
    history_files.write_json(Path(root) / CACHE, state, json.dumps(state, allow_nan=False) + "\n")
    return out


def rates_for(snaps, at):
    """(total, casting) GetManaRegen mana a second from the snapshot nearest before `at` (epoch), else nearest."""
    usable = []
    for s in snaps:
        rates = fpl_sv.as_list((s.get("stats") or {}).get("GetManaRegen"))
        if s.get("time") and len(rates) >= 2:
            total, casting = map(fpl_sv.saved_num, rates[:2])
            if total is not None and casting is not None and total >= casting >= 0:
                usable.append((s["time"], (total, casting)))
    if not usable:
        return None
    before = [u for u in usable if u[0] <= at]
    return max(before)[1] if before else min(usable, key=lambda u: abs(u[0] - at))[1]


def _q(values, places=0):
    values = sorted(v for v in values if v is not None)
    if not values:
        return "no data"
    if len(values) < 4:
        return f"median {statistics.median(values):.{places}f} (n={len(values)})"
    q1, q2, q3 = statistics.quantiles(values, n=4)
    return f"median {q2:.{places}f}, quartiles {q1:.{places}f} to {q3:.{places}f} (n={len(values)})"


def match(addon, gaps, tolerance=3.0):
    """{id(Gap): AddonGap} pairing each addon record with the log gap whose start (the earlier pull's end) is within
    `tolerance` seconds of the record's pull stop."""
    out = {}
    for a in addon:
        best = min(gaps, key=lambda g: abs(g.end - a.stop), default=None)
        if best is not None and abs(best.end - a.stop) <= tolerance:
            out[id(best)] = a
    return out


def _still_addon(a):
    """Share of the addon's own record standing (moving and standing seconds cover the same interval), or None."""
    if a is None or a.still_s is None or a.moving_s is None or a.still_s + a.moving_s <= 0:
        return None
    return a.still_s / (a.still_s + a.moving_s)


def _regen_fn(gap, rates):
    spends = [c[0] for c in gap.casts if c[2] > 0]
    if not rates:
        return None     # regeneration unknown: no drink rate from this gap
    return lambda t0, t1: regeneration(rates[0], rates[1], t0, t1, gap.last_spend, spends)


def _party_readable(a):
    reads = a.reads or {}
    plain, hidden = reads.get("party_plain"), reads.get("party_hidden")
    return isinstance(plain, (int, float)) and plain > 0 and not (isinstance(hidden, (int, float)) and hidden > 0)


def analyse(gaps, addon, snaps):
    """The cumulative measures over dungeon gaps, as a dict the report and later simulations read."""
    from pipeline import recovery_drinks as rd
    gaps = [g for g in gaps if g.instance and g.hostile == 0]
    paired = match(addon, gaps)
    # First the drinks with a rate of their own, so a drink without one can borrow its spell and level's median.
    measured = []
    for g in gaps:
        a = paired.get(id(g))
        if a is None or a.why == "open" or rd.evidence(a) != "readable":
            continue
        regen = _regen_fn(g, rates_for(snaps, g.end))
        for e in a.episodes:
            if e.member == 0 and e.kind in rd.DRINKS:
                r = rd.episode_rate(a, e, regen, g.gain_times)
                if r is not None:
                    measured.append(r)
    pool = rd.pooled(measured)
    rows = []
    for g in gaps:
        a = paired.get(id(g))
        m = a if a and a.why != "open" else None    # an unfinished record saved no observations
        seen = m if m and rd.evidence(m, g.start) == "readable" else None
        healer = healer_member(m, g.healer) if m and _party_readable(m) else None
        rates = rates_for(snaps, g.end)
        parts = gap_parts(g, rates, m, pool)
        rows.append(dict(log=g.log, zone=g.zone, end=g.end, start=g.start, seconds=g.seconds, parts=parts,
                         healer=healer_rate(g), healer_cast=bool(g.healer), still_log=still_share(g.you),
                         addon=a.pull_id if a else None, casts=len(g.casts),
                         drink_s=drink_seconds(seen.episodes, 0, g.end, g.start) if seen else None,
                         healer_drink_s=drink_seconds(m.episodes, healer, g.end, g.start) if m and healer else None,
                         overlap_s=overlap(m.episodes, 0, healer, g.end, g.start) if m and healer and seen else None,
                         your_drink_to_pull=drink_to_pull(seen.episodes, 0, g.start) if seen else None,
                         healer_drink_to_pull=drink_to_pull(m.episodes, healer, g.start) if m and healer else None,
                         moving_s=m.moving_s if m else None, still_s=m.still_s if m else None,
                         still_addon=_still_addon(m),
                         rate=(rates[0] if rates else None)))
    # Drinking summaries cover the records matched to a dungeon gap; the rest (outdoors, unmatched) are only counted.
    kept = [a for a in addon if any(m is a for m in paired.values())]
    return dict(rows=rows, addon=[asdict(a) for a in kept], addon_other=len(addon) - len(kept),
                drink_rates=[asdict(r) for r in measured])


def report(result):
    rows = result["rows"]
    addon = [AddonGap(**{**a, "episodes": [Episode(**e) for e in a["episodes"]]}) for a in result["addon"]]
    lines = ["# Recovery between pulls", "",
             "Written by pipeline/recovery.py from the combat logs and the addon's gap records. Dungeon gaps only, "
             "without a fight inside. Mana parts add up to the change between your last reading of a pull and your "
             "first of the next; `drinking` needs the addon's record (0.5.155 on), and without it a drink is in "
             "`other`. Missing values are left out of each line, not counted as zero.", ""]
    with_parts = [r for r in rows if r["parts"]]
    lines += ["## Gaps", "",
              f"- Gaps: {len(rows)} in {len({r['log'] for r in rows})} logs; with your mana at both edges: "
              f"{len(with_parts)}; with an addon record: {sum(1 for r in rows if r['addon'] is not None)}.",
              f"- Length (s): {_q([r['seconds'] for r in rows], 1)}.",
              f"- Your mana at the end of a pull (share of maximum): "
              f"{_q([r['parts']['end_share'] * 100 for r in with_parts])}%.",
              f"- Your mana at the start of the next: {_q([r['parts']['open_share'] * 100 for r in with_parts])}%; "
              f"under 30%: {sum(1 for r in with_parts if r['parts']['open_share'] < 0.3)}.", ""]
    uncapped = [r for r in with_parts if not r["parts"]["capped"] and r["seconds"] > 0]
    lines += ["## Your mana in a gap", "",
              f"- Logged gains (Cannibalize, Wisdom, Mana Spring and others) per gap: "
              f"{_q([r['parts']['logged'] for r in with_parts])}.",
              f"- Your casts' costs in the gap (blessings, seals, pre-pull spells): "
              f"{_q([r['parts']['costs'] for r in with_parts])}.",
              f"- Regeneration from GetManaRegen per gap: {_q([r['parts']['regeneration'] for r in with_parts])}.",
              f"- Left unexplained, mana a second over the gap (gaps not ending full): "
              f"{_q([r['parts']['other'] / r['seconds'] for r in uncapped], 1)}.",
              f"- Gaps rising more than {DRINK_EXCESS:.0f} mana a second above the model (a drink or another unlogged "
              f"source, inferred): {sum(1 for r in uncapped if r['parts']['other'] / r['seconds'] > DRINK_EXCESS)} "
              f"of {len(uncapped)}.", ""]
    lines += ["## Drinking and eating (addon)", ""] + drinking_lines(result, addon, with_parts)
    lines += ["## Moving and standing", "",
              f"- Addon, share of a gap standing: "
              f"{_q([r['still_addon'] * 100 for r in rows if r.get('still_addon') is not None])}%.",
              f"- Log positions, share of the time between readings at one place (sparse): "
              f"{_q([r['still_log'] * 100 for r in rows if r['still_log'] is not None])}%.", ""]
    heal = [r["healer"] for r in rows if r["healer"]]
    lines += ["## The healer", "",
              f"- Gaps with the healer's mana at both edges: {len(heal)} of {sum(1 for r in rows if r['healer_cast'])} "
              f"with a healer.",
              f"- Healer mana a second over a gap (not ending full): {_q([h[0] for h in heal if not h[3]], 1)}.",
              f"- Gaps where the healer rose more than {HEALER_DRINK:.0f} mana a second (drinking, inferred; a drink "
              f"through part of a gap can stay under it): {sum(1 for h in heal if h[0] > HEALER_DRINK)} of {len(heal)}.",
              f"- Healer drink seconds the addon saw: {_q([r['healer_drink_s'] for r in rows if r['healer_drink_s']], 1)}.",
              f"- Seconds you and the healer drank at once: {_q([r['overlap_s'] for r in rows if r['overlap_s'] is not None], 1)}.",
              f"- From the healer's drink's end to the pull (s; negative: the pull cut it short): "
              f"{_q([r['healer_drink_to_pull'] for r in rows if r['healer_drink_to_pull'] is not None], 1)}.",
              f"- From your drink's end to the pull (s): "
              f"{_q([r['your_drink_to_pull'] for r in rows if r['your_drink_to_pull'] is not None], 1)}.",
              ""]
    lines += ["## Against the simulation's assumptions", "",
              "- `run_mana.VENDOR_DRINKS`: Moonberry Juice 79.8 mana a second (tooltip total over 30 s; the aura says "
              "83). Measured above when the addon has drinks.",
              "- `mana_strategies` drinks through 20% of each gap at no cost in time; the addon's standing share above "
              "is the measured counterpart, and it is an upper bound on time free to drink.", ""]
    return "\n".join(lines) + "\n"


# Drink 1135 (Moonberry Juice): the spell says 2,394 mana over 30 s (79.8 a second), its aura says 83 a second; 29
# updates of 82.6 would fit both. An unverified hypothesis until finished drinks show their power updates.
TOOLTIP = {1135: (2394 / 30, "Moonberry Juice, 2,394 over 30 s; aura text 83 a second")}


def drinking_lines(result, addon, with_parts):
    """The report's drinking section: what the addon saw, what was measured from the ladder, and what is unknown."""
    lines = []
    other, damaged = result.get("addon_other", 0), result.get("addon_damaged", 0)
    if other:
        lines.append(f"- {other} record{'s' if other != 1 else ''} outside dungeon gaps (outdoors or unmatched to a "
                     "log) left out of these lines.")
    if damaged:
        lines.append(f"- {damaged} damaged record{'s' if damaged != 1 else ''} left out.")
    eps = [e for a in addon for e in a.episodes]
    mine = [e for e in eps if e.member == 0]
    if not addon:
        return lines + ["- No record in a dungeon gap yet: the addon records drinks from 0.5.155 on.", ""]
    if not eps:
        from pipeline import recovery_drinks
        # Per gap where the log has readings, as gap_parts judged it; else per record, without the gap's end.
        seen = (Counter(r["parts"]["drink_evidence"] for r in with_parts if r["addon"] is not None)
                or Counter(recovery_drinks.evidence(a) for a in addon))
        return lines + [f"- No drink or food in the {len(addon)} dungeon gap record{'s' if len(addon) != 1 else ''}: "
                        f"{', '.join(f'{k} {n}' for k, n in sorted(seen.items()))} (in a hidden or incomplete "
                        "record drinks are unknown, not absent).", ""]
    evidence = Counter(r["parts"]["drink_evidence"] for r in with_parts)
    kinds = Counter((e.kind, e.how) for e in mine)
    lines += [f"- What the addon could see of your drinking, per gap with readings: "
              f"{', '.join(f'{k} {n}' for k, n in sorted(evidence.items())) or 'no gap with readings'} (none: auras readable and no drink; "
              "measured: every drink had its own rate; pooled: some borrowed their spell and level's median; "
              "unmeasured: a drink with no rate, its mana left in `other`; hidden: auras unreadable; incomplete: the record "
              "stopped early or hit its episode limit).",
              f"- Your episodes: {len(mine)} ({', '.join(f'{k} {h} {n}' for (k, h), n in sorted(kinds.items()))}).",
              f"- Your drink length (s): {_q([e.seconds for e in mine if e.kind in ('drink', 'both')], 1)}.",
              f"- Eating and drinking at once: "
              f"{sum(1 for a in addon if _together([e for e in a.episodes if e.member == 0]))} gaps.",
              f"- Drinking per gap, estimated from the drinks' rates: "
              f"{_q([r['parts']['drinking'] for r in with_parts if r['parts']['drink_evidence'] in ('measured', 'pooled')])}.",
              "", "Drink rates from the mana ladder (mana a second; the drink's own rate is the total less regeneration "
              "and logged gains; bounds from the times between checks; a drink needs two ladder crossings):", "",
              "| Spell | Level | Drinks | Drink's own, median | Range | Bounds, median | Total, median | Tooltip |",
              "|---|---:|---:|---:|---:|---:|---:|---|"]
    groups: dict = defaultdict(list)
    for r in result.get("drink_rates", []):
        groups[(r["spell"], r["level"])].append(r)
    for (spell, level), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
        own = [r["drink"] for r in rs]
        # A drink without an upper bound counts as unbounded, so the median bound stays open when most are.
        high = statistics.median([math.inf if r["high"] is None else r["high"] for r in rs])
        tip = TOOLTIP.get(spell)
        low = statistics.median([r["low"] for r in rs])
        bounds = f"{low:.1f} to {high:.1f}" if math.isfinite(high) else f"{low:.1f} or more"
        lines.append(f"| {spell} | {level if level is not None else '?'} | {len(rs)} | {statistics.median(own):.1f} | "
                     f"{min(own):.1f} to {max(own):.1f} | {bounds} | {statistics.median([r['total'] for r in rs]):.1f} "
                     f"| {f'{tip[0]:.1f} ({tip[1]})' if tip else ''} |")
    if not groups:
        lines.append("| no drink with two crossings yet | | | | | | | |")
    finished = [e for a in addon for e in a.episodes if e.member == 0 and e.kind in ("drink", "both")
                and e.how == "finished"]
    updates = [_power_updates(addon, e) for e in finished]
    lines += ["", "Power updates are any change of your mana the client reported while a drink was on you; they are "
              "not necessarily drink ticks.", "",
              f"- Power updates in a drink that ran its length: {_q([u for u in updates if u is not None])} "
              f"(29 for Drink 1135 would fit its 83-a-second aura text; unverified).",
              f"- First power update after a drink began (s): {_q(_first_ticks(addon), 2)}.",
              f"- Seconds between power updates while drinking: {_q(_tick_gaps(addon), 2)}.", ""]
    return lines


def _power_updates(addon, episode):
    for a in addon:
        if episode in a.episodes:
            return sum(1 for t in a.ticks if episode.start <= t <= episode.stop)
    return None


def _together(episodes):
    """Whether one gap's episodes hold eating and drinking at once (a combined item, or a drink and a food that
    overlap)."""
    drinks = [e for e in episodes if e.kind in ("drink", "both")]
    food = [e for e in episodes if e.kind in ("food", "both")]
    return any(d.kind == "both" or any(f.start < d.stop and d.start < f.stop and f is not d for f in food)
               for d in drinks)


def _first_ticks(addon):
    out = []
    for a in addon:
        for e in a.episodes:
            if e.member == 0 and e.kind in ("drink", "both"):
                after = [t for t in a.ticks if e.start <= t <= e.stop]
                if after:
                    out.append(after[0] - e.start)
    return out


def _tick_gaps(addon):
    out = []
    for a in addon:
        for e in a.episodes:
            if e.member == 0 and e.kind in ("drink", "both"):
                ts = [t for t in a.ticks if e.start <= t <= e.stop]
                out += [b - c for c, b in zip(ts, ts[1:])]
    return out


def refresh(consts, db, root=ROOT, snaps=None, sv=None):
    """Scan the logs that changed, add the save's records to the archive beside the save copy sv (recovery_archive),
    and write recovery.json and recovery.md under root from the logs and every archived record; returns the
    analysis."""
    from pipeline import fpl_logs, recovery_archive
    guid = consts["character"]["guid"]
    logs = fpl_logs.find_logs(consts, None, 0, 4102444800)
    gaps = [g for rows in scan_logs(logs, guid, root).values() for g in rows]
    snaps = snaps if snaps is not None else fpl_sv.snapshots(db)
    if sv:
        recovery_archive.update(sv, db)
    records, damaged = addon_records(recovery_archive.pulls(sv, db), guid)
    result = analyse(gaps, records, snaps)
    result["addon_damaged"] = damaged
    write_atomic(Path(root) / "recovery.json", json.dumps(result, allow_nan=False, default=str) + "\n")
    write_atomic(Path(root) / "recovery.md", report(result))
    return result


def refresh_line(consts, db, root=ROOT, snaps=None, sv=None):
    """refresh() for the background refresh: the line its log shows, also when the scan fails."""
    # No advice or table reads this report, so no failure of it may stop the refresh that builds them.
    try:
        return f"Updated recovery.md from {len(refresh(consts, db, root, snaps, sv)['rows'])} dungeon gaps."
    except Exception as exc:
        return f"Could not update the recovery report. {type(exc).__name__}: {exc}"
