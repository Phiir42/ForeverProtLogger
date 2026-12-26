r"""How long is Mark of the Chosen's buff up in combat: in the logs, in a replay of the same swings, and in the scores?

    python -m research.mark_uptime routes|kits ARGUMENTS     the buff's share of combat in a run of trinket_routes or trinket_kits
    python -m research.mark_uptime --sv SAVE-COPY --before 2026-12-22T12:00 --outdoor 2026-12-25 --rates ItemScoreData.lua --out DIR

The buff gives 60 s of stats, at most every 120 s, on 2% of the swings that do damage. The clock runs between fights too, so
a buff that starts near the end of a short pull is mostly spent on the walk to the next one.

Equipment comes from the addon's snapshots: a change of equipment makes one. Logs that began before --before are read whole.
Of the day --outdoor only the lines between a change to an outdoor map and the next map change are read, copied to DIR first.
The report holds totals only, no names.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import datetime as dt
import json
from pathlib import Path
import random
import re
from statistics import fmean
import sys

from model import item_effects
from pipeline import combatlog_lines as cl, combatlog_pulls, cooldown_runs, fpl_common, fpl_logs, fpl_sv, lua_data

MARK, BUFF, CHANCE, SECONDS, COOLDOWN = 17774, 21970, .02, 60., 120.
HITS = {"SWING_DAMAGE": "swing", "RANGE_DAMAGE": "ranged", "SPELL_DAMAGE": "spell", "SPELL_PERIODIC_DAMAGE": "periodic",
        "DAMAGE_SHIELD": "shield"}
GROUPED = 0x6           # party or raid affiliation in the unit flags
DAY = 86400.


@dataclass
class Fight:
    start: float
    end: float
    where: str          # "dungeon" or "outdoors"
    others: int         # party members seen acting during it
    most: int           # enemies
    boss: bool

    @property
    def group(self):
        if self.where == "dungeon":
            return "dungeon"
        return "outdoors alone" if not self.others else "outdoors with one" if self.others == 1 else "outdoors, larger group"

    @property
    def band(self):
        return "boss" if self.boss else "1" if self.most < 2 else "2-4" if self.most < 5 else "5+"


@dataclass
class Session:
    """One stretch of a log without a gap in its records, times in epoch seconds."""
    name: str
    start: float
    end: float
    fights: list
    hits: list                                              # (time, kind) of what damaged you
    buffs: list = field(default_factory=list)               # [start, end] as logged; the end may be cut
    gains: list = field(default_factory=list)


def outdoor_copy(path, day, out):
    """The files of the stretches of `path` on `day` that lie on an outdoor map, and nothing else of the log."""
    wanted, made, keep, header, sink = day.strftime("%m/%d/%Y").lstrip("0").replace("/0", "/"), [], False, None, None
    zone = re.compile(r"ZONE_CHANGE,(\d+),")
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as fh:
            for line in fh:
                if "  COMBAT_LOG_VERSION" in line:
                    header, keep = line, False
                elif m := zone.search(line):
                    inside = int(m.group(1)) not in cooldown_runs.CONTINENTS
                    if inside or not keep:
                        if sink:
                            sink.close()
                            sink = None
                    keep = not inside
                if keep and line.startswith(wanted + " "):
                    if sink is None:
                        target = out / f"{Path(path).stem}-part{len(made)}.txt"
                        sink = open(target, "w", encoding="utf-8", newline="")
                        sink.write(header or "")
                        made.append(target)
                    sink.write(line)
    finally:
        if sink:
            sink.close()
    return made


def read(path, consts):
    """The Session of one file."""
    me, parser = consts["character"]["guid"], combatlog_pulls.Parser(consts, combatant=True)
    pulls = parser.run(str(path))
    if not pulls:
        return None
    base = dt.datetime.fromisoformat(pulls[0]["start"]).timestamp() - pulls[0]["t_start"]
    hits, gains, buffs, friends, inside, up, last = [], [], [], [], [], None, 0.
    place = None
    for e in cl.iter_events(str(path), dict(bad_lines=0, events=Counter(), unexpected_layout=Counter())):
        last = e.t
        if e.ev == "ZONE_CHANGE":
            place = int(e.row[1]) not in cooldown_runs.CONTINENTS
            inside.append((e.t, place))
        if e.src.startswith("Player-") and e.src != me and cl.flag(e.src_flags) & GROUPED:
            friends.append((e.t, e.src))
        if e.dst != me:
            continue
        kind = HITS.get(e.ev)
        if kind and e.src != me and cl.damage_fields(e.sfx)["amount"] > 0:
            hits.append((base + e.t, kind))
        if e.spell_id == BUFF:
            now = base + e.t
            if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                gains.append(now)
                if up is None:
                    up = now
            elif e.ev == "SPELL_AURA_REMOVED":
                buffs.append([up if up is not None else now - SECONDS, now])
                up = None
    if up is not None:
        buffs.append([up, min(up + SECONDS, base + last)])
    times, marks = [t for t, _ in friends], [t for t, _ in inside]
    bosses = [(x["t_start"], x["t_end"] or x["t_start"]) for x in parser.encounters]
    fights = []
    for p in pulls:
        a, b = p["t_start"], p["t_end"]
        k = bisect_right(marks, a) - 1
        where = "dungeon" if (inside[k][1] if k >= 0 else bool(inside and inside[0][1])) else "outdoors"
        near = {g for _, g in friends[bisect_left(times, a - 15):bisect_right(times, b + 15)]}
        fights.append(Fight(base + a, base + b, where, len(near), p["n_attackers"],
                            any(s <= b and t >= a for s, t in bosses)))
    return Session(Path(path).name, base, base + last, fights, hits, buffs, gains)


def worn_spans(snaps):
    """[(from, to)] in epoch seconds between which the snapshots show the Mark in a trinket slot, and the changes."""
    spans, since, changes = [], None, []
    for s in sorted((s for s in snaps if fpl_sv.saved_num(s.get("time")) and s.get("equipped")), key=lambda s: s["time"]):
        items = s["equipped"].values() if isinstance(s["equipped"], dict) else s["equipped"]
        on = any(i.get("item_id") == MARK for i in items if isinstance(i, dict) and i.get("slot") in (13, 14))
        if on and since is None:
            since = s["time"]
            changes.append((s["time"], "on", s.get("id")))
        elif not on and since is not None:
            spans.append((since, s["time"]))
            changes.append((s["time"], "off", s.get("id")))
            since = None
    if since is not None:
        spans.append((since, float("inf")))
    return spans, changes


class Clock:
    """Seconds of combat before a time, for the fights of one kind."""

    def __init__(self, fights):
        self.at = sorted((f.start, f.end) for f in fights)
        self.starts = [a for a, _ in self.at]
        self.sums = [0.]
        for a, b in self.at:
            self.sums.append(self.sums[-1] + b - a)

    def before(self, t):
        k = bisect_right(self.starts, t)
        return 0. if not k else self.sums[k - 1] + min(t, self.at[k - 1][1]) - self.at[k - 1][0]

    def between(self, a, b):
        return max(0., self.before(b) - self.before(a)) if b > a else 0.


def rolled(times, rng, chance=CHANCE):
    """The proc times of one run of the item's rule over the swings that did damage."""
    k, out = 0, []
    while k < len(times):
        k += int(rng.expovariate(1) / -_LOG[chance])
        if k >= len(times):
            break
        out.append(times[k])
        k = bisect_left(times, times[k] + COOLDOWN)
    return out


