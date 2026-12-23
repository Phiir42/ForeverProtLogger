"""Synthetic party decisions, including native log windows and the data sent to the local viewer."""
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import checkout_paths  # noqa: F401
from model.pull_healer import Healer
from pipeline import combatlog_lines
from test_party_threat import A, B, HEALER, ME, OTHER, OUTSIDE, PET, advanced, attack, event, fury, heal
from tools import party_battle, party_sim, party_targets
from tools.party_battle import Action, Fight, Policy, Unit, simulate
from tools.party_healer import Cast


def fight(*events, mana=100, end=10, profile=None):
    return Fight((Unit("tank", 100, 100), Unit("priest", 100, 100), Unit("mage", 50, 50)),
                 (Unit("a", 100, 100), Unit("b", 100, 100)), events, end, "priest", mana, 100,
                 profile or Healer((0.3,), (0.4,), cast=2, heal_mana=0.2))


def paid_heal(*casts, **changes):
    """An enemy on the priest. The threat of a heal worth 40 HP for 20 mana keeps it there after the tank attacks it."""
    pull = fight(Action(0, "swing", "a", "priest", 0), Action(0, "spell", "b", "tank", 60),
                 Action(1.5, "heal", "priest", "tank", 40, cast=len(casts)), Action(2, "swing", "tank", "b", 9),
                 Action(3, "swing", "a", "priest", 10))
    heal_cast = Cast(1.5, 1.5, "tank", 20, False, heal="direct")
    return replace(pull, casts=(*casts, heal_cast), **changes)


def certain(threat, current, players, tank, healer, hit, judged):
    """The highest threat takes practically every roll. Ties keep the current target."""
    order = sorted(players, key=lambda key: (threat[key], key == current), reverse=True)
    edges = [0, *(1 - 1e-9 * i for i in reversed(range(len(order))))]
    return dict(zip(order, zip(edges, edges[1:])))


class CertainTargets(unittest.TestCase):
    """Replace the measured chances where a test needs to know who takes a swing."""

    def setUp(self):
        patch = mock.patch.object(party_targets, "spans", certain)
        patch.start()
        self.addCleanup(patch.stop)


