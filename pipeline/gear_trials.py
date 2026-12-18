"""Compare rate and event stat changes on the cumulative rotation's melee pulls."""
from dataclasses import replace
import math

from pipeline import pull_replay as replay
from pipeline import rotation_cumulative as history
from pipeline import enemy_lifetimes
from pipeline import live_encounters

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
# Points of a percentage stat (dodge, parry, block, crit, expertise) per measurement. At 1 point the 2-4 attacker
# dodge correction ranged from +0.04 to +0.47 across four seed sets; see docs/parser-validation.md.
PERCENT_STEP = 4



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
    power at the weapon's swing time, so both parts scale, as in model_modes.weapon_char."""
    c, f = case.char, math.exp(speed)
    per_swing = math.exp(damage) * f
    char = dict(c, W_MIN=c["W_MIN"] * per_swing, W_MAX=c["W_MAX"] * per_swing, SPEED=c["SPEED"] * f)
    if c.get("W_SPEED"):
        char["W_SPEED"] = c["W_SPEED"] * f
    return replace(case, char=char)


def weapon_curves(cases, play, effects):
    """{"damage": points, "speed": points} of (step, survival, threat) along each weapon axis (weapon_sheet), or None
    when a step leaves a run with no time to death."""
    curves = {}
    for axis in ("damage", "speed"):
        points = [(0., 0., 0.)]
        for amount in WEAPON_STEPS:
            row = play([(w, (weapon_sheet(case, **{axis: amount}), enc, start)) for w, (case, enc, start) in cases])
            if row["survival"] <= 0:
                return None
            survival, threat = effects(row, 1.)
            points.append((amount, survival, threat))
        curves[axis] = sorted(points)
    return curves


RETRIBUTION = "Retribution Aura"


def retribution_aura(cases, play, reference, worn):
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
    step = -1. if running else 1.
    return (100 * math.log(reference["survival"] / row["survival"]) / step,
            100 * (row["value"] / reference["value"] - 1) / step)


STACKING = "Stacking Stamina"


def ogre_dominance(cases, play, effects):
    """(survival, threat) of Krol'dok Battlegear's five-piece bonus, Ogre Dominance (1 Stamina a stack, its health
    applied as stacks rise and expire in EnemyActions._ogre_contact), added to sheets without it, in the units of
    stat_weights' effects, or None when a run has no time to death. The live sheets never carry the bonus, so a swap
    that loses it is priced as the same gain with its sign turned."""
    from pipeline.defense_observations import OGRE_ICD_MS

    def worn(case):
        health = case.values["HP_PER_STA"] * case.values["KINGS"]
        return replace(case, ogre=ps.Ogre(OGRE_ICD_MS / 1000, health=health))
    row = play([(w, (worn(case), enc, start)) for w, (case, enc, start) in cases])
    return effects(row, 1.) if row["survival"] > 0 else None


# Item effect channels (item_effects.equivalents) priced on the trials: each adds its step to a sheet value the
# simulator reads (pull_init, "Item effects that gear trials price"), at the step of encounter_scores.EFFECT_UNITS
# where it has one. "Use healing per s" stays with the gear model: it mixes proc heals already discounted for
# overhealing, absorbs and self-damage, which the trials would have to tell apart.
# Swim speed is priced as run speed (event_weights.SAME_AS).
ITEM_RATES = {"Item physical damage per s": (ps.ITEM_RATE_KEYS[0], 10.),
              "Item Holy damage per s": (ps.ITEM_RATE_KEYS[1], 10.),
              "Item magic damage per s": (ps.ITEM_RATE_KEYS[2], 10.),
              "Threat (%)": ("THREAT_PCT", 1.),
              "Incoming damage (%)": ("INC_PCT", -1.),
              "Enemy armor": ("ENEMY_ARMOR", -100.),
              "Extra attack chance": ("EXTRA_ATTACK", .05),
              "Shield spike damage": ("SPIKE_DMG", 10.),
              "Movement speed (%)": ("MOVE_BONUS", 10.),
              "Cursed Murloc Eye": ("CURSED_EYE", 1.)}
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


