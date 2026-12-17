"""The checks live_encounters.refine runs last on each band's checked order, among them Seal of the Crusader set
before a pull in place of Seal of Fury. Measurements: docs/parser-validation.md, "Seal of the Crusader before the
pull"."""
from dataclasses import replace

from model import pull_sim as ps
from pipeline import live_encounters as le


def late_checks(checked, qualifying, mana_value, stride, spells, turn, aura):
    """The checks refine runs last on a band's checked order: Devotion against Retribution (aura holds the armor
    Devotion adds and the armor of a worn Devotion, worn_devotion), Turn Undead and the seal set before the pull."""
    c = checked["choice"]
    key = (tuple(c["priority"]), c["reserve"])
    if aura and aura[1] is not None:
        checked["aura"] = le.aura_check(qualifying(), key, mana_value, stride * 5000, *aura)
    if turn is not None:
        checked["turn"] = le.turn_check(qualifying(), key, mana_value, stride * 4000, turn)
    if ps.CRUSADER in spells:
        checked["prepull"] = prepull_check(qualifying(), key, mana_value, stride * 7000)


def prepull_check(full, key, mana_value, seed):
    """Seal of the Crusader sealed before the pull in place of Seal of Fury, with the same order, on every
    qualifying pull: the first Judgement then puts Crusader's debuff on the target and the order seals Fury again in
    combat. A seal set before the pull costs no global cooldown in combat, unlike the in-combat opener the order
    search tries. Each seal plays le.HAMMER_BLOCKS seed blocks of le.HAMMER_RUNS; per block, `gains` holds the weighted
    mean change in threat per pull net of mana (mana_value threat per point) and `costs` the change in survival
    cost (damage taken without the healer). prepull_pick pools the blocks of several bands, because the addon
    picks the seal before it knows how many enemies will join; the boss band's check decides the boss opener alone."""
    crusader = [(w, (sheet, enc, replace(start, seal=ps.CRUSADER) if start.seal == ps.FURY else start))
                for w, (sheet, enc, start) in full]
    stride = max(1, len(full)) * le.HAMMER_RUNS
    pairs, gains, costs = [], [], []
    for k in range(le.HAMMER_BLOCKS):
        a, b = (le.measure(cases, key, mana_value, le.HAMMER_RUNS, seed + k * stride) for cases in (full, crusader))
        pairs.append((a, b))
        gains.append(b["threat"] * b["seconds"] - a["threat"] * a["seconds"] - mana_value * (b["spend"] - a["spend"]))
        costs.append(le.survival(b) - le.survival(a))
    return dict(fury=le.pooled([a for a, _ in pairs]), crusader=le.pooled([b for _, b in pairs]), gains=gains,
                costs=costs, weight=sum(w for w, _ in full), pulls=len(full), runs=le.HAMMER_RUNS * le.HAMMER_BLOCKS)


def prepull_pick(checks):
    """Seal of the Crusader before a trash pull when, pooled over the bands of `checks` (prepull_check results)
    by their pull weights, it raises threat net of mana by more than two standard errors of the seed blocks and
    does not raise the survival cost by more than two. Otherwise Seal of Fury, the order search's opener."""
    checks = [c for c in checks if c and c["weight"] > 0]
    if not checks:
        return None
    total = sum(c["weight"] for c in checks)

    def blocks(field):
        values = [sum(c["weight"] * c[field][k] for c in checks) / total for k in range(len(checks[0][field]))]
        mean = sum(values) / len(values)
        se = (sum((v - mean) ** 2 for v in values) / (len(values) - 1) / len(values)) ** 0.5 if len(values) > 1 else 0.
        return mean, se

    gain, gain_se = blocks("gains")
    cost, cost_se = blocks("costs")
    pick = ps.CRUSADER if 0 < gain and 2 * gain_se < gain and cost <= 2 * cost_se else ps.FURY
    return dict(pick=pick, gain=gain, gain_se=gain_se, cost=cost, cost_se=cost_se,
                pulls=sum(c["pulls"] for c in checks))
