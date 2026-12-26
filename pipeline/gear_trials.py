"""Compare rate and event stat changes on the cumulative rotation's melee pulls."""
from dataclasses import replace
from functools import partial
import math

from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history
from pipeline import enemy_lifetimes
from pipeline import live_encounters
from pipeline import sampling_errors
from model.item_lines import EYE_HIT
from model.pull_rules import FIVE_SECONDS, SPIRIT_LEAD, regen

ps, rt = replay.ps, replay.theory


def changed(setup, delta, step):
    """Apply the rate model's item conversion to a sheet whose displayed chances already include Defense."""
    c, a = setup.char.copy(), setup.values.copy()
    for key, value in delta.items():
        if key not in ("BV", "SCRIT"):
            c[key] += step * value
    # Incoming table in pull_sim uses sheet chances plus level difference, and DEF for miss and crit.
    for key in ("DODGE", "PARRY", "BLOCK"):
        c[key] += 0.04 * step * delta.get("DEF", 0)
    a["BV_OFFSET"] += step * delta.get("BV", 0)
    if c.get("HOLY_CRIT") is not None:
        c["HOLY_CRIT"] += step * delta.get("INT", 0) / a["INT_PER_SPELL_CRIT"]
    elif "SCRIT" in delta:
        c["HOLY_CRIT"] = c["CRIT"] + c["INT"] / a["INT_PER_SPELL_CRIT"]
    if "SCRIT" in delta:
        c["HOLY_CRIT"] += step * delta["SCRIT"]
    # Sheet weapon damage includes AP at the unhasted weapon speed (rotation_character.Character).
    for key in ("W_MIN", "W_MAX"):
        c[key] += step * delta.get("AP", 0) * (c.get("W_SPEED") or c["SPEED"]) / 14
    return replace(setup, char=c, values=a,
                   table=ps.formula_table(c["LEVEL"], c["HIT"], c["CRIT"], c["EXP"]))


def rested(start, before, after, rest, left=None):
    """The start of a pull played with the sheet `after`, where `start` was recorded with `before`. What the change adds
    to mana regeneration also ran for the `rest` seconds between the last pull and this one, Spirit's part only outside
    the five-second rule, counted from the end of the last pull. left: the share of maximum mana at that end. Each sheet
    then fills its own bar from there and regenerates nothing more once it is full, so faster regeneration is worth less
    after a long pause and a larger bar more. Unknown (None), the bar counts as never full before the pull. A pull that
    opened with full mana opens full again. A visit's first pull (rest None) had no such time."""
    most, more = before.char["MANA"], after.char["MANA"]
    if start.mana >= most:
        extra = max(0.0, more - most)
    else:
        rest = rest or 0.0
        outside = max(0.0, rest - (FIVE_SECONDS - SPIRIT_LEAD))
        gains = [always * rest + spirit * outside for always, spirit in (regen(before), regen(after))]
        extra = gains[1] - gains[0]
        if left is not None and rest:
            extra = min(more, left * most + gains[1]) - min(most, left * most + gains[0])
    return replace(start, item_mana=start.item_mana + extra) if extra else start


def block_measurement(ch, base, fight, summary, choice, runs):
    """Collect blocked swings using the cumulative order, duration, living count and starting mana."""
    samples: list[tuple[float, float]] = []
    base = enemy_lifetimes.calibrated(base, summary)
    policy = replay.policy_for(choice["priority"], choice["reserve"], base.spells)
    for i, shape in enumerate(summary["shapes"]):
        if "roster" in shape:
            sheet, enc, start = enemy_lifetimes.dynamic_case(base, dict(fight, **summary["fight"]), shape)
        else:
            sheet, enc, start = replay.described_pull(base, fight, shape["mobs"], shape["seconds"], shape["start"],
                                                      first_death=1)
        if choice["crusader"]:
            start = replace(start, seal=ps.CRUSADER)
        for j in range(runs):
            result = ps.Pull(sheet, enc, start, policy, seed=i * runs + j, block_samples=samples).run()
            if "roster" in shape:
                enemy_lifetimes.comparison_seconds(result, enc)
    if not samples or fight["MOB_RAW_HIT"] <= 0:
        return None
    k = ch.model.armor_constant(fight["MOB_LVL"])
    reference = fight["MOB_RAW_HIT"] * (1 - base.talents["IMP_RF"]) * k / (base.char["ARMOR"] + k)
    return dict(samples=samples, reference_hit=reference, reference_value=ps.Pull(base, enc, start).block_value)


# Control runs that separate the causes of a difference between the two models. Each removes from the event
# simulation one thing the rate model lacks.
CONTROLS = {
    "no-absorb": "Seal of Fury grants no Light's Fury absorb",
    "fixed-length": "every enemy leaves at its recorded time whatever damage it took",
}


def fixed_length(enc):
    """The encounter with each enemy leaving when the party's recorded damage ended, health untracked."""
    mobs = tuple(replace(m, hp=None, leave=m.party.end, party=None, heals=()) for m in enc.mobs)
    return replace(enc, mobs=mobs, max_seconds=max(m.leave for m in mobs))