class _Logs(dict):
    def __missing__(self, p):
        from math import log1p
        self[p] = log1p(-p)
        return self[p]


_LOG = _Logs()


def parts(sessions, spans):
    """(session, from, to) of each stretch of a log with the Mark on, with the fights that lie wholly in it."""
    for s in sessions:
        for a, b in spans:
            lo, hi = max(a, s.start), min(b, s.end)
            fights = [f for f in s.fights if f.start >= lo and f.end <= hi]
            if fights:
                yield s, lo, hi, fights


def measure(found, key, draws, seed=0):
    """{group: row}: combat, swings, procs and the buff's share of combat, logged and from the rule on the same swings."""
    rows = defaultdict(lambda: dict(combat=0., pulls=0, hits=0, procs=0, up=0., span=0., logs=set(), sims=[0.] * draws,
                                    sim_procs=[0] * draws, lengths=[], gaps=[], hits_ready=0))
    for n, (s, lo, hi, fights) in enumerate(found):
        by = defaultdict(list)
        for f in fights:
            by[key(f)].append(f)
        clocks = {g: Clock(fs) for g, fs in by.items()}
        swings = [t for t, k in s.hits if k == "swing" and lo <= t <= hi]
        gains = [t for t in s.gains if lo <= t <= hi]
        for g, fs in by.items():
            row, clock = rows[g], clocks[g]
            row["logs"].add(s.name)
            row["pulls"] += len(fs)
            row["combat"] += clock.sums[-1]
            row["lengths"] += [f.end - f.start for f in fs]
            inside = [t for t in swings if clock.between(t - 1e-3, t + 1e-3) > 0]
            row["hits"] += len(inside)
            row["hits_ready"] += sum(not any(p < t < p + COOLDOWN for p in gains) for t in inside)
            row["procs"] += sum(clock.between(t - .5, t + .5) > 0 for t in gains)
            row["up"] += sum(clock.between(max(a, lo), min(b, hi)) for a, b in s.buffs)
        order = sorted(fights, key=lambda f: f.start)
        for f, nxt in zip(order, order[1:]):
            rows[key(f)]["gaps"].append(nxt.start - f.end)
        for d in range(draws):
            rng = random.Random(f"{seed} {n} {d}")
            for t in rolled(swings, rng):
                for g, clock in clocks.items():
                    rows[g]["sims"][d] += clock.between(t, min(t + SECONDS, hi))
                    rows[g]["sim_procs"][d] += clock.between(t - .5, t + .5) > 0
    return rows


