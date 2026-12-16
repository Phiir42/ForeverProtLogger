"""Healing the character receives in recorded pulls: from the group's healer, from other players and from
the character's own effects, with the healer's mana.

Run once per combat log to write that log's rows (--log, --out), then once over the row files for the
report (--report). A row is one pull of combatlog_pulls.Parser with the heals that land on the character
from its start to the next pull or AFTER_S seconds after its end, whichever is first; healing after the
last hostile exchange is what the pull cost the healer to restore.

Log facts used here, read from the logs of 7 November to 13 December 2026: the advanced block of
SPELL_HEAL and SPELL_PERIODIC_HEAL describes the target (its health is after the heal), the block of
SPELL_CAST_SUCCESS describes the caster (its mana is after the cast, field 13 the cost), and a heal's
suffix is amount, base amount, overheal, absorbed, critical. A melee swing's SWING_DAMAGE block describes the
attacker; the character's health is read here at spell damage and heals and is carried between readings by the
logged damage and healing (health_at). (The swing's second line, SWING_DAMAGE_LANDED, carries the character's
block, which rotation_observations reads: there the health after every landed swing is known.) A party member's unit flags carry 0x2 and a raid member's 0x4.
"""
import argparse
import bisect
import heapq
import json
import math
import random
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import count
from pathlib import Path
from statistics import mean, median

import _paths  # noqa: F401
import combatlog_pulls
import combatlog_lines
import pull_sim as ps

# Seconds after a pull's last exchange in which heals still count toward it. A judgement: one Renew's 15 s of
# ticks, which also covers a top-off heal cast after the fight.
AFTER_S = 15.0
HEAL_EVENTS = ("SPELL_HEAL", "SPELL_PERIODIC_HEAL")
F_PARTY, F_RAID = 0x2, 0x4
BANDS = ((1, 1, "1 attacker"), (2, 4, "2-4 attackers"), (5, 99, "5+ attackers"))
# Deficit bins (share of maximum health missing just before a heal from the healer lands).
DEFICIT_BINS = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 1.01)
QUANTILES = 21        # points of each fitted distribution (every 5%)
# A heal is matched to its caster's last start of the same spell at most this long before it lands. Heal casts
# measured 2.2 to 2.9 s (10th to 90th percentile of 1,371 Heals), Greater Heal 2.5 s.
CAST_MATCH_S = 4.5
# Logs before this date fit the healer; the later ones check it (held out by date, which also holds out the
# character's higher levels and two of the three healers seen in December).
SPLIT = "2026-12-01"
RUNS = 200
# hot_chance comes from the newest HOT_RECENT pulls with the healer. The same priest healed nearly every pull, and
# her heals over time per pull rose from 0.74 (588 pulls before 1 December) to 1.06 (247 pulls, 1 to 13 December)
# and 1.23 (77 pulls, Maraudon). Predicting each of four later runs from the pulls before it, the newest 160 pulls
# came closest (mean error 0.45 heals over time per pull, against 0.53 from all earlier pulls and 0.47 to 0.62
# from the newest 80, 120, 240 or 320; docs/parser-validation.md, "The healer's Renew rate").
HOT_RECENT = 160
# Heals that land on the next hit you take instead of after a cast the healer decides on (Healer.mend). They are
# left out of the direct heals' sizes and thresholds and fitted on their own (mending_samples).
MENDING = frozenset({"Prayer of Mending"})

