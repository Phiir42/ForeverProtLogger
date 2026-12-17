"""Cleanse in the pull simulator, the debuff scan of combat logs and the Cleanse comparison's pieces."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

import checkout_paths  # noqa: F401
from pipeline import cleanse_comparison as cc
from pipeline import debuff_scan as scan
from model import pull_sim as ps
from test_pull_sim import mobs, one, setup

ME = "Player-6925-003DB1F8"
PRIEST = "Player-6925-004D7177"
SPIDER = "Creature-0-6831-1-106641-1234-000020AD80"


def periodic(stamp, dst, amount, spell=(13298, "Poison", "0x8")):
    # Advanced logging: the info block after the spell is the target's; field 31 is the amount.
    info = [dst, "0000000000000000", "2000", "3000", "100", "50", "900", "0", "0", "0", "0", "100", "100", "0",
            "1.0", "2.0", "1443", "0.5", "50"]
    return (f'{stamp}  SPELL_PERIODIC_DAMAGE,{SPIDER},"Putridus Trickster",0xa48,0x0,{dst},"X",0x511,0x0,'
            f'{spell[0]},"{spell[1]}",{spell[2]},' + ",".join(info) + f",{amount},{amount},-1,8,0,0,0,nil,nil,nil,ST")


def aura(stamp, event, dst, flags="0x511", spell=(13298, "Poison", "0x8")):
    return (f'{stamp}  {event},{SPIDER},"Putridus Trickster",0xa48,0x0,{dst},"X",{flags},0x0,'
            f'{spell[0]},"{spell[1]}",{spell[2]},DEBUFF')


LOG = [
    '12/14/2026 22:00:00.000-5  ZONE_CHANGE,349,"Maraudon",1',
    aura("12/14/2026 22:00:01.000-5", "SPELL_AURA_APPLIED", ME),
    periodic("12/14/2026 22:00:04.000-5", ME, 60),
    periodic("12/14/2026 22:00:07.000-5", ME, 60),
    aura("12/14/2026 22:00:08.000-5", "SPELL_AURA_REMOVED", ME),
    # On the priest: Dispel Magic tells nothing about a poison, Cure Poison does.
    aura("12/14/2026 22:00:10.000-5", "SPELL_AURA_APPLIED", PRIEST, flags="0x512"),
    f'12/14/2026 22:00:11.000-5  SPELL_DISPEL,{PRIEST},"John",0x512,0x0,{PRIEST},"John",0x512,0x0,'
    '526,"Cure Poison",0x8,13298,"Poison",8,DEBUFF',
    aura("12/14/2026 22:00:11.001-5", "SPELL_AURA_REMOVED", PRIEST, flags="0x512"),
    # A stranger outdoors is not in the group.
    aura("12/14/2026 22:00:12.000-5", "SPELL_AURA_APPLIED", "Player-1-1", flags="0x548"),
    f'12/14/2026 22:00:13.000-5  SPELL_CAST_SUCCESS,{ME},"Phiir",0x511,0x0,{ME},"Phiir",0x511,0x0,'
    '4987,"Cleanse",0x2',
]


class DebuffScan(unittest.TestCase):
    def setUp(self):
        self.result = scan.scan(LOG, ME)

    def test_effects_on_the_group_with_their_ticks(self):
        effects = self.result["effects"]
        self.assertEqual(len(effects), 2)
        mine = next(e for e in effects if e["on_me"])
        self.assertEqual(mine["ticks"], [(3.0, 60), (6.0, 60)])
        self.assertEqual((mine["end"] - mine["t"], mine["zone"]), (7.0, "Maraudon"))
        theirs = next(e for e in effects if not e["on_me"])
        self.assertEqual(theirs["dispelled"], "Cure Poison")
        self.assertEqual(self.result["casts"][0]["spell"], "Cleanse")

    def test_dispel_type_from_the_narrowest_dispeller(self):
        types = scan.dispel_types(self.result["dispels"])
        self.assertEqual(types, {13298: "Poison"})
        self.assertEqual(scan.dispel_types([dict(removed_id=1, spell="Purify"), dict(removed_id=1, spell="Cleanse")]),
                         {1: "Poison/Disease"})
        self.assertTrue(scan.removable("Poison"))
        self.assertTrue(scan.removable("Poison/Disease", "Purify"))
        self.assertFalse(scan.removable("Poison/Disease/Magic", "Purify"))
        self.assertFalse(scan.removable("Magic", "Purify"))
        self.assertFalse(scan.removable("Curse"))

    def test_summary_uses_whole_effects_on_you(self):
        rows = scan.summarize([self.result], scan.dispel_types(self.result["dispels"]))
        (row,) = rows
        self.assertEqual((row["on_me"], row["on_group"], row["dispelled"]), (1, 1, 1))
        self.assertEqual((row["damage"], row["ticks"], row["first_tick"], row["interval"]), (120, 2, 3.0, 3.0))
        self.assertTrue(row["cleanse"] and row["purify"] and row["sample_on_me"])


class DispelInTheSimulator(unittest.TestCase):
    def setUp(self):
        sheet = setup()
        self.sheet = replace(sheet, spells={**sheet.spells, cc.CLEANSE: ps.Spell(cost=79, dispel=True)})
        effect = (2.0, ((5.0, 100.0), (8.0, 100.0), (11.0, 100.0)))
        self.encounter = ps.Encounter(mobs=mobs(1, speed=60), max_seconds=12, dispellable=(effect,))

    def test_a_dispel_ends_the_later_ticks(self):
        # Light's Fury absorbs part of each tick, so the totals are compared, not the tick sizes.
        kept = one(self.sheet, self.encounter)
        cut = one(self.sheet, self.encounter, casts=[(6.0, cc.CLEANSE, None)])
        self.assertGreater(kept.taken["other"], 150)
        self.assertLess(cut.taken["other"], 100.5)
        self.assertEqual((cut.counts["dispelled"], cut.paid >= 79), (1, True))

    def test_a_dispel_before_the_effect_lands_does_nothing(self):
        early = one(self.sheet, self.encounter, casts=[(1.0, cc.CLEANSE, None)])
        self.assertEqual(early.counts["dispelled"], 0)
        self.assertAlmostEqual(early.taken["other"], one(self.sheet, self.encounter).taken["other"])

    def test_the_policy_casts_only_while_the_effect_runs(self):
        base = ps.Priority([ps.JUDGE])
        r = one(self.sheet, self.encounter, policy=cc.CleanseFirst(base, cc.CLEANSE, 2.0))
        times = [t for t, n in r.casts if n == cc.CLEANSE]
        self.assertEqual(len(times), 1)
        self.assertGreaterEqual(times[0], 2.0 + ps.REACTION)
        self.assertLess(r.taken["other"], one(self.sheet, self.encounter, policy=base).taken["other"])
        none = one(self.sheet, replace(self.encounter, dispellable=()), policy=cc.CleanseFirst(base, cc.CLEANSE, 2.0))
        self.assertFalse([n for _, n in none.casts if n == cc.CLEANSE])


class ComparisonPieces(unittest.TestCase):
    def test_ticks_from_a_summary_row(self):
        row = dict(ticks=4.4, damage=240.0, first_tick=3.0, interval=3.0)
        self.assertEqual(cc.ticks_of(row), ((3.0, 60.0), (6.0, 60.0), (9.0, 60.0), (12.0, 60.0)))
        self.assertEqual(cc.ticks_of(dict(row, damage=0)), ())

    def test_highest_learned_dispel(self):
        ch = SimpleNamespace(spells={"Purify": dict(mana_cost=40, gcd=1.5)})
        self.assertEqual(cc.spell_for(ch), ("Purify", ps.Spell(cost=40, gcd=1.5, dispel=True)))
        ch.spells["Cleanse"] = dict(mana_cost=79, gcd=1.5)
        self.assertEqual(cc.spell_for(ch)[0], "Cleanse")
        with self.assertRaises(ValueError):
            cc.spell_for(SimpleNamespace(spells={}))


if __name__ == "__main__":
    unittest.main()
