"""Choose each pull size's ability order from every recorded dungeon pull, weighted toward the current level.

The objective follows the tank's priorities in order: damage taken first, then threat with unspent mana valued
at what the next pull would buy with it. Each choice carries the numbers behind it for the rotation report."""
from itertools import permutations
import json
import math
from statistics import median

from pull_rules import BEHIND_PRIOR_SWINGS, band_behind, pull_behind
from rotation_search import run_priority

# The pull-size bands of trash pulls, by the number of enemies attacking you.
PACKS = ("1 attacker", "2-4 attackers", "5+ attackers")

FURY, CRUSADER = "Seal of Fury", "Seal of the Crusader"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT = "Judgement", "Swift Judgement"
BANDS = ("2-4 attackers", "1 attacker", "5+ attackers", "Single boss")   # 2-4 first: it prices unspent mana
PROFILE_BANDS = {"Solo": "1 attacker", "2–4": "2-4 attackers", "5+": "5+ attackers"}

# Levels between the character and a dungeon's median enemy when the run was at level. Zul'Farrak on 8 December:
# median enemy 45 against a level 47 snapshot. The logs do not carry the player's level, so earlier sessions use it.
ABOVE = 2
LEVEL_GAP = 5       # fpl_refresh passes over runs whose enemies are more than this far below the character
LEVEL_SCALE = 8     # levels after which a pull counts 1/e as much
MIN_WEIGHT = 5.0    # weighted pulls a band needs before its order comes from here
SHAPES = 24         # fight shapes simulated per band
# Plans whose damage taken differs by less than this share count as equal for survival. A judgement, not a
# measurement: the rotation controls 7 to 18% of the damage taken, and a 2% difference is below the pull-to-pull
# spread of the healing received.
TAKEN_TOLERANCE = 0.02
# Orders within this share of the best value count as tied. The tie goes to the order that keeps more
# abilities, so one is dropped only when that gains more than the model can resolve, then to less damage taken
# and an earlier Holy Shield. Reordering the same abilities moves threat by under 1% in every band, well inside the
# formulas' 5 to 19% error against the logs (docs/parser-validation.md).
VALUE_TOLERANCE = 0.01
MAX_MOBS = 8
# Enemy hit size before armor grows by this share of its log per level: the pooled level curve of
# enemy_profiles.level_curve, 0.04637 on the 36 logs of 7 November to 15 December 2026 (enemy-scan.json of 15
# December). A pull recorded when the character was lower stands for a pull at its current level with its
# enemies' hits grown by the levels between (level_shift). Held out on 8 runs, the planner's mean error in damage
# taken per second against the runs' own pulls went from -9.9% to +1.4% (2-4 attackers) and from -19.1% to -3.8%
# (5+), and at Maraudon from -16% and -20% to +3% and +17% (docs/parser-validation.md, "First visits at level and
# the healer's Prayer of Mending").
HIT_PER_LEVEL = 0.046


def band_of(row):
    return PROFILE_BANDS.get(row["profile"], "Single boss")


def weighted_median(pairs):
    pairs = sorted((v, w) for v, w in pairs if v is not None and w > 0)
    half, total = sum(w for _, w in pairs) / 2, 0
    for value, weight in pairs:
        total += weight
        if total >= half:
            return value
    return None


def alive(row):
    """Enemies alive on average over the pull. An enemy with no recorded death counts for the whole pull."""
    seconds = row["seconds"]
    lives = [min(e["life"], seconds) if e.get("life") is not None else seconds for e in row["enemies"]]
    return sum(lives) / seconds if lives and seconds > 0 else 1.0


def zone_bases(sessions):
    """Each dungeon's lowest recorded enemy level, from every row: Touch of the Grave's heal is set by it
    (pull_rules.GRAVE_HEAL_EXPONENT)."""
    bases = {}
    for session in sessions.values():
        for row in session["rows"]:
            levels = [u["level"] for u in row.get("roster") or row.get("enemies", ()) if (u.get("level") or 0) > 0]
            low = min(levels) if levels else row.get("level")
            if row.get("zone") and low:
                bases[row["zone"]] = min(low, bases.get(row["zone"], low))
    return bases