# The healer fitted on every pull with a healer in the logs of 7 November to 13 December 2026 (1,531 pulls,
# 848 with a healer; 2,427 direct heals, 2,236 matched to their cast start, 699 heals over time; nearly all from
# priests). Fitted with LOOKBACK and THRESHOLD by `--report ... --validate`; validation in
# docs/parser-validation.md, "Healing received from the group". Shares are of the character's maximum health
# and of the healer's mana pool. hot_chance is fitted on the newest HOT_RECENT pulls of the logs of 7 November to
# 15 December 2026 (docs/parser-validation.md, "The healer's Renew rate").
GROUP_HEALER = ps.Healer(
    start_deficit=(0.0, 0.135, 0.2072, 0.2447, 0.2665, 0.2869, 0.3097, 0.3279, 0.3445, 0.3609, 0.3757, 0.3941,
                   0.413, 0.4313, 0.4527, 0.4748, 0.502, 0.5334, 0.5852, 0.6664, 0.9947),
    size=(0.033, 0.0447, 0.08, 0.1211, 0.1831, 0.2114, 0.239, 0.2587, 0.272, 0.2799, 0.286, 0.295, 0.3062, 0.3214,
          0.3298, 0.3404, 0.354, 0.3702, 0.3909, 0.4281, 0.6916),
    cast=2.505, lookback=3.0,
    hot_deficit=(0.0, 0.038, 0.0741, 0.0952, 0.1107, 0.1228, 0.1372, 0.1504, 0.1572, 0.1683, 0.1825, 0.1909,
                 0.1984, 0.2075, 0.2189, 0.2318, 0.2435, 0.2587, 0.2814, 0.3379, 0.7802),
    hot=0.145, hot_chance=0.682, heal_mana=0.1032, hot_mana=0.0614,
    # Prayer of Mending, fitted on the 47 pulls with the healer after its first use (164 heals on you, Maraudon,
    # 14 to 15 December 2026; fit with mending_samples and fit_mend_wait). Held out on alternate pulls of those, the
    # lowest health replayed with it came within 1.4 and 0.0 points of the log, against 6.3 and 5.1 points low
    # without it (docs/parser-validation.md, "First visits at level and the healer's Prayer of Mending").
    mend=0.0585,
    mend_first=(0.0, 0.0, 0.0, 0.027, 0.027, 0.029, 0.037, 0.045, 0.054, 2.173, 2.457, 4.728, 6.365, 7.037, 9.576,
                10.226, 12.855, 18.714, 24.025, 34.067, 40.747),
    mend_gap=(0.097, 0.931, 1.294, 1.598, 2.133, 2.364, 2.964, 4.035, 4.386, 4.839, 5.66, 6.167, 6.745, 7.677,
              8.573, 10.131, 10.993, 12.149, 13.316, 17.817, 30.242))
# Between the end of the last pull without the healer's Prayer of Mending (00:18:11) and the start of the first one
# with it (00:18:33), Maraudon; 32 of the run's 79 pulls with the healer came before it. Replays of earlier pulls
# use the healer without it (healer_on).
MENDING_SINCE = "2026-12-15T00:18:20"


# GROUP_HEALER.hot_chance is fitted on the newest HOT_RECENT pulls, which begin at HOT_SINCE. On the 752 pulls
# before them the same fit gives EARLIER_HOT_CHANCE; replays of those pulls use it.
HOT_SINCE = "2026-12-06T23:59:54"
EARLIER_HOT_CHANCE = 0.393


def healer_on(start):
    """GROUP_HEALER as it was at the pull starting at `start` (ISO local time): without Prayer of Mending before
    MENDING_SINCE, and with EARLIER_HOT_CHANCE before HOT_SINCE."""
    start = start or ""
    healer = GROUP_HEALER if start >= MENDING_SINCE else replace(GROUP_HEALER, mend=0.0)
    return healer if start >= HOT_SINCE else replace(healer, hot_chance=EARLIER_HOT_CHANCE)
# How the healer's threshold is fitted (Healer). Compared on the pulls before SPLIT, fitted and replayed there
# (docs/parser-validation.md): thresholds from the missing health when heals land, with the damage of the last
# 3 s projected over the cast, matched the log's lowest health, healing and healer mana best. A judgement among
# the lookbacks tried (0 to 12 s).
LOOKBACK = 3.0
THRESHOLD = "land"


def _flags(text):
    return combatlog_lines.flag(text) or 0


def _heal_fields(sfx):
    """(amount, overheal, absorbed, critical) from a heal suffix. amount includes the overheal."""
    g = lambda i: sfx[i] if i < len(sfx) else "nil"
    return combatlog_lines.log_num(g(0)), combatlog_lines.log_num(g(2)), combatlog_lines.log_num(g(3)), g(4) == "1"


