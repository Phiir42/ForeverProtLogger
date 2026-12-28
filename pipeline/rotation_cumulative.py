"""Choose each pull size's ability order from every recorded dungeon pull, weighted toward the current level.

The event simulator measures each order on the same pulls. Every choice carries a comparison with
each ability removed for the rotation report."""
from itertools import permutations
import json
import math
from statistics import median

from pipeline.pull_bands import ABOVE, BANDS, LEVEL_SCALE, PACKS, PROFILE_BANDS, band_of, fought  # noqa: F401  (history.PACKS etc.)
from model.gear_limits import TAKEN_TOLERANCE, VALUE_TOLERANCE  # noqa: F401 (shared decision margins)
from model.pull_rules import BEHIND_PRIOR_SWINGS, band_behind, pull_behind
from pipeline import kill_records, run_windows, upcoming_dungeons


FURY, CRUSADER = "Seal of Fury", "Seal of the Crusader"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT = "Judgement", "Swift Judgement"

LEVEL_GAP = 5       # fpl_refresh passes over runs whose enemies are more than this far below the character
MIN_WEIGHT = 5.0    # weighted pulls a band needs before its order comes from here
SHAPES = 24         # fight shapes simulated per band
MAX_MOBS = 8
# Enemy hit size before armor grows by this share of its log per level: the pooled level curve of
# enemy_profiles.level_curve, 0.04637 on the 36 logs of 7 November to 15 December 2026 (enemy-scan.json of 15
# December). A pull recorded when the character was lower stands for a pull at its current level with its
# enemies' hits grown by the levels between (level_shift). Held out on 8 runs, the planner's mean error in damage
# taken per second against the runs' own pulls went from -9.9% to +1.4% (2-4 attackers) and from -19.1% to -3.8%
# (5+), and at Maraudon from -16% and -20% to +3% and +17% (docs/parser-validation.md, "First visits at level and
# the healer's Prayer of Mending").
HIT_PER_LEVEL = 0.046


def weighted_median(pairs):
    pairs = sorted((v, w) for v, w in pairs if v is not None and w > 0)
    half, total = sum(w for _, w in pairs) / 2, 0
    for value, weight in pairs:
        total += weight
        if total >= half:
            return value
    return None


def alive(row):
    """Enemies to fight that were alive on average over the pull (pull_bands.fought). An enemy with no recorded death
    counts for the whole pull."""
    seconds = row["seconds"]
    lives = [min(e["life"], seconds) if e.get("life") is not None else seconds for e in fought(row["enemies"])]
    return sum(lives) / seconds if lives and seconds > 0 else 1.0


def zone_bases(sessions):
    """Each dungeon's lowest recorded enemy level, from every row: Touch of the Grave's heal is set by it
    (pull_rules.GRAVE_HEAL_EXPONENT)."""
    bases: dict[str, float] = {}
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
    counts: dict[str, list[int]] = {}
    for session in sessions.values():
        for row in session["rows"]:
            band = band_of(row)
            placed = [s for e in row.get("enemies", ()) for s in e.get("sides") or () if s is not None]
            total = counts.setdefault(band, [0, 0])
            total[0] += sum(placed)
            total[1] += len(placed)
    return {band: behind / n for band, (behind, n) in counts.items() if n >= BEHIND_PRIOR_SWINGS}


def weigh(sessions, level):
    """(weight, row) for every usable row of a pull you survived. A session's character level is the highest median
    enemy level seen up to then plus ABOVE, so a later run of a low dungeon reads as over-levelled and is left out. Each row
    carries its dungeon's lowest enemy level as grave_base. Projected sessions take their weight from
    upcoming_dungeons.projected_weights. Each row carries level_weight, the weight its level alone gives, which
    decides whose
    enemies stand for the level (summarize)."""
    recorded = {k: s for k, s in sessions.items() if not s.get("projected")}
    bases, behind = zone_bases(recorded), behind_pools(recorded)
    reached = 0
    out: list[tuple[float, dict]] = []
    projected = upcoming_dungeons.projected_weights(sessions, level)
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
            # A pull you died in stops at your death, so its damage and length are too low for an ordinary estimate.
            if (row["level"] + ABOVE + LEVEL_GAP >= reached and row["seconds"] > 0 and band_of(row)
                    and not row.get("died")):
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
    alone: dict[str, list[tuple[float, float]]] = {}
    packs: dict[str, list[tuple[float, float]]] = {}
    for weight, row in weigh(sessions or {}, level):
        enemies = fought(row["enemies"])
        for enemy in enemies:
            life, name = death_time(enemy), enemy.get("name")
            if name and life is not None and 0 <= life <= row["seconds"] + END_SLACK:
                (alone if len(enemies) == 1 else packs).setdefault(name, []).append((life, weight))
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
    from pipeline import enemy_observations
    kinds = enemy_observations.load_kinds(path.with_name("enemy-kinds.json"), guid)
    enemy_observations.mark(archive["sessions"], kinds=kinds)
    kill_records.repair_wins(archive["sessions"])
    mark_rests(archive["sessions"])
    return archive["sessions"]


