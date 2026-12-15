"""Rotation decisions when the Forever mock hides individual buff or spell fields."""
import unittest

from harness import Game


class RestrictedAuras(unittest.TestCase):
    def setUp(self):
        self.g = Game().login()
        self.rotation = self.g.G.FPLRotation

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def refresh(self):
        self.rotation.refresh()
        return self.g.G.FPLRotationView.state

    def test_hidden_spell_name_still_replaces_fury_with_a_learned_seal(self):
        g, r = self.g, self.rotation
        g.setTarget({})
        g.enter_combat()
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-1", r.book["Seal of Fury"].spell_id)
        self.assertEqual(r.casts.seal_name, "Seal of Fury")
        g.lua.execute('C_Spell.GetSpellInfo = function() return {name=Mock.secret("string", "name")} end')
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-2", r.book["Seal of Light"].spell_id)
        self.assertEqual(r.casts.seal_name, "Seal of Light")
        self.refresh()
        self.assertIsNone(r.pair)

    def test_hidden_buff_name_uses_the_learned_spell_id(self):
        g, r = self.g, self.rotation
        g.lua.execute("""
            local read = C_UnitAuras.GetAuraDataByIndex
            C_UnitAuras.GetAuraDataByIndex = function(...)
                local a = read(...)
                if a and a.spellId == 10300 then a.name = Mock.secret("string", "name") end
                return a
            end
        """)
        g.fire("UNIT_AURA", "player", {})
        self.refresh()
        self.assertIn("Retribution Aura", [a.name for a in r.lastAuras.values() if a.mine])
        self.assertIsNone(r.aura)

    def test_hidden_expiration_keeps_the_observed_timer_until_removal(self):
        g, r = self.g, self.rotation
        g.lua.execute("""
            FPLRotation.d.lifetimes = {["Ghamoo-ra"]={seconds=15}}
            local boss = FPLRotation.d.profiles[1]
            boss.label, boss.opening = "Ghamoo-ra", {seal = "Seal of the Crusader"}
            local read = C_UnitAuras.GetAuraDataByIndex
            C_UnitAuras.GetAuraDataByIndex = function(...)
                local a = read(...)
                if HideEnd and a and a.name == "Seal of the Crusader" then
                    a.expirationTime = Mock.secret("number", "expiration")
                end
                return a
            end
        """)
        g.setTarget(dict(name="Ghamoo-ra", classification="elite"))
        spell = r.book["Seal of the Crusader"].spell_id
        g.addAura(dict(name="Seal of the Crusader", spellId=spell, duration=30))
        self.assertEqual(self.refresh().name, "Judgement")
        expires = r.casts.seal
        g.G.HideEnd = True
        g.advance(2)
        self.assertEqual(self.refresh().name, "Judgement")
        self.assertEqual(r.casts.seal, expires)
        g.removeAura(spell)
        self.assertEqual(self.refresh().name, "Seal of the Crusader")
        self.assertIsNone(r.casts.seal)

    def test_new_retribution_rank_does_not_make_devotion_win_by_default(self):
        g, r = self.g, self.rotation
        g.lua.execute("""
            FPLGearScores = { character_guid = UnitGUID("player"), level = UnitLevel("player"), profiles = {} }
            for i, p in ipairs(FPLRotation.d.profiles) do
                FPLGearScores.profiles[i] = {
                    label = p.label, weights = {Stamina = 1},
                    auras = {["Retribution Aura"] = 35, ["Armor per point"] = 0.01},
                    aura_effects = {
                        ["Devotion Aura"] = {spell_id = 1032, survival = 3, speed = 0},
                        ["Retribution Aura"] = {spell_id = 10300, survival = 0, speed = 20}
                    }
                }
            end
        """)
        self.refresh()
        self.assertEqual(r.aura.name, "Retribution Aura")
        g.learnSpell(dict(id=990126, name="Retribution Aura", rank="Rank 6", desc="Causes 50 Holy damage."))
        g.advance(1.5)
        self.assertEqual(r.book["Retribution Aura"].spell_id, 990126)
        self.refresh()
        self.assertIsNone(r.aura)
        g.removeAura(10300)
        g.addAura(dict(name="Retribution Aura", spellId=990126, duration=0))
        for mode in ("auto", "sustain", "speed"):
            with self.subTest(mode=mode):
                g.slash("/fpl rotation objective " + mode)
                self.refresh()
                self.assertIsNone(r.aura)
        g.slash("/fpl rotation objective survival")
        self.refresh()
        self.assertEqual(r.aura.name, "Devotion Aura")
        g.slash("/fpl rotation objective auto")
        g.removeAura(990126)
        self.refresh()
        self.assertEqual(r.aura.name, "Retribution Aura")
        g.lua.execute("""
            for _, p in ipairs(FPLGearScores.profiles) do
                p.aura_effects["Retribution Aura"].spell_id = 990126
                p.auras["Retribution Aura"] = 40
            end
        """)
        g.addAura(dict(name="Retribution Aura", spellId=990126, duration=0))
        self.refresh()
        self.assertEqual((r.aura.running, r.aura.value), ("Retribution Aura", 40))

    def test_event_aura_pick_decides_under_auto_sustain_and_survival(self):
        g, r = self.g, self.rotation
        g.lua.execute("""
            for _, p in ipairs(FPLRotation.d.profiles) do p.aura = "Devotion Aura" end
        """)
        for mode in ("auto", "sustain", "survival"):
            with self.subTest(mode=mode):
                g.slash("/fpl rotation objective " + mode)
                self.refresh()
                self.assertEqual((r.aura.name, r.aura.running), ("Devotion Aura", "Retribution Aura"))
        g.slash("/fpl rotation objective speed")     # no per-mode values loaded: no suggestion over your aura
        self.refresh()
        self.assertIsNone(r.aura)

    def test_hidden_elixir_ids_use_buff_names_only_when_ids_are_unavailable(self):
        g = self.g
        g.setLevel(47)
        g.setInstance()
        for slot, item, name in ((11, 21546, "Elixir of Holy Power"), (12, 13454, "Greater Arcane Elixir")):
            g.setBagItem(0, slot, dict(id=item, name=name, q=1, ilvl=55, icon=133899, classID=0, subID=2), 2)
        g.lua.execute("""
            local read = C_UnitAuras.GetAuraDataByIndex
            C_UnitAuras.GetAuraDataByIndex = function(...)
                local a = read(...)
                if a and (a.spellId == 1310077 or a.spellId == 17539) then
                    a.spellId = Mock.secret("number", "elixir")
                end
                return a
            end
        """)
        g.addAura(dict(name="Holy Power", spellId=1310077, duration=1800))
        g.addAura(dict(name="Greater Arcane Elixir", spellId=17539, duration=3600))
        self.refresh()
        self.assertEqual(g.G.FPLRotationView.prepCount, 0)
        g.removeAura(1310077)
        g.addAura(dict(name="Holy Power", spellId=990127, duration=30))
        notes = self.refresh().notes
        self.assertEqual([n[2] for n in notes.values() if n[1] == "prep"], ["Elixir of Holy Power (2 in bags)"])
