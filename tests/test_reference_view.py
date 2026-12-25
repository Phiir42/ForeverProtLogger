"""The rotation reference (RotationView.lua) and the settings window (SettingsView.lua) in the mock client. How the
windows look in the game is not covered here."""
import unittest

from harness import Game
from test_options import MINIMAP_STUB, SETTINGS_STUB
from test_rotation_display import Base

CRUSADER, FURY = "Seal of the Crusader", "Seal of Fury"


class Views(Base):
    def start(self, prelude="", data=True, change=""):
        self.g = Game(prelude=SETTINGS_STUB + MINIMAP_STUB + prelude)
        if data:
            self.install()
            self.g.lua.execute("local d = FPLRotationData; local boss, one, few, many = unpack(d.profiles)\n" + change)
        self.g.login()
        self.assertEqual(self.g.errors, [])
        return self.g

    def rows(self, call, key):
        rows = self.g.ns.reference[call](key)
        return [(rows[i].spell, rows[i].note) for i in range(1, len(rows) + 1)]

    def names(self, call, key):
        return [name for name, _ in self.rows(call, key)]

    def shown(self, name):
        page = self.g.ns[name].frame
        return bool(page and page.IsShown(page))


class Reference(Views):
    TABLES = """
        d.seal_rows = {}             -- as in the installed tables: every seal's rule is kept
        boss.generic, boss.opening = true, { seal = "Seal of the Crusader" }
        boss.priority = { "Judgement", "Seal of Fury", "Swift Judgement", "Holy Shield" }
        few.priority = { "Judgement", "Swift Judgement", "Holy Shield", "Hammer of Wrath", "Seal of Fury", "Holy Strike" }
        d.prepull_bands = { ["1 attacker"] = "Seal of the Crusader", ["2-4 attackers"] = "Seal of the Crusader",
                            ["5+ attackers"] = "Seal of Fury" }
        d.plans = { ["5+ attackers"] = { sustain = { priority = { "Holy Shield", "Judgement" } } } }
    """

    def test_scenarios_name_each_pull_size_and_a_boss_with_adds_takes_the_boss_order(self):
        self.start(change=self.TABLES)
        rows = self.g.ns.reference.scenarios()
        self.assertEqual([(rows[i].key, rows[i].available) for i in range(1, len(rows) + 1)],
                         [("1", True), ("2-4", True), ("5+", True), ("boss", True), ("boss_adds", True),
                          ("solo", True)])
        for page in ("opening", "priority"):
            self.assertEqual(self.rows(page, "boss_adds"), self.rows(page, "boss"))

    def test_consecration_on_a_boss_is_for_adds(self):
        self.start(change=self.TABLES + 'boss.priority[5] = "Consecration"')
        self.assertNotIn("Consecration", self.names("opening", "boss"))
        self.assertIn("Consecration", self.names("opening", "boss_adds"))
        for key in ("boss", "boss_adds"):
            self.assertEqual(self.rows("priority", key)[-1], ("Consecration", "AoE damage, only while adds are on you"))

    def test_wisdom_opener_explains_how_to_recover_mana(self):
        self.start(change=self.TABLES + """
            d.spells["Seal of Wisdom"] = {spell_id=20166, cost=0}
            d.prepull_bands["2-4 attackers"] = "Seal of Wisdom"
        """)
        self.assertEqual(self.rows("opening", "2-4")[2][1], "Hitting the target restores mana")

    def test_opening_is_the_seal_and_holy_shield_then_judgement_then_the_order(self):
        self.start(change=self.TABLES)
        opening = self.rows("opening", "2-4")
        self.assertEqual(opening[:3], [(CRUSADER, "Before the pull"),
                                       ("Holy Shield", "About a second before you pull"),
                                       ("Judgement", "Target takes more Holy damage")])
        # The Crusader debuff is up after the first Judgement, so Swift Judgement waits for Fury as in the live display.
        self.assertEqual([name for name, _ in opening],
                         [CRUSADER, "Holy Shield", "Judgement", FURY, "Swift Judgement", "Holy Strike"])
        self.assertEqual(self.names("opening", "boss"),
                         [CRUSADER, "Holy Shield", "Judgement", FURY, "Swift Judgement"])
        self.assertEqual(opening[4][1], "Deals damage and taunts")
        self.assertEqual(self.rows("opening", "5+")[2][1], "Deals damage and taunts")
        self.assertEqual(self.rows("priority", "2-4")[0][1], "Applies the Judgement effect of your active Seal")
        many = self.names("opening", "5+")
        self.assertEqual(many[:4], [FURY, "Holy Shield", "Judgement", "Swift Judgement"])       # Fury is up already
        self.assertEqual(many.count(FURY), 1)
        self.assertNotIn("Hammer of Wrath", many)                                # no target is under 20% yet

    def test_order_follows_the_tables_and_the_chosen_objective(self):
        g = self.start(change=self.TABLES + 'few.exorcism = "early"; d.spells.Exorcism = { cooldown = 15, gcd = true, '
                                            'spell_id = C_Spell.GetSpellInfo("Exorcism").spellID }')
        self.assertEqual(self.names("priority", "2-4"), ["Judgement", "Swift Judgement", "Holy Shield",
                                                         "Exorcism", "Hammer of Wrath", FURY, "Holy Strike"])
        self.assertEqual(self.rows("priority", "2-4")[3][1], "Undead and Demons only")
        auto = self.names("priority", "5+")
        g.slash("/fpl rotation objective sustain")
        self.assertEqual(self.names("priority", "5+")[:2], ["Holy Shield", "Judgement"])
        self.assertNotEqual(self.names("priority", "5+"), auto)
        self.assertEqual(self.names("priority", "boss")[0], "Judgement")       # no Sustain plan: its own order

    def test_exorcism_stands_where_the_live_highlight_uses_it(self):
        rule = 'd.spells.Exorcism = { cooldown = 15, gcd = true, spell_id = C_Spell.GetSpellInfo("Exorcism").spellID }; '
        for place in ("early", "last"):
            with self.subTest(place=place):
                g = self.start(change=self.TABLES + rule + f'one.exorcism = "{place}"; '
                               'one.priority = { "Judgement", "Holy Shield", "Holy Strike" }')
                g.setTarget({})
                # Each pick in turn is put on cooldown, so the picks come out in the order that the highlight follows.
                picks = g.lua.eval("""function()
                    local r = Mock.addon.rotation.R
                    UnitCreatureType = function() return "Undead" end
                    local one
                    for _, p in ipairs(r.d.profiles) do if p.label == "1 attacker" then one = p end end
                    r.casts.seal, r.casts.seal_name = GetTime() + 30, "Seal of Fury"
                    local out = {}
                    for i = 1, 4 do
                        out[i] = r.pick(one, r.d, GetTime())
                        if out[i] then Mock.setCooldown(r.d.spells[out[i]].spell_id, GetTime(), 60) end
                    end
                    return unpack(out)
                end""")()
                self.assertEqual(list(picks), self.names("priority", "1"))
                self.assertEqual(g.errors, [])

    def test_the_page_says_that_exorcism_is_left_out_on_purpose(self):
        g = self.start(change=self.TABLES + 'one.exorcism = "early"; d.spells.Exorcism = { cooldown = 15, gcd = true, '
                                            'spell_id = C_Spell.GetSpellInfo("Exorcism").spellID }')
        for key, said in (("1", False), ("2-4", True), ("5+", True), ("boss", True)):
            g.ns.ui.open("rotation", key)
            note = g.ns.rotationPage.frame.note
            self.assertEqual("Exorcism is left out here on purpose" in note.GetText(note), said, key)
            self.assertEqual("only for a single enemy." in note.GetText(note), said, key)
        self.assertNotIn("Exorcism", self.names("priority", "2-4"))
        g.ns.ui.open("rotation", "solo")
        self.assertIn("leaves out Hammer of Wrath and Exorcism.", note.GetText(note))

    def test_page_opens_on_a_pull_size_without_changing_the_live_one(self):
        g = self.start(change=self.TABLES)
        self.assertIsNone(g.ns.rotationPage.frame)                             # nothing is built at login
        g.ns.ui.open("rotation", "boss")
        self.assertTrue(self.shown("rotationPage"))
        page = g.ns.rotationPage.frame
        self.assertEqual(page.tabs.selected, 4)
        for key in ("1", "2-4", "5+", "boss_adds"):
            g.ns.ui.open("rotation", key)
        self.assertIn("five or more enemies on you", page.note.GetText(page.note))
        self.assertEqual(g.G.FPLRotationDB.settings.profile, "auto")
        self.assertEqual(g.errors, [])

    def test_solo_page_opens_with_crusader_and_names_the_mana_each_costly_spell_needs(self):
        self.start(change=self.TABLES + "UnitPowerMax = function() return 1000 end; d.spells.Consecration.cost = 100")
        self.assertEqual(self.names("opening", "solo"),
                         [CRUSADER, "Judgement", "Holy Shield", "Holy Strike", FURY, "Swift Judgement", "Consecration"])
        order = dict(self.rows("priority", "solo"))
        self.assertEqual(order["Consecration"], "AoE damage, mana above 50%")
        self.assertNotIn("Hammer of Justice", order)

    def test_built_in_orders_without_a_pc_table(self):
        g = self.start(data=False)
        self.assertEqual(self.names("opening", "5+")[:3], [FURY, "Holy Shield", "Judgement"])
        g.ns.ui.open("rotation")
        page = g.ns.rotationPage.frame
        self.assertEqual(page.count.GetText(page.count), "Built-in orders")


