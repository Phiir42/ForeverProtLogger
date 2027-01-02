"""The tooltip score modules (ItemEstimate.lua, ItemScores.lua) in the mock client: score lines, staleness checks,
approximate
estimates, equipped-item values and the cases that show no lines."""
import unittest

from harness import ITEM_SCORE_FILES, Game
from model import item_effects


HEADER = "PROTECTION"
BOSS = ("  Boss", "+1.2")
STALE = "Not scored yet: the scores are older than this item."
UNSAVED = "Not scored yet."
HINT = "Hold Shift for details"
UNCERTAIN = "Uncertain: the difference is no larger than the scores' error on dungeon runs predicted in advance"
PRELUDE = """
Enum.TooltipDataType = { Item = 0 }
-- The client runs every registered post-call in registration order; FPLTestItemPostCall runs them all.
FPLTestItemPostCalls = {}
FPLTestItemPostCall = function(...)
    for _, fn in ipairs(FPLTestItemPostCalls) do fn(...) end
end
TooltipDataProcessor = {
    AddTooltipPostCall = function(kind, fn)
        assert(kind == Enum.TooltipDataType.Item)
        FPLTestItemPostCalls[#FPLTestItemPostCalls + 1] = fn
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
        self.game = Game(addon_files=ITEM_SCORE_FILES, prelude=PRELUDE).login()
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
            items={variant(self.link): dict(name="Candidate", scores=[
                dict(delta=1.25, slot=16, caveat="Proc outside the score."),
                dict(delta=-0.75, slot=17, caveats=["Proc outside the score."])])},
            profiles=[dict(label="Boss", weights={"Stamina": 1}), dict(label="Pack", weights={"Stamina": 1})],
            slots={"INVTYPE_WAIST": [6], "INVTYPE_SHIELD": [17]},
            item_stats={"ITEM_MOD_STAMINA_SHORT": "Stamina"},
        ))
        self.cache["talents"] = g.TestTalents
        g.FPLGearScores = self.cache
        self.shift(True)            # the rows per pull size show with Shift

    def render(self, link=None, tooltip=None, duplicate=False, texts=None):
        g = self.game.G
        tip = tooltip or g.GameTooltip
        tip.SetText(tip, "Native item")
        lines = [t if isinstance(t, dict) else dict(leftText=t) for t in (texts or ["Native item"])]
        data = self.game.to_lua(dict(hyperlink=link or self.link, lines=lines))
        g.FPLTestItemPostCall(tip, data)
        if duplicate:
            g.FPLTestItemPostCall(tip, data)
        name = tip.GetName(tip)
        return [(g[f"{name}TextLeft{i}"].GetText(g[f"{name}TextLeft{i}"]),
                 g[f"{name}TextRight{i}"].GetText(g[f"{name}TextRight{i}"]))
                for i in range(1, tip.NumLines(tip) + 1)]

    def test_smelting_pants_have_no_combat_upgrade_prompt(self):
        # Smelting Pants are legs (slot 7, against the worn Legguards of the Vigilant). The same scores on another
        # item still print, so the empty tooltip comes from the smelting rule, not from the scores.
        link = self.link.replace("20001", "5199")
        legs = self.game.to_lua(dict(name="Smelting Pants", scores=[dict(delta=1.25, slot=7),
                                                                     dict(delta=0.5, slot=7)]))
        self.cache["items"][variant(link)] = legs
        self.cache["items"][variant(self.link)] = legs
        self.assertEqual(self.render(link), [("Native item", None)])
        self.assertGreater(len(self.render(self.link)), 1)

    def shift(self, down):
        self.game.lua.execute("IsShiftKeyDown = function() return %s end" % ("true" if down else "false"))

    def test_set_membership_is_for_the_exact_variant_and_current_character(self):
        summary = "In saved gear sets for mana"
        line = "Boss, mana set (2 swaps), ending mana +2.3, time to death -1.4%, threat -0.8%"
        self.cache.loadouts = self.game.to_lua({variant(self.link): dict(summary=summary, details=[line])})
        self.shift(False)
        text = [l for l, _ in self.render(duplicate=True)]
        self.assertEqual(text.count(summary), 1)
        self.assertNotIn(line, text)
        self.shift(True)
        self.assertIn(line, [l for l, _ in self.render()])
        self.assertNotIn(summary, [l for l, _ in self.render(self.link.replace("20001:4:", "20001:6:"))])
        self.cache.level = 1
        self.game.fire("PLAYER_LEVEL_UP", 49)
        self.assertNotIn(summary, [l for l, _ in self.render()])

    def test_the_first_lines_hold_the_verdict_and_shift_every_pull(self):
        names = ["Boss A with adds", "Boss B with adds", "Boss C (other pulls)"]
        self.cache.profiles = self.game.to_lua(
            [dict(label=n, weights={"Stamina": 1}) for n in names]
            + [dict(label=n, weights={"Stamina": 1}) for n in ("1 attacker", "2-4 attackers", "5+ attackers")])
        stacks = [dict(label="at 0 Stamina stacks", value=1.0), dict(label="at 20 Stamina stacks", value=-2.0)]
        self.cache["items"][variant(self.link)]["scores"] = self.game.to_lua([
            dict(delta=d, slot=16, survival=s, scenarios=stacks)
            for d, s in ((-35.8, -37.3), (-16.3, -22.8), (-24.4, -27.1), (-10.3, -24.9), (-26.3, -31.1),
                         (-32.4, -36.4))])
        summary = "In saved gear sets for threat, damage. Best modeled gains over sets without this copy (1.49%)."
        details = ["Set line %d" % i for i in range(7)]
        self.cache.loadouts = self.game.to_lua({variant(self.link): dict(summary=summary, details=details)})
        self.shift(False)
        lines = self.render()
        at = lines.index((HEADER, "FPL"))
        self.assertEqual(lines[at + 1:], [("-32.4 to -10.3  Clear downgrade", None),      # the pull sizes' range
                                          ("Worse on every pull size tested.", None),
                                          ("Compared with Sacrificial Sword", None),
                                          ("  Survival", "-36.4 to -24.9"),
                                          ("In saved gear sets for threat, damage.", None), (HINT, None)])
        self.shift(True)
        lines = self.render()
        self.assertIn(("  Boss A with adds", "-35.8  (survival -37.3)"), lines)
        self.assertIn(("    At 20 Stamina stacks", "-12.3"), lines)       # pull sizes keep their scenario lines
        self.assertNotIn(("    At 20 Stamina stacks", "-37.8"), lines)   # named rows do not
        self.assertIn((summary, None), lines)
        self.assertIn(("Set line 3", None), lines)
        self.assertNotIn(("Set line 4", None), lines)
        self.assertIn(("3 more saved sets: /fpl gear balanced", None), lines)

    def test_a_set_can_use_a_variant_without_an_individual_swap(self):
        key = variant(self.link)
        self.cache["items"][key] = None
        self.cache.loadouts = self.game.to_lua({key: dict(summary="In saved gear sets for survival")})
        lines = [l for l, _ in self.render()]
        self.assertIn("In saved gear sets for survival", lines)
        self.assertIn("No separate swap score for this item.", lines)
        self.cache.profiles = self.game.to_lua([])
        self.assertIn("In saved gear sets for survival", [l for l, _ in self.render()])

    def test_pull_counts_zero_and_stale_lines(self):
        profiles = self.cache["profiles"]
        profiles[1]["samples"] = 1
        profiles[2]["samples"] = 2
        self.cache["items"][variant(self.link)]["scores"][2]["delta"] = 0.01
        lines = self.render()
        self.assertIn(("  Boss (1 pull)", "+1.2"), lines)
        self.assertIn(("  Pack (2 pulls)", "0.0"), lines)
        profiles[1]["label"] = "2-4 attackers"
        profiles[1]["samples"] = 5
        self.assertIn(("  2-4 mobs", "+1.2"), self.render())
        self.game.equip(16, None)
        lines = self.render()
        self.assertEqual(lines[1:4], [(" ", None), (HEADER, "FPL"),
                                      ("+1.2  Uncertain", None)])         # a slot changed that nothing prices
        self.assertEqual(lines[4][0], "Leans better on 2-4 mobs.")
        self.assertTrue(lines[5][0].startswith("Scored "))
        self.assertIn(("  2-4 mobs", "+1.2"), lines)

    def test_known_variant_scores_and_caveats_survive_viewer_metadata(self):
        displayed = self.link.replace(":777:48:1486:", ":888:49:70:").replace("|h[", ":0:Player-1|h[")
        self.shift(False)
        lines = self.render(displayed, duplicate=True)
        self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        self.assertIn((HEADER, "FPL"), lines)
        self.assertIn(("-0.8 to +1.2  Situational", None), lines)
        self.assertIn(("Compared with Sacrificial Sword or Twilight Barrier", None), lines)
        self.assertNotIn(BOSS, lines)
        self.assertIn((HINT, None), lines)
        self.assertNotIn("Proc outside the score.", [left for left, _ in lines])
        self.shift(True)
        lines = self.render(displayed)
        self.assertIn(("    Replaces Sacrificial Sword (slot 16)", None), lines)
        self.assertEqual(sum(left == "Proc outside the score." for left, _ in lines), 1)
        self.assertNotIn((HINT, None), lines)
        self.assertIn(BOSS, self.render(displayed))  # same item after native rebuild

    def test_an_upgrade_draws_its_scenario_lines_under_the_pull_size(self):
        self.cache["items"][variant(self.link)]["scores"][1]["scenarios"] = self.game.to_lua(
            [dict(label="underwater (swim speed +33%)", value=4.66)])
        self.shift(False)
        self.assertNotIn("    Underwater (swim speed +33%)", [left for left, _ in self.render()])
        self.shift(True)
        lines = self.render()
        at = lines.index(BOSS)
        self.assertEqual(lines[at + 1], ("    Underwater (swim speed +33%)", "+5.9"))
        self.assertEqual(lines[at + 2][0], "    Replaces Sacrificial Sword (slot 16)")
        self.assertEqual(lines[at + 3][0], "  Pack")

    def test_conditional_totals_use_the_unrounded_base_independently(self):
        row = self.cache["items"][variant(self.link)]["scores"][1]
        row.delta = -1.24
        row.scenarios = self.game.to_lua([dict(label="underwater", value=0.67),
                                          dict(label="vs beasts", value=1.22)])
        self.shift(True)
        lines = self.render()
        self.assertIn(("    Underwater", "-0.6"), lines)
        self.assertIn(("    vs beasts", "0.0"), lines)

    def test_a_score_within_its_margin_is_marked_uncertain(self):
        rows = self.cache["items"][variant(self.link)]["scores"]
        rows[1]["margin"] = 2.0
        rows[2]["margin"] = 0.5
        lines = self.render()
        self.assertIn(("  Boss", "+1.2 (uncertain)"), lines)
        self.assertIn(("  Pack", "-0.8"), lines)               # outside its margin: unchanged
        self.assertIn((UNCERTAIN, None), self.render())
        rows[1]["margin"] = 1.0
        lines = self.render()
        self.assertIn(BOSS, lines)
        self.assertNotIn((UNCERTAIN, None), lines)
        rows[1]["margin"] = 2.0
        self.assertIn(("  Boss", "+1.2 Candidate (uncertain)"), self.worn(16, shift=True))

    def verdict(self, *rows, incomplete=False):
        """The verdict, its tone and the reason for (label, value, margin[, scenarios]) rows."""
        entries = [dict(profile=dict(label=r[0]), value=r[1], margin=r[2],
                        scenarios=[dict(label=k, value=v) for k, v in r[3].items()] if len(r) > 3 else [])
                   for r in rows]
        out = self.game.ns.itemCompare.verdict(self.game.to_lua(entries), incomplete)
        return tuple(out)

    def test_the_verdict_says_in_words_what_the_rows_add_up_to(self):
        one, pack, big = "1 attacker", "2-4 attackers", "5+ attackers"
        error = "; the difference is within the scores' error."
        for rows, want in (
                # every row agrees and at least one is beyond its margin
                (((one, 5, 1), (pack, 3, 4), (big, 0.01, 1)),
                 ("Clear upgrade", "up", "Better on single target, 2-4 mobs.")),
                (((one, -5, 1), (pack, -3, 4)), ("Clear downgrade", "down", "Worse on every pull size tested.")),
                (((one, 5, None),), ("Clear upgrade", "up", "Better on single target.")),   # a table without margins
                # no row beyond its margin, or one that leans the other way
                (((one, 1, 2), (pack, 1, 2)), ("Uncertain", "maybe", "Leans better on every pull size tested" + error)),
                (((one, 5, 1), (pack, -1, 2)), ("Uncertain", "maybe", "Leans better on single target.")),
                (((one, 1, 2), (pack, -5, 1)), ("Uncertain", "maybe", "Leans worse on 2-4 mobs.")),
                (((one, 1, 2), (pack, -1, 2)), ("Uncertain", "maybe", "About the same as your item" + error)),
                (((one, 0.01, 1), (pack, -0.04, 1)), ("About the same", "open", None)),
                (((one, 5, 1), (pack, 4, 1), (big, -5, 1)),
                 ("Situational", "maybe", "Better on single target, 2-4 mobs; worse on 5+ mobs.")),
                # the pull sizes decide and clear bosses are exceptions; an uncertain boss is not one
                (((one, 5, 1), ("Noxxion", -3, 1), ("Landslide", -1, 2)),
                 ("Situational", "maybe", "Better on single target, but worse on Noxxion.")),
                (((one, -5, 1), ("Noxxion", 3, 1), ("Landslide", 3, 2), ("Rotgrip", -9, 1)),
                 ("Situational", "maybe", "Worse on single target, but better on 2 of 3 boss pulls.")),
                (((one, 0, 1), ("Noxxion", 3, 1), ("Rotgrip", -9, 1)),
                 ("Situational", "maybe", "About the same as your item, but better on Noxxion and worse on Rotgrip.")),
                (((one, 5, 1), ("Noxxion", 9, 1)), ("Clear upgrade", "up", "Better on single target.")),
                (((one, 1, 2), ("Noxxion", -9, 1)),
                 ("Uncertain", "maybe", "Leans better on single target, but worse on Noxxion" + error)),
                # only named pulls in the table
                ((("Noxxion", 5, 1), ("Rotgrip", 9, 1)), ("Clear upgrade", "up", "Better on every pull tested.")),
                # an item that wins somewhere is not a plain downgrade
                (((one, -5, 1, {"underwater (swim speed +33%)": 9}),),
                 ("Situational", "maybe", "Worse on single target, but better underwater.")),
                (((one, -5, 1, {"underwater": 5.5}),), ("Clear downgrade", "down", "Worse on single target."))):
            with self.subTest(rows=rows):
                self.assertEqual(self.verdict(*rows), want)
        # something left out of the comparison: never a clear verdict, and the scores' error is not the reason
        self.assertEqual(self.verdict((one, 5, 1), incomplete=True),
                         ("Uncertain", "maybe", "Leans better on single target."))

    def test_a_boss_range_is_uncertain_when_no_boss_is_beyond_its_margin(self):
        names = ["Boss A with adds", "Boss B with adds", "Boss C (other pulls)"]
        self.cache.profiles = self.game.to_lua([dict(label=n, weights={"Stamina": 1}) for n in names])
        rows = [dict(delta=d, slot=16, margin=5.0) for d in (1.0, 2.0, 3.0)]
        self.cache["items"][variant(self.link)]["scores"] = self.game.to_lua(rows)
        self.assertIn(("+1.0 to +3.0  Uncertain", None), self.render())
        rows[2]["delta"] = 8.0
        self.cache["items"][variant(self.link)]["scores"] = self.game.to_lua(rows)
        self.assertIn(("+1.0 to +8.0  Clear upgrade", None), self.render())

    def test_an_estimate_takes_its_margin_from_the_net_stat_change(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        for i in (1, 2):
            self.cache.profiles[i].weight_errors = self.game.to_lua({"Stamina": 1.5})
        lines = self.render("|Hitem:20111|h[Vendor belt]|h")
        self.assertIn(("  Boss", "+9.0 (uncertain)"), lines)    # 12 Stamina for 3 worn: 9.0, margin 13.5
        self.cache.profiles[1].weight_errors = None              # a table without errors shows the plain value
        self.assertIn(("  Boss", "+9.0"), self.render("|Hitem:20111|h[Vendor belt]|h"))

    def test_rows_compare_with_the_item_worn_now(self):
        g = self.game.G
        built = self.cache["equipped"][16]["name"]
        self.cache["items"][variant(self.link)]["scores"][1]["scenarios"] = self.game.to_lua(
            [dict(label="underwater (swim speed -33%)", value=2.0)])
        self.game.lua.execute("""Mock.equip(16, { id = 30001, name = "New Sword", q = 2, ilvl = 40, req = 35,
            loc = "INVTYPE_WEAPON", classID = 2, subID = 7 })""")
        now = variant(g.GetInventoryItemLink("player", 16))
        # The table scored the sword worn now as a bag item: both deltas are against the old sword.
        self.cache["items"][now] = self.game.to_lua(dict(name="New Sword", scores=[
            dict(delta=0.25, slot=16, scenarios=[dict(label="underwater (swim speed -33%)", value=1.0)])]))
        self.shift(True)
        lines = self.render()
        self.assertIn(("Scored before you changed your main hand item.", None), lines)
        at = lines.index(("  Boss", "+1.0"))
        self.assertEqual(lines[at + 1], ("    Underwater (swim speed -33%)", "+2.0"))
        self.assertIn(("    Replaces New Sword (slot 16)", None), lines)
        self.assertIn(("  Pack", "-0.8"), lines)
        self.assertIn(("Underwater rows: the score in a fight in water, where this swap changes your swim speed",
                       None), lines)
        self.assertFalse(any("worn when the scores were built" in left for left, _ in lines))
        # Equal in-water adjustments cancel, and the row has no underwater line.
        self.cache["items"][now]["scores"][1]["scenarios"][1]["value"] = 2.0
        self.assertNotIn("    Underwater (swim speed -33%)", [left for left, _ in self.render()])
        # Not in the table: the row keeps the old comparison and says which item it is.
        self.cache["items"][now] = None
        lines = self.render()
        self.assertIn(BOSS, lines)
        self.assertIn(("Compared with %s, worn when the scores were built." % built, None), lines)
        # The new sword in the character pane is a candidate against the old one, not the old one's values.
        self.cache["items"][now] = self.game.to_lua(dict(name="New Sword", scores=[dict(delta=0.25, slot=16)]))
        lines = self.worn(16)
        self.assertNotIn(("Compared with " + built, None), lines)       # said once, with the reason
        self.assertIn(("Compared with %s, worn when the scores were built." % built, None), lines)
        # An empty slot now: the old sword's own value is added back.
        self.cache["equipped"][16]["scores"] = self.game.to_lua([
            dict(value=1.75, scenarios=[dict(label="underwater (swim speed -33%)", value=0.5)]), dict(value=1.0)])
        self.game.equip(16, None)
        self.shift(True)
        lines = self.render()
        self.assertIn(("  Boss", "+3.0"), lines)
        self.assertIn(("    Underwater (swim speed -33%)", "+5.5"), lines)

    def test_a_worn_item_outside_the_table_is_priced_from_its_stats(self):
        g = self.game.G
        self.cache["equipped"][6]["scores"] = self.game.to_lua([dict(value=4.0, margin=1.0), dict(value=4.0)])
        belt = "|Hitem:20222|h[Belt candidate]|h"
        self.cache["items"][variant(belt)] = self.game.to_lua(dict(name="Belt candidate", scores=[
            dict(delta=6.0, slot=6, margin=1.0), dict(delta=2.0, slot=6)]))
        self.game.lua.execute("""Mock.equip(6, { id = 30002, name = "Quest Belt", q = 2, ilvl = 50, req = 45,
            loc = "INVTYPE_WAIST", classID = 4, subID = 4, sell = 100, s = { STA = 10 } })""")
        self.assertIsNone(self.cache["items"][variant(g.GetInventoryItemLink("player", 6))])
        self.game.lua.execute("""
            local read = C_TooltipInfo.GetInventoryItem
            C_TooltipInfo.GetInventoryItem = function(...)
                local data = read(...)
                table.insert(data.lines, {leftText="Use: Grow wings."})
                return data
            end
        """)
        # 10 Stamina at weight 1 less the old belt's 4.0 puts the worn belt at +6.0 against the old one.
        lines = self.render(belt)
        self.assertIn(("Compared with Quest Belt", None), lines)
        self.assertIn(("  Boss", "0.0"), lines)
        self.assertIn(("  Pack", "-4.0"), lines)
        self.assertFalse(any("worn when the scores were built" in (left or "") for left, _ in lines))
        self.shift(True)
        lines = self.render(belt)
        self.assertIn(("Quest Belt is not in the score table: its value is estimated from its stats.", None), lines)
        self.assertIn(("Quest Belt - Not counted: Use: Grow wings. (no matching effect rule)", None), lines)
        # The worn belt's own tooltip still compares it with the belt worn when the table was built.
        built = self.cache["equipped"][6]["name"]
        self.cache["items"][variant(g.GetInventoryItemLink("player", 6))] = self.game.to_lua(
            dict(name="Quest Belt", scores=[dict(delta=6.0, slot=6)]))
        self.assertIn(("Compared with %s, worn when the scores were built." % built, None), self.worn(6))

    def test_the_built_item_taken_off_compares_with_the_item_worn_now(self):
        g = self.game.G
        old = g.GetInventoryItemLink("player", 6)
        built = self.cache["equipped"][6]["name"]
        self.cache["equipped"][6]["scores"] = self.game.to_lua([dict(value=4.0, survival=3.0), dict(value=4.0)])
        # Still worn: the bag or chat copy shows its own value.
        self.assertIn((HEADER, "equipped"), self.render(old))
        self.game.lua.execute("""Mock.equip(6, { id = 30002, name = "Quest Belt", q = 2, ilvl = 50, req = 45,
            loc = "INVTYPE_WAIST", classID = 4, subID = 4, sell = 100, s = { STA = 10 } })""")
        now = variant(g.GetInventoryItemLink("player", 6))
        self.cache["items"][now] = self.game.to_lua(dict(name="Quest Belt", scores=[
            dict(delta=6.0, slot=6, survival=5.0), dict(delta=2.0, slot=6)]))
        self.shift(True)
        lines = self.render(old)
        self.assertNotIn((HEADER, "equipped"), lines)
        self.assertIn(("Compared with Quest Belt", None), lines)
        self.assertIn(("  Boss", "-6.0"), lines)
        self.assertIn(("    Survival", "-5.0"), lines)
        self.assertIn(("  Pack", "-2.0"), lines)
        self.assertFalse(any("worn when the scores were built" in (left or "") for left, _ in lines))
        # The slot empty now: the old belt's own value.
        self.game.equip(6, None)
        lines = self.render(old)
        self.assertIn(("Compared with an empty slot", None), lines)
        self.assertIn(("  Boss", "+4.0"), lines)
        self.assertNotEqual(built, "Quest Belt")

    def test_a_listed_item_uses_the_pc_score_by_item_id(self):
        g = self.game.G
        listed = "Scored on your PC from its Forever tooltip stats: not in your bags or bank"
        self.cache.catalog = self.game.to_lua({20222: dict(name="Listed belt", scores=[
            dict(delta=3.0, slot=6), dict(delta=-1.0, slot=6)])})
        lines = self.render("|Hitem:20222::::::::46:1486::11:::::::|h[Listed belt]|h")
        self.assertIn(("Compared with " + self.cache["equipped"][6]["name"], None), lines)
        self.assertIn(("  Boss", "+3.0"), lines)
        self.assertFalse(any((left or "").startswith("Estimate") for left, _ in lines))
        self.assertIn((listed, None), self.render("|Hitem:20222|h[Listed belt]|h"))
        # A random suffix changes the stats: no catalog score for that variant.
        self.assertNotIn(("  Boss", "+3.0"), self.render("|Hitem:20222::::::7|h[Listed belt of the Bear]|h"))
        # Worn now and listed: candidates for the slot compare with it through its catalog row.
        self.game.lua.execute("""Mock.equip(6, { id = 20222, name = "Listed belt", q = 2, ilvl = 50, req = 45,
            loc = "INVTYPE_WAIST", classID = 4, subID = 4, sell = 100, s = { STA = 1 } })""")
        belt = "|Hitem:20223|h[Belt candidate]|h"
        self.cache["items"][variant(belt)] = self.game.to_lua(dict(name="Belt candidate", scores=[
            dict(delta=5.0, slot=6), dict(delta=2.0, slot=6)]))
        lines = self.render(belt)
        self.assertIn(("Compared with Listed belt", None), lines)
        self.assertIn(("  Boss", "+2.0"), lines)
        self.assertIn(("  Pack", "+3.0"), lines)
        self.assertIsNotNone(g.FPLGearScores)

    def test_a_packed_catalog_shows_the_same_lines(self):
        import checkout_paths  # noqa: F401
        from pipeline import gear_payload
        catalog = {20222: dict(name="Listed belt", scores=[
            dict(delta=3.0, slot=6, margin=1.5, survival=-2.0, caveats=["Procs counted at their rates"]),
            dict(delta=-1.0, slot=6, margin=0.5, caveats=["Procs counted at their rates"])])}
        link = "|Hitem:20222::::::::46:1486::11:::::::|h[Listed belt]|h"
        shown = []
        for table in (catalog, gear_payload.pack_catalog(catalog)):
            fields = table if "catalog_fields" in table else {"catalog": catalog}
            for key in ("catalog", "catalog_fields", "catalog_refs", "catalog_shared"):
                self.cache[key] = self.game.to_lua(fields[key]) if key in fields else None
            self.shift(False)
            plain = self.render(link)
            self.shift(True)
            shown.append((plain, self.render(link)))
        self.assertIn(("  Boss", "+3.0"), shown[0][1])
        self.assertEqual(shown[0], shown[1])

    def test_survival_line_under_each_pull_size(self):
        scores = self.cache["items"][variant(self.link)]["scores"]
        scores[1]["survival"] = -2.04
        self.shift(False)
        # Without Shift: one survival line under the verdict.
        lines = self.render()
        at = lines.index(("Compared with Sacrificial Sword or Twilight Barrier", None))
        self.assertEqual(lines[at + 1:], [("  Survival", "-2.0"), (HINT, None)])
        scores[2]["survival"] = 3.0
        self.assertIn(("  Survival", "-2.0 to +3.0"), self.render())
        scores[2]["survival"] = None
        self.shift(True)
        lines = self.render()
        at = lines.index(BOSS)
        self.assertEqual(lines[at + 1], ("    Survival", "-2.0"))
        self.assertEqual(lines[at + 3][0], "  Pack")           # no survival part: no line
        self.shift(False)
        # An estimate takes the survival weights and the worn item's own survival value.
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Uncached belt", link, 2, 45, 40, "Armor", "Mail", 1, "INVTYPE_WAIST"
            end
            C_Item.GetItemStats = function() return { ITEM_MOD_STAMINA_SHORT = 12, ITEM_MOD_INTELLECT_SHORT = 10 } end
        """)
        self.cache.item_stats.ITEM_MOD_INTELLECT_SHORT = "Intellect"
        for i in (1, 2):
            self.cache.profiles[i].weights.Intellect = 3
            self.cache.profiles[i].survival_weights = self.game.to_lua({"Stamina": 1, "Intellect": 0})
        self.cache["equipped"][6]["scores"] = self.game.to_lua([dict(value=20.0, survival=15.0),
                                                                 dict(value=20.0)])
        lines = self.render("|Hitem:20111|h[Uncached belt]|h")
        self.assertIn(("+22.0  Clear upgrade", None), lines)
        self.assertIn(("  Survival", "-3.0"), lines)
        self.shift(True)
        lines = self.render("|Hitem:20111|h[Uncached belt]|h")
        at = lines.index(("  Boss", "+22.0"))
        self.assertEqual(lines[at + 1], ("    Survival", "-3.0"))
        self.assertEqual(lines[at + 2], ("  Pack", "+22.0"))   # the worn item has no survival value there
        # A worn item's own value shows its survival part unsigned.
        lines = self.worn(6)
        self.assertIn(("  Survival", "15"), lines)
        lines = self.worn(6, shift=True)
        at = lines.index(("  Boss", "20"))
        self.assertEqual(lines[at + 1], ("    Survival", "15.0"))

    def test_lighter_armor_types_carry_a_warning(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_STAMINA_SHORT = 12 } end")
        belt = "|Hitem:20111|h[Uncached belt]|h"
        for sub, text in ((1, "Cloth: meant for casters"), (2, "Leather: meant for rogues and druids"),
                          (3, "Mail: meant for hunters and shamans"), (4, None)):
            self.game.lua.execute("""C_Item.GetItemInfo = function(link)
                return "Uncached belt", link, 2, 45, 40, "Armor", "X", 1, "INVTYPE_WAIST", 0, 0, 4, %d
            end""" % sub)
            lines = [left for left, _ in self.render(belt)]
            label = self.game.G[f"GameTooltipTextLeft{lines.index('+9.0  Clear upgrade') + 1}"]
            green = [round(v, 2) for v in label.GetTextColor(label)[:3]] == [0.51, 0.86, 0.71]
            self.assertEqual(green, text is None)       # another class's armor never gets the color of an upgrade
            if text:
                self.assertEqual(lines[lines.index("LOOT ETIQUETTE") + 1], text)
            else:
                self.assertNotIn("LOOT ETIQUETTE", lines)
        # Mail below level 40 is a paladin's own; a cloak is cloth for everyone; the setting turns it off.
        self.game.setLevel(39)
        self.game.fire("PLAYER_LEVEL_UP", 39)
        self.game.lua.execute("""C_Item.GetItemInfo = function(link)
            return "Uncached belt", link, 2, 45, 30, "Armor", "X", 1, "INVTYPE_WAIST", 0, 0, 4, 3
        end""")
        self.assertNotIn("Mail: meant for hunters and shamans", [left for left, _ in self.render(belt)])
        self.game.lua.execute("""C_Item.GetItemInfo = function(link)
            return "Uncached belt", link, 2, 45, 30, "Armor", "X", 1, "INVTYPE_CLOAK", 0, 0, 4, 1
        end""")
        self.assertNotIn("Cloth: meant for casters", [left for left, _ in self.render(belt)])
        self.game.lua.execute("""C_Item.GetItemInfo = function(link)
            return "Uncached belt", link, 2, 45, 30, "Armor", "X", 1, "INVTYPE_WAIST", 0, 0, 4, 2
        end
        ForeverProtLoggerDB = ForeverProtLoggerDB or {}
        ForeverProtLoggerDB.settings = ForeverProtLoggerDB.settings or {}
        ForeverProtLoggerDB.settings.armor_warning = false""")
        self.assertNotIn("Leather: meant for rogues and druids", [left for left, _ in self.render(belt)])

    def test_loot_etiquette_is_its_own_section(self):
        agreement = ("Follow your group's loot agreement.", None)
        self.shift(False)
        self.assertNotIn(agreement, self.render())
        for getter, grouped, shown in (("GetLootRollItem", False, True), ("GetLootItem", True, True),
                                       ("GetLootItem", False, False), ("GetBagItem", True, False)):
            with self.subTest(getter=getter, grouped=grouped):
                self.game.lua.execute("""GameTooltip.GetPrimaryTooltipInfo = function()
                        return { getterName = "%s", getterArgs = { 1 } } end
                    IsInGroup = function() return %s end""" % (getter, "true" if grouped else "false"))
                lines = self.render()
                self.assertEqual(agreement in lines, shown)
                if shown:       # after the verdict, so neither reads as part of the other
                    self.assertGreater(lines.index(agreement), lines.index(("-0.8 to +1.2  Situational", None)))
                    self.assertEqual(lines[lines.index(agreement) - 1][0], "LOOT ETIQUETTE")

    def test_the_setting_turns_every_tooltip_line_off(self):
        self.game.lua.execute("FPLRotationDB = { settings = { item_tooltips = false } }")
        self.assertEqual(self.render(), [("Native item", None)])
        self.assertEqual(self.worn(16), [("Native item", None)])
        self.game.lua.execute("FPLRotationDB.settings.item_tooltips = nil")
        self.assertGreater(len(self.render()), 1)

    def test_enchants_and_bonus_positions_are_part_of_the_variant(self):
        for link in (self.link.replace("20001:4", "20001:6"), self.link.replace(":2:12719:5255:", ":2:12718:5255:"),
                     self.link.replace(":0:11:2:", ":0:1:2:"),
                     self.link.replace(":28:6326|h", ":28:6327|h")):
            self.assertNotIn(BOSS, self.render(link))

    def test_equipment_changes_keep_scores_with_a_note(self):
        self.assertIn(BOSS, self.render())
        self.game.equip(16, None)
        self.assertIn(BOSS, self.render())
        self.shift(False)
        lines = self.render()
        self.assertTrue(any(left.startswith("Scored ") for left, _ in lines))
        self.assertEqual([left for left, _ in lines].count(HINT), 1)

    def test_scores_show_in_combat_before_the_first_check(self):
        self.game.lua.execute("InCombatLockdown = function() return true end")
        self.game.fire("PLAYER_ENTERING_WORLD")
        lines = self.render()
        self.assertIn(BOSS, lines)
        self.assertFalse(any(left.startswith("Scored ") for left, _ in lines))
        self.game.lua.execute("InCombatLockdown = function() return false end")
        self.assertIn(BOSS, self.render())

    def test_newly_ranked_talent_keeps_scores_with_a_note(self):
        self.assertIn(BOSS, self.render())
        self.game.lua.execute("""
            local cfg = TestTalents.config_id
            for _, id in ipairs(C_Traits.GetTreeNodes(C_Traits.GetConfigInfo(cfg).treeIDs[1])) do
                if not TestTalents.nodes[id] then
                    Mock.setTalentRank(id, 1)
                    break
                end
            end
        """)
        lines = self.render()
        self.assertIn(BOSS, lines)
        self.assertTrue(any(left.startswith("Scored ") for left, _ in lines))

    def test_gear_events_check_gear_only(self):
        self.assertIn(BOSS, self.render())
        self.game.lua.execute("""TestNodeReads = 0
            local get = C_Traits.GetNodeInfo
            C_Traits.GetNodeInfo = function(...) TestNodeReads = TestNodeReads + 1; return get(...) end""")
        # A bag change fires UNIT_INVENTORY_CHANGED: the worn links are checked again, the talents aren't.
        self.game.fire("UNIT_INVENTORY_CHANGED", "player")
        self.game.advance(0.1)
        self.assertIn(BOSS, self.render())
        self.assertEqual(self.game.G.TestNodeReads, 0)
        self.game.fire("TRAIT_CONFIG_UPDATED", 1)
        self.game.advance(0.1)
        self.assertIn(BOSS, self.render())
        self.assertGreater(self.game.G.TestNodeReads, 0)
        # Staged talent changes with no event: the check can't tell, so the scores show without a note.
        self.game.lua.execute("Mock.stagedTalents = true")
        self.game.fire("UNIT_INVENTORY_CHANGED", "player")
        self.game.advance(0.1)
        lines = self.render()
        self.assertIn(BOSS, lines)
        self.assertFalse(any(left.startswith("Scored ") for left, _ in lines))

    def test_level_and_character_mismatch(self):
        self.cache["character_guid"] = "Player-1-2"
        self.assertNotIn(BOSS, self.render())
        self.cache["character_guid"] = self.game.G.UnitGUID("player")
        self.game.setLevel(59)
        self.game.fire("PLAYER_LEVEL_UP", 59)
        lines = self.render()
        self.assertIn(BOSS, lines)                       # a level up keeps the scores, with a note
        self.assertTrue(any(left.startswith("Scored ") for left, _ in lines))

    def test_unseen_item_keeps_known_stats_and_shows_omissions(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("""
            C_Item.GetItemStats = function()
                return { ITEM_MOD_STAMINA_SHORT=12, ITEM_MOD_HIT_RATING_SHORT=15, UNKNOWN=4 }
            end
        """)
        self.cache.ratings = self.game.to_lua(dict(ITEM_MOD_HIT_RATING_SHORT=dict(stat="Hit (1%)", per=10)))
        for i in (1, 2):
            self.cache.profiles[i].weights["Hit (1%)"] = 4
        link = "|Hitem:20111|h[Vendor belt]|h"
        texts = ["Vendor belt", "Use: Grow wings.", "(2) Set: More armor"]
        lines = self.render(link, texts=texts)
        self.assertIn(("  Boss", "+15.0"), lines)
        self.assertIn(("Not counted: Use: Grow wings. (no matching effect rule)", None), lines)
        self.shift(True)
        lines = self.render(link, texts=texts + ["Equip: Improves your chance to hit by 2%."])
        self.assertIn(("  Boss", "+17.0"), lines)
        self.assertIn(("Not counted: UNKNOWN 4 (unknown stat mapping)", None), lines)
        self.assertIn(("Not counted: candidate set bonuses (requires a full set comparison)", None), lines)

    def test_permanent_mana_regeneration_is_not_counted_twice(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.cache.item_stats.ITEM_MOD_MANA_REGENERATION_SHORT = "MP5"
        for i in (1, 2):
            self.cache.profiles[i].weights["MP5"] = 2
        link = "|Hitem:20111|h[Vendor belt]|h"
        base = float(dict(self.render(link, texts=["Vendor belt"]))["  Boss"])
        for mana, token in (("Mana", False), ("Mana", True), ("mana", True)):
            if token:
                self.game.lua.execute("""
                    C_Item.GetItemStats = function()
                        return { ITEM_MOD_STAMINA_SHORT=12, ITEM_MOD_MANA_REGENERATION_SHORT=6 }
                    end
                """)
            effect = f"Equip: Restores 6 {mana} per 5 sec."
            lines = self.render(link, texts=["Vendor belt", effect])
            self.assertFalse(any(t.startswith("Not counted: " + effect) for t, _ in lines))
            self.assertEqual(float(dict(lines)["  Boss"]), base + 12)

    def test_healing_and_damage_line_counts_spell_power_and_names_the_extra_healing(self):
        """Dragon's Eye (10829): "Increases healing done by up to 13 and damage done by up to 4". The 4 is spell
        power; the other 9 raise only heals you cast, which no scored pull casts on yourself."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("""
            C_Item.GetItemStats = function()
                return { ITEM_MOD_SPELL_HEALING_DONE_SHORT=13, ITEM_MOD_SPELL_DAMAGE_DONE_SHORT=4 }
            end
        """)
        self.cache.item_stats.ITEM_MOD_SPELL_DAMAGE_DONE_SHORT = "Spell power"
        for i in (1, 2):
            self.cache.profiles[i].weights["Spell power"] = 0.5
        link = "|Hitem:10829|h[Dragon's Eye]|h"
        effect = ("Equip: Increases healing done by up to 13 and damage done by up to 4 for all magical spells and "
                  "effects.")
        self.shift(True)
        lines = self.render(link, texts=["Dragon's Eye", effect])
        self.assertFalse(any(t.startswith("Not counted") for t, _ in lines), lines)
        self.assertIn(("No fight value: +9 healing beyond spell power (the scored pulls cast no heals on yourself)",
                       None), lines)
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 4 * 0.5 - 3)

    def test_conditional_healing_and_damage_lines_in_and_out_of_their_biome(self):
        """Girdle of Living Granite (278268): 13 spell power listed, 6 more in Mountainous areas. Black Horn
        Necklace (279863): 4 spell power, doubled in Strongholds and Cities (the line has no "areas")."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.cache.item_stats.ITEM_MOD_SPELL_DAMAGE_DONE_SHORT = "Spell power"
        for i in (1, 2):
            self.cache.profiles[i].weights["Spell power"] = 0.5
        link = "|Hitem:20111|h[Vendor belt]|h"
        granite = ("Equip: Increases healing done by up to 18 and damage done by up to 6 for all magical spells and "
                   "effects while in Mountainous areas.")
        horn = ("Equip: Increases healing done by up to 11 and damage done by up to 4 for all magical spells and "
                "effects. This effect is doubled in Strongholds and Cities.")
        cases = (("Maraudon", ["marsh and swamp"], 13 * 0.5 - 3, 4 * 0.5 - 3),
                 ("Elsewhere", ["mountainous", "stronghold or city"], 19 * 0.5 - 3, 8 * 0.5 - 3))
        for zone, biomes, girdle, necklace in cases:
            for listed, line, expected in ((13, granite, girdle), (4, horn, necklace)):
                with self.subTest(zone=zone, listed=listed):
                    self.cache.zone = zone
                    self.cache.biomes = self.game.to_lua(biomes)
                    self.game.lua.execute(
                        "C_Item.GetItemStats = function() return { ITEM_MOD_SPELL_DAMAGE_DONE_SHORT=%d } end" % listed)
                    lines = self.render(link, texts=["Vendor belt", line])
                    self.assertAlmostEqual(float(dict(lines)["  Boss"]), expected)
                    self.assertFalse(any(t.startswith("Not counted") for t, _ in lines))

    def test_biome_sentence_before_a_cooldown_names_only_the_biome(self):
        """Mark of Tyranny (13966): "... This effect is doubled in Strongholds and Cities. (5 Min Cooldown)". The
        cooldown is not part of the biome's name, so no "Base value only" note names it."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        uses = ("Use: Increases maximum health by 620 for 15 sec.",          # Mark of Tyranny
                "Use: Increases your Block chance by 8% for 15 sec.",        # Defender's Grip Stabilizer (272440)
                "Use: Increases your chance to Dodge by 3% for 20 sec.")     # Toy Soldier (274386)
        for use in uses:
            line = use + " This effect is doubled in Strongholds and Cities. (5 Min Cooldown)"
            for zone, biomes in (("Scarlet Monastery", ["stronghold or city"]), ("Maraudon", ["marsh and swamp"])):
                with self.subTest(use=use, zone=zone):
                    self.cache.zone = zone
                    self.cache.biomes = self.game.to_lua(biomes)
                    lines = self.render("|Hitem:13966|h[Trinket]|h", texts=["Trinket", line])
                    self.assertFalse(any("Cooldown) areas" in t for t, _ in lines), lines)

    def test_a_use_line_with_a_cooldown_counts_as_the_client_hands_it_over(self):
        """Golden Banana (270226) read "Not counted ... (no matching effect rule)" in game, 24 December 2026, with its
        value in the table: tooltip data holds "(5 |4Min:Min; Cooldown)" and only the drawn line reads "(5 Min
        Cooldown)" (docs/findings.md)."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        banana = ("Use: Increases all attributes by 16 for 15 sec. Effect and duration are doubled in Forest and "
                  "Grassland areas. (5 Min Cooldown)")
        raw = banana.replace("5 Min", "5 |4Min:Min;")
        for i in (1, 2):
            self.cache.profiles[i].line_values = self.game.to_lua({banana: 4.5})
            self.effect_profile(i)
        link = "|Hitem:20111|h[Vendor belt]|h"
        lines = self.render(link, texts=["Vendor belt", raw])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 4.5 - 3)
        self.assertFalse(any((left or "").startswith("Not counted") for left, _ in lines), lines)
        # The same words in a line the table has no value for.
        self.cache.profiles[1].weights = self.game.to_lua({"Stamina": 1, "Strength": 1})
        lines = self.render(link, texts=["Vendor belt", "Use: Increases all attributes by 900 for 20 sec. (1 |4Hr:Hrs; "
                                                        "Cooldown)"])
        self.assertAlmostEqual(float(dict(lines)["  Boss"].split()[0]), 2 * 900 * 80 / 3600 * 20 / 40 - 3, places=1)
        # An absorb is not damage dealt, and a heal over time is not its first tick.
        for text in ("Use: Absorbs 442 to 538 physical damage.  Lasts 15 sec. (3 |4Min:Min; Cooldown)",
                     "Use: Restores 50 health every 3 sec for 30 sec. (30 |4Min:Min; Cooldown)"):
            lines = self.render(link, texts=["Vendor belt", text])
            self.assertTrue(any((left or "").startswith("Not counted: Use:") for left, _ in lines), lines)
        # A line this file reads itself: a use whose cooldown was not read counted as never used.
        use = "Use: Increases Stamina by 900 for 20 sec. "
        for tail, uses in (("(1 |4Hr:Hrs; Cooldown)", 80 / 3600), ("(2 |4Hr:Hrs; Cooldown)", 80 / 7200)):
            lines = self.render(link, texts=["Vendor belt", use + tail])
            self.assertAlmostEqual(float(dict(lines)["  Boss"].split()[0]), 900 * uses * 20 / 40 - 3, places=1)

    def test_biome_bonus_counts_in_the_tables_zone(self):
        """Jewel of the Guard Captain: +8 spell power, tripled in Forest and Grassland (Wowhead Forever biomes
        guide)."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_SPELL_POWER_SHORT=8 } end")
        self.cache.item_stats.ITEM_MOD_SPELL_POWER_SHORT = "Spell power"
        for i in (1, 2):
            self.cache.profiles[i].weights["Spell power"] = 0.5
        link = "|Hitem:20111|h[Vendor belt]|h"
        effect = ("Equip: Increases damage and healing done by magical spells and effects by up to 8. "
                  "This effect is tripled in Forest and Grassland areas.")
        self.cache.zone = "Maraudon"
        self.cache.biomes = self.game.to_lua(["marsh and swamp", "haunted", "cavernous or underground"])
        lines = self.render(link, texts=["Vendor belt", effect])
        self.assertFalse(any(t.startswith("Not counted: " + effect) for t, _ in lines))
        self.assertIn(("Base value only: tripled in Forest and Grassland areas, not Maraudon", None), lines)
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 8 * 0.5 - 3)
        self.cache.zone = "Dire Maul"
        self.cache.biomes = self.game.to_lua(["forest and grassland", "haunted", "stronghold or city"])
        lines = self.render(link, texts=["Vendor belt", effect])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 24 * 0.5 - 3)
        # "Only in" a biome: nothing outside it, even when the stat token reports the amount.
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_MANA_REGENERATION_SHORT=4 } end")
        self.cache.item_stats.ITEM_MOD_MANA_REGENERATION_SHORT = "MP5"
        for i in (1, 2):
            self.cache.profiles[i].weights["MP5"] = 2
        only = "Equip: Restores 4 Mana per 5 sec in Forest and Grassland areas."
        self.assertAlmostEqual(float(dict(self.render(link, texts=["Vendor belt", only]))["  Boss"]), 8 - 3)
        self.cache.zone = "Maraudon"
        self.cache.biomes = self.game.to_lua(["marsh and swamp"])
        lines = self.render(link, texts=["Vendor belt", only])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), -3)
        self.assertIn(("Only in Forest and Grassland areas, not Maraudon", None), lines)

    def test_lines_the_pc_reads_are_never_shown_as_not_counted(self):
        """Every candidate-list line model/line_values.py values counts through the profile's line_values, at that
        value, whether or not this file can read the line itself."""
        import checkout_paths  # noqa: F401
        from model import line_values
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        keys = [key for key, _ in line_values.known_lines()]
        for i in (1, 2):
            self.cache.profiles[i].line_values = self.game.to_lua({k: 2.5 for k in keys})
        link = "|Hitem:20111|h[Vendor belt]|h"
        for key in keys:
            lines = self.render(link, texts=["Vendor belt", key])
            self.assertFalse(any(t.startswith("Not counted: " + key) for t, _ in lines))
        lines = self.render(link, texts=["Vendor belt", "Equip: +18 Attack Power against Beasts."])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 2.5 - 3)

    def test_a_line_with_no_fight_value_shows_its_reason(self):
        """A line the PC gives no fight value (line_values.line_reasons) is named with the reason, not as not
        counted."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        charm = "Equip: Reduces the hit chance of Charm effects against you by 10%."
        self.cache.line_reasons = self.game.to_lua({charm: "charm resistance (charms on you are not modeled)"})
        link = "|Hitem:20111|h[Vendor belt]|h"
        lines = self.render(link, texts=["Vendor belt", charm])
        self.assertIn(("No fight value: Reduces the hit chance of Charm effects against you by 10%. (charm resistance "
                       "(charms on you are not modeled))", None), lines)
        self.assertFalse(any(t.startswith("Not counted: " + charm) for t, _ in lines))

    def test_folded_stat_lines_replace_the_stat_token(self):
        """Lines whose amount the game also gives as a stat token are read by the estimate itself, so the token and
        the line don't both count."""
        self.plain_belt("ITEM_MOD_SPELL_POWER_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_SPELL_POWER_SHORT=21 } end")
        for i in (1, 2):
            self.cache.profiles[i].weights["Spell power"] = 1
        link = "|Hitem:20111|h[Vendor belt]|h"
        line = "Equip: Increases damage and healing done by up to 21 for all magical spells and effects."
        once = self.render(link, texts=["Vendor belt", line])
        self.assertFalse(any(t.startswith("Not counted: " + line) for t, _ in once))
        self.assertAlmostEqual(float(dict(once)["  Boss"]), 21 - 3)        # 21 Spell power once, less the worn belt

    def effect_profile(self, i, **rates):
        base = dict(hits=1.0, spells=0.2, attacks=1.2, struck=1.0, blocks=0.3, weapon_speed=2.0, t_pull=40,
                    interval=80, n_mobs=1)
        self.cache.profiles[i].effect_rates = self.game.to_lua(dict(base, **rates))
        self.cache.profiles[i].effect_weights = self.game.to_lua({
            "Item physical damage per s": 0.5, "Item Holy damage per s": 0.6, "Item magic damage per s": 0.5,
            "Use healing per s": 0.8, "Proc healing per s": 0.8, "Extra attack chance": 40})
        self.cache.effect_defaults = self.game.to_lua(dict(hit_ppm=1.0, struck_chance=0.05, spell_chance=0.1,
                                                           attack_chance=0.05, block_chance=1.0,
                                                           heal_efficiency=0.6, buff_seconds=30))

    def test_chance_on_hit_mana_counts_at_the_assumed_rate(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("""
            C_Item.GetItemStats = function() return { ITEM_MOD_STAMINA_SHORT=12 } end
        """)
        for i in (1, 2):
            self.cache.profiles[i].weights["MP5"] = 2
        link = "|Hitem:20111|h[Vendor belt]|h"
        lines = self.render(link, texts=["Vendor belt", "Chance on hit to restore 24 mana."])
        base = dict(lines)["  Boss"]          # a table without effect rates counts the proc as nothing
        self.assertIn(("Not counted: mana for Boss (no recorded effect rates)", None), lines)
        self.effect_profile(1)
        lines = self.render(link, texts=["Vendor belt", "Chance on hit to restore 24 mana."])
        self.assertIn(("Assumed proc rate: restore 24 mana.", None), lines)
        # 1 landed hit a second at 1 proc a minute of 2.0 s swings: 1/30 procs a second; 24 x 5 / 30 = 4 MP5 x 2
        self.assertAlmostEqual(float(dict(lines)["  Boss"]) - float(base), 8.0, places=1)

    def test_struck_proc_counts_at_its_uptime(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        link = "|Hitem:17774|h[Mark]|h"
        effect = "Equip: Has a 2% chance when struck in combat of increasing all stats by 21 for 1 min."
        self.cache.profiles[1].weights["Agility"] = 0.5
        self.effect_profile(1, struck=1.0, interval=40)
        self.cache.struck_cooldowns = self.game.to_lua({17774: 120})
        lines = self.render(link, texts=["Mark", effect])
        self.assertFalse(any(t.startswith("Not counted: " + effect) for t, _ in lines))
        # 1 landed swing a second x 2% = 0.02 procs a second, 0.02 / (1 + 0.02 x 120) with the cooldown;
        # up 60 x that of combat. 21 x uptime Stamina and Agility (weights 1 and 0.5), less the worn belt's 3.
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 21 * 1.2 / 3.4 * 1.5 - 3, places=1)
        # With the table's share of swings that do damage, the others roll nothing: 0.0156 procs a second.
        self.cache.effect_defaults.struck_hurts = 0.78
        lines = self.render(link, texts=["Mark", effect])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 21 * 0.936 / 2.872 * 1.5 - 3, places=1)
        # The buff and its cooldown run on between pulls, as the PC counts it.
        self.effect_profile(1, struck=1.0)
        lines = self.render(link, texts=["Mark", effect])
        up = item_effects.uptime(dict(kind="stats", trigger="struck", chance=0.02, seconds=60, cooldown_s=120),
                                 dict(struck=1.0, hits=1.0, spells=0.2, attacks=1.2, blocks=0.3, weapon_speed=2.0,
                                      t_pull=40, interval=80, defaults=dict(struck_hurts=1.0)))
        self.assertLess(up, 0.34)      # 0.353 if one pull never ended
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 21 * up * 1.5 - 3, places=1)
        # Pack has no rates in this table: the proc counts as nothing, and the row still shows.
        self.assertEqual(dict(lines)["  Pack"], "-3.0")

    def test_resistances_and_fear_immunity_use_counts(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        link = "|Hitem:10418|h[Glimmering Mithril Insignia]|h"
        effect = ("Use: Increases all Resistances by 10 and grants Immunity to Fear for 30 sec. "
                  "(10 Min Cooldown)")
        self.cache.profiles[1].weights["Fire resistance"] = 0.4
        self.effect_profile(1, feared_s=2.0, fear_pulls=0.05)
        self.cache.profiles[1].effect_weights["Threat (%)"] = 3.0
        self.cache.effect_defaults.fear_lost_share = 0.78
        lines = self.render(link, texts=["Glimmering Mithril Insignia", effect])
        self.assertFalse(any(t.startswith("Not counted: " + effect) for t, _ in lines))
        # One use per 600 s; the run's fear pulls are 5%, so a use is ready on min(1, 80 / 30) of them. Fire
        # resistance 10 up min(1, 80/600) x 30/40 of the time at 0.4; fear: 100 x 0.78 x 2.0 x 30/40 / 40 Threat (%)
        # at 3.0. Less the worn belt's 3 Stamina.
        resist = 10 * (80 / 600) * 30 / 40 * 0.4
        fear = 100 * 0.78 * 2.0 * 30 / 40 / 40 * 3.0
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), resist + fear - 3, places=1)
        # With the cutoff and boss flag (10 min >= 5 min): ready on a boss profile, nothing on trash.
        self.effect_profile(1, feared_s=2.0, fear_pulls=0.05, boss=1)
        self.cache.effect_defaults.long_use_s = 300
        self.cache.effect_defaults.fear_lost_share = 0.78
        self.cache.profiles[1].effect_weights["Threat (%)"] = 3.0
        lines = self.render(link, texts=["Glimmering Mithril Insignia", effect])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 10 * 30 / 40 * 0.4 + fear - 3, places=1)
        self.effect_profile(1, feared_s=2.0, fear_pulls=0.05, boss=0)
        self.cache.effect_defaults.long_use_s = 300
        self.cache.effect_defaults.fear_lost_share = 0.78
        self.cache.profiles[1].effect_weights["Threat (%)"] = 3.0
        lines = self.render(link, texts=["Glimmering Mithril Insignia", effect])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), -3, places=1)
        # A boss table without the Threat (%) weight names the effect as not counted for that profile.
        self.effect_profile(1, feared_s=2.0, fear_pulls=0.05, boss=1)
        self.cache.effect_defaults.long_use_s = 300
        self.cache.effect_defaults.fear_lost_share = 0.78
        self.shift(True)
        self.assertIn(("Not counted: stats for Boss (no fear threat weight)", None),
                      self.render(link, texts=["Glimmering Mithril Insignia", effect]))

    def test_long_cooldowns_follow_the_whole_run_rule(self):
        # With the table's use_policy (item_effects.addon_use_policy), a 10 min Stamina use is a defensive use: on a
        # 5+ pack profile it is used on item_effects.policy_uses(600, "defensive", "5+") of the pulls, on a single
        # attacker on none, as in Python.
        from model import item_effects as ie
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        link = "|Hitem:20201|h[Stout charm]|h"
        effect = "Use: Increases Stamina by 40 for 20 sec. (10 Min Cooldown)"
        for n_mobs, band in ((6, "5+"), (1, "1"), (3, "2-4")):
            self.effect_profile(1, boss=0, n_mobs=n_mobs)
            self.cache.effect_defaults.long_use_s = 300
            self.cache.effect_defaults.use_policy = self.game.to_lua(ie.addon_use_policy())
            lines = self.render(link, texts=["Stout charm", effect])
            uses = ie.policy_uses(600, "defensive", band)
            self.assertAlmostEqual(float(dict(lines)["  Boss"]), 40 * uses * 20 / 40 - 3, places=1, msg=band)
        # The profile's band, when the table gives it, wins over its mean attacker count (5+ with n_mobs 4).
        self.effect_profile(1, boss=0, n_mobs=4, use_band="5+")
        self.cache.effect_defaults.long_use_s = 300
        self.cache.effect_defaults.use_policy = self.game.to_lua(ie.addon_use_policy())
        lines = self.render(link, texts=["Stout charm", effect])
        uses = ie.policy_uses(600, "defensive", "5+")
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 40 * uses * 20 / 40 - 3, places=1)
        # A damage use on a boss profile follows the target row.
        self.effect_profile(1, boss=1)
        self.cache.effect_defaults.long_use_s = 300
        self.cache.effect_defaults.use_policy = self.game.to_lua(ie.addon_use_policy())
        lines = self.render(link, texts=["Stout charm", "Use: Deals 300 Fire damage. (15 Min Cooldown)"])
        uses = ie.policy_uses(900, "target", "boss")
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 300 * uses / 40 * 0.5 - 3, places=1)
        # A damage use on several enemies follows the area row, as item_effects.use_kind does (targets > 1).
        area = ("Use: Flick the lighter, dealing 3000 Fire damage to all enemies in a cone in front of you. "
                "(10 Min Cooldown)")
        python_effect = ie.parse(area)[0]
        self.assertEqual(ie.use_kind(python_effect), "area")
        lines = self.render(link, texts=["Stout charm", area])
        uses = ie.policy_uses(600, "area", "boss")
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 3000 * uses / 40 * 0.5 - 3, places=1)

    def test_damage_heal_and_use_effects_count_through_the_channels(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        self.effect_profile(1)
        link = "|Hitem:20200|h[Proc sword]|h"
        lines = self.render(link, texts=["Proc sword", "Chance on hit: Deal 112 Fire damage."])
        # 1/30 procs a second x 112 = 3.73 magic damage a second x 0.5
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 112 / 30 * 0.5 - 3, places=1)
        lines = self.render(link, texts=["Proc sword", "Equip: Chance on block to heal yourself for 40."])
        # The measured weight already includes overhealing.
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 0.3 * 40 * 0.8 - 3, places=1)
        self.cache.profiles[1].effect_weights["Proc healing per s"] = None
        lines = self.render(link, texts=["Proc sword", "Equip: Chance on block to heal yourself for 40."])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 0.3 * 40 * 0.8 * 0.6 - 3, places=1)
        lines = self.render(link, texts=["Proc sword", "Use: Increases Stamina by 40 for 20 sec. (2 Min Cooldown)"])
        # used in 80/120 of pulls, up 20 of 40 s
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 40 * (80 / 120) * 0.5 - 3, places=1)
        self.assertFalse(any((left or "").startswith("Assumed proc rate") for left, _ in lines))
        # a known Forever rate for the item replaces the default: 3 procs a minute at 2.0 s
        self.cache.proc_rates = self.game.to_lua({20200: dict(ppm=3, sd=0.05)})
        lines = self.render(link, texts=["Proc sword", "Chance on hit: Deal 112 Fire damage."])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 112 * 0.1 * 0.5 - 3, places=1)
        self.assertFalse(any((left or "").startswith("Assumed proc rate") for left, _ in lines))

    def test_health_per_five_seconds_counts_as_steady_healing(self):
        """The line is on items in Chris's saves ("Equip: Restores 12 Health per 5 sec."). The table prices such an item
        by its healing a second, and the estimate has to say the same."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        self.effect_profile(1)
        self.cache.profiles[1].effect_weights["Use healing per s"] = 3
        lines = self.render("|Hitem:20200|h[Healing belt]|h",
                            texts=["Healing belt", "Equip: Restores 12 Health per 5 sec."])
        self.assertAlmostEqual(float(dict(lines)["  Boss"]), 12 / 5 * 3 - 3, places=1)
        self.assertFalse(any((left or "").startswith("Assumed proc rate") for left, _ in lines))

    def test_an_effects_expected_error_widens_the_margin(self):
        """Mindtap Talisman showed "clear upgrade" at 25 +-7 where the PC's own margin is +-37: the errors of the
        weights behind its line, and of the stats an effect gives, were left out."""
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        known = "Equip: +18 Attack Power against Beasts."
        self.cache.line_index = self.game.to_lua({known: 2})
        self.cache.profiles[1].line_values = self.game.to_lua({known: 23.0})
        for i in (1, 2):
            self.cache.profiles[i].weight_errors = self.game.to_lua({"Stamina": 0.1})
        link = "|Hitem:20111|h[Vendor belt]|h"
        self.assertIn(("  Boss", "+20.0"), self.render(link, texts=["Vendor belt", known]))
        self.cache.profiles[1].line_errors = self.game.to_lua([5.0, 30.0])
        self.assertIn(("  Boss", "+20.0 (uncertain)"), self.render(link, texts=["Vendor belt", known]))
        # A line this file reads itself takes the error of the channel it is priced with.
        self.effect_profile(1)
        regen = "Equip: Restores 50 Health per 5 sec."
        self.cache.profiles[1].effect_weights["Use healing per s"] = 1
        self.assertIn(("  Boss", "+7.0"), self.render(link, texts=["Vendor belt", regen]))
        self.cache.profiles[1].weight_errors["Use healing per s"] = 1
        self.assertIn(("  Boss", "+7.0 (uncertain)"), self.render(link, texts=["Vendor belt", regen]))

    def test_two_hands_and_higher_level(self):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Hammer", link, 2, 60, 59, "Weapon", "Mace", 1, "INVTYPE_2HWEAPON"
            end
            C_Item.GetItemStats = function() return {ITEM_MOD_STAMINA_SHORT=12} end
        """)
        for slot in (16, 17):
            self.cache.equipped[slot].stats = self.game.to_lua(dict(Stamina=3))
        self.shift(True)
        lines = self.render("|Hitem:20112|h[Hammer]|h")
        self.assertIn(("Compared with both hand items", None), lines)
        self.assertIn(("  Boss", "+6.0"), lines)
        self.assertIn(("Requires level 59", None), lines)
        self.assertTrue(any("weapon damage" in t for t, _ in lines))

    def test_unseen_effect_requires_matching_text(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return {} end")
        self.cache.previews = self.game.to_lua({273840: dict(text="Equip: Test", scores=[dict(slot=6, delta=5)])})
        link = "|Hitem:273840|h[Eye]|h"
        self.assertIn(("  Boss", "+5.0"), self.render(link, texts=["Equip: Test"]))
        lines = self.render(link, texts=["Equip: Different effect"])
        self.assertNotIn(("  Boss", "+5.0"), lines)
        self.assertIn(("Not counted: Equip: Different effect (no matching effect rule)", None), lines)

    def test_weapon_damage_and_speed_without_other_stats(self):
        self.game.lua.execute("""
            C_Item.GetItemInfo = function(link)
                return "Sword", link, 2, 40, 38, "Weapon", "Sword", 1, "INVTYPE_WEAPON"
            end
            C_Item.GetItemStats = function() return {ITEM_MOD_DAMAGE_PER_SECOND_SHORT=15} end
        """)
        self.cache.slots.INVTYPE_WEAPON = self.game.to_lua([16])
        self.cache.equipped[16].stats = self.game.to_lua(dict(Stamina=3))
        self.cache.profiles[1].weapon = self.game.to_lua(dict(speed=1.8, dps=13, per_dps=5, per_second=-10))
        lines = self.render("|Hitem:20112|h[Sword]|h", texts=[dict(leftText="20 - 40 Damage", rightText="Speed 2.00")])
        self.assertIn(("  Boss", "+5.0"), lines)
        self.assertNotIn(("  Pack", "+5.0"), lines)
        # The warning about the worn weapon shows only when its table entry leaves something out. The scores stay.
        worn = self.cache.equipped[16]
        warning = ("Not counted: special effects on " + worn.name + " (no replacement score)", None)
        self.assertIn(warning, lines)
        worn.counted = True
        without = self.render("|Hitem:20112|h[Sword]|h",
                              texts=[dict(leftText="20 - 40 Damage", rightText="Speed 2.00")])
        self.assertEqual(without, [line for line in lines if line != warning])

    def test_hit_curve_prices_the_net_change_even_with_a_worn_proxy(self):
        self.plain_belt("HIT")
        self.cache.item_stats.HIT = "Hit (1%)"
        self.game.lua.execute("C_Item.GetItemStats = function() return { HIT=1 } end")
        worn = self.cache.equipped[6]
        worn.stats = self.game.to_lua({"Hit (1%)": 2})
        profile = self.cache.profiles[1]
        profile.weights["Hit (1%)"] = 0
        profile.survival_weights = self.game.to_lua({"Hit (1%)": 0})
        profile.stat_curves = self.game.to_lua({"Hit (1%)": [[-2, -8, -4], [-1, -3, -1], [0, 0, 0]]})
        self.shift(True)
        link = "|Hitem:20111|h[Belt]|h"
        for proxy in (None, {6: dict(delta=-8, survival=-4)}):
            profile.replacements = self.game.to_lua(proxy)
            lines = self.render(link)
            self.assertIn(("  Boss", "-3.0"), lines)
            self.assertIn(("    Survival", "-1.0"), lines)
        self.game.lua.execute("C_Item.GetItemStats = function() return { HIT=3 } end")
        self.assertIn(("  Boss", "0.0"), self.render(link))

    def test_missing_profile_weight_still_prices_the_worn_item(self):
        self.plain_belt("ITEM_MOD_INTELLECT_SHORT")
        self.cache.item_stats.ITEM_MOD_INTELLECT_SHORT = "Intellect"
        lines = self.render("|Hitem:20111|h[Belt]|h")
        self.assertIn(("  Boss", "-3.0"), lines)
        self.assertIn(("Not counted: Intellect (no stat weight)", None), lines)

    def test_missing_saved_line_price_is_not_a_measured_zero(self):
        self.plain_belt("ITEM_MOD_STAMINA_SHORT")
        text = "Use: Grow wings."
        self.cache.profiles[1].line_values = self.game.to_lua({text: 0})
        lines = self.render("|Hitem:20111|h[Belt]|h", texts=["Belt", text])
        self.assertIn(("Not counted: Use: Grow wings. for Pack (no saved effect value)", None), lines)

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
        self.assertIn(("Compared with Girdle of the Steadfast", None), lines)
        self.assertIn(("  Boss", "+9.0"), lines)
        self.assertIn(("Estimate from stats only", None), lines)
        self.shift(False)
        self.assertIn(("Estimate from stats only", None), self.render(belt))
        self.shift(True)
        # Nothing the scores read: the value of taking the worn belt off, with the stat named as not counted.
        self.game.lua.execute("C_Item.GetItemStats = function() return { ITEM_MOD_HIT_RATING_SHORT = 12 } end")
        lines = self.render(belt)
        self.assertIn(("  Boss", "-3.0"), lines)
        self.assertIn(("Not counted: ITEM_MOD_HIT_RATING_SHORT 12 (unknown stat mapping)", None), lines)
        self.assertNotIn((UNSAVED, None), lines)
        # Stats the client hasn't loaded yet: no estimate.
        self.game.lua.execute("C_Item.GetItemStats = function() return nil end")
        self.shift(False)
        lines = self.render(belt)
        self.assertFalse(any(left.startswith("-3.0") for left, _ in lines))
        self.assertIn((UNSAVED, None), lines)
        self.assertIn((HINT, None), lines)                             # the steps wait for Shift
        self.shift(True)
        self.assertIn(("Put it in your bags, type /fpl snapshot and /reload, then rebuild the scores on your PC "
                       "and /reload.", None), self.render(belt))
        self.shift(False)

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
        self.assertIn(("Estimate from stats only", None), lines)
        self.assertIn(("  Boss", "+9.0"), lines)           # Fire resistance weighs 0 in this table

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
        self.plain_belt("ITEM_MOD_HIT_RATING_SHORT")
        self.game.lua.execute("C_Item.GetItemStats = function() return nil end")   # no estimate: stats not loaded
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
        self.assertIn((STALE, None), lines)                          # shown without Shift
        self.assertIn(("Estimate from stats only", None), lines)
        self.shift(True)
        self.assertIn(("Estimate from stats only", None), self.render(belt))
        self.shift(False)

    def test_private_scanner_and_embedded_item_receive_no_lines(self):
        g = self.game.G
        scan = g.CreateFrame("GameTooltip", "FPL_ScanTip", g.UIParent, "GameTooltipTemplate")
        self.assertNotIn((HEADER, None), self.render(tooltip=scan))
        self.game.lua.execute("GameTooltip.GetPrimaryTooltipData = function() return { id = 9000 } end")
        tip = g.GameTooltip
        tip.SetText(tip, "Native item")
        g.FPLTestItemPostCall(tip, self.game.to_lua(dict(id=20001, hyperlink=self.link)))
        self.assertEqual(tip.NumLines(tip), 1)

    def worn(self, slot, shift=False):
        g = self.game.G
        self.shift(shift)
        self.game.lua.execute("""
            GameTooltip.GetPrimaryTooltipInfo = function()
                return { getterName = "GetInventoryItem", getterArgs = { "player", %d } }
            end""" % slot)
        try:
            return self.render(g.GetInventoryItemLink("player", slot))
        finally:
            self.game.lua.execute("GameTooltip.GetPrimaryTooltipInfo = nil")
            self.shift(False)

    def test_equipped_item_shows_best_upgrade_per_profile(self):
        items = self.cache["items"]
        items["item:30001:0:0:0:0:0:0"] = self.game.to_lua(dict(
            name="A Very Long Shield Name Of The Ancients", scores=[dict(delta=0.4, slot=16),
                dict(delta=0.03, slot=16)]))
        self.cache["profiles"][2]["samples"] = 1
        self.cache["zone"] = "Zul'Farrak"
        self.cache["combat_levels"] = self.game.to_lua([47])
        lines = self.worn(16)
        self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        self.assertIn((HEADER, "equipped"), lines)
        self.assertIn(("  Boss", "+1.2 Candidate"), lines)
        self.assertIn(("  Pack (1 pull)", "no upgrade"), lines)
        self.assertIn((HINT, None), lines)
        self.assertIn(("Zul'Farrak, level 47 combat", None), self.worn(16, shift=True))
        # Other slots have no candidates; a candidate for another slot does not count.
        lines = self.worn(6)
        self.assertIn(("  Boss", "no upgrade"), lines)
        self.assertIn(("  Pack (1 pull)", "no upgrade"), lines)
        items[variant(self.link)]["scores"][1]["delta"] = 0.1
        # The lookup is cached per score table; a new table (after /reload) is read again.
        self.game.lua.execute("local t = {} for k, v in pairs(FPLGearScores) do t[k] = v end FPLGearScores = t")
        lines = self.worn(16)
        self.assertIn(("  Boss", "+0.4 A Very Long Shield Nam..."), lines)

    def test_smelting_pants_are_never_the_best_upgrade(self):
        # A table built before the profession rule (model_modes._gear_options) can still score Smelting Pants.
        # The tooltip on the pants shows no score, so the worn legs' best upgrade must not name them either.
        items = self.cache["items"]
        items["item:5199:0:0:0:0:0:0"] = self.game.to_lua(dict(
            name="Smelting Pants", scores=[dict(delta=5.0, slot=7), dict(delta=5.0, slot=7)]))
        items["item:30002:0:0:0:0:0:0"] = self.game.to_lua(dict(
            name="Leggings", scores=[dict(delta=0.5, slot=7), dict(delta=-0.2, slot=7)]))
        for shift in (False, True):
            lines = self.worn(7, shift=shift)
            self.assertNotIn("Smelting Pants", " ".join(str(right) for _, right in lines))
            self.assertIn(("  Boss", "+0.5 Leggings"), lines)
        # With the pants as the only scored legs, the slot has no upgrade. The lookup is cached per table, so
        # replace the table as a /reload would.
        items["item:30002:0:0:0:0:0:0"] = None
        self.game.lua.execute("local t = {} for k, v in pairs(FPLGearScores) do t[k] = v end FPLGearScores = t")
        lines = self.worn(7)
        self.assertNotIn("Smelting Pants", " ".join(str(right) for _, right in lines))
        self.assertIn(("  Boss", "no upgrade"), lines)

    def test_equipped_item_value_layout(self):
        g = self.game.G
        self.cache["profiles"][2]["samples"] = 2
        self.cache["zone"] = "Zul'Farrak"
        self.cache["combat_levels"] = self.game.to_lua([47])
        for slot, scores in ((16, [dict(value=23.46, caveats=["Damage and speed counted against bare hands"],
                                        scenarios=[dict(label="vs beasts (Beastslaying +6)", value=4.47)]),
                                   dict(value=9.84, caveats=["Damage and speed counted against bare hands",
                                                             "Underwater: Swim speed increased by 33%"])]),
                             (6, [dict(value=4.0, caveats=[]), dict(value=-0.2, caveats=[])])):
            self.cache["equipped"][slot]["scores"] = self.game.to_lua(scores)
        lines = self.worn(16)
        self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        at = lines.index((HEADER, "equipped"))
        self.assertEqual(lines[at + 1:at + 5], [("  Item value", "9.8 to 23"),
                                                ("Best upgrade (Boss)", "+1.2 Candidate"), (HINT, None)])
        lines = self.worn(16, shift=True)
        at = lines.index((HEADER, "equipped"))
        self.assertEqual(lines[at + 1:at + 7], [("  Item value", "9.8 to 23"),
                                                ("  Boss", "23"), ("    vs beasts (Beastslaying +6)", "+27.9"),
                                                ("  Pack (2 pulls)", "9.8"), ("Best upgrade", None),
                                                ("  Boss", "+1.2 Candidate")])
        self.assertIn(("Zul'Farrak, level 47 combat", None), lines)
        self.assertEqual([left for left, _ in lines].count("Damage and speed counted against bare hands"), 1)
        self.assertIn(("Underwater: Swim speed increased by 33% (Pack)", None), lines)
        self.assertNotIn(("No scored upgrade in your saved bags", None), lines)
        # No upgrade for the slot: no "Best upgrade" block; with Shift, one grey line says so.
        lines = self.worn(6)
        self.assertIn(("  Item value", "-0.2 to 4.0"), lines)
        self.assertNotIn(("Best upgrade", None), lines)
        self.assertNotIn("no upgrade", [right for _, right in lines])
        self.assertIn(("No scored upgrade in your saved bags", None), self.worn(6, shift=True))
        # A rebuilt tooltip shows the block once; a changed character shows the amber line under the value header.
        self.assertEqual(self.render(g.GetInventoryItemLink("player", 16),
                                     duplicate=True).count((HEADER, "equipped")), 1)
        self.game.equip(17, None)
        lines = self.worn(16)
        self.assertEqual(lines[1:3], [(" ", None), (HEADER, "equipped")])
        self.assertTrue(lines[3][0].startswith("Scored "))

    def enchant_table(self):
        """Enchant values as the PC writes them: the worn shield's Mithril Spike (463), the worn sword's
        Beastslayer (853), the candidate's enchant 4 and a catalogue shield enchant 7663."""
        self.cache["enchants"] = self.game.to_lua({"463": dict(name="Mithril Shield Spike", slot=17, slots=[17]),
                                                   "853": dict(name="Lesser Beastslayer", slot=16),
                                                   "4": dict(name="Crusader", slots=[16]),
                                                   "7663": dict(name="+12 Stamina", slots=[17])})
        for i, (spike, slayer, crusader, stamina) in enumerate(((3.0, 0.5, 4.0, 12.0), (2.0, 0.4, 2.0, 11.0))):
            self.cache["profiles"][i + 1]["enchants"] = self.game.to_lua(
                {"463": dict(value=spike), "853": dict(value=slayer), "4": dict(value=crusader),
                 "7663": dict(value=stamina)})

    def test_enchants_show_beside_the_item_score(self):
        self.enchant_table()
        self.shift(False)
        lines = self.render()
        at = lines.index((HEADER, "FPL"))
        # the rows compare the main hand (Boss) and the shield (Pack): each with the enchant worn there
        self.assertEqual(lines[at + 4:at + 8], [("  Your enchant: Lesser Beastslayer", "0.5"),
                                                ("  Your enchant: Mithril Shield Spike", "2.0"),
                                                ("  Its enchant: Crusader", "+2.0 to +4.0"),
                                                ("  As enchanted", "-0.8 to +4.8")])
        self.shift(True)
        self.assertIn(("Scores compare the items without enchants. An enchant line is its value on its own; enchant"
                       " the new item to keep it.", None), self.render())
        # an unenchanted candidate shows only the worn enchant left out
        plain = self.link.replace("20001:4:", "20001:0:")
        self.cache["items"][variant(plain)] = self.cache["items"][variant(self.link)]
        left = [l for l, _ in self.render(plain)]
        self.assertIn("  Your enchant: Lesser Beastslayer", left)
        self.assertFalse(any(l.startswith("  Its enchant") or l == "  As enchanted" for l in left))

    def test_a_worn_item_shows_its_enchant_and_with_shift_the_others(self):
        self.enchant_table()
        self.cache["equipped"][17]["scores"] = self.game.to_lua([dict(value=40.0), dict(value=30.0)])
        lines = self.worn(17)
        self.assertIn(("  Enchant: Mithril Shield Spike", "2.0 to 3.0"), lines)
        self.assertNotIn(("  +12 Stamina", "+9.0 to +9.0"), lines)
        lines = self.worn(17, shift=True)
        at = lines.index(("Other enchants, change from yours", None))
        self.assertEqual(lines[at + 1], ("  +12 Stamina", "+9.0"))
        self.cache["enchants"] = None       # a table from before enchants were scored apart
        self.assertFalse(any(l.startswith("  Enchant") for l, _ in self.worn(17, shift=True)))

    def test_character_pane_wins_over_a_bag_copy_in_the_table(self):
        g = self.game.G
        # The same ring variant is worn and scored as a bag candidate for the other ring slot.
        worn = g.GetInventoryItemLink("player", 16)
        self.cache["items"][variant(worn)] = self.game.to_lua(dict(name="Copy", scores=[dict(delta=3.0, slot=17)]))
        lines = self.worn(16)
        self.assertIn((HEADER, "equipped"), lines)
        self.assertFalse(any("+3.0" in left for left, _ in lines))
        self.assertIn(("+3.0  Clear upgrade", None), self.render(worn))            # a chat link is the bag copy
        lines = self.worn(16, shift=True)
        self.assertIn(("Values in Stamina equivalents", None), lines)

    def test_equipped_item_without_inventory_info_and_stale_states(self):
        g = self.game.G
        lines = self.render(g.GetInventoryItemLink("player", 16))  # a chat link of the worn item
        self.assertIn((HEADER, "equipped"), lines)
        self.assertIn(("  Boss", "+1.2 Candidate"), lines)
        self.assertEqual(self.render(g.GetInventoryItemLink("player", 16),
                                     duplicate=True).count((HEADER, "equipped")), 1)
        self.game.equip(17, None)
        lines = self.worn(16)
        self.assertEqual(lines[1:3], [(" ", None), (HEADER, "equipped")])
        self.assertTrue(lines[3][0].startswith("Scored "))

    def test_chat_links_comparisons_and_refreshes(self):
        g = self.game.G
        ref = g.CreateFrame("GameTooltip", "ItemRefTooltip", g.UIParent, "GameTooltipTemplate")
        lines = self.render(tooltip=ref, duplicate=True)
        self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        self.assertIn(BOSS, lines)
        # The comparison tooltips beside a hovered item get no lines: the hovered item's rows already
        # compare it with the worn item.
        for name in ("ShoppingTooltip1", "ShoppingTooltip2"):
            shop = g.CreateFrame("GameTooltip", name, g.UIParent, "GameTooltipTemplate")
            self.assertEqual(self.render(g.GetInventoryItemLink("player", 16), tooltip=shop), [("Native item", None)])
            self.assertEqual(self.render(tooltip=shop), [("Native item", None)])
        # A refresh rebuilds the native lines and adds the score once (Shift pressed and released).
        for down in (True, False, True):
            self.shift(down)
            lines = self.render()
            self.assertEqual(sum(left == HEADER for left, _ in lines), 1)
        self.shift(False)

    def test_skips_secret_link(self):
        self.game.lua.execute("""
            GameTooltip:SetText("Native item")
            local old = issecretvalue
            issecretvalue = function(v) return v == "secret link" or old(v) end
            FPLTestItemPostCall(GameTooltip, { hyperlink = "secret link" })
        """)
        self.assertEqual(self.game.G.GameTooltip.NumLines(self.game.G.GameTooltip), 1)
