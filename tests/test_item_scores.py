import os
import unittest

from harness import ADDON_DIR, Game


ITEM_SCORES = os.path.join(ADDON_DIR, "ItemScores.lua")
HEADER = "FPL encounter scores (Stamina-equivalents)"
STALE = ("Not in the score table yet: it was saved after the table was built. Type /reload, rebuild FPL gear scores "
         "on your PC, then /reload again.")
UNSAVED = ("Not in the score table. Put it in your bags, type /fpl snapshot and /reload, then rebuild FPL gear scores "
           "on your PC, then /reload.")
PRELUDE = """
Enum.TooltipDataType = { Item = 0 }
TooltipDataProcessor = {
    AddTooltipPostCall = function(kind, fn)
        assert(kind == Enum.TooltipDataType.Item)
        FPLTestItemPostCall = fn
    end,
}
"""


def variant(link):
    """Match the item key written by the offline generator."""
    fields = link.split("|Hitem:", 1)[-1].split("|h", 1)[0].split(":")
    tail = [value or "0" for value in fields[10:] if not value.startswith("Player-")]
    while tail and tail[-1] == "0":
        tail.pop()
    return "item:" + ":".join([value or "0" for value in (fields + [""] * 7)[:7]] + tail)


class ItemScoresTest(unittest.TestCase):
    def setUp(self):
        self.game = Game(addon_files=[ITEM_SCORES], prelude=PRELUDE).login()
        self.game.lua.execute("""
            TestTalents = { config_id = C_ClassTalents.GetActiveConfigID(), nodes = {} }
            for _, tree in ipairs(C_Traits.GetConfigInfo(TestTalents.config_id).treeIDs) do
                for _, id in ipairs(C_Traits.GetTreeNodes(tree)) do
                    local n = C_Traits.GetNodeInfo(TestTalents.config_id, id)
                    if n.currentRank > 0 then
                        TestTalents.nodes[id] = { rank = n.currentRank,
                            entry_id = n.activeEntry and n.activeEntry.entryID or n.entryIDs[1] }
                    end
                end
            end
        """)
        g = self.game.G
        equipped = {}
        for slot in range(1, 19):
            link = g.GetInventoryItemLink("player", slot)
            if link and slot != 4:
                equipped[slot] = dict(key=variant(link), name=g.C_Item.GetItemInfo(link)[0], simple=False)
        self.link = "|Hitem:20001:4:5:0:0:0:3:777:48:1486:0:11:2:12719:5255:1:28:6326|h[Candidate]|h"
        self.cache = self.game.to_lua(dict(
            schema=1, character_guid=g.UnitGUID("player"), level=g.UnitLevel("player"), equipped=equipped,
            items={variant(self.link): dict(scores=[
                dict(delta=1.25, slot=16, caveat="Proc outside the score."),
                dict(delta=-0.75, slot=17, caveats=["Proc outside the score."])])},
            profiles=[dict(label="Boss", weights={"Stamina": 1}), dict(label="Pack", weights={"Stamina": 1})],
            slots={"INVTYPE_WAIST": [6], "INVTYPE_SHIELD": [17]},
            item_stats={"ITEM_MOD_STAMINA_SHORT": "Stamina"},
        ))
        self.cache["talents"] = g.TestTalents
        g.FPLGearScores = self.cache

    def render(self, link=None, tooltip=None, duplicate=False):
        g = self.game.G
        tip = tooltip or g.GameTooltip
        tip.SetText(tip, "Native item")
        data = self.game.to_lua(dict(hyperlink=link or self.link, lines=[dict(leftText="Native item")]))
        g.FPLTestItemPostCall(tip, data)
        if duplicate:
            g.FPLTestItemPostCall(tip, data)
        name = tip.GetName(tip)
        return [(g[f"{name}TextLeft{i}"].GetText(g[f"{name}TextLeft{i}"]),
                 g[f"{name}TextRight{i}"].GetText(g[f"{name}TextRight{i}"]))
                for i in range(1, tip.NumLines(tip) + 1)]

    def test_known_variant_scores_and_caveats_survive_viewer_metadata(self):
        displayed = self.link.replace(":777:48:1486:", ":888:49:70:").replace("|h[", ":0:Player-1|h[")
        lines = self.render(displayed, duplicate=True)
        self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        self.assertIn(("Boss", "+1.25"), lines)
        self.assertIn(("Pack", "-0.75"), lines)
        self.assertIn(("Replaces Sacrificial Sword (slot 16)", None), lines)
        self.assertEqual(sum(left == "Proc outside the score." for left, _ in lines), 1)
        self.assertIn(("Boss", "+1.25"), self.render(displayed))  # same item after native rebuild

    def test_enchants_and_bonus_positions_are_part_of_the_variant(self):
        for link in (self.link.replace("20001:4", "20001:6"), self.link.replace(":2:12719:5255:", ":2:12718:5255:"),
                     self.link.replace(":0:11:2:", ":0:1:2:"),
                     self.link.replace(":28:6326|h", ":28:6327|h")):
            self.assertNotIn(("Boss", "+1.25"), self.render(link))

    def test_equipment_changes_invalidate_exact_scores(self):
        self.assertIn(("Boss", "+1.25"), self.render())
        self.game.equip(16, None)
        lines = self.render()
        self.assertNotIn(("Boss", "+1.25"), lines)
        self.assertTrue(any("rebuild FPL gear scores on your PC, then /reload." in left for left, _ in lines))

    def test_first_unreadable_build_defers_scores_until_out_of_combat(self):
        self.game.lua.execute("InCombatLockdown = function() return true end")
        self.game.fire("PLAYER_ENTERING_WORLD")
        lines = self.render()
        self.assertIn(("Waiting for an out-of-combat character check.", None), lines)
        self.assertNotIn(("Boss", "+1.25"), lines)
        self.game.lua.execute("InCombatLockdown = function() return false end")
        self.assertIn(("Boss", "+1.25"), self.render())

    def test_newly_ranked_talent_invalidates_exact_scores(self):
        self.assertIn(("Boss", "+1.25"), self.render())
        self.game.lua.execute("""
            local cfg = TestTalents.config_id
            for _, id in ipairs(C_Traits.GetTreeNodes(C_Traits.GetConfigInfo(cfg).treeIDs[1])) do
                if not TestTalents.nodes[id] then
                    Mock.setTalentRank(id, 1)
                    break
                end
            end
        """)
        self.assertNotIn(("Boss", "+1.25"), self.render())

    def test_level_and_character_mismatch(self):
        self.cache["character_guid"] = "Player-1-2"
        self.assertNotIn(("Boss", "+1.25"), self.render())
        self.cache["character_guid"] = self.game.G.UnitGUID("player")
        self.game.setLevel(59)
        self.game.fire("PLAYER_LEVEL_UP", 59)
        self.assertNotIn(("Boss", "+1.25"), self.render())

    def test_approximate_only_for_plain_items_with_modeled_stats(self):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Uncached belt", link, 2, 45, 40, "Armor", "Mail", 1, "INVTYPE_WAIST"
            end
            C_Item.GetItemStats = function() return { ITEM_MOD_STAMINA_SHORT = 12 } end
        """)
        worn = self.cache["equipped"][6]
        worn["simple"] = True
        worn["stats"] = self.game.to_lua(dict(Stamina=3))
        belt = "|Hitem:20111|h[Uncached belt]|h"
        lines = self.render(belt)
        self.assertIn(("Approximate stat comparison", None), lines)
        self.assertIn(("Boss", "+9.00"), lines)
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_HIT_RATING_SHORT = 12 } end")
        lines = self.render(belt)
        self.assertNotIn(("Boss", "+9.00"), lines)
        self.assertIn((UNSAVED, None), lines)

    def test_a_resistance_counts_once_though_the_game_lists_it_twice(self):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Uncached belt", link, 2, 45, 40, "Armor", "Mail", 1, "INVTYPE_WAIST"
            end
            C_Item.GetItemStats = function()
                return { ITEM_MOD_STAMINA_SHORT = 12, RESISTANCE2_NAME = 7, ITEM_MOD_FIRE_RESISTANCE_SHORT = 7 }
            end
        """)
        worn = self.cache["equipped"][6]
        worn["simple"] = True
        worn["stats"] = self.game.to_lua(dict(Stamina=3))
        self.cache["item_stats"]["RESISTANCE2_NAME"] = "Fire resistance"
        self.cache["item_stats_twice"] = self.game.to_lua(["ITEM_MOD_FIRE_RESISTANCE_SHORT"])
        for i in range(1, len(self.cache["profiles"]) + 1):
            self.cache["profiles"][i]["weights"]["Fire resistance"] = 0      # as build_item_scores writes it
        belt = "|Hitem:20111|h[Uncached belt]|h"
        lines = self.render(belt)
        self.assertIn(("Approximate stat comparison", None), lines)
        self.assertIn(("Boss", "+9.00"), lines)            # Fire resistance weighs 0 in this table

    def saved(self, snapshot_id, link, bank_time=None):
        gear = [dict(item_string=link.split("|Hitem:", 1)[-1].split("|h", 1)[0].join(["item:", ""]))]
        db = dict(snapshots=[dict(id=snapshot_id, bags=dict(gear=gear))])
        if bank_time:
            db = dict(snapshots=[], bank=dict(time=bank_time, gear=gear))
        self.game.G.ForeverProtLoggerDB = self.game.to_lua(db)

    def plain_belt(self, stat):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Uncached belt", link, 2, 45, 40, "Armor", "Mail", 1, "INVTYPE_WAIST"
            end
            C_Item.GetItemStats = function() return { %s = 12 } end
        """ % stat)
        worn = self.cache["equipped"][6]
        worn["simple"] = True
        worn["stats"] = self.game.to_lua(dict(Stamina=3))

    def test_item_saved_after_the_table_says_the_table_is_out_of_date(self):
        self.plain_belt("ITEM_MOD_HIT_RATING_SHORT")               # no estimate: the hit rating isn't modeled
        trinket = "|Hitem:20111::::::::48:1486::11:::::::|h[Uncached belt]|h"
        self.cache["snapshot_id"] = 15
        self.cache["bank_time"] = 1000
        self.assertIn((UNSAVED, None), self.render(trinket))      # nothing saved holds it
        self.saved(16, trinket)
        self.assertIn((STALE, None), self.render(trinket))
        self.saved(15, trinket)                                     # in the table's own scan: the build skipped it
        lines = self.render(trinket)
        self.assertNotIn((STALE, None), lines)
        self.assertNotIn((UNSAVED, None), lines)
        # Snapshot 15's bags stored once in an equal snapshot 16 read as two whole copies would.
        gear = self.game.G.ForeverProtLoggerDB.snapshots[1].bags.gear
        L = self.game.to_lua
        self.game.G.ForeverProtLoggerDB = L(dict(snapshots=[dict(id=15, bags=dict(gear=[])), dict(id=16)]))
        db = self.game.G.ForeverProtLoggerDB
        db.snapshots[1].bags.gear, db.snapshots[2].bags = gear, L(dict(gear=[]))
        db.snapshots[2].bags.gear = gear
        whole = self.render(trinket)
        db.snapshots[1].bags = L(dict(same_as=16))
        self.assertEqual(self.render(trinket), whole)
        db.snapshots[1].bags = L(dict(same_as=99))                  # points nowhere: as if it had no bags
        db.snapshots[2].bags = L(dict(gear=[]))
        self.assertIn((UNSAVED, None), self.render(trinket))
        self.saved(None, trinket, bank_time=2000)
        self.assertIn((STALE, None), self.render(trinket))

    def test_estimate_for_an_item_saved_after_the_table_notes_the_table_is_out_of_date(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        belt = "|Hitem:20111|h[Uncached belt]|h"
        self.cache["snapshot_id"] = 15
        self.saved(16, belt)
        lines = self.render(belt)
        self.assertIn(("Approximate stat comparison", None), lines)
        self.assertIn((STALE, None), lines)

    def test_private_scanner_and_embedded_item_receive_no_lines(self):
        g = self.game.G
        scan = g.CreateFrame("GameTooltip", "FPL_ScanTip", g.UIParent, "GameTooltipTemplate")
        self.assertNotIn((HEADER, None), self.render(tooltip=scan))
        self.game.lua.execute("GameTooltip.GetPrimaryTooltipData = function() return { id = 9000 } end")
        tip = g.GameTooltip
        tip.SetText(tip, "Native item")
        g.FPLTestItemPostCall(tip, self.game.to_lua(dict(id=20001, hyperlink=self.link)))
        self.assertEqual(tip.NumLines(tip), 1)

    def test_skips_secret_link(self):
        self.game.lua.execute("""
            GameTooltip:SetText("Native item")
            local old = issecretvalue
            issecretvalue = function(v) return v == "secret link" or old(v) end
            FPLTestItemPostCall(GameTooltip, { hyperlink = "secret link" })
        """)
        self.assertEqual(self.game.G.GameTooltip.NumLines(self.game.G.GameTooltip), 1)
