"""Tests of pipeline/parse_combatlog.py: COMBATANT_INFO decoding, boss encounter records and --combatant, the
layout of ENVIRONMENTAL_DAMAGE, blocks hidden by a full absorb, enemy swings placed in front of or behind you,
and creatures with the neutral reaction bit.

The sample lines are real lines from Phiir's combat logs (13, 18 and 23 Nov, 6 and 8 Dec 2026), unchanged except
that your GUID and the one group member's are replaced by made-up ones. MINI_LOG is a cut of the 6 Dec log
(Krol'dok Stronghold): the Twilight Commander Zarmok and Overseer Mugg encounters, keeping only lines
between you and the bosses. HiddenBlocks, SwingsFromBehind and NeutralCreatures use made-up lines. No test reads
the real log files.
"""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401  (the checkout root on the import path)
import log_clock
from pipeline import parse_combatlog as pc

from pipeline import combatlog_pulls
from pipeline import combat_summary
from pipeline import combatant_info
from pipeline import combatlog_lines

setUpModule = log_clock.read_as_local
ME = "Player-0001-00000001"
OTHER = "Player-0000-0000BEEF"      # stands in for a group member's GUID

# Phiir's COMBATANT_INFO at Revelosh (6 Dec, level 45) and at the five Krol'dok bosses of 6 Dec (level 46),
# at Overseer Mugg on 8 Dec (level 47), and at a boss on 18 Nov (block and crit ratings).
REVELOSH = (
    "12/6/2026 20:29:55.954-5  COMBATANT_INFO,Player-0001-00000001,0,129,70,268,88,104,0,0,0,0,0,0,0,0,0,0,0,"
    "0,0,0,0,0,3155,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105628,130352,1),(105699,130"
    "428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,3),(110874"
    ",137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(10763,43,(),(),()),(10711,"
    "44,(),(),()),(7718,42,(),(),()),(6125,1,(),(),()),(3844,36,(866,0,0),(),()),(250558,35,(),(),()),(9625,3"
    "7,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(14949,47,(1887,0,0),(12755),())"
    ",(9588,37,(),(),()),(270081,44,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0),()"
    ",()),(279886,42,(853,0,0),(),()),(6694,35,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-0001-0"
    "0000001,1224697,1],1,0,0,0"
)
GROX = (
    "12/6/2026 23:19:02.729-5  COMBATANT_INFO,Player-0001-00000001,0,172,81,326,126,115,0,0,0,0,0,0,0,0,0,0,0"
    ",0,0,0,0,0,4108,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105628,130352,1),(105699,13"
    "0428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,4),(11087"
    "4,137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(10763,43,(),(),()),(10711"
    ",44,(),(),()),(7718,42,(),(),()),(6125,1,(),(),()),(3844,36,(866,0,0),(),()),(250558,35,(),(),()),(9625,"
    "37,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(14949,47,(1887,0,0),(12755),()"
    "),(275043,45,(),(),()),(9588,37,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0),("
    "),()),(279886,42,(853,25,0),(),()),(275051,46,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-00"
    "01-00000001,1224697,1,Player-0001-00000001,1249520,1,Player-0001-00000001,1243969,1],1,0,0,0"
)
ZARMOK = (
    "12/6/2026 23:40:15.232-5  COMBATANT_INFO,Player-0001-00000001,0,172,81,286,92,115,0,0,0,0,0,0,0,0,0,0,0,"
    "0,0,0,0,0,3148,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105628,130352,1),(105699,130"
    "428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,4),(110874"
    ",137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(10763,43,(),(),()),(10711,"
    "44,(),(),()),(7718,42,(),(),()),(6125,1,(),(),()),(3844,36,(866,0,0),(),()),(250558,35,(),(),()),(9625,3"
    "7,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(14949,47,(1887,0,0),(12755),())"
    ",(275043,45,(),(),()),(9588,37,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0),()"
    ",()),(279886,42,(853,25,0),(),()),(275051,46,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-000"
    "1-00000001,1224697,1,Player-0001-00000001,1249520,1,Player-0001-00000001,1243969,1],1,0,0,0"
)
NARGURK = (
    "12/6/2026 23:56:36.814-5  COMBATANT_INFO,Player-0001-00000001,0,173,73,322,92,115,0,15,0,0,0,0,0,0,0,0,0"
    ",0,0,0,0,0,4444,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105628,130352,1),(105699,13"
    "0428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,4),(11087"
    "4,137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(10763,43,(),(),()),(10711"
    ",44,(),(),()),(287014,46,(),(),()),(6125,1,(),(),()),(3844,36,(866,0,0),(),()),(250558,35,(),(),()),(962"
    "5,37,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(287012,45,(927,0,0),(),()),("
    "275043,45,(),(),()),(275000,45,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0),()"
    ",()),(279886,42,(853,0,0),(),()),(275051,46,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-0001"
    "-00000001,1224697,1,Player-0001-00000001,1249520,1,Player-0001-00000001,1243969,1],1,0,0,0"
)
MUGG = (
    "12/7/2026 00:12:40.235-5  COMBATANT_INFO,Player-0001-00000001,0,179,73,325,81,126,0,15,0,0,0,0,0,0,0,0,0"
    ",0,0,0,0,0,4504,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105628,130352,1),(105699,13"
    "0428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,4),(11087"
    "4,137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(275006,46,(),(),()),(1071"
    "1,44,(),(),()),(287014,46,(),(),()),(6125,1,(),(),()),(3844,36,(866,0,0),(),()),(250558,35,(),(),()),(96"
    "25,37,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(287012,45,(927,0,0),(),()),"
    "(275043,45,(),(),()),(275000,45,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0),("
    "),()),(279886,42,(853,0,0),(),()),(275051,46,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-000"
    "1-00000001,1224697,1,Player-0001-00000001,1249520,1,Player-0001-00000001,1243969,1],1,0,0,0"
)
DEC8_MUGG = (
    "12/8/2026 23:14:31.385-5  COMBATANT_INFO,Player-0001-00000001,0,165,77,287,85,129,0,15,0,0,0,0,0,0,0,0,0"
    ",0,0,0,0,0,4704,1486,[(105706,130435,5),(105626,130350,5),(105628,130352,1),(105705,130434,2),(105699,13"
    "0428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(105625,130349,1),(105627,130351,5),(11087"
    "4,137872,2),(105630,130354,3),(110878,137876,1),(105634,130358,3)],(0,0,0,0),[(275006,46,(),(),()),(1071"
    "1,44,(),(),()),(287014,46,(),(),()),(6125,1,(),(),()),(275005,46,(866,0,0),(),()),(250558,35,(),(),()),("
    "9625,37,(8487,0,0),(),()),(19509,42,(8204,0,0),(),()),(9388,42,(),(12748),()),(287012,45,(927,0,0),(),()"
    "),(275043,45,(),(),()),(275000,45,(),(),()),(280766,33,(),(),()),(3456,30,(),(),()),(279884,42,(247,0,0)"
    ",(),()),(279886,42,(853,0,0),(),()),(275051,46,(463,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-0"
    "001-00000001,1224697,1,Player-0001-00000001,1249519,1,Player-0001-00000001,1243969,1],1,0,0,0"
)
NOV18 = (
    "11/18/2026 00:29:33.708-5  COMBATANT_INFO,Player-0001-00000001,0,115,49,163,61,86,0,0,10,7,7,7,0,0,0,0,0"
    ",0,0,0,0,0,2105,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105625,130349,1),(105699,13"
    "0428,2),(105703,130432,3),(105638,130362,3),(105632,130356,2),(110874,137872,1)],(0,0,0,0),[(14753,33,()"
    ",(),()),(277204,23,(),(),()),(273028,33,(),(),()),(6125,1,(),(),()),(250489,20,(246,0,0),(),()),(250558,"
    "35,(),(),()),(274161,34,(),(),()),(273042,33,(),(),()),(3835,33,(924,0,0),(),()),(6595,28,(),(12752),())"
    ",(6414,29,(),(),()),(273031,32,(),(),()),(280766,33,(),(),()),(276895,30,(),(),()),(271719,33,(247,0,0),"
    "(),()),(271216,22,(250,0,0),(),()),(6694,35,(66,0,0),(),()),(0,0,(),(),()),(0,0,(),(),())],[Player-0001-"
    "00000001,1224697,1],1,0,0,0"
)
# Old Serra'kis in Blackfathom Deeps (13 Nov, level 26): the one aura, Blessing of Blackfathom (8733), has the
# null GUID as its caster.
SERRAKIS = (
    "11/13/2026 00:44:54.902-5  COMBATANT_INFO,Player-0001-00000001,0,98,39,127,52,60,0,0,0,0,0,0,0,0,0,0,0,0,"
    "0,0,0,0,1729,1486,[(105706,130435,5),(105626,130350,5),(105705,130434,2),(105703,130432,3),(105699,130428"
    ",2)],(0,0,0,0),[(3732,30,(),(),()),(277204,23,(),(),()),(270024,27,(),(),()),(6125,1,(),(),()),(250489,20"
    ",(),(),()),(271201,20,(),(),()),(1943,19,(),(),()),(271211,22,(),(),()),(286981,21,(924,0,0),(),()),(888,"
    "27,(),(),()),(6414,29,(),(),()),(281673,28,(),(),()),(0,0,(),(),()),(0,0,(),(),()),(6614,28,(),(12753),()"
    "),(271216,22,(250,0,0),(),()),(6320,26,(),(),()),(0,0,(),(),()),(0,0,(),(),())],[0000000000000000,8733,1]"
    ",1,0,0,0"
)
# A group member's line from the Zarmok encounter, GUID replaced.
GROUP_LINE = (
    "12/6/2026 23:40:15.232-5  COMBATANT_INFO,Player-0000-0000BEEF,0,63,57,156,227,398,0,0,0,0,0,0,0,0,0,0,0,"
    "0,0,0,0,0,1640,1487,[(105867,130596,3),(105833,130562,5),(105857,130586,2),(105850,130579,2),(105829,130"
    "558,2),(110855,137847,5),(105863,130592,5),(105860,130589,3),(105862,130591,1),(105858,130587,3),(105853"
    ",130582,5),(105852,130581,1)],(0,0,0,0),[(7470,42,(),(12720),()),(10769,41,(),(),()),(4197,36,(),(),()),"
    "(53,1,(),(),()),(9415,47,(857,0,0),(),()),(274605,40,(),(),()),(9851,37,(),(12747),()),(9454,32,(8204,0,"
    "0),(),()),(9448,34,(8734,0,0),(),()),(9823,31,(1887,0,0),(12749),()),(275043,45,(),(),()),(270081,44,(),"
    "(),()),(280766,33,(),(),()),(276895,30,(),(),()),(274613,40,(),(),()),(274606,41,(723,0,0),(),()),(0,0,("
    "),(),()),(4547,40,(),(),()),(0,0,(),(),())],[Player-0000-0000BEEF,1249520,1,Player-0000-0000BEEF,1243969"
    ",1],1,0,0,0"
)

