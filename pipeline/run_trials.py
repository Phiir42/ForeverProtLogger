"""Recorded dungeon runs played with each band's orders and mana, cooldowns and Forbearance carried from pull to pull:
the installed orders, the policy, a pull's survival cost, a run's totals over paired trials and the level weights
of runs. Shared by run_orders.py (orders) and talent_runs.py (talent builds)."""
import math
from pathlib import Path

from pipeline import live_encounters as le
from pipeline import replay_experiment as rx
from pipeline import switch_trials as st
from pipeline import carried_runs as wr
from pipeline.advice_trials import LOW_HEALTH, SAVE_SHARE
from pipeline.pull_bands import ABOVE, LEVEL_SCALE
from pipeline.rotation_cumulative import LEVEL_GAP

ps = wr.ps
BOSS = "Single boss"
KEYS = (*rx.BANDS, BOSS)
# Runs of a character more than this many levels below the template's are left out: their weight
# exp(-12 / LEVEL_SCALE) = 0.22 at the limit, and each log takes about a minute to read and play (a judgement).
MAX_LEVELS_BELOW = 12


def installed(path):
    """{band or BOSS: {objective: (order, reserve)}} from a RotationData.lua: rx.load_orders plus the boss profile."""
    from pipeline import lua_data
    out = rx.load_orders(path)
    data = lua_data.read_table(Path(path), "FPLRotationData")
    plans = (data.get("plans") or {}).get(BOSS)
    profile = next((p for p in data["profiles"] if p.get("label") == BOSS), None)
    if profile and plans:
        out[BOSS] = dict(threat=(tuple(profile["priority"]), bool(profile.get("reserve_shield"))),
                         **{k: (tuple(plans[k]["priority"]), k == "survival")
                            for k in ("speed", "sustain", "survival") if k in plans})
    return out


def band_of(pull, orders):
    """The band whose orders the pull plays: BOSS for a boss pull when there is a boss order, else its enemy count's."""
    return BOSS if pull.boss and BOSS in orders else st.band_of_count(len(pull.encounter.mobs))


def policy(pull, setup, orders):
    """whole_runs.make_policy's Auto switch and emergency ladder, with boss pulls on the boss order."""
    key = band_of(pull, orders)
    spells = setup.spells
    plans = {k: st.priority(order, reserve, spells) for k, (order, reserve) in orders[key].items()}
    order, reserve = orders[key]["sustain"]
    ground = {n for n, spell in spells.items() if n == ps.GROUND or spell.family == ps.GROUND}
    plans["sustain_single"] = st.priority([n for n in order if n not in ground], reserve, spells)
    return wr.Ladder(st.Auto(plans, LOW_HEALTH, SAVE_SHARE), wr.LADDER)


def pull_cost(result, pull):
    """The pull's survival cost in shares of the healer's pool (live_encounters.survival_costs), or for a pull
    without a modeled healer TAKEN_RATE per maximum health of damage taken plus the lowest-health term."""
    hp = pull.setup.char["HP"]
    costs = le.survival_costs([result], pull.encounter, hp)
    if costs is not None:
        return costs[0]
    taken = result.taken["melee"] + result.taken["other"]
    low = 1.0 if result.health_min is None else le.lowest_share(result, hp)
    return le.TAKEN_RATE * taken / hp + le.LOWEST_RATE * (1 - low)


def _play_pull(run, i, start, orders, seed):
    """(totals, carry) of pull i of the run: the measures play adds up and what the pull leaves the next one."""
    pull = run[i]
    sim = ps.Pull(pull.setup, pull.encounter, start, policy(pull, pull.setup, orders), pull.casts, seed)
    result = sim.run()
    hp = pull.setup.char["HP"]
    return (dict(survival=pull_cost(result, pull), threat=result.threat, dealt=sum(result.damage_by_source.values()),
                 taken=result.taken["melee"] + result.taken["other"], deaths=result.died_at is not None,
                 lowest=1.0 if result.health_min is None else max(0.0, result.health_min) / hp,
                 seconds=result.seconds, opening=start.mana / len(run)),
            wr.after(pull, sim, result))


