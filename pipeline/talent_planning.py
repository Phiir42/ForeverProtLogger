"""Talent planning on described encounters."""
import copy
import math
import re
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace

from pipeline import rotation_character as rt
from pipeline import talent_tree as tt
from pipeline.talent_effects import TalentEffects, sheet_char
from pipeline import child_process
from pipeline import event_replays
from pipeline import live_encounters as le
from pipeline import pull_replay as replay
from pipeline import fpl_common
from pipeline import fpl_sv
from model import model_modes

MAX_LEVEL = 60
POINTS_PER_ROW = 5
MOBS = (1, 2, 4)            # the fights a build is run in: this many enemies each
STEP = 0.5   # legacy command line default, unused by the event loop
TRIALS = 8   # paired runs per priority as in the rotation comparison, a PC time judgement

# name: (pattern on the rank text with one group per number, the numbers per rank when the text doesn't match)
TEXTS = {
    "Iron Creed": (r"Holy Strike ability by (\d+)%.*damage taken by (\d+)%", (10, 2)),
    "Toughness": (r"armor value from items by (\d+)%", (2,)),
    "Anticipation": (r"Defense Skill by (\d+)", (4,)),
    "Deflection": (r"Parry chance by (\d+)%", (1,)),
    "Sanctified Judgement": (r"return (\d+)% of the Mana cost", (20,)),
    "Sacred Arbiter": (r"Holy Strike ability by (\d+)%", (20,)),
    "Divine Strength": (r"Strength by (\d+)%", (2,)),
    "Divine Intellect": (r"Intellect by (\d+)%", (2,)),
    "Improved Seals": (r"Seals and Judgements by (\d+)%", (3,)),
    "Holy Conduit": (r"Consecration.* by (\d+)%", (20,)),
    "Benediction": (r"by (\d+)%", (2,)),
    "Improved Judgement": (r"by (\d+) sec", (1,)),
    "Conviction": (r"by (\d+)%", (2,)),
    "Vindication": (r"Attack Power by (\d+)", (54,)),
    "Shieldsworn": (None, ()),
}
ROUGH = ("Vindication",)


def tree(snap):
    """{name: dict(tab, row, rank, max, text, node_id)} for the snapshot's talents, rows numbered from 0, and the
    tab names by tab number."""
    talents = snap.get("talents") or {}
    nodes = [n for n in fpl_sv.as_list(talents.get("nodes")) if isinstance(n, dict) and n.get("name")]
    if not nodes:
        raise ValueError("the snapshot has no talent tree")
    # rows are evenly spaced, so a row with no talent in any tab still counts
    ys = sorted({n["y"] for n in nodes})
    gap = min((b - a for a, b in zip(ys, ys[1:])), default=1)
    rows = {y: round((y - ys[0]) / gap) for y in ys}
    names = {g.get("orderIndex", i) + 1: g.get("displayName")
             for i, g in enumerate(fpl_sv.as_list(talents.get("groups_raw"))) if isinstance(g, dict)}
    out = {n["name"]: dict(tab=n["tab"], row=rows[n["y"]], rank=n["rank"], max=n["max_rank"],
                           text=n.get("desc_rank") or "", node_id=n.get("node_id")) for n in nodes}
    return out, names


def per_rank(nodes):
    """{name: numbers per rank} for the modeled talents the tree has: the rank text's numbers over the rank it is
    for, or the defaults when the text doesn't match."""
    out = {}
    for name, (pattern, default) in TEXTS.items():
        node = nodes.get(name)
        if node is None:
            continue
        m = re.search(pattern, node["text"], re.S) if pattern else None
        out[name] = tuple(float(g) / max(1, node["rank"]) for g in m.groups()) if m else tuple(map(float, default))
    return out


class Context:
    """What every build's run shares: the character, the tree, the fights and the search settings."""

    def __init__(self, base, mobs, length, start, step=0.5, shared_cooldown=False, iron_creed_dr=None, lam=1.0):
        self.base, self.mobs, self.length, self.start, self.step = base, tuple(mobs), length, start, step
        self.shared_cooldown, self.lam = shared_cooldown, lam
        self.nodes, self.tabs = tree(base.snap)
        self.per = per_rank(self.nodes)
        if iron_creed_dr is not None and "Iron Creed" in self.per:
            self.per["Iron Creed"] = (self.per["Iron Creed"][0], iron_creed_dr)
        self.saved = {n: v["rank"] for n, v in self.nodes.items()}
        self.modeled = tuple(sorted(self.per))
        self.fight0 = {k: base.fight[k] for k in rt.FIGHT_KEYS}
        state = model_modes.merged(base.model, base.data, base.which)[0]
        self.assumptions = state["ASSUMPTIONS"]
        self.cases = {}
        self.priorities = {}    # mobs -> the priorities to run (None: all of them)

    def key(self, ranks):
        """A build as the ranks of its modeled talents, the part the simulator sees."""
        return tuple(ranks[n] for n in self.modeled)

    def stamina_value(self):
        """Percent time to die from one point of Stamina, the unit the values are divided by."""
        a, hp = self.assumptions, self.base.char["HP"]
        return 100 * math.log(1 + a["HP_PER_STA"] * a["KINGS"] / hp)