def _control_fight(ch, summary, choice, controls, use_blocks):
    enemy = summary["fight"]
    # Control experiment. Remove non-melee damage, set healing and stacking health from both sides.
    fight = dict(ch.fight, **enemy)
    fight.update(MOB_ARMOR=rt.af.mob_armor(enemy["MOB_LVL"]), PHYS_SHARE=1,
                 BEHIND=0.08 if summary["mobs"] == 1 else ch.model.FIGHT["BEHIND"])
    for school in ch.model.RES_SCHOOLS:
        fight["MAG_" + school] = 0
    base = enemy_lifetimes.calibrated(replay.event_setup(ch, fight), summary)
    base = replace(base, values=dict(base.values, KROLDOK_HEAL_PER_BLOCK=0, STACKING_STA=0))
    if "no-absorb" in controls:
        base = replace(base, lf_share=0.0)
    if use_blocks:
        measured = block_measurement(ch, base, fight, summary, choice, BLOCK_RUNS)
        fight["block_response"] = ch.model.block_response(**measured) if measured else None
    return fight, base


def compare(ch, summary, choice, runs, use_blocks=False, controls=(), percent_step=None, healer=None):
    """Rate and event effects of one step of each item stat on the band's recorded pulls. Survival is 100 times
    the change in log(HP / damage): melee damage taken in all, or with a healer (pull_sim.Healer) the largest
    health missing during each pull, which is how low your health falls. The healer's heals keep the base
    sheet's amounts when a stat changes your maximum health."""
    fight, base = _control_fight(ch, summary, choice, controls, use_blocks)
    steps = ch.model.stat_steps(base.char, fight, base.talents, base.values)
    if percent_step:
        # A percentage stat is measured over percent_step points: one point moves too few swings to measure.
        steps = {name: (delta, percent_step if step == 1 else step) for name, (delta, step) in steps.items()}
    swaps = {name: {name: step} for name, (_, step) in steps.items()}
    swaps["base"] = {}
    setups = {name: changed(base, delta, step) for name, (delta, step) in steps.items()}
    setups["base"] = base
    policy = replay.policy_for(choice["priority"], choice["reserve"], base.spells)
    elapsed = dict.fromkeys(swaps, 0.0)
    rate, event = ({name: [0., 0., 0.] for name in swaps} for _ in range(2))
    for i, shape in enumerate(summary["shapes"]):
        n, length, start = shape["mobs"], shape["seconds"], shape["start"]
        values = dict(base.values, START_MANA=start, T_PULL=length)
        rows = ch.model.model(base.char, dict(fight, N_MOBS=n), base.talents, values,
                              swaps=swaps, swaps_only=True)["swaps"]
        for name, setup in setups.items():
            for j, key in enumerate(("net_dtps", "threat", "dps")):
                rate[name][j] += rows[name][key] * length
            setup, enc, initial = enemy_lifetimes.dynamic_case(setup, fight, shape, melee_only=True)
            if "fixed-length" in controls:
                enc = fixed_length(enc)
            if choice["crusader"]:
                initial = replace(initial, seal=ps.CRUSADER)
            if healer:
                enc = replace(enc, healer=replace(healer, reference_hp=base.char["HP"]))
            for result in ps.simulate(setup, enc, initial, policy, runs=runs, seed=i * runs):
                elapsed[name] += (result.seconds if "fixed-length" in controls
                                  else enemy_lifetimes.comparison_seconds(result, enc))
                event[name][0] += (setup.char["HP"] - result.health_min) if healer else result.taken["melee"]
                event[name][1] += result.threat
                event[name][2] += sum(result.damage_by_source.values())

    # Survival uses total damage, or health missing at the lowest point, per completed pull. Threat and damage use
    # actual elapsed time.
    for name, totals in event.items():
        totals[1] /= elapsed[name]
        totals[2] /= elapsed[name]

    def effects(totals, name):
        taken, threat, damage = totals[name]
        t0, h0, d0 = totals["base"]
        hp = setups[name].char["HP"] / base.char["HP"]
        return 100 * math.log(hp * t0 / taken), 100 * (threat / h0 - 1), 100 * (damage / d0 - 1)

    return {name: (step, effects(rate, name), effects(event, name)) for name, (_, step) in steps.items()}


# Computation budget, a judgment. Repeatability and sample sizes are in docs/parser-validation.md.
BLOCK_RUNS = 40


