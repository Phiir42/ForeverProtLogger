"""reckoning_rate.py: procs credited to the block or crit taken just before them, with the 1.5 s block lockout."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import reckoning_rate as rr  # noqa: E402

ME = 'Player-1-00000001,"Tank-Realm",0x511,0x0'
MOB = 'Creature-0-1-0-1-100-0000000001,"Ogre",0xa48,0x0'
ADV = ",".join(["Creature-0-1-0-1-100-0000000001", "0000000000000000"] + ["0"] * 17)


def line(sec, text):
    return f"12/9/2026 22:00:{sec:06.3f}-5  {text}"


def swing_block(sec):
    return line(sec, f"SWING_MISSED,{MOB},{ME},BLOCK,nil,120,120")


def swing_crit(sec):
    # amount, base, overkill, school, resisted, blocked, absorbed, critical, glancing, crushing
    return line(sec, f"SWING_DAMAGE,{MOB},{ME},{ADV},300,300,-1,1,nil,nil,nil,1,nil,nil")


def proc(sec):
    return line(sec, f"SPELL_AURA_APPLIED,{ME},{ME},20178,\"Reckoning\",0x1,BUFF")


def cast(sec):                     # the player shows up as a source first, as in a real log
    return line(sec, f"SPELL_CAST_SUCCESS,{ME},{MOB},20925,\"Holy Shield\",0x2")


class ReckoningRate(unittest.TestCase):
    def measure(self, lines, player="Tank"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WoWCombatLog-120926_220000.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            return rr.measure(path, player)

    def test_procs_are_credited_and_the_lockout_leaves_blocks_out(self):
        m = self.measure([
            cast(0.0),
            swing_block(1.000), proc(1.020),        # a block proc, 20 ms later
            swing_block(2.000),                     # in the 1.5 s lockout: not counted
            swing_block(3.000),                     # counted, no proc
            swing_crit(4.000), proc(4.010),         # a crit proc
            swing_crit(5.000),                      # a crit, no proc
            proc(9.000),                            # nothing taken just before
        ])
        self.assertEqual((m["blocks"], m["block_procs"], m["blocks_in_lockout"]), (2, 1, 1))
        self.assertEqual((m["crits"], m["crit_procs"]), (2, 1))
        self.assertEqual(m["unattributed_procs"], 1)

    def test_an_unknown_player_gives_nothing(self):
        m = self.measure([swing_block(1.0), proc(1.01)], player="Nobody")
        self.assertFalse(m["found_player"])


if __name__ == "__main__":
    unittest.main()