def sheet(ctx, ranks):
    """The base character with these ranks' sheet effects, against the saved ranks'."""
    ch = copy.copy(ctx.base)
    ch.char = sheet_char(ctx, ctx.base.char, ranks)
    return ch


def build_case(ctx, ranks, mobs):
    """One described event encounter, changing only the requested talents on the export's sheet."""
    if mobs not in ctx.cases:
        fight = dict(ctx.fight0, N_MOBS=mobs)
        base = replay.event_setup(ctx.base, fight)
        ctx.cases[mobs] = le.healed(replay.described_pull(base, fight, mobs, ctx.length, ctx.start))
    sheet, enc, start = ctx.cases[mobs]
    sheet, enc = TalentEffects(ctx).build_case(sheet, enc, ranks)
    if ctx.shared_cooldown:
        sheet = replace(sheet, shared_strike_refund=True)
    return sheet, enc, replace(start, mana=ctx.start * sheet.char["MANA"])


def priorities(ctx, ranks, mobs, only=None):
    """All legal orders for this fight, paired on the same seeds across builds."""
    case = build_case(ctx, ranks, mobs)
    spells = case[0].spells
    candidates = only or event_replays.candidate_keys(spells, False)
    return [le.measure([(1., case)], key, 0., TRIALS, 0, paired=True)
            for key in candidates if all(name in spells for name in key[0])]


def evaluate(ctx, ranks, full=False):
    """Threat, damage taken, remaining mana and healer cost for each pack size."""
    out = {}
    for mobs in ctx.mobs:
        tried = priorities(ctx, ranks, mobs, None if full else ctx.priorities.get(mobs))
        if not tried:
            return None
        best = le.select(tried)
        start = build_case(ctx, ranks, mobs)[2]
        ground = [n for n in best["priority"] if n.startswith("Consecration")]
        order = " > ".join(n for n in best["priority"] if n not in ground[1:])
        out[mobs] = dict(threat=best["threat"], taken=best["taken"] / best["seconds"], order=order,
                         mana=start.mana - best["spend"], survival=best["survival"])
    return out


def shortlist(ctx, probes, keep):
    """Retain the strongest orders of each probe using the same survival checks as the full search."""
    lists: dict[int, dict[tuple[tuple[str, ...], bool], None]] = {m: {} for m in ctx.mobs}
    for ranks in probes:
        for mobs in ctx.mobs:
            rows = priorities(ctx, ranks, mobs)
            for _ in range(min(keep, len(rows))):
                best = le.select(rows)
                lists[mobs][best["priority"], best["reserve"]] = None
                rows.remove(best)
    ctx.priorities = {m: list(v) for m, v in lists.items() if v}


def value(ctx, metrics, base):
    """A build's value against the base build's metrics, in Stamina equivalents, averaged over the fights."""
    if getattr(ctx, "scorer", None) is not None:
        return ctx.scorer(metrics, base)
    sv, total = ctx.stamina_value(), 0.0
    for mobs in ctx.mobs:
        m, b = metrics[mobs], base[mobs]
        # The healer cost covers the low point, healing and group exposure. Old report rows only have damage.
        key = "survival" if b.get("survival") and m.get("survival") else "taken"
        survival = 100 * math.log(b[key] / m[key]) if b[key] > 0 and m[key] > 0 else 0.0
        total += (survival + ctx.lam * 100 * (m["threat"] / b["threat"] - 1)) / sv
    return total / len(ctx.mobs)


# ---------------------------------------------------------------------------
# The tree's rules
# ---------------------------------------------------------------------------
def tab_points(ctx, ranks, tab):
    return sum(r for n, r in ranks.items() if ctx.nodes[n]["tab"] == tab)