def scan(path, consts):
    """Pulls and heal records of one log, as JSON-ready rows."""
    pulls = combatlog_pulls.Parser(consts).run(path)
    me = consts["character"]["guid"]
    heals, hits, casts, given, cast_starts = [], [], [], [], []
    hp = None
    stats = {"events": Counter(), "unexpected_layout": Counter(), "bad_lines": 0}
    for e in combatlog_lines.iter_events(path, stats):
        ev = e.ev
        if e.adv and e.adv[combatlog_lines.A_GUID] == me:
            hp = (combatlog_lines.log_num(e.adv[combatlog_lines.A_HP]), combatlog_lines.log_num(e.adv[combatlog_lines.A_HPMAX]))
        if ev in HEAL_EVENTS:
            amount, over, absorbed, crit = _heal_fields(e.sfx)
            if e.dst == me:
                kind = ("self" if e.src == me else "party" if e.src.startswith("Player-")
                        and _flags(e.src_flags) & (F_PARTY | F_RAID) else
                        "player" if e.src.startswith("Player-") else "npc")
                after = hp if e.adv and e.adv[combatlog_lines.A_GUID] == me else None
                heals.append(dict(t=round(e.t, 3), src=e.src, kind=kind, spell=e.spell_name,
                                  periodic=ev == "SPELL_PERIODIC_HEAL", amount=amount, over=over,
                                  absorbed=absorbed, crit=crit, hp=after[0] if after else None,
                                  hp_max=after[1] if after else None))
            elif e.src.startswith("Player-") and e.src != me:
                given.append((round(e.t, 3), e.src, amount, over))
        elif ev in combatlog_lines.DAMAGE_EVENTS and e.dst == me:
            f = combatlog_lines.damage_fields(e.sfx)
            hits.append((round(e.t, 3), f["amount"], hp[0] if hp and e.adv and e.adv[combatlog_lines.A_GUID] == me else None))
        elif ev == "SPELL_CAST_SUCCESS" and e.src.startswith("Player-") and e.src != me and e.adv \
                and e.adv[combatlog_lines.A_GUID] == e.src and e.adv[combatlog_lines.A_PTYPE] == "0":
            casts.append((round(e.t, 3), e.src, e.spell_name, combatlog_lines.log_num(e.adv[combatlog_lines.A_COST]),
                          combatlog_lines.log_num(e.adv[combatlog_lines.A_POW]), combatlog_lines.log_num(e.adv[combatlog_lines.A_POWMAX]), e.dst == me))
        elif ev == "SPELL_CAST_START" and e.src.startswith("Player-") and e.src != me:
            # A cast start names no target; a heal on the character is matched to its caster's last start.
            cast_starts.append((round(e.t, 3), e.src, e.spell_name))
    rows = []
    opens = [p["t_start"] for p in pulls] + [math.inf]
    for n, p in enumerate(pulls):
        lo, end = p["t_start"], p["t_end"]
        hi = min(opens[n + 1], end + AFTER_S)
        inside = lambda t: lo <= t < hi
        rows.append(dict(
            log=Path(path).name, index=p["index"], zone=p["zone"], start=p["start"], duration=p["duration_s"],
            n_attackers=p["n_attackers"], hp_max=p["health"]["max"], hp_start=p["health"]["start"],
            hp_min=p["health"]["min"], end=round(end - lo, 3), window=round(hi - lo, 3),
            levels=[a.get("level") for a in p["attackers"].values()],
            heals=[dict(h, t=round(h["t"] - lo, 3)) for h in heals if inside(h["t"])],
            hits=[(round(t - lo, 3), a, h) for t, a, h in hits if inside(t)],
            casts=[(round(t - lo, 3), *rest) for t, *rest in casts if inside(t)],
            given=[(round(t - lo, 3), *rest) for t, *rest in given if inside(t)],
            starts=[(round(t - lo, 3), *rest) for t, *rest in cast_starts if lo - 10 <= t < hi]))
    return rows


def healer_of(row):
    """The party member who healed the character most in the pull, or None."""
    by = Counter()
    for h in row["heals"]:
        if h["kind"] == "party":
            by[h["src"]] += h["amount"] - h["over"]
    return by.most_common(1)[0][0] if by else None


def band(n):
    return next(label for lo, hi, label in BANDS if lo <= max(1, n) <= hi)


def pull_summary(row):
    """One pull's damage taken, healing by source, healer mana and timing."""
    healer = healer_of(row)
    taken = sum(a for _, a, _ in row["hits"])
    taken_fight = sum(a for t, a, _ in row["hits"] if t <= row["end"])
    eff = Counter()
    raw = Counter()
    for h in row["heals"]:
        src = "healer" if healer and h["src"] == healer else h["kind"]
        key = (src, h["spell"])
        eff[key] += h["amount"] - h["over"]
        raw[key] += h["amount"]
    out = dict(log=row["log"], zone=row["zone"], start=row["start"], band=band(row["n_attackers"]),
               duration=row["duration"], hp_max=row["hp_max"], hp_min=row["hp_min"], taken=taken,
               taken_fight=taken_fight, healer=healer, eff={f"{a}|{b}": v for (a, b), v in eff.items()},
               raw={f"{a}|{b}": v for (a, b), v in raw.items()})
    if healer:
        mine = [h for h in row["heals"] if h["src"] == healer]
        spent = sum(c[3] for c in row["casts"] if c[1] == healer)
        given = sum(g[2] - g[3] for g in row["given"] if g[1] == healer)
        mana = [(c[0], c[4], c[5]) for c in row["casts"] if c[1] == healer]
        first_hit = next((t for t, a, _ in row["hits"] if a > 0), None)
        first_heal = next((h["t"] for h in mine), None)
        out.update(healer_spent=spent, healer_on_me=sum(h["amount"] - h["over"] for h in mine),
                   healer_on_me_raw=sum(h["amount"] for h in mine), healer_on_others=given,
                   healer_in_fight=sum(h["amount"] - h["over"] for h in mine if h["t"] <= row["end"]),
                   healer_mana_first=mana[0][1:] if mana else None, healer_mana_last=mana[-1][1:] if mana else None,
                   reaction=(first_heal - first_hit) if first_hit is not None and first_heal is not None else None)
        # Health missing just before each direct heal from the healer.
        out["deficits"] = [round((h["hp_max"] - (h["hp"] - (h["amount"] - h["over"]))) / h["hp_max"], 4)
                           for h in mine if not h["periodic"] and h["hp"] is not None and h["hp_max"]]
        out["heal_spells"] = Counter(h["spell"] for h in mine if not h["periodic"])
    return out


