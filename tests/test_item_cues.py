"""The potion and worn item cues (addon/ForeverProtLogger/ItemCues.lua) in the mock client.

The mock has no curves, no item cooldowns and no bag counts by ID, so SETUP adds them: the curves evaluate a health and
a mana share that the test sets. Whether the Forever client answers C_Item.GetItemCooldown in combat is recorded with
each pull (reads.item_cooldown), and what the cues look like is an in-game check (workflow/IN_GAME_CHECKS.md).
"""
import sys
import unittest
from pathlib import Path

import yaml

from harness import Game

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "pipeline")]
from model import item_effects
from pipeline import candidate_items

ESSENCE, HEALING, MANA = 10455, 3928, 13443
SETUP = """
    Mock.allowSyntheticEvents()
    R = Mock.addon.rotation.R
    -- The file registered its events at load, before the test allowed them. The test sets the count of enemies itself.
    for _, e in ipairs({ "UNIT_HEALTH", "UNIT_POWER_UPDATE", "BAG_UPDATE_COOLDOWN" }) do
        R.itemCues.events:RegisterEvent(e)
    end
    R.sample = function() end
    C_CurveUtil = { CreateColorCurve = function()
        local c = { points = {} }
        function c:SetType(t) end
        function c:AddPoint(x, color) self.points[#self.points + 1] = { x, color } end
        return c
    end }
    Enum.LuaCurveType = { Step = 1 }
    for k in pairs(R.emergency.curves) do R.emergency.curves[k] = nil end
    -- What the panel is given (RotationFrame.lua: V.offer and V.recolor).
    offered = {}
    Mock.addon.rotationView.offer = function(key, cue) offered[key] = cue end
    Mock.addon.rotationView.recolor = function(key, color, white) offered[key].color = color end
    -- The global cooldown of each use, in milliseconds: none unless the test sets one.
    global = {}
    function GetSpellBaseCooldown(id) return 600000, global[id - 1000000] or 0 end
    share = { health = 1, mana = 1 }
    local function pick(curve, at)
        local color = curve.points[1][2]
        for _, p in ipairs(curve.points) do if at >= p[1] then color = p[2] end end
        return color
    end
    function UnitHealthPercent(_, _, curve) return pick(curve, share.health) end
    function UnitPowerPercent(_, _, _, curve) return pick(curve, share.mana) end
    bags, worn, cooling, asked = {}, {}, {}, {}
    function C_Item.GetItemCount(id) return bags[id] or 0 end
    function C_Item.GetItemSpell(id) return "use", id + 1000000 end
    function C_Item.GetItemIconByID(id) return id end
    function C_Item.GetItemCooldown(id)
        if hidden then return Mock.P.newSecret("number", "start"), Mock.P.newSecret("number", "seconds"), true end
        if cooling[id] then return cooling[id], 600, true end
        return 0, 0, true
    end
    function GetInventoryItemID(unit, slot) return worn[slot] end
    button = CreateFrame("Button", nil, UIParent)
    R.buttonMap = function() return {} end
    shown = {}
    R.cue = function(key, on) shown[key] = on end
    function pull(n) R.pull = R.pull or { reads = {}, start = 0, began = GetTime() }; R.pull.attackers = n end
    -- The alpha of the panel's row for this item, 0 without one.
    function iconAlpha(id)
        local cue = offered["item " .. id]
        if not cue then return 0 end
        assert(cue.icon == id)
        return cue.share and cue.color.a or 1
    end
    function kindOf(id) return offered["item " .. id] and offered["item " .. id].kind end
    -- The highlight on the button that shows now.
    function highlight()
        local g = R.glows[button]
        for _, kind in ipairs({ "red", "gold", "blue" }) do
            local layer = g and g:IsShown() and g.layers[kind]
            if layer and layer:IsShown() and Mock.F.state[layer.tex].vertex[4] == 1 then return kind end
        end
    end
"""