def legal(ctx, ranks, name):
    """Whether one more point can go into this talent: a rank left, its row open, and the talent it needs taken."""
    node = ctx.nodes[name]
    parent, needed = tt.PREREQUISITES.get(name, (None, 0))
    return (ranks[name] < node["max"] and tab_points(ctx, ranks, node["tab"]) >= POINTS_PER_ROW * node["row"]
            and ranks.get(parent, 0) >= needed)


def chain(ctx, ranks, name, liking):
    """The points that open a closed talent's row and then take its first rank: modeled talents of its tab, the
    ones liked most first. None when the tab can't hold them."""
    node = ctx.nodes[name]
    ranks, steps = dict(ranks), []
    while tab_points(ctx, ranks, node["tab"]) < POINTS_PER_ROW * node["row"]:
        options = [n for n in ctx.modeled if n != name and ctx.nodes[n]["tab"] == node["tab"] and legal(ctx, ranks, n)]
        if not options:
            return None
        pick = max(options, key=lambda n: (liking.get(n, 0.0), n))
        ranks[pick] += 1
        steps.append(pick)
    return steps + [name]


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------
_CTX = None


def _init_worker(args, priorities):
    global _CTX
    child_process.end_with_parent()
    _CTX = make_context(*args)
    _CTX.priorities = priorities


def _work(item):
    ranks, full = item
    return evaluate(_CTX, ranks, full)


class Runner:
    """Runs builds once each, in this process or in a pool."""

    def __init__(self, ctx, jobs=1, context_args=None):
        self.ctx, self.cache, self.pool = ctx, {}, None
        if jobs > 1 and context_args is not None:
            self.pool = ProcessPoolExecutor(jobs, initializer=_init_worker,
                                            initargs=(context_args, ctx.priorities))

    def close(self):
        if self.pool:
            self.pool.shutdown()

    def run(self, builds, full=False):
        """Metrics for each build (None when it can't run), from the cache where it has them."""
        todo = {}
        for ranks in builds:
            k = (self.ctx.key(ranks), full)
            if k not in self.cache and k not in todo:
                todo[k] = ranks
        if todo:
            items = [(r, full) for r in todo.values()]
            results = list(self.pool.map(_work, items)) if self.pool else [evaluate(self.ctx, *i) for i in items]
            self.cache.update(zip(todo, results))
        return [self.cache[(self.ctx.key(r), full)] for r in builds]


def search(ctx, runner, start, points, beam=6, weights=None):
    """levels[k]: {build key: entry} for the builds with k points added to start; entry = dict(ranks, metrics,
    value, total, parent, step). value is against the saved build, total the best sum of weights[k] x value along a
    way to the build (weights: 1 each unless given). Each level's `beam` best builds are extended by every open
    point. They also start the runs of points that pay late: every rank left of one talent, and the points that
    open a closed talent's row plus its first rank. A run's builds are kept at each level without being extended,
    so its last build competes at its own level."""
    weights = weights or [1.0] * (points + 1)
    base = runner.run([ctx.saved])[0]
    if base is None:
        raise ValueError("the saved build has no priority that runs in every fight")
    levels: list[dict[tuple[int, ...], dict]] = [dict() for _ in range(points + 1)]
    levels[0][ctx.key(start)] = dict(ranks=dict(start), parents=[])

    def add(level, ranks, parent, step):
        entry = levels[level].setdefault(ctx.key(ranks), dict(ranks=dict(ranks), parents=[]))
        entry["parents"].append((parent, step))

    def add_run(level, ranks, key, steps):
        if level + len(steps) > points:
            return
        at, parent = dict(ranks), key
        for i, step in enumerate(steps, 1):
            at[step] += 1
            add(level + i, at, parent, step)
            parent = ctx.key(at)

    def settle(level):
        entries = list(levels[level].values())
        for entry, metrics in zip(entries, runner.run([e["ranks"] for e in entries])):
            entry["metrics"] = metrics
            entry["value"] = value(ctx, metrics, base) if metrics else -math.inf
            before = [(levels[level - 1][p]["total"], p, step) for p, step in entry["parents"]] if level else []
            best = max(before, key=lambda b: b[0]) if before else (0.0, None, None)
            own = -math.inf if not metrics else weights[level] * entry["value"] if weights[level] else 0.0
            entry["total"], entry["parent"], entry["step"] = best[0] + own, best[1], best[2]

    liking = {}
    for k in range(points + 1):
        settle(k)
        if k == 0:
            # how much each open talent's first point is worth now, to choose the points that open a row
            first = [n for n in ctx.modeled if legal(ctx, start, n)]
            got = runner.run([{**start, n: start[n] + 1} for n in first])
            liking = {n: value(ctx, m, base) for n, m in zip(first, got) if m}
        if k == points:
            break
        ranked = sorted(levels[k].items(), key=lambda kv: -kv[1]["value"])
        for key, entry in ranked[:beam]:
            if entry["value"] == -math.inf:
                continue
            ranks = entry["ranks"]
            for name in ctx.modeled:
                left = ctx.nodes[name]["max"] - ranks[name]
                if legal(ctx, ranks, name):
                    add(k + 1, {**ranks, name: ranks[name] + 1}, key, name)
                    if left > 1:
                        add_run(k, ranks, key, [name] * left)
                elif left > 0:
                    steps = chain(ctx, ranks, name, liking)
                    if steps:
                        add_run(k, ranks, key, steps)
    return levels, base