def behind_pools(sessions):
    """{band: share of the placed enemy swings that came from behind you} over every recorded row, for bands with
    at least BEHIND_PRIOR_SWINGS placed swings. Where the attacker stood does not depend on its level, so every
    pull counts the same."""
    counts = {}
    for session in sessions.values():
        for row in session["rows"]:
            band = band_of(row)
            placed = [s for e in row.get("enemies", ()) for s in e.get("sides") or () if s is not None]
            total = counts.setdefault(band, [0, 0])
            total[0] += sum(placed)
            total[1] += len(placed)
    return {band: behind / n for band, (behind, n) in counts.items() if n >= BEHIND_PRIOR_SWINGS}


def projected_weights(sessions, level):
    """{session key: weight per pull} for the projected dungeons (upcoming_dungeons) that count at this level. A
    dungeon counts when the level it is run at, its median trash level plus ABOVE, is within PROJECT_RANGE of the
    character; its weight falls with that distance as a recorded session's does, and the dungeons in range share
    PROJECTED_SHARE between them."""
    import upcoming_dungeons as up
    near = {key: abs(s["typical"] + ABOVE - level) for key, s in sessions.items()
            if s.get("projected") and abs(s["typical"] + ABOVE - level) <= up.PROJECT_RANGE}
    return {key: up.PROJECTED_SHARE * math.exp(-gap / LEVEL_SCALE) / len(near) for key, gap in near.items()}


def weigh(sessions, level):
    """(weight, row) for every usable row. A session's character level is the highest median enemy level seen
    up to then plus ABOVE, so a later run of a low dungeon reads as over-levelled and is left out. Each row
    carries its dungeon's lowest enemy level as grave_base. Projected sessions take their weight from
    projected_weights. Each row carries level_weight, the weight its level alone gives, which decides whose
    enemies stand for the level (summarize)."""
    recorded = {k: s for k, s in sessions.items() if not s.get("projected")}
    bases, behind = zone_bases(recorded), behind_pools(recorded)
    reached, out = 0, []
    projected = projected_weights(sessions, level)
    for key in sorted(sessions):
        if sessions[key].get("projected"):
            weight = projected.get(key)
            if weight:
                gap = math.exp(-abs(sessions[key]["typical"] + ABOVE - level) / LEVEL_SCALE)
                out.extend((weight, dict(row, session=key, level_offset=row["level"] - level, level_weight=gap,
                                         grave_base=sessions[key]["base"], behind_prior=behind.get(band_of(row))))
                           for row in sessions[key]["rows"] if row.get("level") and row["seconds"] > 0
                           and band_of(row))
            continue
        rows = [r for r in sessions[key]["rows"] if r.get("level")]
        if not rows:
            continue
        typical = median(r["level"] for r in rows)
        reached = min(level, max(reached, typical + ABOVE))
        weight = math.exp(-(level - reached) / LEVEL_SCALE)
        for row in rows:
            if row["level"] + ABOVE + LEVEL_GAP >= reached and row["seconds"] > 0 and band_of(row):
                out.append((weight, dict(row, session=key, level_offset=row["level"] - reached,
                                         level_shift=level - reached, grave_base=bases.get(row.get("zone")),
                                         level_weight=weight, behind_prior=behind.get(band_of(row)))))
    return out


# An enemy fought alone dies sooner than the same enemy in a pack, where the group's damage is split. On the 60
# names killed both alone and in packs (dungeon history of 15 December, weighted toward level 49 or 50), the
# weighted median of (median life alone / median life in packs) is 0.546. Scaled by it, the pack lifetimes put 45
# of the 60 names on the same side of the 15 s Crusader line as their kills alone; unscaled, 20 (docs/parser-
# validation.md, "Crusader opener and enemy lifetimes").
ALONE_RATIO = 0.546
# The killing blow can land after the pull's recorded end, which is taken from the last swing or cast: 0.15 and
# 0.43 s after it on the two Primordial Behemoths killed alone on 15 December. A judgement for the bound.
END_SLACK = 1.0


