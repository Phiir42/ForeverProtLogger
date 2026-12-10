"""reckoning_rate.py: procs credited to the block or crit taken just before them, with the 1.5 s block lockout."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline"))
import reckoning_rate as rr  # noqa: E402
from test_parse_combatlog import GROX, REVELOSH  # noqa: E402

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


def absorbed_crit(sec):
    return line(sec, f"SWING_MISSED,{MOB},{ME},ABSORB,nil,300,300,1")


def cast(sec):                     # the player shows up as a source first, as in a real log
    return line(sec, f"SPELL_CAST_SUCCESS,{ME},{MOB},20925,\"Holy Shield\",0x2")


class ReckoningRate(unittest.TestCase):
    def measure(self, lines, player="Tank"):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WoWCombatLog-120926_220000.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            m = rr.measure(path, player)
            m.update(m["by_rank"].get("?", {}))     # no COMBATANT_INFO in these logs
            return m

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

    def test_two_hits_at_once_each_keep_their_proc(self):
        m = self.measure([cast(0.0), swing_crit(1.000), swing_block(1.010), proc(1.020), proc(1.030)])
        self.assertEqual((m["crit_procs"], m["block_procs"], m.get("unattributed_procs", 0)), (1, 1, 0))

    def test_an_absorbed_crit_is_a_crit(self):
        m = self.measure([cast(0.0), absorbed_crit(1.0), proc(1.01), swing_block(1.5)])
        self.assertEqual((m["crits"], m["crit_procs"], m["blocks"]), (1, 1, 1))    # no block lockout started

    def test_the_first_hit_counts_before_the_player_acts(self):
        m = self.measure([swing_block(1.0), proc(1.02)])
        self.assertEqual((m["blocks"], m["block_procs"]), (1, 1))

    def test_counts_go_to_the_rank_of_the_combatant_info_around_them(self):
        phiir = 'Player-6925-003DB1F8,"Phiir-Gravesworn-Normal-US",0x511,0x0'
        at = lambda sec, ci: line(sec, ci.split("  ", 1)[1])
        blk = lambda sec: line(sec, f"SWING_MISSED,{MOB},{phiir},BLOCK,nil,120,120")
        lines = [line(0.0, f"SPELL_CAST_SUCCESS,{phiir},{MOB},20925,\"Holy Shield\",0x2"),
                 blk(1.0),                                   # before any COMBATANT_INFO: "?"
                 at(2.0, REVELOSH), blk(3.0), at(4.0, REVELOSH), blk(5.0),    # rank 3 on both sides, then after
                 at(6.0, GROX), blk(7.0)]                    # rank 4 after the last one
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "WoWCombatLog-120926_220000.txt")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(lines) + "\n")
            m = rr.measure(path, "Phiir")
        self.assertEqual({k: c["blocks"] for k, c in m["by_rank"].items()}, {"?": 2, 3: 1, 4: 1})

    def test_an_unknown_player_gives_nothing(self):
        m = self.measure([swing_block(1.0), proc(1.01)], player="Nobody")
        self.assertFalse(m["found_player"])


if __name__ == "__main__":
    unittest.main()
