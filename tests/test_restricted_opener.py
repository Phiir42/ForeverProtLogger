"""Rotation recommendations with incomplete mana, spell and aura readings in the Lua mock."""
from test_rotation_frame import HIDDEN_COOLDOWNS, StyledBase


CRUSADER = "Seal of the Crusader"


class RestrictedOpener(StyledBase):
    def boss(self, mana):
        g = self.start(HIDDEN_COOLDOWNS)
        g.G.power = mana
        g.lua.execute("""
            local d = FPLRotationData
            d.profiles[1].label = "Ghamoo-ra"
            d.lifetimes = {["Ghamoo-ra"]={seconds=15}}
            d.profiles[1].opening = {seal="Seal of the Crusader"}
            d.spells["Seal of the Crusader"].cost = 112
            d.spells.Judgement.cost = 65
            d.spells["Swift Judgement"].cost = 0
            UnitPower = function() return power end
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget({"name": "Ghamoo-ra", "classification": "elite"})
        return g

    def test_boss_opening_seal_is_the_pcs_pick_even_with_the_name_hidden(self):
        # Inside a dungeon the boss's name is hidden; the boss band's opening seal comes from the PC's check
        # (live_encounters.prepull_check), so the target's lifetime row is not needed.
        g = self.boss(500)
        for kind in ("elite", "worldboss"):
            for lifetime in (14.99, 15):
                g.ns.rotation.R.d.lifetimes["Ghamoo-ra"].seconds = lifetime
                g.setTarget(dict(name="Ghamoo-ra", classification=kind))
                self.assertEqual(self.state().name, CRUSADER)
        g.lua.execute('UnitName = function() return Mock.secret("string", "target") end')
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_dungeon_trash_takes_the_pcs_prepull_seal_with_the_name_hidden(self):
        # Inside a dungeon the target's name is hidden (Maraudon, 16 December 2026); RotationData's prepull_seal
        # (live_encounters.prepull_pick over every trash pull size) decides the seal set before a trash pull.
        g = self.boss(500)
        g.lua.execute("""
            Mock.addon.rotation.R.d.reserve = 200
            UnitName = function() return Mock.secret("string", "target") end
        """)
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertEqual(self.state().name, "Seal of Fury")
        g.lua.execute('Mock.setInstance("Maraudon")')
        self.assertEqual(self.state().name, "Seal of Fury")
        # Read from the PC's table at load (Rotation.lua copies it into R.d).
        g.lua.execute('FPLRotationData.prepull_seal = "Seal of the Crusader"; Mock.addon.rotation.R.rebuild()')
        g.lua.execute('Mock.addon.rotation.R.d.reserve = 200')
        self.assertEqual(self.state().name, CRUSADER)
        g.setTarget(dict(name="Hidden", classification="normal"))
        self.assertEqual(self.state().name, CRUSADER)
        # Fury already up stays: a second seal before the pull would cost its mana again.
        self.cast("Seal of Fury")
        self.assertNotEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_the_seal_for_each_pull_size_shows_before_any_enemy_is_targeted(self):
        # A build for level 54: Crusader before 1 to 4 attackers and bosses, Fury before 5 or more. The game hides
        # which target is a boss, so the line names bosses.
        g = self.boss(500)
        g.lua.execute("""
            local d = FPLRotationData
            for _, p in ipairs(d.profiles) do
                if p.kind == "boss" then p.generic, p.opening = true, {seal="Seal of the Crusader"} end
            end
            d.prepull_seal = "Seal of the Crusader"
            d.prepull_bands = {["1 attacker"]="Seal of the Crusader", ["2-4 attackers"]="Seal of the Crusader",
                               ["5+ attackers"]="Seal of Fury"}
            Mock.addon.rotation.R.rebuild()
            UnitName = function() return Mock.secret("string", "target") end
        """)
        note = "Seal before a pull: Crusader 1-4 and bosses, Fury 5+"

        def notes():
            state = self.state()
            return [state.notes[i][2] for i in range(1, len(state.notes) + 1)]
        g.setTarget(None)
        self.assertNotIn(note, notes())                     # outside a dungeon the target's name decides
        g.lua.execute('Mock.setInstance("Maraudon")')
        self.assertIn(note, notes())
        self.cast("Seal of Fury")                           # left over from the last pull
        self.assertIn(note, notes())
        g.lua.execute("Mock.addon.rotation.R.d.reserve = 200")
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertIn("(Crusader 1-4 and bosses, Fury 5+)", self.state().sub)
        self.assertNotIn(note, notes())                     # the Next line already says it
        g.enter_combat()
        self.assertNotIn(note, notes())
        g.leave_combat()
        pulls = g.G.FPLRotationDB.pulls
        self.assertEqual(dict(pulls[len(pulls)].opener.items()),
                         dict(advice="Crusader 1-4 and bosses, Fury 5+", seal="Seal of Fury"))
        self.assertEqual(g.errors, [])

    def test_a_targeted_enemy_keeps_the_seal_of_the_icon_between_pulls(self):
        # The PC's pick over all pull sizes can be a tie, which leaves prepull_seal out, while 1 to 4 attackers take
        # Crusader.
        fury = "Seal of Fury"
        for bands, seal in (((CRUSADER, CRUSADER, fury), CRUSADER), ((CRUSADER, fury, fury), fury)):
            g = self.between_pulls(bands)
            g.lua.execute("""
                FPLRotationData.prepull_seal = nil
                Mock.addon.rotation.R.rebuild()
                Mock.addon.rotation.R.d.reserve = 200
                Mock.setInstance("Maraudon")
                UnitName = function() return Mock.secret("string", "target") end
            """)
            self.assertEqual(self.state().name, seal)
            g.setTarget(dict(name="Hidden", classification="elite"))
            self.assertEqual(self.state().name, seal)
            self.assertEqual(g.errors, [])

    def between_pulls(self, bands):
        """No target and no seal up, with the PC's seal for each pull size in the order 1, 2-4 and 5 or more."""
        g = self.boss(500)
        g.lua.execute("""
            local one, few, many = ...
            local d = FPLRotationData
            for _, p in ipairs(d.profiles) do
                if p.kind == "boss" then p.generic, p.opening = true, {seal="Seal of the Crusader"} end
            end
            d.prepull_seal = "Seal of the Crusader"
            d.prepull_bands = {["1 attacker"]=one, ["2-4 attackers"]=few, ["5+ attackers"]=many}
            Mock.addon.rotation.R.rebuild()
        """, *bands)
        g.clearTarget()
        return g

    def test_a_missing_seal_is_the_big_icon_between_dungeon_pulls_until_one_is_up(self):
        # 22 of 117 dungeon pulls began with no seal while the icon named Holy Shield (23 December 2026).
        fury = "Seal of Fury"
        g = self.between_pulls((CRUSADER, CRUSADER, fury))
        glowed = []
        g.ns.rotation.R.glow = lambda names=None, kinds=None: glowed.append(list(names.values()) if names else [])
        g.lua.execute('Mock.setInstance("Maraudon")')
        state = self.state()
        self.assertEqual((state.name, state.sub), (CRUSADER, "Before a pull: Crusader 1-4 and bosses, Fury 5+"))
        self.assertTrue(self.shown(g.ns.rotationView.ui.glow))
        self.assertEqual(sorted(n for n in glowed[-1] if n in (CRUSADER, fury)), [fury, CRUSADER])
        self.cast(CRUSADER)
        self.assertNotIn("Seal of", self.state().name)
        g.advance(29)                                       # a seal lasts 30 s
        self.assertEqual(self.state().name, CRUSADER)
        self.cast(fury)                                     # any seal counts: the player saw the size
        self.assertNotIn("Seal of", self.state().name)
        g.enter_combat()
        g.advance(40)
        g.leave_combat()                                    # it ran out during the pull
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_the_missing_seal_follows_the_pcs_pick_for_two_to_four_enemies(self):
        g = self.between_pulls((CRUSADER, "Seal of Fury", "Seal of Fury"))
        g.lua.execute('Mock.setInstance("Maraudon")')
        self.assertEqual(self.state().name, "Seal of Fury")
        self.assertIn("Crusader 1 and bosses", self.state().sub)
        self.assertEqual(g.errors, [])

    def test_outside_a_dungeon_a_missing_seal_is_on_the_panel_without_a_bar_glow(self):
        g = self.between_pulls((CRUSADER, CRUSADER, "Seal of Fury"))
        glowed = []
        g.ns.rotation.R.glow = lambda names=None, kinds=None: glowed.append(list(names.values()) if names else [])
        state = self.state()
        self.assertEqual((state.name, state.sub), ("Seal of Fury", "No Seal active"))
        self.assertNotIn("Seal of Fury", glowed[-1])
        self.assertEqual(g.errors, [])

    def test_other_missing_buffs_stay_on_the_panel_beside_a_missing_seal(self):
        g = self.between_pulls((CRUSADER, CRUSADER, "Seal of Fury"))
        g.lua.execute('Mock.setInstance("Maraudon")')
        g.ns.rotation.R.buffs = lambda *_: g.to_lua(["Blessing of Kings"])
        state = self.state()
        self.assertEqual(state.name, CRUSADER)
        self.assertIn("Rebuff: Blessing of Kings", [state.notes[i][2] for i in range(1, len(state.notes) + 1)])
        # Righteous Fury multiplies all of the player's threat, so it keeps the icon.
        g.ns.rotation.R.buffs = lambda *_: g.to_lua(["Righteous Fury", "Blessing of Kings"])
        state = self.state()
        self.assertEqual((state.name, state.sub), ("Righteous Fury", "Then " + CRUSADER))
        self.assertEqual(g.errors, [])

    def test_the_seal_line_covers_tables_that_split_only_on_bosses_or_never_pick_crusader(self):
        g = self.boss(500)
        g.lua.execute('Mock.setInstance("Maraudon")')
        g.setTarget(None)

        def text(boss, prepull):
            g.lua.execute("""
                local boss, prepull = ...
                for _, p in ipairs(FPLRotationData.profiles) do
                    if p.kind == "boss" then p.generic, p.opening = true, {seal=boss} end
                end
                FPLRotationData.prepull_seal = prepull
                Mock.addon.rotation.R.rebuild()
            """, boss, prepull)
            return g.ns.rotation.R.prepullSeals(g.ns.rotation.R.d)
        self.assertEqual(text(CRUSADER, None), "Crusader bosses, Fury trash")
        self.assertEqual(text(CRUSADER, CRUSADER), "Crusader trash and bosses")
        self.assertIsNone(text("Seal of Fury", None))

    def test_dungeon_trash_shows_holy_wrath_before_the_pull_beside_the_prepull_seal(self):
        # With the PC's prepull seal and a trash plan the panel takes the opener's line, not R.pick; the cast of Holy
        # Wrath before the pull must still show there (review of PR 438, failure 1).
        g = self.boss(2000)
        g.lua.execute("""
            local d = Mock.addon.rotation.R.d
            d.reserve = 200
            d.prepull_seal = "Seal of the Crusader"
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "2-4 attackers"
            UnitName = function() return Mock.secret("string", "target") end
            UnitCreatureType = function() return creatureKind end
        """)
        g.lua.execute('Mock.setInstance("Sunken Temple")')
        g.G.creatureKind = "Undead"
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertEqual(self.state().name, CRUSADER)
        self.assertIn("Holy Wrath", self.state().sub)
        self.cast(CRUSADER)
        self.assertEqual(self.state().name, "Holy Wrath")
        self.assertIn("20 yards (2-4 attackers)", self.state().sub)
        g.G.creatureKind = "Beast"
        self.assertNotEqual(self.state().name, "Holy Wrath")
        self.assertEqual(g.errors, [])

    def test_boss_target_gets_no_holy_wrath_before_the_pull(self):
        # The boss band never measures the cast before the pull, and a boss with adds opens Crusader, Judgement,
        # Fury (second review of PR 438).
        g = self.boss(2000)
        g.lua.execute("""
            local d = Mock.addon.rotation.R.d
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "1 attacker"
            UnitCreatureType = function() return "Undead" end
        """)
        g.setTarget({"name": "Ghamoo-ra", "classification": "elite"})
        state = self.state()
        self.assertEqual(state.name, CRUSADER)
        self.assertNotIn("Holy Wrath", state.sub)
        self.cast(CRUSADER)
        self.assertNotEqual(self.state().name, "Holy Wrath")
        self.assertEqual(g.errors, [])

    def test_seal_line_names_holy_wrath_only_when_mana_covers_both(self):
        g = self.boss(600)
        g.lua.execute("""
            local d = Mock.addon.rotation.R.d
            d.reserve = 200
            d.prepull_seal = "Seal of the Crusader"
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "2-4 attackers"
            UnitName = function() return Mock.secret("string", "target") end
            UnitCreatureType = function() return "Undead" end
        """)
        g.lua.execute('Mock.setInstance("Sunken Temple")')
        g.setTarget(dict(name="Hidden", classification="elite"))
        state = self.state()
        self.assertEqual(state.name, CRUSADER)
        self.assertNotIn("Holy Wrath", state.sub)
        self.assertEqual(g.errors, [])

    def test_seal_line_counts_the_opening_judgement_in_the_mana(self):
        # 112 for the seal, 580 for Holy Wrath and 65 for the Judgement: 700 mana covers the first two only.
        g = self.boss(700)
        g.lua.execute("""
            local d = Mock.addon.rotation.R.d
            d.reserve = 200
            d.prepull_seal = "Seal of the Crusader"
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "2-4 attackers"
            UnitName = function() return Mock.secret("string", "target") end
            UnitCreatureType = function() return "Undead" end
        """)
        g.lua.execute('Mock.setInstance("Sunken Temple")')
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertNotIn("Holy Wrath", self.state().sub)
        g.G.power = 800
        self.assertIn("Holy Wrath", self.state().sub)
        self.assertEqual(g.errors, [])

    def test_holy_wrath_before_the_pull_needs_its_mana_when_usability_is_hidden(self):
        # Sixth review of PR 438: with the usable reading hidden, the readable mana decides.
        g = self.boss(100)
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "2-4 attackers"
            UnitCreatureType = function() return "Undead" end
            local usableBefore = C_Spell.IsSpellUsable
            C_Spell.IsSpellUsable = function(id) if id == 2812 then return nil end return usableBefore(id) end
            function wrathWith()
                return r.wrathBefore(d, GetTime(), {kind = "pack", label = "2-4 attackers", holy_wrath_before = true})
            end
        """)
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertIsNone(g.G.wrathWith())
        g.G.power = 600
        self.assertEqual(g.G.wrathWith()[0], "Holy Wrath")
        self.assertEqual(g.errors, [])

    def test_pack_preview_for_known_elite_switches_back_on_normal_target(self):
        g = self.boss(500)
        g.lua.execute("""
            Mock.addon.rotation.R.d.reserve = 200
            Mock.addon.rotation.R.d.lifetimes.Guard = {seconds=21, kills=3}
        """)
        g.setTarget(dict(name="Guard", classification="elite"))
        self.assertEqual(self.state().name, CRUSADER)
        g.setTarget(dict(name="Guard", classification="normal"))
        self.assertEqual(self.state().name, "Seal of Fury")
        g.setTarget(dict(name="Unknown", classification="elite"))
        self.assertEqual(self.state().name, "Seal of Fury")
        self.assertEqual(g.errors, [])

    def test_mana_grid_keeps_the_prepaid_seal_and_falls_back_between_conflicting_points(self):
        g = self.boss(400)
        g.lua.execute("""
            UnitPowerMax = function() return 2000 end
            FPLRotationData.profiles[1].opening.by_mana = {
                [20]="Seal of Fury", [25]="Seal of the Crusader", [30]="Seal of the Crusader"}
            Mock.addon.rotation.R.rebuild()
        """)
        self.assertEqual(self.state().name, "Seal of Fury")
        g.G.power = 460
        self.assertEqual(self.state().name, "Seal of Fury")
        g.G.power = 520
        self.assertEqual(self.state().name, CRUSADER)
        self.cast(CRUSADER)
        g.G.power = 408
        self.assertEqual(self.state().name, "Judgement")
        self.assertEqual(g.errors, [])

    def test_prepaid_fury_survives_hidden_mana_until_first_judgement(self):
        g = self.boss(500)
        g.lua.execute("""
            UnitPowerMax = function() return 1000 end
            FPLRotationData.spells["Seal of Fury"].cost = 126
            FPLRotationData.profiles[1].opening.by_mana = {[50]="Seal of Fury"}
            Mock.addon.rotation.R.rebuild()
        """)
        self.assertEqual(self.state().name, "Seal of Fury")
        self.cast("Seal of Fury")
        g.lua.execute('UnitPower = function() return Mock.secret("number","power") end')
        self.assertEqual(self.state().name, "Judgement")
        g.enter_combat()
        self.assertIn("Judgement", self.state().name)
        self.cast("Judgement")
        self.assertIsNone(g.ns.rotation.R.prepared)
        self.assertEqual(g.errors, [])

    def test_only_affordable_combo_between_mana_points(self):
        g = self.boss(180)
        g.lua.execute("""
            UnitPowerMax = function() return 1000 end
            FPLRotationData.spells["Seal of Fury"].cost = 126
            FPLRotationData.profiles[1].opening.by_mana = {[20]="Seal of the Crusader"}
            Mock.addon.rotation.R.rebuild()
        """)
        self.cast("Swift Judgement")
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_seal_alone_is_unaffordable_while_both_judgements_cool_down(self):
        g = self.boss(40)
        self.cast("Judgement")
        self.cast("Swift Judgement")
        self.assertEqual(self.state().name, "Wait")
        g.G.power = 177
        g.advance(9)
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_unknown_seal_cost_cannot_hide_known_judgement_shortfall(self):
        g = self.boss(30)
        g.ns.rotation.R.d.spells[CRUSADER].cost = None
        self.cast("Swift Judgement")
        self.assertEqual(self.state().name, "Wait")
        self.assertEqual(g.errors, [])

    def test_unknown_judgement_cost_cannot_hide_known_seal_shortfall(self):
        g = self.boss(100)
        g.ns.rotation.R.d.spells.Judgement.cost = None
        self.cast("Swift Judgement")
        self.assertEqual(self.state().name, "Wait")
        self.assertEqual(g.errors, [])

    def test_readable_removal_invalidates_previously_observed_seal(self):
        g = self.boss(200)
        self.cast(CRUSADER)
        g.addAura({"name": CRUSADER, "spellId": self.ids[CRUSADER], "duration": 30})
        self.assertEqual(self.state().name, "Judgement")
        g.removeAura(self.ids[CRUSADER])
        g.advance(2)
        self.assertEqual(self.state().name, CRUSADER)
        self.assertEqual(g.errors, [])

    def test_forced_judgement_pairs_with_affordable_spell_after_unknown_cost(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local d = FPLRotationData
            d.spells.Judgement.cost = 65
            d.spells.Consecration.cost = nil
            d.spells["Holy Shield"].cost = 135
            d.spells["Holy Strike"].cost = 150
            Mock.addon.rotation.R.rebuild()
            Mock.addon.rotation.R.pressure = function() return "Recover threat" end
            UnitPower = function() return power end
            power = 200
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        st = self.state()
        self.assertEqual((st.name, st.pair), ("Holy Shield", "Judgement"))
        g.G.power = 199
        self.assertEqual(self.state().name, "Judgement")
        self.assertEqual(g.errors, [])


class RestrictedAuras(StyledBase):
    def scored(self):
        g = self.start()
        g.lua.execute("""
            local label = Mock.addon.rotation.R.profile(Mock.addon.rotation.R.d).label
            FPLGearScores = {
                character_guid=UnitGUID("player"), level=UnitLevel("player"),
                profiles={{label=label, weights={Stamina=1},
                    auras={["Retribution Aura"]=20, ["Armor per point"]=0.05},
                    aura_effects={
                        ["Devotion Aura"]={spell_id=1032, speed=0},
                        ["Retribution Aura"]={spell_id=10300, speed=10}
                    }
                }}
            }
        """)
        return g

    def upgrade_retribution(self):
        g = self.g
        g.learnSpell({"id": 990125, "name": "Retribution Aura", "rank": "Rank 5", "desc": "25 Holy damage"})
        g.advance(1.5)
        self.state()
        self.assertEqual(g.ns.rotation.R.book["Retribution Aura"].spell_id, 990125)

    def test_speed_does_not_switch_to_armor_after_retribution_upgrade(self):
        g = self.scored()
        g.slash("/fpl rotation objective speed")
        self.state()
        self.assertEqual(g.ns.rotation.R.aura.name, "Retribution Aura")
        self.upgrade_retribution()
        aura = g.ns.rotation.R.aura
        self.assertNotEqual(aura and aura.name, "Devotion Aura")
        self.assertEqual(g.errors, [])

    def test_auto_does_not_reuse_previous_retribution_rank_score(self):
        g = self.scored()
        g.G.FPLGearScores.profiles[1].auras["Retribution Aura"] = 80
        self.state()
        self.assertEqual(g.ns.rotation.R.aura.value, 80)
        self.upgrade_retribution()
        aura = g.ns.rotation.R.aura
        self.assertNotEqual(aura and aura.value, 80)
        self.assertEqual(g.errors, [])

    def test_hidden_aura_name_with_readable_learned_id(self):
        g = self.scored()
        g.lua.execute("""
            GetShapeshiftFormInfo = nil
            local read = C_UnitAuras.GetAuraDataByIndex
            C_UnitAuras.GetAuraDataByIndex = function(...)
                local a = read(...)
                if a and a.spellId == 10300 then a.name = Mock.secret("string", "name") end
                return a
            end
        """)
        g.fire("UNIT_AURA", "player")
        self.state()
        aura = g.ns.rotation.R.aura
        self.assertIsNotNone(aura)
        self.assertEqual((aura.name, aura.running), ("Devotion Aura", "Retribution Aura"))
        self.assertEqual(g.errors, [])