# 6 Dec 2026, Krol'dok Stronghold: the Zarmok and Mugg encounters, lines between you and the bosses only.
MINI_LOG = [
    ("12/6/2026 20:24:02.626-5  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,1"
     "8"),
    "12/6/2026 23:15:04.560-5  ZONE_CHANGE,3039,\"Krol'dok Stronghold\",1",
    ("12/6/2026 23:40:12.459-5  SPELL_CAST_SUCCESS,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x8"
     "0000000,0000000000000000,nil,0x80000000,0x80000000,20307,\"Seal of the Crusader\",0x2,Player-0001-00000001"
     ",0000000000000000,4439,4826,854,95,3148,0,0,28,0,1807,2264,125,-7505.12,-4082.24,1415,4.6909,40"),
    ("12/6/2026 23:40:15.230-5  SPELL_CAST_SUCCESS,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x8"
     "0000000,Creature-0-6822-3039-157509-258972-00001632BB,\"Twilight Commander Zarmok\",0x10a48,0x80000001,202"
     "71,\"Judgement\",0x2,Player-0001-00000001,0000000000000000,4504,4826,854,95,3148,0,0,28,0,1724,2264,70,-75"
     "12.45,-4093.64,1415,4.0901,40"),
    "12/6/2026 23:40:15.232-5  ENCOUNTER_START,3452,\"Twilight Commander Zarmok\",1,5,3039",
    ZARMOK,
    GROUP_LINE,
    ("12/6/2026 23:40:17.881-5  SWING_MISSED,Creature-0-6822-3039-157509-258972-00001632BB,\"Twilight Commander"
     " Zarmok\",0x10a48,0x80000001,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,DODGE,1"),
    ("12/6/2026 23:40:17.881-5  SWING_MISSED,Creature-0-6822-3039-157509-258972-00001632BB,\"Twilight Commander"
     " Zarmok\",0x10a48,0x80000001,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,DODGE,nil"),
    ("12/6/2026 23:40:19.887-5  SWING_DAMAGE,Creature-0-6822-3039-157509-258972-00001632BB,\"Twilight Commander"
     " Zarmok\",0x10a48,0x80000001,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,Creature-"
     "0-6822-3039-157509-258972-00001632BB,0000000000000000,13187,15617,195,0,2414,0,0,0,1,0,0,0,-7509.38,-409"
     "2.35,1415,0.9740,43,12,182,-1,1,0,45,34,nil,nil,nil"),
    ("12/6/2026 23:40:19.887-5  SWING_DAMAGE,Creature-0-6822-3039-157509-258972-00001632BB,\"Twilight Commander"
     " Zarmok\",0x10a48,0x80000001,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,Creature-"
     "0-6822-3039-157509-258972-00001632BB,0000000000000000,13187,15617,195,0,2414,0,0,0,1,0,0,0,-7509.38,-409"
     "2.35,1415,0.9740,43,106,374,-1,1,0,45,34,nil,nil,nil"),
    "12/6/2026 23:40:33.143-5  ENCOUNTER_END,3452,\"Twilight Commander Zarmok\",1,5,1,17918",
    ("12/7/2026 00:12:36.180-5  SPELL_CAST_SUCCESS,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x8"
     "0000000,0000000000000000,nil,0x80000000,0x80000000,20307,\"Seal of the Crusader\",0x2,Player-0001-00000001"
     ",0000000000000000,5411,5411,856,89,4504,0,0,0,0,2099,2099,125,-6850.99,-4578.77,1415,6.1058,41"),
    "12/7/2026 00:12:40.235-5  ENCOUNTER_START,3451,\"Overseer Mugg\",1,5,3039",
    MUGG,
    ("12/7/2026 00:12:40.300-5  SPELL_CAST_SUCCESS,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x8"
     "0000000,Creature-0-6822-3039-157509-258968-00001632BB,\"Overlord Mugg\",0x10a48,0x80000000,20271,\"Judgemen"
     "t\",0x2,Player-0001-00000001,0000000000000000,5411,5411,856,89,4504,0,0,0,0,2016,2099,70,-6840.01,-4581.8"
     "5,1415,6.1372,41"),
    ("12/7/2026 00:12:42.720-5  SWING_MISSED,Creature-0-6822-3039-157509-258968-00001632BB,\"Overlord Mugg\",0x1"
     "0a48,0x80000000,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,MISS,nil"),
    ("12/7/2026 00:12:43.224-5  SWING_DAMAGE,Creature-0-6822-3039-157509-258968-00001632BB,\"Overlord Mugg\",0x1"
     "0a48,0x80000000,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000,Creature-0-6822-3039-"
     "157509-258968-00001632BB,0000000000000000,22917,24020,221,0,2742,0,0,0,1,0,0,0,-6838.98,-4581.14,1415,2."
     "8127,45,103,315,-1,1,0,0,32,nil,nil,nil"),
    "12/7/2026 00:13:09.578-5  ENCOUNTER_END,3451,\"Overseer Mugg\",1,5,1,29345",
]
ZARMOK_AT, MUGG_AT = MINI_LOG.index(ZARMOK), MINI_LOG.index(MUGG)

