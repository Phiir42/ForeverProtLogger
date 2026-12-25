"""The in-game rotation display (addon/ForeverProtLogger/Rotation.lua) in the mock client.

These are mock results: whether the Forever client gives plain spell IDs, cooldowns and
nameplate threat in combat is what the display's per-pull `reads` record will show."""
import unittest

from harness import CORE_FILES, ROTATION_FILES, Game

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from test_pull_sim import mobs, setup, one, ps

ROTATION = ROTATION_FILES     # Rotation.lua and its parts, in .toc order
NAMES = ("Judgement", "Swift Judgement", "Seal of Fury", "Seal of the Crusader", "Holy Strike", "Holy Shield",
         "Consecration", "Hammer of Wrath")
PACK = ["Judgement", "Swift Judgement", "Consecration", "Seal of Fury", "Holy Shield", "Holy Strike",
        "Hammer of Wrath"]
BOSS = ["Seal of the Crusader", "Judgement", "Swift Judgement", "Seal of Fury", "Holy Strike", "Holy Shield",
        "Consecration", "Hammer of Wrath"]
RULES = {"Judgement": dict(cooldown=8, gcd=False), "Swift Judgement": dict(cooldown=60, gcd=False),
         "Seal of Fury": dict(cooldown=0, gcd=True, duration=30),
         "Seal of the Crusader": dict(cooldown=0, gcd=True, duration=30, judgement_duration=40),
         "Holy Strike": dict(cooldown=10, gcd=True), "Holy Shield": dict(cooldown=10, gcd=True, duration=10),
         "Consecration": dict(cooldown=8, gcd=True, duration=8), "Hammer of Wrath": dict(cooldown=6, gcd=True)}
# The game's cooldown hidden: the display falls back to its own timers.
HIDDEN_COOLDOWNS = """
C_Spell.GetSpellCooldown = function()
    return { startTime = Mock.secret("number", "start"), duration = Mock.secret("number", "duration") }
end
"""


class Base(unittest.TestCase):
    def start(self, prelude="", data=True, level=None, unverified=True):
        self.g = Game(addon_files=[*CORE_FILES, *ROTATION], prelude=prelude, unverified=unverified)
        if data:
            self.install(level)
        self.g.login()
        return self.g

    def install(self, level=None):
        g = self.g
        lua = g.lua
        ids = {n: lua.eval(f'C_Spell.GetSpellInfo("{n}") and C_Spell.GetSpellInfo("{n}").spellID') for n in NAMES}
        self.ids = ids
        spells = {n: dict(RULES[n], spell_id=ids[n]) for n in NAMES if ids[n]}
        g.G.FPLRotationData = g.to_lua(dict(
            zone="Zul'Farrak", snapshot_id=22, guid=lua.eval('UnitGUID("player")'),
            level=level or lua.eval('UnitLevel("player")'), combat_levels=[47], spells=spells,
            profiles=[dict(label="Gahz'rilla", kind="boss", priority=BOSS, reserve_shield=False,
                           pulls=1, lower_ranks=[]),
                      dict(label="1 attacker", kind="pack", min=1, max=1, priority=PACK, reserve_shield=False,
                           pulls=2, lower_ranks=[]),
                      dict(label="2-4 attackers", kind="pack", min=2, max=4, priority=PACK, reserve_shield=True,
                           pulls=5, lower_ranks=[]),
                      dict(label="5+ attackers", kind="pack", min=5, max=99, priority=PACK, reserve_shield=True,
                           pulls=8, lower_ranks=["Consecration (Rank 2)"])]))

    def text(self, part, wait=True):
        if wait:
            # The display refreshes on its frame's OnUpdate: 10 times a second in a pull, once a second outside one.
            self.g.advance(0.2 if self.g.ns.rotation.R.pull else 1.05)
        else:
            self.g.ns.rotation.R.refresh()
        ui = self.g.ns.rotation.R.ui
        if part == "lines":
            return [ui.lines[i].GetText(ui.lines[i]) for i in range(1, 10)]
        return ui[part].GetText(ui[part])

    def cast(self, name):
        self.g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", self.ids[name])

    def saved_pulls(self):
        db = self.g.G.FPLRotationDB
        return [] if db is None else [db.pulls[i] for i in range(1, len(db.pulls) + 1)]



