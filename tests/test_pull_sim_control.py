"""Hammer of Justice, Exorcism and dispels in the pull simulator, and the debuff reader the condition shares use."""
from dataclasses import replace
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model import pull_sim as ps
from pipeline import debuff_lines
from pipeline import pull_replay as replay
from test_pull_sim import mobs, one, setup

CLEANSE = "Cleanse"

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


class Stun(unittest.TestCase):
    def setUp(self):
        self.stun = ps.Spell(cost=68, cooldown=60, stun_seconds=5)
        self.sheet = setup()
        self.sheet = replace(self.sheet, spells={**self.sheet.spells, ps.JUSTICE: self.stun})

    def test_an_overdue_swing_resumes_once_and_only_on_its_target(self):
        encounter = ps.Encounter(mobs=mobs(2, speed=2), max_seconds=5.1)
        r = one(self.sheet, encounter, casts=[(0, ps.JUSTICE, 1)])
        self.assertEqual(r.by_mob[1]["swings"], 1)
        self.assertGreaterEqual(r.by_mob[0]["swings"], 2)
        self.assertEqual(r.paid, 68)
        earlier = one(self.sheet, replace(encounter, max_seconds=4.99), casts=[(0, ps.JUSTICE, 1)])
        self.assertEqual(earlier.by_mob[1]["swings"], 0)

    def test_a_stun_delay_cannot_match_a_dispelled_effect_index(self):
        sheet = replace(self.sheet, spells={**self.sheet.spells, "Cleanse": ps.Spell(cost=79, dispel=True)})
        # The first effect has expired. Cleanse removes effect 1 before the enemy's
        # 4-second hit is delayed by 1 second to the end of Hammer of Justice.
        encounter = ps.Encounter(mobs=mobs(swing_times=(), other_hits=((4, 300),)), max_seconds=7,
                                 dispellable=((0, ((1, 2),)), (1, ((6, 100),))))
        casts = [(0, ps.JUSTICE, 0), (2, "Cleanse", None)]
        with mock.patch.object(ps, "JUSTICE_MISS", 0), mock.patch.object(ps, "JUSTICE_HALF", 0):
            result = one(sheet, encounter, casts=casts)
            expected = one(sheet, replace(encounter, dispellable=encounter.dispellable[:1]), casts=casts)
        self.assertEqual(result.counts["dispelled"], 1)
        self.assertGreater(expected.taken["other"], 0)
        self.assertEqual(result.taken["other"], expected.taken["other"])

    def test_stun_delays_recorded_actions_and_keeps_their_gaps(self):
        fixed = ps.Encounter(mobs=mobs(swing_times=(1, 3, 5), other_hits=((2, 50),)), max_seconds=20)
        with mock.patch.object(ps, "JUSTICE_MISS", 0), mock.patch.object(ps, "JUSTICE_HALF", 0):
            r = one(self.sheet, fixed, casts=[(0, ps.JUSTICE, 0)])
            self.assertEqual((r.counts["swings_in"], r.counts["stuns"]), (3, 1))
            self.assertGreater(r.taken["other"], 0)
            # The first swing comes on release at 5 s and the next two 2 s apart after it.
            short = one(self.sheet, replace(fixed, max_seconds=8.5), casts=[(0, ps.JUSTICE, 0)])
            self.assertEqual(short.counts["swings_in"], 2)
            self.assertGreater(short.taken["other"], 0)
            self.assertEqual(one(self.sheet, replace(fixed, max_seconds=5.5), casts=[(0, ps.JUSTICE, 0)])
                             .taken["other"], 0)
            self.assertTrue(one(self.sheet, fixed, policy=ps.Priority([ps.JUSTICE])).casts)
            # A recorded stun is already in the logged times, so a replayed cast on that enemy changes nothing.
            logged = replace(fixed, mobs=mobs(swing_times=(1, 3, 5), stuns=((0, 5),)))
            self.assertEqual(one(self.sheet, replace(logged, max_seconds=5.5), casts=[(0, ps.JUSTICE, 0)])
                             .counts["swings_in"], 3)
            # A heal the stunned enemy casts on another enemy waits for the release too.
            sim = ps.Pull(self.sheet, ps.Encounter(mobs=mobs(2), max_seconds=9), ps.Start(mana=2000))
            sim.state = [1, 1]
            sim.stunned_until[1] = 5.0
            self.assertTrue(sim._held(1, 2.0, ps.EV_HEAL, (0, 100, 1)))
            self.assertIn((5.0, ps.EV_HEAL, (0, 100, 1, 3.0)), [(e[0], e[2], e[3]) for e in sim.heap])
            self.assertFalse(sim._held(0, 2.0, ps.EV_HEAL, (1, 100, 0)))
        slow = ps.Encounter(mobs=mobs(speed=60), max_seconds=6)
        # Seed zero puts the first swing at 14.28 seconds.
        self.assertEqual(one(self.sheet, slow, casts=[(0, ps.JUSTICE, 0)]).counts["swings_in"], 0)

    def test_a_held_ogre_contact_leaves_the_enemys_later_delays_alone(self):
        # Hammer of Justice at 0.5 s stuns until 6.5 s. The contact at 1 s waits for the release, but the hit at
        # 7 s, already after it, lands at 7 s with or without Ogre Dominance and its contact events.
        sheet = replace(self.sheet, spells={**self.sheet.spells, ps.JUSTICE: ps.Spell(cost=68, cooldown=60,
                                                                                         stun_seconds=6)})
        enc = ps.Encounter(mobs=mobs(swing_times=(), contacts=(1,), other_hits=((7, 500),), leave=9),
                           max_seconds=10, heal_per_second=0)
        with mock.patch.object(ps, "JUSTICE_MISS", 0), mock.patch.object(ps, "JUSTICE_HALF", 0):
            runs = [one(replace(sheet, ogre=ogre), enc, ps.Start(mana=2000, seal=None, health=1000),
                        casts=[(0.5, ps.JUSTICE, 0)]) for ogre in (None, ps.Ogre(3))]
        self.assertEqual(runs[1].counts["ogre_gains"], 1)
        self.assertEqual(runs[1].counts["ogre_seconds"], 9 - 6.5)   # the stack starts at the release
        self.assertEqual(runs[0].taken["other"], 500)
        self.assertEqual(runs[1].taken["other"], 500)

    def test_a_held_contact_takes_an_earlier_delay_and_waits_out_a_later_stun_without_adding(self):
        sim = ps.Pull(self.sheet, ps.Encounter(mobs=mobs(1), max_seconds=20), ps.Start(mana=2000))
        sim.state = [1]
        sim.delay[0] = 2.0          # an earlier stun moved this enemy's actions 2 s
        sim.stunned_until[0] = 5.0
        self.assertTrue(sim._held(0, 1.0, ps.EV_SPECIAL_CONTACT, (0,), passive=True))
        self.assertTrue(sim._held(0, 3.0, ps.EV_SPECIAL_CONTACT, (0, 2.0), passive=True))
        self.assertFalse(sim._held(0, 5.0, ps.EV_SPECIAL_CONTACT, (0, 4.0), passive=True))
        moved = sorted((e[0], e[3]) for e in sim.heap if e[2] == ps.EV_SPECIAL_CONTACT)
        self.assertEqual(moved, [(3.0, (0, 2.0)), (5.0, (0, 4.0))])
        self.assertEqual(sim.delay[0], 2.0)

    def test_active_debuff_suppresses_avoidance_but_not_misses(self):
        enc = ps.Encounter(mobs=mobs(stuns=((1, 3),)), max_seconds=5)
        for result in ("mob_parry", "mob_dodge", "own_miss"):
            table = ps.fixed_table(dict(self.sheet.values, **{result.upper(): 100}))
            sim = ps.Pull(replace(self.sheet, table=table), enc, ps.Start(100))
            sim.now = 2
            self.assertEqual(sim._melee_roll(0, False, .5), "miss" if result == "own_miss" else "hit")
            sim.now = 3
            self.assertEqual(sim._melee_roll(0, False, .5), result.split("_")[1])

    def test_only_closed_windows_match_the_target(self):
        def event(t, name, target="a", kind="DEBUFF"):
            return dict(name=ps.JUSTICE, event=name, t=t, target=target, kind=kind)
        trace = dict(aura_events=[event(0, "applied"), event(1, "applied", "b"),
                                  event(2, "removed", kind="BUFF"), event(3, "removed"),
                                  event(4, "removed", "c")])
        self.assertEqual(replay.recorded_stuns(trace), {"a": [(0, 3)]})


