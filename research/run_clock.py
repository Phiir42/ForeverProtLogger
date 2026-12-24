"""What a pull costs a dungeon run besides killing its enemies, and what deaths cost, from the logs alone.

    python -m research.run_clock TIMELINE.json ...

Reads the private output of the best-play study's timeline.py (fights and the pauses between them of each recorded visit) and
prints totals without names. A pull and the pause after it take
    overhead + seconds for each unit of group damage + seconds for each 100 yards walked
estimated inside each visit, so that slow and fast groups don't make the slope. The overhead is what one pull fewer saves
when the same enemies still have to die and the same way has to be walked."""
import json
import random
import statistics
import sys

GROUP = 4               # members with damage in a visit that counts as grouped, as gaps.py
CAP = 180.              # longer pauses count as this long: breaks, not the dungeon
SIZES = ((1, 1), (2, 4), (5, 8), (9, 14), (15, 99))


def solve(rows, y):
    """Least squares by the normal equations."""
    n = len(rows[0])
    a = [[sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * v for r, v in zip(rows, y))] for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda k: abs(a[k][i]))
        a[i], a[p] = a[p], a[i]
        for k in range(n):
            if k != i:
                f = a[k][i] / a[i][i]
                a[k] = [x - f * z for x, z in zip(a[k], a[i])]
    return [a[i][n] / a[i][i] for i in range(n)]


def cycles(visit, fight_only=False):
    """[(seconds, damage as a share of the visit's mean fight, 100 yards walked)] of its ordinary pulls."""
    mean = statistics.fmean(f["all"] for f in visit["fights"]) or 1.
    out = []
    for f, g in zip(visit["fights"], visit["gaps"]):
        if f["dead"] or g["dead"] or g["rez"] or "path" not in g or f["s"] < 3:
            continue
        pause = 0. if fight_only else min(CAP, g["s"])
        out.append((f["s"] + pause, f["all"] / mean, g["path"] / 100))
    return out


def overhead(visits, fight_only=False):
    """(overhead, seconds for a mean fight's damage, seconds for 100 yards), slopes from inside the visits."""
    data = [c for v in visits if len(c := cycles(v, fight_only)) > 4]
    x, y = [], []
    for c in data:
        means = [statistics.fmean(z) for z in zip(*c)]
        for row in c:
            x.append([row[1] - means[1], row[2] - means[2]])
            y.append(row[0] - means[0])
    damage, path = solve(x, y)
    flat = [row for c in data for row in c]
    s, d, w = (statistics.fmean(z) for z in zip(*flat))
    return s - damage * d - path * w, damage, path, s, w


def spread(visits, f, draws=300):
    rng = random.Random(5)
    got = [f([rng.choice(visits) for _ in visits]) for _ in range(draws)]
    return [statistics.stdev(z) for z in zip(*got)]


def main(paths):
    visits = [v for p in paths for v in json.load(open(p, encoding="utf-8")) if v["team"] >= GROUP and len(v["fights"]) >= 5]
    visits.sort(key=lambda v: v["start"])
    late = [v for v in visits if v["log"][:2] == "12"]
    for name, some in (("all", visits), ("December", late)):
        print(f"\n== {name}: {len(some)} visits, {sum(len(v['fights']) for v in some)} fights, {sum(v['span'] for v in some) / 3600:.1f} h")
        for label, only in (("pull and pause", False), ("fight alone", True)):
            got, err = overhead(some, only), spread(some, lambda s, only=only: overhead(s, only))
            print(f"  {label}: overhead {got[0]:.1f} +- {2 * err[0]:.1f} s, a mean fight's damage {got[1]:.1f} +- {2 * err[1]:.1f} s, "
                  f"100 yd {got[2]:.1f} +- {2 * err[2]:.1f} s; mean {got[3]:.1f} s, {100 * got[4]:.0f} yd")
        fights = [f for v in some for f in v["fights"] if f["s"] > 3]
        print("  enemies | fights | share of fight time | s per 1000 group damage | his share | fights with a death: him, healer, other")
        total = sum(f["s"] for f in fights)
        for lo, hi in SIZES:
            z = [f for f in fights if lo <= f["foes"] <= hi]
            if z:
                dead = [sum(who in f["dead"] for f in z) for who in ("me", "healer", "other")]
                print(f"  {lo}-{hi} | {len(z)} | {sum(f['s'] for f in z) / total:.0%} | {1000 * sum(f['s'] for f in z) / sum(f['all'] for f in z):.2f} | "
                      f"{sum(f['mine'] for f in z) / sum(f['all'] for f in z):.1%} | {dead}")
        pauses = {k: [g["s"] for v in some for f, g in zip(v["fights"], v["gaps"]) if bool(f["dead"] or g["dead"] or g["rez"]) == k]
                  for k in (True, False)}
        for k, z in pauses.items():
            if z:
                print(f"  pause {'after a death' if k else 'otherwise'}: {len(z)}, median {statistics.median(z):.0f} s, mean {statistics.fmean(z):.0f} s")
        ends = [v for v in some if v["fights"][-1]["dead"]]
        print(f"  visits whose last fight had a death: {len(ends)}")
        # Does a visit with more enemies in a pull go faster? Seconds of the whole visit for 1000 group damage.
        rows = [(statistics.fmean(f["foes"] for f in v["fights"]), 1000 * v["span"] / sum(f["all"] for f in v["fights"]),
                 sum(f["mine"] for f in v["fights"]) / sum(f["all"] for f in v["fights"])) for v in some]
        if len(rows) > 3:
            print(f"  over visits, correlation of seconds per 1000 damage with enemies a pull {statistics.correlation([r[0] for r in rows], [r[1] for r in rows]):.2f}, "
                  f"with his damage share {statistics.correlation([r[2] for r in rows], [r[1] for r in rows]):.2f}")


if __name__ == "__main__":
    main(sys.argv[1:])