def mark_rests(sessions):
    """Give each recorded row `rest`: the seconds from the end of the pull before it in the same dungeon visit to its
    start. The first pull of a visit gets none. Projected rows keep the rest of the row they are built from."""
    for session in sessions.values():
        rows = sorted((r for r in session["rows"] if r.get("t0") is not None), key=lambda r: r["t0"])
        for a, b in zip(rows, rows[1:]):
            if a.get("t1") is not None and a.get("zone") == b.get("zone"):
                b["rest"] = max(0.0, b["t0"] - a["t1"])


def full_groups(sessions):
    """The sessions without the pulls of dungeons visited alone or by two players, for the advice that is given to
    every group. A pull whose group size is unknown stays."""
    return {key: dict(session, rows=[r for r in session["rows"] if not run_windows.small(r.get("group"))])
            for key, session in (sessions or {}).items()}


def planning_sessions(path, guid):
    """history_sessions of full groups plus the projected sessions of unrecorded dungeons (upcoming_dungeons), for the gear scores
    and the ability orders. Validation against the logs uses history_sessions alone."""
    sessions = history_sessions(path, guid)
    if not sessions:
        return sessions
    sessions = full_groups(sessions)
    from pipeline import enemy_observations
    kinds = enemy_observations.load_kinds(path.with_name("enemy-kinds.json"), guid) if path else None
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
    if row.get("rest") is not None:
        shape["rest"] = row["rest"]
    shift = row.get("level_shift") or 0
    # A boss pull's profile label names its boss or bosses ("A + B"); other labels name no enemy.
    shape["bosses"] = tuple(n for n in (row.get("profile") or "").split(" + ") if n)
    if "roster" in row:
        shape["roster"] = [lifted(e, shift) for e in row["roster"]] if shift > 0 else row["roster"]
    if row.get("grave_base"):
        shape["grave_base"] = row["grave_base"] + shift
    # Ogre Dominance stacks carried in from the pull before (history_store.ogre_openings), which a priced trial of the
    # Krol'dok five-piece bonus starts from (gear_trials.ogre_dominance).
    if row.get("ogre_open") and row["ogre_open"][0]:
        shape["ogre"] = tuple(row["ogre_open"])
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
               magic=[(t, amount * grow) for t, amount in enemy.get("magic", ())],
               other=[(t, amount * grow, *rest) for t, amount, *rest in enemy.get("other", ())],
               damage=enemy.get("damage", 0) * grow, peak=enemy.get("peak", 0) * grow)
    if enemy.get("kind") and enemy["kind"].get("hit"):
        out["kind"] = dict(enemy["kind"], hit=enemy["kind"]["hit"] * grow)
    return out


def near_levels(rows):
    """The (weight, row) pairs whose level weight is within LEVEL_GAP levels of the highest among them."""
    if not rows:
        return []
    # The weights are rounded exponentials, so a run exactly LEVEL_GAP levels below can come out a few 1e-17 under the
    # floor. The allowance is far smaller than the 12% between one level and the next.
    floor = max(r.get("level_weight", w) for w, r in rows) * math.exp(-LEVEL_GAP / LEVEL_SCALE) * (1 - 1e-9)
    return [(w, r) for w, r in rows if r.get("level_weight", w) >= floor]


def _sample_shapes(pool, start):
    pool_weight = sum(w for w, _ in pool)
    ordered = sorted(pool, key=lambda x: x[1]["seconds"])
    shapes: list[dict] = []
    seen, target = 0, pool_weight / (2 * SHAPES)
    for w, r in ordered:          # systematic sample by duration, so each shape stands for equal weight
        seen += w
        while seen >= target and len(shapes) < SHAPES:
            shapes.append(pull_shape(r, start))
            target += pool_weight / SHAPES
    return shapes


