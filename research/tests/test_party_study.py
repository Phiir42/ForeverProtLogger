"""The study that sorts forecast errors by cause and measures the switch. Synthetic pulls only."""
from collections import Counter
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import checkout_paths  # noqa: F401
from pipeline import combatlog_lines
from test_party_sim import CertainTargets
from test_party_switch import FOLLOW, party
from test_party_threat import A, B, HEALER, ME, OTHER, attack, event, heal
from research import party_study
from research.party_battle import Action, _Battle


LINES = (attack(0, ME, A, 40), attack(0, B, ME, 5), attack(.2, OTHER, A, 55, "Bolt"), attack(.3, OTHER, A, 5),
         attack(.5, HEALER, A, 1),
         attack(1, A, OTHER, 20), attack(1.5, ME, B, 40), heal(2, ME, 5), attack(3, A, HEALER, 30),
         attack(3.5, ME, B, 40), attack(5, A, OTHER, 20), attack(6, B, ME, 5), attack(7, ME, A, 10),
         attack(9, A, ME, 5))


def read(*lines):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "private-name.txt")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        consts = combatlog_lines.read_constants()
        consts["character"] = {"guid": ME}
        return list(party_study.rows(path, consts))


class Measure(unittest.TestCase):
    def test_a_pull_keeps_no_names_and_its_replay_has_every_recorded_death(self):
        with patch.object(party_study, "ROLLS", 2):
            row, = read(*LINES[:-1], attack(8, A, OTHER, 1000).replace("1000,1000,-1", "1000,1000,100"), LINES[-1])
        self.assertTrue(row["model"])
        self.assertEqual((row["enemies"], row["loose"], row["healer"]), (2, 8, True))
        self.assertEqual({key: n for key, n in row["deaths"].items() if key[0] == "Both" and key[2] != "neither"},
                         {("Both", "other", "matched"): 1})
        for name in party_study.FOLLOWED:
            self.assertAlmostEqual(sum(n for key, n in row["deaths"].items() if key[0] == name), 3)
        wrong = sum(n for key, n in row["deaths"].items() if key[0] == "Neither" and key[2] in ("false", "missed"))
        self.assertAlmostEqual(sum(row["causes"].values()), wrong)
        for private in ("Player-", "Creature-", "Hidden name", "private"):
            self.assertNotIn(private, str(row))

    def test_the_rule_is_scored_on_every_swing_it_had_to_choose_for(self):
        with patch.object(party_study, "ROLLS", 1):
            row, = read(*LINES)
        turns = row["turns"]
        # The log gives each enemy's first target. That leaves one choice by B on you and three by A on teammates.
        self.assertEqual((turns["you", "swings"], turns["teammate", "swings"]), (1, 3))
        self.assertEqual((turns["you", "stay", "logged"], turns["teammate", "teammate", "logged"],
                          turns["teammate", "you", "logged"]), (1, 2, 1))
        for source in ("you", "teammate"):
            expected = sum(n for key, n in turns.items() if key[0] == source and key[-1] == "expected")
            self.assertAlmostEqual(expected, turns[source, "swings"])
            self.assertGreater(turns[source, "loss"], 0)

    def test_a_single_player_gives_no_measurements(self):
        row, = read(attack(0, ME, A), attack(1, A, ME))
        self.assertFalse(row["model"])
        self.assertNotIn("plans", row)

    def test_loose_time_ends_with_the_next_swing_at_you_or_the_enemys_death(self):
        swings = [Action(t, "swing", src, dst, 5) for t, src, dst in (
            (0, "a", "tank"), (1, "a", "mage"), (3, "a", "mage"), (6, "a", "tank"), (4, "b", "priest"))]
        record = SimpleNamespace(me="tank", healer="priest", enemies=["a", "b"], kills=(9, 11), end=20, events=swings)
        self.assertEqual(party_study.loose(record), (7, True))
        record.kills = ()
        self.assertEqual(party_study.loose(record), (16, True))
        record.events = swings[:4]
        self.assertEqual(party_study.loose(record), (5, False))
        record.events = swings[:1]
        self.assertEqual(party_study.loose(record), (0, False))


