"""Does the simulated healer leave you unhealed for longer than the real one did? Compares ways to decide when a heal
starts, on the recorded damage of the healed pulls.

The simulator's healer draws one threshold and keeps it until its next direct heal, so a high draw can leave you low for
a long time. The alternative here starts heals at a rate per second that grows with the health expected to be missing:
heals begun divided by seconds spent there, from the logs. It can also follow a landed heal with the next one at once,
with the logged chance. Rows come from pipeline/incoming_healing.py --log --out."""
import argparse
from bisect import bisect_right
from dataclasses import dataclass, replace
import json
from math import inf, sqrt
from multiprocessing import Pool
from pathlib import Path
from statistics import mean
from unittest import mock

from model import pull_sim as ps
from model.pull_events import EPS
from pipeline import healer_observations as ho

EDGES = (0.0, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.6, 0.7, 0.85)  # lower ends of the bins
STEP = 0.25     # seconds between samples of the logged exposure
CHAIN = 0.5     # a heal begun this soon after the last one landed follows it at once (a judgement)
RECHECK = 0.5   # seconds after which a waiting healer looks again, because recent damage fades from its projection
LOW, WAITS = 0.6, (5.0, 8.0, 12.0)


@dataclass(frozen=True)
class Way:
    """How a healer decides to start. `rates` per second by EDGES; without them it keeps a drawn threshold, at most
    `cap`. `chain` is the chance, by EDGES, that a landed heal is followed at once by the next one. `spread` is the shape
    of a gamma draw of mean 1 that multiplies the rates of a whole pull (0: none). `regular` is the shape of the wait
    itself: 1 for a random moment at the rate, more for waits closer to their mean."""
    name: str
    rates: tuple = ()
    chain: tuple = ()
    cap: float = inf
    spread: float = 0.0
    regular: float = 1.0


class Waiting(ps.HealerState):
    """HealerState under a Way, which also records your health after every event."""

    def __init__(self, way, healer, max_hp, rng, attacked=False):
        self.way, self.trace = way, []
        self.since, self.rate, self.wake, self.landed = None, 0.0, -inf, False
        self.pull = rng.gammavariate(way.spread, 1 / way.spread) if way.spread else 1.0
        super().__init__(healer, max_hp, rng, attacked)

    def _next_heal(self):
        super()._next_heal()
        self.heal_at = min(self.heal_at, self.way.cap)
        if self.way.rates:
            self.heal_at, self.since, self.left = inf, None, self.rng.gammavariate(self.way.regular, 1 / self.way.regular)

    def act(self, now, health):
        self.trace.append((now, health / self.max_hp))
        return super().act(now, health)

    def _decide(self, now, health):
        if not self.way.rates or now + EPS < self.busy:
            return super()._decide(now, health)
        if self.since is not None:
            self.left -= self.rate * (now - self.since)
        share = self.expected(now, 1 - health / self.max_hp)
        follows = self.landed and self.way.chain and self.rng.random() < rate_at(self.way.chain, share)
        self.landed = False
        if self.left <= EPS or follows:
            self.heal_at = -inf
            self.landed = True
            return super()._decide(now, health)
        out = super()._decide(now, health)
        self.since = now
        self.rate = self.pull * rate_at(self.way.rates, share)
        at = now + min(self.left / self.rate, RECHECK) if self.rate > 0 else now + RECHECK
        if health < self.max_hp and not now + EPS < self.wake <= at:
            self.wake = at
            out = [*out, (at, "free", 0.0)]
        return out


def rate_at(rates, share):
    return rates[max(0, bisect_right(EDGES, share) - 1)]