def health_at(row):
    """A function of the second giving the character's health: the last reading from an advanced block, less the
    damage and plus the effective healing logged since it (most swings carry no reading of the character)."""
    readings = sorted([(t, h) for t, _, h in row["hits"] if h is not None]
                      + [(h["t"], h["hp"]) for h in row["heals"] if h["hp"] is not None])
    changes = sorted([(t, -a) for t, a, _ in row["hits"] if a > 0]
                     + [(h["t"], h["amount"] - h["over"]) for h in row["heals"]])
    times, values = [r[0] for r in readings], [r[1] for r in readings]
    change_times = [c[0] for c in changes]
    hp_max = row["hp_max"]

    def at(t):
        i = bisect.bisect_right(times, t) - 1
        base, since = (values[i], times[i]) if i >= 0 else (row["hp_start"] or hp_max, -math.inf)
        lo, hi = bisect.bisect_right(change_times, since), bisect.bisect_right(change_times, t)
        return max(0.0, min(hp_max, base + sum(c[1] for c in changes[lo:hi])))
    return at


def _readings(row):
    """(seconds, health) read after damage taken and after heals from anyone but the healer. A melee swing's
    advanced block describes the attacker, so most swings carry no reading; the replay reads its own health at
    these same moments, so both lowest-health values come from the same samples."""
    who = healer_of(row)
    return sorted([(t, h) for t, _, h in row["hits"] if h is not None]
                  + [(x["t"], x["hp"]) for x in row["heals"] if x["src"] != who and x["hp"] is not None])


def _quantiles(values, n=QUANTILES):
    v = sorted(values)
    return tuple(round(v[round(k * (len(v) - 1) / (n - 1))], 4) for k in range(n)) if v else ()


def healer_samples(rows, lookback=0.0, cast=2.5):
    """The healer's decisions on the character in the rows: the share expected missing at each cast start of a
    direct heal (pull_sim.HealerState.expected with this lookback and cast time), the share missing at each heal
    over time, heal sizes, cast times and mana shares."""
    out = defaultdict(list)
    for row in rows:
        healer = healer_of(row)
        if not healer or not row["hp_max"]:
            continue
        hp_max = row["hp_max"]
        health = health_at(row)
        hits = [(t, a) for t, a, _ in row["hits"] if a > 0]

        def missing(t):
            # Just before t: a decision at t does not see an event logged at the same moment.
            return 1 - health(t - 1e-6) / hp_max
        mine = [h for h in row["heals"] if h["src"] == healer and h["spell"] not in MENDING]
        periodic = {h["spell"] for h in mine if h["periodic"]}
        starts = [s for s in row["starts"] if s[1] == healer]
        for h in mine:
            if h["periodic"]:
                continue
            out["size"].append(h["amount"] / hp_max)
            if h["hp"] is not None:
                # Health missing just before the heal: the advanced block's health is after it.
                out["land_deficit"].append(1 - (h["hp"] - (h["amount"] - h["over"])) / hp_max)
            begun = [s[0] for s in starts if s[2] == h["spell"] and 0 < h["t"] - s[0] <= CAST_MATCH_S]
            if begun:
                t0 = begun[-1]
                out["cast"].append(h["t"] - t0)
                recent = sum(a for t, a in hits if t0 - lookback <= t <= t0) if lookback > 0 else 0.0
                out["start_deficit"].append(missing(t0) + (recent / lookback * cast / hp_max if lookback > 0 else 0))
        ticks = [h for h in mine if h["periodic"]]
        for c in row["casts"]:
            if c[1] != healer or not c[6] or not c[5]:
                continue
            if c[2] in periodic:
                out["hot_deficit"].append(missing(c[0]))
                total = sum(h["amount"] for h in ticks if h["spell"] == c[2]
                            and c[0] < h["t"] <= c[0] + ps.HOT_TICKS * ps.HOT_EVERY + 0.5)
                out["hot"].append(total / hp_max)
                out["hot_mana"].append(c[3] / c[5])
            else:
                out["heal_mana"].append(c[3] / c[5])
    return out


