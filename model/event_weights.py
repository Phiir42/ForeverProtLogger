"""Apply measured marginal item values to the table, bag comparisons and the gear plan."""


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


def swaps(model, inputs, pulls, changes, chars, survival, remaining):
    """Price measured stats once. Pass only weapon changes and unmeasured effect channels to the item evaluator."""
    total, defensive = prices(model, inputs)
    values, health, extra = {}, {}, {}
    measured = inputs["event_weights"]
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
            elif name in total:
                value += amount * total[name]
                cost += amount * defensive[name]
            else:
                rest[name] = amount
        values[key], health[key] = value, cost
        if rest or key in chars:
            extra[key] = rest
    if extra:
        extra_health = {}
        other = remaining(model, inputs, pulls, extra, chars, general=False, survival=extra_health)
        for key in extra:
            values[key] += other[key]
            health[key] += extra_health[key]
    if survival is not None:
        survival.update(health)
    return values