# Paired runs per shape for the stat weights the item scores take. 40 runs on the 24 shapes of a band gave the
# 2-4 attacker values to within about 0.1 of 100 runs (docs/parser-validation.md); a computation budget.
EVENT_RUNS = 40
# With 5 or more attackers 40 runs left Stamina's value, the unit of every score, 17% off from one seed set to the next
# (one standard deviation, 32 sets on snapshot 324) and a score of a listed item swap about 4.5 Stamina off. 80 runs
# leave 2.3. More seeds for Stamina alone leave 3.3 and cannot change which item wins, as every item is divided by it.
# On a boss, rare deaths decide the survival cost. 40 runs left Stamina's value 19% off, and boss fights are cheap to
# play. At 120 runs 0.23% instead of 0.70% of the clear pairs of items for one slot come out in the wrong order
# (research/value_plans.py).
PACK_RUNS = {"5+ attackers": 80, live_encounters.BOSS_BAND: 120}
# Fights that measure what Stamina saves over every qualifying pull (threat_unit), and their first seed, away from the
# seeds of the stat values. 6,000 are 20 runs of 300 pulls and add 3 to 10% to a band's fights. With 5 or more attackers
# they bring the root mean square error of an item's score from 4.2 to about 2.9 Stamina (research/value_plans.py).
UNIT_FIGHTS = 6000
UNIT_SEED = 50_000_000
# Points of a percentage stat (dodge, parry, block, crit, expertise) per measurement. At 1 point the 2-4 attacker
# dodge correction ranged from +0.04 to +0.47 across four seed sets; see docs/parser-validation.md.
PERCENT_STEP = 4
# Points of Defense and armor per measurement, for the same reason. The gear model's steps (5 and 100) are worth 5
# Stamina, against 13 to 21 for the other defensive stats, so the rolls moved these two values most. Over every recorded
# pull a point is worth the same with either step, within two standard errors.
EVENT_STEPS = {"Defense": 15, "Armor": 300}
# Pulls the stat values of DRAWN_BANDS are measured on, drawn from every qualifying pull (survival_draw), and the share
# of the band's runs each plays. Long and heavy pulls make up much of the survival cost. Drawn by level weight alone, 24
# pulls held one more or one fewer of them from build to build, which moved the value of every defensive stat. The
# drawn pulls take 22 to 25% more processor time a fight, so 48 of them at two fifths of the runs take the time of the
# 24. Over 1,500 resampled builds this and EVENT_STEPS cut the error of an item's score by 34 to 38% and made
# every stat steadier. With 2 to 4 enemies the draw made Intellect less steady, and one half by cost and half by weight
# steadied Block value less than asked, so that band keeps its 24 pulls. One enemy was not tested.
DRAWN_PULLS = 48
DRAWN_RUNS = .4
DRAWN_BANDS = ("5+ attackers", live_encounters.BOSS_BAND)



# A 10% reduction is a finite difference for the stat value of resistance. A judgement: a one-point
# change is smaller than the discrete rounding of many recorded hits. Test the channels separately.
REDUCTION_STEP = 0.10


def reduced_hits(cases, swings):
    """Change one incoming channel before absorbs. Retain the recorded times and attacker roster."""
    factor = 1 - REDUCTION_STEP
    def reduce(mob):
        if swings:
            return replace(mob, swing=mob.swing * factor,
                           swing_bases=tuple(x * factor if x else x for x in mob.swing_bases))
        return replace(mob, other_hits=tuple((t, amount * factor) for t, amount in mob.other_hits),
                       magic_hits=tuple((t, amount * factor) for t, amount in mob.magic_hits),
                       other_dps=mob.other_dps * factor)
    return [(w, (sheet, replace(enc, mobs=tuple(map(reduce, enc.mobs))), start))
            for w, (sheet, enc, start) in cases]


def cap_steps(cases, field):
    """Signed percentage points on the current roster, ending where every enemy is capped."""
    from model import ability_formulas as af
    char = cases[0][1][0].char
    levels = {mob.level for _, (_, enc, _) in cases for mob in enc.mobs}
    entries = ("OWN_MISS", "CONS_MISS") if field == "HIT" else ("MOB_DODGE", "MOB_PARRY")
    cap = max(af.hit_table(char["LEVEL"], level, 0)[key] for level in levels for key in entries)
    current = char[field]
    # Half a point resolves the 4.5% hit sheet near even-level melee cap. One and two
    # points cover typical swaps. Wider changes interpolate to the attainable limits.
    steps = {0., -current, cap - current}
    for magnitude in (.5, 1., 2., PERCENT_STEP):
        for sign in (-1, 1):
            step = magnitude * sign
            if 0 < current + step < cap:
                steps.add(step)
    return sorted(steps)


# Natural-log steps of the main hand's damage per second and swing time: e**0.3 is 35% more, e**-0.3 26% less. A
# judgement that they span most bag comparisons; event_weights.along extends the outer segments for larger ones.
WEAPON_STEPS = (-.3, -.1, .1, .3)


