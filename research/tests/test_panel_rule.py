"""The run planner's baseline (research/mana_plans.py, PANEL) against the addon's own choice: in every state below, the
first cast of the simulated player is what RotationAdvice.lua's R.pick shows in the mock client with your mana, your
health and the enemies' IDs hidden, as in a dungeon."""
import itertools
import unittest
from dataclasses import replace

import checkout_paths  # noqa: F401
import test_mana_plans as tmp
from test_rotation_display import HIDDEN_COOLDOWNS, Base

from model import pull_sim as ps
from research import mana_plans as mp

NOW = 5.0       # seconds into the pull, after the three in which the seal you opened with is judged first
RANKS = ((ps.GROUND, 288, None), (tmp.RANK(3), 212, 3), (tmp.RANK(2), 150, 2), (tmp.RANK(1), 90, 1))


class Stop(Exception):
    pass


class Probe(ps.Priority):
    """Puts the simulated player into a state at `at` seconds and notes the first cast of `policy` there."""

    def __init__(self, policy, at, state):
        super().__init__(())
        self.policy, self.at, self.state, self.pick, self.done = policy, at, state, None, False

    def __call__(self, sim):
        if self.done or sim.now < self.at - 1e-9:
            return
        self.done = True
        self.state(sim)

        def cast(name, *args, **kw):
            self.pick = name
            raise Stop
        sim.cast = cast
        try:
            self.policy(sim)
        except Stop:
            pass
        del sim.cast


