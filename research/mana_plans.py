"""Ways to play one dungeon pull that spend more or less mana: the plans research/run_planner.py chooses between.

PANEL is what the addon's rotation panel shows in a dungeon, and every other plan is built from it, because only that
can ship. The client hides your health, your mana and the enemies' IDs there. So the panel stays on the Threat order
of the enemies fighting you now, which it counts every half second, or the boss order against a boss alone (R.sample in
RotationPanel.lua, R.profile in RotationProfile.lua). It reads from the client only which spells you can pay for, and
takes from that the rank of Consecration (Order) and a switch to Seal of Wisdom at low mana (Panel).
research/tests/test_panel_rule.py compares PANEL with the addon's own code state by state.

Two ways of playing are here for comparison and are never chosen. SWITCHES is the same advice with the objectives that
Auto changes to where it can read your health and the party's threat. Neither can be read in a dungeon group. JOINED
is the advice as the replays play it (mana_strategies.strategy_policy): each pull keeps the order of every enemy that
joins it before it ends, which nobody knows when it starts. The earlier whole-run studies compared with that one.

The other plans change PANEL where the installed orders can spend or save much mana. In the character's last pull of
18 December 2026 (level 54, 2,975 mana) Consecration costs 392 mana, and its threat grows with the enemies it hits.
Hammer of Wrath costs 360 but needs a target at 20% health or less, and nothing else in the orders costs more than 176.
"""
from model import pull_sim as ps
from pipeline import advice_trials as at
from pipeline import event_objectives as eo
from pipeline import mana_strategies as ms
from pipeline import switch_trials as st
from pipeline.live_encounters import LOW_HEALTH, SAVE_SHARE
from pipeline.run_trials import BOSS

PANEL = "panel's advice"
SWITCHES = "advice with switches the panel can't make"
JOINED = "advice by every enemy that joins"
HOLD = "no Consecration"
LIMIT = "Sustain rank limit"
# The panel without its switch to Seal of Wisdom at low mana, and with Seal of Wisdom up until the bar is full.
UNSWITCHED = "no Seal of Wisdom at low mana"
WISDOM = "hold Seal of Wisdom"
# Consecration last in the order once this many enemies fight you, where the installed order has none. The installed
# orders have it at 5 or more and against a boss alone, and keep it there.
FROM = {"Consecration from 4": 4, "Consecration from 3": 3, "Consecration from 2": 2}
PLANS = (PANEL, HOLD, LIMIT, *FROM, UNSWITCHED, WISDOM)
# RotationAdvice.lua, groundReserve: seconds before Holy Shield is ready from which its mana stays back.
SHIELD_DUE_S = 5.0
# RotationAdvice.lua, R.pick: the first seconds of a pull, in which the seal you opened with is judged before any other.
OPENING_S = 3.0


def rank_limits(data):
    """{band: highest Consecration rank of the installed Sustain plan} from a RotationData.lua table, for the bands
    whose plan has a limit."""
    plans = data.get("plans") or {}
    found = {band: (by_objective.get("sustain") or {}).get("ground_rank") for band, by_objective in plans.items()}
    return {band: rank for band, rank in found.items() if rank}


def grounds(spells):
    """The names of every known rank of Consecration."""
    return {name for name, spell in spells.items() if ps.GROUND in (name, spell.family)}


