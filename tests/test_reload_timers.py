"""Cooldowns and timers across a /reload (addon 0.5.88).

Chris, 2026-12-15: a spell cast before a /reload read as ready after it. The cast times were in memory only and the
client hides cooldown times in combat. They are now saved at logout and read back at login, the out-of-combat cooldown
read at login is kept for combat, and the plain isActive/isOnGCD flags correct the timers in combat.
"""
import unittest

from harness import Game
from test_rotation_display import Base

# Cooldown times hidden while HIDE is set; isActive and isOnGCD come from ACTIVE and ONGCD.
SWITCHABLE = """
HIDE, ACTIVE, ONGCD = false, nil, nil
local plain = C_Spell.GetSpellCooldown
C_Spell.GetSpellCooldown = function(id)
    if not HIDE then return plain(id) end
    return { startTime = Mock.secret("number", "start"), duration = Mock.secret("number", "duration"),
             isActive = ACTIVE, isOnGCD = ONGCD }
end
"""


class ReloadTimers(Base):
    def cooling(self, g, name, now=None):
        L = g.ns.rotation
        rule = g.G.FPLRotation.d.spells[name]
        R = g.G.FPLRotation
        R.cooldowns = None
        return L.onCooldown(name, rule, now or g.lua.eval("GetTime()"))[0]

    def reloaded(self, g, gap=1.0, clock_shift=0.0):
        """Logout, save, and a new session from that file `gap` seconds later. clock_shift moves GetTime() against
        time() (a computer restart sets GetTime() back)."""
        g.logout()
        text = g.save_sv()
        elapsed = g.mock.T.now_us
        new = g.load_sv(text)
        new.mock.T.now_us = elapsed + int(gap * 1e6)
        new.mock.T.UPTIME0_MS = new.mock.T.UPTIME0_MS + int(clock_shift * 1000)
        self.g = new
        self.install()
        new.login(advance=0.5)
        new.lua.execute("HIDE = true")
        return new

    def test_a_cast_before_the_reload_stays_on_cooldown_in_combat(self):
        g = self.start(prelude=SWITCHABLE)
        self.cast("Holy Shield")
        g.advance(2)
        g = self.reloaded(g)
        self.assertTrue(self.cooling(g, "Holy Shield"))
        self.assertFalse(self.cooling(g, "Consecration"))
        g.advance(8)
        self.assertFalse(self.cooling(g, "Holy Shield"))
        self.assertEqual(g.errors, [])

    def test_seal_and_shield_ends_come_back(self):
        g = self.start(prelude=SWITCHABLE)
        self.cast("Seal of Fury")
        self.cast("Holy Shield")
        g.advance(1)
        g = self.reloaded(g)
        c = g.G.FPLRotation.casts
        now = g.lua.eval("GetTime()")
        self.assertEqual(c.seal_name, "Seal of Fury")
        self.assertGreater(c.seal, now + 20)
        self.assertGreater(c.shield, now)

    def test_a_restarted_computer_drops_the_saved_times(self):
        g = self.start(prelude=SWITCHABLE)
        self.cast("Holy Shield")
        g = self.reloaded(g, clock_shift=-5000)
        self.assertIsNone(g.G.FPLRotation.casts["Holy Shield"])
        self.assertFalse(self.cooling(g, "Holy Shield"))

    def test_the_out_of_combat_read_at_login_carries_into_combat(self):
        g = self.start(prelude=SWITCHABLE)
        # A cooldown the addon never saw cast (as after a /reload whose file wasn't written).
        g.mock.setCooldown(self.ids["Holy Strike"], g.lua.eval("GetTime()"), 10)
        g.fire("PLAYER_LOGIN")
        g.lua.execute("HIDE = true")
        self.assertTrue(self.cooling(g, "Holy Strike"))
        g.advance(10.2)
        self.assertFalse(self.cooling(g, "Holy Strike"))

    def test_plain_flags_correct_the_timers_in_combat(self):
        g = self.start(prelude=SWITCHABLE)
        g.lua.execute("HIDE = true")
        # Not active: ready, whatever the last cast says.
        self.cast("Holy Strike")
        g.lua.execute("ACTIVE, ONGCD = false, false")
        self.assertFalse(self.cooling(g, "Holy Strike"))
        # Active outside the global cooldown with no known end: on cooldown, checked again a second later.
        g.lua.execute("ACTIVE, ONGCD = true, false")
        self.assertTrue(self.cooling(g, "Consecration"))
        # Active on the global cooldown only: the timers decide.
        g.lua.execute("ACTIVE, ONGCD = true, true")
        self.assertFalse(self.cooling(g, "Consecration"))
        # Hidden flags: the timers decide.
        g.lua.execute("ACTIVE, ONGCD = Mock.secret('boolean', 'a'), Mock.secret('boolean', 'g')")
        self.assertFalse(self.cooling(g, "Consecration"))
        self.assertTrue(self.cooling(g, "Holy Strike"))
        self.assertEqual(g.errors, [])


class EmergencyAcrossReload(unittest.TestCase):
    def test_lay_on_hands_and_forbearance_survive_a_reload(self):
        g = Game()
        g.login()
        R, E = g.G.FPLRotation, g.G.FPLRotation.emergency
        now = g.lua.eval("GetTime()")
        E.lastCast["Lay on Hands"] = now
        E.forbearanceUntil = now + 50
        g.advance(3)
        g.logout()
        text = g.save_sv()
        elapsed = g.mock.T.now_us
        new = g.load_sv(text)
        new.mock.T.now_us = elapsed + 1000000
        new.login(advance=0.5)
        E2 = new.G.FPLRotation.emergency
        self.assertEqual(E2.lastCast["Lay on Hands"], now)
        self.assertEqual(E2.forbearanceUntil, now + 50)
        self.assertIsNotNone(R)


if __name__ == "__main__":
    unittest.main()