def death_time(enemy):
    """Seconds from first contact to death: the recorded death, else the time of the single killing blow (the
    log's overkill field is 0 or more only on the blow that kills). On 3,807 enemies with both, the killing blow
    came a median 0.017 s before the death record."""
    if enemy.get("life") is not None:
        return enemy["life"]
    hits = enemy.get("health_events") or ()
    if hits and hits[-1][3] >= 0 and all(hit[3] < 0 for hit in hits[:-1]) and enemy.get("first") is not None:
        return hits[-1][0] - enemy["first"]
    return None


def lifetimes(sessions, level):
    """Expected seconds each enemy lives when it is the only enemy, by name, across eligible pulls: the weighted
    median of its kills alone, else the weighted median of its kills in packs times ALONE_RATIO. kills counts
    every kill and alone the kills alone. The addon's Crusader opener on single enemies reads it."""
    alone, packs = {}, {}
    for weight, row in weigh(sessions or {}, level):
        for enemy in row["enemies"]:
            life, name = death_time(enemy), enemy.get("name")
            if name and life is not None and 0 <= life <= row["seconds"] + END_SLACK:
                (alone if len(row["enemies"]) == 1 else packs).setdefault(name, []).append((life, weight))
    out = {}
    for name in alone.keys() | packs.keys():
        solo, pack = alone.get(name, []), packs.get(name, [])
        seconds = weighted_median(solo) if solo else weighted_median(pack) * ALONE_RATIO
        out[name] = dict(seconds=seconds, kills=len(solo) + len(pack), alone=len(solo))
    return out


def history_sessions(path, guid):
    """The dungeon history's sessions for this character, or None."""
    try:
        archive = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if archive.get("guid") != guid or archive.get("version") != 3:
        return None
    import enemy_profiles
    enemy_profiles.mark(archive["sessions"], kinds=enemy_profiles.load_kinds(path.with_name("enemy-kinds.json"), guid))
    return archive["sessions"]


def planning_sessions(path, guid):
    """history_sessions plus the projected sessions of unrecorded dungeons (upcoming_dungeons), for the gear scores
    and the ability orders. Validation against the logs uses history_sessions alone."""
    sessions = history_sessions(path, guid)
    if not sessions:
        return sessions
    import enemy_profiles
    import upcoming_dungeons
    kinds = enemy_profiles.load_kinds(path.with_name("enemy-kinds.json"), guid) if path else None
    return dict(sessions, **upcoming_dungeons.projected_sessions(sessions, kinds))


def carry(sessions):
    """Share of a pull's ending mana that the next pull starts with beyond what it would have had anyway: the
    least-squares slope of the next start on this end, both as fractions of the pool. Recorded sessions only."""
    xs, ys = [], []
    for session in sessions.values():
        if session.get("projected"):
            continue
        rows = sorted(session["rows"], key=lambda r: r["t0"])
        for a, b in zip(rows, rows[1:]):
            if a.get("end") is not None and b.get("mana") is not None and a.get("cap") and b.get("cap"):
                xs.append(a["end"] / a["cap"])
                ys.append(b["mana"] / b["cap"])
    if len(xs) < 20:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mx) ** 2 for x in xs)
    return max(0.0, min(1.0, sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / spread)) if spread else None


# First logs with the 100% Seal of Fury tooltip after the December tuning (docs/parser-validation.md).
FURY_TUNING = "2026-12-05"


def fury_ratio(rows):
    """Weight both sums by level. Each grant contributes its own hit, including critical hits."""
    pairs = [(w, r["lf"]) for w, r in rows if r.get("lf") and r.get("start", "") >= FURY_TUNING]
    damage = sum(w * p["damage"] for w, p in pairs)
    return dict(share=sum(w * p["shield"] for w, p in pairs) / damage if damage else None,
                grants=sum(p["n"] for _, p in pairs))


def pull_shape(row, start):
    """Initial mana fraction and exposure for a single historical pull."""
    fraction = row["mana"] / row["cap"] if row.get("mana") is not None and row.get("cap") else start
    shape = dict(seconds=row["seconds"], mobs=max(1, min(MAX_MOBS, round(alive(row)))),
                 start=min(1.0, fraction if fraction is not None else 1.0),
                 other_hits=tuple(map(tuple, row.get("other_hits", ()))))
    shift = row.get("level_shift") or 0
    if "roster" in row:
        shape["roster"] = [lifted(e, shift) for e in row["roster"]] if shift > 0 else row["roster"]
    if row.get("grave_base"):
        shape["grave_base"] = row["grave_base"] + shift
    # Swings the simulation adds past the recorded ones, and recorded swings with no position, come from behind
    # at the pull's own share shrunk toward its band's (pull_rules.pull_behind).
    enemies = row.get("roster") or row.get("enemies") or ()
    prior = row.get("behind_prior")
    if prior is None:
        prior = band_behind(len(enemies) or shape["mobs"])
    shape["behind"] = pull_behind([s for e in enemies for s in e.get("sides") or ()], prior)
    return shape