def steady(rate, seconds=SECONDS, cooldown=COOLDOWN):
    """The share of combat with the buff as the scores count it: as if one fight never ended. rate: procs/s while ready."""
    return rate * seconds / (1 + rate * cooldown)


def paced(rate, length, interval, seconds=SECONDS, cooldown=COOLDOWN):
    """The same with the time between pulls counted, as the scores do since this study."""
    pace = dict(t_pull=length, interval=interval)
    return rate * item_effects.combat_seconds(seconds, pace) / (1 + rate * item_effects.combat_seconds(cooldown, pace))


def pace(found, spans=(10, 15, 30, 60, 120)):
    """{group: {x: (logged, counted)}}: seconds of combat in the x seconds before a moment in combat, over the moments one second
    apart, and what the scores count from the group's mean pull and pause."""
    moments, sums, fights = Counter(), defaultdict(float), defaultdict(list)
    for _, lo, _, own in found:
        clock = Clock(own)
        order = sorted(own, key=lambda f: f.start)
        for f, nxt in zip(order, (*order[1:], None)):
            fights[f.group].append((f.end - f.start, min(nxt.start - f.end, 600.) if nxt else None))
            for k in range(int(f.end - f.start)):
                t = f.start + k + .5
                if t - max(spans) < lo:
                    continue
                moments[f.group] += 1
                for x in spans:
                    sums[f.group, x] += clock.between(t - x, t)
    out = {}
    for g, n in sorted(moments.items()):
        pull, pause = fmean(a for a, _ in fights[g]), fmean(b for _, b in fights[g] if b is not None)
        r = dict(t_pull=pull, interval=pull + pause)
        out[g] = {x: (sums[g, x] / n, item_effects.combat_seconds(x, r)) for x in spans}
    return out


def simulated(run, name=lambda sim: "all"):
    """Run a study of research.trinket_kits or trinket_routes in this process and return {name(sim): row} of its pulls with the
    Mark on: the buff's share of combat, damaging procs and pulls. run: a function that starts the study."""
    from research import trinket_kits as tk
    rows: dict = defaultdict(Counter)
    real = tk.KitPull.run

    def noted(sim):
        left, before = sim.buffs.get(tk.MARK, 0.), sim.trinket_uses[tk.MARK]
        result = real(sim)
        if any(t.name == tk.MARK for t in sim.trinkets):
            row = rows[name(sim)]
            up = min(left, result.seconds)
            if sim.trinket_uses[tk.MARK] > before:
                began = sim.proc_ready[tk.MARK] - COOLDOWN
                up += max(0., min(result.seconds, began + SECONDS) - began)
            swings = result.counts["swings_in"] - sum(result.counts[k] for k in ("miss", "dodge", "parry"))
            row.update(pulls=1, combat=result.seconds, up=up, procs=sim.trinket_uses[tk.MARK] - before, swings=swings)
        return result
    tk.KitPull.run = noted
    try:
        run()
    finally:
        tk.KitPull.run = real
    return {k: dict(r, uptime=r["up"] / r["combat"], length=r["combat"] / r["pulls"], reach_per_min=60 * r["swings"] / r["combat"])
            for k, r in rows.items()}


def quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def finish(rows):
    out = {}
    for g, r in sorted(rows.items()):
        combat, rate = r["combat"], CHANCE * r["hits"] / r["combat"]
        gap = fmean(min(x, 600.) for x in r["gaps"]) if r["gaps"] else 0.
        length = fmean(r["lengths"])
        sims = [x / combat for x in r["sims"]]
        out[g] = dict(logs=len(r["logs"]), pulls=r["pulls"], combat_min=combat / 60, hits=r["hits"], hits_per_min=60 * r["hits"] / combat,
                      hits_ready=r["hits_ready"], procs=r["procs"], length=length, gap=gap, gap_median=quantile(r["gaps"], .5) if r["gaps"] else 0.,
                      logged=r["up"] / combat, rule=fmean(sims), rule_low=quantile(sims, .025), rule_high=quantile(sims, .975),
                      rule_procs=fmean(r["sim_procs"]), steady=steady(rate), paced=paced(rate, length, length + gap))
    return out


def table(rows, title):
    yield f"## {title}"
    yield ""
    yield ("| | Logs | Pulls | Combat, min | Mean pull, s | Mean pause, s (median) | Damaging swings a min | Procs logged (rule) of ready swings | Uptime logged | "
           "Rule on the same swings (95%) | Scores' formula | Formula with pauses |")
    yield "|---|" + "---:|" * 11
    for g, r in rows.items():
        yield (f"| {g} | {r['logs']} | {r['pulls']} | {r['combat_min']:.1f} | {r['length']:.0f} | {r['gap']:.0f} ({r['gap_median']:.0f}) | "
               f"{r['hits_per_min']:.1f} | {r['procs']} ({r['rule_procs']:.1f}) of {r['hits_ready']} | {r['logged']:.1%} | {r['rule']:.1%} ({r['rule_low']:.1%} to "
               f"{r['rule_high']:.1%}) | {r['steady']:.1%} | {r['paced']:.1%} |")
    yield ""


def scored(path):
    """Rows of what the installed tables take: {profile: struck a min, T_PULL, interval, uptime}."""
    data = lua_data.assigned(Path(path).read_text(encoding="utf-8"), "FPLGearScores") if path else None
    out = {}
    effect = dict(kind="stats", trigger="struck", chance=CHANCE, cooldown_s=COOLDOWN, seconds=SECONDS, stats={})
    for p in (data or {}).get("profiles") or []:
        r = dict(p.get("effect_rates") or {})
        if not r:
            continue
        r["defaults"] = item_effects.DEFAULTS
        hurt = r["struck"] * item_effects.DEFAULTS["struck_hurts"]
        out[p.get("label")] = dict(struck=60 * hurt, length=r["t_pull"], interval=r["interval"], steady=steady(CHANCE * hurt),
                                   paced=item_effects.uptime(effect, r))
    return out


def uptime_of(rows):
    return sum(r["up"] for r in rows.values()) / max(1e-9, sum(r["combat"] for r in rows.values()))