def path(ctx, levels):
    """The entries from the start to the last build with the best weighted sum of values on the way."""
    last = max(levels[-1].values(), key=lambda e: (e["total"], e["value"]))
    out, entry, k = [last], last, len(levels) - 1
    while entry["parent"] is not None:
        k -= 1
        entry = levels[k][entry["parent"]]
        out.append(entry)
    return out[::-1]


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------
def split(ctx, ranks):
    """A build as points per tab, such as 0/31/12."""
    return "/".join(str(tab_points(ctx, ranks, t)) for t in sorted({v["tab"] for v in ctx.nodes.values()}))


def changes(m, b):
    return f"{m['threat'] / b['threat'] - 1:+.1%} / {m['taken'] / b['taken'] - 1:+.1%}" if b["taken"] else \
        f"{m['threat'] / b['threat'] - 1:+.1%} / n/a"


def level_weights(level, first, points, end_weight=None):
    """How much each build of a way counts: 0 for builds passed through before the character's level (several
    points spent at once), 1 for a build played for a level, end_weight for the last (default: the number of
    builds played before it, at least 1)."""
    weights = [0.0 if first + k < level else 1.0 for k in range(points + 1)]
    played = sum(weights[:-1])
    weights[-1] = float(end_weight) if end_weight is not None else max(1.0, played)
    return weights


def plan(ctx, runner, start, level, points, beam, end_weight=None, to_level=MAX_LEVEL):
    """The search's result as dict(steps, base, start): steps = [dict(level, name, rank, ranks, value, metrics,
    others)], each with the full priority list's metrics and the other points open at that level. The points end at
    to_level, one per level; the ones the character already has are spent at its level."""
    first = to_level - points
    levels, _ = search(ctx, runner, start, points, beam, level_weights(level, first, points, end_weight))
    way = path(ctx, levels)
    base = runner.run([ctx.saved], full=True)[0]
    full = runner.run([e["ranks"] for e in way], full=True)
    steps = []
    for k, (entry, metrics) in enumerate(zip(way, full)):
        if k == 0:
            continue
        before = way[k - 1]["ranks"]
        others = []
        for name in ctx.modeled:
            if name != entry["step"] and legal(ctx, before, name):
                other = levels[k].get(ctx.key({**before, name: before[name] + 1}))
                if other and other.get("value", -math.inf) > -math.inf:
                    others.append((other["value"], name))
        steps.append(dict(level=max(level, first + k), name=entry["step"], rank=entry["ranks"][entry["step"]],
                          ranks=entry["ranks"], value=value(ctx, metrics, base), metrics=metrics,
                          others=sorted(others, reverse=True)))
    start_metrics = runner.run([start], full=True)[0]
    return dict(steps=steps, base=base, start=dict(ranks=dict(start), metrics=start_metrics,
                                                   value=value(ctx, start_metrics, base)))


def unmodeled(ctx):
    """Talents with ranks left that the model has no value for."""
    return sorted(n for n, v in ctx.nodes.items() if n not in ctx.per and v["rank"] < v["max"])


