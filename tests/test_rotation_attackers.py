"""Attacker evidence in the Lua mock, including hidden and overlapping unit tokens."""
import test_rotation_display as display


class RotationAttackers(display.Base):
    UNITS = """
        mobs = {}
        local exists, guid, attack = UnitExists, UnitGUID, UnitCanAttack
        local same, combat, dead = UnitIsUnit, UnitAffectingCombat, UnitIsDead
        function UnitExists(u)
            return mobs[u] ~= nil or exists(u)
        end
        function UnitGUID(u)
            if mobs[u] then return mobs[u].id end
            return guid(u)
        end
        function UnitCanAttack(who, u)
            return mobs[u] ~= nil or attack(who, u)
        end
        function UnitIsDead(u)
            return (mobs[u] and mobs[u].dead) or dead(u)
        end
        function UnitAffectingCombat(u)
            return mobs[u] ~= nil or combat(u)
        end
        function UnitIsUnit(a, b)
            local source = mobs[a:gsub("target$", "")]
            if b == "player" and source then return source.victim == true end
            if mobs[a] and mobs[b] then
                if hiddenIdentity then return Mock.secret("boolean", "same") end
                return mobs[a] == mobs[b]
            end
            return same(a, b)
        end
        function UnitDetailedThreatSituation(who, u)
            local m = mobs[u]
            if not m or m.idle then return end
            if m.hidden then return Mock.secret("boolean", "tank"), Mock.secret("number", "status") end
            return false, 0
        end
        function UnitThreatSituation(who, u)
            if mobs[u] then return mobs[u].simple end
        end
        function IsInGroup() return partySize > 0 end
        function IsInRaid() return false end
        function GetNumSubgroupMembers() return partySize end
        partySize = 1
    """

    def pull(self, setup):
        g = self.start(self.UNITS)
        g.lua.execute(setup)
        g.enter_combat()
        self.addCleanup(lambda: self.assertEqual(g.errors, []))
        return g.ns.rotation.R.pull

    def test_zero_attackers_are_not_a_pack_or_a_positive_last_count(self):
        p = self.pull('mobs.nameplate1 = {id="A", idle=true}; UnitThreatSituation = function() return nil end')
        self.assertEqual(p.attackers, 0)
        self.assertEqual(self.text("title"), "FPL rotation: Count unknown")
        self.g.leave_combat()
        row = self.saved_pulls()[-1]
        self.assertEqual((row.attackers, row.lastCount, row.profile), (0, None, "Count unknown"))
        self.assertEqual(row.profileSource, "default")
        self.assertTrue(row.uncertain)

    def test_no_units_does_not_override_a_manual_pack_selection(self):
        self.pull("")
        self.g.slash("/fpl rotation 2-4")
        self.g.leave_combat()
        row = self.saved_pulls()[-1]
        self.assertEqual((row.profile, row.profileSource), ("2-4 attackers", "chosen"))

    def test_recap_retains_last_nonempty_count_without_changing_live_count(self):
        p = self.pull('mobs.target = {id="A"}; mobs.nameplate1 = {id="B"}')
        self.g.G.mobs.nameplate1 = None
        self.g.advance(.6)
        self.assertEqual(p.attackers, 1)
        self.g.G.mobs.target = None
        self.g.advance(.6)
        self.assertIsNone(p.attackers)
        self.g.leave_combat()
        row = self.saved_pulls()[-1]
        self.assertEqual((row.attackers, row.lastCount, row.profile), (2, 1, "1 attacker"))

    def test_hidden_target_attacking_player_without_plates(self):
        p = self.pull('mobs.target = {id="A", hidden=true, victim=true}')
        self.assertEqual(p.attackers, 1)
        self.assertFalse(p.uncertain)
        self.g.leave_combat()
        self.assertEqual(self.saved_pulls()[0].attackers, 1)

    def test_hidden_target_attacking_player_and_distinct_plate(self):
        p = self.pull("""
            mobs.target = {id="A", hidden=true, victim=true}
            mobs.nameplate1 = {id="B"}
        """)
        self.assertEqual((p.attackers, p.peak), (2, 2))
        self.assertFalse(p.uncertain)
        self.g.G.mobs.nameplate1 = self.g.G.mobs.target
        self.g.advance(0.6)
        self.assertEqual((p.attackers, p.peak), (1, 2))

    def test_solo_estimate_does_not_persist_as_confirmed_party_evidence(self):
        p = self.pull('partySize = 0; mobs.target = {id="A", hidden=true}')
        self.assertEqual(p.attackers, 1)
        self.assertTrue(p.uncertain)
        self.g.G.partySize = 1
        self.g.advance(0.6)
        self.assertIsNone(p.attackers)
        self.assertTrue(p.uncertain)
        self.g.G.mobs.target.simple = 0
        self.g.advance(0.6)
        self.assertEqual(p.attackers, 1)
        self.assertFalse(p.uncertain)
        self.assertTrue(p.partial)

    def test_multiple_tokens_and_hidden_threat_for_same_enemy(self):
        p = self.pull("""
            hiddenIdentity = true
            mobs.target = {id="A"}
            mobs.nameplate1 = {id="A", hidden=true}
            mobs.nameplate2 = {id="B"}
            mobs.nameplate3 = {id="B"}
        """)
        self.assertEqual((p.attackers, p.peak), (2, 2))
        self.assertFalse(p.uncertain)

    def test_unreadable_identity_does_not_add_target_to_plate_count(self):
        p = self.pull("""
            hiddenIdentity = true
            mobs.target = {id=Mock.secret("string", "guid")}
            mobs.nameplate1 = {id="B"}
        """)
        self.assertEqual(p.attackers, 1)
        self.assertTrue(p.uncertain)

    def test_added_plate_with_hidden_existence_but_readable_threat(self):
        p = self.pull('mobs.target = {id="A"}')
        self.g.lua.execute("""
            mobs.nameplate1 = {id="B"}
            local exists = UnitExists
            function UnitExists(unit)
                if unit == "nameplate1" then return Mock.secret("boolean", "exists") end
                return exists(unit)
            end
        """)
        self.g.fire("NAME_PLATE_UNIT_ADDED", "nameplate1")
        self.g.advance(0.6)
        self.assertEqual(p.attackers, 2)
        self.g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate1")
        self.g.advance(0.6)
        self.assertEqual((p.attackers, p.peak), (1, 2))

    def test_party_target_cannot_duplicate_plate_when_guids_are_hidden(self):
        p = self.pull("""
            mobs.nameplate1 = {id=Mock.secret("string", "guid")}
            mobs.party1target = mobs.nameplate1
            mobs.target = {id=Mock.secret("string", "guid")}
        """)
        self.assertEqual(p.attackers, 2)
        self.assertFalse(p.uncertain)

    def test_boss_end_with_remaining_adds_uses_count_and_keeps_encounter_name(self):
        g = self.start(self.UNITS + 'Mock.allowEvents({"ENCOUNTER_START", "ENCOUNTER_END"})')
        g.lua.execute('mobs.target = {id="A"}')
        g.enter_combat()
        g.fire("ENCOUNTER_START", 11, "Gahz'rilla", 1, 5)
        self.assertIn("Gahz'rilla", self.text("title"))
        g.fire("ENCOUNTER_END", 12, "Other", 1, 5, 1)
        g.advance(.6)
        self.assertIn("Gahz'rilla", self.text("title"))
        g.lua.execute('mobs.target = {id="B"}; mobs.party1target = {id="C"}')
        g.fire("ENCOUNTER_END", 11, "Gahz'rilla", 1, 5, 1)
        g.advance(.6)
        self.assertIn("2-4 attackers", self.text("title"))
        g.lua.execute('mobs.party1target = nil')
        g.advance(.6)
        self.assertEqual(self.text("title"), "FPL rotation: 1 attacker")
        g.leave_combat()
        row = self.saved_pulls()[-1]
        self.assertEqual((row.profile, row.bossProfile, row.boss), ("1 attacker", "Gahz'rilla", True))
        self.assertIn("Gahz'rilla", " ".join(g.slash("/fpl rotation reads")))
        self.assertEqual(g.errors, [])

    def test_boss_end_without_adds_preserves_recap_and_next_encounter(self):
        g = self.start(self.UNITS + 'Mock.allowEvents({"ENCOUNTER_START", "ENCOUNTER_END"})')
        g.lua.execute('mobs.target = {id="A"}')
        g.enter_combat()
        g.fire("ENCOUNTER_START", 11, "Gahz'rilla", 1, 5)
        g.lua.execute('mobs.target = {id="B"}')
        g.fire("ENCOUNTER_END", 11, "Gahz'rilla", 1, 5, 1)
        g.advance(.6)
        self.assertIn("1 attacker", self.text("title"))
        g.fire("ENCOUNTER_START", 11, "Gahz'rilla", 1, 5)
        self.assertIn("Gahz'rilla", self.text("title"))
        g.lua.execute('mobs.target = nil')
        g.fire("ENCOUNTER_END", 11, "Gahz'rilla", 1, 5, 1)
        g.advance(.6)
        g.leave_combat()
        row = self.saved_pulls()[-1]
        self.assertEqual(row.profile, "Gahz'rilla")
        self.assertIsNone(row.bossProfile)
        self.assertEqual(g.errors, [])

    def test_recognizing_boss_at_same_count_does_not_record_extra_attackers(self):
        p = self.pull("""
            mobs.target = {id="A"}
            GetInstanceInfo = function() return "Zul'Farrak" end
            local profiles = Mock.addon.rotation.R.d.profiles
            profiles[1].seconds, profiles[1].npcs = 50, {123}
            profiles[2].seconds = 10
        """)
        self.assertEqual(p.opening, "1 attacker")
        self.g.G.mobs.target.id = "Creature-0-1-2-3-123-ABC"
        self.g.advance(0.6)
        self.assertTrue(p.boss)
        self.assertFalse(p.expanded)
        self.assertIsNone(p.accuracy.revised)

    def test_party_targets_with_plates_hidden_and_then_visible(self):
        p = self.pull("""
            partySize = 4
            mobs.target = {id="A"}
            mobs.party1target = {id="B"}
            mobs.party2target = {id="B"}
            mobs.party3target = {id="C", idle=true}
            mobs.party4target = {id="D", dead=true}
        """)
        self.assertEqual(p.attackers, 2)
        self.g.lua.execute('mobs.nameplate1 = {id="B"}')
        self.g.fire("NAME_PLATE_UNIT_ADDED", "nameplate1")
        self.g.advance(0.6)
        self.assertEqual((p.attackers, p.peak), (2, 2))
        self.g.lua.execute('mobs.party1target, mobs.party2target, mobs.nameplate1 = nil, nil, nil')
        self.g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate1")
        self.g.advance(0.6)
        self.assertEqual((p.attackers, p.peak), (1, 2))
        self.assertTrue(p.hadPack)

    def test_dead_target_does_not_inflate_live_count(self):
        p = self.pull('mobs.target = {id="A", dead=true}; mobs.nameplate1 = {id="B"}')
        self.assertEqual(p.attackers, 1)
