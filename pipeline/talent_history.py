"""Event trials on historical pulls."""
import math
import re
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from pipeline.enemy_lifetimes import death_duration
from pipeline import live_encounters as le
from pipeline import child_process
from pipeline import talent_planning as tp
from pipeline.talent_effects import FULL_TREE, HOJ, TalentEffects, number
from model import pull_sim as ps
from pipeline import pull_replay as replay
from pipeline import fpl_common
from pipeline import rotation_cumulative as history

RUNS = 6                 # runs per pull and build, a build time judgement (see the report's standard errors)
STAMINA_STEP = 10        # Stamina points for the reference build
MANA_VALUE = re.compile(r"Unspent mana is valued at ([\d.]+) threat per mana")


def mana_value(path):
    """The rotation tables' threat per mana from rotation-comparison.md, or 0 without it."""
    try:
        m = MANA_VALUE.search(path.read_text(encoding="utf-8"))
    except OSError:
        return 0.0
    return float(m[1]) if m else 0.0


class Events(TalentEffects):
    """The bands' pulls and orders for one export, and a build's metrics on them."""

    def __init__(self, ctx, history_path, rotation_path, runs=RUNS, comparison=None, spread=False, boss=False):
        super().__init__(ctx, spread)
        self.runs = runs
        ch = ctx.base
        if HOJ in ctx.nodes and HOJ not in ctx.per:
            ctx.per[HOJ] = (number(ctx.nodes[HOJ]["text"], r"by (\d+) sec", 5.0)
                            / max(1, ctx.nodes[HOJ]["rank"]),)
            ctx.modeled = tuple(sorted(ctx.per))
        guid = fpl_common.load_constants()["character"]["guid"]
        sessions = history.planning_sessions(history_path, guid)
        if not sessions:
            raise ValueError(f"no dungeon history for this character in {history_path}")
        weighted = history.weigh(sessions, ch.char["LEVEL"])
        installed = le.installed_orders(rotation_path)
        extra = {ps.JUSTICE: le.justice_spell(ch), ps.EXORCISM: le.exorcism_spell(ch), ps.TURN: le.turn_spell(ch)}
        self.mana_value = mana_value(comparison or rotation_path.with_name("rotation-comparison.md"))
        self.bands = {}
        if boss and le.BOSS_BAND not in installed and history.PACKS[0] in installed:
            installed[le.BOSS_BAND] = installed[history.PACKS[0]]      # boss fights play the 1 attacker order
        for band in history.PACKS + ((le.BOSS_BAND,) if boss else ()):
            finite = le.finite_setup(ch, weighted, band)
            if finite is None or band not in installed:
                continue
            summary, fight, base = finite
            cases = le.qualifying_cases(weighted, band, summary, fight, base)
            if not cases:
                continue
            order, reserve = installed[band]
            adds = {n: s for n, s in extra.items() if n in order and s is not None}
            cases = [(w, (replace(sheet, spells={**sheet.spells, **adds}), enc, start))
                     for w, (sheet, enc, start) in cases]
            spells = cases[0][1][0].spells
            order = tuple(n for n in order if n in spells)
            orders = [order]
            if ps.STRIKE in spells and ps.STRIKE not in order:
                orders.append(toggled(order))
            self.bands[band] = dict(cases=cases, order=order, orders=orders, reserve=reserve and ps.GROUND in order,
                                    weight=sum(w for w, _ in cases))
        if not self.bands:
            raise ValueError("no band has complete pulls and an installed order")
        self.stamina_hp = STAMINA_STEP * ctx.assumptions["HP_PER_STA"] * ctx.assumptions["KINGS"]

    def run(self, ranks, stamina=0.0):
        """{band: [per-pull rows for each order the build plays there]} for one build. A row holds lists over the
        runs: survival cost, threat, mana spent, seconds, damage done, damage taken; the raw enemy damage, and the
        order."""
        out = {}
        for band, b in self.bands.items():
            cases = [(w, self.build_case(sheet, enc, ranks, stamina), start)
                     for w, (sheet, enc, start) in b["cases"]]
            out[band] = [self.run_order(b, order, cases) for order in self.orders_for(b, cases[0][1][0].spells)]
        return out

    def run_order(self, b, order, cases):
        """One row (see run) per pull; a band with its own "runs" plays that many instead of the events' runs."""
        rows, runs = [], b.get("runs", self.runs)
        for i, (w, (sheet, enc), start) in enumerate(cases):
            policy = replay.policy_for(order, b["reserve"] and ps.GROUND in order and ps.SHIELD in order,
                                       sheet.spells)
            results = ps.simulate(sheet, enc, start, policy, runs=runs, seed=i * runs)
            costs = le.survival_costs(results, enc, sheet.char["HP"])
            if costs is None:
                raise ValueError("a pull without the healer or tracked health")
            raw = sum(m.swing / m.speed * m.swing_uptime + m.other_dps for m in enc.mobs)
            rows.append(dict(weight=w, cost=costs, threat=[r.threat for r in results],
                             spend=[start.mana - r.mana_end for r in results],
                             seconds=[death_duration(r, enc) for r in results],
                             dealt=[sum(r.damage_by_source.values()) for r in results],
                             taken=[r.taken["melee"] + r.taken["other"] for r in results],
                             raw=raw, hp=sheet.char["HP"], order=order))
        return rows