class ItemCues(unittest.TestCase):
    def setUp(self):
        self.g = Game().login()
        self.g.slash("/fpl rotation show")
        self.g.lua.execute(SETUP)
        self.lua = self.g.lua
        self.cues = self.g.ns.rotation.R.itemCues

    def tearDown(self):
        self.assertEqual(self.g.errors, [])

    def run_lua(self, code):
        self.lua.execute(code)

    def reload(self):
        self.cues.reload()

    def wait(self, seconds):
        """Time passes in half second steps, as R.sample calls the cues in a pull."""
        for _ in range(int(seconds * 2)):
            self.g.advance(0.5)
            self.cues.tick(self.g.G.GetTime())
        self.assertIsNone(self.cues.error)

    def alpha(self, item):
        return self.lua.eval("iconAlpha(%d)" % item)

    def test_health_potion_shows_under_its_share_in_a_pull(self):
        self.run_lua("bags[%d] = 5; share.health = 0.25" % HEALING)
        self.reload()
        self.assertEqual(self.alpha(HEALING), 0)                    # out of combat
        self.run_lua("pull(1)")
        self.reload()
        self.assertEqual(self.alpha(HEALING), 1)
        self.assertTrue(self.lua.eval("shown['armed Superior Healing Potion']"))
        self.run_lua("share.health = 0.35")
        self.g.fire("UNIT_HEALTH", "player")
        self.assertEqual(self.alpha(HEALING), 0)

    def test_no_cue_without_a_potion_or_on_its_cooldown(self):
        self.run_lua("share.health = 0.1; pull(1)")
        self.reload()
        self.assertEqual(len(self.cues.cues), 0)
        self.run_lua("bags[%d] = 1; cooling[%d] = GetTime()" % (HEALING, HEALING))
        self.reload()
        self.assertEqual(self.alpha(HEALING), 0)
        self.assertFalse(self.lua.eval("shown['armed Superior Healing Potion']"))

    def test_a_potion_above_your_level_is_passed_over(self):
        self.run_lua("bags[13446] = 1; bags[%d] = 1; share.health = 0.1; pull(1)" % HEALING)
        self.run_lua("function UnitLevel() return 44 end")
        self.reload()
        self.assertEqual(self.alpha(HEALING), 1)
        self.run_lua("function UnitLevel() return 45 end")
        self.reload()
        self.assertEqual((self.alpha(13446), self.alpha(HEALING)), (1, 0))

    def test_mana_potion_is_off_until_you_turn_it_on(self):
        self.run_lua("bags[%d] = 5; share.mana = 0.1; pull(1)" % MANA)
        self.reload()
        self.assertEqual(self.alpha(MANA), 0)
        self.g.slash("/fpl rotation manapotion")
        self.assertEqual(self.alpha(MANA), 1)
        self.run_lua("share.mana = 0.25")
        self.g.fire("UNIT_POWER_UPDATE", "player")
        self.assertEqual(self.alpha(MANA), 0)

    def test_health_potion_setting_turns_it_off(self):
        self.run_lua("bags[%d] = 5; share.health = 0.1; pull(1)" % HEALING)
        self.reload()
        self.g.slash("/fpl rotation healthpotion")
        self.assertEqual(self.alpha(HEALING), 0)
        self.assertFalse(self.lua.eval("shown['armed Superior Healing Potion']"))

    def test_a_drunk_potion_clears_both_when_the_client_hides_the_cooldown(self):
        self.run_lua("bags[%d] = 5; bags[%d] = 5; share.health = 0.1; share.mana = 0.1; hidden = true; pull(1)"
                     % (HEALING, MANA))
        self.g.slash("/fpl rotation manapotion")
        self.assertEqual((self.alpha(HEALING), self.alpha(MANA)), (1, 1))
        self.g.fire("UNIT_SPELLCAST_SUCCEEDED", "player", "Cast-a", HEALING + 1000000)
        self.assertEqual((self.alpha(HEALING), self.alpha(MANA)), (0, 0))
        self.wait(121)
        self.assertEqual((self.alpha(HEALING), self.alpha(MANA)), (1, 1))

    def test_essence_waits_for_enough_enemies_for_long_enough(self):
        crowd, hold = int(self.cues.CROWD), self.cues.HOLD
        self.run_lua("worn[13] = %d; pull(%d)" % (ESSENCE, crowd - 1))
        self.reload()
        self.wait(hold + 5)
        self.assertEqual(self.alpha(ESSENCE), 0)
        self.run_lua("pull(%d)" % crowd)
        self.wait(hold - 1)
        self.assertEqual(self.alpha(ESSENCE), 0)
        self.wait(2)
        self.assertEqual(self.alpha(ESSENCE), 1)
        self.assertTrue(self.lua.eval("shown['button Chained Essence of Eranikus']"))
        self.run_lua("cooling[%d] = GetTime()" % ESSENCE)
        self.g.fire("BAG_UPDATE_COOLDOWN")
        self.assertEqual(self.alpha(ESSENCE), 0)
        self.assertFalse(self.lua.eval("shown['button Chained Essence of Eranikus']"))

    def test_essence_shows_a_few_seconds_into_a_boss_pull(self):
        self.run_lua("worn[13] = %d; pull(1); R.pull.boss = true" % ESSENCE)
        self.reload()
        self.wait(self.cues.BOSS_WAIT - 1)
        self.assertEqual(self.alpha(ESSENCE), 0)
        self.wait(1.5)
        self.assertEqual(self.alpha(ESSENCE), 1)

    def questing(self, n, **state):
        """What the panel says about the Essence with `n` enemies on you for long enough, or None."""
        self.run_lua("""
            grouped, members, target = %s, %d, { class = "%s", level = %d }
            IsInGroup = function() return grouped end
            IsInRaid = function() return false end
            GetNumSubgroupMembers = function() return members end
            local own = UnitClass
            UnitClass = function(unit) if unit == "party1" then return "", "ROGUE" end return own(unit) end
            UnitClassification = function() return target.class end
            UnitLevel = function(unit) if unit == "target" then return target.level end return 55 end
            UnitAffectingCombat = function() return true end
            R.pull = nil
            worn[13] = %d
            pull(%d)
        """ % ("true" if state.get("members") else "false", state.get("members", 0), state.get("elite", "normal"),
               state.get("level", 54), ESSENCE, n))
        self.g.fire("GROUP_ROSTER_UPDATE")
        self.reload()
        self.wait(self.cues.HOLD + 1)
        return self.lua.eval("offered['item %d'].sub" % ESSENCE) if self.alpha(ESSENCE) else None

    def test_essence_outdoors_from_two_enemies_alone_or_as_two(self):
        self.assertEqual([self.questing(n) for n in (1, 2)], [None, "Enemies grouped"])
        self.assertEqual([self.questing(n, members=1) for n in (1, 2)], [None, "Enemies grouped"])
        self.assertEqual([self.questing(n, members=2) for n in (4, 5)], [None, "Enemies grouped"])

    def test_essence_outdoors_on_one_elite_near_your_level(self):
        self.assertEqual(self.questing(1, elite="elite"), "Elite enemy")
        self.assertEqual(self.questing(1, elite="rareelite", members=1), "Elite enemy")
        self.assertIsNone(self.questing(1, elite="elite", level=40))
        self.assertIsNone(self.questing(1, elite="elite", members=3))
        self.assertIsNone(self.questing(0, elite="elite"))

    def test_essence_in_a_dungeon_still_waits_for_five_enemies(self):
        self.run_lua("""Mock.setInstance({ name = "Zul'Farrak", type = "party" })""")
        for members in (0, 1, 4):
            self.assertIsNone(self.questing(4, elite="elite", members=members), members)
            self.assertEqual(self.questing(5, members=members), "Enemies grouped", members)

    def test_other_worn_items_still_wait_for_five_enemies_outdoors(self):
        self.run_lua("worn[14] = 13382")                             # Cannonball Runner
        self.questing(4)
        self.assertEqual((self.alpha(ESSENCE), self.alpha(13382)), (1, 0))

    def test_the_wait_starts_again_in_the_next_pull(self):
        crowd = int(self.cues.CROWD)
        self.run_lua("worn[13] = %d; pull(%d)" % (ESSENCE, crowd))
        self.reload()
        self.wait(self.cues.HOLD + 1)
        self.assertEqual(self.alpha(ESSENCE), 1)
        self.g.fire("PLAYER_REGEN_ENABLED")
        self.assertEqual(self.alpha(ESSENCE), 0)
        self.run_lua("R.pull = nil; pull(%d)" % crowd)
        self.wait(1)
        self.assertEqual(self.alpha(ESSENCE), 0)

    def test_buttons_with_the_item_take_the_highlight(self):
        self.run_lua("bags[%d] = 5; share.health = 0.1; R.itemBar = { [%d] = { button } }; pull(1)"
                     % (HEALING, HEALING))
        self.reload()
        self.assertEqual(self.lua.eval("highlight()"), "red")
        self.run_lua("share.health = 0.5")
        self.g.fire("UNIT_HEALTH", "player")
        self.assertIsNone(self.lua.eval("highlight()"))
        self.run_lua("share.health = 0.1")
        self.g.fire("UNIT_HEALTH", "player")
        self.g.slash("/fpl rotation buttons")
        self.cues.refresh()
        self.assertIsNone(self.lua.eval("highlight()"))
        self.assertEqual(self.alpha(HEALING), 1)                    # the panel's row stays

    def essence(self, gcd="nil"):
        """Chained Essence of Eranikus on a button, with enough enemies for long enough."""
        self.run_lua("worn[13] = %d; global[%d] = %s; R.itemBar = { [%d] = { button } }; pull(%d)"
                     % (ESSENCE, ESSENCE, gcd, ESSENCE, int(self.cues.CROWD)))
        self.reload()
        self.wait(self.cues.HOLD + 1)
        return self.lua.eval("kindOf(%d)" % ESSENCE), self.lua.eval("highlight()")

    def test_a_worn_item_to_use_now_is_gold_beside_the_main_cast(self):
        self.assertEqual(self.essence(), ("gold", "gold"))
        self.assertEqual(self.lua.eval("offered['item %d'].sub" % ESSENCE), "Enemies grouped")
        # The panel already shows a Judgement beside the main cast: one gold cue off the global cooldown is enough.
        self.cues.companion(True)
        self.assertEqual((self.lua.eval("kindOf(%d)" % ESSENCE), self.lua.eval("highlight()")), ("blue", "blue"))
        self.cues.companion(False)
        self.assertEqual(self.lua.eval("highlight()"), "gold")

    def test_an_item_that_takes_the_global_cooldown_is_blue(self):
        self.assertEqual(self.essence("1500"), ("blue", "blue"))

    def test_an_unknown_global_cooldown_counts_as_one(self):
        self.run_lua("GetSpellBaseCooldown = function() return Mock.secret('number'), Mock.secret('number') end")
        self.assertEqual(self.essence(), ("blue", "blue"))
        self.assertEqual(self.lua.eval("R.pull.reads.item_gcd"), "hidden")

    def test_only_one_worn_item_is_gold_and_readiness_alone_never_is(self):
        self.run_lua("worn[14] = 13382; worn[12] = 13171")          # Cannonball Runner; Smokey's Lighter, rule "ready"
        self.essence()
        self.assertEqual([self.lua.eval("kindOf(%d)" % i) for i in (ESSENCE, 13382, 13171)], ["gold", "blue", "blue"])

    def test_a_mana_potion_on_a_button_is_blue(self):
        self.run_lua("bags[%d] = 5; share.mana = 0.1; R.itemBar = { [%d] = { button } }; pull(1)" % (MANA, MANA))
        self.reload()
        self.g.slash("/fpl rotation manapotion")
        self.assertEqual((self.lua.eval("kindOf(%d)" % MANA), self.lua.eval("highlight()")), ("blue", "blue"))
        self.assertEqual(self.lua.eval("offered['item %d'].sub" % MANA), "Mana under 20%, 5 in bags")

    def test_a_hidden_panel_and_no_button_is_not_recorded_as_shown(self):
        self.run_lua("bags[%d] = 5; share.health = 0.1; pull(1)" % HEALING)
        self.reload()
        self.assertTrue(self.lua.eval("shown['armed Superior Healing Potion']"))
        self.g.slash("/fpl rotation hide")
        self.cues.refresh()
        self.assertFalse(self.lua.eval("shown['armed Superior Healing Potion']"))
        self.run_lua("R.itemBar = { [%d] = { button } }" % HEALING)
        self.cues.refresh()
        self.assertTrue(self.lua.eval("shown['armed Superior Healing Potion']"))

    def test_the_list_covers_the_use_effects_that_the_scores_count(self):
        """Every use effect of the candidate lists that has a value has a cue, with its cooldown and a rule that fits
        how the scores spend it. A new candidate with one fails here until it gets a cue."""
        gear = {i: (row.name, row.seconds, row.rule) for i, row in self.cues.GEAR.items()}
        wanted = {}
        for path in sorted((REPO / "config" / "candidates").glob("*.yaml")):
            for rec in candidate_items.records(yaml.safe_load(path.read_text(encoding="utf-8"))):
                for e in rec.get("effects") or []:
                    valued = e.get("kind") == "stats" or e.get("kind") in item_effects._RATED
                    # The panel can't see a corpse, so Spectral Essence gets no cue.
                    if e.get("trigger") != "use" or not valued or e.get("needs_corpse"):
                        continue
                    cooldown = e["cooldown_s"]
                    if e["kind"] == "mana":
                        rule = "mana"
                    elif cooldown < item_effects.DEFAULTS["long_use_s"]:
                        rule = "ready"
                    else:
                        rule = "fight" if item_effects.use_kind(e) == "target" else "crowd"
                    # The first effect of an item decides its rule.
                    wanted.setdefault(rec["item_id"], (rec["name"], cooldown, rule))
        self.assertEqual(gear, wanted)