def report(ctx, result, level, dropped=None, title=None):
    """Markdown: one row per level with the talent to take, the build's value and its changes in each fight."""
    mobs = ctx.mobs
    c, f = ctx.base.char, ctx.fight0
    last_level = result["steps"][-1]["level"] if result["steps"] else level
    lines = [f"# {title or 'Talent order to level ' + str(last_level)}", "",
             f"Level {c['LEVEL']:g} against level {f['MOB_LVL']:g} enemies, pull {ctx.length:g} s, starting mana "
             f"{ctx.start:.0%}. Saved build {split(ctx, ctx.saved)}. Stats, spell ranks and enemies stay the "
             "export's at every level; only the talents change.",
             "Value is the build's change against the saved build in Stamina equivalents: percent "
             "reduction in survival cost "
             f"plus percent threat, over one Stamina's {ctx.stamina_value():.3f}%, averaged over the fights. "
             f"Each order uses {TRIALS} paired trials with a healer. Cells show threat and damage taken per "
             "second against the saved build.", ""]
    if dropped:
        alone = result["start"]["value"]
        lines += [f"Without {dropped}: its points are spent at level {level}, before the first level-up's. "
                  + (f"Taking it out alone is worth {alone:+.1f}." if abs(alone) >= 0.05 else
                     f"The model has no value for {dropped} itself."), ""]
    head = "| Level | Talent | Build | Value | " + " | ".join(
        f"{m} {'enemy' if m == 1 else 'enemies'}" for m in mobs) + " | Next best at this level |"
    lines += [head, "|---:|---|---|---:|" + "---:|" * len(mobs) + "---|"]
    base = result["base"]
    for s in result["steps"]:
        node = ctx.nodes[s["name"]]
        others = ", ".join(f"{n} {v:+.1f}" for v, n in s["others"][:2]) or "none"
        cells = " | ".join(changes(s["metrics"][m], base[m]) for m in mobs)
        rough = " (rough)" if s["name"] in ROUGH else ""
        lines.append(f"| {s['level']} | {s['name']} {s['rank']}/{node['max']}{rough} | {split(ctx, s['ranks'])} | "
                     f"{s['value']:+.1f} | {cells} | {others} |")
    if result["steps"]:
        last = result["steps"][-1]
        lines += ["", f"Best priority of the level {last['level']} build:", ""]
        lines += [f"- {m} {'enemy' if m == 1 else 'enemies'}: {last['metrics'][m]['order']}" for m in mobs]
    lines += ["", "\"Next best\" is the build's value with that point in place of the one taken. The order is the "
              "one whose builds are worth most summed over the levels, so a point can be worth less now and still "
              "be on the way to a talent that is worth more later.", ""]
    creed = ctx.per.get("Iron Creed")
    notes = []
    if creed:
        notes.append(f"Iron Creed uses {creed[1]:g}% damage reduction per rank.")
    if "Vindication" in ctx.per:
        notes.append("Vindication assumes a 10% chance per landed melee attack for 30 seconds.")
    notes.append("These described enemies have no direct spell casts for Shieldsworn to block.")
    lines += [" ".join(notes), ""]
    rest = unmodeled(ctx)
    if rest:
        lines += ["No value in the model, so never picked: " + ", ".join(rest) + ".", ""]
    return "\n".join(lines)