def exposure(rows, cast=2.505, lookback=ho.LOOKBACK, chain=0.0):
    """Per bin of the share expected missing, from your first to your last hit: seconds in which the healer was not
    casting a heal on you, direct heals begun, heals landed and heals begun within `chain` seconds of one landing. The
    seconds and heals within `chain` of a landing count only in the last two."""
    seconds = [0.0] * len(EDGES)
    starts, landed, followed = ([0] * len(EDGES) for _ in range(3))
    for row in rows:
        who, hp_max = ho.healer_of(row), row["hp_max"]
        hits = [(t, a) for t, a, _ in row["hits"] if a > 0]
        if not who or not hp_max or not hits:
            continue
        health = ho.health_at(row)
        times, total = [t for t, _ in hits], [0.0]
        for _, a in hits:
            total.append(total[-1] + a)

        def slot(t):
            recent = total[bisect_right(times, t)] - total[bisect_right(times, t - lookback)]
            return max(0, bisect_right(EDGES, 1 - (health(t) - recent / lookback * cast) / hp_max) - 1)
        begun = [s for s in row["starts"] if s[1] == who]
        casting = []
        for h in row["heals"]:
            if h["src"] != who or h["periodic"] or h["spell"] in ho.MENDING:
                continue
            at = [s[0] for s in begun if s[2] == h["spell"] and 0 < h["t"] - s[0] <= ho.CAST_MATCH_S]
            casting.append((at[-1] if at else h["t"] - cast, h["t"]))
        casting.sort()
        ends = [b for _, b in casting]
        for t0, _ in casting:
            if hits[0][0] <= t0 <= hits[-1][0] and not any(0 <= t0 - b <= chain for b in ends if chain):
                starts[slot(t0 - 1e-6)] += 1
        for b in ends if chain else ():
            if hits[0][0] <= b <= hits[-1][0]:
                landed[slot(b)] += 1
                followed[slot(b)] += any(0 <= t0 - b <= chain for t0, _ in casting)
        t = hits[0][0]
        while t < hits[-1][0]:
            if not any(a <= t < b + chain for a, b in casting):
                seconds[slot(t)] += STEP
            t += STEP
    return seconds, starts, landed, followed


def shares(counts, of):
    return tuple(round(n / s, 4) if s else 0.0 for n, s in zip(counts, of))


def waits(trace, end):
    """Seconds of every stretch under LOW without a heal. `trace` holds (second, share, whether a heal landed)."""
    out, since = [], None
    for t, share, healed in trace:
        if t > end:
            break
        if since is not None and (healed or share >= LOW):
            out.append(t - since)
            since = None
        if share < LOW and since is None:
            since = t
    if since is not None:
        out.append(end - since)
    return out


def logged_waits(row):
    health, hp_max = ho.health_at(row), row["hp_max"]
    marks = sorted([(t, False) for t, a, _ in row["hits"] if a > 0]
                   + [(h["t"], h["amount"] > h["over"]) for h in row["heals"]])
    return waits([(t, health(t) / hp_max, healed) for t, healed in marks], row["end"])


def played(row, way, runs, seed):
    """One pull's runs under a way: what healer_observations.replay reports, and the waits of each run."""
    states = []

    def made(healer, max_hp, rng, attacked=False):
        states.append(Waiting(way, healer, max_hp, rng, attacked))
        return states[-1]
    party = [h for h in row["heals"] if h["kind"] == "party"]
    with mock.patch.object(ps, "HealerState", made):
        out = ho.replay(row, ho.healer_on(row["start"], party), runs, seed)
    for r, s in zip(out, states):
        r["waits"] = waits([(t, h, k > 0 and h > s.trace[k - 1][1]) for k, (t, h) in enumerate(s.trace)], row["end"])
    return out


def crps(value, draws):
    """Continuous ranked probability score of the draws for the value: 0 is best; it rewards both a close center and
    the right spread."""
    v, n = sorted(draws), len(draws)
    apart = 2 * sum((2 * k - n + 1) * x for k, x in enumerate(v)) / (n * n)
    return mean(abs(x - value) for x in v) - apart / 2