def lifted(enemy, shift):
    """A recorded enemy as it would be `shift` levels higher: its level raised, and its melee and spell hits grown by
    HIT_PER_LEVEL per level. Health and the group's hits on it stay, so it dies when it did in the log (the
    character's and the group's damage grow with the enemies' health, as upcoming_dungeons assumes)."""
    grow = math.exp(HIT_PER_LEVEL * shift)
    out = dict(enemy, level=enemy["level"] + shift if enemy.get("level") else enemy.get("level"),
               raw=enemy["raw"] * grow if enemy.get("raw") else enemy.get("raw"),
               swing_bases=[b * grow if b else b for b in enemy.get("swing_bases", ())],
               other=[(t, amount * grow, *rest) for t, amount, *rest in enemy.get("other", ())],
               damage=enemy.get("damage", 0) * grow, peak=enemy.get("peak", 0) * grow)
    if enemy.get("kind") and enemy["kind"].get("hit"):
        out["kind"] = dict(enemy["kind"], hit=enemy["kind"]["hit"] * grow)
    return out


def near_levels(rows):
    """The (weight, row) pairs whose level weight is within LEVEL_GAP levels of the highest among them."""
    if not rows:
        return []
    floor = max(r.get("level_weight", w) for w, r in rows) * math.exp(-LEVEL_GAP / LEVEL_SCALE)
    return [(w, r) for w, r in rows if r.get("level_weight", w) >= floor]


def summarize(weighted, level, every_pull=None):
    """Per band: the fight shapes to simulate and the enemy the formulas should use. every_pull True or False
    overrides where the shapes come from (pipeline/holdout_runs.py compares the two)."""
    out = {}
    for band in BANDS:
        rows = [(w, r) for w, r in weighted if band_of(r) == band]
        total = sum(w for w, _ in rows)
        if total < MIN_WEIGHT:
            continue
        start = weighted_median((r["mana"] / r["cap"], w) for w, r in rows if r.get("mana") is not None and r.get("cap"))
        # Enemies hit harder each level, so the enemy comes only from pulls within LEVEL_GAP levels of the
        # nearest recorded ones. Fight lengths and sizes use every pull, unless the pulls carry their enemies
        # (a roster): a shape then plays its own enemies, so it comes from the near pulls too. Held out by run,
        # shapes from every pull predicted 37 to 39% less damage taken per second than Maraudon's own pulls, and
        # from the near pulls 16 to 20% less (docs/parser-validation.md, "Whole runs predicted before they were
        # played").
        near = near_levels(rows)
        everywhere = not any("roster" in r for _, r in rows) if every_pull is None else every_pull
        pool = rows if everywhere else near
        pool_weight = sum(w for w, _ in pool)
        ordered = sorted(pool, key=lambda x: x[1]["seconds"])
        shapes, seen, target = [], 0, pool_weight / (2 * SHAPES)
        for w, r in ordered:          # systematic sample by duration, so each shape stands for equal weight
            seen += w
            while seen >= target and len(shapes) < SHAPES:
                shapes.append(pull_shape(r, start))
                target += pool_weight / SHAPES
        swings = [(w, r) for w, r in near if r.get("swings")]
        mob_seconds = sum(w * alive(r) * r["seconds"] for w, r in swings)
        attempts = sum(w * r["swings"] for w, r in swings)
        out[band] = dict(
            pulls=len(rows), weight=total, shapes=shapes, light=fury_ratio(rows),
            seconds=weighted_median((r["seconds"], w) for w, r in rows),
            mobs=max(1, min(MAX_MOBS, round(weighted_median((alive(r), w) for w, r in rows)))),
            start=start,
            fight=dict(MOB_LVL=level + weighted_median((r["level_offset"], w) for w, r in near),
                       MOB_RAW_HIT=weighted_median((r["raw"] * math.exp(HIT_PER_LEVEL * (r.get("level_shift") or 0)), w)
                                                   for w, r in near if r.get("raw") is not None),
                       MOB_SPEED=mob_seconds / attempts if attempts else None))
    return out