# 23 Nov 2026, Scarlet Monastery (lines 1, 43913, 43915, 43927 and 43928 of that log): a Tomb Fiend's swing at you
# (SWING_DAMAGE carries the Tomb Fiend's advanced block, SWING_DAMAGE_LANDED yours), then fire damage to your
# companion pet, Mini Diablo, and to you, 0.327 s later. Only your GUID and creatures' appear.
DIABLO = "Creature-0-6822-129-182893-272328-00000512F1"
NOV23 = [
    "11/23/2026 21:53:27.597-5  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18",
    ("11/23/2026 23:40:08.751-5  SWING_DAMAGE,Creature-0-6822-129-182893-7349-000185151C,\"Tomb Fiend\",0xa48,0x"
     "80000000,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000002,Creature-0-6822-129-182893-7"
     "349-000185151C,0000000000000000,1706,1745,142,0,1387,0,0,0,1,0,0,0,2525.64,856.57,0,1.1275,35,39,70,-1,1,0"
     ",0,0,nil,nil,nil"),
    ("11/23/2026 23:40:08.751-5  SWING_DAMAGE_LANDED,Creature-0-6822-129-182893-7349-000185151C,\"Tomb Fiend\",0"
     "xa48,0x80000000,Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000002,Player-0001-00000001,"
     "0000000000000000,2549,2832,643,49,2789,0,0,0,0,1617,1991,0,2529.83,858.75,0,0.1639,34,39,70,-1,1,0,0,0,nil"
     ",nil,nil"),
    ("11/23/2026 23:40:09.078-5  ENVIRONMENTAL_DAMAGE,0000000000000000,nil,0x80000000,0x80000000,Creature-0-6822"
     "-129-182893-272328-00000512F1,\"Mini Diablo\",0x1111,0x80000000,Creature-0-6822-129-182893-272328-00000512"
     "F1,Player-0001-00000001,1727,1737,125,0,1607,0,0,0,1,0,0,0,2528.92,857.36,0,0.8515,34,Fire,10,10,0,4,0,0,0"
     ",nil,nil,nil"),
    ("11/23/2026 23:40:09.078-5  ENVIRONMENTAL_DAMAGE,0000000000000000,nil,0x80000000,0x80000000,Player-0001-000"
     "00001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000002,Player-0001-00000001,0000000000000000,2537,2832,643,"
     "49,2789,0,0,0,0,1617,1991,0,2530.60,859.82,0,0.1639,34,Fire,12,12,0,4,0,0,0,nil,nil,nil"),
]
DIABLO_AT, FIRE_AT = 3, 4


def constants():
    """The settings with the character of the sample lines, also on a PC whose config/local.yaml names another."""
    return dict(combatlog_lines.read_constants(), character={"guid": ME})


def body(line):
    """A log line without its timestamp."""
    return line.split("  ", 1)[1]


def parsed(line):
    return combatant_info.parse_combatant_info(body(line))


def items_by_slot(rec):
    return {it["slot"]: it for it in rec["items"]}


def ranks(rec):
    return {t["node_id"]: t["rank"] for t in rec["talents"]}