def weapon_sheet(case, damage=0., speed=0.):
    """case with the main hand's damage per swing scaled so its damage per second is e**damage times as much, and
    its swing time e**speed times as long at the same damage per second. The sheet's weapon damage carries attack
    power at the weapon's swing time, so both parts scale, as in model_modes.weapon_char. Procs with a rate per minute,
    such as Fiery Weapon's, keep that rate."""
    c, f = case.char, math.exp(speed)
    per_swing = math.exp(damage) * f
    char = dict(c, W_MIN=c["W_MIN"] * per_swing, W_MAX=c["W_MAX"] * per_swing, SPEED=c["SPEED"] * f)
    if c.get("W_SPEED"):
        char["W_SPEED"] = c["W_SPEED"] * f
    return replace(case, char=char, item_procs=tuple(p.at_speed(f) for p in case.item_procs))


def weapon_curves(cases, play, effects):
    """{"damage": points, "speed": points} of (step, survival, threat) along each weapon axis (weapon_sheet), or None
    when a step leaves a run with no time to death."""
    curves = {}
    for axis in ("damage", "speed"):
        points = [(0.,) * (3 + len(OUTCOMES))]
        for amount in WEAPON_STEPS:
            row = play([(w, (weapon_sheet(case, **{axis: amount}), enc, start)) for w, (case, enc, start) in cases])
            if row["survival"] <= 0:
                return None
            points.append((amount, *effects(row, 1.)))
        curves[axis] = sorted(points)
    return curves


def bare_sheet(case):
    """case with the main hand taken off: model_modes.UNARMED's damage and swing time, the sheet's attack power part
    (attack power / 14 per second of swing, which the sheet's weapon damage carries at the unhasted weapon speed)
    moved to the unarmed swing time and its haste kept, as in model_modes.weapon_char."""
    from model.model_modes import UNARMED
    c = case.char
    worn = c.get("W_SPEED") or c["SPEED"]
    f = UNARMED["speed"] / worn
    power = (c.get("AP") or 0.0) / 14 * worn * f
    char = dict(c, W_MIN=UNARMED["min"] + power, W_MAX=UNARMED["max"] + power, SPEED=c["SPEED"] * f,
                W_SPEED=UNARMED["speed"])
    return replace(case, char=char, item_procs=tuple(p.at_speed(f) for p in case.item_procs))


def bare_hands(cases, play_without_strike, effects):
    """(survival, threat) of fighting with bare hands against the worn main hand, in the units of stat_weights'
    effects, or None when a run has no time to death. Holy Strike needs a weapon, so the order is played without
    it. A whole change, priced once per band, which event_weights.swaps adds to a sheet that model_modes.weapon_char
    made with UNARMED."""
    row = play_without_strike([(w, (bare_sheet(case), enc, start)) for w, (case, enc, start) in cases])
    return effects(row, 1.) if row["survival"] > 0 else None


RETRIBUTION = "Retribution Aura"
BARE_HANDS = "bare_hands"


def retribution_aura(cases, play, reference, worn, effects):
    """(survival, threat) of Retribution Aura against no aura on the same trials, in the units of stat_weights'
    effects, or None when a run has no time to death or the sheet's own aura can't be taken off (worn None,
    live_encounters.worn_devotion). The aura is whole, so the step is one: switched off when the sheets run it, on
    when they don't, with the armor of a Devotion Aura the export holds taken off first, as aura_check does. Priced
    on the event simulator in the same units as the stats, so the addon can compare it with Devotion Aura's armor."""
    if worn is None:
        return None
    running = bool(cases[0][1][0].values.get("RET"))
    if worn:
        cases = [(w, (replace(case, char=dict(case.char, ARMOR=case.char["ARMOR"] - worn)), enc, start))
                 for w, (case, enc, start) in cases]
        reference = play(cases)
    toggled = [(w, (replace(case, values=dict(case.values, RET=not running)), enc, start))
               for w, (case, enc, start) in cases]
    row = play(toggled)
    if reference["survival"] <= 0 or row["survival"] <= 0 or reference["value"] <= 0:
        return None
    return effects(row, -1. if running else 1., reference)


STACKING = "Stacking Stamina"


def ogre_dominance(cases, play, effects, openings=None):
    """(survival, threat) of Krol'dok Battlegear's five-piece bonus, Ogre Dominance (1 Stamina a stack, its health
    applied as stacks rise and expire in EnemyActions._ogre_contact), added to sheets without it, in the units of
    stat_weights' effects, or None when a run has no time to death. The live sheets never carry the bonus, so a swap
    that loses it is priced as the same gain with its sign turned. openings: for each case, the (stacks, seconds
    since the last gain) its source pull opened with (rotation_cumulative.pull_shape "ogre"), or None for none."""
    from pipeline.defense_observations import OGRE_ICD_MS
    openings = openings or [None] * len(cases)

    def worn(case, opening):
        health = case.values["HP_PER_STA"] * case.values["KINGS"]
        stacks, age = opening or (0, 0.0)
        return replace(case, ogre=ps.Ogre(OGRE_ICD_MS / 1000, int(stacks), float(age), health=health))
    row = play([(w, (worn(case, opening), enc, start))
                for (w, (case, enc, start)), opening in zip(cases, openings, strict=True)])
    return effects(row, 1.) if row["survival"] > 0 else None


