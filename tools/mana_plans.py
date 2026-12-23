"""Ways to play one dungeon pull that spend more or less mana: the plans tools/run_planner.py chooses between.

BY_COUNT is the installed advice with the order of the enemies fighting you now. The addon counts them every half
second and shows that count's order, or the boss order against a boss alone (R.sample in RotationPanel.lua, R.profile
in RotationProfile.lua). INSTALLED is the same advice as the replays play it (mana_strategies.strategy_policy): each
pull keeps the order of every enemy that joins it before it ends, which nobody knows when the pull starts. INSTALLED
is the comparison the earlier whole-run studies used, so it is a baseline here and never one of the choices.

The other plans change BY_COUNT where the installed orders can spend or save much mana. In the character's last pull of
18 December 2026 (level 54, 2,975 mana) Consecration costs 392 mana, and its threat grows with the enemies it hits.
Hammer of Wrath costs 360 but needs a target at 20% health or less, and nothing else in the orders costs more than 176.
The objectives of the installed table (threat, speed, sustain, survival) share one order in each band and differ in
Consecration's rank limit and Holy Shield's reserve, so the plans start from those.
"""
from model import pull_sim as ps
from pipeline import advice_trials as at
from pipeline import event_objectives as eo
from pipeline import mana_strategies as ms
from pipeline import switch_trials as st
from pipeline.live_encounters import LOW_HEALTH, SAVE_SHARE
from pipeline.run_trials import BOSS

INSTALLED = "installed advice"
BY_COUNT = "advice by enemies now"
HOLD = "no Consecration"
# The highest rank of Consecration you can pay for, as RotationAdvice.lua's groundChoice shows it and the build's own
# trials play it (event_objectives.limits). replay_experiment.load_orders names the highest rank alone, so INSTALLED
# and BY_COUNT wait for that rank's mana, as in the earlier whole-run studies.
RANKS = "cheaper Consecration when short"
LIMIT = "Sustain rank limit"
WISDOM = "hold Seal of Wisdom"
# Consecration last in the order once this many enemies fight you, and never with fewer. The installed orders have it
# at 5 or more and against a boss alone.
FROM = {"Consecration from 4": 4, "Consecration from 3": 3, "Consecration from 2": 2}
PLANS = (BY_COUNT, HOLD, RANKS, LIMIT, *FROM, WISDOM)
# Auto's keys that a grouped pull can play. "speed" is only shown when chosen in the settings.
PLAYED = ("threat", "survival", "sustain", "sustain_single")


def rank_limits(data):
    """{band: highest Consecration rank of the installed Sustain plan} from a RotationData.lua table, for the bands
    whose plan has a limit. replay_experiment.load_orders leaves these limits out."""
    plans = data.get("plans") or {}
    found = {band: (by_objective.get("sustain") or {}).get("ground_rank") for band, by_objective in plans.items()}
    return {band: rank for band, rank in found.items() if rank}


def grounds(spells):
    """The names of every known rank of Consecration."""
    return {name for name, spell in spells.items() if ps.GROUND in (name, spell.family)}


def _ranked(order, spells, most=None):
    """The order with every known rank of Consecration at or under `most` (all of them without one) in its place,
    the highest first. The ranks count down from the one named without a rank, since a book holds every lower one."""
    known = len(grounds(spells))
    choices = list(eo.limits(tuple(order), spells))
    return next((names for step, names in enumerate(choices) if most is None or known - step <= most), choices[-1])


def _variant(plan, order, reserve, spells, limit):
    """(order, keep Holy Shield's mana before Consecration, {Consecration: enemies it needs}) of one installed order."""
    known = grounds(spells)
    if plan == HOLD:
        return tuple(n for n in order if n not in known), reserve, {}
    if plan in FROM and ps.GROUND in spells:
        # The installed order of 5 or more keeps Holy Shield's mana before Consecration, so the added one does too.
        names = tuple(order) if ps.GROUND in order else (*order, ps.GROUND)
        return names, True, {ps.GROUND: FROM[plan]}
    if ps.GROUND in order and (plan == RANKS or plan == LIMIT and limit):
        return _ranked(order, spells, limit if plan == LIMIT else None), reserve, {}
    return tuple(order), reserve, {}