def band_of(sim):
    n = len(sim.mobs)
    return "1" if n < 2 else "2-4" if n < 5 else "5+"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] in (["routes"], ["kits"]):          # the rest are that study's own arguments
        from research import trinket_kits, trinket_routes
        study = trinket_routes if argv[0] == "routes" else trinket_kits
        rows = simulated(lambda: study.main([*argv[1:], "--workers", "1"]), band_of)
        print(json.dumps({"uptime": rows, "all": uptime_of(rows)}, indent=1))
        return
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sv", type=Path, required=True)
    p.add_argument("--before", type=dt.datetime.fromisoformat, required=True, help="local time; later logs are not opened")
    p.add_argument("--since", type=dt.datetime.fromisoformat, default=dt.datetime(2026, 12, 14))
    p.add_argument("--outdoor", type=dt.date.fromisoformat)
    p.add_argument("--rates", type=Path)
    p.add_argument("--draws", type=int, default=2000)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    consts = fpl_common.load_constants()
    paths, copies = [], []
    for path in fpl_logs.find_logs(consts, None, a.since.timestamp() - DAY, 4102444800):
        stamp = dt.datetime.strptime("".join(fpl_logs.LOG_NAME.fullmatch(Path(path).name).groups()), "%m%d%y%H%M%S")
        if stamp < a.before:
            paths.append(path)
        elif a.outdoor and dt.date.fromordinal(a.outdoor.toordinal() - 1) <= stamp.date() <= a.outdoor:
            copies += outdoor_copy(path, a.outdoor, a.out)
    sessions = [s for s in (read(x, consts) for x in (*paths, *copies)) if s]
    limit = a.before.timestamp()
    whole = {Path(x).name for x in paths}
    for s in sessions:
        if s.name in whole:         # a log that ran past the limit
            s.fights = [f for f in s.fights if f.end < limit]
            s.end = min(s.end, limit)
    spans, changes = worn_spans(fpl_sv.snapshots(fpl_sv.load_sv(a.sv)))
    found = list(parts(sessions, spans))
    lost = sum(not any(x <= t <= y + 2 for x, y in spans) for s in sessions for t in s.gains)
    every = [y - x for s in sessions for x, y in zip(sorted(s.gains), sorted(s.gains)[1:])]
    long = [y - x for s in sessions for x, y in s.buffs]
    kinds, last = Counter(), Counter()
    bare = [(x, y) for (_, x), (y, _) in zip([(0, 0.), *spans], [*spans, (float("inf"), 0)]) if y > x]
    without = list(parts(sessions, bare))
    for s, lo, hi, _ in found:
        ready = -float("inf")
        gains = sorted(s.gains)
        for t, k in s.hits:
            if lo <= t <= hi:
                j = bisect_right(gains, t - .2) - 1
                ready = gains[j] + COOLDOWN if j >= 0 else ready
                kinds[k] += t >= ready
        for g in (g for g in gains if lo <= g <= hi):
            near = [k for t, k in s.hits if abs(t - g) <= .1]
            last[near[0] if len(set(near)) == 1 else "several" if near else "none"] += 1
    by_group = finish(measure(found, lambda f: f.group, a.draws))
    by_band = finish(measure(found, lambda f: f"{f.where} {f.band}", a.draws))
    others = finish(measure(without, lambda f: f.group, max(1, a.draws // 10)))
    paces = {"with the Mark": pace(found), "other logs": pace(without)}
    rates = scored(a.rates)
    changes = [(dt.datetime.fromtimestamp(t).isoformat(timespec="minutes"), what, n) for t, what, n in changes]
    doc = dict(groups=by_group, bands=by_band, without_mark=others, pace=paces, scores=rates, changes=changes, sessions=len(sessions), worn_stretches=len(found),
               gains=sum(len(s.gains) for s in sessions), gains_unworn=lost, shortest_gap=min(every, default=None),
               buff_seconds=sorted(round(x, 1) for x in long), ready_hits=kinds, proc_hit=last)
    (a.out / "uptime.json").write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    lines = ["# Mark of the Chosen: share of combat with the buff", "",
             f"{len(sessions)} logs or outdoor parts, {len(found)} stretches with the Mark on, {doc['gains']} procs, {lost} of them while the "
             f"snapshots show it off. Shortest time between two: {doc['shortest_gap']}. Hits taken while ready: {dict(kinds)}. "
             f"Hit at the proc: {dict(last)}.", "",
             "Mark put on and taken off: " + "; ".join(f"{t} {w}" for t, w, _ in changes), "",
             *table(by_group, "By company"), *table(by_band, "By enemies"),
             *table(others, "Logs without the Mark: the rule on their swings (no procs or uptime to log)"),
             "## Seconds of combat in the x seconds before a moment in combat: logged / counted from the mean pull and pause", "",
             "| Logs | Company | " + " | ".join(f"{x} s" for x in (10, 15, 30, 60, 120)) + " |", "|---|---|" + "---:|" * 5,
             *(f"| {n} | {g} | " + " | ".join(f"{u:.1f} / {v:.1f}" for u, v in r.values()) + " |" for n, x in paces.items() for g, r in x.items()),
             "", "## What the scores take", "",
             "| Profile | Damaging swings a min | Pull, s | Start to start, s | Formula | With pauses |", "|---|" + "---:|" * 5,
             *(f"| {n} | {r['struck']:.1f} | {r['length']:.0f} | {r['interval']:.0f} | {r['steady']:.1%} | {r['paced']:.1%} |" for n, r in rates.items())]
    (a.out / "uptime.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
