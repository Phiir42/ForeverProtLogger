"""How heal amounts, healing thresholds and casts moved with maximum health inside one log, healer and spell.

--scan LOGS writes each log's rows (private). --groups turns rows into anonymous sums per group: no names, ids,
spells or dates finer than before/after the 13 December cut, so sums from two machines can be added."""
import argparse
import json
import math
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import hx_common  # noqa: F401
from pipeline import combatlog_lines, fpl_logs
from pipeline import healer_observations as ho


class WithIds(ho._HealEvents):
    def heal(self, e):
        n = len(self.heals)
        super().heal(e)
        if len(self.heals) > n:
            self.heals[-1]["spell_id"] = e.spell_id


def scan(job):
    path, out = job
    if not out.exists():
        ho._HealEvents = WithIds
        consts = combatlog_lines.read_constants()
        if os.environ.get("HX_GUID"):       # the public fixture's anonymised character
            consts["character"] = {**consts["character"], "guid": os.environ["HX_GUID"]}
        rows = ho.scan(str(path), consts)
        out.write_text(json.dumps(rows), encoding="utf-8")
    return path


def log_date(name):
    m = fpl_logs.LOG_NAME.search(name)
    return f"20{m[3]}-{m[1]}-{m[2]}" if m else ""


def observations(rows):
    """(measure, group, x, y) with x the log of maximum health at the heal."""
    for row in rows:
        starts = defaultdict(list)
        for t, src, spell in row["starts"]:
            starts[src, spell].append(t)
        health = ho.health_at(row) if row["hp_max"] else None
        hits = [(t, a) for t, a, _ in row["hits"] if a > 0]
        for h in row["heals"]:
            if h["kind"] not in ("party", "player") or not h["hp_max"] or h["amount"] <= 0:
                continue
            who = "main" if h["src"] == ho.MAIN_HEALER else "other"
            kind = "tick" if h["periodic"] else "mend" if h["spell"] in ho.MENDING else "direct"
            group = (h["src"], h["spell_id"], h["periodic"])
            x, eff = math.log(h["hp_max"]), h["amount"] - h["over"]
            def obs(name, y):
                return (kind, who, name), group, x, y
            if not h["crit"]:
                yield obs("raw amount (log), no crits", math.log(h["amount"]))
            yield obs("raw amount (log), crits / 1.5", math.log(h["amount"] / (1.5 if h["crit"] else 1)))
            if eff > 0:
                yield obs("effective amount (log)", math.log(eff))
            yield obs("overheal share", h["over"] / h["amount"])
            missing = h["hp_max"] - (h["hp"] - eff)
            if missing > 0 and kind != "tick":
                yield obs("missing health at landing (log)", math.log(missing))
            if kind != "tick":
                yield obs("missing share at landing", missing / h["hp_max"])
            if kind == "direct" and health:
                begun = [t for t in starts[h["src"], h["spell"]] if 0 < h["t"] - t <= ho.CAST_MATCH_S]
                if begun:
                    t0 = begun[-1]
                    gone = row["hp_max"] - health(t0 - 1e-6)
                    due = gone + sum(a for t, a in hits if t0 - 3 <= t <= t0) / 3 * 2.505
                    if gone > 0:
                        yield obs("missing health at cast start (log)", math.log(gone))
                    if due > 0:
                        yield obs("expected missing at landing, judged at start (log)", math.log(due))


def pulls(rows):
    """Per-pull heal casts and healing by the pull's main healer, against that pull's maximum health."""
    for row in rows:
        who = ho.healer_of(row)
        taken = sum(a for _, a, _ in row["hits"] if a > 0)
        if not who or not row["hp_max"] or taken <= 0:
            continue
        mine = [h for h in row["heals"] if h["src"] == who and h["spell"] not in ho.MENDING]
        direct = [h for h in mine if not h["periodic"]]
        yield ("main" if who == ho.MAIN_HEALER else "other"), who, math.log(row["hp_max"]), math.log(taken), dict(
            direct_casts=len(direct), raw=sum(h["amount"] for h in mine) / taken,
            effective=sum(h["amount"] - h["over"] for h in mine) / taken)


def log_groups(job):
    index, path, cut = job
    rows = json.loads(path.read_text(encoding="utf-8"))
    era = "to 13 Dec" if log_date(path.name) <= cut else "after 13 Dec"
    found = defaultdict(list)
    for key, group, x, y in observations(rows):
        found[key, group].append((x, y))
    out = []
    for (key, _), pts in found.items():
        n = len(pts)
        mx, my = (sum(p[i] for p in pts) / n for i in (0, 1))
        sxx = sum((x - mx) ** 2 for x, _ in pts)
        if n < 5 or sxx <= 1e-12:
            continue
        out.append(dict(log=index, era=era, kind=key[0], who=key[1], measure=key[2], n=n, sxx=sxx,
                        sxy=sum((x - mx) * (y - my) for x, y in pts), syy=sum((y - my) ** 2 for _, y in pts),
                        span=max(p[0] for p in pts) - min(p[0] for p in pts)))
    per = defaultdict(list)
    for who, src, x, z, ys in pulls(rows):
        per[who, src].append((x, z, ys))
    pull_out = []
    for (who, _), pts in per.items():
        n = len(pts)
        if n < 5:
            continue
        m = [sum(p[i] for p in pts) / n for i in (0, 1)]
        d = [(p[0] - m[0], p[1] - m[1]) for p in pts]
        sums = dict(log=index, era=era, who=who, n=n, xx=sum(a * a for a, _ in d), zz=sum(b * b for _, b in d),
                    xz=sum(a * b for a, b in d))
        for name in pts[0][2]:
            my = sum(p[2][name] for p in pts) / n
            sums[name] = dict(mean=my, xy=sum(a * p[2][name] for (a, _), p in zip(d, pts)),
                              zy=sum(b * p[2][name] for (_, b), p in zip(d, pts)))
        pull_out.append(sums)
    return dict(groups=out, pulls=pull_out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", nargs="+", type=Path, required=True)
    ap.add_argument("--rows", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--prefix", default="d", help="distinct per machine, so its logs get distinct numbers")
    a = ap.parse_args()
    a.rows.mkdir(parents=True, exist_ok=True)
    jobs = [(p, a.rows / (p.stem + ".json")) for p in sorted(a.logs)]
    with ProcessPoolExecutor(a.jobs) as pool:
        list(pool.map(scan, jobs))
        parts = list(pool.map(log_groups, [(f"{a.prefix}{i}", out, "2026-12-13") for i, (_, out) in enumerate(jobs)]))
    a.out.write_text(json.dumps(dict(logs=len(jobs), groups=[g for p in parts for g in p["groups"]],
                                     pulls=[g for p in parts for g in p["pulls"]])), encoding="utf-8")
    print(f"{len(jobs)} logs, {sum(len(p['groups']) for p in parts)} groups with at least 5 heals and varying health")


if __name__ == "__main__":
    main()