def _band_policies(plan, orders, spells, limit):
    """{Auto's key: Priority} for one band's installed orders under a plan."""
    known = grounds(spells)
    out = {}
    for key, (order, reserve) in orders.items():
        names, keep, least = _variant(plan, order, reserve, spells, limit)
        out[key] = st.priority(names, keep, spells)
        out[key].min_targets = least
        if key == "sustain":
            # RotationAdvice.lua leaves Consecration out on one attacker while party threat is low.
            out["sustain_single"] = st.priority([n for n in names if n not in known], keep, spells)
    return out


class ByCount(st.Auto):
    """switch_trials.Auto on the orders of the enemies fighting you now. alone: the band whose orders one enemy gets,
    the boss's on a boss pull."""

    def __init__(self, bands, alone):
        super().__init__(bands[alone], LOW_HEALTH, SAVE_SHARE)
        self.bands, self.alone = bands, alone

    def band(self, count):
        return self.alone if count <= 1 else st.band_of_count(count)

    def __call__(self, sim):
        self.p = self.bands[self.band(sim.engaged)]
        super().__call__(sim)


def by_count(plan, orders, spells, boss=False, limits=None):
    """The ByCount policy of a plan, before the player's reaction time."""
    limits = limits or {}
    bands = {band: _band_policies(plan, by_key, spells, limits.get(band)) for band, by_key in orders.items()}
    return ByCount(bands, BOSS if boss and BOSS in bands else st.band_of_count(1))


def play_key(policy, most):
    """What a ByCount policy can cast in a pull that never has more than `most` enemies. Two plans with one key play
    the pull alike, so the pull is played once for both."""
    out = []
    for count in range(1, most + 1):
        policies = policy.bands[policy.band(count)]
        row = []
        for key in PLAYED:
            p = policies[key]
            names = tuple(n for n in p.order if p.min_targets.get(n, 0) <= count)
            row.append((names, tuple((n, p.reserve.get(n, 0.0)) for n in names)))
        out.append(row)
    return repr(out)


def policies(orders, case, reaction, boss=False, limits=None, plans=PLANS):
    """{plan: (policy, plan whose play it repeats)} for one pull, the player acting `reaction` seconds after each
    global cooldown. A plan that can't differ from an earlier one in this pull shares that one's policy object."""
    out, seen = {}, {}
    spells, most = case.setup.spells, len(case.encounter.mobs)
    # The threat readings of the last two seconds belong to the pull, so a change of plan in it keeps them.
    pressure = st.Pressure(SAVE_SHARE)
    for plan in plans:
        if plan == INSTALLED:
            out[plan] = ms.strategy_policy("advice", None, orders, case, reaction), plan
            continue
        inner = by_count(BY_COUNT if plan == WISDOM else plan, orders, spells, boss, limits)
        inner.pressure = pressure
        key = play_key(inner, most)
        if plan == WISDOM and ps.WISDOM in spells:
            key = plan
            inner = st.Bank(inner, 1.0, 1.0)     # Seal of Wisdom until the bar is full
        if key in seen:
            out[plan] = out[seen[key]][0], seen[key]
        else:
            seen[key] = plan
            out[plan] = at.Delayed(inner, reaction), plan
    return out


class Planned(ps.Priority):
    """Plays the plan `choose` names from the share of maximum mana you have, at your first decision in the pull or,
    with `again`, at every one. A Priority with no order of its own, as switch_trials.Switch, so the simulator wakes it
    when a cooldown ends."""

    def __init__(self, plans, choose, again=False):
        super().__init__(())
        self.plans, self.choose, self.again = plans, choose, again
        self.sim = self.inner = None

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.inner = sim, None
            # Delayed remembers the last time it asked to be woken. Left over from another trial, it could skip the
            # first wake of this one.
            for policy, _ in self.plans.values():
                policy.pushed = None
        if self.inner is None or self.again:
            self.inner = self.plans[self.choose(sim.mana / sim.max_mana)][0]
        self.inner(sim)
