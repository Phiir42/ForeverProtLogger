"""When the big icon names a spell, against the moment it can be pressed (24 December 2026).

On 117 recorded dungeon pulls the icon named a spell late in two ways: it judged spells by what was ready during the
global cooldown and not at its end, and a refresh in a cooldown's last 0.1 s put the spell off for another second.
"""
import unittest

from test_rotation_display import Base

# As in a dungeon pull: cooldown times are hidden, and isActive and isOnGCD are plain. ENDS holds each spell's real end.
CLIENT = """
ENDS = {}
C_Spell.GetSpellCooldown = function(id)
    return { startTime = Mock.secret("number", "start"), duration = Mock.secret("number", "duration"),
             isActive = (ENDS[id] or 0) > GetTime(), isOnGCD = false }
end
"""


class IconTiming(Base):
    def begin(self):
        g = self.start(prelude=CLIENT)
        g.setTarget({})
        g.enter_combat()
        g.lua.execute("Mock.addon.rotation.R.sample = function() end")
        self.R = g.ns.rotation.R
        self.R.pull.attackers, self.R.pull.uncertain = 6, False
        self.use("Seal of Fury", 0)
        return g

    def use(self, name, cooldown):
        self.g.G.ENDS[self.ids[name]] = self.g.lua.eval("GetTime()") + cooldown
        self.cast(name)

    def cooling(self, name, left):
        """The spell was cast before and has `left` seconds of its cooldown to go."""
        now = self.g.lua.eval("GetTime()")
        self.g.G.ENDS[self.ids[name]] = now + left
        self.R.readyAt[name] = now + left

    def pick(self, *order):
        R, d = self.R, self.R.d
        R.cooldowns = R.usables = None
        profile = self.g.to_lua(dict(label="5+", kind="pack", min=5, max=99, priority=list(order)))
        return R.pick(profile, d, self.g.lua.eval("GetTime()"))

    def test_the_icon_names_what_the_end_of_the_global_cooldown_allows(self):
        g = self.begin()
        self.use("Holy Strike", 10)                          # its global cooldown ends in 1.5 s
        self.cooling("Holy Shield", 1.2)
        self.cooling("Consecration", 0.8)
        order = ("Holy Shield", "Consecration", "Holy Strike")
        for _ in range(4):                                   # 0, 0.4, 0.8, and 1.2 s: one name throughout
            self.assertEqual(self.pick(*order), "Holy Shield")
            g.advance(0.4)

    def test_seal_of_fury_comes_up_shortly_before_it_runs_out(self):
        g = self.begin()                                     # Seal of Fury lasts until 30 s
        order = ("Judgement", "Seal of Fury", "Holy Strike")
        g.advance(28.3)
        self.cooling("Judgement", 9)
        self.assertEqual(self.pick(*order), "Holy Strike")
        g.advance(0.3)
        self.assertEqual(self.pick(*order), "Seal of Fury")
        self.cooling("Judgement", 0)                         # the running seal still carries a Judgement
        self.assertEqual(self.pick(*order), "Judgement")
        self.cooling("Judgement", 9)
        self.use("Seal of Fury", 0)
        g.advance(1.6)
        self.assertEqual(self.pick(*order), "Holy Strike")

    def test_the_seal_is_judged_at_the_end_of_the_global_cooldown(self):
        g = self.begin()
        g.advance(27.5)
        self.use("Holy Shield", 10)                          # free again 1 s before the seal ends
        g.advance(0.1)
        self.assertEqual(self.pick("Seal of Fury", "Holy Strike"), "Seal of Fury")

    def test_a_wait_names_the_seal_that_comes_up_first(self):
        g = self.begin()
        g.advance(26)
        self.cooling("Judgement", 3.5)                       # ready at 29.5 s; the seal is asked for at 28.5 s
        self.assertIsNone(self.pick("Judgement", "Seal of Fury"))
        self.assertEqual(self.R.preview, "Seal of Fury")
        self.cooling("Judgement", 2)
        self.assertIsNone(self.pick("Judgement", "Seal of Fury"))
        self.assertEqual(self.R.preview, "Judgement")

    def test_the_panel_wakes_for_the_ending_seal_without_an_event(self):
        g = self.begin()
        g.advance(20)
        self.R.refresh()
        self.assertLessEqual(self.R.due, g.lua.eval("GetTime()") + 8.6)

    def test_a_spell_ready_after_the_global_cooldown_is_not_named_early(self):
        self.begin()
        self.use("Holy Strike", 10)
        self.cooling("Holy Shield", 2.5)
        self.assertEqual(self.pick("Holy Shield", "Consecration"), "Consecration")
        self.cooling("Consecration", 2.5)
        self.assertIsNone(self.pick("Holy Shield", "Consecration"))

    def test_the_running_shield_and_ground_count_until_the_global_cooldown_ends(self):
        g = self.begin()
        self.use("Holy Shield", 10)
        g.advance(8.8)
        self.use("Holy Strike", 10)                          # ends 10.3 s after Holy Shield, which lasts 10 s
        self.assertEqual(self.pick("Holy Shield", "Consecration"), "Holy Shield")

    def test_a_judgement_goes_by_now(self):
        self.begin()
        self.use("Holy Strike", 10)
        self.cooling("Judgement", 1.0)
        self.assertIsNone(self.pick("Judgement"))

    def test_the_last_tenth_of_a_cooldown_does_not_add_a_second(self):
        g = self.begin()
        g.advance(2)                                         # no global cooldown is running
        self.use("Judgement", 8)
        g.advance(7.85)
        self.assertIsNone(self.pick("Judgement"))
        g.advance(0.1)
        self.assertEqual(self.pick("Judgement"), "Judgement")
        g.lua.execute("for id, e in pairs(ENDS) do ENDS[id] = e + 0.2 end")      # the client reports the end late
        g.advance(0.15)
        self.assertEqual(self.pick("Judgement"), "Judgement")
        g.lua.execute("for id, e in pairs(ENDS) do ENDS[id] = e + 5 end")        # the cooldown is longer than known
        g.advance(0.4)
        self.assertIsNone(self.pick("Judgement"))
        self.assertEqual(self.R.pull.reads.cooldown_end, "late")                 # the saved pull says so

    def test_a_wait_names_the_ability_that_is_ready_first(self):
        g = self.begin()
        g.advance(2)
        order = ("Holy Shield", "Consecration", "Judgement", "Holy Strike")
        for name, left in zip(order, (6, 5, 3, 4)):
            self.cooling(name, left)
        self.assertIsNone(self.pick(*order))
        self.assertEqual(self.R.preview, "Judgement")
        self.cooling("Judgement", 3.95)                      # nearly together: the higher ability
        self.cooling("Holy Shield", 4)
        self.pick(*order)
        self.assertEqual(self.R.preview, "Holy Shield")
        self.R.casts.seal = g.lua.eval("GetTime()") + 2       # Seal of Fury runs out before that
        self.pick(*order, "Seal of Fury")
        self.assertEqual(self.R.preview, "Seal of Fury")
        self.R.casts.shield = g.lua.eval("GetTime()") + 9     # it still runs
        self.R.casts.seal = None                             # and no Seal is up to judge
        self.pick(*order)
        self.assertEqual(self.R.preview, "Holy Strike")
        g.lua.execute("C_Spell.IsSpellUsable = function(id) return id ~= %d, id == %d end"
                      % (self.ids["Holy Strike"], self.ids["Holy Strike"]))
        self.pick(*order)
        self.assertEqual(self.R.preview, "Consecration")     # short of mana for Holy Strike
        g.lua.execute("UnitIsDead = function() return true end")
        self.pick(*order)
        self.assertIsNone(self.R.preview)                    # no living target


if __name__ == "__main__":
    unittest.main()