def summarize(weighted, level, every_pull=None):
    """Per band: the fight shapes to simulate and the enemy the formulas should use. every_pull True or False
    overrides where the shapes come from (pipeline/holdout_runs.py compares the two)."""
    out = {}
    for band in BANDS:
        rows = [(w, r) for w, r in weighted if band_of(r) == band]
        total = sum(w for w, _ in rows)
        if total < MIN_WEIGHT:
            continue
        start = weighted_median((r["mana"] / r["cap"], w)
                                for w, r in rows if r.get("mana") is not None and r.get("cap"))
        # Enemies hit harder each level, so the enemy comes only from pulls within LEVEL_GAP levels of the
        # nearest recorded ones. Fight lengths and sizes use every pull, unless the pulls carry their enemies
        # (a roster): a shape then plays its own enemies, so it comes from the near pulls too. Held out by run,
        # shapes from every pull predicted 37 to 39% less damage taken per second than Maraudon's own pulls, and
        # from the near pulls 16 to 20% less (docs/parser-validation.md, "Whole runs predicted before they were
        # played").
        near = near_levels(rows)
        everywhere = not any("roster" in r for _, r in rows) if every_pull is None else every_pull
        pool = rows if everywhere else near
        shapes = _sample_shapes(pool, start)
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


def candidates(actions, opener):
    """Orders in cast order. With the Crusader opener, Fury follows the first Judgement: both Judgements are
    held while Crusader's debuff is on the target and Fury is not up."""
    judgements = [n for n in (JUDGE, SWIFT) if n in actions]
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
                yield [*judgements, *order], reserve, False
                if opener and CRUSADER in actions and FURY in pool and JUDGE in actions:
                    rest = [n for n in order if n != FURY]
                    yield [CRUSADER, JUDGE, FURY, *judgements[1:], *rest], reserve, True


def removal(row, name):
    """The matching order after removing an ability and its dependent rules."""
    crusader = row["crusader"] and name not in (CRUSADER, JUDGE, FURY)
    names = tuple(n for n in row["priority"] if n != name and not (name == JUDGE and n == SWIFT)
                  and (crusader or n != CRUSADER))
    return names, row["reserve"] and GROUND in names and SHIELD in names, crusader


def ground_price(rows):
    """Threat per extra mana on 2-4 attackers. Compare total threat per pull because kill times can change."""
    def top(used):
        group = [r for r in rows if (GROUND in r["priority"]) == used and not r["crusader"]]
        return max(group, key=lambda r: r["threat"]) if group else None

    a, b = top(True), top(False)
    if not a or not b or a["spend"] - b["spend"] < 1:
        return None
    return (a["threat"] * a["seconds"] - b["threat"] * b["seconds"]) / (a["spend"] - b["spend"])


def faults(best, without, actions, select):
    """Use the same survival, threat and damage comparison for a removal as for the order."""
    found = []
    if SHIELD in actions and SHIELD not in best["priority"]:
        found.append("Holy Shield is known but not in the order")
    for name in (GROUND, STRIKE):
        if name in without and select([best, without[name]]) is not best:
            found.append(f"dropping {name} wins the event comparison")
    return found


def choose(rows, actions, measure, select, mana_value):
    """Only consistent orders can win. Every optional removal is itself in the search."""
    def priced(row):
        return dict(row, value=row["threat"] - mana_value * row["spend"] / row["seconds"])

    lookup = {(tuple(r["priority"]), r["reserve"], r["crusader"]): priced(r) for r in rows}

    def omit(row, name):
        key = removal(row, name)
        if key not in lookup:
            order, reserve, crusader = key
            lookup[key] = priced(dict(measure(order, reserve), crusader=crusader))
        return lookup[key]

    consistent = []
    for r in list(lookup.values()):
        without = {n: omit(r, n) for n in (GROUND, STRIKE) if n in r["priority"]}
        if not faults(r, without, actions, select):
            consistent.append(r)
    # The documented tie order keeps more abilities, then less damage and earlier Holy Shield.
    consistent.sort(key=lambda r: (-len(r["priority"]), r["taken"],
                                   r["priority"].index(SHIELD) if SHIELD in r["priority"] else 99, -r["value"]))
    best = select(consistent)
    return best, {n: omit(best, n) for n in best["priority"] if n != SWIFT}