def toggled(order):
    """The order with Holy Strike taken out, or put in after Holy Shield (first when the order has no Holy
    Shield)."""
    if ps.STRIKE in order:
        return tuple(n for n in order if n != ps.STRIKE)
    at = order.index(ps.SHIELD) + 1 if ps.SHIELD in order else 0
    return order[:at] + (ps.STRIKE,) + order[at:]


def summary(rows, mana_value):
    """A band's weighted means: survival cost per pull, threat net of mana per second, damage per second, damage
    taken per pull, and the danger scale."""
    w = sum(r["weight"] for r in rows)

    def mean(key, r):
        return sum(r[key]) / len(r[key])

    cost = sum(r["weight"] * mean("cost", r) for r in rows) / w
    seconds = sum(r["weight"] * mean("seconds", r) for r in rows)
    net = sum(r["weight"] * (mean("threat", r) - mana_value * mean("spend", r)) for r in rows) / seconds
    threat = sum(r["weight"] * mean("threat", r) for r in rows) / seconds
    dps = sum(r["weight"] * mean("dealt", r) for r in rows) / seconds
    taken = sum(r["weight"] * mean("taken", r) for r in rows) / w
    scale = min(1.0, sum(r["weight"] * r["raw"] * mean("seconds", r) / r["hp"] for r in rows) / w)
    return dict(cost=cost, net=net, threat=threat, dps=dps, taken=taken, scale=scale, weight=w)


def paired_value_se(rows, base, lam, mana_value):
    """Standard error of scale x survival + lam x threat (Scorer.bands' row value before it is divided into Stamina
    points) from the dice of a build's and the base build's paired runs. Both logarithms and quotients are taken to
    first order. The error of the Stamina points themselves is not in it."""
    b, m = summary(base, mana_value), summary(rows, mana_value)

    def shares(some, net):
        """Each run's part of the build's net threat per second, by pull."""
        total = sum(r["weight"] * sum(r["seconds"]) / len(r["seconds"]) for r in some)
        return [[r["weight"] / total * (t - mana_value * s - net * d)
                 for t, s, d in zip(r["threat"], r["spend"], r["seconds"])] for r in some]
    w, var = sum(r["weight"] for r in rows), 0.0
    for r, o, new, old in zip(rows, base, shares(rows, m["net"]), shares(base, b["net"])):
        d = [100 * (b["scale"] * r["weight"] / w * (y / b["cost"] - x / m["cost"]) + lam * (p - q) / b["net"])
             for x, y, p, q in zip(r["cost"], o["cost"], new, old)]
        mean = sum(d) / len(d)
        var += sum((x - mean) ** 2 for x in d) / max(1, len(d) - 1) / len(d)
    return var ** 0.5


def paired_se(rows, other):
    """Standard error of the weighted mean difference in survival cost per pull between two builds' runs."""
    w = sum(r["weight"] for r in rows)
    var = 0.0
    for a, b in zip(rows, other):
        d = [x - y for x, y in zip(a["cost"], b["cost"])]
        n = len(d)
        m = sum(d) / n
        var += (a["weight"] / w) ** 2 * (sum((x - m) ** 2 for x in d) / max(1, n - 1)) / n
    return var ** 0.5


