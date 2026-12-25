"""The planned change of a trinket while another one cools (TrinketPlan.lua) in the mock client: when it is asked for, and
what the panel, the preparation page and the equipment page say. The mock's cooldowns are the test's own."""
import unittest

import test_gear_view as gear_view
from test_gear_view import BANDS, IDOL, LENS, SEAL, lines

SETUP = """
    NS = Mock.addon
    left, counts = {}, { [91001] = 1, [91003] = 1 }
    C_Item.GetItemCooldown = function(id)
        if left[id] == "hidden" then return Mock.P.newSecret("number", "start"), Mock.P.newSecret("number", "s"), true end
        if left[id] then return GetTime() + left[id] - 600, 600, true end
        return 0, 0, true
    end
    C_Item.GetItemCount = function(id) return counts[id] or 0 end
    inside = true
    IsInInstance = function() return inside, inside and "party" or "none" end
"""
PLAN = dict(wear=[dict(item=91001, name=IDOL), dict(item=91002, name=SEAL)], use=dict(item=91001, name=IDOL),
            fill=dict(item=91003, name=LENS), seconds=600, gain=3.1)


class TrinketPlan(gear_view.GearView):
    """The Idol (slot 13) has the use, the Seal (14) stays on, and the Lens (bag 2) is for the Idol's cooldown."""

    def setUp(self):
        super().setUp()
        self.sets = {band: ["Keep equipped gear."] for band in BANDS}
        self.table["run_trinkets"] = {"balanced": PLAN}
        self.load()
        self.g.lua.execute(SETUP)

    def left(self, seconds):
        self.g.lua.globals()["left"][91001] = seconds

    def line(self):
        return self.g.ns.trinkets.line()

    def wear_the_lens(self):
        """The Lens goes on for the Idol, which moves to its place in the bag."""
        self.equip(13, 91003, LENS)
        self.bag(2, 3, 91001, IDOL)
        self.g.advance(.1)

    def test_the_change_follows_the_cooldown(self):
        self.assertIsNone(self.line())                          # ready: stay as you are
        self.left(590)
        self.assertEqual(self.line(), "Put on: " + LENS)
        self.left(179)                                          # too little left for two changes
        self.assertIsNone(self.line())
        self.left(400)
        self.wear_the_lens()
        self.assertIsNone(self.line())
        self.left(60)
        self.assertEqual(self.line(), "Put back: " + IDOL)
        self.equip(13, 91001, IDOL)
        self.left(30)                                           # the wait after equipping
        self.assertIsNone(self.line())

    def test_no_line_without_what_it_needs(self):
        self.left(590)
        g = self.g.lua.globals()
        for off, on in (("inside = false", "inside = true"), ("counts[91003] = 0", "counts[91003] = 1"),
                        ("left[91001] = 'hidden'", "left[91001] = 590")):
            self.g.lua.execute(off)
            self.assertIsNone(self.line(), off)
            self.g.lua.execute(on)
            self.assertIsNotNone(self.line(), on)
        self.assertIsNone(g.NS.trinkets.due("threat"))          # that goal has no third trinket
        self.g.enter_combat()
        self.assertIsNone(self.line())
        self.g.leave_combat()
        self.load(character_guid="Player-other")
        self.assertIsNone(self.line())

    def test_the_panel_shows_it_between_pulls_only(self):
        self.left(590)
        refresh = """local R = NS.rotation.R; R.show(true); R.refresh(); local out = {}
            for i, n in ipairs(R.view.state.notes) do out[i] = n[2] end; return table.concat(out, "|")"""
        text = "Put on: " + LENS
        self.assertIn(text, self.g.lua.execute(refresh))
        self.g.enter_combat()
        self.assertNotIn(text, self.g.lua.execute(refresh))
        self.g.leave_combat()
        self.assertIn(text, self.g.lua.execute(refresh))
        self.g.lua.execute("NS.rotation.R.savedSettings().prep = false")
        self.assertNotIn(text, self.g.lua.execute(refresh))

    def test_the_preparation_page_lists_the_change(self):
        self.left(590)
        swap, = self.swaps()
        self.assertEqual((swap.slot, swap["from"].name, swap.to.name, swap.to.where), (13, IDOL, LENS, "Bag 2"))
        self.assertEqual(swap.when, f"While {IDOL} cools down")
        self.g.ns.ui.open("prep")
        row = self.g.lua.execute("return NS.prepView.gear.list.rows[1].sub:GetText()")
        self.assertEqual(row, f"Replace {IDOL}\nWhile {IDOL} cools down")
        self.assertIn("1 swap", self.g.ns.prepView.status(self.g.ns.gear.swaps())[0])

    def test_a_swap_to_the_item_waits_for_its_cooldown(self):
        # Built with the Lens on, the set asks for the Idol. It stays out of the list until the Idol is nearly ready.
        self.wear_the_lens()
        self.table["equipped"][13] = dict(self.table["equipped"][13], name=LENS,
                                          key=gear_view.variant(self.g.G.GetInventoryItemLink("player", 13)))
        idol = gear_view.variant(self.g.G.C_Container.GetContainerItemLink(2, 3))
        self.table["items"] = {idol: dict(name=IDOL, scores=[dict(delta=3.0, slot=13, margin=1.0)] * 3)}
        self.load({band: lines("+3.00", f"trinket 13: {LENS} -> {IDOL} (bags 2, slot 3)") for band in BANDS})
        self.left(400)
        self.assertEqual(self.swaps(), [])
        page = self.page()
        self.assertEqual(self.text(page.swaps.rows[1].word), "Cooling")
        self.left(50)
        swap, = self.swaps()
        self.assertEqual((swap.to.name, swap.when), (IDOL, "Its cooldown is almost over"))

    def test_the_equipment_page_explains_the_plan(self):
        note = self.g.ns.gear.notes("balanced")[1]
        self.assertEqual(note, f"After you use {IDOL}, wear {LENS} until 60 seconds of the cooldown are left. In a "
                               "dungeon, the panel tells you when.")

    def test_the_planned_change_does_not_make_the_scores_old(self):
        def same():
            got = self.g.ns.itemScores.baseline(self.g.G.FPLGearScores)
            return got[1] if isinstance(got, tuple) else None
        self.wear_the_lens()
        self.assertNotIn("trinket", str(same()))
        self.equip(14, 91009, "Another Trinket")
        self.assertIn("trinket", str(same()))
        self.wear_the_lens()

    def test_the_item_taken_off_is_kept(self):
        self.wear_the_lens()
        idol = self.inventory()[IDOL]
        self.assertEqual((idol.word, idol.why), ("Keep", "one of the two trinkets for a whole run"))


# The base class gives the character and the table. Its own tests run in test_gear_view.py.
for _name in dir(gear_view.GearView):
    if _name.startswith("test_") and _name not in vars(TrinketPlan):
        setattr(TrinketPlan, _name, None)


if __name__ == "__main__":
    unittest.main()
