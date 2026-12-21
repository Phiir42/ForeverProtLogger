"""Compare pack threat with recorded-cast dungeon replays. Only the report reads this module."""
from collections import Counter, defaultdict
from datetime import datetime
from functools import lru_cache
from math import isfinite
from pathlib import Path
from statistics import fmean

from model import pull_sim as ps
from pipeline import fpl_common, fpl_sv
from pipeline.threat_observations import creature_kind


def starts(pulls):
    return [p["start"] for p in pulls if isinstance(p.get("threat"), dict) and p["threat"].get("pack")]


def in_run(times, run, sessions):
    rows = sessions.get(run["session"], {}).get("rows", [])
    return [t for t in times if any(r.get("zone") == run["zone"] and abs(t - r["t0"]) <= 1
                                    for r in rows if "t0" in r)]


@lru_cache(maxsize=1)
def _saved(path, mtime_ns, size):
    return starts(fpl_sv.recorded_pulls(fpl_sv.load_sv(path)))


def available():
    """Cache only timestamps between watcher polls. An unreadable save must leave existing reports alone."""
    try:
        path = Path(fpl_common.load_constants()["paths"]["saved_variables"])
        stat = path.stat()
        return _saved(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, KeyError, fpl_common.Stop):
        return []


def number(value):
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError
    return value


def decode(pull):
    """Pulls.lua v1 writes full replacements, including a two-field disappearance marker."""
    p = pull["threat"]["pack"]
    ids = p["ids"].split()
    last = number(p["last"])
    rows = p["samples"].split(";")
    if (type(p["v"]) is not int or p["v"] != 1 or p.get("unknown_ids")
            or not 0 < len(ids) <= 256 or len(set(ids)) != len(ids)
            or type(p["stored"]) is not int or type(p["scans"]) is not int
            or len(rows) != p["stored"] or len(rows) > 600 or last > number(pull["duration"])
            or type(p["player"]) is not int or not 1 <= p["player"] <= len(ids)
            or p.get("stop") not in (None, "cap", "off", "identities")):
        raise ValueError
    me = ids[p["player"] - 1]
    if not me.startswith("Player-"):
        raise ValueError

    def identity(token):
        index = int(token)
        if not 1 <= index <= len(ids):
            raise ValueError
        return ids[index - 1]

    changes: dict[str, list] = defaultdict(list)
    roster: set[str] = set()
    previous = 0
    times = set()
    for row in rows:
        stamp, target, *parts = row.split()
        t, guid = number(float(stamp)), identity(target)
        if (not previous <= t <= last or (changes[guid] and changes[guid][-1][0] >= t)
                or len(parts) % 4 or len(parts) > 20 or guid.startswith("Player-")):
            raise ValueError
        previous = t
        times.add(t)
        values: dict[str, float | None] = {}
        for i in range(0, len(parts), 4):
            actor, tank, rank, amount = parts[i:i+4]
            who = identity(actor)
            if (who in values or not who.startswith("Player-") or tank not in ("0", "1", "?")
                    or rank not in ("0", "1", "2", "3", "?")):
                raise ValueError
            # Same fifth return as threat_observations. Forever reports points (parser-validation).
            values[who] = None if amount == "?" else number(float(amount))
        roster.update(values)
        changes[guid].append((t, values))
    # The recorder scans immediately and then once a second. Saved times round to milliseconds.
    if len(times) > number(p["scans"]) or p["scans"] > 1 + int(last + 0.001):
        raise ValueError
    return me, roster, changes, last


def windows(pull, case, offset):
    """(enemy index, start, end, player, highest party member). A reset invalidates later cumulative comparisons."""
    me, roster, changes, last = decode(pull)
    mobs = case.encounter.mobs
    kinds = Counter(map(creature_kind, changes))
    log = [m.guid for m in mobs]
    counts = Counter(map(creature_kind, log))
    for guid, rows in changes.items():
        kind = creature_kind(guid)
        if not kind:
            continue
        if log.count(guid) == 1:
            i = log.index(guid)
        elif kinds[kind] == counts[kind] == 1:
            i = next(j for j, g in enumerate(log) if creature_kind(g) == kind)
        else:
            continue
        mob = mobs[i]
        high: dict[str, float] = {}
        reset = set()
        for j, (t, values) in enumerate(rows):
            for actor, value in values.items():
                if value is not None:
                    if value < high.get(actor, 0):
                        reset.add(actor)
                    high[actor] = value
            at = t + offset
            if not mob.arrive <= at < min(mob.leave or case.encounter.max_seconds, case.encounter.max_seconds):
                continue
            mine = None if me in reset else values.get(me)
            rivals = [v for k, v in values.items() if k != me and v is not None and k not in reset]
            top = max(rivals) if rivals and len(rivals) == len(roster - {me}) and me in values else None
            if mine is None and top is None:
                continue
            # One nominal scan of support at most (judgement). A cap can interrupt the final scan.
            end = min(last, t + 1, rows[j+1][0] if j+1 < len(rows) else last)
            yield i, at, end + offset, mine, top


