"""Seal of Light, Judgement of Light and Seal of Justice in model/pull_sim.py: heal rates, the stun, the judgement's
replacement of the others, the priority's rules for them, and the seal comparison's orders and tooltip parsing."""
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import checkout_paths  # noqa: F401  (the checkout root on the import path)
from pipeline import live_encounters as le
from model import pull_sim as ps
from pipeline import seal_comparison as sc
from test_pull_sim import SPELLS, mobs, one, setup

SEAL_SPELLS = dict(SPELLS, **{ps.LIGHT: ps.Spell(cost=140), ps.JUSTICE_SEAL: ps.Spell(cost=138)})
HEAL, JUDGED = 53.0, 34.0


def seal_setup(char=None, **kw):
    return replace(setup(char=dict(dict(MANA=1e7), **(char or {})), **kw), spells=SEAL_SPELLS, light_seal_heal=HEAL,
                   light_judged_heal=JUDGED, justice_stun_seconds=2.0, seal_seconds=10000.0)


def landed(r):
    return r.counts["out_hit"] + r.counts["out_crit"] + r.counts["out_glance"]


class SealOfLight(unittest.TestCase):
    def test_heals_per_landed_swing_without_crits(self):
        s = seal_setup()
        s = replace(s, char=dict(s.char, HOLY_CRIT=50.0))
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=3000.0), max_seconds=3000.0)
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.LIGHT))
        n = landed(r)
        self.assertGreater(n, 1000)
        healed = r.healing[ps.LIGHT]
        self.assertEqual(healed % HEAL, 0.0)                 # whole heals: no critical heal
        self.assertAlmostEqual(healed, n * ps.LIGHT_SEAL_CHANCE * HEAL, delta=4 * HEAL * (n * 0.25) ** 0.5)
        self.assertEqual(r.counts["seal_hits"], 0)

    def test_judgement_of_light_heals_and_is_replaced_by_crusader(self):
        s = seal_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=3000.0), max_seconds=3000.0)
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.LIGHT), casts=[(0.5, ps.JUDGE, None), (1.0, ps.FURY, None)])
        n = landed(r)
        self.assertAlmostEqual(r.healing["Judgement of Light"], n * ps.LIGHT_JUDGED_CHANCE * JUDGED,
                               delta=4 * JUDGED * (n * 0.25) ** 0.5)
        casts = [(0.5, ps.JUDGE, None), (1.0, ps.CRUSADER, None), (2.0, ps.JUDGE, None), (3.0, ps.FURY, None)]
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.LIGHT), casts=casts)
        self.assertLessEqual(r.healing.get("Judgement of Light", 0.0), 2 * JUDGED)

    def test_runs_without_the_new_seals_are_unchanged(self):
        enc = ps.Encounter(mobs=mobs(2, leave=60.0), max_seconds=60.0)
        policy = ps.Priority((ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND))
        plain = one(setup(), enc, policy=policy, seed=3)
        with_spells = one(replace(seal_setup(), char=setup().char, seal_seconds=30.0), enc, policy=policy, seed=3)
        self.assertEqual(plain.threat, with_spells.threat)
        self.assertEqual(plain.taken, with_spells.taken)


class SealOfJustice(unittest.TestCase):
    def test_stuns_at_five_per_minute_and_stops_swings(self):
        s = seal_setup()
        enc = ps.Encounter(mobs=mobs(1, leave=3000.0), max_seconds=3000.0)
        r = one(s, enc, ps.Start(mana=0.0, seal=ps.JUSTICE_SEAL))
        n = landed(r)
        rate = ps.JUSTICE_SEAL_PPM * s.char["SPEED"] / 60 * (1 - ps.JUSTICE_MISS)
        self.assertAlmostEqual(r.counts["seal_stuns"], n * rate, delta=4 * (n * rate) ** 0.5)
        fury = one(replace(s, justice_stun_seconds=0.0), enc, ps.Start(mana=0.0, seal=ps.JUSTICE_SEAL))
        self.assertLess(r.counts["swings_in"], fury.counts["swings_in"])

    def test_priority_never_judges_justice(self):
        s = seal_setup()
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=60.0), max_seconds=60.0)
        r = one(s, enc, ps.Start(mana=5000.0, seal=ps.JUSTICE_SEAL), policy=ps.Priority((ps.JUDGE, ps.STRIKE)))
        self.assertEqual(sum(1 for _, n in r.casts if n == ps.JUDGE), 0)


class LightOpener(unittest.TestCase):
    def test_light_then_judgement_then_fury(self):
        s = replace(seal_setup(), seal_seconds=30.0)
        enc = ps.Encounter(mobs=mobs(1, swing=0.0, leave=60.0), max_seconds=60.0)
        order = le.with_seal((ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY, ps.GROUND), "light opener")
        r = one(s, enc, ps.Start(mana=5000.0, seal=ps.FURY), policy=ps.Priority(order))
        names = [n for _, n in r.casts if n in (ps.LIGHT, ps.JUDGE, ps.FURY)]
        first_light = names.index(ps.LIGHT)
        self.assertEqual(names[first_light:first_light + 3], [ps.LIGHT, ps.JUDGE, ps.FURY])
        self.assertEqual(names.count(ps.LIGHT), 1)           # the judgement stays up on the one enemy
        self.assertGreater(r.healing.get("Judgement of Light", 0.0), 0.0)