class ItemCueRecord(unittest.TestCase):
    def test_a_pulls_row_holds_the_time_the_essence_was_shown(self):
        g = Game().login()
        g.slash("/fpl rotation show")
        g.lua.execute("""
            local R = Mock.addon.rotation.R
            function GetInventoryItemID(unit, slot) return slot == 13 and 10455 or nil end
            function C_Item.GetItemCooldown() return 0, 0, true end
            R.sample = function(now) R.pull.attackers = 5; R.itemCues.tick(now or GetTime()) end
            Mock.addon.rotationView.offer = function() end
            R.itemCues.reload()
        """)
        g.enter_combat()
        for _ in range(12):
            g.advance(0.5)
        g.leave_combat()
        cues = g.G.FPLRotationDB.cues.world[1].cues
        first, last = map(float, cues["button Chained Essence of Eranikus"].split(" "))
        self.assertTrue(2 <= first <= 3 and last == 6, (first, last))
        self.assertEqual(g.errors, [])


class ItemButtons(unittest.TestCase):
    def test_the_bar_scan_finds_item_buttons(self):
        g = Game().login()
        g.lua.execute("""
            Mock.addon.rotation.R.slots_changed = true
            itemButton = CreateFrame("Button", "ActionButton7", UIParent)
            itemButton.action = 7
            local plain = GetActionInfo
            function GetActionInfo(slot)
                if slot == 7 then return "item", 3928 end
                return plain(slot)
            end
            Mock.addon.rotation.R.bars_changed = true
            Mock.addon.rotation.R.buttonMap()
        """)
        self.assertTrue(g.lua.eval("Mock.addon.rotation.R.itemBar[3928][1] == ActionButton7"))
        self.assertEqual(g.errors, [])


if __name__ == "__main__":
    unittest.main()
