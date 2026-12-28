"""Party health and damage in native windows and the two simulated fights."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

import checkout_paths  # noqa: F401
from model.pull_healer import Healer
from pipeline import combatlog_lines
from test_party_sim import fight
from test_party_threat import A, B, HEALER, ME, OTHER, advanced, attack, event, heal, unit
from research import party_sim, party_windows
from research.party_battle import Action, Policy, simulate


def reading(t, player, hp, cap):
    block = advanced(player).replace(",900,1000,", f",{hp},{cap},")
    return event(t, "SPELL_CAST_SUCCESS", player, player, '2,"Buff",0x2,' + block)


def fire(t, player, hp, amount, over=0):
    block = advanced(player).replace(",900,1000,", f",{hp},1000,")
    return (f"12/9/2026 20:00:{t:06.3f}-5  ENVIRONMENTAL_DAMAGE,0000000000000000,nil,0x80000000,0x80000000,"
            f"{unit(player)},{block},Fire,{amount},{amount},{over},4,0,0,0,nil,nil,nil")


def native(*lines):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "test.txt"
        path.write_text("\n".join(lines), encoding="utf-8")
        cfg = combatlog_lines.read_constants()
        cfg["character"] = {"guid": ME}
        (pull, events, _), = party_windows.windows(path, cfg)
        return party_sim._Record(pull, events, ME)


class TankAttacks(unittest.TestCase):
    """Which attacks a change of target would move, and the enemies they could reach."""

    def attacks(self, *lines):
        opening = attack(0, A, ME), attack(.1, B, ME), attack(.2, OTHER, A, None)
        record = native(*sorted(opening + lines, key=lambda line: line.split("  ")[0]))
        return [a for a in record.events if a.src == ME and a.dst in (A, B)]

    def test_procs_follow_a_swing_at_the_same_enemy_and_casts_at_one_enemy_can_be_aimed(self):
        found = self.attacks(attack(1, ME, A), attack(1.033, ME, A, 5, "Seal of Fury"),
                             attack(1.04, ME, B, 5, "Seal of Fury"), attack(1.05, ME, A, 5, "Consecration"),
                             attack(1.4, ME, A, 5, "Seal of Fury"), attack(2, ME, A, 5, "Judgement of Fury"),
                             attack(3, ME, A, 5, "Holy Strike"), attack(3.5, ME, A, None))
        self.assertEqual([a.kind for a in found],
                         ["swing", "proc", "spell", "spell", "spell", "aimed", "aimed", "swing"])
        self.assertEqual([a.t for a in found if a.taunt], [2])

    def test_reach_uses_recent_positions_and_the_range_of_the_attack(self):
        def at(line, x):
            return line.replace(",1.0,2.0,3,", f",{x},2.0,3,")
        # The attacker's own block gives its position. The tank stands at 1 yard.
        for x, melee, judgement in ((9, {A, B}, {A, B}), (10.5, {A}, {A, B}), (11.5, {A}, {A}), (0, {A, B}, {A, B})):
            with self.subTest(x=x):
                swing, cast = self.attacks(at(attack(.9, B, ME), x), attack(1, ME, A),
                                           attack(1.5, ME, A, 5, "Judgement of Fury"))
                self.assertEqual((swing.reach, cast.reach), (melee, judgement))
        early, late = self.attacks(attack(.9, A, ME), attack(1, ME, A), attack(4.05, A, ME), attack(4.5, ME, A))
        self.assertEqual((early.reach, late.reach), ({A, B}, {A}))

    def test_an_unknown_position_is_out_of_reach(self):
        nowhere = attack(1, ME, A).replace(",1.0,2.0,3,", ",0,0,3,")
        found = native(attack(0, A, ME, None), attack(.2, OTHER, A, None), nowhere, attack(2, ME, A)).events
        self.assertEqual([a.reach for a in found if a.src == ME], [frozenset(), frozenset()])


class FixedDamage(unittest.TestCase):
    def test_fire_affects_a_participant_without_changing_the_roster_or_window(self):
        record = native(fire(0, OTHER, 975, 25), attack(1, ME, A), fire(1.3, OTHER, 825, 175),
                        fire(1.4, HEALER, 800, 200), attack(1.5, HEALER, HEALER, 10, "Recoil"),
                        attack(2, OTHER, A, 0), attack(3, A, ME), fire(4, OTHER, 525, 300))
        case = record.encounter()
        self.assertEqual((record.party, record.enemies, case.seconds), ([ME, OTHER], [A], 2))
        self.assertEqual(case.members[1].hp, 1000)
        self.assertFalse(record.external)
        for result in (record.observed(), *party_sim.compare(case)[:2]):
            self.assertEqual((result["deaths"], result["group_damage"], result["off_tank_swings"]), (0, 175, 0))
            self.assertEqual(result["members"][1]["low"], .825)

    def test_excess_needs_a_prior_reading_at_the_same_maximum_and_no_intervening_hit_or_heal(self):
        prior = reading(.3, OTHER, 80, 1000)
        heal_without_hp = heal(.4, OTHER, 10, src=ME).replace(advanced(OTHER), advanced(ME))
        for before, expected in [((prior,), 80), ((reading(.3, OTHER, 80, 1100),), 100),
                                 ((prior, attack(.4, A, OTHER, 10)), 110), ((prior, heal_without_hp), 100)]:
            with self.subTest(before=before):
                record = native(attack(0, A, ME), attack(.2, OTHER, A, None), *before,
                                fire(1, OTHER, 0, 100), event(1, "UNIT_DIED", A, OTHER), attack(2, ME, A))
                self.assertEqual((record.observed()["deaths"], record.observed()["group_damage"]), (1, expected))
                hit, = [a for a in record.encounter().events if a.t == 1 and a.kind == "spell"]
                self.assertEqual((hit.src, hit.dst, hit.amount), (None, OTHER, 100))

    def test_zero_as_the_first_reading_keeps_the_observation_but_leaves_opening_unknown(self):
        for hp in (0, 500):
            with self.subTest(hp=hp):
                record = native(attack(0, A, ME), attack(.2, OTHER, A, None), fire(1, OTHER, hp, 250),
                                event(1, "UNIT_DIED", A, OTHER), reading(1.5, OTHER, 700, 1000), attack(2, ME, A))
                self.assertEqual(record.observed()["deaths"], int(hp == 0))
                self.assertEqual(record.observed()["group_damage"], 250)
                self.assertEqual(record.encounter() is None, hp == 0)
        record = native(attack(0, A, ME), attack(.2, OTHER, A, None), fire(1, OTHER, 900, 100, 20), attack(2, ME, A))
        self.assertEqual((record.observed()["deaths"], record.encounter().members[1].hp), (0, 1000))

    def test_self_damage_is_neither_healer_offense_nor_a_swing(self):
        recoil = attack(.5, HEALER, HEALER, 99, "Recoil").replace("99,99,-1", "99,99,0")
        record = native(attack(0, A, ME, 100), attack(.1, ME, A), recoil, heal(1, ME, 10), attack(2, ME, A))
        case = record.encounter()
        self.assertEqual((case.healer, case.members[1].hp), (HEALER, 999))
        for result in (record.observed(), simulate(case), simulate(case, Policy(replay_healer_attacks=False))):
            member = result["members"][1]
            self.assertEqual((result["deaths"], member["taken"], member["dealt"]), (0, 99, 0))
            self.assertEqual((result["off_tank_swings"], result["healer_attacks"]), (0, 0))


class MaximumHealth(unittest.TestCase):
    def test_last_valid_cap_at_each_time_applies_before_hits_without_copying_health(self):
        lines = (attack(0, ME, A), attack(.2, A, ME, 100), attack(.3, OTHER, A),
                 attack(1, A, ME, 1000), reading(1, ME, 8, 1500), reading(1, OTHER, 400, 1300),
                 reading(1, ME, 10, 2000), reading(1, ME, 1100, 1000), reading(2, ME, 1400, 2000),
                 reading(3, ME, 800, 1000), attack(4, A, ME, 100))
        record = native(*lines)
        case = record.encounter()
        changes = [(a.t, a.dst, a.amount) for a in case.events if a.kind == "max_hp"]
        self.assertCountEqual(changes, [(1, ME, 2000), (1, OTHER, 1300), (3, ME, 1000)])
        self.assertEqual(record.observed()["members"][0]["low"], .005)
        # 900 - 100 = 800, then 1,600 - 1,000 = 600, then 300 - 100 = 200, before what the readings add.
        case = replace(case, events=tuple(a for a in case.events if a.kind != "unlogged"))
        for result in party_sim.compare(case)[:2]:
            tank, other = result["members"]
            self.assertEqual((tank["low"], tank["taken"], other["low"]), (.2, 1200, .9))

    def test_no_change_from_a_dead_player_or_enemy(self):
        kill = attack(1, A, OTHER, 925).replace("925,925,-1", "925,925,25")
        lines = (attack(0, ME, A), attack(.1, A, ME), attack(.2, OTHER, A), kill,
                 reading(1, OTHER, 0, 850), reading(2, OTHER, 400, 900),
                 reading(2, A, 500, 1200), attack(3, A, ME))
        record = native(*lines)
        self.assertFalse(any(a.kind == "max_hp" for a in record.encounter().events))
        self.assertIn("enemy maximum", record.reason)

    def test_heals_use_the_opening_reference_and_minimum_keeps_its_fraction(self):
        case = fight(Action(0, "max_hp", None, "tank", 200), Action(0, "spell", "a", "tank", 100),
                     Action(3, "max_hp", None, "tank", 80), mana=20)
        result = simulate(case)
        self.assertEqual(result["deaths"], 0)
        tank = result["members"][0]
        self.assertEqual((tank["low"], tank["healed"], result["healer_spent"]), (.5, 40, 20))

    def test_cap_alone_never_starts_a_cast_but_changes_the_next_projection(self):
        case = fight(Action(0, "spell", "a", "tank", 10), mana=20,
                     profile=Healer((.3,), (.4,), cast=2, lookback=2, heal_mana=.2))
        cap = Action(1, "max_hp", None, "tank", 25)
        self.assertEqual(simulate(replace(case, events=case.events + (cap,))), simulate(case))
        decision = Action(1, "spell", "b", "tank", 0)
        later = simulate(replace(case, events=case.events + (decision, cap)))
        self.assertEqual((later["healer_spent"], later["members"][0]["healed"]), (20, 2.5))

    def test_a_new_cap_cannot_revive_a_dead_teammate(self):
        case = fight(Action(0, "spell", "a", "mage", 40), Action(.5, "max_hp", None, "mage", 25),
                     Action(1, "spell", "a", "mage", 5), Action(2, "max_hp", None, "mage", 200),
                     Action(3, "heal", "tank", "mage", 10), Action(4, "spell", "mage", "a", 100), mana=0)
        result = simulate(case)
        mage = result["members"][2]
        self.assertEqual((result["deaths"], result["kills"], mage["healed"], mage["taken"]), (1, 0, 0, 45))


class UnloggedHealth(unittest.TestCase):
    """The log can show a player's health change with no hit or heal to explain it."""

    def record(self, *lines):
        # Misses by the tank keep one window open. The timestamp has a fixed width.
        around = (attack(0, A, ME, 0), attack(.1, OTHER, A, None), attack(3.5, ME, A, None), attack(6, ME, A))
        return native(*sorted(around + lines, key=lambda line: line.split("  ")[0]))

    def changes(self, *lines, who=OTHER):
        record = self.record(*lines)
        self.assertTrue(record.encounter())
        return [(a.t, round(a.amount, 6)) for a in record.events if a.kind == "unlogged" and a.dst == who]

    def test_a_cost_and_regeneration_are_replayed_from_consecutive_readings(self):
        self.assertEqual(self.changes(reading(1, OTHER, 900, 1000), reading(2, OTHER, 755, 1000),
                                      reading(3, OTHER, 755, 1000), reading(4, OTHER, 761, 1000)),
                         [(2, -145), (4, 6)])

    def test_logged_hits_and_heals_explain_their_own_changes(self):
        restore = heal(3, OTHER, 150, over=50, src=ME).replace(",900,1000,", ",800,1000,")
        explained = (reading(1, OTHER, 900, 1000), attack(2, A, OTHER, 200), reading(2.5, OTHER, 700, 1000),
                     restore, reading(4, OTHER, 800, 1000))
        self.assertEqual(self.changes(*explained), [])
        # A maximum that changes keeps the percentage, as in the replay.
        self.assertEqual(self.changes(*explained, reading(5, OTHER, 960, 1200)), [])
        self.assertEqual(self.changes(*explained, reading(5, OTHER, 950, 1200)), [(5, -10)])

    def test_a_reading_taken_before_its_hit_is_logged_nets_to_nothing(self):
        self.assertEqual(self.changes(reading(1, OTHER, 900, 1000), reading(2, OTHER, 850, 1000),
                                      attack(2.1, A, OTHER, 50), reading(3, OTHER, 850, 1000)),
                         [(2, -50), (3, 50)])

    def test_a_reading_with_a_later_hit_at_the_same_time_waits(self):
        self.assertEqual(self.changes(reading(1, OTHER, 900, 1000), reading(2, OTHER, 900, 1000),
                                      attack(2, A, OTHER, 50), reading(3, OTHER, 840, 1000)), [(3, -10)])

    def test_a_killing_blow_measures_the_health_that_was_left(self):
        kill = attack(3, A, OTHER, 100).replace("100,100,-1", "100,100,60")
        for hp, delta in ((55, -15), (30, 10), (40, None)):
            with self.subTest(hp=hp):
                found = self.changes(reading(1, OTHER, hp, 1000), kill, reading(4, OTHER, 0, 1000))
                self.assertEqual(found, [(2.999999, delta)] if delta else [])

    def test_the_recorded_blow_kills_in_the_replay(self):
        kill = attack(3, A, OTHER, 100).replace("100,100,-1", "100,100,60")
        for hp in (150, 41, 40, 5):
            record = self.record(attack(.5, OTHER, A, 30), reading(1, OTHER, hp, 1000), kill)
            result = simulate(record.encounter())
            self.assertEqual((record.observed()["deaths"], result["deaths"]), (1, 1))

    def test_a_zero_reading_never_counts_as_a_loss(self):
        self.assertEqual(self.changes(reading(1, OTHER, 900, 1000), reading(2, OTHER, 0, 1000),
                                      event(2, "UNIT_DIED", A, OTHER)), [])


