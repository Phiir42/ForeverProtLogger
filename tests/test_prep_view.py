"""The preparation page (PrepView.lua) and the consumables checklist (ConsumablesView.lua) in the mock client. The mock
draws nothing and stands in for the party's buffs, so the look and those reads need a check in game."""
import unittest

from harness import Game, prep_items
from test_options import MINIMAP_STUB, SETTINGS_STUB

# Two party members whose buffs the test sets in Buffs, and the two pages' other sources.
PARTY = """
    Party = { party1 = { "Healer", "PRIEST", "HEALER" }, party2 = { "Rogue", "ROGUE", "DAMAGER" } }
    Buffs, Visible = { party1 = {}, party2 = {} }, { party1 = true, party2 = true }
    local exists, name, class, aura = UnitExists, UnitName, UnitClass, C_UnitAuras.GetAuraDataByIndex
    UnitExists = function(u) return Party[u] ~= nil or (exists and exists(u)) or false end
    UnitName = function(u) if Party[u] then return Party[u][1] end return name(u) end
    UnitClass = function(u) if Party[u] then return Party[u][2], Party[u][2] end return class(u) end
    UnitGroupRolesAssigned = function(u) return Party[u] and Party[u][3] or "TANK" end
    UnitIsConnected = function() return true end
    UnitIsVisible = function(u) return Visible[u] ~= false end
    C_UnitAuras.GetAuraDataByIndex = function(u, i, f)
        if Buffs[u] == "hidden" then return Mock.secret("table", "aura") end
        if Buffs[u] then return Buffs[u][i] end
        return aura(u, i, f)
    end
    function Blessed(name, left, source)
        return { name = name, spellId = 1, isFromPlayerOrPlayerPet = true, sourceUnit = source or "player", duration = 3600,
                 expirationTime = GetTime() + left }
    end
    Items = {}
    C_Item.GetItemCount = function(id) return Items[id] or 0 end
"""
# The mock's paladin knows Kings and Might.
LEARNED = "R.book['Blessing of Wisdom'] = { spell_id = 19854 }"
TIPS = """
    R.d.dungeon_tips = {
        ["Sunken Hall"] = { long = { "Old Guard" }, exorcism = { "Ghost", "Imp", "Shade" }, mana = {} },
        ["The Hall Below"] = { long = { "Old Guard" }, exorcism = { "Ghost", "Imp", "Shade" }, mana = {} },
        ["Quiet Mine"] = { long = {}, exorcism = {}, mana = { "Digger Mage" } } }
"""


class Pages(unittest.TestCase):
    def setUp(self):
        self.g = Game(prelude=SETTINGS_STUB + MINIMAP_STUB + PARTY).login()
        self.g.lua.globals().NS = self.g.ns
        self.lua("R, UI, P, C = NS.rotation.R, NS.ui, NS.prepView, NS.consumablesView")

    def tearDown(self):
        self.assertEqual(self.g.errors, [])
        self.assertFalse(self.g.db().get("errors"))

    def lua(self, text):
        return self.g.lua.execute(text)

    def item(self, slot, item_id, name, count):
        self.g.setBagItem(0, slot, dict(id=item_id, name=name, classID=0, subID=5, q=1, ilvl=55, icon=133899,
                                        stack=20), count)

    def rows(self, where, text):
        """The text of a list's visible rows: `text` is a Lua expression on `row`."""
        out = self.lua("""local out = {}
            for _, row in ipairs((%s).rows) do if row:IsShown() then out[#out + 1] = tostring(%s) end end
            return out""" % (where, text))
        return [out[i] for i in range(1, len(out) + 1)]