class LightWhenLow(unittest.TestCase):
    def test_light_only_under_the_line_and_kept_there(self):
        s = replace(seal_setup(), seal_seconds=30.0)
        order = le.with_seal((ps.JUDGE, ps.SHIELD, ps.STRIKE, ps.FURY), "light low")
        policy = ps.Priority(order, below={ps.LIGHT: 0.5})
        sim = SimpleNamespace(now=0.0, spells=s.spells, mana=5000.0, engaged=1, health=900.0, max_hp=1000.0,
                              seal=ps.FURY, seal_end=20.0, seal_lock=False, crusader_on_target=lambda: False,
                              crusader_target=lambda: True, light_on_target=lambda: True,
                              wisdom_on_target=lambda: False)
        self.assertFalse(policy.wants(sim, ps.LIGHT))
        sim.health = 400.0
        self.assertTrue(policy.wants(sim, ps.LIGHT))          # even with Judgement of Light already up
        sim.seal = ps.LIGHT
        self.assertFalse(policy.wants(sim, ps.FURY))
        sim.health = 600.0
        self.assertTrue(policy.wants(sim, ps.FURY))


class Comparison(unittest.TestCase):
    def test_orders(self):
        order = (ps.JUDGE, ps.SHIELD, ps.FURY, ps.GROUND)
        self.assertEqual(le.with_seal(order, "light"), (ps.JUDGE, ps.SHIELD, ps.LIGHT, ps.GROUND))
        self.assertEqual(le.with_seal(order, "justice"), (ps.JUDGE, ps.SHIELD, ps.JUSTICE_SEAL, ps.GROUND))
        self.assertEqual(le.with_seal(order, "light opener"), (ps.LIGHT,) + order)

    def test_tooltips(self):
        light = ("Fills the Paladin with divine light for 30 sec, giving each melee attack a chance to heal the "
                 "Paladin for 53.  Only one Seal can be active on the Paladin at any one time.\r\n\r\nUnleashing "
                 "this Seal's energy will judge an enemy for 40 sec, granting melee attacks made against the judged "
                 "enemy a chance of healing the attacker for 34.")
        justice = ("Fills the Paladin with the spirit of justice for 30 sec, giving each melee attack a chance to "
                   "stun for 2 sec.")
        ch = SimpleNamespace(spells={ps.LIGHT: dict(mana_cost=140, tooltip=light),
                                     ps.JUSTICE_SEAL: dict(mana_cost=138, tooltip=justice)})
        spells, fields = le.seal_setup(ch)
        self.assertEqual(spells[ps.LIGHT].cost, 140)
        self.assertEqual(spells[ps.JUSTICE_SEAL].cost, 138)
        self.assertEqual(fields, dict(light_seal_heal=53.0, light_judged_heal=34.0, light_seconds=40.0,
                                      justice_stun_seconds=2.0))
        self.assertEqual(le.seal_setup(SimpleNamespace(spells={})), ({}, {}))


ME = "Player-6925-003DB1F8"
MOB = "Creature-0-6822-3039-157509-258972-00001632BB"
ADV = "0000000000000000,13187,15617,195,0,2414,0,0,0,1,0,0,0,-7509.38,-4092.35,1415,0.9740,43"


def swing(stamp, dst, name, flags, amount):
    return (f"12/6/2026 23:40:{stamp}-5  SWING_DAMAGE,{MOB},\"Zarmok\",0x10a48,0x80000001,{dst},\"{name}\",{flags},"
            f"0x80000000,{MOB},{ADV},{amount},{amount},-1,1,0,0,0,nil,nil,nil")


class Sacrifice(unittest.TestCase):
    def test_moves_up_to_45_of_each_party_hit(self):
        lines = [swing("10.000", ME, "Phiir", "0x511", 300),
                 swing("11.000", "Player-6925-00000001", "John-Gravesworn", "0x512", 120),
                 swing("12.000", "Player-6925-00000001", "John-Gravesworn", "0x512", 30),
                 swing("13.000", "Player-6925-00000002", "Stranger", "0x548", 200),   # not in the party
                 swing("40.000", "Player-6925-00000001", "John-Gravesworn", "0x512", 500)]   # after the pull
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "WoWCombatLog-120626_234000.txt"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            pulls = sc.sacrifice_rows([str(path)], ME)
        self.assertEqual(len(pulls), 1)
        p = pulls[0]
        self.assertEqual(p["taken"], 300)
        self.assertEqual(list(p["names"].values()), ["John"])
        self.assertEqual(sum(p["moved"].values()), 45 + 30)
        self.assertEqual(sum(p["damage"].values()), 150)
        self.assertIn("| John | 1 | 2 | 150 | 75 | 75 | 50.0% | 25.0% |", sc.sacrifice_report(pulls))

    def test_installed_order(self):
        text = ('{["kind"]="pack",["label"]="2-4 attackers",["lower_ranks"]={},["max"]=4,["min"]=2,'
                '["priority"]={"Judgement",\n"Holy Shield",\n"Seal of Fury"},["pulls"]=25,["reserve_shield"]=true}')
        self.assertEqual(sc.installed_order(text, "2-4 attackers"),
                         ((ps.JUDGE, ps.SHIELD, ps.FURY), True))
        self.assertIsNone(sc.installed_order(text, "5+ attackers"))


if __name__ == "__main__":
    unittest.main()