class PartyBattle(CertainTargets):
    def test_same_time_threat_future_add_and_extra_wake(self):
        pull = fight(Action(0, "swing", "tank", "a", 10), Action(1, "spell", "mage", "a", 20),
                     Action(1, "swing", "a", "tank", 5), Action(2, "swing", "a", "tank", 10))
        base = simulate(pull)
        self.assertEqual([p["taken"] for p in base["members"]], [5, 0, 19])
        self.assertEqual(simulate(pull, Policy(rescue=True)), base)
        wakes = (Action(.5, "spell", "mage", "a", 0), Action(11, "swing", "b", "priest", 100))
        self.assertEqual(simulate(replace(pull, events=pull.events + wakes)), base)
        self.assertEqual(simulate(pull), base)

    def test_rescue_redirects_only_tank_swings_to_a_living_attacker(self):
        pull = fight(Action(0, "spell", "mage", "a", 10), Action(1, "swing", "a", "mage", 5),
                     Action(2, "spell", "tank", "b", 50), Action(3, "swing", "tank", "b", 20),
                     Action(4, "swing", "a", "mage", 50), Action(5, "spell", "mage", "b", 50))
        base = simulate(pull)
        alt = simulate(pull, Policy(rescue=True))
        self.assertEqual((base["deaths"], base["group_damage"], base["redirects"], base["kills"]), (1, 50, 0, 0))
        self.assertEqual((alt["deaths"], alt["group_damage"], alt["redirects"], alt["kills"]), (0, 5, 1, 1))
        self.assertAlmostEqual(alt["members"][0]["taken"], 50 / 1.9)
        self.assertEqual(base["members"][2]["dealt"], 10)
        self.assertEqual(alt["members"][2]["dealt"], 60)
        self.assertEqual(base, simulate(pull))

    def test_kills_remove_the_enemys_actions_and_the_partys_damage_moves_on(self):
        pull = fight(Action(0, "spell", "mage", "b", 50), Action(1, "swing", "tank", "a", 120),
                     Action(2, "swing", "a", "priest", 150), Action(3, "spell", "tank", "a", 60),
                     Action(4, "swing", "tank", "a", 55), Action(5, "spell", "b", "tank", 20))
        row = simulate(pull)
        self.assertEqual((row["kills"], row["deaths"], row["members"][0]["dealt"]), (2, 0, 150))
        self.assertEqual(sum(m["taken"] for m in row["members"]), 0)
        late = fight(Action(1, "swing", "tank", "a", 120), Action(2, "swing", "tank", "a", 80),
                     Action(3, "spell", "mage", "b", 20))
        self.assertEqual(simulate(late)["members"][0]["dealt"], 100)

    def test_single_healer_triage_lock_mana_and_overheal(self):
        pull = fight(Action(0, "spell", "a", "mage", 25), Action(0, "spell", "b", "tank", 40),
                     Action(1, "spell", "a", "priest", 80), Action(1, "heal", "tank", "mage", 15), mana=40)
        row = simulate(pull)
        self.assertEqual([m["healed"] for m in row["members"]], [0, 40, 25])
        self.assertEqual((row["healer_spent"], row["healer_left"]), (40, 0))
        partial = simulate(replace(pull, seconds=1.999))
        self.assertEqual(partial["healer_spent"], 0)
        self.assertEqual(partial["members"][2]["healed"], 15)
        short = simulate(replace(pull, mana=19))
        self.assertEqual((short["healer_spent"], short["healer_left"]), (0, 19))

    def test_generated_heals_keep_unlinked_spell_impacts_but_block_concurrent_swings(self):
        pull = fight(Action(0, "spell", "a", "tank", 60), Action(.25, "heal", "priest", "tank", 20),
                     Action(.5, "spell", "priest", "a", 25), Action(1, "swing", "priest", "a", 10),
                     Action(1.5, "swing", "a", "priest", 5), Action(2.5, "spell", "priest", "a", 65),
                     Action(3, "spell", "priest", "a", 50), mana=20)
        heal_cast = Cast(.25, .25, "tank", 20, False, heal="direct")
        replaced = replace(pull, casts=(heal_cast,), events=(pull.events[0], replace(pull.events[1], cast=0),
                                                             *pull.events[2:]))
        for row in (simulate(replaced), simulate(replaced, Policy(rescue=True))):
            tank, priest, _ = row["members"]
            self.assertEqual((tank["taken"], tank["healed"]), (60, 40))
            self.assertEqual((priest["dealt"], priest["taken"], row["kills"]), (100, 5, 1))
            self.assertEqual((row["healer_spent"], row["healer_left"]), (20, 0))
            self.assertEqual((row["healer_unlinked"], row["healer_swings_blocked"]), (3, 1))
        recorded = simulate(replace(pull, mana=None))
        self.assertEqual(recorded["members"][0]["healed"], 20)
        self.assertEqual(recorded["members"][1]["dealt"], 100)
        self.assertIsNone(recorded["healer_spent"])

    def test_healer_miss_engages_add_for_healing_threat(self):
        pull = fight(Action(0, "swing", "tank", "a", 15), Action(.1, "swing", "a", "tank", 40),
                     Action(.2, "swing", "priest", "b", 0), Action(2.2, "swing", "a", "tank", 10))
        self.assertEqual(simulate(pull)["off_tank_swings"], 1)
        before = replace(pull.events[2], t=.05)
        earlier = replace(pull, events=pull.events[:2] + (before, pull.events[3]))
        self.assertEqual(simulate(earlier)["off_tank_swings"], 0)
        self.assertEqual(simulate(replace(pull, events=pull.events[:2] + pull.events[3:]))["off_tank_swings"], 1)

    def test_healer_death_cancels_recorded_attacks_and_generated_healing(self):
        pull = fight(Action(0, "spell", "a", "tank", 60), Action(.5, "spell", "priest", "a", 10),
                     Action(1, "swing", "priest", "a", 90), Action(1, "spell", "b", "priest", 100),
                     Action(2, "spell", "priest", "b", 100))
        row = simulate(pull)
        self.assertEqual((row["members"][1]["dealt"], row["kills"], row["deaths"]), (10, 0, 1))
        self.assertEqual((row["healer_spent"], row["members"][0]["healed"]), (0, 0))

    def test_healing_only_sensitivity_keeps_recorded_attacks_in_both_main_trials(self):
        # The priest's spell holds the enemy against the tank's moved swing. Without it the swing brings the enemy back.
        pull = fight(Action(0, "swing", "a", "priest", 0), Action(0, "spell", "priest", "a", 30),
                     Action(1, "swing", "a", "priest", 5), Action(2, "swing", "tank", "b", 20),
                     Action(3, "swing", "a", "priest", 20), mana=0)
        replay, alternative, limits = party_sim.compare(pull)
        self.assertEqual([(r["group_damage"], r["redirects"], r["healer_attacks"]) for r in (replay, alternative)],
                         [(25, 0, 1), (25, 1, 1)])
        self.assertEqual(limits, [-20, 0])

    def test_caster_or_patient_death_cancels_direct_heal_and_no_resurrection(self):
        for who in ("priest", "tank"):
            with self.subTest(who=who):
                pull = fight(Action(0, "spell", "a", "tank", 40), Action(2, "spell", "b", who, 110),
                             Action(3, "heal", "mage", who, 100), Action(4, "swing", who, "a", 200))
                row = simulate(pull)
                self.assertEqual((row["deaths"], row["healer_spent"], row["kills"]), (1, 0, 0))
                self.assertEqual(sum(m["healed"] for m in row["members"]), 0)

    def test_dead_tank_leaves_enemy_attacking_next_living_member(self):
        pull = fight(Action(0, "swing", "tank", "a", 20), Action(0, "spell", "mage", "a", 10),
                     Action(1, "swing", "a", "tank", 100), Action(2, "swing", "a", "tank", 100),
                     Action(3, "swing", "a", "tank", 100), Action(4, "swing", "a", "tank", 100))
        row = simulate(pull)
        self.assertEqual((row["deaths"], row["off_tank_swings"]), (3, 2))
        self.assertTrue(all(m["low"] == 0 for m in row["members"]))

    def test_five_players_and_two_matching_targets_keep_their_own_health_and_threat(self):
        pull = fight(Action(0, "spell", "mage", "a", 10), Action(0, "spell", "hunter", "b", 20),
                     Action(1, "swing", "a", "mage", 5), Action(1, "swing", "b", "hunter", 7),
                     Action(2, "spell", "rogue", "a", 11), Action(3, "swing", "a", "mage", 40),
                     Action(3, "swing", "b", "hunter", 6))
        full = replace(pull, members=pull.members + (Unit("hunter", 50, 50), Unit("rogue", 80, 80)))
        row = simulate(full)
        self.assertEqual([p["taken"] for p in row["members"]], [0, 0, 5, 13, 40])
        self.assertEqual([p["healed"] for p in row["members"]], [0, 0, 0, 0, 40])
        self.assertEqual(row["group_damage"], 58)

    def test_only_effective_healing_splits_threat_and_late_enemy_gets_none(self):
        pull = fight(Action(0, "swing", "tank", "a", 15), Action(.1, "swing", "a", "tank", 40),
                     Action(2.2, "swing", "a", "tank", 10), Action(3, "swing", "b", "tank", 10))
        self.assertEqual([m["taken"] for m in simulate(pull)["members"]], [50, 28, 0])
        for extra in (Action(.2, "swing", "tank", "b", 15), Action(.2, "heal", "mage", "tank", 15)):
            with self.subTest(extra=extra):
                row = simulate(replace(pull, events=pull.events + (extra,)))
                self.assertEqual(row["off_tank_swings"], 0)
        dead = (Action(.2, "swing", "tank", "b", 100),)
        self.assertEqual(simulate(replace(pull, events=pull.events + dead))["off_tank_swings"], 1)

    def test_renew_ticks_wait_for_global_cooldown_and_stop_at_the_boundary(self):
        preset = Healer((.5,), (.4,), cast=2, heal_mana=.2, hot_deficit=(.1,), hot=.25, hot_chance=1, hot_mana=.1)
        pull = fight(Action(0, "spell", "a", "tank", 15), Action(.5, "spell", "a", "mage", 30),
                     profile=preset, end=3, mana=30)
        row = simulate(pull)
        self.assertEqual((row["healer_spent"], row["members"][0]["healed"]), (10, 5))
        later = simulate(replace(pull, seconds=3.5))
        self.assertEqual((later["healer_spent"], later["members"][2]["healed"]), (30, 30))

    def test_cast_and_hit_share_a_timestamp_even_when_float_addition_rounds_down(self):
        for t, deaths in ((2.118999, 1), (2.119, 1), (2.119001, 0)):
            with self.subTest(t=t):
                pull = fight(Action(.119, "spell", "a", "tank", 40), Action(t, "spell", "b", "tank", 80),
                             end=t)
                row = simulate(pull)
                self.assertEqual((row["deaths"], row["healer_spent"]), (deaths, 0 if deaths else 20))

    def test_cast_on_window_edge_and_positive_duration_below_one_clock_tick(self):
        for cast, end in ((.2, .3), (.0004, .1004), (.0000001, .100001)):
            with self.subTest(cast=cast):
                h = Healer((.3,), (.4,), cast=cast, heal_mana=.2)
                pull = fight(Action(.1, "spell", "a", "tank", 40), profile=h, end=end)
                self.assertEqual(simulate(pull)["healer_spent"], 20)
                self.assertEqual(simulate(replace(pull, seconds=end - .000001))["healer_spent"], 0)

    def test_renew_tick_loses_ties_with_lethal_damage(self):
        h = Healer((.9,), (.4,), cast=2, heal_mana=.2, hot_deficit=(.1,), hot=.25, hot_chance=1, hot_mana=.1)
        pull = fight(Action(.119, "spell", "a", "tank", 15), Action(3.119, "spell", "b", "tank", 85), profile=h)
        row = simulate(pull)
        self.assertEqual((row["deaths"], row["members"][0]["healed"], row["healer_spent"]), (1, 0, 10))

    def test_dead_player_cannot_engage_an_add_or_divert_heal_threat(self):
        pull = fight(Action(0, "spell", "a", "mage", 100), Action(0, "swing", "tank", "a", 15),
                     Action(.1, "swing", "a", "tank", 40), Action(2.2, "swing", "a", "tank", 10))
        self.assertEqual(simulate(pull)["off_tank_swings"], 1)
        ghost = Action(1, "swing", "mage", "b", 10)
        self.assertEqual(simulate(replace(pull, events=pull.events + (ghost,))), simulate(pull))

    def test_redirect_cannot_engage_the_abandoned_target_or_give_it_heal_threat(self):
        pull = fight(Action(0, "spell", "mage", "a", 10), Action(1, "swing", "a", "mage", 5),
                     Action(2, "swing", "tank", "b", 20), Action(3, "heal", "mage", "mage", 5),
                     Action(4, "swing", "b", "tank", 10), mana=0)
        policy = Policy(rescue=True)
        row = simulate(pull, policy)
        self.assertEqual((row["redirects"], row["group_damage"]), (1, 5))
        self.assertEqual(row["members"][0]["taken"], 10)
        trial = party_battle._Battle(pull, policy)
        trial.run()
        self.assertEqual(trial.threat["b"]["mage"], 0)
        # A real exchange including a miss still gives the healer threat on that enemy.
        for contact in (Action(2, "swing", None, "b", 1), Action(2, "swing", "mage", "b", 0),
                        Action(2, "swing", "b", "tank", 0)):
            with self.subTest(contact=contact):
                trial = party_battle._Battle(replace(pull, events=pull.events + (contact,)), policy)
                trial.run()
                self.assertGreater(trial.threat["b"]["mage"], 0)

    def test_recovery_swing_when_target_dies_on_the_same_timestamp(self):
        pull = fight(Action(0, "spell", "mage", "a", 10), Action(1, "swing", "a", "mage", 5),
                     Action(2, "spell", "mage", "a", 90), Action(2, "swing", "tank", "b", 20),
                     Action(3, "heal", "mage", "mage", 5), Action(4, "swing", "b", "tank", 10), mana=0)
        row = simulate(pull, Policy(rescue=True))
        self.assertEqual((row["redirects"], row["kills"], row["group_damage"]), (0, 1, 5))
        self.assertEqual(row["members"][0]["dealt"], 20)

    def test_uncertain_opening_mana_changes_only_sensitivity(self):
        fixed = party_sim.compare(paid_heal(mana=0))
        varied = party_sim.compare(paid_heal(mana=0, mana_high=20))
        self.assertEqual(fixed[:2], varied[:2])
        self.assertEqual([m["healed"] for m in varied[0]["members"]], [0, 0, 0])
        self.assertEqual((fixed[2], varied[2]), ([-10, -10], [-10, 0]))

    def test_unknown_fury_is_a_separate_sensitivity(self):
        pull = fight(Action(0, "swing", "a", "tank", 0), Action(0, "spell", "tank", "a", 10, rates=(1, 2)),
                     Action(1, "swing", "mage", "a", 15),
                     Action(2, "swing", "a", "tank", 10))
        self.assertEqual(simulate(pull)["off_tank_swings"], 0)
        self.assertEqual(simulate(pull, Policy(fury=False))["off_tank_swings"], 1)