# Item effect channels (item_effects.equivalents) priced on the trials: each adds its step to a sheet value the
# simulator reads (pull_init, "Item effects that gear trials price"), at the step of encounter_scores.EFFECT_UNITS
# where it has one. "Use healing per s" is gross healing that the simulator applies to missing health, so what full
# health can't take is lost there; "Absorb per s" and "Use healing per pull" are banked and spent on the hits that
# reach you. "Cursed Murloc Eye hit" is one point of Shadow damage on each eligible hit; event_weights turns it into
# an eye's value at each profile's share of hits on Murlocs. Swim speed is priced as run speed (event_weights.SAME_AS).
ITEM_RATES = {"Item physical damage per s": (ps.ITEM_RATE_KEYS[0], 10.),
              "Item Holy damage per s": (ps.ITEM_RATE_KEYS[1], 10.),
              "Item magic damage per s": (ps.ITEM_RATE_KEYS[2], 10.),
              "Guardian damage per s": (ps.ITEM_RATE_KEYS[3], 10.),
              "Threat (%)": ("THREAT_PCT", 1.),
              "Incoming damage (%)": ("INC_PCT", -1.),
              "Enemy armor": ("ENEMY_ARMOR", -100.),
              "Extra attack chance": ("EXTRA_ATTACK", .05),
              "Shield spike damage": ("SPIKE_DMG", 10.),
              "Movement speed (%)": ("MOVE_BONUS", 10.),
              "Use healing per s": ("ITEM_HEAL", 5.),
              "Absorb per s": ("ITEM_ABSORB", 5.),
              "Use healing per pull": ("ITEM_POOL", 200.),
              EYE_HIT: ("CURSED_EYE", 2.)}
MANA_STEP = 200.       # "Use mana per pull": mana restored at the start of each trial


def item_rates(cases, play, effects):
    """{channel: (survival, threat)} per unit of each ITEM_RATES channel and of mana at the pull's start, in the units
    of stat_weights' effects. A channel whose step leaves a run unfinished or with no time to death is left out and
    keeps the gear model's price."""
    out = {}
    for name, (key, step) in ITEM_RATES.items():
        row = _unless_unfinished(play, [(w, (replace(case, values=dict(case.values, **{key: case.values.get(key, 0.)
                                                                                             + step})), enc, start))
                                        for w, (case, enc, start) in cases])
        if row is not None and row["survival"] > 0:
            out[name] = effects(row, step)
    # Restored mana is in place before the first cast (Start.item_mana): the cap discards what does not fit, and
    # spending still counts from the starting balance (live_encounters.measure).
    row = _unless_unfinished(play, [(w, (case, enc, replace(start, item_mana=start.item_mana + MANA_STEP)))
                                    for w, (case, enc, start) in cases])
    if row is not None and row["survival"] > 0:
        out["Use mana per pull"] = effects(row, MANA_STEP)
    return out


def _unless_unfinished(measure, *args):
    """measure(*args), or None when a switched sheet leaves a pull unfinished: that one value keeps the gear model's
    price and the band keeps its other weights."""
    try:
        return measure(*args)
    except ValueError as error:
        if "Unfinished encounter" not in str(error):
            raise
        return None


# What each measured change does to the simulated pulls besides survival and threat net of mana, per unit, in the
# order of outcome_change: threat per second, damage per second, damage taken per second and mana spent per pull.
# The gear set search's goals and the aura and blessing rows the addon shows for its manual objectives read them
# (event_weights.outcomes).
OUTCOMES = ("threat", "dps", "taken", "spend")


def outcome_change(reference, row, step):
    """The change of each of OUTCOMES from reference to row, per unit of a step of step."""
    def value(r, key):
        return r["taken"] / r["seconds"] if key == "taken" else r[key]
    return tuple((value(row, k) - value(reference, k)) / step for k in OUTCOMES)


def threat_unit(ch, every, base, order, mana_value):
    """What a point of Stamina saves over every qualifying pull, in the units of stat_weights' effects, and each pull's
    mean survival cost, or None. every holds their (weight, case). The first prices threat in Stamina. On 24 shapes it
    fell by a third between two builds of 24 December 2026, from the rolls and from one long pull with 10 enemies that
    was drawn in one of them, and the threat of every item rose with it. A survival stat keeps the drawn pulls' own
    Stamina as its divisor, because both are measured on the same pulls and rolls."""
    delta, step = ch.model.stat_steps(base.char, {}, base.talents, base.values)["Stamina"]
    runs = math.ceil(UNIT_FIGHTS / len(every))
    more = [(w, (changed(sheet, delta, step), enc, start)) for w, (sheet, enc, start) in every]
    rows = [_unless_unfinished(partial(live_encounters.measure, paired=True), cases, order, mana_value, runs, UNIT_SEED)
            for cases in (every, more)]
    if any(row is None or row["survival"] <= 0 for row in rows):
        return None
    unit = 100 * math.log(rows[0]["survival"] / rows[1]["survival"]) / step
    return (unit, [math.fsum(costs) / len(costs) for _, costs in rows[0]["paired_costs"]]) if unit > 0 else None