class Exorcism(unittest.TestCase):
    def setUp(self):
        self.spell = ps.Spell(cost=212, cooldown=15, holy_range=(300, 300))
        self.sheet = setup(char=dict(SP=70))
        self.sheet = replace(self.sheet, spells={**self.sheet.spells, ps.EXORCISM: self.spell})
        self.policy = ps.Priority([ps.EXORCISM])
        self.enc = ps.Encounter(mobs=mobs(creature_type="Undead"), max_seconds=1)

    def test_eligibility_depends_on_focus_not_other_enemies(self):
        for kind in ("Beast", "Humanoid", None, "<secret>"):
            enemies = mobs(creature_type=kind, leave=.5) + mobs(creature_type="Demon")
            r = one(self.sheet, replace(self.enc, mobs=enemies), policy=self.policy)
            self.assertEqual(r.casts, [(.5, ps.EXORCISM)])
            self.assertEqual(r.damage_by_source["exorcism"], 330)
        unknown = one(self.sheet, replace(self.enc, mobs=mobs()), policy=self.policy)
        self.assertEqual(unknown.paid, 0)

    def test_miss_costs_mana_and_critical_damage_uses_holy_threat(self):
        miss = replace(self.sheet, table=ps.fixed_table(dict(self.sheet.values, JUDGE_MISS=100)))
        r = one(miss, self.enc, policy=self.policy)
        self.assertEqual(r.paid, 212)
        self.assertEqual(r.damage_by_source["exorcism"], 0)
        crit = replace(self.sheet, char=dict(self.sheet.char, HOLY_CRIT=100))
        r = one(crit, self.enc, policy=self.policy)
        self.assertEqual(r.damage_by_source["exorcism"], 495)
        self.assertAlmostEqual(r.threat_by_source["exorcism"], 495 * ps.threat_multipliers(crit, True)["judgement"])

    def test_cooldown_and_global_cooldown(self):
        enc = replace(self.enc, max_seconds=15.1)
        r = one(self.sheet, enc, policy=ps.Priority([ps.EXORCISM, ps.STRIKE]))
        self.assertEqual([t for t, n in r.casts if n == ps.EXORCISM], [0, 15])
        self.assertEqual(r.casts[1], (1.5 * ps.gcd_scale(self.sheet.char), ps.STRIKE))