def _normalized_weights(measured, curves, stamina, scale, pulls, shapes, runs):
    return dict(survival={n: x / stamina for n, (x, _) in measured.items()},
                threat={n: y / (scale * stamina) for n, (_, y) in measured.items()},
                curves={name: [(x, s / stamina, t / (scale * stamina)) for x, s, t in points]
                        for name, points in curves.items()},
                pulls=pulls, shapes=shapes, runs=runs, scale=scale)


def _whole_effects(weights, aura, ogre, weapon, stamina, scale):
    """weights with the measured aura, set bonus and weapon curves in Stamina units. One left as None keeps the gear
    model's own value (event_weights.swaps)."""
    if aura is not None:
        weights["auras"] = {RETRIBUTION: (aura[0] / stamina, aura[1] / (scale * stamina))}
    if ogre is not None:
        weights["bonuses"] = {STACKING: (ogre[0] / stamina, ogre[1] / (scale * stamina))}
    if weapon is not None:
        weights["weapon"] = {axis: [(x, s / stamina, t / (scale * stamina)) for x, s, t in points]
                             for axis, points in weapon.items()}
    return weights


def _damage_share(cases, reference, base):
    raw = sum(sum(m.swing / m.speed * m.swing_uptime + m.other_dps for m in enc.mobs)
              for _, (_, enc, _) in cases) / len(cases)
    return min(1., raw * reference["seconds"] / base.char["HP"])


def stat_weights(ch, summary, fight, base, choice, mana_value, runs=EVENT_RUNS, seed=0):
    """Marginal Stamina equivalents on the level-weighted fight shapes, paired by pull and seed.

    As in talent_events.Scorer, scale survival by raw damage relative to health and charge the
    cumulative threat value of mana spent. Each step uses the same order, healer and party damage.
    """
    cases = [(1., live_encounters.healed(enemy_lifetimes.dynamic_case(base, fight, shape)))
             for shape in summary["shapes"]]
    order = tuple(choice["priority"]), choice["reserve"]

    def play(trials):
        return live_encounters.measure(trials, order, mana_value, runs, seed)

    reference = play(cases)
    scale = _damage_share(cases, reference, base)
    if scale <= 0 or reference["survival"] <= 0 or reference["value"] <= 0:
        return None

    def effects(row, step):
        return (100 * math.log(reference["survival"] / row["survival"]) / step,
                100 * (row["value"] / reference["value"] - 1) / step)

    measured, curves = {}, {}
    for name, (delta, step) in ch.model.stat_steps(base.char, {}, base.talents, base.values).items():
        field = {"Hit (1%)": "HIT", "Expertise (1%)": "EXP"}.get(name)
        steps = cap_steps(cases, field) if field else [PERCENT_STEP if step == 1 else step]
        points = []
        for amount in steps:
            if not amount:
                points.append((0., 0., 0.))
                continue
            trials = [(w, (changed(case, delta, amount), enc, start)) for w, (case, enc, start) in cases]
            result = play(trials)
            if result["survival"] <= 0:
                return None
            if field:
                survival, threat = effects(result, 1.)
                points.append((amount, survival, threat))
            else:
                measured[name] = effects(result, amount)
        if field:
            curves[name] = points
            # A gain above the last breakpoint has exactly the value at the cap.
            _, survival, threat = next((p for p in points if p[0] >= 1.), points[-1])
            measured[name] = survival, threat
    stamina = measured["Stamina"][0]
    if stamina <= 0:
        return None
    weapon = _unless_unfinished(weapon_curves, cases, play, effects) if base.char.get("W_MIN") else None
    aura = _unless_unfinished(retribution_aura, cases, play, reference, live_encounters.worn_devotion(ch, base))
    ogre = _unless_unfinished(ogre_dominance, cases, play, effects)
    measured.update(item_rates(cases, play, effects))
    for key in ("swings", "spells"):
        reduced = play(reduced_hits(cases, key == "swings"))
        if reduced["survival"] <= 0:
            return None
        measured[key] = effects(reduced, REDUCTION_STEP)
    weights = _normalized_weights(measured, curves, stamina, scale, summary["pulls"], len(cases), runs)
    return _whole_effects(weights, aura, ogre, weapon, stamina, scale)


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
                result = stat_weights(ch, summary, fight, base, row["choice"], cumulative["mana_value"])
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