def build(sessions, level, setup, select):
    """Measure every order with the same event trials. The 2-4 band prices mana for every band."""
    weighted = weigh(sessions, level)
    kept = carry(sessions) or 0.0
    out = dict(carry=kept, mana_value=0.0, bands={}, rows_used=len(weighted),
               projected=upcoming_dungeons.summary(sessions, level))
    for name, summary in summarize(weighted, level).items():
        if not summary["shapes"] or None in summary["fight"].values():
            continue
        actions, measure, sample = setup(weighted, name, summary)
        # Moving Fury behind Judgement makes multiple boss permutations identical.
        unique = dict.fromkeys((tuple(order), reserve, opener)
                               for order, reserve, opener in candidates(actions, name == "Single boss"))
        rows = [dict(measure(order, reserve), crusader=opener) for order, reserve, opener in unique]
        if name == "2-4 attackers":
            price = ground_price(rows)
            if price is not None:
                out.update(mana_value=kept * max(0.0, price), ground_price=price)
        best, without = choose(rows, actions, measure, select, out["mana_value"])
        out["bands"][name] = dict({k: v for k, v in summary.items() if k != "shapes"}, shapes=len(sample["shapes"]),
                                  measured_pulls=sample["pulls"], choice=best, candidates=len(rows), without=without,
                                  faults=faults(best, without, actions, select))
    return out


def report(result, band_lines=None):
    """The "Orders from all recorded dungeon pulls" section: the weighting and level rules, the mana carried between
    pulls and its value, the selection rule, the projected dungeon lines, then each band. band_lines(band) adds the
    event simulator's lines to a band (event_report.band_lines)."""
    lines = ["", "## Orders from all recorded dungeon pulls", "",
             f"{result['rows_used']} pulls from every log and the projected dungeons below, weighted "
             f"by exp(-levels ago / {LEVEL_SCALE}); pulls whose "
             f"enemies were more than {LEVEL_GAP} levels below the character at the time are left out. The "
             f"character's level in a session is estimated as the highest median enemy level seen so far plus {ABOVE}.",
             "", f"Mana carried into the next pull: {result['carry']:.2f} of what is left (least-squares slope over "
             "consecutive pulls). Unspent mana is valued at "
             f"{result['mana_value']:.2f} threat per mana: that share times Consecration's return on 2-4 attackers.",
             "", "The event simulator compares survival cost in healer mana, then threat net of mana, then damage. "
             "Each optional ability must also pass the same comparison against removing it.", ""]
    lines += upcoming_dungeons.lines(result.get("projected"))
    for band, b in result["bands"].items():
        c, f = b["choice"], b["fight"]
        lines += [f"### {band}", "",
                  f"{b['pulls']} pulls, weight {b['weight']:.0f}. Median {b['seconds']:.0f} s, "
                  f"{b['mobs']} enemies alive "
                  f"on average, starting mana {b['start']:.0%}. Enemy level {f['MOB_LVL']:g}, {f['MOB_RAW_HIT']:g} per "
                  f"swing before armor, one swing per {f['MOB_SPEED']:.2f} s from each living enemy.", "",
                  "Order: " + " > ".join(c["priority"]) + (". Holy Shield's mana is kept before Consecration."
                                                          if c["reserve"] else "."),
                  f"{c['threat']:.0f} threat per second, {c['taken']:.1f} damage taken per pull, {c['spend']:.0f} "
                  f"mana per pull, over {b['shapes']} shapes from {b['measured_pulls']} pulls "
                  f"and {b['candidates']} orders.", "",
                  "| Without | Threat | Damage taken | Mana per pull |", "|---|---:|---:|---:|"]
        for name, row in b["without"].items():
            if row:
                name = "Both Judgements" if name == JUDGE else name
                lines.append(f"| {name} | {(row['threat'] / c['threat'] - 1) if c['threat'] else 0:+.1%} | "
                             f"{(row['taken'] / c['taken'] - 1) if c['taken'] else 0:+.1%} | "
                             f"{row['spend'] - c['spend']:+.0f} |")
        lines += ["", "Consistency check: " + ("passed." if not b["faults"] else "FAILED: "
                                               + "; ".join(b["faults"]) + "."),
                  ""]
        if band_lines:
            lines.extend(band_lines(b))
    return "\n".join(lines)
