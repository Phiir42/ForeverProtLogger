"""Native party windows, including deaths after the tank's last exchange."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile

import checkout_paths  # noqa: F401
from pipeline import combatlog_lines
from test_party_threat import A, B, HEALER, ME, OTHER, advanced, attack, event, heal
from test_party_sim import CertainTargets, fight
from tools import party_sim
from tools.party_battle import Action, simulate
from tools.party_healer import Cast


def kill(t, src, enemy, amount=1000):
    return attack(t, src, enemy, amount).replace(f"{amount},{amount},-1", f"{amount},{amount},0")


class Windows(CertainTargets):
    def read(self, *lines):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "private.txt"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            cfg = combatlog_lines.read_constants()
            cfg["character"]["guid"] = ME
            return list(party_sim.viewer_rows(path, cfg))

    def test_tail_includes_only_the_same_pack_and_stops_at_its_last_hit(self):
        row, = self.read(attack(0, A, ME), attack(1, OTHER, A), attack(2, ME, A),
                         attack(3, B, OTHER), kill(4, OTHER, A), heal(4.5, OTHER, 20))
        self.assertEqual((row["seconds"], row["enemies"]), (2, 1))
        self.assertEqual(row["observed"]["kill_times"], [4])
        self.assertEqual(row["observed"]["group_damage"], 0)
        self.assertEqual(len(row["observed"]["members"]), 2)
        self.assertEqual(row["model"]["status"], "clear")
        self.assertEqual(row["model"]["seconds"], 4)
        self.assertEqual(row["model"], row["alternative"])
        for secret in ("Player-", "Creature-", "Hidden name", "private.txt"):
            self.assertNotIn(secret, json.dumps(row, allow_nan=False))

    def test_fixed_window_keeps_a_fractional_millisecond_final_attack(self):
        last = attack(2, ME, A, 123).replace("02.000-5", "02.000400-5")
        row, = self.read(attack(0, A, ME), attack(1, OTHER, A), last)
        self.assertEqual(row["model"]["status"], "window")
        self.assertEqual(row["model"]["members"][0]["dealt"], 123)

    def test_recorded_lethal_hit_must_survive_the_same_heal_order_in_both_replays(self):
        full = heal(1, A, 300, over=200, src=A).replace(",900,1000,", ",1000,1000,")
        row, = self.read(attack(0, A, ME), attack(.5, OTHER, A, 0), full, attack(1, ME, A, 200),
                         kill(2, ME, A, 800))
        self.assertEqual(row["model"]["status"], "window")
        self.assertEqual(row["model"]["kills"], 0)
        self.assertIn("reproduce", row["dynamic_reason"])

    def test_dead_enemy_cannot_damage_another_enemy_or_retarget_onto_players(self):
        for spell in ("Explosion", None):
            row, = self.read(attack(0, A, ME), attack(.2, B, OTHER), attack(.3, OTHER, B, 0),
                             attack(1, ME, A, 950), attack(1.3, A, B, 910, spell), attack(2, B, ME))
            self.assertEqual(row["model"]["kills"], 1)
            self.assertEqual(row["model"]["deaths"], 0)
            self.assertEqual(row["model"]["group_damage"], 29)

    def test_paid_cast_without_an_impact_still_competes_for_the_healing_budget(self):
        pull = fight(Action(0, "swing", "a", "tank", 0), Action(0, "swing", "tank", "a", 9),
                     Action(0, "spell", "b", "tank", 40), Action(2.1, "swing", "a", "tank", 10),
                     Action(3, "swing", "tank", "b", 20), Action(4, "swing", "a", "tank", 10), mana=20)
        main, _, spread = party_sim.compare(replace(pull, casts=(Cast(0, 0, "a", 20),)))
        self.assertEqual(main["healer_offense_spent"], 20)
        self.assertEqual(spread, [-28, 0])

    def test_gains_allow_a_later_heal_without_resetting_the_balance(self):
        pull = fight(Action(0, "swing", "a", "tank", 40), mana=0, end=4)
        self.assertEqual(simulate(pull)["healer_spent"], 0)
        paid = replace(pull, recovery=((1, 20), (2, 10), (5, 40)))
        base, alt, _ = party_sim.compare(paid)
        self.assertEqual(base, alt)
        self.assertEqual(base["members"][0]["healed"], 40)
        self.assertEqual((base["healer_recovered"], base["healer_spent"], base["healer_left"]), (30, 20, 10))
        self.assertEqual(simulate(replace(paid, events=pull.events + (Action(.3, "free", "mage", "a", 0),))), base)

    def test_credit_stops_at_the_pool_cap_death_or_final_kill(self):
        pull = fight(Action(0, "swing", "a", "tank", 1), Action(1, "spell", "a", "priest", 100),
                     mana=95, end=3)
        check = replace(pull, recovery=((0, 20), (1, 32), (2, 30)), casts=(Cast(.1, .1, "a", 15),))
        result = simulate(check)
        self.assertEqual((result["healer_left"], result["healer_recovered"]), (85, 5))
        early = replace(check, events=(Action(.5, "swing", "tank", "a", 100),
                                       Action(1, "swing", "tank", "b", 100)), kills=(.5, 1),
                        recovery=((0, 20), (2, 30)))
        self.assertEqual(simulate(early)["healer_left"], 85)

    def test_a_measured_increase_can_fund_the_next_recorded_spell(self):
        opening = attack(.2, HEALER, A, 10).replace("0,100,100,0,", "0,5,100,0,")
        cost = advanced(HEALER).replace("0,100,100,0,", "0,15,100,15,")
        cast = event(1.5, "SPELL_CAST_SUCCESS", HEALER, A, '1,"Smite",0x2,' + cost)
        row, = self.read(attack(0, A, ME, 10), opening, heal(.8, ME, 5),
                         cast, attack(1.5, HEALER, A, 5, "Smite"), kill(2.5, ME, A))
        self.assertEqual(row["observed"]["healer_recovered"], 10)
        self.assertEqual(row["model"]["healer_recovered"], 10)
        self.assertEqual(row["model"]["healer_offense_spent"], 15)
        self.assertEqual(row["model"]["healer_left"], 0)

    def test_combined_schedule_prices_linked_offense_once_and_changes_the_kill(self):
        cost = advanced(HEALER).replace("0,100,100,0,", "0,100,100,15,")
        cast = event(1.5, "SPELL_CAST_SUCCESS", HEALER, A, '1,"Smite",0x2,' + cost)
        row, = self.read(attack(0, A, ME, 10), attack(.5, ME, A, 20), heal(.8, ME, 5),
                         cast, attack(1.5, HEALER, A, 5, "Smite"), kill(2.5, ME, A))
        self.assertEqual(row["observed"]["healer_offense_spent"], 15)
        self.assertEqual(row["observed"]["healer_attacks"], 1)
        self.assertEqual(row["model"]["healer_offense_spent"], 15)
        self.assertGreaterEqual(row["model"]["healer_spent"], 15)
        self.assertEqual(row["model"]["healer_spent"] + row["model"]["healer_left"], 100)
        self.assertEqual(row["model"]["kill_times"], [2.5])

    def test_partial_inconsistent_and_duplicate_kills_keep_the_recorded_window(self):
        for suffix in ([], [kill(8, OTHER, A)], [kill(3, OTHER, A, 10)],
                       [kill(2.5, OTHER, A), kill(3, OTHER, A)],
                       [event(3, "UNIT_DIED", ME, A)]):
            with self.subTest(suffix=suffix):
                row, = self.read(attack(0, A, ME), attack(1, OTHER, A), attack(2, ME, A), *suffix)
                self.assertEqual(row["model"]["status"], "window")
                self.assertIsNone(row["observed"]["seconds"])
                self.assertEqual(row["observed"]["kill_times"], [])
                self.assertEqual(row["observed"]["kills"], 0)
                self.assertTrue(row["dynamic_reason"])

    def test_a_death_shown_after_the_window_counts_if_no_later_hit_explains_it(self):
        def evidence(who, zero=2.006, marker=2.024):
            block = advanced(who).replace(",900,", ",0,")
            return (event(zero, "SPELL_CAST_SUCCESS", who, who, '2,"Buff",0x2,' + block),
                    event(marker, "UNIT_DIED", A, who))

        lines = attack(0, ME, A), attack(1, OTHER, A), attack(1.5, A, OTHER, 50), attack(2, A, ME, 100)
        zero, marker = evidence(ME)
        late = evidence(ME, 2.03)
        mage, bolt = evidence(OTHER), attack(2.003, A, OTHER, 5, "Bolt")
        for after, who in (((zero, marker), "You"), ((late[1], late[0]), "You"), ((zero,), None), ((marker,), None),
                           (mage, "Member 1"), ((bolt, *mage), None), ((bolt, zero, marker), "You")):
            with self.subTest(after=after):
                row, = self.read(*lines, *after)
                died = [m["label"] for m in row["observed"]["members"] if m["died"]]
                self.assertEqual(died, [who] if who else [])
                self.assertEqual([m["low"] for m in row["observed"]["members"] if m["died"]], [0] if who else [])
        # The same evidence after the last kill of a verified pack.
        row, = self.read(attack(0, A, ME), attack(1, OTHER, A), attack(2, A, ME, 100), kill(3, OTHER, A),
                         *evidence(ME, 3.2, 3.3))
        self.assertEqual((row["observed"]["status"], row["observed"]["deaths"]), ("clear", 1))

    def test_heals_can_prevent_a_false_kill_and_next_pull_cannot_complete_this_one(self):
        row, = self.read(attack(0, A, ME), attack(1, OTHER, A, 200), attack(2, ME, A, 200),
                         heal(3, A, 300, src=A), kill(4, OTHER, A, 520))
        self.assertEqual(row["model"]["status"], "window")
        first, second = self.read(attack(0, A, ME), attack(1, OTHER, A), attack(2, ME, A),
                                  attack(8, ME, B), kill(9, OTHER, A), attack(10, B, ME))
        self.assertEqual(first["observed"]["kills"], 0)
        self.assertEqual(first["model"]["status"], "window")
        self.assertEqual(second["index"], 1)