class Plans(CertainTargets):
    def trial(self, kind, *events):
        case = party(Action(0, "spell", "mage", "a", 100), Action(0, "swing", "a", "mage", 10),
                     Action(0, "swing", "b", "tank", 0), *events)
        battle = _Battle(case, FOLLOW)
        base = battle.run()
        return base, kind(case, replace(FOLLOW, rescue=True), battle).run()

    def test_the_control_moves_the_attack_to_an_enemy_on_the_tank(self):
        three = replace(party(), enemies=(*party().enemies, replace(party().enemies[0], key="c")))
        events = (Action(0, "spell", "mage", "a", 100), Action(0, "swing", "a", "mage", 10),
                  Action(0, "swing", "b", "tank", 0), Action(0, "swing", "c", "tank", 0),
                  Action(1, "swing", "tank", "b", 300), Action(2, "swing", "tank", "a", 300))
        for reach, dealt in ((None, dict(a=400, c=300)), (frozenset("abc"), dict(a=400, c=300)),
                             (frozenset("ab"), dict(a=400, b=300)), (frozenset("bc"), dict(a=400, b=300))):
            with self.subTest(reach=reach):
                case = replace(three, events=(*events[:4], *(replace(e, reach=reach) for e in events[4:])))
                battle = _Battle(case, FOLLOW)
                battle.run()
                control = party_study._Control(case, replace(FOLLOW, rescue=True), battle)
                moved = control.run()["redirects"]
                self.assertEqual({k: 9000 - hp for k, hp in control.hp.items() if k in "abc" and hp < 9000}, dealt)
                self.assertEqual(moved, "c" in dealt)

    def test_changes_count_who_was_saved_and_who_was_lost(self):
        base, trial = self.trial(_Battle, Action(1, "swing", "tank", "b", 300), Action(2, "swing", "a", "mage", 40))
        change = party_study._change(base, trial)
        self.assertEqual((change["moved"], change["pulls"], change["others"]), (1, 1, -40))
        self.assertGreater(change["tank"], 0)
        self.assertEqual(party_study._change(base, base), dict(moved=0, pulls=0, others=0, tank=0, mana=0, **{
            who + end: 0 for who in ("tank", "teammate") for end in (" saved", " lost")}))
        died = dict(trial, members=[dict(m, died=i == 0) for i, m in enumerate(trial["members"])])
        lost, saved = party_study._change(trial, died), party_study._change(died, trial)
        self.assertEqual((lost["tank lost"], lost["tank saved"], lost["teammate lost"]), (1, 0, 0))
        self.assertEqual((saved["tank lost"], saved["tank saved"]), (0, 1))

    def test_the_cause_is_the_choice_that_repairs_the_forecast(self):
        def trials(targets, heals):
            return {name: dict(members=[dict(died=died)]) for name, died in
                    (("Enemy targets", targets), ("Heals", heals))}
        for targets, heals, cause in ((True, False, "Enemy targets"), (False, True, "Heals"), (True, True, "Either"),
                                      (False, False, "Only both")):
            self.assertEqual(party_study._cause(True, trials(targets, heals), 0), cause)


class Report(unittest.TestCase):
    def test_the_interval_resamples_whole_sessions(self):
        rows = [dict(session=i % 4, x=(10, -10, 0, 0)[i % 4]) for i in range(80)]
        total, low, high = party_study.spread(rows, lambda row: row["x"])
        self.assertEqual(total, 0)
        self.assertLessEqual(low, -400)
        self.assertGreaterEqual(high, 400)
        self.assertEqual(party_study.spread(rows, lambda row: 1), (80, 80, 80))
        self.assertEqual(party_study.spread([], lambda row: 1), (0, 0, 0))

    def test_only_the_chosen_half_is_opened_and_the_output_names_nobody(self):
        opened, original = [], party_study.rows

        def rows(path, consts):
            opened.append(Path(path).name)
            return original(path, consts)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Logs/warcraftlogsarchive").mkdir(parents=True)
            (root / "config").mkdir()
            (root / "config/local.yaml").write_text(json.dumps(dict(paths=dict(forever_root=root.as_posix()),
                                                                    character=dict(guid=ME))), encoding="utf-8")
            names = [f"WoWCombatLog-112{day}26_110000.txt" for day in range(3)]
            for day, name in enumerate(names):
                text = "\n".join(LINES).replace("12/9/2026", f"11/2{day}/2026")
                (root / "Logs" / name).write_text(text + "\n", encoding="utf-8")
            texts = {}
            for half in ([], ["--half", "development"], ["--half", "held out"]):
                output = StringIO()
                with patch.multiple(party_study, rows=rows, ROLLS=1), redirect_stdout(output):
                    party_study.main(["--root", str(root), "--workers", "1", *half])
                texts[tuple(half)] = output.getvalue(), opened[:]
                opened.clear()
        self.assertEqual([files for _, files in texts.values()], [names, names[::2], names[1:2]])
        both, development, held = (text for text, _ in texts.values())
        self.assertIn("Development half", both)
        self.assertIn("Held out half", both)
        self.assertNotIn("Held out half", development)
        self.assertIn("2 pulls in 2 log sessions", development)
        self.assertIn("1 pulls in 1 log sessions", held)
        for text in (both, development, held):
            for private in ("Player-", "Creature-", "Hidden name", "WoWCombatLog", "2026"):
                self.assertNotIn(private, text)

    def test_the_replay_without_a_loose_enemy_changes_nothing(self):
        calm = [line for line in LINES if not line.split("  ", 1)[1].startswith("SWING_DAMAGE," + A)]
        with patch.object(party_study, "ROLLS", 2):
            row, = read(*calm, event(10, "UNIT_DIED", ME, A))
        self.assertEqual((row["loose"], row["healer"]), (0, False))
        for change in row["plans"].values():
            self.assertFalse(any(change.values()))

    def test_the_difference_from_the_control_is_paired_by_pull(self):
        # Both plans vary by 100 HP between sessions and always differ by 10.
        rows = [dict(session=i, enemies=2, loose=1, healer=False, base=dict(others=0, tank=0, mana=0, seconds=0),
                     plans={"All attacks at one enemy": Counter(others=100 * i - 10, moved=3),
                            "Melee swings only": Counter(), "Control": Counter(others=100 * i, moved=1)})
                for i in range(6)]
        head, rule, *lines = party_study._plan_tables(rows)
        line, = (line for line in lines if line.startswith("| All attacks minus control"))
        self.assertIn("| -60, -60 to -60 |", line)
        self.assertEqual(line.count("|"), head.count("|"))


if __name__ == "__main__":
    unittest.main()