class Preparation(Pages):
    def open(self):
        self.assertTrue(self.lua("return UI.open('prep')"))

    def status(self):
        return self.lua("return P.win.header.sub:GetText():match('|cff%x%x%x%x%x%x(.-)|r')")

    def test_preparation_uses_the_options_face_and_a_named_dungeon_selector(self):
        self.lua("""FPLRotationDB.settings.eui = true
            UIParent:SetWidth(720)
            EllesmereUI = { EXPRESSWAY = "Highway.ttf", MEDIA_PATH = "media/",
                GetFontPath = function() return "Other.ttf" end }""")
        self.open()
        self.assertEqual(self.lua("return P.win.title:GetFont()"), ("Highway.ttf", 30, ""))
        self.assertEqual(self.lua("return P.win.title:GetText()"), "Preparation")
        self.assertEqual(self.lua("return P.menu.text:GetText()"), "Any dungeon")
        self.assertTrue(self.lua("return P.win.header.grain:IsShown()"))
        self.assertLess(self.lua("return P.win:GetWidth() * P.win:GetScale()"), 720)
        self.lua("FPLRotationDB.settings.eui = false; UIParent:SetWidth(1155)")
        self.open()
        self.assertNotEqual(self.lua("return (P.win.title:GetFont())"), "Highway.ttf")
        self.assertFalse(self.lua("return P.win.header.grain:IsShown()"))
        self.assertEqual(self.lua("return P.win:GetScale()"), 1)

    def test_nothing_exists_before_the_first_opening_and_a_bare_install_opens(self):
        self.assertIsNone(self.lua("return P.win or P.watcher"))
        self.g.ns.reference = None          # without the rotation reference the page still opens and says so
        self.open()
        self.assertTrue(self.lua("return P.win:IsShown()"))
        self.assertEqual(self.lua("return P.menu.text:GetText()"), "Any dungeon")
        self.assertEqual(self.lua("return P.opening.line:GetText()"), "No opener available yet.")
        self.assertTrue(self.lua("return P.gear.line:IsShown()"))

    def test_the_group_shows_whose_blessing_is_yours(self):
        self.g.setInstance()
        self.lua(LEARNED)
        self.lua("Buffs.party1 = { Blessed('Blessing of Freedom', 5), Blessed('Blessing of Kings', 900, 'party2') }"
                 "Buffs.party2 = { Blessed('Greater Blessing of Might', 2000) }")
        self.open()
        # a blessing for a moment and another paladin's don't count as yours
        self.assertEqual(self.rows("P.buffs.list", "row.spell:GetText()")[1:], ["Wisdom", "Might"])
        self.assertEqual(self.rows("P.buffs.list", "row.action:GetText()")[1:], ["Cast", ""])
        blessed = self.lua("return P.blessed, P.asked")
        self.assertEqual(blessed, (2, 3))
        missing = self.lua("return P.missing - #P.need")
        self.assertEqual(missing, 1)
        self.lua("Buffs.party2 = { Blessed('Greater Blessing of Might', 100) }; P.refresh()")
        self.assertEqual(self.rows("P.buffs.list", "row.action:GetText()")[2], "Renew")

    def test_a_member_without_your_blessing_gets_one_for_the_class_and_role(self):
        self.lua(LEARNED)
        self.open()

        def picks():
            self.lua("P.refresh()")
            return self.rows("P.buffs.list", "row.spell:GetText()")[1:]
        self.assertEqual(picks(), ["Wisdom", "Kings"])
        self.assertEqual(self.rows("P.buffs.list", "row.action:GetText()")[1:], ["Cast", "Cast"])
        for class_, role, first, second in (("SHAMAN", "HEALER", "Wisdom", "Kings"), ("SHAMAN", "DAMAGER", "Kings", "Might"),
                                            ("PRIEST", "NONE", "Wisdom", "Kings"), ("HUNTER", "DAMAGER", "Kings", "Wisdom"),
                                            ("MAGE", "NONE", "Kings", "Wisdom")):
            with self.subTest(class_=class_, role=role):
                self.lua("Party.party2 = { 'Member', '%s', '%s' }; Buffs.party2 = {}" % (class_, role))
                self.assertEqual(picks()[1], first)
                # another paladin has cast the best one
                self.lua("Buffs.party2 = { Blessed('Greater Blessing of %s', 900, 'party1') }" % first)
                self.assertEqual(picks()[1], second)
        # what you already cast stays, even when it isn't the first choice
        self.lua("Buffs.party1 = { Blessed('Blessing of Kings', 900) }")
        self.assertEqual(picks()[0], "Kings")
        self.assertEqual(self.rows("P.buffs.list", "row.action:GetText()")[1], "")
        self.lua("""Buffs.party2 = { Blessed('Blessing of Kings', 900, 'party1'), Blessed('Blessing of Wisdom', 900, 'party1') }""")
        self.assertEqual(picks()[1], "Missing your Blessing")

    def test_a_member_who_cannot_be_read_is_not_counted_as_missing(self):
        self.lua("Buffs.party1 = 'hidden'; Visible.party2 = false")
        self.open()
        self.assertEqual(self.rows("P.buffs.list", "row.spell:GetText()")[1:], ["Hidden", "Too far away"])
        self.assertEqual(self.lua("return P.asked, P.missing - #P.need"), (1, 0))

    def test_opening_the_page_leaves_the_panels_aura_reading_intact(self):
        self.lua("R.need, R.auras_changed = nil, true")
        self.open()
        self.assertEqual(self.lua("return type(R.lastAuras)"), "table")

    def test_ready_only_when_nothing_is_left(self):
        self.lua("""Party = {}; Swaps = {}
            NS.gear = { swaps = function(goal) Goal = goal; return Swaps end,
                pullNames = function(pulls) return pulls[1] end }
            R.buffs = function() return {} end""")
        self.open()
        self.assertEqual((self.status(), self.g.G.Goal), ("Ready to pull", "balanced"))
        self.lua("""Swaps = { { slot = 14, from = { name = "Old Charm" }, to = { name = "New Charm", where = "bank" },
                pulls = { "5+ attackers" } },
            { slot = 17, from = { name = "Old Shield" }, to = { name = "New Shield" }, uncertain = true } }
            R.savedSettings().objective = "sustain"; P.refresh()""")
        self.assertEqual((self.status(), self.g.G.Goal), ("1 swap", "mana"))    # an uncertain one isn't counted
        self.assertEqual(self.rows("P.gear.list", "row.action:GetText()"), ["In bank", "Uncertain"])
        self.assertEqual(self.rows("P.gear.list", "row.sub:GetText()")[0], "Replace Old Charm\n5+ attackers")
        self.lua("NS.gear.swaps = function() return nil, 'Scores for another character.' end; P.refresh()")
        self.assertEqual(self.lua("return P.gear.line:GetText()"), "Scores for another character.")
        self.lua("NS.gear.swaps = function() error('x') end; P.refresh()")
        self.assertEqual(self.lua("return P.gear.line:GetText()"), "The gear tables couldn't be read.")

    def test_the_shrine_is_part_of_the_drowned_city(self):
        self.lua("""R.d.dungeon_tips = {
            ["Atal'Byzal"] = { long = { "Frenzy", "Explorer" } },
            ["The Drowned City"] = { long = { "Explorer", "Marrow" } }
        }""")
        self.assertEqual(self.lua("return table.concat(P.zones())"), "The Drowned City")
        self.g.setInstance(dict(name="Atal'Byzal"))
        self.assertEqual(self.lua("return P.here()"), "The Drowned City")
        text = self.lua("return P.notes(P.here())[1].text")
        for name in ("Frenzy", "Explorer", "Marrow"):
            self.assertEqual(text.count(name), 1)
        self.lua("""R.d.dungeon_tips = { ["Atal'Byzal"] = { long = { "Frenzy" } } }""")
        self.assertEqual(self.lua("return table.concat(P.zones())"), "The Drowned City")

    def test_the_temple_goes_by_the_logs_name(self):
        self.g.setInstance(dict(name="Sunken Temple"))
        self.assertEqual(self.lua("return P.here()"), "The Temple of Atal'Hakkar")

    def test_an_aura_to_change_keeps_the_aura_for_each_pull_size(self):
        self.lua("""R.auraSplit = function() return "Retribution 1;  Devotion 2-4, 5+" end
            P.readBuffs = function()
                P.unread, P.need, P.asked, P.blessed, P.missing, P.party = nil, {}, 0, 0, 0, {}
                R.lastAuras = { { name = "Retribution Aura", mine = true } }
                R.aura = { name = "Devotion Aura", running = "Retribution Aura" }
            end""")
        self.open()
        self.assertEqual(self.rows("P.buffs.own", "row.sub:GetText()"),
                         ["Now Retribution Aura\nRetribution 1;  Devotion 2-4, 5+"])

    def test_the_dungeons_enemies_are_named_here_and_not_on_the_panel(self):
        # The client says "Sunken Temple" and the combat log, which names the tables, "The Temple of Atal'Hakkar".
        lists = dict(long=["Atal'ai Warrior", "Cursed Atal'ai"], exorcism=["Cursed Atal'ai", "Unliving Atal'ai"],
                     mana=["Atal'ai Priest", "Atal'ai Witch Doctor", "Nightmare Scalebane"])
        zone = "The Temple of Atal'Hakkar"
        self.g.G.Tips = self.g.to_lua({zone: lists, "Maraudon": lists})
        self.lua("""FPLRotationData = { zone = "The Temple of Atal'Hakkar", guid = UnitGUID("player"), level = UnitLevel("player"),
            spells = {}, profiles = { { label = "1 attacker", kind = "pack", min = 1, max = 99, priority = {} } },
            dungeon_tips = Tips }
            R.rebuild(); R.show(true)""")
        names = {name for part in lists.values() for name in part}
        for inside, plan in (("Sunken Temple", zone), ("Maraudon", "Maraudon")):
            for compact in (True, False):
                with self.subTest(inside=inside, compact=compact):
                    self.g.G.FPLRotationDB.settings.compact = compact
                    self.g.setInstance(dict(name=inside))
                    self.lua("R.refresh()")
                    state = self.g.ns.rotationView.state
                    shown = " ".join([state.name, state.sub] + [str(n[2]) for n in state.notes.values()])
                    self.assertFalse([name for name in names if name in shown])
                    self.open()
                    self.assertEqual(self.lua("return P.menu.text:GetText()"), plan)
                    self.assertEqual(self.rows("P.dungeon.list", "row.name:GetText()"),
                                     ["Crusader targets", "Undead and demons", "Likely casters and healers"])
                    page = " ".join(self.rows("P.dungeon.list", "row.text:GetText()"))
                    self.assertFalse([name for name in names if name not in page])
                    self.lua("P.win:Hide()")
        self.g.setInstance(dict(name="Sunken Temple"))
        self.assertEqual(self.lua("return R.bossInstance() == R.d.zone"), True)

    def test_the_plan_follows_the_dungeon_until_you_pick_another(self):
        self.lua(TIPS)
        names = self.lua("return table.concat(P.zones(), ', ')")
        self.assertEqual(names, "Quiet Mine, Sunken Hall")           # one dungeon under two names is listed once
        self.open()
        self.assertEqual(self.lua("return P.dungeon.line:GetText()"), "Choose a dungeon to see specific advice.")
        self.lua("P.menu.set('Quiet Mine')")
        self.assertEqual(self.rows("P.dungeon.list", "row.text:GetText()"), ["Digger Mage"])
        self.assertEqual(self.rows("P.dungeon.list", "row.name:GetText()"), ["Likely casters and healers"])
        self.g.setInstance(dict(name="The Hall Below"))
        self.g.advance(1)
        self.assertEqual(self.lua("return P.menu.text:GetText()"), "The Hall Below")
        self.assertEqual(self.rows("P.dungeon.list", "row.text:GetText()"),
                         ["Open with Seal of the Crusader and Judgement on Old Guard.", "Exorcism hits Ghost, Imp and Shade."])
        self.lua("P.menu.set('')")
        self.assertEqual(self.lua("return P.menu.text:GetText()"), "Any dungeon")

    def test_the_notes_say_for_which_pull_sizes_the_highlight_uses_exorcism(self):
        self.lua(TIPS + "R.d.spells.Exorcism = { spell_id = 10313, cooldown = 15, gcd = true }")
        text = "return P.notes('Sunken Hall')[2].text"
        self.assertEqual(self.lua(text), "Exorcism hits Ghost, Imp and Shade.")
        self.lua("for _, p in ipairs(R.d.profiles) do if p.label == '1 attacker' then p.exorcism = 'early' end end")
        self.assertEqual(self.lua(text),
                         "Exorcism hits Ghost, Imp and Shade. The highlight uses it only for a single enemy.")
        self.lua("for _, p in ipairs(R.d.profiles) do p.exorcism = 'early' end")
        self.assertEqual(self.lua(text), "Exorcism hits Ghost, Imp and Shade.")

    def test_opening_tabs_say_when_the_tables_have_no_order(self):
        self.lua("""local list = { { key = "1", label = "Single", available = true },
                { key = "2-4", label = "2-4 enemies", available = true }, { key = "adds", label = "Boss with adds", available = false } }
            NS.reference = { scenarios = function() return list end, opening = function(key)
                return { { spell = "Judgement", note = "Order " .. key } } end }""")
        self.open()
        self.assertEqual(self.rows("P.opening.list", "row.note:GetText()"), ["Order 2-4"])
        self.assertEqual(self.lua("return P.tabs.tabs[2].text:GetText(), P.tabs.tabs[3].text:GetText()"),
                         ("2-4", "Boss + adds"))
        self.lua("local b = P.tabs.tabs[3]; b:GetScript('OnClick')(b)")
        self.assertEqual(self.rows("P.opening.list", "row.note:GetText()"), [])
        self.assertIn("No opener", self.lua("return P.opening.line:GetText()"))
        self.lua("local b = P.tabs.tabs[1]; b:GetScript('OnClick')(b)")
        self.assertEqual(self.rows("P.opening.list", "row.note:GetText()"), ["Order 1"])
        self.assertFalse(self.lua("return P.opening.line:IsShown()"))

    def test_it_reads_after_a_change_while_open_and_nothing_while_closed_or_fighting(self):
        g = self.g
        self.lua("Count = 0; local f = P.refresh; P.refresh = function(...) Count = Count + 1; return f(...) end")
        self.open()
        count = g.G.Count
        g.advance(5)
        self.assertEqual(g.G.Count, count)                              # no timer
        for _ in range(5):
            g.fire("UNIT_AURA", "party1", {})
        g.fire("UNIT_AURA", "nameplate3", {})
        g.advance(1)
        self.assertEqual(g.G.Count, count + 1)
        g.enter_combat()
        g.fire("UNIT_AURA", "party1", {})
        g.advance(1)
        self.assertEqual(g.G.Count, count + 1)
        self.lua("P.refresh()")
        self.assertEqual(self.lua("return P.unread"), "combat")
        self.assertEqual(self.status(), "Buffs not read")
        count = g.G.Count
        g.leave_combat()
        g.advance(8)
        self.assertGreater(g.G.Count, count)
        self.assertIsNone(self.lua("return P.unread"))
        self.lua("P.win:Hide()")
        count = g.G.Count
        g.fire("UNIT_AURA", "party1", {})
        g.advance(1)
        self.assertEqual(g.G.Count, count)
        self.assertIsNone(self.lua("return P.watcher:GetScript('OnUpdate')"))

    def test_the_explanation_names_its_source(self):
        self.open()
        self.lua("P.explain()")
        self.assertTrue(self.lua("return P.whyWin:IsShown()"))
        self.assertIn("built into the addon", self.rows("P.whyList", "row.text:GetText()")[0])