def mending_rows(rows):
    """The pulls healed by a healer at or after its first Prayer of Mending on the character. Maraudon, 14 December
    2026: 6 heals in the first 38 pulls with the healer, 158 in the other 39 (the spell was learned during the run)."""
    first = {}
    for r in rows:
        healer = healer_of(r)
        if any(h["spell"] in MENDING and h["src"] == healer for h in r["heals"]):
            first[healer] = min(first.get(healer, r["start"]), r["start"])
    return [r for r in rows if healer_of(r) in first and r["start"] >= first[healer_of(r)]]


def mending_samples(rows):
    """Prayer of Mending on the character (Healer.mend) in the pulls from the healer's first use of it on (mending_rows):
    heal sizes as shares of maximum health, seconds from the first hit to the first heal and from each heal to the
    next. A pull in which no
    charge healed you counts its last hit as the first heal's time, and the time from a pull's last heal to its last
    hit counts as a gap: both are shorter than the true wait, so fit() stretches both by fit_mend_wait."""
    out = defaultdict(list)
    for row in mending_rows(rows):
        healer = healer_of(row)
        hits = [t for t, a, _ in row["hits"] if a > 0]
        if not row["hp_max"] or not hits:
            continue
        heals = [h for h in row["heals"] if h["src"] == healer and h["spell"] in MENDING and h["t"] <= hits[-1] + 1]
        out["size"].extend(h["amount"] / row["hp_max"] for h in heals)
        out["first"].append(max(0.0, (heals[0]["t"] if heals else hits[-1]) - hits[0]))
        times = [h["t"] for h in heals]
        out["gap"].extend(b - a for a, b in zip(times, times[1:]))
        if heals and hits[-1] > times[-1]:
            out["gap"].append(hits[-1] - times[-1])
    return out


def fit_mend_wait(rows, healer, runs=40):
    """healer with mend_first and mend_gap multiplied by the factor at which the replayed pulls get as many Prayer
    of Mending heals as the log, by bisection on 1 to 4 (the count falls as the factor grows)."""
    target = sum(logged(r)["mends"] for r in rows if healer_of(r) and r["hp_max"] and r["hits"])

    def stretched(k):
        return replace(healer, mend_first=tuple(round(x * k, 3) for x in healer.mend_first),
                       mend_gap=tuple(round(x * k, 3) for x in healer.mend_gap))
    lo, hi = 1.0, 4.0
    for _ in range(8):
        mid = (lo + hi) / 2
        got = sum(mean(x["mends"] for x in c["sim"]) for c in validate(rows, stretched(mid), runs))
        lo, hi = (mid, hi) if got > target else (lo, mid)
    return stretched(round((lo + hi) / 2, 3))


def fit_hot_chance(rows, healer, runs=40, mend_since=None):
    """The hot_chance at which the replayed pulls cast as many heals over time on the character as the log, by
    bisection (the count rises with the chance). Pulls before mend_since replay without Prayer of Mending."""
    target = sum(logged(r)["hots"] for r in rows if healer_of(r) and r["hp_max"] and r["hits"])
    lo, hi = 0.0, 1.0
    for _ in range(8):
        mid = (lo + hi) / 2
        got = sum(mean(x["hots"] for x in c["sim"])
                  for c in validate(rows, replace(healer, hot_chance=mid), runs, mend_since))
        lo, hi = (mid, hi) if got < target else (lo, mid)
    return round((lo + hi) / 2, 3)


def recent_rows(rows, n=HOT_RECENT):
    """The newest n pulls with a healer, by start time (where fit() takes hot_chance from)."""
    healed = sorted((r for r in rows if healer_of(r) and r["hp_max"] and r["hits"]), key=lambda r: r["start"])
    return healed[-n:]