class Order(ps.Priority):
    """One installed order with the rank of Consecration the panel shows while your mana is hidden (groundChoice in
    RotationAdvice.lua). It shows the highest rank if you can pay for it. If not, it knows only which ranks you can't
    pay for, and shows the highest rank whose cost with Holy Shield's is still under the cheapest of those. Holy
    Shield's mana counts always with `guard`, else while it is due within SHIELD_DUE_S. most: the highest rank to
    show. least: {Consecration: enemies it needs}."""

    def __init__(self, order, guard, spells, most=None, least=None):
        names = [n for n in order if n in spells]
        self.ranks, self.guard = [], guard
        if ps.GROUND in names:
            every = next(eo.limits(tuple(names), spells))
            known = grounds(spells)
            # The ranks count down from the one named without a rank, since a book holds every lower one.
            self.ranks = [(spells[n].cost, n) for n in every if n in known]
            top = len(self.ranks)
            shown = {n for step, (_, n) in enumerate(self.ranks) if most is None or top - step <= most}
            names = [n for n in every if n not in known or n in shown]
        self.shield = spells[ps.SHIELD].cost if ps.SHIELD in spells else 0.0
        super().__init__(names, min_targets=least)

    def rank(self, mana, keep):
        """The rank shown at an amount of mana, or None."""
        short = None
        for cost, name in self.ranks:
            if mana + ps.EPS < cost:
                short = cost
            elif name in self.order and (short is None or cost + keep < short):
                return name
        return None

    def wants(self, sim, name, *, check_mana=True):
        if ps.GROUND in (name, sim.spells[name].family):
            keep = self.shield if self.guard or sim.ready.get(ps.SHIELD, 0.0) - sim.now <= SHIELD_DUE_S else 0.0
            # The rank shown now, or without one the next that more mana brings, whose price wakes the player then.
            levels = [sim.mana, *sorted(cost for cost, _ in self.ranks if cost > sim.mana + ps.EPS)]
            level = next((mana for mana in levels if self.rank(mana, keep)), None)
            if level is None or self.rank(level, keep) != name:
                return False
            self.reserve[name] = max(0.0, level - sim.spells[name].cost) if level > sim.mana else 0.0
        return super().wants(sim, name, check_mana=check_mana)

    def key(self, count):
        """What the order can cast while `count` enemies fight you."""
        names = [n for n in self.order if self.min_targets.get(n, 0) <= count]
        ranked = any(n == name for _, name in self.ranks for n in names)
        return (tuple(names), self.guard if ranked else None)


class Counted(ps.Priority):
    """The order of the enemies fighting you now. alone: the band whose order one enemy gets, the boss's on a boss
    pull."""

    def __init__(self, bands, alone):
        super().__init__(())
        self.bands, self.alone = bands, alone

    def now(self, count):
        return self.bands[self.alone if count <= 1 else st.band_of_count(count)]

    def __call__(self, sim):
        self.now(sim.engaged)(sim)


class Panel(ps.Priority):
    """`inner` with the seals R.pick puts before the order in a dungeon. In the opening seconds the seal you opened
    with is judged first. When another player has your target, Seal of Fury and its Judgement come first ("Recover
    threat"). Otherwise, when you can't pay for Holy Shield, or against one enemy for the highest rank of Consecration,
    the panel takes your mana for low and shows Seal of Wisdom and its Judgement, until that Judgement is on your
    target (hiddenManaSeal). wisdom: whether it makes that switch."""

    def __init__(self, inner, spells, wisdom=True):
        super().__init__(())
        self.inner, self.lost = inner, st.Pressure(SAVE_SHARE)
        costs = {n: spells[n].cost for n in (ps.SHIELD, ps.GROUND) if n in spells}
        self.pack, self.alone = costs.get(ps.SHIELD, 0.0), max(costs.values(), default=0.0)
        self.wisdom = wisdom and ps.WISDOM in spells

    def opened(self, sim):
        """Whether the seal you opened with is still to be judged."""
        return (sim.now <= OPENING_S and sim.seal in ps.SEALS and sim.seal_up(sim.seal)
                and not any(name in ps.SEALS or name in ps.JUDGEMENTS for _, name in sim.casts))

    def low(self, sim):
        return self.wisdom and sim.mana + ps.EPS < (self.alone if sim.engaged == 1 else self.pack)

    def __call__(self, sim):
        judged, lock = sim.wisdom_on_target(), False
        if self.lost(sim) == "recover":
            if not sim.seal_up(ps.FURY) and self._cast(sim, ps.FURY):
                return
            first = sim.seal_up(ps.FURY)
        elif self.opened(sim):
            first = True
            sim.wake_at(OPENING_S + 2 * ps.EPS)
        else:
            if self.low(sim) and not judged and not sim.seal_up(ps.WISDOM) and self._cast(sim, ps.WISDOM):
                return
            # Seal of Fury waits until Wisdom is judged.
            first = lock = sim.seal_up(ps.WISDOM) and not judged
        if first:
            next((name for name in ps.JUDGEMENTS if self._cast(sim, name)), None)
        sim.seal_lock = lock
        try:
            self.inner(sim)
        finally:
            sim.seal_lock = False

    @staticmethod
    def _cast(sim, name):
        if name not in sim.spells or not sim.usable(name, check_mana=False):
            return False
        if not sim.usable(name):
            sim.wait_for_mana(sim.spells[name].cost)
            return False
        return sim.cast(name)