class Trace(ps.Pull):
    """Read threat between events without inserting wakes or changing the simulator's casts or dice."""

    spans: dict[int, list]

    def _advance(self, to):
        now = self.now
        if to > now:
            for i, spans in self.spans.items():
                if self.state[i] == 1:
                    rate = self._item_rates(i)[1] if self.item_rate[i] else 0
                    spans.append((now, to, self.threat[i], rate))
        super()._advance(to)


def risk(spans, start, end, top, rival):
    """Change in enemy-seconds over Pull._seconds_above's melee threshold within a measured window."""
    delta = covered = 0.0
    sample = None
    for a, b, value, rate in spans:
        if a <= start < b:
            sample = value + rate * (start - a)
        lo, hi = max(a, start), min(b, end)
        if top is None or lo >= hi:
            continue
        covered += hi - lo
        knots = [lo, *(t for t in rival.times if lo < t < hi), hi] if rival else [lo, hi]
        for left, right in zip(knots, knots[1:]):
            mine = value + rate * (left - a)
            for amount, sign in ((top, 1), (rival.delivered(left) if rival else 0, -1)):
                excess = amount - 1.1 * mine
                if excess > 0:
                    delta += sign * (min(right - left, excess / (1.1 * rate)) if rate else right - left)
    return sample, delta, covered


def errors(pairs):
    if not pairs:
        return dict(n=0)
    diff = [p - m for p, m in pairs]
    return dict(n=len(diff), predicted=fmean(p for p, _ in pairs), measured=fmean(m for _, m in pairs),
                bias=fmean(diff), mae=fmean(map(abs, diff)))


def compare(cases, pulls):
    """Only one-to-one time matches. Use the saved epoch, as threat_join does at zero lag."""
    party, player = [], []
    baseline = hybrid = covered = seconds = 0.0
    matched = enemies = 0
    starts = [datetime.fromisoformat(c.when).timestamp() for c, _ in cases]
    candidates = defaultdict(list)
    for pull in pulls:
        try:
            start = number(pull["start"])
            duration = number(pull["duration"])
            # Judgement: reject split fights and stray overlaps. Allow one scan of clock skew.
            hits = [j for j, t in enumerate(starts) if abs(t - start) <= 1
                    and duration / 2 <= cases[j][0].encounter.max_seconds <= 2 * duration]
            if len(hits) == 1:
                candidates[hits[0]].append((pull, start - starts[hits[0]]))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    for j, (case, _) in enumerate(cases):
        enc = case.encounter
        if len(candidates[j]) != 1 or enc.top_threat_share or enc.rival_tps:
            continue
        pull, offset = candidates[j][0]
        try:
            rows = list(windows(pull, case, offset))
        except (AttributeError, KeyError, ValueError, TypeError, OverflowError):
            continue
        if not rows:
            continue
        matched += 1
        enemies += len({r[0] for r in rows})
        casts = ps.afford_casts(case.casts, case.setup, enc.max_seconds)
        samples = defaultdict(list)
        for k in range(case.runs):
            sim = Trace(case.setup, enc, case.start, None, casts, case.seed + k)
            sim.spans = {i: [] for i, *_ in rows}
            result = sim.run()
            baseline += result.at_risk / case.runs
            seconds += result.enemy_seconds / case.runs
            hybrid += result.at_risk / case.runs
            for i, at, end, _, top in rows:
                value, change, span = risk(sim.spans[i], at, end, top, enc.mobs[i].rival)
                hybrid += change / case.runs
                covered += span / case.runs
                if value is not None:
                    samples[i, at].append(value)
        for i, at, _, mine, top in rows:
            rival = enc.mobs[i].rival
            if top is not None:
                party.append((rival.delivered(at) if rival else 0, top))
            if mine is not None and len(samples[i, at]) == case.runs:
                player.append((fmean(samples[i, at]), mine))
    return dict(pulls=len(cases), matched=matched, enemies=enemies, baseline=baseline, hybrid=hybrid,
                covered=covered, seconds=seconds, player=errors(player), party=errors(party))


def lines(data):
    out = ["### Pack threat (diagnostic only)", ""]
    if not data or not data["matched"]:
        return out + ["Pending. No usable pack measurements matched this replay.", ""]
    out += [f"{data['matched']} of {data['pulls']} pulls, {data['enemies']} enemies. "
            f"Measured party coverage was {data['covered']:.1f} of {data['seconds']:.1f} enemy-seconds "
            "on matched pulls. Time above 110% of your simulated threat was "
            f"{data['baseline']:.1f} enemy-seconds using damage estimates and {data['hybrid']:.1f} "
            "using party readings where available.", "",
            "| Threat points | Samples | Predicted | Measured | Bias | Mean absolute error |",
            "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for key, name in (("party", "Top party member"), ("player", "Your recorded casts")):
        row = data[key]
        out.append(f"| {name} | {row['n']} | " + (" | ".join(f"{row[k]:.1f}" for k in
                   ("predicted", "measured", "bias", "mae")) if row["n"] else "- | - | - | -") + " |")
    return out + ["", "Bias is predicted minus measured. Samples are changed rows, not independent trials. "
                  "Visibility, scan timing and missing actors limit coverage. Damage estimates include pets and "
                  "omit healing and class modifiers. Readings cover party players only, for at most one second "
                  "per change. Your mean includes only samples where every trial still has that enemy active. "
                  "These comparisons never change advice.", ""]
