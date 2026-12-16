"""Boss opener transitions in the Lua mock, including partially hidden client readings."""
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


FURY = "Seal of Fury"
CRUSADER = "Seal of the Crusader"


class OpenerContinuity(StyledBase):
    def boss(self, power=500, already_active=False):
        g = self.start(HIDDEN_COOLDOWNS)
        g.G.power = power
        g.lua.execute("""
            local d = FPLRotationData
            d.lifetimes = {["Ghamoo-ra"]={seconds=20}}
            d.profiles[1].label = "Ghamoo-ra"
            d.profiles[1].opening = {seal="Seal of the Crusader",
                by_mana={[50]="Seal of Fury", [100]="Seal of the Crusader"}}
            d.spells["Seal of Fury"].cost = 126
            d.spells["Seal of the Crusader"].cost = 112
            d.spells.Judgement.cost = 65
            d.spells["Swift Judgement"].cost = 0
            d.spells["Holy Strike"].cost = 150
            d.spells["Holy Shield"].cost = 135
            d.spells.Consecration.cost = 288
            UnitPowerMax = function() return 1000 end
            UnitPower = function() return power end
            Mock.addon.rotation.R.rebuild()
        """)
        if already_active:
            self.cast(FURY)
        g.setTarget(dict(name="Ghamoo-ra", classification="worldboss", guid="Creature-0-1-2-3-4887-0001"))
        return g

    def test_prepaid_fury_is_not_replaced_by_static_crusader_priority_after_judging(self):
        for in_combat in (False, True):
            with self.subTest(in_combat=in_combat):
                g = self.boss()
                self.assertEqual(self.state().name, FURY)
                self.cast(FURY)
                g.G.power = g.secret("number", "mana")
                if in_combat:
                    g.enter_combat()
                self.cast("Judgement")
                if not in_combat:
                    g.enter_combat()
                self.assertIsNone(g.ns.rotation.R.prepared)
                self.assertIn("Swift Judgement", self.state().name)
                self.cast("Swift Judgement")
                g.advance(4)
                self.assertEqual(self.state().name, "Holy Strike")
                self.assertEqual(g.errors, [])

    def test_already_active_fury_confirmed_before_mana_becomes_hidden(self):
        g = self.boss(374, already_active=True)
        self.assertEqual(self.state().name, "Judgement")
        g.G.power = g.secret("number", "mana")
        self.assertEqual(self.state().name, "Judgement")
        g.enter_combat()
        self.assertIn("Judgement", self.state().name)
        self.assertEqual(g.errors, [])

    def test_crusader_judgement_before_combat_does_not_request_a_second_judgement(self):
        g = self.boss(1000)
        self.assertEqual(self.state().name, CRUSADER)
        self.cast(CRUSADER)
        self.assertEqual(self.state().name, "Judgement")
        self.cast("Judgement")
        self.assertEqual(self.state().name, "Wait")
        g.enter_combat()
        self.assertEqual(self.state().name, FURY)
        self.assertEqual(g.errors, [])

    def test_visible_mana_can_revise_the_hidden_default_for_preexisting_fury(self):
        g = self.boss(500, already_active=True)
        g.lua.execute("""
            FPLRotationData.profiles[1].opening.with_fury = {[50]="Seal of the Crusader"}
            Mock.addon.rotation.R.rebuild()
        """)
        g.G.power = g.secret("number", "mana")
        self.assertEqual(self.state().name, "Judgement")
        g.G.power = 500
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_dynamic_advice_and_new_target_can_replace_the_opening_choice(self):
        g = self.boss()
        self.assertEqual(self.state().name, FURY)
        self.cast(FURY)
        g.enter_combat()
        self.cast("Judgement")
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            r.d.seal_rows = {{up=true, mana=50, seconds=20, plan="Crusader"}}
            r.pull.sealSample = {}
            r.lifetime = function() return 20 end
            UnitDetailedThreatSituation = function() return true, 3 end
        """)
        self.assertEqual(self.state().name, CRUSADER)
        g.G.power = g.secret("number", "mana")
        self.assertIn("Swift Judgement", self.state().name)
        g.setTarget(dict(name="Ghamoo-ra", classification="worldboss", guid="Creature-0-1-2-3-4887-0002"))
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_urgent_threat_overrides_prepared_crusader(self):
        g = self.boss(1000)
        self.assertEqual(self.state().name, CRUSADER)
        self.cast(CRUSADER)
        g.G.power = g.secret("number", "mana")
        g.lua.execute('Mock.addon.rotation.R.pressure = function() return "Recover threat" end')
        g.enter_combat()
        self.assertEqual(self.state().name, FURY)
        self.assertEqual(g.errors, [])

    def test_seal_choice_uses_the_same_mana_read_as_the_rest_of_the_priority(self):
        g = self.boss()
        g.enter_combat()
        self.cast(FURY)
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            r.pull.sealSample, r.pull.attackers = {}, 1
            r.lifetime = function() return 20 end
            d.seal_rows = {{up=true, mana=50, seconds=20, plan="Crusader"}}
            UnitDetailedThreatSituation = function() return true, 3 end
            reads = 0
            UnitPower = function()
                reads = reads + 1
                if reads == 1 then return Mock.secret("number", "mana") end
                return 500
            end
            choice = r.pick(d.profiles[2], d, GetTime())
        """)
        self.assertEqual(g.G.reads, 1)
        self.assertEqual(g.G.choice, "Judgement")
        self.assertEqual(g.errors, [])

    def test_unusable_swift_does_not_hide_a_cheaper_seal_and_normal_judgement(self):
        g = self.boss(180)
        g.lua.execute("""
            C_Spell.IsSpellUsable = function(id)
                return id ~= Mock.addon.rotation.R.d.spells["Swift Judgement"].spell_id, false
            end
        """)
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_explicit_seal_failure_does_not_fall_through_to_an_attack(self):
        g = self.boss()
        g.G.power = g.secret("number", "mana")
        for reply in ('false, true', 'Mock.secret("boolean", "can"), true',
                      'false, Mock.secret("boolean", "reason")'):
            with self.subTest(reply=reply):
                g.lua.execute(f"""
                    C_Spell.IsSpellUsable = function(id)
                        local s = Mock.addon.rotation.R.d.spells
                        if id == s["{FURY}"].spell_id or id == s["{CRUSADER}"].spell_id then
                            return {reply}
                        end
                        return true, false
                    end
                """)
                self.assertEqual(self.state().name, "Wait")
                self.assertEqual(g.errors, [])

    def test_partial_mana_failure_keeps_free_judgement_available(self):
        g = self.boss(1000)
        self.assertEqual(self.state().name, CRUSADER)
        self.cast(CRUSADER)
        g.G.power = g.secret("number", "mana")
        g.lua.execute("""
            C_Spell.IsSpellUsable = function(id)
                if id == Mock.addon.rotation.R.d.spells.Judgement.spell_id then
                    return Mock.secret("boolean", "can"), true
                end
                return true, false
            end
        """)
        self.assertEqual(self.state().name, "Swift Judgement")
        g.enter_combat()
        self.assertEqual(self.state().name, "Swift Judgement")
        self.assertIn("short", g.ns.rotation.R.pull.reads.usable_mana)
        self.assertEqual(g.errors, [])