class ReplayedChanges(unittest.TestCase):
    def test_both_plans_share_a_change_that_cannot_kill_or_exceed_the_maximum(self):
        loss, gain = Action(1, "unlogged", None, "mage", -80), Action(2, "unlogged", None, "mage", 500)
        case = fight(Action(0, "spell", "a", "mage", 10), loss, gain, Action(3, "swing", "a", "mage", 20), mana=0)
        for policy in (Policy(), Policy(rescue=True)):
            mage = simulate(case, policy)["members"][2]
            self.assertEqual((mage["died"], mage["low"], mage["taken"], mage["healed"]), (False, .02, 30, 0))
        dead = fight(Action(0, "spell", "a", "mage", 50), gain, Action(3, "spell", "mage", "a", 100), mana=0)
        self.assertEqual((simulate(dead)["deaths"], simulate(dead)["kills"]), (1, 0))

    def test_a_change_applies_after_hits_and_heals_at_the_same_time(self):
        case = fight(Action(1, "unlogged", None, "mage", -30), Action(1, "heal", "tank", "mage", 40),
                     Action(1, "spell", "a", "mage", 25), mana=0)
        self.assertEqual(simulate(case)["members"][2]["low"], .4)

    def test_a_change_alone_offers_no_new_heal_but_counts_at_the_next_decision(self):
        case = fight(Action(0, "spell", "a", "tank", 10), Action(3, "swing", "a", "mage", 0), mana=20)
        loss = Action(1, "unlogged", None, "tank", -40)
        self.assertEqual(simulate(case)["healer_spent"], 0)
        self.assertEqual(simulate(replace(case, seconds=2, events=(*case.events, loss)))["healer_spent"], 0)
        self.assertEqual(simulate(replace(case, events=(*case.events, loss)))["healer_spent"], 20)