def survival_draw(weights, costs, seconds, count=DRAWN_PULLS):
    """[(index, weight)] of count pulls, drawn evenly along their length, each with a chance equal to its share of the
    survival cost. A pull keeps its level weight divided by that chance, so a mean over the draw estimates the mean over
    every pull. A pull can be drawn more than once; each time it plays other rolls."""
    total, cost = math.fsum(weights), math.fsum(w * c for w, c in zip(weights, costs, strict=True))
    chance = [w * c / cost for w, c in zip(weights, costs)]
    out: list[tuple[int, float]] = []
    seen = 0.
    for i in sorted(range(len(weights)), key=lambda i: seconds[i]):
        seen += chance[i]
        while len(out) < count and seen >= (len(out) + .5) / count - 1e-12:
            out.append((i, weights[i] / total / chance[i] / count))
    return out


def _normalized_weights(measured, curves, stamina, per_threat, scale, pulls, shapes, runs):
    """Survival in units of stamina and threat in units of per_threat; the other outcomes (OUTCOMES) as measured, per
    unit."""
    return dict(survival={n: x[0] / stamina for n, x in measured.items()},
                threat={n: x[1] / per_threat for n, x in measured.items()},
                outcomes={n: list(x[2:]) for n, x in measured.items()},
                curves={name: [(p[0], p[1] / stamina, p[2] / per_threat) for p in points]
                        for name, points in curves.items()},
                outcome_curves={name: [(p[0], *p[3:]) for p in points] for name, points in curves.items()},
                pulls=pulls, shapes=shapes, runs=runs, scale=scale)


def _whole_effects(weights, aura, ogre, weapon, stamina, per_threat, bare=None):
    """weights with the measured aura, set bonus, weapon curves and bare hands in Stamina units. One left as None
    keeps the gear model's own value (event_weights.swaps)."""
    outcomes = weights["outcomes"]
    if bare is not None:
        weights["bare_hands"] = (bare[0] / stamina, bare[1] / per_threat)
        outcomes[BARE_HANDS] = list(bare[2:])
    if aura is not None:
        weights["auras"] = {RETRIBUTION: (aura[0] / stamina, aura[1] / per_threat)}
        outcomes[RETRIBUTION] = list(aura[2:])
    if ogre is not None:
        weights["bonuses"] = {STACKING: (ogre[0] / stamina, ogre[1] / per_threat)}
        outcomes[STACKING] = list(ogre[2:])
    if weapon is not None:
        weights["weapon"] = {axis: [(p[0], p[1] / stamina, p[2] / per_threat) for p in points]
                             for axis, points in weapon.items()}
        weights["weapon_outcomes"] = {axis: [(p[0], *p[3:]) for p in points] for axis, points in weapon.items()}
    return weights


def _damage_share(cases, reference, base):
    raw = sum(w * sum(m.swing / m.speed * m.swing_uptime + m.other_dps for m in enc.mobs)
              for w, (_, enc, _) in cases) / sum(w for w, _ in cases)
    return min(1., raw * reference["seconds"] / base.char["HP"])


def stat_weights(ch, summary, fight, base, choice, mana_value, runs=EVENT_RUNS, seed=0, band=None, every=None):
    """Marginal Stamina equivalents on the level-weighted fight shapes, paired by pull and seed.

    As in talent_events.Scorer, scale survival by raw damage relative to health and charge the
    cumulative threat value of mana spent. Each step uses the same order, healer and party damage.
    An active sampling_errors recorder keeps the values' sampling errors under band.
    every holds the band's qualifying pulls (live_encounters.qualifying_shapes). They price threat (threat_unit), and
    in DRAWN_BANDS the pulls to measure on are drawn from them (survival_draw), with DRAWN_RUNS of the runs each.
    Without them the summary's shapes serve for both.
    """
    def case_of(shape):
        return live_encounters.healed(enemy_lifetimes.dynamic_case(base, fight, shape))

    order = tuple(choice["priority"]), choice["reserve"]
    unit, drawn = None, [(1., shape) for shape in summary["shapes"]]
    found = threat_unit(ch, [(w, case_of(shape)) for w, shape in every], base, order, mana_value) if every else None
    if found:
        unit, costs = found
    if found and band in DRAWN_BANDS:
        runs = round(runs * DRAWN_RUNS)
        drawn = [(w, every[i][1]) for i, w in survival_draw([w for w, _ in every], costs,
                                                           [shape["seconds"] for _, shape in every])]
    summary = dict(summary, shapes=[shape for _, shape in drawn])
    cases = [(w, case_of(shape)) for w, shape in drawn]

    def simulate(trials, key=order):
        return live_encounters.measure(trials, key, mana_value, runs, seed)

    def calculate(play, without=None):
        return _weights_from(ch, summary, base, order, cases, runs, play, without, unit)

    recorder = sampling_errors.active()
    return recorder.stat_weights(band, runs, len(cases), simulate, calculate) if recorder else calculate(simulate)


