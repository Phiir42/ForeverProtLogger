"""Apply measured marginal item values to the table, bag comparisons and the gear plan."""
import math


def resistance_value(model, char, fight, school, response, amount):
    """Convert the two simulated damage responses to a resistance change, including losses at the cap."""
    level = fight["MOB_LVL"]
    resistance = char.get("RES_" + school, 0)
    before = model.resist_mean(resistance, level)
    after = model.resist_mean(resistance + amount, level)
    # MAG is a share of damage that got through. Undo the resistance already present before changing it.
    spells = (fight.get("MAG_" + school) or 0) * response["spells"]
    swings = (fight.get("swing_mix") or {}).get("damage", {}).get(school, 0) * response["swings"]
    return (spells + swings) * (after - before) / (1 - before)


def prices(model, inputs):
    """Total and survival Stamina equivalents per point. The Stamina response defines one unit."""
    measured = inputs["event_weights"]
    char, fight = inputs["CHAR"], inputs["FIGHT"]
    lam = inputs["ASSUMPTIONS"]["LAM"]

    def channel(values):
        stats = {k: v for k, v in values.items() if k not in ("spells", "swings")}
        for school, name in model.RES_STAT.items():
            stats[name] = resistance_value(model, char, fight, school, values, 1)
        return stats

    survival = channel(measured["survival"])
    threat = channel(measured["threat"])
    return {k: value + lam * threat[k] for k, value in survival.items()}, survival


def change_at(points, amount):
    """Interpolate the paired survival and threat changes, clamping at zero stat and full cap."""
    left = points[0]
    for right in points[1:]:
        if amount <= right[0]:
            fraction = max(0., (amount - left[0]) / (right[0] - left[0]))
            return tuple(left[i] + fraction * (right[i] - left[i]) for i in (1, 2))
        left = right
    return left[1], left[2]


# Channels priced as another: swim speed counts as run speed in a fight in water (model_modes.in_water).
SAME_AS = {"Swim speed (%)": "Movement speed (%)"}


def _as_measured(name, amount, inputs, total):
    """(measured channel, amount in its units) for a change priced from a measured channel, or None."""
    a = inputs["ASSUMPTIONS"]
    channel = name if name in total else SAME_AS.get(name)
    if channel == "Movement speed (%)" and channel in total:
        # gear_trials measures speed as a step over the recorded movement, which the simulator scales by
        # 100 / (100 + step). At worn speed MOVE_PCT (land, or land plus swim speed in water: model_modes.in_water)
        # a change of x points takes MOVE_PCT / (MOVE_PCT + x) as long, the measured step at 100 * x / MOVE_PCT.
        return channel, amount * 100 / a.get("MOVE_PCT", 100.0)
    if channel in total:
        return channel, amount
    if name == "Health":
        # Stamina's measured price per point of the health it gives (stat_changes.stat_steps).
        return "Stamina", amount / (a["HP_PER_STA"] * a["KINGS"])
    return None
WEAPON_FIELDS = {"W_MIN", "W_MAX", "SPEED", "W_SPEED"}


def weapon_change(char, new):
    """(damage, speed) steps of a sheet that differs from char only in its main hand, in the natural-log units of
    gear_trials.weapon_sheet, or None for any other change and for bare hands (no Holy Strike, which the measured
    curves keep)."""
    if new.get("UNARMED") or not char.get("W_MIN"):
        return None
    if any(new.get(k) != char.get(k) for k in set(new) | set(char) if k not in WEAPON_FIELDS | {"UNARMED"}):
        return None
    speed = math.log((new.get("W_SPEED") or new["SPEED"]) / (char.get("W_SPEED") or char["SPEED"]))
    return math.log((new["W_MIN"] + new["W_MAX"]) / (char["W_MIN"] + char["W_MAX"])) - speed, speed


def along(points, amount):
    """Interpolate (survival, threat) on sorted (step, survival, threat) points, extending the outer segments."""
    i = next((i for i in range(1, len(points) - 1) if amount <= points[i][0]), len(points) - 1)
    left, right = points[i - 1], points[i]
    fraction = (amount - left[0]) / (right[0] - left[0])
    return tuple(left[j] + fraction * (right[j] - left[j]) for j in (1, 2))


def swaps(model, inputs, pulls, changes, chars, survival, remaining):
    """Price measured stats and main-hand changes once. Pass unmeasured effect channels, and weapon sheets the
    weapon curves don't cover, to the item evaluator."""
    total, defensive = prices(model, inputs)
    values, health, extra, sheets = {}, {}, {}, {}
    measured = inputs["event_weights"]
    curves = measured.get("weapon")
    # A scenario row with a fixed stack count (model_modes.stack_values) prices the bonus as that much Stamina.
    fixed = inputs["ASSUMPTIONS"].get("FIXED_STACKS")
    for key, delta in changes.items():
        value = cost = 0.0
        rest = {}
        for name, amount in delta.items():
            school = model.RES_BY_STAT.get(name)
            if school:
                s, t = (resistance_value(model, inputs["CHAR"], inputs["FIGHT"], school, measured[k], amount)
                        for k in ("survival", "threat"))
                value += s + inputs["ASSUMPTIONS"]["LAM"] * t
                cost += s
            elif name == "Stacking Stamina" and fixed is not None:
                value += amount * fixed * total["Stamina"]
                cost += amount * fixed * defensive["Stamina"]
            elif aura := measured.get("auras", {}).get(name) or measured.get("bonuses", {}).get(name):
                s, t = aura
                value += amount * (s + inputs["ASSUMPTIONS"]["LAM"] * t)
                cost += amount * s
            elif points := measured.get("curves", {}).get(name):
                s, t = change_at(points, amount)
                value += s + inputs["ASSUMPTIONS"]["LAM"] * t
                cost += s
            elif priced := _as_measured(name, amount, inputs, total):
                channel, per = priced
                value += per * total[channel]
                cost += per * defensive[channel]
            else:
                rest[name] = amount
        move = weapon_change(inputs["CHAR"], chars[key]) if curves and key in chars else None
        if move:
            for axis, amount in zip(("damage", "speed"), move):
                s, t = along(curves[axis], amount)
                value += s + inputs["ASSUMPTIONS"]["LAM"] * t
                cost += s
        elif key in chars:
            sheets[key] = chars[key]
        values[key], health[key] = value, cost
        if rest or key in sheets:
            extra[key] = rest
    if extra:
        extra_health: dict[object, float] = {}
        other = remaining(model, inputs, pulls, extra, sheets, general=False, survival=extra_health)
        for key in extra:
            values[key] += other[key]
            health[key] += extra_health[key]
    if survival is not None:
        survival.update(health)
    return values