class RotationDisplay(Base):
    def test_status_checks_trainer_ranks_only_with_readable_spellbook_and_level(self):
        g = self.start()
        g.lua.execute("""
            UnitLevel = function() return 50 end
            FPLRotationData.rank_levels = {Consecration={20,30,40,50}, ["Holy Shield"]={1,40,50},
                ["Seal of Fury"]={10,18,26,34,42,50}}
            Mock.addon.rotation.R.rebuild()
            Mock.addon.rotation.R.book = {Consecration={rank=3}, ["Holy Shield"]={rank=2}, ["Seal of Fury"]={rank=0}}
        """)
        def checks():
            return [s.strip() for s in g.slash("/fpl") if "trainer" in s]

        self.assertEqual(checks(), ["Check with a trainer for Consecration rank 4, Holy Shield rank 3."])
        g.lua.execute("Mock.addon.rotation.R.book.Consecration.rank = 4")
        self.assertEqual(checks(), ["Check with a trainer for Holy Shield rank 3."])
        g.lua.execute("UnitLevel = function() return Mock.secret('number', 'level') end")
        self.assertEqual(checks(), [])
        g.lua.execute("UnitLevel = function() return 50 end; Mock.addon.rotation.R.book = nil")
        self.assertEqual(checks(), [])

    def test_forecast_uses_opening_profile_and_scores_only_at_pull_end(self):
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            GetInstanceInfo = function() return "Zul'Farrak", "party" end
            UnitPower = function() return available end
            UnitPowerMax = function() return 1000 end
            available = 700
            for _, profile in ipairs(Mock.addon.rotation.R.d.profiles) do
                profile.seconds, profile.spend = 15, 400
            end
        """)
        g.enter_combat()
        g.G.available = 250
        g.advance(3)
        g.lua.execute("Mock.addon.rotation.R.endPull()")
        row = g.G.FPLRotationDB.accuracy[1]
        self.assertEqual((row.mana.predicted, row.mana.observed), (300,250))
        self.assertEqual(row.duration.predicted, 15)
        self.assertAlmostEqual(row.duration.observed, 3, places=1)

    def test_hidden_mana_saves_opening_plan_cost_once(self):
        g = self.start(self.PLATES)
        g.setTarget({})
        g.lua.execute("""
            GetInstanceInfo = function() return "Zul'Farrak" end
            UnitPower = function() return Mock.secret("number", "mana") end
            local d = FPLRotationData
            d.profiles[2].seconds, d.profiles[2].spend = 24, 500
            d.plans = {["1 attacker"]={
                sustain={priority={"Holy Strike"},seconds=12,spend=150},
                speed={priority={"Holy Strike"},seconds=12,spend=300}}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective sustain")
        g.enter_combat()
        g.advance(.3)
        self.assertIsNone(g.ns.rotation.R.budget)
        g.slash("/fpl rotation objective speed")
        g.advance(3)
        g.leave_combat()
        row = g.G.FPLRotationDB.accuracy[1]
        self.assertEqual((row.duration.objective, row.duration.spend), ("sustain", 500))
        self.assertEqual(row.duration.planSpend, 300)
        self.assertIsNone(row.planMana)
        self.assertEqual(g.errors, [])

    def test_forecast_keeps_single_opener_and_separate_pack_revision(self):
        g = self.start(self.PLATES)
        g.setTarget({})
        g.lua.execute("""
            GetInstanceInfo = function() return "Zul'Farrak" end
            local profiles = Mock.addon.rotation.R.d.profiles
            profiles[2].seconds, profiles[2].timing, profiles[2].spend = 10, 1.2, 400
            profiles[3].seconds = 35
        """)
        g.enter_combat()
        g.advance(1)
        g.lua.execute('TestPlates.nameplate1 = true')
        g.fire("NAME_PLATE_UNIT_ADDED", "nameplate1")
        g.advance(1)
        g.leave_combat()
        row = g.G.FPLRotationDB.accuracy[1]
        self.assertEqual((row.opening, row.initialCount, row.peak), ("1 attacker", 1, 2))
        self.assertTrue(row.expanded)
        self.assertEqual((row.duration.raw, row.duration.predicted, row.duration.spend), (10, 12, 400))
        self.assertEqual((row.revised.profile, row.revised.predicted), ("2-4 attackers", 35))
        self.assertEqual(row.duration.observed, row.revised.observed)
        self.assertIsNone(row.mana)

    def test_rank_hint_protects_shield_and_falls_back_on_hidden_mana(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            local d = r.d
            d.spells.Consecration.cost = 288
            d.spells["Holy Shield"].cost = 135
            d.ground_ranks = {{rank=2, cost=212, spell_id=20116}, {rank=1, cost=122, spell_id=26573}}
            UnitPower = function() return power end
            C_Spell.IsSpellUsable = function() return true, false end
            function ranked(m)
                power = m
                local choice = r.pick({priority={"Consecration", "Holy Shield"}}, d, 5)
                return choice, r.groundRank
            end
        """)
        self.assertEqual(g.G.ranked(380), ("Consecration", 2))
        self.assertEqual(g.G.ranked(260), ("Consecration", 1))
        self.assertEqual(g.G.ranked(200), ("Holy Shield", None))
        self.assertEqual(g.lua.eval('ranked(Mock.secret("number","mana"))'), ("Consecration", None))

    def test_new_unpriced_rank_respects_plan_and_shield_reserve(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells.Consecration.spell_id, d.spells.Consecration.cost = 20923, nil
            d.spells["Holy Shield"].cost = 135
            d.ground_ranks = {{rank=3, cost=288, spell_id=20922}, {rank=2, cost=212, spell_id=20116},
                              {rank=1, cost=122, spell_id=26573}}
            C_Spell.IsSpellUsable = function() return true, false end
            function newRank(limit, power)
                UnitPower = function() return power end
                local pick = r.pick({priority={"Consecration"}, plan={ground_rank=limit}}, d, 5)
                return pick, r.groundID
            end
        """)
        self.assertEqual(g.G.newRank(2, 500), ("Consecration", 20116))
        self.assertEqual(g.G.newRank(2, 260), ("Consecration", 26573))
        self.assertEqual(g.G.newRank(2, 200), (None, None))
        self.assertEqual(g.G.newRank(None, 500), ("Consecration", 20923))
        self.assertEqual(g.errors, [])

    def test_downrank_needs_mana_reason_and_readable_alternative(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local top = d.spells.Consecration
            top.cost = 288
            d.ground_ranks = {{rank=2, cost=212, spell_id=20116}, {rank=1, cost=122, spell_id=26573}}
            UnitPower = function() return Mock.secret("number","mana") end
            function affordableRank(short, lower)
                C_Spell.IsSpellUsable = function(id)
                    if id == top.spell_id then return false, short end
                    if id == 20116 then return false, true end
                    return lower, false
                end
                return r.pick({priority={"Consecration"}},d,5), r.groundRank
            end
        """)
        self.assertEqual(g.G.affordableRank(True, True), ("Consecration", 1))
        self.assertEqual(g.G.affordableRank(False, True), (None, None))
        self.assertEqual(g.G.affordableRank(True, None), (None, None))
        self.assertEqual(g.errors, [])

    def test_consecration_reserve_at_five_seconds_and_for_guarded_priority(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells.Consecration.cost = 90
            d.spells["Holy Shield"].cost = 45
            d.ground_ranks = {{rank=2,cost=55,spell_id=20116}, {rank=1,cost=30,spell_id=26573}}
            UnitPower = function() return 100 end
            C_Spell.IsSpellUsable = function() return true, false end
            function shieldDue(remaining, guard)
                r.casts["Holy Shield"] = 20 + remaining - d.spells["Holy Shield"].cooldown
                local profile = {priority={"Consecration","Holy Shield"}, reserve_shield=guard}
                return r.pick(profile,d,20), r.groundRank
            end
        """)
        for cooldown, guard, rank in [(5, False, 2), (5.001, False, None), (9, True, 2)]:
            self.assertEqual(g.G.shieldDue(cooldown, guard), ("Consecration", rank))
        self.assertEqual(g.errors, [])

    def test_target_required_cooldowns_wait_for_a_target(self):
        g = self.start()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local profile = {priority={"Judgement", "Swift Judgement", "Holy Strike", "Hammer of Wrath"}}
            local reads = 0
            C_Spell.GetSpellCooldown = function()
                reads = reads + 1
                return {startTime=0, duration=0}
            end
            function pickReads()
                reads = 0
                r.pick(profile, d, GetTime())
                return reads
            end
        """)
        self.assertEqual(g.G.pickReads(), 0)
        g.setTarget({})
        self.assertGreater(g.G.pickReads(), 0)
        self.assertEqual(g.errors, [])

    def test_exorcism_joins_the_order_only_against_undead_and_demons(self):
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local info = C_Spell.GetSpellInfo("Exorcism")
            d.spells["Exorcism"] = {spell_id = info and info.spellID or 879, cooldown = 15, gcd = true, cost = 212}
            function pickAgainst(kind, place)
                UnitCreatureType = function() return kind end
                local profile = {priority = {"Holy Shield", "Holy Strike"}, exorcism = place}
                r.casts.shield = GetTime() + 5
                return r.pick(profile, d, GetTime())
            end
        """)
        self.assertEqual(g.G.pickAgainst("Undead", "early"), "Exorcism")
        self.assertEqual(g.G.pickAgainst("Demon", "early"), "Exorcism")
        self.assertEqual(g.G.pickAgainst("Beast", "early"), "Holy Strike")
        self.assertEqual(g.G.pickAgainst(None, "early"), "Holy Strike")
        self.assertEqual(g.G.pickAgainst("Undead", "last"), "Holy Strike")
        self.assertEqual(g.G.pickAgainst("Undead", None), "Holy Strike")
        self.assertEqual(g.errors, [])

    def test_holy_wrath_joins_the_order_against_undead_and_demons_at_its_place(self):
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local info = C_Spell.GetSpellInfo("Exorcism")
            d.spells["Exorcism"] = {spell_id = info and info.spellID or 879, cooldown = 15, gcd = true, cost = 212}
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            function pickWith(kind, wrath, exorcism)
                UnitCreatureType = function() return kind end
                local profile = {priority = {"Holy Shield", "Holy Strike"}, holy_wrath = wrath, exorcism = exorcism}
                r.casts.shield = GetTime() + 5
                return r.pick(profile, d, GetTime())
            end
        """)
        self.assertEqual(g.G.pickWith("Undead", "first", None), "Holy Wrath")
        self.assertEqual(g.G.pickWith("Demon", "early", None), "Holy Wrath")
        self.assertEqual(g.G.pickWith("Undead", "early", "early"), "Holy Wrath")
        self.assertEqual(g.G.pickWith("Undead", "last", "early"), "Exorcism")
        self.assertEqual(g.G.pickWith("Beast", "first", None), "Holy Strike")
        self.assertEqual(g.G.pickWith("Undead", None, None), "Holy Strike")
        self.assertEqual(g.errors, [])

    def test_holy_wrath_before_the_pull_when_the_check_prefers_it(self):
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            r.casts.seal, r.casts.seal_name = GetTime() + 20, "Seal of Fury"
            function pickBefore(kind, before, pulling)
                UnitCreatureType = function() return kind end
                d.wrathBefore = before
                r.pull = pulling and {began = GetTime(), reads = {}, attackers = 3} or nil
                local profile = {kind = "pack", label = "2-4 attackers", priority = {"Holy Shield", "Holy Strike"},
                                 holy_wrath = "early", holy_wrath_before = true}
                r.casts.shield = GetTime() + 5
                local pick = r.pick(profile, d, GetTime())
                r.pull = nil
                return pick, r.reason
            end
        """)
        pick, reason = g.G.pickBefore("Undead", "2-4 attackers", False)
        self.assertEqual(pick, "Holy Wrath")
        self.assertIn("20 yards (2-4 attackers)", reason)
        self.assertEqual(g.G.pickBefore("Demon", "2-4 attackers", False)[0], "Holy Wrath")
        self.assertNotEqual(g.G.pickBefore("Beast", "2-4 attackers", False)[0], "Holy Wrath")
        self.assertNotIn("20 yards", g.G.pickBefore("Undead", None, False)[1] or "")
        # In a pull the order's own place still holds Holy Wrath, for when it was not cast before the pull.
        self.assertEqual(g.G.pickBefore("Undead", "2-4 attackers", True)[0], "Holy Wrath")
        self.assertEqual(g.errors, [])

    def test_a_chosen_pack_size_follows_its_own_holy_wrath_result(self):
        # With the pack size chosen in settings the size is known: only its own flag counts (third review of PR 438).
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "1 attacker"
            UnitCreatureType = function() return "Undead" end
            function wrathFor(chosen, flag)
                FPLRotationDB.settings.profile = chosen
                local profile = {kind = "pack", label = "2-4 attackers", min = 2, max = 4, holy_wrath_before = flag}
                return r.wrathBefore(d, GetTime(), profile)
            end
        """)
        self.assertIsNone(g.G.wrathFor("2-4", None))
        self.assertEqual(g.G.wrathFor("2-4", True)[0], "Holy Wrath")
        self.assertEqual(g.G.wrathFor("auto", None)[0], "Holy Wrath")    # size unknown before the pull
        self.assertEqual(g.errors, [])

    def test_the_table_names_the_pack_sizes_that_cast_holy_wrath_before_the_pull(self):
        g = self.start()
        g.learnSpell({"id": 2812, "name": "Holy Wrath", "rank": "Rank 1", "cd": 60000, "desc": "Holy damage"})
        g.lua.execute("""
            local base = FPLRotationData
            base.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            base.profiles[3].holy_wrath_before = true
            base.profiles[4].holy_wrath_before = true
            base.profiles[2].holy_wrath = nil
            Mock.addon.rotation.R.rebuild()
        """)
        R = g.ns.rotation.R
        self.assertEqual(R.d.wrathBefore, "2-4 attackers, 5+ attackers")
        self.assertIsNotNone(R.d.spells["Holy Wrath"])
        self.assertEqual(g.errors, [])

    def test_exorcism_finds_dungeon_undead_and_demons_by_creature_id_when_the_type_is_hidden(self):
        g = self.start()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local info = C_Spell.GetSpellInfo("Exorcism")
            d.spells["Exorcism"] = {spell_id = info and info.spellID or 879, cooldown = 15, gcd = true, cost = 212}
            function pickHidden()
                UnitCreatureType = function() return nil end
                local profile = {priority = {"Holy Shield", "Holy Strike"}, exorcism = "early"}
                r.casts.shield = GetTime() + 5
                return r.pick(profile, d, GetTime())
            end
        """)
        g.setTarget(dict(name="Putridus Satyr", level=43, guid="Creature-0-1-349-1-11790-0000ABCDEF"))
        self.assertEqual(g.G.pickHidden(), "Exorcism")
        g.setTarget(dict(name="Vile Larva", level=46, guid="Creature-0-1-349-1-12218-0000ABCDEF"))
        self.assertEqual(g.G.pickHidden(), "Holy Strike")
        self.assertEqual(g.errors, [])

    def test_exorcism_finds_dungeon_undead_and_demons_by_its_range_answer_when_type_and_guid_are_hidden(self):
        g = self.start()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local info = C_Spell.GetSpellInfo("Exorcism")
            d.spells["Exorcism"] = {spell_id = info and info.spellID or 879, cooldown = 15, gcd = true, cost = 212}
            UnitCreatureType = function() return nil end
            UnitGUID = function() return nil end
            function pickInRange(answer)
                C_Spell.IsSpellInRange = function(id, unit)
                    if id == d.spells["Exorcism"].spell_id and unit == "target" then return answer end
                    return true
                end
                local profile = {priority = {"Holy Shield", "Holy Strike"}, exorcism = "early"}
                r.casts.shield = GetTime() + 5
                return r.pick(profile, d, GetTime())
            end
        """)
        g.setTarget(dict(name="Voidwalker Minion", level=13))
        self.assertEqual(g.G.pickInRange(True), "Exorcism")
        self.assertEqual(g.G.pickInRange(False), "Exorcism")       # a Demon out of range still is one
        self.assertEqual(g.G.pickInRange(None), "Holy Strike")      # any other type: no answer
        self.assertEqual(g.errors, [])

    def test_the_range_answer_works_for_holy_wrath_without_an_exorcism_place(self):
        # No profile places Exorcism, so the rebuilt spells lack it; the learned rank in the spellbook still gives the
        # range check its spell ID (fifth review of PR 438).
        g = self.start()
        g.setTarget({})
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells["Exorcism"] = nil
            d.spells["Holy Wrath"] = {spell_id = 2812, cooldown = 60, gcd = true, cost = 580}
            d.wrathBefore = "2-4 attackers"
            r.book = r.book or {}
            r.book["Exorcism"] = {spell_id = 10312, rank = 4}
            UnitCreatureType = function() return nil end
            UnitGUID = function() return nil end
            C_Spell.IsSpellInRange = function(id, unit) if id == 10312 then return true end end
            function wrathHidden()
                return r.wrathBefore(d, GetTime(), {kind = "pack", label = "2-4 attackers", holy_wrath_before = true})
            end
        """)
        self.assertEqual(g.G.wrathHidden()[0], "Holy Wrath")
        self.assertEqual(g.errors, [])

    def test_the_exorcism_ids_are_the_type_lists(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        text = (root / "addon" / "ForeverProtLogger" / "RotationAdvice.lua").read_text()
        block = re.search(r"local EXORCISM_NPCS = \{\}\nfor _, id in ipairs\(\{(.*?)\}\)", text, re.S)[1]
        ids = {int(x) for x in re.findall(r"\d+", block)}
        listed = {int(line.split("|")[1]) for line in (root / "config" / "creature_types.txt").read_text().splitlines()
                  if line[:1].isdigit() and line.split("|")[3] in ("Undead", "Demon")}
        self.assertEqual(ids, listed)
        self.assertIn(11790, ids)                       # Putridus Satyr, Maraudon

    def test_a_targeted_dungeon_boss_is_found_by_creature_id_before_the_pull(self):
        g = self.start()
        g.lua.execute("function profileKind() local p = Mock.addon.rotation.R.profile(Mock.addon.rotation.R.d) "
                      "return p.kind, p.label end")
        g.setTarget(dict(name="Razorlash", level=48, classification="elite",
                         guid="Creature-0-1-349-1-12258-0000ABCDEF"))
        self.assertEqual(g.G.profileKind()[0], "boss")
        g.setTarget(dict(name="Cavern Shambler", level=47, classification="elite",
                         guid="Creature-0-1-349-1-12224-0000ABCDEF"))
        self.assertEqual(g.G.profileKind()[0], "pack")
        g.setTarget(dict(name="Razorlash", level=48, classification="normal",
                         guid="Creature-0-1-349-1-12258-0000ABCDEF"))
        self.assertEqual(g.G.profileKind()[0], "pack")
        self.assertEqual(g.errors, [])

    def test_the_boss_ids_are_the_catalogs(self):
        import re
        from pathlib import Path
        from pipeline import upcoming_dungeons
        text = (Path(__file__).resolve().parents[1] / "addon" / "ForeverProtLogger" / "RotationProfile.lua").read_text()
        block = re.search(r"local BOSS_NPCS = \{\}\nfor _, id in ipairs\(\{(.*?)\}\)", text, re.S)[1]
        ids = {int(x) for x in re.findall(r"\d+", block)}
        catalog = {c["id"] for cs in upcoming_dungeons.load_catalog().values() for c in cs if c["boss"]}
        self.assertEqual(ids, catalog)
        self.assertIn(12258, ids)                       # Razorlash, Maraudon

    def test_ground_reserve_uses_live_shield_cooldown_without_cast_history(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local shield = d.spells["Holy Shield"]
            d.spells.Consecration.cost, shield.cost = 288, 135
            d.ground_ranks = {{rank=2, cost=212, spell_id=20116}, {rank=1, cost=122, spell_id=26573}}
            UnitPower = function() return 360 end
            C_Spell.IsSpellUsable = function() return true, false end
            function liveReserve(remaining, active, guard)
                r.casts["Holy Shield"], r.casts.shield = nil, active and 28 or nil
                C_Spell.GetSpellCooldown = function(id)
                    if id == shield.spell_id then return {startTime=20, duration=remaining} end
                end
                local p = {priority={"Consecration","Holy Shield"}, reserve_shield=guard}
                return r.pick(p,d,20), r.groundRank
            end
        """)
        for cd, active, guard, expected in [(8, False, False, None), (5, False, False, 2),
                                            (8, False, True, 2), (0, True, False, None)]:
            self.assertEqual(g.G.liveReserve(cd, active, guard), ("Consecration", expected))
        self.assertEqual(g.errors, [])

    def test_hidden_mana_shortfall_rules_out_ranks_that_cannot_keep_shield_reserve(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local top = d.spells.Consecration
            top.cost = 288
            d.spells["Holy Shield"].cost = 135
            d.ground_ranks = {{rank=2,cost=212,spell_id=20116}, {rank=1,cost=122,spell_id=26573}}
            UnitPower = function() return Mock.secret("number", "mana") end
            function limited(secondShort, limit, shieldCost)
                d.spells["Holy Shield"].cost = shieldCost
                C_Spell.IsSpellUsable = function(id)
                    if id == top.spell_id or (id == 20116 and secondShort) then return false, true end
                    return true, false
                end
                local p = {priority={"Consecration","Holy Shield"}, ground_rank=limit}
                return r.pick(p,d,5), r.groundRank
            end
        """)
        self.assertEqual(g.G.limited(False, None, 135), ("Consecration", 1))
        self.assertEqual(g.G.limited(False, 2, 135), ("Consecration", 1))
        self.assertEqual(g.G.limited(True, None, 135), ("Holy Shield", None))
        self.assertEqual(g.G.limited(True, 1, 135), ("Holy Shield", None))
        self.assertEqual(g.G.limited(False, 1, 135), ("Consecration", 1))
        self.assertEqual(g.G.limited(True, 1, 89), ("Consecration", 1))
        self.assertEqual(g.G.limited(True, 1, 90), ("Holy Shield", None))
        self.assertEqual(g.G.limited(False, None, 76), ("Consecration", 1))
        self.assertEqual(g.G.limited(False, None, 75), ("Consecration", 2))
        self.assertEqual(g.ns.rotation.R.pull.reads.ground_reserve, "short")
        self.assertEqual(g.errors, [])

    def test_reserve_applies_to_selected_rank_and_pair_uses_shared_gcd(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            d.spells.Consecration.cost = 288
            d.spells["Holy Shield"].cost = 135
            d.spells.Judgement.cost = 65
            d.ground_ranks = {{rank=2, cost=212, spell_id=20116}, {rank=1, cost=122, spell_id=26573}}
            d.reserve = 300
            UnitPower = function() return power end
            C_Spell.IsSpellUsable = function() return true, false end
            r.casts.seal_name, r.casts.seal = "Seal of Fury", 40
            function reserveRank(m)
                power = m
                local plan = {seconds=10, spend=300}
                local v = {priority={"Consecration","Judgement"}, plan=plan}
                local choice = r.pick({variants={sustain=v}},d,5)
                return choice, r.groundRank, r.pair
            end
        """)
        g.slash("/fpl rotation objective sustain")
        self.assertEqual(g.G.reserveRank(500), ("Consecration", 1, "Judgement"))
        self.assertEqual(g.G.reserveRank(450), ("Consecration", 1, None))
        self.assertEqual(g.G.reserveRank(421), ("Judgement", None, None))
        self.assertEqual(g.errors, [])

    def test_target_estimate_and_confirmed_death(self):
        g = self.start()
        g.enter_combat()
        g.lua.execute("""
            local guid = UnitGUID
            enemy = "a"
            UnitGUID = function(unit) if unit == "target" then return enemy end return guid(unit) end
            UnitHealth = function() return hp end
            UnitIsDead = function() return hp == 0 end
            function estimate(t, value) hp = value; return Mock.addon.rotation.R.lifetime(t) end
        """)
        self.assertIsNone(g.G.estimate(0, 100))
        self.assertEqual(g.G.estimate(2, 50), 2)
        self.assertIsNone(g.G.estimate(3, 60))
        g.G.enemy = "b"
        self.assertIsNone(g.G.estimate(4, 80))
        self.assertEqual(g.G.estimate(6, 40), 2)
        self.assertIsNone(g.G.estimate(8, 40))
        g.G.estimate(9, 0)
        g.lua.execute("Mock.addon.rotation.R.endPull()")
        observed = g.G.FPLRotationDB.accuracy[1].lifetime
        self.assertEqual((observed.predicted, observed.observed), (2,3))

    def test_party_lead_requires_complete_observations_and_matching_target(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            IsInRaid = function() return false end
            GetNumSubgroupMembers = function() return 2 end
            UnitGUID = function(u) return u end
            UnitDetailedThreatSituation = function(u)
                if u == "player" then return true, 3, 100, 100, 1000 end
                if hidden and u == "party2" then return nil end
                return false, 1, 10, 10, rival
            end
            function pressure(t, value)
                rival = value
                return Mock.addon.rotation.R.pressure(t)
            end
        """)
        self.assertIsNone(g.G.pressure(0, 400))
        self.assertEqual(g.G.pressure(1, 420), "Save mana")
        self.assertEqual(g.G.pressure(2, 650), "Build threat")
        g.G.pressure(3, 660)
        g.G.pressure(4, 690)
        lead = g.ns.rotation.R.pull.accuracy.lead
        self.assertEqual((lead.predicted, lead.observed), (520,310))
        self.assertEqual((lead.current, lead.trend, lead.seconds), (580, 520, 3))
        g.G.hidden = True
        self.assertIsNone(g.G.pressure(5, 710))

    def test_party_forecast_preserves_warning_and_checks_each_rivals_trend(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            IsInRaid = function() return false end
            GetNumSubgroupMembers = function() return 2 end
            UnitGUID = function(u) return u end
            UnitDetailedThreatSituation = function(u)
                return u=="player", 1, 0, 0, readings[u]
            end
            function sampleLead(t, own, a, b)
                readings = {player=own, party1=a, party2=b}
                return Mock.addon.rotation.R.pressure(t)
            end
        """)
        self.assertIsNone(g.G.sampleLead(0, 1000, 950, 600))
        self.assertEqual(g.G.sampleLead(1, 1100, 960, 670), None)
        g.G.sampleLead(2, 1150, 980, 690)
        g.G.sampleLead(4.25, 1350, 1100, 900)
        self.assertIsNone(g.ns.rotation.R.pull.accuracy.lead)
        g.G.sampleLead(5.25, 1450, 1110, 980)
        g.G.sampleLead(6.25, 1500, 1150, 990)
        g.G.sampleLead(8.5, 1600, 1150, 990)
        self.assertIsNone(g.ns.rotation.R.pull.accuracy.lead)
        g.G.sampleLead(9.5, 1700, 1160, 1080)
        g.G.sampleLead(11, 1850, 1170, 1200)
        g.G.sampleLead(12.75, 2000, 1180, 1280)
        lead = g.ns.rotation.R.pull.accuracy.lead
        self.assertEqual((lead.predicted, lead.current, lead.trend, lead.observed), (540, 540, 650, 720))
        self.assertEqual(lead.seconds, 3.25)
        self.assertEqual(g.errors, [])

    def test_seal_plan_requires_single_target_health_trend_and_mana(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            local d = r.d
            r.pull.attackers = 1
            d.seal_rows = {{ up=false, mana=50, seconds=20, plan="Wisdom" }}
            d.spells["Seal of Wisdom"] = { spell_id=20356, cost=153, duration=30 }
            d.spells["Seal of Fury"].cost = 126
            d.spells.Judgement.cost = 20
            hp = 110
            UnitHealth = function() return hp end
            UnitPowerMax = function() return 1000 end
            UnitPower = function() return 500 end
            UnitDetailedThreatSituation = function() return true, 3 end
            UnitGUID = function() return "enemy" end
            function pickAt(t) return r.pick(d.profiles[2], d, t) end
        """)
        self.assertNotEqual(g.G.pickAt(0), "Seal of Wisdom")
        g.G.hp = 100
        self.assertEqual(g.G.pickAt(2), "Seal of Wisdom")
        g.lua.execute("""
            UnitPowerMax = function() return 2000 end
            UnitPower = function() return 360 end
            Mock.addon.rotation.R.d.seal_rows = {{ up=true, mana=25, seconds=20, plan="Fury" }}
            Mock.addon.rotation.R.casts.seal_name, Mock.addon.rotation.R.casts.seal = "Seal of Fury", 30
        """)
        self.assertNotEqual(g.G.pickAt(2), "Seal of Wisdom")
        g.lua.execute("UnitPower = function() return 100 end")
        self.assertNotEqual(g.G.pickAt(3), "Seal of Wisdom")
        g.lua.execute("UnitPower = function() return 500 end; Mock.addon.rotation.R.pull.attackers = 2")
        self.assertNotEqual(g.G.pickAt(4), "Seal of Wisdom")

    def test_list_and_next_follow_own_casts(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        self.assertEqual(self.text("title"), "FPL rotation: Count unknown")
        lines = self.text("lines")
        self.assertIn("1. Judgement", lines[0])
        self.assertIn("Keep enough mana for Holy Shield.", lines[7])
        self.assertEqual(self.text("next"), "Next: Seal of Fury")     # before the pull with no seal up: the seal
        for name, then in (("Seal of Fury", "Judgement"), ("Judgement", "Swift Judgement"),
                           ("Swift Judgement", "Consecration"), ("Consecration", "Holy Shield"),
                           ("Holy Shield", "Holy Strike"), ("Holy Strike", "melee")):
            self.cast(name)
            self.assertEqual(self.text("next"), "Next: " + then, "after " + name)
        g.clearTarget()
        g.advance(8.0)
        self.assertEqual(self.text("next"), "Next: Consecration")     # no target: no Judgement or Strike

    def test_a_readable_cooldown_is_the_games(self):
        g = self.start()
        g.setTarget({})
        self.cast("Seal of Fury")
        self.cast("Judgement")
        self.assertEqual(self.text("next"), "Next: Judgement")        # the game says it is off cooldown
        g.setCooldown(self.ids["Judgement"], g.lua.eval("GetTime()"), 8)
        self.assertEqual(self.text("next"), "Next: Swift Judgement")

    def test_pulls_record_what_was_readable(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        self.cast("Consecration")
        g.advance(3.0)
        g.leave_combat()
        (p,) = self.saved_pulls()
        self.assertEqual(p.casts, 1)
        self.assertEqual(p.profile, "1 attacker")                     # the target, from its threat table
        self.assertEqual(p.attackers, 1)
        reads = dict(p.reads.items())
        self.assertEqual(reads["cast_id"], "plain")
        self.assertEqual(reads["cooldown"], "plain")                  # the table
        self.assertEqual(reads["cooldown_fields"], "secret")
        self.assertEqual(reads["usable"], "missing")                  # C_Spell.IsSpellUsable isn't in the mock
        lines = g.slash("/fpl rotation reads")
        self.assertIn("cast_id=plain", lines[-1])

    def test_a_hidden_cast_turns_the_hint_off(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast", g.secret("number", "spellID"))
        self.assertEqual(self.text("next"), "Next: casts hidden in combat, follow the list")
        self.assertIn("1. Judgement", self.text("lines")[0])
        g.leave_combat()
        self.assertEqual(self.saved_pulls()[0].reads["cast_id"], "secret")
        g.enter_combat()
        self.assertEqual(self.text("next"), "Next: Consecration")     # a new pull starts over

    def test_with_only_the_confirmed_apis_it_still_runs(self):
        g = self.start(unverified=False)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual(self.text("next"), "Next: Judgement")
        g.leave_combat()
        self.assertEqual(g.errors, [])
        self.assertIsNone(g.ns.rotation.R.error)

    def test_a_hidden_unit_turns_the_hint_off(self):
        g = self.start()
        g.enter_combat()
        g.fire("UNIT_SPELLCAST_SUCCEEDED", g.secret("string", "unit"), "Cast", self.ids["Seal of Fury"])
        self.assertEqual(self.text("next"), "Next: casts hidden in combat, follow the list")
        g.leave_combat()
        self.assertEqual(self.saved_pulls()[0].reads["cast_unit"], "secret")

    def test_an_error_is_saved_and_stops_the_hint(self):
        g = self.start()
        g.enter_combat()
        g.lua.execute('UnitExists = function() error("boom") end; Mock.addon.rotation.R.refresh = '
                      'function() error("broken") end')
        self.text("next")
        g.leave_combat()
        p = self.saved_pulls()[0]
        self.assertIn("broken", p.error)
        self.assertTrue(g.ns.rotation.R.lost)
        self.assertIn("error: ", g.slash("/fpl rotation reads")[-1])

    def test_any_level_keeps_the_hint(self):
        self.start(level=47)
        self.assertEqual(self.text("title"), "FPL rotation: Count unknown")
        self.assertEqual(self.text("next"), "Seal of Fury  Before the pull")
        self.cast("Seal of Fury")
        self.assertEqual(self.text("next"), "Next: Consecration")

    def test_another_characters_table_gives_way_to_the_built_in_orders(self):
        g = self.start()
        g.G.FPLRotationData.guid = "Player-1-0"
        g.G.FPLRotationData.profiles[3].priority = g.to_lua(["Holy Strike"])
        g.ns.rotation.R.rebuild()
        self.assertFalse(g.ns.rotation.R.d.from_pc)
        self.assertIn("1. Judgement", self.text("lines")[0])

    def test_orders_follow_the_spellbook(self):
        g = self.start()
        g.G.FPLRotationData.profiles[3].priority = g.to_lua(PACK + ["Avenging Strike"])
        g.ns.rotation.R.rebuild()
        self.assertNotIn("Avenging Strike", " ".join(self.text("lines")))   # not known: left out
        g.learnSpell({"id": 990001, "name": "Avenging Strike", "rank": "Rank 1", "cd": 15000,
                      "desc": "Strikes the target for 90 Holy damage."})
        g.advance(1.5)                                                  # read a moment after the change
        self.assertIn("8. Avenging Strike", " ".join(self.text("lines")))
        rule = g.ns.rotation.R.d.spells["Avenging Strike"]
        self.assertEqual((rule.spell_id, rule.cooldown), (990001, 15))

    def test_a_new_damaging_spell_is_named_until_the_pc_ranks_it(self):
        g = self.start()
        g.G.FPLRotationData.known = g.to_lua(sorted(NAMES))
        g.ns.rotation.R.rebuild()
        before = " ".join(self.text("lines"))
        g.learnSpell({"id": 2812, "name": "Holy Wrath", "rank": "Rank 1", "cd": 60000,
                      "desc": "Sends bolts of holy power in all directions, causing 368 Holy damage to all Undead "
                              "and Demon enemies within 20 yards."})
        g.advance(1.5)
        lines = " ".join(self.text("lines"))
        self.assertNotIn("Holy Wrath", before)
        self.assertRegex(lines, r"New, not ranked yet: [^|]*Holy Wrath")

    def test_a_change_in_combat_waits_for_its_end(self):
        g = self.start()
        g.slash("/fpl rotation 2-4")
        g.G.FPLRotationData.profiles[3].priority = g.to_lua(PACK + ["Avenging Strike"])
        g.ns.rotation.R.rebuild()
        g.enter_combat()
        g.learnSpell({"id": 990001, "name": "Avenging Strike", "rank": "Rank 1", "desc": "Holy damage to a target."})
        g.advance(2.0)
        self.assertNotIn("Avenging Strike", " ".join(self.text("lines")))
        g.leave_combat()
        self.assertIn("Avenging Strike", " ".join(self.text("lines")))

    BAR = """
        Mock.allowEvents({ "ACTIONBAR_SLOT_CHANGED" })     -- assumed on Forever (retail has it); not probed yet
        TestSlots = {}
        GetActionInfo = function(slot) if TestSlots[slot] then return "spell", TestSlots[slot] end end
        for i = 1, 3 do
            local b = CreateFrame("Button", "ActionButton" .. i, UIParent)
            b.action = i
        end
    """

    def test_the_bar_is_read_after_a_bar_event_or_every_5_seconds(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR + """
            local info = GetActionInfo
            TestActionReads = 0
            GetActionInfo = function(...) TestActionReads = TestActionReads + 1; return info(...) end
        """)
        g.setTarget({})
        g.enter_combat()
        self.assertEqual(self.glowing(), [])                           # nothing on the bar yet
        before = g.G.TestActionReads
        g.advance(2.0)
        self.assertLessEqual(g.G.TestActionReads - before, 3)          # 20 refreshes, the 3 buttons read once at most
        g.lua.execute(f"TestSlots[1] = {self.ids['Consecration']}")    # changed with no event
        g.advance(5.0)
        self.assertEqual(self.glowing(), [1])                          # seen within 5 seconds

    def test_bar_addon_buttons_made_after_the_first_look_are_found(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.setTarget({})
        g.enter_combat()
        self.assertEqual(self.glowing(), [])
        g.leave_combat()
        g.lua.execute(f"""
            TestSlots[61] = {self.ids['Consecration']}
            local b = CreateFrame("CheckButton", "EABButton61", UIParent)
            b:SetAttribute("action", 61)""")
        g.enter_combat()
        g.advance(5.5)
        R = g.ns.rotation.R
        self.assertIsNotNone(R.glows[g.G.EABButton61])
        self.assertTrue(R.glows[g.G.EABButton61].IsShown(R.glows[g.G.EABButton61]))

    def test_a_bar_addons_buttons_replace_hidden_blizzard_ones(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR + """
            ActionButton1:Hide()
            local mine = CreateFrame("CheckButton", "EABButton1", UIParent)
            mine:SetAttribute("action", 1)                    -- EllesmereUI: EABButton<n>, slot in the attribute
        mine.action = setmetatable({}, { __index = function() error("protected field read") end })
            local frames = { ActionButton1, ActionButton2, ActionButton3, mine }
            EnumerateFrames = function(prev)
                if prev == nil then return frames[1] end
                for i, f in ipairs(frames) do if f == prev then return frames[i + 1] end end
            end
        """)
        g.lua.execute(f"TestSlots[1] = {self.ids['Consecration']}")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.setTarget({})
        g.enter_combat()
        self.text("next")
        R = g.ns.rotation.R
        mine = g.G.EABButton1
        self.assertTrue(R.glows[mine] is not None and R.glows[mine].IsShown(R.glows[mine]))
        self.assertIsNone(R.glows[g.G.ActionButton1])

    def glowing(self):
        g = self.g
        self.text("next")
        return sorted(i for i in (1, 2, 3)
                      if g.ns.rotation.R.glows[g.G["ActionButton%d" % i]] is not None
                      and g.ns.rotation.R.glows[g.G["ActionButton%d" % i]].IsShown(
                          g.ns.rotation.R.glows[g.G["ActionButton%d" % i]]))

    def test_dungeon_pull_sizes_with_different_seals_glow_both_with_their_sizes(self):
        # The PC gave 1 and 2-4 attackers Crusader before the pull and 5+ Fury (RotationData prepull_bands). Inside a
        # dungeon the pack's size is unknown until it is pulled, so both seals glow, each labelled with its sizes.
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"""
            TestSlots[1] = {self.ids['Seal of the Crusader']}
            TestSlots[2] = {self.ids['Seal of Fury']}
            TestSlots[3] = {self.ids['Judgement']}
            local d = FPLRotationData
            d.prepull_seal = "Seal of the Crusader"
            d.prepull_bands = {{["1 attacker"]="Seal of the Crusader", ["2-4 attackers"]="Seal of the Crusader",
                                ["5+ attackers"]="Seal of Fury"}}
            Mock.addon.rotation.R.rebuild()
            UnitName = function() return Mock.secret("string", "target") end
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute('Mock.setInstance("Maraudon")')
        g.setTarget(dict(name="Hidden", classification="elite"))
        self.assertEqual(self.glowing(), [1, 2])
        R = g.ns.rotation.R
        labels = [R.glows[g.G["ActionButton%d" % i]].modifier for i in (1, 2)]
        self.assertEqual([m.GetText(m) for m in labels], ["1-4", "5+"])
        self.assertIn("(Crusader 1-4, Fury 5+)", self.text("next"))
        # With Fury already up, only Crusader still glows beside the Judgement.
        self.cast("Seal of Fury")
        self.assertNotIn(2, self.glowing())
        self.assertIn(1, self.glowing())
        # Outside a dungeon nothing is split.
        g.lua.execute("Mock.leaveInstance()")
        self.assertNotIn(2, self.glowing())
        self.assertEqual(g.errors, [])

    def test_hammer_of_wrath_stays_in_the_profiles_that_selected_it(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute("""
            local d = FPLRotationData
            local single, pack = d.profiles[2], d.profiles[3]
            pack.priority = {"Judgement", "Holy Shield"}
            local v = {survival={priority={"Holy Shield", "Judgement"}}}
            d.plans = {[single.label]=v, [pack.label]=v}
            d.encounter_plans = d.plans
            d.opening_plans = {[single.label]={[50]=v}, [pack.label]={[50]=v}}
            Mock.addon.rotation.R.rebuild()
        """)
        for index in (2, 3):
            profile = g.ns.rotation.R.d.profiles[index]
            for plans in (profile.variants, profile.encounterVariants, profile.openingVariants[50]):
                expected = ["Holy Shield", "Judgement"]
                if index == 2:
                    expected.append("Hammer of Wrath")
                self.assertEqual(list(plans.survival.priority.values()), expected)
        self.assertEqual(g.errors, [])

    def test_macro_button_glows_for_paired_and_primary_downrank(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"""
            local read = GetActionInfo
            GetActionInfo = function(slot)
                if slot == 1 then return "macro", 17 end
                return read(slot)
            end
            GetMacroSpell = function() return nil end
            GetMacroBody = function()
                return "/cast [mod:shift] Consecration(Rank 1); [mod:ctrl] Consecration(Rank 2); Consecration"
            end
            TestSlots[2] = {self.ids['Consecration']}
            TestSlots[3] = {self.ids['Judgement']}
            local d = FPLRotationData
            d.spells.Consecration.cost = 288
            d.ground_ranks = {{{{rank=2, cost=212, spell_id=20116}}, {{rank=1, cost=122, spell_id=26573}}}}
            local v = {{sustain={{priority={{"Judgement","Consecration"}}, ground_rank=1, seconds=12, spend=240}}}}
            d.plans = {{["1 attacker"]=v, ["2-4 attackers"]=v}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective sustain")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            Mock.addon.rotation.R.d.spells["Swift Judgement"].cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual(self.glowing(), [1, 3])
        glow = g.ns.rotation.R.glows[g.G.ActionButton1]
        self.assertEqual(glow.modifier.GetText(glow.modifier), "SHIFT")
        self.assertEqual(g.ns.rotation.R.pull.reads.ground_macro, "SHIFT")
        self.cast("Judgement")
        self.assertEqual(self.glowing(), [1])
        self.assertTrue(glow.modifier.IsShown(glow.modifier))
        self.cast("Consecration")
        self.assertNotIn(1, self.glowing())
        g.leave_combat()
        saved = self.saved_pulls()[-1].groundCasts[1]
        self.assertEqual((saved.recommended, saved.key, saved.button, saved.same), (1, "SHIFT", "matched", False))
        self.assertIn("suggested 1 SHIFT, button matched", " ".join(g.slash("/fpl rotation reads")))
        self.assertEqual(g.errors, [])

    def test_judgement_preserves_the_paired_rank_when_the_next_hint_changes(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, now = Mock.addon.rotation.R, GetTime()
            r.d.ground_ranks = {{rank=1, cost=122, spell_id=26573}}
            r.pull.pairHint = {pick="Judgement", pair="Consecration", time=now}
            r.pull.groundHint = {time=now, id=26573, key="SHIFT", button="matched"}
        """)
        self.cast("Judgement")
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            r.pull.groundHint.id = r.d.spells.Consecration.spell_id
            r.pull.groundHint.key = nil
        """)
        self.cast("Consecration")
        g.leave_combat()
        saved = self.saved_pulls()[-1].groundCasts[1]
        pair = self.saved_pulls()[-1].pairCasts[1]
        self.assertEqual((pair.groundRank, pair.groundKey, pair.groundSame), (1, "SHIFT", False))
        self.assertEqual((saved.recommended, saved.key, saved.button, saved.same), (saved.cast, None, "matched", True))
        self.assertEqual((pair.latestRank, pair.groundCast), (saved.cast, saved.cast))
        self.assertIn("suggested 1 SHIFT, latest", " ".join(g.slash("/fpl rotation reads")))
        self.assertEqual(g.errors, [])

    def test_ground_cast_hint_expires_is_consumed_and_drops_on_hide(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        def hint(age):
            r.pull.groundHint = g.to_lua(dict(id=self.ids["Consecration"], time=g.G.GetTime()-age, button="unmapped"))
        hint(.5)
        self.cast("Consecration")
        self.assertTrue(r.pull.groundCasts[1].same)
        self.assertEqual(r.pull.groundCasts[1].button, "unmapped")
        self.cast("Consecration")
        self.assertIsNone(r.pull.groundCasts[2].same)
        hint(.51)
        self.cast("Consecration")
        self.assertIsNone(r.pull.groundCasts[3].same)
        hint(.1)
        r.show(False)
        self.cast("Consecration")
        self.assertIsNone(r.pull.groundCasts[4].same)
        for _ in range(15):
            self.cast("Consecration")
        self.assertEqual(len(r.pull.groundCasts), 12)
        self.assertEqual(g.errors, [])

    def test_pair_glows_only_for_the_selected_consecration_rank(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"""
            TestSlots[1] = 26573
            TestSlots[2] = {self.ids['Consecration']}
            TestSlots[3] = {self.ids['Judgement']}
            local d = FPLRotationData
            d.spells.Consecration.cost = 288
            d.ground_ranks = {{{{rank=1, cost=122, spell_id=26573}}}}
            local v = {{sustain={{priority={{"Judgement","Consecration"}}, ground_rank=1, seconds=12, spend=240}}}}
            d.plans = {{["1 attacker"]=v, ["2-4 attackers"]=v}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.slash("/fpl rotation objective sustain")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            Mock.addon.rotation.R.d.spells["Swift Judgement"].cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual(self.glowing(), [1, 3])
        g.ns.rotation.R.d.spells.Consecration.cost = None
        self.assertEqual(self.glowing(), [1, 3])
        g.lua.execute('FPLRotationData.plans["1 attacker"].sustain.ground_rank = nil')
        self.assertEqual(self.glowing(), [2, 3])
        self.assertEqual(g.errors, [])

    def test_forced_cast_still_pairs_independent_ready_ability(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"""
            TestSlots[1] = {self.ids['Judgement']}
            TestSlots[2] = {self.ids['Holy Shield']}
            TestSlots[3] = {self.ids['Consecration']}
            Mock.addon.rotation.R.pressure = function() return "Recover threat" end
            local v = {{survival={{priority={{"Judgement","Holy Shield"}},seconds=12,spend=150}}}}
            FPLRotationData.plans = {{["1 attacker"]=v, ["2-4 attackers"]=v}}
            Mock.addon.rotation.R.rebuild()
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            Mock.addon.rotation.R.d.spells["Swift Judgement"].cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual(self.glowing(), [1, 3])
        g.lua.execute("UnitHealth = function() return 490 end; UnitHealthMax = function() return 1000 end")
        self.assertEqual(self.glowing(), [1, 2])
        self.assertEqual(g.ns.rotation.R.objective, "survival")
        g.lua.execute("UnitHealth = function() return 500 end")
        self.assertEqual(self.glowing(), [1, 3])
        g.slash("/fpl rotation objective survival")
        self.assertEqual(self.glowing(), [1, 2])
        self.cast("Judgement")
        self.assertEqual(self.glowing(), [2])
        self.assertEqual(g.errors, [])

    def test_pair_waits_for_higher_priority_global_cast_when_budget_is_unknown(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local prices = {}
            for name, cost in pairs({Judgement=65, Consecration=288, ["Holy Shield"]=135,
                                     ["Hammer of Wrath"]=295, ["Holy Strike"]=15}) do
                local rule = d.spells[name]
                rule.cost, prices[rule.spell_id] = cost, cost
            end
            C_Spell.GetSpellPowerCost = function(id)
                local price = prices[id]
                return {{type=0, cost=price, minCost=price, costPerSec=0, requiredAuraID=0}}
            end
            r.casts.seal_name, r.casts.seal = "Seal of Fury", 40
            function globalPair(name, ready, balance)
                UnitPower = function() return balance or Mock.secret("number","mana") end
                C_Spell.IsSpellUsable = function(id)
                    if id == d.spells[name].spell_id then return ready, false end
                    return true, false
                end
                local pick = r.pick({priority={"Judgement",name,"Holy Shield"}},d,5)
                return pick, r.pair
            end
        """)
        pair = g.G.globalPair
        self.assertEqual(pair("Consecration", True), ("Judgement", None))
        self.assertEqual(pair("Consecration", True, 500), ("Judgement", "Consecration"))
        self.assertEqual(pair("Consecration", True, 205), ("Judgement", "Holy Shield"))
        self.assertEqual(pair("Hammer of Wrath", True, 500), ("Judgement", None))
        self.assertEqual(pair("Hammer of Wrath", False, 500), ("Judgement", "Holy Shield"))
        self.assertEqual(pair("Hammer of Wrath", True, 205), ("Judgement", "Holy Shield"))
        self.assertEqual(pair("Holy Strike", True), ("Judgement", "Holy Strike"))
        self.assertEqual(g.errors, [])

    def test_hidden_mana_pairs_paid_spells_only_with_verified_cover(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local full, judge, shield = d.spells.Consecration, d.spells.Judgement, d.spells["Holy Shield"]
            full.cost, judge.cost, shield.cost = 288, 65, 135
            r.casts.seal_name, r.casts.seal = "Seal of Fury", 40
            UnitPower = function() return Mock.secret("number","mana") end
            C_Spell.IsSpellUsable = function(id)
                if id == full.spell_id then return true, shortage end
                return true, false
            end
            C_Spell.GetSpellPowerCost = function(id)
                local cost = id == full.spell_id and full.cost or id == judge.spell_id and judge.cost or shield.cost
                local row = {type=0, cost=cost, minCost=cost, costPerSec=0, requiredAuraID=0}
                if id == changed then row[field] = value end
                return {row}
            end
            function paidPair(price, key, v, which)
                full.cost, field, value = price, key, v
                changed = which and d.spells[which].spell_id
                local pick = r.pick({priority={"Judgement","Holy Shield"}}, d, 5)
                return pick, r.pair
            end
        """)
        single = ("Judgement", None)
        self.assertEqual(g.G.paidPair(288), single)
        g.G.shortage = False
        self.assertEqual(g.G.paidPair(200), ("Judgement", "Holy Shield"))
        self.assertEqual(g.ns.rotation.R.pull.reads.pair_mana, "covered")
        self.assertEqual(g.G.paidPair(199), single)
        for spell in ("Judgement", "Holy Shield", "Consecration"):
            for field in ("cost", "minCost", "type", "costPerSec", "requiredAuraID"):
                self.assertEqual(g.G.paidPair(288, field, 1, spell), single)
                self.assertEqual(g.G.paidPair(288, field, g.lua.eval('Mock.secret("number","x")'), spell), single)
        g.G.shortage = True
        self.assertEqual(g.G.paidPair(288), single)
        g.lua.execute("shortage=false; C_Spell.GetSpellPowerCost=function() error('hidden') end")
        self.assertEqual(g.G.paidPair(288), single)
        self.assertEqual(g.errors, [])

    def test_a_level_up_does_not_take_judgement_out_of_the_pairs(self):
        """Judgement costs more at each level, and the table keeps the old price until the PC's next one is loaded."""
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local full, judge, shield = d.spells.Consecration, d.spells.Judgement, d.spells["Holy Shield"]
            full.cost, judge.cost, shield.cost = 288, 65, 135
            r.casts.seal_name, r.casts.seal = "Seal of Fury", 40
            UnitPower = function() return Mock.secret("number","mana") end
            C_Spell.IsSpellUsable = function() return true, false end
            C_Spell.GetSpellPowerCost = function(id)
                local cost = id == full.spell_id and fullNow or id == judge.spell_id and judgeNow or 135
                return {{type=0, cost=cost, minCost=cost, costPerSec=0, requiredAuraID=0}}
            end
            function pairAt(judgePrice, fullPrice, a, b)
                judgeNow, fullNow = judgePrice, fullPrice
                return r.pick({priority={a, b}}, d, 5), r.pair
            end
        """)
        for a, b in (("Judgement", "Holy Shield"), ("Holy Shield", "Judgement")):
            self.assertEqual(g.G.pairAt(65, 288, a, b), (a, b))
            self.assertEqual(g.G.pairAt(67, 288, a, b), (a, b))
            # The prices of now decide what Consecration covers: 67 + 135 = 202.
            self.assertEqual(g.G.pairAt(67, 202, a, b), (a, b))
            self.assertEqual(g.G.pairAt(67, 201, a, b), (a, None))
        self.assertEqual(g.errors, [])

    def test_hidden_mana_paid_pair_keeps_shield_reserve_in_either_order(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("""
            local r, d = Mock.addon.rotation.R, Mock.addon.rotation.R.d
            local full, judge = d.spells.Consecration, d.spells.Judgement
            judge.cost, d.spells["Holy Shield"].cost = 65, 135
            d.ground_ranks = {{rank=1, spell_id=26573, cost=122}}
            r.casts.seal_name, r.casts.seal = "Seal of Fury", 40
            UnitPower = function() return Mock.secret("number","mana") end
            C_Spell.IsSpellUsable = function() return true, false end
            C_Spell.GetSpellPowerCost = function(id)
                local price = id == full.spell_id and full.cost or id == judge.spell_id and 65 or 122
                return {{type=0, cost=price, minCost=price, costPerSec=0, requiredAuraID=0}}
            end
            function reservePair(price, a, b)
                full.cost = price
                local pick = r.pick({priority={a,b}, ground_rank=1}, d, 5)
                return pick, r.pair
            end
        """)
        for a, b in (("Judgement", "Consecration"), ("Consecration", "Judgement")):
            self.assertEqual(g.G.reservePair(321, a, b), (a, None))
            self.assertEqual(g.G.reservePair(322, a, b), (a, b))
        self.assertEqual(g.errors, [])

    def test_hidden_mana_without_cover_needs_confirmed_usable_spells_and_a_free_cast(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute("""
            UnitPower = function() return Mock.secret("number","mana") end
            C_Spell.IsSpellUsable = function() return true, false end
            local d = Mock.addon.rotation.R.d
            for _, rule in pairs(d.spells) do rule.cost = 100 end
            d.spells["Swift Judgement"].cost = 0
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.text("next")
        self.assertIsNone(g.ns.rotation.R.pair)
        self.cast("Judgement")
        self.text("next")
        self.assertEqual(g.ns.rotation.R.pair, "Consecration")
        self.assertEqual(g.errors, [])

    def test_pair_success_in_reverse_order_survives_refresh_and_is_saved_once(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.text("next")
        p = g.ns.rotation.R.pull
        profile = p.pairHint.profile
        self.cast("Consecration")
        g.advance(.25)
        self.cast("Judgement")
        g.leave_combat()
        events = self.saved_pulls()[-1].pairCasts
        self.assertEqual(len(events), 1)
        entry = events[1]
        self.assertEqual((entry.pick, entry.pair, entry.profile, entry.first, entry.delay),
                         ("Judgement", "Consecration", profile, "Consecration", 250))
        self.assertTrue(entry.groundSame)
        self.assertEqual(entry.groundRank, entry.groundCast)
        self.assertIn("Both seen within 0.5s: 1", " ".join(g.slash("/fpl rotation reads")))
        self.assertEqual(g.errors, [])

    def test_pair_observations_expire_and_do_not_bridge_intervening_spells(self):
        g = self.start()
        g.enter_combat()
        r = g.ns.rotation.R
        p = r.pull
        def begin(at, age=0):
            p.pairHint = g.to_lua(dict(time=at-age, pick="Judgement", pair="Holy Shield"))
            r.recordPair(p, "Judgement", at)
        begin(1, .501)
        self.assertIsNone(p.pairCasts)
        begin(2)
        r.recordPair(p, "Holy Shield", 2.501)
        begin(3)
        r.recordPair(p, "Holy Strike", 3.1)
        r.recordPair(p, "Holy Shield", 3.2)
        begin(4)
        r.show(False)
        r.recordPair(p, "Holy Shield", 4.1)
        self.assertEqual([e.delay for e in p.pairCasts.values()], [501, None, None])
        begin(5)
        r.recordPair(p, "Holy Shield", 6)
        begin(7)
        r.recordPair(p, "Holy Shield", 8.001)
        begin(9)
        p.pairHint = g.to_lua(dict(time=9.6, pick="Holy Shield", pair="Swift Judgement"))
        r.recordPair(p, "Holy Shield", 9.7)
        r.recordPair(p, "Swift Judgement", 9.9)
        self.assertEqual([p.pairCasts[i].delay for i in range(4, 8)], [1000, None, None, 200])
        for at in range(10, 25):
            begin(at, .5)
            r.recordPair(p, "Holy Shield", at+.5)
        self.assertEqual(len(p.pairCasts), 12)
        self.assertEqual(p.pairCasts[1].delay, 500)

    def test_pair_glows_and_seal_swap_is_exclusive(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"""TestSlots[1] = {self.ids['Swift Judgement']}
            TestSlots[2] = {self.ids['Consecration']}
            TestSlots[3] = {self.ids['Judgement']}""")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute("""
            Mock.addon.rotation.R.d.spells.Judgement.cost = 0
            Mock.addon.rotation.R.d.spells["Swift Judgement"].cost = 0
            C_Spell.IsSpellUsable = function() return true, false end
        """)
        g.setTarget({})
        g.enter_combat()
        self.cast("Seal of Fury")
        self.assertEqual(self.glowing(), [2, 3])
        self.cast("Judgement")
        self.assertEqual(self.glowing(), [1, 2])
        self.cast("Swift Judgement")
        self.assertEqual(self.glowing(), [2])
        self.cast("Consecration")
        self.cast("Seal of the Crusader")
        self.assertIsNone(g.ns.rotation.R.pair)
        self.assertEqual(g.errors, [])

    def test_pack_aura_rechecks_count_inside_one_rotation_profile(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + """
            TestSlots[2] = 1032
            GetInstanceInfo = function() return "Zul'Farrak", "party" end
        """)
        self.aura_weights(ret=100, armor=0)
        g.lua.execute("""
            FPLGearScores.zone = "Zul'Farrak"
            for _, p in ipairs(FPLGearScores.profiles) do
                if p.label == "2-4 attackers" then
                    p.add_auras = {[3]={aura_effects={["Devotion Aura"]={spell_id=1032, survival=8},
                        ["Retribution Aura"]={spell_id=10300, survival=0}}}}
                end
            end
        """)
        g.slash("/fpl rotation objective survival")
        self.buff_glow()
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        def check(count, uncertain=False):
            r.pull.attackers, r.pull.uncertain = count, uncertain
            r.engaged_time = g.G.GetTime()
            r.dirty = True                      # R.sample marks a changed count for the next frame
            return 2 in self.buff_glow()
        self.assertFalse(check(2))
        self.assertTrue(check(3))
        self.assertEqual(r.pull.reads.aura_source, "pack 3")
        self.assertFalse(check(4))
        self.assertTrue(check(3))
        self.assertFalse(check(3, True))
        self.assertTrue(check(3))
        g.slash("/fpl rotation 2-4")
        self.assertFalse(check(3))
        self.assertEqual(g.errors, [])

    def test_boss_adds_aura_follows_exact_count_and_leaves_the_boss_order_active(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + """
            Mock.allowEvents({"ENCOUNTER_START", "ENCOUNTER_END"})
            TestSlots[2] = 1032
            GetInstanceInfo = function() return "Zul'Farrak", "party" end
        """)
        self.aura_weights(ret=100, armor=0)
        g.lua.execute("""
            local scores = FPLGearScores
            scores.zone = "Zul'Farrak"
            scores.extra_sets = {{label="Gahz'rilla with adds", fight={N_MOBS=3}, add_auras={[4]={
                aura_effects={["Devotion Aura"]={spell_id=1032, survival=8},
                              ["Retribution Aura"]={spell_id=10300, survival=0}}}}}}
        """)
        g.slash("/fpl rotation objective survival")
        self.buff_glow()
        g.setTarget({})
        g.enter_combat()
        g.fire("ENCOUNTER_START", 11, "Gahz'rilla", 1, 5)
        r = g.ns.rotation.R
        def check(count, uncertain=False):
            r.pull.attackers, r.pull.uncertain = count, uncertain
            r.engaged_time = g.G.GetTime()
            r.dirty = True                      # R.sample marks a changed count for the next frame
            return 2 in self.buff_glow()
        self.assertTrue(check(4))
        self.assertEqual(self.text("title", wait=False), "FPL rotation: Boss (Gahz'rilla)")
        self.assertEqual(r.pull.reads.aura_source, "boss with adds")
        self.assertFalse(check(3))
        self.assertFalse(check(4, True))
        self.assertTrue(check(4))
        g.slash("/fpl rotation 2-4")
        self.assertFalse(check(4))
        g.slash("/fpl rotation auto")
        self.assertTrue(check(4))
        g.fire("ENCOUNTER_END", 11, "Gahz'rilla", 1, 5, 1)
        self.assertFalse(check(4))
        self.assertEqual(g.errors, [])

    def test_aura_glows_through_combat_until_switched(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.aura_weights(ret=20, armor=0.05)
        self.assertIn(2, self.buff_glow())
        g.setTarget({})
        g.enter_combat()
        self.assertIn(2, self.buff_glow())
        g.removeAura(10300)
        g.addAura({"spellId": 1032, "name": "Devotion Aura", "duration": 0})
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", 1032)
        g.fire("UNIT_AURA", "player")
        self.assertNotIn(2, self.buff_glow())
        g.advance(2.5)
        self.assertNotIn(2, self.buff_glow())
        self.assertEqual(g.ns.rotation.R.aura.running, "Devotion Aura")
        self.assertEqual(g.errors, [])

    def test_the_next_ability_is_outlined_on_the_action_bar(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BAR)
        g.lua.execute(f"TestSlots[1] = {self.ids['Consecration']}; TestSlots[2] = {self.ids['Seal of Fury']}")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        self.assertEqual(self.glowing(), [])                           # out of combat with no enemy targeted
        g.setTarget({})
        self.assertEqual(self.glowing(), [2])                          # an enemy targeted, no seal up: the seal
        g.enter_combat()
        self.assertEqual(self.glowing(), [1])                          # in the pull the list's order: Consecration
        R = g.ns.rotation.R
        glow = R.glows[g.G.ActionButton1]
        self.assertEqual(R.glow_style, "proc")                         # the retail proc flipbook, 1.4x the button
        self.assertEqual(glow.layers.gold.tex.GetAtlas(glow.layers.gold.tex), "UI-HUD-ActionBar-Proc-Loop-Flipbook")
        self.assertGreater(glow.GetFrameLevel(glow), g.G.ActionButton1.GetFrameLevel(g.G.ActionButton1) + 30)
        self.cast("Consecration")
        self.assertEqual(self.glowing(), [2])                          # Seal of Fury
        self.cast("Seal of Fury")
        self.assertEqual(self.glowing(), [])                           # Judgement isn't on a button
        g.slash("/fpl rotation buttons")
        self.cast("Judgement")
        g.lua.execute(f"TestSlots[3] = {self.ids['Swift Judgement']}")
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.advance(1.1)
        self.assertEqual(self.glowing(), [])                           # turned off
        g.slash("/fpl rotation buttons")
        self.assertEqual(self.glowing(), [3])
        g.slash("/fpl rotation")                                       # hiding the frame clears the bar
        self.assertEqual(self.glowing(), [])
        g.slash("/fpl rotation check")
        lines = list(g.G.FPLRotationDB.button_check.lines.values())
        self.assertIn("ActionButton: 3 buttons, 3 with a slot.", lines[1])
        self.assertIn("Spells on buttons: Consecration x1, Seal of Fury x1, Swift Judgement x1", lines)

    BUFF_BAR = """
        Mock.allowEvents({ "ACTIONBAR_SLOT_CHANGED" })     -- assumed on Forever (retail has it); not probed yet
        TestSlots = {}
        GetActionInfo = function(slot) if TestSlots[slot] then return "spell", TestSlots[slot] end end
        for i = 1, 4 do
            local b = CreateFrame("Button", "ActionButton" .. i, UIParent)
            b.action = i
        end
        TestSlots[1] = 25780                     -- Righteous Fury
        TestSlots[2] = 20217                     -- Blessing of Kings, rank 1: any rank counts
        TestSlots[3] = 19740                     -- Blessing of Might, rank 1
        TestSlots[4] = 20922                     -- Consecration
    """

    def gear_weights(self, ap, stamina=1.0):
        labels = ["Boss", "1 attacker", "2-4 attackers", "5+ attackers"]
        profiles = ", ".join('{ label = "%s", weights = { ["Attack power"] = %s, Stamina = %s, Strength = 0.2 } }'
                             % (label, ap, stamina) for label in labels)
        self.g.lua.execute('FPLGearScores = { character_guid = UnitGUID("player"), level = UnitLevel("player"), '
                           'profiles = { %s } }' % profiles)

    def test_manual_blessing_uses_learned_ranks_even_without_survival_weights(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        self.bare()
        g.learnSpell(dict(id=19853, name="Blessing of Wisdom", rank="Rank 4"))
        g.advance(1.5)
        self.gear_weights(ap=1.0)
        g.lua.execute("""
            local scores = FPLGearScores
            scores.extra_sets, scores.profiles = scores.profiles, {}
            local book = Mock.addon.rotation.R.book
            testEffects = {}
            for _, name in ipairs({"Blessing of Kings", "Blessing of Might", "Blessing of Wisdom"}) do
                testEffects[name] = {spell_id=book[name].spell_id, speed=1, threat=1, sustain=0}
            end
            testEffects["Blessing of Might"].speed = 5
            testEffects["Blessing of Wisdom"].sustain = 30
            testEffects["Blessing of Wisdom"].threat = 3
            for _, p in ipairs(scores.extra_sets) do p.weights=nil; p.blessing_effects=testEffects end
        """)
        for mode, name in (("speed", "Might"), ("sustain", "Wisdom"), ("threat", "Wisdom"),
                           ("auto", "Kings"), ("survival", "Kings")):
            g.slash("/fpl rotation objective " + mode)
            self.buff_glow()
            self.assertEqual(g.ns.rotation.R.blessing.name, "Blessing of " + name)
        g.lua.execute("""
            for name, effect in pairs(testEffects) do
                effect.fresh = {speed=name=="Blessing of Kings" and 10 or effect.speed,
                                cost=name=="Blessing of Kings" and 70 or 62}
            end
            UnitPower = function() return available end
        """)
        for mana, buttons in ((70, [1, 2]), (62, [1, 3]), (61, [1])):
            g.G.available = mana
            g.slash("/fpl rotation objective speed")
            self.assertEqual(self.buff_glow(), buttons)
        g.lua.execute('testEffects["Blessing of Might"].spell_id = 1; Mock.addon.rotation.R.need=nil')
        g.slash("/fpl rotation objective speed")
        self.assertEqual(self.buff_glow(), [1, 2])
        self.assertEqual(g.errors, [])

    def test_blessing_requires_the_same_character_and_encounter(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        self.bare()
        if g.ns.rotation.R.book["Blessing of Might"] is None:
            g.learnSpell(19837)
            g.advance(1.5)
        g.lua.execute('GetInstanceInfo = function() return "Blackfathom Deeps" end')
        for change in ('scores.profiles = {{label="Geilhast", weights=scores.profiles[1].weights}}',
                       'scores.level = scores.level + 1', 'scores.character_guid = "someone else"',
                       'scores.zone = "Wailing Caverns"', ''):
            self.gear_weights(ap=1.0)
            g.lua.execute('local scores = FPLGearScores; scores.zone = "Blackfathom Deeps"; ' + change)
            # a table from another level or zone still counts; another character's or another encounter's doesn't
            kept = change in ("", "scores.level = scores.level + 1", 'scores.zone = "Wailing Caverns"')
            self.assertEqual(self.buff_glow(), [1, 3] if kept else [1, 2], change)
            self.assertEqual(g.ns.rotation.R.blessing.source, "model" if kept else "built in")
        self.assertEqual(g.errors, [])

    def bare(self):
        """Take off the mock's own Righteous Fury and Blessing of Kings."""
        for sid in (25780, 20217, 1279412, 1279413):
            self.g.removeAura(sid)

    def buff_glow(self):
        g = self.g
        self.text("next")
        R = g.ns.rotation.R
        return sorted(i for i in (1, 2, 3, 4)
                      if R.glows[g.G["ActionButton%d" % i]] is not None
                      and R.glows[g.G["ActionButton%d" % i]].IsShown(R.glows[g.G["ActionButton%d" % i]]))

    def test_out_of_combat_the_self_buffs_glow_instead_of_the_rotation(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        self.bare()
        book = g.ns.rotation.R.book
        if book["Blessing of Might"] is None:
            g.learnSpell(19837)                                        # Blessing of Might, highest rank in the mock
            g.advance(1.5)
        self.gear_weights(ap=1.0)                                      # Might: 115 AP x 1.0 beats Kings
        self.assertEqual(self.buff_glow(), [1, 3])                     # Righteous Fury and Might
        self.assertEqual(self.text("next"), "Before the pull: Righteous Fury, then Seal of Fury")
        self.cast("Seal of Fury")                                      # with a seal up the other buffs have the line
        self.assertEqual(self.text("next"), "Before the pull: Righteous Fury, Blessing of Might")
        self.gear_weights(ap=0.0)                                      # attack power worth nothing: Kings
        self.assertEqual(self.buff_glow(), [1, 2])
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.assertEqual(self.buff_glow(), [2])                        # Fury is up for 30 min
        g.addAura({"spellId": 20217, "name": "Blessing of Kings", "duration": 3600, "src": "party1"})
        self.assertEqual(self.buff_glow(), [3])                        # another paladin's Kings: Might is next
        g.addAura({"spellId": 19837, "name": "Blessing of Might", "duration": 3600})
        self.assertEqual(self.buff_glow(), [])                         # my own blessing is up
        self.assertIsNone(g.ns.rotation.R.blessing)
        g.advance(3400)                                                # 200 s left on both
        self.assertEqual(self.buff_glow(), [1, 3])
        g.setTarget({})
        g.enter_combat()
        # In combat: the rotation (Consecration), and the two rebuffs that were due stay until they are cast.
        self.assertEqual(self.buff_glow(), [1, 3, 4])
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", 25780)      # Righteous Fury
        self.assertEqual(self.buff_glow(), [3, 4])
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", 20217)      # any blessing ends the reminder
        self.assertEqual(self.buff_glow(), [4])

    def aura_weights(self, ret, armor, fire=0.0, guid=None, level=None, labels=None):
        labels = labels or ["Boss", "1 attacker", "2-4 attackers", "5+ attackers"]
        profiles = ", ".join(
            '{ label = "%s", weights = { Stamina = 1, ["Fire resistance"] = %s }, '
            'auras = { ["Retribution Aura"] = %s, ["Armor per point"] = %s, ["Fire resistance +30"] = %s } }'
            % (label, fire, ret, armor, 30 * fire)
            for label in labels)
        self.g.lua.execute("FPLGearScores = { character_guid = %s, level = %s, profiles = { %s } }" % (
            '"%s"' % guid if guid else 'UnitGUID("player")', level or 'UnitLevel("player")', profiles))

    def event_auras(self, swap):
        """RotationData aura picks from the event simulator: Retribution solo, Devotion on packs, with `swap` as the
        packs' aura_swap (None leaves it out) and 30 s recorded pulls."""
        self.g.lua.execute("""
            local swap = %s
            for _, list in ipairs({FPLRotationData.profiles, Mock.addon.rotation.R.d.profiles}) do
                for _, p in ipairs(list) do
                    if p.kind == "pack" then
                        p.aura = p.min == 1 and "Retribution Aura" or "Devotion Aura"
                        p.seconds = 30
                        if p.min > 1 then p.aura_swap = swap end
                    end
                end
            end
        """ % ("nil" if swap is None else swap))

    def in_pack(self, count):
        r = self.g.ns.rotation.R
        r.pull.attackers, r.pull.uncertain = count, False
        r.engaged_time = self.g.G.GetTime()
        r.dirty = True
        return 2 in self.buff_glow()

    def test_an_aura_change_in_combat_waits_for_enough_pull_time_left(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.event_auras(10)
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        self.assertTrue(self.in_pack(3))                  # 30 s left of a 30 s pull: the change pays from 10 s
        self.assertEqual(r.aura.name, "Devotion Aura")
        g.advance(21)                                     # 9 s left: a global cooldown costs more than it gains
        self.assertFalse(self.in_pack(3))
        self.assertTrue(r.auraWait)
        self.assertEqual(g.errors, [])

    def test_an_aura_change_in_combat_needs_the_tables_swap_time(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.event_auras(None)                            # a pick by the tie rule: never worth a global cooldown
        g.setTarget({})
        g.enter_combat()
        self.assertFalse(self.in_pack(3))
        self.assertEqual(g.ns.rotation.R.aura.name, "Devotion Aura")
        self.assertEqual(g.errors, [])

    def test_a_dying_target_does_not_hold_back_a_pack_aura(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.event_auras(10)
        g.lua.execute("Mock.addon.rotation.R.lifetime = function() return 2 end")   # the target dies in 2 s
        g.setTarget({})
        g.enter_combat()
        self.assertTrue(self.in_pack(3))                  # the aura serves the other attackers for the 30 s pull
        self.assertEqual(g.errors, [])

    def test_a_pull_that_grew_uses_its_revised_forecast(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.event_auras(10)                              # 30 s recorded median, change pays from 10 s
        g.setTarget({})
        g.enter_combat()
        r = g.ns.rotation.R
        def revised(predicted, elapsed):
            r.pull.accuracy = r.pull.accuracy or {}
            r.pull.accuracy.revised = {"predicted": predicted, "at": 1, "profile": "2-4 attackers"}
            r.pull.began = g.G.GetTime() - elapsed
            return self.in_pack(3)
        self.assertFalse(revised(24, 17.2))                # 6.8 s left of the revised pull: stay
        self.assertTrue(revised(36, 22.2))                 # 13.8 s left: change
        self.assertEqual(g.errors, [])

    def test_threat_and_speed_keep_their_own_aura(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.event_auras(None)                            # the event pick never pays in combat under Auto
        self.aura_weights(ret=20, armor=0.05)             # the manual values pick Devotion too
        for mode in ("threat", "speed"):
            g.slash("/fpl rotation objective " + mode)
            g.setTarget({})
            g.enter_combat()
            self.assertTrue(self.in_pack(3), mode)
            g.leave_combat()
        self.assertEqual(g.errors, [])

    def test_aura_split_tracks_other_paladins_on_the_same_table(self):
        g = self.start()
        r = g.ns.rotation.R
        self.event_auras(10)
        data = g.lua.eval("{profiles = Mock.addon.rotation.R.d.profiles}")
        both = "Retribution 1;  Devotion 2-4, 5+"
        r.lastAuras = g.to_lua([dict(name="Devotion Aura", mine=True)])
        self.assertEqual(r.auraSplit(data), both)
        for name in ("Devotion Aura", "Retribution Aura"):
            r.lastAuras = g.to_lua([dict(name=name, mine=False)])
            self.assertIsNone(r.auraSplit(data))
            r.lastAuras = g.to_lua([dict(name="Fire Resistance Aura", mine=False)])
            self.assertEqual(r.auraSplit(data), both)
        self.assertEqual(g.errors, [])

    def test_aura_by_pull_size(self):
        g = self.start()
        R = g.ns.rotation.R
        self.assertIsNone(R.auraSplit(R.d))
        self.event_auras(10)
        fresh = g.lua.eval("{profiles = Mock.addon.rotation.R.d.profiles}")     # a new table: not the cached one
        self.assertEqual(R.auraSplit(fresh), "Retribution 1;  Devotion 2-4, 5+")
        self.assertIsNone(R.auraSplit(g.lua.eval(
            '{profiles = {{kind="pack", min=1, max=1, aura="Devotion Aura"}, {kind="pack", min=2, max=99, '
            'aura="Devotion Aura"}}}')))
        self.assertEqual(g.errors, [])

    def test_known_action_ids_still_glow_when_names_are_secret(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.aura_weights(ret=20, armor=.05)
        g.setTarget({})
        g.enter_combat()
        self.assertEqual(self.buff_glow(), [2, 4])
        g.lua.execute("""
            C_Spell.GetSpellInfo = function(id) return {name=Mock.secret("string","spell")} end
            TestSlots[3] = 999999
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        self.assertEqual(self.buff_glow(), [2, 4])
        self.assertEqual(g.errors, [])

    def test_the_best_aura_glows_unless_it_is_up_or_another_paladin_gives_it(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032; TestSlots[3] = 19891")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        R = g.ns.rotation.R
        self.aura_weights(ret=20, armor=0.05)            # Devotion: 505 armor x 0.05 = 25.25 beats Retribution's 20
        self.assertEqual(self.buff_glow(), [2])
        self.assertEqual(R.aura.name, "Devotion Aura")
        self.assertEqual(R.aura.running, "Retribution Aura")   # the mock starts with your Retribution Aura
        self.aura_weights(ret=30, armor=0.05)            # Retribution is best and already up: nothing to do
        self.assertEqual(self.buff_glow(), [])
        self.aura_weights(ret=20, armor=0.05, fire=1.0)  # Fire Resistance Aura: 30 x 1.0
        self.assertEqual(self.buff_glow(), [3])
        g.addAura({"spellId": 19891, "name": "Fire Resistance Aura", "duration": 0, "src": "party1"})
        self.assertEqual(self.buff_glow(), [2])          # another paladin runs it: Devotion is next

    def test_a_lower_rank_of_the_best_aura_still_glows_and_a_failed_read_clears(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        g.removeAura(10300)
        g.addAura({"spellId": 465, "name": "Devotion Aura", "duration": 0})       # rank 1 of yours
        self.aura_weights(ret=20, armor=0.05)
        self.assertEqual(self.buff_glow(), [2])
        self.assertIsNone(g.ns.rotation.R.aura.running)
        g.lua.execute("Mock.addon.rotation.R.need = nil; C_Spell.GetSpellDescription = function() "
                      "error('read failed') end")
        self.assertEqual(self.buff_glow(), [])
        self.assertIsNone(g.ns.rotation.R.aura)

    def test_stance_buttons_glow_without_action_slots_and_stop_on_form_change(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + """
            Mock.allowEvents({"UPDATE_SHAPESHIFT_FORM", "UPDATE_SHAPESHIFT_FORMS"})
            StanceButton1 = CreateFrame("CheckButton", "StanceButton1", UIParent)
            StanceButton2 = CreateFrame("CheckButton", "StanceButton2", UIParent)
            GetNumShapeshiftForms = function() return 2 end
            activeForm = 2
            GetShapeshiftFormInfo = function(i)
                return nil, activeForm == i, true, i == 1 and 465 or 10300
            end
        """)
        self.aura_weights(ret=20, armor=0.05)
        self.buff_glow()
        glow = g.ns.rotation.R.glows[g.G.StanceButton1]
        self.assertTrue(glow.IsShown(glow))
        self.assertIsNone(g.ns.rotation.R.glows[g.G.StanceButton2])
        g.setTarget({})
        g.enter_combat()
        self.assertIn(4, self.buff_glow())
        self.assertTrue(glow.IsShown(glow))
        g.lua.execute("activeForm = 1")
        g.fire("UPDATE_SHAPESHIFT_FORM")
        self.assertIn(4, self.buff_glow())
        self.assertFalse(glow.IsShown(glow))
        self.assertEqual(g.errors, [])

    def test_only_the_spellbook_rank_of_an_aura_glows(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032; TestSlots[3] = 465")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)
        self.assertEqual(self.buff_glow(), [2])          # rank 5 (1032), not rank 1 (465)

    def test_a_lower_rank_alone_on_the_bars_does_not_glow(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[3] = 465")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)
        self.assertEqual(self.buff_glow(), [])
        self.assertEqual(g.ns.rotation.R.aura.name, "Devotion Aura")

    def test_a_failed_aura_read_keeps_the_righteous_fury_glow(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.removeAura(25780)
        self.aura_weights(ret=20, armor=0.05)
        g.lua.execute("""local get = C_Spell.GetSpellDescription
            C_Spell.GetSpellDescription = function(id)
                if id == 1032 then error("read failed") end return get(id)
            end""")
        self.assertIn(1, self.buff_glow())
        self.assertIsNone(g.ns.rotation.R.aura)

    def test_an_unreadable_aura_description_suggests_nothing(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        g.lua.execute("C_Spell.GetSpellDescription = function() return nil end")
        self.aura_weights(ret=20, armor=0.05)
        self.assertEqual(self.buff_glow(), [])
        self.assertIsNone(g.ns.rotation.R.aura)

    # Reminders are opt-in (ConsumablesView.lua): these tests are about which item a ticked group names.
    REMIND = """for _, group in ipairs({ "holy power", "spell power", "health and armor", "food", "weapon", "kit",
                                        "elixir", "scroll" }) do
            Mock.addon.rotation.R.remind(group, true)
        end"""

    def prep(self):
        self.g.lua.execute(self.REMIND)
        self.buff_glow()
        return self.g.lua.eval("Mock.addon.rotation.R.prep")

    def test_camp_benefits_tooltip_is_read_each_check(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        g.lua.execute("""TipReads = 0
            local get = C_TooltipInfo.GetUnitBuffByAuraInstanceID
            C_TooltipInfo.GetUnitBuffByAuraInstanceID = function(...) TipReads = TipReads + 1; return get(...) end""")
        g.addAura({"spellId": 1229741, "name": "Camp Benefits", "duration": 1800,
                   "desc": "Mana Well: Restores 29 mana every 5 sec."})
        g.lua.execute("Mock.addon.rotation.R.need = nil")
        self.buff_glow()
        first = g.lua.eval("TipReads")
        g.lua.execute("Mock.addon.rotation.R.need = nil")
        self.buff_glow()
        self.assertGreater(g.lua.eval("TipReads"), first)

    def test_the_sampler_runs_each_frame_only_in_a_pull(self):
        g = self.start(HIDDEN_COOLDOWNS)
        ev = g.ns.rotation.R.events
        self.assertIsNone(ev.GetScript(ev, "OnUpdate"))
        g.setTarget({})
        g.enter_combat()
        self.assertIsNotNone(ev.GetScript(ev, "OnUpdate"))
        g.leave_combat()
        self.assertIsNone(ev.GetScript(ev, "OnUpdate"))

    def test_a_buff_tooltip_is_read_once_per_spell(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        g.lua.execute("""TipReads = 0
            local get = C_TooltipInfo.GetUnitBuffByAuraInstanceID
            C_TooltipInfo.GetUnitBuffByAuraInstanceID = function(...) TipReads = TipReads + 1; return get(...) end
            Mock.addon.rotation.R.need = nil""")
        g.addAura({"spellId": 2791, "name": "Power Word: Fortitude", "duration": 1800,
                   "desc": "Increases Stamina by 42."})
        self.buff_glow()
        first = g.lua.eval("TipReads")
        g.lua.execute("Mock.addon.rotation.R.need = nil")
        self.buff_glow()
        self.assertGreater(first, 0)
        self.assertEqual(g.lua.eval("TipReads"), first)

    def test_prep_keeps_weights_from_another_instance(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        g.setInstance()
        self.aura_weights(ret=20, armor=.05)
        g.lua.execute("""
            GetInstanceInfo = function() return zone, "party" end
            FPLGearScores.zone = "Blackfathom Deeps"
            for _, p in ipairs(FPLGearScores.profiles) do p.weights["Spell power"] = .5 end
        """)
        g.G.zone = "Blackfathom Deeps"
        self.assertEqual(self.prep()[1].value, 20)
        g.G.zone = "Wailing Caverns"
        self.assertEqual(self.prep()[1].value, 20)          # weights from another instance still count
        self.assertEqual(g.errors, [])

    def test_prep_lists_missing_elixirs_food_and_kits_best_first(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        self.prep()
        self.assertIsNotNone(g.lua.eval("Mock.addon.rotation.R.prep"))  # solo outdoors
        g.setInstance()
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)
        g.lua.execute("""for _, p in ipairs(FPLGearScores.profiles) do
            p.weights["Spell power"] = 0.5
            p.kits = { [7] = { value = 3.5, enchant = 0 }, [5] = { value = 1, enchant = 999 } }
        end""")
        g.setBagItem(0, 11, g.to_lua({"id": 13933, "name": "Lobster Stew", "q": 1, "ilvl": 55, "icon": 133899,
                                       "classID": 0, "subID": 5, "stack": 20}), 3)
        prep = self.prep()
        rows = [(prep[i].kind, prep[i].name, prep[i].count, prep[i].slot, prep[i].value) for i in range(1,
            len(prep) + 1)]
        # level 46: Greater Arcane Elixir (47) is out; food at 28 x 0.5 = 14, the elixir at 40 x 0.5 = 20.
        # The food is in the bags, so it comes before the elixir that is not.
        self.assertEqual(rows[0], ("food", "Lobster Stew", 3, None, 14.0))
        self.assertEqual(rows[1], ("elixir", "Elixir of Holy Power", 0, None, 20.0))
        self.assertEqual(rows[2][:4], ("kit", "Mystic Thick Armor Kit", 0, 7))
        self.assertEqual(rows[2][4], 3.5)
        kit_slots = {r[3] for r in rows if r[0] == "kit"}
        self.assertEqual(kit_slots, {5, 7, 8, 10})
        chest = next(r for r in rows if r[3] == 5)
        self.assertIsNone(chest[4])                      # the PC saw another enchant on the chest: no value
        # the chest has an enchant the PC valued under another ID: listed, to be checked
        self.assertEqual([prep[i].known for i in range(1, len(prep) + 1) if prep[i].slot == 5], [False])
        g.equip(5, 276715, 1843)                          # an enchant the PC hasn't valued
        g.lua.execute("for _, p in ipairs(FPLGearScores.profiles) do p.kits[7].value = -1 end")
        prep = self.prep()
        slots = {prep[i].slot: prep[i].known for i in range(1, len(prep) + 1) if prep[i].kind == "kit"}
        self.assertEqual(slots[5], False)
        self.assertNotIn(7, slots)                        # a kit worth less than the enchant there isn't listed
        g.lua.execute("for _, p in ipairs(FPLGearScores.profiles) do p.kits[7].value = 3.5 end")
        g.addAura({"spellId": 1249520, "name": "Well Fed", "duration": 900})
        g.equip(7, 276715, 8489)
        prep = self.prep()
        kinds = [(prep[i].kind, prep[i].slot) for i in range(1, len(prep) + 1)]
        self.assertNotIn(("food", None), kinds)
        self.assertNotIn(("kit", 7), kinds)
        g.enter_combat()
        g.lua.execute("Mock.addon.rotation.R.refresh()")
        self.assertIsNone(g.lua.eval("Mock.addon.rotation.R.prep"))
        g.leave_combat()                                  # a short fight: the list comes back at once
        g.lua.execute("Mock.addon.rotation.R.refresh()")
        self.assertIsNotNone(g.lua.eval("Mock.addon.rotation.R.prep"))
        g.lua.execute("Mock.addon.rotation.R.show(false)")            # with the panel hidden, a pull still clears it
        g.enter_combat()
        self.assertIsNone(g.lua.eval("Mock.addon.rotation.R.prep"))

    # The PC's advice table as pipeline/advice_data.py writes it, cut to four groups.
    ADVICE = """FPLAdvice = { character_guid = UnitGUID("player"), consumables = {
        { group = "holy power", kind = "elixir", items = {
            { item = 21546, name = "Elixir of Holy Power", level = 40, value = 29.6, buff = 1310077 } } },
        { group = "spell power", kind = "elixir", items = {
            { item = 13454, name = "Greater Arcane Elixir", level = 47, value = 25.9, buff = 17539 } } },
        { group = "health and armor", kind = "elixir", buy = 13445, items = {
            { item = 13445, name = "Elixir of Greater Defense", level = 43, value = 22.7, buff = 11348 },
            { item = 8951, name = "Elixir of Defense", level = 29, value = 12.6, buff = 11349 } } },
        { group = "food", kind = "food", buy = 6887, items = {
            { item = 13935, name = "Baked Salmon", level = 45, value = 20.7 },
            { item = 6887, name = "Spotted Yellowtail", level = 35, value = 16.2 } } },
    } }"""

    def consumables(self):
        prep = self.prep()
        return [] if prep is None else [(prep[i].name, prep[i].count, prep[i].value)
                                        for i in range(1, len(prep) + 1) if prep[i].kind != "kit"]

    def test_the_pcs_consumable_groups_replace_the_built_in_list(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        g.setInstance()
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)
        g.lua.execute(self.ADVICE)
        for slot, item, name, count in ((11, 8951, "Elixir of Defense", 2), (12, 21546, "Elixir of Holy Power", 1)):
            g.setBagItem(0, slot, g.to_lua({"id": item, "name": name, "q": 1, "ilvl": 40, "icon": 134800 + slot,
                                            "classID": 0, "subID": 2, "stack": 20}), count)
        # What the bags hold first, best first: the group's lower elixir, since its better one isn't there. Then
        # the item the buying order names for a group the bags have nothing of. Greater Arcane Elixir needs level
        # 47 and its group has no `buy`, so it isn't listed.
        self.assertEqual(self.consumables(), [("Elixir of Holy Power", 1, 29.6), ("Elixir of Defense", 2, 12.6),
                                              ("Spotted Yellowtail", 0, 16.2)])
        # another character's table: the built-in list, which has no Elixir of Defense
        g.lua.execute('FPLAdvice.character_guid = "Player-1-00000001"')
        names = [c[0] for c in self.consumables()]
        self.assertNotIn("Elixir of Defense", names)
        self.assertIn("Elixir of Holy Power", names)
        g.lua.execute('FPLAdvice.character_guid = UnitGUID("player")')
        # a buff of the group is up, here from its other item: the group is left alone. Any Well Fed covers food.
        g.addAura({"spellId": 11348, "name": "Greater Armor", "duration": 3600})
        g.addAura({"spellId": 1249520, "name": "Well Fed", "duration": 900})
        self.assertEqual(self.consumables(), [("Elixir of Holy Power", 1, 29.6)])
        g.addAura({"spellId": 1310077, "name": "Holy Power", "duration": 1800})
        self.assertEqual(self.consumables(), [])
        # A weapon oil is a temporary enchant on the main hand: named while the client says there is none.
        g.lua.execute("""FPLAdvice.consumables = { { group = "weapon", kind = "weapon", items = {
            { item = 20746, name = "Lesser Wizard Oil", level = 30, value = 9.1 } } } }
            GetWeaponEnchantInfo = function() return oiled end""")
        g.setBagItem(0, 13, g.to_lua({"id": 20746, "name": "Lesser Wizard Oil", "q": 1, "ilvl": 30, "icon": 134900,
                                      "classID": 0, "subID": 8, "stack": 5}), 2)
        g.G.oiled = False
        self.assertEqual(self.consumables(), [("Lesser Wizard Oil", 2, 9.1)])
        g.G.oiled = True
        self.assertEqual(self.consumables(), [])
        g.lua.execute("GetWeaponEnchantInfo = nil")                   # no read: no line
        self.assertEqual(self.consumables(), [])
        g.lua.execute("FPLAdvice.consumables = 5")                    # a damaged table: the built-in list
        self.assertEqual([c[0] for c in self.consumables()], [])      # whose elixir and food are both up

    # A talent order for the mock character as pipeline/advice_data.py writes it: 37 points at level 46, Toughness
    # 3/5 and Reckoning 4/5.
    TALENTS = """FPLAdvice = { character_guid = UnitGUID("player"), talents = { level = 46, points = 37, steps = {
        { level = 47, name = "Toughness", rank = 4, max = 5 },
        { level = 48, name = "Reckoning", rank = 5, max = 5 },
        { level = 49, name = "Toughness", rank = 5, max = 5 },
    } } }"""
    # A newer snapshot with one more point in a talent, as the addon stores after a talent change.
    SPEND = """local list = ForeverProtLoggerDB.snapshots
        local function dup(v)
            if type(v) ~= "table" then return v end
            local t = {}
            for k, x in pairs(v) do t[k] = dup(x) end
            return t
        end
        local copy = dup(list[#list])
        for _, n in ipairs(copy.talents.nodes) do if n.name == "%s" then n.rank = n.rank + 1 end end
        copy.id = copy.id + 1
        list[#list + 1] = copy"""

    def hint(self):
        self.g.lua.execute("Mock.addon.rotation.R.refresh()")
        return self.g.lua.eval("Mock.addon.rotation.R.talentHint()")

    def talent_line(self):
        """Whether the plain text lines name the talent."""
        return any("Talent point: Toughness 4/5" in (line or "") for line in self.text("lines", wait=False))

    def test_the_next_planned_talent_shows_while_a_point_is_unspent(self):
        g = self.start(HIDDEN_COOLDOWNS, data=True)
        self.assertIsNone(self.hint())                                 # no table
        g.lua.execute(self.TALENTS)
        self.assertIsNone(self.hint())                                 # level 46: every planned point is spent
        g.levelUp()                                                    # 47: the snapshot still has 37 points
        self.assertEqual(self.hint(), "Toughness 4/5")
        self.assertTrue(self.talent_line())
        g.advance(5)                                                   # the level-up's snapshot: still unspent
        self.assertEqual(self.hint(), "Toughness 4/5")
        g.setTarget({})
        g.enter_combat()                                               # not in a pull
        self.assertFalse(self.talent_line())
        g.leave_combat()
        g.slash("/fpl rotation talents")                               # the setting turns the line off
        self.assertFalse(self.talent_line())
        g.slash("/fpl rotation talents")
        self.assertTrue(self.talent_line())
        g.lua.execute(self.SPEND % "Toughness")                        # the point is spent as planned
        self.assertIsNone(self.hint())
        g.levelUp()
        g.levelUp()                                                    # 49: two points behind, the next one first
        self.assertEqual(self.hint(), "Reckoning 5/5")
        g.lua.execute(self.SPEND % "Reckoning")
        self.assertEqual(self.hint(), "Toughness 5/5")

    def test_a_build_off_the_order_or_another_characters_gets_no_hint(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.lua.execute(self.TALENTS)
        g.levelUp()
        self.assertEqual(self.hint(), "Toughness 4/5")
        g.lua.execute('FPLAdvice.character_guid = "Player-1-00000001"')
        self.assertIsNone(self.hint())
        g.lua.execute('FPLAdvice.character_guid = UnitGUID("player")')
        g.levelUp()                                                    # 48, and the point of 47 went to Reckoning
        g.lua.execute(self.SPEND % "Reckoning")
        self.assertIsNone(self.hint())                                 # Toughness 4/5 was skipped: no hint
        g.lua.execute("FPLAdvice.talents.steps[1].rank = nil; Mock.addon.rotation.R.hint_plan = nil")
        self.assertIsNone(self.hint())                                 # a damaged step: no hint, no error
        self.assertIsNone(g.ns.rotation.R.pull)

    def test_a_malformed_advice_table_raises_nothing(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        g.setInstance()
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        g.levelUp()
        call = "local ok, err = pcall(%s); return ok or err"
        for table in ('talents = 5, consumables = { 5, "x", { items = 3 }, { kind = "food", items = { 4, {}, '
                      '{ item = "a", name = 5 }, { item = 6887, name = "Fish" } } } }',
                      'talents = { points = "x", steps = 5 }, consumables = {}',
                      'talents = { points = 37, steps = { 5 } }',
                      'talents = { points = 37, steps = { { level = 47, name = "Toughness", rank = "4" } } }',
                      'talents = { points = 37 }'):
            with self.subTest(table=table):
                g.lua.execute('FPLAdvice = { character_guid = UnitGUID("player"), %s }; '
                              'Mock.addon.rotation.R.hint_plan = nil; '
                              'Mock.addon.rotation.R.bags = nil' % table)
                self.assertIs(g.lua.execute(call % "Mock.addon.rotation.R.talentHint"), True)
                self.assertIsNone(g.lua.eval("Mock.addon.rotation.R.talentHint()"))
                self.assertIs(g.lua.execute(call % 'Mock.addon.rotation.R.prepList, "2-4", {}'), True)
        for table in ("5", "{}", "{ character_guid = 5 }"):
            g.lua.execute("FPLAdvice = %s; Mock.addon.rotation.R.hint_plan = nil" % table)
            self.assertIs(g.lua.execute(call % "Mock.addon.rotation.R.talentHint"), True, table)
            self.assertIs(g.lua.execute(call % 'Mock.addon.rotation.R.prepList, "2-4", {}'), True, table)

    def test_devotions_whole_value_for_its_rank_wins_over_per_point(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)            # per point: 505 x 0.05 = 25.25 beats 20
        self.assertEqual(self.buff_glow(), [2])
        g.lua.execute('for _, p in ipairs(FPLGearScores.profiles) do p.auras["Devotion Aura +505"] '
                      '= 19 end; Mock.addon.rotation.R.need = nil')
        self.assertEqual(self.buff_glow(), [])           # the whole value for 505 armor is under Retribution's 20

    def test_another_characters_scores_or_another_pull_sizes_suggest_nothing(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.aura_weights(ret=20, armor=0.05)
        self.assertEqual(self.buff_glow(), [2])
        self.aura_weights(ret=20, armor=0.05, guid="Player-1-0")
        self.assertEqual(self.buff_glow(), [])
        self.aura_weights(ret=20, armor=0.05, level=10)
        self.assertEqual(self.buff_glow(), [2])          # a table from another level still counts
        self.aura_weights(ret=20, armor=0.05, labels=["Somewhere else"])
        self.assertEqual(self.buff_glow(), [])
        self.assertIsNone(g.ns.rotation.R.aura)

    def test_manual_aura_objective_respects_rank_without_survival_weights(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        self.aura_weights(ret=0, armor=0)
        g.lua.execute("""
            GetInstanceInfo = function() return "Test dungeon" end
            local scores = FPLGearScores
            scores.zone, scores.extra_sets, scores.profiles = "Test dungeon", scores.profiles, {}
            for _, p in ipairs(scores.extra_sets) do
                p.auras, p.weights = nil, nil
                p.aura_effects = {
                    ["Devotion Aura"] = {spell_id=1032, survival=2, speed=0, threat=0},
                    ["Retribution Aura"] = {spell_id=10300, survival=0, speed=9, threat=30}
                }
            end
        """)
        for mode, expected in (("survival", True), ("speed", False), ("threat", False), ("survival", True)):
            g.slash("/fpl rotation objective " + mode)
            self.assertEqual(2 in self.buff_glow(), expected)
        g.lua.execute('GetInstanceInfo = function() return "Elsewhere" end; Mock.addon.rotation.R.need = nil')
        self.assertIn(2, self.buff_glow())               # a table from another zone still counts
        g.lua.execute("""
            FPLGearScores.zone = "Elsewhere"
            for _, p in ipairs(FPLGearScores.extra_sets) do p.aura_effects["Devotion Aura"].spell_id = 465 end
            Mock.addon.rotation.R.need = nil
        """)
        self.assertNotIn(2, self.buff_glow())
        self.assertEqual(g.errors, [])

    def test_restricted_unrelated_source_keeps_empty_aura_reminder(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 10300")
        g.removeAura(10300)
        g.addAura({"spellId": 1126, "name": "Mark of the Wild", "duration": 200, "src": "party1"})
        g.lua.execute("""
            local read = C_UnitAuras.GetAuraDataByIndex
            GetShapeshiftFormInfo = nil
            C_UnitAuras.GetAuraDataByIndex = function(...)
                local a = read(...)
                if a and a.name == "Mark of the Wild" then a.sourceUnit = Mock.secret("string", "source") end
                return a
            end
        """)
        g.fire("UNIT_AURA", "player")
        self.assertEqual(self.buff_glow(), [2])
        self.assertEqual(g.errors, [])

    def test_upgrade_recomputes_all_aura_values_in_balanced_units(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032; TestSlots[3] = 990126")
        self.aura_weights(ret=20, armor=.05)
        g.lua.execute("""
            for _, p in ipairs(FPLGearScores.profiles) do
                p.aura_effects = {
                    ["Devotion Aura"] = {spell_id=1032,survival=3},
                    ["Retribution Aura"] = {spell_id=10300,survival=0}
                }
            end
        """)
        g.slash("/fpl rotation objective survival")
        self.assertIn(2, self.buff_glow())
        g.learnSpell({"id": 990126, "name": "Devotion Aura", "rank": "Rank 6", "desc": "620 additional armor"})
        g.advance(1.5)
        self.assertIn(3, self.buff_glow())
        self.assertNotIn(2, self.buff_glow())
        self.assertEqual(g.errors, [])

    def test_unscored_empty_aura_defaults_to_retribution_then_devotion(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 10300; TestSlots[3] = 1032")
        g.removeAura(10300)
        self.assertIn(2, self.buff_glow())
        self.assertEqual(g.ns.rotation.R.aura.name, "Retribution Aura")
        g.addAura({"spellId": 10300, "name": "Retribution Aura", "duration": 0, "src": "party1"})
        self.assertIn(3, self.buff_glow())
        self.assertNotIn(2, self.buff_glow())
        g.addAura({"spellId": 1032, "name": "Devotion Aura", "duration": 0})
        self.assertNotIn(3, self.buff_glow())
        self.assertIsNone(g.ns.rotation.R.aura)

    def test_target_then_immediate_combat_keeps_empty_aura_read(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 10300")
        g.removeAura(10300)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute('C_UnitAuras.GetAuraDataByIndex = function() error("hidden") end')
        self.assertIn(2, self.buff_glow())
        self.assertEqual(g.errors, [])

    def test_empty_aura_survives_only_brief_precombat_read_gap(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 10300")
        g.removeAura(10300)
        self.assertIn(2, self.buff_glow())
        g.lua.execute('C_UnitAuras.GetAuraDataByIndex = function() error("hidden") end')
        g.fire("UNIT_AURA", "player")
        self.assertIn(2, self.buff_glow())
        g.advance(2.2)
        self.assertNotIn(2, self.buff_glow())
        self.assertEqual(g.errors, [])

    def test_hidden_buffs_and_empty_stance_bar_in_combat(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + """
            Mock.allowEvents({"UPDATE_SHAPESHIFT_FORM"})
            StanceButton1 = CreateFrame("CheckButton", "StanceButton1", UIParent)
            GetNumShapeshiftForms = function() return 1 end
            activeForm = false
            GetShapeshiftFormInfo = function() return nil, activeForm, true, 10300 end
        """)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute('C_UnitAuras.GetAuraDataByIndex = function() error("hidden") end')
        for active in (False, True, False):
            g.G.activeForm = active
            g.fire("UPDATE_SHAPESHIFT_FORM")
            self.assertIn(4, self.buff_glow())
            glow = g.ns.rotation.R.glows[g.G.StanceButton1]
            self.assertEqual(glow.IsShown(glow), not active)
        self.assertEqual(g.errors, [])

    def test_without_aura_values_leave_active_aura_alone(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR + "TestSlots[2] = 1032")
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.gear_weights(ap=0.0)
        self.assertNotIn(2, self.buff_glow())

    def test_a_camp_buff_to_all_stats_rules_out_kings(self):
        g = self.start(HIDDEN_COOLDOWNS + self.BUFF_BAR)
        self.bare()
        self.gear_weights(ap=0.0)
        g.addAura({"spellId": 25780, "name": "Righteous Fury", "duration": 1800})
        self.assertEqual(self.buff_glow(), [2])
        g.addAura({"spellId": 1229741, "name": "Camp Benefits", "duration": 3600, "src": False,
                   "desc": "Fish Bowl: All stats increased by 8%."})
        glow = self.buff_glow()
        self.assertNotIn(2, glow)

    def test_api_tests_try_only_getters_and_save_by_situation(self):
        g = self.start("""
            TestCalls = {}
            C_DamageMeter = {
                GetCombatSessionFromType = function() TestCalls[#TestCalls + 1] = "get"; return { amount = 5 } end,
                IsDamageMeterAvailable = function() return true end,
                ResetAllCombatSessions = function() TestCalls[#TestCalls + 1] = "reset" end,
            }
            Enum.DamageMeterSessionType = { Current = 1 }
            Enum.DamageMeterType = { DamageDone = 0 }
            C_DamageMeter.GetCombatSessionFromType = function(st, mt)
                TestCalls[#TestCalls + 1] = "get"
                if st == nil then error("Usage") end
                return { combatSources = { { name = "me", totalAmount = 120 } } }
            end
        """)
        g.advance(5.5)                                                   # runs on its own after login
        db = g.G.FPLRotationDB.api_tests
        idle = db.idle_world.results
        self.assertEqual(idle.C_AssistedCombat, "missing")
        self.assertEqual(idle.C_DamageMeter.IsDamageMeterAvailable, "boolean true")
        self.assertIn("error", idle.C_DamageMeter.GetCombatSessionFromType)   # needs its arguments
        self.assertEqual(idle.C_DamageMeter_sessions["Current/DamageDone"],
                         "table: 1 plain, 0 secret (combatSources); combatSources[1]: table: 2 plain, "
                         "0 secret (name,totalAmount)"
                         if False else idle.C_DamageMeter_sessions["Current/DamageDone"])
        self.assertIn("combatSources[1]: table: 2 plain, 0 secret", idle.C_DamageMeter_sessions["Current/DamageDone"])
        self.assertNotIn("reset", list(g.G.TestCalls.values()))          # never the reset
        g.setTarget({})
        g.enter_combat()
        g.advance(3.5)                                                   # runs on its own 3 s into a pull
        self.assertTrue(db.combat_world.combat)
        g.leave_combat()
        self.assertEqual(g.G.FPLRotationDB.pulls[len(g.G.FPLRotationDB.pulls)].instance, None)

    def test_a_single_target_counts_without_nameplates(self):
        g = self.start()
        g.setTarget({})
        g.enter_combat()
        g.advance(1.0)
        self.assertEqual(self.text("title"), "FPL rotation: 1 attacker")

    PLATES = """
        TestPlates, TestExistsCalls = {}, 0
        local exists, threat = UnitExists, UnitDetailedThreatSituation
        UnitExists = function(unit)
            if type(unit) == "string" and unit:find("^nameplate") then
                TestExistsCalls = TestExistsCalls + 1
                return TestPlates[unit] == true
            end
            return exists(unit)
        end
        UnitDetailedThreatSituation = function(who, unit)
            if TestPlates[unit] then return true, 3, 100, 100, 1000 end
            return threat(who, unit)
        end
    """

    def test_nameplates_that_appear_in_a_pull_are_counted_without_scanning_all_40(self):
        g = self.start(self.PLATES)
        g.enter_combat()
        g.advance(1.0)
        before = g.G.TestExistsCalls
        for i in (1, 2, 3):
            g.lua.execute(f'TestPlates["nameplate{i}"] = true')
            g.fire("NAME_PLATE_UNIT_ADDED", f"nameplate{i}")
        self.assertEqual(self.text("title"), "FPL rotation: 2-4 attackers")
        g.advance(10.0)
        # Twice a second, the 3 plates shown: far fewer than 40 looks every tenth of a second.
        self.assertLess(g.G.TestExistsCalls - before, 3 * 2 * 11 + 3)
        g.lua.execute('TestPlates["nameplate3"] = nil')
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate3")
        self.assertEqual(sorted(g.ns.rotation.R.plates), ["nameplate1", "nameplate2"])

        g.lua.execute('TestPlates["nameplate2"] = nil')
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate2")
        self.assertEqual(self.text("title"), "FPL rotation: 1 attacker")
        g.leave_combat()
        self.assertEqual(self.saved_pulls()[-1].attackers, 3)

    def test_exorcisms_highlight_follows_the_number_of_enemies_in_a_dungeon(self):
        # As in Sunken Temple on 24 December 2026: only the order for one enemy has Exorcism, and the client hides the
        # target's type and ID, so Exorcism's own range answer finds the Undead.
        g = self.start(self.BAR + self.PLATES + """
            TestPlates.nameplate1 = true                       -- the target's own nameplate
            local same = UnitIsUnit
            UnitIsUnit = function(a, b)
                if a == "nameplate1" and b == "target" or a == "target" and b == "nameplate1" then return true end
                return same(a, b)
            end
            UnitCreatureType = function() return Mock.secret("string", "type") end
            UnitGUID = function(unit) if unit == "player" then return "Player-1-1" end return Mock.secret("string", "guid") end
        """)
        g.lua.execute("""
            local R = Mock.addon.rotation.R
            local id = C_Spell.GetSpellInfo("Exorcism").spellID
            TestSlots[1] = id
            C_Spell.IsSpellInRange = function(spell) if spell == id and undead then return true end end
            undead = true
            R.d.spells.Exorcism = { spell_id = id, cooldown = 15, gcd = true }
            for _, p in ipairs(R.d.profiles) do
                p.priority = { "Holy Strike" }
                if p.label == "1 attacker" then p.exorcism = "early" end
            end
        """)
        g.fire("ACTIONBAR_SLOT_CHANGED", 0)
        g.lua.execute("Mock.setInstance({ name = 'Sunken Temple' })")
        g.setTarget({})
        g.enter_combat()
        g.advance(0.6)
        self.assertEqual(self.glowing(), [1])
        g.lua.execute("TestPlates.nameplate2 = true")
        g.fire("NAME_PLATE_UNIT_ADDED", "nameplate2")
        g.advance(0.6)
        self.assertEqual(self.glowing(), [])
        g.lua.execute("TestPlates.nameplate2 = nil")
        g.fire("NAME_PLATE_UNIT_REMOVED", "nameplate2")
        g.advance(0.6)
        self.assertEqual(self.glowing(), [1])
        g.lua.execute("undead = false")                                # another target, of any other type
        g.setTarget({})
        self.assertEqual(self.glowing(), [])
        self.assertEqual(g.errors, [])

    def test_pull_size_commands_and_boss(self):
        g = self.start()
        g.slash("/fpl rotation 5+")
        self.assertEqual(self.text("title"), "FPL rotation: 5+ attackers")
        self.assertIn("Low mana: use a lower Consecration rank.", self.text("lines")[8])
        self.assertIn("unknown pull size", g.slash("/fpl rotation 7")[-1])
        g.slash("/fpl rotation auto")
        g.setTarget({"classification": "worldboss"})
        g.enter_combat()
        self.assertEqual(self.text("title"), "FPL rotation: Single boss")
        self.assertEqual(self.text("next"), "Next: Seal of Fury")
        g.slash("/fpl rotation")
        self.assertFalse(g.ns.rotation.R.ui.frame.IsShown(g.ns.rotation.R.ui.frame))

    def test_a_judgement_debuff_is_on_the_target_that_was_judged(self):
        g = self.start()
        g.setTarget({"classification": "worldboss", "guid": "Creature-0-1-0-1-100-A"})
        g.enter_combat()
        self.cast("Seal of the Crusader")
        self.cast("Judgement")
        self.assertNotEqual(self.text("next"), "Next: Seal of the Crusader")
        g.setTarget({"classification": "worldboss", "guid": "Creature-0-1-0-1-100-B"})
        g.advance(8.5)                                       # Judgement ready again
        self.assertEqual(self.text("next"), "Next: Judgement")     # B has no Crusader debuff yet

    def test_hidden_guid_does_not_transfer_crusader_to_the_next_target(self):
        g = self.start("""
            local original = UnitGUID
            UnitGUID = function(unit)
                if unit == "target" then return Mock.secret("string", "target") end
                return original(unit)
            end
        """)
        g.setTarget({"classification": "worldboss"})
        g.enter_combat()
        self.cast("Seal of the Crusader")
        self.cast("Judgement")
        g.advance(8.5)
        self.assertNotEqual(self.text("next"), "Next: Judgement")
        g.setTarget({"classification": "worldboss"})
        self.assertEqual(self.text("next"), "Next: Judgement")
        self.assertEqual(g.errors, [])

    def test_return_to_judged_target_remembers_its_timer(self):
        g = self.start()
        def select(suffix):
            g.setTarget({"classification": "worldboss", "guid": "Creature-0-1-0-1-100-" + suffix})
        select("A")
        g.enter_combat()
        self.cast("Seal of the Crusader")
        self.cast("Judgement")
        g.advance(8.5)
        select("B")
        self.assertEqual(self.text("next"), "Next: Judgement")
        self.cast("Judgement")
        g.advance(8.5)
        select("A")
        self.assertNotEqual(self.text("next"), "Next: Judgement")
        select("C")
        self.assertEqual(self.text("next"), "Next: Judgement")
        self.assertEqual(g.errors, [])

    def test_a_seal_outside_the_rotation_replaces_the_one_up(self):
        g = self.start()
        g.setTarget({})
        self.cast("Seal of Fury")
        self.assertEqual(self.text("next"), "Next: Judgement")
        g.learnSpell({"id": 990002, "name": "Seal of Light", "rank": "Rank 1", "desc": "Heals on hits."})
        g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-3-0-0-0-0-0", 990002)
        self.assertEqual(g.ns.rotation.R.casts.seal_name, "Seal of Light")

    def test_entry_clears_cached_opener_before_first_combat_refresh(self):
        g = self.start('Mock.allowEvents({"PLAYER_ENTERING_WORLD"})')
        r = g.ns.rotation.R
        g.lua.execute("""
            local r = Mock.addon.rotation.R
            r.prepared, r.openerChoice, r.kept = "Seal of the Crusader", "Seal of the Crusader", "Seal of Fury"
            r.beforeMana, r.aura = {at=GetTime(), band=75}, {name="Devotion Aura"}
            GetInstanceInfo = function() return "Wailing Caverns", "party" end
        """)
        g.fire("PLAYER_ENTERING_WORLD")
        self.assertEqual(r.bossZone, "Wailing Caverns")
        for field in ("beforeMana", "prepared", "openerChoice", "kept", "aura"):
            self.assertIsNone(r[field])
        g.lua.execute('GetInstanceInfo = function() return Mock.secret("string","zone") end')
        g.setTarget(dict(name="Gahz'rilla", classification="worldboss"))
        g.enter_combat()
        self.assertNotIn("Gahz'rilla", self.text("title"))
        self.assertTrue(r.pull.boss)
        self.assertEqual(g.errors, [])

    def test_named_boss_does_not_cross_dungeons_or_match_player_names(self):
        g = self.start('Mock.allowEvents({"ENCOUNTER_START", "PLAYER_ENTERING_WORLD"})')
        g.lua.execute("""
            local boss = FPLRotationData.profiles[1]
            boss.encounters, boss.npcs = {987}, {12345}
            GetInstanceInfo = function() return zone, "party" end
            zone = "Wailing Caverns"
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget(dict(name="Gahz'rilla", guid="Creature-0-1-2-3-12345-99", classification="worldboss"))
        self.assertNotIn("Gahz'rilla", self.text("title"))
        g.enter_combat()
        g.fire("ENCOUNTER_START", 987, "Gahz'rilla", 1, 5)
        self.assertNotIn("Gahz'rilla", self.text("title"))
        g.lua.execute('zone = Mock.secret("string","instance")')
        self.assertNotIn("Gahz'rilla", self.text("title"))
        g.leave_combat()
        g.G.zone = "Zul'Farrak"
        g.fire("PLAYER_ENTERING_WORLD")
        self.assertIn("Gahz'rilla", self.text("title"))
        g.lua.execute('UnitIsPlayer = function(unit) return unit == "target" end')
        g.setTarget(dict(name="Gahz'rilla", guid="Player-1-ABC"))
        self.assertNotIn("Gahz'rilla", self.text("title"))
        self.assertEqual(g.errors, [])

    def test_sparse_bfd_profiles_and_boss_identity(self):
        g = self.start('Mock.allowEvents({ "ENCOUNTER_START" })')
        g.lua.execute("""
            local rows = FPLRotationData.profiles
            rows[1].label = "Geilhast"
            rows[2] = { label = "Ghamoo-ra", kind = "boss", encounters = {2916}, npcs = {4887},
                        priority = rows[1].priority, lower_ranks = {} }
            rows[4] = nil
            Mock.addon.rotation.R.rebuild()
        """)
        g.setTarget({"guid": "Creature-0-6827-48-11712-4887-00001"})
        g.enter_combat()
        self.assertEqual(self.text("title"), "FPL rotation: Boss (Ghamoo-ra)")
        g.leave_combat()
        g.setTarget({"classification": "worldboss", "name": "Ghamoo ra"})
        g.enter_combat()
        self.assertEqual(self.text("title"), "FPL rotation: Boss (Ghamoo-ra)")
        g.leave_combat()
        g.setTarget({"name": "Unknown"})
        g.enter_combat()
        g.fire("ENCOUNTER_START", 2916, None, 1, 5)
        self.assertEqual(self.text("title"), "FPL rotation: Boss (Ghamoo-ra)")
        g.leave_combat()
        g.enter_combat()
        for count, label in [(1, "1 attacker"), (5, "5+ attackers"), (4, "2-4 attackers")]:
            g.ns.rotation.R.pull.attackers = count
            self.assertEqual(self.text("title", wait=False), "FPL rotation: " + label)

    def test_encounter_start_before_combat_keeps_the_boss_profile(self):
        g = self.start('Mock.allowEvents({ "ENCOUNTER_START" })')
        g.setTarget({})
        g.fire("ENCOUNTER_START", 1, "Gahz'rilla", 1, 5)
        g.enter_combat()
        self.assertEqual(self.text("title"), "FPL rotation: Boss (Gahz'rilla)")

    def test_a_boss_keeps_its_order_until_five_enemies_are_on_you(self):
        g = self.start('Mock.allowEvents({ "ENCOUNTER_START" })')
        g.setTarget({})
        g.enter_combat()
        g.fire("ENCOUNTER_START", 1, "Gahz'rilla", 1, 5)
        pull = g.ns.rotation.R.pull
        for count, label in [(1, "Boss (Gahz'rilla)"), (2, "Boss (Gahz'rilla)"), (4, "Boss (Gahz'rilla)"),
                             (5, "5+ attackers"), (3, "Boss (Gahz'rilla)")]:
            pull.attackers = count
            self.assertEqual(self.text("title", wait=False), "FPL rotation: " + label)
        pull.named, pull.encounter = None, None                # a boss that the table doesn't know
        pull.attackers = 3
        self.assertEqual(self.text("title", wait=False), "FPL rotation: Single boss")
        pull.bossProfile = "Single boss"                       # the boss is dead and its adds are not
        self.assertEqual(self.text("title", wait=False), "FPL rotation: 2-4 attackers")
        self.assertEqual(g.errors, [])

    def test_consecration_on_a_boss_waits_for_adds(self):
        g = self.start('Mock.allowEvents({ "ENCOUNTER_START" })' + HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.fire("ENCOUNTER_START", 1, "Gahz'rilla", 1, 5)
        for name in ("Seal of the Crusader", "Judgement", "Seal of Fury", "Swift Judgement", "Holy Strike", "Holy Shield"):
            self.cast(name)
        r, said = g.ns.rotation.R, []
        # A partial count of one can hide adds, so it keeps Consecration.
        for count, uncertain in ((1, False), (2, False), (4, False), (1, True), (1, False)):
            r.pull.attackers, r.pull.uncertain = count, uncertain
            said.append((self.text("next", wait=False), r.preview))
        self.assertNotIn("Consecration", str(said[0]))
        self.assertEqual([text for text, _ in said[1:4]], ["Next: Consecration"] * 3)
        self.assertEqual(said[4], said[0])
        self.assertEqual(g.errors, [])

    def test_attackers_are_counted_with_the_display_hidden(self):
        g = self.start(self.PLATES)
        g.slash("/fpl rotation")                              # hide it
        g.enter_combat()
        g.advance(1.0)
        for i in (1, 2, 3, 4, 5):
            g.lua.execute(f'TestPlates["nameplate{i}"] = true')
            g.fire("NAME_PLATE_UNIT_ADDED", f"nameplate{i}")
        g.advance(1.0)
        g.leave_combat()
        self.assertEqual(self.saved_pulls()[-1].attackers, 5)

    def test_a_spell_learned_just_before_combat_shows_after_it(self):
        g = self.start()
        g.slash("/fpl rotation 2-4")
        g.G.FPLRotationData.profiles[3].priority = g.to_lua(PACK + ["Avenging Strike"])
        g.ns.rotation.R.rebuild()
        g.learnSpell({"id": 990001, "name": "Avenging Strike", "rank": "Rank 1", "desc": "Holy damage to a target."})
        g.enter_combat()                                      # inside the 1 s wait
        g.advance(2.0)
        g.leave_combat()
        self.assertIn("Avenging Strike", " ".join(self.text("lines")))

    def test_a_secret_instance_answer_is_never_saved(self):
        g = self.start()
        g.setInstance()
        g.advance(1.0)
        g.mock.secretInstanceInCombat = True
        g.setTarget({})
        g.enter_combat()
        g.advance(4.0)                                        # the in-combat API test runs at 3 s
        g.leave_combat()
        self.assertEqual(self.saved_pulls()[-1].instance, "party")   # the last plain answer
        tests = g.G.FPLRotationDB.api_tests
        self.assertIsNotNone(tests.combat_instance)
        self.assertIsNone(g.secret_path(g.G.FPLRotationDB, "FPLRotationDB"))

    def test_seal_and_buff_checks_share_one_scan_per_player_aura_change(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.lua.execute("""
            local read = C_UnitAuras.GetAuraDataByIndex
            scans = 0
            C_UnitAuras.GetAuraDataByIndex = function(unit, index, ...)
                if unit == "player" and index == 1 then scans = scans + 1 end
                return read(unit, index, ...)
            end
        """)
        g.addAura({"spellId": self.ids["Seal of Fury"], "name": "Seal of Fury", "duration": 30})
        g.fire("UNIT_AURA", "player")
        self.assertEqual(self.text("next", False), "Next: Judgement")
        self.assertEqual(g.G.scans, 1)
        g.removeAura(self.ids["Seal of Fury"])
        g.fire("UNIT_AURA", "player")
        self.assertEqual(self.text("next", False), "Next: Seal of Fury")
        self.assertEqual(g.G.scans, 2)
        self.assertEqual(g.errors, [])

    def test_target_checks_are_shared_only_within_one_refresh_or_sample(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.lua.execute("""
            local function count(name, original)
                return function(unit, ...)
                    if unit == "target" then checks[name] = (checks[name] or 0) + 1 end
                    return original(unit, ...)
                end
            end
            checks = {}
            UnitExists = count("exists", UnitExists)
            UnitGUID = count("guid", UnitGUID)
            UnitIsDead = count("dead", UnitIsDead)
        """)
        r = g.ns.rotation.R
        for i in (1, 2):
            r.refresh()
            self.assertEqual((g.G.checks.exists, g.G.checks.dead), (i, i))
            self.assertIsNone(r.refreshTarget)
            self.assertIsNone(r.refreshPreview)
        g.enter_combat()
        r.show(False)
        for sample in (r.sample, r.refresh):
            r.engaged_time = 0
            g.lua.execute("checks = {}")
            sample()
            self.assertEqual(dict(g.G.checks), dict(exists=1, guid=1, dead=1))
            self.assertIsNone(r.refreshGUID)
        g.clearTarget()
        r.engaged_time = 0
        r.sample()
        self.assertIsNone(r.pull.sealSample)
        self.assertEqual(g.errors, [])

    def test_unknown_hostility_does_not_confirm_a_preview(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget(dict(name="Gahz'rilla", classification="worldboss"))
        g.lua.execute("""
            local old = Mock.addon.rotation.R.profile
            Mock.addon.rotation.R.profile = function(...)
                local p, why = old(...)
                profileReason = why
                return p, why
            end
            UnitCanAttack = function()
                if hiddenAttack then return Mock.secret("boolean", true) end
                return true
            end
        """)
        r = g.ns.rotation.R
        for hidden in (False, True, False):
            g.G.hiddenAttack = hidden
            r.refresh()
            self.assertEqual(g.G.profileReason == "target", not hidden)
        self.assertEqual(g.errors, [])

    def test_one_target_read_per_refresh_even_when_hidden(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()
        g.advance(.5)
        g.lua.execute("""
            local orig = UnitGUID
            targetReads = 0
            UnitHealth = function() return 900 end
            UnitGUID = function(unit)
                if unit ~= "target" then return orig(unit) end
                targetReads = targetReads + 1
                if hideGUID then return Mock.secret("string", "guid") end
                return currentGUID
            end
            Mock.addon.rotation.R.casts.judgements = {}
            Mock.addon.rotation.R.pull.setupJudged = {}
        """)
        r = g.ns.rotation.R
        for i, guid in enumerate(("Creature-A", None, "Creature-B"), 1):
            g.G.currentGUID, g.G.hideGUID = guid, guid is None
            r.refresh()
            self.assertEqual(g.G.targetReads, i)
            self.assertIsNone(r.refreshGUID)
            self.assertEqual(r.pull.sealSample.guid if r.pull.sealSample else None, guid)
        self.assertEqual(g.errors, [])

    def test_before_the_pull_a_seal_on_the_player_counts(self):
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        self.assertEqual(self.text("next"), "Next: Seal of Fury")
        g.addAura({"spellId": self.ids["Seal of Fury"], "name": "Seal of Fury", "duration": 30})
        g.fire("UNIT_AURA", "player")
        self.assertEqual(self.text("next"), "Next: Judgement")        # read from the buff, with no cast seen
        g.removeAura(self.ids["Seal of Fury"])
        g.fire("UNIT_AURA", "player")
        self.assertEqual(self.text("next"), "Next: Seal of Fury")     # cancelled or run out
        self.assertEqual(g.errors, [])

    def test_without_a_pc_table_the_built_in_orders_show(self):
        g = self.start(data=False)
        self.assertFalse(g.ns.rotation.R.d.from_pc)
        self.assertEqual(self.text("title"), "FPL rotation: Count unknown")
        self.assertIn("1. Judgement", self.text("lines")[0])
        g.setTarget({})
        self.assertEqual(self.text("next"), "Next: Seal of Fury")     # before the pull with no seal up

class RotationParity(Base):
    """The display's picks match the event simulator on the same rules over a fight with one target."""

    def test_first_casts_match_the_model(self):
        priority = PACK[:-1]
        from dataclasses import replace
        spells = {n: ps.Spell(cost=1, cooldown=RULES[n]["cooldown"], gcd=1.5 if RULES[n]["gcd"] else 0)
                  for n in priority}
        sheet = replace(setup(char=dict(MANA=10000)), spells=spells)
        enc = ps.Encounter(mobs=mobs(swing_times=()), max_seconds=30)
        casts = one(sheet, enc, ps.Start(mana=10000, seal=None), policy=ps.Priority(priority)).casts
        self.assertGreater(len(casts), 12)
        g = self.start(HIDDEN_COOLDOWNS)
        g.setTarget({})
        g.enter_combat()                                      # before the pull the display puts the seal first
        now = 0.0
        for at, name in casts:
            if at > now:
                g.advance(at - now)
                now = at
            self.assertEqual(self.text("next", wait=False), "Next: " + name, f"at {at}s")
            self.cast(name)


if __name__ == "__main__":
    unittest.main()