class Checklist(Pages):
    def open(self):
        self.assertTrue(self.lua("return UI.open('consumables')"))

    def names(self, where="C.keep"):
        return self.rows(where, "(row.check and row.check.text or row.name):GetText()")

    def click(self, name):
        self.lua("""for _, list in ipairs({ C.cues, C.keep }) do for _, row in ipairs(list.rows) do
            if row:IsShown() and row.check.text:GetText() == "%s" then
                row.check:GetScript("OnClick")(row.check)
            end end end""" % name)

    def panel(self):
        self.lua("R.refresh()")
        return prep_items(self.g.ns.rotationView)

    def test_reminders_are_opt_in_and_the_bags_are_not_read_without_one(self):
        self.item(11, 13933, "Lobster Stew", 3)
        self.lua("""BagReads = 0; local f = C_Container.GetContainerItemInfo
            C_Container.GetContainerItemInfo = function(...) BagReads = BagReads + 1; return f(...) end""")
        self.assertEqual(self.panel(), [])
        self.assertEqual(self.g.G.BagReads, 0)
        self.open()
        self.assertIn("Lobster Stew", self.names())
        self.assertEqual(self.lua("return C.total:GetText()"), "1 of 3 reminders on")       # the health potion's cue
        self.click("Lobster Stew")
        self.assertEqual(self.panel(), ["Lobster Stew (3)"])
        self.assertEqual(self.lua("return C.total:GetText()"), "2 of 3 reminders on")
        self.click("Lobster Stew")
        self.assertEqual(self.panel(), [])

    def test_the_potions_switch_the_cues_own_settings(self):
        self.g.setLevel(50)
        self.lua("Items[3928] = 4")
        self.open()
        self.assertEqual(self.names("C.cues"), ["Superior Healing Potion", "Major Mana Potion"])
        self.assertEqual(self.rows("C.cues", "row.check.sub:GetText()"),
                         ["Below 30% health  ·  4 in bags", "Below 20% mana  ·  Out of stock"])
        self.click("Superior Healing Potion")
        self.click("Major Mana Potion")
        settings = self.g.G.FPLRotationDB.settings
        self.assertEqual((settings.health_potion, settings.mana_potion), (False, True))
        self.assertEqual(self.rows("C.cues", "row.check.on"), ["false", "true"])

    def test_what_the_bags_lack_lists_the_buying_choice_first(self):
        self.lua("""FPLAdvice = { character_guid = UnitGUID("player"), consumables = {
            { group = "a", kind = "elixir", items = { { item = 90001, name = "Dear Elixir", level = 1, value = 9 } } },
            { group = "b", kind = "elixir", buy = 90002, items = {
                { item = 90002, name = "Cheap Elixir", level = 1, value = 5 } } },
            { group = "c", kind = "elixir", items = {
                { item = 90003, name = "Active Elixir", buff = 90103, level = 1, value = 4 } } } } }""")
        self.g.addAura(dict(spellId=90103, name="Active", duration=900))
        self.open()
        self.assertEqual(self.names("C.lack")[0], "Cheap Elixir")
        self.assertIn("Dear Elixir", self.names("C.lack"))
        self.assertIn("Active", self.rows("C.keep", "row.check.sub:GetText()")[0])
        # a ticked group that has run out stays among the reminders, so that it can be cleared
        self.lua("R.remind('a', true); C.refresh()")
        self.assertIn("Dear Elixir", self.names())

    def test_the_master_switch_shows_only_while_it_is_off(self):
        self.item(11, 13933, "Lobster Stew", 3)
        self.open()
        self.click("Lobster Stew")
        self.assertFalse(self.lua("return C.master:IsShown()"))
        self.g.slash("/fpl rotation prep")
        self.lua("C.refresh()")
        self.assertTrue(self.lua("return C.master:IsShown()"))
        self.assertEqual(self.lua("return C.total:GetText()"), "1 of 3 reminders on")
        self.lua("C.master:GetScript('OnClick')(C.master)")
        self.assertFalse(self.lua("return C.master:IsShown()"))
        self.assertEqual(self.panel(), ["Lobster Stew (3)"])

    def test_in_combat_it_keeps_the_last_reading_and_closed_it_stops(self):
        self.item(11, 13933, "Lobster Stew", 3)
        self.open()
        self.g.enter_combat()
        self.lua("C.refresh()")
        self.assertIn("after the fight", self.lua("return C.keepLine:GetText()"))
        self.assertIn("Lobster Stew", self.names())
        self.g.leave_combat()
        self.g.advance(8)
        self.assertFalse(self.lua("return C.keepLine:IsShown()"))
        self.lua("C.close()")
        self.g.fire("BAG_UPDATE_DELAYED")
        self.assertIsNone(self.lua("return C.watcher:GetScript('OnUpdate')"))


if __name__ == "__main__":
    unittest.main()