class PanelRule(Base):
    def setUp(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Seal of Wisdom"] = {spell_id=20356, duration=30, gcd=true}
            d.spells.Consecration.spell_id = 20923      -- rank 4, above the three below
            local prices = {["Judgement"]=65, ["Swift Judgement"]=0, ["Seal of Fury"]=126, ["Seal of the Crusader"]=126,
                ["Seal of Wisdom"]=126, ["Holy Strike"]=15, ["Holy Shield"]=135, ["Consecration"]=288}
            local byID = {}
            for name, cost in pairs(prices) do
                d.spells[name].cost = cost
                byID[d.spells[name].spell_id] = cost
            end
            d.ground_ranks = {{rank=3, cost=212, spell_id=20922}, {rank=2, cost=150, spell_id=20116},
                              {rank=1, cost=90, spell_id=26573}}
            for _, row in ipairs(d.ground_ranks) do byID[row.spell_id] = row.cost end
            local real = 0
            UnitPower = function() return Mock.secret("number", real) end
            UnitHealth = function() return Mock.secret("number", 1000) end
            local playerGUID = UnitGUID("player")
            UnitGUID = function(unit) if unit == "player" then return playerGUID end return Mock.secret("string", "x") end
            GetNumSubgroupMembers = function() return 4 end
            IsInRaid = function() return false end
            IsInGroup = function() return true end
            C_Spell.IsSpellUsable = function(id) return real >= (byID[id] or 0), real < (byID[id] or 0) end
            local tanking = true
            UnitDetailedThreatSituation = function(unit)
                if unit == "player" then return tanking, 3, 100, 100, 1000 end
                return not tanking, 0, 50, 50, 500
            end
            -- ends: the seconds from now at which each spell's cooldown ends.
            function shown(order, guard, now, mana, attackers, seal, wisdom, hold, ends, limit)
                real, tanking = mana, hold
                r.pull.attackers, r.pull.began, r.pull.uncertain, r.pull.group = attackers, 0, false, nil
                r.casts = {seal_name=seal, seal=seal and now + 20 or nil, judgements={}}
                if wisdom then r.casts.currentJudgement = {seal="Seal of Wisdom", expires=now + 20} end
                r.prepared, r.kept = nil, now <= 3 and seal or nil
                r.readyAt = {}
                for name, left in pairs(ends) do r.readyAt[name] = now + left end
                r.cooldowns, r.usables = nil, nil
                local pick = r.pick({kind="pack", priority=order, reserve_shield=guard, ground_rank=limit}, d, now)
                return pick, r.groundRank
            end
        """)

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def addon(self, order, guard, now, mana, count, seal, wisdom, hold, ends, limit=None):
        pick, rank = self.g.G.shown(self.g.to_lua(list(order)), guard, now, mana, count, seal, wisdom, hold,
                                    self.g.to_lua(ends), limit)
        return tmp.RANK(rank) if rank else pick

    def planner(self, order, guard, now, mana, count, seal, wisdom, hold, ends, limit=None):
        c = tmp.case([0] * count, **{ps.WISDOM: ps.Spell(cost=126)})
        # Another player far ahead of you, or far behind.
        rival = ps.PartyDamage((0.5,), (1.0 if hold else 1e6,), 60.0, 0.0)
        c = replace(c, encounter=replace(c.encounter, mobs=tuple(replace(m, rival=rival) for m in c.encounter.mobs)))
        orders = {band: dict(threat=(order, guard)) for band in tmp.orders()}

        def state(sim):
            sim.mana = float(mana)
            sim.seal, sim.seal_end = seal, now + 20 if seal else 0.0
            sim.wis_end[sim.focus] = now + 20 if wisdom else 0.0
            sim.threat[sim.focus] = 1000.0
            sim.ready = {name: now + left for name, left in ends.items()}
        policy, _ = mp.policies(orders, c, 0.0, limits=dict.fromkeys(orders, limit), plans=(mp.LIMIT,))[mp.LIMIT]
        probe = Probe(policy, now, state)
        sim = ps.Pull(c.setup, c.encounter, c.start, probe, (), 0)
        sim.wake_at(now)
        sim.run()
        self.assertTrue(probe.done)
        return probe.pick

    def agree(self, states):
        seen = set()
        for state in states:
            shown = self.addon(*state)
            self.assertEqual(self.planner(*state), shown, state)
            seen.add(shown)
        return seen

    def test_consecration_by_what_you_can_pay(self):
        """Every mana level on either side of a rank's cost, with Holy Shield's mana kept always, only while it is due,
        and not at all, and with and without a plan's rank limit."""
        levels = sorted({cost + step for _, cost, _ in RANKS for step in (-1, 0, 1)} | {0, 1000})
        states = [((ps.GROUND,), guard, NOW, mana, 6, ps.FURY, False, True, {ps.SHIELD: due}, limit)
                  for guard, due, mana, limit in itertools.product((True, False), (2.0, 5.0, 8.0), levels, (None, 3, 2, 1))]
        self.assertEqual(self.agree(states), {ps.GROUND, tmp.RANK(3), tmp.RANK(2), tmp.RANK(1), None})

    def test_every_pick_of_a_pull(self):
        """Seals, Judgements, Holy Shield and Consecration, with each cooldown running or not."""
        order = (ps.JUDGE, ps.SWIFT, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND)
        ends = [{ps.SWIFT: 30.0}, {ps.SWIFT: 30.0, ps.JUDGE: 6.0}, {ps.SWIFT: 30.0, ps.JUDGE: 6.0, ps.SHIELD: 4.0},
                {ps.SWIFT: 30.0, ps.JUDGE: 6.0, ps.SHIELD: 8.0, ps.STRIKE: 7.0}]
        states = [(order, True, NOW, mana, count, seal, wisdom, hold, dict(e))
                  for mana, count, seal, wisdom, hold, e in itertools.product(
                      (60, 130, 200, 400), (1, 3, 6), (None, ps.FURY, ps.WISDOM), (False, True), (True, False), ends)]
        self.assertGreaterEqual(self.agree(states), {ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.WISDOM, ps.GROUND})

    def test_the_seal_you_opened_with_is_judged_before_wisdom(self):
        """At 200 mana against one enemy the panel wants Seal of Wisdom, but not in the opening three seconds."""
        order = (ps.SHIELD, ps.STRIKE, ps.FURY, ps.JUDGE)
        for now, pick in ((2.0, ps.JUDGE), (NOW, ps.WISDOM)):
            self.assertEqual(self.agree([(order, False, now, 200, 1, ps.FURY, False, True, {})]), {pick})


if __name__ == "__main__":
    unittest.main()