class Scorer:
    """Stamina equivalents of a build's metrics against the base build's, per band and weighted over the bands.
    units ({band: % of survival cost that a point of Stamina saves}) replaces the unit measured from stamina_rows."""

    def __init__(self, events, stamina_rows, lam, units=None):
        self.events, self.lam = events, lam
        self.stamina, self.units = stamina_rows, units

    def unit(self, band, k, b):
        """% of survival cost a point of Stamina saves with the base build's order k, whose summary is b."""
        if self.units:
            return self.units[band]
        return 100 * math.log(b["cost"] / summary(self.stamina[band][k], self.events.mana_value)["cost"]) / STAMINA_STEP

    def bands(self, metrics, base):
        """{band: dict(value, survival, threat, ...)} for the band's order that is worth most with this build,
        against the base build on the installed order."""
        out = {}
        mv = self.events.mana_value
        for band, options in metrics.items():
            ref = self.reference(band, base)
            b = summary(base[band][ref], mv)
            s1 = self.unit(band, ref, b)
            scale = b["scale"]
            best = None
            for k, rows in enumerate(options):
                m = summary(rows, mv)
                surv = 100 * math.log(b["cost"] / m["cost"])
                thr = 100 * (m["net"] / b["net"] - 1)
                row = dict(value=(scale * surv + self.lam * thr) / (scale * s1), survival=surv / s1,
                           threat=thr, cost=m["cost"] / b["cost"] - 1, taken=m["taken"] / b["taken"] - 1,
                           dps=m["dps"] / b["dps"] - 1, se=paired_se(rows, base[band][ref]) / b["cost"],
                           value_se=paired_value_se(rows, base[band][ref], self.lam, mv) / (scale * s1),
                           weight=b["weight"], scale=scale, s1=s1,
                           order=rows[0].get("order") or self.events.bands[band]["orders"][k])
                if best is None or row["value"] > best["value"]:
                    best = row
            out[band] = best
        return out

    def reference(self, band, base):
        """Index of the base build's order that is worth most in the band, against its installed order: a talent
        is credited only with what it adds over the base build's own best order."""
        mv = self.events.mana_value
        b = summary(base[band][0], mv)
        s1 = self.unit(band, 0, b)

        def worth(rows):
            m = summary(rows, mv)
            return b["scale"] * 100 * math.log(b["cost"] / m["cost"]) + self.lam * 100 * (m["net"] / b["net"] - 1)
        options = base[band]
        return max(range(len(options)), key=lambda k: (worth(options[k]) / (b["scale"] * s1), -k))

    def __call__(self, metrics, base):
        rows = self.bands(metrics, base)
        w = sum(r["weight"] for r in rows.values())
        return sum(r["weight"] * r["value"] for r in rows.values()) / w


_EVENTS = None


def _init(args):
    global _EVENTS
    child_process.end_with_parent()
    _EVENTS = make_events(*args)[1]


def _work(ranks):
    return _EVENTS.run(ranks)


class Runner:
    """talent_path.Runner's interface on the event simulator."""

    def __init__(self, ctx, events, jobs=1, args=None):
        self.ctx, self.events, self.cache, self.pool = ctx, events, {}, None
        if jobs > 1 and args is not None:
            self.pool = ProcessPoolExecutor(jobs, initializer=_init, initargs=(args,))

    def close(self):
        if self.pool:
            self.pool.shutdown()

    def run(self, builds, full=False):
        todo = {}
        for ranks in builds:
            k = self.ctx.key(ranks)
            if k not in self.cache and k not in todo:
                todo[k] = ranks
        if todo:
            items = list(todo.values())
            got = list(self.pool.map(_work, items)) if self.pool else [self.events.run(r) for r in items]
            self.cache.update(zip(todo, got))
        return [self.cache[self.ctx.key(r)] for r in builds]


def make_events(inputs, sv, history_path, rotation_path, runs, lam, spread=False, boss=False, full=False):
    ctx = tp.make_context(inputs, sv, tp.MOBS, None, None, tp.STEP, False, None, lam)
    if full:
        ctx.modeled = tuple(sorted(set(ctx.modeled) | {n for n in FULL_TREE if n in ctx.nodes}))
    return ctx, Events(ctx, history_path, rotation_path, runs, spread=spread, boss=boss)