class ParseBracketedTest(unittest.TestCase):
    def test_nesting_and_types(self):
        self.assertEqual(combatant_info.parse_bracketed("A,[(1,2),(3)],(),[],x-1,-5"),
                         ["A", [(1, 2), (3,)], (), [], "x-1", -5])

    def test_guid_stays_a_string(self):
        self.assertEqual(combatant_info.parse_bracketed("COMBATANT_INFO,Player-0001-00000001,0,4504"),
                         ["COMBATANT_INFO", ME, 0, 4504])
        # only integers without leading zeros become int: the null GUID stays a string
        self.assertEqual(combatant_info.parse_bracketed("[0000000000000000,8733,1],007,-0"),
                         [["0000000000000000", 8733, 1], "007", 0])

    def test_empty_values(self):
        self.assertEqual(combatant_info.parse_bracketed("a,,b"), ["a", "", "b"])
        self.assertEqual(combatant_info.parse_bracketed("a,"), ["a", ""])
        self.assertEqual(combatant_info.parse_bracketed("(,)"), [("", "")])
        self.assertEqual(combatant_info.parse_bracketed(""), [])

    def test_unbalanced_or_unseparated(self):
        for bad in ("[(1,2]", "(1", "1)", "[1](2)", "a[1]", "[1,(2]),3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                combatant_info.parse_bracketed(bad)


class CombatantInfoTest(unittest.TestCase):
    """Real lines of Phiir's (the configured character)."""

    def test_mugg_stats_match_the_sheet(self):
        rec = parsed(MUGG)
        self.assertEqual(rec["guid"], ME)
        self.assertEqual(rec["faction"], 0)
        # Character sheet of 7 Dec (model/forever_prot_weights_model.py): Str 179, Agi 73, Int 81, Spi 126,
        # armor 4504. Stamina 325 is the sheet's 284 plus the group's Blood Pact.
        self.assertEqual(rec["stats"], dict(strength=179, agility=73, stamina=325, intellect=81, spirit=126))
        self.assertEqual(rec["armor"], 4504)
        self.assertEqual(rec["spec_id"], 1486)          # the specializationID in the probe's item strings
        self.assertEqual(list(rec["ratings"]), list(combatant_info.CI_RATINGS))
        self.assertEqual({k: v for k, v in rec["ratings"].items() if v}, {"parry": 15})  # probe: CR_PARRY 15
        self.assertEqual(rec["pvp_talents"], [0, 0, 0, 0])
        self.assertEqual([rec[k] for k in combatant_info.CI_TAIL], [1, 0, 0, 0])
        self.assertEqual(rec["auras"], [dict(source_guid=ME, spell_id=s, value=1)
                                        for s in (1224697, 1249520, 1243969)])

    def test_mugg_talents_match_the_probe(self):
        rec = parsed(MUGG)
        # probe-0.1.3: 14 ranked nodes, 37 points (Prot 25, Ret 12), ranks 5,5,4,3,3,3,3,2,2,2,2,1,1,1
        self.assertEqual(len(rec["talents"]), 14)
        self.assertEqual(rec["talent_points"], 37)
        self.assertEqual(sorted((t["rank"] for t in rec["talents"]), reverse=True),
                         [5, 5, 4, 3, 3, 3, 3, 2, 2, 2, 2, 1, 1, 1])
        self.assertEqual(rec["talents"][0], dict(node_id=105706, entry_id=130435, rank=5))
        self.assertEqual(ranks(rec)[105627], 4)       # Reckoning 4/5, the probe's only 4-rank talent

    def test_mugg_items(self):
        rec = parsed(MUGG)
        by = items_by_slot(rec)
        self.assertEqual(sorted(by), list(range(1, 18)))   # 18 (ranged) and 19 (tabard) are empty
        # probe-0.1.3: item:279886:853:... (Sacrificial Sword, item level 42), item:275051:463:... (Twilight
        # Barrier, item level 46)
        self.assertEqual(by[16], dict(slot=16, item_id=279886, item_level=42, enchants=[853, 0, 0],
                                      bonus_ids=[], gem_ids=[]))
        self.assertEqual(by[17], dict(slot=17, item_id=275051, item_level=46, enchants=[463, 0, 0],
                                      bonus_ids=[], gem_ids=[]))
        # Krol'dok Warplate Gauntlets; ENCHANT_APPLIED "Strength +7" on item 287012 at 23:50:15
        self.assertEqual((by[10]["item_id"], by[10]["enchants"]), (287012, [927, 0, 0]))
        self.assertEqual((by[4]["item_id"], by[4]["item_level"], by[4]["enchants"]), (6125, 1, []))   # shirt
        self.assertEqual(by[9]["bonus_ids"], [12748])

    def test_temporary_enchant(self):
        # Shadow Oil (ENCHANT_REMOVED from item 279886 at 23:44:51): logged at Grox (23:19), gone by Nar'gurk
        self.assertEqual(items_by_slot(parsed(GROX))[16]["enchants"], [853, 25, 0])
        self.assertEqual(items_by_slot(parsed(NARGURK))[16]["enchants"], [853, 0, 0])

    def test_reckoning_gains_a_rank_per_level(self):
        self.assertEqual((parsed(REVELOSH)["talent_points"], ranks(parsed(REVELOSH))[105627]), (36, 3))   # level 45
        self.assertEqual((parsed(GROX)["talent_points"], ranks(parsed(GROX))[105627]), (37, 4))           # level 46
        self.assertEqual((parsed(DEC8_MUGG)["talent_points"], ranks(parsed(DEC8_MUGG))[105627]), (38, 5))  # 47

    def test_block_and_crit_ratings(self):
        rec = parsed(NOV18)
        self.assertEqual({k: v for k, v in rec["ratings"].items() if v},
                         dict(block=10, crit_melee=7, crit_ranged=7, crit_spell=7))

    def test_aura_from_the_null_guid(self):
        rec = parsed(SERRAKIS)
        self.assertEqual(rec["auras"], [dict(source_guid="0000000000000000", spell_id=8733, value=1)])
        self.assertEqual((rec["talent_points"], rec["armor"], rec["stats"]["stamina"]), (17, 1729, 127))
        self.assertEqual(sorted(items_by_slot(rec)), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17])

    def test_group_member_line(self):
        rec = combatant_info.parse_combatant_info(body(GROUP_LINE))
        self.assertEqual((rec["guid"], rec["spec_id"], rec["armor"]), (OTHER, 1487, 1640))
        self.assertEqual(rec["stats"]["spirit"], 398)
        self.assertEqual({a["source_guid"] for a in rec["auras"]}, {OTHER})

    def test_changed_layouts_are_refused(self):
        b = body(MUGG)
        cases = {
            "tail missing": b.rsplit(",", 4)[0],
            "one field more": b + ",0",
            "text in a stat": b.replace(",179,73,", ",x,73,", 1),
            "talent of two": b.replace("(105706,130435,5)", "(105706,130435)", 1),
            "item of four": b.replace("(279886,42,(853,0,0),(),())", "(279886,42,(853,0,0),())", 1),
            "auras in pairs": b.replace(f"[{ME},1224697,1,{ME},1249520,1,{ME},1243969,1]", f"[{ME},1224697]", 1),
            "other event": b.replace("COMBATANT_INFO", "COMBATANT_INF0", 1),
            "unbalanced": b.replace("(0,0,0,0)", "(0,0,0,0", 1),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertNotEqual(text, b)
                with self.assertRaises(ValueError):
                    combatant_info.parse_combatant_info(text)

    def test_changes_between_encounters(self):
        self.assertEqual(combatant_info.combatant_changes(parsed(REVELOSH), parsed(GROX)),
                         ["talent node 105627 rank 3 -> 4", "slot 11 item 9588 -> 275043",
                          "slot 12 item 270081 -> 9588", "slot 16 enchants [853, 0, 0] -> [853, 25, 0]",
                          "slot 17 item 6694 -> 275051"])
        self.assertEqual(combatant_info.combatant_changes(parsed(ZARMOK), parsed(NARGURK)),
                         ["slot 3 item 7718 -> 287014", "slot 10 item 14949 -> 287012",
                          "slot 12 item 9588 -> 275000", "slot 16 enchants [853, 25, 0] -> [853, 0, 0]"])
        self.assertEqual(combatant_info.combatant_changes(parsed(MUGG), parsed(MUGG)), [])

    def test_same_item_or_talent_node_can_change(self):
        before = parsed(MUGG)
        after = parsed(MUGG)
        talent = after["talents"][0]
        old_entry = talent["entry_id"]
        talent["entry_id"] += 1
        items_by_slot(after)[16]["gem_ids"] = [101]
        self.assertEqual(combatant_info.combatant_changes(before, after),
                         [f"talent node {talent['node_id']} entry {old_entry} -> {old_entry + 1}",
                          "slot 16 gem ids [] -> [101]"])


class LogTest(unittest.TestCase):
    """Base: writes log text to a temporary folder."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="fpl-parse-")
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def write_log(self, lines, name="WoWCombatLog-120626_202402.txt"):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(lines) + "\n")
        return path

    def parse(self, lines):
        pr = combatlog_pulls.Parser(constants(), combatant=True)
        pulls = pr.run(self.write_log(lines))
        return pr, pulls

    def main(self, *args, lines=MINI_LOG):
        log, out = self.write_log(lines), os.path.join(self.dir, "pulls.json")
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            with mock.patch.object(pc, "read_constants", constants):
                pc.main([log, "--out", out, *args])
        with open(out, encoding="utf-8") as fh:
            return so.getvalue(), se.getvalue(), json.load(fh)


class ParserEncounterTest(LogTest):
    def test_encounters(self):
        pr, pulls = self.parse(MINI_LOG)
        z, m = pr.encounters
        self.assertEqual({k: z[k] for k in ("index", "encounter_id", "name", "difficulty_id", "group_size",
                                            "instance_id", "zone", "start", "end", "kill", "fight_time_ms")},
                         dict(index=0, encounter_id=3452, name="Twilight Commander Zarmok", difficulty_id=1,
                              group_size=5, instance_id=3039, zone="Krol'dok Stronghold",
                              start="2026-12-06T23:40:15.232", end="2026-12-06T23:40:33.143", kill=True,
                              fight_time_ms=17918))
        self.assertEqual((m["encounter_id"], m["name"], m["kill"], m["fight_time_ms"]),
                         (3451, "Overseer Mugg", True, 29345))
        self.assertEqual(pr.stats["combatant_errors"], [])

    def test_combatant_is_yours(self):
        pr, _ = self.parse(MINI_LOG)
        z, m = pr.encounters
        self.assertEqual(z["combatant"]["guid"], ME)          # the group member's line is skipped
        self.assertEqual((z["combatant"]["time"], z["combatant"]["encounter_id"], z["combatant"]["encounter"]),
                         ("2026-12-06T23:40:15.232", 3452, "Twilight Commander Zarmok"))
        self.assertEqual(m["combatant"]["stats"]["stamina"], 325)
        self.assertEqual({k: m["combatant"][k] for k in parsed(MUGG)}, parsed(MUGG))

    def test_advanced_block_at_the_start(self):
        pr, _ = self.parse(MINI_LOG)
        z, m = pr.encounters
        # Judgement cast 2 ms before ENCOUNTER_START; Seal of the Crusader cast 4.055 s before it
        self.assertEqual(z["me_at_start"], dict(hp=4504, hp_max=4826, ap=854, sp=95, armor=3148, mana=1724,
                                                mana_max=2264, adv_level=40))
        self.assertEqual(z["me_at_start_age_s"], 0.002)
        self.assertEqual(m["me_at_start"], dict(hp=5411, hp_max=5411, ap=856, sp=89, armor=4504, mana=2099,
                                                mana_max=2099, adv_level=41))
        self.assertEqual(m["me_at_start_age_s"], 4.055)

    def test_level_46_relations(self):
        """docs/parser-validation.md: at level 46 the log's max HP is 536 + 15 x Stamina, its max mana
        884 + 15 x Intellect, and its armor the COMBATANT_INFO armor."""
        pr, _ = self.parse(MINI_LOG)
        for enc in pr.encounters:
            me, c = enc["me_at_start"], enc["combatant"]
            with self.subTest(enc["name"]):
                self.assertEqual(me["hp_max"], 536 + 15 * c["stats"]["stamina"])
                self.assertEqual(me["mana_max"], 884 + 15 * c["stats"]["intellect"])
                self.assertEqual(me["armor"], c["armor"])

    def test_pulls_overlapping_the_encounter(self):
        pr, pulls = self.parse(MINI_LOG)
        z, m = pr.encounters
        self.assertEqual(len(pulls), 2)
        # The Zarmok pull opened on a Judgement cast 2 ms before ENCOUNTER_START, so its `encounter` is
        # empty; the overlap still links it.
        self.assertIsNone(pulls[0]["encounter"])
        self.assertEqual(z["pulls"], [0])
        self.assertEqual(pulls[1]["encounter"], "Overseer Mugg")
        self.assertEqual(m["pulls"], [1])
        self.assertFalse(any("combatant" in p for p in pulls))   # only main(--combatant) attaches it

    def test_no_encounter_end(self):
        pr, _ = self.parse([ln for ln in MINI_LOG if "ENCOUNTER_END,3451" not in ln])
        m = pr.encounters[1]
        self.assertEqual((m["end"], m["t_end"], m["kill"], m["fight_time_ms"]), (None, None, None, None))
        self.assertEqual(m["pulls"], [1])

    def test_unclosed_encounter_does_not_take_a_later_pull(self):
        # Keep the encounter and snapshot, but remove its end and all of its own combat events.
        # Even in the same zone, Overseer Mugg's later pull belongs to the next encounter.
        lines = [ln for ln in MINI_LOG if "Twilight Commander Zarmok" not in ln or "ENCOUNTER_START" in ln]
        pr, _ = self.parse(lines)
        self.assertEqual(pr.encounters[0]["pulls"], [])
        self.assertEqual(len(pr.encounters[1]["pulls"]), 1)

    def test_end_of_another_encounter_is_ignored(self):
        # A delayed end for Zarmok must not mark Mugg as killed.
        delayed_end = next(ln for ln in MINI_LOG if "ENCOUNTER_END,3452" in ln)
        delayed_end = MINI_LOG[MUGG_AT].partition("  ")[0] + "  " + body(delayed_end)
        lines = MINI_LOG[:MUGG_AT + 1] + [delayed_end] + MINI_LOG[MUGG_AT + 1:]
        pr, _ = self.parse(lines)
        self.assertEqual(pr.encounters[1]["fight_time_ms"], 29345)
        self.assertIn("encounter end for 3452 does not match open encounter 3451",
                      pr.stats["combatant_errors"][0])

    def test_damaged_timestamp_or_empty_payload_is_counted(self):
        lines = MINI_LOG + ["bad timestamp  SPELL_DAMAGE,abc", "12/7/2026 00:13:20.000-5  "]
        pr, pulls = self.parse(lines)
        self.assertEqual(pr.stats["bad_lines"], 2)
        self.assertEqual(len(pulls), 2)

    def test_bad_or_stray_lines_are_reported_not_used(self):
        truncated = MINI_LOG[MUGG_AT].rsplit(",", 4)[0]
        lines = MINI_LOG[:MUGG_AT] + [truncated] + MINI_LOG[MUGG_AT + 1:]
        pr, _ = self.parse(lines)
        self.assertIsNone(pr.encounters[1]["combatant"])
        self.assertEqual(pr.stats["combatant_errors"], ["2026-12-07T00:12:40: 30 fields, expected 34 (ignored)"])
        # a second line for you in one encounter, and one outside an encounter
        lines = MINI_LOG[:MUGG_AT + 1] + [MINI_LOG[MUGG_AT]] + MINI_LOG[MUGG_AT + 1:] + [MINI_LOG[MUGG_AT]]
        pr, _ = self.parse(lines)
        self.assertEqual(pr.encounters[1]["combatant"]["stats"]["strength"], 179)
        self.assertEqual(pr.stats["combatant_errors"],
                         ["2026-12-07T00:12:40: a second line for you in one encounter (ignored)",
                          "2026-12-07T00:12:40: a line outside an encounter (ignored)"])


class CliTest(LogTest):
    def test_default_output_is_unchanged(self):
        out, err, doc = self.main()
        self.assertEqual(out, "")
        self.assertEqual(set(doc), {"schema_version", "generated", "source", "gap_s", "logs", "filters", "pulls"})
        self.assertEqual(len(doc["pulls"]), 2)
        self.assertFalse(any("combatant" in p for p in doc["pulls"]))
        self.assertNotIn("COMBATANT_INFO", err)
        self.assertIn("wrote 2 pulls to", err)

    def test_combatant_flag(self):
        out, err, doc = self.main("--combatant")
        z, m = doc["encounters"]
        self.assertEqual((z["log"], z["name"], z["pulls"], m["name"], m["pulls"]),
                         ("WoWCombatLog-120626_202402.txt", "Twilight Commander Zarmok", [0], "Overseer Mugg", [1]))
        self.assertEqual(m["combatant"]["stats"], dict(strength=179, agility=73, stamina=325, intellect=81,
                                                       spirit=126))
        self.assertEqual(doc["pulls"][0]["combatant"], z["combatant"])
        self.assertEqual(doc["pulls"][1]["combatant"], m["combatant"])
        self.assertIn("wrote 2 pulls and 2 boss encounters to", err)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith(f"COMBATANT_INFO of {ME} at boss encounters"))
        self.assertEqual(lines[2], "WoWCombatLog-120626_202402.txt:")
        row = lines[4].split()
        self.assertEqual(row[:6], ["2026-12-07", "00:12:40", "Overseer", "Mugg", "kill", "1"])
        self.assertEqual(row[6:], ["179", "73", "325", "81", "126", "4504", "1486", "37", "5411", "89", "856",
                                   "2099", "parry", "15"])
        self.assertEqual(lines[5], "    changed: slot 1 item 10763 -> 275006; slot 3 item 7718 -> 287014; "
                                   "slot 10 item 14949 -> 287012; slot 12 item 9588 -> 275000; "
                                   "slot 16 enchants [853, 25, 0] -> [853, 0, 0]")
        self.assertEqual(lines[3].split()[-1], "-")      # Zarmok: no ratings above 0

    def test_filters_apply_to_encounters(self):
        _, _, doc = self.main("--combatant", "--since", "2026-12-07T00:00")
        self.assertEqual([e["name"] for e in doc["encounters"]], ["Overseer Mugg"])
        _, _, doc = self.main("--combatant", "--zone", "Uldaman")
        self.assertEqual(doc["encounters"], [])

    def test_encounter_without_your_line(self):
        lines = [ln for ln in MINI_LOG if ln != MINI_LOG[ZARMOK_AT]]
        out, _, doc = self.main("--combatant", lines=lines)
        self.assertIsNone(doc["encounters"][0]["combatant"])
        self.assertNotIn("combatant", doc["pulls"][0])
        self.assertTrue(out.splitlines()[3].endswith("no COMBATANT_INFO line for you"))
        self.assertNotIn("changed:", out)

    def test_warnings_only_with_the_flag(self):
        lines = list(MINI_LOG)
        lines[MUGG_AT] = lines[MUGG_AT].rsplit(",", 4)[0]
        _, err, _ = self.main(lines=lines)
        self.assertNotIn("COMBATANT_INFO", err)
        _, err, doc = self.main("--combatant", lines=lines)
        self.assertIn("WARNING COMBATANT_INFO 2026-12-07T00:12:40: 30 fields, expected 34 (ignored)", err)
        self.assertIsNone(doc["encounters"][1]["combatant"])


class EnvironmentalDamageTest(LogTest):
    """ENVIRONMENTAL_DAMAGE: base fields, the advanced block, the type, then the damage suffix. Reading the type
    first stopped the parser at your pet's line: the owner field in its block, your GUID, was taken for the block's
    unit, and `Fire` for your level."""

    def events(self, lines):
        pr = combatlog_pulls.Parser(constants())
        return pr, list(combatlog_lines.iter_events(self.write_log(lines), pr.stats))

    def test_layout(self):
        pr, evs = self.events(NOV23)
        pet, me = evs[DIABLO_AT], evs[FIRE_AT]
        self.assertEqual((pet.ev, pet.dst, pet.dst_name, pet.spell_name),
                         ("ENVIRONMENTAL_DAMAGE", DIABLO, "Mini Diablo", "Fire"))
        self.assertEqual(len(pet.adv), combatlog_lines.ADV_N)
        self.assertEqual([pet.adv[i] for i in (combatlog_lines.A_GUID, combatlog_lines.A_OWNER, combatlog_lines.A_HP,
                                               combatlog_lines.A_HPMAX, combatlog_lines.A_ARMOR,
                                               combatlog_lines.A_LEVEL)],
                         [DIABLO, ME, "1727", "1737", "1607", "34"])
        self.assertEqual(combatlog_lines.damage_fields(pet.sfx), dict(amount=10, base=10, school=4,
            resisted=0, blocked=0,
                                                         absorbed=0, crit=False, glancing=False, crushing=False))
        self.assertEqual([me.adv[i] for i in (combatlog_lines.A_GUID, combatlog_lines.A_OWNER, combatlog_lines.A_HP,
                                              combatlog_lines.A_HPMAX, combatlog_lines.A_POW,
                                              combatlog_lines.A_POWMAX)],
                         [ME, "0000000000000000", "2537", "2832", "1617", "1991"])
        self.assertEqual((me.spell_name, combatlog_lines.damage_fields(me.sfx)["amount"]), ("Fire", 12))
        self.assertEqual(pr.stats["unexpected_layout"], {})

    def test_your_pets_line_doesnt_stop_the_parser(self):
        pr, pulls = self.parse([NOV23[0], NOV23[DIABLO_AT]])     # ValueError ('Fire') before the fix
        self.assertEqual((pulls, pr.me_state, pr.unit_info), ([], None, {}))

    def test_left_out_of_pulls_and_your_state(self):
        """docs/tools/capture.md: environmental damage doesn't open or extend a pull, isn't incoming damage, and its
        advanced
        block isn't read into your HP and mana."""
        pr, pulls = self.parse([NOV23[0], NOV23[FIRE_AT]])
        self.assertEqual((pulls, pr.me_state), ([], None))
        pr, pulls = self.parse(NOV23)
        (p,) = pulls
        self.assertEqual(p["t_end"], p["t_start"])               # the swing's time, not the fire's
        self.assertEqual((p["health"]["min"], p["mana"]["end"]), (2549, 1617))   # SWING_DAMAGE_LANDED, not 2537
        self.assertEqual((pr.me_state["hp"], pr.me_state["t"]), (2549, p["t_start"]))
        self.assertEqual(list(p["attackers"]), ["Creature-0-6822-129-182893-7349-000185151C"])
        self.assertEqual((p["incoming_melee"]["none"], p["incoming_spells"]), ({"hit": 1}, {}))
        self.assertNotIn(DIABLO, pr.unit_info)

    def test_unexpected_type_is_reported(self):
        pr, pulls = self.parse([NOV23[0], NOV23[DIABLO_AT].replace(",Fire,", ",", 1)])
        self.assertEqual(pr.stats["unexpected_layout"], {"ENVIRONMENTAL_DAMAGE (type)": 1})
        self.assertEqual((pulls, pr.me_state), ([], None))


GUARD = "Creature-0-6822-209-1000-7272-00001632BB,\"Sandfury Guardian\",0x10a48,0x80000000"
GUARD2 = "Creature-0-6822-209-1000-7272-00001632BC,\"Sandfury Guardian\",0x10a48,0x80000000"
PHIIR = "Player-0001-00000001,\"Phiir-Gravesworn-Normal-US\",0x511,0x80000000"
GUARD_BLOCK = "{},0000000000000000,2000,2000,150,0,1800,0,0,0,1,0,0,0,-6800.00,-2890.00,1446,1.0000,45"


class HiddenBlocks(LogTest):
    """A block whose remainder Light's Fury absorbs is logged as SWING_MISSED ABSORB. The lines follow the log's
    layout with made-up units and numbers. In the 8 Dec log the spike follows the absorbed swing by 0.009 to
    0.038 s (docs/parser-validation.md)."""

    @staticmethod
    def at(ms, body):
        return f"12/8/2026 21:00:{ms // 1000:02d}.{ms % 1000:03d}-5  {body}"

    def absorbed(self, ms, mob=GUARD):
        return self.at(ms, f"SWING_MISSED,{mob},{PHIIR},ABSORB,nil,150,150,nil")

    def blocked(self, ms, mob=GUARD):
        adv = GUARD_BLOCK.format(mob.split(",")[0])
        return self.at(ms, f"SWING_DAMAGE,{mob},{PHIIR},{adv},60,150,-1,1,0,45,0,nil,nil,nil")

    def special_blocked(self, ms, mob=GUARD):
        adv = GUARD_BLOCK.format(PHIIR.split(",")[0])
        return self.at(ms, f"SPELL_DAMAGE,{mob},{PHIIR},11976,\"Strike\",0x1,{adv},90,200,-1,1,0,45,0,nil,nil,nil,ST")

    def spike(self, ms, mob=GUARD):
        adv = GUARD_BLOCK.format(mob.split(",")[0])
        return self.at(ms, f"DAMAGE_SHIELD,{PHIIR},{mob},9784,\"Mithril Shield Spike\",0x1,{adv},"
                           "18,18,-1,1,0,0,0,nil,nil,nil,ST")

    def outcomes(self, *lines):
        pr, pulls = self.parse([MINI_LOG[0], *lines])
        self.assertEqual(pr.stats["unexpected_layout"], {})
        (p,) = pulls
        return p

    def test_an_opening_hit_keeps_the_reading_but_restores_pre_hit_health(self):
        hit = self.special_blocked(1000).replace(",2000,2000,", ",1500,2000,")
        p = self.outcomes(hit)
        self.assertEqual(p["health"]["start"], 1590)
        self.assertEqual(p["health"]["min"], 1500)
        self.assertEqual(p["me_at_start"]["hp"], 1500)
        lethal = hit.replace(",1500,2000,", ",0,2000,").replace(",90,200,-1,", ",90,200,30,")
        self.assertEqual(self.outcomes(lethal)["health"]["start"], 60)
        self.assertEqual(self.outcomes(self.special_blocked(1000))["health"]["start"], 2000)
        self.assertIsNone(self.outcomes(self.blocked(1000))["health"]["start"])

    def test_a_fully_absorbed_crit_does_not_consume_the_next_spike(self):
        critical = self.absorbed(1000).removesuffix("nil") + "1"
        p = self.outcomes(critical, self.absorbed(1010), self.spike(1040))
        self.assertEqual(p["incoming_melee"]["none"], {"crit_absorbed": 1, "block_absorbed": 1})
        self.assertEqual(p["incoming_landed"][0], [0, 150, 0, 150, "none", "crit_absorbed"])

    def test_a_spike_after_a_full_absorb_makes_it_a_block(self):
        p = self.outcomes(self.absorbed(1000), self.spike(1040))
        self.assertEqual(p["incoming_melee"]["none"], {"block_absorbed": 1})
        self.assertEqual([r[5] for r in p["incoming_landed"]], ["block_absorbed"])
        self.assertEqual(p["abilities"]["Mithril Shield Spike"]["hits"], 1)

    def test_a_full_absorb_without_a_spike_stays_an_absorb(self):
        late = self.outcomes(self.absorbed(1000), self.spike(1200))        # 0.2 s after: past the window
        self.assertEqual(late["incoming_melee"]["none"], {"absorb_full": 1})
        other = self.outcomes(self.absorbed(1000), self.spike(1040, GUARD2))   # the spike hit another attacker
        self.assertEqual(other["incoming_melee"]["none"], {"absorb_full": 1})
        self.assertEqual([r[5] for r in other["incoming_landed"]], ["absorb_full"])

    def test_a_spike_goes_to_the_block_the_log_shows_first(self):
        """One spike per block: the spike that answers a logged block or a blocked special is not also read as a
        block of the absorbed swing beside it."""
        p = self.outcomes(self.blocked(1000), self.absorbed(1010), self.spike(1040))
        self.assertEqual(p["incoming_melee"]["none"], {"block_partial": 1, "absorb_full": 1})
        p = self.outcomes(self.special_blocked(1000), self.absorbed(1010), self.spike(1040))
        self.assertEqual(p["incoming_melee"]["none"], {"absorb_full": 1})
        p = self.outcomes(self.blocked(1000), self.absorbed(1010), self.spike(1040), self.spike(1045))
        self.assertEqual(p["incoming_melee"]["none"], {"block_partial": 1, "block_absorbed": 1})

    def test_hidden_blocks_count_in_the_block_rate(self):
        lines = [self.blocked(1000), self.spike(1030), self.absorbed(3000), self.spike(3030), self.absorbed(5000),
                 self.at(7000, f"SWING_MISSED,{GUARD},{PHIIR},DODGE,nil")]
        pr, pulls = self.parse([MINI_LOG[0], *lines])
        s = combat_summary.summarize(pulls, constants())
        self.assertEqual(s["block_by_state"]["none"]["blocks"], 2)
        self.assertEqual(s["block_by_state"]["none"]["n"], 4)
        self.assertEqual(s["incoming_table_pct"], {"absorb_full": 25.0, "block_absorbed": 25.0,
                                                   "block_partial": 25.0, "dodge": 25.0})

    def test_no_spike_name_or_window_leaves_the_table_alone(self):
        consts = constants()
        consts["pulls"] = dict(consts["pulls"], spike_after_block_s=None)
        pr = combatlog_pulls.Parser(consts)
        (p,) = pr.run(self.write_log([MINI_LOG[0], self.absorbed(1000), self.spike(1040)]))
        self.assertEqual(p["incoming_melee"]["none"], {"absorb_full": 1})


class SwingsFromBehind(LogTest):
    """Each enemy swing is placed in front of you or behind you from the positions in the advanced blocks. The lines
    follow the log's layout with made-up units and numbers; you stand at (0, 0)."""

    at = staticmethod(HiddenBlocks.at)

    def me(self, ms, facing=0.0):
        """Your own swing: its advanced block is yours."""
        adv = f"{ME},0000000000000000,5000,5000,700,60,4500,0,0,0,0,2000,2100,0,0.00,0.00,1446,{facing:.4f},47"
        return self.at(ms, f"SWING_DAMAGE,{PHIIR},{GUARD},{adv},100,120,-1,1,0,0,0,nil,nil,nil")

    @staticmethod
    def mob_at(mob, x, y):
        return f"{mob.split(',')[0]},0000000000000000,2000,2000,150,0,1800,0,0,0,1,0,0,0,{x:.2f},{y:.2f},1446,1.0000,45"

    def hit(self, ms, x, y, mob=GUARD, blocked=0):
        return self.at(ms, f"SWING_DAMAGE,{mob},{PHIIR},{self.mob_at(mob, x, y)},60,150,-1,1,0,{blocked},0,nil,nil,nil")

    def missed(self, ms, kind, mob=GUARD):
        tail = "ABSORB,nil,150,150,nil" if kind == "ABSORB" else f"{kind},nil"
        return self.at(ms, f"SWING_MISSED,{mob},{PHIIR},{tail}")

    def spike(self, ms, x, y, mob=GUARD):
        """The spike's advanced block is the attacker's."""
        return self.at(ms, f"DAMAGE_SHIELD,{PHIIR},{mob},9784,\"Mithril Shield Spike\",0x1,{self.mob_at(mob, x, y)},"
                           "18,18,-1,1,0,0,0,nil,nil,nil,ST")

    def arcs(self, *lines):
        pr, pulls = self.parse([MINI_LOG[0], *lines])
        self.assertEqual(pr.stats["unexpected_layout"], {})
        (p,) = pulls
        return p, {side: p["incoming_arc"][side]["none"] for side in combat_summary.ARCS}

    def test_an_attacker_within_90_degrees_of_your_facing_is_in_front(self):
        p, arcs = self.arcs(self.me(1000), self.hit(1100, 3, 0), self.hit(1200, 0.5, 3, GUARD2))     # 0 and 80 degrees
        self.assertEqual(arcs, {"front": {"hit": 2}, "behind": {}})
        p, arcs = self.arcs(self.me(1000), self.hit(1100, -3, 0), self.hit(1200, -0.5, -3, GUARD2))  # 180 and 99
        self.assertEqual(arcs, {"front": {}, "behind": {"hit": 2}})
        self.assertEqual([side for _, side in p["_swing_sides"]], [True, True])
        self.assertEqual(p["incoming_melee"]["none"], {"hit": 2})

    def test_your_facing_turns_the_arc(self):
        up = 1.5708                                                   # facing +y
        p, arcs = self.arcs(self.me(1000, up), self.hit(1100, 0, 3), self.hit(1200, 0, -3, GUARD2))
        self.assertEqual(arcs, {"front": {"hit": 1}, "behind": {"hit": 1}})

    def test_a_swing_takes_each_units_nearest_position_in_time(self):
        """A missed swing has no advanced block: the attacker's nearest one places it. Your own nearest block can
        be the SWING_DAMAGE_LANDED line that follows the swing."""
        p, arcs = self.arcs(self.me(1000), self.hit(1100, -3, 0), self.missed(1400, "MISS"), self.me(2400),
                            self.hit(2500, 3, 0), self.missed(2800, "DODGE"))
        self.assertEqual(arcs, {"front": {"hit": 1, "dodge": 1}, "behind": {"hit": 1, "miss": 1}})
        p, arcs = self.arcs(self.hit(1000, -3, 0), self.me(1040))
        self.assertEqual(arcs, {"front": {}, "behind": {"hit": 1}})

    LIMIT = round(1000 * constants()["pulls"]["position_max_age_s"])       # ms

    def test_positions_further_away_than_the_limit_leave_the_swing_unplaced(self):
        late = 1200 + self.LIMIT
        p, arcs = self.arcs(self.me(1000), self.hit(1100, 3, 0),
                            self.hit(late, 3, 0),                   # yours: 0.2 s over the limit before, 0.4 s after
                            self.me(late + self.LIMIT + 400),
                            self.missed(late + self.LIMIT + 450, "PARRY"))    # the attacker's: 0.45 s over, before
        self.assertEqual(arcs, {"front": {"hit": 1}, "behind": {}})
        self.assertEqual(p["incoming_melee"]["none"], {"hit": 2, "parry": 1})
        consts = constants()
        consts["pulls"] = dict(consts["pulls"], position_max_age_s=None)
        (p,) = combatlog_pulls.Parser(consts).run(self.write_log([MINI_LOG[0], self.me(1000), self.hit(1100, 3, 0)]))
        self.assertEqual((p["incoming_arc"]["front"]["none"], p["incoming_melee"]["none"]), ({}, {"hit": 1}))

    def test_a_hidden_block_is_counted_where_the_attacker_stood(self):
        p, arcs = self.arcs(self.me(1000), self.hit(1100, 3, 0, blocked=45), self.spike(1130, 3, 0),
                            self.missed(1500, "ABSORB"), self.spike(1530, 3, 0))
        self.assertEqual(arcs, {"front": {"block_partial": 1, "block_absorbed": 1}, "behind": {}})
        self.assertEqual(p["incoming_melee"]["none"], {"block_partial": 1, "block_absorbed": 1})

    def test_the_summary_gives_the_share_from_behind_and_the_front_block_rate(self):
        lines = [self.me(1000), self.hit(1100, 3, 0, blocked=45), self.hit(1200, 3, 0), self.missed(1300, "DODGE"),
                 self.hit(1400, -3, 0, GUARD2), self.hit(1600 + self.LIMIT, 3, 0)]     # the last one is unplaced
        pr, pulls = self.parse([MINI_LOG[0], *lines])
        s = combat_summary.summarize(pulls, constants())
        self.assertEqual(s["incoming_arc"], dict(
            front=dict(n=3, blocks=1, miss=0, dodge=1, parry=0), behind=dict(n=1, blocks=0, miss=0, dodge=0, parry=0),
            placed=4, behind_share_pct=25.0, behind_share_se_pct=21.65))
        self.assertEqual((s["block_by_state"]["none"]["n"], s["block_by_state"]["none"]["blocks"]), (5, 1))
        self.assertEqual((s["block_by_state_front"]["none"]["n"], s["block_by_state_front"]["none"]["blocks"]), (3, 1))

    def test_pulls_parsed_before_this_have_no_arc(self):
        pr, pulls = self.parse([MINI_LOG[0], self.me(1000), self.hit(1100, 3, 0)])
        del pulls[0]["incoming_arc"]
        s = combat_summary.summarize(pulls, constants())
        self.assertEqual((s["incoming_arc"], s["block_by_state_front"]), ({}, {}))


SCARAB = "Creature-0-6822-209-1000-7269-00001632C1,\"Scarab\",0xa28,0x80000000"


class NeutralCreatures(LogTest):
    """A creature with the neutral reaction bit (0x20) keeps that bit while it fights. In the 8 Dec log
    Zul'Farrak's Scarabs swing at you with flags 0xa28 and 0x10a28 (docs/parser-validation.md). The lines follow
    the log's layout with made-up units and numbers."""

    guid = SCARAB.split(",")[0]

    def test_reaction_bits(self):
        for flags, fights in (("0xa48", True), ("0x10a48", True), ("0xa28", True), ("0x10a28", True),
                              ("0xa18", False), ("0x1111", False), ("nil", False)):
            self.assertEqual(combatlog_lines.is_hostile_npc(self.guid, flags), fights, flags)
        self.assertFalse(combatlog_lines.is_hostile_npc("Player-6925-0A0B0C0D", "0x548"),
                         "a hostile player is not a creature")

    def test_its_swings_and_your_hits_on_it_are_in_the_pull(self):
        at, adv = HiddenBlocks.at, GUARD_BLOCK.format(self.guid)
        pr, pulls = self.parse([
            MINI_LOG[0],
            at(1000, f"SWING_MISSED,{SCARAB},{PHIIR},DODGE,nil"),
            at(2000, f"SWING_DAMAGE,{SCARAB},{PHIIR},{adv},60,150,-1,1,0,45,0,nil,nil,nil"),
            at(2030, f"DAMAGE_SHIELD,{PHIIR},{SCARAB},9784,\"Mithril Shield Spike\",0x1,{adv},"
                     "18,18,-1,1,0,0,0,nil,nil,nil,ST")])
        self.assertEqual(pr.stats["unexpected_layout"], {})
        (p,) = pulls
        self.assertEqual({g: a["swings"] for g, a in p["attackers"].items()}, {self.guid: 2})
        self.assertEqual(p["incoming_melee"]["none"], {"dodge": 1, "block_partial": 1})
        self.assertEqual(p["abilities"]["Mithril Shield Spike"]["hits"], 1)
        self.assertAlmostEqual(p["duration_s"], 1.03)

    def test_a_friendly_creature_opens_no_pull(self):
        pet = SCARAB.replace("0xa28", "0x1111")
        pr, pulls = self.parse([MINI_LOG[0], HiddenBlocks.at(1000, f"SWING_MISSED,{pet},{PHIIR},DODGE,nil")])
        self.assertEqual(pulls, [])


class FearsOnYou(LogTest):
    """Fears an enemy puts on you (constants fears): counted per pull with the seconds they last. Princess Theradras's
    Repulsive Gaze (21869) in the log's aura layout, with made-up units and times."""

    def aura(self, ms, ev, spell=21869, name="Repulsive Gaze", src=GUARD):
        return HiddenBlocks.at(ms, f"{ev},{src},{PHIIR},{spell},\"{name}\",0x1,DEBUFF")

    def test_fear_seconds_in_the_pull(self):
        at = HiddenBlocks.at
        pr, pulls = self.parse([
            MINI_LOG[0],
            at(1000, f"SWING_MISSED,{GUARD},{PHIIR},DODGE,nil"),
            self.aura(2000, "SPELL_AURA_APPLIED"),
            self.aura(3500, "SPELL_AURA_REMOVED"),
            # not a fear: an ordinary debuff is not counted
            self.aura(4000, "SPELL_AURA_APPLIED", spell=6533, name="Net"),
            self.aura(5000, "SPELL_AURA_REMOVED", spell=6533, name="Net"),
            at(6000, f"SWING_MISSED,{GUARD},{PHIIR},DODGE,nil")])
        (p,) = pulls
        self.assertEqual((p["fears"], p["feared_s"]), (1, 1.5))

    def test_a_fear_still_on_you_counts_to_the_pull_end(self):
        at = HiddenBlocks.at
        pr, pulls = self.parse([
            MINI_LOG[0],
            at(1000, f"SWING_MISSED,{GUARD},{PHIIR},DODGE,nil"),
            self.aura(2000, "SPELL_AURA_APPLIED"),
            at(4000, f"SWING_MISSED,{GUARD},{PHIIR},DODGE,nil")])
        (p,) = pulls
        self.assertEqual((p["fears"], p["feared_s"]), (1, 2.0))


if __name__ == "__main__":
    unittest.main()