def simulate(rules, names, shape, *, reserve=False, crusader=False):
    """One order on one fight shape with the seal already cast before the pull, as the addon advises."""
    keep = {GROUND: rules.actions[SHIELD].cost} if reserve and SHIELD in rules.actions else {}
    extra = {}
    if rules.melee_swing_seconds:
        count = int(shape["seconds"] / rules.melee_swing_seconds)
        extra["crusader_refresh_times"] = [k * rules.melee_swing_seconds for k in range(1, count + 1)]
    start = shape["start"] * rules.max_mana
    result = run_priority(rules, shape["seconds"], start, [n for n in names if n in rules.actions], mana_reserve=keep,
                          shield_window=5, target_counts=[(0, shape["mobs"])],
                          initial_seal=CRUSADER if crusader else FURY, initial_seal_remaining=28, **extra)
    taken = result.damage_taken if rules.base_damage_per_second else 0.0
    return result.threat, taken, start - result.mana_remaining


def candidates(actions, opener):
    """Orders in cast order. With the Crusader opener, Fury follows the first Judgement: both Judgements are
    held while Crusader's debuff is on the target and Fury is not up."""
    core = [n for n in (SHIELD, STRIKE, FURY, GROUND) if n in actions]
    # Holy Shield and Seal of Fury stay in every order: the shield is the rotation's defense, and the seal table
    # decides which seal is up, so the list only places Fury's refresh.
    optional = [n for n in (GROUND, STRIKE) if n in core]
    for dropped in ((), *((n,) for n in optional), tuple(optional) if len(optional) == 2 else None):
        if dropped is None:
            continue
        pool = [n for n in core if n not in dropped]
        use_ground = GROUND in pool
        for order in permutations(pool):
            for reserve in ((False, True) if use_ground and SHIELD in pool else (False,)):
                yield [JUDGE, SWIFT, *order], reserve, False
                if opener and CRUSADER in actions and FURY in pool:
                    rest = [n for n in order if n != FURY]
                    yield [CRUSADER, JUDGE, FURY, SWIFT, *rest], reserve, True