def play(run, orders, trials, seed, outside, carried=True, known=None):
    """Per trial, the run's totals with mana, cooldowns and Forbearance carried: survival cost, threat, damage dealt
    and taken, deaths, the lowest health share, seconds and the mana the last pull left. carried=False opens every
    pull at its recorded mana with every cooldown ready, as the one-pull comparison does.

    known: a dict shared by calls that play the same `run` object with other orders. A pull with the same dice, the
    same opening and the same orders for its enemy count has the same result, so it is taken from there: a candidate
    that changes one band replays only the pulls it can change."""
    known = {} if known is None else known
    out = []
    for k in range(trials):
        carry, total = None, dict(survival=0.0, threat=0.0, dealt=0.0, taken=0.0, deaths=0, lowest=1.0,
                                  seconds=0.0, opening=0.0)
        for i, pull in enumerate(run):
            start = pull.start if carry is None or not carried else wr.opening(pull, pull.start, carry, outside)
            dice = seed + k * len(run) + i
            key = i, dice, repr(start), repr(orders[band_of(pull, orders)])
            if key not in known:
                known[key] = _play_pull(run, i, start, orders, dice)
            measures, carry = known[key]
            for name, value in measures.items():
                total[name] = min(total[name], value) if name == "lowest" else total[name] + value
        total["mana_left"] = carry.mana if carried else None
        out.append(total)
    return out


def log_runs(template, path, sessions, zones=None):
    """[(run, outside mana (carried_runs.fit_outside))] for every dungeon run of one combat log
    (whole_runs.log_runs without playing)."""
    from pipeline import recorded_encounters as lsr
    history = [r for s in sessions.values() for r in s["rows"]]
    zones = zones or {r["zone"] for r in history if r.get("zone")}
    keep = []
    lsr.log_rows(template, path, zones, sessions, 1, row_for=wr.collector(history, keep))
    if not keep:
        return []
    wr.attach_between(keep, wr.own_mana(path, template.consts["character"]["guid"]))
    return [(run, wr.fit_outside(run, wr.gap_check(run))) for run in wr.split_runs(keep)]


def near(run, level):
    """True for a run whose character was at most MAX_LEVELS_BELOW below `level` and whose median enemy was within
    LEVEL_GAP + ABOVE of the character (rotation_cumulative.weigh's rule for an over-levelled run)."""
    levels = sorted(p.setup.char["LEVEL"] for p in run)
    mobs = sorted(m.level for p in run for m in p.encounter.mobs if m.level)
    own = levels[len(levels) // 2]
    return own >= level - MAX_LEVELS_BELOW and (not mobs or mobs[len(mobs) // 2] + ABOVE + LEVEL_GAP >= own)


def weights(rows, level):
    """Each run's level weight, exp(-(level - run level) / LEVEL_SCALE), as rotation_cumulative.weigh."""
    return [math.exp(-max(0, level - r["level"]) / LEVEL_SCALE) for r in rows]


def paired(rows, w, label, base, field):
    """Mean and standard error of the weighted run total of `field`, candidate `label` less `base`, over trials."""
    n = len(rows[0]["played"][base])
    diffs = []
    for k in range(n):
        diffs.append(sum(wt * (r["played"][label][k][field] - r["played"][base][k][field])
                         for r, wt in zip(rows, w)))
    mean = sum(diffs) / n
    se = (sum((d - mean) ** 2 for d in diffs) / (n - 1) / n) ** 0.5 if n > 1 else 0.0
    return mean, se


def total(rows, w, label, field):
    n = len(rows[0]["played"][label])
    return sum(wt * sum(t[field] for t in r["played"][label]) / n for r, wt in zip(rows, w))


def verdict(rows, w, label, base):
    """(better, survival change, its se, threat change, its se) for `label` against `base` on these rows, by
    live_encounters.recorded_tiebreak's rule: better when the survival cost is lower by more than two paired standard
    errors, or not higher by more than two and the threat higher by more than two."""
    cost, cost_se = paired(rows, w, label, base, "survival")
    gain, gain_se = paired(rows, w, label, base, "threat")
    better = cost < -2 * cost_se or (cost <= 2 * cost_se and gain > 2 * gain_se and gain > 0)
    return better, cost, cost_se, gain, gain_se