def orders(args, to_level=tp.MAX_LEVEL, drop=None, beam=4, end_weight=None, jobs=1):
    """(ctx, events, scorer, level, [(dropped talent or None, plan)]) as talent_path.orders, on the event
    simulator. args are make_events'."""
    ctx, events = make_events(*args)
    level = int(ctx.base.char["LEVEL"])
    unspent = int((ctx.base.snap.get("talents") or {}).get("unspent") or 0)
    points = max(0, to_level - level) + unspent
    if drop and drop not in ctx.nodes:
        raise ValueError(f"--drop: the tree has no talent named {drop!r}")
    starts = [(None, dict(ctx.saved), points)]
    if drop:
        starts.append((drop, {**ctx.saved, drop: 0}, points + ctx.saved[drop]))
    runner = Runner(ctx, events, jobs, args)
    try:
        scorer = Scorer(events, events.run(ctx.saved, stamina=events.stamina_hp), ctx.lam)
        ctx.scorer = scorer
        plans = [(dropped, tp.plan(ctx, runner, start, level, n, beam, end_weight, max(level, to_level)))
                 for dropped, start, n in starts]
        return ctx, events, scorer, level, plans
    finally:
        runner.close()


def report(ctx, events, scorer, result, level, title=None, dropped=None):
    """Markdown talent order report: the bands, the value definition, then for each level the talent taken, the build,
    its value and per-band cells, and the next best choice at that level."""
    bands = list(events.bands)
    lines = [f"# {title or 'Talent order to level 60 on the event simulator'}", "",
             f"Level {ctx.base.char['LEVEL']:g}, saved build {tp.split(ctx, ctx.saved)}. "
             + "; ".join(f"{b}: {len(events.bands[b]['cases'])} pulls, order {', '.join(events.bands[b]['order'])}"
                         for b in bands) + f". Paired trials per pull: {events.runs}.", "",
             "Value: Stamina equivalents against the saved build, (danger scale x survival + threat) over one "
             "Stamina's survival, weighted over the bands. Each band cell: survival in Stamina / threat net of "
             "mana / damage taken.", ""]
    if dropped:
        lines += [f"Without {dropped}: its points are spent at level {level}. Taking it out alone is worth "
                  f"{result['start']['value']:+.1f}.", ""]
    lines += ["| Level | Talent | Build | Value | " + " | ".join(bands) + " | Next best at this level |",
              "|---:|---|---|---:|" + "---:|" * len(bands) + "---|"]
    for s in result["steps"]:
        node = ctx.nodes[s["name"]]
        per = scorer.bands(s["metrics"], result["base"])
        cells = " | ".join(f"{per[b]['survival']:+.1f} / {per[b]['threat']:+.1f}% / {per[b]['taken']:+.1%}"
                           for b in bands)
        others = ", ".join(f"{n} {v:+.1f}" for v, n in s["others"][:2]) or "none"
        lines.append(f"| {s['level']} | {s['name']} {s['rank']}/{node['max']} | {tp.split(ctx, s['ranks'])} "
                     f"| {s['value']:+.1f} | {cells} | {others} |")
    if result["steps"]:
        last = result["steps"][-1]
        per = scorer.bands(last["metrics"], result["base"])
        lines += ["", f"Orders of the level {last['level']} build:", ""]
        lines += [f"- {b}: {', '.join(per[b]['order'])}" for b in bands]
    rest = [n for n in tp.unmodeled(ctx) if n not in ctx.modeled]
    if rest:
        lines += ["", "No value in the model, so never picked: " + ", ".join(rest) + "."]
    return "\n".join(lines) + "\n"


def per_point(ctx, events, scorer, runner, start):
    """Markdown rows: every modeled talent with ranks left, its first open point and all of its open points
    against `start`, per point."""
    base = runner.run([start])[0]
    lines = ["| Talent | Points | Value per point | " + " | ".join(events.bands) + " |",
             "|---|---:|---:|" + "---:|" * len(events.bands)]
    for name in ctx.modeled:
        left = ctx.nodes[name]["max"] - start[name]
        if left <= 0:
            continue
        ranks = {**start, name: ctx.nodes[name]["max"]}
        m = runner.run([ranks])[0]
        per = scorer.bands(m, base)
        total = scorer(m, base)
        cells = " | ".join(f"{per[b]['survival'] / left:+.2f} / {per[b]['threat'] / left:+.2f}% "
                           f"(SE {per[b]['se'] * 100:.2f}%)" for b in events.bands)
        closed = "" if tp.legal(ctx, start, name) else " (row closed)"
        lines.append(f"| {name}{closed} | {left} | {total / left:+.2f} | {cells} |")
    return "\n".join(lines) + "\n"