class Band:
    """One band's fight shapes and the simulator rules for each enemy count."""

    def __init__(self, name, summary, rules_for):
        self.name, self.summary, self.shapes = name, summary, summary["shapes"]
        self.rules_for, self.rules = rules_for, {}
        self.seconds = sum(s["seconds"] for s in self.shapes)

    def at(self, mobs):
        if mobs not in self.rules:
            self.rules[mobs] = self.rules_for(mobs, self.summary["fight"])
        return self.rules[mobs]

    def total(self, names, reserve=False, crusader=False):
        """Threat and damage taken per second of combat, and mana spent per pull, over every shape."""
        sums = [0.0, 0.0, 0.0]
        for shape in self.shapes:
            for i, value in enumerate(simulate(self.at(shape["mobs"]), names, shape, reserve=reserve, crusader=crusader)):
                sums[i] += value
        return dict(priority=names, reserve=reserve, crusader=crusader, threat=sums[0] / self.seconds,
                    taken=sums[1] / self.seconds, spend=sums[2] / len(self.shapes))

    def choose(self, mana_value):
        """The order for this band and every candidate's totals."""
        # The boss order tests Crusader. The client checks classification and the named lifetime before use
        # (docs/parser-validation.md, 13 December, single-target threat by duration).
        rows = [self.total(*c) for c in candidates(self.at(1).actions, self.name == "Single boss")]
        least = min(r["taken"] for r in rows)
        safe = [r for r in rows if r["taken"] <= least * (1 + TAKEN_TOLERANCE) + 1e-9]
        per_second = len(self.shapes) / self.seconds          # mana per pull to mana per second of combat
        for r in rows:
            r["value"] = r["threat"] - mana_value * r["spend"] * per_second
        # Adding Holy Strike can change the cost of keeping Consecration, and vice versa.
        # Both single removals already occur in the search. Check them before accepting
        # an extension outside the original survival tolerance.
        lookup = {(tuple(r["priority"]), r["reserve"], r["crusader"]): r for r in rows}

        def consistent(row):
            without = {name: lookup[removal(row, name)] for name in (GROUND, STRIKE) if name in row["priority"]}
            return not faults(row, without, self.at(1).actions, mana_value * per_second)

        top = max(r["value"] for r in safe)
        tied = [r for r in safe if r["value"] >= top - abs(top) * VALUE_TOLERANCE]
        best = min(tied, key=lambda r: (-len(r["priority"]), round(r["taken"], 6), r["priority"].index(SHIELD) if SHIELD in r["priority"]
                                        else 99, -r["value"]))
        # The limit above is measured from the single least-damage order, so an order can miss it by a fraction
        # of a point. Dropping an ability is justified only when the same abilities without it take more than
        # the tolerance less damage: the simulator's damage taken is 12% off per pull against the logs
        # (docs/parser-validation.md), so a smaller difference between two orders is a tie, and ties keep the
        # ability.
        while True:
            longer = [r for r in rows if r["crusader"] == best["crusader"]
                      and len(r["priority"]) == len(best["priority"]) + 1 and set(best["priority"]) < set(r["priority"])
                      and r["taken"] <= best["taken"] * (1 + TAKEN_TOLERANCE)
                      and r["value"] >= best["value"] - abs(best["value"]) * VALUE_TOLERANCE
                      and consistent(r)]
            if not longer:
                return best, rows, least
            best = max(longer, key=lambda r: (r["value"], -r["taken"]))

    def without(self, best, name):
        """The chosen order with one ability removed: what that ability is worth in this band."""
        names, reserve, crusader = removal(best, name)
        return self.total(list(names), reserve, crusader)


def removal(row, name):
    """The matching order after removing an ability and its dependent rules."""
    crusader = row["crusader"] and name not in (CRUSADER, JUDGE, FURY)
    names = tuple(n for n in row["priority"] if n != name and not (name == JUDGE and n == SWIFT)
                  and (crusader or n != CRUSADER))
    return names, row["reserve"] and GROUND in names and SHIELD in names, crusader


def ground_price(rows, seconds):
    """Threat per mana of Consecration: the best order with it against the best without it."""
    def top(used):
        group = [r for r in rows if (GROUND in r["priority"]) == used and not r["crusader"]]
        return max(group, key=lambda r: r["threat"]) if group else None
    with_ground, without = top(True), top(False)
    if not with_ground or not without or with_ground["spend"] - without["spend"] < 1:
        return None
    return (with_ground["threat"] - without["threat"]) * seconds / (with_ground["spend"] - without["spend"])


def build(sessions, level, rules_for):
    """Orders for every band with enough weighted pulls, plus the evidence for the report."""
    weighted = weigh(sessions, level)
    kept = carry(sessions) or 0.0
    import upcoming_dungeons
    out = dict(carry=kept, mana_value=0.0, bands={}, rows_used=len(weighted),
               projected=upcoming_dungeons.summary(sessions, level))
    for name, summary in summarize(weighted, level).items():
        if not summary["shapes"] or None in summary["fight"].values():
            continue
        band = Band(name, summary, rules_for)
        best, rows, least = band.choose(out["mana_value"])
        if name == "2-4 attackers":
            # Mana left after a pull is worth what the next pull's least efficient purchase returns, times the
            # share that carries over. On packs that purchase is Consecration.
            price = ground_price(rows, band.seconds / len(band.shapes))
            if price:
                out.update(mana_value=kept * max(0.0, price), ground_price=price)
                best, rows, least = band.choose(out["mana_value"])
        without = {n: band.without(best, n) for n in best["priority"] if n != SWIFT}
        per_second = len(band.shapes) / band.seconds
        out["bands"][name] = dict({k: v for k, v in summary.items() if k != "shapes"}, shapes=len(summary["shapes"]),
                                  choice=best, least_taken=least, candidates=len(rows), without=without,
                                  faults=faults(best, without, band.at(1).actions, out["mana_value"] * per_second))
    return out