def fit(rows, lookback=LOOKBACK, threshold=THRESHOLD):
    """A pull_sim.Healer from the healer's decisions in the rows, with the sample sizes. threshold "start" takes
    the healer's threshold from the share expected missing at its cast starts, "land" from the share missing
    when its heals land. hot_chance is set so that the replayed pulls cast as many heals over time as the log."""
    cast = median(healer_samples(rows)["cast"] or [2.5])
    s = healer_samples(rows, lookback, cast)
    key = "start_deficit" if threshold == "start" else "land_deficit"
    healer = ps.Healer(start_deficit=tuple(max(0.0, x) for x in _quantiles(s[key])),
                       size=_quantiles(s["size"]), cast=round(cast, 3), lookback=lookback,
                       hot_deficit=tuple(max(0.0, x) for x in _quantiles(s["hot_deficit"])),
                       hot=round(median(s["hot"]), 4) if s["hot"] else 0.0,
                       heal_mana=round(median(s["heal_mana"]), 4) if s["heal_mana"] else 0.0,
                       hot_mana=round(median(s["hot_mana"]), 4) if s["hot_mana"] else 0.0)
    m = mending_samples(rows)
    if m["size"]:
        healer = fit_mend_wait(mending_rows(rows),
                               replace(healer, mend=round(median(m["size"]), 4), mend_first=_quantiles(m["first"]),
                                       mend_gap=_quantiles(m["gap"])))
    sizes = dict({k: len(v) for k, v in s.items()}, mend=len(m["size"]))
    if healer.hot > 0:
        recent = recent_rows(rows)
        newest = {id(r) for r in recent}
        since = min((r["start"] for r in mending_rows(rows)), default=None)
        sizes.update(hot_since=recent[0]["start"] if recent else None,
                     earlier_hot_chance=fit_hot_chance([r for r in rows if id(r) not in newest], healer,
                                                       mend_since=since))
        healer = replace(healer, hot_chance=fit_hot_chance(recent, healer, mend_since=since))
    return healer, sizes


def logged(row):
    """The log's values for one pull with a healer: healing on you from the healer (overheal included and
    left out), lowest health share, and the healer's mana on casts at you as a share of its pool."""
    healer = healer_of(row)
    hp_max = row["hp_max"]
    mine = [h for h in row["heals"] if h["src"] == healer]
    low = min([row["hp_start"] or hp_max] + [h for _, h in _readings(row)])
    health = health_at(row)
    true_low = min([row["hp_start"] or hp_max] + [health(t) for t, a, _ in row["hits"] if a > 0])
    at_me = [c for c in row["casts"] if c[1] == healer and c[6] and c[5] and c[2] not in MENDING]
    periodic = {h["spell"] for h in mine if h["periodic"]}
    return dict(mends=sum(1 for h in mine if h["spell"] in MENDING), raw=sum(h["amount"] for h in mine), healed=sum(h["amount"] - h["over"] for h in mine),
                low=low / hp_max, true_low=true_low / hp_max, mana=sum(c[3] / c[5] for c in at_me),
                heals=sum(1 for c in at_me if c[2] not in periodic), hots=sum(1 for c in at_me if c[2] in periodic))


def replay(row, healer, runs=RUNS, seed=0):
    """The recorded damage and the heals from anyone but the healer, with the healer modeled: per run the
    healing on you from the healer (overheal included and left out), lowest health share, the healer's mana share
    and whether health reached 0."""
    hp_max = row["hp_max"]
    who = healer_of(row)
    outside = [(h["t"], h["amount"], h["hp"] is not None) for h in row["heals"] if h["src"] != who]
    timeline = sorted([(t, 0, -a, h is not None) for t, a, h in row["hits"] if a > 0]
                      + [(t, 1, a, read) for t, a, read in outside])
    out = []
    for k in range(runs):
        state = ps.HealerState(healer, hp_max, random.Random(seed + k))
        health = min(hp_max, row["hp_start"] or hp_max)
        low, raw, healed, died = health, 0.0, 0.0, False
        true_low = health
        queue, order = [], count()
        n = 0
        events = [(t, k, amount, None, read) for t, k, amount, read in timeline]
        while n < len(events) or queue:
            if queue and (n >= len(events) or queue[0][0] <= events[n][0]):
                t, _, kind, amount = heapq.heappop(queue)
                read = False
            else:
                t, _, amount, kind, read = events[n]
                n += 1
            if t > row["window"]:
                break
            if kind == "free":
                pass
            elif amount < 0:
                health += amount
                true_low = min(true_low, health)
                died = died or health <= 0
                state.took(t, -amount)
            else:
                gain = min(amount, hp_max - health)
                if kind is not None:
                    raw += amount
                    healed += gain
                health += gain
            if read:
                low = min(low, health)
            for at, what, size in state.act(t, health):
                heapq.heappush(queue, (at, next(order), what, size))
        out.append(dict(raw=raw, healed=healed, low=low / hp_max, true_low=true_low / hp_max, mana=state.mana,
                        died=died, heals=state.casts["heal"], hots=state.casts["hot"], mends=state.mends))
    return out


def validate(rows, healer, runs=RUNS, mend_since=None):
    """Per pull with a healer: the log's values and the replay's runs. Pulls that start before mend_since replay
    the healer without Prayer of Mending."""
    checked = []
    for n, row in enumerate(rows):
        if not healer_of(row) or not row["hp_max"] or not row["hits"]:
            continue
        h = replace(healer, mend=0.0) if mend_since and row["start"] < mend_since else healer
        checked.append(dict(band=band(row["n_attackers"]), log=logged(row), sim=replay(row, h, runs, n * runs),
                            name=row["log"], start=row["start"]))
    return checked


