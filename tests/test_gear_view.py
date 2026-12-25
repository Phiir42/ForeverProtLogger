"""The equipment page (GearView.lua) in the mock client: the swaps read from the PC's set lines, the bag and bank list,
the comparison of one item, and that a closed page does nothing. How the page looks in the game is not covered here."""
import unittest

from harness import Game
from test_encounter_scores import item, measured_items
from test_item_scores import PRELUDE, variant
from test_model_modes import inputs_file, m
from model.encounter_scores import score_profile

BANDS = ("1 attacker", "2-4 attackers", "5+ attackers")
LENS, IDOL, SEAL = "Test Lens", "Test Idol", "Test Seal"
USE = ("Counts on using Test Idol in about 1 in %d of these pulls, on 3 enemies for all 20 s. The use is worth 47.9 "
       "Stamina equivalents")


def lines(total, *rest):
    return [f"{total} Stamina equivalents, survival +1.00 Stamina equivalents, threat -0.2%",
            "Damage +0.0%, ending mana +21", *rest]


class GearView(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=PRELUDE).login()
        self.g.lua.execute("INVTYPE_TRINKET, INVTYPE_HEAD = 'Trinket', 'Head'")
        self.addCleanup(lambda: self.assertEqual(self.g.errors, []))
        self.first = self.equip(13, 91001, IDOL)
        self.second = self.equip(14, 91002, SEAL)
        self.lens = self.bag(2, 3, 91003, LENS)
        g = self.g.G
        worn = {}
        for slot in range(1, 19):
            link = g.GetInventoryItemLink("player", slot)
            if link and slot != 4:
                worn[slot] = dict(key=variant(link), name=g.C_Item.GetItemInfo(link)[0], simple=False)
        # The lens replaces the seal on two pull sizes and the idol on the third.
        self.sets = {BANDS[0]: lines("+4.00", f"trinket 13: {IDOL} -> {LENS} (bags 2, slot 3)", USE % 5),
                     BANDS[1]: lines("+8.91", f"trinket 14: {SEAL} -> {LENS} (bags 2, slot 3)", USE % 5),
                     BANDS[2]: lines("+2.50", f"trinket 14: {SEAL} -> {LENS} (bags 2, slot 3)", USE % 8)}
        rows = [dict(delta=4.0, slot=13, margin=1.0), dict(delta=8.91, slot=14, margin=1.0),
                dict(delta=2.5, slot=14, margin=1.0)]
        self.table = dict(
            schema=1, character_guid=g.UnitGUID("player"), level=g.UnitLevel("player"), zone="Test Caverns",
            snapshot_id=7, equipped=worn, items={self.lens: dict(name=LENS, scores=rows)},
            slots={"INVTYPE_TRINKET": [13, 14], "INVTYPE_HEAD": [1]},
            verdicts={self.lens: dict(name=LENS, verdict="Wear", why="replaces Test Seal", where="bags")})
        self.load()

    def load(self, sets=None, **change):
        """The score table with these sets as every goal's best but Threat's, which keeps the worn gear."""
        profiles = [dict(label=label, samples=3, weights={"Stamina": 1}, gear=dict(tested=5, exact=True, excluded=0, objectives={
            "balanced": dict(lines=text), "threat": dict(lines=["Keep equipped gear."])}))
            for label, text in (sets or self.sets).items()]
        self.g.G.FPLGearScores = self.g.to_lua({**self.table, "profiles": profiles, **change})

    def equip(self, slot, item_id, name):
        self.g.lua.execute(f"""Mock.equip({slot}, {{ id = {item_id}, name = "{name}", q = 3, ilvl = 50, req = 40,
            loc = "INVTYPE_TRINKET", classID = 4, subID = 0 }})""")
        return variant(self.g.G.GetInventoryItemLink("player", slot))

    def bag(self, bag, slot, item_id, name, loc="INVTYPE_TRINKET", quality=3):
        self.g.lua.execute(f"""Mock.setBagItem({bag}, {slot}, {{ id = {item_id}, name = "{name}", q = {quality}, ilvl = 50,
            req = 40, loc = "{loc}", classID = 4, subID = 0 }})""")
        return variant(self.g.G.C_Container.GetContainerItemLink(bag, slot))

    def wear_lens(self):
        """The swap for the seal is made. The mock's worn links carry a context that its bag links lack, so the table's key
        for the lens changes with it; in the client the item keeps one link."""
        self.g.lua.execute("Mock.setBagItem(2, 3, nil)")
        key = self.equip(14, 91003, LENS)
        self.table["items"] = {key: self.table["items"][self.lens]}
        self.table["verdicts"] = {}
        self.load()
        self.g.advance(.1)

    def swaps(self, goal=None):
        got = self.g.ns.gear.swaps(goal)
        if isinstance(got, tuple):
            return got
        return [got[i] for i in range(1, len(got) + 1)]

    def inventory(self):
        got = self.g.ns.gear.inventory()
        return {got[i].name: got[i] for i in range(1, len(got) + 1)}

    def page(self, arg=None):
        self.assertTrue(self.g.ns.ui.open("gear", arg))
        return self.g.ns.gearPage.frame

    def text(self, fs):
        return fs.GetText(fs)

    def test_sets_that_share_a_swap_make_one_entry(self):
        both, one = self.swaps()
        self.assertEqual((both.slot, both["from"].name, both.to.name, both.to.where), (14, SEAL, LENS, "Bag 2"))
        self.assertEqual(list(both.pulls.values()), list(BANDS[1:]))
        self.assertEqual((both.gain, both.gainHigh, both.uncertain), (2.5, 8.91, False))
        self.assertEqual(both.to.link, self.g.G.C_Container.GetContainerItemLink(2, 3))
        self.assertEqual(both["from"].link, self.g.G.GetInventoryItemLink("player", 14))
        self.assertEqual((one.slot, one["from"].name, one.gain), (13, IDOL, 4.0))
        self.assertEqual(self.g.ns.gear.pullNames(both.pulls), "2-4 mobs and 5+ mobs")

    def test_the_pcs_own_set_lines_are_read(self):
        # The lines come from model/gear_sets.py, so a change of their wording fails here.
        data = measured_items(inputs_file())
        data["items"]["slots"]["INVTYPE_TRINKET"] = [13, 14]
        data["items"]["bags"] = [dict(item("Stone (old)", "INVTYPE_TRINKET", item_id=10, Stamina=13), bag=2, bag_slot=3)]
        plan = score_profile(m, data, {}, [(.8, 16)], sets_only=True)
        written = plan["objectives"]["balanced"]["lines"]
        self.load({"Pack": written})
        swap, = self.swaps()
        self.assertEqual((swap.to.name, swap["from"].name), ("Stone (old)", None))
        self.assertEqual(swap.gain, 13.0)
        self.assertEqual((swap.to.bag, swap.to.place), (2, 3))
        self.assertEqual(list(self.g.ns.gear.notes("balanced").values()), [])     # totals are not notes

    def test_a_gain_within_the_error_or_a_changed_slot_is_uncertain(self):
        for row in self.table["items"][self.lens]["scores"]:
            row["margin"] = 20.0
        self.load()
        self.assertEqual([s.uncertain for s in self.swaps()], [True, True])
        for row in self.table["items"][self.lens]["scores"]:
            row["margin"] = 1.0
        self.load()
        self.equip(14, 91009, "Another Trinket")
        self.assertEqual([(s.slot, s.uncertain) for s in self.swaps()], [(14, True), (13, False)])

    def test_a_set_with_two_swaps_gives_no_gain_for_one(self):
        self.load({BANDS[0]: lines("+9.00", f"trinket 13: {IDOL} -> {LENS} (bags 2, slot 3)",
                                   "head 1: Test Helm -> Test Crown (bank)")})
        for swap in self.swaps():
            self.assertIsNone(swap.gain)
        self.assertEqual({s.to.name: s.to.where for s in self.swaps()}, {LENS: "Bag 2", "Test Crown": "Bank"})

    def test_a_swap_already_made_leaves_the_list(self):
        self.wear_lens()
        self.assertEqual(self.swaps(), [])          # a trinket counts in either slot
        self.g.ns.ui.open("prep")
        self.assertNotIn("swap", self.g.ns.prepView.status(self.g.ns.gear.swaps())[0])

    def test_the_preparation_page_reads_the_same_swaps(self):
        self.load({BANDS[0]: lines("+9.00", f"trinket 13: {IDOL} -> {LENS} (bags 2, slot 3)"),
                   BANDS[1]: lines("+9.00", "head 1: empty -> Test Crown (bank)")})
        self.assertTrue(self.g.ns.ui.open("prep"))
        rows = self.g.ns.prepView.gear.list.rows
        seen = [(self.text(rows[i].name), self.text(rows[i].sub)) for i in (1, 2)]
        self.assertEqual(seen, [("Test Crown", "Equip in the head slot\n2-4 mobs"),
                                (LENS, f"Replace {IDOL}\nOne enemy")])

    def test_no_swaps_and_the_reasons_for_no_answer(self):
        self.assertEqual(self.swaps("threat"), [])
        self.assertIn("No set has been scored for mana", self.swaps("mana")[1])
        self.g.enter_combat()
        self.assertIn("out of combat", self.swaps()[1])
        self.g.leave_combat()
        self.load(character_guid="Player-other")
        self.assertIn("another character", self.swaps()[1])
        self.g.G.FPLGearScores = None
        self.assertIn("No gear scores yet", self.swaps()[1])

    def test_notes_join_the_uses_and_name_the_pulls_that_keep_the_worn_gear(self):
        note = f"Weapon enchant lost with {LENS}"
        self.sets[BANDS[0]] = ["Keep equipped gear.", USE % 5]
        self.sets[BANDS[1]].append(note)
        self.sets[BANDS[2]].append(note)
        self.load(self.sets)
        self.assertEqual(list(self.g.ns.gear.notes("balanced").values()),
                         ["This score assumes you use Test Idol about once every 5 to 8 pulls. "
                          "If you use it less often, it's worth less.",
                          note + ".", "Keep your current gear for one enemy."])

    def test_the_list_follows_the_bags_and_marks_what_has_no_verdict(self):
        gone, stored = "item:91020:0:0:0:0:0:0", "item:91021:0:0:0:0:0:0"
        self.bag(1, 2, 91022, "Fresh Helm", "INVTYPE_HEAD")
        self.bag(1, 3, 91023, "Grey Helm", "INVTYPE_HEAD", quality=0)
        self.load(verdicts={**self.table["verdicts"],
                            gone: dict(name="Sold Ring", verdict="Sell", why="1g", sell=10000, where="bags"),
                            stored: dict(name="Stored Pick", verdict="Keep", why="mining", where="bank")})
        rows = self.inventory()
        self.assertEqual((rows[LENS].word, rows[LENS].place, rows[LENS].kind), ("Wear", "Bag 2", "Trinket"))
        self.assertEqual((rows["Fresh Helm"].word, rows["Fresh Helm"].place), ("Check", "Bag 1"))
        self.assertEqual((rows["Stored Pick"].word, rows["Stored Pick"].place), ("Keep", "Bank"))
        self.assertNotIn("Sold Ring", rows)
        self.assertNotIn("Grey Helm", rows)
        # a verdict that rests on gear no longer worn is not one to act on
        self.equip(14, 91009, "Another Trinket")
        self.assertEqual(self.inventory()[LENS].word, "Check")

    def test_an_unreadable_bag_drops_nothing(self):
        self.load(verdicts={**self.table["verdicts"], "item:91020:0:0:0:0:0:0": dict(
            name="Test Ring", verdict="Sell", why="1g", sell=10000, where="bags")})
        self.g.lua.execute("local n = C_Container.GetContainerNumSlots C_Container.GetContainerNumSlots = "
                           "function(bag) if bag == 3 then return Mock.secret('number') end return n(bag) end")
        self.assertEqual(self.inventory()["Test Ring"].place, "Bags")

    def test_page_is_built_when_opened_and_idle_while_closed(self):
        self.assertIsNone(self.g.ns.gearPage.frame)
        page = self.page()
        rows = page.swaps.rows
        self.assertEqual(self.text(rows[1].name), LENS)
        self.assertIn("Replace Test Seal", self.text(rows[1].sub))
        self.assertEqual(self.text(rows[1].more), "On 2-4 mobs and 5+ mobs  ·  +2.5 to +8.9")
        self.assertEqual(self.text(rows[1].word), "Swap")
        self.assertEqual(self.text(page["items"].rows[1].name), LENS)
        # an open page follows the gear
        self.wear_lens()
        self.assertEqual(self.text(rows[1].word), "Worn")
        page.Hide(page)
        self.g.lua.execute("GearReads = 0; local read = C_Container.GetContainerNumSlots; "
                           "C_Container.GetContainerNumSlots = function(...) GearReads = GearReads + 1 return read(...) end")
        self.g.ns.gear.inventory = None             # a repaint would fail
        self.equip(14, 91002, SEAL)
        self.g.advance(1)
        self.assertEqual(self.text(rows[1].word), "Worn")

    def test_page_opened_in_combat_fills_afterwards(self):
        self.g.enter_combat()
        page = self.page()
        self.assertIn("out of combat", self.text(page.none))
        self.g.leave_combat()
        self.g.advance(.1)
        self.assertFalse(page.none.IsShown(page.none))
        self.g.enter_combat()
        self.g.fire("BAG_UPDATE_DELAYED")
        self.g.advance(.1)
        self.assertEqual(self.text(page.swaps.rows[1].name), LENS)      # keeps what it showed
        self.g.leave_combat()

    def test_goal_and_missing_table_have_their_own_text(self):
        page = self.page("threat")
        self.assertEqual(self.text(page.count), "Threat")
        self.assertIn("best owned set on every pull", self.text(page.none))
        self.g.G.FPLGearScores = None
        page = self.page()
        self.assertIn("No gear scores yet", self.text(page.none))
        self.assertEqual(self.text(page.total), "")

    def test_a_click_opens_the_comparison(self):
        row = self.page().swaps.rows[1]
        row.GetScript(row, "OnClick")(row)
        detail = self.g.ns.gearPage.detail
        self.assertTrue(detail.IsShown(detail))
        self.assertEqual(self.text(detail.verdict), "+2.5 to +8.9  Clear upgrade")
        self.assertEqual(self.text(detail.against), "Compared with Test Idol or Test Seal")
        self.assertEqual([(self.text(r.left), self.text(r.right)) for r in detail.rows.rows.values()],
                         [("Single target", "+4.0"), ("2-4 mobs", "+8.9"), ("5+ mobs", "+2.5")])

    def test_the_comparison_of_a_trinket_names_the_one_to_replace_and_the_other_swap(self):
        def rows(*pairs):
            return [dict(delta=d, slot=slot, margin=1.0) for d, slot in pairs]
        self.table["items"][self.lens] = dict(name=LENS, scores=rows((4.0, 13), (8.91, 14), (2.5, 14)),
                                              other=rows((3.0, 14), (-6.0, 13), (-20.0, 13)))
        self.load()
        row = self.page().swaps.rows[1]
        row.GetScript(row, "OnClick")(row)
        detail = self.g.ns.gearPage.detail
        self.assertEqual(self.text(detail.verdict), "+2.5 to +8.9  Clear upgrade")
        self.assertEqual(self.text(detail.why), f"Replace {SEAL}: better on every pull size tested.")
        self.assertEqual(self.text(detail.against), "Compared with Test Seal")
        self.assertIn("Instead of Test Idol: -20.0 to +4.0.", self.text(detail.notes))
        self.assertEqual([self.text(r.right) for r in detail.rows.rows.values()], ["+3.0", "+8.9", "+2.5"])

    def test_a_new_item_is_compared_by_a_marked_estimate(self):
        self.g.G.FPLGearScores.item_stats = self.g.to_lua({"ITEM_MOD_STAMINA_SHORT": "Stamina"})
        self.g.lua.execute("""Mock.setBagItem(1, 2, { id = 91022, name = "Fresh Lens", q = 2, ilvl = 50, req = 40,
            loc = "INVTYPE_TRINKET", classID = 4, subID = 0, sell = 100, s = { STA = 9 } })
            for _, slot in ipairs({ 13, 14 }) do
                FPLGearScores.equipped[slot].simple, FPLGearScores.equipped[slot].stats = true, { Stamina = 4 }
            end""")
        link = self.g.G.C_Container.GetContainerItemLink(1, 2)
        seen = self.g.ns.gear.compare(variant(link), link)
        self.assertTrue(seen.estimated)
        self.assertEqual((seen.lo, seen.hi), (5, 5))


if __name__ == "__main__":
    unittest.main()