class DebuffLines(unittest.TestCase):
    def test_effects_on_the_group_with_their_ticks(self):
        result = debuff_lines.scan(LOG, ME)
        effects = result["effects"]
        self.assertEqual(len(effects), 2)
        mine = next(e for e in effects if e["on_me"])
        self.assertEqual(mine["ticks"], [(3.0, 60), (6.0, 60)])
        self.assertEqual((mine["end"] - mine["t"], mine["zone"]), (7.0, "Maraudon"))
        theirs = next(e for e in effects if not e["on_me"])
        self.assertEqual(theirs["dispelled"], "Cure Poison")
        self.assertEqual(result["casts"][0]["spell"], "Cleanse")


class DispelInTheSimulator(unittest.TestCase):
    def setUp(self):
        sheet = setup()
        self.sheet = replace(sheet, spells={**sheet.spells, CLEANSE: ps.Spell(cost=79, dispel=True)})
        effect = (2.0, ((5.0, 100.0), (8.0, 100.0), (11.0, 100.0)))
        self.encounter = ps.Encounter(mobs=mobs(1, speed=60), max_seconds=12, dispellable=(effect,))

    def test_a_dispel_ends_the_later_ticks(self):
        # Light's Fury absorbs part of each tick, so the totals are compared, not the tick sizes.
        kept = one(self.sheet, self.encounter)
        cut = one(self.sheet, self.encounter, casts=[(6.0, CLEANSE, None)])
        self.assertGreater(kept.taken["other"], 150)
        self.assertLess(cut.taken["other"], 100.5)
        self.assertEqual((cut.counts["dispelled"], cut.paid >= 79), (1, True))

    def test_a_dispel_before_the_effect_lands_does_nothing(self):
        early = one(self.sheet, self.encounter, casts=[(1.0, CLEANSE, None)])
        self.assertEqual(early.counts["dispelled"], 0)
        self.assertAlmostEqual(early.taken["other"], one(self.sheet, self.encounter).taken["other"])


if __name__ == "__main__":
    unittest.main()
