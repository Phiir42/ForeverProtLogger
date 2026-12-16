"""Seal choices at and between simulated mana percentages and remaining seconds."""
from test_rotation_display import Base, HIDDEN_COOLDOWNS


FURY = "Seal of Fury"
WISDOM = "Seal of Wisdom"
CRUSADER = "Seal of the Crusader"


def cell(mana, seconds, plan="Wisdom", up=False):
    return dict(mana=mana, seconds=seconds, plan=plan, up=up)


class SealBoundaries(Base):
    def setUp(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget(dict(name="Guard", classification="elite"))
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.lifetimes = {Guard={seconds=20}}
            d.spells["Seal of Wisdom"] = {spell_id=20356, cost=153, duration=30}
            d.spells["Seal of the Crusader"].cost = 112
            d.spells["Seal of Fury"].cost = 126
            d.spells.Judgement.cost = 65
            UnitPowerMax = function() return 2000 end
            UnitPower = function() return mana end
            UnitDetailedThreatSituation = function() return true, 3 end
            r.lifetime = function() return left end
            function selectSeal(rows, percent, seconds, up, kind)
                mana, left = percent * 20, seconds
                d.seal_rows = rows
                r.pull.attackers, r.pull.sealSample = 1, {}
                r.casts.seal_name, r.casts.seal = "Seal of Fury", up and 30 or nil
                return r.pick({kind=kind, priority={"Seal of Fury", "Judgement"}}, d, 5)
            end
        """)

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def pick(self, rows, mana, seconds, up=False):
        return self.g.G.selectSeal(self.g.to_lua(rows), mana, seconds, up)

    def test_ordered_lookup_matches_shuffled_table_and_all_boundaries(self):
        rows = [cell(m, s, "Wisdom" if (m <= 60 and s >= 20) != up else "Fury", up)
                for up in (False, True) for m in range(10, 101, 10) for s in range(5, 71, 5)]
        def picks(table):
            data = self.g.to_lua(table)
            return [self.g.G.selectSeal(data, m, s, up) for up in (False, True)
                    for m in range(5, 106, 5) for s in (2, 5, 16, 19.99, 20, 21, 65, 67, 70, 71)]
        ordered = picks(rows)
        self.assertIn(WISDOM, ordered)
        self.assertEqual(ordered, picks(list(reversed(rows))))
        self.assertEqual(ordered, picks("".join(r["plan"][0] for r in rows)))

    def test_only_use_the_grid_for_this_enemy(self):
        self.g.ns.rotation.R.d.seal_grids = self.g.to_lua({"1 attacker": "W" * 280, "Single boss": "C" * 280})
        pick = self.g.G.selectSeal
        self.assertEqual(WISDOM, pick(None, 50, 20, False, "pack"))
        self.assertEqual(CRUSADER, pick(None, 50, 20, False, "boss"))
        self.g.ns.rotation.R.d.seal_grids["Single boss"] = None
        self.assertEqual(FURY, pick(None, 50, 20, False, "boss"))

    def setup_casts(self, plan):
        g = self.g
        g.G.plan = plan
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            clock, enemy, mana, left = 5, "enemy-A", 500, 20
            GetTime = function() return clock end
            UnitGUID = function() return enemy end
            C_Spell.GetSpellInfo = function() return nil end
            C_Spell.IsSpellUsable = function() return true, false end
            r.pull.attackers = 1
            d.seal_rows = {{up=false, mana=25, seconds=20, plan=plan},
                           {up=true, mana=25, seconds=20, plan=plan}}
            function nextSeal()
                return r.pick({priority={"Seal of the Crusader","Seal of Fury","Judgement"}}, d, clock)
            end
            function castSeal(name)
                r.onCast("player", nil, d.spells[name].spell_id)
            end
        """)
        return g.G

    def test_hold_survives_short_health_reset_only_after_observed_cast(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        s.castSeal(WISDOM)
        s.castSeal("Judgement")
        s.clock = 12
        self.assertNotEqual(s.nextSeal(), FURY)
        s.left, s.clock = None, 14.5
        self.assertNotEqual(s.nextSeal(), FURY)
        s.clock = 15.1
        self.assertEqual(s.nextSeal(), FURY)
        s.left, s.mana = 20, 1000
        self.assertEqual(s.nextSeal(), FURY)
        s.left, s.mana = 5, 500
        self.assertEqual(s.nextSeal(), FURY)

    def test_recovering_threat_overrides_a_confirmed_wisdom_hold(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        s.castSeal(WISDOM)
        s.castSeal("Judgement")
        self.g.lua.execute('Mock.addon.rotation.R.pressure = function() return "Recover threat" end')
        self.assertEqual(s.nextSeal(), FURY)

    def test_target_change_invalidates_an_unaccepted_hold(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        self.g.fire("PLAYER_TARGET_CHANGED")
        s.castSeal(WISDOM)
        self.assertIsNone(s.Mock.addon.rotation.R.pull.holding)

    def test_hidden_panel_and_an_unplanned_seal_clear_wisdom_intent(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        s.Mock.addon.rotation.R.show(False)
        self.assertIsNone(s.Mock.addon.rotation.R.pull.holdHint)
        s.Mock.addon.rotation.R.show(True)
        self.assertEqual(s.nextSeal(), WISDOM)
        s.castSeal(WISDOM)
        self.assertIsNotNone(s.Mock.addon.rotation.R.pull.holding)
        self.g.lua.execute("""
            C_Spell.GetSpellInfo = function() return {name="Seal of Light"} end
            Mock.addon.rotation.R.onCast("player", nil, 990002)
        """)
        self.assertIsNone(s.Mock.addon.rotation.R.pull.holding)
        self.assertEqual(s.Mock.addon.rotation.R.casts.seal_name, "Seal of Light")

    def test_party_tanking_the_new_target_overrides_wisdom(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        s.castSeal(WISDOM)
        s.castSeal("Judgement")
        s.enemy, s.clock, s.left = "enemy-B", 14, None
        self.g.lua.execute("""
            IsInRaid = function() return false end
            GetNumSubgroupMembers = function() return 1 end
            UnitDetailedThreatSituation = function(unit)
                return unit == "party1", nil, nil, nil, 0
            end
        """)
        self.assertEqual(s.nextSeal(), FURY)
        self.assertEqual(s.Mock.addon.rotation.R.mode, "Recover threat")
        s.castSeal(FURY)
        self.assertIsNone(s.Mock.addon.rotation.R.pull.holding)

    def test_delayed_manual_wisdom_does_not_inherit_old_hold(self):
        s = self.setup_casts("Hold")
        self.assertEqual(s.nextSeal(), WISDOM)
        s.clock = 5.6
        s.castSeal(WISDOM)
        s.castSeal("Judgement")
        self.assertEqual(s.nextSeal(), FURY)

    def test_expired_setup_is_not_repeated_on_the_same_guid(self):
        s = self.setup_casts("Crusader")
        self.assertEqual(s.nextSeal(), CRUSADER)
        s.castSeal(CRUSADER)
        s.castSeal("Judgement")
        s.clock = 60
        self.assertEqual(s.nextSeal(), FURY)
        s.enemy = "enemy-B"
        self.assertEqual(s.nextSeal(), CRUSADER)
        s.enemy, s.left = "enemy-A", None
        self.assertEqual(s.nextSeal(), FURY)

    def test_exact_cell_needs_no_neighbor(self):
        rows = [cell(25, 20, "Fury"), cell(50, 20, "Crusader"), cell(50, 25, "Fury")]
        self.assertEqual(self.pick(rows, 50, 20), CRUSADER)
        self.assertEqual(self.pick([cell(25, 15, "Late", True)], 25, 15, True), WISDOM)

    def test_one_exact_axis_requires_only_the_other_axis_to_agree(self):
        rows = [cell(25, 20), cell(50, 20), cell(25, 30), cell(50, 30, "Fury")]
        self.assertEqual(self.pick(rows, 30, 20), WISDOM)
        self.assertEqual(self.pick(rows, 25, 21), WISDOM)
        self.assertEqual(self.pick(rows, 30, 30), FURY)
        self.assertEqual(self.pick(rows, 50, 21), FURY)

    def test_between_cells_requires_all_four_plans_even_in_reverse_order(self):
        rows = [cell(m, s) for m in (25, 50) for s in (30, 40)]
        self.assertEqual(self.pick(rows, 30, 31.5), WISDOM)
        for plan in ("Fury", "Hold", "Crusader"):
            rows[-1] = cell(50, 40, plan)
            for order in (rows, rows[::-1]):
                with self.subTest(plan=plan, first=order[0]):
                    self.assertEqual(self.pick(order, 30, 31.5), FURY)

    def test_missing_corner_cannot_be_filled_by_duplicate_or_other_fury_state(self):
        rows = [cell(25, 20), cell(50, 20), cell(25, 30), cell(25, 30), cell(50, 30, up=True)]
        self.assertEqual(self.pick(rows, 30, 21), FURY)
        self.assertEqual(self.pick(rows, 30, 21, True), "Judgement")

    def test_fury_states_have_independent_bounds(self):
        rows = [cell(m, s, "Crusader", True) for m in (25, 50) for s in (30, 50)]
        rows += [cell(30, 40, "Fury")]
        self.assertEqual(self.pick(rows, 30, 40, True), CRUSADER)
        self.assertEqual(self.pick(rows, 30, 40), FURY)

    def test_never_extrapolate_even_when_nearest_cell_is_affordable(self):
        rows = [cell(m, s) for m in (25, 75) for s in (10, 90)]
        for mana, seconds in ((24, 10), (76, 90), (25, 9.9), (75, 90.1)):
            with self.subTest(mana=mana, seconds=seconds):
                self.assertEqual(self.pick(rows, mana, seconds), FURY)


class HiddenMana(Base):
    """Current mana is secret in combat on Forever. The per-spell mana flag stands in for it."""

    def setUp(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Seal of Wisdom"] = {spell_id=20356, cost=153, duration=30}
            UnitPower = function() return Mock.secret("number", 100) end
            UnitGUID = function() return "enemy-A" end
            short = {}
            C_Spell.IsSpellUsable = function(id)
                if short[id] then return false, true end
                return true, false
            end
            function lowOn(...)
                short = {}
                for _, name in ipairs({...}) do short[d.spells[name].spell_id] = true end
            end
            function nextPick(attackers, seal, debuff, left)
                r.pull.attackers = attackers
                r.casts.seal_name, r.casts.seal = seal, seal and 60 or nil
                r.casts.judged_name, r.casts.judged = debuff, debuff and 60 or nil
                r.lifetime = function() return left end
                local pick = r.pick({priority={"Holy Shield", "Seal of Fury", "Judgement", "Consecration"}}, d, 5)
                return pick, r.reason
            end
        """)

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def test_wisdom_then_judgement_when_an_expensive_spell_lacks_mana(self):
        G = self.g.G
        self.assertNotEqual(G.nextPick(1, FURY, None, None)[0], WISDOM)          # every spell affordable
        G.lowOn("Consecration")
        self.assertEqual(G.nextPick(1, FURY, None, None), (WISDOM, "Low mana: Wisdom, then Judgement"))
        self.assertEqual(G.nextPick(1, None, None, None)[0], WISDOM)
        self.assertEqual(G.nextPick(1, WISDOM, None, None)[0], "Judgement")
        self.assertNotEqual(G.nextPick(1, FURY, None, 5)[0], WISDOM)             # the enemy dies too soon
        self.assertNotEqual(G.nextPick(3, FURY, None, None)[0], WISDOM)          # a pack: Holy Shield still affordable
        G.lowOn("Consecration", "Holy Shield")
        self.assertEqual(G.nextPick(3, FURY, None, None)[0], WISDOM)
        G.lowOn("Consecration", "Holy Shield", "Seal of Wisdom")
        self.assertNotEqual(G.nextPick(1, FURY, None, None)[0], WISDOM)          # Wisdom itself lacks mana

