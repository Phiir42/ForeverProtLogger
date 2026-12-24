"""Target and party threat decisions in the Lua mock."""
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


class TargetGating(StyledBase):
    PARTY = """
        IsInRaid = function() return false end
        GetNumSubgroupMembers = function() return 2 end
        local guid = UnitGUID
        UnitGUID = function(unit)
            if unit == "party1" then return "Player-1-A" end
            if unit == "party2" then
                if partial == "guid" then return Mock.secret("string", "guid") end
                return "Player-1-B"
            end
            return guid(unit)
        end
        tanking = false
        UnitDetailedThreatSituation = function(unit, target)
            if target ~= "target" then return end
            if unit == "player" then return tanking, 1, 75, 75, 750 end
            if unit == "party1" then return true, 3, 100, 100, 1000 end
            if unit == "party2" then
                if partial == "missing" then return end
                if partial == "secret" then return false, 0, nil, nil, Mock.secret("number", "threat") end
                return false, 0, 10, 10, 100
            end
        end
    """

    def test_lost_aggro_overrides_crusader_without_projecting_partial_party(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
        g.setTarget({"name": "Gahz'rilla"})
        g.enter_combat()
        r = g.ns.rotation.R
        self.assertEqual(self.state().name, "Seal of Fury")
        self.cast("Seal of Fury")
        self.assertIsNotNone(r.pull.group)
        for partial in ("missing", "secret", "guid"):
            with self.subTest(partial=partial):
                g.G.partial = partial
                g.advance(0.6)
                self.assertIn("Judgement", self.state().name)
                self.assertEqual(r.mode, "Recover threat")
                self.assertIsNone(r.pull.group)
                self.assertIsNone(r.pull.accuracy.lead)
        g.G.partial = None
        g.advance(0.6)
        self.assertIsNotNone(r.pull.group)
        self.assertEqual(g.errors, [])

    def test_party_tanking_flags_allow_recovery_without_a_threat_ratio(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY + """
            UnitDetailedThreatSituation = function(unit, target)
                if target ~= "target" then return end
                if unit == "player" then return tanking, nil, nil, nil, amount end
                if unit == "party2" then return other, nil, nil, nil, Mock.secret("number","threat") end
            end
            other, amount = true, 0
        """)
        g.setTarget({"name": "Gahz'rilla"})
        g.enter_combat()
        r = g.ns.rotation.R
        for amount in ("0", "nil", 'Mock.secret("number","threat")'):
            g.lua.execute("amount = " + amount)
            g.advance(.6)
            self.assertEqual(self.state().name, "Seal of Fury")
            self.assertEqual(r.mode, "Recover threat")
            self.assertIsNone(r.pull.group)
            self.assertIsNone(r.pull.accuracy.lead)
        for own, other in (("true", "true"), ("nil", "true"), ("false", "false"),
                           ("false", "nil"), ("false", 'Mock.secret("boolean","flag")'),
                           ('Mock.secret("boolean","flag")', "true")):
            g.lua.execute(f"tanking, other = {own}, {other}")
            g.advance(.6)
            self.assertIsNone(r.mode)
        self.assertEqual(g.errors, [])

    def test_threat_event_rechecks_tanking_before_the_next_trend_sample(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
        g.setTarget({"name": "Gahz'rilla"})
        g.enter_combat()
        r = g.ns.rotation.R
        g.lua.execute("""
            tanking, amount = true, 1000
            UnitDetailedThreatSituation = function(unit)
                if unit == "player" then return tanking, nil, nil, nil, amount end
                return not tanking, nil, nil, nil, 100
            end
        """)
        self.assertIsNone(r.pressure(10))
        self.assertEqual(r.pressure(11), "Save mana")
        g.fire("UNIT_THREAT_SITUATION_UPDATE", "player")
        self.assertEqual(r.pressure(11.1), "Save mana")
        self.assertEqual(r.pull.group.at, 11)
        g.lua.execute('tanking, amount = false, Mock.secret("number","threat")')
        g.fire("UNIT_THREAT_SITUATION_UPDATE", "player")
        self.assertEqual(r.pressure(11.2), "Recover threat")
        self.assertIsNone(r.pull.group)
        self.assertEqual(r.pull.reads.player_tanking, "plain")
        self.assertEqual(r.pull.reads.player_amount, "plain+secret")
        self.assertEqual(r.pull.reads.party_tanking, "plain")
        self.assertEqual(r.pull.reads.threat_recovery, "flags")
        self.assertEqual(g.errors, [])

    def test_partial_party_does_not_imply_aggro_loss(self):
        g = self.start(HIDDEN_COOLDOWNS + self.PARTY)
        g.G.partial = "missing"
        g.setTarget({})
        g.enter_combat()
        for status in ("true", 'Mock.secret("boolean", "tanking")'):
            g.lua.execute("tanking = " + status)
            g.advance(0.6)
            self.assertIsNone(g.ns.rotation.R.mode)
            self.assertIsNone(g.ns.rotation.R.pull.group)
        self.assertEqual(g.errors, [])

    def test_dead_attackable_target_blocks_targeted_pair_until_retarget(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local dead = UnitIsDead
            UnitIsDead = function(unit)
                if unit == "target" then return targetDead end
                return dead(unit)
            end
            targetDead = false
            UnitPower = function() return 1000 end
            Mock.addon.rotation.R.d.spells.Judgement.cost = 65
            Mock.addon.rotation.R.d.spells.Consecration.cost = 288
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual((self.state().name, self.state().pair), ("Consecration", "Judgement"))
        g.G.targetDead = True
        self.assertTrue(g.lua.eval('UnitCanAttack("player", "target")'))
        self.assertEqual(self.state().name, "Consecration")
        self.assertIsNone(g.ns.rotation.R.pair)
        g.advance(0.6)
        self.assertIsNone(g.ns.rotation.R.pull.attackers)
        g.lua.execute('targetDead = Mock.secret("boolean", "death")')
        g.setTarget({"guid": "Creature-0-1-0-1-100-B"})
        self.assertEqual((self.state().name, self.state().pair), ("Consecration", "Judgement"))
        self.assertEqual(g.errors, [])