def make_context(inputs, sv, mobs, length, start, step, shared_cooldown, iron_creed_dr, lam):
    data = model_modes.load_inputs(inputs)
    consts = fpl_common.load_constants()
    db = fpl_sv.load_sv(sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
    base = rt.Character(data, db, consts)
    summary = data["log_summary"]
    return Context(base, mobs, length or summary["pull_s_median"],
                   start if start is not None else summary["start_mana_median_pct"] / 100, step,
                   shared_cooldown, iron_creed_dr, lam)


def probes(ctx, start, points):
    """Builds whose best priorities make the short lists: the start, and the start with Shieldsworn, Iron Creed,
    Sanctified Judgement and Sacred Arbiter added one after the other, where the tree has them."""
    out = [dict(start)]
    ranks = dict(start)
    for name in ("Shieldsworn", "Iron Creed", "Sanctified Judgement", "Sacred Arbiter"):
        if name in ctx.per and points:
            ranks = {**ranks, name: ctx.nodes[name]["max"]}
            out.append(ranks)
    return out


def orders(context_args, to_level=MAX_LEVEL, drop=None, priorities=12, beam=6, end_weight=None, jobs=1):
    """(ctx, level, [(dropped talent or None, plan's result)]) for the export's saved build: the order of the points
    to to_level, and the order with drop's points freed when drop is given. context_args are make_context's.
    Raises ValueError when the tree has no talent named drop."""
    ctx = make_context(*context_args)
    level = int(ctx.base.char["LEVEL"])
    unspent = int((ctx.base.snap.get("talents") or {}).get("unspent") or 0)
    points = max(0, to_level - level) + unspent
    if drop and drop not in ctx.nodes:
        raise ValueError(f"--drop: the tree has no talent named {drop!r}")
    starts = [(None, dict(ctx.saved), points)]
    if drop:
        starts.append((drop, {**ctx.saved, drop: 0}, points + ctx.saved[drop]))
    if priorities:
        shortlist(ctx, [p for _, s, n in starts for p in probes(ctx, s, n)], priorities)
    runner = Runner(ctx, jobs, context_args)
    try:
        return ctx, level, [(dropped, plan(ctx, runner, start, level, n, beam, end_weight, max(level, to_level)))
                            for dropped, start, n in starts]
    finally:
        runner.close()


def nearby(context_args, moves=2, legacy=16, priorities=12, jobs=1):
    """Report text: for the saved point budget and each budget Legacy's Talented ranks add, the build within
    `moves` moved points of the saved one with the most threat and the one that takes least damage, among builds
    no worse than the saved one on both. Rates are means over the fights, per second."""
    ctx = make_context(*context_args)
    talents = ctx.base.snap.get("talents")
    nodes, old = tt.tree(talents)
    level = ctx.base.char["LEVEL"]
    limits = tt.budgets(level, talents["points"] + talents["unspent"], legacy)
    builds = list(tt.candidates(nodes, old, limits, moves))
    if priorities:
        shortlist(ctx, probes(ctx, dict(ctx.saved), 1), priorities)
    runner = Runner(ctx, jobs, context_args)
    try:
        metrics = runner.run([{**ctx.saved, **ranks} for ranks in builds])
    finally:
        runner.close()

    def rates(m):
        return tuple(sum(m[k][key] for k in ctx.mobs) / len(ctx.mobs) for key in ("threat", "taken", "mana"))

    base_metrics = metrics[builds.index(old)]
    if base_metrics is None:
        raise ValueError("the saved build cannot run in every fight")
    base = rates(base_metrics)
    rows: dict[int, list[tuple[dict[str, int], tuple[float, ...], dict]]] = {points: [] for points in limits}
    for ranks, m in zip(builds, metrics):
        if m is not None:
            rows[sum(ranks.values())].append((ranks, rates(m), m))
    t, d, mana = base
    armor = tt.item_armor(ctx.base)
    lines = [f"# Nearby talent builds: {ctx.base.data['selection'].get('instance') or 'export'}", "",
             f"Snapshot #{ctx.base.data['snapshot']['id']}, level {level}, {talents['summary']}, "
             f"{talents['unspent']} unspent. Compared {len(builds)} builds within {moves} moved points, varying "
             + ", ".join(tt.CAPS) + f". Fights: {', '.join(str(m) for m in ctx.mobs)} enemies, {ctx.length:.0f} s, "
             f"{ctx.start:.0%} starting mana.", "",
             f"Saved build: {t:.2f} threat/s, {d:.2f} damage taken/s, {mana:.0f} mean ending mana.", "",
             "Each pick is no worse than the saved build on threat and on damage taken. Threat takes the most "
             "threat, Defense the least damage; ties go to fewer moved points, then more ending mana. Value is "
             "the build against the saved one in Stamina equivalents. A row with more class points assumes "
             f"{legacy} Legacy points with five ranks of Well Rested and the listed Talented ranks; the actual "
             "Legacy allocation is not saved, so check it in game.", "",
             "| Class points | Legacy plan | Goal | Δ threat/s | Δ damage taken/s | Δ end mana | "
             "Value | Rank changes |",
             "|---:|---|---|---:|---:|---:|---:|---|"]
    for points, cost in limits.items():
        plan = f"Talented {cost - 5}/5 ({cost} total, {legacy - cost} left)" if cost else "Saved budget"
        picks = list(tt.winners([(r, x) for r, x, _ in rows[points]], base, old))
        if not picks:
            reason = "No qualifying build" if rows[points] else "No legal build within the move limit"
            lines.append(f"| {points} | {plan} | - | - | - | - | - | {reason} |")
        for goal, (ranks, (nt, nd, nm)) in picks:
            m = next(x for r, _, x in rows[points] if r == ranks)
            lines.append(f"| {points} | {plan} | {goal} | {nt - t:+.2f} | {nd - d:+.2f} | {nm - mana:+.0f} "
                         f"| {value(ctx, m, base_metrics):+.1f} | {tt.changes(old, ranks)} |")
    lines += ["", ("Toughness scales " + f"{armor:g} armor from equipped items, enchants and active set bonuses."
                   if armor else "Item armor is not in the export, so Toughness scales all armor."),
              "The order of the points to level 60 is this script without --nearby.", ""]
    return "\n".join(lines)