def validation_table(checked):
    """Markdown: per band, the log's total against the replay's mean, the mean absolute error per pull, and how
    often the log's value falls inside the middle 80% of the runs (80% when the model's spread is right)."""
    lines = ["| Pulls | Measure | Log | Model | Mean abs. error per pull | Log inside middle 80% |",
             "|---|---|---:|---:|---:|---:|"]
    for label in [b[2] for b in BANDS] + ["all"]:
        group = [c for c in checked if label in ("all", c["band"])]
        if not group:
            continue
        for key, name, scale in (("healed", "Healing on you, overheal left out", 1), ("raw", "Healing on you", 1),
                                 ("low", "Lowest health read, % of maximum", 100),
                                 ("true_low", "Lowest health after any hit, % of maximum", 100),
                                 ("mana", "Healer mana, % of pool", 100), ("heals", "Direct heals cast", 1),
                                 ("hots", "Heals over time cast", 1), ("mends", "Prayer of Mending heals", 1)):
            log = [c["log"][key] for c in group]
            sim = [mean(r[key] for r in c["sim"]) for c in group]
            inside = 0
            for c in group:
                v = sorted(r[key] for r in c["sim"])
                lo, hi = v[len(v) // 10], v[(9 * len(v)) // 10]
                inside += lo <= c["log"][key] <= hi
            if scale == 1:
                tot = f"{sum(log):,.0f} | {sum(sim):,.0f}"
            else:
                tot = f"{scale * mean(log):.1f} | {scale * mean(sim):.1f}"
            mae = scale * mean(abs(a - b) for a, b in zip(log, sim))
            lines.append(f"| {label} ({len(group)}) | {name} | {tot} | {mae:,.1f} | {inside / len(group):.0%} |")
    died = sum(mean(r["died"] for r in c["sim"]) for c in checked)
    lines += ["", f"Replayed pulls in which health reached 0: {died:.1f} expected over {len(checked)} pulls."]
    return "\n".join(lines)


def _pct(a, b):
    return f"{100 * a / b:.1f}%" if b else "n/a"


def report(rows):
    """Markdown tables of the measurements over every row."""
    pulls = [pull_summary(r) for r in rows if r["hits"] or r["heals"]]
    grouped = [p for p in pulls if p["healer"]]
    lines = [f"Pulls with damage or healing: {len(pulls)}. Pulls in which a party member healed the character: "
             f"{len(grouped)} in {len({p['log'] for p in grouped})} logs.", ""]

    # Healing by source and spell.
    eff, raw = Counter(), Counter()
    for p in pulls:
        eff.update(p["eff"])
        raw.update(p["raw"])
    lines += ["| Source | Spell | Effective | Overheal |", "|---|---|---:|---:|"]
    for key, v in eff.most_common():
        if v < 500:
            continue
        src, spell = key.split("|", 1)
        lines.append(f"| {src} | {spell} | {v:,.0f} | {_pct(raw[key] - v, raw[key])} |")
    lines.append("")

    # Healer pulls by band: damage taken, healing returned, healer mana.
    lines += ["| Pulls with a healer | Pulls | Damage taken | Healer on you | in the fight | Other healing "
              "| Healer mana, all casts | Healing on you per mana | Healer's share on you |",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for _, _, label in BANDS:
        ps_ = [p for p in grouped if p["band"] == label]
        if not ps_:
            continue
        taken = sum(p["taken"] for p in ps_)
        on_me = sum(p["healer_on_me"] for p in ps_)
        fight = sum(p["healer_in_fight"] for p in ps_)
        other = sum(v for p in ps_ for k, v in p["eff"].items() if not k.startswith("healer|"))
        spent = sum(p["healer_spent"] for p in ps_)
        others = sum(p["healer_on_others"] for p in ps_)
        lines.append(f"| {label} | {len(ps_)} | {taken:,.0f} | {on_me:,.0f} ({_pct(on_me, taken)}) | "
                     f"{_pct(fight, taken)} | {other:,.0f} ({_pct(other, taken)}) | {spent:,.0f} | "
                     f"{on_me / spent if spent else 0:.2f} | {_pct(on_me, on_me + others)} |")
    lines.append("")

    # When the healer heals: health missing before each direct heal.
    deficits = [d for p in grouped for d in p["deficits"]]
    if deficits:
        lines += [f"Health missing just before a direct heal from the healer ({len(deficits)} heals, median "
                  f"{median(deficits):.1%}):", "", "| Missing | Heals |", "|---|---:|"]
        for lo, hi in zip(DEFICIT_BINS, DEFICIT_BINS[1:]):
            n = sum(1 for d in deficits if lo <= d < hi)
            lines.append(f"| {lo:.0%} to {min(hi, 1):.0%} | {n} |")
        lines.append("")
    reactions = [p["reaction"] for p in grouped if p["reaction"] is not None]
    if reactions:
        lines += [f"Seconds from the first damage taken to the healer's first heal on you: median "
                  f"{median(reactions):.1f}, mean {mean(reactions):.1f} over {len(reactions)} pulls.", ""]

    # Lowest health by band with and without a healer.
    lines += ["| Lowest health in the pull | Pulls | Median | 10th percentile | Under 30% |",
              "|---|---:|---:|---:|---:|"]
    for healer in (True, False):
        for _, _, label in BANDS:
            ps_ = [p for p in pulls if bool(p["healer"]) == healer and p["band"] == label
                   and p["hp_min"] is not None and p["hp_max"]]
            if not ps_:
                continue
            low = sorted(p["hp_min"] / p["hp_max"] for p in ps_)
            lines.append(f"| {label}, {'healer' if healer else 'no healer'} | {len(low)} | {median(low):.0%} | "
                         f"{low[len(low) // 10]:.0%} | {sum(1 for x in low if x < 0.3)} |")
    lines.append("")
    return "\n".join(lines), pulls


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--log", help="one combat log to scan")
    ap.add_argument("--out", help="JSON file for the scanned log's rows")
    ap.add_argument("--report", nargs="+", help="row files to summarize")
    ap.add_argument("--summary-json", help="with --report, also write the per-pull summaries here")
    ap.add_argument("--validate", action="store_true",
                    help=f"with --report, fit the healer on logs before {SPLIT} and replay the later pulls")
    ap.add_argument("--lookback", type=float, default=LOOKBACK, help="seconds of damage the healer looks back on")
    ap.add_argument("--threshold", choices=("start", "land"), default=THRESHOLD,
                    help="fit the healer's threshold from its cast starts or from the missing health when its "
                         "heals land")
    ap.add_argument("--thresholds", nargs="*", default=("start", "land"),
                    help="with --validate and --lookbacks, the threshold kinds to compare")
    ap.add_argument("--lookbacks", type=float, nargs="*", default=(),
                    help="with --validate, compare these lookbacks on the earlier pulls first")
    args = ap.parse_args(argv)
    if args.log:
        rows = scan(args.log, combatlog_lines.read_constants())
        Path(args.out).write_text(json.dumps(rows), encoding="utf-8")
        print(f"{args.log}: {len(rows)} pulls")
    if args.report:
        rows = [r for f in args.report for r in json.loads(Path(f).read_text(encoding="utf-8"))]
        text, pulls = report(rows)
        print(text)
        if args.summary_json:
            Path(args.summary_json).write_text(json.dumps(pulls, default=list), encoding="utf-8")
        if args.validate:
            train = [r for r in rows if r["start"] < SPLIT]
            test = [r for r in rows if r["start"] >= SPLIT]
            for threshold, lookback in [(t, lb) for t in args.thresholds for lb in args.lookbacks]:
                checked = validate(train, fit(train, lookback, threshold)[0], 60)
                err = {k: mean(abs(c["log"][k] - mean(r[k] for r in c["sim"])) for c in checked)
                       for k in ("healed", "raw", "low", "mana")}
                bias = {k: sum(mean(r[k] for r in c["sim"]) - c["log"][k] for c in checked) / len(checked)
                        for k in ("raw", "low", "true_low", "mana", "heals", "hots")}
                print(f"Threshold at {threshold}, lookback {lookback} s, bias per pull: healing with overheal "
                      f"{bias['raw']:+.0f}, lowest {100 * bias['low']:+.1f} read, {100 * bias['true_low']:+.1f} after "
                      f"any hit, mana {100 * bias['mana']:+.1f}, "
                      f"direct casts {bias['heals']:+.2f}, heals over time {bias['hots']:+.2f}")
                print(f"Lookback {lookback} s, fitted and replayed on the earlier pulls: mean abs. error per pull "
                      f"healing {err['healed']:.0f}, with overheal {err['raw']:.0f}, lowest health "
                      f"{100 * err['low']:.1f} points, healer mana {100 * err['mana']:.1f} points")
            healer, sizes = fit(train, args.lookback, args.threshold)
            print(f"Healer fitted on {len(train)} pulls before {SPLIT}: {healer}\nSamples: {sizes}\n")
            print(validation_table(validate(test, healer)))
            print()
            healer, sizes = fit(rows, args.lookback, args.threshold)
            print(f"Healer fitted on all {len(rows)} pulls: {healer}\nSamples: {sizes}")


if __name__ == "__main__":
    main()
