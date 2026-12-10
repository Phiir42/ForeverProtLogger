"""Redoubt in the swing simulator: by default every melee swing at you can proc it, as the logs show."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "model"))
import forever_prot_weights_model as m  # noqa: E402


class Redoubt(unittest.TestCase):
    def sim(self, **tal):
        t = dict(m.TALENTS, **tal)
        # miss 5%, dodge 15%, parry 15%, crit 5%, block 10%: a third of the swings avoided
        return m.simulate(0.05, 0.15, 0.15, 0.05, 0.10, 3, 2.0, t)

    def test_avoided_swings_also_proc_redoubt(self):
        landed, every = self.sim(REDOUBT_ANY_SWING=False), self.sim(REDOUBT_ANY_SWING=True)
        self.assertGreater(every["red_up"], landed["red_up"])
        self.assertGreater(every["blk"], landed["blk"])
        self.assertEqual(self.sim()["red_up"], every["red_up"])     # the default is the logged behaviour

    def test_no_redoubt_no_difference(self):
        self.assertEqual(self.sim(REDOUBT=0.0, REDOUBT_ANY_SWING=True),
                         self.sim(REDOUBT=0.0, REDOUBT_ANY_SWING=False))


if __name__ == "__main__":
    unittest.main()


class RedoubtRateScript(unittest.TestCase):
    """pipeline/redoubt_rate.py on a made-up log: clustered attacks are left out, procs or not."""
    def test_only_isolated_attacks_count(self):
        import tempfile
        sys.path.insert(0, os.path.join(ROOT, "pipeline"))
        import redoubt_rate as rr
        me = 'Player-1-00000001,"Me-Realm",0x511,0x0'
        mob = 'Creature-0-1-0-1-100-0000000001,"Mob",0xa48,0x0'
        def at(sec, body):
            return f"12/8/2026 22:00:{sec:06.3f}-5  {body}"
        swing = lambda sec: at(sec, f"SWING_MISSED,{mob},{me},PARRY,nil")
        proc = lambda sec: at(sec, f"SPELL_AURA_APPLIED,{me},{me},20132,\"Redoubt\",0x1,BUFF")
        lines = [swing(1.0), proc(1.02),                   # isolated parry, proc
                 swing(3.0),                               # isolated parry, no proc
                 swing(5.0), swing(5.03), proc(5.05),      # two at once, proc: both left out
                 swing(7.0), swing(7.02)]                  # two at once, no proc: both left out too
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WoWCombatLog-120826_220000.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            attacks, procs, left_out = rr.measure(path, "Player-1-00000001")
        self.assertEqual((attacks["swing parry"], procs["swing parry"], left_out), (2, 1, 1))
