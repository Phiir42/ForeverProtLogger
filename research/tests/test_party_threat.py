"""Synthetic advanced log lines for the offline party threat report."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
from pipeline import combatlog_lines
from research import party_threat as pt


ME, HEALER, OTHER = "Player-1-Tank", "Player-1-Priest", "Player-1-Mage"
OUTSIDE, PET = "Player-1-Bystander", "Pet-1-1"
A, B = "Creature-0-1-2-3-17-AA", "Creature-0-1-2-3-17-BB"
FLAGS = {ME: "0x511", HEALER: "0x512", OTHER: "0x514", OUTSIDE: "0x518", PET: "0x1112",
         A: "0xa48", B: "0xa28"}


def unit(who):
    return f'{who},"Hidden name",{FLAGS[who]},0x0'


def advanced(who):
    return f"{who},0000000000000000,900,1000,50,0,800,0,0,0,0,100,100,0,1.0,2.0,3,1.0,45"


def event(t, name, src, dst, fields=""):
    return f"12/9/2026 20:00:{t:06.3f}-5  {name},{unit(src)},{unit(dst)},{fields}"


def attack(t, src, dst, amount=10, spell=None):
    if amount is None:
        return event(t, "SWING_MISSED", src, dst, "PARRY,nil")
    name, head = ("SPELL_DAMAGE", f'1,"{spell}",0x2,{advanced(dst)}') if spell else ("SWING_DAMAGE", advanced(src))
    return event(t, name, src, dst, f"{head},{amount},{amount},-1,{2 if spell else 1},0,0,0,nil,nil,nil")


def heal(t, dst, amount, over=0, src=HEALER, absorbed=0):
    return event(t, "SPELL_HEAL", src, dst, f'2,"Heal",0x2,{advanced(dst)},{amount},0,{over},{absorbed},nil')


def fury(t, state):
    return event(t, "SPELL_AURA_" + state, ME, ME, '25780,"Righteous Fury",0x2,BUFF')


class PartyThreat(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "private-log.txt")
        self.consts = combatlog_lines.read_constants()
        self.consts["character"] = {"guid": ME}

    def scan(self, *lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return list(pt.scan(self.path, self.consts))

    def test_same_species_independent_switches_returns_and_party_starts(self):
        pull, = self.scan(attack(0, A, ME), attack(1, B, HEALER), attack(2, A, HEALER, None),
                          attack(3, A, HEALER), attack(4, A, OTHER), attack(5, A, ME),
                          attack(6, B, ME))
        self.assertEqual(pull.switches, 1)
        self.assertEqual(pull.first_party, 1)
        self.assertEqual([(s.t, s.target) for s in pull.enemies[A].turns],
                         [(0, ME), (2, HEALER), (4, OTHER), (5, ME)])
        self.assertEqual(pull.enemies[A].turns[1].swings, 2)
        self.assertEqual(pull.enemies[A].turns[1].damage, 10)
        self.assertEqual(pull.enemies[A].turns[1].return_s, 3)
        self.assertEqual(pull.enemies[B].turns[0].return_s, 5)
        self.assertEqual(pull.attackers, 2)
        self.assertIsNone(pull.healer)
        self.assertIn("| 17 | 2 | 1 | 1 | 1 | unknown |", pt.report([pull]))
        self.assertNotIn("0 / 0", pt.report([pull]))

    def test_spells_are_pressure_but_never_change_the_swing_target(self):
        copy = attack(1, A, HEALER, 50).replace("SWING_DAMAGE,", "SWING_DAMAGE_LANDED,")
        pull, = self.scan(attack(0, ME, A), attack(1, A, ME), copy, attack(2, A, HEALER, 600, "Area"),
                          heal(3, ME, 150, 20), heal(3, ME, 500, 400, src=OTHER), heal(3, ME, 900, src=OUTSIDE),
                          heal(4, HEALER, 300, 50), heal(4, OTHER, 100), attack(5, A, ME))
        self.assertEqual(pull.healer, HEALER)
        self.assertEqual(pull.healer_damage, 600)
        self.assertTrue(pull.pressured)
        self.assertEqual(pull.healing_after_hit, (130, 250, 100))
        self.assertEqual(pull.switches, 0)
        self.assertEqual(len(pull.enemies[A].turns), 1)

    def test_no_switch_across_unknown_targets_death_or_simultaneous_targets(self):
        for gap in [[attack(1, A, PET)], [attack(1, A, OUTSIDE)], [event(1, "UNIT_DIED", ME, ME)],
                    [attack(1, A, ME), attack(1, A, OTHER)]]:
            with self.subTest(gap=gap):
                pull, = self.scan(attack(0, A, ME), *gap, attack(2, A, HEALER), attack(3, ME, A))
                self.assertEqual((pull.switches, pull.first_party), (0, 0))
                self.assertIsNone(pull.enemies[A].turns[-1].return_s)
                self.assertEqual(pull.enemies[A].turns[-1].target, HEALER)

    def test_estimates_use_only_earlier_times_and_each_enemys_share_of_healing(self):
        pull, = self.scan(fury(0, "APPLIED"), attack(1, ME, A, 100, "Consecration"), attack(1, B, ME),
                          attack(2, A, ME), heal(3, ME, 100, 20), attack(3, HEALER, A, 7),
                          attack(4, A, HEALER), event(4, "UNIT_DIED", ME, B), heal(5, ME, 60),
                          attack(5, ME, A, 50), attack(6, A, ME), attack(7, HEALER, A, 1000),
                          attack(7, A, HEALER), attack(8, ME, A))
        _, first, _, second = pull.enemies[A].turns
        self.assertAlmostEqual(first.mine[0], 342)
        self.assertEqual(first.mine[0], first.mine[1])
        self.assertEqual(first.theirs, 7 + 20)
        self.assertAlmostEqual(second.mine[0], 342 + 90)
        self.assertEqual(second.theirs, 7 + 20 + 30)
        self.assertIsNone(second.return_s)
        self.assertEqual(pull.switches, 2)
        self.assertEqual(pull.healing_after_hit, (60, 0, 0))

    def test_unknown_fury_then_explicit_off_and_on(self):
        pull, = self.scan(attack(0, ME, A, 10), fury(1, "REMOVED"), attack(2, ME, A, 10), fury(3, "APPLIED"),
                          attack(4, ME, A, 10), attack(4.5, A, OTHER), attack(5, A, ME))
        self.assertEqual(pull.enemies[A].turns[0].mine, (38, 46))

    def test_resolve_and_party_threat_count_only_health_restored(self):
        resolve = heal(1, ME, 100, src=ME, absorbed=100).replace('2,"Heal"', '1324296,"Resolve"')
        tick = heal(2, ME, 100, over=10, absorbed=30).replace("SPELL_HEAL", "SPELL_PERIODIC_HEAL")
        pull, = self.scan(attack(0, A, ME), resolve, tick, heal(2, ME, 200, src=OTHER, absorbed=180),
                          attack(3, A, HEALER), heal(4, HEALER, 90, absorbed=50), attack(5, A, ME))
        turn = pull.enemies[A].turns[1]
        self.assertEqual(turn.mine, (0, 0))
        self.assertEqual(turn.theirs, 30)
        self.assertEqual(pull.healer, HEALER)
        self.assertEqual(pull.healing_after_hit, (0, 40, 0))

    def test_unreadable_heals_do_not_certify_threat_or_a_healer(self):
        valid = heal(2, ME, 100, absorbed="nil")
        for missing in (valid.rsplit(",", 2)[0], heal(2, ME, 100, absorbed="bad"), heal(2, ME, "nil")):
            with self.subTest(missing=missing):
                pull, = self.scan(attack(0, A, ME), heal(1, ME, 50, src=OTHER), missing,
                                  attack(3, A, HEALER), attack(4, A, ME))
                self.assertIsNone(pull.healer)
                self.assertIn("unknown threat", pt.report([pull], details=True))
        pull, = self.scan(attack(0, A, ME), valid, attack(3, A, HEALER), attack(4, A, ME))
        self.assertEqual(pull.enemies[A].turns[1].theirs, 50)

    def test_partial_heal_keeps_earlier_switches_and_unrelated_threat_readable(self):
        pull, = self.scan(attack(0, A, ME), heal(1, ME, 100), attack(2, A, HEALER),
                          heal(3, HEALER, 100, absorbed="bad"), attack(4, A, ME), attack(5, A, HEALER),
                          attack(6, A, OTHER), attack(7, A, ME))
        turns = pull.enemies[A].turns
        self.assertEqual(turns[1].theirs, 50)
        self.assertIsNone(turns[3].theirs)
        self.assertEqual(turns[4].theirs, 0)
        self.assertEqual(pull.healer, HEALER)
        self.assertIsNone(pull.healing_after_hit)
        self.assertIn("Healing after the hit was unknown", pt.report([pull]))
        self.assertIn("Healing after the hit is unknown", pt.report([pull], details=True))

    def test_selecting_a_group_member_keeps_the_logger_in_the_party(self):
        self.consts["character"] = {"guid": OTHER}
        pull, = self.scan(attack(0, A, OTHER), heal(1, OTHER, 80, src=ME), attack(2, A, ME),
                          attack(3, A, OTHER))
        self.assertEqual(pull.switches, 1)
        self.assertEqual(pull.healer, ME)
        self.assertEqual(pull.healer_damage, 10)
        self.assertEqual(pull.enemies[A].turns[1].theirs, 40)

    def test_healer_role_needs_one_positive_leader_and_pressure_needs_health(self):
        for heals in [[], [heal(1, ME, 90, 90)], [heal(1, ME, 90), heal(2, ME, 90, src=OTHER)]]:
            with self.subTest(heals=heals):
                pull, = self.scan(attack(0, A, ME), *heals, attack(3, A, HEALER), attack(4, A, ME))
                self.assertIsNone(pull.healer)
                self.assertIsNone(pull.healer_damage)
                self.assertIsNone(pull.pressured)
                self.assertIsNone(pull.healing_after_hit)
        pull, = self.scan(attack(0, A, ME), heal(1, ME, 80), attack(2, A, HEALER, None), attack(3, A, ME))
        self.assertEqual(pull.healer_damage, 0)
        self.assertIsNone(pull.healing_after_hit)
        self.assertFalse(pull.pressured)
        pull.max_hp = None
        self.assertIsNone(pull.pressured)

    def test_two_windows_ignore_gap_and_keep_no_previous_threat_or_target(self):
        first, second = self.scan(attack(0, ME, A, 100), attack(1, A, ME), attack(2, A, OTHER), heal(3, ME, 50),
                                  attack(10, ME, B), attack(11, A, OTHER), attack(12, B, ME))
        self.assertEqual(first.switches, 0)
        self.assertEqual((second.switches, second.first_party), (0, 1))
        self.assertEqual(second.enemies[A].turns[0].mine, (0, 0))
        self.assertIsNone(second.healer)

    def test_only_known_group_swings_count_for_coverage(self):
        pull, = self.scan(attack(0, ME, A), attack(1, A, PET), attack(2, OUTSIDE, B),
                          attack(3, B, OUTSIDE), attack(4, ME, A))
        self.assertNotIn(B, pull.enemies)
        self.assertIn("No group swing targets", pt.report([pull]))
        pull, = self.scan(attack(0, ME, B), attack(1, A, PET), attack(2, A, HEALER), attack(3, ME, B))
        self.assertEqual(pull.first_party, 0)

    def test_late_damage_after_death_does_not_dilute_heal_threat(self):
        pull, = self.scan(attack(0, ME, A), attack(1, B, ME), event(2, "PARTY_KILL", ME, B),
                          attack(3, HEALER, B, 25, "Burn"), heal(4, ME, 100),
                          attack(4.5, A, HEALER), attack(5, ME, A))
        self.assertEqual(pull.enemies[A].turns[0].theirs, 50)

    def test_enemy_summary_groups_same_species_and_keeps_party_healing_apart(self):
        pull, = self.scan(attack(0, A, ME), attack(1, B, HEALER), heal(2, ME, 100),
                          attack(3, A, HEALER), heal(3.5, OTHER, 30), attack(4, A, ME), attack(5, B, ME))
        report = pt.report([pull])
        self.assertIn("| 17 | 2 | 1 | 1 | 1 | 20 |", report)
        self.assertIn("100 to you, 0 to self and 30 to others", report)

    def test_command_reports_denominators_unknowns_and_never_identifies_players(self):
        self.scan(attack(0, A, ME), attack(1, A, HEALER), attack(2, A, ME),
                  attack(10, B, ME), attack(11, B, OTHER), heal(12, ME, 30), attack(13, ME, B))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            pt.main(["--guid", ME, "--details", str(self.path)])
        result = out.getvalue()
        for word in ["2 of 2", "1 unknown", "17", "no return seen", "Righteous Fury", "Estimated threat"]:
            self.assertIn(word, result)
        for private in ["Hidden name", "Player-", "Creature-", "private-log"]:
            self.assertNotIn(private, result)

    def test_no_pulls(self):
        self.assertEqual(self.scan(attack(0, OTHER, A)), [])
        self.assertIn("No pulls", pt.report([]))