class SettingsWindow(Views):
    def test_options_and_the_minimap_open_the_window(self):
        g = self.start(data=False)
        self.assertIsNone(g.ns.settingsPage.frame)
        g.slash("/fpl options")
        self.assertTrue(self.shown("settingsPage"))
        self.assertIsNone(g.G.FPLTestOpened)
        page = g.ns.settingsPage.frame
        page.Hide(page)
        g.G.FPLLauncher.click("LeftButton")
        self.assertTrue(self.shown("settingsPage"))
        g.G.FPLOptions.openPage()                                              # the complete page stays reachable
        self.assertEqual(g.G.FPLTestOpened, 42)

    def test_window_shows_and_changes_the_same_settings(self):
        g = self.start(data=False)
        g.ns.ui.open("settings")
        page = g.ns.settingsPage.frame
        self.assertEqual(len(page.checks), 11)
        emergency = page.checks[3]
        emergency.GetScript(emergency, "OnClick")(emergency)
        self.assertIs(g.G.FPLRotationDB.settings.emergency, False)
        self.assertFalse(emergency.on)
        g.slash("/fpl rotation emergency")                                     # an open window follows the command
        self.assertTrue(emergency.on)
        g.slash("/fpl autolog instance")
        self.assertEqual(page.logging.text.GetText(page.logging.text), "Dungeons and raids")
        self.assertEqual(g.errors, [])

    def test_switches_are_on_until_turned_off(self):
        g = self.start(data=False)
        for command, key in (("upcoming", "upcoming"), ("targetmark", "target_mark"), ("stuncue", "stun_cue"),
                             ("tooltips", "item_tooltips"), ("review auto", "review_popup")):
            with self.subTest(setting=key):
                self.assertTrue(g.G.FPLOptions.on(key))
                g.slash("/fpl %s off" % command)
                self.assertIs(g.G.FPLRotationDB.settings[key], False)
                g.slash("/fpl %s off" % command)
                self.assertIs(g.G.FPLRotationDB.settings[key], False)
                g.slash("/fpl " + command)
                self.assertTrue(g.G.FPLOptions.on(key))
        self.assertIn("on|off", g.slash("/fpl tooltips maybe")[-1])
        self.assertTrue(g.G.FPLRotationDB.settings.shown)

    def test_status_reports_only_what_is_installed(self):
        g = self.start(data=False)
        g.ns.ui.open("settings")
        page = g.ns.settingsPage.frame

        def text(part):
            return part.GetText(part)
        self.assertEqual(text(page.advice.sub), "None installed")
        self.assertIn("Nothing from your PC yet", text(page.problems))
        self.assertFalse(page.openReview.IsShown(page.openReview))
        g.lua.execute("""
            FPLGearScores = { snapshot_id = 5 }
            FPLRunReview = { id = "a", zone = "Test Cavern", lines = { "x" } }
        """)
        g.ns.settingsPage.refresh()
        self.assertEqual(text(page.advice.sub), "Scores from snapshot #5")
        self.assertEqual(text(page.review.sub), "Available: Test Cavern")
        self.assertTrue(page.openReview.IsShown(page.openReview))


if __name__ == "__main__":
    unittest.main()