def _weights_from(ch, summary, base, order, cases, runs, play, without=None, unit=None):
    """stat_weights' result from the rows that play(trials, order) gives, or None. sampling_errors calls it again with
    part of the runs or the case `without` left out of every row, so it must make the same calls in the same order each
    time. unit: threat_unit, whose own error is not in those repeats."""
    reference = play(cases)
    scale = _damage_share([c for i, c in enumerate(cases) if i != without], reference, base)
    if scale <= 0 or reference["survival"] <= 0 or reference["value"] <= 0:
        return None

    def effects(row, step, against=None):
        """(survival, threat net of mana, *OUTCOMES) of row against the reference, per unit of step."""
        ref = against or reference
        return (100 * math.log(ref["survival"] / row["survival"]) / step,
                100 * (row["value"] / ref["value"] - 1) / step, *outcome_change(ref, row, step))

    measured, curves = {}, {}
    for name, (delta, step) in ch.model.stat_steps(base.char, {}, base.talents, base.values).items():
        field = {"Hit (1%)": "HIT", "Expertise (1%)": "EXP"}.get(name)
        steps = cap_steps(cases, field) if field else [PERCENT_STEP if step == 1 else EVENT_STEPS.get(name, step)]
        points = []
        for amount in steps:
            if not amount:
                points.append((0.,) * (3 + len(OUTCOMES)))
                continue
            trials = []
            for (w, (case, enc, start)), shape in zip(cases, summary["shapes"]):
                sheet = changed(case, delta, amount)
                trials.append((w, (sheet, enc, rested(start, case, sheet, shape.get("rest"), shape.get("left")))))
            result = play(trials)
            if result["survival"] <= 0:
                return None
            if field:
                points.append((amount, *effects(result, 1.)))
            else:
                measured[name] = effects(result, amount)
        if field:
            curves[name] = points
            # A gain above the last breakpoint has exactly the value at the cap.
            measured[name] = next((p for p in points if p[0] >= 1.), points[-1])[1:]
    stamina = measured["Stamina"][0]
    if stamina <= 0:
        return None
    weapon = _unless_unfinished(weapon_curves, cases, play, effects) if base.char.get("W_MIN") else None
    bare = None
    if base.char.get("W_MIN"):
        unarmed = tuple(n for n in order[0] if n != replay.ps.STRIKE), order[1]
        bare = _unless_unfinished(bare_hands, cases, lambda trials: play(trials, unarmed), effects)
    aura = _unless_unfinished(retribution_aura, cases, play, reference, live_encounters.worn_devotion(ch, base),
                              effects)
    ogre = _unless_unfinished(ogre_dominance, cases, play, effects, [shape.get("ogre") for shape in summary["shapes"]])
    measured.update(item_rates(cases, play, effects))
    for key in ("swings", "spells"):
        reduced = play(reduced_hits(cases, key == "swings"))
        if reduced["survival"] <= 0:
            return None
        measured[key] = effects(reduced, REDUCTION_STEP)
    per_threat = scale * (unit or stamina)
    weights = _normalized_weights(measured, curves, stamina, per_threat, scale, summary["pulls"], len(cases), runs)
    weights["stamina_log_cost"] = stamina
    # The reference pulls' outcomes, which the gear set search's percent goals divide by.
    weights["reference"] = dict(zip(OUTCOMES, outcome_change(dict(threat=0., dps=0., taken=0., seconds=1., spend=0.),
                                                            reference, 1.)))
    return _whole_effects(weights, aura, ogre, weapon, stamina, per_threat, bare)


def pack_measurements(ch, sessions, corrections=True, installed=None, held=None):
    """Numerical results shared by the tooltip and gear plan during one refresh. held: live_encounters.refine."""
    cumulative = live_encounters.rotation_orders(ch, sessions, installed, held)
    summaries, bands = live_encounters.orders(ch, sessions, cumulative)
    blocks = pack_blocks(ch, sessions, (summaries, bands))
    weights = {}
    if corrections:
        weighted = history.weigh(sessions, ch.char["LEVEL"])
        for band, row in bands.items():
            finite = live_encounters.finite_setup(ch, weighted, band)
            if not finite or row["faults"]:
                continue
            try:
                summary, fight, base = finite
                result = stat_weights(ch, summary, fight, base, row["choice"], cumulative["mana_value"],
                                      runs=PACK_RUNS.get(band, EVENT_RUNS), band=band,
                                      every=live_encounters.qualifying_shapes(weighted, band, summary["start"]))
            except ValueError as exc:
                # A stat step can leave a mob alive at the time limit. Keep the cumulative analytical score.
                if not str(exc).startswith("Unfinished encounter at "):
                    raise
                continue
            if result:
                weights[band] = result
    return dict(blocks=blocks, weights=weights, cumulative=cumulative)


