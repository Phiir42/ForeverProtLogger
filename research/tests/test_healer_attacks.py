"""research/healer_attacks.py on made-up log lines."""
from collections import Counter
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401

from pipeline import combatlog_lines
from research import healer_attacks as ha

ME, HEALER, OTHER = "Player-1-Tank", "Player-1-Priest", "Player-1-Mage"
A, B, C, D = (f"Creature-0-1-2-3-17-{k}" for k in ("AA", "BB", "CC", "DD"))
STRANGER, PET = "Player-1-Passerby", "Pet-0-1-2-3-17-EE"        # a player outside the group, and a member's pet
FLAGS = {ME: "0x511", HEALER: "0x512", OTHER: "0x514", A: "0xa48", B: "0xa48", C: "0xa28", D: "0xa48",
         STRANGER: "0x548", PET: "0x1112"}


def line(t, text):
    t = round(t * 1000)
    clock = f"{20 + t // 3600000}:{t // 60000 % 60:02d}:{t // 1000 % 60:02d}.{t % 1000:03d}"
    return f"12/9/2026 {clock}-5  {text}"


def unit(who):
    return f'{who},"Hidden name",{FLAGS[who]},0x0'


def advanced(who, hp=1000, power="1", cost=0, most=1000):
    return f"{who},0000000000000000,{hp},{most},50,0,800,0,0,0,{power},90,100,{cost},1.0,2.0,3,1.0,45"


def event(t, name, src, dst, fields=""):
    return line(t, f"{name},{unit(src)},{unit(dst)},{fields}")


def zone(t, place, name="Maraudon"):
    return line(t, f'ZONE_CHANGE,{place},"{name}",1')


def swing(t, src, dst, amount=10, power="1"):
    if not amount:
        return event(t, "SWING_MISSED", src, dst, "PARRY,nil")
    return event(t, "SWING_DAMAGE", src, dst, f"{advanced(src, power=power)},{amount},{amount},-1,1,0,0,0,nil,nil,nil")


def spell(t, src, dst, amount=10, name="Bolt", kind="SPELL_DAMAGE"):
    return event(t, kind, src, dst, f'1,"{name}",0x2,{advanced(dst)},{amount},{amount},-1,2,0,0,0,nil,nil,nil')


def heal(t, dst, amount, over=0, src=HEALER, name="Heal", hp=1000, absorbed=0, kind="SPELL_HEAL", most=1000):
    return event(t, kind, src, dst, f'2,"{name}",0x2,{advanced(dst, hp, most=most)},{amount},0,{over},{absorbed},nil')


def cast(t, name="Heal", start=False, src=HEALER, dst=ME, cost=0):
    return event(t, "SPELL_CAST_START" if start else "SPELL_CAST_SUCCESS", src, dst,
                 f'2,"{name}",0x2' + ("" if start else "," + advanced(src, power="0", cost=cost)))


def died(t, who):
    return event(t, "UNIT_DIED", who, who)


