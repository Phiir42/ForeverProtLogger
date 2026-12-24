"""How many hits one use of Chained Essence of Eranikus lands in recorded dungeon fights, by profile band.

A hit is one tick of the cloud on one enemy, so a use has 10 ticks and lands 10 hits for each enemy that stays alive and
inside for all of it. The cloud is placed in the recorded fights by pipeline/cooldown_runs.py (enemies within 6 yd of the
spot you stood on, until they die). It is used at two sets of moments:

  cue      when the panel shows it (addon ItemCues.lua): 5 enemies on you for 2 s, or 5 s into a boss pull. An enemy is
           on you from its first hit on you until it dies.
  policy   the estimate policy behind model/item_effects.USE_POLICY, its thresholds fitted on the other visits

model/item_effects.CLOUD_REACH holds hits / 10 of the cue.

Usage (on the PC, logs stay there; a wildcard is expanded):
  python -m research.cloud_hits LOG [LOG ...] [--player NAME]
"""
import argparse
import collections
import glob
import statistics

from pipeline import cooldown_runs as cr

CROWD, HOLD_S, BOSS_WAIT_S = 5, 2.0, 5.0     # addon ItemCues.lua: CROWD, HOLD, BOSS_WAIT


def cue_moment(run, pull, ready):
    """The first second at or after `ready` when the panel shows the cue in this pull, or None."""
    spans = []
    for guid in pull.enemies:
        u = run.units[guid]
        first = min((t for t, _ in u.to_me if pull.start <= t <= pull.end), default=None)
        if first is not None:
            spans.append((first, cr.end_of(u, pull)))
    moments = [max(ready, pull.start + BOSS_WAIT_S)] if pull.boss else []
    since = None
    for t in sorted({t for span in spans for t in span}):
        crowd = sum(a <= t < b for a, b in spans) >= CROWD
        if crowd and since is None:
            since = t
        elif not crowd and since is not None:
            if max(ready, since + HOLD_S) < t:
                moments.append(max(ready, since + HOLD_S))
            since = None
    return min((t for t in moments if t <= pull.end), default=None)


def cue_uses(run):
    """[(pull, second)] of the uses in one visit when each cue is followed at once."""
    out, ready = [], float("-inf")
    for pull in run.pulls:
        t = cue_moment(run, pull, ready)
        if t is not None:
            out.append((pull, t))
            ready = t + cr.CLOUD.cooldown
    return out


def policy_uses(runs):
    """[(pull, second)] per visit of the estimate policy, fitted on the other visits."""
    points = [cr.steps(r, cr.CLOUD) for r in runs]
    out = []
    for k, run in enumerate(runs):
        trash, boss = cr.fit(points[:k] + points[k + 1:], cr.CLOUD.cooldown)
        used = cr.play(points[k], cr.CLOUD.cooldown, cr.threshold_rule(trash, boss))
        out.append([(run.pulls[s[1]], s[0]) for s in used])
    return out


def hits(run, pull, t):
    """Hits of one use at second t of the pull."""
    return sum(cr._hits(cr.CLOUD, run, pull, t).values())


def rows(runs, uses):
    """{band: [(hits, enemies in the pull, visit)]} of the uses per visit."""
    out = collections.defaultdict(list)
    for k, (run, used) in enumerate(zip(runs, uses, strict=True)):
        for pull, t in used:
            out[cr.band(pull)].append((hits(run, pull, t), len(pull.enemies), k))
    return out


def report(runs):
    pulls = collections.Counter(cr.band(p) for r in runs for p in r.pulls)
    yield f"{len(runs)} visits, {sum(pulls.values())} pulls"
    for name, uses in (("cue", [cue_uses(r) for r in runs]), ("policy", policy_uses(runs))):
        got = rows(runs, uses)
        yield ""
        yield f"| {name} | Pulls | Uses | Uses a pull | Hits a use | Two standard errors | Median | Enemies in the pull |"
        yield "|---|---:|---:|---:|---:|---:|---:|---:|"
        for band in cr.BANDS:
            n = [h for h, _, _ in got[band]]
            if not n:
                yield f"| {band} | {pulls[band]} | 0 | 0 | | | | |"
                continue
            error = 2 * statistics.stdev(n) / len(n) ** .5 if len(n) > 1 else float("nan")
            yield (f"| {band} | {pulls[band]} | {len(n)} | {len(n) / pulls[band]:.3f} | {statistics.fmean(n):.1f} "
                   f"| {error:.1f} | {statistics.median(n):g} | {statistics.fmean(e for _, e, _ in got[band]):.1f} |")
        crowded = [h for h, e, _ in got["boss"] if e >= CROWD]
        rest = [h for h, e, _ in got["boss"] if e < CROWD]
        for label, some in ((f"boss pulls with {CROWD} or more enemies", crowded), ("other boss pulls", rest)):
            if some:
                yield f"{label}: {len(some)} uses, {statistics.fmean(some):.1f} hits a use"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("logs", nargs="+")
    p.add_argument("--player", default="Phiir", help="Your character's name in the log")
    p.add_argument("--min-pulls", type=int, default=8, help="Leave out visits with fewer pulls")
    a = p.parse_args(argv)
    ids = cr.bosses()
    paths = sorted({f for pattern in a.logs for f in (glob.glob(pattern) or [pattern])})
    runs = [r for path in paths for r in cr.read_log(path, a.player, ids) if len(r.pulls) >= a.min_pulls]
    print("\n".join(report(runs)))


if __name__ == "__main__":
    main()