def pack_blocks(ch, sessions, searched=None):
    summaries, bands = searched or live_encounters.orders(ch, sessions)
    out = {}
    for band, row in bands.items():
        if band not in history.PACKS or row["faults"]:
            continue
        fight = dict(ch.fight, **row["fight"])
        fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=row["mobs"],
                     BEHIND=0.08 if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
        setup = replay.event_setup(ch, fight)
        measured = block_measurement(ch, setup, fight, summaries[band], row["choice"], BLOCK_RUNS)
        if measured:
            pulls = summaries[band]["pulls"] if "roster" in summaries[band]["shapes"][0] else 0
            out[band] = dict(measured=measured, pulls=pulls)
    return out


def exposure(ch, weighted, band, summary, choice, runs):
    """Paired attack power sensitivity on every reproducible pull, including recorded spell damage."""
    fight = dict(ch.fight, **summary["fight"])
    fight.update(MOB_ARMOR=rt.af.mob_armor(fight["MOB_LVL"]), N_MOBS=summary["mobs"],
                 BEHIND=ch.model.SCENARIOS[1][1]["BEHIND"] if band == "1 attacker" else ch.model.FIGHT["BEHIND"])
    base = enemy_lifetimes.calibrated(replay.event_setup(ch, fight), summary)
    delta, step = ch.model.stat_steps(base.char, fight, base.talents, base.values)["Attack power"]
    policy = replay.policy_for(choice["priority"], choice["reserve"], base.spells)
    totals = [[0., 0., 0., 0.] for _ in range(2)]
    for i, (weight, row) in enumerate(weighted):
        if history.band_of(row) != band or not enemy_lifetimes.complete(row) or not enemy_lifetimes.reproducible(row):
            continue
        shape = history.pull_shape(dict(row, roster=row["enemies"]), summary["start"])
        for sheet, total in zip((base, changed(base, delta, step)), totals):
            setup, enc, initial = enemy_lifetimes.dynamic_case(sheet, fight, shape)
            if choice["crusader"]:
                initial = replace(initial, seal=ps.CRUSADER)
            for result in ps.simulate(setup, enc, initial, policy, runs=runs, seed=i * runs):
                elapsed = enemy_lifetimes.comparison_seconds(result, enc)
                values = (elapsed, result.enemy_seconds, result.counts["swings_in"],
                          result.taken["melee"] + result.taken["other"])
                for j, value in enumerate(values):
                    total[j] += weight * value
    yield f"\nAll {summary['complete_pulls']} accepted pulls with spell damage, {runs} paired trials each.\n"
    yield "| Added AP | Seconds | Enemy seconds | Swings | Taken |"
    yield "|---|---:|---:|---:|---:|"
    for ap, total in zip((0, step), totals):
        yield f"| {ap} | " + " | ".join(f"{v / (summary['complete_weight'] * runs):.3f}" for v in total) + " |"


def report(ch, sessions, runs, use_blocks=False, check_exposure=False, controls=(), healer=None):
    """Lines of the gear stat report for every cumulative band: the band's order, then the survival, threat and damage
    change from each added melee stat, or with check_exposure the attack power and damage taken comparison. Raises
    ValueError when no band has measured enemies."""
    _, bands = live_encounters.orders(ch, sessions)
    level = ch.char["LEVEL"]
    weighted = history.weigh(sessions, level)
    if not bands:
        raise ValueError("No cumulative bands with measured enemies")
    title = "attack power and damage taken" if check_exposure else "melee stat comparison"
    yield f"# Level {level:g} {title}"
    if not check_exposure:
        damage = ("health missing at the lowest point, with the group healer" if healer
                  else "total melee damage")
        yield (f"\nEach pair shows rate / event. {runs} paired runs per shape. Survival is 100 × change "
               f"in log(HP / {damage}).")
        for name in controls:
            yield f"\nControl: in the event simulation {CONTROLS[name]}."
    for band, row in bands.items():
        summary = enemy_lifetimes.summary_for(weighted, level, band)
        if not summary:
            yield f"\n## {band} lacks complete kills across sessions. Refresh dungeon_history.py."
            continue
        choice = row["choice"]
        yield (f"\n## {band} ({summary['pulls']} of {summary['available']} pulls, "
               f"{summary['weight']:.1f} weighted, {len(summary['shapes'])} shapes)\n")
        yield ", ".join(choice["priority"])
        if check_exposure:
            yield from exposure(ch, weighted, band, summary, choice, runs)
            continue
        if summary["light"]["grants"]:
            yield (f"\nLight's Fury grants {summary['light']['share']:.1%} of seal damage "
                   f"({summary['light']['grants']} grants).")
        yield "\n| Item stat | Added | Survival | TPS change (%) | DPS change (%) |"
        yield "|---|---:|---:|---:|---:|"
        for name, (step, rate, event) in compare(ch, summary, choice, runs, use_blocks, controls,
                                                 healer=healer).items():
            cells = " | ".join(f"{x:+.3f} / {y:+.3f}" for x, y in zip(rate, event))
            yield f"| {name} | {step} | {cells} |"