def faults(best, without, actions, mana_per_second):
    """Ways the chosen order contradicts what each ability is worth. An empty list is the expected result:
    anything here means the choice and the per-ability numbers disagree and the order should not be trusted."""
    found = []
    if SHIELD in actions and SHIELD not in best["priority"]:
        found.append("Holy Shield is known but not in the order")
    value = best["threat"] - mana_per_second * best["spend"]
    for name, row in without.items():
        if name not in (GROUND, STRIKE):
            continue            # the others are in every order (candidates), so the table reports them only
        if row["taken"] < best["taken"] * (1 - TAKEN_TOLERANCE):
            found.append(f"dropping {name} lowers damage taken by more than {TAKEN_TOLERANCE:.0%}")
        elif (row["taken"] <= best["taken"] * (1 + TAKEN_TOLERANCE)
              and row["threat"] - mana_per_second * row["spend"] > value + abs(value) * VALUE_TOLERANCE):
            found.append(f"dropping {name} raises threat net of mana")
    return found


def report(result):
    """The "Orders from all recorded dungeon pulls" section: the weighting and level rules, the mana carried between
    pulls and its value, the selection rule, then the projected dungeon lines."""
    lines = ["", "## Orders from all recorded dungeon pulls", "",
             f"{result['rows_used']} pulls from every log and the projected dungeons below, weighted by exp(-levels ago / {LEVEL_SCALE}); pulls whose "
             f"enemies were more than {LEVEL_GAP} levels below the character at the time are left out. The "
             f"character's level in a session is estimated as the highest median enemy level seen so far plus {ABOVE}.",
             "", f"Mana carried into the next pull: {result['carry']:.2f} of what is left (least-squares slope over "
             "consecutive pulls). Unspent mana is valued at "
             f"{result['mana_value']:.2f} threat per mana: that share times Consecration's return on 2-4 attackers.",
             "", "The order is the one with the most threat net of mana among the orders whose damage taken is within "
             f"{TAKEN_TOLERANCE:.0%} of the least. An ability that order leaves out is put back when the order "
             f"with it takes at most {TAKEN_TOLERANCE:.0%} more damage than the one without it and its threat net "
             f"of mana is not more than {VALUE_TOLERANCE:.0%} lower.", ""]
    import upcoming_dungeons
    lines += upcoming_dungeons.lines(result.get("projected"))
    for band, b in result["bands"].items():
        c, f = b["choice"], b["fight"]
        lines += [f"### {band}", "",
                  f"{b['pulls']} pulls, weight {b['weight']:.0f}. Median {b['seconds']:.0f} s, {b['mobs']} enemies alive "
                  f"on average, starting mana {b['start']:.0%}. Enemy level {f['MOB_LVL']:g}, {f['MOB_RAW_HIT']:g} per "
                  f"swing before armor, one swing per {f['MOB_SPEED']:.2f} s from each living enemy.", "",
                  "Order: " + " > ".join(c["priority"]) + (". Holy Shield's mana is kept before Consecration."
                                                          if c["reserve"] else "."),
                  f"{c['threat']:.0f} threat per second, {c['taken']:.1f} damage taken per second, {c['spend']:.0f} "
                  f"mana per pull, over {b['shapes']} fight shapes and {b['candidates']} orders.", "",
                  "| Without | Threat | Damage taken | Mana per pull |", "|---|---:|---:|---:|"]
        for name, row in b["without"].items():
            if row:
                name = "Both Judgements" if name == JUDGE else name
                lines.append(f"| {name} | {row['threat'] / c['threat'] - 1:+.1%} | "
                             f"{(row['taken'] / c['taken'] - 1) if c['taken'] else 0:+.1%} | "
                             f"{row['spend'] - c['spend']:+.0f} |")
        lines += ["", "Consistency check: " + ("passed." if not b["faults"] else "FAILED: " + "; ".join(b["faults"]) + "."),
                  ""]
        if b.get("event"):
            import live_encounters
            lines.extend(live_encounters.lines(b["event"]))
        if b.get("checks"):
            import live_encounters
            lines.extend(live_encounters.check_lines(b["checks"]))
            lines.append("")
    return "\n".join(lines)