class PartyLogs(CertainTargets):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, "private-name.txt")
        self.consts = combatlog_lines.read_constants()
        self.consts["character"]["guid"] = ME

    def read(self, *lines):
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return list(party_sim.viewer_rows(self.path, self.consts))

    def test_viewer_and_cli_do_not_name_players_or_count_swing_twice(self):
        block = advanced(HEALER).replace("0,100,100,0,", "0,80,100,20,")
        landed = attack(1, A, ME, 100).replace("SWING_DAMAGE,", "SWING_DAMAGE_LANDED,").replace(
            advanced(A), advanced(ME))
        row, = self.read(fury(0, "APPLIED"), attack(1, A, ME, 100), landed, attack(2, OTHER, A, 50),
                         attack(3, A, ME, 100), event(4, "SPELL_CAST_SUCCESS", HEALER, ME, '2,"Heal",0x2,' + block),
                         heal(4, ME, 70, over=10, absorbed=10), attack(5, ME, A, 300), attack(6, A, ME, 100))
        self.assertEqual((row["index"], row["start"], row["enemies"]), (0, "2026-12-09T20:00:01.000", 1))
        obs = row["observed"]
        self.assertEqual([m["label"] for m in obs["members"]], ["You", "Member 1", "Likely healer"])
        self.assertEqual((obs["members"][0]["taken"], obs["members"][0]["healed"], obs["healer_spent"]),
                         (300, 50, 20))
        self.assertEqual(row["model"]["members"][0]["taken"], 200)
        self.assertEqual(row["model"]["members"][1]["taken"], 190)
        self.assertEqual(row["model"]["healer_left"] + row["model"]["healer_spent"], 80)
        self.assertIn("First healer mana", " ".join(row["warnings"]))
        self.assertEqual(len(row["group_delta_range"]), 2)
        text = StringIO()
        with redirect_stdout(text):
            party_sim.main(["--guid", ME, "--details", str(self.path)])
        self.assertIn("Likely healer", text.getvalue())
        self.assertIn("estimated mana", text.getvalue())
        self.assertNotIn("No regeneration", text.getvalue())
        for secret in ("Player-", "Creature-", "Hidden name", "private-name"):
            self.assertNotIn(secret, text.getvalue() + json.dumps(row, allow_nan=False))

    def test_nonmembers_unknown_health_and_separate_pulls(self):
        first, second = self.read(attack(0, ME, A), attack(1, A, OTHER, None), attack(1.5, A, OUTSIDE),
                                  attack(2, A, PET), attack(3, A, ME), attack(10, ME, B), attack(11, B, ME))
        self.assertIsNone(first["model"])
        self.assertIsNone(first["observed"]["members"][1]["low"])
        self.assertEqual(len(first["observed"]["members"]), 2)
        self.assertEqual(first["observed"]["off_tank_swings"], 1)
        self.assertTrue(first["warnings"])
        self.assertIsNone(second["alternative"])
        self.assertEqual(second["observed"]["off_tank_swings"], 0)
        self.assertEqual(len(second["observed"]["members"]), 1)
        self.assertIsNone(second["observed"]["healer_spent"])

    def test_measured_deaths_distinct_from_estimates_and_overkill(self):
        kill = attack(3, ME, A, 1000).replace("1000,1000,-1", "1000,1000,130")
        hit = attack(2, A, OTHER, 520).replace("520,520,-1", "520,520,20")
        mage = attack(1, OTHER, A, 10).replace(",900,1000,", ",500,1000,")
        row, = self.read(attack(0, A, ME), attack(.5, ME, A, 20), mage, hit, event(2, "UNIT_DIED", A, OTHER, "1"),
                         kill, event(3, "PARTY_KILL", ME, A), event(3, "UNIT_DIED", ME, A))
        obs = row["observed"]
        self.assertEqual((obs["deaths"], obs["kills"], obs["members"][0]["dealt"]), (1, 1, 890))
        self.assertEqual(obs["members"][1]["taken"], 500)
        self.assertEqual(row["model"]["deaths"], 0)
        self.assertEqual(row["model"]["kills"], 1)
        self.assertIsNone(row["model"]["healer_spent"])

    def test_standalone_player_death_markers_keep_positive_health_and_later_actions(self):
        for flag in ("1", "0", ""):
            with self.subTest(flag=flag):
                marker = event(2, "UNIT_DIED", A, OTHER, flag)
                row, = self.read(attack(0, ME, A), attack(1, OTHER, A), marker, marker,
                                 attack(3, OTHER, A, 15), attack(4, A, ME))
                obs = row["observed"]
                self.assertEqual((obs["deaths"], obs["members"][1]["low"], obs["members"][1]["dealt"]),
                                 (0, .9, 25))
                self.assertIn("Unconfirmed player death", " ".join(row["warnings"]))

    def test_last_player_death_marker_needs_evidence_and_zero_health_confirms_it(self):
        marker = event(3, "UNIT_DIED", A, OTHER, "1")
        for hp, expected in [(0, 1), (100, 0)]:
            with self.subTest(hp=hp):
                landed = attack(2, A, OTHER).replace("SWING_DAMAGE,", "SWING_DAMAGE_LANDED,")
                landed = landed.replace(advanced(A), advanced(OTHER).replace(",900,", f",{hp},"))
                row, = self.read(attack(0, ME, A), attack(1, OTHER, A), attack(2, A, OTHER), landed,
                                 marker, attack(3, A, ME))
                self.assertEqual(row["observed"]["deaths"], expected)
                self.assertEqual(row["observed"]["members"][1]["low"], hp / 1000)

    def test_missing_heal_does_not_become_zero_or_name_a_healer(self):
        row, = self.read(attack(1, A, ME, 30), heal(2, ME, 50, absorbed="bad"), attack(3, ME, A))
        self.assertIsNone(row["observed"]["members"][0]["healed"])
        self.assertIsNone(row["model"])
        self.assertTrue(row["warnings"])
        self.assertNotIn("Likely healer", str(row))

    def test_no_pulls(self):
        self.assertEqual(self.read(attack(1, A, OTHER)), [])