class ReadingLogs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "WoWCombatLog-120926_200000.txt")
        self.consts = combatlog_lines.read_constants()
        self.consts["character"] = {"guid": ME}
        self.enterContext(mock.patch.object(combatlog_lines, "read_constants", return_value=self.consts))

    def write(self, *lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return self.path

    def scan(self, *lines, start=None):
        return ha.scan(self.write(start or zone(0, 349), *lines), self.consts)

    def test_a_swing_knows_only_what_came_before_it(self):
        out = self.scan(spell(1, ME, A, 100, "Consecration"), swing(2, A, ME), heal(3, ME, 100, 20), cast(3),
                        spell(4, HEALER, A, 7), swing(5, A, HEALER, 50), heal(5, ME, 60), spell(5, ME, A, 9),
                        swing(6, A, OTHER, None), swing(7, ME, A))
        first, turned, left = out.swings
        self.assertEqual([(row.last, row.target) for row in out.swings],
                         [(None, "you"), ("you", "healer"), ("healer", "other")])
        self.assertEqual((first.since, first.heals, first.damage, first.share), (1, 0, 0, 0.01))
        self.assertEqual((turned.since, turned.heals, turned.on_you, turned.damage), (4, 80, 80, 7))
        self.assertAlmostEqual(turned.yours, 342)       # Holy damage under Righteous Fury, as in test_party_threat.py
        self.assertEqual(turned.current, turned.yours)
        self.assertEqual((turned.size, turned.hit, turned.judged, turned.mana, turned.cast),
                         (1, True, False, False, False))
        self.assertEqual(left.heals, 140)
        self.assertGreater(left.yours, turned.yours)

    def test_heals_split_over_engaged_enemies_and_reach_those_about_to_join(self):
        out = self.scan(swing(1, A, ME), heal(2, ME, 100), cast(2), heal(4, ME, 60), swing(4, ME, A),
                        heal(4.2, HEALER, 20), swing(5.5, B, HEALER), heal(6, HEALER, 40), swing(7, A, ME),
                        swing(7, B, ME), swing(8, ME, A))
        rows = {(row.enemy, row.since): row for row in out.swings}
        joined, a, b = rows[1, 0], rows[0, 6], rows[1, 1.5]
        # The heals at 4 and 4.2 s count and the one at 2 s is too old.
        self.assertEqual((joined.heals, joined.early, joined.early_on_you), (0, 30 + 10, 30))
        self.assertEqual((a.heals, a.on_you), (100 + 60 + 20 + 20, 160))
        self.assertEqual((b.heals, b.early, b.on_you), (20, 40, 0))

    def test_some_heals_and_your_own_make_no_threat(self):
        for name, expected in (("Prayer of Mending", 0), ("Heal", 100)):
            with self.subTest(name):
                out = self.scan(swing(1, A, ME), cast(1), heal(2, ME, 100, name=name), heal(2, ME, 900, src=ME),
                                swing(3, A, ME), swing(4, ME, A))
                self.assertEqual((out.swings[-1].heals, out.swings[-1].yours), (expected, 0))

    def test_the_other_side_of_the_ratio_is_the_previous_target_or_the_highest(self):
        out = self.scan(spell(1, ME, A, 100, "Consecration"), spell(1, OTHER, A, 500), heal(1, ME, 5), cast(1),
                        spell(1, HEALER, A, 900), swing(2, A, ME), swing(3, A, OTHER), swing(4, A, HEALER),
                        swing(5, A, HEALER), swing(6, ME, A))
        self.assertEqual([(row.last, round(row.current)) for row in out.swings],
                         [(None, 500), ("you", 342), ("other", 500), ("healer", 500)])

    def test_half_of_another_members_healing_is_their_threat(self):
        out = self.scan(heal(1, HEALER, 100, src=OTHER), swing(2, A, ME), heal(2, ME, 50), cast(2),
                        heal(3, HEALER, 600, src=OTHER), swing(4, A, OTHER), swing(5, A, ME), swing(6, ME, A))
        self.assertEqual([(row.current, row.others) for row in out.swings], [(50, 50), (0, 350), (350, 350)])

    def test_your_threat_follows_righteous_fury_and_the_rules_of_the_day(self):
        def fury(t, what, who=ME):
            return event(t, f"SPELL_AURA_{what}", who, who, '3,"Righteous Fury",0x2,BUFF')
        blows = [spell(t, ME, A, 100, "Consecration") for t in (1, 3, 5)]
        out = self.scan(fury(0, "REMOVED", OTHER), blows[0], swing(2, A, ME), heal(2, ME, 5), cast(2),
                        fury(2.5, "REMOVED"), blows[1], swing(4, A, ME), fury(4.5, "APPLIED"), blows[2],
                        swing(6, A, ME), swing(7, ME, A))
        self.assertEqual([round(row.yours) for row in out.swings], [342, 342 + 100, 342 + 100 + 342])
        for date, holy in (("2026-12-03T23:00:00", 1.33 * 1.9), ("2026-12-04T00:00:00", 1.8 * 1.9)):
            self.assertAlmostEqual(ha.Reader(ME, date).mult[True]["consecration"], holy)

    def test_only_the_group_and_its_pets_count(self):
        out = self.scan(swing(1, A, ME), heal(1, ME, 5), cast(1), heal(1, ME, 900, src=STRANGER), swing(2, A, STRANGER),
                        swing(3, A, PET), spell(3, STRANGER, A, 900), spell(3, PET, A, 70), swing(4, A, HEALER),
                        swing(5, ME, A))
        self.assertEqual([(row.target, row.others) for row in out.swings], [("you", 0), ("other", 0), ("healer", 70)])

    def test_a_miss_is_neither_a_hit_nor_a_judgement(self):
        out = self.scan(swing(1, A, ME), heal(1, ME, 5), cast(1), swing(2, ME, A, None),
                        event(2, "SPELL_MISSED", ME, A, f'4,"{ha.TAUNT}",0x2,RESIST,nil'), swing(3, A, OTHER),
                        swing(4, ME, A), swing(5, A, ME), spell(6, ME, B), swing(6, B, ME))
        # A hit at the time of a swing doesn't come before it.
        self.assertEqual([(row.enemy, row.hit, row.judged) for row in out.swings],
                         [(0, False, False), (0, False, False), (0, True, False), (1, False, False)])

    def test_a_judgement_counts_for_the_next_swing_only(self):
        out = self.scan(swing(0, ME, A), swing(1, A, OTHER), heal(1, ME, 5), cast(1), spell(2, ME, A, 10, ha.TAUNT),
                        swing(3, A, ME),
                        swing(5, A, ME), swing(6, ME, A))
        self.assertEqual([row.judged for row in out.swings], [False, True, False])

    def test_an_enemy_that_was_quiet_or_dead_starts_again(self):
        lines = [zone(0, 349), swing(1, A, ME), heal(1, ME, 50), cast(1), swing(2, A, ME)]
        for gap, enemies in ((ha.QUIET_S - 1, 1), (ha.QUIET_S + 1, 2)):
            with self.subTest(gap):
                out = self.scan(*lines[1:], swing(2 + gap, A, ME), swing(3 + gap, ME, A), cast(3 + gap))
                self.assertEqual(len({row.enemy for row in out.swings}), enemies)
                self.assertEqual(out.swings[-1].last, "you" if enemies == 1 else None)
        out = self.scan(*lines[1:], died(3, A), swing(4, A, ME), swing(5, ME, A))
        self.assertEqual([row.last for row in out.swings], [None, "you", None])
        self.assertEqual(out.swings[-1].heals, 0)

    def test_a_healer_who_dies_loses_all_threat_and_heals_nobody(self):
        out = self.scan(swing(1, A, ME), heal(2, ME, 100, hp=500), cast(2), spell(2, HEALER, A, 30), died(3, HEALER),
                        swing(4, A, HEALER), swing(5, ME, A), swing(8, ME, A), cast(8), swing(9, ME, A))
        self.assertEqual((out.swings[-1].heals, out.swings[-1].damage, out.swings[-1].on_you), (0, 0, 0))
        fight = out.fights[0]
        self.assertEqual((fight.healer_died, fight.healer_first, fight.died), (True, True, False))
        dead = [row.dead for row in out.moments]        # every half second from 1 s
        self.assertEqual(dead, [k in range(4, 14) for k in range(len(dead))])
        # Heals before an enemy joins are gone as well when the healer dies in between.
        out = self.scan(swing(1, A, ME), cast(2), heal(2, ME, 100), died(3, HEALER), swing(4, B, ME), swing(5, ME, A))
        self.assertEqual((out.swings[-1].early, out.swings[-1].early_on_you), (0, 0))
        both = self.scan(swing(1, A, ME), heal(2, ME, 100), cast(2), swing(3, A, ME), died(3, ME),
                         died(3.05, HEALER)).fights[0]
        self.assertEqual((both.died, both.healer_died, both.healer_first), (True, True, False))

    def test_a_cast_ends_when_the_healer_dies(self):
        lines = [swing(0, A, ME), heal(1, ME, 5), cast(2.5, start=True), swing(4, A, ME), swing(8, A, ME),
                 swing(12, A, ME), swing(16, A, ME), swing(20, A, ME), swing(21, ME, A)]
        for at in (2.5, 3):
            out = self.scan(*lines[:3], died(at, HEALER), *lines[3:])
            self.assertEqual([row.dead for row in out.moments], [k * ha.STEP_S >= at for k in range(42)])
        # A cast that nothing ends stays open for CAST_S, whoever else dies. One that a raised healer finishes counts.
        out = self.scan(*lines[:3], died(3, OTHER), *lines[3:])
        self.assertEqual([row.dead for row in out.moments], [False] * int(42 - 2 * ha.CAST_S + 1))
        out = self.scan(*lines[:3], died(3, HEALER), *lines[3:5], cast(10, start=True), cast(12), heal(12.01, ME, 5),
                        *lines[5:])
        self.assertEqual(sum(row.dead for row in out.moments), 2 * (10 - 3))
        self.assertEqual([round(s, 2) for _, s in out.fights[0].casts], [2.0])

    def test_a_heal_is_split_over_the_enemies_that_the_log_shows_again(self):
        # B stays away after 2 s and C dies at 2.5 s. D has done nothing since 1 s, but comes back.
        lines = [swing(1, A, ME), swing(1, D, ME), swing(2, B, ME), swing(2, C, ME), heal(2.3, ME, 90), died(2.5, C),
                 heal(3, ME, 100), cast(3), swing(4, A, ME), swing(5, D, ME), swing(6, ME, A)]
        rows = {(row.enemy, row.at): row for row in self.scan(*lines).swings}
        self.assertEqual((rows[0, 3].heals, rows[1, 4].heals), (90 / 3 + 100 / 2, 90 / 3 + 100 / 2))
        rows = {(row.enemy, row.at): row for row in self.scan(*lines[:-1], swing(5.5, B, ME), lines[-1]).swings}
        self.assertAlmostEqual(rows[0, 3].heals, 90 / 4 + 100 / 3)

    def test_the_healer_of_a_run_is_who_healed_you_most_in_its_pulls(self):
        # The healer's 40 and 60, the second shortly after the pull, are more than the 50 of another member.
        after = 4 + ha.healer_observations.AFTER_S
        first = [swing(1, A, ME), heal(1.5, ME, 40), cast(1.5), heal(2, HEALER, 900, src=OTHER),
                 heal(2, ME, 900, over=790, absorbed=60, src=OTHER), cast(2, src=OTHER), heal(2, ME, 5000, src=ME),
                 swing(3, A, HEALER), swing(4, ME, A), heal(after - 1, ME, 60), heal(after + 1, ME, 900, src=OTHER)]
        later = 4 + ha.RUN_BREAK_S + 1
        out = self.scan(*first, swing(later, B, ME), heal(later, ME, 10), heal(later, ME, 20, src=OTHER),
                        cast(later, src=OTHER), swing(later + 1, B, OTHER), swing(later + 2, B, HEALER),
                        swing(later + 3, ME, B))
        self.assertEqual([(row.pull, row.target) for row in out.swings],
                         [(0, "you"), (0, "healer"), (1, "you"), (1, "healer"), (1, "other")])

    def test_a_visit_that_goes_on_in_the_next_log_is_one_run(self):
        def visit(begin, end, place=349):
            return ha.Visit("Maraudon", place, begin, end)
        gap = ha.RUN_BREAK_S
        logs = [ha.Scan(False, [visit(5000 + gap, 6000 + gap), visit(9000 + gap, 9100 + gap)]),     # after the second
                ha.Scan(False, [visit(0, 1000), visit(4000, 5000)]),
                ha.Scan(False, [visit(6000 + gap, 6500 + gap, 70)]),
                ha.Scan(False, [visit(9200 + 2 * gap, 9300 + 2 * gap)])]
        # Two visits in one log stay two, whatever the time between them. So do two places and a break over the limit.
        self.assertEqual(ha.run_numbers(logs), {(1, 0): 0, (1, 1): 1, (0, 0): 1, (2, 0): 2, (0, 1): 3, (3, 0): 4})
        # Another file of the same visit, read from two logs.
        lines = [swing(1, A, ME), heal(1, ME, 50), cast(1), swing(2, A, HEALER), swing(3, ME, A)]
        one = self.scan(*lines)
        two = ha.scan(self.write(zone(600, 349), *(swing(t, A, ME) for t in (601, 603)), heal(603, ME, 50), cast(603)),
                      self.consts)
        self.assertEqual([(v.zone, v.place, v.end - v.begin) for v in one.runs + two.runs],
                         [("Maraudon", 349, 2), ("Maraudon", 349, 2)])
        self.assertEqual(two.runs[0].begin - one.runs[0].end, 598)
        self.assertEqual(set(ha.run_numbers([two, one]).values()), {0})

    def test_only_dungeon_pulls_with_the_healer_count(self):
        out = self.scan(swing(1, A, ME), heal(1, ME, 50), heal(1, ME, 40, src=OTHER), cast(1),
                        zone(20, 1, "Desolace"), swing(30, B, ME), heal(30, ME, 9000, src=OTHER),
                        zone(40, 349), swing(50, C, ME), heal(50, ME, 70, src=OTHER), cast(50, src=OTHER),
                        swing(50 + ha.PRESENT_S + 20, C, ME), cast(50 + ha.PRESENT_S + 22, src=OTHER))
        self.assertEqual((out.pulls, out.outside, out.alone, [v.zone for v in out.runs]), (4, 1, 1, ["Maraudon"] * 2))
        self.assertEqual({n: fight.run for n, fight in out.fights.items()}, {0: 0, 2: 1})
        later = 50 + ha.RUN_BREAK_S + 1
        out = self.scan(swing(50, A, ME), heal(50, ME, 50), cast(50), swing(later, A, ME), heal(later, ME, 5),
                        cast(later))
        self.assertEqual([fight.run for fight in out.fights.values()], [0, 1])
        self.assertEqual(self.scan(swing(1, A, ME), heal(1, ME, 50), cast(1), start=line(0, "MAP_CHANGE,1")).fights, {})

    def test_a_pull_has_only_its_own_swings_damage_and_deaths(self):
        # The enemy comes back within QUIET_S, so it is the same one in the next pull.
        out = self.scan(swing(1, A, ME), heal(1, ME, 5), cast(1), swing(2, A, HEALER, 100), spell(2, A, HEALER, 10),
                        swing(2.1, ME, A), died(2.3, ME), swing(12, A, ME), swing(13, A, HEALER, 50),
                        spell(13.5, A, HEALER, 30), swing(14, ME, A))
        self.assertEqual([(row.pull, row.enemy, row.last, row.target) for row in out.swings], [
            (0, 0, None, "you"), (0, 0, "you", "healer"), (1, 0, "healer", "you"), (1, 0, "you", "healer")])
        self.assertEqual([({k: round(v * 1000) for k, v in fight.dealt.items()}, fight.died)
                          for fight in out.fights.values()], [(dict(swing=100, spell=10), True),
                                                              (dict(swing=50, spell=30), False)])

    def test_damage_to_the_healer_by_source(self):
        out = self.scan(swing(0, ME, A), spell(1, A, HEALER, 10), swing(2, A, HEALER, 20), spell(3, A, HEALER, 40),
                        spell(3, A, OTHER, 5, "Lash"),
                        swing(4, A, ME), spell(5, A, HEALER, 80), spell(6, A, HEALER, 160, "Nova"),
                        spell(6.05, A, ME, 160, "Nova"), spell(7, B, HEALER, 320, "Venom", "SPELL_PERIODIC_DAMAGE"),
                        heal(7, ME, 5), cast(7), spell(7, OTHER, A, 5), swing(8, ME, A))
        self.assertEqual({k: round(v * 1000) for k, v in out.fights[0].dealt.items()},
                         dict(unseen=10 + 320, swing=20, spell=40, other=80, area=160))

    def test_an_enemy_with_mana_is_marked(self):
        for power, mana in (("0", True), ("1", False)):
            with self.subTest(power):
                out = self.scan(swing(1, A, ME, power=power), heal(1, ME, 5), cast(1), swing(2, ME, A))
                self.assertEqual([row.mana for row in out.swings], [mana])

    def test_direct_spells_stand_in_for_swings_only_when_an_enemy_never_swings(self):
        out = self.scan(spell(1, A, ME), spell(3, A, HEALER), spell(4, A, HEALER, name="Nova"),
                        spell(4, A, ME, name="Nova"), spell(5, A, HEALER, kind="SPELL_PERIODIC_DAMAGE"),
                        spell(5, B, HEALER), swing(6, B, ME), heal(6, ME, 5), cast(6), swing(7, ME, A))
        self.assertEqual([(row.enemy, row.cast, row.last, row.target) for row in out.swings],
                         [(0, True, None, "you"), (0, True, "you", "healer"), (1, False, None, "you")])

    def test_moments_read_the_free_healer(self):
        out = self.scan(swing(0.5, A, ME), swing(1, A, HEALER, 100), heal(1, ME, 1, hp=600),
                        heal(1, HEALER, 1, hp=600, most=800), cast(3, start=True), swing(3.5, A, HEALER, 100),
                        swing(4, ME, A), cast(4, "Inner Focus"), spell(4.5, A, HEALER, 50), swing(4.6, A, HEALER, None),
                        cast(5.4), heal(5.42, ME, 300, hp=900), heal(5.42, OTHER, 5, src=OTHER),
                        heal(5.42, OTHER, 5, kind="SPELL_PERIODIC_HEAL"), swing(6, A, ME), swing(8, ME, A))
        rows = {0.5 + k * ha.STEP_S: row for k, row in zip(
            [k for k in range(15) if not 3 < 0.5 + k * ha.STEP_S < 5.4], out.moments)}
        self.assertEqual(len(rows), len(out.moments))
        self.assertEqual({t for t, row in rows.items() if row.heal == "you"}, {2.5, 3.0})
        self.assertEqual({t for t, row in rows.items() if row.on}, {1.0, 1.5, 2.0, 2.5, 3.0, 5.5})
        self.assertAlmostEqual(rows[2.0].missing, 0.4)
        self.assertAlmostEqual(rows[2.0].healer_missing, 0.25)
        self.assertEqual([round(rows[t].recent, 6) for t in (2.0, 5.5, 7.5)], [0.1, 0.25, 0.15])      # of RECENT_S
        fight = out.fights[0]
        self.assertEqual([(hits, round(s, 2)) for hits, s in fight.casts], [(2, 2.4)])      # a miss is no hit
        self.assertEqual(fight.held, Counter({1: 5.0, 0: 2.5}))
        lines = [swing(1, A, ME), heal(1, ME, 1), cast(1), swing(2, A, HEALER), swing(4, ME, A), swing(8, A, ME)]
        self.assertEqual(self.scan(*lines).fights[0].held, Counter({1: ha.HOLD_S, 0: 7 - ha.HOLD_S}))
        # A second enemy from 4 to 7 s: both are on the healer from 4 to 5 s.
        both = self.scan(*lines[:4], swing(4, B, HEALER), lines[4], swing(7.5, B, ME), lines[5])
        self.assertEqual(both.fights[0].held, Counter({2: 1.0, 1: 4.0, 0: 2.0}))
        self.assertEqual([row.on for row in both.moments], [0, 0, 1, 1, 1, 1, 2, 2, 1, 1, 1, 1, 0, 0])

    def test_a_hit_by_an_enemy_that_died_before_the_pull_is_still_recent(self):
        out = self.scan(swing(1, A, ME), heal(1, ME, 5), cast(1), swing(2, A, HEALER, 100), swing(2.5, ME, A),
                        died(3, A), swing(7.6, B, ME), swing(9, ME, B))
        # The second pull has moments at 7.6 and 8.1 s. The hit at 2 s is within RECENT_S of the first.
        self.assertEqual([round(row.recent, 6) for row in out.moments if row.pull == 1], [0.1, 0])

    def test_whom_a_cast_healed(self):
        for reached, who in (([ME], "you"), ([HEALER], "self"), ([OTHER], "other"), ([ME, OTHER], "other")):
            with self.subTest(reached):
                out = self.scan(swing(0, A, ME), heal(0, ME, 5), cast(0.8, start=True), cast(1, start=True), cast(3),
                                *(heal(3, dst, 9) for dst in reached), swing(4, ME, A))
                # 0, 0.5, 1, 3 and 3.5 s. The cast begun at 0.8 s healed nobody, so 0.5 s waits for the one at 1 s.
                self.assertEqual([row.heal for row in out.moments], [None, who, who, None, None])

    def test_a_swing_tells_its_time_how_long_it_holds_and_the_others_threat(self):
        out = self.scan(spell(0, ME, A, 10), spell(1, OTHER, A, 500), swing(1, A, ME), heal(1, ME, 5), cast(1),
                        swing(2, A, HEALER), swing(2.8, A, ME), swing(5, ME, B), swing(8, A, HEALER), died(9, A),
                        swing(9, ME, B))
        self.assertEqual([(row.at, round(row.holds, 3), row.others) for row in out.swings],
                         [(1, 1, 0), (2, 0.8, 500), (2.8, ha.HOLD_S, 500), (8, 1, 500)])

    def test_the_survival_cost_of_a_pull(self):
        lines = [swing(1, A, ME), heal(1.5, ME, 10, hp=400), heal(1.6, ME, 90, kind="SPELL_PERIODIC_HEAL"),
                 cast(2, cost=20), cast(2, "Prayer of Mending", cost=30),
                 cast(2, dst=OTHER, cost=40), cast(2, src=OTHER, cost=5), swing(3, A, OTHER, 100),
                 swing(4, A, HEALER, 50),
                 heal(4, ME, 100, src=OTHER), heal(4, ME, 200, name="Prayer of Mending"), swing(5, ME, A),
                 heal(9.5, ME, 300), swing(9, ME, A), cast(9 + ha.healer_observations.AFTER_S - 1, "Renew", cost=7)]
        fight = self.scan(*lines).fights[0]
        self.assertEqual({part: round(cost, 6) for part, cost in fight.cost.items()},
                         {"mana": 0.27, "lowest": round(1.198 * 0.6, 6), "group": round(0.327 * 0.15, 6), "death": 0})
        self.assertAlmostEqual(fight.healing, 0.01)
        self.assertTrue(fight.healed)
        fight = self.scan(*lines[:-3], died(5, ME)).fights[0]
        self.assertEqual((round(fight.cost["lowest"], 6), fight.cost["death"]), (1.198, 2))
        # The last health read before the pull is where it starts.
        hurt = self.scan(heal(0.2, ME, 10, hp=100), heal(0.5, ME, 10, hp=700), swing(1, A, ME), cast(1),
                         heal(2, ME, 10, hp=900), swing(3, ME, A)).fights[0]
        self.assertAlmostEqual(hurt.cost["lowest"], 1.198 * 0.3)
        # A later pull ends the time in which the healer's mana counts, and its casts count there.
        out = self.scan(*lines[:-1], cast(15, cost=3), swing(16, A, ME), heal(16, ME, 5), cast(17, cost=4),
                        swing(18, ME, A))
        self.assertEqual([round(fight.cost["mana"], 6) for fight in out.fights.values()], [0.23, 0.04])
        alone = self.scan(swing(1, A, ME), heal(1, ME, 5), cast(1), swing(20, A, ME), cast(20), swing(22, ME, A))
        self.assertEqual([fight.healed for fight in alone.fights.values()], [True, False])

    def test_half_seconds_at_low_health_count_while_the_healer_casts(self):
        out = self.scan(swing(0, A, ME), swing(1, A, ME), heal(1, ME, 1, hp=600), cast(2, start=True), swing(3, A, ME),
                        cast(4.4), heal(4.42, ME, 300, hp=900), swing(5, ME, A), swing(7, ME, A))
        # The health read at 1 s holds until 4.42 s: six moments, of which 1.5 and 2 s come within a second of the cast.
        self.assertEqual(out.fights[0].low, Counter(all=6, answered=2))
        out = self.scan(swing(0, A, ME), heal(1, ME, 1, hp=600), cast(2, start=True), cast(4.4),
                        heal(4.42, HEALER, 300), swing(4.5, ME, A), swing(5, ME, A))
        self.assertEqual(out.fights[0].low, Counter(all=7, answered=0))

    def test_logs_without_advanced_lines_are_counted_and_known_logs_marked(self):
        good = self.write(zone(0, 349), swing(1, A, ME), heal(1, ME, 50), cast(1), swing(2, A, ME))
        bad = good.with_name("WoWCombatLog-121026_200000.txt")
        bad.write_text(line(0, "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,0,BUILD_VERSION,1.60.1,PROJECT_ID,2") + "\n",
                       encoding="utf-8")
        scans, refused = ha.scan_all([good, bad], ["120926"], 1)
        self.assertEqual(([s.known for s in scans], refused), ([True], 1))

    def test_the_command_prints_no_names(self):
        path = self.write(zone(0, 349), swing(1, A, ME), heal(1, ME, 50), cast(1), swing(2, A, HEALER), swing(3, A, ME))
        printed, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(errors):
            ha.main([str(path), "--workers", "1"])
        self.assertIn("| Others | 1 |", printed.getvalue())
        for private in ("Player-", "Creature-", "Hidden", "120926", str(path.parent)):
            self.assertNotIn(private, printed.getvalue() + errors.getvalue())


if __name__ == "__main__":
    unittest.main()
