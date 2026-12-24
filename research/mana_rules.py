"""Rules for spending and regaining mana over whole recorded dungeon runs in which damage can end a fight sooner.

    python -m research.mana_rules --inputs C:\\CharacterExport\\inputs\\auto --out OUT.json LOG... [--runs 12] [--arms TEXT ...]
    python -m research.mana_rules --report OUT.json [MORE.json ...]

The studies of Seal of Wisdom, of holding back Consecration and of drinking (mana_strategies, run_planner) replay enemies
that leave at the second they died in the log, so a cast that spends mana on damage never ends a fight sooner. Here the
runs are those of whole_kills: mana and cooldowns are carried from pull to pull and enemies die from damage.

The installed way is what the panel shows in a dungeon, where the client hides health, mana and the group's threat: the
Threat order of the number of enemies on you now, Exorcism at its installed place, and Seal of Wisdom with its Judgement
when a spell reports too little mana (mana_plans.Panel). Each arm changes one rule. The rules that need your share of
mana could only be shown as a cue that the client draws, as Emergency.lua does with your health.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from pipeline import advice_trials
from research import mana_plans, openers, whole_kills, whole_openers

ps = whole_kills.ps
ONE, FEW, MANY, BOSS = whole_kills.ONE, whole_kills.FEW, whole_kills.MANY, whole_kills.BOSS
ANY = 99
# How long after each global cooldown the player acts (advice_trials.reaction, about the median of the recorded runs).
REACTION = 0.4


@dataclass(frozen=True)
class Rule(whole_kills.Arm):
    """An arm that can also change when Seal of Wisdom is used and what a pull opens with. wisdom: the share of maximum
    mana under which Seal of Wisdom and its Judgement come first, None for the panel's own rule and 0 for never. hold: the
    share up to which the seal then stays. most: the most enemies on you for both. opens: the least share of maximum mana
    that a pull opens with. sealed: the share of maximum mana a pull must open under for `seal` to replace yours."""
    wisdom: float | None = None
    hold: float = 0.0
    most: int = ANY
    opens: float = 0.0
    sealed: float = 9.0

    def begins(self, which, start, most):
        start = replace(start, mana=max(start.mana, self.opens * most))
        return super().begins(which, start, most) if start.mana < self.sealed * most else start

    def part(self, bands):
        return super().part(bands) + repr((self.wisdom, self.hold, self.most))


class Floored(mana_plans.Order):
    """mana_plans.Order with Consecration only while `floor` mana is left after it."""
    floor = 0.0

    def wants(self, sim, name, *, check_mana=True):
        if self.floor and ps.GROUND in (name, sim.spells[name].family) and sim.mana - sim.spells[name].cost < self.floor:
            return False
        return super().wants(sim, name, check_mana=check_mana)


class Seals(mana_plans.Panel):
    """mana_plans.Panel with a Rule's Seal of Wisdom."""

    def __init__(self, inner, spells, rule):
        super().__init__(inner, spells, rule.wisdom != 0)
        self.rule = rule

    def low(self, sim):
        if self.rule.wisdom is None:
            return super().low(sim)
        return self.wisdom and sim.engaged <= self.rule.most and sim.mana < self.rule.wisdom * sim.max_mana

    def __call__(self, sim):
        held = (sim.mana < self.rule.hold * sim.max_mana and sim.engaged <= self.rule.most
                and sim.seal_up(ps.WISDOM) and sim.wisdom_on_target())
        if not held or self.lost(sim) == "recover":
            super().__call__(sim)
            return
        sim.seal_lock = True
        try:
            self.inner(sim)
        finally:
            sim.seal_lock = False


def arms(orders):
    """{name: Rule}."""
    out = {whole_kills.BASE: Rule(), "never Seal of Wisdom": Rule(wisdom=0.0)}
    for most, where in ((1, "against one enemy"), (4, "against up to 4"), (ANY, "in every pull")):
        for share in (.2, .35, .5, .7):
            out[f"Wisdom judged under {share:.0%} {where}"] = Rule(wisdom=share, most=most)
        for share, hold in ((.2, .5), (.5, .8)):
            out[f"Wisdom under {share:.0%} held to {hold:.0%} {where}"] = Rule(wisdom=share, hold=hold, most=most)
    out["his habit: Wisdom under 12% held to 57%"] = Rule(wisdom=.12, hold=.57)
    for which in whole_kills.KINDS:
        out[f"Wisdom before the pull: {which}"] = Rule(seal={which: ps.WISDOM})
    out["Wisdom before every pull that opens under 50%"] = Rule(seal=dict.fromkeys(whole_kills.KINDS, ps.WISDOM), sealed=.5)
    last = whole_kills.last(ps.GROUND)
    for band in (MANY, BOSS):
        for share in (.2, .4, .6):
            out[f"{band}: Consecration with {share:.0%} mana left"] = Rule(floor={band: {ps.GROUND: share}})
    few = {FEW: whole_kills.changed(orders[FEW], last)}
    for share in (.5, .65, .8):
        out[f"{FEW}: Consecration last with {share:.0%} mana left"] = Rule(orders=few, floor={FEW: {ps.GROUND: share}})
    for share in (.4, .6, 1.0):
        out[f"every pull opens at {share:.0%} mana or more"] = Rule(opens=share)
    return out


def policy(pull, orders, rule):
    """What the panel shows in this pull in a dungeon, with the rule's changes, your reaction time and the emergency ladder."""
    spells, most = pull.setup.spells, pull.setup.char["MANA"]
    ways = []
    for least, band in whole_openers.shown(whole_openers.kind(pull)):
        order, reserve = rule.orders.get(band, orders[band])["threat"]
        found = Floored(order, reserve, spells)
        found.floor = rule.floor.get(band, {}).get(ps.GROUND, 0.0) * most
        ways.append((least, found))
    panel = Seals(openers.ByCount(ways), spells, rule)
    return whole_kills.wr.Ladder(advice_trials.Delayed(panel, REACTION), whole_kills.wr.LADDER)


if __name__ == "__main__":
    whole_kills.main(arms, policy, __doc__)