def _compared(job):
    way, rows, runs = job
    out = []
    for n, row in rows:
        log, sim = ho.logged(row), played(row, way, runs, n * runs)
        long = logged_waits(row)
        out.append(dict(
            band=ho.band(row["n_attackers"]), n=row["n_attackers"], log=log,
            sim={k: mean(max(0.0, r[k]) if k == "low" else r[k] for r in sim) for k in ("low", "true_low", "mana", "heals", "hots", "raw", "died")},
            under={str(x): mean(r["true_low"] < x for r in sim) for x in (0.35, 0.2)},
            inside=sorted(r["low"] for r in sim)[runs // 20] <= log["low"] <= sorted(r["low"] for r in sim)[19 * runs // 20],
            # The replay plays on after health reaches 0.
            crps=crps(log["low"], [max(0.0, r["low"]) for r in sim]),
            long_log=[any(w >= x for w in long) for x in WAITS],
            long_sim=[mean(any(w >= x for w in r["waits"]) for r in sim) for x in WAITS]))
    return way.name, out


def compare(rows, ways, runs=40, workers=1):
    main_healer = ho.healer_ids()[ho.MAIN_HEALER]
    rows = [(n, r) for n, r in enumerate(rows) if ho.healer_of(r) == main_healer and r["hp_max"] and r["hits"]]
    parts = [rows[k::max(1, workers)] for k in range(max(1, workers))]
    jobs = [(way, part, runs) for way in ways for part in parts if part]
    if workers > 1:
        with Pool(workers) as pool:
            done = pool.map(_compared, jobs, chunksize=1)
    else:
        done = [_compared(j) for j in jobs]
    out: dict[str, list] = {way.name: [] for way in ways}
    for name, part in done:
        out[name].extend(part)
    return out


def report(results):
    first = next(iter(results.values()))
    lines = ["| Way | Pulls | Lowest health, model minus log | Mean abs. error | CRPS | CRPS less the first way's "
             "| Log inside 5th to 95th | Direct heals, model/log | Healer mana, model/log | Under 35%, log/model "
             "| Under 20%, log/model | Deaths, log/model |", "|" + "---|" * 12]
    for label in ("all", *(b[2] for b in ho.BANDS)):
        for name, checked in results.items():
            g = [(c, f) for c, f in zip(checked, first) if label in ("all", c["band"])]
            if not g:
                continue
            c = [x for x, _ in g]
            d = [100 * (x["crps"] - f["crps"]) for x, f in g]
            se = sqrt(sum((x - mean(d)) ** 2 for x in d)) / len(d)

            def total(side, key):
                return sum(x[side][key] for x in c)

            def under(x):
                return f"{sum(y['log']['true_low'] < x for y in c)}/{sum(y['under'][str(x)] for y in c):.1f}"
            lines.append(
                f"| {name} | {label} ({len(c)}) | {100 * mean(x['sim']['low'] - x['log']['low'] for x in c):+.1f} | "
                f"{100 * mean(abs(x['sim']['low'] - x['log']['low']) for x in c):.2f} | "
                f"{100 * mean(x['crps'] for x in c):.2f} | {mean(d):+.2f} ± {2 * se:.2f} | "
                f"{mean(x['inside'] for x in c):.0%} | {total('sim', 'heals') / max(1, total('log', 'heals')):.2f} | "
                f"{total('sim', 'mana') / max(1e-9, total('log', 'mana')):.2f} | {under(0.35)} | {under(0.2)} | "
                f"{sum(x['log']['true_low'] <= 0 for x in c)}/{total('sim', 'died'):.1f} |")
    lines += ["", f"Pulls with a stretch under {LOW:.0%} health without a heal of at least this many seconds:", "",
              "| Way | Pulls | " + " | ".join(f"{w:g} s, log/model" for w in WAITS) + " |", "|---|---|" + "---|" * len(WAITS)]
    for label in ("all", *(b[2] for b in ho.BANDS)):
        for name, checked in results.items():
            c = [x for x in checked if label in ("all", x["band"])]
            if c:
                lines.append(f"| {name} | {label} | " + " | ".join(
                    f"{sum(x['long_log'][k] for x in c)}/{sum(x['long_sim'][k] for x in c):.1f}"
                    for k in range(len(WAITS))) + " |")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("rows", nargs="+", help="row files of pipeline/incoming_healing.py")
    ap.add_argument("--split", default=ho.SPLIT, help="fit the rates before this date and compare on the later pulls")
    ap.add_argument("--all", action="store_true", help="fit and compare on every pull instead")
    ap.add_argument("--runs", type=int, default=40)
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args(argv)
    rows = [r for f in args.rows for r in json.loads(Path(f).read_text(encoding="utf-8"))]
    mine = [r for r in rows if ho.healer_of(r) == ho.healer_ids()[ho.MAIN_HEALER]]
    train = mine if args.all else [r for r in mine if r["start"] < args.split]
    test = mine if args.all else [r for r in mine if r["start"] >= args.split]
    seconds, starts, _, _ = exposure(train)
    rates = shares(starts, seconds)
    apart, begun, landed, followed = exposure(train, chain=CHAIN)
    print("| Expected missing from | Seconds | Heals begun | Per second | Apart from chains | Heals landed "
          "| Followed at once |\n|---|---:|---:|---:|---:|---:|---:|")
    for k, edge in enumerate(EDGES):
        print(f"| {edge:.0%} | {seconds[k]:.0f} | {starts[k]} | {rates[k]:.3f} | {shares(begun, apart)[k]:.3f} | "
              f"{landed[k]} | {shares(followed, landed)[k]:.0%} |")
    chained = Way("rate and chains", shares(begun, apart), shares(followed, landed))
    ways = [Way("kept threshold (installed)"), Way("rate per second", rates), chained,
            *(replace(chained, name=f"rate and chains, regular waits (shape {k:g})", regular=k) for k in (2.0, 4.0, 10.0))]
    print(f"\nFitted on {len(train)} pulls, compared on {len(test)}. {args.runs} runs a pull.\n")
    print(report(compare(test, ways, args.runs, args.workers)))


if __name__ == "__main__":
    main()
