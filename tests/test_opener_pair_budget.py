"""Paired highlights with known costs and hidden current mana."""
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


class PairBudget(StyledBase):
    def combat(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local s = FPLRotationData.spells
            s.Judgement.cost = 65
            s["Swift Judgement"].cost = 0
            s["Holy Strike"].cost = 150
            s["Holy Shield"].cost = 135
            s.Consecration.cost = 288
            C_Spell.IsSpellUsable = function() return true, false end
            -- The client and the table give the same prices. Consecration costs `full`: what your mana is known to cover.
            full = 288
            local names = {}
            for name, spell in pairs(s) do names[spell.spell_id] = name end
            C_Spell.GetSpellPowerCost = function(id)
                local cost = names[id] == "Consecration" and full or s[names[id]] and s[names[id]].cost or 0
                return {{type=0, cost=cost, minCost=cost, costPerSec=0, requiredAuraID=0}}
            end
            UnitPower = function() return balance end
            balance = Mock.secret("number", "mana")
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        return g

    def both(self):
        state = self.state()
        return state.name, state.pair

    def cover(self, g, mana):
        g.G.full = mana
        g.lua.execute("Mock.addon.rotation.R.d.spells.Consecration.cost = full")

    def test_hidden_balance_does_not_prove_a_second_paid_cast(self):
        g = self.combat()
        self.assertEqual(self.state().name, "Judgement")
        self.assertIsNone(g.ns.rotation.R.pair)
        self.cast("Judgement")
        self.assertEqual(self.both(), ("Consecration", "Swift Judgement"))
        self.assertEqual(g.errors, [])

    def test_paid_global_can_still_pair_with_free_swift(self):
        g = self.combat()
        g.lua.execute("""
            for _, p in ipairs(Mock.addon.rotation.R.d.profiles) do
                p.priority = {"Holy Strike", "Judgement", "Swift Judgement"}
            end
        """)
        # Holy Strike and Judgement cost 215 together.
        self.cover(g, 214)
        self.assertEqual(self.both(), ("Holy Strike", "Swift Judgement"))
        self.cover(g, 215)
        self.assertEqual(self.both(), ("Holy Strike", "Judgement"))
        self.cover(g, 214)
        g.G.balance = 215
        self.assertEqual(self.both(), ("Holy Strike", "Judgement"))
        g.G.balance = 214
        self.assertEqual(self.both(), ("Holy Strike", "Swift Judgement"))
        self.assertEqual(g.errors, [])