def _order(plan, order, guard, spells, limit):
    """One band's installed Threat order under a plan."""
    if plan == HOLD:
        known = grounds(spells)
        return Order([n for n in order if n not in known], guard, spells)
    if plan in FROM and ps.GROUND in spells and ps.GROUND not in order:
        # The installed order of 5 or more keeps Holy Shield's mana before Consecration, so the added one does too.
        return Order((*order, ps.GROUND), True, spells, least=dict.fromkeys(grounds(spells), FROM[plan]))
    return Order(order, guard, spells, limit if plan == LIMIT else None)


def panel(plan, orders, spells, boss=False, limits=None):
    """The policy of a plan before the player's reaction time. orders: run_trials.installed's. boss: whether a single
    enemy is a boss. limits: rank_limits' for LIMIT."""
    limits = limits or {}
    bands = {band: _order(plan, *by_key["threat"], spells, limits.get(band)) for band, by_key in orders.items()}
    inner = Counted(bands, BOSS if boss and BOSS in bands else st.band_of_count(1))
    if plan == WISDOM and ps.WISDOM in spells:
        return st.Bank(inner, 1.0, 1.0)     # Seal of Wisdom until the bar is full
    return Panel(inner, spells, plan != UNSWITCHED)


class Switches(st.Auto):
    """switch_trials.Auto on the orders of the enemies fighting you now, with the highest rank of Consecration alone."""

    def __init__(self, orders, spells, boss):
        bands = {}
        for band, by_key in orders.items():
            bands[band] = {key: st.priority(order, reserve, spells) for key, (order, reserve) in by_key.items()}
            order, reserve = by_key["sustain"]
            # RotationAdvice.lua leaves Consecration out on one attacker while party threat is low.
            bands[band]["sustain_single"] = st.priority([n for n in order if n not in grounds(spells)], reserve, spells)
        self.alone = BOSS if boss and BOSS in bands else st.band_of_count(1)
        super().__init__(bands[self.alone], LOW_HEALTH, SAVE_SHARE)
        self.bands = bands

    def __call__(self, sim):
        self.p = self.bands[self.alone if sim.engaged <= 1 else st.band_of_count(sim.engaged)]
        super().__call__(sim)


def play_key(plan, policy, most):
    """What a plan's policy can cast in a pull that never has more than `most` enemies. Two plans with one key play the
    pull alike, so the pull is played once for both."""
    if not isinstance(policy, Panel):
        return plan
    return repr((policy.wisdom, [policy.inner.now(count).key(count) for count in range(1, most + 1)]))


def policies(orders, case, reaction, boss=False, limits=None, plans=PLANS):
    """{plan: (policy, plan whose play it repeats)} for one pull, the player acting `reaction` seconds after each
    global cooldown. A plan that can't differ from an earlier one in this pull shares that one's policy object."""
    out, seen = {}, {}
    spells, most = case.setup.spells, len(case.encounter.mobs)
    for plan in plans:
        if plan == JOINED:
            out[plan] = ms.strategy_policy("advice", None, orders, case, reaction), plan
            continue
        inner = Switches(orders, spells, boss) if plan == SWITCHES else panel(plan, orders, spells, boss, limits)
        key = play_key(plan, inner, most)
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
